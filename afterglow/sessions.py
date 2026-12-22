# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Resumable chunked upload sessions: chunk files, expiry and cleanup.

Chunks live under DATA_DIR/events/<event_id>/partial/<session_id>/ as
<index>.part. The presence of those files is the source of truth for
the received-chunk list, so a resumed session survives a server
restart without any extra bookkeeping.
"""

from __future__ import annotations

import math
import secrets
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import layout
from .db import (
    SESSION_ABORTED,
    SESSION_COMPLETING,
    SESSION_EXPIRED,
    SESSION_OPEN,
    Database,
)

CHUNK_SIZE = 256 * 1024  # 262144 (256 KB): venue uplinks stall 1 MB chunks
# (2026-12-20 live event: 1 MB chunks timed out repeatedly on weak mobile
# signal while guests on better links succeeded). Sessions carry their own
# chunk_size, so in-flight 1 MB sessions resume unchanged.
LEGACY_CHUNK_SIZE = 4 * 1024 * 1024
SESSION_TTL_HOURS = 24


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_utc(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except (TypeError, ValueError):
        return None


def new_session_id() -> str:
    """128 bits of entropy; session ids must not be enumerable."""
    return secrets.token_urlsafe(16)


def chunk_count(total_size: int, chunk_size: int = CHUNK_SIZE) -> int:
    """Total chunks using the session's own chunk_size (legacy 4MB safe)."""
    if total_size <= 0:
        return 0
    if not chunk_size or chunk_size <= 0:
        chunk_size = CHUNK_SIZE
    return math.ceil(total_size / chunk_size)


def partial_dir(
    data_dir: Path,
    event_id: str,
    session_id: str,
    *,
    db: Database | None = None,
) -> Path:
    root = layout.event_root(db, data_dir, event_id)
    if db is not None:
        v2 = layout.is_layout_v2(db, data_dir, event_id)
    else:
        v2 = (root / layout.MANIFEST_NAME).is_file()
    sub = layout.PARTIAL_DIR if v2 else "partial"
    return root / sub / session_id


def chunk_path(
    data_dir: Path,
    event_id: str,
    session_id: str,
    index: int,
    *,
    db: Database | None = None,
) -> Path:
    return partial_dir(data_dir, event_id, session_id, db=db) / f"{index}.part"


def received_chunks(
    data_dir: Path,
    event_id: str,
    session_id: str,
    *,
    db: Database | None = None,
) -> list[int]:
    directory = partial_dir(data_dir, event_id, session_id, db=db)
    if not directory.is_dir():
        return []
    chunks = []
    for path in directory.iterdir():
        if path.is_file() and path.name.endswith(".part"):
            stem = path.name[:-5]
            if stem.isdigit():
                chunks.append(int(stem))
    return sorted(chunks)


def received_bytes(
    data_dir: Path,
    event_id: str,
    session_id: str,
    *,
    db: Database | None = None,
) -> int:
    total = 0
    for index in received_chunks(data_dir, event_id, session_id, db=db):
        path = chunk_path(data_dir, event_id, session_id, index, db=db)
        try:
            total += path.stat().st_size
        except OSError:
            pass
    return total


def write_chunk(
    data_dir: Path,
    event_id: str,
    session_id: str,
    index: int,
    payload: bytes,
    *,
    db: Database | None = None,
    with_received: bool = True,
) -> list[int] | None:
    """Atomically write one chunk.

    with_received=False skips re-listing the session directory: the caller
    (api upload_chunk) maintains the received set incrementally. The default
    keeps the historical behaviour of returning the directory truth.
    """
    path = chunk_path(data_dir, event_id, session_id, index, db=db)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_bytes(payload)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    if not with_received:
        return None
    return received_chunks(data_dir, event_id, session_id, db=db)


