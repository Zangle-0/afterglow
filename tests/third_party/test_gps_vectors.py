# Adapted from cbenning/fussel @ 7a6397b (tests/test_gps_vectors.py).
# The vectors and byte-level assertions are upstream's. The gallery
# harness (tests.helpers / test_format_support.process) is replaced
# with direct calls to the vendored cleaner plus a resized-copy check
# mirroring afterglow's variant generation, because the Fussel site
# generator is not vendored in T2a. See third-party/fussel/UPSTREAM.md.
"""
Adversarial inputs: location data hidden in places that a search for GPS tags misses.

Each case plants a recognisable value and checks that no published file carries it,
and that the photo itself still decodes with the same pixels.
All files are constructed here; none comes from a real camera, phone or drone.
"""

import io
import struct
import zlib

import pytest
from PIL import Image, ImageChops, features

from fussel_privacy import remove_location

HAS_AVIF = features.check("avif")
HAS_WEBP = features.check("webp")
SIZE = (100, 80)

GPS_IFD = 0x8825
SECRET = b"SECRET-LOCATION"
XMP_HEADER = b"http://ns.adobe.com/xap/1.0/\x00"
needs_avif = pytest.mark.skipif(not HAS_AVIF, reason="Pillow built without AVIF")
needs_webp = pytest.mark.skipif(not HAS_WEBP, reason="Pillow built without WebP")


def picture():
    return Image.radial_gradient("L").convert("RGB").resize(SIZE)


def gps_exif(**extra):
    exif = Image.Exif()
    exif[271] = "TestMake"
    ifd = exif.get_ifd(GPS_IFD)
    ifd[1], ifd[2] = "N", (37.0, 30.0, 0.0)
    ifd[18] = SECRET.decode()  # GPSMapDatum, stored as plain text
    for tag, value in extra.items():
        exif[int(tag[1:])] = value
    return exif


def plain_exif():
    exif = Image.Exif()
    exif[271] = "TestMake"
    return exif


def encode(fmt, **kwargs):
    buffer = io.BytesIO()
    picture().save(buffer, fmt, **kwargs)
    return buffer.getvalue()


def segment(marker, body):
    return struct.pack(">BBH", 0xFF, marker, len(body) + 2) + body


def jpeg_with(*segments, **kwargs):
    """A JPEG with extra segments right after the start of image marker."""
    data = encode("JPEG", **kwargs)
    return data[:2] + b"".join(segments) + data[2:]


def xmp(attributes):
    return b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description ' + attributes + b"/></rdf:RDF></x:xmpmeta>"


def png_chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png_with_late_chunks(*chunks, **kwargs):
    """A PNG with extra chunks after the image data."""
    data = encode("PNG", **kwargs)
    return data[:-12] + b"".join(chunks) + data[-12:]


def itxt_xmp(packet):
    return png_chunk(b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + packet)


def raw_profile(name, payload, compressed=False):
    text = b"\n%s\n%8d\n%s\n" % (name, len(payload), payload.hex().encode())
    keyword = b"Raw profile type " + name + b"\x00"
    if compressed:
        return png_chunk(b"zTXt", keyword + b"\x00" + zlib.compress(text))
    return png_chunk(b"tEXt", keyword + text)


def webp_with(*chunks, exif=None):
    data = encode("WEBP", lossless=True, exif=exif or plain_exif())
    body = data[8:] + b"".join(
        kind + struct.pack("<I", len(value)) + value + b"\x00" * (len(value) % 2) for kind, value in chunks
    )
    return b"RIFF" + struct.pack("<I", len(body)) + body


def maker_note_exif():
    exif = Image.Exif()
    exif[271] = "TestMake"
    exif[270] = SECRET.decode()  # image description
    sub = exif.get_ifd(0x8769)
    sub[37500] = SECRET  # maker note
    sub[37510] = SECRET  # user comment
    return exif


