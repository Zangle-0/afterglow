# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T8 hardening tests: H-1 through H-6."""

from __future__ import annotations

import io
import ipaddress
import os
import sqlite3
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from afterglow import sessions
from afterglow.config import ConfigurationError, Settings
from afterglow.db import Database
from afterglow.main import create_app
from support import upload_bytes


def _settings(monkeypatch, tmp_path, **env_values):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    for key, value in env_values.items():
        monkeypatch.setenv(key, value)
    return Settings()


def test_h1_invalid_trusted_proxy_cidr_fails_at_startup(monkeypatch, tmp_path):
    with pytest.raises(ConfigurationError) as exc:
        _settings(monkeypatch, tmp_path, TRUSTED_PROXY_CIDRS="not-a-cidr")
    assert "TRUSTED_PROXY_CIDRS" in str(exc.value)
    assert "not-a-cidr" in str(exc.value)


def test_h1_untrusted_peer_cannot_spoof_xff_rate_bucket(monkeypatch, tmp_path):
    monkeypatch.setenv("TRUSTED_PROXY_CIDRS", "")
    settings = _settings(monkeypatch, tmp_path, TRUSTED_PROXY_CIDRS="")
    app = create_app(settings)
    admin = TestClient(app, client=("198.51.100.30", 5000))
    assert (
        admin.post(
            "/api/v1/admin/login",
            json={"password": "test-admin-password"},
        ).status_code
        == 204
    )
    event = admin.post(
        "/api/v1/admin/events",
        json={"name": "Proxy Boundary", "passcode": "secret"},
    ).json()
    event_id = event["id"]
    guest = TestClient(app, client=("198.51.100.31", 5000))
    for index in range(10):
        resp = guest.post(
            f"/api/v1/events/{event_id}/unlock",
            json={"passcode": "wrong"},
            headers={"X-Forwarded-For": f"203.0.113.{index + 1}"},
        )
        assert resp.status_code == 401
    eleventh = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.200"},
    )
    assert eleventh.status_code == 429
    assert eleventh.json()["error"]["code"] == "rate_limited"


def test_h1_trusted_peer_uses_xff_first_hop(monkeypatch, tmp_path):
    settings = _settings(
        monkeypatch, tmp_path, TRUSTED_PROXY_CIDRS="198.51.100.0/24"
    )
    assert settings.trusted_proxy_cidrs == (
        ipaddress.ip_network("198.51.100.0/24"),
    )
    app = create_app(settings)
    admin = TestClient(app, client=("198.51.100.40", 5000))
    assert (
        admin.post(
            "/api/v1/admin/login",
            json={"password": "test-admin-password"},
        ).status_code
        == 204
    )
    event = admin.post(
        "/api/v1/admin/events",
        json={"name": "Trusted Proxy", "passcode": "secret"},
    ).json()
    event_id = event["id"]
    guest = TestClient(app, client=("198.51.100.41", 5000))
    for _ in range(10):
        resp = guest.post(
            f"/api/v1/events/{event_id}/unlock",
            json={"passcode": "wrong"},
            headers={"X-Forwarded-For": "203.0.113.50, 198.51.100.41"},
        )
        assert resp.status_code == 401
    other_hop = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.51, 198.51.100.41"},
    )
    assert other_hop.status_code == 401
    exhausted = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.50"},
    )
    assert exhausted.status_code == 429


def test_h2_cookie_v2_expiry_tamper_and_legacy_v1_rejected():
    from afterglow import security

    value = security.admin_cookie_value("pw", expires_at=2000)
    assert value.startswith("v2.2000.")
    assert security.is_admin_cookie("pw", value, now=1999) is True
    assert security.is_admin_cookie("pw", value, now=2000) is False
    parts = value.split(".")
    tampered = f"{parts[0]}.9999.{parts[2]}"
    assert security.is_admin_cookie("pw", tampered, now=1999) is False
    legacy_admin = security._sign("pw", "afterglow-admin-v1")
    assert security.is_admin_cookie("pw", legacy_admin, now=1) is False

    event_value = security.event_cookie_value(
        "pw", "event-id", "hash", expires_at=2000
    )
    assert event_value.startswith("v2.2000.")
    assert security.is_event_cookie(
        "pw", "event-id", "hash", event_value, now=1999
    ) is True
    assert security.is_event_cookie(
        "pw", "event-id", "hash", event_value, now=2000
    ) is False
    assert security.is_event_cookie(
        "pw", "event-id", "hash", tampered, now=1999
    ) is False
    legacy_event = security._sign(
        "pw", "afterglow-event-v1:event-id:hash"
    )
    assert security.is_event_cookie(
        "pw", "event-id", "hash", legacy_event, now=1
    ) is False


