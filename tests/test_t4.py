# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T4 acceptance tests: messages, archive, featured, ZIP export, stats."""

from __future__ import annotations

import asyncio
import io
import ipaddress
import json
import os
import sqlite3
import time
import tracemalloc
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from afterglow import api
from afterglow import db as db_module
from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app
from support import api_login, upload_bytes, wait_until


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "25")
    monkeypatch.setenv("MAX_VIDEO_MB", "500")
    settings = Settings()
    client = TestClient(create_app(settings))
    return client, settings


def create_event_api(client, name="Dinner", passcode=""):
    body = {"name": name}
    if passcode:
        body["passcode"] = passcode
    resp = client.post("/api/v1/admin/events", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()


def post_message(client, event_id, body, nickname="Alex"):
    return client.post(
        f"/api/v1/events/{event_id}/messages",
        json={"nickname": nickname, "body": body},
    )


def list_messages(client, event_id, **params):
    return client.get(f"/api/v1/events/{event_id}/messages", params=params)


def admin_messages(client, event_id, **params):
    return client.get(
        f"/api/v1/admin/events/{event_id}/messages", params=params
    )


def upload_photo(client, event_id, color=(30, 120, 200), filename="p.jpg", nickname="Alex"):
    resp = upload_bytes(
        client, event_id, jpeg_bytes(color), filename=filename, nickname=nickname
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def jpeg_bytes(color=(30, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), color).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def t3_schema_sql() -> str:
    """Schema as shipped before T4 (no archived/featured/messages)."""
    return """
    CREATE TABLE events (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL,
        passcode_hash TEXT, upload_open INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE uploads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id TEXT NOT NULL REFERENCES events(id),
        uploader_label TEXT NOT NULL, original_filename TEXT NOT NULL,
        stored_path TEXT NOT NULL, size_bytes INTEGER NOT NULL,
        content_type TEXT NOT NULL, created_at TEXT NOT NULL,
        sha256 TEXT, status TEXT NOT NULL DEFAULT 'active',
        media_token TEXT, width INTEGER, height INTEGER, taken_at TEXT,
        pipeline_version INTEGER, kind TEXT NOT NULL DEFAULT 'photo',
        duration_s REAL, video_codec TEXT, task_state TEXT NOT NULL DEFAULT 'done');
    CREATE TABLE variants (
        upload_id INTEGER NOT NULL REFERENCES uploads(id),
        kind TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL,
        width INTEGER, height INTEGER, bytes INTEGER NOT NULL,
        PRIMARY KEY (upload_id, kind));
    CREATE TABLE tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        upload_id INTEGER NOT NULL REFERENCES uploads(id),
        type TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'queued',
        attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
    CREATE TABLE upload_sessions (
        id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES events(id),
        guest_name TEXT NOT NULL, filename TEXT NOT NULL,
        total_size INTEGER NOT NULL, received_bytes INTEGER NOT NULL DEFAULT 0,
        chunk_size INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'open',
        upload_id INTEGER, created_at TEXT NOT NULL, expires_at TEXT NOT NULL);
    """


def test_t4_migration_idempotent_on_t3_schema_preserves_old_data(tmp_path):
    data_dir = tmp_path / "data"
    stored = data_dir / "events" / "ev1" / "uploads" / "Alex" / "a.jpg"
    stored.parent.mkdir(parents=True)
    payload = jpeg_bytes()
    stored.write_bytes(payload)
    variant = data_dir / "events" / "ev1" / "published" / "1" / "thumb.jpg"
    variant.parent.mkdir(parents=True)
    variant.write_bytes(payload)
    rel_orig = stored.relative_to(data_dir).as_posix()
    rel_thumb = variant.relative_to(data_dir).as_posix()

    db_path = data_dir / "afterglow.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(t3_schema_sql())
    conn.execute(
        "INSERT INTO events (id, name, created_at, passcode_hash, upload_open)"
        " VALUES ('ev1', 'Old T3 event', '2026-01-01T00:00:00Z', NULL, 1)"
    )
    conn.execute(
        "INSERT INTO uploads (event_id, uploader_label, original_filename,"
        " stored_path, size_bytes, content_type, created_at, sha256, status,"
        " media_token, width, height, taken_at, pipeline_version, kind,"
        " duration_s, video_codec, task_state)"
        " VALUES ('ev1', 'Alex', 'a.jpg', ?, ?, 'image/jpeg',"
        " '2026-01-01T00:00:05Z', 'abc', 'active', 'tok', 320, 240, NULL,"
        " 1, 'photo', NULL, NULL, 'done')",
        (rel_orig, len(payload)),
    )
    conn.execute(
        "INSERT INTO variants (upload_id, kind, path, sha256, width, height,"
        " bytes) VALUES (1, 'thumb', ?, 'vsha', 320, 240, ?)",
        (rel_thumb, len(payload)),
    )
    conn.commit()
    conn.close()

    # First T4 boot: adds archived/featured defaults + messages table.
    db = Database(db_path)
    event = db.get_event("ev1")
    assert event["name"] == "Old T3 event"
    assert event["archived"] == 0
    upload = db.get_upload(1)
    assert upload["stored_path"] == rel_orig
    assert upload["featured"] == 0
    assert upload["status"] == "active"
    assert db.get_variant(1, "thumb")["path"] == rel_thumb
    assert stored.read_bytes() == payload
    assert variant.read_bytes() == payload

    # New messages table is usable and starts empty.
    assert db.count_messages("ev1") == 0
    msg_id = db.add_message("ev1", "Alex", "hello T4")
    assert db.get_message(msg_id)["body"] == "hello T4"
    assert db.get_message(msg_id)["status"] == "active"

    # Second boot is idempotent and preserves both old rows and new message.
    db2 = Database(db_path)
    assert db2.get_event("ev1")["archived"] == 0
    assert db2.get_upload(1)["featured"] == 0
    assert db2.get_message(msg_id)["body"] == "hello T4"
    overview = db2.get_event_overview("ev1")
    assert overview["upload_count"] == 1
    assert overview["message_count"] == 1
    assert overview["storage_bytes"] == len(payload) * 2
    assert overview["uploader_count"] == 1


# -- messages API (F1-F3) ----------------------------------------------


def test_guest_messages_create_validation_and_cleaning(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Wall")
    event_id = event["id"]
    guest = TestClient(create_app(settings))

    ok = post_message(guest, event_id, "  hello\x00 world\n\t!", " 小明 ")
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert body["event_id"] == event_id
    assert body["author_label"] == "小明"
    assert body["body"] == "hello world!"
    assert body["status"] == "active"
    assert body["id"] >= 1
    assert body["created_at"].endswith("Z")

    # Blank / control-only / 501 chars and wrong shapes are rejected.
    for bad_body in ("   ", " \x00\x01\t ", "x" * 501, "", None):
        resp = post_message(guest, event_id, bad_body)
        assert resp.status_code == 400, (bad_body, resp.text)
        assert resp.json()["error"]["code"] == "invalid_request"

    # Exactly 500 chars is allowed (no truncation of 501).
    exact = post_message(guest, event_id, "字" * 500)
    assert exact.status_code == 201
    assert len(exact.json()["body"]) == 500
    assert list_messages(guest, event_id).json()["messages"][0]["body"] == "字" * 500

    # Nickname cleaning defaults blank/symbol-only to guest; missing nickname ok.
    guest_msg = guest.post(
        f"/api/v1/events/{event_id}/messages",
        json={"body": "no nickname"},
    )
    assert guest_msg.status_code == 201
    assert guest_msg.json()["author_label"] == "guest"
    sym_msg = post_message(guest, event_id, "symbols", "!!!")
    assert sym_msg.status_code == 201
    assert sym_msg.json()["author_label"] == "guest"

    bad_shape = guest.post(
        f"/api/v1/events/{event_id}/messages", json={"body": 123}
    )
    assert bad_shape.status_code == 400


def test_guest_messages_pagination_since_and_locked_404(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Paged")
    event_id = event["id"]
    guest = TestClient(create_app(settings))
    ids = []
    for index in range(5):
        resp = post_message(guest, event_id, f"m{index}")
        assert resp.status_code == 201
        ids.append(resp.json()["id"])

    default = list_messages(guest, event_id).json()
    assert [m["id"] for m in default["messages"]] == list(reversed(ids))
    assert default["next_cursor"] is None

    page1 = list_messages(guest, event_id, limit=2).json()
    assert [m["id"] for m in page1["messages"]] == [ids[4], ids[3]]
    assert page1["next_cursor"] == ids[3]
    page2 = list_messages(
        guest, event_id, cursor=page1["next_cursor"], limit=2
    ).json()
    assert [m["id"] for m in page2["messages"]] == [ids[2], ids[1]]
    assert page2["next_cursor"] == ids[1]
    page3 = list_messages(
        guest, event_id, cursor=page2["next_cursor"], limit=2
    ).json()
    assert [m["id"] for m in page3["messages"]] == [ids[0]]
    assert page3["next_cursor"] is None

    # since is ascending, cursor is ignored when both are present.
    inc = list_messages(guest, event_id, since=ids[0], cursor=ids[4]).json()
    assert [m["id"] for m in inc["messages"]] == ids[1:]
    step1 = list_messages(guest, event_id, since=ids[0], limit=2).json()
    assert [m["id"] for m in step1["messages"]] == [ids[1], ids[2]]
    assert step1["next_cursor"] == ids[2]
    step2 = list_messages(guest, event_id, since=step1["next_cursor"]).json()
    assert [m["id"] for m in step2["messages"]] == ids[3:]

    for bad in ({"limit": 0}, {"limit": "x"}, {"cursor": -1}, {"since": "x"}):
        resp = list_messages(guest, event_id, **bad)
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "invalid_request"

    # Locked event: GET and POST are identical 404 to missing event.
    locked = create_event_api(client, "Locked", "secret")
    locked_id = locked["id"]
    locked_get = list_messages(guest, locked_id)
    missing_get = list_messages(guest, "does-not-exist")
    assert locked_get.status_code == missing_get.status_code == 404
    assert locked_get.json() == missing_get.json() == {
        "error": {"code": "not_found", "message": "Not found."}
    }
    locked_post = post_message(guest, locked_id, "hi")
    missing_post = post_message(guest, "does-not-exist", "hi")
    assert locked_post.status_code == missing_post.status_code == 404
    assert locked_post.json() == missing_post.json()
    # Unlock then post works.
    assert guest.post(
        f"/api/v1/events/{locked_id}/unlock", json={"passcode": "secret"}
    ).status_code == 204
    assert post_message(guest, locked_id, "unlocked hi").status_code == 201


def test_message_rate_limit_and_xff_buckets(env):
    client, settings = env
    settings.trusted_proxy_cidrs = (ipaddress.ip_network("198.51.100.0/24"),)
    shared_app = create_app(settings)
    admin = TestClient(shared_app, client=("198.51.100.40", 5000))
    api_login(admin)
    event = create_event_api(admin, "Rate Wall")
    event_id = event["id"]
    guest = TestClient(shared_app, client=("198.51.100.41", 5000))
    for index in range(10):
        resp = post_message(guest, event_id, f"msg {index}")
        assert resp.status_code == 201, (index, resp.text)
    eleventh = post_message(guest, event_id, "msg 10")
    assert eleventh.status_code == 429
    assert eleventh.json()["error"]["code"] == "rate_limited"
    # Fresh XFF first hop gets its own bucket; same first hop shares it.
    fresh = post_message(
        guest,
        event_id,
        "forwarded",
        "Forwarded",
    )
    assert fresh.status_code == 429
    xff = {"X-Forwarded-For": "203.0.113.50, 10.0.0.1"}
    resp = guest.post(
        f"/api/v1/events/{event_id}/messages",
        json={"nickname": "Fwd", "body": "hello"},
        headers=xff,
    )
    assert resp.status_code == 201


def test_admin_messages_delete_restore_and_filters(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Moderate")
    event_id = event["id"]
    other = create_event_api(client, "Other")
    guest = TestClient(create_app(settings))
    ids = []
    for index in range(3):
        resp = post_message(guest, event_id, f"body {index}")
        assert resp.status_code == 201
        ids.append(resp.json()["id"])

    all_msgs = admin_messages(client, event_id).json()
    assert [m["id"] for m in all_msgs["messages"]] == list(reversed(ids))
    assert all_msgs["next_cursor"] is None

    deleted = client.post(
        f"/api/v1/admin/events/{event_id}/messages/{ids[0]}/delete"
    )
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "deleted"
    # Idempotent delete.
    assert client.post(
        f"/api/v1/admin/events/{event_id}/messages/{ids[0]}/delete"
    ).json()["status"] == "deleted"
    # Guest list hides deleted, host list/filter sees it.
    assert [m["id"] for m in list_messages(guest, event_id).json()["messages"]] == list(reversed(ids[1:]))
    active = admin_messages(client, event_id, status="active").json()
    assert [m["id"] for m in active["messages"]] == list(reversed(ids[1:]))
    deleted_list = admin_messages(client, event_id, status="deleted").json()
    assert [m["id"] for m in deleted_list["messages"]] == [ids[0]]
    # Admin cursor pagination desc.
    paged = admin_messages(client, event_id, limit=1).json()
    assert [m["id"] for m in paged["messages"]] == [ids[2]]
    assert paged["next_cursor"] == ids[2]

    restored = client.post(
        f"/api/v1/admin/events/{event_id}/messages/{ids[0]}/restore"
    )
    assert restored.status_code == 200
    assert restored.json()["status"] == "active"
    assert len(list_messages(guest, event_id).json()["messages"]) == 3

    assert admin_messages(client, event_id, status="bogus").status_code == 400
    assert admin_messages(client, "missing").status_code == 404
    assert client.post(
        f"/api/v1/admin/events/{other['id']}/messages/{ids[0]}/delete"
    ).status_code == 404
    assert client.post(
        f"/api/v1/admin/events/{event_id}/messages/99999/delete"
    ).status_code == 404
    assert client.post(
        f"/api/v1/admin/events/{event_id}/messages/nope/delete"
    ).json()["error"]["code"] == "invalid_request"
    anon = TestClient(create_app(settings))
    assert anon.get(f"/api/v1/admin/events/{event_id}/messages").status_code == 401


# -- archive, featured and event stats (A6, A11, A12) ------------------


def test_archive_blocks_upload_and_messages_but_reads_continue(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Archive Me")
    event_id = event["id"]
    guest = TestClient(create_app(settings))

    photo = upload_photo(client, event_id)
    msg = post_message(guest, event_id, "kept message")
    assert msg.status_code == 201

    # Open chunk session before archive.
    init = guest.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": "a.jpg", "total_size": 10, "nickname": "Alex"},
    )
    assert init.status_code == 201
    session_id = init.json()["session_id"]
    assert guest.put(
        f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/0",
        content=b"0123456789",
        headers={"Content-Type": "application/octet-stream"},
    ).status_code == 200

    archived = client.post(f"/api/v1/admin/events/{event_id}/archive")
    assert archived.status_code == 200, archived.text
    body = archived.json()
    assert body["archived"] is True
    assert body["id"] == event_id
    # Idempotent archive.
    again = client.post(f"/api/v1/admin/events/{event_id}/archive")
    assert again.status_code == 200 and again.json()["archived"] is True

    # Open sessions aborted -> chunk/complete session_closed.
    db = Database(settings.db_path)
    assert db.get_upload_session(event_id, session_id)["state"] == "aborted"
    closed_chunk = guest.put(
        f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/0",
        content=b"0123456789",
        headers={"Content-Type": "application/octet-stream"},
    )
    assert closed_chunk.status_code == 409
    assert closed_chunk.json()["error"]["code"] == "session_closed"

    # New uploads and messages are 403 event_closed (even if upload_open true).
    refused_init = guest.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": "b.jpg", "total_size": 10, "nickname": "Alex"},
    )
    assert refused_init.status_code == 403
    assert refused_init.json()["error"]["code"] == "event_closed"
    refused_msg = post_message(guest, event_id, "blocked")
    assert refused_msg.status_code == 403
    assert refused_msg.json()["error"]["code"] == "event_closed"

    # Reads continue: gallery, messages list, media.
    gallery = guest.get(f"/api/v1/events/{event_id}/gallery")
    assert gallery.status_code == 200
    assert [u["id"] for u in gallery.json()["uploads"]] == [photo["id"]]
    messages = list_messages(guest, event_id)
    assert messages.status_code == 200
    assert [m["id"] for m in messages.json()["messages"]] == [msg.json()["id"]]
    detail = client.get(f"/api/v1/admin/events/{event_id}").json()
    assert detail["archived"] is True
    assert client.get(f"/api/v1/events/{event_id}").json()["archived"] is True

    # Unarchive restores writes; upload_open was untouched.
    unarchived = client.post(f"/api/v1/admin/events/{event_id}/unarchive")
    assert unarchived.status_code == 200
    assert unarchived.json()["archived"] is False
    assert client.post(f"/api/v1/admin/events/{event_id}/unarchive").json()["archived"] is False
    ok_init = guest.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": "b.jpg", "total_size": 10, "nickname": "Alex"},
    )
    assert ok_init.status_code == 201
    assert post_message(guest, event_id, "after unarchive").status_code == 201

    # Auth / missing errors.
    assert client.post("/api/v1/admin/events/missing/archive").status_code == 404
    assert client.post("/api/v1/admin/events/missing/unarchive").status_code == 404
    anon = TestClient(create_app(settings))
    assert anon.post(f"/api/v1/admin/events/{event_id}/archive").status_code == 401


def test_archive_with_closed_upload_keeps_v12_uploads_closed_semantics(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Closed")
    event_id = event["id"]
    guest = TestClient(create_app(settings))
    assert client.post(f"/api/v1/admin/events/{event_id}/toggle-upload").status_code == 200
    # v1.2 semantics preserved when not archived: uploads_closed; messages event_closed.
    init = guest.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": "a.jpg", "total_size": 10, "nickname": "Alex"},
    )
    assert init.status_code == 403
    assert init.json()["error"]["code"] == "uploads_closed"
    msg = post_message(guest, event_id, "closed")
    assert msg.status_code == 403
    assert msg.json()["error"]["code"] == "event_closed"

    client.post(f"/api/v1/admin/events/{event_id}/archive")
    init2 = guest.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": "a.jpg", "total_size": 10, "nickname": "Alex"},
    )
    assert init2.status_code == 403
    assert init2.json()["error"]["code"] == "event_closed"
    client.post(f"/api/v1/admin/events/{event_id}/unarchive")
    init3 = guest.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": "a.jpg", "total_size": 10, "nickname": "Alex"},
    )
    assert init3.status_code == 403
    assert init3.json()["error"]["code"] == "uploads_closed"


def test_feature_unfeature_and_featured_first_gallery(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Featured")
    event_id = event["id"]
    guest = TestClient(create_app(settings))
    other = create_event_api(client, "Other")
    ids = [
        upload_photo(client, event_id, (i * 40, 80, 160), f"p{i}.jpg")["id"]
        for i in range(3)
    ]
    assert ids == sorted(ids)

    default = guest.get(f"/api/v1/events/{event_id}/gallery").json()["uploads"]
    assert [u["id"] for u in default] == [ids[2], ids[1], ids[0]]
    assert all(u["featured"] is False for u in default)

    featured = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{ids[0]}/feature"
    )
    assert featured.status_code == 200
    assert featured.json()["featured"] is True
    # Idempotent feature.
    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{ids[0]}/feature"
    ).json()["featured"] is True

    still_default = guest.get(f"/api/v1/events/{event_id}/gallery").json()["uploads"]
    assert [u["id"] for u in still_default] == [ids[2], ids[1], ids[0]]
    assert next(u for u in still_default if u["id"] == ids[0])["featured"] is True

    fav_first = guest.get(
        f"/api/v1/events/{event_id}/gallery", params={"featured_first": 1}
    ).json()["uploads"]
    assert [u["id"] for u in fav_first] == [ids[0], ids[2], ids[1]]
    # Add a second featured: within featured group still id desc.
    client.post(f"/api/v1/admin/events/{event_id}/uploads/{ids[1]}/feature")
    fav_first2 = guest.get(
        f"/api/v1/events/{event_id}/gallery", params={"featured_first": 1}
    ).json()["uploads"]
    assert [u["id"] for u in fav_first2] == [ids[1], ids[0], ids[2]]

    unfav = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{ids[0]}/unfeature"
    )
    assert unfav.status_code == 200
    assert unfav.json()["featured"] is False
    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{ids[0]}/unfeature"
    ).json()["featured"] is False
    fav_first3 = guest.get(
        f"/api/v1/events/{event_id}/gallery", params={"featured_first": 1}
    ).json()["uploads"]
    assert [u["id"] for u in fav_first3] == [ids[1], ids[2], ids[0]]

    # Errors: wrong event / missing / malformed / anonymous.
    assert client.post(
        f"/api/v1/admin/events/{other['id']}/uploads/{ids[0]}/feature"
    ).status_code == 404
    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/99999/feature"
    ).status_code == 404
    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/nope/feature"
    ).json()["error"]["code"] == "invalid_request"
    anon = TestClient(create_app(settings))
    assert anon.post(
        f"/api/v1/admin/events/{event_id}/uploads/{ids[0]}/feature"
    ).status_code == 401


