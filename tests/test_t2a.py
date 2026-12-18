# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T2a acceptance tests: publish pipeline, media auth, sweep, GPS.

Maps to the five baseline acceptances:
1. same-name replacement refreshes variants (hash manifest)
2. deleted uploads' variants are unreachable and swept
3. GPS-bearing photos publish with no GPS in any variant
4. HEIC publishes only as transcoded JPEG, original unreachable
5. full suite green (run together with T1 + third_party tests)
"""

from __future__ import annotations

import hashlib
import io
import logging
import sqlite3
import struct
import time

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pillow_heif import register_heif_opener

from afterglow import pipeline
from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app
from afterglow.uploads import detect_kind
from support import api_create_event, api_login, upload_bytes

register_heif_opener()

GPS_IFD = 0x8825
FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200 + b"\xff\xd9"


# -- image builders ---------------------------------------------------


def build_gps_exif() -> bytes:
    """Minimal TIFF EXIF with a GPS IFD (adapted from the T2a probe)."""
    header = b"II" + struct.pack("<H", 42) + struct.pack("<I", 8)
    gps_ifd_off = 8 + 18
    data_off = gps_ifd_off + 54
    ifd0 = (
        struct.pack("<H", 1)
        + struct.pack("<HHI", 0x8825, 4, 1)
        + struct.pack("<I", gps_ifd_off)
        + struct.pack("<I", 0)
    )
    lat = struct.pack("<IIIIII", 22, 1, 32, 1, 3000, 100)
    lon = struct.pack("<IIIIII", 114, 1, 3, 1, 1500, 100)
    gps = struct.pack("<H", 4)
    gps += struct.pack("<HHI", 1, 2, 2) + b"N\x00\x00\x00"
    gps += struct.pack("<HHI", 2, 5, 3) + struct.pack("<I", data_off)
    gps += struct.pack("<HHI", 3, 2, 2) + b"E\x00\x00\x00"
    gps += struct.pack("<HHI", 4, 5, 3) + struct.pack("<I", data_off + 24)
    gps += struct.pack("<I", 0)
    return header + ifd0 + gps + lat + lon


def jpeg_bytes(size=(320, 240), color=(200, 80, 40), gps=False) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "JPEG", quality=90)
    data = buffer.getvalue()
    if gps:
        app1 = b"Exif\x00\x00" + build_gps_exif()
        segment = b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1
        data = data[:2] + segment + data[2:]
    return data


def png_bytes(size=(320, 240), color=(40, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def heic_bytes(size=(320, 240), color=(40, 120, 200), gps=False) -> bytes:
    buffer = io.BytesIO()
    image = Image.new("RGB", size, color)
    if gps:
        image.save(buffer, "HEIF", exif=b"Exif\x00\x00" + build_gps_exif())
    else:
        image.save(buffer, "HEIF")
    return buffer.getvalue()


def gps_tags(data: bytes) -> dict:
    with Image.open(io.BytesIO(data)) as image:
        try:
            return dict(image.getexif().get_ifd(GPS_IFD))
        except Exception:
            return {}


# -- fixtures ---------------------------------------------------------


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "25")
    settings = Settings()
    client = TestClient(create_app(settings))
    return client, settings


def login(client: TestClient) -> None:
    api_login(client)


def create_event(client: TestClient, name="Dinner", passcode="") -> str:
    return api_create_event(client, name=name, passcode=passcode)


def upload(client, event_id, data, filename="IMG_0001.jpg", ctype="image/jpeg", nickname="Alex"):
    resp = upload_bytes(
        client, event_id, data, filename=filename, nickname=nickname
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def db_of(settings) -> Database:
    return Database(settings.db_path)


def media_url(event_id, token, kind):
    return f"/media/{event_id}/{token}/{kind}"


# -- step 3: data layer ----------------------------------------------


def test_migration_idempotent_and_backfill(tmp_path):
    data_dir = tmp_path / "data"
    stored = data_dir / "events" / "ev1" / "uploads" / "Alex" / "a.jpg"
    stored.parent.mkdir(parents=True)
    payload = jpeg_bytes()
    stored.write_bytes(payload)

    # Build a T1-schema database by hand.
    conn = sqlite3.connect(data_dir / "afterglow.db")
    conn.executescript(
        """
        CREATE TABLE events (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL,
            passcode_hash TEXT, upload_open INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE uploads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL REFERENCES events(id),
            uploader_label TEXT NOT NULL, original_filename TEXT NOT NULL,
            stored_path TEXT NOT NULL, size_bytes INTEGER NOT NULL,
            content_type TEXT NOT NULL, created_at TEXT NOT NULL);
        INSERT INTO events VALUES ('ev1', 'Old', '2026-01-01T00:00:00Z', NULL, 1);
        INSERT INTO uploads (event_id, uploader_label, original_filename,
            stored_path, size_bytes, content_type, created_at)
            VALUES ('ev1', 'Alex', 'a.jpg', 'events/ev1/uploads/Alex/a.jpg',
                    123, 'image/jpeg', '2026-01-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    db = Database(data_dir / "afterglow.db")
    upload_row = db.get_upload(1)
    assert upload_row["uploader_label"] == "Alex"  # T1 data kept
    assert upload_row["status"] == "active"
    assert upload_row["media_token"] and len(upload_row["media_token"]) >= 22
    assert upload_row["sha256"] == hashlib.sha256(payload).hexdigest()
    assert db.list_variants(1) == []

    # Second startup: no error, backfill stable.
    db2 = Database(data_dir / "afterglow.db")
    assert db2.get_upload(1)["media_token"] == upload_row["media_token"]


# -- step 4: pipeline -------------------------------------------------


def test_upload_jpeg_publishes_variants(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, jpeg_bytes(size=(1600, 1200)))
    assert body["published"] is True

    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    assert row["status"] == "active"
    assert (row["width"], row["height"]) == (1600, 1200)
    assert row["pipeline_version"] == pipeline.PIPELINE_VERSION

    variants = {v["kind"]: v for v in db.list_variants(row["id"])}
    assert set(variants) == {"publish", "large", "medium", "thumb"}
    assert variants["large"]["width"] == 1600
    assert variants["medium"]["width"] == 1280
    assert variants["thumb"]["width"] == 480
    for variant in variants.values():
        path = settings.data_dir / variant["path"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == variant["sha256"]

    resp = client.get(media_url(event_id, row["media_token"], "thumb"))
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/jpeg")
    assert resp.headers["cache-control"] == "private, max-age=3600, must-revalidate"


def test_upload_png_publishes_png_variant(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, png_bytes(), "shot.png", "image/png")
    assert body["published"] is True

    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    publish = db.get_variant(row["id"], "publish")
    assert publish["path"].endswith("publish.png")
    resp = client.get(media_url(event_id, row["media_token"], "publish"))
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/png")


def test_upload_heic_publishes_only_transcoded_jpeg(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, heic_bytes(), "IMG_0002.heic", "image/heic")
    assert body["published"] is True
    assert body["content_type"] == "image/heic"

    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    publish = db.get_variant(row["id"], "publish")
    assert publish["path"].endswith("publish.jpg")
    published = (settings.data_dir / publish["path"]).read_bytes()
    assert published.startswith(b"\xff\xd8\xff")  # JPEG, not HEIC

    # The HEIC original has no public/static route; guessed paths never
    # return the image bytes (v1.2 SPA fallback may return index.html).
    stored = settings.data_dir / row["stored_path"]
    rel = stored.relative_to(settings.data_dir).as_posix()
    for guess in (f"/data/{rel}", f"/{rel}"):
        resp = client.get(guess)
        assert resp.status_code == 404 or (
            resp.status_code == 200
            and resp.headers["content-type"].startswith("text/html")
            and '<div id="root"></div>' in resp.text
        )
        assert resp.content != stored.read_bytes()
        assert not resp.content.startswith(b"\xff\xd8\xff")
    # T2b opens the host-only original download endpoint.
    assert client.get(f"/media/{event_id}/{row['media_token']}/original").status_code == 200


@pytest.mark.parametrize(
    "header,expected",
    [
        (b"\x00\x00\x00\x18ftypheic", "heic"),
        (b"\x00\x00\x00\x18ftypheix", "heic"),
        (b"\x00\x00\x00\x18ftypmif1", "heic"),
        (b"\x00\x00\x00\x18ftypmsf1", "heic"),
        (b"\x00\x00\x00\x18ftypmp42", "video"),
        (b"\x00\x00\x00\x18ftypisom", "video"),
        (b"\x00\x00\x00\x18ftypavc1", "video"),
        (b"\xff\xd8\xff\xe0", "jpeg"),
        (b"\x89PNG\r\n\x1a\n", "png"),
        (b"GIF89a", None),
    ],
)
def test_detect_kind_brands(header, expected):
    assert detect_kind(header) == expected


def test_mp4_ftyp_upload_rejected(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 100
    resp = upload_bytes(client, event_id, mp4, filename="clip.mp4", nickname="Alex")
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "unsupported_type"
    assert db_of(settings).count_uploads(event_id) == 0


def test_publish_failed_visible_to_host(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, FAKE_JPEG)
    assert body["ok"] is True
    assert body["published"] is False

    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    assert row["status"] == "publish_failed"
    assert db.list_variants(row["id"]) == []
    assert client.get(media_url(event_id, row["media_token"], "thumb")).status_code == 404

    listing = client.get(f"/api/v1/admin/events/{event_id}/uploads").json()
    failed = next(item for item in listing["uploads"] if item["id"] == row["id"])
    assert failed["status"] == "publish_failed"
    assert failed["original_filename"] == "IMG_0001.jpg"
    assert failed["failure_code"] in pipeline.FAILURE_CODES


def test_large_image_processing_time(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    # Noisy 4000x3000 photo: hard to compress, several MB on the wire.
    import os

    noisy = Image.frombytes("RGB", (4000, 3000), os.urandom(4000 * 3000 * 3))
    buffer = io.BytesIO()
    noisy.save(buffer, "JPEG", quality=92)
    payload = buffer.getvalue()

    start = time.perf_counter()
    body = upload(client, event_id, payload, "big.jpg")
    elapsed = time.perf_counter() - start
    assert body["published"] is True
    assert elapsed < 10.0


# -- step 5: media auth ----------------------------------------------


def test_media_auth_passcode_event(env):
    client, settings = env
    login(client)
    event_id = create_event(client, name="Secret", passcode="open-sesame")
    body = upload(client, event_id, jpeg_bytes())
    db = db_of(settings)
    token = db.get_upload(body["upload_id"])["media_token"]

    guest = TestClient(create_app(settings))
    # Locked: 404, not 401 (no existence leak).
    assert guest.get(media_url(event_id, token, "thumb")).status_code == 404
    # Wrong token and wrong kind are also 404.
    assert guest.get(media_url(event_id, "wrong-token", "thumb")).status_code == 404
    assert client.get(media_url(event_id, token, "original")).status_code == 200
    assert client.get(media_url("no-such-event", token, "thumb")).status_code == 404

    unlock = guest.post(
        f"/api/v1/events/{event_id}/unlock", json={"passcode": "open-sesame"}
    )
    assert unlock.status_code == 204
    assert guest.get(media_url(event_id, token, "thumb")).status_code == 200
    # Guest unlock cookie can never download the original.
    assert guest.get(media_url(event_id, token, "original")).status_code == 404
    # Host session works without the event cookie.
    assert client.get(media_url(event_id, token, "publish")).status_code == 200


def test_media_no_passcode_event_token_only(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, jpeg_bytes())
    token = db_of(settings).get_upload(body["upload_id"])["media_token"]

    guest = TestClient(create_app(settings))
    assert guest.get(media_url(event_id, token, "medium")).status_code == 200
    assert guest.get(media_url(event_id, token + "x", "medium")).status_code == 404


# -- step 6: delete, restore, sweep -----------------------------------


def test_delete_removes_variants_and_restore_regenerates(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, jpeg_bytes())
    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    token = row["media_token"]
    event_dir = settings.data_dir / db.get_event(event_id)["dir_name"]
    published_dir = event_dir / ".published" / str(row["id"])
    assert len(list(published_dir.iterdir())) == 4

    resp = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{row['id']}/delete"
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "deleted"
    for kind in ("publish", "large", "medium", "thumb"):
        assert client.get(media_url(event_id, token, kind)).status_code == 404
    assert not published_dir.exists() or list(published_dir.iterdir()) == []
    # Original kept for restore.
    assert (settings.data_dir / row["stored_path"]).is_file()
    assert db.get_upload(row["id"])["status"] == "deleted"

    resp = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{row['id']}/restore"
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "active"
    assert client.get(media_url(event_id, token, "thumb")).status_code == 200
    assert db.get_upload(row["id"])["status"] == "active"


def test_sweep_removes_orphans_on_restart(env, caplog):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, jpeg_bytes())
    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    event_dir = settings.data_dir / db.get_event(event_id)["dir_name"]
    published_dir = event_dir / ".published" / str(row["id"])

    orphan = published_dir / "orphan.jpg"
    orphan.write_bytes(b"orphan")
    leftover = published_dir / ("thumb.jpg" + ".fussel-tmp")
    leftover.write_bytes(b"partial")
    stray_dir = event_dir / ".published" / "999"
    stray_dir.mkdir(parents=True)
    (stray_dir / "publish.jpg").write_bytes(b"stray")

    # Restart: a fresh app instance sweeps at startup.
    TestClient(create_app(Settings()))
    assert not orphan.exists()
    assert not leftover.exists()
    assert not stray_dir.exists()
    # The real variants survive the sweep.
    assert (published_dir / "thumb.jpg").is_file()

    with caplog.at_level(logging.INFO, logger="afterglow.pipeline"):
        result = pipeline.sweep_event(db, settings.data_dir, event_id)
    assert result["removed"] == 0 and result["regenerated"] == 0
    assert result["motion_hits"] == 0 and result["audit_failed"] == 0
    assert "sweep event" in caplog.text


def test_hash_replacement_refreshes_variants(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, jpeg_bytes(color=(200, 80, 40)))
    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    before = db.get_variant(row["id"], "thumb")["sha256"]

    # Unchanged content: pipeline skips (hash + version match).
    result = pipeline.process_upload(db, settings.data_dir, row["id"])
    assert result["skipped"] is True
    assert db.get_variant(row["id"], "thumb")["sha256"] == before

    # Same stored filename, different bytes: hash forces a refresh.
    original = settings.data_dir / row["stored_path"]
    original.write_bytes(jpeg_bytes(color=(40, 200, 80)))
    result = pipeline.process_upload(db, settings.data_dir, row["id"])
    assert result["skipped"] is False
    after = db.get_variant(row["id"], "thumb")["sha256"]
    assert after != before


def test_sweep_regenerates_missing_variant(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    body = upload(client, event_id, jpeg_bytes())
    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    thumb = settings.data_dir / db.get_variant(row["id"], "thumb")["path"]
    thumb.unlink()

    result = pipeline.sweep_event(db, settings.data_dir, event_id)
    assert result["regenerated"] == 1
    assert thumb.is_file()


# -- step 7: GPS acceptance -------------------------------------------


def test_gps_stripped_from_every_variant_jpeg(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    source = jpeg_bytes(gps=True)
    assert gps_tags(source) != {}  # the vector really carries GPS

    body = upload(client, event_id, source)
    assert body["published"] is True
    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    for variant in db.list_variants(row["id"]):
        data = (settings.data_dir / variant["path"]).read_bytes()
        assert gps_tags(data) == {}, variant["kind"]
        resp = client.get(media_url(event_id, row["media_token"], variant["kind"]))
        assert resp.status_code == 200
        assert gps_tags(resp.content) == {}, variant["kind"]


def test_gps_stripped_from_every_variant_heic(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    source = heic_bytes(gps=True)
    assert gps_tags(source) != {}

    body = upload(client, event_id, source, "IMG_0003.heic", "image/heic")
    assert body["published"] is True
    db = db_of(settings)
    row = db.get_upload(body["upload_id"])
    for variant in db.list_variants(row["id"]):
        data = (settings.data_dir / variant["path"]).read_bytes()
        assert gps_tags(data) == {}, variant["kind"]


def test_taken_at_extracted_before_cleaning(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    exif = Image.Exif()
    exif[306] = "2026:12:16 20:00:00"
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), (10, 20, 30)).save(buffer, "JPEG", exif=exif)
    body = upload(client, event_id, buffer.getvalue())
    row = db_of(settings).get_upload(body["upload_id"])
    assert row["taken_at"] == "2026-12-16T20:00:00"
