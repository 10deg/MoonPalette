"""Out-of-block attribution, shrinkage and zero-sum safety."""

from dataclasses import replace

import numpy as np
from test_coverage import fixture

from moonpalette import branches, components, hybrid, relief


def test_order_averaged_gain_is_additive_even_at_cap():
    rng = np.random.default_rng(27)
    residual, base, a, b = rng.normal(0, 0.002, (4, 3, 20, 2))
    gain = branches._marginal(residual, base, a, b)
    np.testing.assert_allclose(gain, branches._marginal(residual, base, b, a)[:, ::-1])
    diff = branches._rms(residual + components._bound(base)) - branches._rms(
        residual + components._bound(base + a + b)
    )
    np.testing.assert_allclose(gain.sum(1), diff, atol=1e-15)
    assert np.max(abs(branches._marginal(residual, base, a, 0 * a)[:, 1])) < 1e-14


def test_separate_signs_and_empty_evidence():
    x = np.zeros((10, 106))
    lib = np.empty((0, 26))
    assert not branches._proposal(x, lib, branches._pool(lib))[:, 7:].any()
    block = np.tile(np.eye(4), (20, 1))
    lib = np.column_stack(
        [np.zeros((80, 6)), block, block * 0.001, block * -0.001, block * 0.002, block * 0.002]
    )
    for flip in [False, True]:
        if flip:
            lib[:, 10:18] *= -1
        w = branches._proposal(x, lib, branches._pool(lib))[:, 7:]
        assert (w[:, int(flip)] > 0).all()
        assert not w[:, int(not flip)].any()
    # One group cannot estimate between-block reliability.
    one = lib[::4]
    assert not branches._proposal(x, one, branches._pool(one))[:, 7:].any()


def test_mixture_decomposition_and_held_colour_exclusion():
    c, x, w, t, n = fixture()
    w[:45] = 0
    detail = {}
    model = branches.fit(c, x, w, t, detail, n)
    c[0, :45, 1] += 8
    other = branches.fit(c, x, w, t, {}, n)
    np.testing.assert_array_equal(model.scores, other.scores)
    np.testing.assert_array_equal(model.predict(x[:45]), other.predict(x[:45]))
    old = branches.dualgraph.Model.evaluate(model, x)[0]
    design = hybrid._design(x)
    a, b, _ = branches._parts(model.terrain, design, old)
    np.testing.assert_allclose(a + b + old, model.terrain.predict(design)[0], atol=1e-14)
    assert (model.pool >= 0).all() and (model.pool <= 1).all()
    for mode in ("both", "free", "local", "shared", "constant", "tied"):
        result, info, *_ = replace(model, control=mode).evaluate(x)
        np.testing.assert_allclose(result.mean(0), 0, atol=1e-14)
        assert np.linalg.norm(result, axis=-1).max() <= relief.LIMIT + 1e-14
        assert ((info[:, 23:25] >= 0) & (info[:, 23:25] <= branches.MAX_SHARE)).all()
    assert (
        detail["mixture_geo_after"] + detail["mixture_color_after"]
        <= detail["mixture_geo_before"] + detail["mixture_color_before"] + 1e-12
    )