def test_event_stats_fields_match_known_data(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Stats")
    event_id = event["id"]
    guest = TestClient(create_app(settings))

    alex1 = upload_photo(client, event_id, (10, 20, 30), "a1.jpg", "Alex")
    bea = upload_photo(client, event_id, (40, 50, 60), "b1.jpg", "Bea")
    # Failed upload does not count in active stats.
    broken = upload_bytes(
        client,
        event_id,
        b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9",
        filename="bad.jpg",
        nickname="Cy",
    ).json()
    # Deleted upload does not count either.
    deleted = upload_photo(client, event_id, (70, 80, 90), "d1.jpg", "Dee")
    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{deleted['id']}/delete"
    ).status_code == 200

    m1 = post_message(guest, event_id, "one", "Alex").json()
    m2 = post_message(guest, event_id, "two", "Bea").json()
    assert client.post(
        f"/api/v1/admin/events/{event_id}/messages/{m1['id']}/delete"
    ).status_code == 200

    db = Database(settings.db_path)
    expected_storage = 0
    for upload_id in (alex1["id"], bea["id"]):
        row = db.get_upload(upload_id)
        expected_storage += row["size_bytes"]
        expected_storage += sum(v["bytes"] for v in db.list_variants(upload_id))

    detail = client.get(f"/api/v1/admin/events/{event_id}").json()
    assert detail["photo_count"] == 2
    assert detail["video_count"] == 0
    assert detail["upload_count"] == 2
    assert detail["failed_count"] == 1
    assert detail["message_count"] == 1
    assert detail["uploader_count"] == 2
    assert detail["storage_bytes"] == expected_storage
    assert detail["archived"] is False

    # Event list has archived/message_count (stats remain detail-only).
    listing = client.get("/api/v1/admin/events").json()["events"]
    item = next(e for e in listing if e["id"] == event_id)
    assert item["archived"] is False
    assert item["message_count"] == 1
    assert "storage_bytes" not in item
    assert "uploader_count" not in item

    # Guest event info exposes archived/message_count for UI state.
    info = guest.get(f"/api/v1/events/{event_id}").json()
    assert info["archived"] is False
    assert info["message_count"] == 1

    # Delete a message restores message_count to 1 (already m1 deleted) and
    # creating another active message increments it; restoring m1 increments.
    post_message(guest, event_id, "three", "Cy")
    assert client.get(f"/api/v1/admin/events/{event_id}").json()["message_count"] == 2
    assert db.count_messages(event_id, active_only=False) == 3


