# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T3 acceptance tests: /api/v1 [T3] contract, gallery and checklist partials."""

from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from starlette.requests import Request

from afterglow import api, pipeline, sessions
from afterglow import video as video_module
from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app


# -- helpers ----------------------------------------------------------


def jpeg_bytes(color=(30, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), color).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def large_jpeg_bytes() -> bytes:
    noisy = Image.frombytes("RGB", (4000, 3000), os.urandom(4000 * 3000 * 3))
    buffer = io.BytesIO()
    noisy.save(buffer, "JPEG", quality=92)
    return buffer.getvalue()


def make_mp4(path: Path) -> Path:
    result = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, result.stderr
    return path


def wait_until(predicate, timeout: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "25")
    monkeypatch.setenv("MAX_VIDEO_MB", "500")
    settings = Settings()
    client = TestClient(create_app(settings))
    return client, settings


def login_api(client: TestClient) -> None:
    resp = client.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    )
    assert resp.status_code == 204, resp.text


def create_event_api(
    client: TestClient, name: str = "Dinner", passcode: str = ""
) -> dict:
    body = {"name": name}
    if passcode:
        body["passcode"] = passcode
    resp = client.post("/api/v1/admin/events", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def init_upload_api(
    client: TestClient,
    event_id: str,
    filename: str,
    total_size: int,
    nickname: str = "Alex",
):
    return client.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={
            "filename": filename,
            "total_size": total_size,
            "nickname": nickname,
        },
    )


def put_chunk_api(client, event_id, session_id, index, payload):
    return client.put(
        f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/{index}",
        content=payload,
        headers={"Content-Type": "application/octet-stream"},
    )


def complete_api(client, event_id, session_id):
    return client.post(
        f"/api/v1/events/{event_id}/uploads/{session_id}/complete"
    )


def upload_file(
    client: TestClient,
    event_id: str,
    payload: bytes,
    filename: str = "IMG_0001.jpg",
    *,
    nickname: str = "Alex",
    wait: bool = True,
) -> dict:
    init = init_upload_api(client, event_id, filename, len(payload), nickname)
    assert init.status_code == 201, init.text
    session_id = init.json()["session_id"]
    chunk_size = init.json()["chunk_size"]
    index = 0
    for offset in range(0, len(payload), chunk_size):
        resp = put_chunk_api(
            client,
            event_id,
            session_id,
            index,
            payload[offset : offset + chunk_size],
        )
        assert resp.status_code == 200, resp.text
        index += 1
    done = complete_api(client, event_id, session_id)
    assert done.status_code == 201, done.text
    upload = done.json()
    if wait:
        assert wait_for_terminal(client, event_id, upload["id"])
        rows = client.get(
            f"/api/v1/admin/events/{event_id}/uploads",
            params={"limit": 500},
        ).json()["uploads"]
        upload = next(item for item in rows if item["id"] == upload["id"])
    return upload


def wait_for_terminal(
    client: TestClient, event_id: str, upload_id_: int, timeout: float = 60.0
) -> bool:
    def check() -> bool:
        resp = client.get(
            f"/api/v1/events/{event_id}/uploads/{upload_id_}/status"
        )
        if resp.status_code != 200:
            return False
        return resp.json()["task_state"] in ("done", "failed")

    return wait_until(check, timeout=timeout)


# -- admin auth -------------------------------------------------------


def test_admin_login_logout_and_unconfigured(env, monkeypatch):
    client, settings = env

    # Unconfigured server: every admin endpoint answers 503.
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    unconfigured = TestClient(create_app(Settings()))
    for method, path, body in [
        ("post", "/api/v1/admin/login", {"password": ""}),
        ("get", "/api/v1/admin/events", None),
        ("post", "/api/v1/admin/events", {"name": "X"}),
    ]:
        if method == "post":
            resp = unconfigured.post(path, json=body)
        else:
            resp = unconfigured.get(path)
        assert resp.status_code == 503, (path, resp.text)
        assert resp.json()["error"]["code"] == "admin_unconfigured"

    # Restore the configured env for the remaining checks.
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    configured = TestClient(create_app(Settings()))

    unauthorized = configured.get("/api/v1/admin/events")
    assert unauthorized.status_code == 401
    assert unauthorized.json()["error"]["code"] == "unauthorized"

    bad_body = configured.post("/api/v1/admin/login", json={})
    assert bad_body.status_code == 400
    assert bad_body.json()["error"]["code"] == "invalid_request"

    wrong = configured.post(
        "/api/v1/admin/login", json={"password": "nope"}
    )
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "invalid_password"

    ok = configured.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    )
    assert ok.status_code == 204
    set_cookie = ok.headers["set-cookie"]
    assert "pa_admin=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()
    assert configured.get("/api/v1/admin/events").status_code == 200

    logout = configured.post("/api/v1/admin/logout")
    assert logout.status_code == 204
    assert configured.get("/api/v1/admin/events").status_code == 401


# -- admin events: A3 guest_urls, A5 counts --------------------------


