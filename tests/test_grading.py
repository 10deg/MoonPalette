"""Creative mixer, tone controls, preset transport and cache regression."""

import json
from dataclasses import asdict, replace
from itertools import product

import cv2
import numpy as np
import pytest

from moonpalette.analysis import luminance
from moonpalette.core import Processor, Settings
from moonpalette.grading import IDENTITY, LINE, Grade, apply_grade, curve, table
from moonpalette.server import display, graded_preview, mixer_cards, url

MIX = ((100, 0, 0), (20, 70, 10), (0, 0, 100))
POINTS = ((0, 0), (70, 49), (190, 220), (255, 255))


def test_green_mix_and_simultaneous_rows():
    rgb = np.random.default_rng(8).random((23, 29, 3), dtype="f")
    r, g, b = cv2.split(rgb)
    assert apply_grade(rgb, Grade()) is rgb
    m = apply_grade(rgb, Grade(mixer=MIX))
    np.testing.assert_array_equal(m[..., ::2], rgb[..., ::2])
    np.testing.assert_allclose(m[..., 1], 0.2 * r + 0.7 * g + 0.1 * b, atol=2e-7)
    m = apply_grade(rgb, Grade(mixer=((0, 100, 0), (20, 70, 10), (-50, 0, 170))))
    np.testing.assert_array_equal(m[..., 0], g)
    np.testing.assert_allclose(m[..., 1], 0.2 * r + 0.7 * g + 0.1 * b, atol=2e-7)
    np.testing.assert_allclose(m[..., 2], np.clip(1.7 * b - 0.5 * r, 0, 1), atol=2e-7)


def test_tone_endpoints_and_curve():
    x = np.arange(256) / 255
    y = curve(x, POINTS)
    np.testing.assert_allclose(y[[0, 70, 190, 255]], np.array([0, 49, 220, 255]) / 255)
    assert np.all(np.diff(y) > 0)
    for values in product((-100, 100), repeat=4):
        lut = table(LINE, *values)
        assert np.isfinite(lut).all() and np.min(np.diff(lut)) >= -2e-6
        np.testing.assert_allclose(lut[[0, -1]], [0, 1], atol=2e-6)
    assert table(LINE, 25)[20000] > 20000 / 65535
    assert table(LINE, 0, 25)[5000] < 5000 / 65535
    assert table(LINE, 0, 25)[50000] > 50000 / 65535


def test_curves_preserve_precision_and_isolate_channels():
    ramp = np.linspace(0, 1, 65536, dtype="f").reshape(256, 256)
    rgb = cv2.merge((ramp, ramp, ramp))
    a = apply_grade(rgb, Grade(curves=(LINE, LINE, POINTS, LINE)))
    assert np.unique(a[:, :, 1]).size > 60000
    np.testing.assert_array_equal(a[..., ::2], rgb[..., ::2])
    b = apply_grade(rgb, Grade(curves=(POINTS, LINE, LINE, LINE)))
    np.testing.assert_allclose(b[..., 0], a[..., 1], atol=2e-6)
    np.testing.assert_allclose(luminance(b), a[..., 1], atol=2e-6)


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {"mixer": [[20, 70, 10]]},
        {"mixer": [[0, 0, 201]] * 3},
        {"brightness": True},
        {"shadows": -101},
        {"curves": [[[0, 0], [0, 1], [255, 255]]] * 4},
        {"curves": [LINE] * 3},
        {"contrast": float("nan")},
        {"curves": [[[1, 0], [255, 255]]] * 4},
        {"unknown": True},
    ],
)
def test_validation(bad):
    with pytest.raises(ValueError):
        Settings(grade=bad)


def test_grade_cache_and_json(tmp_path):
    preset = Grade(mixer=MIX, shadows=7, brightness=12, curves=(POINTS, LINE, LINE, LINE))
    path = tmp_path / "preset.json"
    path.write_text(json.dumps(dict(format="MoonPalette-grade-1", grade=asdict(preset))))
    assert Grade.load(path) == preset
    img = np.zeros((280, 280, 3), "f")
    cv2.circle(img, (140, 140), 110, (0.25, 0.18, 0.22), -1)
    proc = Processor(img)
    cfg = Settings(use_anchor=False, auto_align=False)
    base = graded_preview(proc, cfg)[1]
    c = replace(cfg, grade=asdict(preset))
    assert c.analysis_key == cfg.analysis_key
    np.testing.assert_allclose(graded_preview(proc, c)[1], apply_grade(base, preset))
    np.testing.assert_array_equal(graded_preview(proc, cfg)[1], base)
    assert proc._studio_base[2] is base
    assert Settings(**proc.report(c)["settings"]) == c
    np.testing.assert_array_equal(proc.render(c), proc.render(c, strip=94))


def test_mixer_cards_keep_tone_curve_and_order():
    img = np.zeros((256, 256, 3), "f")
    cv2.circle(img, (128, 128), 100, (0.25, 0.18, 0.22), -1)
    cv2.circle(img, (115, 100), 25, (0.1, 0.16, 0.22), -1)
    proc = Processor(img)
    cfg = Settings(
        use_anchor=False,
        auto_align=False,
        order="BRG",
        invert="negative",
        grade=Grade(brightness=10, curves=(LINE, LINE, POINTS, LINE)),
    )
    matrices = [IDENTITY, MIX, ((0, 0, 100), (25, 100, -25), (100, 0, 0))]
    cards = json.loads(mixer_cards(proc, cfg, json.dumps(matrices)))
    assert len(cards) == 3 and len(set(cards)) == 3
    for matrix, card in zip(matrices, cards):
        opts = replace(cfg, grade=replace(cfg.grade, mixer=matrix))
        assert card == url(display(proc.preview(opts)[1]))
    for bad in [[], [MIX] * 7, 1, [[1, 2, 3]]]:
        with pytest.raises(ValueError):
            mixer_cards(proc, cfg, json.dumps(bad))
