# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T7 acceptance coverage: D-1 motion Container parsing + backfill."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from afterglow import pipeline
from afterglow import video as video_module
from afterglow.db import Database
from afterglow.main import create_app
from support import api_login, upload_bytes, wait_until
from test_t6 import (
    ROOT,
    _env,
    _event,
    _insert_jpeg_segment,
    _jpeg_with_metadata,
    _make_mp4,
    _motion_photo_jpeg,
)


def _container_motion_jpeg(
    video: bytes,
    *,
    element: bool = False,
    mime_first: bool = False,
    padding: int = 0,
    gainmap: bytes = b"G" * 4096,
) -> bytes:
    base = _jpeg_with_metadata(size=(240, 160), orientation=1)
    if element:
        if mime_first:
            order = ("Mime", "Semantic", "Length", "Padding")
        else:
            order = ("Semantic", "Mime", "Length", "Padding")
        values = {
            "Mime": "video/mp4",
            "Semantic": "MotionPhoto",
            "Length": str(len(video)),
            "Padding": str(padding),
        }
        item = "<rdf:li rdf:parseType=\"Resource\">" + "".join(
            f"<Item:{name}>{values[name]}</Item:{name}>" for name in order
        ) + "</rdf:li>"
        gain = (
            "<rdf:li rdf:parseType=\"Resource\">"
            "<Item:Semantic>GainMap</Item:Semantic>"
            "<Item:Mime>image/jpeg</Item:Mime>"
            f"<Item:Length>{len(gainmap)}</Item:Length>"
            "<Item:Padding>0</Item:Padding>"
            "</rdf:li>"
        )
        directory = f'<Container:Directory><rdf:Seq>{gain}{item}</rdf:Seq></Container:Directory>'
    else:
        directory = (
            '<Container:Directory><rdf:Seq>'
            '<rdf:li rdf:parseType="Resource"><Container:Item '
            'Item:Mime="image/jpeg" Item:Semantic="Primary" '
            'Item:Length="0" Item:Padding="0"/></rdf:li>'
            '<rdf:li rdf:parseType="Resource"><Container:Item '
            'Item:Mime="image/jpeg" Item:Semantic="GainMap" '
            f'Item:Length="{len(gainmap)}" Item:Padding="0"/></rdf:li>'
            '<rdf:li rdf:parseType="Resource"><Container:Item '
            'Item:Mime="video/mp4" Item:Semantic="MotionPhoto" '
            f'Item:Length="{len(video)}" Item:Padding="{padding}"/></rdf:li>'
            "</rdf:Seq></Container:Directory>"
        )
    xmp = (
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description rdf:about="" '
        'xmlns:GCamera="http://ns.google.com/photos/1.0/camera/" '
        'xmlns:Container="http://ns.google.com/photos/1.0/container/" '
        'xmlns:Item="http://ns.google.com/photos/1.0/container/item/" '
        'GCamera:MotionPhoto="1" GCamera:MotionPhotoVersion="1">'
        f"{directory}</rdf:Description></rdf:RDF></x:xmpmeta>"
    ).encode()
    out = _insert_jpeg_segment(
        base, 0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    )
    return out + gainmap + video + (b"\x00" * padding)


def test_d1_extract_container_element_and_attribute_samples(tmp_path):
    video = _make_mp4(tmp_path / "motion.mp4")
    attr_sample = _container_motion_jpeg(video, element=False, padding=7)
    elem_sample = _container_motion_jpeg(video, element=True)
    old_sample = _motion_photo_jpeg(video)
    plain = _jpeg_with_metadata(size=(120, 80), orientation=1)

    assert pipeline.extract_android_motion(attr_sample) == video
    assert pipeline.extract_android_motion(elem_sample) == video
    assert pipeline.extract_android_motion(old_sample) == video
    assert pipeline.extract_android_motion(plain) is None

    attr_path = tmp_path / "attr.jpg"
    elem_path = tmp_path / "elem.jpg"
    plain_path = tmp_path / "plain.jpg"
    attr_path.write_bytes(attr_sample)
    elem_path.write_bytes(elem_sample)
    plain_path.write_bytes(plain)
    assert pipeline.detect_android_motion_header(attr_path) is True
    assert pipeline.detect_android_motion_header(elem_path) is True
    assert pipeline.detect_android_motion_header(plain_path) is False


