# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T6 acceptance coverage: F-1/F-2/F-3, D-1/D-2/D-3, I-1..I-11."""

from __future__ import annotations

import io
import os
import shutil
import sqlite3
import struct
import subprocess
import tarfile
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from afterglow import api, pipeline, sessions
from afterglow import video as video_module
from afterglow.config import Settings
from afterglow.db import Database, encode_upload_since
from afterglow.main import create_app, _prepare_storage_layout
from support import (
    api_login,
    complete_upload,
    init_upload,
    put_chunk,
    upload_bytes,
    wait_for_upload_final,
    wait_until,
)

ROOT = Path(__file__).resolve().parent.parent
register_heif_opener()


def _env(monkeypatch, tmp_path, *, strip=True):
    monkeypatch.delenv("CONFIG_DIR", raising=False)
    monkeypatch.delenv("UPLOAD_DIR", raising=False)
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "25")
    monkeypatch.setenv("MAX_VIDEO_MB", "500")
    settings = Settings()
    app = create_app(settings)
    client = TestClient(app)
    api_login(client)
    return client, settings, app


def _event(client, name="T6", **kwargs):
    resp = client.post("/api/v1/admin/events", json={"name": name, **kwargs})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _jpeg_with_metadata(size=(320, 240), *, orientation=6):
    img = Image.new("RGB", size, (40, 120, 180))
    exif = Image.Exif()
    exif[0x010F] = "TestMake"
    exif[0x0110] = "TestModel"
    exif[0x0131] = "TestSoft"
    exif[0x0112] = orientation
    exif[0x013B] = "ArtistA"
    exif[0x8298] = "CopyA"
    exif[0x8769] = {
        0x9003: "2026:01:02 03:04:05",
        0x9004: "2026:01:02 03:04:05",
        0x8827: 200,
        0x920A: (35, 1),
        0xA001: 1,
        0xA433: "LensMakeX",
        0xA434: "LensModelX",
    }
    exif[0x8825] = {
        1: "N",
        2: (31.0, 13.0, 44.0),
        3: "E",
        4: (121.0, 28.0, 0.0),
    }
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90, exif=exif, icc_profile=b"fake-icc-profile")
    data = buf.getvalue()
    xmp = b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/" dc:creator="KeepXMP"/></rdf:RDF></x:xmpmeta>'
    return _insert_jpeg_segment(
        data, 0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    )


def _insert_jpeg_segment(data: bytes, marker: int, body: bytes) -> bytes:
    assert data.startswith(b"\xff\xd8")
    return (
        data[:2]
        + struct.pack(">BBH", 0xFF, marker, len(body) + 2)
        + body
        + data[2:]
    )


def _png_with_metadata(size=(320, 240)):
    img = Image.new("RGB", size, (120, 150, 80))
    exif = Image.Exif()
    exif[0x010F] = "TestMake"
    exif[0x0110] = "TestModel"
    exif[0x0112] = 6
    exif[0x8769] = {0x9003: "2026:01:02 03:04:05", 0xA001: 1}
    exif[0x8825] = {1: "N", 2: (31.0, 13.0, 44.0)}
    buf = io.BytesIO()
    img.save(buf, "PNG", exif=exif)
    return buf.getvalue()


def _heic_with_metadata(size=(320, 240)):
    img = Image.new("RGB", size, (90, 140, 170))
    exif = Image.Exif()
    exif[0x010F] = "TestMake"
    exif[0x0110] = "TestModel"
    exif[0x0112] = 6
    exif[0x8769] = {0x9003: "2026:01:02 03:04:05", 0xA001: 1}
    exif[0x8825] = {1: "N", 2: (31.0, 13.0, 44.0)}
    buf = io.BytesIO()
    img.save(buf, "HEIF", exif=exif)
    return buf.getvalue()


def _image_exif(data: bytes):
    image = Image.open(io.BytesIO(data))
    exif = image.getexif()
    try:
        gps = dict(exif.get_ifd(0x8825))
    except Exception:
        gps = {}
    try:
        sub = dict(exif.get_ifd(0x8769))
    except Exception:
        sub = {}
    return image, exif, gps, sub


def _make_mp4(path: Path, *, location: bool = False, seconds: int = 1) -> bytes:
    args = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=160x120:rate=10:duration={seconds}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
    ]
    if location:
        args += [
            "-metadata",
            "creation_time=2026-01-02T03:04:05Z",
            "-metadata",
            "location=+31.2304+121.4737/",
            "-metadata",
            "comment=probe secret",
        ]
    args.append(str(path))
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return path.read_bytes()


