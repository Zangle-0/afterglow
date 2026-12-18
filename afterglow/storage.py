# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Read-only storage accounting for the host dashboard (T10 S-1)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from . import layout, themes
from .db import utc_now_iso


def _sum_files(root: Path, *, skip_top=(), skip_prefixes=()) -> tuple[int, int]:
    total = 0
    count = 0
    if not root.is_dir():
        return total, count
    for current, dirs, files in os.walk(root):
        current_path = Path(current)
        rel_dir = current_path.relative_to(root)
        if rel_dir == Path("."):
            dirs[:] = [d for d in dirs if d not in skip_top]
        for filename in files:
            if filename.startswith("."):
                continue
            path = current_path / filename
            rel = path.relative_to(root)
            rel_posix = rel.as_posix()
            if any(rel_posix.startswith(prefix) for prefix in skip_prefixes):
                continue
            try:
                total += path.stat().st_size
                count += 1
            except OSError:
                continue
    return total, count


def _all_files_bytes(root: Path) -> int:
    total = 0
    if not root.is_dir():
        return total
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def _db_bytes(db_path: Path) -> int:
    total = 0
    for candidate in (
        db_path,
        Path(str(db_path) + "-wal"),
        Path(str(db_path) + "-shm"),
    ):
        try:
            if candidate.is_file():
                total += candidate.stat().st_size
        except OSError:
            pass
    return total


def _filesystem(upload_dir: Path) -> dict:
    try:
        stat = os.statvfs(upload_dir)
        total = int(stat.f_blocks * stat.f_frsize)
        free = int(stat.f_bavail * stat.f_frsize)
    except (AttributeError, OSError):
        usage = shutil.disk_usage(upload_dir)
        total = int(usage.total)
        free = int(usage.free)
    used = max(0, total - free)
    percent = round((used / total) * 100, 2) if total > 0 else 0.0
    return {
        "total_bytes": total,
        "free_bytes": free,
        "available_bytes": free,
        "used_bytes": used,
        "used_percent": percent,
    }


def compute_storage(db, settings) -> dict:
    upload_dir = settings.upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    data_bytes = 0
    legacy_bytes = 0
    legacy_paths: list[str] = []
    for current, dirs, files in os.walk(upload_dir):
        current_path = Path(current)
        for dirname in list(dirs):
            if dirname == ".legacy":
                legacy_dir = current_path / dirname
                bytes_ = _all_files_bytes(legacy_dir)
                legacy_bytes += bytes_
                data_bytes += bytes_
                legacy_paths.append(legacy_dir.relative_to(upload_dir).as_posix())
                dirs.remove(dirname)
        for filename in files:
            try:
                data_bytes += (current_path / filename).stat().st_size
            except OSError:
                continue
    # _sum_files skips dotfiles, while data_dir total must count every file.
    theme_dir = upload_dir / themes.THEME_MUSIC_DIR
    music_bytes, music_count = 0, 0
    if theme_dir.is_dir():
        for path in sorted(theme_dir.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            try:
                music_bytes += path.stat().st_size
                music_count += 1
            except OSError:
                continue

    event_rows = []
    for event in db.list_events():
        root = layout.event_root(db, upload_dir, event["id"])
        original_bytes = 0
        variant_bytes = 0
        file_count = 0
        if root.is_dir():
            for current, dirs, files in os.walk(root):
                current_path = Path(current)
                rel_dir = current_path.relative_to(root)
                if rel_dir == Path("."):
                    dirs[:] = [
                        d
                        for d in dirs
                        if d not in (".partial", "partial", ".legacy", "published")
                    ]
                is_variant = (
                    rel_dir.parts
                    and rel_dir.parts[0] in (".published", "published")
                )
                for filename in files:
                    if filename.startswith("."):
                        continue
                    path = current_path / filename
                    try:
                        size = path.stat().st_size
                    except OSError:
                        continue
                    file_count += 1
                    if is_variant:
                        variant_bytes += size
                    else:
                        original_bytes += size
        event_rows.append(
            {
                "id": event["id"],
                "event_id": event["id"],
                "name": event["name"],
                "original_bytes": original_bytes,
                "variant_bytes": variant_bytes,
                "total_bytes": original_bytes + variant_bytes,
                "file_count": file_count,
            }
        )
    filesystem = _filesystem(upload_dir)
    database_bytes = _db_bytes(settings.db_path)
    payload = {
        "data_dir_bytes": data_bytes,
        "data_bytes": data_bytes,
        "total_bytes": data_bytes,
        "database_bytes": database_bytes,
        "db_bytes": database_bytes,
        "filesystem": filesystem,
        "filesystem_total_bytes": filesystem["total_bytes"],
        "filesystem_free_bytes": filesystem["free_bytes"],
        "filesystem_available_bytes": filesystem["available_bytes"],
        "filesystem_used_bytes": filesystem["used_bytes"],
        "filesystem_used_percent": filesystem["used_percent"],
        "disk_total_bytes": filesystem["total_bytes"],
        "disk_free_bytes": filesystem["free_bytes"],
        "used_percent": filesystem["used_percent"],
        "events": event_rows,
        "events_by_id": {
            row["event_id"]: row for row in event_rows
        },
        "theme_music": {"count": music_count, "bytes": music_bytes},
        "theme_music_count": music_count,
        "theme_music_bytes": music_bytes,
        "legacy": {"bytes": legacy_bytes, "paths": legacy_paths},
        "legacy_bytes": legacy_bytes,
        "generated_at": utc_now_iso(),
        "cache_ttl_seconds": 60,
    }
    return payload
