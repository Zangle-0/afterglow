# Copyright 2026 Zangle
# SPDX-License-Identifier: Apache-2.0
"""T6 F-2 metadata rebuild helpers (written in afterglow/, vendored untouched).

Strict mode (strip_metadata=True) rebuilds a tiny TIFF allow-list in the
afterglow package: orientation, resolution, colour space, capture times,
artist/copyright only.  Preserve mode keeps the standard EXIF set (GPS,
device, lens, exposure, timestamps, artist/copyright), XMP and ICC, removing
only MakerNote and the embedded thumbnail IFD.  JPEG/PNG container image
data is copied as-is; only APP1 EXIF / eXIf blocks are replaced/spliced.
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass, field

TIFF_TYPE_SIZES = {
    1: 1,
    2: 1,
    3: 2,
    4: 4,
    5: 8,
    6: 1,
    7: 1,
    8: 2,
    9: 4,
    10: 8,
    11: 4,
    12: 8,
    13: 4,
}

TAG_ORIENTATION = 274
TAG_X_RESOLUTION = 282
TAG_Y_RESOLUTION = 283
TAG_RESOLUTION_UNIT = 296
TAG_ARTIST = 315
TAG_COPYRIGHT = 33432
TAG_DATE_TIME_ORIGINAL = 36867
TAG_DATE_TIME_DIGITIZED = 36868
TAG_EXIF_IFD = 34665
TAG_GPS_IFD = 34853
TAG_INTEROP_IFD = 40965
TAG_MAKER_NOTE = 37500
TAG_COLOR_SPACE = 40961
TAG_EXIF_IMAGE_WIDTH = 40962
TAG_EXIF_IMAGE_HEIGHT = 40963
TAG_PIXEL_X_DIMENSION = 40962
TAG_PIXEL_Y_DIMENSION = 40963

_POINTER_TAGS = {TAG_EXIF_IFD, TAG_GPS_IFD, TAG_INTEROP_IFD}
# Strict allow-list (T6 F-2 / T6-D1): no GPS, Make/Model/Software/lens/
# serial/MakerNote/exposure; only the listed viewing/date/rights tags.
_STRICT_BASE_TAGS = {
    TAG_ORIENTATION,
    TAG_X_RESOLUTION,
    TAG_Y_RESOLUTION,
    TAG_RESOLUTION_UNIT,
    TAG_ARTIST,
    TAG_COPYRIGHT,
}
_STRICT_EXIF_TAGS = {
    TAG_COLOR_SPACE,
    TAG_DATE_TIME_ORIGINAL,
    TAG_DATE_TIME_DIGITIZED,
    TAG_EXIF_IMAGE_WIDTH,
    TAG_EXIF_IMAGE_HEIGHT,
}

_JPEG_MARKER = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")
_JPEG_IMAGE_MARKERS = {*range(0xC0, 0xD0), *range(0xDA, 0xE0)} - {0xC8}
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _u16(endian: str, data: bytes, offset: int) -> int:
    return struct.unpack_from(endian + "H", data, offset)[0]


def _u32(endian: str, data: bytes, offset: int) -> int:
    return struct.unpack_from(endian + "I", data, offset)[0]


@dataclass
class _Ifd:
    entries: dict[int, tuple[int, int, bytes]] = field(default_factory=dict)
    children: dict[int, "_Ifd"] = field(default_factory=dict)


def _read_ifd(
    tiff: bytes, endian: str, offset: int, visited: set[int]
) -> _Ifd | None:
    if offset < 8 or offset + 2 > len(tiff) or offset in visited:
        return None
    visited.add(offset)
    count = _u16(endian, tiff, offset)
    end = offset + 2 + 12 * count + 4
    if end > len(tiff):
        return None
    node = _Ifd()
    for index in range(count):
        pos = offset + 2 + 12 * index
        tag, kind, value_count = struct.unpack_from(endian + "HHI", tiff, pos)
        if kind not in TIFF_TYPE_SIZES:
            continue
        size = TIFF_TYPE_SIZES[kind] * value_count
        if size < 0 or value_count > 4_000_000:
            continue
        if size <= 4:
            raw = tiff[pos + 8 : pos + 8 + size]
        else:
            value_offset = _u32(endian, tiff, pos + 8)
            if value_offset < 8 or value_offset + size > len(tiff):
                continue
            raw = tiff[value_offset : value_offset + size]
        if len(raw) != size:
            continue
        if tag in _POINTER_TAGS and kind == 4 and value_count == 1 and len(raw) == 4:
            child_offset = struct.unpack(endian + "I", raw)[0]
            child = _read_ifd(tiff, endian, child_offset, visited)
            if child is not None:
                node.children[tag] = child
            continue
        node.entries.setdefault(tag, (kind, value_count, raw))
    return node


def _parse_tiff(tiff: bytes) -> tuple[str, _Ifd] | None:
    if tiff.startswith(b"Exif\x00\x00"):
        tiff = tiff[6:]
    if len(tiff) < 8:
        return None
    if tiff[:4] == b"II*\x00":
        endian = "<"
    elif tiff[:4] == b"MM\x00*":
        endian = ">"
    else:
        return None
    first = _u32(endian, tiff, 4)
    root = _read_ifd(tiff, endian, first, set())
    if root is None:
        return None
    return endian, root


def _pack_entry(endian: str, tag: int, kind: int, count: int, value: bytes) -> bytes:
    head = struct.pack(endian + "HHI", tag, kind, count)
    if len(value) <= 4:
        return head + value.ljust(4, b"\x00")
    return head + struct.pack(endian + "I", 0)  # offset patched by serializer


@dataclass
class _OutIfd:
    entries: dict[int, tuple[int, int, bytes]]
    children: dict[int, "_OutIfd"] = field(default_factory=dict)
    offset: int = 8
    size: int = 0

    def compute_size(self) -> int:
        size = 2 + 12 * len(self.entries) + 4
        for tag, (kind, count, value) in self.entries.items():
            if tag in self.children:
                continue
            if len(value) > 4:
                size += len(value) + (len(value) % 2)
        for child in self.children.values():
            size += child.compute_size()
        self.size = size
        return size

    def allocate(self, start: int) -> int:
        self.offset = start
        cursor = start + 2 + 12 * len(self.entries) + 4
        for tag in sorted(self.entries):
            if tag in self.children:
                continue
            kind, count, value = self.entries[tag]
            if len(value) > 4:
                cursor += len(value) + (len(value) % 2)
        # Children follow this IFD's own inline data area.
        for tag in sorted(self.children):
            cursor = self.children[tag].allocate(cursor)
        self.size = cursor - start
        return cursor

    def write(self, endian: str, out: bytearray) -> None:
        sorted_tags = sorted(self.entries)
        struct.pack_into(endian + "H", out, self.offset, len(sorted_tags))
        table = self.offset + 2
        data_cursor = self.offset + 2 + 12 * len(sorted_tags) + 4
        for tag in sorted_tags:
            kind, count, value = self.entries[tag]
            head_pos = table
            if tag in self.children:
                child = self.children[tag]
                encoded = struct.pack(endian + "I", child.offset)
                struct.pack_into(endian + "HHI", out, head_pos, tag, 4, 1)
                out[head_pos + 8 : head_pos + 12] = encoded
            elif len(value) <= 4:
                struct.pack_into(endian + "HHI", out, head_pos, tag, kind, count)
                out[head_pos + 8 : head_pos + 12] = value.ljust(4, b"\x00")
            else:
                struct.pack_into(endian + "HHI", out, head_pos, tag, kind, count)
                struct.pack_into(endian + "I", out, head_pos + 8, data_cursor)
                out[data_cursor : data_cursor + len(value)] = value
                data_cursor += len(value) + (len(value) % 2)
            table += 12
        # next IFD offset = 0 (no thumbnail IFD)
        struct.pack_into(endian + "I", out, self.offset + 2 + 12 * len(sorted_tags), 0)
        for tag in sorted(self.children):
            self.children[tag].write(endian, out)


def _serialize_tiff(endian: str, root: _OutIfd) -> bytes:
    root.compute_size()
    root.allocate(8)
    total = 8 + root.size
    out = bytearray(total)
    if endian == "<":
        out[0:8] = b"II*\x00\x08\x00\x00\x00"
    else:
        out[0:8] = b"MM\x00*\x00\x00\x00\x08"
    root.write(endian, out)
    return bytes(out)


def _set_value(
    entries: dict[int, tuple[int, int, bytes]],
    tag: int,
    kind: int,
    count: int,
    value: bytes,
) -> None:
    entries[tag] = (kind, count, value)


def _filter_node_preserve(node: _Ifd) -> _OutIfd:
    out = _OutIfd({})
    for tag, (kind, count, value) in node.entries.items():
        if tag == TAG_MAKER_NOTE:
            continue
        # Drop thumbnail/strip pointers if present in a metadata IFD.
        if tag in (273, 279, 513, 514):
            continue
        out.entries[tag] = (kind, count, value)
    for tag, child in node.children.items():
        if tag == TAG_MAKER_NOTE:
            continue
        out.entries[tag] = (4, 1, b"\x00\x00\x00\x00")
        out.children[tag] = _filter_node_preserve(child)
    return out


def filter_tiff(
    tiff: bytes,
    *,
    strict: bool = True,
    width: int | None = None,
    height: int | None = None,
    force_orientation_one: bool = False,
) -> bytes | None:
    """Rebuild an EXIF TIFF block per T6 F-2.

    strict=True keeps only the strict allow-list; strict=False keeps the
    standard EXIF set minus MakerNote and thumbnail IFD.  Width/height update
    ExifImageWidth/ExifImageHeight; force_orientation_one sets Orientation=1.
    Returns None when no allowed EXIF remains.
    """
    parsed = _parse_tiff(bytes(tiff))
    if parsed is None:
        return None
    endian, root = parsed
    if strict:
        base = {
            tag: value
            for tag, value in root.entries.items()
            if tag in _STRICT_BASE_TAGS
        }
        exif_node = root.children.get(TAG_EXIF_IFD)
        exif_entries = (
            {
                tag: value
                for tag, value in exif_node.entries.items()
                if tag in _STRICT_EXIF_TAGS
            }
            if exif_node is not None
            else {}
        )
        children: dict[int, _OutIfd] = {}
        if exif_entries or width is not None or height is not None:
            children[TAG_EXIF_IFD] = _OutIfd(exif_entries)
            base[TAG_EXIF_IFD] = (4, 1, b"\x00\x00\x00\x00")
        out = _OutIfd(base, children)
        target_exif = out.children.get(TAG_EXIF_IFD)
    else:
        out = _filter_node_preserve(root)
        target_exif = out.children.get(TAG_EXIF_IFD)

    if force_orientation_one:
        _set_value(
            out.entries,
            TAG_ORIENTATION,
            3,
            1,
            struct.pack(endian + "H", 1),
        )
    if width is not None and height is not None:
        if target_exif is None:
            target_exif = _OutIfd({})
            out.children[TAG_EXIF_IFD] = target_exif
            out.entries[TAG_EXIF_IFD] = (4, 1, b"\x00\x00\x00\x00")
        _set_value(
            target_exif.entries,
            TAG_EXIF_IMAGE_WIDTH,
            4,
            1,
            struct.pack(endian + "I", int(width)),
        )
        _set_value(
            target_exif.entries,
            TAG_EXIF_IMAGE_HEIGHT,
            4,
            1,
            struct.pack(endian + "I", int(height)),
        )
    if not out.entries and not out.children:
        return None
    return _serialize_tiff(endian, out)


# -- JPEG / PNG container splices ------------------------------------------


def _pack_jpeg_segment(marker: int, body: bytes) -> bytes:
    return struct.pack(">BBH", 0xFF, marker, len(body) + 2) + body


def _rebuild_jpeg(data: bytes, transform) -> bytes:
    """Copy JPEG image data unchanged; transform/move metadata segments."""
    out = [b"\xff\xd8"]
    position = 2
    while True:
        found = _JPEG_MARKER.search(data, position)
        if not found:
            raise ValueError("JPEG without EOI")
        marker = data[found.start() + 1]
        position = found.start() + 2
        if marker == 0xD9:
            return b"".join(out) + b"\xff\xd9"
        if marker == 0x01:
            continue
        if marker == 0xD8:
            continue
        length = struct.unpack_from(">H", data, position)[0]
        if length < 2 or position + length > len(data):
            raise ValueError("bad JPEG segment")
        segment_end = position + length
        raw_segment = data[found.start() : segment_end]
        position = segment_end
        if marker in _JPEG_IMAGE_MARKERS:
            out.append(raw_segment)
            if marker == 0xDA:
                end = _JPEG_MARKER.search(data, position)
                if not end:
                    raise ValueError("JPEG scan without EOI")
                out.append(data[position : end.start()])
                position = end.start()
            continue
        body = data[found.start() + 4 : segment_end]
        moved = transform(marker, body)
        if moved is not None:
            out.append(_pack_jpeg_segment(marker, moved))
    return b"".join(out)


def jpeg_exif_preserve(data: bytes, *, strict: bool = False) -> bytes:
    """Preserve standard metadata (XMP/ICC/EXIF) minus thumbnail/MakerNote."""
    def transform(marker: int, body: bytes):
        if marker == 0xE1 and body.startswith(b"Exif\x00\x00"):
            block = filter_tiff(body[6:], strict=strict)
            return None if block is None else b"Exif\x00\x00" + block
        return body

    return _rebuild_jpeg(data, transform)


def jpeg_exif_strict(data: bytes) -> bytes:
    """Rewrite an already-strict-container JPEG's EXIF to the strict subset."""
    def transform(marker: int, body: bytes):
        if marker == 0xE1 and body.startswith(b"Exif\x00\x00"):
            block = filter_tiff(body[6:], strict=True)
            return None if block is None else b"Exif\x00\x00" + block
        return body

    return _rebuild_jpeg(data, transform)


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    return (
        struct.pack(">I", len(body))
        + kind
        + body
        + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    )


