"""Shared geographic representatives and a bounded, differential bias fit."""

import numpy as np


def representative(samples):
    """Paired multivariate Huber centre, epochs × positions × two channels.

    Within a group the same position gets the same weight for all epochs and
    channels. Distances are relative to each epoch's own centre. This prevents
    agreement across dates being rewarded merely by the choice of weights.
    """
    center = samples.mean(1, keepdims=True)
    for _ in range(4):
        radius = np.sqrt(np.mean(np.sum((samples - center) ** 2, axis=2), axis=0))
        cutoff = max(1e-8, 1.3 * np.median(radius))
        w = np.minimum(1, cutoff / np.maximum(radius, 1e-8))
        w /= w.sum()
        center = np.einsum("nki,k->ni", samples, w)[:, None]
    return center[:, 0], w


def groups(colors, fields, design, cells):
    light = design[:, :, 2].mean(0)
    labels = 2 * cells + (light > np.median(light))
    x, y = [], []
    for label in np.unique(labels):
        idx = np.flatnonzero(labels == label)
        if len(idx) < 4:
            continue
        center, weights = representative(colors[:, idx])
        x.append(center)
        y.append(np.einsum("nki,k->ni", fields[:, idx], weights))
    if len(x) < 4:
        return None
    return np.stack(x, axis=1), np.stack(y, axis=1)


def basis(edges, design):
    xy = design[:, :, :2]
    return np.concatenate([edges, xy, xy * design[:, :, 2:3]], axis=2)


def _weights(colors):
    error = np.sqrt(2 * np.var(colors, axis=0, ddof=1).sum(1))
    return np.minimum(1, (1.5 * np.median(error) + 1e-6) / (error + 1e-6))


def _normal(x, values, w):
    # Eliminate the unknown common colour. Each term measures only
    # *differences* between epochs. The same code handles scalar projections.
    n, _, p = x.shape
    mat = np.einsum("nki,mkj,k->nimj", x, x, w, optimize=True)
    mat *= (np.eye(n) - 1 / n)[:, None, :, None]
    rhs = -np.einsum("nki,nkj,k->nij", x, values - values.mean(0), w, optimize=True)
    return mat.reshape(n * p, n * p), rhs.ravel()


def fit(colors, fields, design, cells):
    reps = groups(colors, fields, design, cells)
    if reps is None:
        return None
    centers, means = reps
    n, count, p = fields.shape
    i, j = np.triu_indices(centers.shape[1], 1)
    delta = centers[:, i] - centers[:, j]
    lengths = np.linalg.norm(delta, axis=-1)
    scale = np.median(lengths)
    keep = (lengths.min(0) > max(1e-6, 0.08 * scale)) & (lengths.mean(0) < 0.6 * scale)
    k = int(keep.sum())
    if k < 6:
        return None
    delta, lengths = delta[:, keep], lengths[:, keep]
    dx = means[:, i[keep]] - means[:, j[keep]]
    unit = delta / lengths[..., None]
    normal = unit.mean(0)[:, ::-1] * [1, -1]
    transverse = (dx[..., None] * normal[None, :, None]).reshape(n, k, 2 * p)
    distance = (delta * normal[None]).sum(-1, keepdims=True)
    rel = np.clip(np.median(lengths) / lengths, 0.5, 2)
    radial = (dx[..., None] * (unit * rel[..., None])[:, :, None]).reshape(n, k, 2 * p)
    a, b = _normal(fields, colors, _weights(colors))
    c, d = _normal(means, centers, _weights(centers) * (0.5 * count / centers.shape[1]))
    e, f = _normal(transverse, distance, np.full(k, count / k))
    system = np.kron(a + c + 0.005 * count * np.eye(n * p), np.eye(2)) + e
    rhs = b + d + f
    coeff = np.zeros((n, p * 2))
    for _ in range(5):
        mat = system.copy()
        for idx, r in enumerate(radial):
            active = r[np.einsum("ij,j->i", r, coeff[idx]) <= 0]
            block = slice(idx * 2 * p, (idx + 1) * 2 * p)
            mat[block, block] += 6 * count / k * np.einsum("ij,ik->jk", active, active)
        coeff = np.linalg.solve(mat, rhs).reshape(n, -1)
    return coeff.reshape(n, p, 2)


def predict(colors, fields, coeff):
    return colors + np.clip(np.einsum("nmp,npk->nmk", fields, coeff), -0.006, 0.006)
