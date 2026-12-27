"""Spatially blocked shrinkage of terrain terms."""

import numpy as np
import pytest

from moonpalette import relief, termwise


def fixture():
    rng = np.random.default_rng(1501)
    tiles = np.repeat(np.arange(64), 16)
    x = rng.normal(size=(3, len(tiles), len(termwise.TERMS)))
    coeff = np.zeros((3, len(termwise.TERMS), 2))
    coeff[:, 9, 1] = 0.0008
    signal = np.einsum("nmp,npk->nmk", x, coeff)
    colors = signal + rng.normal(0, 0.03, (len(tiles), 2))
    return colors, x, np.ones(len(tiles)), tiles


def test_reliable_lighting_is_retained_and_zero_terms_suppressed():
    c, x, w, t = fixture()
    d = {}
    b = termwise.fit(c, x, w, t, d)
    assert d["term_weights"][9] > 0.9
    assert max(d["term_weights"][7:9]) < 0.3
    change = relief.predict(x, b)
    np.testing.assert_allclose(change.sum(0), 0, atol=1e-12)
    assert np.var(c + change, axis=0).sum() < 0.55 * np.var(c, axis=0).sum()
    assert np.linalg.norm(change, axis=2).max() <= relief.LIMIT + 1e-12
    x[:, :, 7:] = 0
    termwise.fit(c, x, w, t, d)
    assert d["term_weights"][7:] == [0.0] * 5


def test_spatial_contradiction_reduces_weight():
    c, x, w, t = fixture()
    # The sign reverses between blocks. No transferable illumination slope.
    c *= np.where(t % 2 == 0, -1, 1)[:, None]
    d = {}
    termwise.fit(c, x, w, t, d)
    assert d["term_weights"][9] < 0.15


def test_holdouts_permutation_and_shared_chroma():
    c, x, w, t = fixture()
    w[::3] = 0
    a = {}
    b = termwise.fit(c, x, w, t, a)
    c[:, ::3] += 10
    np.testing.assert_array_equal(termwise.fit(c, x, w, t, {}), b)
    c += np.random.default_rng(2).normal(size=c.shape[1:])
    d = {}
    rev = termwise.fit(c[::-1], x[::-1], w, t, d)
    np.testing.assert_allclose(rev[::-1], b, atol=1e-12)
    np.testing.assert_allclose(d["term_weights"], a["term_weights"], atol=1e-10)


@pytest.mark.parametrize("n", [0, 10, 100])
def test_insufficient_support(n):
    c, x, w, t = fixture()
    w[n:] = 0
    assert termwise.fit(c, x, w, t, {}) is None


def test_middle_gray_has_no_quadratic_offset():
    z = np.zeros(6)
    x = np.array(termwise.Context.common(z, z, z, z))
    np.testing.assert_array_equal(x, 0)
