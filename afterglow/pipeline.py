# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""Publish pipeline (T6 F-2/F-3/I-7): metadata modes, large, live photos.

Photo variants: publish (cleaned original/full-size), large (2048 q82),
medium (1280 q80), thumb (480 q80).  Live photos add a video preview and
keep their static image variants.  Video previews use the 720p fit-box;
live dynamic previews follow the same rules.  PIPELINE_VERSION 2.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from fussel_privacy import TEMPORARY_SUFFIX, remove_location

from . import db as db_module
from . import layout
from . import metadata as meta
from . import video as video_module
from .db import Database
from .uploads import detect_kind

register_heif_opener()

log = logging.getLogger("afterglow.pipeline")

PIPELINE_VERSION = 3

PHOTO_VARIANT_KINDS = ("publish", "large", "medium", "thumb")
LIVE_VARIANT_KINDS = PHOTO_VARIANT_KINDS + ("preview",)
VIDEO_VARIANT_KINDS = ("preview", "poster", "poster_thumb")
VARIANT_KINDS = tuple(
    dict.fromkeys(PHOTO_VARIANT_KINDS + LIVE_VARIANT_KINDS + VIDEO_VARIANT_KINDS)
)
LARGE_MAX_EDGE = 2048
LARGE_JPEG_QUALITY = 82
MEDIUM_MAX_EDGE = 1280
THUMB_MAX_EDGE = 480
VARIANT_JPEG_QUALITY = 80
HEIC_JPEG_QUALITY = 92
LIVE_PAIR_WINDOW_SECONDS = 10

FAILURE_CODES = frozenset(
    {
        "image_decode_failed",
        "image_processing_failed",
        "video_transcode_failed",
        "video_poster_failed",
        "validation_failed",
        "storage_unavailable",
        "unknown",
    }
)


def expected_variant_kinds(kind: str) -> tuple[str, ...]:
    if kind == "video":
        return VIDEO_VARIANT_KINDS
    if kind == "live":
        return LIVE_VARIANT_KINDS
    return PHOTO_VARIANT_KINDS


class PublishFailed(Exception):
    def __init__(self, message: str, code: str = "image_processing_failed"):
        super().__init__(message)
        self.code = code


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _published_dir(
    db: Database, upload_dir: Path, event_id: str, upload_id: int
) -> Path:
    return layout.published_root(db, upload_dir, event_id) / str(upload_id)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + TEMPORARY_SUFFIX)
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_renditions(
    db: Database,
    upload_dir: Path,
    upload: dict,
    renditions: dict[str, tuple[str, bytes, int, int]],
) -> list[tuple[str, str, str, int | None, int | None, int]]:
    """Stage every rendition first, then swap files in with rollback.

    Existing variants stay untouched if staging fails; once all new files are
    written, old files are moved aside and restored if any replace fails.
    """
    directory = _published_dir(
        db, upload_dir, upload["event_id"], upload["id"]
    )
    directory.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    staged: list[tuple[Path, Path, tuple]] = []
    try:
        for variant_kind, (name, payload, width, height) in renditions.items():
            path = directory / name
            tmp_path = directory / f".{name}.new-{token}"
            _write_atomic(tmp_path, payload)
            staged.append(
                (
                    path,
                    tmp_path,
                    (
                        variant_kind,
                        path.relative_to(upload_dir).as_posix(),
                        _sha256(payload),
                        width,
                        height,
                        len(payload),
                    ),
                )
            )
        backups: dict[Path, Path] = {}
        installed: list[Path] = []
        try:
            for path, tmp_path, _meta in staged:
                if path.exists():
                    backup = path.with_name(f".{path.name}.bak-{token}")
                    os.replace(path, backup)
                    backups[path] = backup
                os.replace(tmp_path, path)
                installed.append(path)
        except Exception:
            for path in installed:
                path.unlink(missing_ok=True)
            for path, backup in backups.items():
                if backup.exists():
                    os.replace(backup, path)
            raise
        finally:
            for backup in backups.values():
                backup.unlink(missing_ok=True)
        return [meta for _path, _tmp, meta in staged]
    finally:
        for _path, tmp_path, _meta in staged:
            tmp_path.unlink(missing_ok=True)


def _extract_taken_at(image: Image.Image) -> str | None:
    try:
        exif = image.getexif()
        raw = None
        try:
            raw = exif.get_ifd(0x8769).get(36867)
        except Exception:
            raw = None
        if not raw:
            raw = exif.get(306)
        if not raw:
            return None
        text = str(raw).strip()
        if len(text) >= 19 and text[4] == ":" and text[7] == ":":
            return (
                text[:4]
                + "-"
                + text[5:7]
                + "-"
                + text[8:10]
                + "T"
                + text[11:19]
            )
        return text or None
    except Exception:
        return None


def _open_image(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data))
    image.load()
    return image


def _image_exif_info(data: bytes, kind: str, image: Image.Image) -> tuple[bytes | None, bytes | None, bytes | None]:
    exif = None
    xmp = None
    icc = image.info.get("icc_profile")
    if kind == "jpeg":
        exif = meta.extract_jpeg_exif(data)
        xmp = meta.extract_jpeg_xmp(data)
    elif kind == "png":
        exif = meta.extract_png_exif(data)
        xmp = meta.extract_png_xmp(data)
    elif kind == "heic":
        raw_exif = image.info.get("exif")
        if not raw_exif:
            try:
                raw_exif = image.getexif().tobytes()
            except Exception:
                raw_exif = None
        exif = raw_exif
        raw_xmp = image.info.get("xmp")
        if isinstance(raw_xmp, str):
            raw_xmp = raw_xmp.encode("utf-8")
        xmp = raw_xmp
    return exif, xmp, icc


