"""Spatially varying residuals for soft terrain classes, with block jackknife shrinkage."""

from dataclasses import dataclass

import cv2
import numpy as np

from . import geometry, relief, surface
from .matching import anchor

RIDGE = 0.05
BLOCKS = 8
CENTERS = (0.21, 0.31, 0.41, 0.51, 0.61)
EXPERT = (
    "offset",
    "east",
    "north",
    "regional",
    "curvature",
    "height",
    "roughness",
    "contrast",
    "rg",
    "bg",
)
TERMS = tuple(
    f"{kind}_{gray:.2f}_{name}"
    for kind in ("smooth", "rough")
    for gray in CENTERS
    for name in EXPERT
) + tuple(
    f"{name}_{modifier}" for name in EXPERT[3:8] for modifier in ("east", "north", "rg", "bg")
)


def membership(gray, roughness):
    """Fuzzy proxy classes, not a mineral abundance estimate."""
    logits = -0.5 * ((gray[:, None] - CENTERS) / 0.055) ** 2
    bands = np.exp(logits - logits.max(1, keepdims=True))
    bands /= bands.sum(1, keepdims=True)
    r = np.maximum(roughness[:, None], 0) ** 3
    rough = r / (r + 0.38**3)
    return np.column_stack([bands * (1 - rough), bands * rough])


def _cross(a, b):
    return (a[:, :, None] * b[:, None, :]).reshape(len(a), -1)


class Context(relief.Context):
    def basis(self, lon, lat):
        east, north = np.radians([lon, lat])
        x, y = np.sin(east) * np.cos(north), np.sin(north)
        normal = np.column_stack([np.cos(east) * np.cos(north), x, y])
        inc = np.einsum("nj,mj->nm", self.sun, normal)
        emit = np.stack([geometry.project(lon, lat, p["geometry"])[1] for p in self.poses])
        support = np.minimum(np.minimum(inc, emit).min(0), normal[:, 0])
        taper = np.clip((support - 0.22) / 0.15, 0, 1) * np.clip((70 - np.abs(lat)) / 4, 0, 1)

        a, b, h, r = relief.terrain(lon, lat)
        z = np.log(np.maximum(b, 0.01) / 0.4) / 0.4
        terrain = np.column_stack(
            [z, z * z - 1, (h + 1.5) / 1.5, np.log(np.maximum(r, 0.01) / 0.4), 10 * (a - b)]
        )
        terrain = np.clip(terrain, -3, 3)
        ref, valid, _ = geometry._sample(anchor(), None, lon, lat)
        chroma = np.clip(ref / [0.03, 0.05], -3, 3)
        chroma[~valid] = 0
        # Common features for all dates. The external template is a predictor
        # only. No measured target colour is needed at a query location.
        experts = np.column_stack([np.ones(len(x)), x, y, terrain, chroma])
        local = _cross(membership(a, r), experts)
        shared = _cross(terrain, np.column_stack([x, y, chroma]))
        return np.column_stack([local, shared]) * taper[:, None]

    @staticmethod
    def predict(basis, model):
        return model.predict(basis)[0]


@dataclass
class Model:
    coefficients: np.ndarray
    deleted: np.ndarray

    def predict(self, x):
        def apply(b):
            return np.einsum("mp,pnk->nmk", x, b)

        z = apply(self.coefficients)
        z -= z.mean(0)
        # Trace across dates and channels. A single shrinkage factor preserves
        # the zero-sum constraint and direction even with more than two dates.
        variation = np.stack([apply(b) for b in self.deleted])
        variance = (len(variation) - 1) * variation.var(0).sum(axis=(0, 2))
        power = (z * z).sum(axis=(0, 2))
        weight = power / (power + 0.5 * variance + 1e-20)
        delta = relief.GAIN * z * weight[:, None]
        length = np.linalg.norm(delta, axis=2).max(0)
        delta *= (relief.LIMIT / np.maximum(length, relief.LIMIT))[:, None]
        return delta, weight, np.sqrt(variance / len(z))


def fit(colors, basis, confidence, tiles, report):
    keep = confidence > 0
    labels = tiles[keep]
    if len(np.unique(labels)) < 12:
        return None
    groups = (labels // 8 + 3 * labels) % BLOCKS
    counts = np.bincount(groups)
    if np.count_nonzero(counts) < 6 or len(groups) - counts.max() < 2 * len(TERMS):
        return None
    target, w = surface.residuals(colors[:, keep], confidence[keep])
    x = basis[keep]
    y = target.transpose(1, 0, 2).reshape(len(x), -1)
    systems, rhs = [], []
    # Subtract group sufficient statistics. Robust weights belong to the
    # current training fold and are held fixed within the jackknife.
    for group in np.unique(groups):
        mask = groups == group
        a = np.ascontiguousarray(x[mask])
        at = np.ascontiguousarray((a * w[mask, None]).T)
        systems.append(cv2.gemm(at, a, 1, None, 0) + RIDGE * w[mask].sum() * np.eye(len(TERMS)))
        rhs.append(cv2.gemm(at, y[mask], 1, None, 0))
    system, right = np.sum(systems, 0), np.sum(rhs, 0)
    shape = (len(TERMS), len(colors), 2)
    coeff = np.linalg.solve(system, right).reshape(shape)
    deleted = np.linalg.solve(system - systems, right - rhs).reshape(-1, *shape)
    model = Model(coeff, deleted)
    _, gate, sigma = model.predict(x)
    report.update(
        blocks=len(deleted),
        tiles_used=len(np.unique(labels)),
        weight_quantiles=np.percentile(gate, [10, 50, 90]).tolist(),
        uncertainty_quantiles=np.percentile(sigma, [10, 50, 90]).tolist(),
    )
    return model
