# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""JSON API helpers and /api/v1 routes for T2b."""

from __future__ import annotations

import hashlib
import logging
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import sessions
from . import video as video_module
from .config import Settings
from .db import (
    SESSION_ABORTED,
    SESSION_COMPLETED,
    SESSION_OPEN,
    STATUS_DELETED,
    STATUS_PROCESSING,
    STATUS_PUBLISH_FAILED,
    UPLOAD_TASK_DONE,
    UPLOAD_TASK_FAILED,
    UPLOAD_TASK_PROCESSING,
    UPLOAD_TASK_QUEUED,
    Database,
)
from .uploads import (
    detect_kind,
    file_meta,
    sanitize_label,
    stored_filename,
)
from .video import VideoError, validate_video_file

log = logging.getLogger("afterglow.api")

_VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".qt", ".3gp"}


def api_error(
    status_code: int, code: str, message: str, **extra
) -> JSONResponse:
    error: dict = {"code": code, "message": message}
    error.update(extra)
    return JSONResponse({"error": error}, status_code=status_code)


def serialize_upload(db: Database, upload: dict) -> dict:
    duration_s = upload.get("duration_s")
    if upload.get("kind", "photo") == "video" and duration_s is not None:
        duration_s = round(float(duration_s), 1)
    else:
        duration_s = None
    payload = {
        "id": upload["id"],
        "event_id": upload["event_id"],
        "kind": upload.get("kind", "photo"),
        "status": upload["status"],
        "uploader_label": upload["uploader_label"],
        "original_filename": upload["original_filename"],
        "size_bytes": upload["size_bytes"],
        "content_type": upload["content_type"],
        "width": upload.get("width"),
        "height": upload.get("height"),
        "duration_s": duration_s,
        "taken_at": upload.get("taken_at"),
        "created_at": upload["created_at"],
        "task_state": upload.get("task_state", UPLOAD_TASK_DONE),
    }
    if (
        upload["status"] == "active"
        and upload.get("task_state") == UPLOAD_TASK_DONE
    ):
        media = {}
        for variant in db.list_variants(upload["id"]):
            media[variant["kind"]] = (
                f"/media/{upload['event_id']}/{upload['media_token']}/"
                f"{variant['kind']}"
            )
        if media:
            payload["media"] = media
    return payload


def _parse_json_object(raw) -> dict | None:
    return raw if isinstance(raw, dict) else None


async def _read_body_exact(request: Request, expected: int) -> bytes | None:
    """Read a request body only up to the expected byte count.

    Oversized requests are rejected before buffering the full body in
    memory; both Content-Length and streamed bodies are bounded.
    """
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            if int(content_length) > expected:
                return None
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for piece in request.stream():
        if not piece:
            continue
        total += len(piece)
        if total > expected:
            return None
        chunks.append(piece)
    if total != expected:
        return None
    return b"".join(chunks)


def _looks_like_video(filename: str) -> bool:
    return Path(filename).suffix.lower() in _VIDEO_SUFFIXES


