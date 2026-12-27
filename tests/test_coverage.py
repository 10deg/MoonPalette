"""Evidence for the incremental response is local, bounded, and trained out of block."""

from dataclasses import replace

import numpy as np
import pytest

from moonpalette import coverage, material, regional, relief


def fixture():
    rng = np.random.default_rng(2101)
    u, v = np.mgrid[-14:14, -14:14].reshape(2, -1) * 0.04
    n = np.column_stack([u, v, np.sqrt(1 - u * u - v * v)])
    t = np.floor(4 * (1 + u)).astype(int) + 8 * np.floor(4 * (1 + v)).astype(int)
    z = rng.normal(size=(len(u), 106)) * 0.22
    z[:, :100] = 0
    z[:, :3] = np.column_stack([np.ones(len(u)), u, -v])
    z[:, 3:10] = rng.normal(size=(len(u), 7)) * 0.32
    z[:, 102] = 1
    z[:, 103:106] = z[:, [3, 8, 9]]
    z[:, 105] = z[:, 9] = z[:, 100]
    y = 0.006 * z[:, 104:106]
    response = np.column_stack([0.002 * z[:, 3], 0.025 * z[:, 6] * z[:, 100]])
    c = y + np.array([-1.0, 0.2, 0.8])[:, None, None] * response
    return c, z, np.ones(len(u)), t, n


def library(gain):
    membership = np.tile(np.eye(4), (16, 1))
    return np.column_stack([np.zeros((len(membership), 6)), membership, membership * gain])


def test_support_separates_coverage_and_prediction():
    q = np.zeros((2, 6))
    q[1, 2] = 3
    stats = coverage._support(q, library(1))
    np.testing.assert_allclose(stats[0], [64, 64, 4, 1, 1])
    assert not stats[1].any()
    mixed = coverage._support(q, library([1.0, -1.0, 0.5, 0]))
    assert mixed[0, 3] == 1 and mixed[0, 4] == 0
    # Multiplying a single training group cannot create geographic diversity.
    one = np.repeat(library(1)[:1], 200, axis=0)
    assert coverage._support(q, one)[0, 3] == 0
    assert not coverage._support(q, one[:0]).any()


def test_held_sites_never_enter_library_or_fit():
    c, x, w, t, n = fixture()
    w[::5] = 0
    a, b = {}, {}
    first = coverage.fit(c, x, w, t, a, n)
    assert len(first.library) == np.count_nonzero(w)
    c[:, w == 0] = np.nan
    x[w == 0] = np.nan
    n[w == 0] = np.nan
    other = coverage.fit(c, x, w, t, b, n)
    assert a == b
    np.testing.assert_array_equal(first.library, other.library)
    np.testing.assert_array_equal(first.predict(x[w > 0]), other.predict(x[w > 0]))


def test_same_gate_all_dates_and_channels():
    c, x, w, t, n = fixture()
    m = coverage.fit(c, x, w, t, {}, n)
    a = regional.fit(c, x, w, t, {}, n).predict(x)
    b = material.fit(c, x, w, t, {}, n).predict(x)
    weight = m.trust(x)[:, -1]
    assert np.all((weight >= 0) & (weight <= 1)) and weight.max() > 0
    out = m.predict(x)
    np.testing.assert_allclose(out, a + weight[:, None] * (b - a), atol=1e-12)
    np.testing.assert_allclose(out.mean(0), m.common(x), atol=1e-12)
    assert np.linalg.norm(out - m.common(x), axis=-1).max() <= relief.LIMIT + 1e-12
    other = coverage.fit(c[::-1], x, w, t, {}, n)
    np.testing.assert_allclose(other.predict(x), out[::-1], atol=1e-9)
    np.testing.assert_array_equal(replace(m, library=m.library[:0]).predict(x), a)
    assert not m.predict(x * 0).any()


@pytest.mark.parametrize("reason", ["missing", "sparse", "empty", "single_group"])
def test_uncertain_data_cannot_enable_proposal(reason):
    c, x, w, t, n = fixture()
    if reason == "missing":
        x[:, 100:] = 0
    elif reason == "empty":
        w[:] = 0
    elif reason == "sparse":
        w[10:] = 0
    else:
        t = np.resize(np.array([k for k in range(64) if (k // 8 + 3 * k) % 4 == 0]), len(t))
    m = coverage.fit(c, x, w, t, {}, n)
    if reason in ("sparse", "empty"):
        assert m is None
    else:
        assert not m.trust(x)[:, -1].any()
