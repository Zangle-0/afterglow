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

from afterglow import pipeline
from afterglow.config import Settings
from afterglow.db import (
    TASK_QUEUED,
    TASK_RUNNING,
    UPLOAD_TASK_PROCESSING,
    UPLOAD_TASK_QUEUED,
    Database,
)
from afterglow.main import create_app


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
        "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=10:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(base),
    )
    ffmpeg_run("-display_rotation", "90", "-i", str(base), "-c", "copy", str(path))
    return path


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


def upload_raw(
    client: TestClient,
    event_id: str,
    path: Path,
    *,
    filename: str | None = None,
    ctype: str = "video/mp4",
    nickname: str = "Alex",
):
    return client.post(
        f"/e/{event_id}/upload",
        files={"file": (filename or path.name, path.read_bytes(), ctype)},
        data={"nickname": nickname},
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
    assert row["width"] == 960 and row["height"] == 720
    variants = {v["kind"]: v for v in db.list_variants(row["id"])}
    assert set(variants) == {"preview", "poster", "poster_thumb"}

    preview_path = settings.data_dir / variants["preview"]["path"]
    preview_tags = ffprobe_json(preview_path, "format_tags")["format"].get("tags", {})
    assert "location" not in preview_tags
    assert "comment" not in preview_tags
    preview_stream = ffprobe_json(preview_path, "stream=codec_name,width,height")["streams"][0]
    assert preview_stream["codec_name"] == "h264"
    assert preview_stream["height"] == 720
    raw_preview = preview_path.read_bytes()
    assert raw_preview.find(b"moov") < raw_preview.find(b"mdat")

    for kind in ("poster", "poster_thumb"):
        poster_path = settings.data_dir / variants[kind]["path"]
        tags = ffprobe_json(poster_path, "format_tags").get("format", {}).get("tags", {})
        assert "location" not in tags and "comment" not in tags
        with Image.open(poster_path) as im:
            assert im.format == "JPEG"
            assert not dict(im.getexif())
            if kind == "poster_thumb":
                assert max(im.size) <= 480
    assert variants["poster"]["width"] == 960
    assert variants["poster_thumb"]["width"] == 480

    preview_resp = client.get(media_url(event_id, row["media_token"], "preview"))
    assert preview_resp.status_code == 200
    assert preview_resp.headers["content-type"].startswith("video/mp4")
    assert preview_resp.headers["cache-control"] == "private"
    range_resp = client.get(
        media_url(event_id, row["media_token"], "preview"),
        headers={"Range": "bytes=0-99"},
    )
    assert range_resp.status_code in (200, 206)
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
    assert stream["width"] < stream["height"]  # portrait after autorotate
    assert stream["height"] == 720
    assert not stream.get("side_data_list")
    assert "rotate" not in (stream.get("tags") or {})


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
    published_dir = settings.data_dir / "events" / event_id / "published" / str(row["id"])
    assert len(list(published_dir.iterdir())) == 3

    client.post(
        f"/admin/events/{event_id}/uploads/{row['id']}/delete",
        follow_redirects=False,
    )
    for kind in ("preview", "poster", "poster_thumb"):
        assert client.get(media_url(event_id, token, kind)).status_code == 404
    assert not published_dir.exists() or list(published_dir.iterdir()) == []
    assert (settings.data_dir / row["stored_path"]).is_file()

    # Orphan video variant is removed by sweep.
    orphan_dir = settings.data_dir / "events" / event_id / "published" / "999"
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
        page = client.get(f"/admin/events/{event_id}")
        assert "publish_failed" in page.text
    else:
        assert resp.status_code == 400


# -- step 4: task queue ----------------------------------------------


def test_failed_task_retries_twice_then_host_retry_recovers(env):
    client, settings = env
    login(client)
    event_id = create_event(client)
    broken = b"\xff\xd8\xff\xe0" + b"\x00" * 50 + b"\xff\xd9"
    resp = client.post(
        f"/e/{event_id}/upload",
        files={"file": ("broken.jpg", broken, "image/jpeg")},
        data={"nickname": "Alex"},
    )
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

    page = client.get(f"/admin/events/{event_id}")
    assert "publish_failed" in page.text
    assert "task: failed" in page.text
    assert f"/uploads/{row['id']}/retry" in page.text

    # Host can retry manually after fixing the original bytes.
    original = settings.data_dir / row["stored_path"]
    original.write_bytes(jpeg_bytes())
    retry = client.post(
        f"/admin/events/{event_id}/uploads/{row['id']}/retry",
        follow_redirects=False,
    )
    assert retry.status_code == 303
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
    resp = client.post(
        f"/e/{event_id}/upload",
        files={"file": ("a.jpg", jpeg_bytes(), "image/jpeg")},
        data={"nickname": "Alex"},
    )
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
    stored = data_dir / "events" / event["id"] / "uploads" / "Alex" / "a.jpg"
    stored.parent.mkdir(parents=True)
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