def test_d1_container_element_mime_first_with_gainmap(tmp_path):
    video = _make_mp4(tmp_path / "motion-mime-first.mp4")
    padding = 5
    sample = _container_motion_jpeg(
        video, element=True, mime_first=True, padding=padding
    )
    extracted = pipeline.extract_android_motion(sample)
    assert extracted == video
    tail_start = len(sample) - padding - len(video)
    tail = sample[tail_start : tail_start + len(video)]
    assert extracted == tail
    xmp = pipeline.meta.extract_jpeg_xmp(sample)
    assert pipeline._container_motion_tail(xmp) == (len(video), padding)
    path = tmp_path / "mime-first.jpg"
    path.write_bytes(sample)
    assert pipeline.detect_android_motion_header(path) is True
    # GainMap entry is ignored; removing only the MotionPhoto block fails.
    no_motion = sample.replace(b"<Item:Semantic>MotionPhoto</Item:Semantic>", b"")
    assert pipeline.extract_android_motion(no_motion) is None


def _fake_ffprobe_payload(monkeypatch, payload: dict):
    seen = {}

    def fake_run(args, timeout=600):
        seen["args"] = args
        return subprocess.CompletedProcess(
            args, 0, json.dumps(payload), ""
        )

    monkeypatch.setattr(video_module, "missing_media_tools", lambda: [])
    monkeypatch.setattr(video_module, "_run", fake_run)
    return seen


def _stream(
    index,
    width,
    height,
    *,
    nb_frames="0",
    duration="0.000000",
    r_frame_rate="30/1",
    attached_pic=0,
    codec="h264",
):
    return {
        "index": index,
        "codec_type": "video",
        "codec_name": codec,
        "width": width,
        "height": height,
        "nb_frames": nb_frames,
        "duration": duration,
        "r_frame_rate": r_frame_rate,
        "disposition": {"attached_pic": attached_pic},
    }


def test_r2_probe_video_prefers_framed_stream_over_zero_frame(monkeypatch):
    # Real device shape (R4 measured): the moving stream is lower resolution
    # while the full-size still track has nb_frames=1, duration=0 and a
    # denominator-zero frame rate.
    payload = {
        "streams": [
            _stream(
                0,
                1440,
                1080,
                nb_frames="37",
                duration="1.265367",
                r_frame_rate="120/1",
            ),
            _stream(
                1,
                4032,
                3024,
                nb_frames="1",
                duration="0.000000",
                r_frame_rate="1/0",
            ),
        ],
        "format": {"duration": "1.265367"},
    }
    seen = _fake_ffprobe_payload(monkeypatch, payload)
    info = video_module.probe_video(Path("pixel-motion.mp4"))
    assert info["stream_index"] == 0
    assert (info["width"], info["height"]) == (1440, 1080)
    assert info["video_codec"] == "h264"
    entries = seen["args"][seen["args"].index("-show_entries") + 1]
    assert "nb_frames" in entries and "stream_disposition=attached_pic" in entries


def test_r4_probe_video_fallback_uses_frame_count_and_accepts_single_still(
    monkeypatch,
):
    still = _stream(
        0,
        1920,
        1080,
        nb_frames="1",
        duration="0.000000",
        r_frame_rate="1/0",
    )
    low_res_clip = _stream(
        1,
        640,
        480,
        nb_frames="3",
        duration="0.000000",
        r_frame_rate="0/0",
    )
    payload = {
        "streams": [still, low_res_clip],
        "format": {"duration": "1.0"},
    }
    _fake_ffprobe_payload(monkeypatch, payload)
    info = video_module.probe_video(Path("no-moving-stream.mp4"))
    assert info["stream_index"] == 1
    assert (info["width"], info["height"]) == (640, 480)

    only_still = {
        "streams": [still],
        "format": {"duration": "1.0"},
    }
    _fake_ffprobe_payload(monkeypatch, only_still)
    fallback = video_module.probe_video(Path("still-only.mp4"))
    assert fallback["stream_index"] == 0
    assert (fallback["width"], fallback["height"]) == (1920, 1080)


