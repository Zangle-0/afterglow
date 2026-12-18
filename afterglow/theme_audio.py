# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Upload validation for global theme music (mp3 / m4a only)."""

from __future__ import annotations

from pathlib import Path

from . import video
from .themes import THEME_MUSIC_MAX_BYTES


def sniff_audio_extension(filename: str, data: bytes) -> str | None:
    """Return canonical extension when filename and magic agree."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    suffix = Path(name).suffix.lower()
    if suffix == ".mp3":
        starts_id3 = data.startswith(b"ID3")
        frame_sync = (
            len(data) >= 2
            and data[0] == 0xFF
            and (data[1] & 0xE0) == 0xE0
        )
        return "mp3" if (starts_id3 or frame_sync) else None
    if suffix == ".m4a":
        is_ftyp = len(data) >= 12 and data[4:8] == b"ftyp"
        return "m4a" if is_ftyp else None
    return None


def safe_original_name(filename: str) -> str:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return name[:160] or "music"


def validate_uploaded_audio(filename: str, data: bytes) -> dict:
    if not data or len(data) > THEME_MUSIC_MAX_BYTES:
        raise ValueError("size")
    extension = sniff_audio_extension(filename, data)
    if extension is None:
        raise video.AudioError("unsupported audio signature")
    return {
        "extension": extension,
        "original_name": safe_original_name(filename),
        "size_bytes": len(data),
        "sha256": __import__("hashlib").sha256(data).hexdigest(),
    }