def test_admin_event_create_list_detail_and_guest_urls(env, monkeypatch):
    client, settings = env
    login_api(client)

    bad_name = client.post("/api/v1/admin/events", json={"name": "   "})
    assert bad_name.status_code == 400
    assert bad_name.json()["error"]["code"] == "invalid_name"
    bad_body = client.post("/api/v1/admin/events", json=[])
    assert bad_body.status_code == 400
    assert bad_body.json()["error"]["code"] == "invalid_request"

    first = create_event_api(client, "Dinner", "open-sesame")
    assert first["id"] and len(first["id"]) >= 20
    assert first["name"] == "Dinner"
    assert first["upload_open"] is True
    assert first["requires_passcode"] is True
    assert first["upload_count"] == 0
    assert first["failed_count"] == 0
    assert first["guest_urls"] == {
        "lan": f"http://testserver/e/{first['id']}",
        "public": "",
    }
    assert "passcode_hash" not in json.dumps(first)
    assert "passcode" not in first

    second = create_event_api(client, "Party")
    assert second["requires_passcode"] is False
    assert second["guest_urls"]["public"] == ""

    # Make creation order deterministic despite 1-second timestamps.
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "UPDATE events SET created_at = ? WHERE id = ?",
        ("2026-01-01T00:00:00Z", first["id"]),
    )
    conn.execute(
        "UPDATE events SET created_at = ? WHERE id = ?",
        ("2026-01-02T00:00:00Z", second["id"]),
    )
    conn.commit()

    # A5: photo/video counts and latest upload time on the admin list.
    db = Database(settings.db_path)
    data_dir = settings.data_dir
    stored = data_dir / "events" / second["id"] / "uploads" / "Alex" / "a.jpg"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(jpeg_bytes())
    photo_id = db.add_upload(
        event_id=second["id"],
        uploader_label="Alex",
        original_filename="a.jpg",
        stored_path=stored.relative_to(data_dir).as_posix(),
        size_bytes=len(jpeg_bytes()),
        content_type="image/jpeg",
        sha256="a",
        kind="photo",
        status="active",
        task_state="done",
    )
    video_stored = stored.parent / "v.mp4"
    video_stored.write_bytes(b"video")
    db.add_upload(
        event_id=second["id"],
        uploader_label="Alex",
        original_filename="v.mp4",
        stored_path=video_stored.relative_to(data_dir).as_posix(),
        size_bytes=5,
        content_type="video/mp4",
        sha256="v",
        kind="video",
        status="processing",
        task_state="processing",
    )
    failed_stored = stored.parent / "bad.jpg"
    failed_stored.write_bytes(b"\xff\xd8\xff\xe0bad")
    db.add_upload(
        event_id=second["id"],
        uploader_label="Alex",
        original_filename="bad.jpg",
        stored_path=failed_stored.relative_to(data_dir).as_posix(),
        size_bytes=7,
        content_type="image/jpeg",
        sha256="bad",
        kind="photo",
        status="publish_failed",
        task_state="failed",
    )

    listing = client.get("/api/v1/admin/events")
    assert listing.status_code == 200
    events = listing.json()["events"]
    assert [event["id"] for event in events] == [second["id"], first["id"]]
    overview = events[0]
    # v1.2: upload_count/photo_count/video_count only count status=active;
    # failed_count counts publish_failed; processing is excluded.
    assert overview["upload_count"] == 1
    assert overview["photo_count"] == 1
    assert overview["video_count"] == 0
    assert overview["failed_count"] == 1
    assert overview["last_upload_at"] is not None
    assert overview["requires_passcode"] is False
    assert "guest_urls" not in overview

    detail = client.get(f"/api/v1/admin/events/{second['id']}")
    assert detail.status_code == 200
    detail_body = detail.json()
    assert detail_body["failed_count"] == 1
    assert detail_body["upload_count"] == 1
    assert detail_body["photo_count"] == 1
    assert detail_body["video_count"] == 0
    assert detail_body["guest_urls"]["lan"] == f"http://testserver/e/{second['id']}"
    assert detail_body["guest_urls"]["public"] == ""
    assert client.get("/api/v1/admin/events/does-not-exist").status_code == 404

    # A3: configured LAN/public base URLs flow into both admin and guest views.
    monkeypatch.setenv("LAN_BASE_URL", "http://192.168.1.10:8000")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.com/album")
    both = TestClient(create_app(Settings()), base_url="https://testserver")
    login_api(both)
    both_detail = both.get(f"/api/v1/admin/events/{second['id']}").json()
    assert both_detail["guest_urls"] == {
        "lan": f"http://192.168.1.10:8000/e/{second['id']}",
        "public": f"https://example.com/album/e/{second['id']}",
    }
    guest_view = both.get(f"/api/v1/events/{second['id']}").json()
    assert guest_view["guest_urls"] == both_detail["guest_urls"]
    assert photo_id == 1


# -- admin toggle-upload / uploads / delete / restore ----------------


def test_admin_toggle_upload_aborts_sessions_and_closed_state(env):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Closing")
    event_id = event["id"]
    payload = jpeg_bytes()
    init = init_upload_api(client, event_id, "a.jpg", len(payload))
    assert init.status_code == 201
    session_id = init.json()["session_id"]
    assert put_chunk_api(client, event_id, session_id, 0, payload).status_code == 200

    toggled = client.post(
        f"/api/v1/admin/events/{event_id}/toggle-upload"
    )
    assert toggled.status_code == 200
    assert toggled.json() == {"upload_open": False}
    closed_event = client.get(f"/api/v1/events/{event_id}").json()
    assert closed_event["upload_open"] is False
    closed_chunk = put_chunk_api(client, event_id, session_id, 0, payload)
    assert closed_chunk.status_code == 409
    assert closed_chunk.json()["error"]["code"] == "session_closed"
    refused_init = init_upload_api(client, event_id, "b.jpg", len(payload))
    assert refused_init.status_code == 403
    assert refused_init.json()["error"]["code"] == "uploads_closed"

    reopened = client.post(
        f"/api/v1/admin/events/{event_id}/toggle-upload"
    )
    assert reopened.json() == {"upload_open": True}
    fresh_init = init_upload_api(client, event_id, "b.jpg", len(payload))
    assert fresh_init.status_code == 201
    assert client.post(
        "/api/v1/admin/events/missing/toggle-upload"
    ).status_code == 404


