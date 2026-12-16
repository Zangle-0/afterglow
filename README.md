# 追忆 Afterglow

Self-hosted QR photo collection for gatherings: the host creates an
event and shows a QR code, guests scan it and upload the photos from
their own phones — no account, no app install. Photos land on your
own server, organized per event and per guest.

> *Afterglow — everyone's photos, one shared memory.*

## Status: T2a publish pipeline

The chain now runs end to end: **create event → scan QR → upload a
photo → location data stripped → published variants served through
an authenticated media route**.

What works today:

- Docker Compose deployment with a health check; data persists in a
  mounted volume (SQLite + uploaded files). Note: the Docker image
  build itself is not yet verified on a Docker host (the package
  install path it uses is covered by tests; image build verification
  is tracked for the release milestone).
- Host creates events (random, unguessable event IDs; optional guest
  passcode; uploads can be opened/closed). Host access uses a single
  admin password from the environment — there is no account system.
- Guests upload JPEG, PNG and HEIC photos without registering. Type
  is checked by magic bytes (HEIC additionally by its ISO-BMFF brand,
  so MP4 files are rejected), size is capped, originals are stored
  under `data/events/<event_id>/uploads/<guest-name>/` and recorded
  in SQLite with a content hash. Originals are never served over
  HTTP.
- Every accepted photo is published synchronously: location data is
  stripped by the vendored Fussel privacy package (allow-list
  rebuild, image data never re-encoded; HEIC is decoded to JPEG
  first and the HEIC file itself is never published), then three
  renditions are generated — publish (full size), medium (1280px)
  and thumb (480px). A photo that cannot be cleaned safely is kept
  on disk, marked `publish_failed`, shown to the host, and never
  served.
- Variants are served only via `GET /media/<event>/<token>/<kind>`,
  authenticated per request (host session or the event's unlock
  cookie; the 128-bit token is required either way). Every mismatch
  answers 404.
- The host can delete a photo (variants removed at once, original
  kept) and restore it (variants regenerated). A sweep reconciles
  published files with the database at startup and after each
  pipeline run: orphans are removed, missing variants regenerated,
  and re-uploading changed contents under the same name refreshes
  the variants via the content-hash manifest.
- QR page for the host: LAN QR code first (fast on-site uploads),
  optional public URL QR code when `PUBLIC_BASE_URL` is configured.
  The event page lists collected photos with thumbnails and
  delete/restore controls.
- Mobile upload page: nickname is remembered on the device, uploads
  show per-file success/failure.

## Known limitations (by design, later milestones)

- **No video or resumable uploads yet** (T2b), and processing is
  synchronous: a 12 MB photo took about 2 seconds to process on
  the test machine before its upload completed.
- **No gallery or live wall yet.** Published variants are reachable
  through the media route and the host's event page; the static
  gallery (built on Fussel) arrives in T3.
- No guestbook, moderation queue, ZIP download, or face grouping yet.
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

Health check: `GET /healthz` returns `{"status": "ok"}`.

## Configuration

| Variable | Required | Meaning |
| --- | --- | --- |
| `ADMIN_PASSWORD` | yes | Host password (single shared secret). |
| `LAN_BASE_URL` | no | Base URL for the on-site QR code. Falls back to the request Host. |
| `PUBLIC_BASE_URL` | no | Public base URL; when set, a second QR code is shown. |
| `MAX_UPLOAD_MB` | no | Per-file upload limit in MB (default 25). |
| `DATA_DIR` | no | Data directory (default `data`, `/app/data` in Docker). |
| `PORT` | no | Listen port (default 8000). |

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
ADMIN_PASSWORD=dev-password uvicorn afterglow.main:app --reload
pytest -q
bash scripts/privacy_guard.sh
```

## Roadmap

- **T2b** video posters/previews, resumable uploads, background
  task queue (HEIC transcoding landed in T2a).
- **T3** static gallery + live wall (Fussel React front end).
- **T4** guestbook wall + host management (pin, close uploads).
- **T5** ZIP export + release preparation.

## License

Apache-2.0 for this project's own code (see `LICENSE`). Portions
derived from [Fussel](https://github.com/cbenning/fussel) remain
under the MIT License (see `LICENSE-MIT` and `NOTICE`); the Fussel
privacy package is vendored under `third-party/fussel/` — see
`third-party/fussel/UPSTREAM.md` for the pinned commit and mapping.
