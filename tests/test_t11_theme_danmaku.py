# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T11 H2/H3 guards: theme QR colors + rendered QR decode and danmaku lanes."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from t11_render_support import (
    ROOT,
    ChromeCdp,
    T11Server,
    artifact_dir,
    decode_qr_png,
)

THEMES = ["afterglow", "party", "birthday", "wedding", "annual"]


def test_t11_h2_theme_qr_colors_are_six_digit_hex():
    css = (ROOT / "frontend" / "src" / "styles.css").read_text(encoding="utf-8")
    values = re.findall(r"--qr-(?:dark|light)\s*:\s*([^;]+);", css)
    # default root + four alternate theme presets = five pairs.
    assert len(values) == 10, f"expected 10 --qr-* declarations, got {values}"
    bad = [value.strip() for value in values if not re.fullmatch(r"#[0-9a-fA-F]{6}", value.strip())]
    assert not bad, f"--qr-dark/--qr-light must be #RRGGBB (qrcode rejects other syntax): {bad}"


def test_t11_h2_qrcode_component_warns_and_shows_fallback_note():
    src = (
        ROOT / "frontend" / "src" / "components" / "QrCode.jsx"
    ).read_text(encoding="utf-8")
    assert "console.warn" in src
    assert 't("qr.themeFallback")' in src
    assert "THEME_FALLBACK_NOTE" not in src
    assert "MutationObserver" in src
    assert "qr-theme-warning" in src
    assert "QRCode.toDataURL(value, baseOptions)" in src


@pytest.fixture(scope="module")
def server():
    with T11Server() as srv:
        yield srv


def _open_screen(page: ChromeCdp, server: T11Server, event_id: str, theme: str, size):
    page.set_viewport(*size)
    page.navigate(
        f"{server.base_url}/e/{event_id}/screen",
        ready="document.documentElement.dataset.theme === " + repr(theme),
    )


def test_t11_h2_five_theme_screens_render_decodable_qr(server: T11Server):
    screenshots = artifact_dir()
    for theme in THEMES:
        event = server.create_event(f"T11 QR {theme}", theme=theme)
        event_id = event["id"]
        expected_url = f"{server.base_url}/e/{event_id}"
        with ChromeCdp((1920, 1080)) as page:
            _open_screen(page, server, event_id, theme, (1920, 1080))
            page.wait_for(
                "(() => { const img = document.querySelector('.qrcard img');"
                " return img && img.complete && img.naturalWidth > 0; })()",
                label=f"QR image for {theme}",
            )
            qr_info = page.eval(
                """(() => {
                    const card = document.querySelector('.qrcard');
                    if (!card) return { ok: false, reason: 'no .qrcard' };
                    const media = card.querySelector('canvas, svg, img');
                    const placeholder = card.querySelector('.qr-placeholder');
                    if (!media) return { ok: false, reason: 'no canvas/svg/img', placeholder: !!placeholder };
                    let nonEmpty = false;
                    if (media.tagName === 'IMG') {
                        nonEmpty = media.complete && media.naturalWidth > 0 && media.naturalHeight > 0 &&
                            /^data:image\\//.test(media.getAttribute('src') || '');
                    } else if (media.tagName === 'CANVAS') {
                        nonEmpty = media.width > 0 && media.height > 0;
                    } else {
                        nonEmpty = media.childElementCount > 0 && media.getBoundingClientRect().width > 0;
                    }
                    const r = media.getBoundingClientRect();
                    return {
                        ok: nonEmpty && !placeholder,
                        tag: media.tagName,
                        placeholder: !!placeholder,
                        rect: { left: r.left, top: r.top, right: r.right, bottom: r.bottom },
                    };
                })()"""
            )
            assert qr_info["ok"], f"{theme}: QR region blank/placeholder: {qr_info}"
            assert qr_info["tag"] in ("IMG", "CANVAS", "SVG")
            shot = page.screenshot(screenshots / f"h2-theme-{theme}-1920x1080.png")
            decoded = decode_qr_png(shot, qr_info["rect"])
            assert decoded == expected_url, (
                f"{theme}: decoded QR {decoded!r} != event URL {expected_url!r}; "
                f"screenshot={shot}"
            )


