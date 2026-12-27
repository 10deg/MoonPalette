"""Paired component responses must generalize without the target pixels."""

from dataclasses import replace

import numpy as np
from test_coverage import fixture

from moonpalette import modes, relief


def populations():
    c, x, w, t, n = fixture()
    # Nearby sites share geography but the two populations respond oppositely.
    label = np.where(np.arange(len(x)) % 2, 1.0, -1.0)
    x[:, 3] = -1
    x[:, 8] = label * 0.8
    x[:, 9] = label * 0.5
    intrinsic = label[:, None] * [0.008, 0.006]
    drift = label[:, None] * [-0.0003, 0.0007]
    c = intrinsic + np.array([-1.0, 0.25, 0.75])[:, None, None] * drift
    return c, x, w, t, n


def test_independent_component_response_survives_and_reduces_error():
    c, x, w, t, n = populations()
    keep = np.arange(len(x)) % 5 != 0
    bank = modes._bank(c[:, keep], x[keep], w[keep])
    parts, coverage = modes._predict(x[~keep], bank, np.ones((2, 2)) * 0.2)
    assert coverage[:, 1].mean() > 0.25
    residual = c[:, ~keep] - c[:, ~keep].mean(0) + parts[0]
    assert np.linalg.norm(residual + parts[1]) < np.linalg.norm(residual) * 0.95
    again, _ = modes._predict(
        x[~keep], modes._bank(c[::-1, keep], x[keep], w[keep]), np.ones((2, 2)) * 0.2
    )
    np.testing.assert_allclose(again[:, ::-1], parts, atol=1e-13)
    np.testing.assert_allclose(parts.mean(1), 0, atol=1e-14)


def test_no_evidence_no_extra_mode():
    c, x, w, t, n = populations()
    for y, z, mass in ((c, x, w * 0), (c * 0, x, w), (c, x.copy(), w)):
        z = z.copy()
        if y is c and mass is w:
            z[:, 8:10] = 0
        bank = modes._bank(y, z, mass)
        parts, coverage = modes._predict(z, bank, np.ones((2, 2)))
        np.testing.assert_allclose(parts[1], 0, atol=1e-12)
        for q in (z[:0], z * 0):
            parts, support = modes._predict(q, bank, np.ones((2, 2)))
            assert not parts.any() and not support.any()
    assert not modes._gain(c, x, w, t * 0, n)[0].any()


def test_held_sites_and_controls():
    c, x, w, t, n = fixture()
    w[:45] = 0
    report = {}
    model = modes.fit(c, x, w, t, report, n)
    query = x[:45].copy()
    c[:, :45] = np.nan
    x[:45] = np.nan
    n[:45] = np.nan
    other = modes.fit(c, x, w, t, {}, n)
    np.testing.assert_array_equal(model.scores, other.scores)
    np.testing.assert_array_equal(model.predict(query), other.predict(query))
    assert np.all((model.response_gain >= 0) & (model.response_gain <= 0.3))
    assert (model.response_gain[1] <= model.response_gain[0]).all()
    assert (
        report["mixture_geo_after"] + report["mixture_color_after"]
        <= report["mixture_geo_before"] + report["mixture_color_before"] + 1e-12
    )
    for control in ("both", "offset", "tied", "free"):
        step = replace(model, control=control).evaluate(query)[0]
        assert np.linalg.norm(step, axis=2).max() <= relief.LIMIT + 1e-14
        np.testing.assert_allclose(step.mean(0), 0, atol=1e-14)
