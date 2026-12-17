# 追忆 Afterglow

Self-hosted QR photo collection and live wall for gatherings: the host
creates an event and shows a QR code, guests scan it and upload photos
and videos from their own phones — no account, no app install. Photos
land on your own server, organized per event and per guest, and appear
on the gallery and big screen after metadata-safe processing.

> *Afterglow — everyone's photos, one shared memory.*

## Status: T3 frontend + gallery/live wall

The chain runs end to end: **create event → show LAN/public QR →
resumable chunk upload → background processing → metadata-stripped
gallery → big-screen slideshow**, with host moderation and original
downloads in a React 19 + Vite single-page frontend served by FastAPI.

What works today:

- **Frontend SPA** (React 19 + Vite, source in `frontend/`, build output
  tracked in `afterglow/static/` and also rebuilt in the Docker
  multi-stage build):
  - `/admin` — password login, event list with photo/video/failed
    counts, latest upload time and upload switch, event creation
    (optional passcode), LAN/public QR codes (public is explicitly marked
    as unconfigured when `PUBLIC_BASE_URL` is empty), copy links, upload
    toggle, 1:1 thumbnail grid with uploader/time/status, undoable delete,
    failed retry, localized `failure_code` reasons, and host-only
    original downloads.
  - `/e/<event_id>` — passcode gate when needed, nickname remembered in
    the browser, multi-file upload queue (2 concurrent files, per-file
    progress and waiting/uploading/processing/done/failed states, 3
    automatic chunk retries with backoff, localStorage resume, single-file
    retry), closed-upload notice, masonry gallery (medium for photos,
    poster_thumb + play badge for videos, 5-minute recent badge),
    server-side `uploader` filter/search, lightbox (publish for photos,
    preview video playback, keyboard/swipe navigation, host-only original
    download) and 3-second `gallery?since=` polling: new photos fade in at
    the top when near the top, otherwise a floating “有新照片” button merges
    them without resetting scroll position.
  - `/e/<event_id>/screen` — full-screen mixed photo/video slideshow
    (6s photo Ken Burns, video to end or 30s max, 1.1s crossfade), new
    uploads jump the queue with a “新照片” badge, persistent LAN/public QR
    codes, pause / previous / next / hide-UI / fullscreen controls,
    waiting screen with QRs when empty, locked passcode screen with QR
    unlock hint, bounded DOM for long runs and automatic polling recovery
    after network loss.
  - Visual language follows the “余晖” UI direction: dusk ink (#171009),
    amber accent (#e8833a / #f2b25c), paper text, serif headings and
    sans body using local/system font stacks only (no external CDN).
- **API**: contract `/api/v1` (v1.2 T3 endpoints) covers admin
  login/logout/events/detail/toggle/uploads/delete/restore/retry, guest
  event info/unlock/gallery descending-cursor pagination, ascending
  `since` incremental polling and `uploader` filtering, plus the
  resumable chunk upload protocol. Event counts are active-only
  (`photo_count`/`video_count`/`upload_count`, `failed_count`,
  `last_upload_at` excluding deleted); host uploads expose the sanitized
  `failure_code` enum (no raw exception text) and host-only original
  links. Admin login (5/min) and guest unlock (10/min) are rate-limited
  per source IP with 429 `rate_limited`; chunk bodies are bounded before
  buffering. The SPA falls back to `index.html` only for non-`/api/`,
  non-`/media/`, non-`/healthz` GET requests; unknown `/api/` paths return
  unified JSON 404. The old Jinja SSR pages and synchronous
  `/e/<id>/upload` endpoint from the pre-T3 contract were retired when the
  React pages replaced them; `/healthz` and `/media/...` stay forever.
- **Media pipeline**:
  - Photos: location/GPS data is stripped by the vendored Fussel privacy
    package (allow-list rebuild, image data never re-encoded; HEIC is
    decoded to JPEG first and the HEIC file itself is never published),
    then publish (full size), medium (1280px) and thumb (480px) variants
    are generated.
  - Videos: ffmpeg transcodes a 720p H.264/AAC preview with metadata
    cleared (rotation applied and removed), plus `poster` and
    `poster_thumb`; a failed validation/transcode marks the upload
    `publish_failed`, keeps the original for the host and never serves
    it. Photos keep working when ffmpeg/ffprobe or libx264 is missing;
    video init/complete return 503 `ffmpeg_unavailable` and `/healthz`
    reports `"ffmpeg"` / `"libx264"` flags.
  - Resumable chunk uploads with a 4 MiB chunk size, session status for
    resume, 24h expiry, abort on closing uploads, oversized request
    bodies rejected before buffering (Content-Length pre-check), and a
    durable SQLite-backed task queue with automatic retries (3 attempts)
    plus host manual retry. Pipeline failures store one of the
    `failure_code` enum values in `tasks.last_error`; retry clears it.
- **Media auth**: variants are served only through
  `GET /media/<event>/<token>/<kind>` with per-request host/event-cookie
  auth; every mismatch returns an identical 404. Video `preview` supports
  Range requests. `original` is host-only (guest cookies always get 404),
  including `publish_failed` originals for offline handling; deleted
  uploads' originals return 404.
- **Privacy by default**: originals are never statically served; every
  published variant passes the Fussel privacy allow-list with GPS
  stripping always on.

## Known limitations (by design, later milestones)

- **Guestbook wall** (F1–F4), **archive**, **ZIP export**, **featured
  pinning** and **activity statistics** are T4 work; the T3 host page
  leaves room for the guestbook navigation slot.
- **HDR videos** (HLG/PQ) transcoded to SDR preview may look washed out
  in v1; tone mapping is not implemented.
- **Live Photo MOV pairing** is not handled yet.
- **Docker image build** (now a multi-stage Node + Python image with
  ffmpeg) has not been built on a Docker host in this environment;
  Compose files, the frontend build and the package install path are
  covered locally, but image build verification remains a T5/release
  check. Running locally requires `ffmpeg` and `ffprobe` on `PATH`;
  `/healthz` reports `"ffmpeg": false` when missing, photo uploads keep
  working, and video init/complete return 503 `ffmpeg_unavailable`.
- Single shared admin password; keep the admin surface on your LAN or
  behind your own reverse proxy/TLS. Login/unlock rate limits are
  per-process in-memory counters (single container deployment).

## Quick start

```bash
cp .env.example .env
# edit .env: set ADMIN_PASSWORD (long random value).
# For on-site QR codes, set LAN_BASE_URL to this machine's LAN
# address, e.g. http://192.168.1.10:8000
docker compose up -d
```

Then open `http://<your-host>:8000/admin`, log in with the admin
password, create an event, and show guests the QR code. Guests open
`/e/<event_id>`; the big screen is `/e/<event_id>/screen`.

Health check: `GET /healthz` returns 200 with
`{"status": "ok", "ffmpeg": <bool>, "libx264": <bool>}` (the booleans
reflect whether ffmpeg/ffprobe and the libx264 encoder are available;
the app still starts without them, and the container healthcheck
requires them to be true).

## Configuration

| Variable | Required | Meaning |
| --- | --- | --- |
| `ADMIN_PASSWORD` | yes | Host password (single shared secret). |
| `LAN_BASE_URL` | no | Base URL for the on-site QR code. Falls back to the request Host. |
| `PUBLIC_BASE_URL` | no | Public base URL; when set, a second QR code is shown. |
| `MAX_UPLOAD_MB` | no | Per-photo upload limit in MB (default 25). |
| `MAX_VIDEO_MB` | no | Per-video upload limit in MB (default 500); duration is uncapped. |
| `DATA_DIR` | no | Data directory (default `data`, `/app/data` in Docker). |
| `PORT` | no | Listen port (default 8000). |

## Development

Requires Python 3.12+, Node 20+ (for the frontend build), `ffmpeg` and
`ffprobe` on `PATH` (with libx264), and the editable install so the
vendored Fussel privacy package is importable.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
# Build the SPA into afterglow/static (or use `npm run dev` with the
# Vite proxy to http://127.0.0.1:8000 while developing):
cd frontend && npm ci && npm run build && cd ..
ADMIN_PASSWORD=dev-password uvicorn afterglow.main:app --reload
pytest -q
bash scripts/privacy_guard.sh
```

The frontend calls only relative `/api/v1` and API-returned `/media`
URLs and generates QR codes locally (no external CDN or online QR
service). Contract details live in `docs/2026-12-16-接口契约.md` (v1.3, T4 guestbook/archive/featured/ZIP/stats; local contract doc synced 2026-12-17).

## Roadmap

- **T4** guestbook wall, archive, ZIP export, featured pinning, stats.
- **T5** release preparation, Docker image build verification and
  backup guidance.

## License

Apache-2.0 for this project's own code (see `LICENSE`). Portions
derived from [Fussel](https://github.com/cbenning/fussel) remain
under the MIT License (see `LICENSE-MIT` and `NOTICE`); the Fussel
privacy package is vendored under `third-party/fussel/` — see
`third-party/fussel/UPSTREAM.md` for the pinned commit and mapping.