def exif_with_thumbnail():
    """EXIF with a second IFD, where cameras keep a thumbnail that has metadata of its own."""
    thumbnail = jpeg_with(segment(0xE1, XMP_HEADER + xmp(b'exif:GPSLatitude="' + SECRET + b'"')))
    ifd1_offset = 8 + 2 + 4
    data_offset = ifd1_offset + 2 + 24 + 4
    tiff = b"II*\x00" + struct.pack("<IHI", 8, 0, ifd1_offset)
    tiff += struct.pack("<HHHIIHHIII", 2, 513, 4, 1, data_offset, 514, 4, 1, len(thumbnail), 0) + thumbnail
    return b"Exif\x00\x00" + tiff


def truncated_gps_ifd():
    """EXIF whose GPS IFD claims more entries than the block holds."""
    tiff = b"II*\x00" + struct.pack("<IHHHIII", 8, 1, GPS_IFD, 4, 1, 26, 0)
    return b"Exif\x00\x00" + tiff + struct.pack("<H", 200) + SECRET


DJI = (
    b'xmlns:drone-dji="http://www.dji.com/drone-dji/1.0/" drone-dji:GpsLatitude="'
    + SECRET
    + b'" drone-dji:GpsLongtitude="'
    + SECRET
    + b'"'
)
ADOBE_GPS = b'exif:GPSLatitude="' + SECRET + b'"'
UTF16 = xmp(ADOBE_GPS).decode().encode("utf-16")
EXTENDED = segment(
    0xE1, b"http://ns.adobe.com/xmp/extension/\x00" + b"A" * 32 + struct.pack(">II", 100, 0) + xmp(ADOBE_GPS)
)


def second_picture_with_gps():
    """A multi-picture JPEG where only the second picture has a location."""
    buffer = io.BytesIO()
    picture().save(buffer, "MPO", save_all=True, append_images=[picture()])
    data = buffer.getvalue()
    second = data.index(b"\xff\xd8\xff", 2)
    exif = gps_exif().tobytes()
    return data[: second + 2] + segment(0xE1, exif) + data[second + 2 :]


