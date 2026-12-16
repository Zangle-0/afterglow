# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Upload validation and storage.

T1 accepts JPEG and PNG only. The type is decided by magic bytes,
never by the client-supplied filename or Content-Type. Files are
streamed to a temporary name and only moved into place after every
check passes, so a rejected upload never leaves a file behind.

Uploaded originals are stored under DATA_DIR and are NOT served over
HTTP in T1: no route exposes them.
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime
from pathlib import Path

JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# kind -> (extension, content type)
_KINDS = {
    "jpeg": ("jpg", "image/jpeg"),
    "png": ("png", "image/png"),
}

_CHUNK = 1024 * 256


class UploadRejected(Exception):
    """Raised when an upload fails validation; message is user-facing."""


def detect_kind(header: bytes) -> str | None:
    if header.startswith(JPEG_MAGIC):
        return "jpeg"
    if header.startswith(PNG_MAGIC):
        return "png"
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


async def store_upload(
    upload,
    dest_dir: Path,
    max_bytes: int,
) -> tuple[Path, int, str]:
    """Validate and store one uploaded file.

    Returns (stored_path, size_bytes, content_type).
    Raises UploadRejected without leaving a file behind on failure.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_dir / f".upload-{secrets.token_hex(6)}.tmp"

    size = 0
    header = b""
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
                out.write(chunk)

        if size == 0:
            raise UploadRejected("The uploaded file is empty.")

        kind = detect_kind(header)
        if kind is None:
            raise UploadRejected(
                "Only JPEG and PNG photos are accepted in this version."
            )

        extension, content_type = _KINDS[kind]
        final_path = dest_dir / _stored_filename(extension)
        tmp_path.replace(final_path)
        return final_path, size, content_type
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
