from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from moonpalette.analysis import luminance, ratios, sky_field
from moonpalette.core import Processor, Settings
from moonpalette.files import encode, linear, read


@pytest.fixture(scope="module")
def demo():
    return read(Path(__file__).parents[1] / "tests/fixtures/legacy-disc.png")


@pytest.fixture(scope="module")
def small(demo):
    return linear(cv2.resize(demo, (640, 640), interpolation=cv2.INTER_AREA), "linear")


def test_alignment_anchor_and_sky(demo):
    engine = Processor(demo)
    report = engine.report(Settings())
    np.testing.assert_allclose(report["shifts_px"], [[-0.52, 0.21], [0.44, -0.32]], atol=0.09)
    np.testing.assert_allclose(report["sky_plane"][0], [0.001, 0.0015, 0.002], atol=0.00003)
    assert report["method"] == "lroc" and report["pairs"] > 30
    assert not report["warnings"]


def test_gradient():
    y, x = np.mgrid[:256, :256].astype("f") / 128 - 1
    sky = (0.02 + 0.003 * x - 0.004 * y)[..., None] * np.float32([1, 0.8, 1.1])
    sky[(x**2 + y**2) < 0.8] += 0.3
    plane, ok = sky_field(sky)
    assert ok
    np.testing.assert_allclose(plane[:, 0], [0.02, 0.003, -0.004], atol=0.0001)


def test_standardisation_cross_camera(small):
    cfg = Settings(auto_align=False, use_anchor=False)
    other = small * np.float32([0.68, 0.92, 1.27])
    p, q = Processor(small), Processor(other)
    _, a, valid = p.preview(cfg)
    _, b, valid2 = q.preview(cfg)
    region = valid & valid2 & (small.max(2) < 0.85)
    err = np.median(np.abs(ratios(a, 3) - ratios(b, 3))[region])
    assert err < 0.004


def test_rotated_mirrored_reference_and_holdout_color(small):
    cfg = Settings(auto_align=False)
    # Keep geometry out of the colour residual test. Only the reference is transformed.
    ideal = small * np.float32([0.81, 0.92, 1.23])
    ref = cv2.rotate(ideal[:, ::-1], cv2.ROTATE_90_CLOCKWISE)
    p = Processor(small, ref)
    _, out, valid = p.preview(cfg)
    assert p.report(cfg)["method"] == "landmarks"
    region = valid & (small.max(2) < 0.9)

    def error(x):
        return np.median(np.abs(ratios(x, 4) - ratios(ideal, 4))[region])

    assert error(out) < 0.10 * error(small)


def test_distribution_fallback(small):
    ref = np.zeros_like(small)
    cv2.circle(ref, (320, 320), 260, (0.25, 0.28, 0.35), -1)
    report = Processor(small, ref).report(Settings(auto_align=False))
    assert report["method"] == "distribution"
    assert report["warnings"]


@pytest.mark.parametrize("saturation", [0.0, 1.0, 12.0])
def test_luminance_and_gamut(small, saturation):
    p = Processor(small)
    cfg = Settings(auto_align=False, remove_sky=False, use_anchor=False, saturation=saturation)
    a, b, valid = p.preview(cfg)
    assert np.isfinite(b).all() and b.min() >= 0 and b.max() <= 1
    np.testing.assert_allclose(luminance(a), luminance(b), atol=3.0e-7)
    if saturation == 0:
        np.testing.assert_allclose(b[valid, 0], b[valid, 2], atol=1.0e-6)
    assert p.prepare(cfg) is p.prepare(replace(cfg, sigma=4))


def test_strips_agree(small):
    p = Processor(small)
    cfg = Settings(sigma=8.5, saturation=5, use_anchor=False)
    result = p.render(cfg, strip=90)
    one = p.render(cfg, strip=1000)
    assert np.abs(result.astype("i") - one).max() <= 1
    assert result.dtype == np.uint16 and result.shape == small.shape


@pytest.mark.parametrize("fmt", ["linear", "tiff", "png"])
def test_preserve_precision(fmt, demo):
    a = demo[400:600, 600:800]
    b = read(encode(a, fmt))
    assert b.dtype == np.uint16
    if fmt == "linear":
        np.testing.assert_array_equal(a, b)
    else:
        np.testing.assert_allclose(a / 65535, linear(b, "srgb"), atol=2.0e-5)


def test_invalid():
    with pytest.raises(ValueError):
        read(b"bad file")
    with pytest.raises(ValueError):
        Settings(sigma=np.nan)
    for level in [0.0, 1.0]:
        with pytest.raises(ValueError):
            Processor(np.full((128, 128, 3), level, "f")).preview(Settings())
