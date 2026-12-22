# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""JSON API helpers and /api/v1 routes for T2b."""

from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import logging
import os
import queue
import re
import secrets
import threading
import time
import unicodedata
import zipfile
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import layout, pipeline, security, sessions, storage, theme_audio, themes
from . import video as video_module
from .config import Settings
from .db import (
    MESSAGE_ACTIVE,
    MESSAGE_DELETED,
    SESSION_ABORTED,
    SESSION_COMPLETED,
    SESSION_COMPLETING,
    SESSION_OPEN,
    STATUS_ACTIVE,
    STATUS_DELETED,
    STATUS_PROCESSING,
    STATUS_PUBLISH_FAILED,
    UPLOAD_TASK_DONE,
    UPLOAD_TASK_FAILED,
    UPLOAD_TASK_PROCESSING,
    UPLOAD_TASK_QUEUED,
    Database,
    parse_upload_since,
)
from .uploads import (
    detect_kind,
    file_meta,
    sanitize_label,
    stored_filename,
)
from .video import VideoError, validate_video_file

log = logging.getLogger("afterglow.api")

# ZIP entry name cap: long enough for any normal camera file name, short
# enough to extract on Windows (260-char total path limit).
ZIP_COMPONENT_MAX = 120
_ZIP_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')

_VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".qt", ".3gp"}
_MAX_OPEN_SESSIONS_PER_IP_PER_EVENT = 8
_UPLOAD_INIT_RATE_LIMIT = 60


def api_error(
    status_code: int, code: str, message: str, **extra
) -> JSONResponse:
    error: dict = {"code": code, "message": message}
    error.update(extra)
    return JSONResponse({"error": error}, status_code=status_code)


def _upload_media_ready(upload: dict) -> bool:
    return (
        upload["status"] == "active"
        and upload.get("task_state") == UPLOAD_TASK_DONE
    )


def _upload_failed(upload: dict) -> bool:
    return upload["status"] == STATUS_PUBLISH_FAILED or (
        upload.get("task_state") == UPLOAD_TASK_FAILED
        and upload["status"] != STATUS_DELETED
    )


def _serialize_upload_payload(
    upload: dict,
    *,
    host: bool,
    liked: bool,
    variants: list[dict],
    failure_error: str | None,
) -> dict:
    duration_s = upload.get("duration_s")
    if upload.get("kind", "photo") in ("video", "live") and duration_s is not None:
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
        "ready_at": upload.get("ready_at"),
        "task_state": upload.get("task_state", UPLOAD_TASK_DONE),
        "featured": bool(upload.get("featured")),
        "like_count": int(upload.get("like_count") or 0),
        "liked": liked,
    }
    if _upload_media_ready(upload):
        media = {}
        for variant in variants:
            media[variant["kind"]] = (
                f"/media/{upload['event_id']}/{upload['media_token']}/"
                f"{variant['kind']}"
            )
        if media:
            payload["media"] = media
    if host:
        if _upload_failed(upload):
            payload["failure_code"] = (
                failure_error
                if failure_error in pipeline.FAILURE_CODES
                else "unknown"
            )
        else:
            payload["failure_code"] = None
        payload["original_url"] = (
            f"/media/{upload['event_id']}/{upload['media_token']}/original"
            if upload["status"] != STATUS_DELETED and upload.get("media_token")
            else None
        )
    return payload


def serialize_upload(
    db: Database,
    upload: dict,
    *,
    host: bool = False,
    guest_key: str | None = None,
) -> dict:
    return _serialize_upload_payload(
        upload,
        host=host,
        liked=db.has_liked(upload["id"], guest_key),
        variants=(
            db.list_variants(upload["id"])
            if _upload_media_ready(upload)
            else []
        ),
        failure_error=(
            db.get_last_task_error(upload["id"])
            if host and _upload_failed(upload)
            else None
        ),
    )


def serialize_uploads(
    db: Database,
    uploads: list[dict],
    *,
    host: bool = False,
    guest_key: str | None = None,
) -> list[dict]:
    """Batch serialize_upload: one likes query, variants query and failure
    query for the whole page instead of two or three per upload."""
    rows = list(uploads)
    if not rows:
        return []
    ids = [int(row["id"]) for row in rows]
    media_ids = [row["id"] for row in rows if _upload_media_ready(row)]
    variants = db.list_variants_for_uploads(media_ids)
    liked_ids = db.liked_upload_ids(guest_key, ids)
    failed_ids = [row["id"] for row in rows if host and _upload_failed(row)]
    errors = db.last_task_errors(failed_ids) if failed_ids else {}
    return [
        _serialize_upload_payload(
            row,
            host=host,
            liked=int(row["id"]) in liked_ids,
            variants=variants.get(int(row["id"]), []),
            failure_error=errors.get(int(row["id"])),
        )
        for row in rows
    ]


def serialize_message(message: dict) -> dict:
    return {
        "id": message["id"],
        "event_id": message["event_id"],
        "author_label": message["author_label"],
        "body": message["body"],
        "status": message["status"],
        "created_at": message["created_at"],
    }


def clean_message_body(raw: str) -> str | None:
    """Strip Cc control chars, trim, then require 1-500 chars (no truncation)."""
    text = "".join(
        ch for ch in raw if unicodedata.category(ch) != "Cc"
    ).strip()
    if not text or len(text) > 500:
        return None
    return text


class _ZipClientGone(Exception):
    pass


class _ZipQueueWriter:
    """Minimal unseekable stream that hands zip bytes to an async consumer.

    zipfile only needs write/tell; backpressure via a bounded queue keeps
    memory flat regardless of how many large originals are in the archive.
    """

    def __init__(self, maxsize: int = 8) -> None:
        self.queue: queue.Queue = queue.Queue(maxsize=maxsize)
        self.pos = 0
        self.aborted = threading.Event()

    def write(self, data) -> int:
        if not data:
            return 0
        chunk = bytes(data)
        while not self.aborted.is_set():
            try:
                self.queue.put(("data", chunk), timeout=0.5)
                self.pos += len(chunk)
                return len(chunk)
            except queue.Full:
                continue
        raise _ZipClientGone()

    def tell(self) -> int:
        return self.pos

    def flush(self) -> None:
        pass

    def seekable(self) -> bool:
        return False

    def seek(self, *args) -> None:
        raise io.UnsupportedOperation("seek")