def _preserve_original(data: bytes, kind: str) -> bytes:
    """F-2 preserved publish bytes (only thumbnail IFD + MakerNote removed)."""
    if kind == "heic":
        try:
            image = _open_image(data)
            exif, xmp, icc = _image_exif_info(data, kind, image)
            transposed = ImageOps.exif_transpose(image).convert("RGB")
            width, height = transposed.size
            exif_block = (
                meta.filter_tiff(
                    exif,
                    strict=False,
                    width=width,
                    height=height,
                    force_orientation_one=True,
                )
                if exif
                else None
            )
            buffer = io.BytesIO()
            save_kwargs = {"quality": HEIC_JPEG_QUALITY}
            if exif_block:
                save_kwargs["exif"] = b"Exif\x00\x00" + exif_block
            if icc:
                save_kwargs["icc_profile"] = icc
            transposed.save(buffer, "JPEG", **save_kwargs)
            out = buffer.getvalue()
            if xmp:
                out = meta.splice_jpeg_xmp(out, xmp)
        except Exception as exc:
            raise PublishFailed(
                f"HEIC decode failed: {exc}", "image_decode_failed"
            ) from exc
    elif kind == "jpeg":
        try:
            out = meta.jpeg_exif_preserve(data, strict=False)
        except Exception as exc:
            raise PublishFailed(
                f"metadata rebuild failed: {exc}", "image_processing_failed"
            ) from exc
    elif kind == "png":
        try:
            out = meta.png_exif_preserve(data, strict=False)
        except Exception as exc:
            raise PublishFailed(
                f"metadata rebuild failed: {exc}", "image_processing_failed"
            ) from exc
    else:
        out = remove_location(data)
        if out is None:
            raise PublishFailed(
                "location cleaning refused this file", "image_processing_failed"
            )
    try:
        _open_image(out)
    except Exception as exc:
        raise PublishFailed(
            f"cleaned image does not decode: {exc}", "image_processing_failed"
        ) from exc
    return out


def _clean_original(data: bytes, kind: str) -> bytes:
    """Strict F-2 publish bytes: Fussel container clean + strict EXIF rebuild."""
    if kind == "heic":
        try:
            image = _open_image(data)
            exif, _xmp, icc = _image_exif_info(data, kind, image)
            transposed = ImageOps.exif_transpose(image).convert("RGB")
            width, height = transposed.size
            strict_exif = (
                meta.filter_tiff(
                    exif,
                    strict=True,
                    width=width,
                    height=height,
                    force_orientation_one=True,
                )
                if exif
                else None
            )
            buffer = io.BytesIO()
            save_kwargs = {"quality": HEIC_JPEG_QUALITY}
            if strict_exif:
                save_kwargs["exif"] = b"Exif\x00\x00" + strict_exif
            if icc:
                save_kwargs["icc_profile"] = icc
            transposed.save(buffer, "JPEG", **save_kwargs)
            data = buffer.getvalue()
        except Exception as exc:
            raise PublishFailed(
                f"HEIC decode failed: {exc}", "image_decode_failed"
            ) from exc
    cleaned = remove_location(data)
    if cleaned is None:
        raise PublishFailed(
            "location cleaning refused this file", "image_processing_failed"
        )
    try:
        if kind == "jpeg" or kind == "heic":
            cleaned = meta.jpeg_exif_strict(cleaned)
        elif kind == "png":
            cleaned = meta.png_exif_strict(cleaned)
    except Exception as exc:
        raise PublishFailed(
            f"strict metadata rebuild failed: {exc}", "image_processing_failed"
        ) from exc
    try:
        _open_image(cleaned)
    except Exception as exc:
        raise PublishFailed(
            f"cleaned image does not decode: {exc}", "image_processing_failed"
        ) from exc
    return cleaned


def _make_variant(
    cleaned: bytes,
    max_edge: int,
    *,
    jpeg_quality: int = VARIANT_JPEG_QUALITY,
    exif_tiff: bytes | None = None,
    icc: bytes | None = None,
) -> tuple[bytes, int, int]:
    image = _open_image(cleaned)
    image = ImageOps.exif_transpose(image).convert("RGB")
    image.thumbnail((max_edge, max_edge), Image.LANCZOS)
    buffer = io.BytesIO()
    save_kwargs = {"quality": jpeg_quality}
    if exif_tiff:
        # Rebuild against the actual scaled dimensions with Orientation=1.
        exif_block = meta.filter_tiff(
            exif_tiff,
            strict=False,
            width=image.width,
            height=image.height,
            force_orientation_one=True,
        )
        if exif_block:
            save_kwargs["exif"] = b"Exif\x00\x00" + exif_block
    if icc:
        save_kwargs["icc_profile"] = icc
    image.save(buffer, "JPEG", **save_kwargs)
    return buffer.getvalue(), image.width, image.height


def _variants_present(
    db: Database, upload_dir: Path, upload: dict, *, fast: bool = False
) -> bool:
    """Whether every expected variant exists and matches its record.

    ``fast`` only compares the recorded byte size against the file size.
    Post-publish sweeps use it so publishing one photo does not re-hash the
    whole event (a 500-photo event would otherwise read gigabytes per
    upload). The trade-off: a same-size corrupted file is not detected by
    the fast path; startup and explicit repair sweeps keep the full sha256
    check as the backstop.
    """
    for kind in expected_variant_kinds(upload.get("kind", "photo")):
        variant = db.get_variant(upload["id"], kind)
        if variant is None:
            return False
        path = upload_dir / variant["path"]
        if not path.is_file():
            return False
        if fast:
            try:
                if path.stat().st_size != int(variant["bytes"]):
                    return False
            except (OSError, TypeError, ValueError):
                return False
        elif _sha256(path.read_bytes()) != variant["sha256"]:
            return False
    return True