def test_admin_uploads_list_all_states_and_media_shape(env, tmp_path):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "States")
    event_id = event["id"]

    photo = upload_file(client, event_id, jpeg_bytes(), "pic.jpg", nickname="Alex")
    video_path = make_mp4(tmp_path / "clip.mp4")
    video = upload_file(
        client, event_id, video_path.read_bytes(), "clip.mp4", nickname="Bea"
    )
    broken = upload_file(
        client,
        event_id,
        b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9",
        "broken.jpg",
        nickname="Cy",
    )
    assert photo["status"] == "active"
    assert video["status"] == "active"
    assert broken["status"] == "publish_failed"
    assert broken["task_state"] == "failed"

    # Delete the photo, then confirm host list includes deleted too.
    deleted = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{photo['id']}/delete"
    )
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "deleted"
    assert "media" not in deleted.json()
    assert deleted.json()["original_url"] is None

    # Also add a processing upload (no media yet).
    db = Database(settings.db_path)
    stored = settings.data_dir / "events" / event_id / "uploads" / "Dee" / "p.jpg"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(jpeg_bytes((9, 9, 9)))
    processing_id = db.add_upload(
        event_id=event_id,
        uploader_label="Dee",
        original_filename="p.jpg",
        stored_path=stored.relative_to(settings.data_dir).as_posix(),
        size_bytes=stored.stat().st_size,
        content_type="image/jpeg",
        sha256="p",
        kind="photo",
        status="processing",
        task_state="queued",
    )

    # v1.2 Pagination: default id descending; cursor returns id < cursor.
    all_ids = sorted(
        [photo["id"], video["id"], broken["id"], processing_id], reverse=True
    )
    seen = []
    cursor = None
    while True:
        params = {"limit": 2}
        if cursor is not None:
            params["cursor"] = cursor
        page = client.get(
            f"/api/v1/admin/events/{event_id}/uploads", params=params
        )
        assert page.status_code == 200
        body = page.json()
        seen.extend(body["uploads"])
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert [item["id"] for item in seen] == all_ids

    # uploader exact filter works with descending cursor pagination.
    filtered = client.get(
        f"/api/v1/admin/events/{event_id}/uploads",
        params={"uploader": "Bea"},
    ).json()
    assert [item["id"] for item in filtered["uploads"]] == [video["id"]]
    assert filtered["next_cursor"] is None
    filtered_none = client.get(
        f"/api/v1/admin/events/{event_id}/uploads",
        params={"uploader": "Nobody"},
    ).json()
    assert filtered_none["uploads"] == []
    assert filtered_none["next_cursor"] is None
    assert isinstance(filtered_none["next_since"], str)

    by_id = {item["id"]: item for item in seen}
    photo_row = by_id[photo["id"]]
    assert photo_row["status"] == "deleted"
    assert "media" not in photo_row
    assert photo_row["failure_code"] is None
    assert "failure_reason" not in photo_row
    assert photo_row["original_url"] is None

    video_row = by_id[video["id"]]
    assert video_row["kind"] == "video"
    assert video_row["duration_s"] is not None
    assert set(video_row["media"]) == {"preview", "poster", "poster_thumb"}
    assert all(
        url.startswith(f"/media/{event_id}/")
        for url in video_row["media"].values()
    )
    assert video_row["media"]["preview"].endswith("/preview")
    assert video_row["original_url"] == (
        f"/media/{event_id}/{db.get_upload(video['id'])['media_token']}/original"
    )
    assert video_row["failure_code"] is None

    broken_row = by_id[broken["id"]]
    assert broken_row["status"] == "publish_failed"
    assert broken_row["task_state"] == "failed"
    assert "media" not in broken_row
    assert broken_row["failure_code"] == "image_decode_failed"
    assert "failure_reason" not in broken_row
    serialized_broken = json.dumps(broken_row)
    assert str(settings.data_dir) not in serialized_broken
    assert "Errno" not in serialized_broken
    assert broken_row["original_url"] is not None

    processing_row = by_id[processing_id]
    assert processing_row["status"] == "processing"
    assert processing_row["task_state"] == "queued"
    assert "media" not in processing_row
    assert processing_row["failure_code"] is None

    # Contract upload fields are all present; guest serialization has no host fields.
    base_fields = {
        "id", "event_id", "kind", "status", "uploader_label",
        "original_filename", "size_bytes", "content_type", "width",
        "height", "duration_s", "taken_at", "created_at", "task_state",
    }
    assert base_fields <= set(photo_row)
    guest = TestClient(create_app(settings))
    guest_gallery = guest.get(f"/api/v1/events/{event_id}/gallery").json()
    guest_upload = guest_gallery["uploads"][0]
    assert "failure_code" not in guest_upload
    assert "failure_reason" not in guest_upload
    assert "original_url" not in guest_upload
    # Host cookie on the guest gallery gets the additive original_url.
    host_gallery = client.get(f"/api/v1/events/{event_id}/gallery").json()
    assert host_gallery["uploads"][0]["original_url"].endswith("/original")

    assert client.get(
        f"/api/v1/admin/events/{event_id}/uploads", params={"limit": 0}
    ).status_code == 400
    assert client.get(
        f"/api/v1/admin/events/{event_id}/uploads", params={"limit": "x"}
    ).status_code == 400


def test_admin_delete_restore_api_and_error_shapes(env):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Restore")
    event_id = event["id"]
    upload = upload_file(client, event_id, jpeg_bytes(), "a.jpg")
    upload_id = upload["id"]
    db = Database(settings.db_path)
    token = db.get_upload(upload_id)["media_token"]

    deleted = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{upload_id}/delete"
    )
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "deleted"
    assert "media" not in deleted.json()
    assert client.get(f"/media/{event_id}/{token}/thumb").status_code == 404
    assert client.get(f"/media/{event_id}/{token}/original").status_code == 404

    restored = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{upload_id}/restore"
    )
    assert restored.status_code == 200
    assert restored.json()["status"] == "active"
    assert restored.json()["task_state"] == "done"
    assert set(restored.json()["media"]) == {"publish", "large", "medium", "thumb"}
    assert client.get(f"/media/{event_id}/{token}/thumb").status_code == 200
    assert restored.json()["original_url"] is not None

    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/99999/delete"
    ).status_code == 404
    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/not-an-int/delete"
    ).json()["error"]["code"] == "invalid_request"
    assert client.post(
        f"/api/v1/admin/events/missing/uploads/{upload_id}/restore"
    ).status_code == 404

    other = create_event_api(client, "Other")
    assert client.post(
        f"/api/v1/admin/events/{other['id']}/uploads/{upload_id}/delete"
    ).status_code == 404

    anonymous = TestClient(create_app(settings))
    assert anonymous.post(
        f"/api/v1/admin/events/{event_id}/uploads/{upload_id}/delete"
    ).status_code == 401


