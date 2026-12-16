# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""JSON API helpers and /api/v1 routes for T2b."""

from __future__ import annotations

from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .db import (
    STATUS_ACTIVE,
    UPLOAD_TASK_DONE,
    Database,
)
from .config import Settings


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


def register_api_routes(
    app: FastAPI,
    db: Database,
    settings: Settings,
    event_unlocked: Callable[[Request, dict], bool],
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

    @app.get("/api/v1/events/{event_id}/uploads/{upload_id}/status")
    def upload_status(request: Request, event_id: str, upload_id: int):
        _, error = guest_event(request, event_id)
        if error is not None:
            return error
        upload = db.get_upload(upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        return {
            "upload_id": upload["id"],
            "task_state": upload.get("task_state", UPLOAD_TASK_DONE),
            "status": upload["status"],
        }
