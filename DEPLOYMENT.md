# Afterglow deployment guide

English | [简体中文](DEPLOYMENT.zh-CN.md)

Operational details for running Afterglow: reverse proxy, backup and
restore, upgrade and rollback, troubleshooting, configuration reference
and deployment verification scope. For the quick start, see
[README.md](README.md).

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
(admin login 5/min, guest unlock 10/min, guest messages 10/min) only
trust the first comma-separated `X-Forwarded-For` hop when the TCP peer
address is inside `TRUSTED_PROXY_CIDRS` (comma-separated CIDR list,
empty by default = never trust forwarding headers). Set it to your
reverse proxy's address/network, for example `TRUSTED_PROXY_CIDRS=127.0.0.1/32`
when a Lucky (or other) proxy runs on the same host (use the actual
proxy IP/CIDR in your topology). The proxy must overwrite
`X-Forwarded-For` with the client address instead of appending a
client-supplied header; direct LAN deployments should leave the
variable empty. Keep port 8000 closed to untrusted networks. If another
CDN/proxy sits in front of Nginx, configure trusted real-IP handling so
the first hop is the true client. The app itself does not terminate TLS;
HTTPS is terminated by the proxy.

## Backup and restore

The two directories are the complete self-hosted state:

- `config/afterglow.db` — SQLite database (events, uploads, variants,
  tasks, sessions, messages).
- `config/afterglow.env` — optional `KEY=VALUE` config file; environment
  variables take precedence. Missing file is skipped.
- `data/<YYYY-MM-DD>-<event name>/` — v2 event directory
  (name cleaned, collisions get `-2`, `-3`). Contains:
  - `.event.json` — layout version/event manifest (no passcode or secrets);
  - `<original files>` — originals flat in the event root, keeping the
    guest's filename (duplicates get `-2`, `-3`); live motion source is
    `<original stem>_motion.mp4` beside it;
  - `.published/<upload_id>/...` — published variants (`publish`/`large`/
    `medium`/`thumb`; video `preview`/`poster`/`poster_thumb`; live static
    four + `preview`). **`.published` is a regenerable cache and may be
    deleted**; startup sweep rebuilds it from originals;
  - `.partial/<session_id>/...` — unfinished chunks.
  - `.legacy/...` — only created when legacy-layout migration finds files not
    referenced by the database (same relative paths as under the old event
    directory); ignored by media serving, sweep, and ZIP export, and safe to
    delete manually after review.
- Legacy `data/events/<event_id>/...` layouts are migrated automatically
  at startup (originals become flat/renamed, `published` → `.published`,
  `partial` → `.partial`); `.event.json` marks a completed event migration.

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

