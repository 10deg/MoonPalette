"""New differential terms must not move the shared mean or read holdout colours."""

import numpy as np
import pytest

from moonpalette import material, regional, relief


def sample():
    rng = np.random.default_rng(2001)
    u, v = np.mgrid[-16:16, -16:16].reshape(2, -1) * 0.034
    normals = np.column_stack([u, v, np.sqrt(1 - u * u - v * v)])
    tiles = np.floor(4 * (1 + u)).astype(int) + 8 * np.floor(4 * (1 + v)).astype(int)
    x = np.zeros((len(u), 106))
    x[:, :3] = np.column_stack([np.ones(len(u)), u, -v])
    x[:, 3:10] = rng.normal(size=(len(u), 7))
    x[:, 100:102] = rng.normal(size=(len(u), 2))
    x[:, 102] = 1
    x[:, 103:106] = x[:, [3, 8, 9]]
    x[:, 105] = x[:, 9] = x[:, 100]
    y = 0.002 * x[:, 104:106]
    diff = np.column_stack([0.001 * x[:, 3], 0.006 * x[:, 100] * np.clip(x[:, 6], -1, 1)])
    colors = y + np.array([-1.0, 0.2, 0.8])[:, None, None] * diff
    return colors, x, np.ones(len(x)), tiles, normals


def test_interactions_predict_response_on_unseen_sites():
    c, x, w, t, n = sample()
    w[::4] = 0
    report = {}
    model = material.fit(c, x, w, t, report, n)
    simple = material.fit(c, x, w, t, {}, n, interactions=False)
    assert len(material.TERMS) == len(model.coefficients)
    assert 0 < report["rank_weight"] <= 0.35
    assert report["rank_pairs"] >= 24

    def loss(m):
        z = c[:, w == 0] + m.predict(x[w == 0])
        return z[:, :, 1].var(0).mean()

    assert loss(model) < loss(simple)
    z = model.predict(x)
    np.testing.assert_allclose(z.mean(0), model.common(x), atol=1e-13)
    assert np.linalg.norm(z - z.mean(0), axis=-1).max() <= relief.LIMIT + 1e-12
    assert not model.predict(0 * x).any()
    c[:, ::4] = np.nan
    x[::4] = np.nan
    n[::4] = np.nan
    swapped = material.fit(c[::-1], x, w, t, {}, n)
    np.testing.assert_allclose(z[::-1, w > 0], swapped.predict(x[w > 0]), atol=1e-12)


@pytest.mark.parametrize("case", ["missing", "conflict", "same_order"])
def test_no_ordering_without_evidence(case):
    c, x, w, t, n = sample()
    if case == "missing":
        x[:, 100:] = 0
        assert not material.design(x)[:, 100:].any()
    if case == "conflict":
        x[:, 105] *= -1
    if case == "same_order":
        c[:] = c.mean(0)
    info = {}
    m = material.fit(c, x, w, t, info, n)
    assert info["rank_pairs"] == info["rank_weight"] == 0
    np.testing.assert_array_equal(
        m.predict(x), material.fit(c, x, w, t, {}, n, strength=0).predict(x)
    )


def test_disabled_changes_reproduce_regional():
    c, x, w, t, n = sample()
    m = material.fit(c, x, w, t, {}, n, strength=0, short_weight=2.0, interactions=False)
    prev = regional.fit(c, x, w, t, {}, n)
    np.testing.assert_allclose(m.predict(x), prev.predict(x), atol=1e-12)
