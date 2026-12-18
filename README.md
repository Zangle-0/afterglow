<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-lockup-dark.png">
    <img src="assets/logo-lockup-light.png" alt="追忆 Afterglow" width="420">
  </picture>
</p>

# 追忆 Afterglow

English | [简体中文](README.zh-CN.md)

Self-hosted QR photo collection and live wall for gatherings: the host
creates an event and shows a QR code, guests scan it and upload photos
and videos from their own phones — no account, no app install. Photos
land on your own server, organized per event and per guest, and appear
on the gallery and big screen after metadata-safe processing.

> *Afterglow — everyone's photos, one shared memory.*

## Status: v0.10.0 — T6 real-device polish (two-dir storage, live photos, 1MB stall-aware uploads, large/cache, screen polish)

The chain runs end to end: **create event → show one origin-aware QR →
resumable 1MB chunk upload → background processing → large/medium/thumb
gallery → big-screen slideshow (photos, live static frames and guestbook
cards)**, with configurable per-event metadata stripping (default on,
strict allow-list), Android Motion Photo / iPhone Live Photo pairing,
event archive, featured uploads, streaming ZIP export, host moderation
and original downloads in a React 19 + Vite single-page frontend served
by FastAPI.

The multi-stage Docker image (Node frontend build + Python runtime with
ffmpeg) is verified on the NAS deployment environment; see
[Deployment verification](#deployment-verification) for the exact
verification scope and architecture notes. Release distribution is
Docker images via Docker Hub (`zangle/afterglow`, amd64 + arm64) plus
the compose files in this repository (no
PyPI or npm packages).

## Screenshots

The four screenshots below were captured from a local instance
with synthetic demo data (no real guests or personal photos).

![Guest gallery on mobile — 宾客画廊（手机宽）](assets/screenshots/guest-gallery-mobile.png)
*Guest gallery on mobile: masonry photos/live photos, guestbook message cards, uploader filters and featured/live badges (synthetic demo data).*

![Upload queue — 上传队列](assets/screenshots/upload-queue.png)
*Guest upload queue: two concurrent files, per-file progress, processing states and retry (synthetic demo data).*

![Big screen — 大屏轮播](assets/screenshots/big-screen.png)
*Big-screen slideshow: featured photos/live static frames interleaved with guestbook cards, single origin-aware QR corner, progress bar and controls (synthetic demo data).*

![Host admin — 主持人后台](assets/screenshots/host-admin.png)
*Host admin: single origin-aware QR code, create-time metadata-strip status, archive toggle, stats, featured thumbnails, guestbook moderation and ZIP export (synthetic demo data).*

## What works today

- **Frontend SPA** (React 19 + Vite, source in `frontend/`, build output
  tracked in `afterglow/static/` and also rebuilt in the Docker
  multi-stage build):
  - `/admin` — password login, event list with photo/video/message/failed
    counts, latest upload time, upload switch, archived badge, event
    creation with optional passcode and create-only
    “剥离照片 GPS 与设备元数据” switch (default on, not changeable later),
    one origin-aware QR code (current origin + guest path, labelled 公网
    only when its host matches `PUBLIC_BASE_URL`, otherwise 局域网), copy
    link, read-only metadata-strip status, upload toggle, archive/unarchive
    switch, 1:1 thumbnail grid with uploader/time/status, featured star
    toggle, undoable delete, failed retry, localized `failure_code`
    reasons, host-only original downloads, six-cell stats, guestbook
    moderation, and streaming “打包下载” ZIP export by uploader folder.
  - `/e/<event_id>` — passcode gate when needed, one nickname input shared
    by photos and guestbook in the upload area (remembered in localStorage
    under `pa_nickname`), multi-file upload queue (2 concurrent files,
    XHR byte progress, 20-second stall detection, 5 automatic retries with
    1/2/4/8/16s backoff, session re-sync before retry, legacy 4MB session
    resume, single-file retry), own processing placeholder cards that turn
    into photo cards in place, closed-upload message composer with its
    nickname fallback, guestbook composer (1–500 plain text, direct-to-wall),
    masonry gallery with `srcset` (thumb 480w / medium 1280w), live-photo
    badge (“实况”), privacy copy switched by the event `strip_metadata`
    flag, and 3-second opaque `next_since` incremental polling (new photos
    fade in at the top, otherwise floating “有新照片” button).
  - Lightbox — medium first then progressive replacement by `large` (2048),
    directional slide/fade switching with touch-follow threshold, pinch
    zoom 1–4x with pan/double-tap reset, fullscreen button (immersive
    fallback), live-photo auto-play once muted and tap-to-replay, host-only
    original download, close button text “关闭”, landscape overlay layout.
  - `/e/<event_id>/screen` — photos, live static frames and guestbook cards
    only (videos never enter the rotation or priority queue), 6s wall-clock
    deadline timing starting after image `onLoad`, visibility/pageshow/focus
    catch-up (one slide max), pause freezes remaining time, single-photo
    replay, 6s Ken Burns aligned with timing, progress bar sharing the same
    deadline, touch swipe left/next and right/previous with 48px/fast
    threshold, one origin-aware QR code, pause/prev/next/hide/fullscreen/
    return controls, waiting state with QR + return for empty or video-only
    events, locked passcode screen with QR + return.
  - Visual language follows the “余晖” UI direction: dusk ink (#171009),
    amber accent (#e8833a / #f2b25c), paper text, serif headings and
    sans body using local/system font stacks only (no external CDN).
- **API**: contract `/api/v1` (v1.4) covers admin
  login/logout/events/detail/toggle/uploads/delete/restore/retry/feature,
  archive/unarchive, export.zip, guestbook message moderation and stats;
  guest event info/unlock/gallery (descending cursor, opaque `(ready_at,id)`
  `since`/`next_since` incremental, uploader filter, featured_first) and
  messages (direct post with 1–500 validation, 10/min/IP limit, active-only
  read, moderation delete/restore), plus the resumable chunk upload
  protocol (1MB chunks; legacy sessions use their stored chunk_size). Event
  views include `strip_metadata`; counts are active-only (`photo_count`
  includes live, `video_count` excludes live); Upload adds `ready_at`,
  `kind=live`, `large` media key; admin login (5/min), guest unlock
  (10/min) and guest messages (10/min) are rate-limited per
  X-Forwarded-For first hop or peer address with 429 `rate_limited`; chunk
  bodies are bounded before buffering. ZIP exports stream through a bounded
  queue (live includes static original + `_motion` dynamic source). The SPA
  falls back to `index.html` only for non-`/api/`, non-`/media/`,
  non-`/healthz` GET requests while storage-shaped paths stay 404; unknown
  `/api/` paths return unified JSON 404.
- **Media pipeline** (`PIPELINE_VERSION = 2`):
  - Photos: strict default mode keeps the Fussel container allow-list and
    then rebuilds EXIF in `afterglow/metadata.py` to only orientation,
    resolution, colour space, DateTimeOriginal/Digitized and
    Artist/Copyright (GPS, Make/Model/Software/lens/serial/MakerNote and
    exposure removed); JPEG/PNG image data is not re-encoded (APP1/eXIf
    spliced), HEIC is decoded to JPEG q92 and never published as HEIC.
    Per-event `strip_metadata=false` preserves standard EXIF (incl. GPS,
    device, lens, shooting parameters) and XMP/ICC, removing only MakerNote
    and the thumbnail IFD; scaled variants carry the same EXIF with
    Orientation=1 and updated dimensions. Variants: publish (full size),
    large (2048 q82), medium (1280 q80), thumb (480 q80). Missing large
    variants for existing active photos are queued as tasks at startup
    (non-blocking).
  - Videos: ffmpeg transcodes a 720p H.264/AAC preview (rotation applied
    and removed), plus `poster` and `poster_thumb`; strict mode clears
    metadata, preserve mode carries only `creation_time` and `location`;
    posters never carry EXIF/GPS. A failed validation/transcode marks the
    upload `publish_failed`, keeps the original for the host and never
    serves it. Photos keep working when ffmpeg/ffprobe or libx264 is
    missing; video init/complete return 503 `ffmpeg_unavailable` and
    `/healthz` reports `"ffmpeg"` / `"libx264"` flags.
  - Live photos: Android Motion Photo extracts the trailing MP4 from JPEG
    XMP (`GCamera:MotionPhoto` + `MicroVideoOffset`, ftyp-validated;
    failures fall back to a normal photo); iPhone Live Photo pairs same
    stem + creation time within 10 minutes in the same event in either
    arrival order, turning the photo row into `live` and dropping the
    temporary video row while reusing its original MOV as motion source.
    Live variants are static publish/large/medium/thumb + dynamic preview.
  - Resumable chunk uploads use 1MB chunks (`1048576`) with
    chunk-count/length validation based on each session's stored
    chunk_size (legacy 4MB sessions still complete), session status for
    resume, 24h expiry, abort on closing uploads/archiving, oversized
    request bodies rejected before buffering, and a durable SQLite-backed
    task queue with automatic retries (3 attempts) plus host manual retry.
- **Media auth and caching**: variants are served only through
  `GET /media/<event>/<token>/<kind>` with per-request host/event-cookie
  auth; every mismatch returns an identical 404. Variant responses use
  `Cache-Control: private, max-age=3600, must-revalidate`, strong sha256
  ETag and Last-Modified; matching If-None-Match/If-Modified-Since returns
  304 with no body; video/live previews support Range 206.
  `original` (host-only, including `publish_failed`) and `export.zip` keep
  `Cache-Control: private`; deleted media returns 404 with no cache
  headers.
- **Privacy by default**: originals are never statically served; events
  default to strict metadata stripping (GPS and device metadata removed),
  and the create-only per-event switch allows opt-out without adding a
  modify endpoint or warning modal.

## Quick start

Requirements: Linux host with Docker Engine and Compose v2, `git`,
`openssl` (or generate the password with any password manager), and
writable `config/` (SQLite DB + optional `afterglow.env`) and `data/`
(originals, variants, partial chunks) directories. The backup script also
needs either `sqlite3` or `python3` (with the standard library `sqlite3`
module) on the host. The examples use port `8000` and the documentation
LAN address `192.168.1.10`; replace `192.168.1.10` with your server's LAN
IP.

### 1. Get the project and create `.env`

These commands work from any Linux shell:

```bash
git clone https://github.com/Zangle-0/afterglow.git
cd afterglow
mkdir -p config data
cat > .env <<EOF
ADMIN_PASSWORD=$(openssl rand -hex 24)
LAN_BASE_URL=http://192.168.1.10:8000
PUBLIC_BASE_URL=
PORT=8000
AFTERGLOW_UID=$(id -u)
AFTERGLOW_GID=$(id -g)
EOF
chmod 600 .env
```

- `ADMIN_PASSWORD` is generated randomly above; keep `.env` private.
- `LAN_BASE_URL` is what on-site QR codes point to. Replace
  `192.168.1.10` with the host's LAN address if different.
- `PUBLIC_BASE_URL` stays empty for LAN-only mode; set it to your
  HTTPS public URL when using a reverse proxy (see below).
- `AFTERGLOW_UID` / `AFTERGLOW_GID` make the container run as your host
  user so `./config` and `./data` are writable without `sudo` (defaults
  to `10001`).

### 2. Start the service — choose one path

**Option A — Docker Hub image (recommended, no local build):**

```bash
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d
```

**Option B — build locally from source:**

```bash
docker compose up -d --build
```

Verify the running container and health endpoint:

```bash
docker compose -f docker-compose.hub.yml ps
curl -fsS http://127.0.0.1:8000/healthz
```

For Option B, replace the `ps` command with `docker compose ps`; the
health URL is the same. A healthy response is:

```json
{"status":"ok","ffmpeg":true,"libx264":true}
```

Open `http://<your-host>:8000/admin` in a browser, log in with
`ADMIN_PASSWORD` from `.env`, create an event, and show the QR code.
Guests open `/e/<event_id>` (the QR target); the big screen is
`/e/<event_id>/screen`. Data persists in `./config` (SQLite database and
optional `afterglow.env` config file, env vars take precedence) and
`./data` (uploads/variants/chunks) on the host.

To pin a release instead of `latest`, add `AFTERGLOW_TAG=0.10.0`
to `.env`; the release workflow publishes version and `latest` tags.

## Reverse proxy (HTTPS)

Terminate TLS at a reverse proxy and forward only the application port.
Set `PUBLIC_BASE_URL=https://afterglow.example.com` in `.env` (no
trailing slash) and restart with `docker compose -f
docker-compose.hub.yml up -d` (or `docker compose up -d` for a local
build). `LAN_BASE_URL` can remain the LAN HTTP address.

**Caddy** (`Caddyfile`; automatic HTTPS and proxy headers):

```caddyfile
afterglow.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

**Nginx** (`/etc/nginx/conf.d/afterglow.conf`; certificates from your
ACME client):

```nginx
server {
    listen 443 ssl http2;
    server_name afterglow.example.com;

    ssl_certificate     /etc/letsencrypt/live/afterglow.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/afterglow.example.com/privkey.pem;

    client_max_body_size 16m;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_request_buffering off;
        proxy_buffering off;
    }
}
```

**`X-Forwarded-For` and rate limiting:** the app's per-IP limits
(admin login 5/min, guest unlock 10/min, guest messages 10/min) use the
first comma-separated `X-Forwarded-For` hop when it is a valid IP,
otherwise the TCP peer address. That is only trustworthy when the proxy
overwrites/passes the header and the application port is **not**
directly reachable from the public internet. Keep port 8000 closed at
the firewall (or bind it to loopback / let the proxy be the only public
entry). If another CDN/proxy sits in front of Nginx, configure trusted
real-IP handling so the first hop is the true client. The app itself
does not terminate TLS; HTTPS is terminated by the proxy.

## Backup and restore

The two directories are the complete self-hosted state:

- `config/afterglow.db` — SQLite database (events, uploads, variants,
  tasks, sessions, messages).
- `config/afterglow.env` — optional `KEY=VALUE` config file; environment
  variables take precedence. Missing file is skipped.
- `data/events/<event_id>/uploads/<uploader>/...` — original uploaded
  files (host-only download), plus live motion sources (`*_motion.*`).
- `data/events/<event_id>/published/<upload_id>/...` — published
  variants (`publish`/`large`/`medium`/`thumb`; video `preview`/`poster`/
  `poster_thumb`; live static four + `preview`).
- `data/events/<event_id>/partial/<session_id>/...` — unfinished chunks.

Legacy compatibility: only setting `DATA_DIR` keeps the old single-dir
layout (database and uploads together, no migration). On a new layout
startup, if `UPLOAD_DIR/afterglow.db` exists while `CONFIG_DIR/afterglow.db`
does not, the database (plus `-wal`/`-shm`) is moved into `CONFIG_DIR`
automatically and the log prints both paths; originals stay in place. If
both databases exist, startup refuses with both paths in the error and
overwrites neither file.

### Online backup (recommended; service stays up)

Run this from the project directory:

```bash
bash scripts/backup.sh ./config ./data ./backups
```

The script is read-only on the sources and does not stop the service. It
takes a consistent SQLite online backup (`sqlite3 .backup`, with a
Python stdlib fallback), copies config files (`afterglow.env` etc.),
originals and published variants, and writes a timestamped archive plus a
SHA-256 checksum:

```text
backups/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz
backups/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz.sha256
```

Each new archive contains `layout.txt` (layout manifest), `config/` and
`data/` at its root. Keep both archive and checksum; copy them off the
host regularly. For an old single-dir (`DATA_DIR`-only) deployment you
can still run `bash scripts/backup.sh ./data ./backups`; the archive has
`layout=single-dir` with `config/afterglow.db` and `data/events/...`.

### Restore

Stop the container, verify the checksum, replace both directories and
start again (split layout):

```bash
docker compose -f docker-compose.hub.yml stop afterglow
BACKUP=$(ls -1t backups/afterglow-backup-*.tar.gz | head -n 1)
(cd backups && sha256sum -c "$(basename "$BACKUP").sha256")
rm -rf config data && mkdir -p config data
tar -xzf "$BACKUP" -C .
docker compose -f docker-compose.hub.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

After restore, verify `/healthz` returns `status: ok` with
`ffmpeg`/`libx264` true, then log in at `/admin` and confirm events,
photos, videos, messages and ZIP export are present. For a local-build
deployment replace `docker compose -f docker-compose.hub.yml` with
`docker compose` in those commands.

**Old single-dir layout restore:** stop the container, then for a
pre-T6 backup whose archive has `afterglow.db` and `events/` at its root,
extract into `data/` (the old DATA_DIR root); for a v0.10 backup with
`layout=single-dir`, merge `config/` and `data/` into the same `data/`
directory:

```bash
docker compose -f docker-compose.hub.yml stop afterglow
BACKUP=$(ls -1t backups/afterglow-backup-*.tar.gz | head -n 1)
(cd backups && sha256sum -c "$(basename "$BACKUP").sha256")
rm -rf data && mkdir -p data
# pre-T6 single-dir archive (afterglow.db + events/ at root):
tar -xzf "$BACKUP" -C data
# OR v0.10 archive with layout=single-dir:
# TMP=$(mktemp -d); tar -xzf "$BACKUP" -C "$TMP"
# cp -a "$TMP/config/." data/; cp -a "$TMP/data/." data/
docker compose -f docker-compose.hub.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

For a legacy single-dir container override, set `DATA_DIR=/app/data` and
keep only the `./data:/app/data` mount (the new default Compose uses
`CONFIG_DIR=/app/config` + `UPLOAD_DIR=/app/data`).

### Migrate to another machine

1. Run the backup command on the old host.
2. On the new host, prepare the project and `.env` as in Quick start
   step 1 (clone, `cd afterglow`, `mkdir -p config data`, create `.env`).
   Edit `.env` for the new machine: set `ADMIN_PASSWORD`, `LAN_BASE_URL`
   to its LAN address, `PUBLIC_BASE_URL` to its public URL if
   reverse-proxied, and adjust `PORT`/`AFTERGLOW_UID`/`AFTERGLOW_GID`
   as needed. Do not start the service yet.
3. Copy `backups/afterglow-backup-*.tar.gz` and its matching `.sha256`
   to the same `backups/` directory in the project folder on the new
   host.
4. Verify the newest archive and extract both `config/` and `data/` into
   the project directory (still without starting the service):

   ```bash
   BACKUP=$(ls -1t backups/afterglow-backup-*.tar.gz | head -n 1)
   (cd backups && sha256sum -c "$(basename "$BACKUP").sha256")
   rm -rf config data && mkdir -p config data
   tar -xzf "$BACKUP" -C .
   ```

5. Start the service (`docker compose -f docker-compose.hub.yml up -d`
   or `docker compose up -d`), check `/healthz` returns `status: ok`
   with `ffmpeg`/`libx264` true, and verify an event, photo and message
   are intact in `/admin`.

## Upgrade and rollback

Back up first, then pull the new release:

```bash
bash scripts/backup.sh ./config ./data ./backups
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

The database migrates in place at startup and is idempotent: only new
tables/columns are added; existing rows and files are preserved. The
schema evolution is additive only (no automatic down-migration):

- T2a added `uploads.sha256/status/media_token/width/height/taken_at/pipeline_version` and `variants`.
- T2b added `uploads.kind/duration_s/video_codec/task_state`, `tasks`, `upload_sessions`.
- T4 added `events.archived`, `uploads.featured`, `messages`.
- T6 added `events.strip_metadata` (existing events default 1) and
  `uploads.ready_at` (existing active rows backfilled to `created_at`) /
  `motion_path`; missing `large` variants are queued as background tasks
  on startup. Old single-dir `DATA_DIR` volumes upgrade to the two-dir
  layout automatically on first start (DB moves to `config/`, originals
  stay in `data/`).

Rollback to an earlier image tag by pinning it in `.env` and recreating
the container:

```bash
# Example: pin the previous release tag, then pull/up
sed -i 's/^AFTERGLOW_TAG=.*/AFTERGLOW_TAG=0.10.0/' .env
docker compose -f docker-compose.hub.yml pull
docker compose -f docker-compose.hub.yml up -d
```

If `AFTERGLOW_TAG` is not in `.env`, append it (`AFTERGLOW_TAG=0.10.0`).
An older image does not understand T4/T6 data (messages/archive/featured,
strip_metadata/ready_at/live/motion_path); downgrades are not
schema-compatible in the reverse direction. If the previous image cannot
run against the newer database, restore the pre-upgrade backup with the
restore steps above. Always keep the backup made before upgrading.

## Troubleshooting

- **Check health and media tools:**

  ```bash
  curl -fsS http://127.0.0.1:8000/healthz
  ```

  `ffmpeg` is `true` only when `ffmpeg`, `ffprobe` and libx264 are all
  available; `libx264` isolates the encoder. If either is `false`, photo
  uploads still work, video init/complete returns `503
  ffmpeg_unavailable`, and the UI shows a video-degraded banner. Install
  ffmpeg with libx264 in the image or use the supplied Docker image.

- **Data volume permissions:** the container runs as
  `AFTERGLOW_UID:AFTERGLOW_GID` (default `10001:10001`). If uploads or
  startup fail with permission errors, make both `./config` and `./data`
  owned by that uid/gid, or set `AFTERGLOW_UID`/`AFTERGLOW_GID` in `.env`
  to `id -u`/`id -g` of the host owner and recreate the container. On NAS
  boxes with ACL-based storage, ensure the same uid/gid has write
  permission on both mounted directories.

- **Port already in use:** check with `ss -ltnp | grep ':8000'`,
  change `PORT` in `.env` (host port), and recreate with `docker compose
  -f docker-compose.hub.yml up -d` (or `docker compose up -d`).

- **Upload failed:** the host admin page shows a localized reason from
  the upload's `failure_code` (`image_decode_failed`,
  `image_processing_failed`, `video_transcode_failed`,
  `video_poster_failed`, `validation_failed`, `storage_unavailable`,
  `unknown`); use Retry or Download original in the admin grid. Inspect
  logs:

  ```bash
  docker compose -f docker-compose.hub.yml logs -f --tail=200 afterglow
  ```

  For a local build use `docker compose logs -f --tail=200 afterglow`.

- **ffmpeg/video errors in logs:** look for `ffmpeg`, `libx264` or
  `ffmpeg_unavailable`; photos do not depend on ffmpeg.

- **Reverse proxy returns 404 or wrong links:** confirm
  `PUBLIC_BASE_URL`/`LAN_BASE_URL` in `.env`, restart the container, and
  confirm the proxy forwards `Host` and `X-Forwarded-For`.

## Configuration

| Variable | Required | Meaning |
| --- | --- | --- |
| `ADMIN_PASSWORD` | yes | Host admin password (single shared secret; generate random). |
| `LAN_BASE_URL` | no | LAN base URL for the on-site QR (no trailing slash). Falls back to the request Host. |
| `PUBLIC_BASE_URL` | no | Public HTTPS base URL; when the current origin's host matches it, the QR code is labelled 公网, otherwise 局域网. |
| `PORT` | no | Host listen port in Compose (default `8000`). |
| `MAX_UPLOAD_MB` | no | Per-photo upload limit in MB (default `25`). |
| `MAX_VIDEO_MB` | no | Per-video upload limit in MB (default `500`); duration is uncapped. |
| `CONFIG_DIR` | no | Config root (default `./config`, `/app/config` in Docker): SQLite DB + optional `afterglow.env`. |
| `UPLOAD_DIR` | no | Uploads root (default `./data`, `/app/data` in Docker): originals, variants, partial chunks. |
| `DATA_DIR` | no | Legacy single-dir override: if set alone, config and upload both use this directory (old layout, no migration). |
| `AFTERGLOW_UID` | no | Host uid the container runs as (default `10001`; set to `$(id -u)` in Quick start). |
| `AFTERGLOW_GID` | no | Host gid the container runs as (default `10001`). |
| `AFTERGLOW_IMAGE` | no | Docker Hub image repository override (default `docker.io/zangle/afterglow`). |
| `AFTERGLOW_TAG` | no | Image tag for the Hub Compose file (default `latest`; pin e.g. `0.10.0`). |

## Deployment verification

- **Multi-stage Docker image**: the T5 v0.9.0 image was built on the NAS
  Docker host with `docker buildx build --platform linux/amd64 --load`;
  the injected OCI labels (`version=0.9.0`, title, licenses, source)
  were inspected, and the image was started in an isolated container on
  a loopback port with `/healthz` returning
  `{"status":"ok","ffmpeg":true,"libx264":true}`. The same Dockerfile
  multi-stage Node + Python/ffmpeg build also passed Compose healthcheck
  and LAN upload smoke flows on that host during the T3/T4 deployment;
  the release workflow rebuilds the same Dockerfile. T6 changes the
  Compose volumes/env to the two-directory layout and the application
  code; NAS rolling verification of the v0.10.0 image is recorded by the
  T6 review/deployment run.
- **arm64**: the v0.10.0 Docker Hub image is published as a multi-arch
  manifest (linux/amd64 + linux/arm64); the arm64 image was built and
  pushed and its manifest inspected, and the amd64 image passed an
  anonymous pull + container smoke test. Running the arm64 image
  (device or emulation) is still a pending verification item. The
  GitHub Actions release workflow rebuilds the same multi-arch manifest
  with `docker/setup-qemu-action` + `docker/build-push-action`.
- The development host has no Docker daemon, so local verification
  covers the Python test suite, Vite build/static consistency, the
  Quick-start environment/commands, backup/restore rehearsal and the
  privacy guard.

## Known limitations (by design)

- **HDR videos** (HLG/PQ) transcoded to SDR preview may look washed out
  in v0.10.0; tone mapping is not implemented.
- **Live photos** support Android Motion Photo (trailing MP4 with XMP
  marker) and same-stem/10-minute HEIC/JPEG+MOV pairing; real iPhone
  field-sample verification remains a device-smoke item.
- **Single shared admin password**: the admin surface should stay on
  the LAN or behind a reverse proxy/TLS; there are no per-user accounts.
- **Rate limits are in-memory per container process** (admin login
  5/min, unlock 10/min, guest messages 10/min). They are best-effort
  abuse protection for a single-container deployment, not a distributed
  quota across replicas; use the reverse proxy/firewall for public entry.
- **Distribution is Docker (Docker Hub/GHCR) + Compose only** (no
  PyPI/npm packages); ZIP export is one archive stream (no split
  volumes), and backups are manual/scripted (no built-in scheduler).

## Development

Requires Python 3.12+, Node 20+, `ffmpeg`/`ffprobe` on `PATH` (with
libx264), and the editable install so the vendored Fussel privacy
package is importable.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[test]"
(cd frontend && npm ci && npm run build)
ADMIN_PASSWORD=dev-password uvicorn afterglow.main:app --reload
```

In another terminal run the test suite and privacy check:

```bash
. .venv/bin/activate
pytest -q
bash scripts/privacy_guard.sh
```

`afterglow/static/` is tracked so a clean checkout serves the SPA and
runs tests immediately. After changing anything under `frontend/src/`,
run `(cd frontend && npm ci && npm run build)` and commit the updated
`afterglow/static/`; CI rebuilds the frontend and fails if the tracked
output differs from the fresh build. The frontend calls only relative
`/api/v1` and API-returned `/media` URLs and generates QR codes locally
(no external CDN or online QR service). Contract details live in
`docs/2026-12-16-接口契约.md` (v1.4).

## License

Apache-2.0 for this project's own code (see `LICENSE`). Portions
derived from [Fussel](https://github.com/cbenning/fussel) remain
under the MIT License (see `LICENSE-MIT` and `NOTICE`); the Fussel
privacy package is vendored under `third-party/fussel/` — see
`third-party/fussel/UPSTREAM.md` for the pinned commit and mapping.
