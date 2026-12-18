# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Storage layout v2: human-readable event directories and hidden caches.

Layout per event (relative to UPLOAD_DIR):
    <YYYY-MM-DD>-<cleaned event name>/
        .event.json
        <original files, flat, original names preserved>
        <original stem>_motion.mp4
        .published/<upload_id>/...
        .partial/<session_id>/...

Legacy layout stays readable while an event migration is incomplete:
    events/<event_id>/uploads/<uploader>/...
    events/<event_id>/published/<upload_id>/...
    events/<event_id>/partial/<session_id>/...
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("afterglow.layout")

LAYOUT_VERSION = 2
MANIFEST_NAME = ".event.json"
PUBLISHED_DIR = ".published"
PARTIAL_DIR = ".partial"
LEGACY_EVENTS_DIR = "events"
UNNAMED_EVENT = "未命名活动"
MAX_DIR_NAME = 60

_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_file_lock = threading.Lock()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _trim_label(text: str) -> str:
    return text.strip(" .")


def _avoid_reserved(name: str) -> str:
    base = name.split(".", 1)[0].upper()
    if base in _WINDOWS_RESERVED:
        return name + "_"
    return name


def clean_event_label(name: str) -> str:
    text = _INVALID_NAME_CHARS.sub("_", str(name or ""))
    text = _trim_label(text)
    text = _avoid_reserved(text)
    text = _trim_label(text)
    return text or UNNAMED_EVENT


