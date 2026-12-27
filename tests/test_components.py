"""Componentwise gains use the same training sites without sharing their sign."""

from dataclasses import replace

import numpy as np
import pytest
from test_coverage import fixture, library

from moonpalette import components, coverage, relief


def test_opposite_evidence_and_weak_positive_gain():
    c, x, w, t, n = fixture()
    model = components.fit(c, x, w, t, {}, n)
    weights = library(0)[:, 6:10]
    lib = np.column_stack([library(0), weights * (-0.25), weights * [0.5, -0.3, 0.5, -0.3]])
    q = np.zeros((1, x.shape[1]))
    q[:, 102] = 1
    model = replace(model, library=lib)
    z = model.trust(q)[0]
    assert z[3] == 1 and z[6] == 0 and 0 < z[7] < 1
    assert z[10] < z[13]
    for alt in [
        replace(model, hard=True),
        replace(model, pooled=True),
        replace(model, library=lib[:0]),
    ]:
        assert not alt.trust(q)[:, 6:8].any()
    q[:, 102] = 0
    assert not model.trust(q)[:, 6:8].any()


def test_mixed_axis_budget_preserves_zero_sum():
    delta = relief.LIMIT * np.array(
        [[[1.0, 1.0], [0.1, 0.2]], [[-0.4, -0.6], [0.0, 0.0]], [[-0.6, -0.4], [-0.1, -0.2]]]
    )
    out = components._bound(delta)
    np.testing.assert_allclose(out.sum(0), 0, atol=1e-16)
    np.testing.assert_array_equal(out[:, 1], delta[:, 1])
    np.testing.assert_allclose(out[:, 0], delta[:, 0] / np.sqrt(2))


def test_fit_symmetry_mask_and_legacy_replay():
    c, x, w, t, n = fixture()
    w[::5] = 0
    a, b = {}, {}
    old = coverage.fit(c, x, w, t, {}, n)
    m = components.fit(c, x, w, t, a, n)
    assert m.library.shape == (np.count_nonzero(w), 22)
    np.testing.assert_array_equal(m.library[:, :14], old.library)
    np.testing.assert_allclose(
        replace(m, pooled=True, hard=True).predict(x), old.predict(x), atol=1e-9
    )
    out = m.predict(x)
    np.testing.assert_allclose(out.mean(0), m.common(x), atol=1e-12)
    assert np.linalg.norm(out - m.common(x), axis=-1).max() <= relief.LIMIT + 1e-12
    assert np.max(np.abs(out - old.predict(x))) > 1e-7
    rev = components.fit(c[::-1], x, w, t, {}, n)
    np.testing.assert_allclose(rev.predict(x), out[::-1], atol=1e-9)
    c[:, w == 0] = x[w == 0] = n[w == 0] = np.nan
    other = components.fit(c, x, w, t, b, n)
    assert a == b
    np.testing.assert_array_equal(other.library, m.library)
    np.testing.assert_array_equal(other.predict(x[w > 0]), m.predict(x[w > 0]))


@pytest.mark.parametrize("size", [0, 10])
def test_fallback(size):
    c, x, w, t, n = fixture()
    w[size:] = 0
    assert components.fit(c, x, w, t, {}, n) is None
