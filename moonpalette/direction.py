"""Small additive colour errors predicted from smoothed log luminance alone."""

import cv2
import numpy as np


def derivatives(level, side):
    # Express distances in units of the local_level Gaussian width. A residual
    # channel offset couples to the gradient, a blur difference to curvature.
    sigma = max(1.0, side / 360)
    dx = cv2.Sobel(level, cv2.CV_32F, 1, 0, ksize=1, scale=sigma / 2)
    dy = cv2.Sobel(level, cv2.CV_32F, 0, 1, ksize=1, scale=sigma / 2)
    lap = cv2.Laplacian(level, cv2.CV_32F, scale=sigma**2)
    return dx, dy, lap


def basis(x, y, dx, dy, lap):
    return np.stack([np.ones_like(dx), dx, dy, lap, dx * x, dx * y, dy * x, dy * y], axis=-1)


def apply_delta(values, limit=0.012):
    return np.clip(values, -limit, limit)


def render(level, side, x, y, coeff):
    # No large (height, width, terms) tensor during strip-wise rendering.
    dx, dy, lap = derivatives(level, side)
    c = np.asarray(coeff, dtype="f")
    correction = c[0] + lap[..., None] * c[3]
    for g, a, b in ((dx, 1, 4), (dy, 2, 6)):
        correction += g[..., None] * (c[a] + x[:, None] * c[b] + y[:, None, None] * c[b + 1])
    if len(c) == 12:
        correction += x[:, None] * c[8] + y[:, None, None] * c[9]
        correction += level[..., None] * (x[:, None] * c[10] + y[:, None, None] * c[11])
        return apply_delta(correction, limit=0.006)
    return apply_delta(correction)


def fit(colors, fields, pairs, robust):
    """Fit per-camera offsets toward leave-in consensus, symmetric in epochs."""
    if pairs is None:
        return None
    z, delta = pairs
    features = delta[:, :, 3:]
    lengths = np.linalg.norm(z, axis=-1)
    unit = z / lengths[..., None]
    axis = unit.mean(0)
    # Near-opposite vectors have no reliable shared direction. A perpendicular
    # projection measures a signed transverse residual without dividing by a
    # noisy short baseline. The axis norm already supplies sqrt(confidence).
    normal = axis[:, ::-1] * [1, -1]
    projected = np.einsum("nki,ki->nk", z, normal)
    transverse = projected.mean(0) - projected
    rel = np.clip(np.median(lengths) / lengths, 0.5, 2)
    target = colors.mean(0) - colors
    m, p = fields.shape[1:]
    coeff = []
    for i, (x, y, dx) in enumerate(zip(fields, target, features)):
        direction = (dx[..., None] * normal[:, None, :]).reshape(-1, p * 2)
        radial = (dx[..., None] * (unit[i] * rel[i, :, None])[:, None, :]).reshape(-1, p * 2)
        a = x * robust[:, None]
        # Gaussian derivative units are independent of the input resolution.
        system = np.kron(np.einsum("ij,ik->jk", a, x) + m * 0.001 * np.eye(p), np.eye(2))
        rhs = np.einsum("ij,ik->jk", a, y).ravel()
        factor = m / len(dx)
        system += factor * np.einsum("ij,ik->jk", direction, direction)
        rhs += factor * np.einsum("ij,i->j", direction, transverse[i])
        t = np.zeros(p * 2)
        for _ in range(5):
            active = radial[np.einsum("ij,j->i", radial, t) <= 0]
            t = np.linalg.solve(system + 3 * factor * np.einsum("ij,ik->jk", active, active), rhs)
        coeff.append(t.reshape(p, 2))
    return np.stack(coeff)


def disagreement(pairs):
    """RMS chord between unit vectors. A collapsed vector has maximal loss."""
    length = np.linalg.norm(pairs, axis=-1)
    unit = pairs / np.maximum(length[..., None], 1e-8)
    loss = 2 * np.var(unit, axis=0, ddof=1).sum(-1)
    loss[length.min(0) < 1e-8] = 4
    return float(np.sqrt(loss.mean()))