def _remove_variant_files(db: Database, upload_dir: Path, upload: dict) -> int:
    removed = 0
    directory = _published_dir(
        db, upload_dir, upload["event_id"], upload["id"]
    )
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


def _event_strip_metadata(db: Database, event_id: str) -> bool:
    event = db.get_event(event_id)
    return bool(event.get("strip_metadata", 1)) if event else True


def _photo_renditions(
    cleaned: bytes, strip_metadata: bool, original_exif: bytes | None, icc: bytes | None,
    taken_at: str | None,
):
    publish_image = _open_image(cleaned)
    display = ImageOps.exif_transpose(publish_image)
    width, height = display.size
    kind = detect_kind(cleaned[:16])
    publish_name = "publish.png" if kind == "png" else "publish.jpg"
    exif_for_variants = original_exif if not strip_metadata else None
    large, lw, lh = _make_variant(
        cleaned,
        LARGE_MAX_EDGE,
        jpeg_quality=LARGE_JPEG_QUALITY,
        exif_tiff=exif_for_variants,
        icc=icc if not strip_metadata else None,
    )
    medium, mw, mh = _make_variant(
        cleaned,
        MEDIUM_MAX_EDGE,
        exif_tiff=exif_for_variants,
        icc=icc if not strip_metadata else None,
    )
    thumb, tw, th = _make_variant(
        cleaned,
        THUMB_MAX_EDGE,
        exif_tiff=exif_for_variants,
        icc=icc if not strip_metadata else None,
    )
    return {
        "publish": (publish_name, cleaned, width, height),
        "large": ("large.jpg", large, lw, lh),
        "medium": ("medium.jpg", medium, mw, mh),
        "thumb": ("thumb.jpg", thumb, tw, th),
    }, width, height, taken_at


def _process_photo_bytes(
    db: Database,
    upload_dir: Path,
    upload: dict,
    data: bytes,
    kind: str,
    *,
    strip_metadata: bool,
    original_exif: bytes | None = None,
    icc: bytes | None = None,
    taken_at: str | None = None,
) -> tuple[dict, int, int, str | None]:
    """Return renditions, display width/height, taken_at for a static photo."""
    probe = _open_image(data)
    if taken_at is None:
        taken_at = _extract_taken_at(probe)
    if original_exif is None or icc is None:
        exif, _xmp, image_icc = _image_exif_info(data, kind, probe)
        if original_exif is None:
            original_exif = exif
        if icc is None:
            icc = image_icc
    cleaned = (
        _clean_original(data, kind)
        if strip_metadata
        else _preserve_original(data, kind)
    )
    renditions, width, height, taken_at = _photo_renditions(
        cleaned, strip_metadata, original_exif, icc, taken_at
    )
    return renditions, width, height, taken_at


def _created_timestamp(value: str) -> float | None:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return (
            datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
            .replace(tzinfo=timezone.utc)
            .timestamp()
        )
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.timestamp()
        except Exception:
            return None


def _stem(filename: str) -> str:
    return Path(filename).stem.casefold()


def _upload_capture_timestamp(upload: dict, upload_dir: Path) -> float | None:
    """Best-effort capture time: stored taken_at, EXIF, container, upload time."""
    stored = upload.get("taken_at")
    if stored:
        timestamp = _created_timestamp(stored)
        if timestamp is not None:
            return timestamp
    try:
        path = upload_dir / upload["stored_path"]
        data = path.read_bytes()
    except (OSError, KeyError, TypeError):
        data = None
        path = None
    if data is not None:
        kind = detect_kind(data[:16])
        if kind in ("jpeg", "png", "heic"):
            try:
                image = _open_image(data)
                taken_at = _extract_taken_at(image)
                timestamp = _created_timestamp(taken_at or "")
                if timestamp is not None:
                    return timestamp
            except Exception:
                pass
        elif kind == "video" and path is not None:
            try:
                info = video_module.probe_video(path)
                timestamp = _created_timestamp(info.get("taken_at") or "")
                if timestamp is not None:
                    return timestamp
            except Exception:
                pass
    return _created_timestamp(upload.get("created_at", ""))


def _find_partner(
    db: Database, upload_dir: Path, upload: dict, *, want: str
) -> dict | None:
    current_ts = _upload_capture_timestamp(upload, upload_dir)
    if current_ts is None:
        return None
    stem = _stem(upload.get("original_filename", ""))
    for candidate in db.list_uploads(upload["event_id"]):
        if candidate["id"] == upload["id"]:
            continue
        if want == "photo":
            if candidate.get("kind") not in ("photo",):
                continue
        else:
            if candidate.get("kind") != "video":
                continue
        if candidate.get("status") in (
            db_module.STATUS_DELETED,
            db_module.STATUS_PUBLISH_FAILED,
        ):
            continue
        if _stem(candidate.get("original_filename", "")) != stem:
            continue
        other_ts = _upload_capture_timestamp(candidate, upload_dir)
        if other_ts is None or abs(current_ts - other_ts) > LIVE_PAIR_WINDOW_SECONDS:
            continue
        return candidate
    return None


def _motion_flag(text: str) -> bool:
    return bool(re.search(r"GCamera:MotionPhoto\s*=\s*[\"']?1\b", text))


def _xml_attr(attrs: str, name: str) -> str | None:
    match = re.search(
        rf"(?:[A-Za-z_][\w.-]*:)?{name}\s*=\s*([\"'])(.*?)\1",
        attrs,
        re.S,
    )
    return match.group(2) if match else None