# -- guest event info / unlock / gallery ------------------------------


def test_guest_event_info_unlock_and_passcode_binding(env):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Secret", "open-sesame")
    event_id = event["id"]
    upload = upload_file(client, event_id, jpeg_bytes(), "a.jpg")
    assert upload["status"] == "active"

    guest = TestClient(create_app(settings))
    info = guest.get(f"/api/v1/events/{event_id}")
    assert info.status_code == 200
    body = info.json()
    assert set(body) >= {
        "id", "name", "upload_open", "requires_passcode", "unlocked"
    }
    assert body["id"] == event_id
    assert body["name"] == "Secret"
    assert body["upload_open"] is True
    assert body["requires_passcode"] is True
    assert body["unlocked"] is False
    assert body["guest_urls"]["lan"].endswith(f"/e/{event_id}")

    # Locked gallery is 404 identical to a nonexistent event (anti-enumeration).
    locked = guest.get(f"/api/v1/events/{event_id}/gallery")
    missing = guest.get("/api/v1/events/no-such-event/gallery")
    assert locked.status_code == 404
    assert missing.status_code == 404
    assert locked.json() == missing.json() == {
        "error": {"code": "not_found", "message": "Not found."}
    }
    assert guest.get("/api/v1/events/no-such-event").status_code == 404

    # Host cookie counts as unlocked without the event cookie.
    host_view = client.get(f"/api/v1/events/{event_id}").json()
    assert host_view["unlocked"] is True
    assert client.get(f"/api/v1/events/{event_id}/gallery").status_code == 200

    bad_body = guest.post(f"/api/v1/events/{event_id}/unlock", json={})
    assert bad_body.status_code == 400
    assert bad_body.json()["error"]["code"] == "invalid_request"
    wrong = guest.post(
        f"/api/v1/events/{event_id}/unlock", json={"passcode": "wrong"}
    )
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "invalid_passcode"
    assert guest.post(
        "/api/v1/events/missing/unlock", json={"passcode": "x"}
    ).status_code == 404

    ok = guest.post(
        f"/api/v1/events/{event_id}/unlock", json={"passcode": "open-sesame"}
    )
    assert ok.status_code == 204
    set_cookie = ok.headers["set-cookie"]
    assert f"pa_ev_{event_id}=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()
    assert guest.get(f"/api/v1/events/{event_id}").json()["unlocked"] is True
    assert guest.get(f"/api/v1/events/{event_id}/gallery").status_code == 200

    # Cookie is bound to the passcode hash: changing it invalidates old cookies.
    db = Database(settings.db_path)
    with db._connect() as conn:
        conn.execute(
            "UPDATE events SET passcode_hash = ? WHERE id = ?",
            ("pbkdf2_sha256$1$eA==$eA==", event_id),
        )
    assert guest.get(f"/api/v1/events/{event_id}/gallery").status_code == 404


def test_gallery_pagination_since_and_active_only(env):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Gallery")
    event_id = event["id"]
    ids = []
    for index in range(3):
        upload = upload_file(
            client,
            event_id,
            jpeg_bytes((index * 50, 100, 180)),
            f"p{index}.jpg",
            nickname="Alex" if index < 2 else "Bea",
        )
        assert upload["status"] == "active"
        ids.append(upload["id"])

    db = Database(settings.db_path)
    # Non-gallery rows: processing, failed and deleted uploads.
    for status, task_state, label in [
        ("processing", "queued", "queued"),
        ("publish_failed", "failed", "failed"),
        ("deleted", "done", "deleted"),
    ]:
        stored = (
            settings.data_dir
            / "events"
            / event_id
            / "uploads"
            / "Hidden"
            / f"{label}.jpg"
        )
        stored.parent.mkdir(parents=True, exist_ok=True)
        stored.write_bytes(jpeg_bytes((1, 2, 3)))
        db.add_upload(
            event_id=event_id,
            uploader_label="Hidden",
            original_filename=f"{label}.jpg",
            stored_path=stored.relative_to(settings.data_dir).as_posix(),
            size_bytes=stored.stat().st_size,
            content_type="image/jpeg",
            sha256=label,
            kind="photo",
            status=status,
            task_state=task_state,
        )

    full = client.get(f"/api/v1/events/{event_id}/gallery")
    assert full.status_code == 200
    body = full.json()
    # v1.2: default descending (newest first).
    assert [item["id"] for item in body["uploads"]] == list(reversed(ids))
    assert body["next_cursor"] is None
    for item in body["uploads"]:
        assert item["status"] == "active"
        assert item["uploader_label"] in ("Alex", "Bea")
        assert set(item["media"]) == {"publish", "large", "medium", "thumb"}

    page1 = client.get(
        f"/api/v1/events/{event_id}/gallery", params={"limit": 2}
    ).json()
    assert [item["id"] for item in page1["uploads"]] == [ids[2], ids[1]]
    assert page1["next_cursor"] == ids[1]
    page2 = client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"cursor": page1["next_cursor"], "limit": 2},
    ).json()
    assert [item["id"] for item in page2["uploads"]] == [ids[0]]
    assert page2["next_cursor"] is None

    # uploader exact filter, combined with cursor and since.
    only_bea = client.get(
        f"/api/v1/events/{event_id}/gallery", params={"uploader": "Bea"}
    ).json()
    assert [item["id"] for item in only_bea["uploads"]] == [ids[2]]
    alex_page1 = client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"uploader": "Alex", "limit": 1},
    ).json()
    assert [item["id"] for item in alex_page1["uploads"]] == [ids[1]]
    assert alex_page1["next_cursor"] == ids[1]
    alex_page2 = client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"uploader": "Alex", "cursor": ids[1], "limit": 5},
    ).json()
    assert [item["id"] for item in alex_page2["uploads"]] == [ids[0]]
    baseline = "1970-01-01T00:00:00Z|0"
    assert isinstance(body["next_since"], str)
    alex_since = client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"uploader": "Alex", "since": baseline},
    ).json()
    assert [item["id"] for item in alex_since["uploads"]] == ids[:2]
    nobody = client.get(
        f"/api/v1/events/{event_id}/gallery", params={"uploader": "Nobody"}
    ).json()
    assert nobody["uploads"] == [] and nobody["next_cursor"] is None
    assert isinstance(nobody["next_since"], str)

    # v1.4: since is an opaque (ready_at,id) ascending cursor returned as
    # next_since; takes precedence over cursor if both are sent.
    incremental = client.get(
        f"/api/v1/events/{event_id}/gallery", params={"since": baseline}
    ).json()
    assert [item["id"] for item in incremental["uploads"]] == ids
    step1 = client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"since": baseline, "limit": 1},
    ).json()
    assert [item["id"] for item in step1["uploads"]] == [ids[0]]
    step2 = client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"since": step1["next_since"], "limit": 1},
    ).json()
    assert [item["id"] for item in step2["uploads"]] == [ids[1]]
    since_wins = client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"since": baseline, "cursor": ids[2]},
    ).json()
    assert [item["id"] for item in since_wins["uploads"]] == ids
    # Invalid cursor is ignored when since is present.
    assert client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"since": baseline, "cursor": "bad"},
    ).status_code == 200
    empty = client.get(
        f"/api/v1/events/{event_id}/gallery",
        params={"since": incremental["next_since"]},
    ).json()
    assert empty["uploads"] == [] and empty["next_cursor"] is None

    for params in ({"limit": 0}, {"limit": "x"}, {"cursor": -1}, {"since": "z"}):
        bad = client.get(
            f"/api/v1/events/{event_id}/gallery", params=params
        )
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "invalid_request"

    assert client.get(
        "/api/v1/events/missing/gallery"
    ).json() == {"error": {"code": "not_found", "message": "Not found."}}