def _rebuild_png(data: bytes, transform) -> bytes:
    if not data.startswith(_PNG_SIGNATURE):
        raise ValueError("not PNG")
    out = [_PNG_SIGNATURE]
    position = len(_PNG_SIGNATURE)
    while position + 8 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, position)
        end = position + 12 + length
        if end > len(data):
            raise ValueError("PNG chunk past end")
        body = data[position + 8 : end - 4]
        if kind == b"IEND":
            out.append(_png_chunk(b"IEND", b""))
            return b"".join(out)
        result = transform(kind, body)
        if result is not None:
            moved_kind, moved_body = result
            out.append(_png_chunk(moved_kind, moved_body))
        position = end
    raise ValueError("PNG without IEND")


def png_exif_preserve(data: bytes, *, strict: bool = False) -> bytes:
    """Preserve PNG chunks (ICC/XMP/text), filtering eXIf only."""
    def transform(kind: bytes, body: bytes):
        if kind == b"eXIf":
            block = filter_tiff(body, strict=strict)
            return None if block is None else (b"eXIf", block)
        return kind, body

    return _rebuild_png(data, transform)


def png_exif_strict(data: bytes) -> bytes:
    def transform(kind: bytes, body: bytes):
        if kind == b"eXIf":
            block = filter_tiff(body, strict=True)
            return None if block is None else (b"eXIf", block)
        return kind, body

    return _rebuild_png(data, transform)


