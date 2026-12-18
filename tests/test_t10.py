# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T10 acceptance tests: likes, themes/music, storage and iPhone live pairing."""

from __future__ import annotations

import io
import json
import subprocess
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pillow_heif import register_heif_opener

from afterglow import pipeline, themes
from afterglow.config import Settings
from afterglow.db import Database
from afterglow.main import create_app
from support import (
    api_login,
    complete_upload,
    init_upload,
    put_chunk,
    upload_bytes,
    wait_for_upload_final,
    wait_until,
)

register_heif_opener()


def _settings(monkeypatch, tmp_path):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("DATA_DIR", raising=False)
    return Settings()


def _client_event(monkeypatch, tmp_path, name="T10 Event", **body):
    settings = _settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    api_login(client)
    payload = {"name": name, **body}
    created = client.post("/api/v1/admin/events", json=payload)
    assert created.status_code == 201, created.text
    return client, settings, app, created.json()["id"]


def _stop(app):
    app.state.worker.stop()
    if getattr(app.state.worker, "_thread", None):
        app.state.worker._thread.join(timeout=5)


def _jpeg(color=(40, 120, 180), size=(64, 48), name=None):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def _audio(tmp_path, suffix, seconds=0.6):
    path = tmp_path / f"theme{suffix}"
    codec = "libmp3lame" if suffix == ".mp3" else "aac"
    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={seconds}",
            "-c:a",
            codec,
            "-b:a",
            "64k",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return path.read_bytes()


def test_t10_t0_css_variables_cover_theme_tokens():
    root = Path(__file__).resolve().parent.parent
    css = (root / "frontend" / "src" / "styles.css").read_text(encoding="utf-8")
    assert "--bg:" in css and "--surface:" in css and "--text:" in css
    assert "--muted:" in css and "--accent:" in css and "--accent-2:" in css
    assert "--border:" in css
    root_end = css.index("}", css.index(":root"))
    body = css[root_end:]
    import re as _re
    body = _re.sub(r':root\[data-theme="[^"]+"\]\s*\{[^}]*\}', '', body)
    import re

    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", body)
    assert not re.search(r"rgba?\(\s*\d", body)
    utils = (root / "frontend" / "src" / "utils.js").read_text(encoding="utf-8")
    qr = (root / "frontend" / "src" / "components" / "QrCode.jsx").read_text(encoding="utf-8")
    assert "#c95f26" not in utils and "#2b1a0c" not in qr


def test_t10_likes_toggle_counts_guest_cookie_hot_sort_and_reset(
    monkeypatch, tmp_path
):
    client, settings, app, event_id = _client_event(
        monkeypatch, tmp_path, "Likes", theme="party"
    )
    try:
        first = upload_bytes(
            client, event_id, _jpeg(name="one.jpg"), filename="one.jpg"
        ).json()
        second = upload_bytes(
            client, event_id, _jpeg(name="two.jpg"), filename="two.jpg"
        ).json()
        guest1 = TestClient(app)
        guest2 = TestClient(app)

        gallery = guest1.get(f"/api/v1/events/{event_id}/gallery")
        assert gallery.status_code == 200
        guest_cookie = next(
            (c for c in guest1.cookies if c.startswith("pa_guest_")), None
        )
        assert guest_cookie == f"pa_guest_{event_id}"
        first_row = next(u for u in gallery.json()["uploads"] if u["id"] == first["id"])
        assert first_row["like_count"] == 0 and first_row["liked"] is False

        like1 = guest1.post(
            f"/api/v1/events/{event_id}/uploads/{first['id']}/like"
        )
        assert like1.status_code == 200
        assert like1.json() == {"liked": True, "like_count": 1}
        repeat = guest1.post(
            f"/api/v1/events/{event_id}/uploads/{first['id']}/like"
        )
        assert repeat.json() == {"liked": False, "like_count": 0}

        count2 = guest1.post(
            f"/api/v1/events/{event_id}/uploads/{second['id']}/like"
        ).json()
        assert count2 == {"liked": True, "like_count": 1}
        guest2.get(f"/api/v1/events/{event_id}/gallery")
        assert guest2.post(
            f"/api/v1/events/{event_id}/uploads/{second['id']}/like"
        ).json() == {"liked": True, "like_count": 2}

        hot = guest1.get(
            f"/api/v1/events/{event_id}/gallery", params={"sort": "hot"}
        ).json()["uploads"]
        assert [u["id"] for u in hot] == [second["id"], first["id"]]
        row2 = next(u for u in hot if u["id"] == second["id"])
        assert row2["like_count"] == 2 and row2["liked"] is True

        reset = client.post(
            f"/api/v1/admin/events/{event_id}/uploads/{second['id']}/likes/reset"
        )
        assert reset.status_code == 200
        assert reset.json()["like_count"] == 0
        # A legacy event-cookie guest without pa_guest is backfilled on the next read.
        legacy = TestClient(app)
        legacy.cookies.set("pa_ev_" + event_id, "legacy-cookie")
        # No passcode event: event info issues the guest identity directly.
        assert legacy.get(f"/api/v1/events/{event_id}").status_code == 200
        assert any(c.startswith("pa_guest_") for c in legacy.cookies)

        # Archived events reject likes with event_closed.
        assert client.post(f"/api/v1/admin/events/{event_id}/archive").status_code == 200
        archived = guest1.post(
            f"/api/v1/events/{event_id}/uploads/{first['id']}/like"
        )
        assert archived.status_code == 403
        assert archived.json()["error"]["code"] == "event_closed"

        # Deleting a photo clears its likes and count.
        db = Database(settings.db_path, settings.upload_dir)
        assert client.post(
            f"/api/v1/admin/events/{event_id}/uploads/{second['id']}/delete"
        ).status_code == 200
        assert db.get_upload(second["id"])["like_count"] == 0
        with db._connect() as conn:
            assert conn.execute(
                "SELECT COUNT(*) AS n FROM likes WHERE upload_id = ?",
                (second["id"],),
            ).fetchone()["n"] == 0
    finally:
        _stop(app)