# -- checklist partials: C8, H6, B8, G6 -------------------------------


def test_healthz_libx264_annotation_and_video_blocked(
    env, monkeypatch, tmp_path
):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Encoder")
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json() == {
        "status": "ok",
        "ffmpeg": True,
        "libx264": True,
    }

    monkeypatch.setattr("afterglow.video._ffmpeg_has_libx264", lambda: False)
    blocked = client.get("/healthz")
    assert blocked.status_code == 200
    assert blocked.json() == {
        "status": "ok",
        "ffmpeg": False,
        "libx264": False,
    }
    refused = init_upload_api(client, event["id"], "clip.mp4", 100)
    assert refused.status_code == 503
    assert refused.json()["error"]["code"] == "ffmpeg_unavailable"
    assert "libx264" in refused.json()["error"]["message"]

    # Photos still work while the encoder is missing.
    photo = upload_file(client, event["id"], jpeg_bytes(), "ok.jpg")
    assert photo["status"] == "active"


def test_failure_code_is_classified_and_sanitized_for_host(env, monkeypatch):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Errors")
    event_id = event["id"]

    def failing_pipeline(db, data_dir, upload_id, **kwargs):
        return {
            "status": "publish_failed",
            "skipped": False,
            "error": f"original unreadable: [Errno 13] {data_dir}/secret/original.jpg",
        }

    monkeypatch.setattr(pipeline, "process_upload", failing_pipeline)
    upload = upload_file(client, event_id, jpeg_bytes(), "bad.jpg")
    assert upload["status"] == "publish_failed"
    assert upload["task_state"] == "failed"
    # Raw/unexpected error text is normalized to the enum and never returned.
    assert upload["failure_code"] == "unknown"
    assert "failure_reason" not in upload
    assert str(settings.data_dir) not in json.dumps(upload)
    assert "Errno" not in json.dumps(upload)
    db = Database(settings.db_path)
    task = db.list_tasks(upload["id"])[-1]
    assert task["last_error"] == "unknown"

    # Retry clears the stored failure code and returns null failure_code.
    monkeypatch.setattr(
        pipeline,
        "process_upload",
        lambda db, data_dir, upload_id, **kw: {
            "status": "publish_failed",
            "skipped": False,
            "error": "image_processing_failed",
        },
    )
    retried = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{upload['id']}/retry"
    )
    assert retried.status_code == 200
    assert retried.json()["task_state"] == "queued"
    assert retried.json()["failure_code"] is None