def test_r3_probe_video_missing_nb_frames_uses_duration_and_rate(monkeypatch):
    empty = _stream(
        0,
        4032,
        3024,
        duration="1.182",
        r_frame_rate="0/0",
    )
    empty.pop("nb_frames")
    framed = _stream(
        1,
        1440,
        1080,
        duration="1.265",
        r_frame_rate="30/1",
    )
    framed.pop("nb_frames")
    payload = {
        "streams": [empty, framed],
        "format": {"duration": "1.265"},
    }
    _fake_ffprobe_payload(monkeypatch, payload)
    info = video_module.probe_video(Path("no-nb-frames.mp4"))
    assert info["stream_index"] == 1
    assert (info["width"], info["height"]) == (1440, 1080)
    assert video_module._has_frames(
        {"duration": "1.265", "r_frame_rate": "30/1"}
    ) is True
    assert video_module._has_frames(
        {"duration": "1.265", "r_frame_rate": "0/0"}
    ) is False
    assert video_module._has_frames(
        {"nb_frames": "0", "duration": "1.182", "r_frame_rate": "30/1"}
    ) is False


def test_r2_probe_video_ignores_attached_pic_cover(monkeypatch):
    payload = {
        "streams": [
            _stream(
                0,
                4032,
                3024,
                nb_frames="1",
                duration="0.1",
                attached_pic=1,
                codec="mjpeg",
            ),
            _stream(2, 640, 480, nb_frames="10", duration="1.0"),
        ],
        "format": {"duration": "1.0"},
    }
    _fake_ffprobe_payload(monkeypatch, payload)
    info = video_module.probe_video(Path("cover.mp4"))
    assert info["stream_index"] == 2
    assert (info["width"], info["height"]) == (640, 480)
    assert info["video_codec"] == "h264"

    only_cover = {
        "streams": [payload["streams"][0]],
        "format": {"duration": "0.1"},
    }
    _fake_ffprobe_payload(monkeypatch, only_cover)
    fallback = video_module.probe_video(Path("cover-only.mp4"))
    assert fallback["stream_index"] == 0


def test_r2_transcode_preview_dual_stream_uses_framed_stream(tmp_path):
    src = tmp_path / "dual-stream.mp4"
    dst = tmp_path / "preview.mp4"
    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x480:rate=10:duration=1",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:size=1920x1080:rate=1:duration=0.1",
            "-map",
            "0:v",
            "-map",
            "1:v",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(src),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    source_info = video_module.probe_video(src)
    assert source_info["stream_index"] == 0
    preview_info = video_module.transcode_preview(src, dst)
    assert (preview_info["width"], preview_info["height"]) == (640, 480)
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,nb_frames",
            "-of",
            "json",
            str(dst),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    stream = json.loads(probe.stdout)["streams"][0]
    assert (stream["width"], stream["height"]) == (640, 480)
    assert int(stream["nb_frames"]) > 1


