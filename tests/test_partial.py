"""Partial frames, isolated post processing, and transfer boundaries."""

import json
from dataclasses import asdict, replace

import cv2
import numpy as np
import pytest

from moonpalette.core import Processor, Settings
from moonpalette.files import encode, read
from moonpalette.grading import Grade, apply_grade
from moonpalette.partial import Calibration
from moonpalette.server import JointWorkspace, Workspace


def terrain():
    rng = np.random.default_rng(913)
    lum = cv2.GaussianBlur(rng.random((250, 310), dtype="f"), (0, 0), 2) * 0.28
    return lum[..., None] * np.float32([0.96, 1.0, 1.04])


def profile(img):
    h, w = img.shape[:2]
    p = Processor(img)
    f = p.prepare(Settings(mode="post"))
    model = dict(
        method="lroc",
        geodetic=True,
        pose=dict(transform=[[1, 0, w / 2], [0, 1, h / 2]], radius_px=100),
        center=[0, 0],
        target=[-0.02, 0.01],
        matrix=[[1, 0], [0, 1]],
        field=[[0.04, 0.01], [0, 0.03], [0, 0], [0, 0], [0, 0]],
        field_geometry=[0, 0, 1, 1],
    )
    return replace(Calibration.extract(f, model, img.shape), peak=0.5)


def test_full_rejects_and_partial_does_not_subtract_or_recenter():
    image = terrain()
    p = Processor(image)
    with pytest.raises(ValueError, match="天空"):
        p.prepare(Settings())
    c = Settings(mode="partial", auto_align=False, use_anchor=False, stretch=True)
    report = p.report(c)
    assert report["method"] == "unanchored" and report["tone_gain"] == 4
    assert np.max(np.abs(report["sky_plane"])) == 0
    assert np.any(report["target"])
    assert report["warnings"]
    assert p.render(c).shape == image.shape
    with pytest.raises(ValueError):
        Processor(image, image).prepare(c)
    with pytest.raises(ValueError):
        p.calibration(c)


@pytest.mark.parametrize("level", [0.0, 0.123, 1.0])
def test_post_keeps_all_pixels_and_allows_grading(level):
    data = np.full((64, 136, 3), level, "f")
    p = Processor(data)
    c = Settings(mode="post", stretch=True, defringe=True)
    assert p.report(c)["tone_gain"] == 1
    np.testing.assert_array_equal(p.preview(c)[1], data)
    adjusted = replace(c, grade=Grade(shadows=55, brightness=15))
    np.testing.assert_array_equal(
        p.render(adjusted), np.rint(apply_grade(data, adjusted.grade) * 65535)
    )


def test_post_preserves_detail_and_control_cache():
    image = terrain()
    p = Processor(image)
    c = Settings(mode="post")
    np.testing.assert_array_equal(p.render(c), np.rint(image * 65535))
    alt = replace(c, saturation=3, order="BGR", grade=Grade(contrast=15))
    assert p.prepare(c) is p.prepare(alt)
    assert not np.array_equal(p.render(alt), p.render(c))
    assert np.array_equal(p.render(alt), p.render(alt, strip=72))


def test_calibration_mapping_and_fallback(tmp_path):
    img = terrain()
    cal = profile(img)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(asdict(cal)))
    assert cal == Calibration.load(path)
    cfg = Settings(mode="partial", calibration=asdict(cal), stretch=True, auto_align=False)
    p = Processor(img[48:192, 60:208])
    r = p.report(cfg)
    assert np.linalg.norm(np.subtract(r["crop_origin"], [60, 48])) < 3
    assert r["method"] == "transferred" and len(r["field"]) == 5
    assert r["peak"] == cal.peak
    before = p.source
    assert p.prepare(replace(cfg, grade=Grade(shadows=15))) is before
    assert p.prepare(replace(cfg, calibration=replace(cal, peak=0.6))) is not before
    other = Processor(img[48:192, 60:208, :][::-1].copy())
    r = other.report(cfg)
    assert not r["field"] and r["warnings"] and r["target"] == cal.target
    assert not p.report(replace(cfg, spatial=False))["field"]


def test_profile_validation():
    cal = profile(terrain())
    for params in [
        dict(peak=float("nan")),
        dict(field=[[1, 2]]),
        dict(geometry=[0, 0, 0, 1]),
        dict(thumbnail="bad"),
        dict(center=[0, float("nan")]),
        dict(format="x"),
    ]:
        with pytest.raises(ValueError):
            replace(cal, **params)
    with pytest.raises(ValueError):
        Settings(calibration=cal)
    with pytest.raises(ValueError):
        Settings(mode="partial", calibration={"grade": 1})
    with pytest.raises(ValueError):
        Settings(mode="bad")


def test_batch_stays_independent_and_post_export_matches():
    ws = JointWorkspace()
    stream = encode(np.rint(terrain() * 65535).astype("uint16"), "linear")
    options = Settings(mode="post")
    meta = json.dumps([dict(size=len(stream))] * 2)
    params = dict(studio=["1"], index=["0"], fmt=["linear"])
    result = json.loads(ws.run("/joint/fit", None, options, stream * 2, params, meta))
    assert len(result["photos"]) == 2 and result["joint"] is None
    token = result["token"]
    output = ws.run("/joint/export", token, options, b"", params, "")
    np.testing.assert_array_equal(read(output), read(stream))
    with pytest.raises(ValueError):
        ws.run("/joint/csv", token, options, b"", params, "")
    with pytest.raises(ValueError):
        ws.run("/joint/preview", token, Settings(), b"", params, "")
    with pytest.raises(ValueError):
        Workspace().run("/validate-calibration", None, options, b"{}", "")
