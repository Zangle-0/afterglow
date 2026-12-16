# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T1 acceptance tests: the create-event -> upload -> on-disk chain."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from afterglow.config import Settings
from afterglow.main import create_app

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
    resp = client.post("/admin/login", data={"password": "test-admin-password"})
    assert resp.status_code == 200


def create_event(client: TestClient, name="Dinner", passcode="") -> str:
    resp = client.post(
        "/admin/events",
        data={"name": name, "passcode": passcode},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    return resp.headers["location"].rsplit("/", 1)[-1]


def test_healthz(env):
    client, _ = env
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "ffmpeg": True, "libx264": True}


def test_admin_requires_login(env):
    client, _ = env
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/admin/login"


def test_upload_chain_jpeg(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    assert len(event_id) >= 20  # unguessable id

    resp = client.post(
        f"/e/{event_id}/upload",
        files={"file": ("IMG_0001.jpg", JPEG_BYTES, "image/jpeg")},
        data={"nickname": "Alex"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["size_bytes"] == len(JPEG_BYTES)
    assert body["content_type"] == "image/jpeg"

    stored = list((settings.data_dir / "events" / event_id / "uploads" / "Alex").glob("*.jpg"))
    assert len(stored) == 1
    assert stored[0].read_bytes() == JPEG_BYTES

    conn = sqlite3.connect(settings.db_path)
    rows = conn.execute("SELECT event_id, uploader_label, size_bytes FROM uploads").fetchall()
    assert rows == [(event_id, "Alex", len(JPEG_BYTES))]


def test_upload_png_and_guest_page(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    page = client.get(f"/e/{event_id}")
    assert page.status_code == 200
    assert "Upload" in page.text or "upload" in page.text

    resp = client.post(
        f"/e/{event_id}/upload",
        files={"file": ("shot.png", PNG_BYTES, "image/png")},
        data={"nickname": ""},
    )
    assert resp.json()["ok"] is True
    stored = list((settings.data_dir / "events" / event_id / "uploads" / "guest").glob("*.png"))
    assert len(stored) == 1


def test_rejects_non_image_without_leaving_file(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    resp = client.post(
        f"/e/{event_id}/upload",
        files={"file": ("notes.txt", TEXT_BYTES, "text/plain")},
        data={"nickname": "Alex"},
    )
    assert resp.status_code == 400
    assert resp.json()["ok"] is False
    uploads_dir = settings.data_dir / "events" / event_id / "uploads"
    leftovers = list(uploads_dir.rglob("*")) if uploads_dir.exists() else []
    assert [p for p in leftovers if p.is_file()] == []


def test_rejects_oversize_without_leaving_file(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    big = b"\xff\xd8\xff" + b"\x00" * (2 * 1024 * 1024)  # > 1 MB test limit
    resp = client.post(
        f"/e/{event_id}/upload",
        files={"file": ("big.jpg", big, "image/jpeg")},
        data={"nickname": "Alex"},
    )
    assert resp.status_code == 400
    assert "limit" in resp.json()["error"]
    uploads_dir = settings.data_dir / "events" / event_id / "uploads"
    leftovers = list(uploads_dir.rglob("*")) if uploads_dir.exists() else []
    assert [p for p in leftovers if p.is_file()] == []


def test_magic_bytes_beat_filename(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    # PNG content with a .jpg name must be stored as PNG.
    resp = client.post(
        f"/e/{event_id}/upload",
        files={"file": ("lying.jpg", PNG_BYTES, "image/jpeg")},
        data={"nickname": "Alex"},
    )
    assert resp.json()["ok"] is True
    assert resp.json()["content_type"] == "image/png"
    stored = list((settings.data_dir / "events" / event_id / "uploads" / "Alex").glob("*.png"))
    assert len(stored) == 1


def test_passcode_event(env):
    client, settings = env
    login(client)
    event_id = create_event(client, name="Secret", passcode="open-sesame")

    # Fresh client without the admin cookie: blocked.
    guest = TestClient(create_app(settings))
    page = guest.get(f"/e/{event_id}")
    assert "passcode" in page.text.lower()
    resp = guest.post(
        f"/e/{event_id}/upload",
        files={"file": ("a.jpg", JPEG_BYTES, "image/jpeg")},
        data={"nickname": "Alex"},
    )
    assert resp.status_code == 401

    bad = guest.post(f"/e/{event_id}/unlock", data={"passcode": "wrong"})
    assert bad.status_code == 401

    ok = guest.post(f"/e/{event_id}/unlock", data={"passcode": "open-sesame"})
    assert ok.status_code == 200
    resp = guest.post(
        f"/e/{event_id}/upload",
        files={"file": ("a.jpg", JPEG_BYTES, "image/jpeg")},
        data={"nickname": "Alex"},
    )
    assert resp.json()["ok"] is True


def test_closed_uploads_reject(env):
    client, _ = env
    login(client)
    event_id = create_event(client)
    client.post(f"/admin/events/{event_id}/toggle-upload")

    resp = client.post(
        f"/e/{event_id}/upload",
        files={"file": ("a.jpg", JPEG_BYTES, "image/jpeg")},
        data={"nickname": "Alex"},
    )
    assert resp.status_code == 403


def test_originals_not_served_over_http(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    client.post(
        f"/e/{event_id}/upload",
        files={"file": ("a.jpg", JPEG_BYTES, "image/jpeg")},
        data={"nickname": "Alex"},
    )
    stored = next((settings.data_dir / "events" / event_id).rglob("*.jpg"))
    rel = stored.relative_to(settings.data_dir).as_posix()
    for guess in (f"/data/{rel}", f"/{rel}", f"/events/{event_id}/uploads/Alex/{stored.name}"):
        assert client.get(guess).status_code == 404


def test_persistence_across_restart(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    client.post(
        f"/e/{event_id}/upload",
        files={"file": ("a.jpg", JPEG_BYTES, "image/jpeg")},
        data={"nickname": "Alex"},
    )

    # Simulate a restart: brand-new app instance on the same data dir.
    client2 = TestClient(create_app(Settings()))
    login(client2)
    home = client2.get("/")
    assert "Dinner" in home.text
    assert "1 upload(s)" in home.text
