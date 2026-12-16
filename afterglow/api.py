# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""JSON API helpers and /api/v1 routes for T2b."""

from __future__ import annotations

import hashlib
import logging
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import sessions
from .config import Settings
from .db import (
    SESSION_OPEN,
    STATUS_ACTIVE,
    UPLOAD_TASK_DONE,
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


def api_error(
    status_code: int, code: str, message: str, **extra
) -> JSONResponse:
    error: dict = {"code": code, "message": message}
    error.update(extra)
    return JSONResponse({"error": error}, status_code=status_code)


def serialize_upload(db: Database, upload: dict) -> dict:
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
        "taken_at": upload.get("taken_at"),
        "created_at": upload["created_at"],
        "task_state": upload.get("task_state", UPLOAD_TASK_DONE),
    }
    if (
        upload["status"] == STATUS_ACTIVE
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


def register_api_routes(
    app: FastAPI,
    db: Database,
    settings: Settings,
    event_unlocked,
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
        _, error = guest_event(request, event_id)
        if error is not None:
            return error
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        upload = db.get_upload(parsed_upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        return {
            "upload_id": upload["id"],
            "task_state": upload.get("task_state", UPLOAD_TASK_DONE),
            "status": upload["status"],
        }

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
        session = db.create_upload_session(
            session_id=sessions.new_session_id(),
            event_id=event_id,
            guest_name=sanitize_label(nickname),
            filename=filename.strip(),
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
        payload = await request.body()
        if len(payload) > session["chunk_size"]:
            return api_error(400, "invalid_request", "Chunk is too large.")
        expected = session["chunk_size"]
        if index == total_chunks - 1:
            expected = session["total_size"] - index * session["chunk_size"]
        if len(payload) > expected:
            return api_error(400, "invalid_request", "Chunk is too large.")
        received = sessions.write_chunk(
            settings.data_dir, event_id, session_id, index, payload
        )
        db.update_session_received(
            session_id,
            sessions.received_bytes(settings.data_dir, event_id, session_id),
        )
        return {"received_chunks": received}

    @app.get("/api/v1/events/{event_id}/uploads/{session_id}")
    def upload_session_status(
        request: Request, event_id: str, session_id: str
    ):
        _, session, error = open_session_or_error(
            request, event_id, session_id
        )
        if error is not None:
            return error
        return {
            "session_id": session["id"],
            "total_size": session["total_size"],
            "chunk_size": session["chunk_size"],
            "received_chunks": sessions.received_chunks(
                settings.data_dir, event_id, session_id
            ),
            "state": "open",
        }

    @app.post("/api/v1/events/{event_id}/uploads/{session_id}/complete")
    async def upload_complete(
        request: Request, event_id: str, session_id: str
    ):
        _, session, error = open_session_or_error(
            request, event_id, session_id
        )
        if error is not None:
            return error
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
                missing=missing,
            )

        directory = sessions.partial_dir(settings.data_dir, event_id, session_id)
        directory.mkdir(parents=True, exist_ok=True)
        assembled = directory / f".assembled-{session_id[:8]}.tmp"
        digest = hashlib.sha256()
        size = 0
        try:
            with assembled.open("wb") as out:
                for index in range(total_chunks):
                    part = sessions.chunk_path(
                        settings.data_dir, event_id, session_id, index
                    )
                    data = part.read_bytes()
                    out.write(data)
                    digest.update(data)
                    size += len(data)
            if size != session["total_size"]:
                return api_error(
                    400, "invalid_request", "Upload size does not match."
                )
            if size == 0:
                return api_error(400, "empty_file", "The uploaded file is empty.")
            with assembled.open("rb") as handle:
                header = handle.read(16)
            kind = detect_kind(header)
            if kind is None:
                return api_error(
                    400,
                    "unsupported_type",
                    "Only JPEG, PNG, HEIC photos and MP4/MOV videos are accepted.",
                )
            if kind == "video":
                if size > settings.max_video_bytes:
                    return api_error(
                        413,
                        "file_too_large",
                        f"File is larger than the {settings.max_video_bytes // (1024 * 1024)} MB limit.",
                    )
                try:
                    validate_video_file(assembled)
                except VideoError:
                    return api_error(
                        400,
                        "unsupported_type",
                        "The uploaded video could not be validated.",
                    )
            elif size > settings.max_upload_bytes:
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
            dest_dir.mkdir(parents=True, exist_ok=True)
            final_path = dest_dir / stored_filename(extension)
            os.replace(assembled, final_path)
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
            )
            sessions.mark_complete(db, session_id)
            sessions.cleanup_partial(settings.data_dir, event_id, session_id)
            upload = db.get_upload(upload_id)
            payload = serialize_upload(db, upload)
            worker.enqueue(upload_id, f"{upload_kind}_pipeline")
            return JSONResponse(payload, status_code=201)
        finally:
            assembled.unlink(missing_ok=True)