def _xml_child(body: str | None, name: str) -> str | None:
    if not body:
        return None
    match = re.search(
        rf"<(?:[A-Za-z_][\w.-]*:)?{name}\b[^>]*>(.*?)</(?:[A-Za-z_][\w.-]*:)?{name}\s*>",
        body,
        re.S,
    )
    if not match:
        return None
    value = re.sub(r"<[^>]+>", "", match.group(1)).strip()
    return value or None


def _item_field(attrs: str, body: str | None, name: str) -> str | None:
    value = _xml_attr(attrs, name)
    if value is not None:
        return value.strip()
    return _xml_child(body, name)


def _container_motion_tail(xmp: bytes | None) -> tuple[int, int] | None:
    """Return (length, padding) for the MotionPhoto video/mp4 item.

    Each rdf:li / Item element is treated as one block; fields may appear in
    any order as attributes or child elements inside that block.
    """
    if not xmp:
        return None
    text = xmp.decode("utf-8", "ignore")
    if not _motion_flag(text):
        return None
    block_patterns = (
        re.compile(
            r"<(?P<tag>(?:[A-Za-z_][\w.-]*:)?li)\b(?P<attrs>[^>]*?)"
            r"(?:/>|>(?P<body>.*?)</(?P=tag)\s*>)",
            re.S,
        ),
        re.compile(
            r"<(?P<tag>(?:[A-Za-z_][\w.-]*:)?Item)\b(?P<attrs>[^>]*?)"
            r"(?:/>|>(?P<body>.*?)</(?P=tag)\s*>)",
            re.S,
        ),
    )
    for block_re in block_patterns:
        for match in block_re.finditer(text):
            attrs = match.group("attrs") or ""
            body = match.group("body")
            semantic = _item_field(attrs, body, "Semantic")
            mime = _item_field(attrs, body, "Mime")
            if semantic != "MotionPhoto" or mime != "video/mp4":
                continue
            length_raw = _item_field(attrs, body, "Length")
            padding_raw = _item_field(attrs, body, "Padding")
            if (
                not length_raw
                or not padding_raw
                or not length_raw.isdigit()
                or not padding_raw.isdigit()
            ):
                continue
            return int(length_raw), int(padding_raw)
    return None


def _motion_candidate_bounds(
    data_len: int, xmp: bytes | None
) -> tuple[int, int] | None:
    """Return absolute (start, end) bounds for an embedded MP4 candidate."""
    if not xmp:
        return None
    text = xmp.decode("utf-8", "ignore")
    if not _motion_flag(text):
        return None
    old = re.search(r"(?:GCamera:)?MicroVideoOffset\s*=\s*[\"']?(\d+)", text)
    if old:
        offset = int(old.group(1))
        if 12 < offset < data_len:
            return data_len - offset, data_len
    tail = _container_motion_tail(xmp)
    if tail is not None:
        length, padding = tail
        start = data_len - padding - length
        end = start + length
        if length >= 12 and padding >= 0 and 0 <= start < end <= data_len:
            return start, end
    return None


def _motion_regex(xmp: bytes | None) -> int | None:
    if not xmp:
        return None
    text = xmp.decode("utf-8", "ignore")
    if not _motion_flag(text):
        return None
    match = re.search(
        r"(?:GCamera:)?MicroVideoOffset\s*=\s*[\"']?(\d+)", text
    )
    if not match:
        return None
    return int(match.group(1))


def extract_android_motion(data: bytes) -> bytes | None:
    """Extract Android Motion Photo trailing MP4 if XMP marker + ftyp verify."""
    if detect_kind(data[:16]) != "jpeg":
        return None
    xmp = meta.extract_jpeg_xmp(data)
    bounds = _motion_candidate_bounds(len(data), xmp)
    if bounds is None:
        return None
    start, end = bounds
    candidate = data[start:end]
    if len(candidate) < 12 or candidate[4:8] != b"ftyp":
        return None
    return candidate


def detect_android_motion_header(path: Path) -> bool:
    """Fast XMP-header recheck for startup backfill; seeks only to MP4 head."""
    size = path.stat().st_size
    xmp = meta.read_jpeg_xmp_header(path)
    bounds = _motion_candidate_bounds(size, xmp)
    if bounds is None:
        return False
    start, end = bounds
    if end - start < 12:
        return False
    with path.open("rb") as fh:
        fh.seek(start)
        head = fh.read(12)
    return len(head) >= 8 and head[4:8] == b"ftyp"


def _write_motion_file(upload_dir: Path, upload: dict, payload: bytes, ext: str) -> str:
    stored = Path(upload["stored_path"])
    motion_rel = stored.with_name(stored.stem + "_motion" + ext)
    _write_atomic(upload_dir / motion_rel, payload)
    return motion_rel.as_posix()


def _transcode_preview(src: Path, dst: Path, strip_metadata: bool) -> dict:
    if strip_metadata:
        return video_module.transcode_preview(src, dst)
    return video_module.transcode_preview(src, dst, strip_metadata=False)


