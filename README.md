<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-lockup-dark.png">
    <img src="assets/logo-lockup-light.png" alt="追忆 Afterglow" width="420">
  </picture>
</p>

# 追忆 Afterglow

<p align="center"><strong>Afterglow — Every moment, one shared memory.</strong></p>

English | [简体中文](README.zh-CN.md)

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/Zangle-0/afterglow)](https://github.com/Zangle-0/afterglow/releases)
[![Docker Pulls](https://img.shields.io/docker/pulls/zangle/afterglow)](https://hub.docker.com/r/zangle/afterglow)
[![CI](https://github.com/Zangle-0/afterglow/actions/workflows/ci.yml/badge.svg)](https://github.com/Zangle-0/afterglow/actions/workflows/ci.yml)

Self-hosted QR photo collection and live wall for gatherings: the host
creates an event and shows a QR code, guests scan it and upload photos
and videos from their own phones — no account, no app install. Photos
land on your own server, organized per event and per guest, and appear
on the gallery and big screen after metadata-safe processing.


> [!IMPORTANT]
> Afterglow keeps your guests' photos on your own server — it is not a
> backup. Keep your own copies; a backup script and restore steps are
> in [DEPLOYMENT.md](DEPLOYMENT.md#backup-and-restore).

## Status: v0.14.0 — correctness and performance fixes from a full-repository code review: uploads can no longer be interrupted by background cleanup, media probing and chunk assembly no longer freeze other guests, passcode events unlock without an admin password, and large galleries stay fast (on v0.13.4: reliability and security hardening — SQLite WAL mode, security response headers, per-IP upload limits; v0.13.3: portrait photos, videos and live photos fit the lightbox on every screen; v0.13.2: live-event fixes for HDR video, weak-signal uploads, themed-screen QR code, danmaku lanes; v0.13.0: likes, five themes with theme music, storage dashboard, redesigned create panel)

The full chain works end to end: create event → QR upload → resumable
chunked upload → background processing → gallery, big-screen slideshow
and guestbook. Distributed as Docker images on Docker Hub
(`zangle/afterglow`, amd64 + arm64) and GHCR, plus the compose files in
this repository. Operational details (reverse proxy, backup, upgrade,
troubleshooting, verification scope) live in
[DEPLOYMENT.md](DEPLOYMENT.md).

## Screenshots

Captured from a local instance with synthetic demo data.

![Guest flow — scan, upload, browse the photo wall](assets/guest-flow.gif)
*The guest flow: scan the QR code, pick photos, watch them land on the wall. No account, no app install.*

![Guest gallery on mobile — 宾客画廊（手机宽）](assets/screenshots/guest-gallery-mobile.png)
*Guest gallery: masonry photos with likes, guestbook cards, uploader filters.*

![Upload queue — 上传队列](assets/screenshots/upload-queue.png)
*Upload queue: per-file progress, processing states and retry.*

![Big screen — 大屏轮播](assets/screenshots/big-screen.png)
*Big-screen slideshow with danmaku guestbook, QR corner, like counts and controls.*

![Host admin — 主持人后台](assets/screenshots/host-admin.png)
*Host admin: invite QR code, theme & music settings, moderation and ZIP export.*

![Create event — 创建活动](assets/screenshots/create-event.png)
*Create event: grouped panel with theme swatch cards and per-theme music.*

## Features

- **QR upload, no accounts** — guests scan, pick a nickname, upload.
  One origin-aware QR code adapts to LAN or public access.
- **Resumable uploads** — 256 KB chunks, byte progress, stall detection,
  automatic retries; processing placeholder cards turn into photos in
  place, and new photos appear live without refreshing.
- **Gallery + lightbox** — rotating hero photo, masonry grid,
  progressive large images, swipe/pinch-zoom/fullscreen, live photos
  auto-play once.
- **Big screen** — photo slideshow with progress bar and swipe control;
  videos stay in the gallery. Guestbook messages float across the
  screen as danmaku (on by default, can be switched off).
- **Files you can read without the app** — each event is a dated, named folder of originals with their original filenames; derived thumbnails live in a hidden `.published` cache that rebuilds itself. Upload quotas, expiring admin sessions and a trusted-proxy boundary guard the public upload link.
- **Live photos** — Android Motion Photo (including the newer
  Container format) plays in the gallery, verified on real Pixel
  files. iPhone Live Photo pairing is experimental: iOS web pickers
  send only the still frame, so guests must upload the photo and its
  matching MOV together from the Files app; pairing matches on the
  same base name with capture times within 10 seconds, in any
  arrival order. Real-device MOV verification is still pending —
  treat iPhone motion as best-effort, Android as the supported path.
- **Privacy by default** — originals are never served statically;
  published images strip GPS and device metadata by default (strict
  allow-list). Each event can opt out at creation time; the choice is
  then fixed. HEIC is converted to JPEG, videos get a 720p preview.
  Storage layout v2 uses readable `<date>-<event name>/` directories
  with `.event.json`, flat originals, and hidden deletable `.published`
  cache / `.partial` directories; legacy layouts migrate on startup.
- **Host tools** — moderation (delete/restore with undo), featured
  picks, archive, per-uploader ZIP export, original downloads, stats.
- **Bilingual UI** — English and Simplified Chinese; follows the
  browser language, falls back to English.
- **Self-hosted, single container** — FastAPI + SQLite + React SPA in
  one Docker image; config and uploads in two host directories.

## Quick start

Prebuilt multi-arch images (amd64 + arm64) are published on Docker Hub:
[`zangle/afterglow`](https://hub.docker.com/r/zangle/afterglow). You
need Docker Engine with Compose v2 — no clone, no build.

Create a folder, save this as `docker-compose.yml`:

```yaml
services:
  afterglow:
    image: docker.io/zangle/afterglow:latest
    # Run as your own user so the bind-mounted folders stay writable.
    # 10001 is the image's built-in user; if `id -u` prints something
    # else, set AFTERGLOW_UID/GID to your host uid/gid.
    user: "${AFTERGLOW_UID:-10001}:${AFTERGLOW_GID:-10001}"
    restart: unless-stopped
    ports:
      - "8000:8000"
    environment:
      ADMIN_PASSWORD: "change-me-please"
      # Optional, your LAN address for on-site QR codes:
      # LAN_BASE_URL: "http://192.168.1.10:8000"
      # Optional, set when reachable from the public internet:
      # PUBLIC_BASE_URL: "https://photos.example.com"
    volumes:
      - ./config:/app/config
      - ./data:/app/data
```

Then create the two data folders and start it:

```bash
mkdir -p config data
docker compose up -d
curl -fsS http://127.0.0.1:8000/healthz
```

A healthy response is `{"status":"ok","ffmpeg":true,"libx264":true}`.
Open `http://<your-host>:8000/admin`, log in with `ADMIN_PASSWORD`,
create an event and show the QR code. Guests land on `/e/<event_id>`;
the big screen is `/e/<event_id>/screen`.

To pin a release, use a version tag instead of `latest`, e.g.
`docker.io/zangle/afterglow:0.12.0`. Data persists in `./config`
(database) and `./data` (uploads). To build from source instead, clone
this repo and run `docker compose up -d --build`. HTTPS reverse proxy,
backup/restore and upgrades: see [DEPLOYMENT.md](DEPLOYMENT.md).

## Configuration

| Variable | Required | Meaning |
| --- | --- | --- |
| `ADMIN_PASSWORD` | yes | Host admin password (generate random). |
| `LAN_BASE_URL` | no | LAN base URL for the on-site QR. |
| `PUBLIC_BASE_URL` | no | Public HTTPS base URL; QR is labelled 公网 when the current origin matches it. |
| `TRUSTED_PROXY_CIDRS` | no | Comma-separated CIDRs trusted to send `X-Forwarded-For` for rate limiting (empty = never trust; e.g. `127.0.0.1/32` for a same-host Lucky proxy). |
| `ADMIN_SESSION_DAYS` | no | Admin and guest-event cookie lifetime in days (default `30`); v2 signed cookies expire automatically. |
| `COOKIE_SECURE` | no | `auto` (default: Secure when `PUBLIC_BASE_URL` is HTTPS), `true`, or `false` for admin and event cookies. |
| `MAX_OPEN_SESSIONS_PER_EVENT` | no | Maximum simultaneous unfinished upload sessions per event (default `32`); overflow returns 429 `too_many_uploads`. |
| `MAX_INFLIGHT_MB_PER_EVENT` | no | Maximum declared size sum of unfinished sessions per event in MB (default `2048`). |
| `PORT` | no | Host listen port in Compose (default `8000`). Invalid numeric values fail startup with the variable name and value. |
| `MAX_UPLOAD_MB` | no | Per-photo limit in MB (default `25`). |
| `MAX_VIDEO_MB` | no | Per-video limit in MB (default `500`). |
| `CONFIG_DIR` / `UPLOAD_DIR` | no | Config root (DB + `afterglow.env`) / uploads root. Defaults `./config`, `./data`. |
| `AFTERGLOW_UID` / `AFTERGLOW_GID` | no | Host uid/gid the container runs as (Compose default `10001`, the image's built-in user; set it to your host uid/gid when the bind-mounted folders are owned by you). |
| `AFTERGLOW_TAG` | no | Hub image tag (default `latest`). |

Full reference, including legacy `DATA_DIR` behaviour:
[DEPLOYMENT.md](DEPLOYMENT.md#configuration).

## Known limitations

- HDR (HLG/PQ) videos may look washed out in the SDR preview.
- One shared admin password; keep `/admin` on the LAN or behind TLS.
- Rate limits are per-process and best-effort for a single container.
- Docker/Compose distribution only; ZIP export is a single archive.

## Development

Python 3.12+, Node 20+, ffmpeg with libx264.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
(cd frontend && npm ci && npm run build)
pytest -q
```

`afterglow/static/` is tracked; rebuild and commit it after frontend
changes (CI enforces this). API contract: `docs/` in the working tree
(v1.6).

## License

Apache-2.0 for this project's own code (see `LICENSE`). Portions
derived from [Fussel](https://github.com/cbenning/fussel) remain under
the MIT License (see `LICENSE-MIT` and `NOTICE`).

---

Afterglow is a [Zangle Lab](https://lab.zangle.fun/) project — small software, made honestly.