def vectors():
    """name -> (file name, file bytes, byte strings that must not be published)"""
    cases = {
        "jpeg-dji": ("a.jpg", jpeg_with(segment(0xE1, XMP_HEADER + xmp(DJI))), []),
        "jpeg-dji-with-exif-gps": ("a.jpg", jpeg_with(segment(0xE1, XMP_HEADER + xmp(DJI)), exif=gps_exif()), []),
        "jpeg-lowercase-xmp": (
            "a.jpg",
            jpeg_with(segment(0xE1, XMP_HEADER + xmp(ADOBE_GPS.lower()))),
            [SECRET.lower()],
        ),
        "jpeg-textual-location": (
            "a.jpg",
            jpeg_with(segment(0xE1, XMP_HEADER + xmp(b'photoshop:City="' + SECRET + b'"'))),
            [],
        ),
        "jpeg-two-xmp-segments": (
            "a.jpg",
            jpeg_with(segment(0xE1, XMP_HEADER + xmp(ADOBE_GPS)), segment(0xE1, XMP_HEADER + xmp(b'a="1"'))),
            [],
        ),
        "jpeg-extended-xmp": ("a.jpg", jpeg_with(segment(0xE1, XMP_HEADER + xmp(b'a="1"')), EXTENDED), []),
        "jpeg-utf16-xmp": (
            "a.jpg",
            jpeg_with(segment(0xE1, XMP_HEADER + UTF16)),
            [SECRET.decode().encode("utf-16-le")],
        ),
        "jpeg-unknown-xmp-header": ("a.jpg", jpeg_with(segment(0xE1, b"XMP\x00" + xmp(ADOBE_GPS))), []),
        "jpeg-iptc": ("a.jpg", jpeg_with(segment(0xED, b"Photoshop 3.0\x008BIM" + SECRET)), []),
        "jpeg-comment": ("a.jpg", jpeg_with(segment(0xFE, SECRET)), []),
        "jpeg-unknown-app-segment": ("a.jpg", jpeg_with(segment(0xE5, SECRET)), []),
        "jpeg-trailer": ("a.jpg", encode("JPEG") + b"\x00\x00\x00\x18ftypmp42" + SECRET, []),
        "jpeg-second-mpo-picture": ("a.jpg", second_picture_with_gps(), []),
        "jpeg-maker-note": ("a.jpg", encode("JPEG", exif=maker_note_exif()), []),
        "jpeg-exif-thumbnail": ("a.jpg", jpeg_with(segment(0xE1, exif_with_thumbnail())), []),
        "jpeg-second-exif-segment": (
            "a.jpg",
            jpeg_with(segment(0xE1, plain_exif().tobytes()), segment(0xE1, gps_exif().tobytes())),
            [],
        ),
        "jpeg-truncated-gps-ifd": ("a.jpg", jpeg_with(segment(0xE1, truncated_gps_ifd())), []),
        "png-late-xmp": ("a.png", png_with_late_chunks(itxt_xmp(xmp(ADOBE_GPS))), []),
        "png-late-xmp-with-exif-gps": ("a.png", png_with_late_chunks(itxt_xmp(xmp(ADOBE_GPS)), exif=gps_exif()), []),
        "png-late-xmp-with-plain-exif": ("a.png", png_with_late_chunks(itxt_xmp(xmp(DJI)), exif=plain_exif()), []),
        "png-raw-profile-xmp": (
            "a.png",
            png_with_late_chunks(raw_profile(b"xmp", xmp(ADOBE_GPS))),
            [SECRET.hex().encode()],
        ),
        "png-raw-profile-app1": (
            "a.png",
            png_with_late_chunks(raw_profile(b"APP1", gps_exif().tobytes())),
            [SECRET.hex().encode()],
        ),
        "png-raw-profile-and-exif": (
            "a.png",
            png_with_late_chunks(raw_profile(b"exif", gps_exif().tobytes()), exif=gps_exif()),
            [SECRET.hex().encode()],
        ),
        "png-compressed-raw-profile": (
            "a.png",
            png_with_late_chunks(raw_profile(b"exif", gps_exif().tobytes(), compressed=True)),
            [b"Raw profile"],
        ),
        "png-private-chunk": ("a.png", png_with_late_chunks(png_chunk(b"prVt", SECRET)), []),
        "png-trailer": ("a.png", encode("PNG") + SECRET, []),
        "gif-xmp-and-comment": (
            "a.gif",
            encode("GIF", comment=SECRET)[:-1]
            + b"\x21\xff\x0bXMP DataXMP"
            + bytes([len(SECRET)])
            + SECRET
            + b"\x00\x3b"
            + SECRET,
            [],
        ),
    }
    if HAS_WEBP:
        cases.update(
            {
                "webp-exif-gps": ("a.webp", encode("WEBP", exif=gps_exif()), []),
                "webp-utf16-xmp": (
                    "a.webp",
                    encode("WEBP", xmp=UTF16, exif=plain_exif()),
                    [SECRET.decode().encode("utf-16-le")],
                ),
                "webp-two-exif-chunks": ("a.webp", webp_with((b"EXIF", gps_exif().tobytes())), []),
                "webp-unknown-chunk": ("a.webp", webp_with((b"ABCD", SECRET)), []),
                "webp-truncated-gps-ifd": ("a.webp", encode("WEBP", exif=truncated_gps_ifd()), []),
                "webp-trailer": ("a.webp", encode("WEBP") + SECRET, []),
            }
        )
    if HAS_AVIF:
        cases.update(
            {
                "avif-exif-and-xmp": ("a.avif", encode("AVIF", exif=gps_exif(), xmp=xmp(DJI)), []),
                "avif-free-box": (
                    "a.avif",
                    encode("AVIF") + struct.pack(">I4s", 8 + len(SECRET), b"free") + SECRET,
                    [],
                ),
            }
        )
    return cases


VECTORS = vectors()


def assert_clean_bytes(data, needles):
    for needle in [SECRET, *needles]:
        assert needle not in data, f"cleaned bytes still hold {needle!r}"
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        assert dict(im.getexif().get_ifd(GPS_IFD)) == {}
        assert not any(str(key).startswith("Raw profile") for key in im.info)
        assert not (im.info.get("xmp") or b"").strip(b"\x00")


