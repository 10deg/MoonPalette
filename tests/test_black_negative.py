"""Black-sky negatives, using the original observations and direct cuts only."""

import base64
import json
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from moonpalette.core import Processor, Settings
from moonpalette.files import encode, load, read
from moonpalette.grading import LINE, Grade
from moonpalette.server import (
    PreviewCache,
    film_preview,
    graded_preview,
    mixer_cards,
    palette_cards,
    variations,
)

ROOT = Path(__file__).parents[1]
MAY, NOV = ROOT / "2026-05-31.tif", ROOT / "2026-11-24.tif"
pytestmark = pytest.mark.skipif(
    not (MAY.is_file() and NOV.is_file()), reason="Requires both original local lunar TIFFs"
)
BLACK = Settings(invert="negative_black", stretch=True, saturation=6)


@pytest.mark.parametrize("source", [MAY, NOV])
def test_preserve_negative_inside_and_zero_exterior_after_grading(source):
    p = Processor.from_files(source)
    grade = Grade(brightness=18, curves=(((0, 48), (255, 255)), LINE, LINE, LINE))
    cfg = p.prepare_auto(replace(BLACK, order="GBR", grade=grade))
    plain = replace(cfg, invert="negative")
    cache = PreviewCache()
    negative = graded_preview(p, plain, cache)[1]
    base = p._studio_base
    image = graded_preview(p, cfg, cache)[1]
    assert p._studio_base is base
    np.testing.assert_array_equal(image, p.preview(cfg)[1])
    np.testing.assert_array_equal(negative, graded_preview(p, plain, cache)[1])
    # Check independent regions of the calibration footprint, not the new matte.
    sky = cv2.dilate(p.source.body, np.ones((9, 9), "u1")) == 0
    inner = cv2.erode(p.source.body, np.ones((25, 25), "u1")) != 0
    assert sky.any() and inner.any() and negative[sky].mean() > 0.8
    assert not image[sky].any()
    np.testing.assert_array_equal(image[inner], negative[inner])

    # Native output, including a cut across two strip boundaries.
    native = p.render(cfg)
    assert not native[:12].any()
    np.testing.assert_array_equal(native[923:1344], p.render(cfg, rows=(923, 1344)))
    np.testing.assert_array_equal(
        native[1180:1220, 1100:1600], p.render(plain, rows=(1180, 1220))[:, 1100:1600]
    )
    exported = read(encode(native, "tiff"))
    assert exported.dtype == np.uint16 and not exported[:12].any()


def test_post_only_cards_masks_and_rotation():
    p = Processor.from_files(NOV)
    cache = PreviewCache()
    cfg = Settings(mode="post", invert="negative_black", rotation=90, flip_x=True)
    preview = graded_preview(p, cfg, cache)[1]
    assert not preview[:10].any() and preview.max() > 0
    cards = json.loads(variations(p, cfg, cache))
    palettes = json.loads(palette_cards(p, cfg, cache))
    mixers = json.loads(mixer_cards(p, cfg, json.dumps([Grade().mixer]), cache))
    assert palettes["neutral"] == mixers[0] == cards["negative_black"]["RGB"]
    assert cards["negative"]["RGB"] != palettes["neutral"]
    for data in cards["negative_black"].values():
        thumb = read(base64.b64decode(data.split(",")[1]))
        assert not thumb[:3].any() and thumb.max() > 0
    assert not film_preview(p, cfg, cache)[1][0].any()
    assert p.model["method"] == "post"


@pytest.mark.parametrize("mode", ["partial", "post"])
def test_limb_crop_and_smooth_maria_are_distinct(mode):
    raw, encoding = load(MAY).resolve("auto")
    cfg = replace(BLACK, mode=mode, encoding=encoding, auto_align=False, use_anchor=False)
    plain = replace(cfg, invert="negative")
    # This smooth region can be mistaken for a raised sky if fitted on its own.
    maria = Processor(raw[893:1493, 1751:2391])
    np.testing.assert_array_equal(maria.render(cfg), maria.render(plain))
    assert maria.source.negative_matte is None
    edge = Processor(raw[993:1393, :600])
    black, negative = edge.render(cfg), edge.render(plain)
    assert not black[:, :200].any() and negative[:, :200].mean() > 50000
    np.testing.assert_array_equal(black[:, -100:], negative[:, -100:])