def register_api_routes(
    app: FastAPI,
    db: Database,
    settings: Settings,
    event_unlocked,
    is_admin,
    worker,
) -> None:
    def guest_event(request: Request, event_id: str):
        event = db.get_event(event_id)
        if event is None:
            return None, api_error(404, "not_found", "Not found.")
        if not event_unlocked(request, event):
            return None, api_error(
                401, "passcode_required", "This event requires a passcode."
            )
        return event, None

    def open_session_or_error(
        request: Request, event_id: str, session_id: str
    ):
        event, error = guest_event(request, event_id)
        if error is not None:
            return None, None, error
        session = db.get_upload_session(event_id, session_id)
        if session is None:
            return event, None, api_error(404, "not_found", "Not found.")
        if session["state"] != SESSION_OPEN:
            return event, None, api_error(
                409, "session_closed", "This upload session is closed."
            )
        if sessions.session_expired(session):
            sessions.expire_session(db, settings.data_dir, session)
            return event, None, api_error(
                409, "session_closed", "This upload session has expired."
            )
        if not event["upload_open"]:
            return event, None, api_error(
                403, "uploads_closed", "Uploads are closed for this event."
            )
        return event, session, None

    # -- status (polling) -------------------------------------------

    @app.get("/api/v1/events/{event_id}/uploads/{upload_id}/status")
    def upload_status(request: Request, event_id: str, upload_id: str):
        event = db.get_event(event_id)
        if event is None:
            return api_error(404, "not_found", "Not found.")
        host = settings.admin_configured and is_admin(request)
        if not event_unlocked(request, event):
            return api_error(404, "not_found", "Not found.")
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        upload = db.get_upload(parsed_upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        if not host:
            if upload["status"] in (STATUS_DELETED, STATUS_PUBLISH_FAILED):
                return api_error(404, "not_found", "Not found.")
            if upload.get("task_state", UPLOAD_TASK_DONE) not in (
                UPLOAD_TASK_QUEUED,
                UPLOAD_TASK_PROCESSING,
                UPLOAD_TASK_DONE,
            ):
                return api_error(404, "not_found", "Not found.")
        return {
            "upload_id": upload["id"],
            "task_state": upload.get("task_state", UPLOAD_TASK_DONE),
            "status": upload["status"],
        }

    # -- host retry --------------------------------------------------

    @app.post(
        "/api/v1/admin/events/{event_id}/uploads/{upload_id}/retry"
    )
    def admin_retry_upload(
        request: Request, event_id: str, upload_id: str
    ):
        if not settings.admin_configured:
            return api_error(
                503,
                "admin_unconfigured",
                "Admin password is not configured on the server.",
            )
        if not is_admin(request):
            return api_error(401, "unauthorized", "Host login required.")
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        event = db.get_event(event_id)
        if event is None:
            return api_error(404, "not_found", "Not found.")
        upload = db.get_upload(parsed_upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        if upload["status"] == STATUS_DELETED or not (
            upload.get("task_state", UPLOAD_TASK_DONE) == UPLOAD_TASK_FAILED
            or upload["status"] == STATUS_PUBLISH_FAILED
        ):
            return api_error(
                409, "invalid_state", "This upload is not in a failed state."
            )
        db.set_upload_status(parsed_upload_id, STATUS_PROCESSING)
        task_type = f"{upload.get('kind', 'photo')}_pipeline"
        db.create_task(parsed_upload_id, task_type)
        payload = serialize_upload(db, db.get_upload(parsed_upload_id))
        worker.wake()
        return payload

    # -- chunked uploads --------------------------------------------

    @app.post("/api/v1/events/{event_id}/uploads/init")
    async def upload_init(request: Request, event_id: str):
        event, error = guest_event(request, event_id)
        if error is not None:
            return error
        if not event["upload_open"]:
            return api_error(
                403, "uploads_closed", "Uploads are closed for this event."
            )
        try:
            raw = await request.json()
        except Exception:
            raw = None
        body = _parse_json_object(raw)
        if body is None:
            return api_error(400, "invalid_request", "Invalid request body.")
        filename = body.get("filename")
        total_size = body.get("total_size")
        nickname = body.get("nickname", "")
        if (
            not isinstance(filename, str)
            or not filename.strip()
            or not isinstance(nickname, str)
            or isinstance(total_size, bool)
            or not isinstance(total_size, int)
            or total_size < 0
        ):
            return api_error(400, "invalid_request", "Invalid request body.")
        if total_size > settings.max_video_bytes:
            return api_error(
                413,
                "file_too_large",
                f"File is larger than the {settings.max_video_bytes // (1024 * 1024)} MB limit.",
            )
        clean_filename = filename.strip()
        if (
            _looks_like_video(clean_filename)
            and video_module.missing_media_tools()
        ):
            return api_error(
                503,
                "ffmpeg_unavailable",
                "ffmpeg is not available on the server.",
            )
        session = db.create_upload_session(
            session_id=sessions.new_session_id(),
            event_id=event_id,
            guest_name=sanitize_label(nickname),
            filename=clean_filename,
            total_size=total_size,
            chunk_size=sessions.CHUNK_SIZE,
            expires_at=sessions.new_expiry(),
        )
        return JSONResponse(
            {
                "session_id": session["id"],
                "chunk_size": session["chunk_size"],
                "expires_at": session["expires_at"],
            },
            status_code=201,
        )

    @app.put(
        "/api/v1/events/{event_id}/uploads/{session_id}/chunks/{index}"
    )
    async def upload_chunk(
        request: Request, event_id: str, session_id: str, index: str
    ):
        _, session, error = open_session_or_error(
            request, event_id, session_id
        )
        if error is not None:
            return error
        try:
            parsed_index = int(index)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid chunk index.")
        total_chunks = sessions.chunk_count(session["total_size"])
        if parsed_index < 0 or parsed_index >= total_chunks:
            return api_error(
                400, "invalid_request", "Chunk index out of range."
            )
        index = parsed_index
        expected = session["chunk_size"]
        if index == total_chunks - 1:
            expected = session["total_size"] - index * session["chunk_size"]
        payload = await _read_body_exact(request, expected)
        if payload is None:
            return api_error(
                400, "invalid_request", "Chunk size does not match."
            )
        try:
            received = sessions.write_chunk(
                settings.data_dir, event_id, session_id, index, payload
            )
            db.update_session_received(
                session_id,
                sessions.received_bytes(settings.data_dir, event_id, session_id),
            )
        except OSError:
            return api_error(
                503, "storage_unavailable", "Storage is temporarily unavailable."
            )
        return {"received_chunks": received}

    @app.get("/api/v1/events/{event_id}/uploads/{session_id}")
    def upload_session_status(
        request: Request, event_id: str, session_id: str
    ):
        event, error = guest_event(request, event_id)
        if error is not None:
            return error
        session = db.get_upload_session(event_id, session_id)
        if session is None:
            return api_error(404, "not_found", "Not found.")
        if session["state"] == SESSION_OPEN and sessions.session_expired(session):
            sessions.expire_session(db, settings.data_dir, session)
            session = db.get_upload_session(event_id, session_id)
        return {
            "session_id": session["id"],
            "total_size": session["total_size"],
            "chunk_size": session["chunk_size"],
            "received_chunks": sessions.received_chunks(
                settings.data_dir, event_id, session_id
            ),
            "state": session["state"],
        }

    @app.post("/api/v1/events/{event_id}/uploads/{session_id}/complete")
    async def upload_complete(
        request: Request, event_id: str, session_id: str
    ):
        event, error = guest_event(request, event_id)
        if error is not None:
            return error
        session = db.get_upload_session(event_id, session_id)
        if session is None:
            return api_error(404, "not_found", "Not found.")
        if session["state"] == SESSION_COMPLETED:
            upload_id = session.get("upload_id")
            upload = db.get_upload(upload_id) if upload_id is not None else None
            if upload is not None and upload["event_id"] == event_id:
                return JSONResponse(
                    serialize_upload(db, upload), status_code=201
                )
            return api_error(
                409, "session_closed", "This upload session is closed."
            )
        if session["state"] != SESSION_OPEN:
            return api_error(
                409, "session_closed", "This upload session is closed."
            )
        if sessions.session_expired(session):
            sessions.expire_session(db, settings.data_dir, session)
            return api_error(
                409, "session_closed", "This upload session has expired."
            )
        if not event["upload_open"]:
            return api_error(
                403, "uploads_closed", "Uploads are closed for this event."
            )
        total_chunks = sessions.chunk_count(session["total_size"])
        received = set(
            sessions.received_chunks(settings.data_dir, event_id, session_id)
        )
        missing = [i for i in range(total_chunks) if i not in received]
        if missing:
            return api_error(
                409,
                "chunks_missing",
                "Some chunks are missing.",
                missing_chunks=missing,
            )

        def abort_session() -> None:
            db.set_session_state(session_id, SESSION_ABORTED)
            sessions.cleanup_partial(settings.data_dir, event_id, session_id)

        directory = sessions.partial_dir(settings.data_dir, event_id, session_id)
        assembled = directory / f".assembled-{session_id[:8]}.tmp"
        digest = hashlib.sha256()
        size = 0
        try:
            try:
                directory.mkdir(parents=True, exist_ok=True)
                with assembled.open("wb") as out:
                    for index in range(total_chunks):
                        part = sessions.chunk_path(
                            settings.data_dir, event_id, session_id, index
                        )
                        data = part.read_bytes()
                        out.write(data)
                        digest.update(data)
                        size += len(data)
            except OSError:
                return api_error(
                    503,
                    "storage_unavailable",
                    "Storage is temporarily unavailable.",
                )
            if size != session["total_size"]:
                abort_session()
                return api_error(
                    400, "invalid_request", "Upload size does not match."
                )
            if size == 0:
                abort_session()
                return api_error(400, "empty_file", "The uploaded file is empty.")
            try:
                with assembled.open("rb") as handle:
                    header = handle.read(16)
            except OSError:
                return api_error(
                    503,
                    "storage_unavailable",
                    "Storage is temporarily unavailable.",
                )
            kind = detect_kind(header)
            if kind is None:
                abort_session()
                return api_error(
                    400,
                    "unsupported_type",
                    "Only JPEG, PNG, HEIC photos and MP4/MOV videos are accepted.",
                )
            if kind == "video":
                if video_module.missing_media_tools():
                    return api_error(
                        503,
                        "ffmpeg_unavailable",
                        "ffmpeg is not available on the server.",
                    )
                if size > settings.max_video_bytes:
                    abort_session()
                    return api_error(
                        413,
                        "file_too_large",
                        f"File is larger than the {settings.max_video_bytes // (1024 * 1024)} MB limit.",
                    )
                try:
                    validate_video_file(assembled)
                except VideoError:
                    abort_session()
                    return api_error(
                        400,
                        "unsupported_type",
                        "The uploaded video could not be validated.",
                    )
            elif size > settings.max_upload_bytes:
                abort_session()
                return api_error(
                    413,
                    "file_too_large",
                    f"File is larger than the {settings.max_upload_bytes // (1024 * 1024)} MB limit.",
                )

            upload_kind = "video" if kind == "video" else "photo"
            extension, content_type = file_meta(kind)
            dest_dir = (
                settings.data_dir
                / "events"
                / event_id
                / "uploads"
                / session["guest_name"]
            )
            final_path = dest_dir / stored_filename(extension)
            try:
                dest_dir.mkdir(parents=True, exist_ok=True)
                os.replace(assembled, final_path)
            except OSError:
                return api_error(
                    503,
                    "storage_unavailable",
                    "Storage is temporarily unavailable.",
                )
            relative = final_path.relative_to(settings.data_dir).as_posix()
            upload_id = db.add_upload(
                event_id=event_id,
                uploader_label=session["guest_name"],
                original_filename=session["filename"],
                stored_path=relative,
                size_bytes=size,
                content_type=content_type,
                sha256=digest.hexdigest(),
                kind=upload_kind,
                task_state=UPLOAD_TASK_QUEUED,
                status=STATUS_PROCESSING,
            )
            sessions.mark_complete(db, session_id, upload_id)
            sessions.cleanup_partial(settings.data_dir, event_id, session_id)
            upload = db.get_upload(upload_id)
            payload = serialize_upload(db, upload)
            worker.enqueue(upload_id, f"{upload_kind}_pipeline")
            return JSONResponse(payload, status_code=201)
        finally:
            try:
                assembled.unlink(missing_ok=True)
            except OSError:
                pass
