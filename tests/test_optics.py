"""Forward edge formation with known, subpixel channel errors."""

from dataclasses import replace

import cv2
import numpy as np
import pytest

from moonpalette import limb, optics
from moonpalette.analysis import luminance, ratios
from moonpalette.core import Processor, Settings


def disc():
    y, x = np.mgrid[-320:320, -320:320]

    def channel(sigma, dx, dy, dr):
        # Shift a pixel-integrated step before convolution (no warp blur).
        target = np.clip(265.5 + dr - np.hypot(x - dx, y - dy), 0, 1).astype("f")
        return cv2.GaussianBlur(target, (0, 0), sigma)

    return 0.45 * cv2.merge(
        [channel(0.95, 0.28, -0.16, 0.25), channel(1.2, 0, 0, 0), channel(1.65, -0.22, 0.24, -0.32)]
    )


BASE = Settings(
    auto_align=False,
    remove_sky=False,
    use_anchor=False,
    defringe=True,
    limb_mode="optical",
    strength=0,
)


def test_effective_psf_and_residual_translation():
    p = Processor(disc())
    profile = p.optical_profile(BASE)
    moments = profile.at(BASE.sigma)
    theta = np.deg2rad(np.arange(360))
    expected = np.column_stack(
        [
            -0.28 * np.cos(theta) + 0.16 * np.sin(theta) - 0.25,
            0.22 * np.cos(theta) - 0.24 * np.sin(theta) + 0.32,
        ]
    )
    np.testing.assert_allclose(moments[:, :, 0], expected, atol=0.07)
    np.testing.assert_allclose(
        np.median(moments[:, :, 1], axis=0), [0.95**2 - 1.2**2, 1.65**2 - 1.2**2], atol=0.1
    )
    assert p.optical_profile(replace(BASE, saturation=6, sigma=1)) is profile
    assert p.optical_profile(replace(BASE, defringe=False)) is None
    assert p.optical_profile(replace(BASE, limb_mode="local")) is None
    assert p.optical_profile(replace(BASE, auto_align=True)) is not profile


def test_render_reduces_known_fringe_without_luma_or_inner_color_changes():
    p = Processor(disc())
    plain = p.render(replace(BASE, defringe=False))
    fixed = p.render(BASE)
    depth = cv2.distanceTransform(limb.silhouette(p.source.body), cv2.DIST_L2, 5)
    band = (depth > 0) & (depth < 6) & (luminance(plain.astype("f")) > 0.16 * 65535)

    def error(img):
        return np.mean(abs(ratios(img.astype("f") / 65535, 0)[band]))

    assert error(fixed) < 0.5 * error(plain)
    np.testing.assert_array_equal(fixed[depth >= 6], plain[depth >= 6])
    np.testing.assert_allclose(luminance(plain.astype("f")), luminance(fixed.astype("f")), atol=1)
    np.testing.assert_array_equal(fixed, p.render(BASE, strip=83))
    np.testing.assert_array_equal(fixed[292:333], p.render(BASE, rows=(292, 333)))
    np.testing.assert_allclose(fixed / 65535, p.preview(BASE)[1], atol=1 / 65535)


def test_no_borrowing_from_unobserved_sectors():
    sample = np.full((2, 2, 2), 0.25)
    records = [(i % 360, sample) for i in range(-30, 31, 3)]
    profile = optics.fit(np.zeros(2), records)
    assert not profile.curve[90:270].any()
    np.testing.assert_allclose(profile.curve[0], profile.curve[-1], atol=0.001)


def test_equal_psf_with_real_colour_and_no_evidence():
    gray = disc()[:, :, 1]
    p = Processor(gray[..., None] * np.float32([1.05, 1, 0.95]))
    assert not p.report(BASE)["optics"]["active"]
    np.testing.assert_array_equal(p.render(BASE), p.render(replace(BASE, defringe=False)))
    small = Processor(cv2.resize(disc(), (256, 256)))
    cfg = replace(BASE, limb_mode="hybrid")
    assert "邻色" in small.report(cfg)["warnings"][-1]
    np.testing.assert_array_equal(small.render(cfg), small.render(replace(cfg, limb_mode="local")))
    assert small.report(replace(cfg, mode="post"))["optics"] is None
    with pytest.raises(ValueError):
        replace(cfg, limb_mode="unrecognized")
