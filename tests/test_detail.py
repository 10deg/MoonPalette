from dataclasses import replace

import numpy as np

from moonpalette.core import Processor, Settings
from moonpalette.local import detail_support, restore
from moonpalette.matching import anchor


def test_support_requires_consistent_weaker_response():
    pts = np.indices((32, 32)).reshape(2, -1).T
    colors = np.random.default_rng(35).normal(0, 0.018, pts.shape)

    def estimate(src, count=20):
        return detail_support(
            src, colors, pts, pts[:, 1], dict(inliers=count, texture_correlation=0.8)
        )

    assert 0 < estimate(colors * 0.65) <= 0.16
    assert np.isclose(estimate(colors * 0.65), estimate(colors * 0.65 + [0.02, 0.03]))
    for invalid in [colors, colors * 1.3, -0.5 * colors, colors[::-1] / 2, np.zeros_like(colors)]:
        assert estimate(invalid) == 0
    assert estimate(colors * 0.6, 4) == 0


def test_dark_support_rejects_color_reversals():
    c = np.full((70, 110, 2), 0.024, dtype="f")
    c[25, 30] *= -1
    lum = np.full(c.shape[:2], 0.1, dtype="f")
    lum[35:] = 0.6
    out = restore(c, [0, 0], lum, 3, 0.16, [0.2, 0.5])
    np.testing.assert_array_equal(out[25, 30], c[25, 30])
    assert 0.024 < out[55, 10, 0] < out[10, 10, 0] < 0.024 * 1.16
    np.testing.assert_array_equal(restore(c, [0.024, 0.024], lum, 3, 0, [0.2, 0.5]), c)


def test_detail_native_strips_and_manual_bypass():
    t = anchor()
    area = np.s_[371:611, 709:949]
    rgb = t.rgb[area].copy()
    rgb[..., [0, 2]] *= np.exp(t.samples[area] * 0.5)
    p = Processor(np.clip(rgb, 0, 1))
    cfg = Settings(mode="partial", encoding="linear", auto_align=False, saturation=6)
    p.prepare(cfg)
    pose = p.model["pose"]
    pose.update(detail_gain=0.15, detail_levels=[0.2, 0.55])
    assert p.report(cfg)["detail_cap"] == 0.15
    a = p.render(cfg, strip=39)
    np.testing.assert_allclose(a, p.render(cfg), atol=1)
    np.testing.assert_array_equal(a[23:173], p.render(cfg, strip=39, rows=(23, 173)))
    for options in [dict(auto_sigma=False), dict(strength=0), dict(sigma=0)]:
        manual = replace(cfg, **options)
        assert p.report(manual)["detail_cap"] == 0
        base = p.render(manual)
        pose["detail_gain"] = 0
        np.testing.assert_array_equal(base, p.render(manual))
        pose["detail_gain"] = 0.15
    pose["detail_gain"] = 0
    assert np.any(p.render(cfg) != a)
