"""No external photos or SPICE installation required."""

import json
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from moonpalette.analysis import analyse, luminance, ratios
from moonpalette.core import Processor, Settings
from moonpalette.files import InputImage, encode, linear, load, read
from moonpalette.geometry import ephemeris, project, register
from moonpalette.server import Workspace


@pytest.fixture(scope="module")
def sample():
    raw = read(Path(__file__).parents[1] / "tests/fixtures/legacy-disc.png")
    return cv2.resize(raw, (680, 680), interpolation=cv2.INTER_AREA)


def test_auto_profile_override_and_round_trip(sample):
    doc = load(encode(sample, "tiff"))
    assert doc.encoding == "srgb" and not doc.warning
    assert doc.resolve("linear")[1] == "linear"
    assert load(encode(sample, "linear")).encoding == "linear"
    assert load(encode(sample, "png")).encoding == "srgb"
    assert InputImage(sample, profile=b"bad profile").warning
    engine = Processor(doc)
    cfg = Settings()
    np.testing.assert_array_equal(engine.render(cfg), engine.render(replace(cfg, encoding="srgb")))


@pytest.mark.parametrize(
    "t,expected",
    [
        ("2026-05-31T22:00:00+08:00", (0.897002732, 7.159090235, 0.493329351)),
        ("2026-11-24T14:55:00Z", (-2.333662255, -6.329710726, 0.561608777)),
    ],
)
def test_moonlib_topocentric(t, expected):
    view = ephemeris(t, 31.23, 121.47)
    np.testing.assert_allclose(view, expected, atol=0.0002)
    xy, z = project(*view[:2], view)
    np.testing.assert_allclose(xy, 0, atol=1e-8)
    assert z > 0.99999


@pytest.mark.parametrize(
    "t", ["2026-11-24T22:55", "2051-01-01T00:00Z", "1999-06-05T23:40:00Z", "Not-a-date"]
)
def test_reject_missing_timezone_or_out_of_range(t):
    with pytest.raises(ValueError):
        ephemeris(t, 0, 0)


def test_mirrored_camera(sample):
    frame = analyse(sample[:, ::-1], "linear", False, True)
    pose = register(frame, (0, 0, 0))
    assert pose["mirrored"] and pose["median_px"] < 2 and pose["inliers"] > 30
    pose = register(frame, None)
    assert pose["origin"] == "estimated" and max(abs(v) for v in pose["geometry"][:2]) < 0.7


def test_dark_colour_no_luma_change():
    x = np.zeros((256, 256, 3), "f")
    cv2.circle(x, (128, 128), 110, (0.6, 0.6, 0.6), -1)
    cv2.circle(x, (128, 128), 45, (0.052, 0.059, 0.072), -1)
    cfg = Settings(auto_align=False, use_anchor=False, strength=0)
    p = Processor(x)
    _, protected, good = p.preview(cfg)
    _, faded, other = p.preview(replace(cfg, protect=False))
    assert good[128, 128] and not other[128, 128]
    assert protected[128, 128, 2] - protected[128, 128, 0] > 1.6 * (
        faded[128, 128, 2] - faded[128, 128, 0]
    )
    np.testing.assert_allclose(luminance(x), luminance(protected), atol=3e-7)
    assert protected[:10].max() == 0


def test_field_recovery_and_strips(sample):
    reference = linear(sample, "linear") * 0.8
    y, x = np.mgrid[-1:1:680j, -1:1:680j].astype("f")
    source = reference.copy()
    source[:, :, 0] *= np.exp(0.047 * x + 0.025 * y * y)
    source[:, :, 2] *= np.exp(-0.042 * y + 0.01 * x)
    cfg = Settings(auto_align=False, remove_sky=False)
    p = Processor(source, reference)
    _, a, m = p.preview(cfg)
    r = p.report(cfg)
    assert r["geodetic"] and r["field"] and r["candidate_cv_error"] < r["global_cv_error"]
    full = p.render(cfg, strip=680)
    assert abs(full.astype(int) - p.render(cfg, strip=100)).max() <= 1
    _, b, _ = p.preview(replace(cfg, spatial=False))
    m &= luminance(reference) > 0.1

    def error(rgb):
        return np.median(abs(ratios(rgb, 3) - ratios(reference, 3))[m])

    assert error(a) < 0.35 * error(b)


def test_reference_half_and_auto_metadata(sample):
    ws = Workspace()
    cfg = Settings(auto_align=False)
    result = json.loads(ws.run("/open", None, cfg, encode(sample, "tiff"), ""))
    assert result["report"]["input_profile"]["applied"] == "srgb"
    composite = encode(np.hstack([np.zeros_like(sample), sample]), "tiff")
    result = json.loads(
        ws.run("/reference", result["token"], replace(cfg, ref_crop="right"), composite, "")
    )
    assert result["report"]["reference_profile"]["applied"] == "srgb"
    assert result["report"]["method"] == "landmarks"