**Cookie upgrade note:** cookies changed to signed v2 cookies with an
expiry. Old v1 cookies are rejected after upgrading, so the host signs
in at `/admin` once again and guests unlock passcode events once again.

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
  `AFTERGLOW_UID:AFTERGLOW_GID` (the provided Compose files default to `1000:1000`; the image's built-in user is `10001` when no `user:` mapping is set). If uploads or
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
| `TRUSTED_PROXY_CIDRS` | no | Comma-separated CIDRs whose TCP peer may supply `X-Forwarded-For` for rate limiting (empty = never trust; e.g. `127.0.0.1/32` for a same-host Lucky proxy). |
| `ADMIN_SESSION_DAYS` | no | Lifetime of admin and guest-event cookies in days (default `30`). |
| `COOKIE_SECURE` | no | `auto` (default: Secure when `PUBLIC_BASE_URL` is HTTPS), `true`, or `false` for admin and event cookies. |
| `MAX_OPEN_SESSIONS_PER_EVENT` | no | Maximum simultaneous unfinished upload sessions per event (default `32`). |
| `MAX_INFLIGHT_MB_PER_EVENT` | no | Maximum declared in-flight upload size per event in MB (default `2048`). |
| `PORT` | no | Host listen port in Compose (default `8000`). Invalid numeric values, out-of-range values, or `MAX_VIDEO_MB < MAX_UPLOAD_MB` fail startup with the variable name and value. |
| `MAX_UPLOAD_MB` | no | Per-photo upload limit in MB (default `25`). |
| `MAX_VIDEO_MB` | no | Per-video upload limit in MB (default `500`); duration is uncapped. |
| `CONFIG_DIR` | no | Config root (default `./config`, `/app/config` in Docker): SQLite DB + optional `afterglow.env`. |
| `UPLOAD_DIR` | no | Uploads root (default `./data`, `/app/data` in Docker): originals, variants, partial chunks. |
| `DATA_DIR` | no | Legacy single-dir override: if set alone, config and upload both use this directory (old layout, no migration). |
| `AFTERGLOW_UID` | no | Host uid the container runs as (Compose default `1000`; set to `$(id -u)` in Quick start). |
| `AFTERGLOW_GID` | no | Host gid the container runs as (Compose default `1000`). |
| `AFTERGLOW_IMAGE` | no | Docker Hub image repository override (default `docker.io/zangle/afterglow`). |
| `AFTERGLOW_TAG` | no | Image tag for the Hub Compose file (default `latest`; pin e.g. `0.10.0`). |

## Configuration

| Variable | Required | Meaning |
| --- | --- | --- |
| `ADMIN_PASSWORD` | yes | Host admin password (single shared secret; generate random). |
| `LAN_BASE_URL` | no | LAN base URL for the on-site QR (no trailing slash). Falls back to the request Host. |
| `PUBLIC_BASE_URL` | no | Public HTTPS base URL; when the current origin's host matches it, the QR code is labelled 公网, otherwise 局域网. |
| `TRUSTED_PROXY_CIDRS` | no | Comma-separated CIDRs whose TCP peer may supply `X-Forwarded-For` for rate limiting (empty = never trust; e.g. `127.0.0.1/32` for a same-host Lucky proxy). |
| `ADMIN_SESSION_DAYS` | no | Lifetime of admin and guest-event cookies in days (default `30`). |
| `COOKIE_SECURE` | no | `auto` (default: Secure when `PUBLIC_BASE_URL` is HTTPS), `true`, or `false` for admin and event cookies. |
| `MAX_OPEN_SESSIONS_PER_EVENT` | no | Maximum simultaneous unfinished upload sessions per event (default `32`). |
| `MAX_INFLIGHT_MB_PER_EVENT` | no | Maximum declared in-flight upload size per event in MB (default `2048`). |
| `PORT` | no | Host listen port in Compose (default `8000`). Invalid numeric values, out-of-range values, or `MAX_VIDEO_MB < MAX_UPLOAD_MB` fail startup with the variable name and value. |
| `MAX_UPLOAD_MB` | no | Per-photo upload limit in MB (default `25`). |
| `MAX_VIDEO_MB` | no | Per-video upload limit in MB (default `500`); duration is uncapped. |
| `CONFIG_DIR` | no | Config root (default `./config`, `/app/config` in Docker): SQLite DB + optional `afterglow.env`. |
| `UPLOAD_DIR` | no | Uploads root (default `./data`, `/app/data` in Docker): originals, variants, partial chunks. |
| `DATA_DIR` | no | Legacy single-dir override: if set alone, config and upload both use this directory (old layout, no migration). |
| `AFTERGLOW_UID` | no | Host uid the container runs as (Compose default `1000`; set to `$(id -u)` in Quick start). |
| `AFTERGLOW_GID` | no | Host gid the container runs as (Compose default `1000`). |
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
  anonymous pull + container smoke test. The arm64 image has not been
  run on real ARM hardware yet (we have none to test on); if you run
  Afterglow on a Raspberry Pi or another ARM board, feedback via
  GitHub issues is very welcome. Running the arm64 image
  (device or emulation) is still a pending verification item. The
  GitHub Actions release workflow rebuilds the same multi-arch manifest
  with `docker/setup-qemu-action` + `docker/build-push-action`.
- The development host has no Docker daemon, so local verification
  covers the Python test suite, Vite build/static consistency, the
  Quick-start environment/commands, backup/restore rehearsal and the
  privacy guard.
