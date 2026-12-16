# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Upload validation and storage.

The type is decided by magic bytes, never by the client-supplied
filename or Content-Type. Files are streamed to a temporary name
(and hashed as they stream) and only moved into place after every
check passes, so a rejected upload never leaves a file behind.

Accepted types: JPEG, PNG, HEIC and video (MP4/MOV family). HEIC is
an ISO-BMFF container, so recognition requires the ftyp box plus a
HEIF major brand. Video requires the ftyp box plus a known video
brand, and ffprobe must confirm a real video stream before the file
is accepted (renamed images pretending to be videos are rejected).

Uploaded originals are stored under DATA_DIR and are never served
over HTTP: the publish pipeline (afterglow.pipeline) produces the
only servable renditions, after location data has been stripped.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime
from pathlib import Path

JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# HEIF major brands (ISO-BMFF ftyp, bytes 8..12). Still-image brands
# heic/heix/heim/heis, HEVC-coded hevc/hevx/hevm/hevs, generic HEIF
# mif1/mif2 and HEIF sequence msf1/msf2. Anything else with an ftyp
# box (isom, mp42, avc1, ...) is not a HEIC photo and is rejected.
HEIC_BRANDS = frozenset(
    {
        b"heic",
        b"heix",
        b"heim",
        b"heis",
        b"hevc",
        b"hevx",
        b"hevm",
        b"hevs",
        b"mif1",
        b"mif2",
        b"msf1",
        b"msf2",
    }
)

# ISO-BMFF video major brands: MP4 family (isom/iso2/avc1/mp41/mp42/...),
# QuickTime ("qt  ") and HEVC still/sequence video brands (hvc1/hev1).
VIDEO_BRANDS = frozenset(
    {
        b"isom",
        b"iso2",
        b"iso3",
        b"iso4",
        b"iso5",
        b"iso6",
        b"avc1",
        b"mp41",
        b"mp42",
        b"mp4v",
        b"M4V ",
        b"qt  ",
        b"hvc1",
        b"hev1",
    }
)

# kind -> (extension, content type)
_KINDS = {
    "jpeg": ("jpg", "image/jpeg"),
    "png": ("png", "image/png"),
    "heic": ("heic", "image/heic"),
    "video": ("mp4", "video/mp4"),
}

_CHUNK = 1024 * 256


class UploadRejected(Exception):
    """Raised when an upload fails validation; message is user-facing."""


def detect_kind(header: bytes) -> str | None:
    if header.startswith(JPEG_MAGIC):
        return "jpeg"
    if header.startswith(PNG_MAGIC):
        return "png"
    if len(header) >= 12 and header[4:8] == b"ftyp":
        brand = header[8:12]
        if brand in HEIC_BRANDS:
            return "heic"
        if brand in VIDEO_BRANDS:
            return "video"
    return None


def sanitize_label(label: str) -> str:
    """Turn a guest nickname into a safe directory name."""
    cleaned = re.sub(r"[^\w\-]+", "_", label.strip(), flags=re.UNICODE)
    cleaned = cleaned.strip("._-")[:40].strip("._-")
    return cleaned or "guest"


def _stored_filename(extension: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    suffix = secrets.token_hex(3)
    return f"{stamp}-{suffix}.{extension}"


def file_meta(kind: str) -> tuple[str, str]:
    """Return (extension, content_type) for a detected upload kind."""
    return _KINDS[kind]


def stored_filename(extension: str) -> str:
    return _stored_filename(extension)


async def store_upload(
    upload,
    dest_dir: Path,
    max_bytes: int,
) -> tuple[Path, int, str, str]:
    """Validate and store one uploaded file.

    Returns (stored_path, size_bytes, content_type, sha256_hex).
    Raises UploadRejected without leaving a file behind on failure.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_dir / f".upload-{secrets.token_hex(6)}.tmp"

    size = 0
    header = b""
    digest = hashlib.sha256()
    try:
        with tmp_path.open("wb") as out:
            while True:
                chunk = await upload.read(_CHUNK)
                if not chunk:
                    break
                if len(header) < 16:
                    header += chunk[: 16 - len(header)]
                size += len(chunk)
                if size > max_bytes:
                    raise UploadRejected(
                        f"File is larger than the {max_bytes // (1024 * 1024)} MB limit."
                    )
                digest.update(chunk)
                out.write(chunk)

        if size == 0:
            raise UploadRejected("The uploaded file is empty.")

        kind = detect_kind(header)
        if kind is None:
            raise UploadRejected(
                "Only JPEG, PNG, HEIC photos and MP4/MOV videos are accepted."
            )
        if kind == "video":
            from .video import VideoError, validate_video_file

            try:
                validate_video_file(tmp_path)
            except VideoError as exc:
                raise UploadRejected(
                    "The uploaded video could not be validated."
                ) from exc

        extension, content_type = _KINDS[kind]
        final_path = dest_dir / _stored_filename(extension)
        tmp_path.replace(final_path)
        return final_path, size, content_type, digest.hexdigest(), kind
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