def test_t11_h2_bad_theme_color_warns_and_shows_fallback_qr(server: T11Server):
    event = server.create_event("T11 QR Fallback", theme="party")
    expected_url = f"{server.base_url}/e/{event['id']}"
    with ChromeCdp((1920, 1080)) as page:
        page.send(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": """
                    try { window.localStorage.setItem('pa_locale', 'zh-CN'); } catch (e) {}
                    window.__t11Warnings = [];
                    const __warn = console.warn;
                    console.warn = (...args) => {
                        window.__t11Warnings.push(args.map(String).join(' '));
                        __warn.apply(console, args);
                    };
                    const installBadColors = () => {
                        if (!document.documentElement) return false;
                        const style = document.createElement('style');
                        style.textContent =
                            ':root{--qr-dark:rgb(1 2 3)!important;' +
                            '--qr-light:rgb(254 253 252)!important;}';
                        document.documentElement.appendChild(style);
                        return true;
                    };
                    if (!installBadColors()) {
                        document.addEventListener('readystatechange', installBadColors);
                    }
                """
            },
        )
        _open_screen(page, server, event["id"], "party", (1920, 1080))
        page.wait_for(
            "Boolean(document.querySelector('.qr-theme-warning'))",
            label="QR theme fallback note",
        )
        page.wait_for(
            "(() => { const img = document.querySelector('.qrcard img');"
            " return img && img.complete && img.naturalWidth > 0; })()",
            label="fallback QR image",
        )
        note = page.eval("document.querySelector('.qr-theme-warning').textContent")
        assert "主题色异常，已使用默认码" in note
        warnings = page.eval("window.__t11Warnings || []")
        assert any("invalid theme QR colors" in item for item in warnings), warnings
        qr_rect = page.eval(
            "(() => { const r = document.querySelector('.qrcard img').getBoundingClientRect();"
            " return {left:r.left, top:r.top, right:r.right, bottom:r.bottom}; })()"
        )
        shot = page.screenshot(artifact_dir() / "h2-qr-fallback-1920x1080.png")
        assert decode_qr_png(shot, qr_rect) == expected_url


def test_t11_h2_bad_theme_color_fallback_note_is_localized_en(server: T11Server):
    event = server.create_event("T11 QR Fallback EN", theme="party")
    with ChromeCdp((1920, 1080)) as page:
        page.send(
            "Page.addScriptToEvaluateOnNewDocument",
            {
                "source": """
                    try { window.localStorage.setItem('pa_locale', 'en'); } catch (e) {}
                    const installBadColors = () => {
                        if (!document.documentElement) return false;
                        const style = document.createElement('style');
                        style.textContent =
                            ':root{--qr-dark:rgb(1 2 3)!important;' +
                            '--qr-light:rgb(254 253 252)!important;}';
                        document.documentElement.appendChild(style);
                        return true;
                    };
                    if (!installBadColors()) {
                        document.addEventListener('readystatechange', installBadColors);
                    }
                """
            },
        )
        _open_screen(page, server, event["id"], "party", (1920, 1080))
        page.wait_for(
            "Boolean(document.querySelector('.qr-theme-warning'))",
            label="EN QR theme fallback note",
        )
        note = page.eval("document.querySelector('.qr-theme-warning').textContent")
        assert note == "Theme color invalid; using default QR code", note
        page.screenshot(artifact_dir() / "h2-qr-fallback-en-1920x1080.png")


def test_t11_h2_theme_switch_regenerates_qr_colors(server: T11Server):
    event = server.create_event("T11 QR Switch", theme="afterglow")
    expected_url = f"{server.base_url}/e/{event['id']}"
    with ChromeCdp((1920, 1080)) as page:
        _open_screen(page, server, event["id"], "afterglow", (1920, 1080))
        page.wait_for(
            "(() => { const img = document.querySelector('.qrcard img');"
            " return img && img.complete && img.naturalWidth > 0; })()",
            label="initial QR image",
        )
        before_src = page.eval("document.querySelector('.qrcard img').getAttribute('src')")
        page.eval("document.documentElement.dataset.theme = 'party';")
        page.wait_for(
            f"(() => {{ const img = document.querySelector('.qrcard img');"
            f" return img && img.complete && img.naturalWidth > 0 && img.getAttribute('src') !== {before_src!r}; }})()",
            label="QR regenerated after theme switch",
        )
        after_src = page.eval("document.querySelector('.qrcard img').getAttribute('src')")
        assert after_src != before_src
        qr_rect = page.eval(
            "(() => { const r = document.querySelector('.qrcard img').getBoundingClientRect();"
            " return {left:r.left, top:r.top, right:r.right, bottom:r.bottom}; })()"
        )
        shot = page.screenshot(artifact_dir() / "h2-qr-switch-party-1920x1080.png")
        assert decode_qr_png(shot, qr_rect) == expected_url


def test_t11_h3_danmaku_lanes_do_not_overlap_across_viewports(server: T11Server):
    event = server.create_event("T11 Danmaku", theme="afterglow")
    event_id = event["id"]
    with server.guest() as guest:
        for index in range(4):
            resp = guest.post(
                f"/api/v1/events/{event_id}/messages",
                json={"nickname": f"Guest{index + 1}", "body": f"弹幕轨道检查第 {index + 1} 条"},
            )
            assert resp.status_code == 201, resp.text
    screenshots = artifact_dir()
    viewports = [(1920, 1080), (2560, 1440), (1366, 768)]
    for width, height in viewports:
        with ChromeCdp((width, height)) as page:
            _open_screen(page, server, event_id, "afterglow", (width, height))
            page.wait_for(
                "document.querySelectorAll('.danmaku-layer [data-lane].ready').length >= 4"
                " && [...document.querySelectorAll('.danmaku-layer [data-lane].ready')]"
                ".filter(el => !el.classList.contains('measuring')).length >= 4",
                label=f"4 danmaku items at {width}x{height}",
                timeout=25,
            )
            items = page.eval(
                """(() => [...document.querySelectorAll('.danmaku-layer [data-lane]')]
                    .map(el => {
                        const r = el.getBoundingClientRect();
                        return {
                            lane: Number(el.dataset.lane),
                            top: r.top,
                            bottom: r.bottom,
                            left: r.left,
                            right: r.right,
                            height: r.height,
                            text: (el.textContent || '').slice(0, 24),
                        };
                    }))()"""
            )
            assert len(items) >= 4, f"{width}x{height}: only {len(items)} danmaku items: {items}"
            by_lane: dict[int, list[dict]] = {}
            for item in items:
                assert item["height"] > 0, item
                by_lane.setdefault(item["lane"], []).append(item)
            lanes = sorted(by_lane)
            assert lanes[:4] == [0, 1, 2, 3], f"{width}x{height}: lanes={lanes} items={items}"
            for prev_lane, next_lane in zip(lanes, lanes[1:]):
                prev_bottom = max(i["bottom"] for i in by_lane[prev_lane])
                next_top = min(i["top"] for i in by_lane[next_lane])
                assert prev_bottom <= next_top + 0.01, (
                    f"{width}x{height}: lane {prev_lane} bottom={prev_bottom} overlaps "
                    f"lane {next_lane} top={next_top}: {by_lane[prev_lane]} vs {by_lane[next_lane]}"
                )
            shot = page.screenshot(
                screenshots / f"h3-danmaku-{width}x{height}.png"
            )
            assert shot.is_file() and shot.stat().st_size > 1000