def _read_manifest_event_id(path: Path) -> str | None:
    try:
        data = json.loads((path / MANIFEST_NAME).read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("event_id"):
            return str(data["event_id"])
    except (OSError, ValueError, TypeError):
        pass
    return None


def _candidate_names(name: str, created_at: str):
    date_part = (created_at or "")[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_part):
        date_part = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prefix = date_part + "-"
    label = clean_event_label(name)
    max_label = max(1, MAX_DIR_NAME - len(prefix))
    label = _trim_label(label[:max_label]) or UNNAMED_EVENT
    yield prefix + label
    for suffix in range(2, 10000):
        tail = f"-{suffix}"
        room = max(1, MAX_DIR_NAME - len(prefix) - len(tail))
        short = _trim_label(label[:room]) or UNNAMED_EVENT
        yield prefix + short + tail


def allocate_event_dir_name(
    upload_dir: Path,
    existing_names: set[str],
    event_id: str,
    name: str,
    created_at: str,
) -> str:
    for candidate in _candidate_names(name, created_at):
        if candidate in existing_names:
            continue
        target = upload_dir / candidate
        if target.exists():
            manifest_id = _read_manifest_event_id(target)
            if manifest_id in (None, event_id):
                return candidate
            continue
        return candidate
    raise RuntimeError("could not allocate an event directory name")


def event_dir_name(event: dict | None) -> str | None:
    if not event:
        return None
    value = event.get("dir_name")
    return str(value) if value else None


def find_new_event_root(upload_dir: Path, event_id: str) -> Path | None:
    try:
        children = list(upload_dir.iterdir())
    except OSError:
        return None
    for child in children:
        if not child.is_dir():
            continue
        manifest = child / MANIFEST_NAME
        if manifest.is_file() and _read_manifest_event_id(child) == event_id:
            return child
    return None


def event_root(db, upload_dir: Path, event_id: str) -> Path:
    event = db.get_event(event_id) if db is not None else None
    dir_name = event_dir_name(event)
    if dir_name:
        return upload_dir / dir_name
    found = find_new_event_root(upload_dir, event_id)
    if found is not None:
        return found
    legacy = upload_dir / LEGACY_EVENTS_DIR / event_id
    if legacy.exists() or db is not None:
        return legacy
    return legacy


def is_layout_v2(db, upload_dir: Path, event_id: str) -> bool:
    event = db.get_event(event_id) if db is not None else None
    if event_dir_name(event):
        return True
    if db is not None:
        return False
    return find_new_event_root(upload_dir, event_id) is not None


def published_root(db, upload_dir: Path, event_id: str) -> Path:
    root = event_root(db, upload_dir, event_id)
    if is_layout_v2(db, upload_dir, event_id):
        return root / PUBLISHED_DIR
    return root / "published"


def partial_root(db, upload_dir: Path, event_id: str) -> Path:
    root = event_root(db, upload_dir, event_id)
    if is_layout_v2(db, upload_dir, event_id):
        return root / PARTIAL_DIR
    return root / "partial"


def manifest_payload(db, event_id: str) -> dict:
    event = db.get_event(event_id)
    if event is None:
        raise KeyError(event_id)
    created_at = str(event.get("created_at") or "")
    return {
        "layout_version": LAYOUT_VERSION,
        "event_id": event["id"],
        "name": event["name"],
        "created_at": created_at,
        "created_date": created_at[:10],
        "exported_at": _utc_now_iso(),
    }


def write_event_manifest(db, upload_dir: Path, event_id: str) -> None:
    event = db.get_event(event_id)
    if event is None:
        return
    dir_name = event_dir_name(event)
    if not dir_name:
        return
    root = upload_dir / dir_name
    root.mkdir(parents=True, exist_ok=True)
    payload = manifest_payload(db, event_id)
    path = root / MANIFEST_NAME
    tmp = root / (MANIFEST_NAME + f".tmp-{os.getpid()}")
    try:
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def create_event_directory(db, upload_dir: Path, event: dict) -> Path:
    event_id = event["id"]
    existing = {
        str(row["dir_name"])
        for row in db.list_events()
        if row.get("dir_name")
    }
    dir_name = allocate_event_dir_name(
        upload_dir,
        existing,
        event_id,
        event["name"],
        event.get("created_at", ""),
    )
    root = upload_dir / dir_name
    root.mkdir(parents=True, exist_ok=True)
    db.set_event_dir_name(event_id, dir_name)
    write_event_manifest(db, upload_dir, event_id)
    return root


def clean_original_filename(original_filename: str, extension: str) -> str:
    raw = str(original_filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    raw = _INVALID_NAME_CHARS.sub("_", raw).strip()
    raw = raw.strip(" .")
    if not raw:
        raw = "file"
    ext = "." + extension.lstrip(".")
    stem = Path(raw).stem if Path(raw).suffix else raw
    stem = _trim_label(stem) or "file"
    if not stem:
        stem = "file"
    stem = _avoid_reserved(stem)
    stem = _trim_label(stem) or "file"
    # Keep room for -N collision suffixes and the extension.
    max_stem = 120 - len(ext)
    stem = stem[:max_stem].rstrip(" .") or "file"
    return stem + ext


def allocate_filename(dest_dir: Path, original_filename: str, extension: str) -> str:
    base = clean_original_filename(original_filename, extension)
    stem = Path(base).stem
    ext = Path(base).suffix
    candidate = base
    index = 2
    while (dest_dir / candidate).exists():
        candidate = f"{stem}-{index}{ext}"
        index += 1
    return candidate


def allocate_upload_path(
    dest_dir: Path, original_filename: str, extension: str
) -> Path:
    with _file_lock:
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = allocate_filename(dest_dir, original_filename, extension)
        return dest_dir / name


def install_upload_file(
    dest_dir: Path,
    source: Path,
    original_filename: str,
    extension: str,
) -> Path:
    """Move assembled upload into the event root under a unique real name."""
    with _file_lock:
        dest_dir.mkdir(parents=True, exist_ok=True)
        name = allocate_filename(dest_dir, original_filename, extension)
        target = dest_dir / name
        os.replace(source, target)
        return target


def deterministic_upload_names(
    uploads: list[dict], existing_extensions: dict[int, str] | None = None
) -> dict[int, str]:
    used: set[str] = set()
    names: dict[int, str] = {}
    for row in sorted(uploads, key=lambda r: int(r["id"])):
        ext = None
        if existing_extensions:
            ext = existing_extensions.get(int(row["id"]))
        if not ext:
            ext = Path(str(row.get("stored_path") or "")).suffix.lstrip(".")
        if not ext:
            content_type = str(row.get("content_type") or "")
            ext = {
                "image/jpeg": "jpg",
                "image/png": "png",
                "image/heic": "heic",
                "video/mp4": "mp4",
            }.get(content_type, "bin")
        base = clean_original_filename(
            str(row.get("original_filename") or "file"), ext
        )
        stem = Path(base).stem
        suffix = Path(base).suffix
        candidate = base
        number = 2
        while candidate.lower() in used:
            candidate = f"{stem}-{number}{suffix}"
            number += 1
        used.add(candidate.lower())
        names[int(row["id"])] = candidate
    return names


def _copy_file_if_needed(src: Path, dst: Path) -> None:
    if not src.is_file():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        if dst.is_file() and dst.stat().st_size == src.stat().st_size:
            return
        shutil.copy2(src, dst)
    except OSError:
        raise


def _copy_tree_missing(src: Path, dst: Path) -> None:
    if not src.is_dir():
        return
    for path in src.rglob("*"):
        rel = path.relative_to(src)
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            _copy_file_if_needed(path, target)


def migrate_legacy_layout(db, upload_dir: Path) -> dict:
    """Copy legacy events into layout v2; per-event failures stay on legacy."""
    moved = 0
    failed = 0
    skipped = 0
    upload_dir.mkdir(parents=True, exist_ok=True)
    for event in sorted(db.list_events(), key=lambda r: str(r.get("created_at") or "")):
        event_id = event["id"]
        old_root = upload_dir / LEGACY_EVENTS_DIR / event_id
        dir_name = event_dir_name(event)
        target_root = upload_dir / dir_name if dir_name else None
        has_new = bool(
            target_root
            and (target_root / MANIFEST_NAME).is_file()
            and _read_manifest_event_id(target_root) == event_id
        )
        if dir_name and has_new:
            # Finish cleanup if a previous run stopped after the DB commit.
            if old_root.exists() and old_root.is_dir():
                shutil.rmtree(old_root, ignore_errors=True)
            skipped += 1
            continue
        if not old_root.is_dir():
            if dir_name:
                write_event_manifest(db, upload_dir, event_id)
                skipped += 1
                continue
            # Event never got files in the legacy tree; still assign a name
            # and manifest so future uploads use layout v2.
            try:
                create_event_directory(db, upload_dir, event)
                moved += 1
            except Exception:
                failed += 1
                log.exception("layout migration failed for event %s", event_id)
            continue
        try:
            existing_names = {
                str(row["dir_name"])
                for row in db.list_events()
                if row.get("dir_name") and row["id"] != event_id
            }
            if not dir_name:
                dir_name = allocate_event_dir_name(
                    upload_dir,
                    existing_names,
                    event_id,
                    event["name"],
                    event.get("created_at", ""),
                )
            target_root = upload_dir / dir_name
            target_root.mkdir(parents=True, exist_ok=True)
            uploads = db.list_uploads(event_id)
            variant_rows = {
                int(row["id"]): db.list_variants(int(row["id"]))
                for row in uploads
            }
            names = deterministic_upload_names(uploads)
            upload_updates = []
            variant_updates = []
            for upload in uploads:
                uid = int(upload["id"])
                filename = names[uid]
                old_original = upload_dir / upload["stored_path"]
                new_original = target_root / filename
                _copy_file_if_needed(old_original, new_original)
                new_motion_rel = None
                old_motion_rel = upload.get("motion_path")
                if old_motion_rel:
                    old_motion = upload_dir / old_motion_rel
                    motion_name = Path(filename).stem + "_motion.mp4"
                    new_motion = target_root / motion_name
                    _copy_file_if_needed(old_motion, new_motion)
                    new_motion_rel = f"{dir_name}/{motion_name}"
                upload_updates.append(
                    (
                        f"{dir_name}/{filename}",
                        new_motion_rel,
                        uid,
                    )
                )
                for variant in variant_rows[uid]:
                    old_variant = upload_dir / variant["path"]
                    variant_name = Path(variant["path"]).name
                    new_variant = (
                        target_root
                        / PUBLISHED_DIR
                        / str(uid)
                        / variant_name
                    )
                    _copy_file_if_needed(old_variant, new_variant)
                    variant_updates.append(
                        (
                            f"{dir_name}/{PUBLISHED_DIR}/{uid}/{variant_name}",
                            uid,
                            variant["kind"],
                        )
                    )
            _copy_tree_missing(
                old_root / "published", target_root / PUBLISHED_DIR
            )
            _copy_tree_missing(old_root / "partial", target_root / PARTIAL_DIR)
            payload = {
                "layout_version": LAYOUT_VERSION,
                "event_id": event_id,
                "name": event["name"],
                "created_at": str(event.get("created_at") or ""),
                "created_date": str(event.get("created_at") or "")[:10],
                "exported_at": _utc_now_iso(),
            }
            manifest = target_root / MANIFEST_NAME
            tmp = target_root / (
                MANIFEST_NAME + f".tmp-{os.getpid()}"
            )
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, manifest)
            db.migrate_event_layout(
                event_id, dir_name, upload_updates, variant_updates
            )
            shutil.rmtree(old_root, ignore_errors=True)
            moved += 1
            log.info(
                "layout migration: event %s -> %s (%d uploads, %d variants)",
                event_id,
                dir_name,
                len(upload_updates),
                len(variant_updates),
            )
        except Exception:
            failed += 1
            log.exception("layout migration failed for event %s", event_id)
    legacy_events = upload_dir / LEGACY_EVENTS_DIR
    if legacy_events.is_dir():
        try:
            if not any(legacy_events.iterdir()):
                legacy_events.rmdir()
        except OSError:
            pass
    return {"moved": moved, "skipped": skipped, "failed": failed}
