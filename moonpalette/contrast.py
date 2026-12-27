"""Joint residual and near-colour graph fit on the common lunar surface."""

from dataclasses import dataclass

import cv2
import numpy as np

from . import mixture, relief, surface

# Retain the class-specific trends. The shared terrain × position / chroma
# products can magnify differences between otherwise similar colours.
TERMS = mixture.TERMS[: 2 * len(mixture.CENTERS) * len(mixture.EXPERT)]
RIDGE = 0.14
RADIUS = 3.5
RADIAL = 3.0
ANGULAR = 0.5


class Context(mixture.Context):
    @staticmethod
    def predict(basis, model):
        return model.predict(basis)

    def basis(self, lon, lat):
        return super().basis(lon, lat)[:, : len(TERMS)]


def _product(a, b):
    return cv2.gemm(np.ascontiguousarray(a), np.ascontiguousarray(b), 1, None, 0)


def _normal(x, y, w):
    at = (x * (w / w.sum())[:, None]).T
    return _product(at, x), _product(at, y)


def _neighbours(normals):
    # Chunked chord search bounds memory independently of the image size.
    threshold = np.cos(np.radians(RADIUS))
    pairs = []
    for start in range(0, len(normals), 256):
        block = normals[start : start + 256]
        i, j = np.where(_product(block, normals.T) > threshold)
        i += start
        ok = i < j
        pairs.append(np.column_stack([i[ok], j[ok]]))
    return np.vstack(pairs).T


def _near(colors):
    # Uniform subsampling in geographic grid order. Use the union of dates
    # before subsampling edges, so reversing date order gives the same graph.
    m = colors.shape[1]
    ids = np.linspace(0, m - 1, min(448, m), dtype=int)
    i, j = np.triu_indices(len(ids), 1)
    i, j = ids[i], ids[j]
    sizes = np.linalg.norm(colors[:, i] - colors[:, j], axis=2)
    cut = np.percentile(sizes, 25, axis=1, keepdims=True)
    rel = sizes / np.maximum(cut, 1e-9)
    use = np.flatnonzero(((rel > 0.16) & (rel <= 1)).any(0))
    if len(use) > 4096:
        use = use[np.linspace(0, len(use) - 1, 4096, dtype=int)]
    return i[use], j[use], rel[:, use]


def _project(x, direction):
    return (x[:, :, None] * direction[:, None, :]).reshape(len(x), -1)


@dataclass
class Model:
    coefficients: np.ndarray

    def predict(self, x):
        # The rendering cap is shared by all dates. The same constrained
        # coefficients are used at validation sites and on the camera grid.
        delta = relief.GAIN * np.einsum("mp,pnk->nmk", x, self.coefficients)
        delta -= delta.mean(0)
        bound = np.linalg.norm(delta, axis=2).max(0)
        delta *= (relief.LIMIT / np.maximum(bound, relief.LIMIT))[:, None]
        return delta


def fit(
    colors,
    basis,
    confidence,
    tiles,
    report,
    normals,
    *,
    ridge=RIDGE,
    radial=RADIAL,
    angular=ANGULAR,
    spatial=True,
    protect_short=False,
    order=None,
    short_weight=2.0,
):
    keep = confidence > 0
    if keep.sum() < 3 * basis.shape[1] or len(np.unique(tiles[keep])) < 12:
        return None
    c, x = colors[:, keep], basis[keep]
    target, w = surface.residuals(c, confidence[keep])
    y = target.transpose(1, 0, 2).reshape(len(x), -1)
    system, rhs = _normal(x, y, w)
    a, b = _neighbours(normals[keep])
    if len(a) < len(x) // 2:
        return None
    h = np.sqrt(w[a] * w[b])
    power = np.einsum("ij,ij->i", y, y)
    dot = np.einsum("ij,ij->i", y[a], y[b])
    rho = 2 * np.sum(h * dot) / (np.sum(h * (power[a] + power[b])) + 1e-18)
    amount = 2 * max(float(rho), 0) if spatial else 0.0
    # Fit the shared part of neighbouring residuals in addition to fitting
    # each individual residual. Do not extrapolate neighbourhood averages.
    if amount:
        sm, sy = _normal((x[a] + x[b]) / 2, (y[a] + y[b]) / 2, h)
        system += amount * sm
        rhs += amount * sy
    lhs = np.kron(system + ridge * np.eye(x.shape[1]), np.eye(2))
    right = rhs.reshape(-1, len(c), 2).transpose(0, 2, 1).reshape(-1, len(c))

    if order is not None:
        order(keep, x, c, a, b, h, lhs, right, report)
    i, j, rel = _near(c)
    if len(i) < x.shape[1]:
        return None
    dx = x[i] - x[j]
    diff = c[:, i] - c[:, j]
    lengths = np.linalg.norm(diff, axis=2)
    pair_weight = np.sqrt(w[i] * w[j])
    # First-order change in the length of each short edge. Use the same
    # quadratic form for every date so its solution remains zero-sum.
    radial_matrix = np.zeros_like(lhs)
    mass = 0.0
    for vec, size, d in zip(diff, lengths, rel):
        sel = (d > 0.16) & (d <= 1)
        if not sel.any():
            continue
        g = _project(dx[sel], vec[sel] / size[sel, None])
        weight = pair_weight[sel] * d[sel] ** -1.5
        radial_matrix += _product((g * weight[:, None]).T, g)
        mass += weight.sum()
    lhs += radial * radial_matrix / mass
    # Only coherent vectors supply a tangent direction. Contradictory
    # short edges still receive radial protection but no direction target.
    mean = diff.mean(0)
    length = np.linalg.norm(mean, axis=1)
    coherence = length / np.maximum(lengths.mean(0), 1e-10)
    weight = pair_weight**2 * np.clip((coherence - 0.6) / 0.4, 0, 1)
    if weight.sum() > 0 and angular:
        tangent = mean[:, ::-1] * [-1, 1] / np.maximum(length[:, None], 1e-10)
        g = _project(dx, tangent)
        drift = np.einsum("nmk,mk->mn", target[:, i] - target[:, j], tangent)
        mt, bt = _normal(g, drift, weight)
        lhs += angular * mt
        right += angular * bt
    coeff = np.linalg.solve(lhs, right).reshape(-1, 2, len(c)).transpose(0, 2, 1)
    if protect_short:
        # A preliminary fit identifies short edges with large predicted
        # displacement in *either* direction. Refit with a common quadratic
        # penalty on the full two-vector, retaining date symmetry.
        step = Model(coeff).predict(x)
        drift = np.linalg.norm(step[:, i] - step[:, j], axis=2)
        risk = np.where((rel > 0.16) & (rel <= 1), drift / np.maximum(lengths, 1e-10), 0).max(0)
        excess = np.clip((risk - 0.02) / 0.06, 0, 1)
        risk_weight = pair_weight * excess
        if risk_weight.sum() > 0:
            penalty = _product((dx * risk_weight[:, None]).T, dx) / pair_weight.sum()
            lhs += short_weight * np.kron(penalty, np.eye(2))
            coeff = np.linalg.solve(lhs, right).reshape(-1, 2, len(c)).transpose(0, 2, 1)
        report.update(short_at_risk=int((excess > 0).sum()))
    report.update(
        spatial_pairs=len(a),
        near_pairs=len(i),
        direction_pairs=int((weight > 0).sum()),
        radius=RADIUS,
        correlation=float(rho),
        spatial_weight=amount,
        radial=radial,
        angular=angular,
    )
    return Model(coeff)
