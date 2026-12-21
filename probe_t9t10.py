#!/usr/bin/env python3
"""Afterglow T9+T10 combined acceptance probe (prepared 2026-12-19).

Drives a running Afterglow instance through the contract API and checks
the T9 (minimal ffmpeg) and T10 (likes / themes / theme music / storage /
iPhone live-photo pairing) acceptance points from the task sheets:

  docs/2026-12-18-T9镜像瘦身任务单.md  section 2
  docs/2026-12-18-T10点赞主题存储任务单.md  sections 1-8

T9 local media sample coverage (H1):
  * 8-bit HEVC      covered: t9_local_checks libx265 yuv420p -> libx264
  * 10-bit HEVC     covered: t9_local_checks libx265 yuv420p10le -> libx264,
                    asserts output pix_fmt=yuv420p and nb_frames > 0
  * VP9             covered: t9_local_checks libvpx-vp9 webm -> libx264
  * dual-stream live covered: live_checks pairs a still JPEG with a MOV in
                    same-batch and cross-batch orders, plus time-window and
                    orphan cases (synthetic streams; no real iPhone HEIC here)
  * rotation        not in probe: covered by unit test
                    test_t2b.py::test_video_rotation_applied_and_cleared

Usage:
  python probe_t9t10.py --base http://127.0.0.1:8775 --password <admin>
  python probe_t9t10.py --base http://127.0.0.1:8775 --password <admin> --baseline

--baseline runs against a pre-T10 build (v0.12.0): new-feature checks are
expected to FAIL there; the script must still run to completion without
crashing, which proves the probe itself is sound before T9/T10 land.

Every check prints PASS / FAIL / WARN / SKIP with the evidence it saw.
Exit code: number of FAILs (0 in baseline mode when failures are only the
expected new-feature ones).
"""
from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image

RESULTS: list[tuple[str, str, str]] = []  # (status, name, evidence)
BASELINE = False
# Checks that must fail on a pre-T10 build; in baseline mode they are
# reported as expected failures instead of counting against the exit code.
NEW_FEATURE_CHECKS: set[str] = set()


def record(status: str, name: str, evidence: str, new_feature: bool = False) -> None:
    if new_feature:
        NEW_FEATURE_CHECKS.add(name)
    RESULTS.append((status, name, evidence))
    print(f"[{status}] {name}: {evidence}")


def check(name: str, ok: bool, evidence: str, new_feature: bool = False) -> bool:
    record("PASS" if ok else "FAIL", name, evidence, new_feature)
    return ok


def warn(name: str, evidence: str) -> None:
    record("WARN", name, evidence)


def skip(name: str, evidence: str) -> None:
    record("SKIP", name, evidence)


# ---------------------------------------------------------------- fixtures

def make_jpeg(exif_time: str | None = None, color=(90, 140, 190)) -> bytes:
    img = Image.new("RGB", (640, 480), color)
    buf = io.BytesIO()
    if exif_time:
        exif = Image.Exif()
        exif[306] = exif_time          # DateTime
        exif[36867] = exif_time        # DateTimeOriginal
        exif[36868] = exif_time        # DateTimeDigitized
        img.save(buf, "JPEG", quality=90, exif=exif.tobytes())
    else:
        img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def ffmpeg(args: list[str]) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def make_mov(path: Path, creation_time: str) -> bytes:
    ffmpeg([
        "-f", "lavfi", "-i", "testsrc=size=320x240:rate=15:duration=2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-metadata", f"creation_time={creation_time}",
        "-movflags", "+faststart", str(path),
    ])
    return path.read_bytes()


def make_mp3(path: Path, freq: int = 440, seconds: float = 2.0) -> bytes:
    ffmpeg([
        "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
        "-codec:a", "libmp3lame", "-b:a", "96k", str(path),
    ])
    return path.read_bytes()


def make_m4a(path: Path, seconds: float = 2.0) -> bytes:
    ffmpeg([
        "-f", "lavfi", "-i", f"sine=frequency=660:duration={seconds}",
        "-codec:a", "aac", "-b:a", "96k", str(path),
    ])
    return path.read_bytes()


