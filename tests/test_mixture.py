"""Physical and holdout invariants of the terrain mixture."""

import numpy as np
import pytest

from moonpalette import mixture, relief


def training():
    rng = np.random.default_rng(16)
    tiles = np.repeat(np.arange(64), 10)
    x = rng.normal(size=(len(tiles), len(mixture.TERMS)))
    colors = rng.normal(size=(len(x), 2)) * 0.04
    colors = colors + np.array([-1, 0, 1])[:, None, None] * x[None, :, :2] * 0.001
    return colors, x, np.ones(len(tiles)), tiles


def test_membership_is_normalized_and_soft():
    w = mixture.membership(np.array([0.21, 0.26, 0.61]), np.array([0, 0.38, 2]))
    np.testing.assert_allclose(w.sum(1), 1)
    assert (w >= 0).all() and w[0].argmax() == 0 and w[-1].argmax() == 9
    np.testing.assert_allclose(w[1, :5], w[1, 5:])
    np.testing.assert_allclose(w[1, 0], w[1, 1])


def test_symmetric_and_bounded_for_three_dates():
    c, x, w, t = training()
    report = {}
    model = mixture.fit(c, x, w, t, report)
    assert report["blocks"] == 8
    dz, gate, std = model.predict(x)
    assert np.all(std >= 0) and np.median(gate) > 0.95
    assert np.var(c + dz, axis=0).sum() < 0.5 * np.var(c, axis=0).sum()
    delta, _, _ = model.predict(100 * x)
    assert np.max(np.linalg.norm(delta, axis=-1)) <= relief.LIMIT + 1e-12
    np.testing.assert_allclose(delta.sum(0), 0, atol=1e-12)
    reverse = mixture.fit(c[::-1] + x[:, :2], x, w, t, {})
    np.testing.assert_allclose(reverse.predict(x)[0][::-1], dz, atol=1e-12)


def test_zero_weight_sites_cannot_affect_fit_or_uncertainty():
    c, x, w, t = training()
    w[::4] = 0
    a = mixture.fit(c, x, w, t, {})
    c[:, ::4] = np.nan
    x[::4] = np.nan
    b = mixture.fit(c, x, w, t, {})
    np.testing.assert_array_equal(a.coefficients, b.coefficients)
    np.testing.assert_array_equal(a.deleted, b.deleted)


def test_conflicting_blocks_reduce_correction():
    c, x, w, t = training()
    good = mixture.fit(c, x, w, t, {})
    # Adjacent tiles with opposite signs can fall in the same delete group.
    adjacent = c * np.where(t % 2 == 0, 1, -1)[:, None]
    partly_hidden = mixture.fit(adjacent, x, w, t, {})
    assert np.median(partly_hidden.predict(x)[1]) < np.median(good.predict(x)[1])
    # Flip a whole group at a time to directly test between-group uncertainty.
    group = (t // 8 + 3 * t) % mixture.BLOCKS
    c *= np.where(group % 2 == 0, 1, -1)[:, None]
    conflict = mixture.fit(c, x, w, t, {})
    assert np.median(conflict.predict(x)[1]) < 0.5 * np.median(good.predict(x)[1])
    for field in good.predict(np.zeros_like(x)):
        np.testing.assert_array_equal(field, 0)


@pytest.mark.parametrize("n", [0, 110, 255])
def test_sparse_fallback(n):
    c, x, w, t = training()
    w[n:] = 0
    assert mixture.fit(c, x, w, t, {}) is None
