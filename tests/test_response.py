"""The response predictor learns only on paired training sites."""

from dataclasses import replace

import numpy as np
from test_coverage import fixture

from moonpalette import relief, response


def test_cross_axis_transfer_and_empty_support():
    c, x, w, t, n = fixture()
    # A blue-template signal drives a red date shift, even with constant average red.
    x[:, 3] = -1
    y = x[:, 9]
    chroma = np.column_stack([np.zeros(len(x)), 0.01 * y])
    drift = np.column_stack([0.001 * y, np.zeros(len(x))])
    c = chroma + np.array([-1, 1])[:, None, None] * drift
    bank = response._bank(c, x, w)
    pred, support = response._predict(x, bank, [0.25, 0])
    offset = response._predict(x, bank, [0.25, 0], True)[0]
    assert np.mean(support) > 0.5
    assert np.corrcoef(y, pred[0, :, 0] - offset[0, :, 0])[0, 1] > 0.85
    assert np.max(abs(pred[:, :, 1])) < 1e-14
    for masked in (x * 0, x[:0]):
        p, s = response._predict(masked, bank, [1, 1])
        assert not p.any() and not s.any()
    p, s = response._predict(x, response._bank(c, x, w * 0), [1, 1])
    assert not p.any() and not s.any()
    assert not response._predict(x, bank, [0, 1])[0].any()


def test_response_exclusion_reordering_and_bounds():
    c, x, w, t, n = fixture()
    w[:45] = 0
    d = {}
    model = response.fit(c, x, w, t, d, n)
    c[:, :45] = np.nan
    other = response.fit(c, x, w, t, {}, n)
    np.testing.assert_array_equal(model.predict(x[:45]), other.predict(x[:45]))
    np.testing.assert_array_equal(model.scores, other.scores)
    assert np.all((model.response_gain >= 0) & (model.response_gain <= 0.35))
    for mode in ("both", "tied", "offset", "free"):
        pred = replace(model, control=mode).evaluate(x)[0]
        assert np.linalg.norm(pred, axis=2).max() <= relief.LIMIT + 1e-14
        np.testing.assert_allclose(pred.mean(0), 0, atol=1e-14)
    assert (
        d["mixture_geo_after"] + d["mixture_color_after"]
        <= d["mixture_geo_before"] + d["mixture_color_before"] + 1e-12
    )
    use = w > 0
    a, b = [
        response._predict(x, response._bank(y[:, use], x[use], w[use]), [0.2, 0.3])[0]
        for y in (c, c[::-1])
    ]
    np.testing.assert_allclose(a, b[::-1], atol=1e-14)
    assert np.linalg.norm(a, axis=2).max() <= response.LIMIT + 1e-14
    assert not response._gain(c[:, use], x[use], w[use], t[use] * 0, n[use])[0].any()
