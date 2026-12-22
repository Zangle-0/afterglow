# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T13 guards (R1-R10): correctness and performance fixes from the SubQ review."""

from __future__ import annotations

import io
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
import pytest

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


@pytest.fixture(autouse=True)
def _quiesce_import_time_worker():
    """Keep the worker started by importing afterglow.main out of measurements.

    Importing the module creates the default app in the current directory and
    starts its task worker (known review item #5, out of T13 scope). Its 0.5s
    claim poll opens SQLite connections that would randomly inflate the
    connection-counting guards below.
    """
    from afterglow.main import app as module_app

    worker = module_app.state.worker
    worker.stop()
    if worker._thread:
        worker._thread.join(timeout=5)
    yield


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

# -- R4: post-publish sweep must not re-hash variants ----------------------


def _jpeg_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (64, 48), (60, 120, 180)).save(buffer, "JPEG")
    return buffer.getvalue()


def test_r4_publish_sweep_does_not_rehash_variants(monkeypatch, tmp_path):
    from afterglow import pipeline
    from support import upload_bytes

    with _app_client(monkeypatch, tmp_path) as (client, _app):
        api_login(client)
        event_id = api_create_event(client, "Sweep")
        counter = [0]
        original_sha = pipeline._sha256

        def counting(data):
            counter[0] += 1
            return original_sha(data)

        monkeypatch.setattr(pipeline, "_sha256", counting)
        original_sweep = pipeline.sweep_event
        deltas = []

        def spy(*args, **kwargs):
            before = counter[0]
            try:
                return original_sweep(*args, **kwargs)
            finally:
                deltas.append(counter[0] - before)

        monkeypatch.setattr(pipeline, "sweep_event", spy)
        uploaded = upload_bytes(client, event_id, _jpeg_bytes(), filename="sweep.jpg")
        assert uploaded.status_code == 200, uploaded.text
        print(f"[evidence] variant hash calls during publish sweep: {deltas}")
        assert deltas and deltas[-1] == 0


def test_r4_sweep_levels_and_corruption(monkeypatch, tmp_path):
    from afterglow import pipeline
    from support import upload_bytes

    with _app_client(monkeypatch, tmp_path) as (client, app):
        api_login(client)
        event_id = api_create_event(client, "Levels")
        uploaded = upload_bytes(client, event_id, _jpeg_bytes(), filename="levels.jpg")
        assert uploaded.status_code == 200, uploaded.text
        worker = app.state.worker
        worker.stop()
        if worker._thread:
            worker._thread.join(timeout=5)
        db = app.state.db
        upload_dir = app.state.settings.upload_dir
        upload = db.list_uploads(event_id)[0]

        counter = [0]
        original_sha = pipeline._sha256

        def counting(data):
            counter[0] += 1
            return original_sha(data)

        monkeypatch.setattr(pipeline, "_sha256", counting)
        pipeline.sweep_event(db, upload_dir, event_id, fast_variants=True)
        fast_calls = counter[0]
        pipeline.sweep_event(db, upload_dir, event_id)
        full_calls = counter[0] - fast_calls
        print(f"[evidence] sweep hash calls: fast={fast_calls} full={full_calls}")
        assert fast_calls == 0
        assert full_calls > 0

        # Same-size corruption: the fast path trusts the recorded size...
        variant = db.list_variants(upload["id"])[0]
        path = upload_dir / variant["path"]
        payload = path.read_bytes()
        path.write_bytes(b"\x00" * len(payload))
        pipeline.sweep_event(
            db, upload_dir, event_id, defer_video=True, fast_variants=True
        )
        assert not [
            task
            for task in db.list_tasks(upload["id"])
            if task["state"] in ("queued", "running")
        ]
        # ...while the full path still detects it and queues regeneration.
        pipeline.sweep_event(db, upload_dir, event_id, defer_video=True)
        assert any(
            task["state"] == "queued" for task in db.list_tasks(upload["id"])
        )

# -- R5: batch upload serialization ----------------------------------------


@contextmanager
def _count_db_connections(monkeypatch):
    from afterglow.db import Database

    original = Database._connect
    owner = threading.get_ident()
    counter = {"n": 0}

    @contextmanager
    def counting(self):
        # Only count connections opened by the calling thread: background
        # workers left by other tests poll SQLite and would inflate the count.
        if threading.get_ident() == owner:
            counter["n"] += 1
        with original(self) as conn:
            yield conn

    monkeypatch.setattr(Database, "_connect", counting)
    try:
        yield counter
    finally:
        monkeypatch.setattr(Database, "_connect", original)


