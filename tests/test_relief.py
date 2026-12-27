"""Invariant and holdout checks for the terrain interaction model."""

from types import SimpleNamespace

import numpy as np
import pytest

from moonpalette import relief
from moonpalette.geometry import project, sampling_grid


@pytest.mark.parametrize("flip", [1, -1])
def test_relief_inverse(flip):
    lo, lat = sampling_grid()
    rot = np.array([[0.8, -0.6], [0.6, 0.8]]) * [flip, 1]
    geo = (1.2, -3, 0.55)
    xy, _ = project(lo, lat, geo)
    pose = dict(geometry=geo, transform=np.column_stack([rot * 500, [550, 520]]))
    inv = relief.camera_coordinates(np.einsum("ij,kj->ik", xy, rot), pose)
    np.testing.assert_allclose(inv, [lo, lat], atol=1e-9)


def context():
    dates = ["2026-05-31T14:00Z", "2026-11-24T14:55Z", "2026-11-20T14:55Z"]
    jobs = [
        SimpleNamespace(
            model=dict(pose=dict(geometry=(1, b, 0.52), transform=[[500, 0, 530], [0, 500, 520]]))
        )
        for b in (7, -6, -3)
    ]
    return relief.Context(jobs, [SimpleNamespace(when=t) for t in dates])


def test_relief_recovery_in_unseen_sites():
    ctx = context()
    lon, lat = sampling_grid()
    x = ctx.basis(lon, lat)
    rng = np.random.default_rng(1401)
    common = rng.normal(0, 0.06, (len(lon), 2))
    error = relief.predict(x, rng.normal(0, 0.0004, (3, len(relief.TERMS), 2)))
    signal = common + error
    train = lon < 25

    def fit(y):
        return relief.fit(y, x, train.astype(float))

    t = fit(signal)
    signal[:, ~train] += rng.normal(size=signal[:, ~train].shape)
    np.testing.assert_array_equal(fit(signal), t)
    np.testing.assert_allclose(fit(signal + common), t, atol=1e-12)
    delta = relief.predict(x, t)
    assert np.linalg.norm((delta + error)[:, ~train]) < np.linalg.norm(error[:, ~train])
    np.testing.assert_allclose(delta.sum(0), 0, atol=1e-12)
    rev = relief.fit(signal[::-1], x[::-1], train.astype(float))
    np.testing.assert_allclose(rev[::-1], t, atol=1e-12)
    large = relief.predict(x, t * 1e5)
    assert np.linalg.norm(large, axis=-1).max() <= relief.LIMIT + 1e-12
    np.testing.assert_allclose(large.sum(0), 0, atol=1e-12)
    assert relief.fit(signal, x, np.zeros(len(lon))) is None


def test_relief_taper_and_uniform_color():
    ctx = context()
    x = ctx.basis(np.array([0.0, 90.0, -85.0]), np.array([89.0, 0.0, 0.0]))
    np.testing.assert_array_equal(x, 0)
    x = ctx.basis(*sampling_grid())
    w = np.ones(x.shape[1])
    coeff = relief.fit(np.zeros((*x.shape[:2], 2)), x, w)
    for grid in ctx.grids(coeff):
        np.testing.assert_array_equal(grid, 0)
