# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""SQLite storage: events and upload records.

The database lives under DATA_DIR together with the uploaded files, so
backing up the data directory backs up everything.
"""

from __future__ import annotations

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
    created_at        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_uploads_event ON uploads(event_id);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Database:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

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
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO uploads (event_id, uploader_label,"
                " original_filename, stored_path, size_bytes, content_type,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    event_id,
                    uploader_label,
                    original_filename,
                    stored_path,
                    size_bytes,
                    content_type,
                    utc_now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def count_uploads(self, event_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM uploads WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        return int(row["n"])
