# Adapted from cbenning/fussel @ 7a6397b (tests/test_gps_privacy.py).
# The gallery harness is replaced with direct calls to the vendored
# cleaner; assertions about published bytes are upstream's.
# test_gps_is_published_when_enabled is excluded: afterglow locks GPS
# off with no enable switch. See third-party/fussel/UPSTREAM.md.
"""
GPS location stays out of published files. There is no setting that lets it in.
"""

import shutil

import pytest
from PIL import Image, ImageChops, ImageCms, features
from PIL.PngImagePlugin import PngInfo

from fussel_privacy import copy_without_location, remove_location

HAS_AVIF = features.check("avif")
HAS_WEBP = features.check("webp")
SIZE = (100, 80)
EXIF_FORMATS = [
    ".jpg",
    ".png",
    pytest.param(".avif", marks=pytest.mark.skipif(not HAS_AVIF, reason="Pillow built without AVIF")),
    pytest.param(".webp", marks=pytest.mark.skipif(not HAS_WEBP, reason="Pillow built without WebP")),
]

GPS_IFD = 0x8825
GPS_XMP = (
    b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF>'
    b'<rdf:Description xmlns:exif="http://ns.adobe.com/exif/1.0/" exif:GPSLatitude="37,30.0N"'
    b' exif:GPSLongitude="122,15.0W" exif:ExposureTime="1/100">'
    b"<exif:GPSAltitude>10/1</exif:GPSAltitude>"
    b"</rdf:Description></rdf:RDF></x:xmpmeta>"
)


def icc_profile():
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def save_gps_image(path, xmp=None, gps=True):
    exif = Image.Exif()
    exif[271] = "TestMake"
    if gps:
        ifd = exif.get_ifd(GPS_IFD)
        ifd[1], ifd[2] = "N", (37.0, 30.0, 0.0)
        ifd[3], ifd[4] = "W", (122.0, 15.0, 0.0)
    im = Image.radial_gradient("L").convert("RGB").resize(SIZE)
    kwargs = {"exif": exif, "icc_profile": icc_profile()}
    if xmp is not None:
        if str(path).endswith(".png"):
            info = PngInfo()
            info.add_itxt("XML:com.adobe.xmp", xmp.decode("utf-8"))
            kwargs["pnginfo"] = info
        else:
            kwargs["xmp"] = xmp
    im.save(path, **kwargs)
    return str(path)



def cleaned_copy(tmp_path, source):
    """Publish a cleaned copy of source next to it; return its path."""
    out = tmp_path / ("cleaned" + _suffix(source))
    assert copy_without_location(str(source), str(out))
    return out


def _suffix(path):
    from pathlib import Path

    return Path(path).suffix


@pytest.mark.parametrize("ext", EXIF_FORMATS)
def test_gps_is_left_out_by_default(tmp_path, ext):
    source = save_gps_image(tmp_path / f"img{ext}")

    cleaned = remove_location(open(source, "rb").read())

    assert cleaned is not None
    with Image.open(__import__("io").BytesIO(cleaned)) as copy:
        assert copy.getexif()[271] == "TestMake"
        assert dict(copy.getexif().get_ifd(GPS_IFD)) == {}


@pytest.mark.parametrize("ext", EXIF_FORMATS)
def test_original_copy_has_no_gps_by_default(tmp_path, ext):
    source = save_gps_image(tmp_path / f"img{ext}")

    out = cleaned_copy(tmp_path, source)

    with Image.open(out) as copy, Image.open(source) as original:
        assert dict(copy.getexif().get_ifd(GPS_IFD)) == {}
        assert copy.getexif()[271] == "TestMake"
        assert copy.info.get("icc_profile") == original.info["icc_profile"]
        assert copy.size == original.size
        diff = ImageChops.difference(copy.convert("RGB"), original.convert("RGB"))
        # The cleaner copies image data as it is, never re-encoded
        assert max(high for _, high in diff.getextrema()) <= (2 if ext == ".jpg" else 0)


@pytest.mark.parametrize("ext", EXIF_FORMATS)
def test_gps_in_xmp_is_removed_with_the_whole_packet(tmp_path, ext):
    source = save_gps_image(tmp_path / f"img{ext}", xmp=GPS_XMP)

    copy = cleaned_copy(tmp_path, source).read_bytes()

    assert b"37,30.0N" not in copy and b"122,15.0W" not in copy and b"10/1" not in copy
    assert b"ExposureTime" not in copy


def test_mpo_original_has_no_gps(tmp_path):
    first = save_gps_image(tmp_path / "first.jpg")
    path = tmp_path / "img.jpg"
    with Image.open(first) as im:
        im.save(path, format="MPO", save_all=True, append_images=[im.copy()], exif=im.getexif())

    out = cleaned_copy(tmp_path, path)

    with Image.open(out) as copy:
        assert dict(copy.getexif().get_ifd(GPS_IFD)) == {}


@pytest.mark.parametrize("ext", EXIF_FORMATS)
def test_photo_with_nothing_to_remove_keeps_its_pixels(tmp_path, ext):
    """Upstream's gallery copies such photos byte for byte; through
    the cleaner the invariant is identical pixels and no GPS."""
    source = save_gps_image(tmp_path / f"img{ext}", gps=False)

    out = cleaned_copy(tmp_path, source)

    with Image.open(out) as copy, Image.open(source) as original:
        assert ImageChops.difference(copy.convert("RGB"), original.convert("RGB")).getbbox() is None
        assert dict(copy.getexif().get_ifd(GPS_IFD)) == {}


def test_copy_with_gps_from_an_earlier_run_is_replaced(tmp_path):
    source = save_gps_image(tmp_path / "img.jpg")
    out = tmp_path / "out"
    out.mkdir()
    shutil.copyfile(source, out / "original_img.jpg")

    assert copy_without_location(source, str(out / "original_img.jpg"))

    with Image.open(out / "original_img.jpg") as copy:
        assert dict(copy.getexif().get_ifd(GPS_IFD)) == {}


def test_gps_in_compressed_png_text_is_removed(tmp_path):
    path = tmp_path / "img.png"
    info = PngInfo()
    info.add_itxt("XML:com.adobe.xmp", GPS_XMP.decode("utf-8"), zip=True)
    Image.new("RGB", SIZE, "red").save(path, pnginfo=info)

    out = cleaned_copy(tmp_path, path)

    with Image.open(out) as copy:
        copy.load()
        assert "XML:com.adobe.xmp" not in copy.info
