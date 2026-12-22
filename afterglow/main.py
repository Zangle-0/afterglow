# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""afterglow: event creation, upload collection and the published media route.

The React/Vite frontend (built into ``afterglow/static``) owns the host,
guest, gallery and big-screen pages. FastAPI serves the JSON API under
``/api/v1``, the authenticated ``/media`` route, health checks, and the
static SPA shell with history fallback for the three frontend routes.
"""

from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import api, layout, pipeline, security, sessions, video
from .config import ConfigurationError, Settings, get_settings
from .db import STATUS_ACTIVE, STATUS_DELETED, Database
from .tasks import TaskWorker

STATIC_DIR = Path(__file__).parent / "static"
ADMIN_COOKIE = security.ADMIN_COOKIE

log = logging.getLogger("afterglow.main")


class _ImmutableAssetFiles(StaticFiles):
    """Static files under /assets, cached forever when served.

    Vite emits content-hashed file names (for example ``index-CXsEJmVE.js``),
    so a given URL never changes content and can be cached immutably.
    """

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, immutable"
            )
        return response


def _safe_download_name(raw: str, fallback: str) -> str:
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = "".join(
        ch for ch in name if ch.isprintable() and ch not in '"\\;'
    ).strip()
    if cleaned:
        return cleaned
    return fallback or "original"


def _content_disposition(filename: str) -> str:
    quoted = quote(filename, safe="")
    ascii_name = filename.encode("ascii", "ignore").decode("ascii").strip()
    if not ascii_name:
        ascii_name = "download"
    return (
        f'attachment; filename="{ascii_name}"; '
        f"filename*=UTF-8''{quoted}"
    )


def _prepare_storage_layout(settings: Settings) -> None:
    """Apply F-1 layout rules before opening SQLite.

    New layout: config_dir/afterglow.db + upload_dir/events/...
    Legacy single-dir (DATA_DIR only): both roots are the same directory.
    New layout with an old database still under UPLOAD_DIR migrates the DB
    files (plus -wal/-shm) into CONFIG_DIR, leaving originals untouched.
    If both locations already have afterglow.db, refuse to start without
    touching either file.
    """
    config_dir = settings.config_dir
    upload_dir = settings.upload_dir
    config_db = config_dir / "afterglow.db"
    upload_db = upload_dir / "afterglow.db"
    if config_dir == upload_dir:
        config_dir.mkdir(parents=True, exist_ok=True)
        return
    config_dir.mkdir(parents=True, exist_ok=True)
    upload_dir.mkdir(parents=True, exist_ok=True)
    if upload_db.is_file() and config_db.is_file():
        raise RuntimeError(
            "Ambiguous storage layout: database exists in both UPLOAD_DIR "
            f"({upload_db}) and CONFIG_DIR ({config_db}); refusing to start "
            "and not overwriting either file."
        )
    if upload_db.is_file() and not config_db.is_file():
        log.info(
            "migrating legacy database %s -> %s (originals remain in %s)",
            upload_db,
            config_db,
            upload_dir,
        )
        shutil.move(str(upload_db), str(config_db))
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(upload_db) + suffix)
            target = Path(str(config_db) + suffix)
            if sidecar.is_file() and not target.exists():
                shutil.move(str(sidecar), str(target))
        log.info(
            "migrated legacy database from %s to %s; uploads unchanged at %s",
            upload_db,
            config_db,
            upload_dir,
        )


def _format_http_date(timestamp: float) -> str:
    return formatdate(timestamp, usegmt=True)


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    if not if_none_match:
        return False
    for candidate in if_none_match.split(","):
        token = candidate.strip()
        if token == "*":
            return True
        if token.startswith("W/"):
            token = token[2:].strip()
        if token == etag:
            return True
    return False


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    _prepare_storage_layout(settings)
    db = Database(settings.db_path, settings.upload_dir)
    layout.migrate_legacy_layout(db, settings.upload_dir)

    app = FastAPI(title="追忆 (afterglow)", docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.db = db
    worker = TaskWorker(db, settings.upload_dir)

    csp_policy = (
        "default-src 'self'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'; "
        "object-src 'none'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "media-src 'self' blob:; "
        "font-src 'self' data:; "
        "connect-src 'self'"
    )

    @app.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Content-Security-Policy", csp_policy)
        return response

    # Reconcile published files with the database on startup:
    # orphans out, missing photo variants regenerated, legacy T1 uploads
    # published (or marked publish_failed) for the first time. Missing
    # variants are queued so large transcodes/backfills do not block startup.
    pipeline.sweep_all(
        db, settings.upload_dir, defer_video=True, fast_variants=True
    )
    sessions.sweep_expired_sessions(db, settings.upload_dir)
    missing_tools = video.missing_media_tools()
    if missing_tools:
        log.critical(
            "Media tools missing from PATH: %s; video processing and health check will fail",
            ", ".join(missing_tools),
        )

    # -- helpers -----------------------------------------------------

    # One persistent secret for guest identity cookies; event cookies fall
    # back to it when no admin password is configured (otherwise a passcode
    # event could never be unlocked: signing with an empty secret produces a
    # cookie that validation always rejects).
    guest_secret = security.load_or_create_guest_secret(settings.config_dir)
    event_secret = settings.admin_password or guest_secret

    def is_admin(request: Request) -> bool:
        return security.is_admin_cookie(
            settings.admin_password, request.cookies.get(ADMIN_COOKIE)
        )

    def event_unlocked(request: Request, event: dict) -> bool:
        if not event.get("passcode_hash"):
            return True
        if is_admin(request):
            return True
        return security.is_event_cookie(
            event_secret,
            event["id"],
            event["passcode_hash"],
            request.cookies.get(security.event_cookie_name(event["id"])),
        )

    worker.start()
    app.state.worker = worker
    app.router.on_shutdown.append(worker.stop)
    api.register_api_routes(
        app, db, settings, event_unlocked, is_admin, worker, guest_secret
    )

    # -- health ------------------------------------------------------

    @app.get("/healthz")
    def healthz():
        return {
            "status": "ok",
            "ffmpeg": not video.missing_media_tools(),
            "libx264": video.libx264_available(),
        }

    # -- media -------------------------------------------------------

    @app.get("/media/{event_id}/{media_token}/{kind}")
    def media(request: Request, event_id: str, media_token: str, kind: str):
        """Serve one published variant, authenticated per request.

        Every mismatch (unknown event, locked passcode event, wrong
        token, unknown kind, deleted or failed upload, missing
        file) answers 404 so the route leaks nothing about what
        exists. ``original`` is host-only (guest cookies always get
        404) and serves the untouched file with its original metadata.
        """
        if kind == "original":
            if not is_admin(request):
                return JSONResponse({"detail": "Not found."}, status_code=404)
            event = db.get_event(event_id)
            if event is None:
                return JSONResponse({"detail": "Not found."}, status_code=404)
            upload = db.get_upload_by_token(event_id, media_token)
            if upload is None or upload["status"] == STATUS_DELETED:
                return JSONResponse({"detail": "Not found."}, status_code=404)
            path = settings.upload_dir / upload["stored_path"]
            if not path.is_file():
                return JSONResponse({"detail": "Not found."}, status_code=404)
            filename = _safe_download_name(
                upload["original_filename"], path.name
            )
            return FileResponse(
                path,
                media_type=upload["content_type"] or "application/octet-stream",
                headers={
                    "Cache-Control": "private",
                    "X-Content-Type-Options": "nosniff",
                    "Content-Disposition": _content_disposition(filename),
                },
            )
        if kind not in pipeline.VARIANT_KINDS:
            return JSONResponse({"detail": "Not found."}, status_code=404)
        event = db.get_event(event_id)
        if event is None or not event_unlocked(request, event):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        upload = db.get_upload_by_token(event_id, media_token)
        if upload is None or upload["status"] != STATUS_ACTIVE:
            return JSONResponse({"detail": "Not found."}, status_code=404)
        variant = db.get_variant(upload["id"], kind)
        if variant is None:
            return JSONResponse({"detail": "Not found."}, status_code=404)
        path = settings.upload_dir / variant["path"]
        if not path.is_file():
            return JSONResponse({"detail": "Not found."}, status_code=404)
        if path.suffix == ".png":
            media_type = "image/png"
        elif path.suffix == ".mp4":
            media_type = "video/mp4"
        else:
            media_type = "image/jpeg"
        stat = path.stat()
        etag = f'"{variant["sha256"]}"'
        last_modified = _format_http_date(stat.st_mtime)
        cache_headers = {
            "Cache-Control": "private, max-age=3600, must-revalidate",
            "ETag": etag,
            "Last-Modified": last_modified,
            "X-Content-Type-Options": "nosniff",
        }
        if _etag_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=cache_headers)
        if not request.headers.get("if-none-match"):
            ims = request.headers.get("if-modified-since")
            if ims:
                try:
                    ims_dt = parsedate_to_datetime(ims)
                    if ims_dt.tzinfo is None:
                        ims_dt = ims_dt.replace(tzinfo=timezone.utc)
                    file_dt = datetime.fromtimestamp(
                        int(stat.st_mtime), tz=timezone.utc
                    )
                    if file_dt <= ims_dt.astimezone(timezone.utc):
                        return Response(status_code=304, headers=cache_headers)
                except (TypeError, ValueError, OverflowError):
                    pass
        return FileResponse(
            path,
            media_type=media_type,
            headers=cache_headers,
        )

    # -- frontend SPA ------------------------------------------------

    assets_dir = STATIC_DIR / "assets"
    if assets_dir.is_dir():
        app.mount(
            "/assets",
            _ImmutableAssetFiles(directory=str(assets_dir)),
            name="assets",
        )

    def frontend_index() -> FileResponse | HTMLResponse:
        index = STATIC_DIR / "index.html"
        if not index.is_file():
            return HTMLResponse(
                "Frontend assets are not built. Run `npm install && npm run build` "
                "inside frontend/ and restart the server.",
                status_code=503,
            )
        return FileResponse(
            index,
            media_type="text/html",
            headers={"Cache-Control": "no-cache"},
        )

    # Root-level brand files built from frontend/public (favicon, touch
    # icon, web app manifest). Whitelist only; anything else falls
    # through to the SPA fallback below.
    _ROOT_STATIC = {
        "favicon.svg": "image/svg+xml",
        "favicon.ico": "image/x-icon",
        "apple-touch-icon.png": "image/png",
        "icon-192.png": "image/png",
        "icon-512.png": "image/png",
        "icon-maskable-512.png": "image/png",
        "manifest.webmanifest": "application/manifest+json",
    }

    @app.get("/{name}")
    def root_static(name: str):
        media_type = _ROOT_STATIC.get(name)
        if media_type is None:
            if name in ("media", "healthz", "data", "events", "uploads", "api"):
                return JSONResponse({"detail": "Not found."}, status_code=404)
            return frontend_index()
        path = STATIC_DIR / name
        if not path.is_file():
            return JSONResponse({"detail": "Not found."}, status_code=404)
        return FileResponse(
            path,
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/")
    def root():
        return RedirectResponse(url="/admin", status_code=303)

    @app.get("/admin")
    def admin_spa():
        return frontend_index()

    @app.get("/admin/{rest:path}")
    def admin_spa_nested(rest: str):
        return frontend_index()

    @app.get("/e/{event_id}/screen")
    def screen_spa(event_id: str):
        return frontend_index()

    @app.get("/e/{event_id}")
    def guest_spa(event_id: str):
        return frontend_index()

    # Contract v1.2 SPA fallback: only non-/api/, non-/media/,
    # non-/healthz GET requests serve index.html. Unknown API paths are
    # handled as unified JSON 404 by api.py; media/healthz prefixes never
    # fall back to HTML.
    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        first = full_path.split("/", 1)[0]
        if full_path.startswith("assets/"):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        if first == "api":
            return JSONResponse(
                {"error": {"code": "not_found", "message": "Not found."}},
                status_code=404,
            )
        # Never fall back to HTML for media, health probes, or storage-shaped
        # paths (guessed original paths must stay indistinguishable 404s).
        if first in ("media", "healthz", "data", "events", "uploads"):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        return frontend_index()

    return app


def _create_default_app() -> FastAPI:
    try:
        return create_app()
    except ConfigurationError as exc:
        raise SystemExit(f"Configuration error: {exc}") from None


app = _create_default_app()


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(app, host="0.0.0.0", port=settings.port)


if __name__ == "__main__":
    run()
