"""Spatial validation, graph constraint and leakage regressions."""

from dataclasses import replace

import numpy as np
from test_coverage import fixture

from moonpalette import components, neighbors, relief


def test_independent_signal_needs_diverse_predictive_blocks():
    n = np.tile([0.0, 0.0, 1.0], (64, 1))
    q = np.array([[0.0, 0.0, 1.0], [1.0, 0.0, 0.0]])
    mass = np.tile(np.eye(4), (16, 1))

    def quality(g):
        return neighbors._quality(q, np.column_stack([n, mass, mass * g]))

    assert quality(0.5)[0, -1] == 1
    assert not quality(0.5)[1].any()
    assert not quality(-1)[:, -1].any()
    assert not quality([1, -1, -1, 1])[:, -1].any()
    one_block = np.tile(np.r_[n[0], mass[0], mass[0]], (128, 1))
    assert not neighbors._quality(q, one_block)[:, -1].any()
    assert not neighbors._quality(q, one_block[:0]).any()


def test_graph_penalizes_both_components_and_preserves_translation():
    phi = np.radians([0.0, 2.0, 20.0, 22.0])
    normals = np.column_stack([np.sin(phi), np.zeros(4), np.cos(phi)])
    c = np.zeros((2, 4, 2))
    c[:, 1, 0] = 0.0001
    c[:, 3, 0] = 0.05
    for axis in [0, 1]:
        z = np.zeros_like(c)
        z[0, :, axis] = np.array([1, -1, 1, -1]) * 0.0001
        z[1] = -z[0]
        gain, n, before, after = neighbors._brake(c, z, normals)
        assert n == 2 and after < before and 0 < gain[0] < gain[2] < 1
        gain, n, before, after = neighbors._brake(c, z[:, [0] * 4], normals)
        np.testing.assert_allclose(gain, 1.0)
        assert before == after == 0


def test_spatial_can_act_without_material_and_respects_budget():
    c, x, w, t, n = fixture()
    orig = neighbors.fit(c, x, w, t, {}, n)
    assert orig is not None
    q = x[:1].copy()
    q[0, 1:3] = 0
    q[0, 102] = 0
    mass = np.tile(np.eye(4), (16, 1))
    normals = np.tile([0.0, 0.0, 1.0], (64, 1))
    proof = np.column_stack([normals, mass, mass])
    residuals = np.tile([1.0, 0.0, 0.005, 0.0, 0.0, 0.0, -0.005], (64, 1))
    model = replace(
        orig,
        library=orig.library[:0],
        field=np.column_stack([normals, residuals]),
        evidence=proof,
        graph=None,
    )
    _, info, mat, _, change = model.evaluate(q)
    assert not mat.any() and info[0, 10] > 0.9
    assert 0 < np.linalg.norm(change, axis=-1).max() <= neighbors.LIMIT + 1e-12
    np.testing.assert_allclose(change.sum(0), 0, atol=1e-15)
    assert not replace(model, evidence=proof[:0]).evaluate(q)[-1].any()
    assert not model.predict(q * 0).any()


def test_training_masks_date_permutation_and_energy():
    c, x, w, t, n = fixture()
    w[::5] = 0
    a, b = {}, {}
    m = neighbors.fit(c, x, w, t, a, n)
    assert a["neighbor_after"] <= a["neighbor_before"] + 1e-12
    pred = m.predict(x)
    prev = components.fit(c, x, w, t, {}, n)
    np.testing.assert_allclose(pred.mean(0), prev.common(x), atol=1e-12)
    assert np.linalg.norm(pred - m.common(x), axis=2).max() <= relief.LIMIT + 1e-12
    alt = neighbors.fit(c[::-1], x, w, t, {}, n)
    np.testing.assert_allclose(alt.predict(x), pred[::-1], atol=1e-9)
    c[:, w == 0] = x[w == 0] = n[w == 0] = np.nan
    other = neighbors.fit(c, x, w, t, b, n)
    assert a == b
    for key in ("evidence", "graph", "library", "field"):
        np.testing.assert_array_equal(getattr(m, key), getattr(other, key))
    assert neighbors.fit(c, x, 0 * w, t, {}, n) is None