# Windows device names are reserved even with an extension (CON.jpg).
_ZIP_RESERVED_NAMES = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def _zip_component(raw: str, fallback: str) -> str:
    """One safe ZIP path component, valid when extracted on Windows too.

    Windows rejects <>:"/\\|?* and control characters in file names, reserves
    device names even with an extension, and can choke on very long names, so
    the component is sanitized, stripped of trailing dots/spaces, capped while
    keeping its extension, and reserved names get a trailing underscore.
    """
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _ZIP_INVALID_CHARS.sub("_", name)
    cleaned = "".join(ch for ch in cleaned if ch.isprintable()).strip()
    cleaned = cleaned.rstrip(". ") or fallback
    if len(cleaned) > ZIP_COMPONENT_MAX:
        suffix = Path(cleaned).suffix[:16]
        room = ZIP_COMPONENT_MAX - len(suffix)
        stem = cleaned[:room].rstrip(". ") or "file"
        cleaned = stem + suffix
    head, dot, rest = cleaned.partition(".")
    if head.upper() in _ZIP_RESERVED_NAMES:
        cleaned = head + "_" + (dot + rest if dot else "")
    return cleaned


def stream_zip_export(uploads: list[dict], upload_dir: Path):
    """Return an async byte iterator producing a ZIP without buffering it."""
    writer = _ZipQueueWriter()

    def produce() -> None:
        try:
            with zipfile.ZipFile(
                writer,
                "w",
                compression=zipfile.ZIP_STORED,
                allowZip64=True,
            ) as archive:
                for upload in uploads:
                    path = upload_dir / upload["stored_path"]
                    if not path.is_file():
                        continue
                    folder = _zip_component(upload["uploader_label"], "guest")
                    filename = (
                        f"{upload['id']}_"
                        f"{_zip_component(upload['original_filename'], 'file')}"
                    )
                    archive.write(path, f"{folder}/{filename}")
                    if upload.get("kind") == "live" and upload.get("motion_path"):
                        motion_path = upload_dir / upload["motion_path"]
                        if motion_path.is_file():
                            motion_ext = motion_path.suffix or ".mp4"
                            motion_name = (
                                f"{Path(filename).stem}_motion{motion_ext}"
                            )
                            archive.write(
                                motion_path, f"{folder}/{motion_name}"
                            )
        except _ZipClientGone:
            pass
        except Exception:
            log.exception("zip export closed unexpectedly")
        finally:
            try:
                writer.queue.put(("done", None), timeout=1.0)
            except Exception:
                pass

    threading.Thread(
        target=produce, name="afterglow-zip-export", daemon=True
    ).start()

    async def iterate():
        try:
            while True:
                kind, payload = await asyncio.to_thread(writer.queue.get)
                if kind == "done":
                    break
                yield payload
        finally:
            writer.aborted.set()
            try:
                while True:
                    writer.queue.get_nowait()
            except queue.Empty:
                pass

    return iterate()


def serialize_event(
    event: dict,
    *,
    include_stats: bool = False,
    guest_urls: dict | None = None,
    include_failed_count: bool = False,
    include_detail_stats: bool = False,
) -> dict:
    payload = {
        "id": event["id"],
        "name": event["name"],
        "created_at": event["created_at"],
        "upload_open": bool(event.get("upload_open")),
        "requires_passcode": bool(event.get("passcode_hash")),
        "strip_metadata": bool(event.get("strip_metadata", 1)),
        "upload_count": int(event.get("upload_count") or 0),
        "archived": bool(event.get("archived")),
        "message_count": int(event.get("message_count") or 0),
        "theme": event.get("theme") or themes.DEFAULT_THEME,
        "bgm_enabled": bool(event.get("bgm_enabled", 1)),
    }
    if include_stats:
        payload["photo_count"] = int(event.get("photo_count") or 0)
        payload["video_count"] = int(event.get("video_count") or 0)
        payload["last_upload_at"] = event.get("last_upload_at")
    if guest_urls is not None:
        payload["guest_urls"] = guest_urls
    if include_failed_count:
        payload["failed_count"] = int(event.get("failed_count") or 0)
    if include_detail_stats:
        payload["storage_bytes"] = int(event.get("storage_bytes") or 0)
        payload["uploader_count"] = int(event.get("uploader_count") or 0)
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


def _video_unavailable_message() -> str:
    missing = video_module.missing_media_tools()
    if "libx264" in missing and "ffmpeg" not in missing:
        return "The video encoder (libx264) is not available on the server."
    return "ffmpeg is not available on the server."


