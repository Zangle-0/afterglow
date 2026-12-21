# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Shared helpers for T11 render guards (H2/H3/H6) and probe-like fixtures.

The render guards talk to a real local Afterglow server through the public
HTTP contract and drive a real headless Chrome over the DevTools Protocol.
Playwright is not required: Chrome comes from the host/CI runner and the only
Python dependency is the websockets client already pulled in by
uvicorn[standard].  QR screenshots are decoded with the vendored jsQR library
through Node.
"""

from __future__ import annotations

import base64
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
JSQR_SCRIPT = ROOT / "tests" / "t11_qr_decode.cjs"
NODE = os.environ.get("T11_NODE") or shutil.which("node") or "node"


def artifact_dir() -> Path:
    override = os.environ.get("T11_ARTIFACT_DIR")
    path = Path(override) if override else ROOT / "build" / "t11-artifacts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def find_chrome() -> str:
    candidates: list[str | None] = [
        os.environ.get("T11_CHROME"),
        os.environ.get("CHROME_PATH"),
        shutil.which("google-chrome"),
        shutil.which("google-chrome-stable"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise RuntimeError(
        "T11 render guards need a Chrome/Chromium binary "
        "(set T11_CHROME or install google-chrome)."
    )


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class ChromeCdp:
    """Minimal synchronous Chrome DevTools Protocol client."""

    def __init__(self, viewport: tuple[int, int] = (1280, 720)):
        self.chrome_path = find_chrome()
        self.port = _free_port()
        self.profile_dir = Path(tempfile.mkdtemp(prefix="t11-chrome-"))
        args = [
            self.chrome_path,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--mute-audio",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-extensions",
            "--disable-dev-shm-usage",
            "--no-sandbox",
            "--remote-allow-origins=*",
            f"--remote-debugging-port={self.port}",
            f"--user-data-dir={self.profile_dir}",
            f"--window-size={viewport[0]},{viewport[1]}",
            "about:blank",
        ]
        self.proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._msg_id = 0
        self.ws = None
        deadline = time.monotonic() + 20
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                listing = httpx.get(
                    f"http://127.0.0.1:{self.port}/json",
                    timeout=1,
                    trust_env=False,
                ).json()
                page = next(
                    (t for t in listing if t.get("type") == "page"), None
                )
                if page and page.get("webSocketDebuggerUrl"):
                    self.ws = connect(
                        page["webSocketDebuggerUrl"],
                        max_size=None,
                        open_timeout=5,
                        legacy=True,
                    )
                    break
            except Exception as exc:  # Chrome not ready yet
                last_error = exc
                time.sleep(0.1)
        if self.ws is None:
            self.close()
            raise RuntimeError(f"could not connect to Chrome CDP: {last_error}")
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.set_viewport(*viewport)

    def send(self, method: str, params: dict | None = None) -> dict:
        self._msg_id += 1
        message_id = self._msg_id
        self.ws.send(json.dumps({"id": message_id, "method": method, "params": params or {}}))
        while True:
            raw = self.ws.recv()
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            message = json.loads(raw)
            if message.get("id") != message_id:
                continue
            if "error" in message:
                raise RuntimeError(f"CDP {method} failed: {message['error']}")
            return message.get("result", {})

    def set_viewport(self, width: int, height: int) -> None:
        self.send(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": width,
                "height": height,
                "screenWidth": width,
                "screenHeight": height,
                "deviceScaleFactor": 1,
                "mobile": False,
            },
        )

    def eval(self, expression: str, *, await_promise: bool = True):
        result = self.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
        )
        if result.get("exceptionDetails"):
            details = result["exceptionDetails"]
            desc = details.get("exception", {}).get("description") or details.get("text")
            raise RuntimeError(f"page eval failed: {desc}\n{expression[:400]}")
        return result.get("result", {}).get("value")

    def wait_for(self, expression: str, *, timeout: float = 20.0, label: str | None = None):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.eval(f"Boolean({expression})"):
                return True
            time.sleep(0.08)
        raise TimeoutError(label or f"condition not met: {expression}")

    def navigate(self, url: str, *, ready: str | None = None, timeout: float = 25.0):
        self.send("Page.navigate", {"url": url})
        self.wait_for(
            "document.readyState === 'complete'",
            timeout=timeout,
            label=f"page load {url}",
        )
        if ready:
            self.wait_for(ready, timeout=timeout, label=ready)

    def click_selector(self, selector: str) -> None:
        point = self.eval(
            f"""(() => {{
                const el = document.querySelector({json.dumps(selector)});
                if (!el) return null;
                el.scrollIntoView({{block: "center", inline: "center", behavior: "instant"}});
                const r = el.getBoundingClientRect();
                return {{x: r.left + r.width / 2, y: r.top + r.height / 2,
                         tag: el.tagName, text: (el.textContent || "").slice(0, 40)}};
            }})()"""
        )
        if not point:
            raise AssertionError(f"selector not found: {selector}")
        self.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": point["x"], "y": point["y"]})
        self.send(
            "Input.dispatchMouseEvent",
            {
                "type": "mousePressed",
                "x": point["x"],
                "y": point["y"],
                "button": "left",
                "clickCount": 1,
            },
        )
        self.send(
            "Input.dispatchMouseEvent",
            {
                "type": "mouseReleased",
                "x": point["x"],
                "y": point["y"],
                "button": "left",
                "clickCount": 1,
            },
        )

    def screenshot(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        result = self.send(
            "Page.captureScreenshot",
            {"format": "png", "fromSurface": True, "captureBeyondViewport": False},
        )
        path.write_bytes(base64.b64decode(result["data"]))
        return path

    def close(self) -> None:
        if getattr(self, "ws", None) is not None:
            try:
                self.ws.close()
            except Exception:
                pass
            self.ws = None
        proc = getattr(self, "proc", None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(self.profile_dir, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()


class T11Server:
    """Disposable local Afterglow server serving the tracked built SPA."""

    def __init__(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="t11-server-"))
        self.port = _free_port()
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen | None = None
        self.admin: httpx.Client | None = None

    def start(self) -> "T11Server":
        env = os.environ.copy()
        env.pop("DATA_DIR", None)
        env.update(
            {
                "ADMIN_PASSWORD": "test-admin-password",
                "CONFIG_DIR": str(self.tmp_dir / "config"),
                "UPLOAD_DIR": str(self.tmp_dir / "data"),
                "PORT": str(self.port),
                "PYTHONUNBUFFERED": "1",
            }
        )
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "afterglow.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(self.port),
                "--log-level",
                "warning",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        deadline = time.monotonic() + 40
        last_error = None
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                stderr = self.proc.stderr.read().decode("utf-8", "replace")
                raise RuntimeError(f"Afterglow server exited early: {stderr}")
            try:
                resp = httpx.get(f"{self.base_url}/healthz", timeout=1, trust_env=False)
                if resp.status_code == 200:
                    break
            except Exception as exc:
                last_error = exc
            time.sleep(0.15)
        else:
            raise RuntimeError(f"Afterglow server did not start: {last_error}")
        self.admin = httpx.Client(base_url=self.base_url, timeout=60, trust_env=False)
        login = self.admin.post(
            "/api/v1/admin/login", json={"password": "test-admin-password"}
        )
        assert login.status_code == 204, login.text
        return self

    def close(self) -> None:
        if self.admin is not None:
            self.admin.close()
            self.admin = None
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def create_event(self, name: str, *, theme: str = "afterglow", passcode: str = "") -> dict:
        body = {"name": name, "theme": theme}
        if passcode:
            body["passcode"] = passcode
        resp = self.admin.post("/api/v1/admin/events", json=body)
        assert resp.status_code == 201, resp.text
        return resp.json()

    def guest(self) -> httpx.Client:
        return httpx.Client(base_url=self.base_url, timeout=60, trust_env=False)


# --------------------------------------------------------------- fixtures


def make_photo(
    path: Path,
    size: tuple[int, int],
    *,
    color: tuple[int, int, int],
    exif_time: str | None = None,
) -> bytes:
    img = Image.new("RGB", size, color)
    # Add a contrasting corner + bar so crop/contain bugs are visible in shots.
    from PIL import ImageDraw

    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, size[0] - 1, max(4, size[1] // 18)], fill=(250, 250, 250))
    draw.rectangle(
        [0, size[1] - max(4, size[1] // 18), size[0] - 1, size[1] - 1],
        fill=(20, 20, 20),
    )
    buf = io.BytesIO()
    if exif_time:
        exif = Image.Exif()
        exif[306] = exif_time
        exif[36867] = exif_time
        exif[36868] = exif_time
        img.save(buf, "JPEG", quality=88, exif=exif.tobytes())
    else:
        img.save(buf, "JPEG", quality=88)
    data = buf.getvalue()
    path.write_bytes(data)
    return data


def make_video(
    path: Path,
    size: tuple[int, int],
    *,
    seconds: float = 1.2,
    creation_time: str | None = None,
) -> bytes:
    args = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size[0]}x{size[1]}:rate=10:duration={seconds}",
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


def _insert_jpeg_segment(data: bytes, marker: int, body: bytes) -> bytes:
    assert data.startswith(b"\xff\xd8")
    import struct

    return (
        data[:2]
        + struct.pack(">BBH", 0xFF, marker, len(body) + 2)
        + body
        + data[2:]
    )


def make_live_photo(
    path: Path,
    tmp: Path,
    *,
    size=(720, 1280),
    video_size=(720, 1280),
    seconds: float = 6.0,
) -> bytes:
    """Android-style motion photo JPEG (still + embedded MP4) in portrait."""
    still_path = tmp / "live-still.jpg"
    still = make_photo(still_path, size, color=(70, 110, 180))
    video_path = tmp / "live-motion.mp4"
    video = make_video(video_path, video_size, seconds=seconds)
    xmp = (
        '<x:xmpmeta xmlns:GCamera="http://ns.google.com/photos/1.0/camera/">'
        '<rdf:Description GCamera:MotionPhoto="1" '
        f'GCamera:MicroVideoOffset="{len(video)}"/>'
        "</x:xmpmeta>"
    ).encode()
    payload = _insert_jpeg_segment(
        still, 0xE1, b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    ) + video
    path.write_bytes(payload)
    return payload


def upload_bytes_http(
    server: T11Server,
    guest: httpx.Client,
    event_id: str,
    payload: bytes,
    filename: str,
    nickname: str = "Alex",
    timeout: float = 90.0,
) -> dict:
    """Upload through /api/v1 chunk protocol and wait until task_state done."""
    init = guest.post(
        f"/api/v1/events/{event_id}/uploads/init",
        json={"filename": filename, "total_size": len(payload), "nickname": nickname},
    )
    assert init.status_code == 201, init.text
    info = init.json()
    session_id = info["session_id"]
    chunk_size = info["chunk_size"]
    for index, offset in enumerate(range(0, len(payload), chunk_size)):
        put = guest.put(
            f"/api/v1/events/{event_id}/uploads/{session_id}/chunks/{index}",
            content=payload[offset : offset + chunk_size],
            headers={"Content-Type": "application/octet-stream"},
        )
        assert put.status_code == 200, put.text
    done = guest.post(
        f"/api/v1/events/{event_id}/uploads/{session_id}/complete"
    )
    assert done.status_code == 201, done.text
    upload_id = done.json()["id"]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = guest.get(
            f"/api/v1/events/{event_id}/uploads/{upload_id}/status"
        )
        if status.status_code == 200:
            data = status.json()
            if data.get("task_state") in ("done", "failed"):
                assert data["task_state"] == "done", data
                listing = server.admin.get(
                    f"/api/v1/admin/events/{event_id}/uploads",
                    params={"limit": 500},
                )
                assert listing.status_code == 200, listing.text
                row = next(
                    (
                        item
                        for item in listing.json().get("uploads", [])
                        if item.get("id") == upload_id
                    ),
                    None,
                )
                assert row is not None, f"upload {upload_id} missing from host list"
                return row
        time.sleep(0.1)
    raise TimeoutError(f"upload {filename} did not finish")


def decode_qr_png(png_path: Path, clip: dict | None = None) -> str | None:
    """Decode a QR from the saved screenshot (optionally clipped to a rect)."""
    img = Image.open(png_path).convert("RGBA")
    if clip:
        left = max(0, int(clip["left"]) - 4)
        top = max(0, int(clip["top"]) - 4)
        right = min(img.width, int(clip["right"]) + 5)
        bottom = min(img.height, int(clip["bottom"]) + 5)
        img = img.crop((left, top, right, bottom))
    for scale in (1, 2, 3):
        candidate = img
        if scale != 1:
            candidate = img.resize(
                (img.width * scale, img.height * scale), Image.Resampling.NEAREST
            )
        raw = candidate.tobytes()
        proc = subprocess.run(
            [
                NODE,
                str(JSQR_SCRIPT),
                str(candidate.width),
                str(candidate.height),
            ],
            input=raw,
            capture_output=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace"))
        try:
            decoded = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
        except json.JSONDecodeError:
            decoded = {}
        if decoded.get("data"):
            return decoded["data"]
    return None
