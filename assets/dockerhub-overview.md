<p align="center">
  <img src="https://raw.githubusercontent.com/Zangle-0/afterglow/main/assets/logo-lockup-light.png" alt="追忆 Afterglow" width="420">
</p>

# 追忆 Afterglow

**Afterglow — Every moment, one shared memory.**

Self-hosted QR photo collection and live wall for gatherings: the host
creates an event and shows a QR code, guests scan it and upload photos
and videos from their own phones — no account, no app install. Photos
land on your own server, organized per event and per guest, and appear
on the gallery and big screen after metadata-safe processing.


Source code, full documentation and issue tracker:
**[github.com/Zangle-0/afterglow](https://github.com/Zangle-0/afterglow)**

## Quick start

You need Docker with the Compose plugin. Create a folder, save this as
`docker-compose.yml`:

```yaml
services:
  afterglow:
    image: docker.io/zangle/afterglow:latest
    # Run as your own user so the bind-mounted folders stay writable.
    # The default 1000 matches most single-user Linux installs; if
    # `id -u` prints something else, set AFTERGLOW_UID/GID accordingly.
    user: "${AFTERGLOW_UID:-1000}:${AFTERGLOW_GID:-1000}"
    restart: unless-stopped
    ports:
      - "8000:8000"
    environment:
      ADMIN_PASSWORD: "change-me-please"
      # Optional, set when reachable from the public internet:
      # PUBLIC_BASE_URL: "https://photos.example.com"
      # Optional, your LAN address for on-site QR codes:
      # LAN_BASE_URL: "http://192.168.1.10:8000"
    volumes:
      - ./config:/app/config
      - ./data:/app/data
```

Then create the two data folders and start it:

```bash
mkdir -p config data
docker compose up -d
```

Open `http://localhost:8000/admin`, log in with your `ADMIN_PASSWORD`,
create an event, and show the QR code. Guests scan it, pick a nickname,
and upload. Everything is stored in the two local folders above
(`config/` holds the database, `data/` holds the photos and videos) —
back those up and you have backed up Afterglow.

Prefer pinning a version? Use a release tag instead of `latest`, e.g.
`docker.io/zangle/afterglow:0.13.1`.

## What it does

- **One QR code per event** — origin-aware (labels itself 公网 / 局域网
  depending on how guests reach it), passcode gate optional.
- **Guest uploads without accounts** — nickname only, resumable 256 KB
  chunk uploads with stall detection and automatic retries, works on
  flaky venue Wi-Fi and mobile networks.
- **Files you can read without the app** — each event is a dated, named folder of originals with their original filenames; derived thumbnails live in a hidden `.published` cache that rebuilds itself. Upload quotas, expiring admin sessions and a trusted-proxy boundary guard the public upload link.
- **Live photos** — Android Motion Photos play in the gallery
  (verified on real Pixel files); the big screen shows their static
  frames. iPhone Live Photo pairing is experimental and best-effort:
  guests must upload the photo and its matching MOV together from the
  Files app, matched on base name within a 10-second capture window.
- **Metadata-safe processing** — per-event switch (default on) strips
  GPS and device metadata with a strict allow-list before anything is
  published.
- **Gallery + big screen** — a rotating hero photo, masonry gallery
  with lightbox (pinch zoom, fullscreen), and a slideshow view for a
  TV or projector. Videos stay in the gallery and never interrupt the
  slideshow.
- **Danmaku guestbook** — guest messages float across the big screen
  and the gallery hero in real time (can be switched off); the host
  can delete and restore them.
- **Chinese / English UI** — follows the browser language, switchable
  in one tap.
- **Host tools** — featured picks, archive toggle, per-event stats,
  original downloads, and a streaming ZIP export grouped by uploader.
- **Video handling** — uploads are transcoded to a 720p preview
  (orientation-aware) with a poster frame; originals are kept for the
  host.

## Screenshots

Captured from a local instance with synthetic demo data.

![Guest gallery on mobile](https://raw.githubusercontent.com/Zangle-0/afterglow/main/assets/screenshots/guest-gallery-mobile.png)
*Guest gallery on mobile: masonry photos with likes, guestbook cards, uploader filters.*

![Upload queue](https://raw.githubusercontent.com/Zangle-0/afterglow/main/assets/screenshots/upload-queue.png)
*Guest upload queue: per-file progress, processing states and retry.*

![Big screen](https://raw.githubusercontent.com/Zangle-0/afterglow/main/assets/screenshots/big-screen.png)
*Big-screen slideshow: danmaku messages, QR corner, like counts, progress bar.*

![Host admin](https://raw.githubusercontent.com/Zangle-0/afterglow/main/assets/screenshots/host-admin.png)
*Host admin: invite QR code, theme & music settings, moderation, ZIP export.*

![Create event](https://raw.githubusercontent.com/Zangle-0/afterglow/main/assets/screenshots/create-event.png)
*Create event: grouped panel with theme swatch cards and per-theme music.*

## Tags and architectures

- `latest` — most recent release.
- `x.y.z` — pinned releases (semantic versioning).

Every tag is a multi-architecture image: `linux/amd64` and
`linux/arm64` (Raspberry Pi and other ARM boards included).

## Configuration

Common environment variables (full reference in the GitHub README):

| Variable | Default | Purpose |
|---|---|---|
| `ADMIN_PASSWORD` | — (required) | Host login password. |
| `PUBLIC_BASE_URL` | empty | Public origin used to label the QR code as public. |
| `LAN_BASE_URL` | empty | LAN origin shown alongside when set. |
| `MAX_UPLOAD_MB` | `25` | Per-photo upload limit. |
| `MAX_VIDEO_MB` | `500` | Per-video upload limit. |
| `CONFIG_DIR` | `/app/config` | Database and config storage. |
| `UPLOAD_DIR` | `/app/data` | Photo/video storage. |

Behind a reverse proxy, forward `X-Forwarded-For` — rate limiting uses
its first hop.

## License

Afterglow's own code is Apache-2.0. The vendored metadata-privacy
package is derived from [Fussel](https://github.com/cbenning/fussel)
(MIT) and keeps its MIT notice; see `NOTICE` in the repository.

---

Afterglow is a [Zangle Lab](https://lab.zangle.fun/) project — small software, made honestly.