def test_pipeline_failure_code_classification(env, monkeypatch, tmp_path):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Classification")
    event_id = event["id"]
    db = Database(settings.db_path)

    def add_upload(kind: str, filename: str, payload: bytes) -> int:
        stored = (
            settings.data_dir
            / "events"
            / event_id
            / "uploads"
            / "Alex"
            / filename
        )
        stored.parent.mkdir(parents=True, exist_ok=True)
        stored.write_bytes(payload)
        return db.add_upload(
            event_id=event_id,
            uploader_label="Alex",
            original_filename=filename,
            stored_path=stored.relative_to(settings.data_dir).as_posix(),
            size_bytes=len(payload),
            content_type="image/jpeg" if kind == "photo" else "video/mp4",
            sha256=None,
            kind=kind,
            task_state="queued",
            status="processing",
        )

    # image_decode_failed: corrupt JPEG bytes.
    decode_id = add_upload(
        "photo", "decode.jpg", b"\xff\xd8\xff\xe0" + b"\x00" * 40 + b"\xff\xd9"
    )
    result = pipeline.process_upload(db, settings.data_dir, decode_id, sweep_after=False)
    assert result["error"] == "image_decode_failed"

    # image_processing_failed: cleaner refuses the file.
    processing_id = add_upload("photo", "clean.jpg", jpeg_bytes())
    with monkeypatch.context() as patch:
        patch.setattr(pipeline, "remove_location", lambda data: None)
        result = pipeline.process_upload(
            db, settings.data_dir, processing_id, sweep_after=False
        )
    assert result["error"] == "image_processing_failed"

    # validation_failed: video probe failure.
    video_path = make_mp4(tmp_path / "clip.mp4")
    video_bytes = video_path.read_bytes()
    video_id = add_upload("video", "clip.mp4", video_bytes)
    with monkeypatch.context() as patch:
        patch.setattr(
            "afterglow.video.probe_video",
            lambda path: (_ for _ in ()).throw(video_module.VideoError("bad")),
        )
        result = pipeline.process_upload(
            db, settings.data_dir, video_id, sweep_after=False
        )
    assert result["error"] == "validation_failed"

    # video_transcode_failed.
    transcode_id = add_upload("video", "transcode.mp4", video_bytes)
    with monkeypatch.context() as patch:
        patch.setattr(
            "afterglow.video.probe_video",
            lambda path: {
                "duration_s": 1.0,
                "taken_at": None,
                "width": 320,
                "height": 240,
                "video_codec": "h264",
                "has_audio": False,
            },
        )
        patch.setattr(
            "afterglow.video.transcode_preview",
            lambda src, dst: (_ for _ in ()).throw(
                video_module.VideoError("fail")
            ),
        )
        result = pipeline.process_upload(
            db, settings.data_dir, transcode_id, sweep_after=False
        )
    assert result["error"] == "video_transcode_failed"

    # video_poster_failed.
    poster_id = add_upload("video", "poster.mp4", video_bytes)
    with monkeypatch.context() as patch:
        patch.setattr(
            "afterglow.video.probe_video",
            lambda path: {
                "duration_s": 1.0,
                "taken_at": None,
                "width": 320,
                "height": 240,
                "video_codec": "h264",
                "has_audio": False,
            },
        )

        def fake_transcode(src, dst):
            dst.write_bytes(b"preview")
            return {"duration_s": 1.0}

        patch.setattr(video_module, "transcode_preview", fake_transcode)
        patch.setattr(
            "afterglow.video.extract_poster",
            lambda src, dst: (_ for _ in ()).throw(
                video_module.VideoError("poster fail")
            ),
        )
        result = pipeline.process_upload(
            db, settings.data_dir, poster_id, sweep_after=False
        )
    assert result["error"] == "video_poster_failed"

    # storage_unavailable: original cannot be read.
    storage_id = add_upload("photo", "storage.jpg", jpeg_bytes())
    stored = settings.data_dir / db.get_upload(storage_id)["stored_path"]
    original_read = Path.read_bytes

    def fail_for_storage(self):
        if self == stored:
            raise OSError("disk error")
        return original_read(self)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", fail_for_storage)
        result = pipeline.process_upload(
            db, settings.data_dir, storage_id, sweep_after=False
        )
    assert result["error"] == "storage_unavailable"
    assert pipeline.FAILURE_CODES == {
        "image_decode_failed",
        "image_processing_failed",
        "video_transcode_failed",
        "video_poster_failed",
        "validation_failed",
        "storage_unavailable",
        "unknown",
    }


