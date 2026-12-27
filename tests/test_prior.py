"""Independent spectrum, confidence gate, shared/differential invariants."""

from dataclasses import replace

import numpy as np
import pytest

from moonpalette import prior, relief


def sample():
    rng = np.random.default_rng(1801)
    u, v = np.mgrid[-12:12, -12:12].reshape(2, -1) * 0.023
    normals = np.column_stack([u, v, np.sqrt(1 - u * u - v * v)])
    count = len(u)
    x = rng.normal(size=(count, len(prior.TERMS) + 4))
    x[:, -4] = 1
    common = 0.025 * x[:, -2:] + 0.006 * x[:, -6:-4]
    colors = common + np.array([1, -1])[:, None, None] * 0.001 * x[:, :2]
    return colors, x, np.ones(count), np.arange(count) % 64, normals


def test_uvvis_coverage_alignment_and_fade():
    lon, lat = np.mgrid[-55:56:3, -45:46:3].reshape(2, -1)
    x, s = prior.spectrum(lon, lat)
    assert np.mean(s) > 0.85 and np.isfinite(x).all()
    _, support = prior.spectrum(np.array([-120, 0, 120]), np.array([0, 85, 0]))
    assert not support.any()
    # Test the 750 nm grid independently of the colour transfer.
    grid = prior._map()
    z = grid[lat + 70, 2 * (lon + 85)]
    good = s > 0.95
    b = z[good, 1] / z[good, 3]
    assert np.corrcoef(relief.terrain(lon, lat)[0][good], b)[0, 1] > 0.9


def test_common_is_bounded_and_does_not_change_interdate_residual():
    c, x, w, t, n = sample()
    diag = {}
    m = prior.fit(c, x, w, t, diag, n)
    assert diag["supported_blocks"] == 8 and 0 < m.gain <= 0.12
    assert 0 < diag["shared_rms"] <= prior.SHARED_LIMIT
    assert np.max(np.linalg.norm(m.common(x), axis=-1)) <= prior.SHARED_LIMIT + 1e-12
    delta = m.predict(x)
    alone = replace(m, gain=0.0).predict(x)
    np.testing.assert_allclose(delta[0] - delta[1], alone[0] - alone[1], atol=1e-15)
    np.testing.assert_allclose(delta.mean(0), m.common(x), atol=1e-15)
    order = prior.fit(c[::-1], x, w, t, {}, n)
    np.testing.assert_allclose(order.predict(x), delta[::-1], atol=1e-12)
    assert not m.predict(x * 0).any()


@pytest.mark.parametrize("case", ["disagree", "no_support", "too_few_blocks", "no_signal"])
def test_refuse_shared_when_evidence_is_inadequate(case):
    c, x, w, t, n = sample()
    if case == "disagree":
        c[0] -= 0.006 * x[:, -6:-4]
    if case == "no_support":
        x[:, -4] = 0
    if case == "too_few_blocks":
        t[:] = np.resize([k for k in range(64) if (k // 8 + 3 * k) % 8 < 4], len(t))
    if case == "no_signal":
        x[:, -6:-4] = 0
    diag = {}
    m = prior.fit(c, x, w, t, diag, n)
    assert diag["supported_blocks"] < 6
    assert m.gain == 0
    np.testing.assert_allclose(m.predict(x).mean(0), 0, atol=1e-14)


def test_excluded_colours_and_covariates_are_unused():
    c, x, w, t, n = sample()
    w[::5] = 0
    a, b = {}, {}
    first = prior.fit(c, x, w, t, a, n)
    c[:, ::5] = np.nan
    x[::5] = np.nan
    n[::5] = np.nan
    second = prior.fit(c, x, w, t, b, n)
    assert a == b
    np.testing.assert_array_equal(first.coefficients, second.coefficients)
    np.testing.assert_array_equal(first.shared, second.shared)
