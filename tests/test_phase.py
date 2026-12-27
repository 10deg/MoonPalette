"""Native, preview and short-arc protection with known bright and dark boundaries."""

import json
from dataclasses import replace

import cv2
import numpy as np
import pytest

from moonpalette import optics
from moonpalette.analysis import luminance
from moonpalette.core import Processor, Settings
from moonpalette.server import edge_preview

BASE = Settings(defringe=True, auto_align=False, use_anchor=False, remove_sky=False, saturation=6)
PART = replace(BASE, mode="partial")


def phase(degrees, roll=0):
    y, x = np.indices((640, 640), dtype="f") - 320
    theta = np.deg2rad(roll)
    u, v = x * np.cos(theta) + y * np.sin(theta), y * np.cos(theta) - x * np.sin(theta)
    d = 268 - np.hypot(x, y)
    t = u + np.cos(np.deg2rad(degrees)) * np.sqrt(np.maximum(0, 268**2 - v**2))

    def channel(shift):
        # Fringes on both curves, including the interior terminator.
        light = np.clip(np.minimum(d + shift, t + shift) + 0.5, 0, 1)
        return cv2.GaussianBlur(light.astype("f"), (0, 0), 1.1)

    return cv2.merge([channel(0.38), channel(0), channel(-0.47)]) * 0.46, d, t


@pytest.mark.parametrize("angle,roll", [(32, 0), (65, 127), (90, 180), (120, -47), (141, 90)])
def test_phase_keeps_terminator_and_cusps(angle, roll):
    raw, depth, term = phase(angle, roll)
    job = Processor(raw)
    off = job.render(replace(BASE, defringe=False))
    on = job.render(BASE)
    arc = job.limb_arc(BASE)
    assert arc is not None and not arc.clipped and arc.allowed is not None
    assert abs(arc.radius - 268) < 5
    assert np.max(abs(depth[arc.xy[:, 1], arc.xy[:, 0]])) < 5
    protected = (abs(term) < 4) | (depth > 29) | (arc.allowed == 0)
    np.testing.assert_array_equal(off[protected], on[protected])
    assert np.count_nonzero((off != on).any(2)) > 500
    np.testing.assert_allclose(on / 65535, job.preview(BASE)[1], atol=1 / 65535)
    np.testing.assert_allclose(luminance(off.astype("f")), luminance(on.astype("f")), atol=1)


@pytest.fixture(scope="module")
def clipped():
    raw, depth, term = phase(120)
    sl = np.s_[60:580, 395:635]
    return Processor(raw[sl]), depth[sl], term[sl]


@pytest.mark.parametrize("method", optics.MODES)
def test_clipped_arc_off_canvas_center_all_modes(clipped, method):
    job, depth, term = clipped
    cfg = replace(PART, limb_mode=method)
    arc = job.limb_arc(cfg)
    assert arc.clipped and arc.center[0] < 0
    doc = job.report(cfg)
    assert doc["limb_arc"]["source"] == "arc"
    off = job.render(replace(cfg, defringe=False))
    on = job.render(cfg)
    assert np.any(off != on)
    safe = (abs(term) < 4) | (depth > 30) | (arc.allowed == 0)
    np.testing.assert_array_equal(off[safe], on[safe])
    np.testing.assert_allclose(on, job.render(cfg, strip=73), atol=1)
    np.testing.assert_array_equal(on[131:183], job.render(cfg, rows=(131, 183)))


def test_preview_targets_arc_and_not_night_side(clipped):
    job, _, _ = clipped
    preview = json.loads(edge_preview(job, PART, "auto"))
    assert preview["side"] == "middle" and preview["on"] != preview["off"]
    full = Processor(phase(90, 180)[0])
    preview = json.loads(edge_preview(full, BASE, "auto"))
    assert preview["side"] == "left" and "right" not in preview["sides"]


@pytest.mark.parametrize("case", ["straight", "dark_pit", "concave", "flat", "diffuse"])
def test_no_invented_limb(case):
    raw, _, _ = phase(90)
    if case == "straight":
        raw = raw[150:490, 210:430]
    elif case == "concave":
        raw = phase(115)[0][180:460, 353:495]
    elif case == "diffuse":
        y, x = np.indices((240, 300), dtype="f")
        light = np.clip((305 - np.hypot(y - 120, x + 175)) / 120, 0, 1)
        raw = light[:, :, None] * np.float32([0.4, 0.5, 0.6])
    else:
        raw = np.full((320, 300, 3), 0.42, "f")
        if case == "dark_pit":
            cv2.circle(raw, (190, 160), 88, (0, 0, 0), -1)
    job = Processor(raw)
    report = job.report(PART)
    assert report["limb_arc"] is None and report["limb_width_px"] == 0
    assert "跳过" in report["warnings"][-1]
    np.testing.assert_array_equal(job.render(PART), job.render(replace(PART, defringe=False)))
    assert "unavailable" in json.loads(edge_preview(job, PART, "auto"))


def test_short_registered_arc_requires_actual_sky():
    raw = phase(90)[0][258:382, 485:630]
    job = Processor(raw)
    job.prepare(PART)
    job.model["pose"] = dict(transform=[[268, 0, -165], [0, 268, 62]], radius_px=268)
    arc = job.limb_arc(PART)
    assert arc.source == "registered"
    assert job.report(PART)["limb_width_px"] > 5
    assert not job.report(PART)["optics"]["active"]
    np.testing.assert_array_equal(
        job.render(replace(PART, limb_mode="optical")), job.render(replace(PART, defringe=False))
    )
    assert np.any(job.render(PART) != job.render(replace(PART, defringe=False)))