def _iter_jpeg_segments(data: bytes):
    """Yield (marker, body) metadata segments while skipping image scans."""
    if not data.startswith(b"\xff\xd8"):
        return
    position = 2
    while True:
        found = _JPEG_MARKER.search(data, position)
        if not found:
            return
        marker = data[found.start() + 1]
        position = found.start() + 2
        if marker == 0xD9:
            return
        if marker in (0x01, 0xD8):
            continue
        if position + 2 > len(data):
            return
        length = struct.unpack_from(">H", data, position)[0]
        if length < 2 or position + length > len(data):
            return
        segment_end = position + length
        body = data[found.start() + 4 : segment_end]
        position = segment_end
        if marker in _JPEG_IMAGE_MARKERS:
            if marker == 0xDA:
                end = _JPEG_MARKER.search(data, position)
                if not end:
                    return
                position = end.start()
            continue
        yield marker, body


def extract_jpeg_exif(data: bytes) -> bytes | None:
    for marker, body in _iter_jpeg_segments(data):
        if marker == 0xE1 and body.startswith(b"Exif\x00\x00"):
            return body[6:]
    return None


def extract_jpeg_xmp(data: bytes) -> bytes | None:
    prefix = b"http://ns.adobe.com/xap/1.0/\x00"
    for marker, body in _iter_jpeg_segments(data):
        if marker == 0xE1 and body.startswith(prefix):
            return body[len(prefix) :]
    return None