def _process_live_bundle(
    db: Database,
    upload_dir: Path,
    upload: dict,
    *,
    data: bytes,
    kind: str,
    motion_rel: str,
    motion_bytes: bytes | None,
    strip_metadata: bool,
    taken_at: str | None = None,
    original_exif: bytes | None = None,
    icc: bytes | None = None,
    sweep_after: bool = True,
    preserve_existing: bool = False,
) -> dict:
    upload_id = upload["id"]

    def fail_live(error: str) -> dict:
        if preserve_existing:
            log.warning(
                "live %s: %s; preserving existing active upload and variants",
                upload_id,
                error,
            )
            return {
                "status": db_module.STATUS_ACTIVE,
                "skipped": True,
                "error": error,
            }
        return _fail(
            db, upload_dir, upload, sha256=_sha256(data), error=error
        )

    movie_path = upload_dir / motion_rel
    with tempfile.TemporaryDirectory(prefix="afterglow-live-") as tmp:
        temp_dir = Path(tmp)
        if motion_bytes is not None:
            _write_atomic(movie_path, motion_bytes)
        if not movie_path.is_file():
            return fail_live("storage_unavailable")
        try:
            info = video_module.probe_video(movie_path)
        except Exception as exc:
            log.warning("live %s: video validation failed: %s", upload_id, exc)
            return fail_live("validation_failed")
        preview_tmp = temp_dir / "preview.mp4"
        try:
            _transcode_preview(movie_path, preview_tmp, strip_metadata)
            preview_bytes = preview_tmp.read_bytes()
            preview_info = video_module.probe_video(preview_tmp)
            preview_width = int(preview_info["width"])
            preview_height = int(preview_info["height"])
        except Exception as exc:
            log.warning("live %s: preview transcode failed: %s", upload_id, exc)
            return fail_live("video_transcode_failed")
    try:
        renditions, width, height, taken_at = _process_photo_bytes(
            db,
            upload_dir,
            upload,
            data,
            kind,
            strip_metadata=strip_metadata,
            original_exif=original_exif,
            icc=icc,
            taken_at=taken_at,
        )
    except PublishFailed as exc:
        log.warning("live %s: static publish failed: %s", upload_id, exc)
        return fail_live(exc.code)
    except Exception as exc:
        log.warning("live %s: static publish failed: %s", upload_id, exc)
        return fail_live("image_processing_failed")
    renditions["preview"] = (
        "preview.mp4",
        preview_bytes,
        preview_width,
        preview_height,
    )
    current = db.get_upload(upload_id)
    if current is None or current["status"] == db_module.STATUS_DELETED:
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    try:
        variants = _write_renditions(db, upload_dir, upload, renditions)
    except Exception as exc:
        log.warning("live %s: publish failed: %s", upload_id, exc)
        return fail_live("storage_unavailable")
    if not db.finalize_upload_pipeline(
        upload_id,
        sha256=_sha256(data),
        status=db_module.STATUS_ACTIVE,
        width=width,
        height=height,
        taken_at=taken_at,
        pipeline_version=PIPELINE_VERSION,
        variants=variants,
        duration_s=info.get("duration_s"),
        video_codec=info.get("video_codec"),
        update_video_meta=True,
        kind="live",
        motion_path=motion_rel,
    ):
        _remove_variant_files(db, upload_dir, upload)
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    log.info("live %s: published (%dx%d static + preview)", upload_id, width, height)
    if sweep_after:
        sweep_event(
            db, upload_dir, upload["event_id"], fast_variants=True
        )
    return {"status": db_module.STATUS_ACTIVE, "skipped": False}


def _merge_video_into_photo(
    db: Database, upload_dir: Path, photo: dict, video: dict, *, sweep_after: bool
) -> dict:
    """MOV-first / photo-later pairing: photo row becomes live; video row gone."""
    strip_metadata = _event_strip_metadata(db, photo["event_id"])
    try:
        photo_data = (upload_dir / photo["stored_path"]).read_bytes()
    except OSError:
        return _fail(
            db, upload_dir, photo, sha256=None, error="storage_unavailable"
        )
    kind = detect_kind(photo_data[:16]) or "jpeg"
    probe = _open_image(photo_data)
    original_exif, _xmp, icc = _image_exif_info(photo_data, kind, probe)
    taken_at = _extract_taken_at(probe)
    # Remove the temporary video row/variants; keep the moving source as
    # <photo stem>_motion.mp4 in the same directory as the photo.
    motion_rel = video["stored_path"]
    if layout.is_layout_v2(db, upload_dir, photo["event_id"]):
        photo_root = layout.event_root(
            db, upload_dir, photo["event_id"]
        )
        photo_path = upload_dir / photo["stored_path"]
        motion_path = photo_root / (photo_path.stem + "_motion.mp4")
        old_video_path = upload_dir / video["stored_path"]
        try:
            if old_video_path.is_file() and old_video_path.resolve() != motion_path.resolve():
                old_video_path.replace(motion_path)
            motion_rel = motion_path.relative_to(upload_dir).as_posix()
        except OSError:
            return _fail(
                db, upload_dir, photo, sha256=None, error="storage_unavailable"
            )
    _remove_variant_files(db, upload_dir, video)
    db.remove_upload_record(video["id"])
    if photo.get("status") == db_module.STATUS_DELETED:
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    return _process_live_bundle(
        db,
        upload_dir,
        photo,
        data=photo_data,
        kind=kind,
        motion_rel=motion_rel,
        motion_bytes=None,
        strip_metadata=strip_metadata,
        taken_at=taken_at,
        original_exif=original_exif,
        icc=icc,
        sweep_after=sweep_after,
    )


