"""Spatial model selection, orientation and strip-rendering regression tests."""

from dataclasses import replace

import numpy as np
import pytest

from moonpalette.analysis import local_level
from moonpalette.core import Processor, Settings
from moonpalette.matching import (
    _apply,
    _contrast,
    _gradient_trial,
    _guarded_fit,
    _select,
    disc_basis,
    regress,
)


def grid():
    y, x = np.mgrid[0:64, 0:64].reshape(2, -1)
    pts = np.column_stack([x, y])
    field = disc_basis(pts, (64, 64), [])
    tiles = x // 8 + 8 * (y // 8)
    folds = (x // 8) % 2 + 2 * ((y // 8) % 2)
    rng = np.random.default_rng(12)
    source = rng.normal(0, 0.03, (len(x), 2))
    return source, field, folds, tiles


def test_no_local_patch_can_drive_whole_disc():
    x, basis, folds, tiles = grid()
    y = x.copy()
    y[tiles == 27] += [0.1, -0.1]
    _, _, (_, _, coeff), weight = _select(x, y, np.eye(2), basis, folds, tiles, [5, 9])
    assert weight == 0 and len(coeff) == 2


@pytest.mark.parametrize("n", [5, 9, 10])
def test_prefer_lowest_adequate_order(n):
    x, basis, folds, tiles = grid()
    basis = np.column_stack([basis, np.cos(11 * basis[:, 0])])
    y = x + 0.03 * basis[:, n - 1, None] * [1.0, -1.0]
    before, after, (_, _, coeff), weight = _select(x, y, np.eye(2), basis, folds, tiles, [5, 9, 10])
    assert weight > 0 and len(coeff) == 2 + n
    assert after < 0.25 * before


def test_rotation_invariant_ridge():
    x, basis, _, _ = grid()
    y = x + 0.03 * basis[:, 6, None] * [0.5, 1]

    def predict(angle):
        a, b = np.cos(angle), np.sin(angle)
        xy = np.einsum("ni,ij->nj", basis[:, :2], np.array([[a, b], [-b, a]]))
        design = disc_basis((xy + 1) * 32 - 0.5, (64, 64), [])
        u, v, coeff = regress(x, y, np.eye(2), design)
        return np.einsum("ni,ij->nj", np.column_stack([x - u, design]), coeff) + v

    np.testing.assert_allclose(predict(0), predict(0.61), atol=1e-10)


@pytest.mark.parametrize("width", [10, 12])
def test_field_matches_pixel_formula_across_strips(width):
    h, w = 365, 655
    y, x = np.mgrid[:h, :w]
    im = np.zeros((h, w, 3), "f")
    mask = (x - 325) ** 2 + (y - 182) ** 2 < 165**2
    im[mask] = 0.1 + 0.2 * x[mask, None] / w + 0.08 * np.sin(y[mask, None] * 0.15)
    p = Processor(im)
    cfg = Settings(encoding="linear", use_anchor=False, auto_align=False, remove_sky=False)
    f = p.prepare(cfg)
    coeff = np.random.default_rng(0).normal(0, 0.015, (width, 2))
    geometry = [-0.01, 0, 0.5, 0.9]
    p.model.update(
        center=[0, 0],
        target=[0, 0],
        matrix=np.eye(2).tolist(),
        field=coeff.tolist(),
        field_geometry=geometry,
    )
    full = p.render(cfg, strip=h)
    assert np.max(abs(full.astype(int) - p.render(cfg, strip=65))) <= 1
    interior = mask & (im[:, :, 0] > 0.1) & ((x - 325) ** 2 + (y - 182) ** 2 < 145**2)
    basis = disc_basis(np.c_[x[interior], y[interior]], (h, w), geometry)
    level = local_level(im, f.peak, w)[interior]
    design = np.column_stack([basis, level, level[:, None] * basis[:, :2]])
    expected = np.einsum("ni,ij->nj", design[:, :width], coeff)
    rgb = full[interior].astype(float)
    np.testing.assert_allclose(np.log(rgb[:, [0, 2]] / rgb[:, 1:2]), expected, atol=0.00018)
    assert p.report(replace(cfg, spatial=False))["field"] == []


def test_gradient_modes_cache_keys():
    assert len({Settings(gradient=k).analysis_key for k in ["auto", "full", "off"]}) == 3
    with pytest.raises(ValueError):
        Settings(gradient="unknown")


def test_exposure_interaction_recovery():
    x, basis, folds, tiles = grid()
    level = np.cos(basis[:, 0] * 15) * np.sin(basis[:, 1] * 11)
    field = np.column_stack([basis, level])
    y = x + 0.06 * basis[:, 0:1] + 0.014 * level[:, None] + 0.038 * basis[:, :2] * level[:, None]
    _, _, model, weight = _select(x, y, np.eye(2), field, folds, tiles, [5, 9, 10])
    assert weight > 0
    advanced, report = _gradient_trial(x, y, np.eye(2), field, folds, tiles, model, weight, "auto")
    assert report["accepted"] and report["fraction"] == 1
    assert report["selected_cv"] < 0.4 * report["median_before"]
    assert len(advanced[2]) == 14


def test_no_gradient_on_constant_response():
    x, basis, folds, tiles = grid()
    level = np.cos(basis[:, 0] * 15) * np.sin(basis[:, 1] * 11)
    field = np.column_stack([basis, level])
    y = x + 0.04 * basis[:, 0:1] + 0.014 * level[:, None]
    _, _, model, weight = _select(x, y, np.eye(2), field, folds, tiles, [5, 9, 10])
    _, report = _gradient_trial(x, y, np.eye(2), field, folds, tiles, model, weight, "full")
    assert not report["accepted"]


def test_contrast_gain_cannot_desaturate():
    x, basis, _, _ = grid()
    field = np.column_stack([basis, np.sin(basis[:, 0] * 10), basis[:, :2]])
    original = regress(x, x, np.eye(2), field[:, :0])
    for factor in [0.98, 1.07]:
        trial, gain = _guarded_fit(x, x * factor, np.eye(2), field, np.ones(len(x)), original)
        assert 1 <= gain < 1.04
        dark = field[:, 9] <= np.median(field[:, 9])
        assert _contrast(_apply(x[dark], field[dark], trial)) >= _contrast(x[dark]) - 1e-8