def _stop_worker(app) -> None:
    worker = app.state.worker
    worker.stop()
    if worker._thread:
        worker._thread.join(timeout=5)


def test_r5_gallery_serialization_query_count_is_constant(monkeypatch, tmp_path):
    from afterglow import api as api_module
    from support import upload_bytes

    with _app_client(monkeypatch, tmp_path) as (client, app):
        api_login(client)
        event_id = api_create_event(client, "Queries")
        for index in range(3):
            upload_bytes(client, event_id, _jpeg_bytes(), filename=f"p{index}.jpg")
        _stop_worker(app)
        db = app.state.db
        rows = db.list_uploads(event_id)
        guest_key = "guest-key-for-counting"
        with _count_db_connections(monkeypatch) as singles:
            for row in rows:
                api_module.serialize_upload(db, row, guest_key=guest_key)
        with _count_db_connections(monkeypatch) as batch:
            api_module.serialize_uploads(db, rows, guest_key=guest_key)
        print(
            "[evidence] serialization DB connections:"
            f" singles={singles['n']} (N={len(rows)}), batch={batch['n']}"
        )
        assert singles["n"] == 2 * len(rows)
        assert batch["n"] == 2


def test_r5_batch_serialization_matches_single(monkeypatch, tmp_path):
    from afterglow import api as api_module
    from afterglow.db import STATUS_PUBLISH_FAILED
    from support import upload_bytes

    with _app_client(monkeypatch, tmp_path) as (client, app):
        api_login(client)
        event_id = api_create_event(client, "Equality")
        upload_bytes(client, event_id, _jpeg_bytes(), filename="a.jpg")
        failed = upload_bytes(
            client, event_id, _jpeg_bytes(), filename="b.jpg"
        ).json()
        _stop_worker(app)
        db = app.state.db
        db.set_upload_status(failed["id"], STATUS_PUBLISH_FAILED)
        task_id = db.create_task(failed["id"], "photo_pipeline")
        with db._connect() as conn:
            conn.execute(
                "UPDATE tasks SET state = 'failed', last_error = ? WHERE id = ?",
                ("image_decode_failed", task_id),
            )
        rows = db.list_uploads(event_id)
        guest_key = "guest-key-for-equality"
        with db._connect() as conn:
            conn.execute(
                "INSERT INTO likes (upload_id, guest_key, created_at)"
                " VALUES (?, ?, ?)",
                (rows[0]["id"], guest_key, "2026-01-01T00:00:00Z"),
            )
            conn.execute(
                "UPDATE uploads SET like_count = 1 WHERE id = ?", (rows[0]["id"],)
            )
        rows = db.list_uploads(event_id)
        for host in (True, False):
            singles = [
                api_module.serialize_upload(
                    db, row, host=host, guest_key=guest_key
                )
                for row in rows
            ]
            batch = api_module.serialize_uploads(
                db, rows, host=host, guest_key=guest_key
            )
            assert batch == singles

# -- R6: incremental received-chunk maintenance ---------------------------


def test_r6_duplicate_put_is_idempotent(monkeypatch, tmp_path):
    with _app_client(monkeypatch, tmp_path) as (client, app):
        api_login(client)
        event_id = api_create_event(client, "Dup")
        init = init_upload(client, event_id, "dup.jpg", 10)
        session_id = init.json()["session_id"]
        assert put_chunk(
            client, event_id, session_id, 0, b"0123456789"
        ).json()["received_chunks"] == [0]
        assert put_chunk(
            client, event_id, session_id, 0, b"0123456789"
        ).json()["received_chunks"] == [0]
        session = app.state.db.get_upload_session(event_id, session_id)
        print(f"[evidence] received_bytes after duplicate PUT: {session['received_bytes']}")
        assert session["received_bytes"] == 10