def test_t10_theme_settings_global_music_upload_replace_range_and_delete(
    monkeypatch, tmp_path
):
    settings = _settings(monkeypatch, tmp_path)
    app = create_app(settings)
    client = TestClient(app)
    api_login(client)
    guest = TestClient(app)
    try:
        bad = client.post(
            "/api/v1/admin/events",
            json={"name": "Bad", "theme": "neon"},
        )
        assert bad.status_code == 422

        created = client.post(
            "/api/v1/admin/events",
            json={
                "name": "Party",
                "theme": "party",
                "bgm_enabled": False,
            },
        )
        assert created.status_code == 201
        event = created.json()
        assert event["theme"] == "party" and event["bgm_enabled"] is False
        event_id = event["id"]

        patched = client.patch(
            f"/api/v1/admin/events/{event_id}",
            json={"theme": "birthday", "bgm_enabled": True},
        )
        assert patched.status_code == 200
        assert patched.json()["theme"] == "birthday"
        assert patched.json()["bgm_enabled"] is True
        assert client.patch(
            f"/api/v1/admin/events/{event_id}", json={"theme": "bogus"}
        ).status_code == 422

        listing = client.get("/api/v1/admin/theme-music")
        assert listing.status_code == 200
        statuses = listing.json()["themes"]
        assert set(statuses) == set(themes.THEMES)
        assert all(value is None for value in statuses.values())

        # Unbound theme -> guest endpoint 404 JSON.
        absent = guest.get(f"/api/v1/events/{event_id}/theme-music")
        assert absent.status_code == 404
        assert absent.headers["content-type"].startswith("application/json")

        # Bad magic / wrong extension -> 422 invalid_audio.
        bad_audio = client.post(
            "/api/v1/admin/theme-music/birthday",
            files={"file": ("bad.mp3", b"not audio", "audio/mpeg")},
        )
        assert bad_audio.status_code == 422
        assert bad_audio.json()["error"]["code"] == "invalid_audio"

        mp3 = _audio(tmp_path, ".mp3")
        uploaded = client.post(
            "/api/v1/admin/theme-music/birthday",
            files={"file": ("birthday song.mp3", mp3, "audio/mpeg")},
        )
        assert uploaded.status_code == 201, uploaded.text
        uploaded_body = uploaded.json()
        assert uploaded_body["original_name"] == "birthday song.mp3"
        assert uploaded_body["duration_sec"] > 0
        assert uploaded_body["size_bytes"] == len(mp3)
        stored_files = list((settings.upload_dir / "theme-music").iterdir())
        assert len(stored_files) == 1
        first_name = stored_files[0].name

        status = client.get("/api/v1/admin/theme-music").json()["themes"]
        assert status["birthday"]["original_name"] == "birthday song.mp3"
        assert status["party"] is None
        assert "stored_name" not in status["birthday"]

        guest.get(f"/api/v1/events/{event_id}")
        download = guest.get(f"/api/v1/events/{event_id}/theme-music")
        assert download.status_code == 200
        assert download.content == mp3
        assert download.headers["accept-ranges"] == "bytes"
        etag1 = download.headers["etag"]
        assert etag1
        ranged = guest.get(
            f"/api/v1/events/{event_id}/theme-music",
            headers={"Range": "bytes=0-99"},
        )
        assert ranged.status_code == 206
        assert ranged.content == mp3[:100]
        assert ranged.headers["content-range"].startswith("bytes 0-99/")
        cached = guest.get(
            f"/api/v1/events/{event_id}/theme-music",
            headers={"If-None-Match": etag1},
        )
        assert cached.status_code == 304

        # Replacing writes a new file, updates the binding and removes the old one.
        m4a = _audio(tmp_path, ".m4a", seconds=0.9)
        replaced = client.post(
            "/api/v1/admin/theme-music/birthday",
            files={"file": ("new.m4a", m4a, "audio/mp4")},
        )
        assert replaced.status_code == 200
        files_after = list((settings.upload_dir / "theme-music").iterdir())
        assert len(files_after) == 1 and files_after[0].name != first_name
        replaced_download = guest.get(f"/api/v1/events/{event_id}/theme-music")
        assert replaced_download.status_code == 200
        assert replaced_download.content == m4a
        assert replaced_download.headers["etag"] != etag1

        # bgm_enabled=0 hides the endpoint even when a theme is bound.
        assert client.patch(
            f"/api/v1/admin/events/{event_id}", json={"bgm_enabled": False}
        ).status_code == 200
        hidden = guest.get(f"/api/v1/events/{event_id}/theme-music")
        assert hidden.status_code == 404
        assert client.patch(
            f"/api/v1/admin/events/{event_id}", json={"bgm_enabled": True}
        ).status_code == 200

        # Changing theme follows the new global binding.
        assert client.patch(
            f"/api/v1/admin/events/{event_id}", json={"theme": "wedding"}
        ).status_code == 200
        assert guest.get(f"/api/v1/events/{event_id}/theme-music").status_code == 404
        removed = client.delete("/api/v1/admin/theme-music/birthday")
        assert removed.status_code == 204
        assert client.get("/api/v1/admin/theme-music").json()["themes"]["birthday"] is None
        assert list((settings.upload_dir / "theme-music").iterdir()) == []
    finally:
        _stop(app)


