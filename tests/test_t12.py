# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T12 hardening and hygiene checks (R7-R14)."""

from __future__ import annotations

import io
import sqlite3
import threading
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from afterglow import api as api_module
from afterglow import sessions
from afterglow import storage as storage_module
from afterglow.api import RateLimiter
from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app
from support import api_login, complete_upload, init_upload, put_chunk, upload_bytes


def test_r7_sqlite_wal_and_busy_timeout(tmp_path: Path):
    db = Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")
    with db._connect() as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        timeout_ms = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    assert str(mode).lower() == "wal"
    assert int(timeout_ms) == 30000


def test_r7_sqlite_connection_closed_after_use(tmp_path: Path):
    db = Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")
    with db._connect() as conn:
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_r7_concurrent_writes_no_locked_error(tmp_path: Path):
    db = Database(tmp_path / "config" / "afterglow.db", tmp_path / "data")
    event = db.create_event("ev-wal", "WAL Test", None)
    assert event["id"] == "ev-wal"
    errors: list[Exception] = []
    threads = []

    def worker(idx: int) -> None:
        try:
            for n in range(15):
                db.add_message("ev-wal", f"Guest{idx}", f"msg-{idx}-{n}")
        except Exception as exc:  # pragma: no cover - surfaced by assertion
            errors.append(exc)

    for i in range(6):
        t = threading.Thread(target=worker, args=(i,))
        t.start()
        threads.append(t)
    for t in threads:
        t.join(timeout=20)
    assert not errors, errors
    assert db.count_messages("ev-wal") == 90


