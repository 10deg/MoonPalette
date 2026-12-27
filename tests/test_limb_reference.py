"""Reference restrictions, registration and hue-symmetric spike protection."""

import numpy as np

from moonpalette import limb_reference as ref

POSE = dict(
    transform=[[0, -600, 601], [-600, 0, 603]],
    geometry=[0, 0, 0],
    inliers=25,
    median_px=1,
    radius_px=1200,
)


def test_no_polar_fill_or_grazing_evidence():
    lat = np.array([-86, -72, -68, -64, 0, 64, 68, 72, 86], float)
    x = 601 + 600 * np.sin(np.deg2rad(lat))
    lon, actual, w = ref.coordinates(POSE, x, np.full(len(x), 603), 1)
    np.testing.assert_allclose(actual, lat, atol=1e-8)
    np.testing.assert_allclose(lon, 0)
    np.testing.assert_allclose(w, [0, 0, 0, 1, 1, 1, 0, 0, 0], atol=1e-7)
    np.testing.assert_array_equal(ref.sample(lon, lat)[abs(lat) > 70], 0)
    _, _, w = ref.coordinates(POSE, [601, 601], [3, 1], 1)
    np.testing.assert_array_equal(w, 0)
    assert not ref.usable(None)
    assert not ref.usable(dict(POSE, median_px=6))
    assert not ref.usable(dict(POSE, inliers=10))


def test_atlas_is_cyclic_and_preview_matches_native():
    lon = np.array([-180.0, 42.0, -56.0, 179.95])
    lat = np.array([-22.0, -2.0, 30.0, 0.0])
    a = ref.sample(lon, lat)
    assert np.linalg.norm(a) > 0.001
    np.testing.assert_allclose(a, ref.sample(lon + 360, lat), atol=1e-7)
    preview = ref.coordinates(POSE, [410, 600], [585, 952], 1)
    native = ref.coordinates(POSE, [820.5, 1200.5], [1170.5, 1904.5], 0.5)
    np.testing.assert_allclose(preview, native)


def test_only_aligned_local_colour_earns_extra_protection(monkeypatch):
    monkeypatch.setattr(ref, "sample", lambda lon, lat: np.tile([0.02, 0], (len(lon), 1)))
    x = np.full(4, 601)
    y = np.full(4, 603)
    direction = np.float32([[1, 0], [-1, 0], [0, -1], [0, 1]])
    np.testing.assert_allclose(ref.evidence(POSE, x, y, 1, direction), [1, 0, 0, 0])
    np.testing.assert_array_equal(ref.evidence(None, x, y, 1, direction), 0)


def test_retention_is_bounded_and_colour_symmetric():
    src = np.float32([[0.3, 0.01], [0.3, 0], [0, 0]])
    delta = np.float32([[0.4, 0], [0.26, 0], [0, 0]])
    norm = np.linalg.norm(delta, axis=1)
    before = np.float32([0.8, 0.8, 0])

    def guarded(sign, weight, confidence):
        return ref.retain(src * sign, delta * sign, norm, before, weight, confidence)

    base = guarded(1, 0, 1)
    extra = guarded(1, 1, 1)
    assert base[0] < base[1]
    assert extra[1] < base[1]
    assert (extra >= 0.84 * before).all() and (extra <= before).all()
    assert ((before - extra) * norm <= 0.040001).all()
    np.testing.assert_array_equal(guarded(-1, 1, 1), extra)
    np.testing.assert_array_equal(guarded(1, 1, 0), before)