class RateLimiter:
    """In-memory per-key sliding-window limiter (single container)."""

    def __init__(self, window_s: float = 60.0) -> None:
        self.window_s = window_s
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self._last_sweep: float | None = None

    def _sweep_expired(self, cutoff: float) -> None:
        for key in list(self._hits):
            alive = [stamp for stamp in self._hits[key] if stamp > cutoff]
            if alive:
                self._hits[key] = alive
            else:
                del self._hits[key]

    def allow(self, key: str, limit: int, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_s
        with self._lock:
            if (
                self._last_sweep is None
                or current < self._last_sweep
                or current - self._last_sweep >= self.window_s
                or len(self._hits) > 1024
            ):
                self._sweep_expired(cutoff)
                self._last_sweep = current
            hits = [
                stamp
                for stamp in self._hits.get(key, [])
                if stamp > cutoff
            ]
            if len(hits) >= limit:
                self._hits[key] = hits
                return False
            hits.append(current)
            self._hits[key] = hits
            return True


def _assemble_chunks(
    data_dir: Path,
    event_id: str,
    session_id: str,
    total_chunks: int,
    db: Database,
    assembled: Path,
) -> tuple[int, str]:
    """Concatenate the received chunk files into ``assembled`` and hash them.

    Runs in the thread pool: assembling a 500 MB video must not block the
    event loop. Returns ``(size, sha256_hex)``; raises OSError like the
    previous inline loop so the caller keeps its error mapping.
    """
    digest = hashlib.sha256()
    size = 0
    assembled.parent.mkdir(parents=True, exist_ok=True)
    # Resolve the partial directory once: chunk_path would look up the event
    # (twice) per chunk, i.e. thousands of SQLite connections for a large
    # video. The file name stays exactly <index>.part.
    directory = sessions.partial_dir(data_dir, event_id, session_id, db=db)
    with assembled.open("wb") as out:
        for index in range(total_chunks):
            data = (directory / f"{index}.part").read_bytes()
            out.write(data)
            digest.update(data)
            size += len(data)
    return size, digest.hexdigest()


def register_api_routes(
    app: FastAPI,
    db: Database,
    settings: Settings,
    event_unlocked,
    is_admin,
    worker,
    guest_secret: str,
) -> None:
    limiter = RateLimiter()
    app.state.rate_limiter = limiter
    app.state.guest_secret = guest_secret
    # Event cookies are signed with the admin password when configured; with
    # no admin password they use the persistent guest secret so passcode
    # events stay unlockable (validation in main.event_unlocked uses the
    # same expression).
    event_secret = settings.admin_password or guest_secret
    storage_cache: dict = {"at": 0.0, "payload": None}
    storage_lock = threading.Lock()
    init_ip_lock = threading.Lock()
    init_sessions_by_ip: dict[tuple[str, str], set[str]] = {}
    # Received chunks/bytes per upload session, maintained incrementally so a
    # chunk PUT does not re-list the partial directory and stat every chunk on
    # every request (500 MB at 256 KB is ~2000 chunks). Rebuilt from disk once
    # after a restart; the complete endpoint still validates against the real
    # files, so this cache is never the source of truth for completeness.
    received_cache: dict[str, dict] = {}
    received_lock = threading.Lock()
    RECEIVED_CACHE_MAX = 1024

    def drop_received_state(session_id: str) -> None:
        with received_lock:
            received_cache.pop(session_id, None)

    def received_state(session: dict) -> dict:
        session_id = session["id"]
        with received_lock:
            entry = received_cache.get(session_id)
        if entry is not None:
            return entry
        chunks = sessions.received_chunks(
            settings.upload_dir, session["event_id"], session_id, db=db
        )
        directory = sessions.partial_dir(
            settings.upload_dir, session["event_id"], session_id, db=db
        )
        total = 0
        for chunk_index in chunks:
            try:
                total += (directory / f"{chunk_index}.part").stat().st_size
            except OSError:
                pass
        entry = {"chunks": set(chunks), "bytes": total}
        with received_lock:
            entry = received_cache.setdefault(session_id, entry)
        # One-time resync of the DB column after a restart.
        db.update_session_received(session_id, entry["bytes"])
        return entry

    def prune_received_state() -> None:
        with received_lock:
            if len(received_cache) <= RECEIVED_CACHE_MAX:
                return
        unfinished = {
            row["id"]
            for state in (SESSION_OPEN, SESSION_COMPLETING)
            for row in db.list_sessions(state=state)
        }
        with received_lock:
            for session_id in list(received_cache):
                if session_id not in unfinished:
                    del received_cache[session_id]

    def client_ip(request: Request) -> str:
        peer = request.client.host if request.client else "unknown"
        if settings.trusted_proxy_cidrs:
            try:
                peer_ip = ipaddress.ip_address(peer)
            except ValueError:
                peer_ip = None
            if peer_ip is not None and any(
                peer_ip in network for network in settings.trusted_proxy_cidrs
            ):
                forwarded = request.headers.get("x-forwarded-for")
                if forwarded:
                    first = forwarded.split(",", 1)[0].strip()
                    if first:
                        try:
                            return str(ipaddress.ip_address(first))
                        except ValueError:
                            pass
        return peer

    def rate_limit_error():
        return api_error(
            429, "rate_limited", "Too many attempts. Try again later."
        )

    def admin_gate_api(request: Request):
        if not settings.admin_configured:
            return api_error(
                503,
                "admin_unconfigured",
                "Admin password is not configured on the server.",
            )
        if not is_admin(request):
            return api_error(401, "unauthorized", "Host login required.")
        return None

    def guest_urls(request: Request, event_id: str) -> dict:
        lan = (
            f"{settings.lan_base_url}/e/{event_id}"
            if settings.lan_base_url
            else str(request.base_url).rstrip("/") + f"/e/{event_id}"
        )
        public = (
            f"{settings.public_base_url}/e/{event_id}"
            if settings.public_base_url
            else ""
        )
        return {"lan": lan, "public": public}

    def parse_upload_pagination(
        request: Request,
        *,
        default_limit: int = 100,
        max_limit: int = 500,
    ):
        params = request.query_params

        def parse_int(name: str, default: int | None = None):
            raw = params.get(name)
            if raw is None:
                return default
            value = int(raw)
            if value < 0:
                raise ValueError
            return value

        try:
            limit = parse_int("limit", default_limit)
            if params.get("since") is not None:
                since = parse_upload_since(params.get("since"))
                if since is None:
                    raise ValueError
                cursor = None
            elif params.get("sort") == "hot" and params.get("cursor") is not None:
                since = None
                raw_cursor = str(params.get("cursor"))
                likes_raw, sep, id_raw = raw_cursor.partition("|")
                if not sep:
                    raise ValueError
                hot_likes = int(likes_raw)
                hot_id = int(id_raw)
                if hot_likes < 0 or hot_id < 0:
                    raise ValueError
                cursor = (hot_likes, hot_id)
            else:
                since = None
                cursor = parse_int("cursor")
        except (TypeError, ValueError):
            return None, None, None, api_error(
                400, "invalid_request", "Invalid pagination parameters."
            )
        if limit is None or limit < 1:
            return None, None, None, api_error(
                400, "invalid_request", "Invalid pagination parameters."
            )
        return cursor, since, min(limit, max_limit), None

    def parse_pagination(
        request: Request,
        *,
        allow_since: bool = False,
        default_limit: int = 100,
        max_limit: int = 500,
    ):
        params = request.query_params

        def parse_int(name: str, default: int | None = None):
            raw = params.get(name)
            if raw is None:
                return default
            value = int(raw)
            if value < 0:
                raise ValueError
            return value

        try:
            limit = parse_int("limit", default_limit)
            if allow_since and params.get("since") is not None:
                # since takes precedence over cursor and switches to
                # id-ascending incremental mode.
                since = parse_int("since")
                cursor = None
            else:
                since = None
                cursor = parse_int("cursor")
        except (TypeError, ValueError):
            return None, None, None, api_error(
                400, "invalid_request", "Invalid pagination parameters."
            )
        if limit is None or limit < 1:
            return None, None, None, api_error(
                400, "invalid_request", "Invalid pagination parameters."
            )
        return cursor, since, min(limit, max_limit), None

    def guest_event(request: Request, event_id: str):
        event = db.get_event(event_id)
        if event is None:
            return None, api_error(404, "not_found", "Not found.")
        if not event_unlocked(request, event):
            return None, api_error(
                401, "passcode_required", "This event requires a passcode."
            )
        return event, None

    def guest_readable_event(request: Request, event_id: str):
        """Anti-enumerating read/message gate: missing and locked both 404."""
        event = db.get_event(event_id)
        if event is None or not event_unlocked(request, event):
            return None, api_error(404, "not_found", "Not found.")
        return event, None

    def guest_key_for(request: Request, event_id: str) -> str | None:
        return security.guest_key_from_cookie(
            guest_secret,
            event_id,
            request.cookies.get(security.guest_cookie_name(event_id)),
        )

    def resolve_guest_key(
        request: Request, event_id: str
    ) -> tuple[str, bool]:
        existing = guest_key_for(request, event_id)
        if existing:
            return existing, False
        return security.new_guest_key(), True

    def attach_guest_cookie(
        response: Response, event_id: str, guest_key: str
    ) -> None:
        response.set_cookie(
            security.guest_cookie_name(event_id),
            security.guest_cookie_value(
                guest_secret,
                event_id,
                guest_key,
                days=settings.admin_session_days,
            ),
            max_age=settings.admin_session_days * 86400,
            secure=settings.cookie_secure_enabled,
            httponly=True,
            samesite="lax",
        )

    def serialize_theme_music(theme: str, row: dict | None) -> dict | None:
        if row is None:
            return None
        return {
            "theme": theme,
            "original_name": row["original_name"],
            "duration_sec": float(row["duration_sec"]),
            "size_bytes": int(row["size_bytes"]),
            "updated_at": row["updated_at"],
        }

    def theme_music_dir() -> Path:
        return settings.upload_dir / themes.THEME_MUSIC_DIR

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
            sessions.expire_session(db, settings.upload_dir, session)
            drop_received_state(session_id)
            return event, None, api_error(
                409, "session_closed", "This upload session has expired."
            )
        if not event["upload_open"]:
            return event, None, api_error(
                403, "uploads_closed", "Uploads are closed for this event."
            )
        return event, session, None

    # -- admin auth --------------------------------------------------

    @app.post("/api/v1/admin/login")
    async def admin_login(request: Request):
        if not settings.admin_configured:
            return api_error(
                503,
                "admin_unconfigured",
                "Admin password is not configured on the server.",
            )
        if not limiter.allow(f"login:{client_ip(request)}", 5):
            return rate_limit_error()
        try:
            raw = await request.json()
        except Exception:
            raw = None
        body = _parse_json_object(raw)
        if body is None or not isinstance(body.get("password"), str):
            return api_error(400, "invalid_request", "Invalid request body.")
        import hmac as _hmac

        if not _hmac.compare_digest(
            body["password"].encode("utf-8"),
            settings.admin_password.encode("utf-8"),
        ):
            return api_error(401, "invalid_password", "Incorrect password.")
        response = Response(status_code=204)
        response.set_cookie(
            security.ADMIN_COOKIE,
            security.admin_cookie_value(
                settings.admin_password, days=settings.admin_session_days
            ),
            max_age=settings.admin_session_days * 86400,
            secure=settings.cookie_secure_enabled,
            httponly=True,
            samesite="lax",
        )
        return response

    @app.post("/api/v1/admin/logout")
    def admin_logout():
        response = Response(status_code=204)
        response.delete_cookie(
            security.ADMIN_COOKIE,
            secure=settings.cookie_secure_enabled,
            httponly=True,
            samesite="lax",
        )
        return response

    # -- admin events -----------------------------------------------

    @app.get("/api/v1/admin/events")
    def admin_list_events(request: Request):
        error = admin_gate_api(request)
        if error is not None:
            return error
        events = [
            serialize_event(
                event, include_stats=True, include_failed_count=True
            )
            for event in db.list_events()
        ]
        return {"events": events}

    @app.post("/api/v1/admin/events")
    async def admin_create_event(request: Request):
        error = admin_gate_api(request)
        if error is not None:
            return error
        try:
            raw = await request.json()
        except Exception:
            raw = None
        body = _parse_json_object(raw)
        if body is None:
            return api_error(400, "invalid_request", "Invalid request body.")
        name = body.get("name")
        if not isinstance(name, str) or not name.strip():
            return api_error(400, "invalid_name", "Event name is required.")
        passcode = body.get("passcode", "")
        if passcode is None:
            passcode = ""
        if not isinstance(passcode, str):
            return api_error(400, "invalid_request", "Invalid request body.")
        strip_metadata = body.get("strip_metadata", True)
        if not isinstance(strip_metadata, bool):
            return api_error(400, "invalid_request", "Invalid request body.")
        theme = body.get("theme", themes.DEFAULT_THEME)
        if not isinstance(theme, str) or not themes.is_theme(theme):
            return api_error(422, "invalid_theme", "Invalid theme.")
        bgm_enabled = body.get("bgm_enabled", True)
        if not isinstance(bgm_enabled, bool):
            return api_error(400, "invalid_request", "Invalid request body.")
        passcode_hash = (
            security.hash_passcode(passcode) if passcode else None
        )
        event = db.create_event(
            security.new_event_id(),
            name.strip(),
            passcode_hash,
            strip_metadata=strip_metadata,
            theme=theme,
            bgm_enabled=bgm_enabled,
        )
        return JSONResponse(
            serialize_event(
                event,
                include_stats=True,
                guest_urls=guest_urls(request, event["id"]),
                include_failed_count=True,
            ),
            status_code=201,
        )

    @app.get("/api/v1/admin/events/{event_id}")
    def admin_event_detail(request: Request, event_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        event = db.get_event_overview(event_id)
        if event is None:
            return api_error(404, "not_found", "Not found.")
        return serialize_event(
            event,
            include_stats=True,
            guest_urls=guest_urls(request, event_id),
            include_failed_count=True,
            include_detail_stats=True,
        )

    @app.patch("/api/v1/admin/events/{event_id}")
    async def admin_patch_event(request: Request, event_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        try:
            raw = await request.json()
        except Exception:
            raw = None
        body = _parse_json_object(raw)
        if body is None:
            return api_error(400, "invalid_request", "Invalid request body.")
        theme = body.get("theme") if "theme" in body else None
        if "theme" in body and (
            not isinstance(theme, str) or not themes.is_theme(theme)
        ):
            return api_error(422, "invalid_theme", "Invalid theme.")
        bgm_enabled = (
            body.get("bgm_enabled") if "bgm_enabled" in body else None
        )
        if "bgm_enabled" in body and not isinstance(bgm_enabled, bool):
            return api_error(400, "invalid_request", "Invalid request body.")
        db.update_event_theme(
            event_id, theme=theme, bgm_enabled=bgm_enabled
        )
        return serialize_event(
            db.get_event_overview(event_id),
            include_stats=True,
            guest_urls=guest_urls(request, event_id),
            include_failed_count=True,
            include_detail_stats=True,
        )

    @app.get("/api/v1/admin/storage")
    def admin_storage(request: Request):
        error = admin_gate_api(request)
        if error is not None:
            return error
        now = time.monotonic()
        cached = storage_cache.get("payload")
        if cached is None or now - float(storage_cache.get("at", 0.0)) >= 60.0:
            with storage_lock:
                now = time.monotonic()
                cached = storage_cache.get("payload")
                if cached is None or now - float(storage_cache.get("at", 0.0)) >= 60.0:
                    cached = storage.compute_storage(db, settings)
                    storage_cache["payload"] = cached
                    storage_cache["at"] = now
        return cached

    @app.get("/api/v1/admin/theme-music")
    def admin_list_theme_music(request: Request):
        error = admin_gate_api(request)
        if error is not None:
            return error
        rows = db.list_theme_music()
        return {
            "themes": {
                theme: serialize_theme_music(theme, rows.get(theme))
                for theme in themes.THEMES
            },
            "order": list(themes.THEMES),
        }

    @app.post("/api/v1/admin/theme-music/{theme}")
    async def admin_upload_theme_music(request: Request, theme: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        if not themes.is_theme(theme):
            return api_error(422, "invalid_theme", "Invalid theme.")
        try:
            form = await request.form()
        except Exception:
            return api_error(400, "invalid_request", "Invalid multipart body.")
        upload = None
        for _key, value in form.multi_items():
            if (
                hasattr(value, "filename")
                and hasattr(value, "read")
                and getattr(value, "filename", None)
            ):
                upload = value
                break
        if upload is None:
            return api_error(422, "invalid_audio", "Upload an mp3 or m4a file.")
        filename = str(upload.filename or "")
        try:
            data = await upload.read(themes.THEME_MUSIC_MAX_BYTES + 1)
        except Exception:
            return api_error(422, "invalid_audio", "Upload an mp3 or m4a file.")
        if len(data) > themes.THEME_MUSIC_MAX_BYTES:
            return api_error(
                413,
                "file_too_large",
                "Audio file is larger than the 20 MB limit.",
            )
        try:
            meta = theme_audio.validate_uploaded_audio(filename, data)
        except video_module.AudioError:
            return api_error(
                422, "invalid_audio", "Only valid mp3 or m4a audio files are accepted."
            )
        except ValueError:
            return api_error(
                422, "invalid_audio", "Only valid mp3 or m4a audio files are accepted."
            )
        directory = theme_music_dir()
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            return api_error(
                503, "storage_unavailable", "Storage is temporarily unavailable."
            )
        incoming = directory / f".incoming-{secrets.token_hex(8)}.tmp"
        try:
            incoming.write_bytes(data)
            try:
                # ffprobe is a blocking subprocess: keep it off the event loop
                # so other guests' polls/uploads are not frozen meanwhile.
                probe = await run_in_threadpool(video_module.probe_audio, incoming)
            except video_module.AudioError:
                return api_error(
                    422,
                    "invalid_audio",
                    "The uploaded file does not contain a readable audio stream.",
                )
            stored_name = (
                f"{theme}-{secrets.token_hex(8)}.{meta['extension']}"
            )
            target = directory / stored_name
            os.replace(incoming, target)
        except OSError:
            incoming.unlink(missing_ok=True)
            return api_error(
                503, "storage_unavailable", "Storage is temporarily unavailable."
            )
        old = db.get_theme_music(theme)
        try:
            row = db.upsert_theme_music(
                theme=theme,
                stored_name=stored_name,
                original_name=meta["original_name"],
                size_bytes=len(data),
                duration_sec=probe["duration_s"],
            )
        except Exception:
            target.unlink(missing_ok=True)
            incoming.unlink(missing_ok=True)
            return api_error(
                503, "storage_unavailable", "Storage is temporarily unavailable."
            )
        incoming.unlink(missing_ok=True)
        if old is not None and old["stored_name"] != stored_name:
            (directory / old["stored_name"]).unlink(missing_ok=True)
        return JSONResponse(
            serialize_theme_music(theme, row),
            status_code=200 if old is not None else 201,
        )

    @app.delete("/api/v1/admin/theme-music/{theme}")
    def admin_delete_theme_music(request: Request, theme: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        if not themes.is_theme(theme):
            return api_error(422, "invalid_theme", "Invalid theme.")
        old = db.delete_theme_music(theme)
        if old is not None:
            try:
                (theme_music_dir() / old["stored_name"]).unlink(missing_ok=True)
            except OSError:
                pass
        return Response(status_code=204)

    @app.post("/api/v1/admin/events/{event_id}/toggle-upload")
    def admin_toggle_upload(request: Request, event_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        event = db.get_event(event_id)
        if event is None:
            return api_error(404, "not_found", "Not found.")
        new_open = not bool(event["upload_open"])
        db.set_upload_open(event_id, new_open)
        if not new_open:
            sessions.abort_event_sessions(db, settings.upload_dir, event_id)
        return {"upload_open": new_open}

    @app.post("/api/v1/admin/events/{event_id}/archive")
    def admin_archive_event(request: Request, event_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        db.set_event_archived(event_id, True)
        sessions.abort_event_sessions(db, settings.upload_dir, event_id)
        return serialize_event(
            db.get_event_overview(event_id),
            include_stats=True,
            guest_urls=guest_urls(request, event_id),
            include_failed_count=True,
            include_detail_stats=True,
        )

    @app.post("/api/v1/admin/events/{event_id}/unarchive")
    def admin_unarchive_event(request: Request, event_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        db.set_event_archived(event_id, False)
        return serialize_event(
            db.get_event_overview(event_id),
            include_stats=True,
            guest_urls=guest_urls(request, event_id),
            include_failed_count=True,
            include_detail_stats=True,
        )

    @app.post(
        "/api/v1/admin/events/{event_id}/uploads/{upload_id}/feature"
    )
    def admin_feature_upload(
        request: Request, event_id: str, upload_id: str
    ):
        error = admin_gate_api(request)
        if error is not None:
            return error
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        upload = db.get_upload(parsed_upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        db.set_upload_featured(parsed_upload_id, True)
        return serialize_upload(
            db, db.get_upload(parsed_upload_id), host=True
        )

    @app.post(
        "/api/v1/admin/events/{event_id}/uploads/{upload_id}/unfeature"
    )
    def admin_unfeature_upload(
        request: Request, event_id: str, upload_id: str
    ):
        error = admin_gate_api(request)
        if error is not None:
            return error
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        upload = db.get_upload(parsed_upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        db.set_upload_featured(parsed_upload_id, False)
        return serialize_upload(
            db, db.get_upload(parsed_upload_id), host=True
        )

    @app.post(
        "/api/v1/admin/events/{event_id}/uploads/{upload_id}/likes/reset"
    )
    def admin_reset_likes(request: Request, event_id: str, upload_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        upload = db.get_upload(parsed_upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        count = db.reset_likes(parsed_upload_id)
        return {"upload_id": parsed_upload_id, "like_count": count}

    @app.get("/api/v1/admin/events/{event_id}/export.zip")
    def admin_export_zip(request: Request, event_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        uploads = [
            upload
            for upload in db.list_active_uploads(event_id)
            if (settings.upload_dir / upload["stored_path"]).is_file()
        ]
        if not uploads:
            return api_error(404, "not_found", "Not found.")
        return StreamingResponse(
            stream_zip_export(uploads, settings.upload_dir),
            media_type="application/zip",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="afterglow-{event_id}.zip"'
                ),
                "Cache-Control": "private",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/v1/admin/events/{event_id}/uploads")
    def admin_list_uploads(request: Request, event_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        cursor, since, limit, error = parse_upload_pagination(request)
        if error is not None:
            return error
        uploader = request.query_params.get("uploader")
        rows, next_cursor, next_since = db.list_uploads_page(
            event_id,
            cursor=cursor,
            since=since,
            limit=limit,
            uploader=uploader,
        )
        return {
            "uploads": serialize_uploads(db, rows, host=True),
            "next_cursor": next_cursor,
            "next_since": next_since,
        }

    @app.post(
        "/api/v1/admin/events/{event_id}/uploads/{upload_id}/delete"
    )
    def admin_delete_upload(
        request: Request, event_id: str, upload_id: str
    ):
        error = admin_gate_api(request)
        if error is not None:
            return error
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        upload = db.get_upload(parsed_upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        pipeline.delete_upload(db, settings.upload_dir, parsed_upload_id)
        return serialize_upload(
            db, db.get_upload(parsed_upload_id), host=True
        )

    @app.post(
        "/api/v1/admin/events/{event_id}/uploads/{upload_id}/restore"
    )
    def admin_restore_upload(
        request: Request, event_id: str, upload_id: str
    ):
        error = admin_gate_api(request)
        if error is not None:
            return error
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        upload = db.get_upload(parsed_upload_id)
        if upload is None or upload["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        db.set_upload_status(parsed_upload_id, STATUS_ACTIVE)
        worker.enqueue(
            parsed_upload_id, f"{upload.get('kind', 'photo')}_pipeline"
        )
        worker.wait_for_upload(parsed_upload_id)
        return serialize_upload(
            db, db.get_upload(parsed_upload_id), host=True
        )

    # -- admin messages (T4) -----------------------------------------

    @app.get("/api/v1/admin/events/{event_id}/messages")
    def admin_list_messages(request: Request, event_id: str):
        error = admin_gate_api(request)
        if error is not None:
            return error
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        cursor, since, limit, error = parse_pagination(
            request, allow_since=True, default_limit=30, max_limit=100
        )
        if error is not None:
            return error
        status = request.query_params.get("status", "all")
        if status not in ("active", "deleted", "all"):
            return api_error(400, "invalid_request", "Invalid status filter.")
        rows, next_cursor = db.list_messages_page(
            event_id,
            cursor=cursor,
            since=since,
            limit=limit,
            status=None if status == "all" else status,
        )
        return {
            "messages": [serialize_message(row) for row in rows],
            "next_cursor": next_cursor,
        }

    @app.post(
        "/api/v1/admin/events/{event_id}/messages/{message_id}/delete"
    )
    def admin_delete_message(
        request: Request, event_id: str, message_id: str
    ):
        error = admin_gate_api(request)
        if error is not None:
            return error
        try:
            parsed_message_id = int(message_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid message id.")
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        message = db.get_message(parsed_message_id)
        if message is None or message["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        db.set_message_status(parsed_message_id, MESSAGE_DELETED)
        return serialize_message(db.get_message(parsed_message_id))

    @app.post(
        "/api/v1/admin/events/{event_id}/messages/{message_id}/restore"
    )
    def admin_restore_message(
        request: Request, event_id: str, message_id: str
    ):
        error = admin_gate_api(request)
        if error is not None:
            return error
        try:
            parsed_message_id = int(message_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid message id.")
        if db.get_event(event_id) is None:
            return api_error(404, "not_found", "Not found.")
        message = db.get_message(parsed_message_id)
        if message is None or message["event_id"] != event_id:
            return api_error(404, "not_found", "Not found.")
        db.set_message_status(parsed_message_id, MESSAGE_ACTIVE)
        return serialize_message(db.get_message(parsed_message_id))

    # -- guest event info / unlock / gallery ------------------------

    @app.get("/api/v1/events/{event_id}")
    def guest_event_info(request: Request, event_id: str):
        event = db.get_event_overview(event_id)
        if event is None:
            return api_error(404, "not_found", "Not found.")
        payload = {
            "id": event["id"],
            "name": event["name"],
            "upload_open": bool(event["upload_open"]),
            "requires_passcode": bool(event.get("passcode_hash")),
            "strip_metadata": bool(event.get("strip_metadata", 1)),
            "unlocked": event_unlocked(request, event),
            "guest_urls": guest_urls(request, event_id),
            "archived": bool(event.get("archived")),
            "message_count": int(event.get("message_count") or 0),
            "theme": event.get("theme") or themes.DEFAULT_THEME,
            "bgm_enabled": bool(event.get("bgm_enabled", 1)),
        }
        response = JSONResponse(payload)
        if payload["unlocked"]:
            key, is_new = resolve_guest_key(request, event_id)
            if is_new:
                attach_guest_cookie(response, event_id, key)
        return response

    @app.post("/api/v1/events/{event_id}/unlock")
    async def guest_unlock(request: Request, event_id: str):
        if not limiter.allow(f"unlock:{client_ip(request)}", 10):
            return rate_limit_error()
        event = db.get_event(event_id)
        if event is None:
            return api_error(404, "not_found", "Not found.")
        try:
            raw = await request.json()
        except Exception:
            raw = None
        body = _parse_json_object(raw)
        if body is None or not isinstance(body.get("passcode"), str):
            return api_error(400, "invalid_request", "Invalid request body.")
        if not security.verify_passcode(
            body["passcode"], event.get("passcode_hash")
        ):
            return api_error(401, "invalid_passcode", "Incorrect passcode.")
        response = Response(status_code=204)
        response.set_cookie(
            security.event_cookie_name(event_id),
            security.event_cookie_value(
                event_secret,
                event_id,
                event["passcode_hash"],
                days=settings.admin_session_days,
            ),
            max_age=settings.admin_session_days * 86400,
            secure=settings.cookie_secure_enabled,
            httponly=True,
            samesite="lax",
        )
        guest_key, is_new = resolve_guest_key(request, event_id)
        if is_new:
            attach_guest_cookie(response, event_id, guest_key)
        return response

    @app.get("/api/v1/events/{event_id}/gallery")
    def guest_gallery(request: Request, event_id: str):
        event = db.get_event(event_id)
        if event is None or not event_unlocked(request, event):
            return api_error(404, "not_found", "Not found.")
        sort_raw = request.query_params.get("sort")
        if sort_raw in (None, "", "new"):
            sort = None
        elif sort_raw == "hot":
            sort = "hot"
        else:
            return api_error(400, "invalid_request", "Invalid gallery sort.")
        cursor, since, limit, error = parse_upload_pagination(request)
        if error is not None:
            return error
        uploader = request.query_params.get("uploader")
        featured_first = request.query_params.get("featured_first") in (
            "1",
            "true",
        )
        host = bool(settings.admin_configured and is_admin(request))
        guest_key, is_new_guest = resolve_guest_key(request, event_id)
        rows, next_cursor, next_since = db.list_uploads_page(
            event_id,
            cursor=cursor,
            since=since,
            limit=limit,
            only_published=True,
            uploader=uploader,
            featured_first=featured_first,
            sort=sort,
        )
        response = JSONResponse(
            {
                "uploads": serialize_uploads(
                    db, rows, host=host, guest_key=guest_key
                ),
                "next_cursor": next_cursor,
                "next_since": next_since,
            }
        )
        if is_new_guest:
            attach_guest_cookie(response, event_id, guest_key)
        return response

    @app.post("/api/v1/events/{event_id}/uploads/{upload_id}/like")
    def guest_toggle_like(
        request: Request, event_id: str, upload_id: str
    ):
        event, error = guest_event(request, event_id)
        if error is not None:
            return error
        if bool(event.get("archived")):
            return api_error(
                403, "event_closed", "This event is closed."
            )
        if not limiter.allow(f"like:{client_ip(request)}", 10):
            return rate_limit_error()
        try:
            parsed_upload_id = int(upload_id)
        except ValueError:
            return api_error(400, "invalid_request", "Invalid upload id.")
        upload = db.get_upload(parsed_upload_id)
        if (
            upload is None
            or upload["event_id"] != event_id
            or upload["status"] != STATUS_ACTIVE
            or upload.get("task_state", UPLOAD_TASK_DONE) != UPLOAD_TASK_DONE
        ):
            return api_error(404, "not_found", "Not found.")
        guest_key, is_new_guest = resolve_guest_key(request, event_id)
        liked, count = db.toggle_like(parsed_upload_id, guest_key)
        response = JSONResponse({"liked": liked, "like_count": count})
        if is_new_guest:
            attach_guest_cookie(response, event_id, guest_key)
        return response

    # -- guest messages (T4) -----------------------------------------

    @app.post("/api/v1/events/{event_id}/messages")
    async def guest_post_message(request: Request, event_id: str):
        event, error = guest_readable_event(request, event_id)
        if error is not None:
            return error
        if bool(event.get("archived")) or not event["upload_open"]:
            return api_error(
                403,
                "event_closed",
                "This event is closed for new messages.",
            )
        if not limiter.allow(f"message:{client_ip(request)}", 10):
            return rate_limit_error()
        try:
            raw = await request.json()
        except Exception:
            raw = None
        body = _parse_json_object(raw)
        if (
            body is None
            or not isinstance(body.get("nickname", ""), str)
            or not isinstance(body.get("body"), str)
        ):
            return api_error(400, "invalid_request", "Invalid request body.")
        cleaned = clean_message_body(body["body"])
        if cleaned is None:
            return api_error(
                400,
                "invalid_request",
                "Message must be 1-500 characters.",
            )
        message_id = db.add_message(
            event_id, sanitize_label(body.get("nickname", "")), cleaned
        )
        return JSONResponse(
            serialize_message(db.get_message(message_id)), status_code=201
        )

    @app.get("/api/v1/events/{event_id}/messages")
    def guest_list_messages(request: Request, event_id: str):
        event, error = guest_readable_event(request, event_id)
        if error is not None:
            return error
        cursor, since, limit, error = parse_pagination(
            request, allow_since=True, default_limit=30, max_limit=100
        )
        if error is not None:
            return error
        rows, next_cursor = db.list_messages_page(
            event_id,
            cursor=cursor,
            since=since,
            limit=limit,
            status=MESSAGE_ACTIVE,
        )
        return {
            "messages": [serialize_message(row) for row in rows],
            "next_cursor": next_cursor,
        }

    @app.get("/api/v1/events/{event_id}/theme-music")
    def guest_theme_music(request: Request, event_id: str):
        event = db.get_event(event_id)
        if event is None or not event_unlocked(request, event):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        if not bool(event.get("bgm_enabled", 1)):
            return JSONResponse({"detail": "Not found."}, status_code=404)
        theme = event.get("theme") or themes.DEFAULT_THEME
        row = db.get_theme_music(theme)
        if row is None:
            return JSONResponse({"detail": "Not found."}, status_code=404)
        path = theme_music_dir() / row["stored_name"]
        if not path.is_file():
            return JSONResponse({"detail": "Not found."}, status_code=404)
        try:
            stat = path.stat()
        except OSError:
            return JSONResponse({"detail": "Not found."}, status_code=404)
        media_type = (
            "audio/mpeg" if path.suffix.lower() == ".mp3" else "audio/mp4"
        )
        # ETag from size + mtime_ns instead of a content hash: a Range probe
        # asks for one byte, and hashing read the whole 20 MB file per request.
        # The validator is weaker but changes on every replacement (uploads
        # always write a new stored name, and mtime moves on rewrite).
        etag = f'"{stat.st_size}-{stat.st_mtime_ns}"'
        headers = {
            "Cache-Control": "private, max-age=3600, must-revalidate",
            "ETag": etag,
            "Accept-Ranges": "bytes",
            "X-Content-Type-Options": "nosniff",
        }
        if_none = request.headers.get("if-none-match")
        if if_none:
            for candidate in if_none.split(","):
                token = candidate.strip()
                if token == "*":
                    return Response(status_code=304, headers=headers)
                if token.startswith("W/"):
                    token = token[2:].strip()
                if token == etag:
                    return Response(status_code=304, headers=headers)
        return FileResponse(path, media_type=media_type, headers=headers)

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
        db.clear_task_errors(parsed_upload_id)
        task_type = f"{upload.get('kind', 'photo')}_pipeline"
        db.create_task(parsed_upload_id, task_type)
        payload = serialize_upload(
            db, db.get_upload(parsed_upload_id), host=True
        )
        worker.wake()
        return payload

    # -- chunked uploads --------------------------------------------

    @app.post("/api/v1/events/{event_id}/uploads/init")
    async def upload_init(request: Request, event_id: str):
        event, error = guest_event(request, event_id)
        if error is not None:
            return error
        if bool(event.get("archived")):
            return api_error(
                403, "event_closed", "This event is archived and closed for uploads."
            )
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
        clean_filename = filename.strip()
        declares_video = _looks_like_video(clean_filename)
        declared_limit = (
            settings.max_video_bytes if declares_video else settings.max_upload_bytes
        )
        if total_size > declared_limit:
            return api_error(
                413,
                "file_too_large",
                f"File is larger than the {declared_limit // (1024 * 1024)} MB limit.",
            )
        # Expire old sessions first so they do not hold quota.
        sessions.sweep_expired_sessions(
            db,
            settings.upload_dir,
            event_id=event_id,
            recover_completing=False,
        )
        prune_received_state()
        open_sessions = [
            row
            for row in db.list_sessions(event_id=event_id, state=SESSION_OPEN)
            if not sessions.session_expired(row)
        ]
        if len(open_sessions) >= settings.max_open_sessions_per_event:
            return api_error(
                429,
                "too_many_uploads",
                "Too many unfinished uploads for this event. Try again later.",
            )
        inflight_total = sum(int(row["total_size"]) for row in open_sessions)
        if inflight_total + total_size > settings.max_inflight_bytes:
            return api_error(
                429,
                "too_many_uploads",
                "Too much upload data in flight for this event. Try again later.",
            )
        if declares_video and video_module.missing_media_tools():
            return api_error(
                503,
                "ffmpeg_unavailable",
                _video_unavailable_message(),
            )
        ip = client_ip(request)
        if not limiter.allow(f"upload_init:{ip}", _UPLOAD_INIT_RATE_LIMIT):
            return rate_limit_error()
        active_ids = {row["id"] for row in open_sessions}
        with init_ip_lock:
            for key in [k for k in init_sessions_by_ip if k[0] == event_id]:
                kept = init_sessions_by_ip[key] & active_ids
                if kept:
                    init_sessions_by_ip[key] = kept
                else:
                    del init_sessions_by_ip[key]
            ip_key = (event_id, ip)
            ip_open = init_sessions_by_ip.get(ip_key, set())
            if len(ip_open) >= _MAX_OPEN_SESSIONS_PER_IP_PER_EVENT:
                return api_error(
                    429,
                    "too_many_uploads",
                    "Too many unfinished uploads from your address. Try again later.",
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
            init_sessions_by_ip.setdefault(ip_key, set()).add(session["id"])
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
        total_chunks = sessions.chunk_count(
            session["total_size"], session["chunk_size"]
        )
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
            sessions.write_chunk(
                settings.upload_dir,
                event_id,
                session_id,
                index,
                payload,
                db=db,
                with_received=False,
            )
            entry = received_state(session)
            with received_lock:
                if index not in entry["chunks"]:
                    entry["chunks"].add(index)
                    entry["bytes"] += len(payload)
                    # Inside the lock so concurrent new chunks cannot write
                    # an older byte total back to the database.
                    db.update_session_received(session_id, entry["bytes"])
                received = sorted(entry["chunks"])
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
            sessions.expire_session(db, settings.upload_dir, session)
            session = db.get_upload_session(event_id, session_id)
        return {
            "session_id": session["id"],
            "total_size": session["total_size"],
            "chunk_size": session["chunk_size"],
            "received_chunks": sessions.received_chunks(
                settings.upload_dir, event_id, session_id, db=db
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

        def completed_upload_response(row: dict):
            upload_id = row.get("upload_id")
            upload = db.get_upload(upload_id) if upload_id is not None else None
            if upload is not None and upload["event_id"] == event_id:
                return JSONResponse(
                    serialize_upload(db, upload), status_code=201
                )
            return api_error(
                409, "session_closed", "This upload session is closed."
            )

        if session["state"] == SESSION_COMPLETED:
            return completed_upload_response(session)
        if session["state"] == SESSION_COMPLETING:
            return api_error(
                409,
                "session_busy",
                "Upload completion is already in progress.",
            )
        if session["state"] != SESSION_OPEN:
            return api_error(
                409, "session_closed", "This upload session is closed."
            )
        if sessions.session_expired(session):
            sessions.expire_session(db, settings.upload_dir, session)
            return api_error(
                409, "session_closed", "This upload session has expired."
            )
        if not event["upload_open"]:
            return api_error(
                403, "uploads_closed", "Uploads are closed for this event."
            )
        # Claim before the missing-chunk check: a concurrent complete that
        # wins the claim assembles and cleans the partial chunks, so a
        # loser checking chunks first would see them vanish and wrongly
        # report chunks_missing instead of session_busy.
        if not db.claim_session_complete(event_id, session_id):
            latest = db.get_upload_session(event_id, session_id)
            if latest is None:
                return api_error(404, "not_found", "Not found.")
            if latest["state"] == SESSION_COMPLETED:
                return completed_upload_response(latest)
            if latest["state"] == SESSION_COMPLETING:
                return api_error(
                    409,
                    "session_busy",
                    "Upload completion is already in progress.",
                )
            return api_error(
                409, "session_closed", "This upload session is closed."
            )

        def abort_session() -> None:
            db.set_session_state(session_id, SESSION_ABORTED)
            sessions.cleanup_partial(
                settings.upload_dir, event_id, session_id, db=db
            )
            drop_received_state(session_id)

        def release_session() -> None:
            current = db.get_upload_session(event_id, session_id)
            if current is not None and current["state"] == SESSION_COMPLETING:
                db.set_session_state(session_id, SESSION_OPEN)

        total_chunks = sessions.chunk_count(
            session["total_size"], session["chunk_size"]
        )
        received = set(
            sessions.received_chunks(
                settings.upload_dir, event_id, session_id, db=db
            )
        )
        missing = [i for i in range(total_chunks) if i not in received]
        if missing:
            release_session()
            return api_error(
                409,
                "chunks_missing",
                "Some chunks are missing.",
                missing_chunks=missing,
            )

        directory = sessions.partial_dir(
            settings.upload_dir, event_id, session_id, db=db
        )
        assembled = directory / f".assembled-{session_id[:8]}.tmp"
        try:
            try:
                size, digest_hex = await run_in_threadpool(
                    _assemble_chunks,
                    settings.upload_dir,
                    event_id,
                    session_id,
                    total_chunks,
                    db,
                    assembled,
                )
            except OSError:
                release_session()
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
                release_session()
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
                    release_session()
                    return api_error(
                        503,
                        "ffmpeg_unavailable",
                        _video_unavailable_message(),
                    )
                if size > settings.max_video_bytes:
                    abort_session()
                    return api_error(
                        413,
                        "file_too_large",
                        f"File is larger than the {settings.max_video_bytes // (1024 * 1024)} MB limit.",
                    )
                try:
                    # ffprobe is a blocking subprocess; run it in the thread
                    # pool so the event loop keeps serving other requests.
                    await run_in_threadpool(validate_video_file, assembled)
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
            dest_dir = layout.event_root(db, settings.upload_dir, event_id)
            try:
                final_path = layout.install_upload_file(
                    dest_dir,
                    assembled,
                    session["filename"],
                    extension,
                )
            except OSError:
                release_session()
                return api_error(
                    503,
                    "storage_unavailable",
                    "Storage is temporarily unavailable.",
                )
            relative = final_path.relative_to(settings.upload_dir).as_posix()
            upload_id = db.add_upload(
                event_id=event_id,
                uploader_label=session["guest_name"],
                original_filename=session["filename"],
                stored_path=relative,
                size_bytes=size,
                content_type=content_type,
                sha256=digest_hex,
                kind=upload_kind,
                task_state=UPLOAD_TASK_QUEUED,
                status=STATUS_PROCESSING,
            )
            sessions.mark_complete(db, session_id, upload_id)
            sessions.cleanup_partial(
                settings.upload_dir, event_id, session_id, db=db
            )
            drop_received_state(session_id)
            upload = db.get_upload(upload_id)
            payload = serialize_upload(db, upload)
            worker.enqueue(upload_id, f"{upload_kind}_pipeline")
            return JSONResponse(payload, status_code=201)
        except Exception:
            release_session()
            raise
        finally:
            try:
                assembled.unlink(missing_ok=True)
            except OSError:
                pass

    # Unknown /api paths always answer unified JSON 404 (never the SPA shell).
    @app.api_route(
        "/api",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )
    def api_not_found_root():
        return api_error(404, "not_found", "Not found.")

    @app.api_route(
        "/api/{rest:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )
    def api_not_found(rest: str):
        return api_error(404, "not_found", "Not found.")
