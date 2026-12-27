"""Fit spatial gains against geographic and chromatic neighbourhoods."""

from dataclasses import dataclass

import numpy as np

from . import components, contrast, neighbors, regional, vector

Context = neighbors.Context
TERMS = neighbors.TERMS
RIDGE = neighbors.RIDGE


def _chromatic(colors):
    """Sample the same candidate neighbours per node, then union over dates."""
    count = colors.shape[1]
    if count < 2:
        return np.empty((2, 0), int)
    # Systematic circular offsets bound work and avoid a dense all-pairs matrix.
    offsets = np.linspace(1, count // 2, min(48, count // 2), dtype=int)
    i = np.repeat(np.arange(count), len(offsets))
    j = (i + np.tile(offsets, count)) % count
    use = (np.abs(i - j) * 2 != count) | (i < j)
    i, j = i[use], j[use]
    keep = np.zeros(len(i), bool)
    for c in colors:
        size = np.linalg.norm(c[i] - c[j], axis=1)
        cut = np.percentile(size, 25)
        keep |= (size > 0.16 * cut) & (size <= cut)
    return np.array([i[keep], j[keep]])


def _penalty(colors, fixed, spatial, pairs):
    """Quadratic edge drift in both axes, with extra cost for predicted shortening."""
    i, j = pairs
    n = colors.shape[1]
    degree = np.bincount(pairs.ravel(), minlength=n)
    count = len(i)
    # Each family gets comparable mass irrespective of sampling density.
    weight = 2 / np.maximum(degree[i] + degree[j], 1)
    diag = np.zeros(n)
    bias = np.zeros(n)
    cross = np.zeros(count)
    const = 0.0
    for c, m, s in zip(colors, fixed, spatial):
        edge = c[i] - c[j]
        length = np.linalg.norm(edge, axis=1)
        axis = edge / np.maximum(length[:, None], 1e-12)
        a, b, z = s[i], s[j], m[i] - m[j]

        def dot(x, y):
            return np.einsum("ij,ij->i", x, y)

        danger = dot(a - b + z, axis) < 0
        scale = weight / (len(colors) * np.maximum(0.012 * length, 0.000025) ** 2)

        def product(x, y):
            return scale * (dot(x, y) + 2 * danger * dot(x, axis) * dot(y, axis))

        def add(x, y):
            return np.bincount(i, x, minlength=n) + np.bincount(j, y, minlength=n)

        diag += add(product(a, a), product(b, b))
        cross += product(a, b)
        bias += add(-product(a, z), product(b, z))
        const += product(z, z).sum()
    return i, j, diag, cross, bias, const


def _energy(gain, term):
    i, j, d, c, b, z = term
    return float(z + (d * gain**2 - 2 * b * gain).sum() - 2 * (c * gain[i] * gain[j]).sum())


def _solve(fidelity, *terms):
    """One [0,1] multiplier per site, shared across dates and colour axes."""
    g = np.ones_like(fidelity, dtype=float)
    diag = fidelity + sum(t[2] for t in terms)
    bias = fidelity + sum(t[4] for t in terms)
    # Diagonally scaled edge Hessian has spectrum in [0, 2].
    for _ in range(16):
        rhs = bias.copy()
        for i, j, _, c, _, _ in terms:
            rhs += np.bincount(i, c * g[j], minlength=len(g))
            rhs += np.bincount(j, c * g[i], minlength=len(g))
        g = np.clip(0.35 * g + 0.65 * rhs / diag, 0, 1)
    return g


@dataclass
class Model(neighbors.Model):
    gains: np.ndarray = None
    variant: int = 0

    def evaluate(self, x):
        _, info, mat, local, _ = super().evaluate(x)
        n = regional._directions(x)
        support = neighbors._summarize(n, self.gains, 5.0, interpolate=True)
        mass = support[:, 0]
        gain = (1 + support[:, self.variant + 1]) / (1 + mass)
        base = contrast.Model(self.baseline).predict(x[:, :102])
        extra = neighbors._spatial(local) * (info[:, 10] * gain)[:, None]
        result = components._bound(base + neighbors.MATERIAL_SHARE * mat + extra)
        info[:, 11] = gain
        info[:, 12] = np.linalg.norm(extra, axis=2).max(0)
        return result, info, mat, local, result - base


def fit(colors, basis, confidence, tiles, report, normals):
    # Reuse 0.24's out-of-fold spatial evidence. Only the gain solver changes.
    model = components.fit(colors, basis, confidence, tiles, report, normals)
    if model is None:
        return None
    use = confidence > 0
    c, x, w, t, n = colors[:, use], basis[use], confidence[use], tiles[use], normals[use]
    base = contrast.Model(model.baseline).predict(x[:, :102])
    seed = neighbors.Model(
        **vars(model),
        field=vector._field(c, base, n, w),
        evidence=neighbors._evidence(c, x, w, t, n),
    )
    _, info, mat, local, _ = seed.evaluate(x)
    fixed = neighbors.MATERIAL_SHARE * mat
    spatial = neighbors._spatial(local) * info[:, 10:11]
    anchor = c + base + seed.common(x)
    geo = _penalty(anchor, fixed, spatial, contrast._neighbours(n))
    near = _penalty(anchor, fixed, spatial, _chromatic(anchor))
    # High spatial validation confidence increases the cost of rejecting a step.
    fidelity = 0.5 + 1.5 * info[:, 9]
    gain = _solve(fidelity, geo, near)
    unit = np.ones_like(gain)
    strength = np.linalg.norm(spatial, axis=2).max(0) / neighbors.LIMIT
    # Tiny proposals provide little information about the risk of a large step.
    mass = w * (0.15 + strength)
    gains = np.column_stack([n, mass, mass * gain])
    # Keep fixed-fit controls for replay only on the final accepted training set.
    if report.get("passed"):
        gains = np.column_stack(
            [
                gains,
                mass * _solve(fidelity, geo),
                mass * _solve(fidelity, near),
                mass * _solve(unit, geo, near),
            ]
        )
    report.update(
        spatial_width=vector.WIDTH,
        increment_limit=neighbors.LIMIT,
        material_share=neighbors.MATERIAL_SHARE,
        independent_sites=int((info[:, 10] > 0).sum()),
        independent_weight=float(info[:, 10].mean()),
        neighbor_pairs=len(geo[0]),
        neighbor_before=_energy(unit, geo),
        neighbor_after=_energy(gain, geo),
        neighbor_gain=float(gain.mean()),
        chromatic_pairs=len(near[0]),
        chromatic_before=_energy(unit, near),
        chromatic_after=_energy(gain, near),
        spatial_retention=float(np.sum(strength * gain) / max(strength.sum(), 1e-15)),
    )
    return Model(**vars(seed), gains=gains)
