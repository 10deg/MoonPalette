"""Blind partial registration, source signal and safe fallbacks."""

import json
from dataclasses import replace

import cv2
import numpy as np
import pytest

from moonpalette.core import Processor, Settings
from moonpalette.files import encode
from moonpalette.geometry import project
from moonpalette.locator import CENTER, RADIUS, unproject, verify
from moonpalette.matching import anchor
from moonpalette.server import inspect_image

CFG = Settings(mode="partial", auto_align=False, stretch=True, saturation=6)


@pytest.mark.parametrize("geo", [(0, 0, 0), (6, -4, 0.52), (-7, 5, 0.55)])
def test_projection_roundtrip(geo):
    lon = np.array([-58.0, -25.0, 0.0, 23.0, 70.0])
    lat = np.array([34.0, -53.0, 0.0, 35.0, -2.0])
    xy, _ = project(lon, lat, geo)
    a, b, visible = unproject(xy, geo)
    assert visible.all()
    np.testing.assert_allclose(a, lon, atol=1e-9)
    np.testing.assert_allclose(b, lat, atol=1e-9)
    assert not unproject(np.array([[1.02, 0]]), geo)[2][0]


def patch():
    ref = anchor()
    roi = np.s_[371:611, 709:949]
    img = ref.rgb[roi].copy()
    img[..., [0, 2]] *= np.exp(ref.samples[roi] * 0.65 + np.array([0.025, -0.04]))
    return np.clip(img, 0, 1)


@pytest.mark.parametrize("flip", [False, True])
def test_only_one_rotated_patch(flip):
    data = np.rot90(patch())
    if flip:
        data = data[:, ::-1]
    proc = Processor(cv2.resize(data, None, fx=1.35, fy=1.35))
    report = proc.report(CFG)
    pose = report["pose"]
    assert pose["mirrored"] == flip and pose["origin"] == "local"
    assert pose["inliers"] >= 12 and pose["texture_correlation"] > 0.8
    assert report["geodetic"] and report["method"] == "lroc"
    assert report["target"][1] > 0
    coords = (np.array([[828.5, 490.5]]) - CENTER) / RADIUS
    a, b, _ = unproject(coords, (0, 0, 0))
    loc = pose["location"]
    assert loc["center"]
    np.testing.assert_allclose([loc["lon"], loc["lat"]], [a[0], b[0]], atol=0.25)
    assert proc.report(replace(CFG, saturation=1))["pose"] == pose
    bad = np.array(pose["transform"])
    bad[:, 2] += 80
    assert not verify(proc.source, dict(pose, transform=bad.tolist()))
    assert proc.report(replace(CFG, use_anchor=False))["pose"] is None


def test_grayscale_location_does_not_paint_terrain():
    mono = np.repeat(patch()[:, :, 1:2], 3, axis=2)
    proc = Processor(mono)
    result = proc.render(CFG)
    assert proc.model["pose"]["color_solution"] == "none"
    np.testing.assert_array_equal(result[:, :, 0], result[:, :, 2])


@pytest.mark.parametrize("mode", ["flat", "random", "periodic"])
def test_reject_unrelated_texture(mode):
    x, y = np.mgrid[:240, :290]
    noise = np.random.default_rng(683).random(x.shape)
    level = {
        "flat": np.ones_like(noise),
        "random": noise,
        "periodic": np.sin(x / 5) * np.cos(y / 7),
    }[mode]
    data = np.float32((0.32 + 0.16 * level[..., None]) * [1.1, 1, 0.9])
    report = Processor(data).report(CFG)
    assert report["pose"] is None and not report["geodetic"]
    assert report["method"] == "unanchored" and report["warnings"]


def test_framing_hint_is_separate_from_registration():
    data = np.uint16(65535 * patch())
    assert json.loads(inspect_image(encode(data, "linear")))["suggest_partial"]
    disc = cv2.copyMakeBorder(data, 36, 36, 36, 36, cv2.BORDER_CONSTANT)
    assert not json.loads(inspect_image(encode(disc, "linear")))["suggest_partial"]


@pytest.mark.parametrize("flip", [False, True])
def test_auto_locates_padded_terrain_in_original_canvas_coordinates(flip):
    data = patch()
    if flip:
        data = data[:, ::-1]
    padded = cv2.copyMakeBorder(data, 24, 40, 48, 16, cv2.BORDER_CONSTANT)
    proc = Processor(padded)
    cfg = proc.prepare_auto(replace(CFG, mode="full"))
    pose = proc.report(cfg)["pose"]
    assert cfg.mode == "partial" and pose["mirrored"] == flip
    assert pose["location"]["center"]
    center = np.array([[828.5 + (16 if flip else -16), 490.5 + 8]])
    lon, lat, _ = unproject((center - CENTER) / RADIUS, (0, 0, 0))
    np.testing.assert_allclose(
        [pose["location"]["lon"], pose["location"]["lat"]], [lon[0], lat[0]], atol=0.25
    )
    assert verify(proc.source, pose)
    assert proc.render(cfg).shape == padded.shape


