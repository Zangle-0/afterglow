# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T2b acceptance tests: video pipeline, resumable uploads, task queue."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from afterglow import api, pipeline, sessions
from afterglow import video as video_module
from afterglow.config import Settings
from afterglow.db import (
    TASK_QUEUED,
    TASK_RUNNING,
    UPLOAD_TASK_PROCESSING,
    UPLOAD_TASK_QUEUED,
    Database,
)
from afterglow.main import create_app
from support import api_create_event, api_login, upload_path


# -- helpers ----------------------------------------------------------


def ffmpeg_run(*args: str) -> None:
    result = subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, result.stderr


def ffprobe_json(path: Path, entries: str) -> dict:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", entries, "-of", "json", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def make_mp4(path: Path, *, location: bool = False, seconds: int = 2) -> Path:
    args = [
        "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=10:duration={seconds}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
    ]
    if location:
        args += [
            "-metadata", "location=+31.2304+121.4737/",
            "-metadata", "comment=probe secret",
        ]
    args.append(str(path))
    ffmpeg_run(*args)
    return path


def make_hevc_mov(path: Path, *, location: bool = False) -> Path:
    args = [
        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10:duration=2",
        "-c:v", "libx265", "-pix_fmt", "yuv420p", "-tag:v", "hvc1",
    ]
    if location:
        args += [
            "-metadata", "location=+31.2304+121.4737/",
            "-metadata", "comment=probe secret",
        ]
    args.append(str(path))
    ffmpeg_run(*args)
    return path


def make_rotated_mp4(path: Path, tmp_path: Path) -> Path:
    base = tmp_path / "rot-base.mp4"
    ffmpeg_run(
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=10:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(base),
    )
    ffmpeg_run("-display_rotation", "90", "-i", str(base), "-c", "copy", str(path))
    return path


def make_sized_mp4(
    path: Path, *, width: int, height: int, seconds: int = 1, audio: bool = False,
) -> Path:
    args = [
        "-f", "lavfi", "-i",
        f"testsrc2=size={width}x{height}:rate=10:duration={seconds}",
    ]
    if audio:
        args += [
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
        ]
    args += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if audio:
        args += ["-c:a", "aac", "-shortest"]
    args.append(str(path))
    ffmpeg_run(*args)
    return path


FORMAT_TAG_WHITELIST = {
    "major_brand", "minor_version", "compatible_brands", "encoder",
}
STREAM_TAG_WHITELIST = {"language", "handler_name", "encoder"}
GPS_IFD = 0x8825


def format_tags(path: Path) -> dict:
    return ffprobe_json(path, "format_tags").get("format", {}).get("tags") or {}


def stream_tags(path: Path) -> dict:
    data = ffprobe_json(path, "stream_tags")
    tags: dict = {}
    for stream in data.get("streams", []):
        tags.update(stream.get("tags") or {})
    return tags


def side_data(path: Path) -> list:
    data = ffprobe_json(path, "stream_side_data")
    side: list = []
    for stream in data.get("streams", []):
        side.extend(stream.get("side_data_list") or [])
    return side


def assert_preview_metadata_clean(path: Path) -> None:
    fmt = {k.lower() for k in format_tags(path)}
    tags = {k.lower(): v for k, v in stream_tags(path).items()}
    stm = set(tags)
    assert fmt <= FORMAT_TAG_WHITELIST, f"format tags not whitelisted: {fmt}"
    # ffmpeg 7's MOV demuxer synthesises vendor_id from the fixed
    # QuickTime sample-entry field; only the zero placeholder is allowed.
    allowed_stream = STREAM_TAG_WHITELIST | {"vendor_id"}
    assert stm <= allowed_stream, f"stream tags not whitelisted: {stm}"
    if "vendor_id" in tags:
        assert tags["vendor_id"] == "[0][0][0][0]"
    for entry in side_data(path):
        assert entry.get("side_data_type") != "Display Matrix"


def poster_gps_tags(path: Path) -> dict:
    with Image.open(path) as image:
        try:
            return dict(image.getexif().get_ifd(GPS_IFD))
        except Exception:
            return {}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("MAX_UPLOAD_MB", "25")
    monkeypatch.setenv("MAX_VIDEO_MB", "500")
    settings = Settings()
    client = TestClient(create_app(settings))
    return client, settings


def login(client: TestClient) -> None:
    api_login(client)


def create_event(client: TestClient, name="Dinner", passcode="") -> str:
    return api_create_event(client, name=name, passcode=passcode)


def upload_raw(
    client: TestClient,
    event_id: str,
    path,
    *,
    filename: str | None = None,
    ctype: str = "video/mp4",
    nickname: str = "Alex",
):
    return upload_path(
        client,
        event_id,
        path,
        filename=filename,
        ctype=ctype,
        nickname=nickname,
    )


def media_url(event_id: str, token: str, kind: str) -> str:
    return f"/media/{event_id}/{token}/{kind}"


def jpeg_bytes(color=(20, 120, 200)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (320, 240), color).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def wait_until(predicate, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def init_upload(client, event_id, filename, total_size, nickname="Alex"):
    return client.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": filename, "total_size": total_size, "nickname": nickname},
    )


def put_chunk(client, event_id, session_id, index, payload):
    return client.put(
        f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/{index}",
        content=payload,
        headers={"Content-Type": "application/octet-stream"},
    )


def complete_upload(client, event_id, session_id):
    return client.post(
        f"/api/v1/events/{event_id}/uploads/{session_id}/complete"
    )


# -- step 2: data layer ----------------------------------------------