def test_r6_incremental_scan_and_restart_rebuild(monkeypatch, tmp_path):
    with _app_client(monkeypatch, tmp_path) as (client, app):
        api_login(client)
        event_id = api_create_event(client, "Incremental")
        chunk_size = 256 * 1024
        payloads = [b"a" * chunk_size, b"b" * chunk_size, b"c" * chunk_size]
        init = init_upload(
            client, event_id, "big.jpg", sum(len(p) for p in payloads)
        )
        session_id = init.json()["session_id"]
        assert init.json()["chunk_size"] == chunk_size
        scans = [0]
        original = sessions.received_chunks

        def counting(*args, **kwargs):
            scans[0] += 1
            return original(*args, **kwargs)

        monkeypatch.setattr(sessions, "received_chunks", counting)
        received = set()
        for index in (2, 0, 1):
            response = put_chunk(
                client, event_id, session_id, index, payloads[index]
            )
            assert response.status_code == 200, response.text
            received.add(index)
            assert response.json()["received_chunks"] == sorted(received)
            session = app.state.db.get_upload_session(event_id, session_id)
            assert session["received_bytes"] == sum(
                len(payloads[i]) for i in received
            )
        print(f"[evidence] directory scans for 3 chunk PUTs: {scans[0]}")
        assert scans[0] == 1

    # New app process: the in-memory state starts empty and is rebuilt from
    # the chunk files on first access, then stays incremental.
    fresh = create_app(Settings())
    with TestClient(fresh) as client2:
        response = put_chunk(client2, event_id, session_id, 0, payloads[0])
        assert response.status_code == 200, response.text
        assert response.json()["received_chunks"] == [0, 1, 2]
        session = fresh.state.db.get_upload_session(event_id, session_id)
        print(
            "[evidence] scans after restart + one PUT:"
            f" {scans[0]}, received_bytes={session['received_bytes']}"
        )
        assert scans[0] == 2
        assert session["received_bytes"] == sum(len(p) for p in payloads)

# -- R7: theme music ETag must not hash the whole file ---------------------


def test_r7_theme_music_etag_uses_stat_not_content(monkeypatch, tmp_path):
    import os

    with _app_client(monkeypatch, tmp_path) as (client, app):
        api_login(client)
        event_id = api_create_event(client, "Music")
        music_dir = app.state.settings.upload_dir / "theme-music"
        music_dir.mkdir(parents=True, exist_ok=True)
        path = music_dir / "afterglow-test.mp3"
        path.write_bytes(b"ID3" + b"\x00" * 32)
        app.state.db.upsert_theme_music(
            theme="afterglow",
            stored_name=path.name,
            original_name="t.mp3",
            size_bytes=path.stat().st_size,
            duration_sec=1.0,
        )
        original = Path.read_bytes
        reads = [0]

        def counting(self):
            if self == path:
                reads[0] += 1
            return original(self)

        monkeypatch.setattr(Path, "read_bytes", counting)
        first = client.get(f"/api/v1/events/{event_id}/theme-music")
        assert first.status_code == 200, first.text
        etag = first.headers["etag"]
        print(f"[evidence] theme music content reads: {reads[0]}, etag={etag}")
        assert reads[0] == 0
        second = client.get(
            f"/api/v1/events/{event_id}/theme-music",
            headers={"If-None-Match": etag},
        )
        assert second.status_code == 304
        assert second.headers["etag"] == etag
        path.write_bytes(b"ID3" + b"\x00" * 64)
        changed = client.get(f"/api/v1/events/{event_id}/theme-music")
        assert changed.status_code == 200
        assert changed.headers["etag"] != etag
        etag2 = changed.headers["etag"]
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
        touched = client.get(f"/api/v1/events/{event_id}/theme-music")
        assert touched.headers["etag"] != etag2

# -- R8: documentation and Compose consistency ----------------------------


