"""Controlled checks for optical residual rejection and measured slope protection."""

import numpy as np
import pytest

from moonpalette import limb
from moonpalette import limb_reference as ref
from moonpalette.analysis import luminance, ratios
from moonpalette.core import Settings


def test_two_real_polar_planes_and_seam():
    assert Settings().limb_mode == "adaptive"
    assert ref.polar_atlas().shape == (2, 221, 221)
    for plane in ref.polar_atlas():
        assert -1 <= plane.min() < 0 < plane.max() <= 1
    lon = np.array([-180.0, -40.0, 32.0, 179.5])
    lat = np.array([-74.0, -81.0, 70.0, 72.0])
    np.testing.assert_allclose(
        ref.polar_sample(lon, lat), ref.polar_sample(lon + 360, lat), atol=1e-6
    )
    np.testing.assert_array_equal(ref.polar_sample(lon, lat * 0), 0)


def test_direction_coverage_and_invalid_location(monkeypatch):
    lon = np.zeros(8)
    lat = np.array([-80, -80, 80, 80, 65, 88, -77, -74])
    direction = np.float32(
        [[1, -1], [-1, 1], [1, -1], [-1, 1], [1, -1], [-1, 1], [1, -1], [1, 1]]
    ) / np.sqrt(2)
    weights = np.ones(8)
    weights[6] = 0
    monkeypatch.setattr(ref, "polar_sample", lambda lon, lat: -np.sign(lat))
    np.testing.assert_allclose(
        ref.polar_support(lon, lat, weights, direction), [1, 0, 0, 1, 0, 0, 0, 0], atol=1e-6
    )
    assert not ref.evidence(None, lon, lat, 1, direction, polar=True).any()


@pytest.mark.parametrize("sign", [1, -1])
def test_extra_repair_requires_directional_detail_and_preserves_sign(sign):
    def sample(axis, signal=0.12, support=0):
        return limb.residual_repair(
            sign * np.array([[signal, 0.03]]),
            sign * np.array([[0.2, 0]]),
            np.array([0.2]),
            np.array([0.2]),
            np.array([0.03]),
            np.array([4]),
            12,
            1,
            0.25,
            0.2,
            np.array([axis]),
            np.array([0.0]),
            support,
        )[0]

    aligned = sample([0.03, 0])
    assert 0.2 < sample([0.03, 0], support=1) < aligned < 0.6
    assert sample([0, 0.03]) == 0.2
    assert sample([0.03, 0], signal=0.04) == pytest.approx(0.2)


def test_synthetic_limb_preserves_true_colour_and_reduces_channel_echo():
    y, x = np.indices((118, 156))
    mask = (y >= 12).astype("u1")
    g = 0.25 * mask + 0.36 * np.exp(-(((y - 21) / 1.7) ** 2))
    for tint in ([1.08, 1, 0.95], [0.92, 1, 1.05]):
        rgb = (g[..., None] * tint).astype("f")
        truth = ratios(rgb, 2)

        def result(rgb, spectral):
            c = ratios(rgb, 2)
            limb.ridges(
                c, rgb, luminance(rgb), mask, 0.52, 14, 66, 1, guarded=True, spectral=spectral
            )
            return c

        np.testing.assert_array_equal(result(rgb, True), truth)
        # Signed red or blue echo on the same bright ridge.
        ch = 0 if tint[0] > 1 else 2
        rgb[:, :, ch] += 0.25 * np.exp(-(((y - 21) / 1.6) ** 2)) - 0.17 * np.exp(
            -(((y - 25) / 1.8) ** 2)
        )
        old, new = result(rgb, False), result(rgb, True)

        def error(c):
            return np.linalg.norm(c[18:24] - truth[18:24])

        assert error(new) < error(old)
        np.testing.assert_array_equal(new[40:], old[40:])
