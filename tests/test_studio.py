"""Regression coverage for the live workspace and its reduced preview paths."""

import base64
import json
from dataclasses import replace

import cv2
import numpy as np
import pytest

from moonpalette.core import PALETTES, Processor, Settings
from moonpalette.files import read
from moonpalette.grading import Grade
from moonpalette.server import (
    PreviewCache,
    Workspace,
    display,
    edge_preview,
    graded_preview,
    mixer_cards,
    palette_cards,
    variations,
)


def photo(size=432):
    a = np.zeros((size, size, 3), "uint16")
    mid = size // 2
    cv2.circle(a, (mid, mid), int(size * 0.4), (12000, 17500, 19000), -1)
    cv2.circle(a, (mid, mid // 2), mid // 4, (9000, 11000, 9500), -1)
    return cv2.imencode(".png", a)[1].tobytes()


def decode(url):
    return read(base64.b64decode(url.split(",")[1]))


@pytest.mark.parametrize("mode", ["full", "partial", "post"])
def test_layer_reuse_and_invalidation(mode):
    p = Processor.from_files(photo())
    cache = PreviewCache()
    base = Settings(mode=mode, use_anchor=False, auto_align=False)
    initial = cache.layers(p, base)
    for cfg in [
        base,
        replace(base, stretch=True, palette="ocean", saturation=8),
        replace(base, invert="chroma", order="GBR", rotation=90),
        replace(base, invert="negative", grade=Grade(shadows=23), flip_x=True),
        base,
    ]:
        for actual, expected in zip(graded_preview(p, cfg, cache), p.preview(cfg)):
            np.testing.assert_array_equal(actual, expected)
        assert cache.full is initial

    small = cache.layers(p, base, small=True)
    assert max(small.clean.shape) == 320
    for new in [
        replace(base, strength=0.25),
        replace(base, sigma=4),
        replace(base, defringe=True),
        replace(base, defringe=True, limb_mode="local"),
        replace(base, auto_sigma=False),
        replace(base, remove_sky=False),
    ]:
        result = graded_preview(p, new, cache)[1]
        assert cache.full is not initial
        np.testing.assert_array_equal(result, p.preview(new)[1])
        assert cache.layers(p, new, small=True) is not small
        initial, small = cache.full, cache.small


def test_card_types_share_reduced_layers_and_keep_the_main_view():
    p = Processor.from_files(photo())
    cfg = Settings(use_anchor=False, auto_align=False, saturation=7, grade=Grade(brightness=9))
    cache = PreviewCache()
    before = graded_preview(p, cfg, cache)[1].copy()
    cards = json.loads(palette_cards(p, cfg, cache))
    assert set(cards) == set(PALETTES)
    assert len(set(cards.values())) > 1
    assert decode(cards["neutral"]).shape == (320, 320, 3)
    small = cache.small
    assert len(json.loads(variations(p, cfg, cache))["negative"]) == 6
    m = json.loads(mixer_cards(p, cfg, json.dumps([Grade().mixer]), cache))
    assert m[0] == cards["neutral"]
    assert cache.small is small
    np.testing.assert_array_equal(graded_preview(p, cfg, cache)[1], before)


def test_native_crop_reuse_is_limited_to_the_same_source_and_settings(monkeypatch):
    cfg = Settings(use_anchor=False, auto_align=False, saturation=6)
    p = Processor.from_files(photo())
    calls = []
    render = p.render

    def track(cfg, *args, **kwargs):
        calls.append(cfg.defringe)
        return render(cfg, *args, **kwargs)

    monkeypatch.setattr(p, "render", track)
    cache = PreviewCache()
    a = json.loads(edge_preview(p, cfg, "top", cache))
    b = json.loads(edge_preview(p, replace(cfg, limb_mode="local"), "top", cache))
    assert a["off"] == b["off"] and calls == [False, True, True]
    edge_preview(p, replace(cfg, saturation=4.5), "top", cache)
    edge_preview(p, cfg, "bottom", cache)
    assert calls[-4:] == [False, True, False, True]


def test_studio_reference_is_atomic_and_advanced_session_still_has_mask():
    ws = Workspace()
    data = photo()
    cfg = Settings(use_anchor=False, auto_align=False)
    fit = json.loads(ws.run("/open", None, cfg, data + data, "", studio=True, ref_size=len(data)))
    assert fit["report"]["reference_profile"] and "mask" not in fit and "hist" not in fit
    for n in (-1, 1, len(data) + 1):
        with pytest.raises(ValueError):
            ws.run("/open", None, cfg, data, "", studio=True, ref_size=n)
        assert ws.token == fit["token"]
    current = replace(cfg, encoding="linear", grade=Grade(contrast=8))
    edited = json.loads(ws.run("/preview", ws.token, current, b"", "", studio=True))
    assert "before" in edited
    expected = Processor.from_files(data, data)
    np.testing.assert_array_equal(decode(edited["after"]), display(expected.preview(current)[1]))
    np.testing.assert_array_equal(
        read(ws.run("/export", ws.token, current, b"", "linear")), expected.render(current)
    )
    other = json.loads(ws.run("/open", None, cfg, data, ""))
    assert other["mask"] and len(other["hist"]) == 3


def test_batch_only_sends_active_full_preview_and_exports_full_size():
    ws = Workspace().joint
    parts = [photo(396), photo(448)]
    cfg = Settings(mode="post", saturation=1.5, rotation=90)
    meta = json.dumps([dict(size=len(part)) for part in parts])
    params = dict(studio=["1"], index=["0"], film=["1"])
    result = json.loads(ws.run("/joint/fit", None, cfg, b"".join(parts), params, meta))
    assert [row["proxy"] for row in result["photos"]] == [False, True]
    assert [decode(row["after"]).shape[0] for row in result["photos"]] == [396, 144]
    params["index"] = ["1"]
    cfg = replace(cfg, palette="copper", grade=Grade(shadows=10))
    update = json.loads(ws.run("/joint/preview", ws.token, cfg, b"", params, ""))
    assert [row["proxy"] for row in update["photos"]] == [True, False]
    for i, part in enumerate(parts):
        params["index"] = [str(i)]
        p = Processor.from_files(part)
        if i == 1:
            np.testing.assert_array_equal(
                decode(update["photos"][i]["after"]), display(p.preview(cfg)[1])
            )
        cards = json.loads(ws.run("/joint/palettes", ws.token, cfg, b"", params, ""))
        assert set(cards) == set(PALETTES)
        raw = ws.run("/joint/export", ws.token, cfg, b"", dict(params, fmt=["linear"]), "")
        np.testing.assert_array_equal(read(raw), p.render(cfg))