def test_h2_cookie_secure_auto_and_max_age(monkeypatch, tmp_path):
    https = _settings(
        monkeypatch,
        tmp_path / "https",
        PUBLIC_BASE_URL="https://afterglow.example",
        COOKIE_SECURE="auto",
    )
    assert https.cookie_secure_enabled is True
    app = create_app(https)
    client = TestClient(app, base_url="https://testserver")
    login = client.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    )
    assert login.status_code == 204
    header = login.headers["set-cookie"].lower()
    assert "secure" in header
    assert "max-age=2592000" in header
    assert "httponly" in header and "samesite=lax" in header
    event = client.post(
        "/api/v1/admin/events",
        json={"name": "Cookie Secure", "passcode": "secret"},
    ).json()
    guest = TestClient(app, base_url="https://testserver")
    unlock = guest.post(
        f"/api/v1/events/{event['id']}/unlock",
        json={"passcode": "secret"},
    )
    assert unlock.status_code == 204
    guest_header = unlock.headers["set-cookie"].lower()
    assert "secure" in guest_header
    assert "max-age=2592000" in guest_header

    http = _settings(
        monkeypatch,
        tmp_path / "http",
        PUBLIC_BASE_URL="http://192.168.1.10:8000",
        COOKIE_SECURE="auto",
    )
    assert http.cookie_secure_enabled is False
    http_client = TestClient(create_app(http))
    plain_login = http_client.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    )
    assert "secure" not in plain_login.headers["set-cookie"].lower()

    forced_on = _settings(
        monkeypatch,
        tmp_path / "forced",
        PUBLIC_BASE_URL="http://192.168.1.10:8000",
        COOKIE_SECURE="true",
    )
    assert forced_on.cookie_secure_enabled is True
    forced_client = TestClient(create_app(forced_on), base_url="https://testserver")
    forced_login = forced_client.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    )
    assert "secure" in forced_login.headers["set-cookie"].lower()

    forced_off = _settings(
        monkeypatch,
        tmp_path / "off",
        PUBLIC_BASE_URL="https://afterglow.example",
        COOKIE_SECURE="false",
    )
    assert forced_off.cookie_secure_enabled is False
    off_client = TestClient(create_app(forced_off))
    off_login = off_client.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    )
    assert "secure" not in off_login.headers["set-cookie"].lower()


def _client_and_event(monkeypatch, tmp_path, *, name="Quota", **env):
    settings = _settings(monkeypatch, tmp_path, **env)
    app = create_app(settings)
    client = TestClient(app)
    assert (
        client.post(
            "/api/v1/admin/login", json={"password": "test-admin-password"}
        ).status_code
        == 204
    )
    event = client.post(
        "/api/v1/admin/events", json={"name": name}
    ).json()
    return client, settings, app, event["id"]


def _init(client, event_id, filename, total_size):
    return client.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={
            "filename": filename,
            "total_size": total_size,
            "nickname": "Alex",
        },
    )


def _jpeg_payload() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (40, 120, 180)).save(buf, "JPEG")
    return buf.getvalue()