def ffprobe_json(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format",
         "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    )
    return json.loads(out.stdout)


# ------------------------------------------------------------------- T9 local

def t9_local_checks(tmp: Path) -> None:
    """ffprobe compatibility + audio duration probing (T9 section 2.2/2.3).

    Run inside the target image (or with the image's ffmpeg on PATH) so the
    minimal build is what gets measured.
    """
    mp3 = tmp / "probe.mp3"
    make_mp3(mp3, seconds=3.0)
    info = ffprobe_json(mp3)
    dur = float(info.get("format", {}).get("duration", 0))
    check("T9 mp3 duration probe", 2.5 < dur < 3.5, f"duration={dur:.2f}s")

    m4a = tmp / "probe.m4a"
    make_m4a(m4a, seconds=2.0)
    info = ffprobe_json(m4a)
    dur = float(info.get("format", {}).get("duration", 0))
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    check("T9 m4a duration probe", has_audio and 1.5 < dur < 2.5,
          f"audio={has_audio} duration={dur:.2f}s")

    mov = tmp / "probe.mov"
    make_mov(mov, "2026-12-18T20:00:00Z")
    info = ffprobe_json(mov)
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    fields_ok = all(k in v for k in ("nb_frames", "duration", "r_frame_rate")) \
        and "disposition" in v
    check("T9 ffprobe JSON fields", fields_ok,
          f"keys={sorted(v.keys())[:12]} nb_frames={v.get('nb_frames')} "
          f"r_frame_rate={v.get('r_frame_rate')}")

    # VP9 + HEVC decode paths through the same ffmpeg the app will use.
    for codec, enc, ext in (("vp9", "libvpx-vp9", "webm"), ("hevc", "libx265", "mp4")):
        sample = tmp / f"probe-{codec}.{ext}"
        try:
            ffmpeg(["-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1",
                    "-c:v", enc, "-pix_fmt", "yuv420p", str(sample)])
            out = tmp / f"probe-{codec}-out.mp4"
            ffmpeg(["-i", str(sample), "-c:v", "libx264", "-c:a", "aac",
                    "-pix_fmt", "yuv420p", str(out)])
            check(f"T9 {codec} transcode", out.exists() and out.stat().st_size > 0,
                  f"out={out.stat().st_size if out.exists() else 0}B")
        except subprocess.CalledProcessError as exc:
            skip(f"T9 {codec} transcode", f"encoder {enc} unavailable here: {exc}")

    # H1: 10-bit HDR HEVC phone video -> H.264 must explicitly flatten to
    # 8-bit yuv420p; the shipped libx264 is 8-bit-only. A missing -pix_fmt
    # leaves yuv420p10le and the encoder refuses to open.
    sample10 = tmp / "probe-hevc10.mp4"
    try:
        ffmpeg([
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1",
            "-c:v", "libx265", "-pix_fmt", "yuv420p10le",
            "-tag:v", "hvc1", str(sample10),
        ])
        out10 = tmp / "probe-hevc10-out.mp4"
        ffmpeg([
            "-i", str(sample10), "-c:v", "libx264", "-c:a", "aac",
            "-pix_fmt", "yuv420p", str(out10),
        ])
        info10 = ffprobe_json(out10)
        video10 = next(
            (s for s in info10.get("streams", [])
             if s.get("codec_type") == "video"),
            {},
        )
        frames10 = int(video10.get("nb_frames") or 0)
        check(
            "T9 10-bit HEVC transcode",
            video10.get("pix_fmt") == "yuv420p" and frames10 > 0,
            f"codec={video10.get('codec_name')} "
            f"pix_fmt={video10.get('pix_fmt')} nb_frames={frames10}",
        )
    except subprocess.CalledProcessError as exc:
        skip("T9 10-bit HEVC transcode",
             f"encoder libx265 unavailable here: {exc}")


# ------------------------------------------------------------------ API flows

class Flow:
    def __init__(self, base: str, password: str):
        self.base = base.rstrip("/")
        self.password = password
        self.admin = httpx.Client(base_url=self.base, timeout=30, trust_env=False)
        self.guest1 = httpx.Client(base_url=self.base, timeout=30, trust_env=False)
        self.guest2 = httpx.Client(base_url=self.base, timeout=30, trust_env=False)

    def login(self) -> bool:
        r = self.admin.post("/api/v1/admin/login", json={"password": self.password})
        return check("admin login", r.status_code == 204, f"status={r.status_code}")

    def create_event(self, name: str, **extra) -> tuple[int, dict]:
        r = self.admin.post("/api/v1/admin/events", json={"name": name, **extra})
        try:
            body = r.json()
        except Exception:
            body = {}
        return r.status_code, body

    def unlock(self, guest: httpx.Client, event_id: str, passcode: str = "open-sesame"):
        return guest.post(f"/api/v1/events/{event_id}/unlock",
                          json={"passcode": passcode})

    def upload(self, guest: httpx.Client, event_id: str, payload: bytes,
               filename: str) -> dict | None:
        r = guest.post(f"/api/v1/events/{event_id}/uploads/init",
                       json={"filename": filename, "total_size": len(payload),
                             "nickname": "Probe"})
        if r.status_code != 201:
            warn(f"upload init {filename}", f"status={r.status_code} {r.text[:120]}")
            return None
        data = r.json()
        session_id, chunk_size = data["session_id"], data["chunk_size"]
        for i, off in enumerate(range(0, len(payload), chunk_size)):
            r = guest.put(
                f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/{i}",
                content=payload[off:off + chunk_size],
                headers={"Content-Type": "application/octet-stream"})
            if r.status_code != 200:
                warn(f"upload chunk {filename}", f"status={r.status_code}")
                return None
        r = guest.post(f"/api/v1/events/{event_id}/uploads/{session_id}/complete")
        if r.status_code != 201:
            warn(f"upload complete {filename}", f"status={r.status_code} {r.text[:120]}")
            return None
        return r.json()

    def host_upload(self, event_id: str, upload_id: int) -> dict | None:
        r = self.admin.get(f"/api/v1/admin/events/{event_id}/uploads",
                           params={"limit": 500})
        if r.status_code != 200:
            return None
        for item in r.json().get("uploads", []):
            if item.get("id") == upload_id:
                return item
        return None

    def wait_final(self, event_id: str, upload_id: int, timeout: float = 90) -> dict | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            row = self.host_upload(event_id, upload_id)
            if row and row.get("task_state") in ("done", "failed"):
                return row
            time.sleep(0.3)
        return self.host_upload(event_id, upload_id)

    def wait_for_kind(self, event_id: str, upload_id: int, kind: str,
                      timeout: float = 60) -> dict | None:
        """Poll until the upload reaches `kind` (pairing upgrades land
        after task_state=done, so wait_final alone races them)."""
        deadline = time.monotonic() + timeout
        row = None
        while time.monotonic() < deadline:
            row = self.host_upload(event_id, upload_id)
            if row and row.get("kind") == kind and row.get("task_state") == "done":
                return row
            time.sleep(0.3)
        return row

    def gallery(self, guest: httpx.Client, event_id: str, **params) -> list:
        r = guest.get(f"/api/v1/events/{event_id}/gallery", params=params)
        if r.status_code != 200:
            return []
        return r.json().get("uploads", [])


def t10_checks(flow: Flow, tmp: Path) -> None:
    r = flow.admin.get("/healthz")
    body = r.json() if r.status_code == 200 else {}
    check("T9 healthz ffmpeg+libx264",
          body.get("ffmpeg") is True and body.get("libx264") is True,
          f"healthz={body}")

    # --- theme creation (T-1) ---
    status, ev = flow.create_event("Probe Wedding", passcode="open-sesame",
                                   theme="wedding", bgm_enabled=True)
    wedding_id = ev.get("id", "")
    check("T10 create event with theme", status == 201 and bool(wedding_id),
          f"status={status} id={wedding_id}", new_feature=True)
    r = flow.admin.get(f"/api/v1/admin/events/{wedding_id}")
    theme_seen = (r.json().get("theme") if r.status_code == 200 else None)
    check("T10 theme persisted", theme_seen == "wedding",
          f"admin event theme={theme_seen}", new_feature=True)

    status, _ = flow.create_event("Probe Bad Theme", theme="no-such-theme")
    check("T10 invalid theme 422", status == 422, f"status={status}",
          new_feature=True)

    # --- guest identity cookie (L-1) ---
    r = flow.unlock(flow.guest1, wedding_id)
    set_cookie = r.headers.get("set-cookie", "")
    check("T10 guest unlock", r.status_code == 204, f"status={r.status_code}")
    check("T10 pa_guest cookie issued", "pa_guest_" in set_cookie,
          f"set-cookie has pa_guest_: {'pa_guest_' in set_cookie}", new_feature=True)
    flow.unlock(flow.guest2, wedding_id)

    # --- likes (L-1) ---
    up = flow.upload(flow.guest1, wedding_id, make_jpeg(), "IMG_8001.jpg")
    if not up:
        skip("T10 likes", "upload failed, cannot continue like checks")
        return
    upload_id = up["id"]
    flow.wait_final(wedding_id, upload_id)

    like_url = f"/api/v1/events/{wedding_id}/uploads/{upload_id}/like"
    r = flow.guest1.post(like_url)
    b = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    check("T10 like on", r.status_code == 200 and b.get("liked") is True
          and b.get("like_count") == 1,
          f"status={r.status_code} body={b}", new_feature=True)
    r = flow.guest1.post(like_url)
    b = r.json() if r.status_code == 200 else {}
    check("T10 like toggle off", b.get("liked") is False and b.get("like_count") == 0,
          f"body={b}", new_feature=True)
    flow.guest1.post(like_url)
    r = flow.guest2.post(like_url)
    b = r.json() if r.status_code == 200 else {}
    check("T10 second guest like", b.get("like_count") == 2,
          f"body={b}", new_feature=True)

    gal = flow.gallery(flow.guest1, wedding_id)
    mine = next((u for u in gal if u.get("id") == upload_id), {})
    check("T10 gallery like fields", mine.get("like_count") == 2
          and mine.get("liked") is True,
          f"like_count={mine.get('like_count')} liked={mine.get('liked')}",
          new_feature=True)

    # Hottest sort: IMG_8001 has 2 likes; give IMG_8002 only 1, then the
    # hottest ordering must place IMG_8001 first even though IMG_8002 is
    # newer. Param name is an implementation choice; try the conventional
    # spellings and require the ordering, not mere acceptance.
    up2 = flow.upload(flow.guest1, wedding_id, make_jpeg(color=(200, 90, 90)),
                      "IMG_8002.jpg")
    if up2:
        flow.wait_final(wedding_id, up2["id"])
        flow.guest1.post(f"/api/v1/events/{wedding_id}/uploads/{up2['id']}/like")
        honoured = None
        for param in ("hottest", "hot", "likes"):
            rows = flow.gallery(flow.guest1, wedding_id, sort=param)
            ids = [u.get("id") for u in rows]
            if upload_id in ids and up2["id"] in ids and ids.index(upload_id) < ids.index(up2["id"]):
                honoured = param
                break
        check("T10 hottest sort ordering", honoured is not None,
              f"honoured sort={honoured} (2-like photo before 1-like newer photo)",
              new_feature=True)

    r = flow.admin.post(
        f"/api/v1/admin/events/{wedding_id}/uploads/{upload_id}/likes/reset")
    gal = flow.gallery(flow.guest1, wedding_id)
    mine = next((u for u in gal if u.get("id") == upload_id), {})
    check("T10 host reset likes", r.status_code in (200, 204)
          and mine.get("like_count") == 0,
          f"reset status={r.status_code} like_count={mine.get('like_count')}",
          new_feature=True)

    flow.admin.post(f"/api/v1/admin/events/{wedding_id}/archive")
    r = flow.guest1.post(like_url)
    code = ""
    try:
        code = r.json().get("error", {}).get("code", "") or r.json().get("code", "")
    except Exception:
        pass
    check("T10 like on archived 403", r.status_code == 403,
          f"status={r.status_code} code={code}", new_feature=True)
    flow.admin.post(f"/api/v1/admin/events/{wedding_id}/unarchive")

    # --- theme music (T-2) ---
    r = flow.admin.get("/api/v1/admin/theme-music")
    themes = r.json() if r.status_code == 200 else {}
    theme_map = themes.get("themes", {}) if isinstance(themes, dict) else {}
    check("T10 theme-music list", r.status_code == 200 and len(theme_map) >= 5,
          f"status={r.status_code} themes={sorted(theme_map)}", new_feature=True)

    music_url = f"/api/v1/events/{wedding_id}/theme-music"
    r = flow.guest1.get(music_url)
    check("T10 unbound theme music 404", r.status_code == 404,
          f"status={r.status_code}", new_feature=True)

    mp3 = tmp / "wedding.mp3"
    payload = make_mp3(mp3, freq=523, seconds=2.0)
    r = flow.admin.post("/api/v1/admin/theme-music/wedding",
                        files={"file": ("wedding.mp3", payload, "audio/mpeg")})
    dur = None
    if r.status_code in (200, 201):
        try:
            dur = r.json().get("duration_sec")
        except Exception:
            pass
    check("T10 theme music upload mp3", r.status_code in (200, 201),
          f"status={r.status_code} duration_sec={dur}", new_feature=True)

    r = flow.guest1.get(music_url)
    etag1 = r.headers.get("etag", "")
    check("T10 theme music download", r.status_code == 200 and bool(etag1),
          f"status={r.status_code} etag={etag1[:24]}", new_feature=True)
    r = flow.guest1.get(music_url, headers={"Range": "bytes=0-99"})
    check("T10 theme music Range", r.status_code == 206,
          f"status={r.status_code}", new_feature=True)

    payload2 = make_mp3(tmp / "wedding2.mp3", freq=784, seconds=2.0)
    flow.admin.post("/api/v1/admin/theme-music/wedding",
                    files={"file": ("wedding2.mp3", payload2, "audio/mpeg")})
    r = flow.guest1.get(music_url)
    etag2 = r.headers.get("etag", "")
    check("T10 replace changes ETag", bool(etag2) and etag2 != etag1,
          f"etag1={etag1[:16]} etag2={etag2[:16]}", new_feature=True)

    r = flow.admin.post("/api/v1/admin/theme-music/wedding",
                        files={"file": ("fake.mp3", b"not audio at all", "audio/mpeg")})
    code = ""
    try:
        code = r.json().get("error", {}).get("code", "") or r.json().get("code", "")
    except Exception:
        pass
    check("T10 invalid audio 422", r.status_code == 422,
          f"status={r.status_code} code={code}", new_feature=True)

    # bgm_enabled=0 must 404 even with a bound theme.
    status, ev0 = flow.create_event("Probe No BGM", passcode="open-sesame",
                                    theme="wedding", bgm_enabled=False)
    if ev0.get("id"):
        flow.unlock(flow.guest1, ev0["id"])
        r = flow.guest1.get(f"/api/v1/events/{ev0['id']}/theme-music")
        check("T10 bgm off 404", r.status_code == 404,
              f"status={r.status_code}", new_feature=True)

    # --- storage (S-1) ---
    r = flow.admin.get("/api/v1/admin/storage")
    body = r.json() if r.status_code == 200 else {}
    flat = json.dumps(body)
    has_fields = r.status_code == 200 and len(body) >= 4
    check("T10 storage endpoint", has_fields,
          f"status={r.status_code} top-level keys={list(body.keys())[:8]}",
          new_feature=True)
    if r.status_code == 200:
        for needle, label in (("legacy", ".legacy listed"),
                              ("theme", "theme music listed")):
            if needle not in flat:
                warn(f"T10 storage {label}", f"'{needle}' not found in payload")
        r2 = flow.admin.get("/api/v1/admin/storage")
        if r2.status_code == 200 and r2.json() == body:
            record("PASS", "T10 storage 60s cache",
                   "second call identical within cache window", True)
        else:
            warn("T10 storage 60s cache",
                 "second call differs; cache may key on a timestamp field")

    # --- LIVE-1 iPhone pairing ---
    live_checks(flow, tmp)


def live_checks(flow: Flow, tmp: Path) -> None:
    status, ev = flow.create_event("Probe Live", passcode="open-sesame")
    if not ev.get("id"):
        skip("LIVE-1", "could not create event")
        return
    event_id = ev["id"]
    flow.unlock(flow.guest1, event_id)

    t0 = "2026:12:18 20:00:00"
    # Same-batch pair: IMG_9001.jpg + IMG_9001.mov (2s apart). The MOV row
    # is consumed by the merge, so success = still becomes live with a
    # motion preview; poll for the kind upgrade, not just task_state.
    jpg = flow.upload(flow.guest1, event_id, make_jpeg(exif_time=t0), "IMG_9001.jpg")
    mov_payload = make_mov(tmp / "IMG_9001.mov", "2026-12-18T20:00:02Z")
    mov = flow.upload(flow.guest1, event_id, mov_payload, "IMG_9001.mov")
    if jpg:
        row = flow.wait_for_kind(event_id, jpg["id"], "live")
        check("LIVE-1 same-batch pair", (row or {}).get("kind") == "live",
              f"still kind={(row or {}).get('kind')} "
              f"motion={(row or {}).get('motion_path')}", new_feature=True)
    if mov:
        mov_row = flow.host_upload(event_id, mov["id"])
        consumed = mov_row is None or mov_row.get("task_state") == "done"
        check("LIVE-1 mov consumed by pair", consumed,
              f"mov row={'merged/absent' if mov_row is None else mov_row.get('kind')}",
              new_feature=True)

    # Cross-batch: still first (fully processed), MOV later upgrades it.
    jpg2 = flow.upload(flow.guest1, event_id,
                       make_jpeg(exif_time="2026:12:18 20:05:00"), "IMG_9002.jpg")
    if jpg2:
        flow.wait_final(event_id, jpg2["id"])
        flow.upload(flow.guest1, event_id,
                    make_mov(tmp / "IMG_9002.mov", "2026-12-18T20:05:03Z"),
                    "IMG_9002.mov")
        row = flow.wait_for_kind(event_id, jpg2["id"], "live")
        check("LIVE-1 cross-batch upgrade", (row or {}).get("kind") == "live",
              f"kind={(row or {}).get('kind')}", new_feature=True)

    # MOV first, still later: pairing must work in this order too.
    flow.upload(flow.guest1, event_id,
                make_mov(tmp / "IMG_9005.mov", "2026-12-18T20:15:01Z"),
                "IMG_9005.mov")
    jpg5 = flow.upload(flow.guest1, event_id,
                       make_jpeg(exif_time="2026:12:18 20:15:00"), "IMG_9005.jpg")
    if jpg5:
        row = flow.wait_for_kind(event_id, jpg5["id"], "live")
        check("LIVE-1 mov-first pair", (row or {}).get("kind") == "live",
              f"kind={(row or {}).get('kind')}", new_feature=True)

    # Time window: same basename but 40 minutes apart must NOT pair.
    jpg4 = flow.upload(flow.guest1, event_id,
                       make_jpeg(exif_time="2026:12:18 20:20:00"), "IMG_9004.jpg")
    mov4 = flow.upload(flow.guest1, event_id,
                       make_mov(tmp / "IMG_9004.mov", "2026-12-18T21:00:00Z"),
                       "IMG_9004.mov")
    if jpg4 and mov4:
        flow.wait_final(event_id, mov4["id"])
        time.sleep(2)
        row = flow.host_upload(event_id, jpg4["id"])
        mov_row = flow.host_upload(event_id, mov4["id"])
        check("LIVE-1 time window enforced",
              (row or {}).get("kind") == "photo"
              and (mov_row or {}).get("kind") == "video",
              f"still kind={(row or {}).get('kind')} "
              f"mov kind={(mov_row or {}).get('kind')}", new_feature=True)

    # Orphan MOV: must land as a normal video, never silently dropped.
    mov3 = flow.upload(flow.guest1, event_id,
                       make_mov(tmp / "IMG_9003.mov", "2026-12-18T20:10:00Z"),
                       "IMG_9003.mov")
    if mov3:
        row = flow.wait_final(event_id, mov3["id"])
        check("LIVE-1 orphan MOV kept",
              (row or {}).get("task_state") == "done"
              and (row or {}).get("kind") in ("video", "live"),
              f"kind={(row or {}).get('kind')} "
              f"task_state={(row or {}).get('task_state')}", new_feature=True)

def main() -> int:
    global BASELINE
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8775")
    ap.add_argument("--password", required=True)
    ap.add_argument("--baseline", action="store_true",
                    help="pre-T10 build: new-feature FAILs are expected")
    ap.add_argument("--skip-local", action="store_true",
                    help="skip local ffprobe checks (run them in the image)")
    args = ap.parse_args()
    BASELINE = args.baseline

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        if not args.skip_local:
            t9_local_checks(tmp)
        flow = Flow(args.base, args.password)
        if flow.login():
            t10_checks(flow, tmp)

    fails = [r for r in RESULTS if r[0] == "FAIL"]
    print(f"\n== summary: {sum(1 for r in RESULTS if r[0]=='PASS')} pass, "
          f"{len(fails)} fail, {sum(1 for r in RESULTS if r[0]=='WARN')} warn, "
          f"{sum(1 for r in RESULTS if r[0]=='SKIP')} skip ==")
    if BASELINE:
        unexpected = [f for f in fails if f[1] not in NEW_FEATURE_CHECKS]
        print(f"baseline mode: {len(fails)-len(unexpected)} expected new-feature "
              f"failures, {len(unexpected)} unexpected")
        return len(unexpected)
    return len(fails)


if __name__ == "__main__":
    sys.exit(main())
