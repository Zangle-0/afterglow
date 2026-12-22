# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T14 R1 render guards: live gallery reconcile on the guest page and screen.

Drives the tracked built SPA in headless Chrome against a disposable local
server (same harness as the T11 render guards). The 21 s reconcile interval is
shortened only in the test browser by injecting a timer compression script;
production keeps RECONCILE_MS = 21000.
"""

from __future__ import annotations

import json
import time
from urllib.parse import urlparse

import pytest

from t11_render_support import (
    ChromeCdp,
    T11Server,
    make_photo,
    upload_bytes_http,
)

# Test-only: any timer >= 21 s (the reconcile cadence and its backoff) fires
# after 500 ms so the guard does not wait half a minute per cycle.
TIMER_COMPRESSION = """
(() => {
  const compress = (ms) => (Number(ms) >= 21000 ? 500 : ms);
  const realSetTimeout = window.setTimeout.bind(window);
  const realSetInterval = window.setInterval.bind(window);
  window.setTimeout = (fn, ms, ...args) => realSetTimeout(fn, compress(ms), ...args);
  window.setInterval = (fn, ms, ...args) => realSetInterval(fn, compress(ms), ...args);
})();
"""

# Holds the first full-gallery response for 8 s after it was received, so a
# photo uploaded meanwhile exists locally but not in that (stale) snapshot.
RACE_FETCH = """
(() => {
  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    const isFullGallery =
      url.includes("/gallery?") && !url.includes("since=") && !url.includes("cursor=");
    if (isFullGallery && window.__delayNextFullGallery) {
      window.__delayNextFullGallery = false;
      const response = await realFetch(input, init);
      window.__reconcileStarted = true;
      await new Promise((resolve) => window.setTimeout(resolve, 8000));
      window.__staleApplied = true;
      return response;
    }
    return realFetch(input, init);
  };
})();
"""

# Fails full-gallery requests on demand and counts them.
FAIL_FETCH = """
(() => {
  const realFetch = window.fetch.bind(window);
  window.fetch = (input, init) => {
    const url = typeof input === "string" ? input : (input && input.url) || "";
    const isFullGallery =
      url.includes("/gallery?") && !url.includes("since=") && !url.includes("cursor=");
    if (isFullGallery && window.__failFullGallery) {
      window.__failedFullGallery = (window.__failedFullGallery || 0) + 1;
      return Promise.resolve(
        new Response(
          JSON.stringify({ error: { code: "internal", message: "boom" } }),
          { status: 500, headers: { "Content-Type": "application/json" } }
        )
      );
    }
    return realFetch(input, init);
  };
})();
"""


@pytest.fixture(scope="module")
def server():
    with T11Server() as srv:
        yield srv


def _open(page: ChromeCdp, url: str, ready: str, *, scripts=()) -> None:
    for source in (TIMER_COMPRESSION, *scripts):
        page.send("Page.addScriptToEvaluateOnNewDocument", {"source": source})
    page.navigate(url, ready=ready)


def _card_ids(page: ChromeCdp) -> list[int]:
    return page.eval(
        "Array.from(document.querySelectorAll('.card[data-upload-id]'))"
        ".map((el) => Number(el.dataset.uploadId))"
    )


def _guest_upload(server, event_id, path, size=(640, 480), color=(120, 90, 60)):
    guest = server.guest()
    try:
        return upload_bytes_http(
            server,
            guest,
            event_id,
            make_photo(path, size, color=color),
            path.name,
        )
    finally:
        guest.close()


def test_r1_deleted_photo_disappears_without_reload(server, tmp_path):
    event = server.create_event("T14 delete")
    first = _guest_upload(server, event["id"], tmp_path / "a.jpg", color=(180, 60, 60))
    second = _guest_upload(server, event["id"], tmp_path / "b.jpg", color=(60, 180, 60))
    with ChromeCdp((1280, 900)) as page:
        _open(
            page,
            f"{server.base_url}/e/{event['id']}",
            ready="document.querySelectorAll('.card[data-upload-id]').length >= 2",
        )
        deleted = server.admin.post(
            f"/api/v1/admin/events/{event['id']}/uploads/{first['id']}/delete"
        )
        assert deleted.status_code == 200, deleted.text
        page.wait_for(
            "!document.querySelector('.card[data-upload-id=\"%s\"]')" % first["id"],
            timeout=20,
            label="deleted card removed by reconcile",
        )
        assert second["id"] in _card_ids(page)


def test_r1_new_arrivals_survive_inflight_reconcile(server, tmp_path):
    event = server.create_event("T14 race")
    first = _guest_upload(server, event["id"], tmp_path / "first.jpg")
    with ChromeCdp((1280, 900)) as page:
        _open(
            page,
            f"{server.base_url}/e/{event['id']}",
            ready="document.querySelectorAll('.card[data-upload-id]').length >= 1",
            scripts=(RACE_FETCH,),
        )
        page.eval("window.__delayNextFullGallery = true")
        page.wait_for(
            "window.__reconcileStarted === true",
            timeout=20,
            label="reconcile request in flight",
        )
        late = _guest_upload(server, event["id"], tmp_path / "late.jpg")
        page.wait_for(
            "document.querySelector('.card[data-upload-id=\"%s\"]')" % late["id"],
            timeout=20,
            label="arrival rendered during the in-flight reconcile",
        )
        page.wait_for(
            "window.__staleApplied === true",
            timeout=20,
            label="stale snapshot applied",
        )
        time.sleep(0.5)
        ids = _card_ids(page)
        assert late["id"] in ids, "in-flight arrival was removed by the stale snapshot"
        assert first["id"] in ids


def test_r1_reconcile_failure_keeps_gallery(server, tmp_path):
    event = server.create_event("T14 failure")
    for index in range(2):
        _guest_upload(
            server,
            event["id"],
            tmp_path / f"f{index}.jpg",
            color=(60, 60, 120 + index),
        )
    with ChromeCdp((1280, 900)) as page:
        _open(
            page,
            f"{server.base_url}/e/{event['id']}",
            ready="document.querySelectorAll('.card[data-upload-id]').length >= 2",
            scripts=(FAIL_FETCH,),
        )
        page.eval("window.__failFullGallery = true")
        page.wait_for(
            "(window.__failedFullGallery || 0) >= 2",
            timeout=20,
            label="two failed reconcile cycles",
        )
        assert len(_card_ids(page)) >= 2, (
            "a failed reconcile must never clear the gallery"
        )
        page.eval("window.__failFullGallery = false")


def test_r1_screen_advances_when_shown_photo_deleted(server, tmp_path):
    event = server.create_event("T14 screen")
    for index in range(2):
        _guest_upload(
            server,
            event["id"],
            tmp_path / f"s{index}.jpg",
            color=(100 + index * 40, 80, 160),
        )
    with ChromeCdp((1920, 1080)) as page:
        _open(
            page,
            f"{server.base_url}/e/{event['id']}/screen",
            ready="document.querySelector('.screen-slide.current img.screen-media')",
        )
        page.eval(
            "window.dispatchEvent(new KeyboardEvent('keydown', { key: ' ' }))"
        )
        page.wait_for(
            "document.querySelector('.screen-paused-badge')",
            timeout=10,
            label="slideshow paused",
        )
        shown = page.eval(
            "document.querySelector('.screen-slide.current img.screen-media').src"
        )
        assert shown
        listing = server.admin.get(
            f"/api/v1/admin/events/{event['id']}/uploads",
            params={"limit": 500},
        ).json()["uploads"]
        shown_path = urlparse(shown).path
        current = next(
            item
            for item in listing
            if (item.get("media") or {}).get("large") == shown_path
        )
        deleted = server.admin.post(
            f"/api/v1/admin/events/{event['id']}/uploads/{current['id']}/delete"
        )
        assert deleted.status_code == 200, deleted.text
        page.wait_for(
            "(() => { const img = document.querySelector("
            "'.screen-slide.current img.screen-media');"
            f" return img && img.src !== {json.dumps(shown)}; }})()",
            timeout=20,
            label="screen advanced after the shown photo was deleted",
        )
        advanced = page.eval(
            "document.querySelector('.screen-slide.current img.screen-media').src"
        )
        assert advanced and advanced != shown