def _ffprobe_tags(path: Path, entries: str = "format_tags") -> dict:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", entries, "-of", "json", str(path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    import json

    return json.loads(result.stdout)


def _raw_upload(client, event_id, payload, filename, nickname="Alex", wait=True):
    init = init_upload(client, event_id, filename, len(payload), nickname).json()
    sid = init["session_id"]
    cs = init["chunk_size"]
    for i, off in enumerate(range(0, len(payload), cs)):
        rr = put_chunk(client, event_id, sid, i, payload[off : off + cs])
        assert rr.status_code == 200, rr.text
    done = complete_upload(client, event_id, sid)
    assert done.status_code == 201, done.text
    upload = done.json()
    if wait:
        return wait_for_upload_final(client, event_id, upload["id"])
    return upload


# -- F-1 config / upload dirs and legacy migration -----------------------


def test_f1_settings_env_file_precedence_and_legacy_data_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("DATA_DIR", raising=False)
    config = tmp_path / "cfg"
    upload = tmp_path / "up"
    config.mkdir()
    upload.mkdir()
    (config / "afterglow.env").write_text(
        f"ADMIN_PASSWORD=from-file\nUPLOAD_DIR={upload}\nPORT=8123\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CONFIG_DIR", str(config))
    monkeypatch.setenv("ADMIN_PASSWORD", "from-env")
    settings = Settings()
    assert settings.config_dir == config.resolve()
    assert settings.upload_dir == upload.resolve()
    assert settings.db_path == config.resolve() / "afterglow.db"
    assert settings.admin_password == "from-env"
    assert settings.port == 8123

    monkeypatch.delenv("CONFIG_DIR")
    monkeypatch.delenv("ADMIN_PASSWORD")
    legacy = tmp_path / "legacy"
    monkeypatch.setenv("DATA_DIR", str(legacy))
    legacy_settings = Settings()
    assert legacy_settings.legacy_single_dir is True
    assert legacy_settings.config_dir == legacy_settings.upload_dir == legacy.resolve()
    assert legacy_settings.db_path == legacy.resolve() / "afterglow.db"


def test_f1_legacy_layout_auto_migration_logs_and_conflict_refuses(
    tmp_path, monkeypatch, caplog
):
    import logging

    monkeypatch.delenv("DATA_DIR", raising=False)
    config = tmp_path / "config"
    upload = tmp_path / "data"
    upload.mkdir()
    (upload / "events" / "ev1" / "uploads" / "Alex").mkdir(parents=True)
    original = upload / "events" / "ev1" / "uploads" / "Alex" / "a.jpg"
    original.write_bytes(b"original")
    # Explicitly close SQLite handles on Windows before moving the DB file.
    original_connect = Database._connect

    @contextmanager
    def closing_connect(self):
        conn = original_connect(self)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    monkeypatch.setattr(Database, "_connect", closing_connect)
    # Create a real legacy DB with a WAL sidecar present.
    db = Database(upload / "afterglow.db")
    event = db.create_event("ev1", "Legacy", None)
    assert event["name"] == "Legacy"
    del db
    (upload / "afterglow.db-wal").write_bytes(b"")
    monkeypatch.setenv("CONFIG_DIR", str(config))
    monkeypatch.setenv("UPLOAD_DIR", str(upload))
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    settings = Settings()
    with caplog.at_level(logging.INFO, logger="afterglow.main"):
        _prepare_storage_layout(settings)
    assert (config / "afterglow.db").is_file()
    assert not (upload / "afterglow.db").exists()
    assert original.read_bytes() == b"original"
    joined = os.path.normcase(
        "\n".join(record.getMessage() for record in caplog.records)
    )
    assert os.path.normcase(str(upload / "afterglow.db")) in joined
    assert os.path.normcase(str(config / "afterglow.db")) in joined
    # Idempotent restart: no further move/error.
    _prepare_storage_layout(settings)

    # Both databases exist -> refuse and do not overwrite either file.
    (upload / "afterglow.db").write_bytes(b"upload-legacy")
    before_config = (config / "afterglow.db").read_bytes()
    with pytest.raises(RuntimeError) as exc:
        _prepare_storage_layout(settings)
    conflict_message = os.path.normcase(str(exc.value))
    assert os.path.normcase(str(config / "afterglow.db")) in conflict_message
    assert os.path.normcase(str(upload / "afterglow.db")) in conflict_message
    assert (upload / "afterglow.db").read_bytes() == b"upload-legacy"
    assert (config / "afterglow.db").read_bytes() == before_config


