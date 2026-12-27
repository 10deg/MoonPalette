"""Grading checks on the two observed lunar TIFFs and their native crops."""

import json
from dataclasses import asdict, replace
from itertools import product
from pathlib import Path

import numpy as np
import pytest

from moonpalette.core import Processor, Settings
from moonpalette.files import encode, load, read
from moonpalette.grading import LINE, Grade, apply_grade, regional_curve, table
from moonpalette.server import PreviewCache, graded_preview

ROOT = Path(__file__).parents[1]
PHOTOS = [ROOT / "2026-05-31.tif", ROOT / "2026-11-24.tif"]
GRADE = Grade(
    levels=(16, 1.16, 230),
    whites=17,
    blacks=-8,
    regions=(-30, 25, -10, 12),
    brightness=6,
    contrast=5,
    highlights=-14,
    shadows=8,
    curves=(((0, 0), (130, 145), (255, 255)), LINE, LINE, LINE),
)


@pytest.mark.parametrize(
    "bad",
    [
        {"levels": [55, 1, 55]},
        {"levels": [0, 0, 255]},
        {"levels": [0, 2, 256]},
        {"levels": [0, 1]},
        {"levels": [0, float("nan"), 255]},
        {"whites": 101},
        {"blacks": True},
        {"regions": [0, 1, 2]},
        {"regions": [0, 0, 0, -101]},
    ],
)
def test_validate_tone_edits(bad):
    with pytest.raises(ValueError):
        Grade.parse(bad)


def test_complete_preset_and_legacy_files(tmp_path):
    path = tmp_path / "彩月调色盘-后期预设.json"
    appearance = dict(
        palette="iris",
        order="GBR",
        invert="negative_black",
        saturation=4.8,
        stretch=True,
        strength=0.83,
        sigma=1.6,
        auto_sigma=False,
        defringe=True,
        limb_mode="optical",
    )
    grade = replace(
        GRADE,
        hsl=((1, 2, -3),) * 8,
        wheels=((310, 22, 4), (42, 13, 0), (125, 6, -2)),
        blending=18,
        pivot=-9,
        balance=((2, -5, 6),) * 4,
        preserve_luma=False,
    )
    preset = {"format": "MoonPalette-grade-1", "grade": asdict(grade)}
    path.write_text(json.dumps({**preset, "appearance": appearance}), encoding="utf-8-sig")
    assert Settings.from_preset(path) == Settings(grade=grade, **appearance)
    assert Grade.load(path) == grade
    assert Settings.from_preset(path, palette="neutral", defringe=False) == replace(
        Settings(grade=grade, **appearance), palette="neutral", defringe=False
    )
    common = {k: appearance[k] for k in ("palette", "invert", "order", "saturation")}
    assert Settings.from_preset(path, mode="post") == Settings(mode="post", grade=grade, **common)
    path.write_text(json.dumps({**preset, "appearance": common}))
    assert Settings.from_preset(path) == Settings(grade=grade, **common)
    for old in (preset, preset["grade"]):
        path.write_text(json.dumps(old))
        assert Settings.from_preset(path) == Settings(grade=grade)
    for bad in (
        None,
        {},
        {**common, "order": "GGG"},
        {**common, "palette": ["iris"]},
        {**common, "saturation": True},
        {**common, "saturation": 1.25},
        {**appearance, "defringe": 1},
        {**appearance, "sigma": 15},
        {**appearance, "lon": 2},
    ):
        path.write_text(json.dumps({**preset, "appearance": bad}))
        with pytest.raises(ValueError):
            Settings.from_preset(path, mode="post")


def test_tone_transport_and_extremes(tmp_path):
    old = Grade.load(ROOT / "docs/soft-green.json")
    assert old.levels == (0, 1, 255) and not any(old.regions)
    path = tmp_path / "grade.json"
    path.write_text(json.dumps({"format": "MoonPalette-grade-1", "grade": asdict(GRADE)}))
    assert Grade.load(path) == GRADE
    for values in product([-100, 100], repeat=4):
        knots = regional_curve(values)
        assert all(a[1] < b[1] for a, b in zip(knots, knots[1:]))
        lut = table(LINE, regions=values, whites=values[0], blacks=values[-1])
        assert np.isfinite(lut).all() and np.min(np.diff(lut)) >= -2e-6
    assert table(LINE, levels=(16, 1, 230))[100] == 0
    assert table(LINE, levels=(16, 1, 230))[-5] > 0.99999
    assert table(LINE, levels=(0, 1.3, 255))[20000] > table(LINE)[20000]
    assert table(LINE, blacks=65)[0] > 0
    assert table(LINE, whites=-65)[-1] < 1


@pytest.mark.parametrize("path", PHOTOS)
def test_real_grade_preview_native_crop_and_export(path):
    if not path.is_file():
        pytest.skip("Requires the original local lunar TIFF")
    p = Processor.from_files(path)
    base = p.prepare_auto(Settings(stretch=True, saturation=6))
    cache = PreviewCache()
    original = graded_preview(p, base, cache)[1]
    model = p.model
    cfg = replace(base, grade=GRADE)
    result = graded_preview(p, cfg, cache)[1]
    assert p.model is model
    assert not np.array_equal(result, original)
    np.testing.assert_array_equal(result, apply_grade(original, GRADE))
    np.testing.assert_array_equal(result, p.preview(cfg)[1])
    np.testing.assert_array_equal(original, graded_preview(p, base, cache)[1])
    assert Settings(**p.report(cfg)["settings"]) == cfg
    raw, encoding = load(path).resolve("auto")
    patch = Processor(raw[1024:1410, 1120:1520])
    post = Settings(encoding=encoding, mode="post", grade=GRADE)
    native = patch.render(post, strip=64)
    assert native.dtype == np.uint16
    np.testing.assert_array_equal(native, patch.render(post, strip=97))
    np.testing.assert_array_equal(native, read(encode(native, "linear")))
    np.testing.assert_array_equal(native, np.rint(patch.preview(post)[1] * 65535).astype("uint16"))
    black = replace(base, grade=replace(GRADE, blacks=75), invert="negative_black")
    assert not graded_preview(p, black, cache)[1][:10].any()
    assert not p.render(black, rows=(0, 10)).any()
