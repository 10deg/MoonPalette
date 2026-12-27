"""Surface photometry, geometry, protected interpolation and export."""

from types import SimpleNamespace

import numpy as np
import pytest

from moonpalette import surface
from moonpalette.geometry import project, sunlight


def test_sun_spice_and_timezone():
    may = sunlight("2026-05-31T22:00:00+08:00")
    np.testing.assert_allclose(may, [0.99901312, -0.03474739, 0.02766599], atol=1e-7)
    np.testing.assert_array_equal(may, sunlight("2026-05-31T14:00Z"))
    np.testing.assert_allclose(
        sunlight("2026-11-24T14:55Z"), [0.99869753, -0.04357596, -0.02654018], atol=1e-7
    )
    with pytest.raises(ValueError):
        sunlight("2026-05-31T22:00")


@pytest.mark.parametrize("diameter", [0, 0.56])
def test_camera_projection_inverts_libration(diameter):
    lon, lat = np.array([-60.0, 12.0, 31.0]), np.array([23.0, -15.0, 5.0])
    xy, z = project(lon, lat, (-4.0, 7.0, diameter))
    n = surface.normals(xy, diameter)
    np.testing.assert_allclose(n[:, 2], z, atol=1e-12)
    np.testing.assert_allclose(np.linalg.norm(n, axis=1), 1.0)
    flipped = surface.normals(xy[:, ::-1], diameter)
    np.testing.assert_allclose(n @ n.T, flipped @ flipped.T, atol=1e-12)


def test_heldout_prediction_spatial_decay_and_date_symmetry():
    rng = np.random.default_rng(1201)
    xy = rng.uniform(-0.4, 0.4, (300, 2))
    n = surface.normals(xy, 0.5)
    common = rng.normal(0, 0.03, (300, 2))
    colors = common + np.array([-1.0, 0.0, 1.0])[:, None, None] * 0.01 * xy
    train = np.arange(300) % 3 != 0
    conf = np.ones(train.sum())

    def query(z):
        return surface.predict(z[:, train], conf, n[train], n[~train])

    delta = query(colors)
    np.testing.assert_allclose(delta.sum(0), 0, atol=1e-8)
    np.testing.assert_allclose(query(colors[::-1]), delta[::-1], atol=1e-8)
    err = colors[:, ~train] - common[~train]
    assert np.linalg.norm(delta + err) < 0.6 * np.linalg.norm(err)
    colors[:, ~train] += 10
    np.testing.assert_array_equal(query(colors), delta)
    assert np.max(abs(query(colors * 40))) <= 0.006001
    far = surface.predict(colors[:, train], conf, n[train], np.array([[1.0, 0.0, 0.0]]))
    np.testing.assert_allclose(far, 0, atol=1e-9)
    conf[:] = 0
    np.testing.assert_array_equal(query(colors), 0)


def test_render_strips_and_no_neighbour_extrapolation():
    axis = np.linspace(-1, 1, surface.SIZE, dtype="f")
    x, y = np.meshgrid(axis, axis)
    grid = np.stack([x, y], axis=2) * 0.002
    image = surface.render(grid.tolist(), axis, axis)
    np.testing.assert_allclose(image, grid, atol=1e-8)
    np.testing.assert_array_equal(
        image, np.vstack([surface.render(grid, axis, q) for q in np.array_split(axis, 6)])
    )
    np.testing.assert_array_equal(surface.render(grid, axis + 3, axis), 0)


def test_mismatch_and_missing_time(monkeypatch):
    patch = np.array([[-0.1, 0.1], [-0.1, 0.1], [0.0, 0.0]])

    def fake(job, lon, lat):
        return job.patch

    monkeypatch.setattr(surface, "_texture", fake)
    jobs = [
        SimpleNamespace(patch=x, model={"pose": {"geometry": (0, 0, 0.5)}})
        for x in (patch, patch * [[1], [-1], [1]])
    ]
    settings = [SimpleNamespace(when=t) for t in ["2026-05-31T14:00Z", ""]]
    w, info = surface.reliability(jobs, settings, np.ones(3), np.ones(3))
    assert w[0] > w[1] > w[2] == 0
    assert info["reliable"] == 2 and not info["solar_geometry"]
    settings[1].when = "2026-11-24T14:55Z"
    w2, info = surface.reliability(jobs, settings, np.ones(3), np.ones(3))
    assert info["solar_geometry"] and w2[0] < w[0]
