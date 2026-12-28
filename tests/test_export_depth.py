"""Exercise the encoded files, including the native alpha and ICC metadata."""

from io import BytesIO
from zipfile import ZipFile

import cv2
import numpy as np
import pytest
import tifffile
from PIL import Image, ImageCms, JpegImagePlugin
from test_reports import make_discs, observation

from moonpalette import discs
from moonpalette.core import Processor, Settings
from moonpalette.desktop.document import DEMO, Engine, Photo, Scene
from moonpalette.files import output_depth


def decode(data):
    return cv2.imdecode(np.frombuffer(data, "u1"), cv2.IMREAD_UNCHANGED)


@pytest.mark.parametrize("fmt", ["png", "tiff", "linear", "mask", "cutout"])
def test_change_depth_at_final_encoding(fmt):
    p = Processor(observation())
    cfg = Settings(mode="post", moon_only=True)
    p.prepare(cfg).moon = make_discs().input.multiple
    deep = p.export(cfg, fmt)
    small = p.export(cfg, fmt, bits=8)
    if fmt in ("linear", "tiff"):
        with tifffile.TiffFile(BytesIO(small)) as tif:
            page = tif.pages[0]
            assert page.bitspersample == 8
            assert (34675 in page.tags) == (fmt == "tiff")

        def read(data):
            return tifffile.imread(BytesIO(data))
    else:
        read = decode
    a, b = read(deep), read(small)
    assert a.dtype == np.uint16 and b.dtype == np.uint8
    assert np.array_equal(b, (a.astype("u4") + 128) // 257)
    if fmt == "cutout":
        assert b.shape[2] == 4 and 0 < b[94, 60, 3] < 255


def test_jpeg_color_and_depth():
    p = Processor(observation())
    cfg = Settings(mode="post")
    data = p.export(cfg, "jpg")
    with Image.open(BytesIO(data)) as photo:
        assert photo.format == "JPEG" and photo.mode == "RGB"
        assert JpegImagePlugin.get_sampling(photo) == 0
        profile = ImageCms.getOpenProfile(BytesIO(photo.info["icc_profile"]))
        assert "srgb" in ImageCms.getProfileDescription(profile).lower()
    pixels = decode(data)
    assert pixels.dtype == np.uint8
    reference = decode(p.export(cfg, "png", bits=8))
    assert np.abs(pixels.astype(int) - reference).mean() < 4
    with pytest.raises(ValueError, match="8 位"):
        p.export(cfg, "jpeg", bits=16)
    with pytest.raises(ValueError, match="原始位深"):
        p.export(cfg, "original", bits=8)
    with pytest.raises(ValueError):
        output_depth("png", 12)


@pytest.mark.parametrize("fmt", ["png", "tiff", "mask"])
def test_separate_bits(fmt):
    p = make_discs()
    cfg = Settings(mode="post", moon_index=2)
    with ZipFile(BytesIO(discs.export(p, cfg, fmt, "separate", bits=8))) as archive:
        assert len(archive.namelist()) == 3
        for name in archive.namelist():
            data = archive.read(name)
            img = tifffile.imread(BytesIO(data)) if fmt == "tiff" else decode(data)
            assert img.dtype == np.uint8
            assert img.shape == p.raw.shape[:2] + (() if fmt == "mask" else (4,))
    with pytest.raises(ValueError, match="JPG"):
        discs.export(p, cfg, "jpg", "separate", bits=8)


def test_zip_jpg(tmp_path):
    scene = Scene((Photo.open(DEMO),))
    path = tmp_path / "album.zip"
    Engine().export(scene, 0, path, "zip-jpg", bits=8)
    with ZipFile(path) as z:
        (name,) = [n for n in z.namelist() if n.endswith(".jpg")]
        assert z.read(name).startswith(b"\xff\xd8")