def read_jpeg_xmp_header(path, *, max_segments: int = 64) -> bytes | None:
    """Read only JPEG header marker segments to locate the XMP APP1 packet.

    Used by startup backfill so a large original is never loaded or decoded.
    Stops at SOS/EOI or after a bounded number of segments.
    """
    prefix = b"http://ns.adobe.com/xap/1.0/\x00"
    with path.open("rb") as fh:
        if fh.read(2) != b"\xff\xd8":
            return None
        for _ in range(max_segments):
            lead = fh.read(1)
            if not lead:
                return None
            if lead != b"\xff":
                return None
            marker_byte = fh.read(1)
            while marker_byte == b"\xff":
                marker_byte = fh.read(1)
            if not marker_byte:
                return None
            marker = marker_byte[0]
            if marker in (0xD8, 0xD9, 0xDA):
                return None
            if 0xD0 <= marker <= 0xD7 or marker == 0x01:
                continue
            size_bytes = fh.read(2)
            if len(size_bytes) != 2:
                return None
            size = int.from_bytes(size_bytes, "big")
            if size < 2:
                return None
            payload = fh.read(size - 2)
            if len(payload) != size - 2:
                return None
            if marker == 0xE1 and payload.startswith(prefix):
                return payload[len(prefix) :]
    return None


