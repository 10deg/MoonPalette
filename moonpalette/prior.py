"""Separate date differences from shared chroma supported by Clementine UVVIS."""

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from . import contrast, surface
from .assets import asset

TERMS = contrast.TERMS + ("uvvis_415_750", "uvvis_950_750")
RIDGE = 0.08
SHARED_LIMIT = 0.0006
TRANSFER = ("constant", "albedo", "lroc_rg", "lroc_bg", "uvvis_415_750", "uvvis_950_750")


@lru_cache(maxsize=1)
def _map():
    with np.load(asset("clem.npz")) as data:
        b = data["bands"].transpose(1, 2, 0)
        weight = data["support"]
    # Normalized convolution at one degree. Keep a separate coverage channel.
    z = cv2.GaussianBlur(
        np.dstack((b * weight[:, :, None], weight)),
        (0, 0),
        2,
        sigmaY=1,
        borderType=cv2.BORDER_CONSTANT,
    )
    return z


def spectrum(lon, lat):
    xy = np.column_stack([2 * (lon + 85), lat + 70]).astype("f")
    a, b, c, s = cv2.remap(_map(), xy[:, None, :], None, cv2.INTER_LINEAR)[:, 0].astype(float).T
    ratios = np.column_stack([a, c]) / np.maximum(b[:, None], 1e-8)
    x = np.log(np.maximum(ratios, 0.01) / [0.6, 1.05]) / [0.05, 0.03]
    weight = np.clip((s - 0.7) / 0.25, 0, 1) * np.clip(5 - np.abs(x).max(1), 0, 1)
    return np.clip(x, -4, 4), weight


class Context(contrast.Context):
    def basis(self, lon, lat):
        x = super().basis(lon, lat)
        # The ten class membership weights sum to the illumination/visibility taper.
        terrain = x.reshape(len(x), 10, 10).sum(1)
        uv, s = spectrum(lon, lat)
        support = s * terrain[:, 0]
        return np.column_stack([x, uv * support[:, None], terrain[:, [0, 3, 8, 9]] * s[:, None]])


def _transfer(x, y, w):
    lhs, rhs = contrast._normal(x, y, w)
    return np.linalg.solve(lhs + 0.002 * np.eye(x.shape[1]), rhs)


def _innovation(x, y, w):
    b = _transfer(x, y, w)
    b[:4] -= _transfer(x[:, :4], y, w)
    return b


@dataclass
class Model(contrast.Model):
    shared: np.ndarray
    gain: float

    @staticmethod
    def predictors(x):
        return np.column_stack([x[:, -4:], x[:, -6:-4]])

    def common(self, x):
        step = self.gain * np.einsum("ij,jk->ik", self.predictors(x), self.shared)
        return (
            step
            * np.minimum(1, SHARED_LIMIT / np.maximum(np.linalg.norm(step, axis=1), 1e-12))[:, None]
        )

    def predict(self, x):
        return super().predict(x[:, : len(TERMS)]) + self.common(x)


def _evidence(x, c, w, tiles, report):
    # Held-out spatial tiles measure the *incremental* information over LROC.
    # Require agreement for each night, without ever querying observed test colours.
    ids = (tiles // 8 + 3 * tiles) % 8
    y = c.mean(0)
    scores = []
    for group in np.unique(ids):
        train = ids != group
        if train.sum() < 150 or (~train).sum() < 12:
            continue

        def loss(k):
            coef = _transfer(x[train, :k], y[train], w[train])
            pred = np.einsum("ij,jk->ik", x[~train, :k], coef)
            return np.sum((pred - c[:, ~train]) ** 2 * w[~train, None], axis=(1, 2))

        scores.append(1 - loss(6) / np.maximum(loss(4), 1e-14))
    count = sum(int(np.min(row) > 0.01) for row in scores)
    report.update(supported_blocks=count, block_gains=np.asarray(scores).tolist())
    if count < 6:
        return 0.0
    return float(np.clip(np.median(np.min(scores, axis=1)), 0, 0.12))


def fit(colors, basis, confidence, tiles, report, normals):
    diff = contrast.fit(
        colors, basis[:, : len(TERMS)], confidence, tiles, report, normals, radial=1.0, ridge=RIDGE
    )
    if diff is None:
        return None
    model = Model(diff.coefficients, np.zeros((6, 2)), 0.0)
    x = model.predictors(basis)
    keep = (confidence > 0) & (x[:, 0] > 0.98)
    report.update(
        supported_blocks=0,
        shared_gain=0.0,
        spectral_sites=int(keep.sum()),
        shared_limit=SHARED_LIMIT,
    )
    if keep.sum() < 300:
        return model
    c = colors[:, keep]
    _, w = surface.residuals(c, confidence[keep])
    x = x[keep]
    gain = _evidence(x, c, w, tiles[keep], report)
    if gain <= 0:
        return model
    model.shared = _innovation(x, c.mean(0), w)
    model.gain = gain
    # Limit the extra contraction from the shared component on each date.
    z = basis[keep]
    base = c + diff.predict(z[:, : len(TERMS)])
    i, j, rel = contrast._near(c)
    if not len(i):
        model.gain = 0.0
    v = base[:, i] - base[:, j]
    length = np.linalg.norm(v, axis=2)
    near = (rel > 0.16) & (rel <= 1) & (length > 1e-8)
    while model.gain > 0.005:
        delta = model.common(z)
        ratio = np.linalg.norm(v + delta[i] - delta[j], axis=2) / np.maximum(length, 1e-8)
        if all(
            m.any() and np.percentile(r[m], 10) >= 0.99 and np.median(r[m]) >= 0.999
            for r, m in zip(ratio, near)
        ):
            break
        model.gain /= 2
    if model.gain <= 0.005:
        model.gain = 0.0
    report.update(
        shared_gain=model.gain,
        shared_terms=list(TRANSFER),
        shared_coefficients=model.shared.tolist(),
        shared_rms=float(np.sqrt(np.mean(np.sum(model.common(z) ** 2, axis=1)))),
    )
    return model
