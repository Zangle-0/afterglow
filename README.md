# 追忆 Afterglow

Self-hosted QR photo collection and live wall for gatherings: the host
creates an event and shows a QR code, guests scan it and upload photos
and videos from their own phones — no account, no app install. Photos
land on your own server, organized per event and per guest, and appear
on the gallery and big screen after metadata-safe processing.

> *Afterglow — everyone's photos, one shared memory.*

## Status: v0.9.0 — T5 release ready (Docker + GHCR, guestbook wall, archive, featured, ZIP and stats)

The chain runs end to end: **create event → show LAN/public QR →
resumable chunk upload → background processing → metadata-stripped
gallery → big-screen slideshow**, with a guestbook wall, event archive,
featured uploads, streaming ZIP export, host moderation and original
downloads in a React 19 + Vite single-page frontend served by FastAPI.

The multi-stage Docker image (Node frontend build + Python runtime with
ffmpeg) is verified on the NAS deployment environment; see
[Deployment verification](#deployment-verification) for the exact
verification scope and architecture notes. Release distribution is
Docker images via GHCR plus the compose files in this repository (no
PyPI or npm packages).

## Screenshots

The four screenshots below are populated by the release capture step
with synthetic demo data (no real guests or personal photos).

![Guest gallery on mobile — 宾客画廊（手机宽）](docs/assets/screenshots/guest-gallery-mobile.png)
*Guest gallery on mobile: masonry photos/videos, guestbook message cards, uploader filters and featured badge (synthetic demo data).*

![Upload queue — 上传队列](docs/assets/screenshots/upload-queue.png)
*Guest upload queue: two concurrent files, per-file progress, processing states and retry (synthetic demo data).*

![Big screen — 大屏轮播](docs/assets/screenshots/big-screen.png)
*Big-screen slideshow: featured photos/videos interleaved with guestbook cards, QR corner and controls (synthetic demo data).*

![Host admin — 主持人后台](docs/assets/screenshots/host-admin.png)
*Host admin: QR codes, archive toggle, stats, featured thumbnails, guestbook moderation and ZIP export (synthetic demo data).*

## What works today

- **Frontend SPA** (React 19 + Vite, source in `frontend/`, build output
  tracked in `afterglow/static/` and also rebuilt in the Docker
  multi-stage build):
  - `/admin` — password login, event list with photo/video/message/failed
    counts, latest upload time, upload switch, archived badge, event
    creation (optional passcode), LAN/public QR codes (public explicitly
    marked unconfigured when `PUBLIC_BASE_URL` is empty), copy links,
    upload toggle, archive/unarchive switch (archived events show a badge
    and disable upload actions), 1:1 thumbnail grid with uploader/time/status,
    featured star toggle, undoable delete, failed retry, localized
    `failure_code` reasons, host-only original downloads, six-cell stats
    (uploaders/photos/videos/failed/storage/messages), guestbook moderation
    (status filter all/active/deleted, delete/undo/restore), and streaming
    “打包下载” ZIP export by uploader folder.
  - `/e/<event_id>` — passcode gate when needed, shared nickname
    remembered in the browser, multi-file upload queue (2 concurrent
    files, per-file progress and waiting/uploading/processing/done/failed
    states, 3 automatic chunk retries with backoff, localStorage resume,
    single-file retry), closed-upload/event-ended notice, guestbook
    composer (1–500 plain text, direct-to-wall) with messages mixed into
    the gallery timeline (created_at desc, featured uploads pinned first),
    masonry gallery (medium for photos, poster_thumb + play badge for
    videos, 5-minute recent badge, featured badge), server-side `uploader`
    filter/search and “只看精选” filter, lightbox (publish for photos,
    preview video playback, keyboard/swipe navigation, host-only original
    download) and 3-second `gallery?since=` / `messages?since=` polling:
    new photos fade in at the top when near the top, otherwise a floating
    “有新照片” button merges them without resetting scroll position.
  - `/e/<event_id>/screen` — full-screen mixed photo/video slideshow
    (6s photo Ken Burns, video to end or 30s max, 1.1s crossfade), featured
    uploads first, a paper-quoted guestbook message card every 3 upload
    slides (new messages join the priority queue via since), new uploads
    jump the queue with a “新照片” badge, persistent LAN/public QR codes,
    pause / previous / next / hide-UI / fullscreen controls, waiting screen
    with QRs when empty, locked passcode screen with QR unlock hint,
    bounded DOM for long runs and automatic polling recovery after
    network loss.
  - Visual language follows the “余晖” UI direction: dusk ink (#171009),
    amber accent (#e8833a / #f2b25c), paper text, serif headings and
    sans body using local/system font stacks only (no external CDN).
- **API**: contract `/api/v1` (v1.3) covers admin
  login/logout/events/detail/toggle/uploads/delete/restore/retry/feature,
  archive/unarchive, export.zip, guestbook message moderation and stats;
  guest event info/unlock/gallery (descending cursor, since incremental,
  uploader filter, featured_first) and messages (direct post with 1–500
  validation, 10/min/IP limit, active-only read, moderation delete/restore),
  plus the resumable chunk upload protocol. Event counts are active-only
  (`photo_count`/`video_count`/`upload_count`, `failed_count`,
  `last_upload_at` excluding deleted); Event adds `archived`,
  `message_count` and host detail `storage_bytes`/`uploader_count`; Upload
  adds `featured`; host uploads expose sanitized `failure_code` and
  host-only original links. Admin login (5/min), guest unlock (10/min) and
  guest messages (10/min) are rate-limited per X-Forwarded-For first hop
  or peer address with 429 `rate_limited`; chunk bodies are bounded before
  buffering. ZIP exports stream through a bounded queue (no whole-archive
  buffering). The SPA falls back to `index.html` only for non-`/api/`,
  non-`/media/`, non-`/healthz` GET requests while storage-shaped paths
  stay 404; unknown `/api/` paths return unified JSON 404.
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
    resume, 24h expiry, abort on closing uploads/archiving, oversized
    request bodies rejected before buffering (Content-Length pre-check),
    and a durable SQLite-backed task queue with automatic retries (3
    attempts) plus host manual retry. Pipeline failures store one of the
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

## Quick start

Requirements: Linux host with Docker Engine and Compose v2, `git`,
`openssl` (or generate the password with any password manager), and a
writable `data/` directory. The backup script also needs either
`sqlite3` or `python3` (with the standard library `sqlite3` module) on
the host. The examples use port `8000` and the documentation LAN
address `192.168.1.10`; replace `192.168.1.10` with your server's LAN
IP.

### 1. Get the project and create `.env`

These commands work from any Linux shell:

```bash
git clone https://github.com/Zangle-0/afterglow.git
cd afterglow
mkdir -p data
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
  user so `./data` is writable without `sudo` (defaults to `10001`).

### 2. Start the service — choose one path

**Option A — GHCR image (recommended, no local build):**

```bash
docker compose -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.ghcr.yml up -d
```

**Option B — build locally from source:**

```bash
docker compose up -d --build
```

Verify the running container and health endpoint:

```bash
docker compose -f docker-compose.ghcr.yml ps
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
`/e/<event_id>/screen`. Data persists in `./data` on the host.

To pin a GHCR release instead of `latest`, add `AFTERGLOW_TAG=0.9.0`
to `.env`; the release workflow publishes version and `latest` tags.

## Reverse proxy (HTTPS)

Terminate TLS at a reverse proxy and forward only the application port.
Set `PUBLIC_BASE_URL=https://afterglow.example.com` in `.env` (no
trailing slash) and restart with `docker compose -f
docker-compose.ghcr.yml up -d` (or `docker compose up -d` for a local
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

The data directory is the complete self-hosted state:

- `data/afterglow.db` — SQLite database (events, uploads, variants,
  tasks, sessions, messages).
- `data/events/<event_id>/uploads/<uploader>/...` — original uploaded
  files (host-only download).
- `data/events/<event_id>/published/<upload_id>/...` — published
  variants (`publish`/`medium`/`thumb`, video `preview`/`poster`/`poster_thumb`).

### Online backup (recommended; service stays up)

Run this from the project directory:

```bash
bash scripts/backup.sh ./data ./backups
```

The script is read-only on `./data` and does not stop the service. It
takes a consistent SQLite online backup (`sqlite3 .backup`, with a
Python stdlib fallback), copies originals and published variants, and
writes a timestamped archive plus a SHA-256 checksum:

```text
backups/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz
backups/afterglow-backup-YYYYMMDD-HHMMSS.tar.gz.sha256
```

Each archive contains `afterglow.db` and `events/` at its root. Keep
both the archive and checksum file; copy them off the host regularly.

### Restore

Stop the container, verify the checksum, replace `data/` and start again:

```bash
docker compose -f docker-compose.ghcr.yml stop afterglow
BACKUP=$(ls -1t backups/afterglow-backup-*.tar.gz | head -n 1)
(cd backups && sha256sum -c "$(basename "$BACKUP").sha256")
rm -rf data && mkdir -p data
tar -xzf "$BACKUP" -C data
docker compose -f docker-compose.ghcr.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

After restore, verify that `/healthz` returns `status: ok` with
`ffmpeg`/`libx264` true, then log in at `/admin` and confirm the events,
photos, videos, messages and ZIP export are present. For a local-build
deployment replace `docker compose -f docker-compose.ghcr.yml` with
`docker compose` in those commands.

### Migrate to another machine

1. Run the backup command on the old host.
2. On the new host, prepare the project and `.env` as in Quick start
   step 1 (clone, `cd afterglow`, `mkdir -p data`, create `.env`). Edit
   `.env` for the new machine: set `ADMIN_PASSWORD`, `LAN_BASE_URL` to
   its LAN address, `PUBLIC_BASE_URL` to its public URL if
   reverse-proxied, and adjust `PORT`/`AFTERGLOW_UID`/`AFTERGLOW_GID`
   as needed. Do not start the service yet.
3. Copy `backups/afterglow-backup-*.tar.gz` and its matching `.sha256`
   to the same `backups/` directory in the project folder on the new
   host.
4. Verify the newest archive and extract it into fresh `data/` (still
   without starting the service):

   ```bash
   BACKUP=$(ls -1t backups/afterglow-backup-*.tar.gz | head -n 1)
   (cd backups && sha256sum -c "$(basename "$BACKUP").sha256")
   rm -rf data && mkdir -p data
   tar -xzf "$BACKUP" -C data
   ```

5. Start the service (`docker compose -f docker-compose.ghcr.yml up -d`
   or `docker compose up -d`), check `/healthz` returns `status: ok`
   with `ffmpeg`/`libx264` true, and verify an event, photo and message
   are intact in `/admin`.

## Upgrade and rollback

Back up first, then pull the new release:

```bash
bash scripts/backup.sh ./data ./backups
docker compose -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.ghcr.yml up -d
curl -fsS http://127.0.0.1:8000/healthz
```

The database migrates in place at startup and is idempotent: only new
tables/columns are added; existing rows and files are preserved. The
schema evolution is additive only (no automatic down-migration):

- T2a added `uploads.sha256/status/media_token/width/height/taken_at/pipeline_version` and `variants`.
- T2b added `uploads.kind/duration_s/video_codec/task_state`, `tasks`, `upload_sessions`.
- T4 added `events.archived`, `uploads.featured`, `messages`.

Rollback to an earlier image tag by pinning it in `.env` and recreating
the container:

```bash
# Example: pin the previous release tag, then pull/up
sed -i 's/^AFTERGLOW_TAG=.*/AFTERGLOW_TAG=0.9.0/' .env
docker compose -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.ghcr.yml up -d
```

If `AFTERGLOW_TAG` is not in `.env`, append it (`AFTERGLOW_TAG=0.9.0`).
An older image can read the legacy columns but does not understand T4
data (messages/archive/featured); downgrades are not schema-compatible
in the reverse direction. If the previous image cannot run against the
newer database, restore the pre-upgrade backup with the restore steps
above. Always keep the backup made before upgrading.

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
  `AFTERGLOW_UID:AFTERGLOW_GID` (default `10001:10001`). If uploads fail
  with permission errors, make `./data` owned by that uid/gid, or set
  `AFTERGLOW_UID`/`AFTERGLOW_GID` in `.env` to `id -u`/`id -g` of the
  host owner and recreate the container. On NAS boxes with ACL-based
  storage, ensure the same uid/gid has write permission on the mounted
  directory.

- **Port already in use:** check with `ss -ltnp | grep ':8000'`,
  change `PORT` in `.env` (host port), and recreate with `docker compose
  -f docker-compose.ghcr.yml up -d` (or `docker compose up -d`).

- **Upload failed:** the host admin page shows a localized reason from
  the upload's `failure_code` (`image_decode_failed`,
  `image_processing_failed`, `video_transcode_failed`,
  `video_poster_failed`, `validation_failed`, `storage_unavailable`,
  `unknown`); use Retry or Download original in the admin grid. Inspect
  logs:

  ```bash
  docker compose -f docker-compose.ghcr.yml logs -f --tail=200 afterglow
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
| `PUBLIC_BASE_URL` | no | Public HTTPS base URL for the second QR; when set, both QR codes are shown. |
| `PORT` | no | Host listen port in Compose (default `8000`). |
| `MAX_UPLOAD_MB` | no | Per-photo upload limit in MB (default `25`). |
| `MAX_VIDEO_MB` | no | Per-video upload limit in MB (default `500`); duration is uncapped. |
| `DATA_DIR` | no | Data directory inside the app (default `data`, `/app/data` in Docker). |
| `AFTERGLOW_UID` | no | Host uid the container runs as (default `10001`; set to `$(id -u)` in Quick start). |
| `AFTERGLOW_GID` | no | Host gid the container runs as (default `10001`). |
| `AFTERGLOW_IMAGE` | no | GHCR image repository override (default `ghcr.io/zangle-0/afterglow`). |
| `AFTERGLOW_TAG` | no | Image tag for GHCR Compose (default `latest`; pin e.g. `0.9.0`). |

## Deployment verification

- **Multi-stage Docker image**: the T5 v0.9.0 image was built on the NAS
  Docker host with `docker buildx build --platform linux/amd64 --load`;
  the injected OCI labels (`version=0.9.0`, title, licenses, source)
  were inspected, and the image was started in an isolated container on
  a loopback port with `/healthz` returning
  `{"status":"ok","ffmpeg":true,"libx264":true}`. The same Dockerfile
  multi-stage Node + Python/ffmpeg build also passed Compose healthcheck
  and LAN upload smoke flows on that host during the T3/T4 deployment;
  the release workflow rebuilds the same Dockerfile.
- **arm64**: built by the GitHub Actions release workflow with
  `docker/setup-qemu-action` + `docker/build-push-action`; local QEMU
  build was not verified on the Windows development host. Treat arm64
  as **CI-built, not locally verified** until the first release
  workflow run completes. The release workflow publishes a multi-arch
  manifest (linux/amd64 + linux/arm64).
- The development host has no Docker daemon, so local verification
  covers the Python test suite, Vite build/static consistency, the
  Quick-start environment/commands, backup/restore rehearsal and the
  privacy guard.

## Known limitations (by design)

- **HDR videos** (HLG/PQ) transcoded to SDR preview may look washed out
  in v0.9.0; tone mapping is not implemented.
- **Live Photo MOV pairing** is not handled yet.
- **Single shared admin password**: the admin surface should stay on
  the LAN or behind a reverse proxy/TLS; there are no per-user accounts.
- **Rate limits are in-memory per container process** (admin login
  5/min, unlock 10/min, guest messages 10/min). They are best-effort
  abuse protection for a single-container deployment, not a distributed
  quota across replicas; use the reverse proxy/firewall for public entry.
- **Distribution is Docker/GHCR + Compose only** (no PyPI/npm
  packages); ZIP export is one archive stream (no split volumes), and
  backups are manual/scripted (no built-in scheduler).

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
`docs/2026-12-16-接口契约.md` (v1.3).

## License

Apache-2.0 for this project's own code (see `LICENSE`). Portions
derived from [Fussel](https://github.com/cbenning/fussel) remain
under the MIT License (see `LICENSE-MIT` and `NOTICE`); the Fussel
privacy package is vendored under `third-party/fussel/` — see
`third-party/fussel/UPSTREAM.md` for the pinned commit and mapping.
