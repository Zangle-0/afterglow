# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Publish pipeline: originals in, location-free variants out.

For every accepted upload, process_upload produces three published
renditions under data/events/<event_id>/published/<upload_id>/:

- publish: the cleaned original at full size (image data copied,
  never re-encoded; PNG stays PNG, JPEG and HEIC become JPEG)
- medium: long edge 1280, JPEG quality 80
- thumb:  long edge 480, JPEG quality 80

Cleaning is the vendored Fussel privacy package (fussel_privacy):
every published byte is rebuilt from an allow-list, so GPS and
other location data cannot pass. There is no switch to keep
location data. HEIC originals are refused by the cleaner by
design, so they are decoded to JPEG first and then cleaned; the
HEIC file itself is never published.

Incremental rule: if the original's sha256 and PIPELINE_VERSION
match the stored record and all variants are present, processing
is skipped. Replacing a file's contents changes its hash and
forces a refresh. Deleting an upload removes its variants at
once; sweep_event reconciles the published tree with the database
(orphans out, missing variants regenerated) at startup and after
each pipeline run.

Originals are never served over HTTP. Variants are served only
through the authenticated media route in afterglow.main.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from fussel_privacy import TEMPORARY_SUFFIX, remove_location

from . import db as db_module
from .db import Database
from .uploads import detect_kind

register_heif_opener()

log = logging.getLogger("afterglow.pipeline")

PIPELINE_VERSION = 1

VARIANT_KINDS = ("publish", "medium", "thumb")
MEDIUM_MAX_EDGE = 1280
THUMB_MAX_EDGE = 480
VARIANT_JPEG_QUALITY = 80
HEIC_JPEG_QUALITY = 92