def test_h3_open_session_quota_and_expiry_release(monkeypatch, tmp_path):
    client, settings, app, event_id = _client_and_event(
        monkeypatch,
        tmp_path,
        MAX_OPEN_SESSIONS_PER_EVENT="1",
    )
    try:
        first = _init(client, event_id, "a.jpg", 100)
        assert first.status_code == 201
        blocked = _init(client, event_id, "b.jpg", 100)
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "too_many_uploads"
        # Expired sessions are swept before counting and release quota.
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute(
                "UPDATE upload_sessions SET expires_at = '2000-01-01T00:00:00Z'"
            )
        after_expiry = _init(client, event_id, "c.jpg", 100)
        assert after_expiry.status_code == 201
        # Completing a session also releases the open-session quota.
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute(
                "UPDATE upload_sessions SET expires_at = '2000-01-01T00:00:00Z'"
            )
        payload = _jpeg_payload()
        done = upload_bytes(client, event_id, payload, filename="done.jpg")
        assert done.status_code == 200
        again = _init(client, event_id, "d.jpg", 100)
        assert again.status_code == 201
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_h3_inflight_total_quota_and_expiry_release(monkeypatch, tmp_path):
    client, settings, app, event_id = _client_and_event(
        monkeypatch,
        tmp_path,
        MAX_INFLIGHT_MB_PER_EVENT="1",
    )
    try:
        first = _init(client, event_id, "a.jpg", 700_000)
        assert first.status_code == 201
        blocked = _init(client, event_id, "b.jpg", 700_000)
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "too_many_uploads"
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute(
                "UPDATE upload_sessions SET expires_at = '2000-01-01T00:00:00Z'"
            )
        released = _init(client, event_id, "c.jpg", 700_000)
        assert released.status_code == 201
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_h3_init_declared_limit_splits_by_extension(monkeypatch, tmp_path):
    client, settings, app, event_id = _client_and_event(
        monkeypatch,
        tmp_path,
        MAX_UPLOAD_MB="1",
        MAX_VIDEO_MB="5",
    )
    try:
        two_mb = 2 * 1024 * 1024
        photo = _init(client, event_id, "photo.jpg", two_mb)
        assert photo.status_code == 413
        assert photo.json()["error"]["code"] == "file_too_large"
        video = _init(client, event_id, "clip.mp4", two_mb)
        assert video.status_code == 201
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_h4_concurrent_complete_has_single_upload(monkeypatch, tmp_path):
    client, settings, app, event_id = _client_and_event(
        monkeypatch, tmp_path, name="Concurrent Complete"
    )
    try:
        payload = _jpeg_payload()
        init = _init(client, event_id, "race.jpg", len(payload))
        assert init.status_code == 201
        session_id = init.json()["session_id"]
        put = client.put(
            f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/0",
            content=payload,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert put.status_code == 200
        db = Database(settings.db_path)
        original_claim = db.claim_session_complete
        barrier = threading.Barrier(2)

        def synchronized_claim(*args, **kwargs):
            barrier.wait(timeout=10)
            return original_claim(*args, **kwargs)

        monkeypatch.setattr(db, "claim_session_complete", synchronized_claim)

        def complete_once():
            thread_client = TestClient(app)
            return thread_client.post(
                f"/api/v1/events/{event_id}/uploads/{session_id}/complete"
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: complete_once(), range(2)))
        codes = sorted(r.status_code for r in responses)
        assert codes[0] == 201
        assert all(code in (201, 409) for code in codes)
        busy = [r for r in responses if r.status_code == 409]
        for response in busy:
            assert response.json()["error"]["code"] == "session_busy"
        created_ids = {
            r.json()["id"] for r in responses if r.status_code == 201
        }
        assert len(created_ids) == 1
        rows = [
            row
            for row in db.list_uploads(event_id)
            if row["original_filename"] == "race.jpg"
        ]
        assert len(rows) == 1
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_h4_completing_busy_and_startup_recovery(monkeypatch, tmp_path):
    client, settings, app, event_id = _client_and_event(
        monkeypatch, tmp_path, name="Recover Complete"
    )
    try:
        payload = _jpeg_payload()
        init = _init(client, event_id, "recover.jpg", len(payload))
        assert init.status_code == 201
        session_id = init.json()["session_id"]
        put = client.put(
            f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/0",
            content=payload,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert put.status_code == 200
        db = Database(settings.db_path)
        db.set_session_state(session_id, "completing")
        busy = client.post(
            f"/api/v1/events/{event_id}/uploads/{session_id}/complete"
        )
        assert busy.status_code == 409
        assert busy.json()["error"]["code"] == "session_busy"
        temp = (
            sessions.partial_dir(settings.upload_dir, event_id, session_id)
            / ".assembled-deadbeef.tmp"
        )
        temp.write_bytes(b"partial")
        result = sessions.sweep_expired_sessions(db, settings.upload_dir)
        assert result["recovered"] >= 1
        assert (
            db.get_upload_session(event_id, session_id)["state"] == "open"
        )
        assert not temp.exists()
        done = client.post(
            f"/api/v1/events/{event_id}/uploads/{session_id}/complete"
        )
        assert done.status_code == 201
        repeat = client.post(
            f"/api/v1/events/{event_id}/uploads/{session_id}/complete"
        )
        assert repeat.status_code == 201
        assert repeat.json()["id"] == done.json()["id"]
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("PORT", "abc"),
        ("PORT", "0"),
        ("PORT", "65536"),
        ("MAX_UPLOAD_MB", "abc"),
        ("MAX_UPLOAD_MB", "0"),
        ("MAX_UPLOAD_MB", "-1"),
        ("MAX_VIDEO_MB", "abc"),
        ("MAX_VIDEO_MB", "0"),
        ("ADMIN_SESSION_DAYS", "abc"),
        ("ADMIN_SESSION_DAYS", "0"),
        ("MAX_OPEN_SESSIONS_PER_EVENT", "abc"),
        ("MAX_OPEN_SESSIONS_PER_EVENT", "0"),
        ("MAX_INFLIGHT_MB_PER_EVENT", "abc"),
        ("MAX_INFLIGHT_MB_PER_EVENT", "0"),
    ],
)
def test_h5_invalid_numeric_config_fails_with_variable_and_value(
    monkeypatch, tmp_path, variable, value
):
    with pytest.raises(ConfigurationError) as exc:
        _settings(monkeypatch, tmp_path, **{variable: value})
    message = str(exc.value)
    assert variable in message
    assert value in message


