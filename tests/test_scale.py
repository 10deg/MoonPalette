"""Physical smoothing, exposure and reliability diagnostics on synthetic crops."""

import json
from dataclasses import replace

import numpy as np

from moonpalette.analysis import luminance, ratios
from moonpalette.core import Processor, Settings
from moonpalette.local import exposure, scale_model, smooth
from moonpalette.matching import anchor

CFG = Settings(mode="partial", encoding="linear", auto_align=False, stretch=True, saturation=6)


def terrain():
    ref = anchor()
    roi = np.s_[371:611, 709:949]
    a = 0.34 * (ref.rgb[roi] / ref.peak) ** 1.45
    a[..., [0, 2]] *= np.exp(ref.samples[roi] * 0.65)
    return a


def test_physical_bandwidth_and_evidence():
    proc = Processor(terrain())
    report = proc.report(CFG)
    json.dumps(report, allow_nan=False)
    pose = report["pose"]
    assert report["confidence"]["location"] == "高"
    assert report["confidence"]["color"] in ("高", "中", "有限")
    assert pose["exposure"]["weight"] > 0.5 and 0.25 < report["stretch_peak"] < 0.48
    assert proc.report(replace(CFG, stretch=False))["tone_gain"] == 1
    assert exposure(proc.source, dict(pose, inliers=2)) is None
    scales = []
    for radius in [1800, 3600]:
        mock = dict(
            pose,
            radius_px=radius,
            chroma_scale=2,
            inliers=30,
            texture_correlation=0.95,
            noise_estimate=0,
        )
        scale_model(proc.source, mock)
        scales.append(mock["chroma_scale"] * mock["km_per_pixel"])
    np.testing.assert_allclose(*scales)
    np.testing.assert_array_equal(
        proc.render(CFG, rows=(45, 115), strip=57), proc.render(CFG, strip=57)[45:115]
    )
    a = proc.render(CFG, strip=57).astype(float)
    np.testing.assert_allclose(a, proc.render(CFG, strip=256), atol=1)


def test_edge_fidelity_and_noise():
    im = np.full((144, 240, 3), 0.08, dtype="f")
    im[:, 120:] = [0.45, 0.38, 0.36]
    rng = np.random.default_rng(34)
    im *= 1 + 0.035 * rng.standard_normal(im.shape)
    out = smooth(im, luminance(im), 4)
    fixed = ratios(im, 4)
    assert np.std(out[:, 30:90, 0]) < np.std(ratios(im, 2)[:, 30:90, 0])
    assert np.mean(abs(out[:, 116, 0])) < np.mean(abs(fixed[:, 116, 0]))
    np.testing.assert_array_equal(smooth(im, luminance(im), 0), ratios(im, 0))


def test_confidence_no_match_or_no_color():
    gray = np.repeat(terrain()[..., 1:2], 3, axis=2)
    p = Processor(gray)
    assert p.report(CFG)["confidence"]["color"] == "无信号"
    doc = p.report(replace(CFG, use_anchor=False))
    assert doc["pose"] is None and doc["confidence"]["location"] == "未确认"
    assert doc["stretch_peak"] == doc["peak"]