# -- ZIP export (A10) ---------------------------------------------------


def test_export_zip_groups_by_uploader_and_excludes_inactive(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Zip Event")
    event_id = event["id"]
    db = Database(settings.db_path)

    alex1 = upload_photo(client, event_id, (1, 2, 3), "a.jpg", "Alex")
    alex2 = upload_photo(client, event_id, (4, 5, 6), "b.jpg", "Alex")
    bea = upload_photo(client, event_id, (7, 8, 9), "b.jpg", "Bea")
    broken = upload_bytes(
        client,
        event_id,
        b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9",
        filename="bad.jpg",
        nickname="Cy",
    ).json()
    deleted = upload_photo(client, event_id, (10, 11, 12), "d.jpg", "Dee")
    assert client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{deleted['id']}/delete"
    ).status_code == 200

    resp = client.get(f"/api/v1/admin/events/{event_id}/export.zip")
    assert resp.status_code == 200, resp.text[:300]
    assert resp.headers["content-type"].startswith("application/zip")
    assert resp.headers["content-disposition"] == (
        f'attachment; filename="afterglow-{event_id}.zip"'
    )
    archive = zipfile.ZipFile(io.BytesIO(resp.content))
    names = set(archive.namelist())
    expected = {
        f"Alex/{alex1['id']}_a.jpg",
        f"Alex/{alex2['id']}_b.jpg",
        f"Bea/{bea['id']}_b.jpg",
    }
    assert names == expected
    # Exact original bytes (active originals, not variants) are inside.
    for upload, arcname in (
        (alex1, f"Alex/{alex1['id']}_a.jpg"),
        (alex2, f"Alex/{alex2['id']}_b.jpg"),
        (bea, f"Bea/{bea['id']}_b.jpg"),
    ):
        row = db.get_upload(upload["id"])
        assert archive.read(arcname) == (settings.data_dir / row["stored_path"]).read_bytes()
    assert all(not n.startswith("Cy/") and not n.startswith("Dee/") for n in names)
    assert all("bad.jpg" not in n for n in names)

    # Empty events (or only deleted ones) answer unified 404 not_found.
    empty = create_event_api(client, "Empty Zip")
    no_files = client.get(f"/api/v1/admin/events/{empty['id']}/export.zip")
    assert no_files.status_code == 404
    assert no_files.json()["error"]["code"] == "not_found"
    only_deleted = create_event_api(client, "Only Deleted")
    d = upload_photo(client, only_deleted["id"])
    client.post(
        f"/api/v1/admin/events/{only_deleted['id']}/uploads/{d['id']}/delete"
    )
    assert client.get(
        f"/api/v1/admin/events/{only_deleted['id']}/export.zip"
    ).status_code == 404
    assert client.get("/api/v1/admin/events/missing/export.zip").status_code == 404
    anon = TestClient(create_app(settings))
    assert anon.get(f"/api/v1/admin/events/{event_id}/export.zip").status_code == 401