def test_f1_new_layout_cold_start_and_backup_roundtrip(tmp_path, monkeypatch):
    monkeypatch.delenv("DATA_DIR", raising=False)
    config = tmp_path / "config"
    upload = tmp_path / "data"
    monkeypatch.setenv("CONFIG_DIR", str(config))
    monkeypatch.setenv("UPLOAD_DIR", str(upload))
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    settings = Settings()
    app = create_app(settings)
    with TestClient(app) as client:
        api_login(client)
        event = _event(client, "Split Layout")
        resp = upload_bytes(
            client, event["id"], _jpeg_with_metadata(), filename="s.jpg"
        )
        assert resp.status_code == 200 and resp.json()["status"] == "active"
        assert (config / "afterglow.db").is_file()
        assert not (upload / "afterglow.db").exists()
        assert list(upload.rglob("*.jpg"))
    app.state.worker.stop()
    if getattr(app.state.worker, "_thread", None):
        app.state.worker._thread.join(timeout=5)


def test_f1_compose_and_backup_script_cover_two_dirs():
    for name in ("docker-compose.yml", "docker-compose.hub.yml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "CONFIG_DIR: /app/config" in text
        assert "UPLOAD_DIR: /app/data" in text
        assert "./config:/app/config" in text
        assert "./data:/app/data" in text
        assert "DATA_DIR:" not in text
    script = (ROOT / "scripts" / "backup.sh").read_text(encoding="utf-8")
    for needle in ("layout.txt", "config/", "data/", "afterglow.env"):
        assert needle in script


# -- F-2 strip_metadata + metadata modes --------------------------------


def test_f2_event_strip_metadata_create_only(monkeypatch, tmp_path):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        default_event = _event(client, "Default")
        assert default_event["strip_metadata"] is True
        kept_event = _event(client, "Keep", strip_metadata=False)
        assert kept_event["strip_metadata"] is False
        bad = client.post(
            "/api/v1/admin/events",
            json={"name": "Bad", "strip_metadata": "no"},
        )
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "invalid_request"
        listing = client.get("/api/v1/admin/events").json()["events"]
        by_id = {item["id"]: item for item in listing}
        assert by_id[default_event["id"]]["strip_metadata"] is True
        assert by_id[kept_event["id"]]["strip_metadata"] is False
        guest = client.get(f"/api/v1/events/{kept_event['id']}").json()
        assert guest["strip_metadata"] is False
        # T10 adds PATCH for theme/bgm_enabled, but strip_metadata stays
        # immutable after creation; POST/DELETE remain unsupported.
        for method in ("POST", "DELETE"):
            resp = client.request(
                method,
                f"/api/v1/admin/events/{kept_event['id']}",
                json={"strip_metadata": True},
            )
            assert resp.status_code in (404, 405)
        patch_resp = client.patch(
            f"/api/v1/admin/events/{kept_event['id']}",
            json={"strip_metadata": True},
        )
        assert patch_resp.status_code == 200
        detail = client.get(f"/api/v1/admin/events/{kept_event['id']}").json()
        assert detail["strip_metadata"] is False
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


@pytest.mark.parametrize(
    "maker,kind,filename",
    [
        (_jpeg_with_metadata, "jpeg", "meta.jpg"),
        (_png_with_metadata, "png", "meta.png"),
        (_heic_with_metadata, "heic", "meta.heic"),
    ],
)
def test_f2_strict_and_preserve_metadata_modes(
    monkeypatch, tmp_path, maker, kind, filename
):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        payload = maker()
        # Strict (default): GPS/device removed, orientation display preserved,
        # taken_at still extracted, variants include large without EXIF.
        ev_strict = _event(client, f"strict-{kind}")
        strict = upload_bytes(
            client, ev_strict["id"], payload, filename=filename
        )
        assert strict.status_code == 200, strict.text
        row = strict.json()
        assert row["status"] == "active"
        assert row["taken_at"]
        assert set(row["media"]) == {"publish", "large", "medium", "thumb"}
        for vk in ("publish", "large", "medium", "thumb"):
            data = client.get(row["media"][vk]).content
            image, exif, gps, sub = _image_exif(data)
            assert gps == {}
            for tag in (0x010F, 0x0110, 0x0131, 0xA433, 0xA434):
                assert exif.get(tag) is None
            assert sub.get(0x927C) is None  # MakerNote
            if vk in ("large", "medium", "thumb"):
                assert not exif  # strict scaled variants carry no EXIF
        # Display orientation: publish applies EXIF orientation correctly.
        pub_img = ImageOps.exif_transpose(
            Image.open(io.BytesIO(client.get(row["media"]["publish"]).content))
        )
        if kind in ("jpeg", "png"):
            assert pub_img.size == (240, 320)
        large_img = Image.open(
            io.BytesIO(client.get(row["media"]["large"]).content)
        )
        assert max(large_img.size) <= 2048
        if kind in ("jpeg", "png"):
            assert large_img.size == (240, 320)

        # Preserve mode: GPS/device/lens survive publish and large; large has
        # Orientation=1 + actual dimension tags; XMP/ICC survive JPEG publish.
        ev_keep = _event(client, f"keep-{kind}", strip_metadata=False)
        kept = upload_bytes(client, ev_keep["id"], payload, filename=filename)
        assert kept.status_code == 200, kept.text
        krow = kept.json()
        for vk in ("publish", "large"):
            data = client.get(krow["media"][vk]).content
            image, exif, gps, sub = _image_exif(data)
            assert gps, f"{kind} {vk} missing GPS"
            assert exif.get(0x010F) == "TestMake"
            assert exif.get(0x0110) == "TestModel"
            assert sub.get(0x9003) == "2026:01:02 03:04:05"
        large_bytes = client.get(krow["media"]["large"]).content
        limg, lexif, _gps, lsub = _image_exif(large_bytes)
        assert lexif.get(0x0112) == 1
        assert (lsub.get(0xA002), lsub.get(0xA003)) == limg.size
        pub_bytes = client.get(krow["media"]["publish"]).content
        if kind == "jpeg":
            assert b"http://ns.adobe.com/xap/1.0/" in pub_bytes
            assert b"KeepXMP" in pub_bytes
            assert b"ICC_PROFILE" in pub_bytes
        if kind == "heic":
            pimg, pexif, _pg, psub = _image_exif(pub_bytes)
            assert pexif.get(0x0112) == 1
            assert (psub.get(0xA002), psub.get(0xA003)) == pimg.size
        # medium/thumb also carry the same set of EXIF with Orientation=1.
        for vk in ("medium", "thumb"):
            data = client.get(krow["media"][vk]).content
            img, exif, gps, sub = _image_exif(data)
            assert gps and exif.get(0x010F) == "TestMake"
            assert exif.get(0x0112) == 1
            assert (sub.get(0xA002), sub.get(0xA003)) == img.size
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_f2_video_preview_metadata_modes(monkeypatch, tmp_path):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        src = tmp_path / "meta.mp4"
        payload = _make_mp4(src, location=True)
        strict_ev = _event(client, "v-strict")
        kept_ev = _event(client, "v-keep", strip_metadata=False)
        strict = _raw_upload(client, strict_ev["id"], payload, "meta.mp4")
        kept = _raw_upload(client, kept_ev["id"], payload, "meta.mp4")
        assert strict["status"] == "active" and kept["status"] == "active"
        db = Database(settings.db_path, settings.upload_dir)

        def preview_path(upload_id):
            return settings.upload_dir / db.get_variant(upload_id, "preview")["path"]

        strict_tags = {
            k.lower(): v
            for k, v in (
                _ffprobe_tags(preview_path(strict["id"]))["format"].get("tags") or {}
            ).items()
        }
        assert "location" not in strict_tags
        assert "comment" not in strict_tags
        assert "creation_time" not in strict_tags

        kept_tags = {
            k.lower(): v
            for k, v in (
                _ffprobe_tags(preview_path(kept["id"]))["format"].get("tags") or {}
            ).items()
        }
        assert kept_tags.get("location") == "+31.2304+121.4737/"
        assert kept_tags.get("creation_time") == "2026-01-02T03:04:05.000000Z"
        assert "comment" not in kept_tags
        # Posters carry no EXIF/GPS in either mode.
        for upload_id in (strict["id"], kept["id"]):
            poster = settings.upload_dir / db.get_variant(upload_id, "poster")["path"]
            _img, _exif, gps, _sub = _image_exif(poster.read_bytes())
            assert gps == {}
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


# -- D-1 ready_at and opaque (ready_at,id) cursor ------------------------


def test_d1_ready_at_migration_finalize_cursor_and_restore(monkeypatch, tmp_path):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        db = Database(settings.db_path, settings.upload_dir)
        a = _event(client, "A")
        b = _event(client, "B")
        # Direct processing row has null ready_at; active backfill uses created_at.
        active_id = db.add_upload(
            event_id=a["id"],
            uploader_label="Alex",
            original_filename="a.jpg",
            stored_path="events/a/uploads/Alex/a.jpg",
            size_bytes=10,
            content_type="image/jpeg",
            status="active",
        )
        processing_id = db.add_upload(
            event_id=a["id"],
            uploader_label="Alex",
            original_filename="p.jpg",
            stored_path="events/a/uploads/Alex/p.jpg",
            size_bytes=10,
            content_type="image/jpeg",
            status="processing",
        )
        assert db.get_upload(processing_id)["ready_at"] is None
        assert db.get_upload(active_id)["ready_at"] == db.get_upload(active_id)["created_at"]
        # Simulate legacy active row with NULL ready_at -> migration backfill.
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute("UPDATE uploads SET ready_at = NULL WHERE id = ?", (active_id,))
        Database(settings.db_path, settings.upload_dir)
        assert db.get_upload(active_id)["ready_at"] == db.get_upload(active_id)["created_at"]

        # Real uploads get ready_at at finalize; incremental cursor is opaque
        # and paginates without loss/dup even with same ready_at seconds.
        p1 = upload_bytes(client, a["id"], _jpeg_with_metadata(), filename="1.jpg").json()
        p2 = upload_bytes(client, b["id"], _jpeg_with_metadata(), filename="2.jpg").json()
        assert p1["ready_at"] and p2["ready_at"]
        # control ready_at values to verify (ready_at,id) mixed ordering
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute(
                "UPDATE uploads SET ready_at = ? WHERE id = ?",
                ("2026-01-01T00:00:01Z", p2["id"]),
            )
            conn.execute(
                "UPDATE uploads SET ready_at = ? WHERE id = ?",
                ("2026-01-01T00:00:02Z", p1["id"]),
            )
        baseline = "1970-01-01T00:00:00Z|0"
        full = client.get(
            f"/api/v1/events/{a['id']}/gallery", params={"since": baseline}
        ).json()
        # a contains p1 only -> one row; b has p2.
        assert [r["id"] for r in full["uploads"]] == [p1["id"]]
        since = full["next_since"]
        assert "|" in since
        cross = client.get(
            f"/api/v1/events/{a['id']}/gallery", params={"since": baseline, "limit": 1}
        ).json()
        assert len(cross["uploads"]) == 1
        # Admin uploads incremental only returns active rows.
        admin_inc = client.get(
            f"/api/v1/admin/events/{a['id']}/uploads",
            params={"since": baseline},
        ).json()
        assert [r["id"] for r in admin_inc["uploads"]] == [p1["id"]]
        assert all(r["status"] == "active" for r in admin_inc["uploads"])

        # Delete then restore must re-appear after the old cursor and refresh
        # ready_at (monotonic even within the same second).
        before = client.get(f"/api/v1/events/{a['id']}/gallery").json()["next_since"]
        client.post(f"/api/v1/admin/events/{a['id']}/uploads/{p1['id']}/delete")
        restored = client.post(
            f"/api/v1/admin/events/{a['id']}/uploads/{p1['id']}/restore"
        )
        assert restored.status_code == 200 and restored.json()["status"] == "active"
        assert restored.json()["ready_at"]
        after = client.get(
            f"/api/v1/events/{a['id']}/gallery", params={"since": before}
        ).json()
        assert [r["id"] for r in after["uploads"]] == [p1["id"]]
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


# -- D-2 256KB chunks, legacy 4MB session, frontend XHR --------------------


def test_d2_chunk_size_and_legacy_4mb_session_complete(monkeypatch, tmp_path):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        ev = _event(client, "chunks")
        init = init_upload(client, ev["id"], "a.jpg", 1024, "Alex")
        assert init.json()["chunk_size"] == 262144
        assert sessions.CHUNK_SIZE == 262144
        assert sessions.chunk_count(10, 4194304) == 1
        assert sessions.chunk_count(4194304 + 10, 4194304) == 2

        # Legacy pre-upgrade 4MB session in DB must still complete.
        db = Database(settings.db_path, settings.upload_dir)
        total = 4194304 + 10
        sid = sessions.new_session_id()
        db.create_upload_session(
            session_id=sid,
            event_id=ev["id"],
            guest_name="Alex",
            filename="legacy.jpg",
            total_size=total,
            chunk_size=4194304,
            expires_at=sessions.new_expiry(),
        )
        first = b"\xff\xd8\xff\xe0" + b"A" * (4194304 - 4)
        last = b"B" * 10
        r1 = client.put(
            f"/api/v1/events/{ev['id']}/uploads/{sid}/chunks/0",
            content=first,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r1.status_code == 200, r1.text
        missing = complete_upload(client, ev["id"], sid)
        assert missing.status_code == 409
        assert missing.json()["error"]["missing_chunks"] == [1]
        r2 = client.put(
            f"/api/v1/events/{ev['id']}/uploads/{sid}/chunks/1",
            content=last,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert r2.status_code == 200, r2.text
        done = complete_upload(client, ev["id"], sid)
        assert done.status_code == 201, done.text
        assert done.json()["status"] == "processing"
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_d2_frontend_xhr_stall_and_retry_static_contract():
    src = (ROOT / "frontend" / "src" / "upload.js").read_text(encoding="utf-8")
    assert "XMLHttpRequest" in src
    assert "STALL_TIMEOUT_MS = 60000" in src
    assert "MAX_RETRIES = 8" in src
    assert "1000 * 2 ** (retryIndex - 1)" in src
    assert "syncSessionBeforeRetry" in src
    assert "upload.notice.retryChunk" in src
    assert "guestUploadChunk" not in src  # old fetch PUT removed


# -- F-3 live photos -----------------------------------------------------


def _motion_photo_jpeg(video_bytes: bytes) -> bytes:
    base = _jpeg_with_metadata(size=(240, 160), orientation=1)
    xmp = (
        '<x:xmpmeta xmlns:GCamera="http://ns.google.com/photos/1.0/camera/">'
        '<rdf:Description GCamera:MotionPhoto="1" '
        f'GCamera:MicroVideoOffset="{len(video_bytes)}"/>'
        "</x:xmpmeta>"
    ).encode()
    out = _insert_jpeg_segment(
        base, 0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    )
    return out + video_bytes


def test_f3_android_motion_photo_live_variants_counts_and_zip(
    monkeypatch, tmp_path
):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        video = _make_mp4(tmp_path / "motion.mp4")
        sample = _motion_photo_jpeg(video)
        ev = _event(client, "Android Live")
        upload = upload_bytes(
            client, ev["id"], sample, filename="MVIMG_1.jpg", nickname="Alex"
        )
        assert upload.status_code == 200, upload.text
        body = upload.json()
        assert body["kind"] == "live"
        assert body["status"] == "active"
        assert body["duration_s"] and body["duration_s"] > 0
        assert set(body["media"]) == {"publish", "large", "medium", "thumb", "preview"}
        preview = client.get(body["media"]["preview"])
        assert preview.status_code == 200
        assert preview.headers["content-type"].startswith("video/mp4")
        detail = client.get(f"/api/v1/admin/events/{ev['id']}").json()
        assert detail["photo_count"] == 1 and detail["video_count"] == 0
        assert detail["upload_count"] == 1
        z = client.get(f"/api/v1/admin/events/{ev['id']}/export.zip")
        assert z.status_code == 200
        names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
        assert len(names) == 2
        assert any("_motion.mp4" in n for n in names)
        assert any(n.endswith("MVIMG_1.jpg") for n in names)
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_f3_android_invalid_motion_falls_back_to_photo(monkeypatch, tmp_path):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        base = _jpeg_with_metadata(size=(120, 80), orientation=1)
        sample = _motion_photo_jpeg(b"not-an-mp4-trailing-bytes")
        ev = _event(client, "Fallback")
        upload = upload_bytes(client, ev["id"], sample, filename="plain.jpg")
        assert upload.status_code == 200
        assert upload.json()["kind"] == "photo"
        assert set(upload.json()["media"]) == {"publish", "large", "medium", "thumb"}
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def _save_heic_file(path: Path) -> bytes:
    img = Image.new("RGB", (200, 140), (70, 130, 160))
    img.save(path, "HEIF")
    return path.read_bytes()


@pytest.mark.parametrize("order", ["photo-first", "video-first"])
def test_f3_iphone_pairing_both_orders(monkeypatch, tmp_path, order):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        ev = _event(client, f"Pair-{order}")
        db = Database(settings.db_path, settings.upload_dir)
        photo_bytes = _save_heic_file(tmp_path / "IMG_0001.HEIC")
        video_bytes = _make_mp4(tmp_path / "IMG_0001.MOV")
        if order == "photo-first":
            photo = upload_bytes(
                client, ev["id"], photo_bytes, filename="IMG_0001.HEIC"
            )
            assert photo.status_code == 200
            video = _raw_upload(
                client, ev["id"], video_bytes, "IMG_0001.MOV", wait=False
            )
        else:
            video = _raw_upload(
                client, ev["id"], video_bytes, "IMG_0001.MOV", wait=True
            )
            photo = upload_bytes(
                client, ev["id"], photo_bytes, filename="IMG_0001.HEIC"
            )
            assert photo.status_code == 200
        assert wait_until(
            lambda: (
                len([u for u in db.list_uploads(ev["id"]) if u["status"] == "active"]) == 1
                and [u for u in db.list_uploads(ev["id"]) if u["status"] == "active"][0]["kind"]
                == "live"
                and [u for u in db.list_uploads(ev["id"]) if u["status"] == "active"][0]["task_state"]
                == "done"
            ),
            timeout=30,
        )
        rows = db.list_uploads(ev["id"])
        assert len(rows) == 1
        live = rows[0]
        assert live["original_filename"] == "IMG_0001.HEIC"
        assert live["kind"] == "live"
        assert live["motion_path"]
        assert set(v["kind"] for v in db.list_variants(live["id"])) == {
            "publish",
            "large",
            "medium",
            "thumb",
            "preview",
        }
        ev_detail = client.get(f"/api/v1/admin/events/{ev['id']}").json()
        assert ev_detail["photo_count"] == 1 and ev_detail["video_count"] == 0
        # Unpaired MOV remains an ordinary video.
        ev2 = _event(client, f"Unpaired-{order}")
        unpaired = _raw_upload(
            client, ev2["id"], video_bytes, "UNPAIRED.MOV", wait=True
        )
        assert unpaired["kind"] == "video"
        assert set(unpaired["media"]) == {"preview", "poster", "poster_thumb"}
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


# -- I-6/I-7 cache/304, large and backfill queue -------------------------


def test_i6_i7_cache_304_range_large_and_startup_backfill(monkeypatch, tmp_path):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        assert pipeline.PIPELINE_VERSION == 3
        ev = _event(client, "Cache")
        # Colourful noisy image large enough that large is downscaled to 2048.
        img = Image.new("RGB", (2600, 1800), (40, 100, 160))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90)
        upload = upload_bytes(client, ev["id"], buf.getvalue(), filename="big.jpg").json()
        assert "large" in upload["media"]
        large = client.get(upload["media"]["large"])
        assert large.status_code == 200
        limg = Image.open(io.BytesIO(large.content))
        assert max(limg.size) == 2048
        db = Database(settings.db_path, settings.upload_dir)
        variant = db.get_variant(upload["id"], "large")
        cc = "private, max-age=3600, must-revalidate"
        assert large.headers["cache-control"] == cc
        assert large.headers["etag"] == f'"{variant["sha256"]}"'
        assert large.headers["last-modified"]
        etag = large.headers["etag"]
        lm = large.headers["last-modified"]
        r304 = client.get(upload["media"]["large"], headers={"If-None-Match": etag})
        assert r304.status_code == 304 and r304.content == b""
        assert r304.headers["cache-control"] == cc
        assert r304.headers["etag"] == etag
        weak = client.get(
            upload["media"]["large"], headers={"If-None-Match": f"W/{etag}, \"other\""}
        )
        assert weak.status_code == 304
        ims = client.get(upload["media"]["large"], headers={"If-Modified-Since": lm})
        assert ims.status_code == 304 and ims.content == b""
        ranged = client.get(upload["media"]["large"], headers={"Range": "bytes=0-99"})
        assert ranged.status_code == 206
        assert len(ranged.content) == 100
        assert ranged.headers["content-range"].startswith("bytes 0-99/")
        original = client.get(
            f"/media/{ev['id']}/{db.get_upload(upload['id'])['media_token']}/original"
        )
        assert original.status_code == 200
        assert original.headers["cache-control"] == "private"
        z = client.get(f"/api/v1/admin/events/{ev['id']}/export.zip")
        assert z.headers["cache-control"] == "private"
        client.post(f"/api/v1/admin/events/{ev['id']}/uploads/{upload['id']}/delete")
        gone = client.get(upload["media"]["large"])
        assert gone.status_code == 404
        assert "cache-control" not in gone.headers

        # Startup backfill: legacy active photo missing large is queued by
        # sweep_event(defer_video=True), not regenerated synchronously.
        ev2 = _event(client, "Backfill")
        p = upload_bytes(client, ev2["id"], buf.getvalue(), filename="old.jpg").json()
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute(
                "UPDATE uploads SET pipeline_version = 1 WHERE id = ?", (p["id"],)
            )
            conn.execute("DELETE FROM variants WHERE upload_id = ? AND kind = 'large'", (p["id"],))
        result = pipeline.sweep_event(db, settings.upload_dir, ev2["id"], defer_video=True)
        assert result["regenerated"] == 0
        assert db.get_variant(p["id"], "large") is None
        tasks = db.list_tasks(p["id"])
        assert any(t["state"] == "queued" and t["type"] == "photo_pipeline" for t in tasks)
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_i7_i11_frontend_view_paths_have_no_publish_and_no_screen_video():
    utils = (ROOT / "frontend" / "src" / "utils.js").read_text(encoding="utf-8")
    assert 'mediaFor(upload, "publish")' not in utils
    assert "lightboxPlaceholderUrl" in utils and "lightboxFullUrl" in utils
    guest = (ROOT / "frontend" / "src" / "pages" / "GuestPage.jsx").read_text(
        encoding="utf-8"
    )
    zh_cn = (ROOT / "frontend" / "src" / "i18n" / "zh-CN.js").read_text(
        encoding="utf-8"
    )
    assert "srcSet={imageSrcSet" in guest
    assert "guest.live" in guest and "实况" in zh_cn
    screen = (ROOT / "frontend" / "src" / "pages" / "ScreenPage.jsx").read_text(
        encoding="utf-8"
    )
    assert "<video" not in screen
    assert "preview" not in screen
    assert "VIDEO_MAX_MS" not in screen
    assert 'row.kind !== "video"' in screen


# -- frontend static checks for I-1..I-10 and contract v1.4 -------------


def test_frontend_polish_static_checks():
    guest = (ROOT / "frontend" / "src" / "pages" / "GuestPage.jsx").read_text(
        encoding="utf-8"
    )
    upload = (ROOT / "frontend" / "src" / "components" / "UploadPanel.jsx").read_text(
        encoding="utf-8"
    )
    lightbox = (ROOT / "frontend" / "src" / "components" / "Lightbox.jsx").read_text(
        encoding="utf-8"
    )
    screen = (ROOT / "frontend" / "src" / "pages" / "ScreenPage.jsx").read_text(
        encoding="utf-8"
    )
    admin = (ROOT / "frontend" / "src" / "pages" / "AdminPage.jsx").read_text(
        encoding="utf-8"
    )
    styles = (ROOT / "frontend" / "src" / "styles.css").read_text(encoding="utf-8")
    # I-1 single nickname + closed-upload message nickname input
    assert "upload.nicknameLabel" in upload
    assert "guest.composingAs" in guest and "guest.edit" in guest
    assert "message-nickname" in guest
    # I-2 return / I-3 single QR / I-10 progress / I-11 no video
    assert "common.backToEvent" in screen
    assert screen.count("<QrCode") == 3
    assert "guestShareInfo" in screen and "guestShareInfo" in admin
    assert "screen-progress" in screen
    assert "visibilitychange" in screen and "pageshow" in screen and '"focus"' in screen
    assert "screen-media kb" in screen
    # I-4 close text, I-5 dvh/max-height, I-8 animation, I-9 zoom/fullscreen
    assert "关闭 ✕" not in lightbox and "IconClose" not in lightbox
    assert "common.close" in lightbox
    # Lightbox media caps against the viewport, never a percentage of
    # its content-sized parent (circular cap cropped portrait photos,
    # found live 2026-12-20; the short-height block must not restore it).
    assert "max-height: calc(100dvh - 190px)" in styles
    assert "max-height: 100dvh;\n    max-height: 100%;" not in styles
    assert "max-height: 500px" in styles
    assert "lbInRight" in styles and "lbInLeft" in styles
    assert "prefers-reduced-motion" in styles
    assert "requestFullscreen" in lightbox
    assert "touchAction" in lightbox
    assert "touch-action: none" in styles
    assert "toggleDoubleZoom" in lightbox
    # F-2 UI toggle + read-only status + privacy copy
    assert 'id="event-strip-metadata"' in admin
    assert "admin.stripImmutable" in admin
    assert "strip_metadata" in guest and "guest.privacyRawNote" in guest
    # D-1 placeholder + live badge + lightbox live play
    assert "pending-card" in guest
    assert "guest.live" in guest
    assert "livePlaying" in lightbox and "lightbox.replayLive" in lightbox
