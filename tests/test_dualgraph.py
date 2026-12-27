"""Regression tests for the spatial gain and the two independent edge families."""

import numpy as np
from test_coverage import fixture

from moonpalette import dualgraph, neighbors


def test_chroma_pairs_include_remote_colours_and_are_date_invariant():
    c = np.zeros((2, 6, 2))
    c[0, :, 0] = [0, 1, 3, 9, 6, 0.7]
    c[1, :, 0] = [0, 1, 3, 9, 6, 8.5]
    pairs = dualgraph._chromatic(c)
    np.testing.assert_array_equal(pairs, dualgraph._chromatic(c[::-1]))
    p = {tuple(sorted(e)) for e in pairs.T}
    assert len(p) == pairs.shape[1]
    assert (0, 5) in p and (3, 5) in p
    assert dualgraph._chromatic(c * 0).shape == (2, 0)


def test_joint_solver_respects_both_axes_support_and_edge_cost():
    colors = np.array([[[0.0, 0.0], [0.001, 0.0], [0.0, 0.001]]] * 2)
    fixed = np.zeros_like(colors)
    proposal = np.zeros_like(colors)
    proposal[0, 0] = [0.0001, 0.0001]
    proposal[1] = -proposal[0]
    args = [dualgraph._penalty(colors, fixed, proposal, np.array([[0], [i]])) for i in (1, 2)]
    unit = np.ones(3)
    gains = dualgraph._solve(unit, *args)
    assert 0 < gains[0] < dualgraph._solve(unit, args[0])[0] < 1
    assert dualgraph._solve(unit * 2, *args)[0] > gains[0]
    np.testing.assert_array_equal(gains[1:], 1)
    for p in args:
        assert dualgraph._energy(gains, p) < dualgraph._energy(unit, p)
    shifted = proposal[:, [0, 0, 0]]
    term = dualgraph._penalty(colors, fixed, shifted, np.array([[0, 0], [1, 2]]))
    np.testing.assert_allclose(dualgraph._solve(unit, term), unit)
    assert abs(dualgraph._energy(unit, term)) < 1e-12


def test_no_held_colour_leakage_or_date_bias():
    c, x, w, t, n = fixture()
    w[:40] = 0
    a = dualgraph.fit(c, x, w, t, dict(passed=True), n)
    changed = c.copy()
    changed[:, :40] += 0.5
    b = dualgraph.fit(changed, x, w, t, {}, n)
    assert a.gains.shape[1] == 8
    np.testing.assert_array_equal(a.gains[:, :5], b.gains)
    np.testing.assert_array_equal(a.predict(x[:40]), b.predict(x[:40]))
    _, info, _, _, step = a.evaluate(x[:40])
    assert ((info[:, 11] >= 0) & (info[:, 11] <= 1)).all()
    np.testing.assert_allclose(step.sum(0), 0, atol=1e-14)
    assert info[:, 12].max() <= neighbors.LIMIT
