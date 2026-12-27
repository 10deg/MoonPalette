"""Native detail, creative previews and default pipeline invariants."""

import base64
import json
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from moonpalette import limb
from moonpalette.analysis import luminance
from moonpalette.core import INVERT, ORDERS, Processor, Settings, style_output
from moonpalette.files import read, srgb
from moonpalette.server import display, edge_preview, variations


@pytest.fixture(scope="module")
def job():
    raw = read(Path(__file__).parents[1] / "tests/fixtures/legacy-disc.png")
    return Processor(cv2.resize(raw, (626, 597), interpolation=cv2.INTER_AREA))


def test_synthetic_edge():
    mask = np.zeros((160, 160), "uint8")
    cv2.circle(mask, (80, 80), 65, 1, -1)
    cv2.circle(mask, (76, 80), 12, 0, -1)
    outer = limb.silhouette(mask)
    y = mask * 0.5
    truth = np.broadcast_to(np.float32([0.044, -0.035]), (*mask.shape, 2)).copy()
    truth[65:95, 50:110, 0] = -0.14
    c = truth.copy()
    bad = cv2.distanceTransform(outer, cv2.DIST_L2, 5)
    fringe = (bad > 0) & (bad < 4)
    c[fringe, 1] += 0.19
    limb.repair(c, y, outer, 0.5, 12)
    assert np.mean(np.abs(c[fringe] - truth[fringe])) < 0.012
    np.testing.assert_array_equal(c[~fringe], truth[~fringe])


def test_style_and_limb(job):
    cfg = Settings(saturation=6, stretch=True, use_anchor=False)
    frame = job.prepare(cfg)
    plain = job.render(cfg)
    cleaned = replace(cfg, defringe=True)
    full = job.render(cleaned)
    assert np.any(full != plain)
    np.testing.assert_array_equal(full[234:412], job.render(cleaned, rows=(234, 412)))
    np.testing.assert_allclose(luminance(full.astype("f")), luminance(plain.astype("f")), atol=1)
    np.testing.assert_allclose(full, job.render(cleaned, strip=83), atol=1)
    swapped = job.render(replace(cleaned, order="GBR"))
    np.testing.assert_array_equal(swapped, full[..., [1, 2, 0]])
    chroma = job.render(replace(cleaned, invert="chroma"))
    assert not np.array_equal(chroma, full)
    np.testing.assert_allclose(luminance(full.astype("f")), luminance(chroma.astype("f")), atol=1)
    assert job.source is frame
    for side in ("left", "top", "right", "bottom"):
        pair = json.loads(edge_preview(job, cleaned, side))
        x, y, w, h = pair["rect"]
        for name, img in [("off", plain), ("on", full)]:
            actual = read(base64.b64decode(pair[name].split(",")[1]))
            np.testing.assert_array_equal(
                actual, display(img[y : y + h, x : x + w].astype("f") / 65535)
            )


def test_variations(job):
    cfg = Settings(saturation=6, defringe=True, palette="mineral", use_anchor=False)
    cards = json.loads(variations(job, cfg))
    assert set(cards) == set(INVERT)
    for mode in INVERT:
        assert set(cards[mode]) == set(ORDERS)
        first = read(base64.b64decode(cards[mode]["RGB"].split(",")[1]))
        for order in ORDERS:
            rgb = read(base64.b64decode(cards[mode][order].split(",")[1]))
            np.testing.assert_array_equal(rgb, first[..., ["RGB".index(ch) for ch in order]])
    normal = job.preview(cfg)[1]
    negative = job.preview(replace(cfg, invert="negative"))[1]
    np.testing.assert_allclose(srgb(normal) + srgb(negative), 1, atol=1e-6)
    np.testing.assert_array_equal(style_output(normal, "BGR", False), normal[..., ::-1])


@pytest.mark.parametrize("values", [dict(order="RRG"), dict(invert=True), dict(defringe=1)])
def test_validation(values):
    with pytest.raises(ValueError):
        Settings(**values)
