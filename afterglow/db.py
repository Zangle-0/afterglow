# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""SQLite storage: events, upload records and published variants.

The database lives under DATA_DIR together with the uploaded files, so
backing up the data directory backs up everything.

Schema history:
- T1: events + uploads.
- T2a: uploads gains pipeline columns (sha256, status, media_token,
  width, height, taken_at, pipeline_version) and a variants table for
  the published renditions. Existing T1 databases are migrated in
  place at startup; the migration is idempotent and backfills
  media_token and sha256 for rows that predate the columns.

Upload status values:
- "active": published (or not yet processed); media may be served.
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
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    passcode_hash TEXT,
    upload_open   INTEGER NOT NULL DEFAULT 1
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
    pipeline_version  INTEGER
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

CREATE INDEX IF NOT EXISTS idx_uploads_event ON uploads(event_id);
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

STATUS_ACTIVE = "active"
STATUS_DELETED = "deleted"
STATUS_PUBLISH_FAILED = "publish_failed"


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
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)
            self._backfill(conn)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # -- migration ---------------------------------------------------

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """Add T2a columns to a T1 uploads table; safe to run repeatedly."""
        existing = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(uploads)").fetchall()
        }
        for column, definition in _T2A_UPLOAD_COLUMNS.items():
            if column not in existing:
                conn.execute(
                    f"ALTER TABLE uploads ADD COLUMN {column} {definition}"
                )
        # After the columns exist (fresh and migrated databases alike).
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_uploads_token"
            " ON uploads(event_id, media_token)"
        )

    def _backfill(self, conn: sqlite3.Connection) -> None:
        """Fill media_token / sha256 for rows that predate T2a."""
        rows = conn.execute(
            "SELECT id, stored_path FROM uploads"
            " WHERE media_token IS NULL OR sha256 IS NULL"
        ).fetchall()
        data_dir = self.db_path.parent
        for row in rows:
            digest = sha256_file(data_dir / row["stored_path"])
            conn.execute(
                "UPDATE uploads SET media_token = COALESCE(media_token, ?),"
                " sha256 = COALESCE(sha256, ?) WHERE id = ?",
                (new_media_token(), digest, row["id"]),
            )

    # -- events ------------------------------------------------------

    def create_event(
        self, event_id: str, name: str, passcode_hash: str | None
    ) -> dict:
        created_at = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO events (id, name, created_at, passcode_hash, upload_open)"
                " VALUES (?, ?, ?, ?, 1)",
                (event_id, name, created_at, passcode_hash),
            )
        return self.get_event(event_id)

    def get_event(self, event_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM events WHERE id = ?", (event_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_events(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT e.*, COUNT(u.id) AS upload_count"
                " FROM events e LEFT JOIN uploads u ON u.event_id = e.id"
                " GROUP BY e.id ORDER BY e.created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def set_upload_open(self, event_id: str, open_: bool) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE events SET upload_open = ? WHERE id = ?",
                (1 if open_ else 0, event_id),
            )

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
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO uploads (event_id, uploader_label,"
                " original_filename, stored_path, size_bytes, content_type,"
                " created_at, sha256, status, media_token)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id,
                    uploader_label,
                    original_filename,
                    stored_path,
                    size_bytes,
                    content_type,
                    utc_now_iso(),
                    sha256,
                    STATUS_ACTIVE,
                    new_media_token(),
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
            conn.execute(
                "UPDATE uploads SET status = ? WHERE id = ?",
                (status, upload_id),
            )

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

    def delete_variants(self, upload_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM variants WHERE upload_id = ?", (upload_id,)
            )