def test_t10_storage_accounting_and_cache(monkeypatch, tmp_path):
    client, settings, app, event_id = _client_event(
        monkeypatch, tmp_path, "Storage"
    )
    try:
        upload = upload_bytes(
            client, event_id, _jpeg(size=(80, 60)), filename="storage.jpg"
        ).json()
        db = Database(settings.db_path, settings.upload_dir)
        upload_row = db.get_upload(upload["id"])
        event_row = db.get_event(event_id)
        original_bytes = (settings.upload_dir / upload_row["stored_path"]).stat().st_size
        variant_bytes = sum(
            (settings.upload_dir / v["path"]).stat().st_size
            for v in db.list_variants(upload["id"])
        )
        legacy = settings.upload_dir / event_row["dir_name"] / ".legacy"
        legacy.mkdir()
        (legacy / "old.txt").write_text("legacy bytes", encoding="utf-8")
        legacy_bytes = (legacy / "old.txt").stat().st_size

        storage = client.get("/api/v1/admin/storage")
        assert storage.status_code == 200
        data = storage.json()
        assert data["database_bytes"] > 0
        assert data["data_dir_bytes"] >= original_bytes + variant_bytes + legacy_bytes
        assert data["filesystem"]["total_bytes"] > 0
        assert data["filesystem"]["free_bytes"] >= 0
        row = next(e for e in data["events"] if e["event_id"] == event_id)
        assert row["original_bytes"] == original_bytes
        assert row["variant_bytes"] == variant_bytes
        assert row["total_bytes"] == original_bytes + variant_bytes
        assert row["file_count"] == 1 + len(db.list_variants(upload["id"]))
        assert data["theme_music"] == {"count": 0, "bytes": 0}
        assert data["legacy"]["bytes"] == legacy_bytes

        # Within the 60s window the result is cached (new file not counted yet).
        (settings.upload_dir / "new-file.bin").write_bytes(b"12345")
        cached = client.get("/api/v1/admin/storage").json()
        assert cached["data_dir_bytes"] == data["data_dir_bytes"]
        assert client.get("/api/v1/admin/storage").status_code == 200
    finally:
        _stop(app)


