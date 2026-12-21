# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T11 H6 render guard: portrait/landscape media in the lightbox at 4 viewports.

Samples: 900x1600 portrait photo, 720x1280 portrait video, 900x1600 portrait
live photo (still + 720x1280 motion), and a 1600x900 landscape photo.  Each
is opened at 1920x1080, 390x844, 844x390 (short landscape) and 1366x768 in
normal and fullscreen lightbox states; media boxes must stay inside the
viewport and the live motion overlay must match the still frame box.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from t11_render_support import (
    ChromeCdp,
    T11Server,
    artifact_dir,
    make_live_photo,
    make_photo,
    make_video,
    upload_bytes_http,
)

VIEWPORTS = [(1920, 1080), (390, 844), (844, 390), (1366, 768)]


@pytest.fixture(scope="module")
def server_with_samples():
    with T11Server() as server:
        event = server.create_event("T11 Lightbox", theme="afterglow")
        event_id = event["id"]
        with server.guest() as guest:
            portrait = make_photo(
                server.tmp_dir / "portrait-900x1600.jpg",
                (900, 1600),
                color=(66, 116, 176),
            )
            landscape = make_photo(
                server.tmp_dir / "landscape-1600x900.jpg",
                (1600, 900),
                color=(176, 116, 66),
            )
            video = make_video(
                server.tmp_dir / "portrait-720x1280.mp4",
                (720, 1280),
            )
            live = make_live_photo(
                server.tmp_dir / "live-900x1600.jpg",
                server.tmp_dir,
                size=(900, 1600),
                video_size=(720, 1280),
            )
            uploads = {
                "portrait-photo": upload_bytes_http(
                    server, guest, event_id, portrait, "portrait.jpg"
                ),
                "landscape-photo": upload_bytes_http(
                    server, guest, event_id, landscape, "landscape.jpg"
                ),
                "portrait-video": upload_bytes_http(
                    server, guest, event_id, video, "clip.mp4"
                ),
                "portrait-live": upload_bytes_http(
                    server, guest, event_id, live, "MVIMG_live.jpg"
                ),
            }
        assert uploads["portrait-live"]["kind"] == "live", uploads["portrait-live"]
        assert uploads["portrait-video"]["kind"] == "video"
        yield server, event_id, uploads


def _ready_expr(sample: str) -> str:
    img = (
        "(() => { const img = document.querySelector('.lb-photo-wrap img');"
        " return Boolean(img && img.complete && img.naturalWidth > 0); })()"
    )
    video = (
        "(() => { const v = document.querySelector('video.lb-video');"
        " return Boolean(v && v.readyState >= 1 && v.videoWidth > 0); })()"
    )
    if sample == "portrait-video":
        return video
    if sample == "portrait-live":
        return (
            "(() => { const img = document.querySelector('.lb-photo-wrap img');"
            " const v = document.querySelector('video.lb-live-video');"
            " return Boolean(img && img.complete && img.naturalWidth > 0 &&"
            " v && v.readyState >= 1); })()"
        )
    return img


MEASURE_JS = """(() => {
    const read = (el) => {
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { left: r.left, top: r.top, right: r.right, bottom: r.bottom,
                 width: r.width, height: r.height };
    };
    return {
        img: read(document.querySelector('.lb-photo-wrap img')),
        video: read(document.querySelector('video.lb-video')),
        liveVideo: read(document.querySelector('video.lb-live-video')),
        viewport: { width: window.innerWidth, height: window.innerHeight },
        fullscreen: Boolean(document.querySelector('.lb.is-fullscreen')),
    };
})()"""


def _measure(page: ChromeCdp) -> dict:
    return page.eval(MEASURE_JS)


def _assert_inside(box: dict, width: int, height: int, label: str) -> None:
    assert box and box["width"] > 0 and box["height"] > 0, f"{label}: empty box {box}"
    tol = 0.6
    assert box["left"] >= -tol, f"{label}: left {box['left']} < 0 ({box})"
    assert box["top"] >= -tol, f"{label}: top {box['top']} < 0 ({box})"
    assert box["right"] <= width + tol, (
        f"{label}: right {box['right']} > viewport width {width} ({box})"
    )
    assert box["bottom"] <= height + tol, (
        f"{label}: bottom {box['bottom']} > viewport height {height} ({box})"
    )


def _assert_sample_boxes(sample: str, data: dict, width: int, height: int, tag: str) -> None:
    assert data["viewport"]["width"] == width, data
    assert data["viewport"]["height"] == height, data
    if sample == "portrait-video":
        _assert_inside(data["video"], width, height, f"{tag} video")
    elif sample == "portrait-live":
        _assert_inside(data["img"], width, height, f"{tag} live still")
        _assert_inside(data["liveVideo"], width, height, f"{tag} live motion")
        still = data["img"]
        motion = data["liveVideo"]
        for key in ("left", "top", "right", "bottom", "width", "height"):
            assert abs(still[key] - motion[key]) <= 1.5, (
                f"{tag}: live motion box differs from still at {key}: "
                f"still={still} motion={motion}"
            )
    else:
        _assert_inside(data["img"], width, height, f"{tag} image")


@pytest.mark.parametrize("sample", [
    "portrait-photo",
    "landscape-photo",
    "portrait-video",
    "portrait-live",
])
def test_t11_h6_lightbox_media_inside_viewport_all_sizes(server_with_samples, sample):
    server, event_id, uploads = server_with_samples
    upload_id = uploads[sample]["id"]
    screenshots = artifact_dir()
    guest_url = f"{server.base_url}/e/{event_id}"
    for width, height in VIEWPORTS:
        with ChromeCdp((width, height)) as page:
            tag = f"{sample}@{width}x{height}"
            page.navigate(
                f"{guest_url}?case={sample}-{width}x{height}",
                ready=f"Boolean(document.querySelector('[data-upload-id=\"{upload_id}\"]'))",
            )
            page.click_selector(f'[data-upload-id="{upload_id}"]')
            page.wait_for("Boolean(document.querySelector('.lb.on'))", label=f"{tag} lightbox")
            page.set_viewport(width, height)
            page.wait_for(_ready_expr(sample), label=f"{tag} media ready", timeout=20)
            time.sleep(0.45)
            normal = _measure(page)
            shot = page.screenshot(
                screenshots / f"h6-{sample}-{width}x{height}.png"
            )
            _assert_sample_boxes(sample, normal, width, height, f"{tag} normal")
            assert shot.is_file() and shot.stat().st_size > 1000

            page.click_selector("button.lb-action")
            page.wait_for("Boolean(document.querySelector('.lb.is-fullscreen'))",
                          label=f"{tag} fullscreen")
            page.wait_for(_ready_expr(sample), label=f"{tag} fullscreen ready", timeout=20)
            time.sleep(0.15)
            fullscreen = _measure(page)
            full_shot = page.screenshot(
                screenshots / f"h6-{sample}-{width}x{height}-fullscreen.png"
            )
            _assert_sample_boxes(
                sample, fullscreen, width, height, f"{tag} fullscreen"
            )
            assert full_shot.is_file() and full_shot.stat().st_size > 1000

            page.eval(
                """(async () => {
                    if (document.fullscreenElement) {
                        try { await document.exitFullscreen(); } catch (e) {}
                    }
                    const close = document.querySelector('.lb-top button:last-of-type');
                    if (close) close.click();
                })()"""
            )
