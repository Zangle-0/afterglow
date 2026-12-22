# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T13 guards (R1-R10): correctness and performance fixes from the SubQ review."""

from __future__ import annotations

from pathlib import Path

from afterglow import sessions
from afterglow.db import SESSION_COMPLETING, SESSION_OPEN, Database
from afterglow.tasks import TaskWorker


def _db(tmp_path: Path) -> Database:
    return Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")


# -- R1: worker sweep must not recover completing sessions ----------------


def test_r1_worker_sweep_keeps_completing_session(tmp_path, monkeypatch):
    db = _db(tmp_path)
    event = db.create_event("ev-r1", "R1", None)
    db.create_upload_session(
        session_id="s-r1",
        event_id=event["id"],
        guest_name="guest",
        filename="a.jpg",
        total_size=10,
        chunk_size=256 * 1024,
        expires_at=sessions.new_expiry(),
    )
    db.set_session_state("s-r1", SESSION_COMPLETING)
    partial = sessions.partial_dir(
        tmp_path / "data", event["id"], "s-r1", db=db
    )
    partial.mkdir(parents=True, exist_ok=True)
    assembled = partial / ".assembled-deadbeef.tmp"
    assembled.write_bytes(b"partial assembly")

    worker = TaskWorker(db, tmp_path / "data")
    swept = []
    original_sweep = sessions.sweep_expired_sessions

    def spy(*args, **kwargs):
        try:
            return original_sweep(*args, **kwargs)
        finally:
            swept.append(kwargs)
            # Drive the worker loop to exit right after the post-task sweep.
            worker._stop.set()

    monkeypatch.setattr(sessions, "sweep_expired_sessions", spy)
    queued = [{"id": 1, "upload_id": 1}]
    monkeypatch.setattr(
        db, "claim_next_task", lambda: queued.pop() if queued else None
    )
    monkeypatch.setattr(worker, "_run_task", lambda task: None)

    worker._loop()

    assert swept, "worker did not run the post-task sweep"
    session = db.get_upload_session(event["id"], "s-r1")
    assert session is not None and session["state"] == SESSION_COMPLETING
    assert assembled.is_file(), "assembled temp file was removed mid-complete"

    # Startup recovery keeps its existing behaviour: recover the same state
    # only when explicitly running the startup sweep.
    db.set_session_state("s-r1", SESSION_COMPLETING)
    assembled.write_bytes(b"partial assembly")
    sessions.sweep_expired_sessions(db, tmp_path / "data")
    assert db.get_upload_session(event["id"], "s-r1")["state"] == SESSION_OPEN
    assert not assembled.exists()