def resized_copy(data):
    """A JPEG resized copy made from cleaned bytes, as afterglow's variants are."""
    with Image.open(io.BytesIO(data)) as im:
        thumb = im.convert("RGB")
        thumb.thumbnail((50, 50))
        buffer = io.BytesIO()
        thumb.save(buffer, "JPEG", quality=80)
        return buffer.getvalue()


@pytest.mark.parametrize("name", VECTORS)
def test_no_published_file_carries_the_location(name):
    filename, data, needles = VECTORS[name]

    cleaned = remove_location(data)

    # Every one of these can be cleaned, so the photo stays publishable
    assert cleaned is not None, name
    assert_clean_bytes(cleaned, needles)
    # Resized copies are generated from the cleaned bytes and stay clean
    assert_clean_bytes(resized_copy(cleaned), [])
    # Cleaning never re-encodes the picture: pixels are unchanged
    with Image.open(io.BytesIO(cleaned)) as copy, Image.open(io.BytesIO(data)) as original:
        assert ImageChops.difference(copy.convert("RGB"), original.convert("RGB")).getbbox() is None


@pytest.mark.parametrize("name", VECTORS)
def test_cleaning_is_stable(name):
    """A cleaned file is left alone by later runs."""
    cleaned = remove_location(VECTORS[name][1])

    assert remove_location(cleaned) == cleaned


@pytest.mark.parametrize("ext", [".jpg", ".png", pytest.param(".webp", marks=needs_webp)])
def test_orientation_and_camera_tags_survive(ext):
    exif = gps_exif(t274=6, t315="An Artist", t33432="A Copyright")
    sub = exif.get_ifd(0x8769)
    sub[36867] = "2020:01:02 03:04:05"
    sub[33437] = 2.8
    buffer = io.BytesIO()
    picture().save(buffer, format={"jpg": "JPEG", "png": "PNG", "webp": "WEBP"}[ext[1:]], exif=exif)

    cleaned = remove_location(buffer.getvalue())

    assert cleaned is not None
    with Image.open(io.BytesIO(cleaned)) as copy:
        kept = copy.getexif()
        assert (kept[271], kept[274], kept[315], kept[33432]) == ("TestMake", 6, "An Artist", "A Copyright")
        assert kept.get_ifd(0x8769)[36867] == "2020:01:02 03:04:05"
        assert float(kept.get_ifd(0x8769)[33437]) == pytest.approx(2.8)
        assert GPS_IFD not in kept


def test_tags_with_the_wrong_type_do_not_lose_the_photo():
    """Finding 5: Pillow cannot re-serialise these, so they are dropped from the copy instead."""
    entries = [(270, 5, 1, 0), (282, 2, 4, 0x00323700), (GPS_IFD, 4, 1, 0)]
    tiff = b"II*\x00" + struct.pack("<IH", 8, len(entries))
    tiff += b"".join(struct.pack("<HHII", *entry) for entry in entries) + bytes(4)
    data = jpeg_with(segment(0xE1, b"Exif\x00\x00" + tiff))

    cleaned = remove_location(data)

    assert cleaned is not None
    assert_clean_bytes(cleaned, [])


def unpublishable():
    cases = {}
    if HAS_AVIF:
        frames = io.BytesIO()
        picture().save(frames, "AVIF", save_all=True, append_images=[picture().rotate(90)], xmp=xmp(ADOBE_GPS))
        cases["animated-avif"] = ("a.avif", frames.getvalue())
        cases["avif-uuid-box"] = (
            "a.avif",
            encode("AVIF") + struct.pack(">I4s", 24 + len(SECRET), b"uuid") + bytes(16) + SECRET,
        )
    cases["truncated-jpeg"] = ("a.jpg", encode("JPEG", exif=gps_exif())[:-40])
    return cases


@pytest.mark.parametrize("name", unpublishable())
def test_a_file_that_cannot_be_cleaned_is_refused(name):
    """Upstream publishes these without a download; the cleaner-level
    invariant is that cleaning is refused (None), so afterglow marks
    the upload publish_failed and serves nothing for it."""
    filename, data = unpublishable()[name]

    assert remove_location(data) is None
