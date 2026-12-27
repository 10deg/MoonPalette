"""Separate out-of-block utility for log R/G and log B/G."""

from dataclasses import dataclass

import numpy as np

from . import contrast, coverage, material, regional, relief

Context = material.Context
TERMS = material.TERMS
RIDGE = material.RIDGE
FLOOR = 0.05


def confidence(mean, error):
    # Keep only positive evidence. Between-group variation shrinks a small
    # gain gradually, without the discontinuous decision at one standard error.
    gain = np.maximum(mean, 0)
    return gain / (gain + error + FLOOR)


def _bound(delta):
    # Axis-wise mixing of two bounded vectors can still exceed the vector
    # budget. Apply the same factor to all dates to preserve their zero sum.
    length = np.linalg.norm(delta, axis=2).max(0)
    return delta * (relief.LIMIT / np.maximum(length, relief.LIMIT))[:, None]


@dataclass
class Model(material.Model):
    baseline: np.ndarray
    library: np.ndarray
    pooled: bool = False
    hard: bool = False

    def trust(self, x):
        support, mean, error = coverage._moments(coverage.features(x), self.library)
        # First column is the historical joint utility, retained for diagnostics.
        cols = [0, 0] if self.pooled else [1, 2]
        mu, se = mean[:, cols], error[:, cols]
        score = np.clip((mu - se) / 0.25, 0, 1) if self.hard else confidence(mu, se)
        available = np.clip((x[:, 102] - 0.7) / 0.28, 0, 1) * support[:, 3]
        return np.column_stack([support, score, score * available[:, None], mean, error])

    def predict(self, x):
        base = contrast.Model(self.baseline).predict(x[:, : len(regional.TERMS)])
        proposal = contrast.Model(self.coefficients).predict(material.design(x))
        weights = self.trust(x)[:, 6:8]
        return _bound(base + weights * (proposal - base)) + self.common(x)


def fit(colors, basis, confidence, tiles, report, normals):
    use = confidence > 0
    c, x, w, t, n = colors[:, use], basis[use], confidence[use], tiles[use], normals[use]
    base, extra = coverage._fit_pair(c, x, w, t, n, report)
    if base is None or extra is None:
        return None
    common = regional.shared_model(material.Model, extra, c, x, w, t, report, n)
    model = Model(
        **vars(common),
        baseline=base.coefficients,
        library=coverage._library(c, x, w, t, n, by_axis=True),
    )
    z = model.trust(x)
    report.update(
        training_library=len(model.library),
        coverage_mean=float(z[:, 3].mean()),
        rg_weight=float(z[:, 6].mean()),
        bg_weight=float(z[:, 7].mean()),
        opposed_fraction=float(np.mean(z[:, 9] * z[:, 10] < 0)),
        active_fraction=float(np.mean(z[:, 6:8].max(1) > 0)),
        blocks=coverage.BLOCKS,
        feature_scales=list(coverage.SCALES),
        utility_floor=FLOOR,
    )
    return model