def process_upload(
    db: Database,
    upload_dir: Path,
    upload_id: int,
    *,
    force: bool = False,
    sweep_after: bool = True,
) -> dict:
    upload = db.get_upload(upload_id)
    if upload is None:
        raise ValueError(f"unknown upload {upload_id}")
    if upload.get("kind") == "video":
        return _process_video(
            db, upload_dir, upload, force=force, sweep_after=sweep_after
        )
    if upload.get("kind") == "live":
        return _process_live_existing(
            db, upload_dir, upload, force=force, sweep_after=sweep_after
        )

    if upload["status"] == db_module.STATUS_DELETED and not force:
        return {"status": upload["status"], "skipped": True}

    original_path = upload_dir / upload["stored_path"]
    try:
        data = original_path.read_bytes()
    except OSError as exc:
        log.warning("upload %s: original unreadable: %s", upload_id, exc)
        return _fail(db, upload_dir, upload, sha256=None, error="storage_unavailable")

    digest = _sha256(data)
    if (
        not force
        and upload["status"] == db_module.STATUS_ACTIVE
        and upload.get("sha256") == digest
        and upload.get("pipeline_version") == PIPELINE_VERSION
        and _variants_present(db, upload_dir, upload)
    ):
        return {"status": upload["status"], "skipped": True}

    kind = detect_kind(data[:16])
    if kind is None:
        log.warning("upload %s: unrecognised image type", upload_id)
        return _fail(db, upload_dir, upload, sha256=digest, error="validation_failed")

    try:
        probe = _open_image(data)
        taken_at = _extract_taken_at(probe)
        original_exif, _xmp, icc = _image_exif_info(data, kind, probe)
    except Exception as exc:
        log.warning("upload %s: image decode failed: %s", upload_id, exc)
        return _fail(db, upload_dir, upload, sha256=digest, error="image_decode_failed")

    strip_metadata = _event_strip_metadata(db, upload["event_id"])

    # F-3 Android Motion Photo: appended MP4 marked in JPEG XMP.
    motion_bytes = extract_android_motion(data)
    if motion_bytes is not None:
        motion_rel = _write_motion_file(upload_dir, upload, motion_bytes, ".mp4")
        preserve_existing = (
            upload["status"] == db_module.STATUS_ACTIVE
            and _variants_present(db, upload_dir, upload)
        )
        return _process_live_bundle(
            db,
            upload_dir,
            upload,
            data=data,
            kind=kind,
            motion_rel=motion_rel,
            motion_bytes=None,
            strip_metadata=strip_metadata,
            taken_at=taken_at,
            original_exif=original_exif,
            icc=icc,
            sweep_after=sweep_after,
            preserve_existing=preserve_existing,
        )

    # F-3 iPhone pairing: photo arrives after an unpaired MOV.
    video_partner = _find_partner(db, upload_dir, upload, want="video")
    if video_partner is not None and (
        upload_dir / video_partner["stored_path"]
    ).is_file():
        return _merge_video_into_photo(
            db, upload_dir, upload, video_partner, sweep_after=sweep_after
        )

    try:
        renditions, width, height, taken_at = _process_photo_bytes(
            db,
            upload_dir,
            upload,
            data,
            kind,
            strip_metadata=strip_metadata,
            original_exif=original_exif,
            icc=icc,
            taken_at=taken_at,
        )
    except PublishFailed as exc:
        log.warning("upload %s: publish failed: %s", upload_id, exc)
        return _fail(db, upload_dir, upload, sha256=digest, error=exc.code)
    except Exception as exc:
        log.warning("upload %s: publish failed: %s", upload_id, exc)
        return _fail(
            db, upload_dir, upload, sha256=digest, error="image_processing_failed"
        )

    current = db.get_upload(upload_id)
    if current is None or current["status"] == db_module.STATUS_DELETED:
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    try:
        variants = _write_renditions(db, upload_dir, upload, renditions)
    except Exception as exc:
        log.warning("upload %s: publish failed: %s", upload_id, exc)
        return _fail(db, upload_dir, upload, sha256=digest, error="storage_unavailable")

    if not db.finalize_upload_pipeline(
        upload_id,
        sha256=digest,
        status=db_module.STATUS_ACTIVE,
        width=width,
        height=height,
        taken_at=taken_at,
        pipeline_version=PIPELINE_VERSION,
        variants=variants,
    ):
        _remove_variant_files(db, upload_dir, upload)
        log.info("upload %s: discarded result after host delete", upload_id)
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    log.info("upload %s: published (%s, %dx%d)", upload_id, kind, width, height)
    if sweep_after:
        sweep_event(
            db, upload_dir, upload["event_id"], fast_variants=True
        )
    return {"status": db_module.STATUS_ACTIVE, "skipped": False}


def _process_live_existing(
    db: Database,
    upload_dir: Path,
    upload: dict,
    *,
    force: bool = False,
    sweep_after: bool = True,
) -> dict:
    upload_id = upload["id"]
    if upload["status"] == db_module.STATUS_DELETED and not force:
        return {"status": upload["status"], "skipped": True}
    preserve_existing = (
        upload["status"] == db_module.STATUS_ACTIVE
        and _variants_present(db, upload_dir, upload)
    )

    def fail_existing(error: str, sha256: str | None) -> dict:
        if preserve_existing:
            log.warning(
                "live %s: %s; preserving existing active upload and variants",
                upload_id,
                error,
            )
            return {"status": db_module.STATUS_ACTIVE, "skipped": True, "error": error}
        return _fail(db, upload_dir, upload, sha256=sha256, error=error)

    original_path = upload_dir / upload["stored_path"]
    try:
        data = original_path.read_bytes()
    except OSError as exc:
        log.warning("live %s: original unreadable: %s", upload_id, exc)
        return fail_existing("storage_unavailable", None)
    digest = _sha256(data)
    if (
        not force
        and upload["status"] == db_module.STATUS_ACTIVE
        and upload.get("sha256") == digest
        and upload.get("pipeline_version") == PIPELINE_VERSION
        and _variants_present(db, upload_dir, upload)
    ):
        return {"status": upload["status"], "skipped": True}
    kind = detect_kind(data[:16]) or "jpeg"
    try:
        probe = _open_image(data)
        taken_at = _extract_taken_at(probe)
        original_exif, _xmp, icc = _image_exif_info(data, kind, probe)
    except Exception as exc:
        log.warning("live %s: image decode failed: %s", upload_id, exc)
        return fail_existing("image_decode_failed", digest)
    motion_rel = upload.get("motion_path")
    if not motion_rel:
        return fail_existing("storage_unavailable", digest)
    return _process_live_bundle(
        db,
        upload_dir,
        upload,
        data=data,
        kind=kind,
        motion_rel=motion_rel,
        motion_bytes=None,
        strip_metadata=_event_strip_metadata(db, upload["event_id"]),
        taken_at=taken_at,
        original_exif=original_exif,
        icc=icc,
        sweep_after=sweep_after,
        preserve_existing=preserve_existing,
    )


