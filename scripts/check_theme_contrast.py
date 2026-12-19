# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Theme contrast regression check (U-2).

Seeds five themed events (plus five empty ones for the empty/waiting states)
through the public /api/v1 contract, then reads computed styles via Chrome
DevTools Protocol (CDP) for every theme on:

  * host admin: event list + event detail/settings
  * guest: populated page + empty page
  * big screen: live slide + waiting screen

Semi-transparent backgrounds and gradient color stops are composited over
their ancestors before contrast is calculated.  The default Afterglow
gradient-filled action controls are reported as frozen legacy items because
U-2 must not alter the default theme's current look; all other button and
switch labels are checked at >= 4.5:1.

Usage:
    python scripts/check_theme_contrast.py --base-url http://127.0.0.1:8000 \\
        --password "$ADMIN_PASSWORD" [--screenshots-dir docs/assets]
    python scripts/check_theme_contrast.py ... --locale en

Requires the optional `playwright` Python package with Chromium installed.
The target server must be a disposable/local instance: test events are
created there and left in place.
"""

from __future__ import annotations

import argparse
import base64
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError as exc:  # pragma: no cover - optional developer tool
    raise SystemExit(
        "This check needs the optional playwright package and Chromium:\n"
        "  pip install playwright && playwright install chromium"
    ) from exc


THEMES = ["afterglow", "party", "birthday", "wedding", "annual"]
THEME_NAMES = {
    "zh-CN": {
        "afterglow": "余晖晚宴",
        "party": "霓虹派对",
        "birthday": "生日快乐",
        "wedding": "婚礼影像",
        "annual": "年度盛典",
    },
    "en": {
        "afterglow": "Afterglow Dinner",
        "party": "Neon Party",
        "birthday": "Happy Birthday",
        "wedding": "Wedding Day",
        "annual": "Annual Gala",
    },
}
EMPTY_NAMES = {
    "zh-CN": {theme: f"{name}候场" for theme, name in THEME_NAMES["zh-CN"].items()},
    "en": {theme: f"{name} (Waiting)" for theme, name in THEME_NAMES["en"].items()},
}
# 64x48 flat blue JPEG keeps this script standalone (no Pillow dependency).
TINY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAYEBQYFBAYGBQYHBwYIChAKCgkJChQODwwQFxQYGBcUFhYaHSUfGhsjHBYWICwg"
    "IyYnKSopGR8tMC0oMCUoKSj/2wBDAQcHBwoIChMKChMoGhYaKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgoKCgo"
    "KCgoKCgoKCgoKCgoKCj/wAARCAAwAEADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAA"
    "AgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6"
    "Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXG"
    "x8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREA"
    "AgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5"
    "OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPE"
    "xcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwCvRRRX1R80FFFFABRRRQAUUUUAFFFFABRR"
    "RQAUUUUAFFFFABRRRQAUUUUAFFFFABRRRQB//9k="
)

COLLECT_JS = r"""
() => {
  const out=[];
  const isVisible=el=>{
    const r=el.getBoundingClientRect(); const s=getComputedStyle(el);
    return r.width>1 && r.height>1 && s.visibility!=='hidden' && s.display!=='none' && parseFloat(s.opacity)>0;
  };
  const hasDirectText=el=>Array.from(el.childNodes).some(n=>n.nodeType===3 && n.textContent.trim().length>0);
  function chain(el){
    const arr=[]; let n=el;
    while(n && n.nodeType===1){
      const s=getComputedStyle(n);
      arr.push({
        tag:n.tagName.toLowerCase(),
        cls:n.className&&typeof n.className==='string'?n.className:'',
        bg:s.backgroundColor,
        bgImage:s.backgroundImage,
      });
      n=n.parentElement;
    }
    return arr;
  }
  for(const el of document.querySelectorAll('body *')){
    if(el.closest('.visually-hidden')) continue;
    if(el.closest('.ava')) continue; // decorative initial avatars
    // Text over an arbitrary uploaded hero photo is verified visually in screenshots.
    if(el.closest('.hero') && !el.closest('.hero.no-bg')) continue;
    if(!hasDirectText(el) || !isVisible(el)) continue;
    const s=getComputedStyle(el);
    const txt=Array.from(el.childNodes)
      .filter(n=>n.nodeType===3)
      .map(n=>n.textContent.trim()).join(' ')
      .replace(/\s+/g,' ').trim();
    if(!txt) continue;
    out.push({
      tag:el.tagName.toLowerCase(),
      cls:typeof el.className==='string'?el.className:'',
      text:txt.slice(0,80),
      color:s.color,
      fontSize:parseFloat(s.fontSize),
      fontWeight:parseInt(s.fontWeight)||400,
      ownBg:s.backgroundColor,
      ownBgImage:s.backgroundImage,
      chain:chain(el),
    });
  }
  return out;
}
"""

COLOR_RE = re.compile(r"rgba?\(([^)]+)\)")
HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")


def parse_color(value: str):
    value = value.strip()
    match = COLOR_RE.search(value)
    if match:
        parts = [
            part
            for part in match.group(1).replace("/", " ").replace(",", " ").split()
            if part
        ]
        rgb = []
        for part in parts[:3]:
            rgb.append(float(part[:-1]) * 2.55 if part.endswith("%") else float(part))
        alpha = 1.0
        if len(parts) > 3:
            alpha = (
                float(parts[3][:-1]) / 100 if parts[3].endswith("%") else float(parts[3])
            )
        return (rgb[0], rgb[1], rgb[2], alpha)
    match = HEX_RE.search(value)
    if match:
        text = match.group(0)[1:]
        if len(text) == 3:
            text = "".join(c * 2 for c in text)
        if len(text) == 6:
            text += "ff"
        if len(text) == 8:
            return (
                int(text[0:2], 16),
                int(text[2:4], 16),
                int(text[4:6], 16),
                int(text[6:8], 16) / 255,
            )
    if value in ("transparent", "rgba(0, 0, 0, 0)"):
        return (0.0, 0.0, 0.0, 0.0)
    return None


def over(top, bottom):
    tr, tg, tb, ta = top
    br, bg, bb, ba = bottom
    if ta >= 1:
        return top
    out_a = ta + ba * (1 - ta)
    if out_a == 0:
        return (0.0, 0.0, 0.0, 0.0)
    return (
        (tr * ta + br * ba * (1 - ta)) / out_a,
        (tg * ta + bg * ba * (1 - ta)) / out_a,
        (tb * ta + bb * ba * (1 - ta)) / out_a,
        out_a,
    )


def extract_colors(value: str):
    colors = []
    for match in re.finditer(
        r"(rgba?\([^)]*\)|#[0-9a-fA-F]{3,8}|transparent|\bwhite\b|\bblack\b)", value
    ):
        token = match.group(1)
        if token == "white":
            colors.append((255.0, 255.0, 255.0, 1.0))
            continue
        if token == "black":
            colors.append((0.0, 0.0, 0.0, 1.0))
            continue
        color = parse_color(token)
        if color is not None:
            colors.append(color)
    return colors


def bg_candidates(chain):
    candidates = [(255.0, 255.0, 255.0, 1.0)]
    for layer in reversed(chain):
        bg_color = parse_color(layer["bg"])
        if bg_color and bg_color[3] > 0:
            candidates = [over(bg_color, base) for base in candidates]
        bg_image = layer["bgImage"]
        if bg_image and bg_image != "none":
            if "url(" in bg_image:
                return None
            stops = extract_colors(bg_image)
            if not stops:
                return None
            expanded = []
            for base in candidates:
                for stop in stops:
                    expanded.append(base if stop[3] == 0 else over(stop, base))
            candidates = []
            for candidate in expanded:
                if not any(
                    all(abs(candidate[i] - other[i]) < 2 for i in range(3))
                    for other in candidates
                ):
                    candidates.append(candidate)
    return candidates


def luminance(rgb):
    def channel(value):
        value = value / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * channel(rgb[0])
        + 0.7152 * channel(rgb[1])
        + 0.0722 * channel(rgb[2])
    )


def contrast(a, b):
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def classify(element):
    own = f" {element['cls']} "
    ancestors = " " + " ".join(f" {layer['cls']} " for layer in element["chain"]) + " "
    tag = element["tag"]
    switch_label = (
        ("toggle-row" in ancestors and " tt " in own)
        or ("switch-row" in ancestors and tag == "b")
    )
    button = (
        " btn " in own
        or tag == "button"
        or " btn-" in own
        or " chip " in own
        or " mini-link " in own
        or " back-link " in own
        or " ctl " in own
        or " danmaku-toggle " in own
        or " nav-item " in own
        or " lang-switch " in ancestors
        or switch_label
    )
    if button:
        return "button", 4.5
    secondary = (
        tag == "small"
        or any(
            marker in own
            for marker in (
                " small-note ",
                " theme-desc ",
                " who ",
                " tm ",
                " td ",
                " muted ",
                " uploader-search ",
                " screen-hint ",
            )
        )
        or " storage-metric " in ancestors
        or " storage-event-row " in ancestors
        or " theme-desc " in ancestors
    )
    heading = (
        tag in ("h1", "h2", "h3")
        or any(
            marker in own
            for marker in (
                " brand ",
                " detail-title ",
                " section-title-row ",
                " hero-stats ",
                " event-card-title ",
                " stat ",
                " theme-name ",
                " screen-title ",
                " waiting-brand ",
                " waiting-center ",
                " storage-metric b ",
            )
        )
    )
    if secondary and not heading:
        return "secondary", 3.0
    if heading:
        return "title", 3.0
    return "body", 4.5


def frozen_default_gradient(theme, element):
    """Return True for Afterglow's legacy gradient-filled action controls.

    U-2 explicitly keeps the default theme's current appearance, so these
    already-shipped gradient CTA fills are not scored; their labels remain
    untouched.  Equivalent controls in the other themes are scored normally.
    """
    if theme != "afterglow":
        return False
    bg_image = element.get("ownBgImage") or ""
    own_bg = parse_color(element.get("ownBg") or "") or (0, 0, 0, 0)
    if "gradient(" not in bg_image or own_bg[3] != 0:
        return False
    own = f" {element['cls']} "
    return (
        " btn " in own
        or " btn-" in own
        or " nav-item " in own
        or " featured-badge " in own
        or " newtag " in own
        or " new-photo-float " in own
        or " overlay-btn " in own
        or element["tag"] == "button"
    )


def audit_page(cdp, theme):
    expression = f"({COLLECT_JS})()"
    reply = cdp.send(
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True, "awaitPromise": True},
    )
    evaluation = reply.get("result", {})
    if "exceptionDetails" in evaluation or "exceptionDetails" in reply:
        raise RuntimeError(f"CDP evaluation failed: {reply}")
    elements = evaluation.get("value") or []
    totals = {"body": 0, "title": 0, "button": 0, "secondary": 0}
    minimums = {"body": None, "title": None, "button": None, "secondary": None}
    fails = []
    frozen = 0
    for element in elements:
        if frozen_default_gradient(theme, element):
            frozen += 1
            continue
        fg = parse_color(element["color"])
        if fg is None or fg[3] < 0.01:
            continue
        backgrounds = bg_candidates(element["chain"])
        if not backgrounds:
            continue
        backgrounds = [bg for bg in backgrounds if bg[3] > 0.01]
        if not backgrounds:
            continue
        worst = min(contrast(fg[:3], bg[:3]) for bg in backgrounds)
        category, threshold = classify(element)
        totals[category] += 1
        if minimums[category] is None or worst < minimums[category]:
            minimums[category] = worst
        if worst < threshold - 1e-6:
            fails.append(
                {
                    "tag": element["tag"],
                    "class": element["cls"],
                    "text": element["text"],
                    "color": element["color"],
                    "font_size": element["fontSize"],
                    "font_weight": element["fontWeight"],
                    "category": category,
                    "threshold": threshold,
                    "ratio": round(worst, 2),
                    "backgrounds": [[round(v) for v in bg[:3]] for bg in backgrounds[:3]],
                }
            )
    return {
        "checked": sum(totals.values()),
        "totals": totals,
        "minimums": {
            key: (round(value, 2) if value is not None else None)
            for key, value in minimums.items()
        },
        "frozen_default_gradient": frozen,
        "fails": fails,
    }


def http_json(opener, method, url, payload=None, data=None, headers=None, expect=()):
    body = None
    request_headers = dict(headers or {})
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    elif data is not None:
        body = data
    request = urllib.request.Request(url, data=body, method=method, headers=request_headers)
    try:
        with opener.open(request, timeout=30) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"{method} {url} -> {exc.code}: {detail}") from exc
    if expect and status not in expect:
        raise RuntimeError(f"{method} {url} -> {status}, expected {expect}")
    if not raw:
        return status, None
    try:
        return status, json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return status, raw


def seed_events(base_url, password, locale):
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    base_url = base_url.rstrip("/")
    http_json(
        opener,
        "POST",
        f"{base_url}/api/v1/admin/login",
        payload={"password": password},
        expect=(204,),
    )
    populated = {}
    empty = {}
    for theme in THEMES:
        _, created = http_json(
            opener,
            "POST",
            f"{base_url}/api/v1/admin/events",
            payload={"name": THEME_NAMES[locale][theme], "theme": theme},
            expect=(201,),
        )
        event_id = created["id"]
        populated[theme] = event_id
        nickname = "小林" if locale == "zh-CN" else "Alex"
        _, init = http_json(
            opener,
            "POST",
            f"{base_url}/api/v1/events/{event_id}/uploads/init",
            payload={
                "filename": "sample.jpg",
                "total_size": len(TINY_JPEG),
                "nickname": nickname,
            },
            expect=(201,),
        )
        session_id = init["session_id"]
        chunk_size = init["chunk_size"]
        for index, offset in enumerate(range(0, len(TINY_JPEG), chunk_size)):
            http_json(
                opener,
                "PUT",
                f"{base_url}/api/v1/events/{event_id}/uploads/{session_id}/chunks/{index}",
                data=TINY_JPEG[offset : offset + chunk_size],
                headers={"Content-Type": "application/octet-stream"},
                expect=(200,),
            )
        _, completed = http_json(
            opener,
            "POST",
            f"{base_url}/api/v1/events/{event_id}/uploads/{session_id}/complete",
            expect=(201,),
        )
        upload_id = completed["id"]
        deadline = time.monotonic() + 30
        while True:
            _, listing = http_json(
                opener,
                "GET",
                f"{base_url}/api/v1/admin/events/{event_id}/uploads?limit=500",
                expect=(200,),
            )
            row = next(
                (item for item in listing["uploads"] if item["id"] == upload_id), None
            )
            if row and row.get("task_state") in ("done", "failed"):
                if row["task_state"] != "done":
                    raise RuntimeError(f"upload failed for {theme}: {row}")
                break
            if time.monotonic() > deadline:
                raise RuntimeError(f"upload did not finish for {theme}")
            time.sleep(0.05)
        http_json(
            opener,
            "POST",
            f"{base_url}/api/v1/events/{event_id}/messages",
            payload={
                "nickname": nickname,
                "body": (
                    "感谢大家今晚到来，愿美好常留。"
                    if locale == "zh-CN"
                    else "Thanks everyone for being here tonight!"
                ),
            },
            expect=(201,),
        )
        _, created_empty = http_json(
            opener,
            "POST",
            f"{base_url}/api/v1/admin/events",
            payload={"name": EMPTY_NAMES[locale][theme], "theme": theme},
            expect=(201,),
        )
        empty[theme] = created_empty["id"]
    return populated, empty


def cdp_evaluate(cdp, expression):
    reply = cdp.send(
        "Runtime.evaluate",
        {"expression": expression, "returnByValue": True, "awaitPromise": True},
    )
    if "exceptionDetails" in reply:
        raise RuntimeError(f"CDP evaluation failed: {reply['exceptionDetails']}")
    return reply["result"].get("value")


def format_min(value):
    return "-" if value is None else f"{value:.2f}"


def run(args):
    populated, empty = seed_events(args.base_url, args.password, args.locale)
    screenshots_dir = Path(args.screenshots_dir) if args.screenshots_dir else None
    if screenshots_dir:
        screenshots_dir.mkdir(parents=True, exist_ok=True)
    base = args.base_url.rstrip("/")
    results = {theme: {} for theme in THEMES}
    all_fails = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(
            viewport={"width": 1280, "height": 1000},
            locale="zh-CN" if args.locale == "zh-CN" else "en-US",
            device_scale_factor=1,
        )
        context.add_init_script(
            "window.localStorage.setItem('pa_locale', %s);"
            % json.dumps(args.locale)
        )
        page = context.new_page()
        cdp = context.new_cdp_session(page)
        page.goto(f"{base}/admin", wait_until="networkidle")
        if page.locator("#admin-password").count():
            page.fill("#admin-password", args.password)
            page.locator(".login-form button[type=submit]").click()
        page.wait_for_selector("#create-event")

        def wait_theme(theme):
            page.wait_for_function(
                "theme => document.documentElement.dataset.theme === theme",
                arg=theme,
            )

        for theme in THEMES:
            # Host event list (theme forced as a preview surface).
            page.goto(f"{base}/admin", wait_until="networkidle")
            page.wait_for_selector(".event-card")
            cdp_evaluate(cdp, f"document.documentElement.dataset.theme = {json.dumps(theme)}")
            page.wait_for_timeout(500)
            results[theme]["admin-list"] = audit_page(cdp, theme)

            # Host event detail + settings.
            page.goto(f"{base}/admin/events/{populated[theme]}", wait_until="networkidle")
            page.wait_for_selector(".settings-panel .theme-picker")
            wait_theme(theme)
            page.wait_for_timeout(650)
            results[theme]["admin-detail"] = audit_page(cdp, theme)
            if screenshots_dir:
                page.screenshot(
                    path=str(screenshots_dir / f"{theme}-admin.png"),
                    full_page=True,
                )

            # Guest populated gallery + composer + cards.
            page.goto(f"{base}/e/{populated[theme]}", wait_until="networkidle")
            page.wait_for_selector(".card")
            wait_theme(theme)
            page.wait_for_timeout(650)
            results[theme]["guest"] = audit_page(cdp, theme)
            if screenshots_dir:
                page.screenshot(
                    path=str(screenshots_dir / f"{theme}-guest.png"),
                    full_page=True,
                )

            # Guest empty state (hero fallback + empty gallery).
            page.goto(f"{base}/e/{empty[theme]}", wait_until="networkidle")
            page.wait_for_selector(".empty-gallery")
            wait_theme(theme)
            page.wait_for_timeout(650)
            results[theme]["guest-empty"] = audit_page(cdp, theme)

            # Big screen live slide + waiting screen.
            page.goto(f"{base}/e/{populated[theme]}/screen", wait_until="networkidle")
            page.wait_for_timeout(1900)
            results[theme]["screen"] = audit_page(cdp, theme)

            page.goto(f"{base}/e/{empty[theme]}/screen", wait_until="networkidle")
            page.wait_for_selector(".waiting-center")
            page.wait_for_timeout(500)
            results[theme]["screen-waiting"] = audit_page(cdp, theme)

        browser.close()

    surfaces = [
        "admin-list",
        "admin-detail",
        "guest",
        "guest-empty",
        "screen",
        "screen-waiting",
    ]
    print(
        f"\nTheme contrast table ({args.locale}) — minimum contrast ratio per category\n"
        "Body >= 4.50, Title/large >= 3.00, Button/switch label >= 4.50, "
        "Secondary caption >= 3.00\n"
    )
    header = (
        f"{'Theme':<10} {'Surface':<15} {'Checked':>7} "
        f"{'Body':>6} {'Title':>6} {'Button':>6} {'Second':>6} "
        f"{'Frozen':>6}  Result"
    )
    print(header)
    print("-" * len(header))
    total_checked = 0
    total_frozen = 0
    for theme in THEMES:
        theme_mins = {"body": None, "title": None, "button": None, "secondary": None}
        for surface in surfaces:
            record = results[theme][surface]
            total_checked += record["checked"]
            total_frozen += record["frozen_default_gradient"]
            for category in theme_mins:
                value = record["minimums"][category]
                if value is not None and (
                    theme_mins[category] is None or value < theme_mins[category]
                ):
                    theme_mins[category] = value
            minima = record["minimums"]
            outcome = "PASS" if not record["fails"] else "FAIL"
            print(
                f"{theme:<10} {surface:<15} {record['checked']:>7} "
                f"{format_min(minima['body']):>6} {format_min(minima['title']):>6} "
                f"{format_min(minima['button']):>6} {format_min(minima['secondary']):>6} "
                f"{record['frozen_default_gradient']:>6}  {outcome}"
            )
            for fail in record["fails"]:
                all_fails.append({"theme": theme, "surface": surface, **fail})
                print(
                    f"  FAIL {fail['ratio']:.2f} < {fail['threshold']:.2f} "
                    f"[{fail['category']}] {fail['tag']}.{fail['class']} "
                    f"{fail['text']!r} {fail['color']} on {fail['backgrounds']}"
                )
        print(
            f"{theme:<10} {'ALL SURFACES':<15} {'':>7} "
            f"{format_min(theme_mins['body']):>6} {format_min(theme_mins['title']):>6} "
            f"{format_min(theme_mins['button']):>6} {format_min(theme_mins['secondary']):>6} "
            f"{'':>6}  {'PASS' if all(not results[theme][s]['fails'] for s in surfaces) else 'FAIL'}"
        )
        print("-" * len(header))

    print(f"Checked elements: {total_checked}; failures: {len(all_fails)}")
    if total_frozen:
        print(
            f"Frozen default Afterglow gradient action controls (not scored): {total_frozen}"
        )
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps(
                {
                    "locale": args.locale,
                    "surfaces": surfaces,
                    "results": results,
                    "failures": all_fails,
                    "checked": total_checked,
                    "frozen_default_gradient": total_frozen,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    if all_fails:
        print("CONTRAST_FAILED")
        return 1
    print("ALL_THEMES_OK")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--password",
        default=os.environ.get("ADMIN_PASSWORD", ""),
        help="ADMIN_PASSWORD for the target disposable instance",
    )
    parser.add_argument("--locale", choices=("zh-CN", "en"), default="zh-CN")
    parser.add_argument("--screenshots-dir")
    parser.add_argument("--json-out")
    args = parser.parse_args(argv)
    if not args.password:
        parser.error("--password or ADMIN_PASSWORD is required")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
