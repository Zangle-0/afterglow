# 追忆（party-album）

Self-hosted QR photo collection for gatherings: the host creates an
event and shows a QR code, guests scan it and upload the photos from
their own phones — no account, no app install. Photos land on your
own server, organized per event and per guest.

> **Naming.** The Chinese name 追忆 is final. `party-album` is the
> temporary English working title and package name; the English name
> will be unified before the first public release.

## Status: T1 skeleton

This milestone proves one chain end to end: **create event → scan QR
→ upload a photo → file on disk + database record**.

What works today:

- Docker Compose deployment with a health check; data persists in a
  mounted volume (SQLite + uploaded files).
- Host creates events (random, unguessable event IDs; optional guest
  passcode; uploads can be opened/closed). Host access uses a single
  admin password from the environment — there is no account system.
- Guests upload JPEG/PNG photos without registering. Type is checked
  by magic bytes, size is capped, files are stored under
  `data/events/<event_id>/uploads/<guest-name>/` with timestamped
  names, and every upload is recorded in SQLite.
- QR page for the host: LAN QR code first (fast on-site uploads),
  optional public URL QR code when `PUBLIC_BASE_URL` is configured.
- Mobile upload page: nickname is remembered on the device, uploads
  show per-file success/failure.

## Known limitations of T1 (by design, later milestones)

- **JPEG/PNG only.** No HEIC, no video, no resumable uploads yet.
- **No gallery or live wall yet.** Uploaded originals are *not*
  served over HTTP at all in T1 — there is no direct link to any
  uploaded file. The static gallery (built on Fussel) arrives in T3.
- **No GPS/metadata stripping yet.** Originals are stored as
  uploaded; because they are never served, nothing leaks. The
  metadata-scrubbing pipeline (Fussel's privacy package) lands in T2
  before any photo is published.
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
ADMIN_PASSWORD=dev-password uvicorn party_album.main:app --reload
pytest -q
bash scripts/privacy_guard.sh
```

## Roadmap

- **T2** media pipeline: content-hash manifest + full sweep, then
  HEIC transcoding and video posters/previews (Fussel-derived).
- **T3** static gallery + live wall (Fussel React front end).
- **T4** guestbook wall + host management (delete/pin).
- **T5** ZIP export + release preparation.

## License

Apache-2.0 for this project's own code (see `LICENSE`). Portions
derived from [Fussel](https://github.com/cbenning/fussel) remain
under the MIT License (see `LICENSE-MIT` and `NOTICE`); as of T1 no
Fussel code is included yet — see `third-party/fussel/README.md`.