def test_large_chunk_upload_interrupt_resume(env):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Large")
    event_id = event["id"]
    payload = large_jpeg_bytes()
    chunk_size = sessions.CHUNK_SIZE
    assert len(payload) > 2 * chunk_size
    total_chunks = sessions.chunk_count(len(payload))
    digest = hashlib.sha256(payload).hexdigest()

    init = init_upload_api(client, event_id, "big.jpg", len(payload), "Alex")
    assert init.status_code == 201, init.text
    session_id = init.json()["session_id"]
    assert init.json()["chunk_size"] == chunk_size

    # Upload chunk 0, then simulate a dropped connection during chunk 1.
    assert put_chunk_api(
        client, event_id, session_id, 0, payload[:chunk_size]
    ).status_code == 200
    dropped = put_chunk_api(
        client,
        event_id,
        session_id,
        1,
        payload[chunk_size : chunk_size + chunk_size // 2],
    )
    assert dropped.status_code == 400
    assert dropped.json()["error"]["code"] == "invalid_request"

    # A fresh client (reopened page) sees the server-side progress and resumes.
    resumed_client = TestClient(create_app(settings))
    info = resumed_client.get(
        f"/api/v1/events/{event_id}/uploads/{session_id}"
    )
    assert info.status_code == 200
    assert info.json()["received_chunks"] == [0]
    assert info.json()["state"] == "open"

    for index in range(1, total_chunks):
        part = payload[index * chunk_size : (index + 1) * chunk_size]
        resp = put_chunk_api(
            resumed_client, event_id, session_id, index, part
        )
        assert resp.status_code == 200, resp.text
    # Retrying an already received chunk is idempotent (no duplicate data).
    first = payload[:chunk_size]
    retry = put_chunk_api(
        resumed_client, event_id, session_id, 0, first
    )
    assert retry.status_code == 200
    assert retry.json()["received_chunks"] == list(range(total_chunks))

    done = complete_api(resumed_client, event_id, session_id)
    assert done.status_code == 201, done.text
    upload_id_ = done.json()["id"]
    assert wait_for_terminal(resumed_client, event_id, upload_id_)
    listing = client.get(
        f"/api/v1/admin/events/{event_id}/uploads"
    ).json()["uploads"]
    assert len(listing) == 1
    row = listing[0]
    assert row["id"] == upload_id_
    assert row["status"] == "active"
    assert row["size_bytes"] == len(payload)
    stored = settings.data_dir / Database(settings.db_path).get_upload(upload_id_)["stored_path"]
    assert stored.stat().st_size == len(payload)
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == digest
    partial = sessions.partial_dir(settings.data_dir, event_id, session_id)
    assert not partial.exists()


def test_frontend_spa_routes_and_retired_legacy_endpoints(env):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "SPA")
    event_id = event["id"]

    root = client.get("/", follow_redirects=False)
    assert root.status_code == 303
    assert root.headers["location"] == "/admin"

    for path in (
        "/admin",
        "/admin/login",
        f"/admin/events/{event_id}",
        f"/e/{event_id}",
        f"/e/{event_id}/screen",
    ):
        shell = client.get(path)
        assert shell.status_code == 200, (path, shell.text[:200])
        assert "text/html" in shell.headers["content-type"]
        assert '<div id="root"></div>' in shell.text

    # Built asset referenced by the shell is served by FastAPI.
    import re

    match = re.search(r'src="(/assets/[^"]+\.js)"', client.get("/admin").text)
    assert match is not None
    asset = client.get(match.group(1))
    assert asset.status_code == 200
    assert "javascript" in asset.headers["content-type"]

    # Section 4 SSR endpoints and the synchronous upload route are retired.
    retired = [
        ("post", f"/e/{event_id}/upload"),
        ("post", f"/e/{event_id}/unlock"),
        ("post", "/admin/login"),
        ("post", "/admin/events"),
        ("post", f"/admin/events/{event_id}/toggle-upload"),
        ("post", f"/admin/events/{event_id}/uploads/1/delete"),
    ]
    for method, path in retired:
        resp = getattr(client, method)(path)
        assert resp.status_code in (404, 405), (path, resp.status_code)

    # v1.2 SPA fallback: unknown GET routes serve the shell, except
    # /api/, /media/ and /healthz prefixes.
    fallback = client.get("/some/spa/route")
    assert fallback.status_code == 200
    assert '<div id="root"></div>' in fallback.text

    unknown_api = client.get("/api/v1/does-not-exist")
    assert unknown_api.status_code == 404
    assert unknown_api.headers["content-type"].startswith("application/json")
    assert unknown_api.json() == {
        "error": {"code": "not_found", "message": "Not found."}
    }
    assert "<html" not in unknown_api.text.lower()
    post_api = client.post("/api/v1/does-not-exist", json={})
    assert post_api.status_code == 404
    assert post_api.json()["error"]["code"] == "not_found"
    assert client.get("/api").status_code == 404

    missing_media = client.get(f"/media/{event_id}/token/thumb/extra")
    assert missing_media.status_code == 404
    assert missing_media.headers["content-type"].startswith("application/json")
    assert "<html" not in missing_media.text.lower()
    missing_health = client.get("/healthz/extra")
    assert missing_health.status_code == 404
    assert missing_health.headers["content-type"].startswith("application/json")
    assert "<html" not in missing_health.text.lower()
    # Non-GET on an arbitrary path never returns the SPA shell.
    assert "<html" not in client.post("/some/spa/route").text.lower()


def test_event_counts_v12_active_only_and_last_upload_excludes_deleted(env):
    client, settings = env
    login_api(client)
    event = create_event_api(client, "Counts")
    event_id = event["id"]
    photo = upload_file(client, event_id, jpeg_bytes(), "p.jpg", nickname="Alex")
    db = Database(settings.db_path)

    stored = settings.data_dir / "events" / event_id / "uploads" / "Alex" / "v.mp4"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(b"video")
    db.add_upload(
        event_id=event_id,
        uploader_label="Alex",
        original_filename="v.mp4",
        stored_path=stored.relative_to(settings.data_dir).as_posix(),
        size_bytes=5,
        content_type="video/mp4",
        sha256="v",
        kind="video",
        status="processing",
        task_state="processing",
    )
    failed_stored = stored.parent / "bad.jpg"
    failed_stored.write_bytes(b"bad")
    db.add_upload(
        event_id=event_id,
        uploader_label="Bea",
        original_filename="bad.jpg",
        stored_path=failed_stored.relative_to(settings.data_dir).as_posix(),
        size_bytes=3,
        content_type="image/jpeg",
        sha256="bad",
        kind="photo",
        status="publish_failed",
        task_state="failed",
    )

    overview = client.get(f"/api/v1/admin/events/{event_id}").json()
    assert overview["photo_count"] == 1
    assert overview["video_count"] == 0
    assert overview["upload_count"] == 1
    assert overview["failed_count"] == 1
    assert overview["last_upload_at"] is not None

    # Deleting the only active upload drops action counts to zero while
    # last_upload_at still reflects non-deleted processing/failed rows.
    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{photo['id']}/delete"
    ).status_code == 200
    overview = client.get(f"/api/v1/admin/events/{event_id}").json()
    assert overview["photo_count"] == 0
    assert overview["video_count"] == 0
    assert overview["upload_count"] == 0
    assert overview["failed_count"] == 1
    assert overview["last_upload_at"] is not None

    # Event whose only upload is deleted has null last_upload_at.
    lone = create_event_api(client, "Lone")
    lone_upload = upload_file(
        client, lone["id"], jpeg_bytes(), "only.jpg", nickname="Cy"
    )
    client.post(
        f"/api/v1/admin/events/{lone['id']}/uploads/{lone_upload['id']}/delete"
    )
    lone_overview = client.get(f"/api/v1/admin/events/{lone['id']}").json()
    assert lone_overview["upload_count"] == 0
    assert lone_overview["photo_count"] == 0
    assert lone_overview["last_upload_at"] is None