def test_r8_compose_forwards_configuration_defaults(monkeypatch, tmp_path):
    for name in (
        "TRUSTED_PROXY_CIDRS",
        "COOKIE_SECURE",
        "ADMIN_SESSION_DAYS",
        "MAX_OPEN_SESSIONS_PER_EVENT",
        "MAX_INFLIGHT_MB_PER_EVENT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    settings = Settings()
    expected = {
        "TRUSTED_PROXY_CIDRS": "",
        "COOKIE_SECURE": settings.cookie_secure,
        "ADMIN_SESSION_DAYS": str(settings.admin_session_days),
        "MAX_OPEN_SESSIONS_PER_EVENT": str(settings.max_open_sessions_per_event),
        "MAX_INFLIGHT_MB_PER_EVENT": str(
            settings.max_inflight_bytes // (1024 * 1024)
        ),
    }
    assert expected == {
        "TRUSTED_PROXY_CIDRS": "",
        "COOKIE_SECURE": "auto",
        "ADMIN_SESSION_DAYS": "30",
        "MAX_OPEN_SESSIONS_PER_EVENT": "32",
        "MAX_INFLIGHT_MB_PER_EVENT": "2048",
    }
    for compose in ("docker-compose.yml", "docker-compose.hub.yml"):
        text = Path(compose).read_text(encoding="utf-8")
        for name, default in expected.items():
            assert f'{name}: "${{{name}:-{default}}}"' in text, (compose, name)


def test_r8_docs_match_code_and_are_not_duplicated():
    chunk_kb = sessions.CHUNK_SIZE // 1024
    readme = Path("README.md").read_text(encoding="utf-8")
    assert f"- **Resumable uploads** — {chunk_kb} KB chunks" in readme
    assert "AFTERGLOW_UID:-10001" in readme
    readme_zh = Path("README.zh-CN.md").read_text(encoding="utf-8")
    assert f"{chunk_kb} KB 分片" in readme_zh
    assert "AFTERGLOW_UID:-10001" in readme_zh
    overview = Path("assets/dockerhub-overview.md").read_text(encoding="utf-8")
    assert f"resumable {chunk_kb} KB" in overview
    deployment = Path("DEPLOYMENT.md").read_text(encoding="utf-8")
    assert deployment.count("## Configuration") == 1
    assert "setup-qemu-action" not in deployment

# -- R9: hashed assets are cached immutably --------------------------------


def test_r9_assets_are_cached_immutably(monkeypatch, tmp_path):
    with _app_client(monkeypatch, tmp_path) as (client, _app):
        assets = Path("afterglow/static/assets")
        sample = sorted(assets.glob("*.js"))[0]
        response = client.get(f"/assets/{sample.name}")
        assert response.status_code == 200
        cache = response.headers.get("cache-control")
        print(f"[evidence] {sample.name}: Cache-Control={cache}")
        assert cache == "public, max-age=31536000, immutable"
        cached = client.get(
            f"/assets/{sample.name}",
            headers={"If-None-Match": response.headers["etag"]},
        )
        assert cached.status_code == 304
        assert (
            cached.headers.get("cache-control")
            == "public, max-age=31536000, immutable"
        )
        admin = client.get("/admin")
        assert "immutable" not in (admin.headers.get("cache-control") or "")

# -- R10: ZIP entry names are extraction-safe -----------------------------


def test_r10_zip_entry_names_are_windows_safe(monkeypatch, tmp_path):
    import zipfile

    from afterglow import api as api_module
    from support import upload_bytes

    with _app_client(monkeypatch, tmp_path) as (client, _app):
        api_login(client)
        event_id = api_create_event(client, "Zip")
        bad = 'a<b>c:d"e|f?g*h.jpg'
        long_name = "L" * 300 + ".jpg"
        upload_bytes(client, event_id, _jpeg_bytes(), filename=bad)
        upload_bytes(client, event_id, _jpeg_bytes(), filename=long_name)
        upload_bytes(client, event_id, _jpeg_bytes(), filename="IMG_0001.jpg")
        response = client.get(f"/api/v1/admin/events/{event_id}/export.zip")
        assert response.status_code == 200, response.text
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        names = archive.namelist()
        print(f"[evidence] zip entries: {names}")
        for entry in names:
            for part in entry.split("/"):
                assert not set(part) & set('<>:"|?*'), entry
                assert not any(ord(ch) < 32 for ch in part), entry
                assert part == part.strip(" ."), entry
        components = [entry.split("/")[-1].split("_", 1)[1] for entry in names]
        assert all(
            len(component) <= api_module.ZIP_COMPONENT_MAX
            for component in components
        ), components
        assert any(entry.endswith("_IMG_0001.jpg") for entry in names)
        assert any(component.endswith(".jpg") for component in components)

# -- R11: chunk assembly must not block the event loop ---------------------


def test_r11_assembly_does_not_block_event_loop(monkeypatch, tmp_path):
    with _app_client(monkeypatch, tmp_path) as (client, _app):
        api_login(client)
        event_id = api_create_event(client, "Assembly")
        payload = _jpeg_bytes()
        init = init_upload(client, event_id, "asm.jpg", len(payload))
        session_id = init.json()["session_id"]
        assert put_chunk(client, event_id, session_id, 0, payload).status_code == 200

        started = threading.Event()
        original_chunk_path = sessions.chunk_path
        slept = [False]

        def slow_chunk_path(*args, **kwargs):
            if not slept[0]:
                slept[0] = True
                started.set()
                time.sleep(0.5)
            return original_chunk_path(*args, **kwargs)

        monkeypatch.setattr(sessions, "chunk_path", slow_chunk_path)
        client.get("/healthz")  # warm the health probe before measuring
        result = {}

        def post_complete():
            result["response"] = complete_upload(client, event_id, session_id)

        thread = threading.Thread(target=post_complete)
        thread.start()
        try:
            assert started.wait(5), "chunk assembly did not start"
            begin = time.monotonic()
            health = client.get("/healthz")
            elapsed = time.monotonic() - begin
        finally:
            thread.join(timeout=10)
        assert health.status_code == 200
        print(f"[evidence] /healthz during chunk assembly: {elapsed:.3f}s")
        assert elapsed < 0.3, (
            f"/healthz took {elapsed:.3f}s while chunks were assembled"
        )
        assert result["response"].status_code == 201, result["response"].text