def cleanup_assembled_temp(
    data_dir: Path,
    event_id: str,
    session_id: str,
    *,
    db: Database | None = None,
) -> None:
    directory = partial_dir(data_dir, event_id, session_id, db=db)
    if not directory.is_dir():
        return
    for path in directory.glob(".assembled-*.tmp"):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def cleanup_partial(
    data_dir: Path,
    event_id: str,
    session_id: str,
    *,
    db: Database | None = None,
) -> None:
    directory = partial_dir(data_dir, event_id, session_id, db=db)
    shutil.rmtree(directory, ignore_errors=True)
    parent = directory.parent
    try:
        if parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass


def session_expired(session: dict, now: datetime | None = None) -> bool:
    expires = parse_iso_utc(session.get("expires_at", ""))
    if expires is None:
        return False
    return (now or utc_now()) >= expires


def expire_session(db: Database, data_dir: Path, session: dict) -> None:
    db.set_session_state(session["id"], SESSION_EXPIRED)
    cleanup_partial(data_dir, session["event_id"], session["id"], db=db)


def abort_event_sessions(db: Database, data_dir: Path, event_id: str) -> int:
    """Host closed uploads: abort every unfinished session for the event."""
    aborted = 0
    for state in (SESSION_OPEN, SESSION_COMPLETING):
        for session in db.list_sessions(event_id=event_id, state=state):
            db.set_session_state(session["id"], SESSION_ABORTED)
            cleanup_partial(data_dir, event_id, session["id"], db=db)
            aborted += 1
    return aborted


def sweep_expired_sessions(
    db: Database,
    data_dir: Path,
    now: datetime | None = None,
    *,
    event_id: str | None = None,
    recover_completing: bool = True,
) -> dict:
    """Expire timed-out open sessions and remove orphan partial dirs."""
    current = now or utc_now()
    expired_ids: list[str] = []
    recovered_ids: list[str] = []
    if recover_completing:
        for session in db.list_sessions(
            state=SESSION_COMPLETING, event_id=event_id
        ):
            db.set_session_state(session["id"], SESSION_OPEN)
            cleanup_assembled_temp(
                data_dir, session["event_id"], session["id"], db=db
            )
            recovered_ids.append(session["id"])
    for session in db.list_sessions(state=SESSION_OPEN, event_id=event_id):
        if session_expired(session, current):
            db.set_session_state(session["id"], SESSION_EXPIRED)
            cleanup_partial(data_dir, session["event_id"], session["id"], db=db)
            expired_ids.append(session["id"])

    # Remove partial directories that no longer belong to an unfinished
    # session (for example leftovers after a crash between assemble and cleanup).
    active_ids = {
        s["id"]
        for state in (SESSION_OPEN, SESSION_COMPLETING)
        for s in db.list_sessions(state=state)
    }
    candidate_events = [
        row
        for row in db.list_events()
        if event_id is None or row["id"] == event_id
    ]
    for event_row in candidate_events:
        partial_root = layout.partial_root(
            db, data_dir, event_row["id"]
        )
        if not partial_root.is_dir():
            continue
        for session_dir in list(partial_root.iterdir()):
            if not session_dir.is_dir():
                continue
            if session_dir.name in active_ids:
                continue
            # Re-check the session before deleting: a concurrent upload_init
            # may have created this session after the snapshot above but
            # before its first chunk directory appeared during this scan.
            current = db.get_upload_session(event_row["id"], session_dir.name)
            if current is not None and current["state"] in (
                SESSION_OPEN,
                SESSION_COMPLETING,
            ):
                continue
            shutil.rmtree(session_dir, ignore_errors=True)
        try:
            if not any(partial_root.iterdir()):
                partial_root.rmdir()
        except OSError:
            pass
    return {
        "expired": len(expired_ids),
        "session_ids": expired_ids,
        "recovered": len(recovered_ids),
        "recovered_ids": recovered_ids,
    }


def new_expiry(now: datetime | None = None) -> str:
    current = now or utc_now()
    return iso_utc(current + timedelta(hours=SESSION_TTL_HOURS))


def mark_complete(db: Database, session_id: str, upload_id: int) -> None:
    db.complete_upload_session(session_id, upload_id)
