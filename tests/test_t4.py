# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T4 acceptance tests: messages, archive, featured, ZIP export, stats."""

from __future__ import annotations

import io
import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from afterglow import db as db_module
from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app


def jpeg_bytes(color=(30, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), color).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def t3_schema_sql() -> str:
    """Schema as shipped before T4 (no archived/featured/messages)."""
    return """
    CREATE TABLE events (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL,
        passcode_hash TEXT, upload_open INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE uploads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT NOT NULL REFERENCES events(id),
        uploader_label TEXT NOT NULL, original_filename TEXT NOT NULL,
        stored_path TEXT NOT NULL, size_bytes INTEGER NOT NULL,
        content_type TEXT NOT NULL, created_at TEXT NOT NULL,
        sha256 TEXT, status TEXT NOT NULL DEFAULT 'active',
        media_token TEXT, width INTEGER, height INTEGER, taken_at TEXT,
        pipeline_version INTEGER, kind TEXT NOT NULL DEFAULT 'photo',
        duration_s REAL, video_codec TEXT, task_state TEXT NOT NULL DEFAULT 'done');
    CREATE TABLE variants (
        upload_id INTEGER NOT NULL REFERENCES uploads(id),
        kind TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,
        width INTEGER, height INTEGER, bytes INTEGER NOT NULL,
        PRIMARY KEY (upload_id, kind));
    CREATE TABLE tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        upload_id INTEGER NOT NULL REFERENCES uploads(id),
        type TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
        attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE upload_sessions (
        id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id),
        guest_name TEXT NOT NULL, filename TEXT NOT NULL,
        total_size INTEGER NOT NULL, received_bytes INTEGER NOT NULL DEFAULT 0,
        chunk_size INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'open',
        upload_id INTEGER, created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
    """


def test_t4_migration_idempotent_on_t3_schema_preserves_old_data(tmp_path):
    data_dir = tmp_path / "data"
    stored = data_dir / "events" / "ev1" / "uploads" / "Alex" / "a.jpg"
    stored.parent.mkdir(parents=True)
    payload = jpeg_bytes()
    stored.write_bytes(payload)
    variant = data_dir / "events" / "ev1" / "published" / "1" / "thumb.jpg"
    variant.parent.mkdir(parents=True)
    variant.write_bytes(payload)
    rel_orig = stored.relative_to(data_dir).as_posix()
    rel_thumb = variant.relative_to(data_dir).as_posix()

    db_path = data_dir / "afterglow.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(t3_schema_sql())
    conn.execute(
        "INSERT INTO events (id, name, created_at, passcode_hash, upload_open)"
        " VALUES ('ev1', 'Old T3 event', '2026-01-01T00:00:00Z', NULL, 1)"
    )
    conn.execute(
        "INSERT INTO uploads (event_id, uploader_label, original_filename,"
        " stored_path, size_bytes, content_type, created_at, sha256, status,"
        " media_token, width, height, taken_at, pipeline_version, kind,"
        " duration_s, video_codec, task_state)"
        " VALUES ('ev1', 'Alex', 'a.jpg', ?, ?, 'image/jpeg',"
        " '2026-01-01T00:00:05Z', 'abc', 'active', 'tok', 320, 240, NULL,"
        " 1, 'photo', NULL, NULL, 'done')",
        (rel_orig, len(payload)),
    )
    conn.execute(
        "INSERT INTO variants (upload_id, kind, path, sha256, width, height,"
        " bytes) VALUES (1, 'thumb', ?, 'vsha', 320, 240, ?)",
        (rel_thumb, len(payload)),
    )
    conn.commit()
    conn.close()

    # First T4 boot: adds archived/featured defaults + messages table.
    db = Database(db_path)
    event = db.get_event("ev1")
    assert event["name"] == "Old T3 event"
    assert event["archived"] == 0
    upload = db.get_upload(1)
    assert upload["stored_path"] == rel_orig
    assert upload["featured"] == 0
    assert upload["status"] == "active"
    assert db.get_variant(1, "thumb")["path"] == rel_thumb
    assert stored.read_bytes() == payload
    assert variant.read_bytes() == payload

    # New messages table is usable and starts empty.
    assert db.count_messages("ev1") == 0
    msg_id = db.add_message("ev1", "Alex", "hello T4")
    assert db.get_message(msg_id)["body"] == "hello T4"
    assert db.get_message(msg_id)["status"] == "active"

    # Second boot is idempotent and preserves both old rows and new message.
    db2 = Database(db_path)
    assert db2.get_event("ev1")["archived"] == 0
    assert db2.get_upload(1)["featured"] == 0
    assert db2.get_message(msg_id)["body"] == "hello T4"
    overview = db2.get_event_overview("ev1")
    assert overview["upload_count"] == 1
    assert overview["message_count"] == 1
    assert overview["storage_bytes"] == len(payload) * 2
    assert overview["uploader_count"] == 1
