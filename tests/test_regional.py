"""Local spectral evidence and protection are fitted from retained sites only."""

from dataclasses import replace

import numpy as np
import pytest

from moonpalette import contrast, regional


def fixture():
    rng = np.random.default_rng(1901)
    u, v = np.mgrid[-20:20, -20:20].reshape(2, -1) * 0.032
    n = np.column_stack([u, v, np.sqrt(1 - u * u - v * v)])
    t = np.floor((1 + u) * 4).astype(int) + 8 * np.floor((1 + v) * 4).astype(int)
    x = rng.normal(size=(len(t), 106))
    x[:, :100] = 0
    x[:, :3] = np.column_stack([np.ones(len(t)), u, -v])
    x[:, 3:10] = rng.normal(size=(len(t), 7))
    x[:, -4] = 1
    # Only the west has an incremental signal in the first chroma direction.
    y = 0.02 * x[:, -2:]
    y[:, 0] += np.where(u < 0, 0.008 * x[:, -6], 0.0)
    c = y + np.array([-1.0, 1.0])[:, None, None] * 0.0015 * x[:, 3:5]
    return c, x, np.ones(len(x)), t, n


def test_location_direction_and_permutation():
    c, x, w, t, n = fixture()
    np.testing.assert_allclose(regional._directions(x), n, atol=1e-12)
    d = {}
    m = regional.fit(c, x, w, t, d, n)
    assert 0 < d["active_regions"] < d["regions"]
    shift = m.common(x)
    a, b = (
        np.linalg.norm(shift[n[:, 0] < -0.35], axis=1).mean(),
        np.linalg.norm(shift[n[:, 0] > 0.35], axis=1).mean(),
    )
    assert a > 2 * b and a > 1e-6
    assert np.mean(abs(shift[:, 0])) > np.mean(abs(shift[:, 1]))
    assert np.linalg.norm(shift, axis=1).max() <= regional.LIMIT + 1e-12
    np.testing.assert_allclose(m.predict(x).mean(0), shift, atol=1e-12)
    r = np.array([[0.8, 0.6], [-0.6, 0.8]])
    y = np.einsum("dmi,ij->dmj", c[::-1], r)
    other = regional.fit(y, x, w, t, {}, n)
    np.testing.assert_allclose(
        other.predict(x), np.einsum("dmi,ij->dmj", m.predict(x)[::-1], r), atol=1e-11
    )


def test_axis_requires_every_date_and_total_benefit():
    before = np.tile(np.eye(2), (2, 3, 1, 1))
    after = before.copy()
    after[:, :, 0, 0] = 0.6
    after[1, 1, 0, 0] = 1.1
    after[0, 2, 1, 1] = 1.5
    f = regional._filters(before, after, np.ones(3))
    assert f[0, 0, 0] > 0
    assert not f[0, 1].any() and not f[1:].any()
    assert not regional._filters(before, after, np.zeros(3)).any()


def test_block_uncertainty_shrinks_shared_only():
    c, x, w, t, n = fixture()
    m = regional.fit(c, x, w, t, {}, n)
    uncertain = replace(m, deleted=20 * m.deleted)
    assert np.linalg.norm(uncertain.common(x)) < np.linalg.norm(m.common(x))
    np.testing.assert_allclose(
        np.diff(m.predict(x), axis=0), np.diff(uncertain.predict(x), axis=0), atol=1e-14
    )
    assert not m.predict(x * 0).any()


@pytest.mark.parametrize("case", ["uncovered", "sparse", "constant"])
def test_no_evidence_gives_zero_shared(case):
    c, x, w, t, n = fixture()
    if case == "uncovered":
        x[:, -4] = 0
    if case == "sparse":
        x[200:, -4] = 0
    if case == "constant":
        x[:, -6:-4] = 0
    m = regional.fit(c, x, w, t, {}, n)
    assert not m.common(x).any()


def test_excluded_samples_cannot_affect_direction_or_strength():
    c, x, w, t, n = fixture()
    w[::4] = 0
    a, b = {}, {}
    m = regional.fit(c, x, w, t, a, n)
    c[:, ::4] = np.nan
    x[::4] = np.nan
    n[::4] = np.nan
    other = regional.fit(c, x, w, t, b, n)
    assert a == b
    np.testing.assert_array_equal(m.predict(x[w > 0]), other.predict(x[w > 0]))


def test_vector_refit_protects_at_risk_edges():
    c, x, w, t, n = fixture()
    i, j, r = contrast._near(c)
    length = np.linalg.norm(c[:, i] - c[:, j], axis=-1)

    def stress(guard):
        m = contrast.fit(c, x, w, t, {}, n, protect_short=guard)
        delta = m.predict(x)
        return (np.linalg.norm(delta[:, i] - delta[:, j], axis=-1) / length)[(r > 0.16) & (r <= 1)]

    u = stress(False)
    assert np.any(u > 0.02)
    assert np.linalg.norm(stress(True)[u > 0.02]) < np.linalg.norm(u[u > 0.02])
