"""Agreement uses geographic training residuals and preserves differential symmetry."""

from dataclasses import replace

import numpy as np
from test_coverage import fixture

from moonpalette import components, relief, vector


def test_two_dimensional_alignment_and_unsigned_control():
    a = np.array([[1, 0], [1, 0], [1, 0], [1, 0], [0, 0]], float)
    b = np.array([[2, 0], [-1, 0], [0, 1], [1, 1], [1, 0]], float)
    x = np.stack([a, -a]) * 0.0001
    y = np.stack([b, -b]) * 0.001
    weight = np.ones(5)
    result, s = vector._merge(x, y, weight, "vector")
    np.testing.assert_allclose(s[:, 0], [1, -1, 0, 2**-0.5, 0])
    assert not result[:, [1, 2, 4]].any()
    assert result[0, 3, 1] > 0 and result[0, 3, 0] > result[0, 3, 1]
    assert not vector._merge(x, y, weight * 0, "vector")[0].any()
    assert vector._merge(x, y, weight, "unsigned")[0][0, 2, 1] > 0
    assert not vector._merge(x, y, weight, "gate")[0][0, 3, 1]
    theta = 0.72
    rot = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    np.testing.assert_allclose(
        vector._merge(x @ rot, y @ rot, weight, "vector")[0], result @ rot, atol=1e-15
    )


def test_local_mass_scatter_and_no_extrapolation():
    query = np.array([[0.0, 0.0, 1.0], [1.0, 0.0, 0.0]])
    h = np.tile([0.0, 0.0, 1.0, 0.5, 0.001, -0.002, -0.001, 0.002], (32, 1))
    step, info = vector._local(query, h)
    np.testing.assert_allclose(info[0, :2], [16 * (1 - np.exp(-4.5)), 32])
    assert info[0, 2] > 0.9
    assert not info[1].any() and not step[:, 1].any()
    assert not vector._local(query, h[:4])[1][:, 2].any()
    assert not vector._local(query, h[:0])[1].any()
    h[::2, 4:] *= -1
    assert vector._local(query, h)[1][0, 2] < 1e-12


def test_zero_sum_and_masked_observations():
    c, x, w, t, n = fixture()
    w[::5] = 0
    a, b = {}, {}
    model = vector.fit(c, x, w, t, a, n)
    assert len(model.field) == np.count_nonzero(w)
    prev = components.fit(c, x, w, t, {}, n)
    out = model.predict(x)
    np.testing.assert_allclose(out.mean(0), prev.common(x), atol=1e-12)
    assert np.linalg.norm(out - prev.common(x), axis=-1).max() <= relief.LIMIT + 1e-12
    assert model.evaluate(x)[1][:, 4].max() > 0
    assert np.max(abs(out - prev.predict(x))) > 1e-8
    rev = vector.fit(c[::-1], x, w, t, {}, n)
    np.testing.assert_allclose(rev.predict(x), out[::-1], atol=1e-9)
    empty = replace(model, field=model.field[:0])
    np.testing.assert_allclose(
        empty.predict(x), replace(prev, library=prev.library[:0]).predict(x), atol=1e-12
    )
    c[:, w == 0] = x[w == 0] = n[w == 0] = np.nan
    other = vector.fit(c, x, w, t, b, n)
    assert a == b
    np.testing.assert_array_equal(model.field, other.field)
    np.testing.assert_array_equal(model.predict(x[w > 0]), other.predict(x[w > 0]))
    assert vector.fit(c, x, 0 * w, t, {}, n) is None
