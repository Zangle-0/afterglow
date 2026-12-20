# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T8 hardening tests: H-1 through H-6."""

from __future__ import annotations

import io
import ipaddress
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import hashlib
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from afterglow import layout, pipeline, sessions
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
        chunk_size = init.json()["chunk_size"]
        for index in range(0, len(payload), chunk_size):
            put = client.put(
                f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/{index // chunk_size}",
                content=payload[index : index + chunk_size],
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
        chunk_size = init.json()["chunk_size"]
        for index in range(0, len(payload), chunk_size):
            put = client.put(
                f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/{index // chunk_size}",
                content=payload[index : index + chunk_size],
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


def test_h6_event_directories_sanitize_and_collide(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    assert (
        client.post(
            "/api/v1/admin/login", json={"password": "test-admin-password"}
        ).status_code
        == 204
    )
    first = client.post(
        "/api/v1/admin/events", json={"name": "公司年会", "passcode": "secret"}
    ).json()
    db = Database(settings.db_path, settings.upload_dir)
    first_db = db.get_event(first["id"])
    date = first["created_at"][:10]
    assert first_db["dir_name"] == f"{date}-公司年会"
    second = client.post(
        "/api/v1/admin/events", json={"name": "公司年会"}
    ).json()
    assert db.get_event(second["id"])["dir_name"] == f"{date}-公司年会-2"
    special = client.post(
        "/api/v1/admin/events", json={"name": " ../A:B?*  "}
    ).json()
    special_dir = db.get_event(special["id"])["dir_name"]
    assert "/" not in special_dir and "\\" not in special_dir
    assert ":" not in special_dir and "?" not in special_dir
    root = settings.upload_dir / first_db["dir_name"]
    manifest = json.loads(
        (root / ".event.json").read_text(encoding="utf-8")
    )
    assert manifest["layout_version"] == 2
    assert manifest["event_id"] == first["id"]
    assert manifest["name"] == "公司年会"
    assert manifest["created_date"] == date
    assert manifest["exported_at"]
    assert "passcode" not in json.dumps(manifest).lower()
    assert "secret" not in json.dumps(manifest)

    manual = db.create_event(
        "manual-empty", "   ..   ", None
    )
    assert manual["dir_name"].endswith("-未命名活动")
    reserved = db.create_event("manual-reserved", "CON", None)
    assert "CON_" in reserved["dir_name"]
    assert (settings.upload_dir / manual["dir_name"] / ".event.json").is_file()


def test_h6_flat_originals_keep_names_and_add_collision_suffix(
    monkeypatch, tmp_path
):
    client, settings, app, event_id = _client_and_event(
        monkeypatch, tmp_path, name="Flat Uploads"
    )
    try:
        payload = _jpeg_payload()
        one = upload_bytes(
            client,
            event_id,
            payload,
            filename="IMG_0001.jpg",
            nickname="Alex",
        ).json()
        two = upload_bytes(
            client,
            event_id,
            payload,
            filename="IMG_0001.jpg",
            nickname="Mina",
        ).json()
        db = Database(settings.db_path, settings.upload_dir)
        event = db.get_event(event_id)
        root = settings.upload_dir / event["dir_name"]
        row1 = db.get_upload(one["id"])
        row2 = db.get_upload(two["id"])
        assert row1["stored_path"] == f"{event['dir_name']}/IMG_0001.jpg"
        assert row2["stored_path"] == f"{event['dir_name']}/IMG_0001-2.jpg"
        assert (root / "IMG_0001.jpg").is_file()
        assert (root / "IMG_0001-2.jpg").is_file()
        assert not (root / "Alex").exists()
        assert not (root / "Mina").exists()
        variants = db.list_variants(one["id"])
        assert variants
        assert all(
            v["path"].startswith(f"{event['dir_name']}/.published/{one['id']}/")
            for v in variants
        )
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def _seed_legacy_event(settings, *, event_id="ev_legacy", name="Legacy Event"):
    db = Database(settings.db_path, settings.upload_dir)
    with sqlite3.connect(settings.db_path) as conn:
        conn.execute(
            "INSERT INTO events (id, name, created_at, upload_open, "
            "strip_metadata, dir_name) VALUES (?, ?, ?, 1, 1, NULL)",
            (event_id, name, "2026-12-01T10:00:00Z"),
        )
    root = settings.upload_dir / "events" / event_id
    img = _jpeg_payload()
    upload_ids = []
    for index, uploader in enumerate(("Alex", "Mina"), start=1):
        orig_rel = f"events/{event_id}/uploads/{uploader}/stored-{index}.jpg"
        orig = settings.upload_dir / orig_rel
        orig.parent.mkdir(parents=True, exist_ok=True)
        original_bytes = img + bytes([index])
        orig.write_bytes(original_bytes)
        uid = db.add_upload(
            event_id=event_id,
            uploader_label=uploader,
            original_filename="IMG_0001.jpg",
            stored_path=orig_rel,
            size_bytes=len(original_bytes),
            content_type="image/jpeg",
            sha256=hashlib.sha256(original_bytes).hexdigest(),
            kind="photo",
            task_state="done",
            status="active",
        )
        upload_ids.append(uid)
        for kind in ("publish", "large", "medium", "thumb"):
            rel = (
                f"events/{event_id}/published/{uid}/{kind}.jpg"
            )
            path = settings.upload_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            variant_bytes = img + kind.encode()
            path.write_bytes(variant_bytes)
            db.upsert_variant(
                uid,
                kind,
                rel,
                hashlib.sha256(variant_bytes).hexdigest(),
                width=64,
                height=48,
                size_bytes=len(variant_bytes),
            )
    video_orig_rel = f"events/{event_id}/uploads/Alex/clip.mp4"
    video_bytes = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
    video_orig = settings.upload_dir / video_orig_rel
    video_orig.parent.mkdir(parents=True, exist_ok=True)
    video_orig.write_bytes(video_bytes)
    video_id = db.add_upload(
        event_id=event_id,
        uploader_label="Alex",
        original_filename="clip.mp4",
        stored_path=video_orig_rel,
        size_bytes=len(video_bytes),
        content_type="video/mp4",
        sha256=hashlib.sha256(video_bytes).hexdigest(),
        kind="video",
        task_state="done",
        status="active",
    )
    upload_ids.append(video_id)
    for kind, name, payload in (
        ("preview", "preview.mp4", b"\x00\x00\x00\x18ftypmp42preview"),
        ("poster", "poster.jpg", img + b"poster"),
        ("poster_thumb", "poster_thumb.jpg", img + b"pthumb"),
    ):
        rel = f"events/{event_id}/published/{video_id}/{name}"
        path = settings.upload_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        db.upsert_variant(
            video_id,
            kind,
            rel,
            hashlib.sha256(payload).hexdigest(),
            width=64,
            height=48,
            size_bytes=len(payload),
        )
    return db, upload_ids, root


def test_h6_legacy_layout_migrates_and_media_works(monkeypatch, tmp_path):
    settings = _settings(monkeypatch, tmp_path)
    db, upload_ids, old_root = _seed_legacy_event(settings)
    app = create_app(settings)
    try:
        event = db.get_event("ev_legacy")
        assert event["dir_name"] == "2026-12-01-Legacy Event"
        new_root = settings.upload_dir / event["dir_name"]
        assert (new_root / ".event.json").is_file()
        assert not (new_root / ".legacy").exists()
        assert not old_root.exists()
        assert (new_root / "IMG_0001.jpg").is_file()
        assert (new_root / "IMG_0001-2.jpg").is_file()
        for uid in upload_ids:
            row = db.get_upload(uid)
            assert row["stored_path"].startswith(f"{event['dir_name']}/")
            variants = db.list_variants(uid)
            assert all(
                v["path"].startswith(f"{event['dir_name']}/.published/{uid}/")
                for v in variants
            )
        client = TestClient(app)
        assert (
            client.post(
                "/api/v1/admin/login",
                json={"password": "test-admin-password"},
            ).status_code
            == 204
        )
        gallery = client.get("/api/v1/events/ev_legacy/gallery")
        assert gallery.status_code == 200
        assert len(gallery.json()["uploads"]) == 3
        row = db.get_upload(upload_ids[0])
        thumb = client.get(
            f"/media/ev_legacy/{row['media_token']}/thumb"
        )
        assert thumb.status_code == 200
        original = client.get(
            f"/media/ev_legacy/{row['media_token']}/original"
        )
        assert original.status_code == 200
        video_row = db.get_upload(upload_ids[-1])
        assert video_row["kind"] == "video"
        preview = client.get(
            f"/media/ev_legacy/{video_row['media_token']}/preview"
        )
        assert preview.status_code == 200
        assert preview.headers["content-type"].startswith("video/mp4")
        zip_resp = client.get("/api/v1/admin/events/ev_legacy/export.zip")
        assert zip_resp.status_code == 200
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_h6_legacy_unaccounted_files_preserved_in_legacy(
    monkeypatch, tmp_path, caplog
):
    settings = _settings(monkeypatch, tmp_path)
    db, _upload_ids, old_root = _seed_legacy_event(settings)
    upload_orphan = old_root / "uploads" / "Alex" / "orphan.txt"
    upload_orphan.write_text("orphan payload must stay private", encoding="utf-8")
    root_note = old_root / "host-note.txt"
    root_note.write_text("loose root payload", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="afterglow.layout"):
        result = layout.migrate_legacy_layout(db, settings.upload_dir)
    assert result == {"moved": 1, "skipped": 0, "failed": 0}
    event = db.get_event("ev_legacy")
    new_root = settings.upload_dir / event["dir_name"]
    legacy = new_root / ".legacy"
    assert (legacy / "uploads" / "Alex" / "orphan.txt").read_text(
        encoding="utf-8"
    ) == "orphan payload must stay private"
    assert (legacy / "host-note.txt").read_text(encoding="utf-8") == (
        "loose root payload"
    )
    assert not old_root.exists()

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == "afterglow.layout"
        and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "2 unaccounted legacy file(s)" in warnings[0]
    assert "uploads/Alex/orphan.txt" in warnings[0]
    assert "host-note.txt" in warnings[0]
    assert "orphan payload" not in warnings[0]
    assert "loose root payload" not in warnings[0]

    # .legacy is preserve-only: startup sweep, media API, and ZIP export ignore it.
    app = create_app(settings)
    try:
        client = TestClient(app)
        assert (
            client.post(
                "/api/v1/admin/login",
                json={"password": "test-admin-password"},
            ).status_code
            == 204
        )
        zip_resp = client.get("/api/v1/admin/events/ev_legacy/export.zip")
        assert zip_resp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as archive:
            names = archive.namelist()
        assert names
        assert not any(
            "orphan" in name or "host-note" in name or ".legacy" in name
            for name in names
        )
        assert (legacy / "uploads" / "Alex" / "orphan.txt").is_file()
        assert (legacy / "host-note.txt").is_file()
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_h6_legacy_collision_keeps_existing_copy_and_source(
    monkeypatch, tmp_path, caplog
):
    settings = _settings(monkeypatch, tmp_path)
    db, upload_ids, old_root = _seed_legacy_event(
        settings, event_id="ev_collision", name="Collision"
    )
    source = old_root / "uploads" / "Alex" / "orphan.txt"
    source.write_text("incoming source", encoding="utf-8")
    target = settings.upload_dir / "2026-12-01-Collision"
    existing = target / ".legacy" / "uploads" / "Alex" / "orphan.txt"
    existing.parent.mkdir(parents=True)
    existing.write_text("existing preserved copy", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="afterglow.layout"):
        result = layout.migrate_legacy_layout(db, settings.upload_dir)
    assert result == {"moved": 1, "skipped": 0, "failed": 0}
    assert db.get_event("ev_collision")["dir_name"] == "2026-12-01-Collision"
    assert db.get_upload(upload_ids[0])["stored_path"].startswith(
        "2026-12-01-Collision/"
    )
    assert existing.read_text(encoding="utf-8") == "existing preserved copy"
    assert source.read_text(encoding="utf-8") == "incoming source"
    assert old_root.is_dir()
    assert "skipped existing 1" in caplog.text
    assert "uploads/Alex/orphan.txt" in caplog.text

    # A restart retries without overwriting the preserved copy or deleting source.
    with caplog.at_level(logging.WARNING, logger="afterglow.layout"):
        again = layout.migrate_legacy_layout(db, settings.upload_dir)
    assert again["failed"] == 0 and again["skipped"] >= 1
    assert existing.read_text(encoding="utf-8") == "existing preserved copy"
    assert source.read_text(encoding="utf-8") == "incoming source"
    assert not list((target / ".legacy" / "uploads" / "Alex").glob("orphan-*"))


def test_h6_legacy_resume_does_not_remigrate_already_preserved_file(
    monkeypatch, tmp_path, caplog
):
    settings = _settings(monkeypatch, tmp_path)
    db, _upload_ids, old_root = _seed_legacy_event(
        settings, event_id="ev_resume", name="Resume Preserve"
    )
    old_root_already = old_root / "uploads" / "Alex" / "already.txt"
    old_root_already.write_text("stale source", encoding="utf-8")
    target = settings.upload_dir / "2026-12-01-Resume Preserve"
    already = target / ".legacy" / "uploads" / "Alex" / "already.txt"
    already.parent.mkdir(parents=True)
    already.write_text("moved before interruption", encoding="utf-8")
    old_root_already.unlink()
    later = old_root / "uploads" / "Alex" / "later.txt"
    later.write_text("not moved yet", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="afterglow.layout"):
        result = layout.migrate_legacy_layout(db, settings.upload_dir)
    assert result["failed"] == 0
    assert already.read_text(encoding="utf-8") == "moved before interruption"
    assert not (target / ".legacy" / "uploads" / "Alex" / "already-2.txt").exists()
    assert (
        target / ".legacy" / "uploads" / "Alex" / "later.txt"
    ).read_text(encoding="utf-8") == "not moved yet"
    assert "already.txt" not in caplog.text
    assert "later.txt" in caplog.text
    assert not old_root.exists()


def test_h6_migration_resumes_half_done_and_preserves_on_failure(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    db, upload_ids, old_root = _seed_legacy_event(
        settings, event_id="ev_half", name="Half Done"
    )
    orphan = old_root / "uploads" / "Alex" / "orphan-half.txt"
    orphan.write_text("half migration orphan", encoding="utf-8")
    target = settings.upload_dir / "2026-12-01-Half Done"
    target.mkdir(parents=True)
    old_original = settings.upload_dir / db.get_upload(upload_ids[0])["stored_path"]
    (target / "IMG_0001.jpg").write_bytes(old_original.read_bytes())

    real_copy = layout._copy_file_if_needed

    def fail_once(src, dst):
        raise OSError("simulated failure")

    monkeypatch.setattr(layout, "_copy_file_if_needed", fail_once)
    result = layout.migrate_legacy_layout(db, settings.upload_dir)
    assert result["failed"] >= 1
    assert db.get_event("ev_half")["dir_name"] is None
    assert db.get_upload(upload_ids[0])["stored_path"].startswith("events/ev_half/")
    assert old_original.is_file()
    assert orphan.is_file()
    monkeypatch.setattr(layout, "_copy_file_if_needed", real_copy)
    result2 = layout.migrate_legacy_layout(db, settings.upload_dir)
    assert result2["failed"] == 0
    assert result2["moved"] >= 1
    assert db.get_event("ev_half")["dir_name"] == "2026-12-01-Half Done"
    assert (target / ".event.json").is_file()
    assert (target / "IMG_0001-2.jpg").is_file()
    assert (
        target / ".legacy" / "uploads" / "Alex" / "orphan-half.txt"
    ).read_text(encoding="utf-8") == "half migration orphan"
    assert not old_root.exists()


def test_h6_delete_published_rebuild_and_rename_keeps_dir(monkeypatch, tmp_path):
    client, settings, app, event_id = _client_and_event(
        monkeypatch, tmp_path, name="Rebuild Cache"
    )
    try:
        payload = _jpeg_payload()
        body = upload_bytes(
            client, event_id, payload, filename="rebuild.jpg"
        ).json()
        db = Database(settings.db_path, settings.upload_dir)
        event = db.get_event(event_id)
        old_dir = event["dir_name"]
        root = settings.upload_dir / old_dir
        assert (root / ".published").is_dir()
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
        shutil.rmtree(root / ".published")
        result = pipeline.sweep_event(db, settings.upload_dir, event_id)
        assert set(v["kind"] for v in db.list_variants(body["id"])) >= {
            "publish",
            "large",
            "medium",
            "thumb",
        }
        assert (root / ".published" / str(body["id"])).is_dir()

        renamed = db.rename_event(event_id, "Renamed Activity")
        assert renamed["name"] == "Renamed Activity"
        assert renamed["dir_name"] == old_dir
        manifest = json.loads(
            (root / ".event.json").read_text(encoding="utf-8")
        )
        assert manifest["name"] == "Renamed Activity"
        assert root.is_dir()
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