def test_r2_sweep_failed_live_conversion_preserves_existing_photo(
    monkeypatch, tmp_path, caplog
):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        video = _make_mp4(tmp_path / "motion.mp4")
        ev = _event(client, "Preserve Photo")
        plain = _jpeg_with_metadata(size=(240, 160), orientation=1)
        body = upload_bytes(
            client, ev["id"], plain, filename="MVIMG_keep.jpg"
        ).json()
        assert body["kind"] == "photo" and body["status"] == "active"
        db = Database(settings.db_path, settings.upload_dir)
        upload_id = body["id"]
        original = settings.upload_dir / db.get_upload(upload_id)["stored_path"]
        original.write_bytes(_container_motion_jpeg(video))
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute(
                "UPDATE uploads SET pipeline_version = 2 WHERE id = ?",
                (upload_id,),
            )
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
        before_row = db.get_upload(upload_id)
        before_variants = {
            v["kind"]: v for v in db.list_variants(upload_id)
        }
        assert set(before_variants) == {"publish", "large", "medium", "thumb"}
        before_files = {
            kind: (settings.upload_dir / variant["path"]).read_bytes()
            for kind, variant in before_variants.items()
        }

        with monkeypatch.context() as patch:
            patch.setattr(
                pipeline,
                "_transcode_preview",
                lambda *args, **kwargs: (_ for _ in ()).throw(
                    video_module.VideoError("no video stream found")
                ),
            )
            with caplog.at_level(logging.WARNING, logger="afterglow.pipeline"):
                result = pipeline.sweep_event(
                    db, settings.upload_dir, ev["id"]
                )

        assert result["regenerated"] == 0
        after_row = db.get_upload(upload_id)
        assert after_row["status"] == "active"
        assert after_row["kind"] == "photo"
        assert after_row["pipeline_version"] == 2
        assert after_row["sha256"] == before_row["sha256"]
        after_variants = {
            v["kind"]: v for v in db.list_variants(upload_id)
        }
        assert after_variants == before_variants
        for kind, variant in before_variants.items():
            path = settings.upload_dir / variant["path"]
            assert path.is_file()
            assert path.read_bytes() == before_files[kind]
        gallery = client.get(
            f"/api/v1/events/{ev['id']}/gallery"
        ).json()["uploads"]
        assert any(item["id"] == upload_id for item in gallery)
        assert "preserving existing active upload" in caplog.text

        # A later attempt with working transcoding still succeeds and adds
        # the dynamic preview without losing the static photo.
        retry = pipeline.sweep_event(db, settings.upload_dir, ev["id"])
        assert retry["regenerated"] == 1
        live_row = db.get_upload(upload_id)
        assert live_row["kind"] == "live"
        assert live_row["status"] == "active"
        assert live_row["pipeline_version"] == 3
        variants = {v["kind"] for v in db.list_variants(upload_id)}
        assert {"publish", "large", "medium", "thumb", "preview"} <= variants
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_d1_container_rejects_wrong_mime_and_bad_bounds(tmp_path):
    video = _make_mp4(tmp_path / "motion.mp4")
    sample = _container_motion_jpeg(video).replace(
        b'Item:Mime="video/mp4"', b'Item:Mime="video/webm"'
    )
    assert pipeline.extract_android_motion(sample) is None
    sample2 = _container_motion_jpeg(video).replace(
        f'Item:Length="{len(video)}"'.encode(),
        f'Item:Length="{len(video) + 10**6}"'.encode(),
    )
    assert pipeline.extract_android_motion(sample2) is None


def test_d1_container_uploads_become_live_with_variants(monkeypatch, tmp_path):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        video = _make_mp4(tmp_path / "motion.mp4")
        ev = _event(client, "Motion Container")
        for element, name in ((False, "attr.jpg"), (True, "elem.jpg")):
            sample = _container_motion_jpeg(video, element=element)
            resp = upload_bytes(
                client, ev["id"], sample, filename=name, nickname="Alex"
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["kind"] == "live"
            assert body["status"] == "active"
            assert set(body["media"]) == {
                "publish",
                "large",
                "medium",
                "thumb",
                "preview",
            }
            preview = client.get(body["media"]["preview"])
            assert preview.status_code == 200
            assert preview.headers["content-type"].startswith("video/mp4")
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)


def test_d1_startup_backfill_converts_existing_photo_idempotently(
    monkeypatch, tmp_path
):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        video = _make_mp4(tmp_path / "motion.mp4")
        ev = _event(client, "Backfill Motion")
        plain = _jpeg_with_metadata(size=(240, 160), orientation=1)
        body = upload_bytes(
            client, ev["id"], plain, filename="MVIMG_old.jpg"
        ).json()
        assert body["kind"] == "photo"
        db = Database(settings.db_path, settings.upload_dir)
        upload_id = body["id"]
        original = settings.upload_dir / db.get_upload(upload_id)["stored_path"]
        original.write_bytes(_container_motion_jpeg(video))
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute(
                "UPDATE uploads SET pipeline_version = 2 WHERE id = ?",
                (upload_id,),
            )
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
    except Exception:
        app.state.worker.stop()
        raise

    app2 = create_app(settings)
    try:
        assert wait_until(
            lambda: db.get_upload(upload_id)["kind"] == "live"
            and db.get_upload(upload_id)["status"] == "active",
            timeout=60,
        )
        variants = {v["kind"] for v in db.list_variants(upload_id)}
        assert {"publish", "large", "medium", "thumb", "preview"} <= variants
        assert db.get_upload(upload_id)["pipeline_version"] == 3

        tasks_before = len(db.list_tasks(upload_id))
        result = pipeline.sweep_event(
            db, settings.upload_dir, ev["id"], defer_video=True
        )
        assert result["motion_hits"] == 0
        assert db.get_upload(upload_id)["pipeline_version"] == 3
        assert len(db.list_tasks(upload_id)) == tasks_before
    finally:
        app2.state.worker.stop()
        if getattr(app2.state.worker, "_thread", None):
            app2.state.worker._thread.join(timeout=5)


