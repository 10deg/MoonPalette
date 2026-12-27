from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from moonpalette import direction, robust
from moonpalette.analysis import luminance
from moonpalette.core import PALETTES, Processor, Settings, tone_gain
from moonpalette.files import read


def test_huber_pairs_are_translation_invariant():
    rng = np.random.default_rng(1101)
    z = rng.normal(0, 0.01, (3, 20, 2))
    z[2, 0, 1] = 1.0
    c, w = robust.representative(z)
    assert w[0] < w[1] * 0.1
    shifts = rng.normal(0, 0.2, (3, 1, 2))
    shifted, v = robust.representative((z + shifts)[::-1])
    np.testing.assert_allclose(w, v)
    np.testing.assert_allclose(shifted[::-1], c + shifts[:, 0])
    np.testing.assert_allclose(c, np.einsum("nki,k->ni", z, w))
    np.testing.assert_allclose(robust.representative(np.ones((2, 5, 2)))[1], 0.2)


def test_coincident_representatives_and_permutation():
    rng = np.random.default_rng(1102)
    cells = np.repeat(np.arange(30), 24)
    design = rng.uniform(-0.5, 0.5, (3, len(cells), 3))
    z = rng.normal(0, 0.03, (30, 2))[cells]
    fields = robust.basis(rng.normal(0, 0.08, (3, len(cells), 8)), design)
    colors = z + 0.004 * design[:, :, :2]
    t = robust.fit(colors, fields, design, cells)
    assert t is not None
    rev = robust.fit(colors[::-1], fields[::-1], design[::-1], cells)
    np.testing.assert_allclose(t, rev[::-1], atol=1e-10)
    y = robust.predict(colors, fields, t)
    assert y.std(axis=0).mean() < colors.std(axis=0).mean()
    assert abs(y - colors).max() <= 0.0060001
    assert robust.fit(colors * 0, fields, design, cells) is None
    assert robust.fit(colors, fields, design, cells * 0) is None


def test_paired_render_agrees_with_fit():
    rng = np.random.default_rng(1103)
    level = cv2.GaussianBlur(rng.normal(size=(157, 210)).astype("f"), (0, 0), 2)
    x = np.linspace(-1, 1, 210, dtype="f")
    y = np.linspace(-0.7, 0.7, 157, dtype="f")
    t = rng.normal(0, 0.01, (12, 2))
    xy = np.meshgrid(x, y)
    f = direction.basis(*xy, *direction.derivatives(level, 720))
    b = robust.basis(f, np.stack([*xy, level], axis=2))
    ref = np.clip(np.einsum("ijk,kl->ijl", b, t), -0.006, 0.006)
    np.testing.assert_allclose(direction.render(level, 720, x, y, t), ref, atol=1e-8)


def test_grading_is_post_calibration_and_neutral_safe():
    img = read(Path(__file__).parents[1] / "tests/fixtures/legacy-disc.png")
    p = Processor(cv2.resize(img, (480, 480), interpolation=cv2.INTER_AREA))
    cfg = Settings(saturation=6, stretch=True)
    base = p.render(cfg)
    model = p.model
    for palette in PALETTES:
        opts = replace(cfg, palette=palette)
        y = p.render(opts, strip=97)
        assert p.model is model
        np.testing.assert_allclose(luminance(y.astype("f")), luminance(base.astype("f")), atol=2)
        if palette != "neutral":
            assert np.max(abs(y.astype(float) - base)) > 100
        doc = p.report(opts)
        assert doc["tone_gain"] == tone_gain(p.source.peak)
        assert doc["settings"]["palette"] == palette
    assert tone_gain(0.9) == 1
    assert tone_gain(0.01) == 8
    with pytest.raises(ValueError):
        Settings(palette="bad")
    with pytest.raises(ValueError):
        Settings(stretch=1)