def test_h5_video_limit_below_upload_limit_fails(monkeypatch, tmp_path):
    with pytest.raises(ConfigurationError) as exc:
        _settings(
            monkeypatch,
            tmp_path,
            MAX_UPLOAD_MB="100",
            MAX_VIDEO_MB="50",
        )
    message = str(exc.value)
    assert "MAX_VIDEO_MB" in message and "MAX_UPLOAD_MB" in message


def test_h5_valid_custom_values_and_defaults(monkeypatch, tmp_path):
    defaults = _settings(monkeypatch, tmp_path / "defaults")
    assert defaults.port == 8000
    assert defaults.max_upload_bytes == 25 * 1024 * 1024
    assert defaults.max_video_bytes == 500 * 1024 * 1024
    assert defaults.admin_session_days == 30
    assert defaults.max_open_sessions_per_event == 32
    assert defaults.max_inflight_bytes == 2048 * 1024 * 1024
    assert defaults.trusted_proxy_cidrs == ()
    assert defaults.cookie_secure == "auto"

    custom = _settings(
        monkeypatch,
        tmp_path / "custom",
        PORT="8080",
        MAX_UPLOAD_MB="3.5",
        MAX_VIDEO_MB="42",
        ADMIN_SESSION_DAYS="7",
        MAX_OPEN_SESSIONS_PER_EVENT="10",
        MAX_INFLIGHT_MB_PER_EVENT="128.5",
        COOKIE_SECURE="true",
        TRUSTED_PROXY_CIDRS="127.0.0.1/32, 10.0.0.0/8",
    )
    assert custom.port == 8080
    assert custom.max_upload_bytes == int(3.5 * 1024 * 1024)
    assert custom.max_video_bytes == 42 * 1024 * 1024
    assert custom.admin_session_days == 7
    assert custom.max_open_sessions_per_event == 10
    assert custom.max_inflight_bytes == int(128.5 * 1024 * 1024)
    assert custom.cookie_secure == "true"
    assert len(custom.trusted_proxy_cidrs) == 2


def test_h5_startup_failure_is_clean_without_traceback(tmp_path):
    env = dict(os.environ)
    env.update(
        {
            "ADMIN_PASSWORD": "test-admin-password",
            "CONFIG_DIR": str(tmp_path / "config"),
            "UPLOAD_DIR": str(tmp_path / "data"),
            "PORT": "not-a-port",
        }
    )
    env.pop("DATA_DIR", None)
    result = subprocess.run(
        [sys.executable, "-c", "import afterglow.main"],
        capture_output=True,
        text=True,
        env=env,
        cwd=Path(__file__).resolve().parent.parent,
    )
    assert result.returncode != 0
    output = result.stderr + result.stdout
    assert "PORT" in output
    assert "not-a-port" in output
    assert "Traceback" not in output