def _iter_png_chunks(data: bytes):
    if not data.startswith(_PNG_SIGNATURE):
        return
    position = len(_PNG_SIGNATURE)
    while position + 8 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, position)
        end = position + 12 + length
        if end > len(data):
            return
        body = data[position + 8 : end - 4]
        yield kind, body
        if kind == b"IEND":
            return
        position = end


def extract_png_exif(data: bytes) -> bytes | None:
    for kind, body in _iter_png_chunks(data):
        if kind == b"eXIf":
            return body
    return None


def extract_png_xmp(data: bytes) -> bytes | None:
    for kind, body in _iter_png_chunks(data):
        if kind == b"iTXt" and body.startswith(b"XML:com.adobe.xmp\x00"):
            parts = body.split(b"\x00", 5)
            if len(parts) >= 6:
                return parts[5]
    return None


def splice_jpeg_xmp(data: bytes, xmp: bytes | str | None) -> bytes:
    """Insert an XMP APP1 segment after SOI if provided (preserve mode)."""
    if not xmp:
        return data
    raw = xmp.encode("utf-8") if isinstance(xmp, str) else bytes(xmp)
    if not raw:
        return data
    if not data.startswith(b"\xff\xd8"):
        return data
    payload = b"http://ns.adobe.com/xap/1.0/\x00" + raw
    return b"\xff\xd8" + _pack_jpeg_segment(0xE1, payload) + data[2:]