def _make_settings(monkeypatch, root: Path, *, admin_password: str = "test-admin-password") -> Settings:
    if admin_password:
        monkeypatch.setenv("ADMIN_PASSWORD", admin_password)
    else:
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setenv("CONFIG_DIR", str(root / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(root / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    return Settings()


def _jpeg_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (60, 120, 180)).save(buf, "JPEG")
    return buf.getvalue()


def test_r8_security_headers_on_spa_api_and_media(monkeypatch, tmp_path: Path):
    settings = _make_settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    try:
        api_login(client)
        created = client.post("/api/v1/admin/events", json={"name": "Headers"})
        assert created.status_code == 201, created.text
        event_id = created.json()["id"]
        uploaded = upload_bytes(
            client, event_id, _jpeg_bytes(), filename="h.jpg", nickname="Alex"
        )
        assert uploaded.status_code == 200, uploaded.text
        media_url = uploaded.json()["media"]["thumb"]

        for path in ("/healthz", f"/e/{event_id}", f"/e/{event_id}/screen", media_url):
            resp = client.get(path)
            assert resp.status_code == 200, (path, resp.status_code)
            assert resp.headers.get("referrer-policy") == "no-referrer", path
            assert resp.headers.get("x-frame-options") == "DENY", path
            assert resp.headers.get("x-content-type-options") == "nosniff", path
            csp = resp.headers.get("content-security-policy", "")
            assert "frame-ancestors 'none'" in csp, (path, csp)
            assert "base-uri 'self'" in csp, (path, csp)
            assert "default-src 'self'" in csp, (path, csp)
            assert "img-src 'self' data: blob:" in csp, (path, csp)
            assert "media-src 'self' blob:" in csp, (path, csp)
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_r9_guest_like_toggle_works_without_admin_password(monkeypatch, tmp_path: Path):
    # Create an event using a DB directly (admin routes return 503 without password).
    settings = _make_settings(monkeypatch, tmp_path, admin_password="")
    app = create_app(settings)
    client = TestClient(app)
    try:
        ev = app.state.db.create_event("ev-no-admin", "No Admin", None)
        uploaded = upload_bytes(
            client, ev["id"], _jpeg_bytes(), filename="like.jpg", nickname="Guest"
        )
        assert uploaded.status_code == 200, uploaded.text
        upload_id = uploaded.json()["id"]

        first = client.post(f"/api/v1/events/{ev['id']}/uploads/{upload_id}/like")
        assert first.status_code == 200, first.text
        assert first.json() == {"liked": True, "like_count": 1}

        second = client.post(f"/api/v1/events/{ev['id']}/uploads/{upload_id}/like")
        assert second.status_code == 200, second.text
        assert second.json() == {"liked": False, "like_count": 0}
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_r9_guest_secret_persists_across_admin_password_change(monkeypatch, tmp_path: Path):
    settings1 = _make_settings(monkeypatch, tmp_path, admin_password="first-password")
    app1 = create_app(settings1)
    client1 = TestClient(app1)
    try:
        api_login(client1, "first-password")
        event_id = client1.post("/api/v1/admin/events", json={"name": "Persist"}).json()["id"]
        uploaded = upload_bytes(
            client1, event_id, _jpeg_bytes(), filename="p.jpg", nickname="Guest"
        )
        upload_id = uploaded.json()["id"]
        guest_resp = client1.post(f"/api/v1/events/{event_id}/uploads/{upload_id}/like")
        assert guest_resp.json() == {"liked": True, "like_count": 1}
        guest_cookie_name = f"pa_guest_{event_id}"
        guest_cookie_val = client1.cookies.get(guest_cookie_name)
        assert guest_cookie_val
        secret_file = tmp_path / "config" / ".guest_cookie_secret"
        assert secret_file.is_file()
    finally:
        app1.state.worker.stop()
        if getattr(app1.state.worker, "_thread", None):
            app1.state.worker._thread.join(timeout=5)

    settings2 = _make_settings(monkeypatch, tmp_path, admin_password="second-password")
    app2 = create_app(settings2)
    client2 = TestClient(app2)
    client2.cookies.set(guest_cookie_name, guest_cookie_val)
    try:
        unlike = client2.post(f"/api/v1/events/{event_id}/uploads/{upload_id}/like")
        assert unlike.status_code == 200, unlike.text
        assert unlike.json() == {"liked": False, "like_count": 0}
    finally:
        app2.state.worker.stop()
        if getattr(app2.state.worker, "_thread", None):
            app2.state.worker._thread.join(timeout=5)


def test_r11_upload_init_per_ip_limit_isolation_and_release(monkeypatch, tmp_path: Path):
    settings = _make_settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    try:
        api_login(client)
        event_id = client.post("/api/v1/admin/events", json={"name": "IP Cap"}).json()["id"]
        payload = _jpeg_bytes()

        ip_a = TestClient(app, client=("198.51.100.10", 50000))
        ip_b = TestClient(app, client=("198.51.100.20", 50000))
        session_ids = []
        for idx in range(8):
            r = init_upload(ip_a, event_id, f"a{idx}.jpg", len(payload), "A")
            assert r.status_code == 201, (idx, r.text)
            session_ids.append(r.json()["session_id"])

        blocked = init_upload(ip_a, event_id, "a8.jpg", len(payload), "A")
        assert blocked.status_code == 429, blocked.text
        assert blocked.json()["error"]["code"] == "too_many_uploads"

        # A different IP is unaffected.
        other = init_upload(ip_b, event_id, "b0.jpg", len(payload), "B")
        assert other.status_code == 201, other.text

        # Completing one session frees a slot for ip_a.
        sid = session_ids[0]
        assert put_chunk(ip_a, event_id, sid, 0, payload).status_code == 200
        comp = complete_upload(ip_a, event_id, sid)
        assert comp.status_code == 201, comp.text

        reopened = init_upload(ip_a, event_id, "a9.jpg", len(payload), "A")
        assert reopened.status_code == 201, reopened.text
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_r11_upload_init_rate_limit(monkeypatch, tmp_path: Path):
    settings = _make_settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    try:
        api_login(client)
        event_id = client.post("/api/v1/admin/events", json={"name": "Init RL"}).json()["id"]
        c = TestClient(app, client=("198.51.100.30", 50000))
        for _ in range(60):
            assert app.state.rate_limiter.allow("upload_init:198.51.100.30", 60)
        resp = init_upload(c, event_id, "rl.jpg", 10, "Guest")
        assert resp.status_code == 429, resp.text
        assert resp.json()["error"]["code"] == "rate_limited"
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def _make_small_mp4(path: Path) -> bytes:
    import subprocess

    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=160x120:rate=10:duration=1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return path.read_bytes()


def test_r12_zip_export_is_stored_and_byte_identical(monkeypatch, tmp_path: Path):
    settings = _make_settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    try:
        api_login(client)
        created = client.post("/api/v1/admin/events", json={"name": "Zip Stored"})
        assert created.status_code == 201, created.text
        event_id = created.json()["id"]
        jpeg = _jpeg_bytes()
        mp4 = _make_small_mp4(tmp_path / "clip.mp4")
        j = upload_bytes(client, event_id, jpeg, filename="photo.jpg", nickname="Alex")
        assert j.status_code == 200, j.text
        v = upload_bytes(client, event_id, mp4, filename="clip.mp4", nickname="Alex")
        assert v.status_code == 200, v.text

        resp = client.get(f"/api/v1/admin/events/{event_id}/export.zip")
        assert resp.status_code == 200, resp.text[:300]
        archive = zipfile.ZipFile(io.BytesIO(resp.content))
        infos = archive.infolist()
        assert len(infos) == 2
        assert all(info.compress_type == zipfile.ZIP_STORED for info in infos)
        assert archive.testzip() is None
        by_name = {info.filename: info for info in infos}
        jpg_name = next(name for name in by_name if name.endswith("_photo.jpg"))
        mp4_name = next(name for name in by_name if name.endswith("_clip.mp4"))
        assert archive.read(jpg_name) == jpeg
        assert archive.read(mp4_name) == mp4
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_r13_rate_limiter_evicts_expired_keys():
    limiter = RateLimiter(window_s=60.0)
    assert limiter.allow("old", 1, now=100.0)
    assert limiter.allow("keep", 1, now=155.0)
    assert "old" in limiter._hits
    assert limiter.allow("probe", 1, now=211.0)
    assert "old" not in limiter._hits
    assert "keep" in limiter._hits
    assert "probe" in limiter._hits
    # Window behaviour is unchanged.
    assert limiter.allow("limit", 1, now=300.0)
    assert not limiter.allow("limit", 1, now=320.0)
    assert limiter.allow("limit", 1, now=361.0)


def test_r13_storage_cache_lock_computes_once_for_stale_cache(monkeypatch, tmp_path: Path):
    settings = _make_settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    try:
        api_login(client)
        admin_cookie = client.cookies.get("pa_admin")
        assert admin_cookie
        clock = [1000.0]
        monkeypatch.setattr(
            api_module,
            "time",
            SimpleNamespace(monotonic=lambda: clock[0]),
        )
        first = client.get("/api/v1/admin/storage")
        assert first.status_code == 200, first.text

        calls: list[int] = []
        calls_lock = threading.Lock()
        real_time_sleep = time.sleep

        def slow_compute(db, settings_arg):
            with calls_lock:
                calls.append(1)
            real_time_sleep(0.12)
            return {"calls": len(calls), "generated_at": "stale-refresh"}

        monkeypatch.setattr(storage_module, "compute_storage", slow_compute)
        clock[0] += 61.0  # cache entry is now stale
        worker_count = 8
        barrier = threading.Barrier(worker_count)
        statuses: list[int] = []
        payloads: list[dict] = []
        errors: list[Exception] = []

        def worker() -> None:
            try:
                thread_client = TestClient(app)
                thread_client.cookies.set("pa_admin", admin_cookie)
                barrier.wait(timeout=10)
                resp = thread_client.get("/api/v1/admin/storage")
                statuses.append(resp.status_code)
                payloads.append(resp.json())
            except Exception as exc:  # pragma: no cover - surfaced below
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(worker_count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert not errors, errors
        assert statuses == [200] * worker_count
        assert len(calls) == 1, f"compute_storage ran {len(calls)} times"
        assert all(payload == payloads[0] for payload in payloads)
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_r14_uploads_composite_indexes_explain_and_migration(tmp_path: Path):
    db_path = tmp_path / "config" / "afterglow.db"
    data_dir = tmp_path / "data"
    db = Database(db_path, data_dir)
    expected = {
        "idx_uploads_event_ready",
        "idx_uploads_event_likes",
        "idx_uploads_event_featured",
    }
    with db._connect() as conn:
        names = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='uploads'"
            ).fetchall()
        }
        assert expected <= names
        # Column order and DESC flags match the actual sort clauses.
        xinfo = lambda index: [
            (row["name"], row["desc"])
            for row in conn.execute(f"PRAGMA index_xinfo({index})").fetchall()
            if row["cid"] >= 0
        ]
        assert xinfo("idx_uploads_event_ready") == [
            ("event_id", 0), ("ready_at", 0), ("id", 0)
        ]
        assert xinfo("idx_uploads_event_likes") == [
            ("event_id", 0), ("like_count", 1), ("id", 1)
        ]
        assert xinfo("idx_uploads_event_featured") == [
            ("event_id", 0), ("featured", 1), ("id", 1)
        ]

        # One EXPLAIN shape per actual query order; none may need a temp B-tree.
        shapes = [
            (
                "idx_uploads_event_ready",
                "SELECT * FROM uploads WHERE event_id = ? AND status = ?"
                " AND ready_at IS NOT NULL"
                " AND (ready_at > ? OR (ready_at = ? AND id > ?))"
                " ORDER BY ready_at ASC, id ASC LIMIT 101",
                ("ev", "active", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z", 0),
            ),
            (
                "idx_uploads_event_ready",
                "SELECT ready_at, id FROM uploads WHERE event_id = ? AND status = ?"
                " AND ready_at IS NOT NULL ORDER BY ready_at DESC, id DESC LIMIT 1",
                ("ev", "active"),
            ),
            (
                "idx_uploads_event_likes",
                "SELECT * FROM uploads WHERE event_id = ? AND status = ?"
                " AND task_state = ? ORDER BY like_count DESC, id DESC LIMIT 101",
                ("ev", "active", "done"),
            ),
            (
                "idx_uploads_event_featured",
                "SELECT * FROM uploads WHERE event_id = ? AND status = ?"
                " AND task_state = ? ORDER BY featured DESC, id DESC LIMIT 101",
                ("ev", "active", "done"),
            ),
        ]
        for index_name, sql, params in shapes:
            details = [
                row["detail"]
                for row in conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
            ]
            assert any(index_name in detail for detail in details), details
            assert not any("TEMP B-TREE" in detail for detail in details), details

        # Existing databases get the missing indexes on the next startup, idempotently.
        conn.execute("DROP INDEX idx_uploads_event_ready")
    Database(db_path, data_dir)
    Database(db_path, data_dir)
    with Database(db_path, data_dir)._connect() as conn:
        recreated = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='uploads'"
            ).fetchall()
        }
        assert expected <= recreated
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM sqlite_master WHERE type='index'"
            " AND name='idx_uploads_event_ready'"
        ).fetchone()["n"]
        assert count == 1