def test_t2b_migration_idempotent_on_t1_schema(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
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
    row = db.get_upload(1)
    assert row["kind"] == "photo"
    assert row["task_state"] == "done"
    assert row["duration_s"] is None
    assert row["video_codec"] is None
    assert db.list_tasks(1) == []
    assert db.list_sessions() == []

    # Running the migration again is safe and changes nothing.
    db2 = Database(data_dir / "afterglow.db")
    assert db2.get_upload(1)["media_token"] == row["media_token"]


def test_upload_session_migration_adds_upload_id_and_completed_state(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    conn = sqlite3.connect(data_dir / "afterglow.db")
    conn.executescript(
        """
        CREATE TABLE events (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL,
            passcode_hash TEXT, upload_open INTEGER NOT NULL DEFAULT 1);
        CREATE TABLE upload_sessions (
            id TEXT PRIMARY KEY,
            event_id TEXT NOT NULL,
            guest_name TEXT NOT NULL,
            filename TEXT NOT NULL,
            total_size INTEGER NOT NULL,
            received_bytes INTEGER NOT NULL DEFAULT 0,
            chunk_size INTEGER NOT NULL,
            state TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL);
        INSERT INTO events VALUES ('ev1', 'Old', '2026-01-01T00:00:00Z', NULL, 1);
        INSERT INTO upload_sessions VALUES
            ('s1', 'ev1', 'Alex', 'a.jpg', 10, 10, 4194304, 'complete',
             '2026-01-01T00:00:00Z', '2026-01-02T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()
    db = Database(data_dir / "afterglow.db")
    session = db.get_upload_session("ev1", "s1")
    assert session["upload_id"] is None
    assert session["state"] == "completed"
    db.complete_upload_session("s1", 7)
    assert db.get_upload_session("ev1", "s1")["upload_id"] == 7
    db2 = Database(data_dir / "afterglow.db")
    assert db2.get_upload_session("ev1", "s1")["upload_id"] == 7


def test_restart_resets_running_tasks_to_queued(tmp_path):
    data_dir = tmp_path / "data"
    db = Database(data_dir / "afterglow.db")
    event = db.create_event("ev1", "Dinner", None)
    upload_id = db.add_upload(
        event_id=event["id"],
        uploader_label="Alex",
        original_filename="a.jpg",
        stored_path="events/ev1/uploads/Alex/a.jpg",
        size_bytes=10,
        content_type="image/jpeg",
        sha256="abc",
    )
    task_id = db.create_task(upload_id, "photo_pipeline")
    claimed = db.claim_next_task()
    assert claimed["id"] == task_id
    assert claimed["state"] == TASK_RUNNING
    assert claimed["attempts"] == 1
    assert db.get_upload(upload_id)["task_state"] == UPLOAD_TASK_PROCESSING

    # Simulate a process restart: fresh Database resets stale running work.
    db2 = Database(data_dir / "afterglow.db")
    task = db2.get_task(task_id)
    assert task["state"] == TASK_QUEUED
    assert task["attempts"] == 1
    assert db2.get_upload(upload_id)["task_state"] == UPLOAD_TASK_QUEUED


# -- step 3: video pipeline ------------------------------------------


def test_video_mp4_metadata_stripped_and_variants(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = make_mp4(tmp_path / "clip.mp4", location=True)
    source_tags = ffprobe_json(src, "format_tags")["format"]["tags"]
    assert "location" in source_tags and "comment" in source_tags

    resp = upload_raw(client, event_id, src)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["published"] is True

    db = Database(settings.db_path)
    row = db.get_upload(body["upload_id"])
    assert row["kind"] == "video"
    assert row["duration_s"] and row["duration_s"] > 0
    assert row["video_codec"]
    assert row["width"] == 320 and row["height"] == 240
    variants = {v["kind"]: v for v in db.list_variants(row["id"])}
    assert set(variants) == {"preview", "poster", "poster_thumb"}

    preview_path = settings.data_dir / variants["preview"]["path"]
    assert_preview_metadata_clean(preview_path)
    preview_tags = format_tags(preview_path)
    assert "location" not in preview_tags
    assert "comment" not in preview_tags
    preview_stream = ffprobe_json(preview_path, "stream=codec_name,width,height")["streams"][0]
    assert preview_stream["codec_name"] == "h264"
    assert (preview_stream["width"], preview_stream["height"]) == (320, 240)
    raw_preview = preview_path.read_bytes()
    assert raw_preview.find(b"moov") < raw_preview.find(b"mdat")

    for kind in ("poster", "poster_thumb"):
        poster_path = settings.data_dir / variants[kind]["path"]
        tags = ffprobe_json(poster_path, "format_tags").get("format", {}).get("tags", {})
        assert "location" not in tags and "comment" not in tags
        assert poster_gps_tags(poster_path) == {}
        with Image.open(poster_path) as im:
            assert im.format == "JPEG"
            if kind == "poster_thumb":
                assert max(im.size) <= 480
    assert variants["poster"]["width"] == 320
    assert variants["poster_thumb"]["width"] == 320

    preview_resp = client.get(media_url(event_id, row["media_token"], "preview"))
    assert preview_resp.status_code == 200
    assert preview_resp.headers["content-type"].startswith("video/mp4")
    assert preview_resp.headers["cache-control"] == "private, max-age=3600, must-revalidate"
    range_resp = client.get(
        media_url(event_id, row["media_token"], "preview"),
        headers={"Range": "bytes=0-99"},
    )
    assert range_resp.status_code == 206
    assert len(range_resp.content) == 100
    assert range_resp.headers["content-range"].startswith("bytes 0-99/")
    for kind in ("poster", "poster_thumb"):
        assert client.get(media_url(event_id, row["media_token"], kind)).status_code == 200


def test_video_hevc_mov_transcodes_to_h264(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = make_hevc_mov(tmp_path / "clip.mov", location=True)
    resp = upload_raw(client, event_id, src, filename="clip.mov", ctype="video/quicktime")
    assert resp.status_code == 200, resp.text
    assert resp.json()["published"] is True
    db = Database(settings.db_path)
    row = db.get_upload(resp.json()["upload_id"])
    preview = db.get_variant(row["id"], "preview")
    stream = ffprobe_json(settings.data_dir / preview["path"], "stream=codec_name")["streams"][0]
    assert stream["codec_name"] == "h264"
    tags = ffprobe_json(settings.data_dir / preview["path"], "format_tags")
    assert "location" not in tags.get("format", {}).get("tags", {})


def test_video_10bit_hevc_transcodes_to_h264(env, tmp_path):
    # HDR phone video is 10-bit HEVC; the shipped libx264 has no 10-bit
    # support, so the preview transcode must convert to yuv420p first
    # (2026-12-20 live-event failure: encoder refused the 10-bit input).
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = tmp_path / "hdr.mp4"
    ffmpeg_run(
        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
        "-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1",
        "-c:a", "aac", "-shortest", str(src),
    )
    resp = upload_raw(client, event_id, src, filename="hdr.mp4")
    assert resp.status_code == 200, resp.text
    assert resp.json()["published"] is True
    db = Database(settings.db_path)
    row = db.get_upload(resp.json()["upload_id"])
    preview = db.get_variant(row["id"], "preview")
    stream = ffprobe_json(
        settings.data_dir / preview["path"], "stream=codec_name,pix_fmt"
    )["streams"][0]
    assert stream["codec_name"] == "h264"
    assert stream["pix_fmt"] == "yuv420p"


def test_video_rotation_applied_and_cleared(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = make_rotated_mp4(tmp_path / "rot.mp4", tmp_path)
    source_info = ffprobe_json(src, "stream_side_data=rotation")
    assert source_info["streams"][0].get("side_data_list")
    resp = upload_raw(client, event_id, src)
    assert resp.status_code == 200, resp.text
    db = Database(settings.db_path)
    row = db.get_upload(resp.json()["upload_id"])
    preview = settings.data_dir / db.get_variant(row["id"], "preview")["path"]
    info = ffprobe_json(preview, "stream=width,height:stream_side_data=rotation:stream_tags=rotate")
    stream = info["streams"][0]
    assert (stream["width"], stream["height"]) == (720, 1280)
    assert not stream.get("side_data_list")
    assert "rotate" not in (stream.get("tags") or {})
    assert_preview_metadata_clean(preview)


def test_fake_video_rejected_without_row(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    fake = tmp_path / "fake.mp4"
    # PNG bytes with an MP4 brand at the start (renamed/forged file).
    png = tmp_path / "img.png"
    Image.new("RGB", (32, 32), (1, 2, 3)).save(png)
    fake.write_bytes(b"\x00\x00\x00\x18ftypmp42" + png.read_bytes())
    resp = upload_raw(client, event_id, fake)
    assert resp.status_code == 400
    assert Database(settings.db_path).count_uploads(event_id) == 0


def test_delete_during_photo_processing_does_not_resurrect(env, monkeypatch):
    client, settings = env
    login(client)
    event_id = create_event(client)
    db = Database(settings.db_path)
    stored = settings.data_dir / "events" / event_id / "uploads" / "Alex" / "race.jpg"
    stored.parent.mkdir(parents=True)
    payload = jpeg_bytes()
    stored.write_bytes(payload)
    upload_id = db.add_upload(
        event_id=event_id,
        uploader_label="Alex",
        original_filename="race.jpg",
        stored_path=stored.relative_to(settings.data_dir).as_posix(),
        size_bytes=len(payload),
        content_type="image/jpeg",
        sha256=hashlib.sha256(payload).hexdigest(),
        status="processing",
    )
    original_clean = pipeline._clean_original

    def racing_clean(data, kind):
        pipeline.delete_upload(db, settings.data_dir, upload_id)
        return original_clean(data, kind)

    monkeypatch.setattr(pipeline, "_clean_original", racing_clean)
    client.app.state.worker.enqueue(upload_id, "photo_pipeline")
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] in ("done", "failed"),
        timeout=15,
    )
    row = db.get_upload(upload_id)
    assert row["status"] == "deleted"
    assert db.list_variants(upload_id) == []
    published = (
        settings.data_dir
        / db.get_event(event_id)["dir_name"]
        / ".published"
        / str(upload_id)
    )
    assert not published.exists() or list(published.iterdir()) == []
    assert client.get(
        media_url(event_id, row["media_token"], "thumb")
    ).status_code == 404
    assert stored.is_file()


def test_delete_during_video_processing_does_not_resurrect(env, tmp_path, monkeypatch):
    client, settings = env
    login(client)
    event_id = create_event(client)
    db = Database(settings.db_path)
    src = make_mp4(tmp_path / "race.mp4", seconds=1)
    payload = src.read_bytes()
    stored = settings.data_dir / "events" / event_id / "uploads" / "Alex" / "race.mp4"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(payload)
    upload_id = db.add_upload(
        event_id=event_id,
        uploader_label="Alex",
        original_filename="race.mp4",
        stored_path=stored.relative_to(settings.data_dir).as_posix(),
        size_bytes=len(payload),
        content_type="video/mp4",
        sha256=hashlib.sha256(payload).hexdigest(),
        kind="video",
        status="processing",
    )
    original_transcode = video_module.transcode_preview
    raced = {"done": False}

    def racing_transcode(source, destination):
        if not raced["done"]:
            raced["done"] = True
            pipeline.delete_upload(db, settings.data_dir, upload_id)
        return original_transcode(source, destination)

    monkeypatch.setattr(video_module, "transcode_preview", racing_transcode)
    client.app.state.worker.enqueue(upload_id, "video_pipeline")
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] in ("done", "failed"),
        timeout=40,
    )
    row = db.get_upload(upload_id)
    assert row["status"] == "deleted"
    assert db.list_variants(upload_id) == []
    published = (
        settings.data_dir
        / db.get_event(event_id)["dir_name"]
        / ".published"
        / str(upload_id)
    )
    assert not published.exists() or list(published.iterdir()) == []
    for kind in ("preview", "poster", "poster_thumb"):
        assert client.get(
            media_url(event_id, row["media_token"], kind)
        ).status_code == 404


def test_delete_during_failed_processing_stays_deleted(env, monkeypatch):
    client, settings = env
    login(client)
    event_id = create_event(client)
    db = Database(settings.db_path)
    stored = settings.data_dir / "events" / event_id / "uploads" / "Alex" / "fail.jpg"
    stored.parent.mkdir(parents=True)
    payload = jpeg_bytes()
    stored.write_bytes(payload)
    upload_id = db.add_upload(
        event_id=event_id,
        uploader_label="Alex",
        original_filename="fail.jpg",
        stored_path=stored.relative_to(settings.data_dir).as_posix(),
        size_bytes=len(payload),
        content_type="image/jpeg",
        sha256=hashlib.sha256(payload).hexdigest(),
        status="processing",
    )

    def delete_then_fail(image):
        pipeline.delete_upload(db, settings.data_dir, upload_id)
        raise RuntimeError("simulated pipeline failure")

    monkeypatch.setattr(pipeline, "_extract_taken_at", delete_then_fail)
    client.app.state.worker.enqueue(upload_id, "photo_pipeline")
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] in ("done", "failed"),
        timeout=15,
    )
    row = db.get_upload(upload_id)
    assert row["status"] == "deleted"
    assert db.list_variants(upload_id) == []
    assert stored.is_file()


def test_delete_cancels_queued_tasks(tmp_path):
    db = Database(tmp_path / "data" / "afterglow.db")
    event = db.create_event("ev1", "Delete", None)
    upload_id = db.add_upload(
        event_id=event["id"],
        uploader_label="Alex",
        original_filename="a.jpg",
        stored_path="events/ev1/uploads/Alex/a.jpg",
        size_bytes=10,
        content_type="image/jpeg",
        sha256="abc",
        status="processing",
    )
    task_id = db.create_task(upload_id, "photo_pipeline")
    assert pipeline.delete_upload(db, tmp_path / "data", upload_id) is True
    task = db.get_task(task_id)
    assert task["state"] == "done"
    assert task["last_error"] == "upload deleted"
    assert db.get_upload(upload_id)["status"] == "deleted"


def test_delete_video_removes_all_variants_and_sweep_orphans(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = make_mp4(tmp_path / "clip.mp4")
    resp = upload_raw(client, event_id, src)
    assert resp.status_code == 200, resp.text
    db = Database(settings.db_path)
    row = db.get_upload(resp.json()["upload_id"])
    token = row["media_token"]
    event_dir = settings.data_dir / db.get_event(event_id)["dir_name"]
    published_dir = event_dir / ".published" / str(row["id"])
    assert len(list(published_dir.iterdir())) == 3

    deleted = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{row['id']}/delete"
    )
    assert deleted.status_code == 200
    for kind in ("preview", "poster", "poster_thumb"):
        assert client.get(media_url(event_id, token, kind)).status_code == 404
    assert not published_dir.exists() or list(published_dir.iterdir()) == []
    assert (settings.data_dir / row["stored_path"]).is_file()

    # Orphan video variant is removed by sweep.
    orphan_dir = event_dir / ".published" / "999"
    orphan_dir.mkdir(parents=True)
    (orphan_dir / "preview.mp4").write_bytes(b"orphan")
    result = pipeline.sweep_event(db, settings.data_dir, event_id)
    assert result["removed"] >= 1
    assert not orphan_dir.exists()


def test_transcode_failure_visible_to_host(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    # Valid ftyp header and a real tiny video, then corrupt bytes so ffprobe
    # accepts but ffmpeg fails? Use a truncated genuine MP4 that has a
    # header but no decodable frames after the first probe.
    src = make_mp4(tmp_path / "clip.mp4", seconds=1)
    data = src.read_bytes()
    truncated = tmp_path / "broken.mp4"
    # Keep moov/ftyp structure but truncate the mdat payload.
    mdat_pos = data.find(b"mdat")
    assert mdat_pos > 0
    truncated.write_bytes(data[: mdat_pos + 8])
    resp = upload_raw(client, event_id, truncated)
    # Either rejected at validation or accepted then publish_failed.
    if resp.status_code == 200:
        assert resp.json()["published"] is False
        row = Database(settings.db_path).get_upload(resp.json()["upload_id"])
        assert row["status"] == "publish_failed"
        listing = client.get(f"/api/v1/admin/events/{event_id}/uploads").json()
        failed = next(item for item in listing["uploads"] if item["id"] == row["id"])
        assert failed["status"] == "publish_failed"
        assert failed["failure_code"] in pipeline.FAILURE_CODES
    else:
        assert resp.status_code == 400


# -- step 4: task queue ----------------------------------------------


def test_failed_task_retries_twice_then_host_retry_recovers(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    broken = b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9"
    resp = upload_raw(client, event_id, broken, filename="broken.jpg", ctype="image/jpeg")
    assert resp.status_code == 200
    body = resp.json()
    assert body["published"] is False
    assert body["task_state"] == "failed"
    db = Database(settings.db_path)
    row = db.get_upload(body["upload_id"])
    tasks = db.list_tasks(row["id"])
    assert len(tasks) == 1
    assert tasks[0]["state"] == "failed"
    assert tasks[0]["attempts"] == 3  # initial try + 2 retries
    assert row["status"] == "publish_failed"

    listing = client.get(f"/api/v1/admin/events/{event_id}/uploads").json()
    failed = next(item for item in listing["uploads"] if item["id"] == row["id"])
    assert failed["status"] == "publish_failed"
    assert failed["task_state"] == "failed"
    assert failed["failure_code"] in pipeline.FAILURE_CODES

    # Host can retry manually after fixing the original bytes.
    original = settings.data_dir / row["stored_path"]
    original.write_bytes(jpeg_bytes())
    retry = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{row['id']}/retry"
    )
    assert retry.status_code == 200
    assert retry.json()["task_state"] == "queued"
    assert retry.json()["failure_code"] is None
    assert wait_until(
        lambda: db.get_upload(row["id"])["task_state"] == "done", timeout=15
    )
    row = db.get_upload(row["id"])
    assert row["status"] == "active"
    assert client.get(media_url(event_id, row["media_token"], "thumb")).status_code == 200


def test_upload_status_endpoint_shape_and_errors(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    other_event = create_event(client, name="Other")
    resp = upload_raw(client, event_id, jpeg_bytes(), filename="a.jpg", ctype="image/jpeg")
    upload_id = resp.json()["upload_id"]
    status = client.get(f"/api/v1/events/{event_id}/uploads/{upload_id}/status")
    assert status.status_code == 200
    assert status.json() == {
        "upload_id": upload_id,
        "task_state": "done",
        "status": "active",
    }
    wrong = client.get(f"/api/v1/events/{other_event}/uploads/{upload_id}/status")
    assert wrong.status_code == 404
    assert wrong.json()["error"]["code"] == "not_found"
    missing = client.get(f"/api/v1/events/{event_id}/uploads/99999/status")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_restart_resumes_running_task_to_completion(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    settings = Settings()
    db = Database(settings.db_path)
    event = db.create_event("ev1", "Resume", None)
    stored = data_dir / event["dir_name"] / "a.jpg"
    stored.parent.mkdir(parents=True, exist_ok=True)
    payload = jpeg_bytes()
    stored.write_bytes(payload)
    upload_id = db.add_upload(
        event_id=event["id"],
        uploader_label="Alex",
        original_filename="a.jpg",
        stored_path=stored.relative_to(data_dir).as_posix(),
        size_bytes=len(payload),
        content_type="image/jpeg",
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    task_id = db.create_task(upload_id, "photo_pipeline")
    claimed = db.claim_next_task()
    assert claimed["id"] == task_id and claimed["state"] == TASK_RUNNING

    # New app on the same data dir = process restart.
    client = TestClient(create_app(settings))
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] == "done", timeout=20
    )
    row = db.get_upload(upload_id)
    assert row["status"] == "active"
    task = db.get_task(task_id)
    assert task["state"] == "done"
    assert db.get_variant(upload_id, "thumb") is not None


def test_media_still_available_while_task_queued_returns_404(env):
    # Queued/processing uploads have no media yet; once done, variants resolve.
    client, settings = env
    login(client)
    event_id = create_event(client)
    db = Database(settings.db_path)
    event = db.get_event(event_id)
    stored = settings.data_dir / "events" / event_id / "uploads" / "Alex" / "slow.jpg"
    stored.parent.mkdir(parents=True)
    payload = jpeg_bytes()
    stored.write_bytes(payload)
    upload_id = db.add_upload(
        event_id=event["id"],
        uploader_label="Alex",
        original_filename="slow.jpg",
        stored_path=stored.relative_to(settings.data_dir).as_posix(),
        size_bytes=len(payload),
        content_type="image/jpeg",
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    row = db.get_upload(upload_id)
    assert client.get(media_url(event_id, row["media_token"], "thumb")).status_code == 404
    db.create_task(upload_id, "photo_pipeline")
    # The app worker owns the queue and will pick the task up.
    client.app.state.worker.wake()
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] == "done", timeout=20
    )
    assert client.get(media_url(event_id, row["media_token"], "thumb")).status_code == 200


# -- step 5: resumable uploads ---------------------------------------


def test_chunk_upload_out_of_order_duplicate_and_hash(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    payload = (
        b"\xff\xd8\xff\xe0"
        + b"chunk-payload-" * 300_000
        + b"\xff\xd9"
    )
    total = len(payload)
    assert total > 4 * 1024 * 1024  # spans multiple chunks

    init = init_upload(client, event_id, "big.jpg", total)
    assert init.status_code == 201
    body = init.json()
    assert set(body) == {"session_id", "chunk_size", "expires_at"}
    assert body["chunk_size"] == 262144
    session_id = body["session_id"]
    chunk_size = body["chunk_size"]
    chunks = [payload[i:i + chunk_size] for i in range(0, total, chunk_size)]
    assert len(chunks) >= 2

    # Out of order, wrong bytes then duplicate overwrite of chunk 0.
    assert put_chunk(client, event_id, session_id, 1, chunks[1]).json()["received_chunks"] == [1]
    wrong = b"W" * len(chunks[0])
    assert put_chunk(client, event_id, session_id, 0, wrong).json()["received_chunks"] == [0, 1]
    dup = put_chunk(client, event_id, session_id, 0, chunks[0])
    assert dup.status_code == 200
    assert dup.json()["received_chunks"] == [0, 1]

    # Add a trailing empty-ish final chunk if present (out of order first).
    for index in range(2, len(chunks)):
        assert put_chunk(client, event_id, session_id, index, chunks[index]).status_code == 200

    done = complete_upload(client, event_id, session_id)
    assert done.status_code == 201, done.text
    upload = done.json()
    assert upload["task_state"] == "queued"
    assert upload["status"] == "processing"
    assert upload["kind"] == "photo"
    assert upload["original_filename"] == "big.jpg"
    assert upload["size_bytes"] == total
    assert upload["duration_s"] is None

    db = Database(settings.db_path)
    row = db.get_upload(upload["id"])
    stored = settings.data_dir / row["stored_path"]
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == hashlib.sha256(payload).hexdigest()
    event_dir = settings.data_dir / db.get_event(event_id)["dir_name"]
    assert not (event_dir / ".partial" / session_id).exists()
    assert db.get_upload_session(event_id, session_id)["state"] == "completed"


def test_chunk_resume_after_interruption(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    payload = b"\xff\xd8\xff\xe0" + b"Z" * (2_200_000) + b"\xff\xd9"
    total = len(payload)
    init = init_upload(client, event_id, "resume.jpg", total, nickname="")
    session_id = init.json()["session_id"]
    chunk_size = init.json()["chunk_size"]
    chunks = [payload[i:i + chunk_size] for i in range(0, total, chunk_size)]
    assert len(chunks) >= 3
    assert put_chunk(client, event_id, session_id, 0, chunks[0]).status_code == 200

    # Client refreshes/reconnects: fetch received list from the server.
    info = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
    assert info.status_code == 200
    info_body = info.json()
    assert info_body["received_chunks"] == [0]
    assert info_body["state"] == "open"
    assert info_body["total_size"] == total
    assert info_body["chunk_size"] == chunk_size
    assert info_body["session_id"] == session_id

    # Missing chunk reported explicitly before completion.
    missing = complete_upload(client, event_id, session_id)
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "chunks_missing"
    assert missing.json()["error"]["missing_chunks"] == list(range(1, len(chunks)))

    for index in range(1, len(chunks)):
        assert put_chunk(client, event_id, session_id, index, chunks[index]).status_code == 200
    done = complete_upload(client, event_id, session_id)
    assert done.status_code == 201
    upload_id = done.json()["id"]
    db = Database(settings.db_path)
    row = db.get_upload(upload_id)
    stored = settings.data_dir / row["stored_path"]
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == hashlib.sha256(payload).hexdigest()
    assert row["uploader_label"] == "guest"


def test_chunk_upload_returns_immediately_and_photo_variants_reachable(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    payload = jpeg_bytes()
    init = init_upload(client, event_id, "a.jpg", len(payload))
    session_id = init.json()["session_id"]
    assert put_chunk(client, event_id, session_id, 0, payload).status_code == 200
    start = time.perf_counter()
    done = complete_upload(client, event_id, session_id)
    elapsed = time.perf_counter() - start
    assert done.status_code == 201
    body = done.json()
    assert body["task_state"] == "queued"
    assert body["status"] == "processing"
    assert elapsed < 5.0
    db = Database(settings.db_path)
    upload_id = body["id"]
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] == "done", timeout=20
    )
    assert db.get_upload(upload_id)["status"] == "active"
    status = client.get(
        f"/api/v1/events/{event_id}/uploads/{upload_id}/status"
    ).json()
    assert status == {"upload_id": upload_id, "task_state": "done", "status": "active"}
    row = db.get_upload(upload_id)
    thumb = client.get(media_url(event_id, row["media_token"], "thumb"))
    assert thumb.status_code == 200


def test_chunk_session_wrong_event_and_closed_and_expired(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    other_event = create_event(client, name="Other")
    init = init_upload(client, event_id, "a.jpg", len(jpeg_bytes()))
    session_id = init.json()["session_id"]
    assert put_chunk(client, event_id, session_id, 0, jpeg_bytes()).status_code == 200

    wrong_put = put_chunk(client, other_event, session_id, 0, jpeg_bytes())
    assert wrong_put.status_code == 404
    assert wrong_put.json()["error"]["code"] == "not_found"
    wrong_get = client.get(f"/api/v1/events/{other_event}/uploads/{session_id}")
    assert wrong_get.status_code == 404
    wrong_done = complete_upload(client, other_event, session_id)
    assert wrong_done.status_code == 404

    # Expire via DB timestamp, then sweep.
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "UPDATE upload_sessions SET expires_at = '2020-01-01T00:00:00Z' WHERE id = ?",
        (session_id,),
    )
    conn.commit()
    conn.close()
    event_dir = settings.data_dir / Database(settings.db_path).get_event(event_id)["dir_name"]
    partial = event_dir / ".partial" / session_id
    assert partial.is_dir()
    result = sessions.sweep_expired_sessions(Database(settings.db_path), settings.data_dir)
    assert result["expired"] >= 1
    assert not partial.exists()
    assert Database(settings.db_path).get_upload_session(event_id, session_id)["state"] == "expired"
    expired_info = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
    assert expired_info.status_code == 200
    assert expired_info.json()["state"] == "expired"
    assert expired_info.json()["received_chunks"] == []
    expired_put = put_chunk(client, event_id, session_id, 0, jpeg_bytes())
    assert expired_put.status_code == 409
    assert expired_put.json()["error"]["code"] == "session_closed"
    expired_complete = complete_upload(client, event_id, session_id)
    assert expired_complete.status_code == 409
    assert expired_complete.json()["error"]["code"] == "session_closed"

    # Host closing uploads aborts and cleans unfinished sessions.
    init2 = init_upload(client, event_id, "b.jpg", 10)
    sid2 = init2.json()["session_id"]
    assert put_chunk(client, event_id, sid2, 0, b"0123456789").status_code == 200
    partial2 = event_dir / ".partial" / sid2
    assert partial2.is_dir()
    client.post(f"/api/v1/admin/events/{event_id}/toggle-upload")
    assert not partial2.exists()
    assert Database(settings.db_path).get_upload_session(event_id, sid2)["state"] == "aborted"
    aborted_info = client.get(f"/api/v1/events/{event_id}/uploads/{sid2}")
    assert aborted_info.status_code == 200
    assert aborted_info.json()["state"] == "aborted"
    after_close = put_chunk(client, event_id, sid2, 0, b"0123456789")
    assert after_close.status_code == 409
    assert after_close.json()["error"]["code"] == "session_closed"


def test_chunk_api_contract_errors_and_shapes(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    passcode_event = create_event(client, name="Locked", passcode="open-sesame")

    bad_body = client.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": "", "total_size": 10, "nickname": "Alex"},
    )
    assert bad_body.status_code == 400
    assert bad_body.json()["error"]["code"] == "invalid_request"

    too_big = init_upload(client, event_id, "huge.mp4", settings.max_video_bytes + 1)
    assert too_big.status_code == 413
    assert too_big.json()["error"] == {
        "code": "file_too_large",
        "message": too_big.json()["error"]["message"],
    }

    missing_event = init_upload(client, "does-not-exist", "a.jpg", 10)
    assert missing_event.status_code == 404
    assert missing_event.json()["error"]["code"] == "not_found"

    guest = TestClient(create_app(settings))
    locked = init_upload(guest, passcode_event, "a.jpg", 10)
    assert locked.status_code == 401
    assert locked.json()["error"]["code"] == "passcode_required"

    # Closed event rejects init with 403 uploads_closed.
    client.post(f"/api/v1/admin/events/{event_id}/toggle-upload")
    closed = init_upload(client, event_id, "a.jpg", 10)
    assert closed.status_code == 403
    assert closed.json()["error"]["code"] == "uploads_closed"
    client.post(f"/api/v1/admin/events/{event_id}/toggle-upload")  # reopen

    # Empty file and unsupported type at complete.
    s0 = init_upload(client, event_id, "empty.bin", 0).json()["session_id"]
    empty = complete_upload(client, event_id, s0)
    assert empty.status_code == 400
    assert empty.json()["error"]["code"] == "empty_file"

    text = b"not a photo or video"
    s1 = init_upload(client, event_id, "notes.txt", len(text)).json()["session_id"]
    assert put_chunk(client, event_id, s1, 0, text).status_code == 200
    unsupported = complete_upload(client, event_id, s1)
    assert unsupported.status_code == 400
    assert unsupported.json()["error"]["code"] == "unsupported_type"

    # Fake video (image bytes with a video brand) is rejected at complete.
    fake_video = b"\x00\x00\x00\x18ftypmp42" + jpeg_bytes()
    s2 = init_upload(client, event_id, "fake.mp4", len(fake_video)).json()["session_id"]
    assert put_chunk(client, event_id, s2, 0, fake_video).status_code == 200
    fake = complete_upload(client, event_id, s2)
    assert fake.status_code == 400
    assert fake.json()["error"]["code"] == "unsupported_type"

    # Out-of-range chunk index.
    s3 = init_upload(client, event_id, "a.jpg", 10).json()["session_id"]
    bad_index = put_chunk(client, event_id, s3, 5, b"0123456789")
    assert bad_index.status_code == 400
    assert bad_index.json()["error"]["code"] == "invalid_request"
    non_int_index = put_chunk(client, event_id, s3, "abc", b"0123456789")
    assert non_int_index.status_code == 400
    assert non_int_index.json()["error"]["code"] == "invalid_request"
    bad_upload_id = client.get(
        f"/api/v1/events/{event_id}/uploads/not-a-number/status"
    )
    assert bad_upload_id.status_code == 400
    assert bad_upload_id.json()["error"]["code"] == "invalid_request"


def test_healthz_reports_missing_ffmpeg(env, monkeypatch):
    client, _ = env
    monkeypatch.setattr("afterglow.video.missing_media_tools", lambda: ["ffmpeg", "ffprobe"])
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "ffmpeg": False, "libx264": True}


def test_healthz_false_and_video_blocked_when_libx264_missing(
    env, monkeypatch, tmp_path
):
    client, _ = env
    login(client)
    event_id = create_event(client)
    monkeypatch.setattr(
        "afterglow.video._ffmpeg_has_libx264", lambda: False
    )
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "ffmpeg": False, "libx264": False}
    refused = init_upload(client, event_id, "clip.mp4", 10)
    assert refused.status_code == 503
    assert refused.json()["error"]["code"] == "ffmpeg_unavailable"
    assert "libx264" in refused.json()["error"]["message"]
    assert video_module.missing_media_tools() == ["libx264"]


def test_expired_session_swept_on_startup(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    monkeypatch.setenv("ADMIN_PASSWORD", "test-admin-password")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    settings = Settings()
    TestClient(create_app(settings))
    db = Database(settings.db_path)
    event = db.create_event("ev1", "Sweep", None)
    session_id = sessions.new_session_id()
    db.create_upload_session(
        session_id=session_id,
        event_id=event["id"],
        guest_name="Alex",
        filename="a.jpg",
        total_size=10,
        chunk_size=sessions.CHUNK_SIZE,
        expires_at="2020-01-01T00:00:00Z",
    )
    sessions.write_chunk(data_dir, event["id"], session_id, 0, b"0123456789")
    partial = data_dir / event["dir_name"] / ".partial" / session_id
    assert partial.is_dir()

    TestClient(create_app(settings))
    assert not partial.exists()
    assert Database(settings.db_path).get_upload_session(event["id"], session_id)["state"] == "expired"


# -- step 6: host-only original download -----------------------------


def test_original_download_host_only(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    payload = jpeg_bytes()
    resp = upload_raw(client, event_id, payload, filename="a.jpg", ctype="image/jpeg")
    assert resp.status_code == 200
    db = Database(settings.db_path)
    row = db.get_upload(resp.json()["upload_id"])
    url = media_url(event_id, row["media_token"], "original")

    # Host gets the untouched original bytes + private cache header.
    host = client.get(url)
    assert host.status_code == 200
    assert host.content == payload
    assert host.headers["content-type"].startswith("image/jpeg")
    assert host.headers["cache-control"] == "private"

    # Guest on an open (no passcode) event still cannot download original.
    guest = TestClient(create_app(settings))
    assert guest.get(url).status_code == 404
    # Unknown token / missing event are 404 too.
    assert client.get(media_url(event_id, "wrong-token", "original")).status_code == 404
    assert client.get(media_url("no-such-event", row["media_token"], "original")).status_code == 404

    # Passcode event: guest locked -> 404, unlocked -> 404, host -> 200.
    locked_event = create_event(client, name="Locked", passcode="open-sesame")
    resp2 = upload_raw(client, locked_event, payload, filename="b.jpg", ctype="image/jpeg")
    row2 = db.get_upload(resp2.json()["upload_id"])
    locked_url = media_url(locked_event, row2["media_token"], "original")
    guest2 = TestClient(create_app(settings))
    assert guest2.get(locked_url).status_code == 404
    unlocked = guest2.post(
        f"/api/v1/events/{locked_event}/unlock", json={"passcode": "open-sesame"}
    )
    assert unlocked.status_code == 204
    assert guest2.get(locked_url).status_code == 404
    assert client.get(locked_url).status_code == 200

    # Deleted uploads: original 404 for host; restored upload works again.
    deleted = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{row['id']}/delete"
    )
    assert deleted.status_code == 200
    assert client.get(url).status_code == 404
    assert guest.get(url).status_code == 404
    restored = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{row['id']}/restore"
    )
    assert restored.status_code == 200
    assert client.get(url).status_code == 200


def test_original_download_video_bytes_untouched(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = make_mp4(tmp_path / "clip.mp4", location=True)
    original = src.read_bytes()
    resp = upload_raw(client, event_id, src)
    assert resp.status_code == 200
    db = Database(settings.db_path)
    row = db.get_upload(resp.json()["upload_id"])
    url = media_url(event_id, row["media_token"], "original")
    host = client.get(url)
    assert host.status_code == 200
    assert host.content == original
    guest = TestClient(create_app(settings))
    assert guest.get(url).status_code == 404


# -- step 7 handled by video pipeline tests --------------------------


def test_chunk_upload_video_completes_to_variants(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = make_mp4(tmp_path / "clip.mp4", location=True)
    payload = src.read_bytes()
    init = init_upload(client, event_id, "clip.mp4", len(payload))
    session_id = init.json()["session_id"]
    assert put_chunk(client, event_id, session_id, 0, payload).status_code == 200
    done = complete_upload(client, event_id, session_id)
    assert done.status_code == 201
    body = done.json()
    assert body["task_state"] == "queued"
    assert body["status"] == "processing"
    assert body["kind"] == "video"
    db = Database(settings.db_path)
    upload_id = body["id"]
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] == "done", timeout=40
    )
    row = db.get_upload(upload_id)
    assert row["status"] == "active"
    preview = client.get(media_url(event_id, row["media_token"], "preview"))
    assert preview.status_code == 200

# -- T2b rework R1-R10 ------------------------------------------------


@pytest.mark.parametrize(
    "size,expected",
    [
        ((1920, 1080), (1280, 720)),
        ((1080, 1920), (720, 1280)),
        ((640, 360), (640, 360)),
    ],
)
def test_video_preview_fit_box_exact_sizes(tmp_path, size, expected):
    from afterglow import video as video_module

    width, height = size
    src = make_sized_mp4(
        tmp_path / f"in-{width}x{height}.mp4",
        width=width,
        height=height,
        seconds=1,
    )
    preview = tmp_path / f"out-{width}x{height}.mp4"
    video_module.transcode_preview(src, preview)
    stream = ffprobe_json(preview, "stream=codec_name,width,height")["streams"][0]
    assert stream["codec_name"] == "h264"
    assert (stream["width"], stream["height"]) == expected
    assert_preview_metadata_clean(preview)


def test_portrait_chunk_upload_preview_720x1280(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = make_sized_mp4(
        tmp_path / "portrait.mp4", width=1080, height=1920, seconds=2
    )
    payload = src.read_bytes()
    init = init_upload(client, event_id, "portrait.mp4", len(payload))
    session_id = init.json()["session_id"]
    chunk_size = init.json()["chunk_size"]
    for index in range(0, len(payload), chunk_size):
        part = payload[index : index + chunk_size]
        assert put_chunk(client, event_id, session_id, index // chunk_size, part).status_code == 200
    done = complete_upload(client, event_id, session_id)
    assert done.status_code == 201, done.text
    db = Database(settings.db_path)
    upload_id = done.json()["id"]
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] == "done", timeout=60
    )
    row = db.get_upload(upload_id)
    assert row["status"] == "active"
    assert (row["width"], row["height"]) == (720, 1280)
    preview = settings.data_dir / db.get_variant(upload_id, "preview")["path"]
    stream = ffprobe_json(preview, "stream=width,height")["streams"][0]
    assert (stream["width"], stream["height"]) == (720, 1280)
    assert_preview_metadata_clean(preview)
    poster = settings.data_dir / db.get_variant(upload_id, "poster")["path"]
    assert poster_gps_tags(poster) == {}
    with Image.open(poster) as image:
        assert image.size == (720, 1280)


def test_upload_status_anti_enumeration_guest_vs_host(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    locked = create_event(client, name="Locked", passcode="open-sesame")
    payload = jpeg_bytes()
    active = upload_raw(client, event_id, payload, filename="a.jpg", ctype="image/jpeg")
    active_id = active.json()["upload_id"]
    locked_upload = upload_raw(client, locked, payload, filename="b.jpg", ctype="image/jpeg")
    locked_id = locked_upload.json()["upload_id"]
    broken = b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9"
    failed = upload_raw(client, event_id, broken, filename="broken.jpg", ctype="image/jpeg")
    failed_id = failed.json()["upload_id"]
    db = Database(settings.db_path)
    assert db.get_upload(failed_id)["status"] == "publish_failed"

    guest = TestClient(create_app(settings))
    active_status = guest.get(
        f"/api/v1/events/{event_id}/uploads/{active_id}/status"
    )
    assert active_status.status_code == 200
    assert active_status.json() == {
        "upload_id": active_id,
        "task_state": "done",
        "status": "active",
    }
    locked_status_url = f"/api/v1/events/{locked}/uploads/{locked_id}/status"
    locked_locked = guest.get(locked_status_url)
    assert locked_locked.status_code == 404
    assert locked_locked.json()["error"]["code"] == "not_found"
    assert client.get(locked_status_url).status_code == 200
    assert guest.get(
        f"/api/v1/events/{event_id}/uploads/{failed_id}/status"
    ).status_code == 404
    assert client.get(
        f"/api/v1/events/{event_id}/uploads/{failed_id}/status"
    ).json()["status"] == "publish_failed"

    deleted_resp = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{active_id}/delete"
    )
    assert deleted_resp.status_code == 200
    deleted_status_url = (
        f"/api/v1/events/{event_id}/uploads/{active_id}/status"
    )
    assert guest.get(deleted_status_url).status_code == 404
    host_deleted = client.get(deleted_status_url)
    assert host_deleted.status_code == 200
    assert host_deleted.json()["status"] == "deleted"

    unlocked = guest.post(
        f"/api/v1/events/{locked}/unlock", json={"passcode": "open-sesame"}
    )
    assert unlocked.status_code == 204
    assert guest.get(locked_status_url).status_code == 200


def test_chunk_length_validation_missing_chunks_and_complete_idempotent(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    init = init_upload(client, event_id, "multi.jpg", 262144 + 10)
    chunk_size = init.json()["chunk_size"]
    total = chunk_size + 10
    assert init.status_code == 201
    session_id = init.json()["session_id"]

    short_non_last = put_chunk(client, event_id, session_id, 0, b"12345")
    assert short_non_last.status_code == 400
    assert short_non_last.json()["error"]["code"] == "invalid_request"
    too_long = put_chunk(
        client, event_id, session_id, 0, b"X" * (chunk_size + 1)
    )
    assert too_long.status_code == 400
    assert too_long.json()["error"]["code"] == "invalid_request"
    short_last = put_chunk(client, event_id, session_id, 1, b"L" * 9)
    assert short_last.status_code == 400
    assert short_last.json()["error"]["code"] == "invalid_request"

    first = b"\xff\xd8\xff\xe0" + b"A" * (chunk_size - 4)
    last = b"B" * 10
    assert put_chunk(client, event_id, session_id, 0, first).status_code == 200
    missing = complete_upload(client, event_id, session_id)
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "chunks_missing"
    assert missing.json()["error"]["missing_chunks"] == [1]
    assert "missing" not in missing.json()["error"]
    assert put_chunk(client, event_id, session_id, 1, last).status_code == 200
    done = complete_upload(client, event_id, session_id)
    assert done.status_code == 201, done.text
    upload_id = done.json()["id"]
    assert done.json()["status"] == "processing"
    assert done.json()["task_state"] == "queued"
    again = complete_upload(client, event_id, session_id)
    assert again.status_code == 201
    assert again.json()["id"] == upload_id
    info = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
    assert info.status_code == 200
    assert info.json()["state"] == "completed"
    assert info.json()["received_chunks"] == []
    closed = put_chunk(client, event_id, session_id, 0, first)
    assert closed.status_code == 409
    assert closed.json()["error"]["code"] == "session_closed"


def test_chunk_body_limit_rejects_oversized_before_buffering(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    init = init_upload(client, event_id, "tiny.jpg", 10)
    session_id = init.json()["session_id"]
    url = f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/0"

    # Content-Length path: a 1 MiB body for a 10-byte chunk is rejected.
    huge = client.put(
        url,
        content=b"X" * (1024 * 1024),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert huge.status_code == 400
    assert huge.json()["error"]["code"] == "invalid_request"

    # Streamed/chunked path without Content-Length is also bounded.
    def chunks():
        yield b"X" * 6
        yield b"Y" * 6

    streamed = client.put(
        url,
        content=chunks(),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert streamed.status_code == 400
    assert streamed.json()["error"]["code"] == "invalid_request"

    # No partial file was committed by rejected attempts.
    info = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
    assert info.status_code == 200
    assert info.json()["received_chunks"] == []
    assert client.put(url, content=b"0123456789").status_code == 200


def test_complete_validation_failures_abort_session_and_cleanup(env):
    client, settings = env
    login(client)
    event_id = create_event(client)

    def check_aborted(session_id, response, status_code, code):
        assert response.status_code == status_code, response.text
        assert response.json()["error"]["code"] == code
        db = Database(settings.db_path)
        assert db.get_upload_session(event_id, session_id)["state"] == "aborted"
        event_dir = settings.data_dir / db.get_event(event_id)["dir_name"]
        partial = event_dir / ".partial" / session_id
        assert not partial.exists()
        repeat = complete_upload(client, event_id, session_id)
        assert repeat.status_code == 409
        assert repeat.json()["error"]["code"] == "session_closed"

    s0 = init_upload(client, event_id, "empty.bin", 0).json()["session_id"]
    check_aborted(s0, complete_upload(client, event_id, s0), 400, "empty_file")

    text = b"not a photo or video"
    s1 = init_upload(client, event_id, "notes.txt", len(text)).json()["session_id"]
    assert put_chunk(client, event_id, s1, 0, text).status_code == 200
    check_aborted(
        s1, complete_upload(client, event_id, s1), 400, "unsupported_type"
    )

    payload = jpeg_bytes()
    s2 = init_upload(client, event_id, "over.jpg", len(payload)).json()["session_id"]
    original_limit = settings.max_upload_bytes
    settings.max_upload_bytes = 10
    assert put_chunk(client, event_id, s2, 0, payload).status_code == 200
    check_aborted(
        s2, complete_upload(client, event_id, s2), 413, "file_too_large"
    )
    settings.max_upload_bytes = original_limit

    s3 = init_upload(client, event_id, "short.jpg", 10).json()["session_id"]
    assert put_chunk(client, event_id, s3, 0, b"0123456789").status_code == 200
    chunk = sessions.chunk_path(settings.data_dir, event_id, s3, 0)
    chunk.write_bytes(b"12345")
    check_aborted(
        s3, complete_upload(client, event_id, s3), 400, "invalid_request"
    )


def test_chunk_and_complete_storage_errors_keep_session_open(env, monkeypatch):
    client, settings = env
    login(client)
    event_id = create_event(client)
    payload = jpeg_bytes()
    init = init_upload(client, event_id, "a.jpg", len(payload))
    session_id = init.json()["session_id"]

    original_write_chunk = sessions.write_chunk

    def failing_write(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(sessions, "write_chunk", failing_write)
    failed_put = put_chunk(client, event_id, session_id, 0, payload)
    assert failed_put.status_code == 503
    assert failed_put.json()["error"]["code"] == "storage_unavailable"
    info = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
    assert info.status_code == 200
    assert info.json()["state"] == "open"
    assert info.json()["received_chunks"] == []

    monkeypatch.setattr(sessions, "write_chunk", original_write_chunk)
    assert put_chunk(client, event_id, session_id, 0, payload).status_code == 200

    original_read_bytes = Path.read_bytes

    def failing_read_bytes(self):
        if self.suffix == ".part":
            raise OSError("read failed")
        return original_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", failing_read_bytes)
    failed_complete = complete_upload(client, event_id, session_id)
    assert failed_complete.status_code == 503
    assert failed_complete.json()["error"]["code"] == "storage_unavailable"
    info = client.get(f"/api/v1/events/{event_id}/uploads/{session_id}")
    assert info.status_code == 200
    assert info.json()["state"] == "open"
    assert info.json()["received_chunks"] == [0]

    monkeypatch.setattr(Path, "read_bytes", original_read_bytes)
    done = complete_upload(client, event_id, session_id)
    assert done.status_code == 201, done.text


def test_ffmpeg_missing_contract(env, monkeypatch, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    missing: list[str] = []
    monkeypatch.setattr(
        "afterglow.video.missing_media_tools", lambda: list(missing)
    )
    assert client.get("/healthz").json() == {
        "status": "ok",
        "ffmpeg": True,
        "libx264": video_module.libx264_available(),
    }
    missing[:] = ["ffmpeg", "ffprobe"]
    dead = client.get("/healthz")
    assert dead.status_code == 200
    assert dead.json() == {
        "status": "ok",
        "ffmpeg": False,
        "libx264": video_module.libx264_available(),
    }

    refused_init = init_upload(client, event_id, "clip.mp4", 10)
    assert refused_init.status_code == 503
    assert refused_init.json()["error"]["code"] == "ffmpeg_unavailable"

    photo = jpeg_bytes()
    p_init = init_upload(client, event_id, "a.jpg", len(photo))
    assert p_init.status_code == 201
    p_sid = p_init.json()["session_id"]
    assert put_chunk(client, event_id, p_sid, 0, photo).status_code == 200
    p_done = complete_upload(client, event_id, p_sid)
    assert p_done.status_code == 201, p_done.text
    p_id = p_done.json()["id"]
    db = Database(settings.db_path)
    assert wait_until(
        lambda: db.get_upload(p_id)["task_state"] == "done", timeout=20
    )
    assert db.get_upload(p_id)["status"] == "active"

    missing[:] = []
    src = make_mp4(tmp_path / "clip.mp4", seconds=1)
    video_bytes = src.read_bytes()
    v_init = init_upload(client, event_id, "clip.mp4", len(video_bytes))
    assert v_init.status_code == 201
    v_sid = v_init.json()["session_id"]
    assert put_chunk(client, event_id, v_sid, 0, video_bytes).status_code == 200
    missing[:] = ["ffmpeg", "ffprobe"]
    v_refused = complete_upload(client, event_id, v_sid)
    assert v_refused.status_code == 503
    assert v_refused.json()["error"]["code"] == "ffmpeg_unavailable"
    v_info = client.get(f"/api/v1/events/{event_id}/uploads/{v_sid}")
    assert v_info.status_code == 200
    assert v_info.json()["state"] == "open"
    assert v_info.json()["received_chunks"] == [0]
    missing[:] = []
    v_done = complete_upload(client, event_id, v_sid)
    assert v_done.status_code == 201, v_done.text
    v_id = v_done.json()["id"]
    assert wait_until(
        lambda: db.get_upload(v_id)["task_state"] == "done", timeout=40
    )


def test_admin_retry_api_guard(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    other_event = create_event(client, name="Other")
    broken = b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9"
    failed = upload_raw(client, event_id, broken, filename="broken.jpg", ctype="image/jpeg")
    assert failed.status_code == 200
    assert failed.json()["published"] is False
    upload_id = failed.json()["upload_id"]
    db = Database(settings.db_path)
    row = db.get_upload(upload_id)
    assert row["task_state"] == "failed"

    url = f"/api/v1/admin/events/{event_id}/uploads/{upload_id}/retry"
    guest = TestClient(create_app(settings))
    unauth = guest.post(url)
    assert unauth.status_code == 401
    assert unauth.json()["error"]["code"] == "unauthorized"
    wrong_event = client.post(
        f"/api/v1/admin/events/{other_event}/uploads/{upload_id}/retry"
    )
    assert wrong_event.status_code == 404
    assert wrong_event.json()["error"]["code"] == "not_found"
    missing = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/99999/retry"
    )
    assert missing.status_code == 404

    original = settings.data_dir / row["stored_path"]
    original.write_bytes(jpeg_bytes())
    retry = client.post(url)
    assert retry.status_code == 200, retry.text
    body = retry.json()
    assert body["id"] == upload_id
    assert body["task_state"] == "queued"
    assert body["status"] == "processing"
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] == "done", timeout=20
    )
    again = client.post(url)
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "invalid_state"

    tasks_before = len(db.list_tasks(upload_id))
    again2 = client.post(url)
    assert again2.status_code == 409
    assert again2.json()["error"]["code"] == "invalid_state"
    assert len(db.list_tasks(upload_id)) == tasks_before

    # A host-deleted failed upload is not retryable (status deleted wins).
    broken2 = b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9"
    failed2 = upload_raw(client, event_id, broken2, filename="broken2.jpg", ctype="image/jpeg")
    failed2_id = failed2.json()["upload_id"]
    deleted = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{failed2_id}/delete"
    )
    assert deleted.status_code == 200
    deleted_retry = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{failed2_id}/retry"
    )
    assert deleted_retry.status_code == 409
    assert deleted_retry.json()["error"]["code"] == "invalid_state"
    assert len(db.list_tasks(failed2_id)) == 1


def test_retry_attempts_keep_status_processing_until_exhausted(tmp_path):
    data_dir = tmp_path / "data"
    db = Database(data_dir / "afterglow.db")
    event = db.create_event("ev1", "Retry", None)
    upload_id = db.add_upload(
        event_id=event["id"],
        uploader_label="Alex",
        original_filename="a.jpg",
        stored_path="events/ev1/uploads/Alex/a.jpg",
        size_bytes=10,
        content_type="image/jpeg",
        sha256="abc",
        status="processing",
    )
    task_id = db.create_task(upload_id, "photo_pipeline")
    for attempt in (1, 2):
        claimed = db.claim_next_task()
        assert claimed["id"] == task_id
        assert claimed["attempts"] == attempt
        retried = db.record_task_failure(task_id, upload_id, "transient")
        assert retried is True
        row = db.get_upload(upload_id)
        assert row["task_state"] == "queued"
        assert row["status"] == "processing"
    claimed = db.claim_next_task()
    assert claimed["attempts"] == 3
    retried = db.record_task_failure(task_id, upload_id, "final")
    assert retried is False
    row = db.get_upload(upload_id)
    assert row["task_state"] == "failed"
    assert row["status"] == "publish_failed"
    assert db.get_task(task_id)["state"] == "failed"


def test_upload_fields_duration_and_video_taken_at(env, tmp_path):
    client, settings = env
    login(client)
    event_id = create_event(client)
    src = tmp_path / "stamped.mp4"
    ffmpeg_run(
        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-metadata", "creation_time=2026-01-02T03:04:05Z", str(src),
    )
    source_creation = format_tags(src).get("creation_time")
    assert source_creation
    payload = src.read_bytes()
    init = init_upload(client, event_id, "stamped.mp4", len(payload))
    session_id = init.json()["session_id"]
    assert put_chunk(client, event_id, session_id, 0, payload).status_code == 200
    done = complete_upload(client, event_id, session_id)
    assert done.status_code == 201, done.text
    body = done.json()
    assert body["kind"] == "video"
    assert "duration_s" in body
    upload_id = body["id"]
    db = Database(settings.db_path)
    assert wait_until(
        lambda: db.get_upload(upload_id)["task_state"] == "done", timeout=40
    )
    row = db.get_upload(upload_id)
    assert row["taken_at"] == source_creation
    serialized = api.serialize_upload(db, row)
    assert serialized["duration_s"] == round(row["duration_s"], 1)
    assert serialized["taken_at"] == source_creation
    preview = settings.data_dir / db.get_variant(upload_id, "preview")["path"]
    assert_preview_metadata_clean(preview)
    assert "creation_time" not in {k.lower() for k in format_tags(preview)}

    photo = upload_raw(client, event_id, jpeg_bytes(), filename="a.jpg", ctype="image/jpeg")
    photo_row = db.get_upload(photo.json()["upload_id"])
    photo_serialized = api.serialize_upload(db, photo_row)
    assert photo_serialized["duration_s"] is None


def test_original_publish_failed_attachment_and_sanitized_filename(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    broken = b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9"
    failed = upload_raw(client, event_id, broken, filename="failed photo.jpg", ctype="image/jpeg")
    assert failed.status_code == 200
    assert failed.json()["published"] is False
    db = Database(settings.db_path)
    row = db.get_upload(failed.json()["upload_id"])
    assert row["status"] == "publish_failed"
    url = media_url(event_id, row["media_token"], "original")
    host = client.get(url)
    assert host.status_code == 200
    assert host.content == broken
    disposition = host.headers["content-disposition"]
    assert disposition.startswith("attachment")
    assert "failed photo.jpg" in disposition
    guest = TestClient(create_app(settings))
    assert guest.get(url).status_code == 404

    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "UPDATE uploads SET original_filename = ? WHERE id = ?",
        ('..\\evil\r\nX-Injected: 1".jpg', row["id"]),
    )
    conn.commit()
    conn.close()
    sanitized = client.get(url)
    assert sanitized.status_code == 200
    cleaned = sanitized.headers["content-disposition"]
    assert cleaned.startswith("attachment")
    assert "evil" in cleaned
    assert "\r" not in cleaned and "\n" not in cleaned

    deleted = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{row['id']}/delete"
    )
    assert deleted.status_code == 200
    assert client.get(url).status_code == 404


def test_host_uploads_api_original_url_and_pending_state(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    uploaded = upload_raw(
        client, event_id, jpeg_bytes(), filename="a.jpg", ctype="image/jpeg"
    ).json()
    db = Database(settings.db_path)
    row = db.get_upload(uploaded["upload_id"])

    # The React SPA shell is what /admin/events/{id} serves now.
    shell = client.get(f"/admin/events/{event_id}")
    assert shell.status_code == 200
    assert '<div id="root">' in shell.text

    listing = client.get(f"/api/v1/admin/events/{event_id}/uploads").json()["uploads"]
    active_row = next(item for item in listing if item["id"] == row["id"])
    assert active_row["original_url"] == (
        f'/media/{event_id}/{row["media_token"]}/original'
    )
    assert active_row["media"]

    # A processing upload is still visible to the host with its original_url.
    stored = settings.data_dir / "events" / event_id / "uploads" / "Alex" / "b.jpg"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(jpeg_bytes((1, 2, 3)))
    pending_id = db.add_upload(
        event_id=event_id,
        uploader_label="Alex",
        original_filename="b.jpg",
        stored_path=stored.relative_to(settings.data_dir).as_posix(),
        size_bytes=stored.stat().st_size,
        content_type="image/jpeg",
        sha256="pending",
        status="processing",
        task_state="processing",
    )
    pending_row = db.get_upload(pending_id)
    listing = client.get(f"/api/v1/admin/events/{event_id}/uploads").json()["uploads"]
    pending = next(item for item in listing if item["id"] == pending_id)
    assert pending["task_state"] == "processing"
    assert pending["original_url"] == (
        f'/media/{event_id}/{pending_row["media_token"]}/original'
    )
    assert "media" not in pending

    deleted = client.post(
        f"/api/v1/admin/events/{event_id}/uploads/{row['id']}/delete"
    )
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "deleted"
    assert deleted.json()["original_url"] is None
    assert "media" not in deleted.json()


def test_startup_sweep_defers_missing_video_variants_to_queue(tmp_path):
    data_dir = tmp_path / "data"
    db = Database(data_dir / "afterglow.db")
    event = db.create_event("ev1", "Videos", None)
    stored = data_dir / "events" / event["id"] / "uploads" / "Alex" / "v.mp4"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)
    upload_id = db.add_upload(
        event_id=event["id"],
        uploader_label="Alex",
        original_filename="v.mp4",
        stored_path=stored.relative_to(data_dir).as_posix(),
        size_bytes=stored.stat().st_size,
        content_type="video/mp4",
        sha256="video-sha",
        kind="video",
        status="active",
        task_state="done",
    )
    assert pipeline.sweep_all(db, data_dir, defer_video=True) is None
    assert db.list_variants(upload_id) == []
    tasks = db.list_tasks(upload_id)
    assert len(tasks) == 1
    assert tasks[0]["type"] == "video_pipeline"
    assert tasks[0]["state"] == TASK_QUEUED
    row = db.get_upload(upload_id)
    assert row["status"] == "active"
    assert row["task_state"] == "queued"

    # Repeated sweep must not enqueue duplicate video tasks.
    pipeline.sweep_all(db, data_dir, defer_video=True)
    assert len(db.list_tasks(upload_id)) == 1


def test_event_page_lan_only_and_public_qr_modes(env, monkeypatch):
    client, settings = env
    login(client)
    event_id = create_event(client)
    lan_detail = client.get(f"/api/v1/admin/events/{event_id}").json()
    assert lan_detail["guest_urls"]["lan"].endswith(f"/e/{event_id}")
    assert lan_detail["guest_urls"]["public"] == ""

    monkeypatch.setenv("PUBLIC_BASE_URL", "https://example.com/album")
    settings2 = Settings()
    client2 = TestClient(create_app(settings2), base_url="https://testserver")
    login(client2)
    both_detail = client2.get(f"/api/v1/admin/events/{event_id}").json()
    assert both_detail["guest_urls"]["lan"].endswith(f"/e/{event_id}")
    assert both_detail["guest_urls"]["public"] == (
        "https://example.com/album/e/" + event_id
    )


def test_admin_home_event_overview_counts_and_latest_upload(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    photo = upload_raw(client, event_id, jpeg_bytes(), filename="a.jpg", ctype="image/jpeg")
    assert photo.status_code == 200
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
    listing = client.get("/api/v1/admin/events")
    assert listing.status_code == 200
    event = next(item for item in listing.json()["events"] if item["id"] == event_id)
    # v1.2 counts only active uploads; processing video is not counted.
    assert event["upload_count"] == 1
    assert event["photo_count"] == 1
    assert event["video_count"] == 0
    assert event["failed_count"] == 0
    assert event["last_upload_at"] and event["last_upload_at"].startswith("20")


def test_guest_upload_page_spa_and_closed_upload_rejection(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    page = client.get(f"/e/{event_id}")
    assert page.status_code == 200
    assert '<div id="root">' in page.text
    # Both guest routes serve the same React SPA shell.
    screen = client.get(f"/e/{event_id}/screen")
    assert screen.status_code == 200
    assert '<div id="root">' in screen.text

    closed = client.post(f"/api/v1/admin/events/{event_id}/toggle-upload")
    assert closed.status_code == 200
    info = client.get(f"/api/v1/events/{event_id}").json()
    assert info["upload_open"] is False
    refused = init_upload(client, event_id, "a.jpg", 10)
    assert refused.status_code == 403
    assert refused.json()["error"]["code"] == "uploads_closed"


def test_failed_upload_error_reason_visible_to_host(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    broken = b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9"
    resp = upload_raw(client, event_id, broken, filename="broken.jpg", ctype="image/jpeg")
    assert resp.status_code == 200
    assert resp.json()["published"] is False
    db = Database(settings.db_path)
    upload_id = resp.json()["upload_id"]
    task = db.list_tasks(upload_id)[-1]
    assert task["last_error"] in pipeline.FAILURE_CODES
    assert task["last_error"] == "image_decode_failed"
    listing = client.get(f"/api/v1/admin/events/{event_id}/uploads").json()["uploads"]
    row = next(item for item in listing if item["id"] == upload_id)
    assert row["failure_code"] == "image_decode_failed"
    assert "failure_reason" not in row
    assert str(settings.data_dir) not in json.dumps(row)


def test_poster_short_clip_uses_midpoint(tmp_path):
    from afterglow import video as video_module

    src = tmp_path / "short.mp4"
    ffmpeg_run(
        "-f", "lavfi", "-i", "color=c=red:s=160x120:r=10:d=0.2",
        "-f", "lavfi", "-i", "color=c=blue:s=160x120:r=10:d=0.6",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src),
    )
    preview = tmp_path / "short-preview.mp4"
    info = video_module.transcode_preview(src, preview)
    assert info["duration_s"] is not None and info["duration_s"] < 1
    poster = tmp_path / "poster.jpg"
    video_module.extract_poster(preview, poster)
    with Image.open(poster) as image:
        rgb = image.convert("RGB")
        r, g, b = rgb.getpixel((rgb.width // 2, rgb.height // 2))
    assert b > 100 and b > r + 50
