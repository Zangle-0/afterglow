# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T2b acceptance tests: video pipeline, resumable uploads, task queue."""

from __future__ import annotations

import sqlite3

from afterglow.db import (
    TASK_QUEUED,
    TASK_RUNNING,
    UPLOAD_TASK_PROCESSING,
    UPLOAD_TASK_QUEUED,
    Database,
)


# -- step 2: data layer ----------------------------------------------


def test_t2b_migration_idempotent_on_t1_schema(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    conn = sqlite3.connect(data_dir / "afterglow.db")
    conn.executescript(
        """
        CREATE TABLE events (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL,
            passcode_hash TEXT, upload_open INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL REFERENCES events(id),
            uploader_label TEXT NOT NULL, original_filename TEXT NOT NULL,
            stored_path TEXT NOT NULL, size_bytes INTEGER NOT NULL,
            content_type TEXT NOT NULL, created_at TEXT NOT NULL);
        INSERT INTO events VALUES ('ev1', 'Old', '2026-01-01T00:00:00Z', NULL, 1);
        INSERT INTO uploads (event_id, uploader_label, original_filename,
            stored_path, size_bytes, content_type, created_at)
            VALUES ('ev1', 'Alex', 'a.jpg', 'events/ev1/uploads/Alex/a.jpg',
                    123, 'image/jpeg', '2026-01-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    db = Database(data_dir / "afterglow.db")
    row = db.get_upload(1)
    assert row["kind"] == "photo"
    assert row["task_state"] == "done"
    assert row["duration_s"] is None
    assert row["video_codec"] is None
    assert db.list_tasks(1) == []
    assert db.list_sessions() == []

    # Running the migration again is safe and changes nothing.
    db2 = Database(data_dir / "afterglow.db")
    assert db2.get_upload(1)["media_token"] == row["media_token"]


def test_restart_resets_running_tasks_to_queued(tmp_path):
    data_dir = tmp_path / "data"
    db = Database(data_dir / "afterglow.db")
    event = db.create_event("ev1", "Dinner", None)
    upload_id = db.add_upload(
        event_id=event["id"],
        uploader_label="Alex",
        original_filename="a.jpg",
        stored_path="events/ev1/uploads/Alex/a.jpg",
        size_bytes=10,
        content_type="image/jpeg",
        sha256="abc",
    )
    task_id = db.create_task(upload_id, "photo_pipeline")
    claimed = db.claim_next_task()
    assert claimed["id"] == task_id
    assert claimed["state"] == TASK_RUNNING
    assert claimed["attempts"] == 1
    assert db.get_upload(upload_id)["task_state"] == UPLOAD_TASK_PROCESSING

    # Simulate a process restart: fresh Database resets stale running work.
    db2 = Database(data_dir / "afterglow.db")
    task = db2.get_task(task_id)
    assert task["state"] == TASK_QUEUED
    assert task["attempts"] == 1
    assert db2.get_upload(upload_id)["task_state"] == UPLOAD_TASK_QUEUED