def test_rate_limits_for_login_and_unlock(env):
    client, settings = env
    # Admin login: 5 requests per minute per IP, 6th is 429.
    login_attempts = []
    for index in range(6):
        resp = client.post(
            "/api/v1/admin/login", json={"password": "wrong-password"}
        )
        login_attempts.append(resp)
    assert [r.status_code for r in login_attempts[:5]] == [401] * 5
    assert login_attempts[5].status_code == 429
    assert login_attempts[5].json()["error"]["code"] == "rate_limited"
    assert client.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    ).status_code == 429

    # Unlock: 10 requests per minute per IP, 11th is 429.
    shared_app = create_app(settings)
    login_client = TestClient(shared_app, client=("198.51.100.7", 5555))
    login_client.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    )
    event = create_event_api(login_client, "Locked", "secret-code")
    event_id = event["id"]
    guest = TestClient(shared_app, client=("198.51.100.8", 5555))
    unlock_attempts = [
        guest.post(
            f"/api/v1/events/{event_id}/unlock",
            json={"passcode": "nope"},
        )
        for _ in range(11)
    ]
    assert [r.status_code for r in unlock_attempts[:10]] == [401] * 10
    assert unlock_attempts[10].status_code == 429
    assert unlock_attempts[10].json()["error"]["code"] == "rate_limited"
    assert guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "secret-code"},
    ).status_code == 429

    # A different source IP has its own bucket.
    other_ip = TestClient(shared_app, client=("198.51.100.9", 5555))
    assert other_ip.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "secret-code"},
    ).status_code == 204


def test_rate_limit_uses_x_forwarded_for_first_hop(env):
    client, settings = env
    settings.trusted_proxy_cidrs = (ipaddress.ip_network("198.51.100.0/24"),)
    shared_app = create_app(settings)
    admin = TestClient(shared_app, client=("198.51.100.10", 5555))
    login = admin.post(
        "/api/v1/admin/login", json={"password": "test-admin-password"}
    )
    assert login.status_code == 204
    event = create_event_api(admin, "Forwarded", "secret-code")
    event_id = event["id"]

    # Same peer address, no X-Forwarded-For: original per-peer bucket still
    # exhausts at 10 unlock attempts and the 11th is 429.
    guest = TestClient(shared_app, client=("198.51.100.11", 5555))
    attempts = [
        guest.post(
            f"/api/v1/events/{event_id}/unlock",
            json={"passcode": "wrong"},
        )
        for _ in range(11)
    ]
    assert [r.status_code for r in attempts[:10]] == [401] * 10
    assert attempts[10].status_code == 429
    assert attempts[10].json()["error"]["code"] == "rate_limited"

    # Same peer address but a new XFF first hop gets its own bucket:
    # wrong passcode returns 401, not 429 from the exhausted peer bucket.
    xff_headers = {
        "X-Forwarded-For": "203.0.113.20, 10.0.0.1, 10.0.0.2"
    }
    fresh = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers=xff_headers,
    )
    assert fresh.status_code == 401
    assert fresh.json()["error"]["code"] == "invalid_passcode"

    # Another XFF first hop is independent as well.
    other_hop = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.21"},
    )
    assert other_hop.status_code == 401
    assert other_hop.json()["error"]["code"] == "invalid_passcode"

    # Whitespace is trimmed and only the first hop is used: the same first
    # hop with/without proxy chain shares one bucket and hits 429.
    first_hop = "203.0.113.22"
    for _ in range(9):
        resp = guest.post(
            f"/api/v1/events/{event_id}/unlock",
            json={"passcode": "wrong"},
            headers={"X-Forwarded-For": f"  {first_hop} , 10.0.0.3"},
        )
        assert resp.status_code == 401
    tenth = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": first_hop},
    )
    assert tenth.status_code == 401
    eleventh = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "secret-code"},
        headers={"X-Forwarded-For": f"{first_hop}, 10.0.0.4"},
    )
    assert eleventh.status_code == 429
    assert eleventh.json()["error"]["code"] == "rate_limited"

    # Invalid XFF first hop falls back to the peer address (already
    # exhausted above), so it is rate-limited rather than creating a bucket.
    invalid = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "not-an-ip, 203.0.113.99"},
    )
    assert invalid.status_code == 429

    # Empty / whitespace-only XFF also falls back to the peer bucket.
    empty = guest.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "   "},
    )
    assert empty.status_code == 429

    # Invalid XFF on a fresh peer falls back to that peer and behaves like
    # no header: its own bucket returns 401 until exhausted.
    fresh_peer = TestClient(shared_app, client=("198.51.100.12", 5555))
    fallback = fresh_peer.post(
        f"/api/v1/events/{event_id}/unlock",
        json={"passcode": "wrong"},
        headers={"X-Forwarded-For": "bad-value"},
    )
    assert fallback.status_code == 401
    assert fallback.json()["error"]["code"] == "invalid_passcode"

    # Admin login also uses the XFF first hop: the same peer with a fresh
    # XFF bucket gets 401 instead of the exhausted login bucket's 429.
    for _ in range(6):
        admin.post("/api/v1/admin/login", json={"password": "wrong"})
    assert admin.post(
        "/api/v1/admin/login", json={"password": "wrong"}
    ).status_code == 429
    forwarded_login = admin.post(
        "/api/v1/admin/login",
        json={"password": "wrong"},
        headers={"X-Forwarded-For": "203.0.113.30, 10.0.0.1"},
    )
    assert forwarded_login.status_code == 401
    assert forwarded_login.json()["error"]["code"] == "invalid_password"


def test_chunk_body_limit_blocks_before_reading_stream():
    called = False

    async def receive():
        nonlocal called
        called = True
        return {"type": "http.request", "body": b"x", "more_body": False}

    scope = {
        "type": "http",
        "method": "PUT",
        "path": "/chunk",
        "raw_path": b"/chunk",
        "query_string": b"",
        "headers": [(b"content-length", b"999999999")],
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("testclient", 1),
        "http_version": "1.1",
        "root_path": "",
    }
    request = Request(scope, receive)
    assert asyncio.run(api._read_body_exact(request, 10)) is None
    assert called is False
