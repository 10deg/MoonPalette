"""Mixture reconstruction and training-only evidence regressions."""

from dataclasses import replace

import numpy as np
from test_coverage import fixture

from moonpalette import hybrid, mixture, relief


def test_terrain_design_matches_mixture_with_taper():
    ctx = object.__new__(hybrid.Context)
    ctx.sun = np.array([[1.0, 0.0, 0.0], [0.99, 0.1, 0.0]])
    ctx.poses = [{"geometry": (2.0, 4.0, 0.5)}, {"geometry": (-3.0, 0.0, 0.52)}]
    lon = np.array([14.0, -7.0, -70.0, 0.0, -20.0, 87.0])
    lat = np.array([-12.0, 65.0, 3.0, -3.0, 69.0, 40.0])
    full = mixture.Context.basis(ctx, lon, lat)
    np.testing.assert_allclose(hybrid._design(ctx.basis(lon, lat)), full, atol=1e-13)
    assert full.shape == (6, len(mixture.TERMS))


def test_weak_or_missing_evidence_preserves_dual_graph():
    x = np.zeros((2, 106))
    x[:, 0] = 1
    block = np.tile(np.eye(4), (20, 1))

    def weight(values):
        return hybrid._share(
            x, np.column_stack([np.zeros((len(block), 6)), block, block * values])
        )[:, -1]

    assert not hybrid._share(x, np.empty((0, 14)))[:, -1].any()
    assert not weight(-0.5).any()
    assert not weight([1, -1, -1, 1]).any()
    assert ((weight(0.4) > 0) & (weight(0.4) <= hybrid.MAX_SHARE)).all()


def test_hybrid_excludes_masks_and_preserves_date_mean():
    c, x, w, t, n = fixture()
    w[:45] = 0
    trial = dict(passed=True)
    a = hybrid.fit(c, x, w, t, trial, n)
    c[0, :45, 0] += 1
    b = hybrid.fit(c, x, w, t, {}, n)
    np.testing.assert_array_equal(a.scores, b.scores)
    np.testing.assert_array_equal(a.predict(x[:45]), b.predict(x[:45]))
    assert 0 <= trial["mixture_mean"] <= trial["mixture_proposed"] <= hybrid.MAX_SHARE
    assert (
        trial["mixture_geo_after"] + trial["mixture_color_after"]
        <= trial["mixture_geo_before"] + trial["mixture_color_before"] + 1e-12
    )
    for mode in ("both", "free", "geo", "color", "constant"):
        change, info, *_ = replace(a, control=mode).evaluate(x)
        np.testing.assert_allclose(change.mean(0), 0, atol=1e-14)
        assert np.linalg.norm(change, axis=-1).max() <= relief.LIMIT + 1e-14
        assert ((info[:, 20] >= 0) & (info[:, 20] <= hybrid.MAX_SHARE)).all()