@pytest.mark.parametrize("flip", [False, True])
def test_oversampled_small_field(flip):
    ref = anchor()
    roi = np.s_[235:275, 442:490]
    img = ref.rgb[roi].copy()
    img[..., [0, 2]] *= np.exp(ref.samples[roi] * 0.5)
    if flip:
        img = img[:, ::-1]
    proc = Processor(cv2.resize(img, None, fx=7, fy=7, interpolation=cv2.INTER_CUBIC))
    doc = proc.report(CFG)
    pose = doc["pose"]
    assert pose and pose["mirrored"] == flip
    a, b, _ = unproject((np.array([[465.5, 254.5]]) - CENTER) / RADIUS, (0, 0, 0))
    np.testing.assert_allclose(
        [pose["location"]["lon"], pose["location"]["lat"]], [a[0], b[0]], atol=0.18
    )
    if pose["branch"] != "direct":
        assert pose["fine_correlation"] > 0.57
    assert CFG.sigma < doc["chroma_sigma_px"] <= 12
    fixed = replace(CFG, auto_sigma=False)
    assert proc.report(fixed)["chroma_sigma_px"] == CFG.sigma
    assert proc.report(replace(CFG, sigma=0))["chroma_sigma_px"] == 0
    assert proc.report(replace(CFG, sigma=11))["chroma_sigma_px"] == 12
    assert proc.model["pose"] is pose
    result = proc.render(CFG)
    np.testing.assert_array_equal(result[117:236], proc.render(CFG, rows=(117, 236)))
    assert not np.array_equal(result, proc.render(fixed))


def test_limb_offset_uses_projection_not_image_orientation():
    from moonpalette.locator import regional_offset

    pix = np.array([[30, 0], [42, 0], [60, 0], [96, 0], [97, 0], [98, 0], [99, 0]])
    differences = np.array([[0.01, -0.01]] * 3 + [[0.04, -0.04]] * 4)
    for sign in (1, -1):
        pose = dict(
            geometry=(0.0, 0.0, 0.0), transform=[[100.0 * sign, 0.0, 0.0], [0.0, 100.0, 0.0]]
        )
        shift = regional_offset(differences, pix, pose)
        assert pose["limb_weighted"] and 0.01 <= shift[0] < 0.025
        np.testing.assert_allclose(shift[0], -shift[1])
        np.testing.assert_allclose(regional_offset(differences, pix / 2, pose), [0.04, -0.04])


@pytest.mark.parametrize("flip", [False, True])
def test_pair_requires_distributed_texture(flip):
    from moonpalette.analysis import analyse
    from moonpalette.locator import patch_search

    roi = np.s_[235:275, 442:490]
    image = cv2.resize(anchor().rgb[roi], None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    frame = analyse(image[:, ::-1].copy() if flip else image, "linear", False, False, partial=True)
    points = [np.array([7.0, 9.0]), np.array([36.0, 28.0])]
    matches = [(0.7, 0.1, 2 * q + 0.5, q + [442, 235]) for q in points]
    pose = patch_search(frame, None, matches, flip)
    assert pose["inliers"] == 2 and pose["branch"] == "patch"
    assert pose["fine_correlation"] > 0.8 and pose["texture_correlation"] > 0.8
    a, b, _ = unproject((np.array([[465.5, 254.5]]) - CENTER) / RADIUS, (0, 0, 0))
    np.testing.assert_allclose(
        [pose["location"]["lon"], pose["location"]["lat"]], [a[0], b[0]], atol=0.16
    )
    assert patch_search(frame, None, matches[:1], flip) is None
    # Two geometrically consistent descriptors do not suffice on unrelated terrain.
    wrong = [(r, d, x, y + [90.0, 75.0]) for r, d, x, y in matches]
    assert patch_search(frame, None, wrong, flip) is None


def test_noise_controls_smoothing_without_mutating_user_setting():
    from moonpalette.analysis import analyse
    from moonpalette.core import effective_sigma
    from moonpalette.locator import chroma_scale

    data = cv2.GaussianBlur(patch(), (0, 0), 1.5)
    rng = np.random.default_rng(128)
    scales = []
    for strength in (0.0, 0.026):
        img = data * (1.0 + strength * rng.standard_normal(data.shape, dtype=np.float32))
        frame = analyse(img, "linear", False, False, partial=True)
        pose = {"radius_px": 0.72 * 2.5 * RADIUS}
        factor = chroma_scale(frame, pose)
        scales.append(factor)
        model = {"pose": dict(pose, chroma_scale=factor)}
        assert effective_sigma(model, replace(CFG, auto_sigma=False)) == CFG.sigma
        assert effective_sigma(model, replace(CFG, sigma=0)) == 0
    assert scales[0] < 1.0 < scales[1]