def test_f1_locale_key_sets_placeholders_and_no_backend_message_display():
    zh_path = ROOT / "frontend" / "src" / "i18n" / "zh-CN.js"
    en_path = ROOT / "frontend" / "src" / "i18n" / "en.js"
    line_re = re.compile(r'^\s*"([^"]+)":\s*"(.*)",?\s*$', re.M)
    zh = dict(line_re.findall(zh_path.read_text(encoding="utf-8")))
    en = dict(line_re.findall(en_path.read_text(encoding="utf-8")))
    assert zh and en
    assert set(zh) == set(en)
    placeholder = re.compile(r"\{(\w+)\}")
    for key in zh:
        assert zh[key].strip(), key
        assert en[key].strip(), key
        assert set(placeholder.findall(zh[key])) == set(
            placeholder.findall(en[key])
        ), key
    utils = (ROOT / "frontend" / "src" / "utils.js").read_text(encoding="utf-8")
    assert "err.message" not in utils
    assert "FAILURE_CODE_KEYS" in utils and "ERROR_CODE_KEYS" in utils
    # Both locale dictionaries must cover every literal t("...") key used by
    # application sources (dynamic error/failure maps are tested above).
    used = set()
    for path in (ROOT / "frontend" / "src").rglob("*"):
        if path.suffix not in (".js", ".jsx") or "i18n" in path.parts:
            continue
        used |= set(
            re.findall(r'\bt\(\s*"([^"]+)"', path.read_text(encoding="utf-8"))
        )
    assert used <= set(zh)


def test_d1_backfill_marks_plain_photo_and_survives_audit_failure(
    monkeypatch, tmp_path
):
    client, settings, app = _env(monkeypatch, tmp_path)
    try:
        ev = _event(client, "Audit")
        plain = _jpeg_with_metadata(size=(200, 140), orientation=1)
        plain_body = upload_bytes(
            client, ev["id"], plain, filename="plain.jpg"
        ).json()
        broken_body = upload_bytes(
            client, ev["id"], plain, filename="broken.jpg"
        ).json()
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
        db = Database(settings.db_path, settings.upload_dir)
        with sqlite3.connect(settings.db_path) as conn:
            conn.execute(
                "UPDATE uploads SET pipeline_version = 2 WHERE id IN (?, ?)",
                (plain_body["id"], broken_body["id"]),
            )
        broken_original = (
            settings.upload_dir / db.get_upload(broken_body["id"])["stored_path"]
        )
        broken_original.unlink()
        tasks_before = len(db.list_tasks(plain_body["id"]))
        result = pipeline.sweep_event(
            db, settings.upload_dir, ev["id"], defer_video=True
        )
        assert result["audited"] >= 1
        assert result["audit_failed"] >= 1
        assert db.get_upload(plain_body["id"])["pipeline_version"] == 3
        assert len(db.list_tasks(plain_body["id"])) == tasks_before
        assert db.get_upload(broken_body["id"])["pipeline_version"] == 2
        again = pipeline.sweep_event(
            db, settings.upload_dir, ev["id"], defer_video=True
        )
        assert again["audited"] == 0
    finally:
        app.state.worker.stop()
        if getattr(app.state.worker, "_thread", None):
            app.state.worker._thread.join(timeout=5)