def _process_video(
    db: Database,
    upload_dir: Path,
    upload: dict,
    *,
    force: bool = False,
    sweep_after: bool = True,
) -> dict:
    upload_id = upload["id"]
    if upload["status"] == db_module.STATUS_DELETED and not force:
        return {"status": upload["status"], "skipped": True}

    # F-3 iPhone pairing: MOV first, then a matching photo already/also uploaded.
    photo_partner = _find_partner(db, upload_dir, upload, want="photo")
    if photo_partner is not None:
        return _merge_video_into_photo(
            db, upload_dir, photo_partner, upload, sweep_after=sweep_after
        )

    original_path = upload_dir / upload["stored_path"]
    try:
        data = original_path.read_bytes()
    except OSError as exc:
        log.warning("video %s: original unreadable: %s", upload_id, exc)
        return _fail(db, upload_dir, upload, sha256=None, error="storage_unavailable")

    digest = _sha256(data)
    if (
        not force
        and upload["status"] == db_module.STATUS_ACTIVE
        and upload.get("sha256") == digest
        and upload.get("pipeline_version") == PIPELINE_VERSION
        and _variants_present(db, upload_dir, upload)
    ):
        return {"status": upload["status"], "skipped": True}
    strip_metadata = _event_strip_metadata(db, upload["event_id"])

    with tempfile.TemporaryDirectory(prefix="afterglow-video-") as tmp:
        temp_dir = Path(tmp)
        preview_tmp = temp_dir / "preview.mp4"
        poster_tmp = temp_dir / "poster.jpg"
        try:
            info = video_module.probe_video(original_path)
        except Exception as exc:
            log.warning("video %s: validation failed: %s", upload_id, exc)
            return _fail(db, upload_dir, upload, sha256=digest, error="validation_failed")
        try:
            _transcode_preview(original_path, preview_tmp, strip_metadata)
            preview_bytes = preview_tmp.read_bytes()
            preview_info = video_module.probe_video(preview_tmp)
            preview_width = int(preview_info["width"])
            preview_height = int(preview_info["height"])
        except Exception as exc:
            log.warning("video %s: transcode failed: %s", upload_id, exc)
            return _fail(
                db, upload_dir, upload, sha256=digest, error="video_transcode_failed"
            )
        try:
            video_module.extract_poster(preview_tmp, poster_tmp)
            poster_raw = poster_tmp.read_bytes()
            # Posters never carry EXIF/GPS regardless of the event setting.
            cleaned_poster = remove_location(poster_raw)
            if cleaned_poster is None:
                raise PublishFailed("poster cleaning refused")
            cleaned_poster = meta.jpeg_exif_strict(cleaned_poster)
            with Image.open(io.BytesIO(cleaned_poster)) as poster_image:
                poster_width, poster_height = poster_image.size
            thumb_payload, thumb_width, thumb_height = _make_variant(
                cleaned_poster, THUMB_MAX_EDGE
            )
            renditions = {
                "preview": (
                    "preview.mp4",
                    preview_bytes,
                    preview_width,
                    preview_height,
                ),
                "poster": (
                    "poster.jpg",
                    cleaned_poster,
                    poster_width,
                    poster_height,
                ),
                "poster_thumb": (
                    "poster_thumb.jpg",
                    thumb_payload,
                    thumb_width,
                    thumb_height,
                ),
            }
        except Exception as exc:
            log.warning("video %s: poster failed: %s", upload_id, exc)
            return _fail(
                db, upload_dir, upload, sha256=digest, error="video_poster_failed"
            )

    current = db.get_upload(upload_id)
    if current is None or current["status"] == db_module.STATUS_DELETED:
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    try:
        variants = _write_renditions(db, upload_dir, upload, renditions)
    except Exception as exc:
        log.warning("video %s: publish failed: %s", upload_id, exc)
        return _fail(db, upload_dir, upload, sha256=digest, error="storage_unavailable")

    if not db.finalize_upload_pipeline(
        upload_id,
        sha256=digest,
        status=db_module.STATUS_ACTIVE,
        width=preview_width,
        height=preview_height,
        taken_at=info.get("taken_at"),
        pipeline_version=PIPELINE_VERSION,
        variants=variants,
        duration_s=info.get("duration_s"),
        video_codec=info.get("video_codec"),
        update_video_meta=True,
    ):
        _remove_variant_files(db, upload_dir, upload)
        log.info("video %s: discarded result after host delete", upload_id)
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    log.info(
        "video %s: published (%s, %dx%d)",
        upload_id,
        info.get("video_codec"),
        preview_width,
        preview_height,
    )
    if sweep_after:
        sweep_event(
            db, upload_dir, upload["event_id"], fast_variants=True
        )
    return {"status": db_module.STATUS_ACTIVE, "skipped": False}