def test_r15_screen_message_polling_schedule_and_backoff():
    root = Path(__file__).resolve().parent.parent
    src = (root / "frontend" / "src" / "pages" / "ScreenPage.jsx").read_text(
        encoding="utf-8"
    )
    assert "MESSAGE_POLL_MS = 3000" in src
    assert "MESSAGE_RECONCILE_MS = 21000" in src
    assert "MESSAGE_BACKOFF_MAX_MS = 30000" in src
    assert "guestGetMessagesSince(eventId, since)" in src
    assert "reconcileDue ? guestGetAllMessages(eventId) : Promise.resolve(null)" in src
    assert "const reconcileDue = Date.now() - lastReconcile >= MESSAGE_RECONCILE_MS;" in src
    assert "setTimeout(pollMessages" in src
    assert "Math.min(MESSAGE_POLL_MS * 2 ** failures, MESSAGE_BACKOFF_MAX_MS)" in src
    assert 'window.addEventListener("online", onOnline)' in src
    assert "lastReconcile = Date.now()" in src


def test_t12_partial_sweep_rechecks_new_sessions(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    db = Database(tmp_path / "config" / "afterglow.db", data_dir)
    event = db.create_event("ev-sweep", "Sweep", None)
    session_id = sessions.new_session_id()
    db.create_upload_session(
        session_id=session_id,
        event_id=event["id"],
        guest_name="Guest",
        filename="race.jpg",
        total_size=10,
        chunk_size=sessions.CHUNK_SIZE,
        expires_at=sessions.new_expiry(),
    )
    sessions.write_chunk(
        data_dir, event["id"], session_id, 0, b"0123456789", db=db
    )
    partial = sessions.partial_dir(data_dir, event["id"], session_id, db=db)
    assert (partial / "0.part").is_file()
    # Simulate the stale active_ids snapshot: the session was created after
    # sweep listed active sessions but before its chunk directory was scanned.
    monkeypatch.setattr(db, "list_sessions", lambda *args, **kwargs: [])
    result = sessions.sweep_expired_sessions(db, data_dir)
    assert result["expired"] == 0
    assert (partial / "0.part").is_file()