def test_export_zip_streams_many_files(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Big Zip")
    event_id = event["id"]
    db = Database(settings.db_path)
    payload = jpeg_bytes((90, 90, 90))
    for index in range(55):
        label = f"User{index % 4}"
        rel = f"events/{event_id}/uploads/{label}/{index}.jpg"
        path = settings.data_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload + bytes([index]))
        db.add_upload(
            event_id=event_id,
            uploader_label=label,
            original_filename=f"photo{index}.jpg",
            stored_path=rel,
            size_bytes=len(payload) + 1,
            content_type="image/jpeg",
            sha256=f"sha{index}",
            kind="photo",
            task_state="done",
            status="active",
        )

    with client.stream(
        "GET", f"/api/v1/admin/events/{event_id}/export.zip"
    ) as resp:
        assert resp.status_code == 200
        assert "content-length" not in resp.headers
        body = b"".join(resp.iter_bytes())
    archive = zipfile.ZipFile(io.BytesIO(body))
    assert len(archive.namelist()) == 55
    assert all("/" in name for name in archive.namelist())
    assert archive.testzip() is None


def test_export_zip_sanitizes_traversal_filename(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Zip Safe")
    event_id = event["id"]
    upload = upload_photo(client, event_id, filename="../evil.jpg", nickname="Alex")
    resp = client.get(f"/api/v1/admin/events/{event_id}/export.zip")
    assert resp.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(resp.content))
    names = archive.namelist()
    assert names == [f"Alex/{upload['id']}_evil.jpg"]
    assert all(".." not in name for name in names)


