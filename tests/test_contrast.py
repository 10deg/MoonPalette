"""Regression and invariance checks for the geographic and near-colour graph."""

import numpy as np
import pytest

from moonpalette import contrast, relief


def fixture():
    rng = np.random.default_rng(1701)
    u, v = np.mgrid[-12:12, -12:12].reshape(2, -1) * 0.023
    n = np.column_stack([u, v, np.sqrt(1 - u * u - v * v)])
    tile = np.repeat(np.arange(64), 9)
    x = rng.normal(size=(len(u), len(contrast.TERMS)))
    x[:, 2:4] = np.column_stack([u, v]) * 3
    common = rng.normal(0, 0.025, (len(u), 2))
    target = x[:, 2:4] * 0.002 + x[:, :2] * 0.0004
    c = common + np.array([-1, 0, 1])[:, None, None] * target
    return c, x, np.ones(len(u)), tile, n


def test_spatial_edges_are_local_unique_and_correlated():
    c, x, w, t, n = fixture()
    i, j = contrast._neighbours(n)
    off = np.degrees(np.arccos(np.clip((n[i] * n[j]).sum(1), -1, 1)))
    assert (i < j).all() and np.max(off) < contrast.RADIUS
    assert len(set(zip(i, j))) == len(i)
    d = {}
    m = contrast.fit(c, x, w, t, d, n)
    assert d["spatial_weight"] > 1
    assert d["near_pairs"] >= d["direction_pairs"] > 0
    assert np.var(c + m.predict(x), axis=0).sum() < np.var(c, axis=0).sum()


def test_rotations_date_permutations_and_bounds():
    c, x, w, t, n = fixture()
    result = contrast.fit(c, x, w, t, {}, n)
    delta = result.predict(x * 40)
    assert np.max(np.linalg.norm(delta, axis=-1)) <= relief.LIMIT + 1e-12
    np.testing.assert_allclose(delta.sum(0), 0, atol=1e-15)
    r = np.array([[0.6, -0.8], [0.8, 0.6]])
    order = [2, 0, 1]
    z = np.einsum("ijk,kl->ijl", c[order], r)
    trial = contrast.fit(z, x, w, t, {}, n)
    np.testing.assert_allclose(
        trial.predict(x * 40), np.einsum("ijk,kl->ijl", delta[order], r), atol=1e-12
    )


def test_exclusion_is_before_both_graphs():
    c, x, w, t, n = fixture()
    w[::4] = 0
    a, b = {}, {}
    result = contrast.fit(c, x, w, t, a, n)
    c[:, ::4] = np.nan
    x[::4] = np.nan
    n[::4] = np.nan
    second = contrast.fit(c, x, w, t, b, n)
    assert a == b
    np.testing.assert_array_equal(result.coefficients, second.coefficients)


def test_radial_cost_protects_differences_at_fixed_render_gain():
    c, x, w, t, n = fixture()
    i, j, rel = contrast._near(c)
    dif = c[:, i] - c[:, j]
    lengths = np.linalg.norm(dif, axis=2)
    use = (rel > 0.16) & (rel <= 1)

    def distortion(strength):
        z = contrast.fit(c, x, w, t, {}, n, radial=strength).predict(x)
        return np.mean(np.abs((np.linalg.norm(dif + z[:, i] - z[:, j], axis=2) / lengths - 1)[use]))

    assert distortion(contrast.RADIAL) < distortion(0)


@pytest.mark.parametrize("case", ["empty", "one_tile", "identical", "sparse"])
def test_inadequate_graph(case):
    c, x, w, t, n = fixture()
    if case == "empty":
        w[:] = 0
    if case == "one_tile":
        t[:] = 1
    if case == "identical":
        c[:] = 0.01
    if case == "sparse":
        w[200:] = 0
    assert contrast.fit(c, x, w, t, {}, n) is None
