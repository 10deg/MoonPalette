import math
from dataclasses import replace

import numpy as np
import pytest

from moonpalette import orientation
from moonpalette.core import Processor, Settings
from moonpalette.geometry import sky_roll
from moonpalette.server import graded_preview


@pytest.mark.parametrize(
    "date,expected",
    [
        ("2026-05-31T22:00:00+08:00", -35.96872445),
        ("2026-11-24T14:55:00Z", -43.48764919),
    ],
)
def test_observer_zenith(date, expected):
    # Independent moonlib.moonview.disk_sky_rotation_deg, using SPICE.
    assert sky_roll(date, 31.23, 121.47, "zenith") == pytest.approx(expected, abs=0.001)


@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("mode", ["north", "south", "zenith", "celestial"])
def test_pose_axes(mode, mirrored):
    angle = math.radians(43)
    c, s = math.cos(angle), math.sin(angle)
    mat = np.array([[c, -s], [s, c]])
    if mirrored:
        mat[0] *= -1
    pose = dict(transform=np.column_stack((500 * mat, [123, 789])).tolist())
    cfg = Settings(orientation=mode, when="2026-11-24T22:55:00+08:00", lat=31.23, lon=121.47)
    t = orientation.plan(cfg, pose, (512, 316, 3))
    assert t["auto_mirror"] == mirrored
    roll = math.radians({"north": 0, "south": 180, "zenith": -43.48765, "celestial": 11.9241}[mode])
    final = np.asarray(t["matrix"]) @ mat
    assert np.linalg.det(final) == pytest.approx(1)
    np.testing.assert_allclose(final @ [0, -1], [math.sin(roll), -math.cos(roll)], atol=1e-5)


@pytest.fixture
def proc():
    return Processor(np.random.default_rng(0).integers(0, 65535, (63, 94, 3), dtype="uint16"))


@pytest.mark.parametrize("angle", [0, 90, -90, 180, 270, 360])
@pytest.mark.parametrize("x,y", [(False, False), (True, False), (False, True), (True, True)])
def test_exact_orientation(proc, angle, x, y):
    base = Settings(mode="post")
    raw = proc.render(base)
    model = proc.model
    cfg = replace(base, rotation=angle, flip_x=x, flip_y=y)
    expected = np.rot90(raw, -angle // 90)[:: -1 if y else 1, :: -1 if x else 1]
    np.testing.assert_array_equal(proc.render(cfg), expected)
    np.testing.assert_array_equal(proc.render(cfg, rows=(3, 15)), expected[3:15])
    assert proc.model is model


def test_no_pose(proc):
    base = Settings(mode="post")
    cfg = replace(base, orientation="north", flip_x=True)
    assert "跳过" in proc.report(cfg)["warnings"][-1]
    assert not proc.report(base)["orientation"]["warning"]
    np.testing.assert_array_equal(proc.render(cfg), proc.render(base)[:, ::-1])
    plan = orientation.plan(
        replace(cfg, orientation="zenith"), {"transform": np.eye(2)}, proc.raw.shape
    )
    assert "缺少拍摄" in plan["warning"]


def test_composed_preview(proc):
    cfg = Settings(mode="post", rotation=45, flip_x=True)
    graded_preview(proc, replace(cfg, rotation=0, flip_x=False))
    before, after, mask = graded_preview(proc, cfg)
    for a, b in zip((before, after, mask), proc.preview(cfg)):
        np.testing.assert_array_equal(a, b)
    assert after.shape == (112, 112, 3) and mask.shape == after.shape[:2]
    assert not mask[0, 0] and not after[0, 0].any()
    result = proc.render(cfg)
    assert result.shape == after.shape
    assert proc.report(cfg)["orientation"]["output_size"] == [112, 112]
    np.testing.assert_array_equal(proc.render(cfg, rows=(90, 105)), result[90:105])
    with pytest.raises(ValueError):
        proc.render(cfg, rows=(110, 113))


@pytest.mark.parametrize(
    "options",
    [
        dict(rotation=True),
        dict(rotation=float("nan")),
        dict(rotation=-361),
        dict(flip_y=1),
        dict(orientation="abc"),
    ],
)
def test_validation(options):
    with pytest.raises(ValueError):
        Settings(**options)