def test_export_zip_stream_memory_stays_bounded(tmp_path):
    data_dir = tmp_path / "data"
    payload = os.urandom(64 * 1024)
    uploads = []
    for index in range(80):
        rel = f"events/ev/uploads/User/{index}.jpg"
        path = data_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        uploads.append(
            {
                "id": index + 1,
                "uploader_label": "User",
                "original_filename": f"photo{index}.jpg",
                "stored_path": rel,
            }
        )

    async def consume():
        total = 0
        chunks = 0
        async for chunk in api.stream_zip_export(uploads, data_dir):
            total += len(chunk)
            chunks += 1
        return total, chunks

    tracemalloc.start()
    try:
        total, chunks = asyncio.run(consume())
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    # 80 * 64 KiB incompressible originals = ~5.2 MB; a fully buffered
    # archive would peak above that. Streaming keeps peak far lower.
    assert total > 5 * 1024 * 1024
    assert chunks > 10
    assert peak < 4 * 1024 * 1024, f"peak {peak} bytes suggests full buffering"


# -- final T4 contract edge tests --------------------------------------


def test_t4_message_default_limit_and_cap(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Many Messages")
    event_id = event["id"]
    db = Database(settings.db_path)
    for index in range(105):
        db.add_message(event_id, "Alex", f"m{index}")
    guest = TestClient(create_app(settings))

    default = list_messages(guest, event_id).json()
    assert len(default["messages"]) == 30
    assert default["next_cursor"] is not None
    # limit is capped at 100 for messages.
    capped = list_messages(guest, event_id, limit=500).json()
    assert len(capped["messages"]) == 100
    assert capped["next_cursor"] is not None
    rest = list_messages(
        guest, event_id, cursor=capped["next_cursor"], limit=100
    ).json()
    assert len(rest["messages"]) == 5
    assert rest["next_cursor"] is None
    admin_default = admin_messages(client, event_id).json()
    assert len(admin_default["messages"]) == 30
    assert len(admin_messages(client, event_id, limit=500).json()["messages"]) == 100


def test_t4_contract_v13_guest_event_archived_and_message_count(env):
    client, settings = env
    api_login(client)
    event = create_event_api(client, "Info")
    event_id = event["id"]
    guest = TestClient(create_app(settings))
    assert post_message(guest, event_id, "one").status_code == 201
    assert post_message(guest, event_id, "two").status_code == 201
    info = guest.get(f"/api/v1/events/{event_id}").json()
    assert info["archived"] is False
    assert info["message_count"] == 2
    archived = client.post(f"/api/v1/admin/events/{event_id}/archive").json()
    assert archived["archived"] is True
    assert archived["message_count"] == 2
    assert guest.get(f"/api/v1/events/{event_id}").json()["archived"] is True
    # Upload init and message post are event_closed while archived; gallery/list read.
    init = guest.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": "a.jpg", "total_size": 10, "nickname": "Alex"},
    )
    assert init.status_code == 403
    assert init.json()["error"]["code"] == "event_closed"
    post = post_message(guest, event_id, "three")
    assert post.status_code == 403
    assert post.json()["error"]["code"] == "event_closed"
    assert list_messages(guest, event_id).status_code == 200
    assert guest.get(f"/api/v1/events/{event_id}/gallery").status_code == 200
