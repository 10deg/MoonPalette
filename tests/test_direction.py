import cv2
import numpy as np
import pytest

from moonpalette import direction
from moonpalette.joint import _edge_fit, _edge_predict, _edge_validation, _scatter


def test_disagreement_uses_direction_and_handles_collapse():
    v = np.array([[[1.0, 0.0]], [[0.0, 4.0]]])
    assert direction.disagreement(v) == pytest.approx(2**0.5)
    v[1] = [-0.1, 0]
    assert direction.disagreement(v) == pytest.approx(2)
    v[1] = [0.1, 0]
    assert direction.disagreement(v) == pytest.approx(0)
    v[1] = [0, 0]
    assert direction.disagreement(v) == pytest.approx(2)


def test_edge_map_matches_strip_rendering_and_bounds():
    rng = np.random.default_rng(901)
    level = cv2.GaussianBlur(rng.normal(size=(137, 200)).astype("f"), (0, 0), 2)
    coeff = rng.normal(0, 0.03, (8, 2))
    x = np.linspace(-1, 1, 200, dtype="f")
    y = np.linspace(-0.6, 0.6, 137, dtype="f")
    field = direction.basis(x, y[:, None], *direction.derivatives(level, 720))
    expected = direction.apply_delta(np.einsum("hwk,kc->hwc", field, coeff))
    actual = direction.render(level, 720, x, y, coeff)
    np.testing.assert_allclose(actual, expected, atol=2e-8)
    assert np.max(abs(actual)) <= 0.012 + 1e-9
    crop = direction.render(level[23:80], 720, x, y[23:80], coeff)
    np.testing.assert_allclose(actual[24:79], crop[1:-1], atol=2e-8)


def test_spatially_varying_channel_error_recovery():
    rng = np.random.default_rng(10)
    cells = np.repeat(np.arange(48), 32)
    xy = rng.uniform(-0.6, 0.6, (48, 2))[cells]
    level = rng.uniform(-0.6, 0.6, len(cells))
    design = np.stack([np.column_stack([xy, level])] * 3)
    fields = direction.basis(
        *design[:, :, :2].transpose(2, 0, 1), *rng.normal(0, 0.1, (3, 3, len(cells)))
    )
    intrinsic = rng.normal(0, 0.04, (48, 2))[cells]
    error = fields[:, :, 1:3] * [0.024, -0.02] + fields[:, :, 4:6] * [0.01, -0.01]
    colors = intrinsic + error
    coeff = _edge_fit(colors, design, fields, cells)
    corrected = _edge_predict(colors, fields, coeff)
    assert np.median(_scatter(corrected)) < 0.7 * np.median(_scatter(colors))
    np.testing.assert_allclose(
        _edge_fit(colors[::-1], design[::-1], fields[::-1], cells), coeff[::-1], atol=1e-9
    )
    assert _edge_fit(colors, design, fields, cells * 0) is None
    assert not _edge_validation(colors, colors * 0.8, design, cells)["passed"]
    assert not _edge_validation(colors, colors, design, cells)["passed"]
    assert not _edge_validation(colors, corrected, design, cells * 0)["passed"]
