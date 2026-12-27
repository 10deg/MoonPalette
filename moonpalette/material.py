"""Spectral response interactions and local B/G ordering on training sites only."""

import numpy as np

from . import contrast, regional

Context = regional.Context
RIDGE = regional.RIDGE
_MODIFIERS = (1, 2, 3, 6, 7, 9)
TERMS = regional.TERMS + tuple(
    f"{band}_x_{name}"
    for band in regional.TERMS[-2:]
    for name in ("east", "north", "albedo", "roughness", "contrast", "lroc_bg")
)


def design(x):
    # A smooth varying slope for each band ratio, not a material label.
    # Both ratios already carry the coverage and incidence taper. Avoid
    # multiplying it twice, or extrapolating large outlier interactions.
    t = x[:, :100].reshape(len(x), 10, 10).sum(1)
    z = t[:, _MODIFIERS] / np.maximum(t[:, :1], 1e-9)
    terms = x[:, 100:102, None] * np.clip(z[:, None], -1.5, 1.5)
    return np.column_stack(
        [x[:, :102], 0.5 * terms.reshape(len(x), len(TERMS) - len(regional.TERMS))]
    )


class Model(regional.Model):
    def predict(self, x):
        return contrast.Model(self.coefficients).predict(design(x)) + self.common(x)


def _order(basis, strength):
    def apply(keep, x, c, a, b, h, lhs, right, report):
        # Only compare well-covered neighbouring sites. A 415/750 slope
        # alone is insufficient to infer how a camera orders B/G.
        uv, support, bg = basis[keep][:, [100, 102, 105]].T
        du, db = uv[a] - uv[b], bg[a] - bg[b]
        v = c[:, a, 1] - c[:, b, 1]
        flip = (v.min(0) < 0) & (v.max(0) > 0)
        ok = flip & (support[a] > 0.98) & (support[b] > 0.98) & (du * db > 0)
        report.update(crossings=int(flip.sum()), rank_pairs=int(ok.sum()), rank_weight=0.0)
        if ok.sum() < 24 or not strength:
            return
        # One-sided loss for inverted orders only. The nearest satisfying
        # value is zero. Centre over dates to retain a zero-sum update.
        wrong = v[:, ok] * np.sign(du[ok]) < 0
        step = -v[:, ok] * wrong
        step -= step.mean(0)
        evidence = np.minimum(np.abs(du[ok]), np.abs(db[ok]))
        w = h[ok] * np.minimum(1.0, evidence / 0.2)
        w *= np.minimum(1.0, 0.004 / np.maximum(np.abs(step).max(0), 1e-10))
        amount = strength * min(1.0, w.sum() / (0.05 * h.sum()))
        if amount <= 0:
            return
        m, y = contrast._normal(x[a[ok]] - x[b[ok]], step.T, w)
        lhs[1::2, 1::2] += amount * m
        right[1::2] += amount * y
        report.update(rank_weight=float(amount))

    return apply


def fit(
    colors,
    basis,
    confidence,
    tiles,
    report,
    normals,
    *,
    strength=0.35,
    short_weight=0.8,
    interactions=True,
):
    x = design(basis)
    if not interactions:
        x[:, 102:] = 0
    diff = contrast.fit(
        colors,
        x,
        confidence,
        tiles,
        report,
        normals,
        ridge=RIDGE,
        radial=1.5,
        protect_short=True,
        short_weight=short_weight,
        order=_order(basis, strength),
    )
    if diff is None:
        return None
    report.update(short_weight=short_weight)
    return regional.shared_model(Model, diff, colors, basis, confidence, tiles, report, normals)