def _fail(
    db: Database,
    upload_dir: Path,
    upload: dict,
    *,
    sha256: str | None,
    error: str | None = None,
) -> dict:
    current = db.get_upload(upload["id"])
    _remove_variant_files(db, upload_dir, upload)
    if current is not None and current["status"] == db_module.STATUS_DELETED:
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    updated = db.fail_upload_pipeline(
        upload["id"],
        sha256=sha256,
        width=upload.get("width"),
        height=upload.get("height"),
        taken_at=upload.get("taken_at"),
        pipeline_version=upload.get("pipeline_version"),
    )
    if not updated:
        _remove_variant_files(db, upload_dir, upload)
        return {"status": db_module.STATUS_DELETED, "skipped": True}
    code = error if error in FAILURE_CODES else "unknown"
    return {
        "status": db_module.STATUS_PUBLISH_FAILED,
        "skipped": False,
        "error": code,
    }


def delete_upload(db: Database, upload_dir: Path, upload_id: int) -> bool:
    upload = db.get_upload(upload_id)
    if upload is None:
        return False
    db.set_upload_status(upload_id, db_module.STATUS_DELETED)
    db.cancel_queued_tasks(upload_id, "upload deleted")
    removed = _remove_variant_files(db, upload_dir, upload)
    log.info("upload %s: deleted, %d variant file(s) removed", upload_id, removed)
    sweep_event(db, upload_dir, upload["event_id"])
    return True


def restore_upload(db: Database, upload_dir: Path, upload_id: int) -> dict | None:
    upload = db.get_upload(upload_id)
    if upload is None:
        return None
    db.set_upload_status(upload_id, db_module.STATUS_ACTIVE)
    return process_upload(db, upload_dir, upload_id, force=True)


def sweep_event(
    db: Database,
    upload_dir: Path,
    event_id: str,
    *,
    defer_video: bool = False,
    fast_variants: bool = False,
) -> dict:
    removed = 0
    regenerated = 0
    audited = 0
    motion_hits = 0
    audit_failed = 0
    uploads = db.list_uploads(event_id)
    expected: set[Path] = set()
    for upload in uploads:
        if upload["status"] != db_module.STATUS_ACTIVE:
            continue
        for variant in db.list_variants(upload["id"]):
            expected.add((upload_dir / variant["path"]).resolve())

    published_root = layout.published_root(db, upload_dir, event_id)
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

    # v3 backfill audit: old active photos are checked from their JPEG XMP
    # header only. Non-motion photos are marked v3 without re-encoding; hits
    # are queued as photo_pipeline tasks so conversion to live never blocks
    # startup. Any failure is logged/counted and leaves the row untouched.
    for upload in uploads:
        if upload["status"] != db_module.STATUS_ACTIVE:
            continue
        if upload.get("kind", "photo") != "photo":
            continue
        if (upload.get("pipeline_version") or 0) >= PIPELINE_VERSION:
            continue
        pending = any(
            task["state"] in ("queued", "running")
            for task in db.list_tasks(upload["id"])
        )
        if pending:
            continue
        original = upload_dir / upload["stored_path"]
        try:
            is_motion = detect_android_motion_header(original)
        except Exception as exc:
            audit_failed += 1
            log.warning(
                "motion audit failed for upload %s: %s", upload["id"], exc
            )
            continue
        if is_motion:
            motion_hits += 1
            if defer_video:
                db.create_task(upload["id"], "photo_pipeline")
            else:
                result = process_upload(
                    db, upload_dir, upload["id"], force=True, sweep_after=False
                )
                if result["status"] == db_module.STATUS_ACTIVE and not result.get(
                    "skipped"
                ):
                    regenerated += 1
        else:
            try:
                db.set_upload_pipeline_version(upload["id"], PIPELINE_VERSION)
                upload["pipeline_version"] = PIPELINE_VERSION
                audited += 1
            except Exception as exc:
                audit_failed += 1
                log.warning(
                    "motion audit mark failed for upload %s: %s",
                    upload["id"],
                    exc,
                )

    for upload in uploads:
        if upload["status"] != db_module.STATUS_ACTIVE:
            continue
        if not _variants_present(
            db, upload_dir, upload, fast=fast_variants
        ):
            if defer_video:
                # Startup: queue missing large/backfill/video tasks instead of
                # blocking availability (T6 I-7 and existing T2b behavior).
                pending = any(
                    task["state"] in ("queued", "running")
                    for task in db.list_tasks(upload["id"])
                )
                if not pending:
                    task_kind = upload.get("kind", "photo")
                    db.create_task(upload["id"], f"{task_kind}_pipeline")
                continue
            result = process_upload(
                db, upload_dir, upload["id"], force=True, sweep_after=False
            )
            if result["status"] == db_module.STATUS_ACTIVE:
                regenerated += 1

    log.info(
        "sweep event %s: removed %d orphan file(s), regenerated %d upload(s),"
        " audited %d photo(s), motion hits %d, audit failures %d",
        event_id,
        removed,
        regenerated,
        audited,
        motion_hits,
        audit_failed,
    )
    return {
        "removed": removed,
        "regenerated": regenerated,
        "audited": audited,
        "motion_hits": motion_hits,
        "audit_failed": audit_failed,
    }


def sweep_all(
    db: Database,
    upload_dir: Path,
    *,
    defer_video: bool = False,
    fast_variants: bool = False,
) -> None:
    """Sweep every event.

    fast_variants=True only compares variant sizes. Startup uses it so a big
    library does not block boot (and the container health check) on hashing
    every published byte; a same-size corrupted variant is therefore not
    detected at startup and is left to an explicit repair (retry/restore) or
    a full sweep call.
    """
    for event in db.list_events():
        try:
            sweep_event(
                db,
                upload_dir,
                event["id"],
                defer_video=defer_video,
                fast_variants=fast_variants,
            )
        except Exception:
            log.exception("startup sweep failed for event %s", event["id"])
