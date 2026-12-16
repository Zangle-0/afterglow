# 追忆 Afterglow

Self-hosted QR photo collection for gatherings: the host creates an
event and shows a QR code, guests scan it and upload the photos from
their own phones — no account, no app install. Photos land on your
own server, organized per event and per guest.

> *Afterglow — everyone's photos, one shared memory.*

## Status: T2b media pipeline

The chain now runs end to end: **create event → scan QR → resumable
chunk upload → background processing → metadata-stripped preview and
poster served through an authenticated media route**, with originals
downloadable by the host only.

What works today:

- Docker Compose deployment with a health check; data persists in a
  mounted volume (SQLite + uploaded files). Note: the Docker image
  build itself is not yet verified on a Docker host (the package
  install path it uses is covered by tests; image build verification
  and bundling ffmpeg are tracked for the release milestone).
- Host creates events (random, unguessable event IDs; optional guest
  passcode; uploads can be opened/closed). Host access uses a single
  admin password from the environment — there is no account system.
- Guests upload JPEG, PNG, HEIC photos and MP4/MOV videos without
  registering. Type is checked by magic bytes (HEIC by its ISO-BMFF
  brand; videos by MP4/QuickTime/HEVC ftyp brands plus an ffprobe
  check that a real video stream exists). Originals are stored under
  `data/events/<event_id>/uploads/<guest-name>/` and recorded in
  SQLite with a content hash.
- Resumable chunked uploads: `POST /api/v1/events/{id}/uploads/init`
  issues a 128-bit session id and fixed 4 MiB `chunk_size`, chunks go
  to `PUT .../uploads/{session_id}/chunks/{index}` (idempotent;
  re-uploading the same index overwrites), `GET .../uploads/{id}`
  lists received chunks for resume, and `POST .../complete` assembles
  and validates the file before queuing it. Open sessions expire
  after 24 hours, are swept at startup and after pipeline runs, and
  are aborted when the host closes uploads. The mobile upload page
  uses this chunk flow for both photos and videos, retries individual
  chunks, and resumes after refresh from the stored session.
- Processing is asynchronous through a single in-process worker
  backed by a durable SQLite `tasks` table (one transcode at a time).
  Interrupted `running` tasks are reset to `queued` on restart and
  continue. Failures retry up to 2 times (3 attempts total), then
  become `failed`/`publish_failed`, visible on the host event page
  with a manual Retry button. Guests poll
  `GET /api/v1/events/{id}/uploads/{upload_id}/status`.
- Photos: location data is stripped by the vendored Fussel privacy
  package (allow-list rebuild, image data never re-encoded; HEIC is
  decoded to JPEG first and the HEIC file itself is never published),
  then three variants are generated — publish (full size), medium
  (1280px) and thumb (480px).
- Videos: ffmpeg transcodes a 720p H.264/AAC preview with
  `-map_metadata -1` (all metadata such as location/comment removed;
  rotation is applied and cleared), plus `poster` (frame at 1s,
  passed through the same Fussel GPS cleaning) and `poster_thumb`
  (480px). A file that fails validation/transcoding is marked
  `publish_failed`, kept on disk for the host, and never served.
- Variants are served only via `GET /media/<event>/<token>/<kind>`,
  authenticated per request (host session or the event's unlock
  cookie; the 128-bit token is required either way). Video `preview`
  supports HTTP Range requests. Every mismatch answers 404. The
  `original` kind is host-only: guest unlock cookies always get 404
  even for open events. **Originals (photos and videos) contain their
  original metadata and are only downloadable by the host.**
- Host can delete an upload (all variants removed at once, original
  kept) and restore it (variants regenerated). A sweep reconciles
  published files with the database at startup and after each
  pipeline run: orphans are removed, missing variants regenerated,
  and re-uploading changed contents under the same name refreshes
  the variants via the content-hash manifest.
- QR page for the host: LAN QR code first (fast on-site uploads),
  optional public URL QR code when `PUBLIC_BASE_URL` is configured.
  The event page lists collected photos/videos with thumbnails,
  task state, and delete/restore/retry controls.

## Known limitations (by design, later milestones)

- **HDR videos** (HLG/PQ) transcoded to SDR preview may look washed
  out in v1; tone mapping is not implemented.
- **Live Photo MOV pairing** is not handled yet (decided separately
  before merging).
- **No gallery or live wall yet.** Published variants are reachable
  through the media route and the host's event page; the static
  gallery (built on Fussel) arrives in T3.
- No guestbook, moderation queue, ZIP download, or face grouping yet.
- Docker image build is still unverified on a Docker host; the
  Dockerfile installs ffmpeg/ffprobe but has not been built on a
  Docker host yet (tracked for T5 / NAS deployment test). Running
  locally requires `ffmpeg` and `ffprobe` on `PATH`; `/healthz`
  reports `"ffmpeg": false` when they are missing, photo uploads keep
  working, and video init/complete return 503 `ffmpeg_unavailable`.
- Single shared admin password; keep the admin surface on your LAN
  or behind your own reverse proxy/TLS.

## Quick start

```bash
cp .env.example .env
# edit .env: set ADMIN_PASSWORD (long random value).
# For on-site QR codes, set LAN_BASE_URL to this machine's LAN
# address, e.g. http://192.168.1.10:8000
docker compose up -d
```

Then open `http://<your-host>:8000/`, log in with the admin
password, create an event, and show guests the QR code.

Health check: `GET /healthz` returns 200 with
`{"status": "ok", "ffmpeg": <bool>}` (the boolean reflects whether
ffmpeg, ffprobe and the libx264 encoder are available; the app still
starts without them, and the container healthcheck requires true).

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

Requires Python 3.12+, `ffmpeg` and `ffprobe` on `PATH` (with
libx264), and the editable install so the vendored Fussel privacy
package is importable.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
ADMIN_PASSWORD=dev-password uvicorn afterglow.main:app --reload
pytest -q
bash scripts/privacy_guard.sh
```

## Roadmap

- **T3** static gallery + live wall (Fussel React front end).
- **T4** guestbook wall + host management (pin, close uploads).
- **T5** ZIP export, Docker image with ffmpeg, release preparation.

## License

Apache-2.0 for this project's own code (see `LICENSE`). Portions
derived from [Fussel](https://github.com/cbenning/fussel) remain
under the MIT License (see `LICENSE-MIT` and `NOTICE`); the Fussel
privacy package is vendored under `third-party/fussel/` — see
`third-party/fussel/UPSTREAM.md` for the pinned commit and mapping.
