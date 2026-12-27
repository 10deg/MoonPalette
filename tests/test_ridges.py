"""Check low-risk controls and real edge diagnostics for the crater-rim pass."""

import json
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from moonpalette import limb
from moonpalette.analysis import luminance, ratios
from moonpalette.core import Processor, Settings
from moonpalette.files import read
from moonpalette.server import edge_preview


def test_ridge_responds_to_channel_structure_not_hue():
    shape = (144, 196)
    y, x = np.indices(shape)
    mask = (y >= 15).astype("uint8")
    ridge = np.exp(-(((y - 43) / 2) ** 2) - ((x - 92) / 14) ** 2).astype("f")
    g = 0.24 * mask.astype("f") + 0.43 * ridge
    for ch in (0, 2):
        rgb = 0.85 * g[..., None] * np.float32([1.18, 1, 0.9])
        # A genuinely warm ridge with the same PSF as the terrain.
        c = ratios(rgb, 2)
        before = c.copy()
        limb.ridges(c, rgb, luminance(rgb), mask, 0.5, 11, 70, 1)
        np.testing.assert_array_equal(c, before)
        # A gain change alone can be intrinsic colour. It should keep
        # more of its amplitude than a peak with paired negative sidelobes.
        rgb[:, :, ch] += 0.85 * 0.28 * ridge
        c = ratios(rgb, 2)
        peak = c.copy()
        limb.ridges(c, rgb, luminance(rgb), mask, 0.5, 11, 70, 1)
        gain_ratio = np.linalg.norm(c[43, 92] - c[70, 92]) / np.linalg.norm(
            peak[43, 92] - peak[70, 92]
        )
        assert 0.5 < gain_ratio < 1
        rgb[:, :, ch] -= 0.85 * 0.14 * (np.roll(ridge, 4, 0) + np.roll(ridge, -4, 0))
        assert 0 <= rgb.min() and rgb.max() <= 1
        c = ratios(rgb, 2)
        before = c.copy()
        limb.ridges(c, rgb, luminance(rgb), mask, 0.5, 11, 70, 1)
        base = c[70, 92]
        assert np.linalg.norm(c[43, 92] - base) < 0.5 * np.linalg.norm(before[43, 92] - base)
        np.testing.assert_array_equal(c[85:], before[85:])


def test_no_borrowing_when_interior_is_dark():
    y, x = np.indices((120, 200))
    mask = (y > 10).astype("uint8")
    rgb = np.zeros((120, 200, 3), "f")
    rgb[14:16] = [0.85, 0.26, 0.3]
    rgb[16:19] = [0.18, 0.4, 0.26]
    c = ratios(rgb, 2)
    before = c.copy()
    limb.ridges(c, rgb, luminance(rgb), mask, 0.6, 12, 54, 1)
    np.testing.assert_array_equal(c, before)


def test_unchanged_interior_and_polar_diagnostics():
    raw = read(Path(__file__).parents[1] / "tests/fixtures/legacy-disc.png")
    p = Processor(cv2.resize(raw, (660, 660), interpolation=cv2.INTER_AREA))
    cfg = Settings(defringe=True, stretch=True, saturation=6)
    info = p.report(cfg)
    assert info["ridge_depth_px"] > info["limb_width_px"] > 0
    old = replace(cfg, limb_mode="hybrid")
    assert p.report(old)["ridge_depth_px"] == 0
    assert p.report(replace(cfg, defringe=False))["ridge_depth_px"] == 0
    a, b = p.render(old), p.render(cfg)
    d = cv2.distanceTransform(limb.silhouette(p.source.body), cv2.DIST_L2, 5)
    np.testing.assert_array_equal(a[d >= info["ridge_depth_px"]], b[d >= info["ridge_depth_px"]])
    np.testing.assert_allclose(luminance(a.astype("f")), luminance(b.astype("f")), atol=1)
    if not info["pose"]:
        with pytest.raises(ValueError):
            edge_preview(p, cfg, "south")
    # Inject a rotated, mirrored camera, with lunar south pointing left.
    p.model["pose"] = {"transform": [[0, -310, 330], [-310, 0, 330]]}
    south = json.loads(edge_preview(p, cfg, "south"))
    north = json.loads(edge_preview(p, cfg, "north"))
    assert south["rect"][0] < north["rect"][0]
    assert south["ridge_depth_px"] == info["ridge_depth_px"]
