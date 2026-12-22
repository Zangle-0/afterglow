# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""SQLite storage: events, upload records and published variants.

The database lives under CONFIG_DIR and uploaded/published files live under
UPLOAD_DIR (legacy DATA_DIR-only deployments place both under the same root),
so backups must include both directories.

Schema history:
- T1: events + uploads.
- T2a: uploads gains pipeline columns (sha256, status, media_token,
  width, height, taken_at, pipeline_version) and a variants table for
  the published renditions. Existing T1 databases are migrated in
  place at startup; the migration is idempotent and backfills
  media_token and sha256 for rows that predate the columns.
- T2b: uploads gains kind, duration_s, video_codec and task_state;
  adds the durable tasks queue and resumable upload_sessions tables.
  Restart recovery resets leftover running tasks to queued.
- T4: events gains archived; uploads gains featured; adds messages
  table. All migrations are idempotent and preserve existing rows.

Upload status values:
- "processing": accepted and queued/being processed, not published yet.
- "active": published; media may be served.
- "publish_failed": the file was accepted but the publish pipeline
  could not produce safe variants; nothing is served for it and the
  host sees the failure on the event page.
- "deleted": host-deleted; variants are removed, the original file
  is kept so the upload can be restored.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    passcode_hash TEXT,
    upload_open   INTEGER NOT NULL DEFAULT 1,
    archived      INTEGER NOT NULL DEFAULT 0,
    strip_metadata INTEGER NOT NULL DEFAULT 1,
    dir_name      TEXT,
    theme         TEXT NOT NULL DEFAULT 'afterglow',
    bgm_enabled   INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS uploads (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id          TEXT NOT NULL REFERENCES events(id),
    uploader_label    TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    stored_path       TEXT NOT NULL,
    size_bytes        INTEGER NOT NULL,
    content_type      TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    sha256            TEXT,
    status            TEXT NOT NULL DEFAULT 'active',
    media_token       TEXT,
    width             INTEGER,
    height            INTEGER,
    taken_at          TEXT,
    pipeline_version  INTEGER,
    kind              TEXT NOT NULL DEFAULT 'photo',
    duration_s        REAL,
    video_codec       TEXT,
    task_state        TEXT NOT NULL DEFAULT 'done',
    featured          INTEGER NOT NULL DEFAULT 0,
    ready_at          TEXT,
    motion_path       TEXT,
    like_count        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS variants (
    upload_id INTEGER NOT NULL REFERENCES uploads(id),
    kind      TEXT NOT NULL,
    path      TEXT NOT NULL,
    sha256    TEXT NOT NULL,
    width     INTEGER,
    height    INTEGER,
    bytes     INTEGER NOT NULL,
    PRIMARY KEY (upload_id, kind)
);

CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    upload_id   INTEGER NOT NULL REFERENCES uploads(id),
    type        TEXT NOT NULL,
    state       TEXT NOT NULL DEFAULT 'queued',
    attempts    INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS upload_sessions (
    id             TEXT PRIMARY KEY,
    event_id       TEXT NOT NULL REFERENCES events(id),
    guest_name     TEXT NOT NULL,
    filename       TEXT NOT NULL,
    total_size     INTEGER NOT NULL,
    received_bytes INTEGER NOT NULL DEFAULT 0,
    chunk_size     INTEGER NOT NULL,
    state          TEXT NOT NULL DEFAULT 'open',
    upload_id      INTEGER,
    created_at     TEXT NOT NULL,
    expires_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id     TEXT NOT NULL REFERENCES events(id),
    author_label TEXT NOT NULL,
    body         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'active',
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS likes (
    upload_id  INTEGER NOT NULL REFERENCES uploads(id) ON DELETE CASCADE,
    guest_key  TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (upload_id, guest_key)
);

CREATE TABLE IF NOT EXISTS theme_music (
    theme         TEXT PRIMARY KEY,
    stored_name   TEXT NOT NULL,
    original_name TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL,
    duration_sec  REAL NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_uploads_event ON uploads(event_id);
CREATE INDEX IF NOT EXISTS idx_tasks_state ON tasks(state, id);
CREATE INDEX IF NOT EXISTS idx_sessions_event ON upload_sessions(event_id, state);
CREATE INDEX IF NOT EXISTS idx_messages_event ON messages(event_id, status, id);
CREATE INDEX IF NOT EXISTS idx_likes_guest ON likes(guest_key, upload_id);
"""

# Columns added by the T2a migration: name -> ALTER TABLE definition.
_T2A_UPLOAD_COLUMNS = {
    "sha256": "TEXT",
    "status": "TEXT NOT NULL DEFAULT 'active'",
    "media_token": "TEXT",
    "width": "INTEGER",
    "height": "INTEGER",
    "taken_at": "TEXT",
    "pipeline_version": "INTEGER",
}

# Columns added by the T2b migration: name -> ALTER TABLE definition.
_T2B_UPLOAD_COLUMNS = {
    "kind": "TEXT NOT NULL DEFAULT 'photo'",
    "duration_s": "REAL",
    "video_codec": "TEXT",
    "task_state": "TEXT NOT NULL DEFAULT 'done'",
}

# Columns added by the T4 migration.
_T4_EVENT_COLUMNS = {"archived": "INTEGER NOT NULL DEFAULT 0"}
_T4_UPLOAD_COLUMNS = {"featured": "INTEGER NOT NULL DEFAULT 0"}

# Columns added by the T6 migration (F-2 / D-1 / F-3 internal motion source).
_T6_EVENT_COLUMNS = {"strip_metadata": "INTEGER NOT NULL DEFAULT 1"}
_T6_UPLOAD_COLUMNS = {"ready_at": "TEXT", "motion_path": "TEXT"}

# Columns added by T8 H-6 (human-readable event directories).
_T8_EVENT_COLUMNS = {"dir_name": "TEXT"}

# Columns added by T10 L-1 (guest likes).
_T10_UPLOAD_COLUMNS = {"like_count": "INTEGER NOT NULL DEFAULT 0"}
_T10_EVENT_COLUMNS = {
    "theme": "TEXT NOT NULL DEFAULT 'afterglow'",
    "bgm_enabled": "INTEGER NOT NULL DEFAULT 1",
}

# Opaque incremental cursor baseline (ready_at | id) used before any row exists.
UPLOAD_SINCE_BASELINE = "1970-01-01T00:00:00Z|0"


def encode_upload_since(ready_at: str, upload_id: int) -> str:
    return f"{ready_at}|{int(upload_id)}"


def parse_upload_since(raw: str | None) -> tuple[str, int] | None:
    if not raw or "|" not in raw:
        return None
    ready_at, _, id_raw = raw.rpartition("|")
    if len(ready_at) < 19 or ready_at[4] != "-" or ready_at[7] != "-":
        return None
    try:
        upload_id = int(id_raw)
    except (TypeError, ValueError):
        return None
    if upload_id < 0:
        return None
    return ready_at, upload_id

STATUS_PROCESSING = "processing"
STATUS_ACTIVE = "active"
STATUS_DELETED = "deleted"
STATUS_PUBLISH_FAILED = "publish_failed"

MESSAGE_ACTIVE = "active"
MESSAGE_DELETED = "deleted"

TASK_QUEUED = "queued"
TASK_RUNNING = "running"
TASK_DONE = "done"
TASK_FAILED = "failed"

UPLOAD_TASK_QUEUED = "queued"
UPLOAD_TASK_PROCESSING = "processing"
UPLOAD_TASK_DONE = "done"
UPLOAD_TASK_FAILED = "failed"

SESSION_OPEN = "open"
SESSION_COMPLETING = "completing"
SESSION_COMPLETED = "completed"
SESSION_ABORTED = "aborted"
SESSION_EXPIRED = "expired"

# Maximum automatic attempts for a task: 1 initial run + 2 retries.
MAX_TASK_ATTEMPTS = 3


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_media_token() -> str:
    """128 bits of entropy: media URLs must not be enumerable."""
    return secrets.token_urlsafe(16)


def sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 256), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


class Database:
    def __init__(self, db_path: Path, upload_dir: Path | None = None) -> None:
        self.db_path = db_path
        self.upload_dir = upload_dir or db_path.parent
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            self._migrate(conn)
            self._backfill(conn, self.upload_dir)
            self._reset_running_tasks(conn)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    # -- migration ---------------------------------------------------

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Add T2a/T2b/T4 columns; safe to run repeatedly."""
        existing = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(uploads)").fetchall()
        }
        for column, definition in {
            **_T2A_UPLOAD_COLUMNS,
            **_T2B_UPLOAD_COLUMNS,
            **_T4_UPLOAD_COLUMNS,
            **_T6_UPLOAD_COLUMNS,
            **_T10_UPLOAD_COLUMNS,
        }.items():
            if column not in existing:
                conn.execute(
                    f"ALTER TABLE uploads ADD COLUMN {column} {definition}"
                )
        event_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(events)").fetchall()
        }
        for column, definition in {
            **_T4_EVENT_COLUMNS,
            **_T6_EVENT_COLUMNS,
            **_T8_EVENT_COLUMNS,
            **_T10_EVENT_COLUMNS,
        }.items():
            if column not in event_columns:
                conn.execute(
                    f"ALTER TABLE events ADD COLUMN {column} {definition}"
                )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_dir_name"
            " ON events(dir_name) WHERE dir_name IS NOT NULL"
        )
        # T6 D-1:存量 active 行回填 created_at；幂等。
        conn.execute(
            "UPDATE uploads SET ready_at = created_at"
            " WHERE ready_at IS NULL AND status = ?",
            (STATUS_ACTIVE,),
        )
        # T2b follow-up: upload_sessions records the upload created by
        # complete so repeated complete calls can return the same Upload.
        session_columns = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(upload_sessions)").fetchall()
        }
        if "upload_id" not in session_columns:
            conn.execute(
                "ALTER TABLE upload_sessions ADD COLUMN upload_id INTEGER"
            )
        conn.execute(
            "UPDATE upload_sessions SET state = ? WHERE state = 'complete'",
            (SESSION_COMPLETED,),
        )
        # After the columns exist (fresh and migrated databases alike).
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_uploads_token"
            " ON uploads(event_id, media_token)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_uploads_event_ready"
            " ON uploads(event_id, ready_at, id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_uploads_event_likes"
            " ON uploads(event_id, like_count DESC, id DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_uploads_event_featured"
            " ON uploads(event_id, featured DESC, id DESC)"
        )

    def _reset_running_tasks(self, conn: sqlite3.Connection) -> None:
        """Process restart recovery: running tasks go back to queued."""
        now = utc_now_iso()
        conn.execute(
            "UPDATE tasks SET state = ?, updated_at = ? WHERE state = ?",
            (TASK_QUEUED, now, TASK_RUNNING),
        )
        conn.execute(
            "UPDATE uploads SET task_state = ? WHERE task_state = ?",
            (UPLOAD_TASK_QUEUED, UPLOAD_TASK_PROCESSING),
        )

    def _backfill(self, conn: sqlite3.Connection, upload_dir: Path) -> None:
        """Fill media_token / sha256 for rows that predate T2a."""
        rows = conn.execute(
            "SELECT id, stored_path FROM uploads"
            " WHERE media_token IS NULL OR sha256 IS NULL"
        ).fetchall()
        for row in rows:
            digest = sha256_file(upload_dir / row["stored_path"])
            conn.execute(
                "UPDATE uploads SET media_token = COALESCE(media_token, ?),"
                " sha256 = COALESCE(sha256, ?) WHERE id = ?",
                (new_media_token(), digest, row["id"]),
            )

    # -- events ------------------------------------------------------

    def create_event(
        self,
        event_id: str,
        name: str,
        passcode_hash: str | None,
        *,
        strip_metadata: bool = True,
        theme: str = "afterglow",
        bgm_enabled: bool = True,
    ) -> dict:
        created_at = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO events (id, name, created_at, passcode_hash,"
                " upload_open, strip_metadata, theme, bgm_enabled)"
                " VALUES (?, ?, ?, ?, 1, ?, ?, ?)",
                (
                    event_id,
                    name,
                    created_at,
                    passcode_hash,
                    1 if strip_metadata else 0,
                    theme,
                    1 if bgm_enabled else 0,
                ),
            )
        event = self.get_event(event_id)
        from . import layout

        try:
            layout.create_event_directory(self, self.upload_dir, event)
        except Exception:
            # Do not leave an event row without its directory if allocation
            # failed; callers still get a clear failure.
            with self._connect() as conn:
                conn.execute("DELETE FROM events WHERE id = ?", (event_id,))
            raise
        return self.get_event(event_id)

    def set_event_dir_name(self, event_id: str, dir_name: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE events SET dir_name = ? WHERE id = ?",
                (dir_name, event_id),
            )

    def rename_event(self, event_id: str, name: str) -> dict | None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE events SET name = ? WHERE id = ?", (name, event_id)
            )
        event = self.get_event(event_id)
        if event is not None and event.get("dir_name"):
            from . import layout

            layout.write_event_manifest(self, self.upload_dir, event_id)
        return event

    def migrate_event_layout(
        self,
        event_id: str,
        dir_name: str,
        upload_updates: list[tuple[str, str | None, int]],
        variant_updates: list[tuple[str, int, str]],
    ) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conflict = conn.execute(
                "SELECT id FROM events WHERE dir_name = ? AND id != ?",
                (dir_name, event_id),
            ).fetchone()
            if conflict is not None:
                raise RuntimeError(
                    f"dir_name collision for {event_id}: {dir_name}"
                )
            conn.execute(
                "UPDATE events SET dir_name = ? WHERE id = ?",
                (dir_name, event_id),
            )
            for stored_path, motion_path, upload_id in upload_updates:
                conn.execute(
                    "UPDATE uploads SET stored_path = ?, motion_path = ?"
                    " WHERE id = ? AND event_id = ?",
                    (stored_path, motion_path, upload_id, event_id),
                )
            for path, upload_id, kind in variant_updates:
                conn.execute(
                    "UPDATE variants SET path = ?"
                    " WHERE upload_id = ? AND kind = ?",
                    (path, upload_id, kind),
                )

    def get_event(self, event_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM events WHERE id = ?", (event_id,)
            ).fetchone()
        return dict(row) if row else None

    _EVENT_OVERVIEW_SELECT = (
        "SELECT e.*,"
        " COALESCE(SUM(CASE WHEN u.status = 'active' AND u.kind != 'video'"
        " THEN 1 ELSE 0 END), 0) AS photo_count,"
        " COALESCE(SUM(CASE WHEN u.status = 'active' AND u.kind = 'video'"
        " THEN 1 ELSE 0 END), 0) AS video_count,"
        " COALESCE(SUM(CASE WHEN u.status = 'active' THEN 1 ELSE 0 END), 0)"
        " AS upload_count,"
        " COALESCE(SUM(CASE WHEN u.status = ? THEN 1 ELSE 0 END), 0)"
        " AS failed_count,"
        " MAX(CASE WHEN u.status != ? THEN u.created_at END) AS last_upload_at,"
        " (SELECT COUNT(*) FROM messages m"
        "  WHERE m.event_id = e.id AND m.status = 'active') AS message_count,"
        " COALESCE((SELECT SUM(u2.size_bytes) FROM uploads u2"
        "  WHERE u2.event_id = e.id AND u2.status = 'active'), 0)"
        " + COALESCE((SELECT SUM(v.bytes) FROM variants v"
        "  JOIN uploads u3 ON u3.id = v.upload_id"
        "  WHERE u3.event_id = e.id AND u3.status = 'active'), 0)"
        " AS storage_bytes,"
        " COUNT(DISTINCT CASE WHEN u.status = 'active'"
        "  THEN u.uploader_label END) AS uploader_count"
        " FROM events e LEFT JOIN uploads u ON u.event_id = e.id"
    )

    def list_events(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                self._EVENT_OVERVIEW_SELECT
                + " GROUP BY e.id ORDER BY e.created_at DESC",
                (STATUS_PUBLISH_FAILED, STATUS_DELETED),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_event_overview(self, event_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                self._EVENT_OVERVIEW_SELECT + " WHERE e.id = ? GROUP BY e.id",
                (STATUS_PUBLISH_FAILED, STATUS_DELETED, event_id),
            ).fetchone()
        return dict(row) if row else None

    def set_upload_open(self, event_id: str, open_: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE events SET upload_open = ? WHERE id = ?",
                (1 if open_ else 0, event_id),
            )

    def update_event_theme(
        self,
        event_id: str,
        *,
        theme: str | None = None,
        bgm_enabled: bool | None = None,
    ) -> dict | None:
        updates = []
        params: list = []
        if theme is not None:
            updates.append("theme = ?")
            params.append(theme)
        if bgm_enabled is not None:
            updates.append("bgm_enabled = ?")
            params.append(1 if bgm_enabled else 0)
        if updates:
            params.append(event_id)
            with self._connect() as conn:
                conn.execute(
                    "UPDATE events SET " + ", ".join(updates) + " WHERE id = ?",
                    params,
                )
        return self.get_event(event_id)

    # -- global theme music (T10 T-2) --------------------------------

    def list_theme_music(self) -> dict[str, dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM theme_music ORDER BY theme"
            ).fetchall()
        return {str(row["theme"]): dict(row) for row in rows}

    def get_theme_music(self, theme: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM theme_music WHERE theme = ?", (theme,)
            ).fetchone()
        return dict(row) if row else None

    def upsert_theme_music(
        self,
        *,
        theme: str,
        stored_name: str,
        original_name: str,
        size_bytes: int,
        duration_sec: float,
    ) -> dict:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO theme_music (theme, stored_name, original_name,"
                " size_bytes, duration_sec, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(theme) DO UPDATE SET"
                " stored_name = excluded.stored_name,"
                " original_name = excluded.original_name,"
                " size_bytes = excluded.size_bytes,"
                " duration_sec = excluded.duration_sec,"
                " updated_at = excluded.updated_at",
                (
                    theme,
                    stored_name,
                    original_name,
                    size_bytes,
                    float(duration_sec),
                    now,
                ),
            )
        return self.get_theme_music(theme)

    def delete_theme_music(self, theme: str) -> dict | None:
        old = self.get_theme_music(theme)
        if old is None:
            return None
        with self._connect() as conn:
            conn.execute("DELETE FROM theme_music WHERE theme = ?", (theme,))
        return old

    def set_event_archived(self, event_id: str, archived: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE events SET archived = ? WHERE id = ?",
                (1 if archived else 0, event_id),
            )

    # -- messages ----------------------------------------------------

    def add_message(self, event_id: str, author_label: str, body: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO messages (event_id, author_label, body, status,"
                " created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    event_id,
                    author_label,
                    body,
                    MESSAGE_ACTIVE,
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def get_message(self, message_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM messages WHERE id = ?", (message_id,)
            ).fetchone()
        return dict(row) if row else None

    def set_message_status(self, message_id: int, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE messages SET status = ? WHERE id = ?",
                (status, message_id),
            )

    def list_messages_page(
        self,
        event_id: str,
        *,
        cursor: int | None = None,
        since: int | None = None,
        limit: int = 30,
        status: str | None = None,
    ) -> tuple[list[dict], int | None]:
        """Paginated messages: id desc cursor (or id asc with since)."""
        clauses = ["event_id = ?"]
        params: list = [event_id]
        if status is not None and status != "all":
            clauses.append("status = ?")
            params.append(status)
        if since is not None:
            clauses.append("id > ?")
            params.append(since)
            order = "id ASC"
        else:
            if cursor is not None:
                clauses.append("id < ?")
                params.append(cursor)
            order = "id DESC"
        sql = (
            "SELECT * FROM messages WHERE "
            + " AND ".join(clauses)
            + f" ORDER BY {order} LIMIT ?"
        )
        params.append(limit + 1)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        next_cursor = int(rows[-1]["id"]) if has_more and rows else None
        return [dict(r) for r in rows], next_cursor

    def count_messages(self, event_id: str, *, active_only: bool = True) -> int:
        sql = "SELECT COUNT(*) AS n FROM messages WHERE event_id = ?"
        params: list = [event_id]
        if active_only:
            sql += " AND status = ?"
            params.append(MESSAGE_ACTIVE)
        with self._connect() as conn:
            row = conn.execute(sql, params).fetchone()
        return int(row["n"])

    # -- uploads -----------------------------------------------------

    def add_upload(
        self,
        event_id: str,
        uploader_label: str,
        original_filename: str,
        stored_path: str,
        size_bytes: int,
        content_type: str,
        sha256: str | None = None,
        kind: str = "photo",
        task_state: str = UPLOAD_TASK_QUEUED,
        status: str = STATUS_ACTIVE,
    ) -> int:
        created_at = utc_now_iso()
        ready_at = created_at if status == STATUS_ACTIVE else None
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO uploads (event_id, uploader_label,"
                " original_filename, stored_path, size_bytes, content_type,"
                " created_at, sha256, status, media_token, kind, task_state,"
                " ready_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id,
                    uploader_label,
                    original_filename,
                    stored_path,
                    size_bytes,
                    content_type,
                    created_at,
                    sha256,
                    status,
                    new_media_token(),
                    kind,
                    task_state,
                    ready_at,
                ),
            )
            return int(cur.lastrowid)

    def get_upload(self, upload_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM uploads WHERE id = ?", (upload_id,)
            ).fetchone()
        return dict(row) if row else None

    def get_upload_by_token(self, event_id: str, media_token: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM uploads WHERE event_id = ? AND media_token = ?",
                (event_id, media_token),
            ).fetchone()
        return dict(row) if row else None

    def list_uploads(self, event_id: str) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM uploads WHERE event_id = ? ORDER BY id",
                (event_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_active_uploads(self, event_id: str) -> list[dict]:
        """Active uploads ordered by uploader folder then id (ZIP order)."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM uploads WHERE event_id = ? AND status = ?"
                " ORDER BY uploader_label ASC, id ASC",
                (event_id, STATUS_ACTIVE),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_uploads_page(
        self,
        event_id: str,
        *,
        cursor: int | tuple[int, int] | None = None,
        since: tuple[str, int] | None = None,
        limit: int = 100,
        only_published: bool = False,
        uploader: str | None = None,
        featured_first: bool = False,
        sort: str | None = None,
    ) -> tuple[list[dict], int | str | None, str]:
        """Paginated uploads per contract v1.4 5.4.

        Default order is id descending with ``cursor`` returning rows with
        id < cursor. ``since`` is a parsed ``(ready_at, id)`` opaque cursor:
        switches to ready_at/id ascending incremental rows of active uploads
        and takes precedence over cursor. Returns ``(rows, next_cursor,
        next_since)``.
        """
        base_clauses = ["event_id = ?"]
        base_params: list = [event_id]
        if only_published:
            base_clauses.append("status = ?")
            base_clauses.append("task_state = ?")
            base_params.extend([STATUS_ACTIVE, UPLOAD_TASK_DONE])
        if uploader is not None:
            base_clauses.append("uploader_label = ?")
            base_params.append(uploader)
        clauses = list(base_clauses)
        params: list = list(base_params)
        if since is not None:
            clauses.append("status = ?")
            clauses.append("ready_at IS NOT NULL")
            clauses.append("(ready_at > ? OR (ready_at = ? AND id > ?))")
            params.extend([STATUS_ACTIVE, since[0], since[0], since[1]])
            order = "ready_at ASC, id ASC"
        elif sort == "hot":
            if cursor is not None:
                hot_likes, hot_id = cursor if isinstance(cursor, tuple) else (0, int(cursor))
                clauses.append(
                    "(like_count < ? OR (like_count = ? AND id < ?))"
                )
                params.extend([hot_likes, hot_likes, hot_id])
            order = "like_count DESC, id DESC"
        else:
            if cursor is not None:
                clauses.append("id < ?")
                params.append(cursor)
            order = "featured DESC, id DESC" if featured_first else "id DESC"
        sql = (
            "SELECT * FROM uploads WHERE "
            + " AND ".join(clauses)
            + f" ORDER BY {order} LIMIT ?"
        )
        params.append(limit + 1)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        has_more = len(rows) > limit
        rows = rows[:limit]
        row_dicts = [dict(r) for r in rows]
        if has_more and row_dicts and since is None and sort == "hot":
            next_cursor = (
                f"{int(row_dicts[-1].get('like_count') or 0)}|{row_dicts[-1]['id']}"
            )
        else:
            next_cursor = int(row_dicts[-1]["id"]) if has_more and row_dicts else None
        if since is not None:
            if row_dicts:
                last = row_dicts[-1]
                next_since = encode_upload_since(last["ready_at"], last["id"])
            else:
                next_since = encode_upload_since(since[0], since[1])
        else:
            # Global newest active ready cursor (independent of id-desc page).
            newest_sql = (
                "SELECT ready_at, id FROM uploads WHERE "
                + " AND ".join(base_clauses + ["status = ?", "ready_at IS NOT NULL"])
                + " ORDER BY ready_at DESC, id DESC LIMIT 1"
            )
            with self._connect() as conn:
                newest = conn.execute(
                    newest_sql, [*base_params, STATUS_ACTIVE]
                ).fetchone()
            if newest is not None:
                next_since = encode_upload_since(newest["ready_at"], newest["id"])
            else:
                next_since = UPLOAD_SINCE_BASELINE
        return row_dicts, next_cursor, next_since

    def get_last_task_error(self, upload_id: int) -> str | None:
        """Return the latest task's stored failure code (None if cleared)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT last_error FROM tasks WHERE upload_id = ?"
                " ORDER BY id DESC LIMIT 1",
                (upload_id,),
            ).fetchone()
        return row["last_error"] if row else None

    def last_task_errors(self, upload_ids: list[int]) -> dict[int, str]:
        """Batch form of get_last_task_error for a whole page."""
        ids = [int(value) for value in upload_ids]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT t.upload_id, t.last_error FROM tasks t JOIN ("
                " SELECT MAX(id) AS id FROM tasks"
                f" WHERE upload_id IN ({placeholders}) GROUP BY upload_id"
                ") latest ON latest.id = t.id",
                ids,
            ).fetchall()
        return {
            int(row["upload_id"]): row["last_error"]
            for row in rows
            if row["last_error"] is not None
        }

    def count_uploads(self, event_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM uploads WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        return int(row["n"])

    def update_upload_pipeline(
        self,
        upload_id: int,
        *,
        sha256: str | None,
        status: str,
        width: int | None,
        height: int | None,
        taken_at: str | None,
        pipeline_version: int | None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE uploads SET sha256 = ?, status = ?, width = ?,"
                " height = ?, taken_at = ?, pipeline_version = ? WHERE id = ?",
                (
                    sha256,
                    status,
                    width,
                    height,
                    taken_at,
                    pipeline_version,
                    upload_id,
                ),
            )

    def set_upload_status(self, upload_id: int, status: str) -> None:
        with self._connect() as conn:
            if status == STATUS_DELETED:
                conn.execute("DELETE FROM likes WHERE upload_id = ?", (upload_id,))
                conn.execute(
                    "UPDATE uploads SET status = ?, like_count = 0 WHERE id = ?",
                    (status, upload_id),
                )
            else:
                conn.execute(
                    "UPDATE uploads SET status = ? WHERE id = ?",
                    (status, upload_id),
                )

    # -- likes (T10 L-1) ---------------------------------------------

    def toggle_like(self, upload_id: int, guest_key: str) -> tuple[bool, int]:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT 1 FROM likes WHERE upload_id = ? AND guest_key = ?",
                (upload_id, guest_key),
            ).fetchone()
            if existing is not None:
                conn.execute(
                    "DELETE FROM likes WHERE upload_id = ? AND guest_key = ?",
                    (upload_id, guest_key),
                )
                liked = False
            else:
                conn.execute(
                    "INSERT INTO likes (upload_id, guest_key, created_at)"
                    " VALUES (?, ?, ?)",
                    (upload_id, guest_key, now),
                )
                liked = True
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM likes WHERE upload_id = ?",
                (upload_id,),
            ).fetchone()
            count = int(row["n"]) if row else 0
            conn.execute(
                "UPDATE uploads SET like_count = ? WHERE id = ?",
                (count, upload_id),
            )
            return liked, count

    def has_liked(self, upload_id: int, guest_key: str | None) -> bool:
        if not guest_key:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM likes WHERE upload_id = ? AND guest_key = ?",
                (upload_id, guest_key),
            ).fetchone()
        return row is not None

    def liked_upload_ids(
        self, guest_key: str | None, upload_ids: list[int]
    ) -> set[int]:
        """Batch form of has_liked: one query for a whole page."""
        ids = [int(value) for value in upload_ids]
        if not guest_key or not ids:
            return set()
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT upload_id FROM likes WHERE guest_key = ?"
                f" AND upload_id IN ({placeholders})",
                [guest_key, *ids],
            ).fetchall()
        return {int(row["upload_id"]) for row in rows}

    def reset_likes(self, upload_id: int) -> int:
        with self._connect() as conn:
            conn.execute("DELETE FROM likes WHERE upload_id = ?", (upload_id,))
            conn.execute(
                "UPDATE uploads SET like_count = 0 WHERE id = ?", (upload_id,)
            )
        return 0

    def count_likes(self, upload_id: int) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM likes WHERE upload_id = ?",
                (upload_id,),
            ).fetchone()
        return int(row["n"]) if row else 0

    def set_upload_featured(self, upload_id: int, featured: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE uploads SET featured = ? WHERE id = ?",
                (1 if featured else 0, upload_id),
            )

    def set_upload_task_state(self, upload_id: int, task_state: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE uploads SET task_state = ? WHERE id = ?",
                (task_state, upload_id),
            )

    def set_upload_pipeline_version(self, upload_id: int, version: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE uploads SET pipeline_version = ? WHERE id = ?",
                (version, upload_id),
            )

    def update_upload_video_meta(
        self,
        upload_id: int,
        *,
        duration_s: float | None,
        video_codec: str | None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE uploads SET duration_s = ?, video_codec = ? WHERE id = ?",
                (duration_s, video_codec, upload_id),
            )

    def finalize_upload_pipeline(
        self,
        upload_id: int,
        *,
        sha256: str | None,
        status: str,
        width: int | None,
        height: int | None,
        taken_at: str | None,
        pipeline_version: int | None,
        variants: list[tuple[str, str, str, int | None, int | None, int]] = (),
        duration_s: float | None = None,
        video_codec: str | None = None,
        update_video_meta: bool = False,
        kind: str | None = None,
        motion_path: str | None = None,
    ) -> bool:
        """Atomically publish a pipeline result only if not deleted meanwhile.

        The status check, upload update and variant registrations happen
        in one write transaction so a concurrent host delete cannot be
        overwritten by a finishing worker. ready_at is refreshed whenever
        the upload is finalized active (T6 D-1).
        """
        ready_at = utc_now_iso() if status == STATUS_ACTIVE else None
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT status, ready_at FROM uploads WHERE id = ?", (upload_id,)
            ).fetchone()
            if row is None or row["status"] == STATUS_DELETED:
                return False
            if ready_at is not None and row["ready_at"] and ready_at <= row["ready_at"]:
                # A same-second restore/backfill of the same id must still
                # advance the (ready_at, id) incremental cursor.
                try:
                    previous = datetime.strptime(
                        row["ready_at"], "%Y-%m-%dT%H:%M:%SZ"
                    ).replace(tzinfo=timezone.utc)
                    ready_at = (previous + timedelta(seconds=1)).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
                except (TypeError, ValueError):
                    pass
            assignments = [
                "sha256 = ?",
                "status = ?",
                "width = ?",
                "height = ?",
                "taken_at = ?",
                "pipeline_version = ?",
                "ready_at = ?",
                "motion_path = COALESCE(?, motion_path)",
            ]
            values: list = [
                sha256,
                status,
                width,
                height,
                taken_at,
                pipeline_version,
                ready_at,
                motion_path,
            ]
            if update_video_meta:
                assignments.extend(["duration_s = ?", "video_codec = ?"])
                values.extend([duration_s, video_codec])
            if kind is not None:
                assignments.append("kind = ?")
                values.append(kind)
            values.append(upload_id)
            conn.execute(
                "UPDATE uploads SET " + ", ".join(assignments) + " WHERE id = ?",
                values,
            )
            for variant_kind, path, variant_sha, v_width, v_height, size_bytes in variants:
                conn.execute(
                    "INSERT INTO variants (upload_id, kind, path, sha256,"
                    " width, height, bytes) VALUES (?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT(upload_id, kind) DO UPDATE SET"
                    " path = excluded.path, sha256 = excluded.sha256,"
                    " width = excluded.width, height = excluded.height,"
                    " bytes = excluded.bytes",
                    (
                        upload_id,
                        variant_kind,
                        path,
                        variant_sha,
                        v_width,
                        v_height,
                        size_bytes,
                    ),
                )
            return True

    def fail_upload_pipeline(
        self,
        upload_id: int,
        *,
        sha256: str | None,
        width: int | None,
        height: int | None,
        taken_at: str | None,
        pipeline_version: int | None,
    ) -> bool:
        """Mark publish_failed unless the host deleted the upload meanwhile."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE uploads SET sha256 = ?, status = ?, width = ?,"
                " height = ?, taken_at = ?, pipeline_version = ?, ready_at = NULL"
                " WHERE id = ? AND status != ?",
                (
                    sha256,
                    STATUS_PUBLISH_FAILED,
                    width,
                    height,
                    taken_at,
                    pipeline_version,
                    upload_id,
                    STATUS_DELETED,
                ),
            )
            return cursor.rowcount > 0

    def remove_upload_record(self, upload_id: int) -> None:
        """Remove an upload row merged into another upload (live pairing)."""
        with self._connect() as conn:
            conn.execute("DELETE FROM likes WHERE upload_id = ?", (upload_id,))
            conn.execute("DELETE FROM variants WHERE upload_id = ?", (upload_id,))
            conn.execute("DELETE FROM tasks WHERE upload_id = ?", (upload_id,))
            conn.execute("DELETE FROM uploads WHERE id = ?", (upload_id,))

    # -- task queue --------------------------------------------------

    def create_task(self, upload_id: int, task_type: str) -> int:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO tasks (upload_id, type, state, attempts,"
                " last_error, created_at, updated_at)"
                " VALUES (?, ?, ?, 0, NULL, ?, ?)",
                (upload_id, task_type, TASK_QUEUED, now, now),
            )
            conn.execute(
                "UPDATE uploads SET task_state = ? WHERE id = ?",
                (UPLOAD_TASK_QUEUED, upload_id),
            )
            return int(cur.lastrowid)

    def get_task(self, task_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_tasks(self, upload_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tasks WHERE upload_id = ? ORDER BY id",
                (upload_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def claim_next_task(self) -> dict | None:
        """Atomically move the oldest queued task to running."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM tasks WHERE state = ? ORDER BY id LIMIT 1",
                (TASK_QUEUED,),
            ).fetchone()
            if row is None:
                return None
            attempts = int(row["attempts"]) + 1
            now = utc_now_iso()
            conn.execute(
                "UPDATE tasks SET state = ?, attempts = ?, updated_at = ?"
                " WHERE id = ?",
                (TASK_RUNNING, attempts, now, row["id"]),
            )
            conn.execute(
                "UPDATE uploads SET task_state = ? WHERE id = ?",
                (UPLOAD_TASK_PROCESSING, row["upload_id"]),
            )
            task = dict(row)
            task.update(state=TASK_RUNNING, attempts=attempts, updated_at=now)
            return task

    def complete_task(self, task_id: int, upload_id: int) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET state = ?, updated_at = ?, last_error = NULL"
                " WHERE id = ?",
                (TASK_DONE, now, task_id),
            )
            conn.execute(
                "UPDATE uploads SET task_state = ? WHERE id = ?",
                (UPLOAD_TASK_DONE, upload_id),
            )

    def record_task_failure(self, task_id: int, upload_id: int, error: str) -> bool:
        """Schedule a retry or mark failed. Returns True if requeued."""
        now = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT attempts FROM tasks WHERE id = ?", (task_id,)
            ).fetchone()
            attempts = int(row["attempts"]) if row else MAX_TASK_ATTEMPTS
            if attempts < MAX_TASK_ATTEMPTS:
                conn.execute(
                    "UPDATE tasks SET state = ?, last_error = ?, updated_at = ?"
                    " WHERE id = ?",
                    (TASK_QUEUED, error, now, task_id),
                )
                conn.execute(
                    "UPDATE uploads SET task_state = ?, status = ?"
                    " WHERE id = ? AND status != ?",
                    (UPLOAD_TASK_QUEUED, STATUS_PROCESSING, upload_id, STATUS_DELETED),
                )
                return True
            conn.execute(
                "UPDATE tasks SET state = ?, last_error = ?, updated_at = ?"
                " WHERE id = ?",
                (TASK_FAILED, error, now, task_id),
            )
            conn.execute(
                "UPDATE uploads SET task_state = ?, status = ?"
                " WHERE id = ? AND status != ?",
                (
                    UPLOAD_TASK_FAILED,
                    STATUS_PUBLISH_FAILED,
                    upload_id,
                    STATUS_DELETED,
                ),
            )
            return False

    def cancel_queued_tasks(self, upload_id: int, reason: str) -> int:
        """Close queued tasks for an upload that has been deleted."""
        now = utc_now_iso()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE tasks SET state = ?, last_error = ?, updated_at = ?"
                " WHERE upload_id = ? AND state = ?",
                (TASK_DONE, reason, now, upload_id, TASK_QUEUED),
            )
            return cursor.rowcount

    def clear_task_errors(self, upload_id: int) -> None:
        """Retry clears previously stored failure codes."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET last_error = NULL WHERE upload_id = ?"
                " AND state = ?",
                (upload_id, TASK_FAILED),
            )

    # -- resumable upload sessions -----------------------------------

    def create_upload_session(
        self,
        *,
        session_id: str,
        event_id: str,
        guest_name: str,
        filename: str,
        total_size: int,
        chunk_size: int,
        expires_at: str,
    ) -> dict:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO upload_sessions (id, event_id, guest_name,"
                " filename, total_size, received_bytes, chunk_size, state,"
                " created_at, expires_at)"
                " VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)",
                (
                    session_id,
                    event_id,
                    guest_name,
                    filename,
                    total_size,
                    chunk_size,
                    SESSION_OPEN,
                    utc_now_iso(),
                    expires_at,
                ),
            )
        return self.get_upload_session(event_id, session_id)

    def get_upload_session(self, event_id: str, session_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM upload_sessions WHERE id = ? AND event_id = ?",
                (session_id, event_id),
            ).fetchone()
        return dict(row) if row else None

    def update_session_received(self, session_id: str, received_bytes: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE upload_sessions SET received_bytes = ? WHERE id = ?",
                (received_bytes, session_id),
            )

    def set_session_state(self, session_id: str, state: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE upload_sessions SET state = ? WHERE id = ?",
                (state, session_id),
            )

    def claim_session_complete(self, event_id: str, session_id: str) -> bool:
        """Atomically move one open session to completing."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE upload_sessions SET state = ?"
                " WHERE id = ? AND event_id = ? AND state = ?",
                (SESSION_COMPLETING, session_id, event_id, SESSION_OPEN),
            )
            return cursor.rowcount == 1

    def complete_upload_session(self, session_id: str, upload_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE upload_sessions SET state = ?, upload_id = ?"
                " WHERE id = ?",
                (SESSION_COMPLETED, upload_id, session_id),
            )

    def list_sessions(self, *, event_id: str | None = None, state: str | None = None) -> list[dict]:
        sql = "SELECT * FROM upload_sessions"
        clauses = []
        params: list = []
        if event_id is not None:
            clauses.append("event_id = ?")
            params.append(event_id)
        if state is not None:
            clauses.append("state = ?")
            params.append(state)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    # -- variants ----------------------------------------------------

    def upsert_variant(
        self,
        upload_id: int,
        kind: str,
        path: str,
        sha256: str,
        width: int | None,
        height: int | None,
        size_bytes: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO variants (upload_id, kind, path, sha256,"
                " width, height, bytes) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(upload_id, kind) DO UPDATE SET"
                " path = excluded.path, sha256 = excluded.sha256,"
                " width = excluded.width, height = excluded.height,"
                " bytes = excluded.bytes",
                (upload_id, kind, path, sha256, width, height, size_bytes),
            )

    def get_variant(self, upload_id: int, kind: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM variants WHERE upload_id = ? AND kind = ?",
                (upload_id, kind),
            ).fetchone()
        return dict(row) if row else None

    def list_variants(self, upload_id: int) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM variants WHERE upload_id = ? ORDER BY kind",
                (upload_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_variants_for_uploads(
        self, upload_ids: list[int]
    ) -> dict[int, list[dict]]:
        """Batch form of list_variants: one query for a whole page."""
        ids = [int(value) for value in upload_ids]
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM variants"
                f" WHERE upload_id IN ({placeholders})"
                " ORDER BY upload_id, kind",
                ids,
            ).fetchall()
        grouped: dict[int, list[dict]] = {}
        for row in rows:
            grouped.setdefault(int(row["upload_id"]), []).append(dict(row))
        return grouped

    def delete_variants(self, upload_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM variants WHERE upload_id = ?", (upload_id,)
            )
