# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T13 guards (R1-R10): correctness and performance fixes from the SubQ review."""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient

from afterglow import sessions
from afterglow.config import Settings
from afterglow.db import SESSION_COMPLETING, SESSION_OPEN, Database
from afterglow.main import create_app
from afterglow.tasks import TaskWorker
from support import (
    api_create_event,
    api_login,
    complete_upload,
    init_upload,
    put_chunk,
)


def _db(tmp_path: Path) -> Database:
    return Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")


@contextmanager
def _app_client(monkeypatch, tmp_path: Path, *, admin_password="test-admin-password"):
    if admin_password is None:
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("ADMIN_PASSWORD", admin_password)
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    settings = Settings()
    app = create_app(settings)
    with TestClient(app) as client:
        yield client, app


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

# -- R2: synchronous media probes must not block the event loop ------------


def test_r2_video_validation_does_not_block_event_loop(monkeypatch, tmp_path):
    with _app_client(monkeypatch, tmp_path) as (client, _app):
        api_login(client)
        event_id = api_create_event(client, "Concurrency")
        fake_video = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 8
        init = init_upload(client, event_id, "clip.mp4", len(fake_video))
        assert init.status_code == 201, init.text
        session_id = init.json()["session_id"]
        assert put_chunk(client, event_id, session_id, 0, fake_video).status_code == 200

        started = threading.Event()

        def slow_validate(path):
            started.set()
            time.sleep(0.5)
            return {}

        monkeypatch.setattr("afterglow.api.validate_video_file", slow_validate)
        client.get("/healthz")  # warm the health probe before measuring
        result = {}

        def post_complete():
            result["response"] = complete_upload(client, event_id, session_id)

        thread = threading.Thread(target=post_complete)
        thread.start()
        try:
            assert started.wait(5), "video validation did not start"
            begin = time.monotonic()
            health = client.get("/healthz")
            elapsed = time.monotonic() - begin
        finally:
            thread.join(timeout=10)
        assert health.status_code == 200
        print(f"[evidence] /healthz during video validation: {elapsed:.3f}s")
        assert elapsed < 0.3, (
            f"/healthz took {elapsed:.3f}s while complete was validating video"
        )
        assert result["response"].status_code == 201, result["response"].text


def test_r2_theme_music_probe_does_not_block_event_loop(monkeypatch, tmp_path):
    with _app_client(monkeypatch, tmp_path) as (client, _app):
        api_login(client)
        started = threading.Event()

        def slow_probe(path):
            started.set()
            time.sleep(0.5)
            return {"duration_s": 1.0, "codec": "mp3"}

        monkeypatch.setattr("afterglow.video.probe_audio", slow_probe)
        client.get("/healthz")  # warm the health probe before measuring
        result = {}

        def post_music():
            result["response"] = client.post(
                "/api/v1/admin/theme-music/afterglow",
                files={"file": ("t.mp3", b"ID3" + b"\x00" * 64, "audio/mpeg")},
            )

        thread = threading.Thread(target=post_music)
        thread.start()
        try:
            assert started.wait(5), "audio probe did not start"
            begin = time.monotonic()
            health = client.get("/healthz")
            elapsed = time.monotonic() - begin
        finally:
            thread.join(timeout=10)
        assert health.status_code == 200
        print(f"[evidence] /healthz during theme music probe: {elapsed:.3f}s")
        assert elapsed < 0.3, (
            f"/healthz took {elapsed:.3f}s while theme music was being probed"
        )
        assert result["response"].status_code == 201, result["response"].text

# -- R3: passcode events unlock without ADMIN_PASSWORD ---------------------


def _locked_event(app, passcode: str = "secret-pass") -> str:
    from afterglow import security

    event = app.state.db.create_event(
        security.new_event_id(), "Locked", security.hash_passcode(passcode)
    )
    return event["id"]


def test_r3_passcode_event_unlocks_without_admin_password(monkeypatch, tmp_path):
    with _app_client(monkeypatch, tmp_path, admin_password=None) as (client, app):
        event_id = _locked_event(app)
        unlock = client.post(
            f"/api/v1/events/{event_id}/unlock", json={"passcode": "secret-pass"}
        )
        assert unlock.status_code == 204, unlock.text
        gallery = client.get(f"/api/v1/events/{event_id}/gallery")
        print(f"[evidence] gallery after unlock without ADMIN_PASSWORD: {gallery.status_code}")
        assert gallery.status_code == 200, gallery.text


def test_r3_passcode_event_unlock_regression_with_admin_password(monkeypatch, tmp_path):
    with _app_client(monkeypatch, tmp_path) as (client, app):
        event_id = _locked_event(app)
        unlock = client.post(
            f"/api/v1/events/{event_id}/unlock", json={"passcode": "secret-pass"}
        )
        assert unlock.status_code == 204, unlock.text
        assert client.get(f"/api/v1/events/{event_id}/gallery").status_code == 200
