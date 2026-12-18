# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T1 acceptance tests: the create-event -> upload -> on-disk chain.

Re-targeted to the /api/v1 chunk upload API after T3 retired the legacy
SSR pages and synchronous upload endpoint (contract section 4 removed).
"""

from __future__ import annotations

import sqlite3

import pytest
from pathlib import Path
from fastapi.testclient import TestClient

from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app
from support import (
    api_create_event,
    api_login,
    complete_upload,
    init_upload,
    put_chunk,
    upload_bytes,
)

JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
TEXT_BYTES = b"this is not an image at all"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    settings = Settings()
    client = TestClient(create_app(settings))
    return client, settings


def login(client: TestClient) -> None:
    api_login(client)


def create_event(client: TestClient, name="Dinner", passcode="") -> str:
    return api_create_event(client, name=name, passcode=passcode)


def event_root(settings, event_id: str) -> Path:
    db = Database(settings.db_path)
    return settings.data_dir / db.get_event(event_id)["dir_name"]


def test_healthz(env):
    client, _ = env
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "ffmpeg": True, "libx264": True}


def test_admin_requires_login(env):
    client, _ = env
    # The old SSR root now redirects to the React admin SPA; the API
    # still gates every admin endpoint behind login.
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/admin"
    spa = client.get("/admin")
    assert spa.status_code == 200
    assert '<div id="root">' in spa.text
    api = client.get("/api/v1/admin/events")
    assert api.status_code == 401
    assert api.json()["error"]["code"] == "unauthorized"


def test_upload_chain_jpeg(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    assert len(event_id) >= 20  # unguessable id

    resp = upload_bytes(client, event_id, JPEG_BYTES, filename="IMG_0001.jpg", nickname="Alex")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["size_bytes"] == len(JPEG_BYTES)
    assert body["content_type"] == "image/jpeg"

    stored = event_root(settings, event_id) / "IMG_0001.jpg"
    assert stored.is_file()
    assert stored.read_bytes() == JPEG_BYTES

    conn = sqlite3.connect(settings.db_path)
    rows = conn.execute("SELECT event_id, uploader_label, size_bytes FROM uploads").fetchall()
    assert rows == [(event_id, "Alex", len(JPEG_BYTES))]


def test_upload_png_and_guest_page(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    page = client.get(f"/e/{event_id}")
    assert page.status_code == 200
    assert '<div id="root">' in page.text

    resp = upload_bytes(
        client, event_id, PNG_BYTES, filename="shot.png", nickname=""
    )
    assert resp.json()["ok"] is True
    stored = event_root(settings, event_id) / "shot.png"
    assert stored.is_file()


def test_rejects_non_image_without_leaving_file(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    init = init_upload(client, event_id, "notes.txt", len(TEXT_BYTES), "Alex")
    assert init.status_code == 201
    session_id = init.json()["session_id"]
    uploaded = put_chunk(client, event_id, session_id, 0, TEXT_BYTES)
    assert uploaded.status_code == 200
    resp = complete_upload(client, event_id, session_id)
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "unsupported_type"
    uploads_dir = settings.data_dir / "events" / event_id / "uploads"
    leftovers = list(uploads_dir.rglob("*")) if uploads_dir.exists() else []
    assert [p for p in leftovers if p.is_file()] == []


def test_rejects_oversize_without_leaving_file(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    big = b"\xff\xd8\xff" + b"\x00" * (2 * 1024 * 1024)  # > 1 MB test limit
    resp = upload_bytes(client, event_id, big, filename="big.jpg", nickname="Alex")
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "file_too_large"
    assert "limit" in resp.json()["error"]["message"]
    uploads_dir = settings.data_dir / "events" / event_id / "uploads"
    leftovers = list(uploads_dir.rglob("*")) if uploads_dir.exists() else []
    assert [p for p in leftovers if p.is_file()] == []


def test_magic_bytes_beat_filename(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    # PNG content with a .jpg name must be stored as PNG.
    resp = upload_bytes(
        client, event_id, PNG_BYTES, filename="lying.jpg", nickname="Alex"
    )
    assert resp.json()["ok"] is True
    assert resp.json()["content_type"] == "image/png"
    stored = event_root(settings, event_id) / "lying.png"
    assert stored.is_file()


def test_passcode_event(env):
    client, settings = env
    login(client)
    event_id = create_event(client, name="Secret", passcode="open-sesame")

    # Fresh client without the admin cookie: blocked via API; the SPA
    # shell still loads and shows the passcode gate client-side.
    guest = TestClient(create_app(settings))
    page = guest.get(f"/e/{event_id}")
    assert page.status_code == 200
    info = guest.get(f"/api/v1/events/{event_id}").json()
    assert info["requires_passcode"] is True
    assert info["unlocked"] is False
    resp = upload_bytes(
        guest, event_id, JPEG_BYTES, filename="a.jpg", nickname="Alex"
    )
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "passcode_required"

    bad = guest.post(f"/api/v1/events/{event_id}/unlock", json={"passcode": "wrong"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "invalid_passcode"

    ok = guest.post(
        f"/api/v1/events/{event_id}/unlock", json={"passcode": "open-sesame"}
    )
    assert ok.status_code == 204
    resp = upload_bytes(
        guest, event_id, JPEG_BYTES, filename="a.jpg", nickname="Alex"
    )
    assert resp.json()["ok"] is True


def test_closed_uploads_reject(env):
    client, _ = env
    login(client)
    event_id = create_event(client)
    closed = client.post(f"/api/v1/admin/events/{event_id}/toggle-upload")
    assert closed.status_code == 200
    assert closed.json() == {"upload_open": False}

    resp = upload_bytes(client, event_id, JPEG_BYTES, filename="a.jpg", nickname="Alex")
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "uploads_closed"


def test_originals_not_served_over_http(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    resp = upload_bytes(client, event_id, JPEG_BYTES, filename="a.jpg", nickname="Alex")
    assert resp.status_code == 200
    stored = next(event_root(settings, event_id).glob("*.jpg"))
    rel = stored.relative_to(settings.data_dir).as_posix()
    for guess in (f"/data/{rel}", f"/{rel}", f"/events/{event_id}/uploads/Alex/{stored.name}"):
        resp = client.get(guess)
        # v1.2 SPA fallback only serves index.html for unknown GET paths;
        # the original image bytes are never exposed.
        assert resp.status_code == 404 or (
            resp.status_code == 200
            and resp.headers["content-type"].startswith("text/html")
            and '<div id="root"></div>' in resp.text
        )
        assert not resp.content.startswith(b"\xff\xd8\xff")


def test_persistence_across_restart(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    resp = upload_bytes(client, event_id, JPEG_BYTES, filename="a.jpg", nickname="Alex")
    assert resp.status_code == 200

    # Simulate a restart: brand-new app instance on the same data dir.
    client2 = TestClient(create_app(Settings()))
    login(client2)
    listing = client2.get("/api/v1/admin/events")
    assert listing.status_code == 200
    event = next(item for item in listing.json()["events"] if item["id"] == event_id)
    assert event["name"] == "Dinner"
    # Fake JPEG bytes are accepted then fail decode; the row persists and
    # v1.2 active-only counts exclude publish_failed.
    assert event["upload_count"] == 0
    assert event["failed_count"] == 1
    uploads = client2.get(
        f"/api/v1/admin/events/{event_id}/uploads"
    ).json()["uploads"]
    assert len(uploads) == 1
    assert uploads[0]["original_filename"] == "a.jpg"