def _make_video(path: Path, *, creation_time: str | None = None) -> bytes:
    args = [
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
    ]
    if creation_time:
        args += ["-metadata", f"creation_time={creation_time}"]
    args.append(str(path))
    result = subprocess.run(args, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    return path.read_bytes()


def _jpeg_exif(time_text: str) -> bytes:
    image = Image.new("RGB", (160, 120), (90, 130, 170))
    exif = Image.Exif()
    exif[306] = time_text
    buf = io.BytesIO()
    image.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def _raw_upload(client, event_id, payload, filename, wait=True):
    init = init_upload(client, event_id, filename, len(payload), "Alex")
    assert init.status_code == 201, init.text
    sid = init.json()["session_id"]
    cs = init.json()["chunk_size"]
    for i, offset in enumerate(range(0, len(payload), cs)):
        assert put_chunk(
            client, event_id, sid, i, payload[offset : offset + cs]
        ).status_code == 200
    done = complete_upload(client, event_id, sid)
    assert done.status_code == 201, done.text
    body = done.json()
    if wait:
        return wait_for_upload_final(client, event_id, body["id"])
    return body


def test_t10_live1_iphone_cross_batch_capture_time_and_orphans(
    monkeypatch, tmp_path
):
    client, settings, app, event_id = _client_event(
        monkeypatch, tmp_path, "Live Pair"
    )
    try:
        db = Database(settings.db_path, settings.upload_dir)
        # MOV first, processed as an ordinary video, later paired cross-batch
        # with a HEIC/JPEG still carrying a close capture time.
        mov = _make_video(tmp_path / "IMG_0100.MOV", creation_time="2026-12-18T22:11:03Z")
        video_row = _raw_upload(client, event_id, mov, "IMG_0100.MOV")
        assert video_row["kind"] == "video" and video_row["status"] == "active"
        photo_bytes = _jpeg_exif("2026:12:18 22:11:13")
        photo = upload_bytes(
            client,
            event_id,
            photo_bytes,
            filename="IMG_0100.jpeg",
            nickname="Alex",
        )
        assert photo.status_code == 200, photo.text
        assert wait_until(
            lambda: len(
                [u for u in db.list_uploads(event_id) if u["status"] == "active"]
            )
            == 1,
            timeout=30,
        )
        rows = db.list_uploads(event_id)
        active = [row for row in rows if row["status"] == "active"]
        assert len(active) == 1
        live = active[0]
        assert live["kind"] == "live"
        assert live["original_filename"] == "IMG_0100.jpeg"
        assert live["motion_path"]
        assert set(v["kind"] for v in db.list_variants(live["id"])) == {
            "publish",
            "large",
            "medium",
            "thumb",
            "preview",
        }
        # ZIP contains the still and _motion file.
        exported = client.get(f"/api/v1/admin/events/{event_id}/export.zip")
        assert exported.status_code == 200
        names = zipfile.ZipFile(io.BytesIO(exported.content)).namelist()
        assert any("_motion" in name for name in names)
        assert any(name.endswith("IMG_0100.jpeg") for name in names)

        # Capture times too far apart must stay an ordinary photo + video.
        far_event_id = client.post(
            "/api/v1/admin/events", json={"name": "Far Pair"}
        ).json()["id"]
        far_mov = _make_video(
            tmp_path / "IMG_0200.MOV", creation_time="2026-12-18T23:00:00Z"
        )
        far_video = _raw_upload(client, far_event_id, far_mov, "IMG_0200.MOV")
        assert far_video["kind"] == "video"
        far_photo = upload_bytes(
            client,
            far_event_id,
            _jpeg_exif("2026:12:18 23:05:00"),
            filename="IMG_0200.jpeg",
            nickname="Alex",
        )
        assert far_photo.status_code == 200
        assert wait_until(
            lambda: db.get_upload(far_photo.json()["id"])["task_state"] == "done",
            timeout=30,
        )
        assert db.get_upload(far_video["id"])["kind"] == "video"
        assert db.get_upload(far_photo.json()["id"])["kind"] == "photo"
    finally:
        _stop(app)
