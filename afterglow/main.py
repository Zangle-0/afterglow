# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""afterglow: event creation, guest photo upload and publishing.

A host creates an event, guests scan a QR code and upload photos
(JPEG/PNG/HEIC) or videos (MP4/MOV via resumable chunks). Accepted
uploads run through the single-worker task queue and publish
pipeline (afterglow.pipeline), which strips location metadata and
produces the only renditions served through the authenticated media
route below. Originals are served only to the host through the
original route. Gallery, live wall and guestbook arrive in later
milestones.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from urllib.parse import quote

import qrcode
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

import logging

from . import api, pipeline, security, sessions, video
from .config import Settings, get_settings
from .db import (
    STATUS_ACTIVE,
    STATUS_DELETED,
    STATUS_PROCESSING,
    UPLOAD_TASK_DONE,
    UPLOAD_TASK_FAILED,
    UPLOAD_TASK_QUEUED,
    Database,
)
from .tasks import TaskWorker
from .uploads import UploadRejected, sanitize_label, store_upload

TEMPLATES_DIR = Path(__file__).parent / "templates"
ADMIN_COOKIE = security.ADMIN_COOKIE

log = logging.getLogger("afterglow.main")


def _qr_data_uri(url: str) -> str:
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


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


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    db = Database(settings.db_path)
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    app = FastAPI(title="追忆 (afterglow)", docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.db = db
    worker = TaskWorker(db, settings.data_dir)

    # Reconcile published files with the database on startup:
    # orphans out, missing photo variants regenerated, legacy T1 uploads
    # published (or marked publish_failed) for the first time. Missing
    # video variants are queued so large transcodes do not block startup.
    pipeline.sweep_all(db, settings.data_dir, defer_video=True)
    sessions.sweep_expired_sessions(db, settings.data_dir)
    missing_tools = video.missing_media_tools()
    if missing_tools:
        log.critical(
            "Media tools missing from PATH: %s; video processing and health check will fail",
            ", ".join(missing_tools),
        )

    # -- helpers -----------------------------------------------------

    def is_admin(request: Request) -> bool:
        return security.is_admin_cookie(
            settings.admin_password, request.cookies.get(ADMIN_COOKIE)
        )

    def admin_gate(request: Request) -> RedirectResponse | None:
        if not settings.admin_configured:
            return None  # handled by caller with a clear 503 page
        if is_admin(request):
            return None
        return RedirectResponse(url="/admin/login", status_code=303)

    def event_unlocked(request: Request, event: dict) -> bool:
        if not event.get("passcode_hash"):
            return True
        if is_admin(request):
            return True
        return security.is_event_cookie(
            settings.admin_password,
            event["id"],
            event["passcode_hash"],
            request.cookies.get(security.event_cookie_name(event["id"])),
        )

    def guest_url(request: Request, event_id: str, base: str) -> str:
        if base:
            return f"{base}/e/{event_id}"
        return str(request.base_url).rstrip("/") + f"/e/{event_id}"

    worker.start()
    app.state.worker = worker
    app.router.on_shutdown.append(worker.stop)
    api.register_api_routes(
        app, db, settings, event_unlocked, is_admin, worker
    )

    # -- health ------------------------------------------------------

    @app.get("/healthz")
    def healthz():
        return {
            "status": "ok",
            "ffmpeg": not video.missing_media_tools(),
            "libx264": video.libx264_available(),
        }

    # -- admin -------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        gate = admin_gate(request)
        if gate is not None:
            return gate
        return templates.TemplateResponse(
            request, "admin_home.html", {"events": db.list_events()}
        )

    @app.get("/admin/login", response_class=HTMLResponse)
    def login_page(request: Request):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        if is_admin(request):
            return RedirectResponse(url="/", status_code=303)
        return templates.TemplateResponse(request, "admin_login.html", {"error": ""})

    @app.post("/admin/login")
    def login(request: Request, password: str = Form(...)):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        import hmac as _hmac

        if not _hmac.compare_digest(password, settings.admin_password):
            return templates.TemplateResponse(
                request,
                "admin_login.html",
                {"error": "Incorrect password."},
                status_code=401,
            )
        response = RedirectResponse(url="/", status_code=303)
        response.set_cookie(
            ADMIN_COOKIE,
            security.admin_cookie_value(settings.admin_password),
            httponly=True,
            samesite="lax",
        )
        return response

    @app.post("/admin/logout")
    def logout():
        response = RedirectResponse(url="/admin/login", status_code=303)
        response.delete_cookie(ADMIN_COOKIE)
        return response

    @app.post("/admin/events")
    def create_event(
        request: Request,
        name: str = Form(...),
        passcode: str = Form(""),
    ):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        gate = admin_gate(request)
        if gate is not None:
            return gate
        name = name.strip()
        if not name:
            return RedirectResponse(url="/", status_code=303)
        passcode_hash = security.hash_passcode(passcode) if passcode else None
        event = db.create_event(security.new_event_id(), name, passcode_hash)
        return RedirectResponse(
            url=f"/admin/events/{event['id']}", status_code=303
        )

    @app.get("/admin/events/{event_id}", response_class=HTMLResponse)
    def event_admin_page(request: Request, event_id: str):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        gate = admin_gate(request)
        if gate is not None:
            return gate
        event = db.get_event(event_id)
        if event is None:
            return HTMLResponse("Event not found.", status_code=404)
        lan_url = guest_url(request, event_id, settings.lan_base_url)
        public_url = (
            guest_url(request, event_id, settings.public_base_url)
            if settings.public_base_url
            else ""
        )
        uploads = db.list_uploads(event_id)
        for upload in uploads:
            tasks = db.list_tasks(upload["id"])
            upload["last_error"] = (
                tasks[-1].get("last_error") if tasks else None
            )
        missing_tools = video.missing_media_tools()
        return templates.TemplateResponse(
            request,
            "event_qr.html",
            {
                "event": event,
                "upload_count": db.count_uploads(event_id),
                "uploads": uploads,
                "failed_count": sum(
                    1 for u in uploads if u["status"] == "publish_failed"
                ),
                "has_pending": any(
                    u.get("task_state") in ("queued", "processing")
                    for u in uploads
                ),
                "lan_url": lan_url,
                "lan_qr": _qr_data_uri(lan_url),
                "public_url": public_url,
                "public_qr": _qr_data_uri(public_url) if public_url else "",
                "missing_tools": missing_tools,
            },
        )

    @app.post("/admin/events/{event_id}/toggle-upload")
    def toggle_upload(request: Request, event_id: str):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        gate = admin_gate(request)
        if gate is not None:
            return gate
        event = db.get_event(event_id)
        if event is None:
            return HTMLResponse("Event not found.", status_code=404)
        new_open = not bool(event["upload_open"])
        db.set_upload_open(event_id, new_open)
        if not new_open:
            sessions.abort_event_sessions(db, settings.data_dir, event_id)
        return RedirectResponse(
            url=f"/admin/events/{event_id}", status_code=303
        )

    @app.post("/admin/events/{event_id}/uploads/{upload_id}/delete")
    def delete_upload(request: Request, event_id: str, upload_id: int):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        gate = admin_gate(request)
        if gate is not None:
            return gate
        upload = db.get_upload(upload_id)
        if upload is None or upload["event_id"] != event_id:
            return HTMLResponse("Upload not found.", status_code=404)
        pipeline.delete_upload(db, settings.data_dir, upload_id)
        return RedirectResponse(
            url=f"/admin/events/{event_id}", status_code=303
        )

    @app.post("/admin/events/{event_id}/uploads/{upload_id}/restore")
    def restore_upload(request: Request, event_id: str, upload_id: int):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        gate = admin_gate(request)
        if gate is not None:
            return gate
        upload = db.get_upload(upload_id)
        if upload is None or upload["event_id"] != event_id:
            return HTMLResponse("Upload not found.", status_code=404)
        db.set_upload_status(upload_id, STATUS_ACTIVE)
        worker.enqueue(upload_id, f"{upload.get('kind', 'photo')}_pipeline")
        worker.wait_for_upload(upload_id)
        return RedirectResponse(
            url=f"/admin/events/{event_id}", status_code=303
        )

    @app.post("/admin/events/{event_id}/uploads/{upload_id}/retry")
    def retry_upload(request: Request, event_id: str, upload_id: int):
        if not settings.admin_configured:
            return templates.TemplateResponse(
                request, "admin_unconfigured.html", {}, status_code=503
            )
        gate = admin_gate(request)
        if gate is not None:
            return gate
        upload = db.get_upload(upload_id)
        if upload is None or upload["event_id"] != event_id:
            return HTMLResponse("Upload not found.", status_code=404)
        if upload["status"] == STATUS_DELETED or not (
            upload.get("task_state") == UPLOAD_TASK_FAILED
            or upload["status"] == "publish_failed"
        ):
            return RedirectResponse(
                url=f"/admin/events/{event_id}", status_code=303
            )
        db.set_upload_status(upload_id, STATUS_PROCESSING)
        worker.enqueue(upload_id, f"{upload.get('kind', 'photo')}_pipeline")
        return RedirectResponse(
            url=f"/admin/events/{event_id}", status_code=303
        )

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
            path = settings.data_dir / upload["stored_path"]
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
        path = settings.data_dir / variant["path"]
        if not path.is_file():
            return JSONResponse({"detail": "Not found."}, status_code=404)
        if path.suffix == ".png":
            media_type = "image/png"
        elif path.suffix == ".mp4":
            media_type = "video/mp4"
        else:
            media_type = "image/jpeg"
        return FileResponse(
            path,
            media_type=media_type,
            headers={
                "Cache-Control": "private",
                "X-Content-Type-Options": "nosniff",
            },
        )

    # -- guest -------------------------------------------------------

    @app.get("/e/{event_id}", response_class=HTMLResponse)
    def guest_page(request: Request, event_id: str):
        event = db.get_event(event_id)
        if event is None:
            return HTMLResponse("Event not found.", status_code=404)
        if not event_unlocked(request, event):
            return templates.TemplateResponse(
                request,
                "guest_unlock.html",
                {"event": event, "error": ""},
            )
        return templates.TemplateResponse(
            request,
            "guest_upload.html",
            {
                "event": event,
                "max_mb": settings.max_upload_bytes // (1024 * 1024),
                "max_video_mb": settings.max_video_bytes // (1024 * 1024),
            },
        )

    @app.post("/e/{event_id}/unlock")
    def guest_unlock(request: Request, event_id: str, passcode: str = Form(...)):
        event = db.get_event(event_id)
        if event is None:
            return HTMLResponse("Event not found.", status_code=404)
        if not security.verify_passcode(passcode, event.get("passcode_hash")):
            return templates.TemplateResponse(
                request,
                "guest_unlock.html",
                {"event": event, "error": "Incorrect passcode."},
                status_code=401,
            )
        response = RedirectResponse(url=f"/e/{event_id}", status_code=303)
        response.set_cookie(
            security.event_cookie_name(event_id),
            security.event_cookie_value(
                settings.admin_password, event_id, event["passcode_hash"]
            ),
            httponly=True,
            samesite="lax",
        )
        return response

    @app.post("/e/{event_id}/upload")
    async def guest_upload(
        request: Request,
        event_id: str,
        file: UploadFile = File(...),
        nickname: str = Form(""),
    ):
        event = db.get_event(event_id)
        if event is None:
            return JSONResponse({"ok": False, "error": "Event not found."}, status_code=404)
        if not event_unlocked(request, event):
            return JSONResponse(
                {"ok": False, "error": "This event requires a passcode."},
                status_code=401,
            )
        if not event["upload_open"]:
            return JSONResponse(
                {"ok": False, "error": "Uploads are closed for this event."},
                status_code=403,
            )

        label = sanitize_label(nickname)
        dest_dir = settings.data_dir / "events" / event_id / "uploads" / label
        try:
            stored_path, size, content_type, sha256, kind = await store_upload(
                file, dest_dir, settings.max_upload_bytes
            )
        except UploadRejected as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

        relative = stored_path.relative_to(settings.data_dir).as_posix()
        upload_id = db.add_upload(
            event_id=event_id,
            uploader_label=label,
            original_filename=file.filename or "",
            stored_path=relative,
            size_bytes=size,
            content_type=content_type,
            sha256=sha256,
            kind="video" if kind == "video" else "photo",
            task_state=UPLOAD_TASK_QUEUED,
            status=STATUS_PROCESSING,
        )
        # Legacy page endpoint stays synchronous (frozen pre-T3
        # contract) by waiting for the queued task to finish.
        worker.enqueue(upload_id)
        final = worker.wait_for_upload(upload_id)
        published = (
            final["status"] == STATUS_ACTIVE
            and final["task_state"] == UPLOAD_TASK_DONE
        )
        body = {
            "ok": True,
            "upload_id": upload_id,
            "uploader": label,
            "size_bytes": size,
            "content_type": content_type,
            "published": published,
            "task_state": final["task_state"],
        }
        if not published:
            body["warning"] = (
                "Photo received but could not be published safely; "
                "the host can see it on the event page."
            )
        return JSONResponse(body)

    return app


app = create_app()


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(app, host="0.0.0.0", port=settings.port)


if __name__ == "__main__":
    run()