class PublishFailed(Exception):
    """The original cannot be published safely; mark publish_failed."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _published_dir(data_dir: Path, event_id: str, upload_id: int) -> Path:
    return data_dir / "events" / event_id / "published" / str(upload_id)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + TEMPORARY_SUFFIX)
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _extract_taken_at(image: Image.Image) -> str | None:
    """EXIF capture time as ISO text, read before cleaning."""
    try:
        exif = image.getexif()
        raw = None
        try:
            raw = exif.get_ifd(0x8769).get(36867)  # DateTimeOriginal
        except Exception:
            raw = None
        if not raw:
            raw = exif.get(306)  # DateTime
        if not raw:
            return None
        text = str(raw).strip()
        # EXIF writes "YYYY:MM:DD HH:MM:SS"; store ISO when parseable.
        if len(text) >= 19 and text[4] == ":" and text[7] == ":":
            return text[:4] + "-" + text[5:7] + "-" + text[8:10] + "T" + text[11:19]
        return text or None
    except Exception:
        return None


def _open_image(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def _clean_original(data: bytes, kind: str) -> bytes:
    """Return location-free publish bytes, or raise PublishFailed."""
    if kind == "heic":
        try:
            image = _open_image(data)
        except Exception as exc:
            raise PublishFailed(f"HEIC decode failed: {exc}") from exc
        image = ImageOps.exif_transpose(image).convert("RGB")
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=HEIC_JPEG_QUALITY)
        data = buffer.getvalue()
    cleaned = remove_location(data)
    if cleaned is None:
        raise PublishFailed("location cleaning refused this file")
    try:
        _open_image(cleaned)
    except Exception as exc:
        raise PublishFailed(f"cleaned image does not decode: {exc}") from exc
    return cleaned


def _make_variant(cleaned: bytes, max_edge: int) -> tuple[bytes, int, int]:
    image = _open_image(cleaned)
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((max_edge, max_edge), Image.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=VARIANT_JPEG_QUALITY)
    return buffer.getvalue(), image.width, image.height


def _variants_present(db: Database, data_dir: Path, upload: dict) -> bool:
    for kind in VARIANT_KINDS:
        variant = db.get_variant(upload["id"], kind)
        if variant is None:
            return False
        path = data_dir / variant["path"]
        if not path.is_file():
            return False
        if _sha256(path.read_bytes()) != variant["sha256"]:
            return False
    return True


def _remove_variant_files(db: Database, data_dir: Path, upload: dict) -> int:
    removed = 0
    directory = _published_dir(data_dir, upload["event_id"], upload["id"])
    if directory.is_dir():
        for path in sorted(directory.iterdir()):
            if path.is_file():
                path.unlink()
                removed += 1
        try:
            directory.rmdir()
        except OSError:
            pass
    db.delete_variants(upload["id"])
    return removed


def process_upload(
    db: Database,
    data_dir: Path,
    upload_id: int,
    *,
    force: bool = False,
    sweep_after: bool = True,
) -> dict:
    """Run the publish pipeline for one upload.

    Returns {"status": ..., "skipped": bool}. Never raises for a bad
    original: failures land in status "publish_failed" with variant
    files removed, so nothing unsafe stays published.
    """
    upload = db.get_upload(upload_id)
    if upload is None:
        raise ValueError(f"unknown upload {upload_id}")

    if upload["status"] == db_module.STATUS_DELETED and not force:
        return {"status": upload["status"], "skipped": True}

    original_path = data_dir / upload["stored_path"]
    try:
        data = original_path.read_bytes()
    except OSError as exc:
        log.warning("upload %s: original unreadable: %s", upload_id, exc)
        return _fail(db, data_dir, upload, sha256=None)

    digest = _sha256(data)
    if (
        not force
        and upload["status"] == db_module.STATUS_ACTIVE
        and upload.get("sha256") == digest
        and upload.get("pipeline_version") == PIPELINE_VERSION
        and _variants_present(db, data_dir, upload)
    ):
        return {"status": upload["status"], "skipped": True}

    kind = detect_kind(data[:16])
    if kind is None:
        log.warning("upload %s: unrecognised image type", upload_id)
        return _fail(db, data_dir, upload, sha256=digest)

    try:
        probe = _open_image(data)
        taken_at = _extract_taken_at(probe)
        cleaned = _clean_original(data, kind)
        publish_image = _open_image(cleaned)
        display = ImageOps.exif_transpose(publish_image)
        width, height = display.width, display.height

        directory = _published_dir(data_dir, upload["event_id"], upload_id)
        publish_name = "publish.png" if kind == "png" else "publish.jpg"
        renditions = {
            "publish": (publish_name, cleaned, width, height),
            "medium": ("medium.jpg", *_make_variant(cleaned, MEDIUM_MAX_EDGE)),
            "thumb": ("thumb.jpg", *_make_variant(cleaned, THUMB_MAX_EDGE)),
        }
        for variant_kind, (name, payload, v_width, v_height) in renditions.items():
            path = directory / name
            _write_atomic(path, payload)
            db.upsert_variant(
                upload_id,
                variant_kind,
                path.relative_to(data_dir).as_posix(),
                _sha256(payload),
                v_width,
                v_height,
                len(payload),
            )
    except PublishFailed as exc:
        log.warning("upload %s: publish failed: %s", upload_id, exc)
        return _fail(db, data_dir, upload, sha256=digest)
    except Exception as exc:  # decode/encode surprises must not publish
        log.warning("upload %s: publish failed: %s", upload_id, exc)
        return _fail(db, data_dir, upload, sha256=digest)

    db.update_upload_pipeline(
        upload_id,
        sha256=digest,
        status=db_module.STATUS_ACTIVE,
        width=width,
        height=height,
        taken_at=taken_at,
        pipeline_version=PIPELINE_VERSION,
    )
    log.info("upload %s: published (%s, %dx%d)", upload_id, kind, width, height)
    if sweep_after:
        sweep_event(db, data_dir, upload["event_id"])
    return {"status": db_module.STATUS_ACTIVE, "skipped": False}


def _fail(db: Database, data_dir: Path, upload: dict, *, sha256: str | None) -> dict:
    _remove_variant_files(db, data_dir, upload)
    db.update_upload_pipeline(
        upload["id"],
        sha256=sha256,
        status=db_module.STATUS_PUBLISH_FAILED,
        width=upload.get("width"),
        height=upload.get("height"),
        taken_at=upload.get("taken_at"),
        pipeline_version=upload.get("pipeline_version"),
    )
    return {"status": db_module.STATUS_PUBLISH_FAILED, "skipped": False}


def delete_upload(db: Database, data_dir: Path, upload_id: int) -> bool:
    """Host-delete: variants go now, the original stays for restore."""
    upload = db.get_upload(upload_id)
    if upload is None:
        return False
    db.set_upload_status(upload_id, db_module.STATUS_DELETED)
    removed = _remove_variant_files(db, data_dir, upload)
    log.info("upload %s: deleted, %d variant file(s) removed", upload_id, removed)
    sweep_event(db, data_dir, upload["event_id"])
    return True


def restore_upload(db: Database, data_dir: Path, upload_id: int) -> dict | None:
    """Undo a delete by re-running the pipeline from the original."""
    upload = db.get_upload(upload_id)
    if upload is None:
        return None
    db.set_upload_status(upload_id, db_module.STATUS_ACTIVE)
    return process_upload(db, data_dir, upload_id, force=True)


def sweep_event(db: Database, data_dir: Path, event_id: str) -> dict:
    """Reconcile one event's published tree with the database.

    Files the database does not expect (orphans, temporary leftovers,
    variants of deleted or failed uploads) are removed; active
    uploads with missing or stale variants are regenerated.
    """
    removed = 0
    regenerated = 0
    uploads = db.list_uploads(event_id)
    expected: set[Path] = set()
    for upload in uploads:
        if upload["status"] != db_module.STATUS_ACTIVE:
            continue
        for variant in db.list_variants(upload["id"]):
            expected.add((data_dir / variant["path"]).resolve())

    published_root = data_dir / "events" / event_id / "published"
    if published_root.is_dir():
        for path in sorted(published_root.rglob("*"), reverse=True):
            if path.is_file() and path.resolve() not in expected:
                path.unlink()
                removed += 1
            elif path.is_dir():
                try:
                    path.rmdir()
                except OSError:
                    pass

    for upload in uploads:
        if upload["status"] != db_module.STATUS_ACTIVE:
            continue
        if not _variants_present(db, data_dir, upload):
            result = process_upload(
                db, data_dir, upload["id"], force=True, sweep_after=False
            )
            if result["status"] == db_module.STATUS_ACTIVE:
                regenerated += 1

    log.info(
        "sweep event %s: removed %d orphan file(s), regenerated %d upload(s)",
        event_id,
        removed,
        regenerated,
    )
    return {"removed": removed, "regenerated": regenerated}


def sweep_all(db: Database, data_dir: Path) -> None:
    for event in db.list_events():
        try:
            sweep_event(db, data_dir, event["id"])
        except Exception:
            log.exception("startup sweep failed for event %s", event["id"])
