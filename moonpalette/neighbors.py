"""Cross-fitted spatial increments and a local graph penalty on colour vectors."""

from dataclasses import dataclass

import numpy as np

from . import components, contrast, material, regional, vector

Context = material.Context
TERMS = material.TERMS
RIDGE = material.RIDGE
LIMIT = 0.00016
GAP = 4.0
MATERIAL_SHARE = 0.30
EDGE_STRENGTH = 1.0


def _spatial(local):
    high = np.linalg.norm(local, axis=2).max(0)
    return local * np.minimum(0.10, LIMIT / np.maximum(high, 1e-12))[:, None]


def _evidence(c, x, w, t, n):
    """Refit the base without each spatial block. Use no target material score."""
    cell = np.floor((n[:, :2] + 1) / 0.125).astype(int)
    group = cell[:, 0] % 2 + 2 * (cell[:, 1] % 2)
    rows = []
    for g in range(4):
        train = group != g
        if train.all():
            continue
        fit = contrast.fit(
            c[:, train],
            x[train, :102],
            w[train],
            t[train],
            {},
            n[train],
            ridge=RIDGE,
            radial=1.5,
            protect_short=True,
        )
        if fit is None:
            continue
        base = fit.predict(x[:, :102])
        field = vector._field(c[:, train], base[:, train], n[train], w[train])
        # Match the 4-degree hole used for local interpolation checks.
        q = n[~train]
        kernel = regional._kernel(q, n[train], vector.WIDTH)
        kernel[contrast._product(q, n[train].T) > np.cos(np.radians(GAP))] = 0
        kernel *= field[:, 3]
        mass = kernel.sum(1)
        pred = contrast._product(kernel, field[:, 4:]) / np.maximum(mass[:, None], 1e-10)
        step = _spatial(pred.reshape(len(q), len(c), 2).transpose(1, 0, 2))
        old = (c + base)[:, ~train]
        old = old - old.mean(0)

        def rms(z):
            return np.sqrt(np.mean(np.sum(z * z, axis=2), axis=0))

        gain = (rms(old) - rms(old + step)) / np.maximum(rms(step), 0.00005)
        weight = w[~train] * np.clip((mass - 1) / 4, 0, 1)
        block = np.eye(4)[group[~train]] * weight[:, None]
        rows.append(np.column_stack([q, block, block * gain[:, None]]))
    return np.vstack(rows) if rows else np.empty((0, 11))


def _summarize(query, library, width, *, interpolate=False):
    if not len(library) or not len(query):
        return np.zeros((len(query), library.shape[1] - 3))
    blocks = []
    for j in range(0, len(query), 256):
        h = regional._kernel(query[j : j + 256], library[:, :3], width)
        if interpolate:
            # Inverse distance squared near a training node, compact at 3 sigma.
            # Preserve the actual graph solution at its nodes.
            h /= np.maximum(1 - np.exp(-4.5) - h, 1e-12)
        blocks.append(contrast._product(h, library[:, 3:]))
    return np.vstack(blocks)


def _quality(q, library):
    w, val = np.split(_summarize(q, library, 9.0), 2, axis=1)
    mass = w.sum(1)
    weights = w / np.maximum(mass[:, None], 1e-10)
    groups = 1 / np.maximum(np.sum(weights**2, axis=1), 0.25)
    groups[mass < 1e-9] = 0
    mean = val.sum(1) / np.maximum(mass, 1e-10)
    var = (weights * (val / np.maximum(w, 1e-10) - mean[:, None]) ** 2).sum(1)
    se = np.sqrt(var / np.maximum(groups - 1, 1))
    support = np.clip((mass - 4) / 12, 0, 1) * np.clip((groups - 2) / 1.25, 0, 1)
    gain = support * np.clip((mean - 0.5 * se) / 0.35, 0, 1)
    return np.column_stack([mass, groups, mean, se, gain])


def _brake(colors, step, normals):
    """Minimise departure from unit gain plus weighted squared edge drift.

    Penalise both axes on all dates. Each node has one bounded scalar so
    the graph cannot rotate a proposal or move an unsupported neighbour.
    """
    i, j = contrast._neighbours(normals)
    count = len(normals)

    def add(a, b):
        return np.bincount(i, a, minlength=count) + np.bincount(j, b, minlength=count)

    short = np.linalg.norm(colors[:, i] - colors[:, j], axis=2).min(0)
    coeff = EDGE_STRENGTH / np.maximum(0.015 * short, 0.000025) ** 2
    power = np.mean(np.sum(step**2, axis=2), axis=0)
    cross = np.mean(np.sum(step[:, i] * step[:, j], axis=2), axis=0) * coeff
    fidelity = np.maximum(1, add(np.ones(len(i)), np.ones(len(j))))
    diag = fidelity + power * add(coeff, coeff)
    gain = np.ones(count)
    # Projected gradient in diagonal coordinates. The normalized positive
    # semidefinite edge Hessian has largest eigenvalue at most two.
    for _ in range(16):
        rhs = fidelity + add(cross * gain[j], cross * gain[i])
        gain = np.clip(0.35 * gain + 0.65 * rhs / diag, 0, 1)

    def energy(z):
        return float(np.sum(coeff * np.mean(np.sum((z[:, i] - z[:, j]) ** 2, axis=2), axis=0)))

    return gain, len(i), energy(step), energy(step * gain[:, None])


@dataclass
class Model(vector.Model):
    evidence: np.ndarray = None
    graph: np.ndarray = None
    independent: bool = True
    protect: bool = True

    def evaluate(self, x):
        base = contrast.Model(self.baseline).predict(x[:, :102])
        delta = contrast.Model(self.coefficients).predict(material.design(x)) - base
        step = components._bound(base + delta * self.trust(x)[:, 6:8]) - base
        n = regional._directions(x)
        local, support = vector._local(n, self.field)
        _, agreement = vector._merge(step, local, support[:, 2], "vector")
        quality = _quality(n, self.evidence)
        taper = x[:, :100].reshape(len(x), 10, 10)[:, :, 0].sum(1).clip(0, 1)
        weight = quality[:, 4] * support[:, 2] * taper
        extra = _spatial(local) * weight[:, None] if self.independent else np.zeros_like(step)
        brake = np.ones(len(x))
        if self.protect and self.graph is not None:
            mass, total = _summarize(n, self.graph, 5.0, interpolate=True).T
            brake = (1 + total) / (1 + mass)
        result = components._bound(base + (MATERIAL_SHARE * step + extra) * brake[:, None])
        info = np.column_stack(
            [support, agreement, quality, weight, brake, np.linalg.norm(extra, axis=2).max(0)]
        )
        return result, info, step, local, result - base


def fit(colors, basis, confidence, tiles, report, normals):
    model = components.fit(colors, basis, confidence, tiles, report, normals)
    if model is None:
        return None
    use = confidence > 0
    c, x, w, t, n = colors[:, use], basis[use], confidence[use], tiles[use], normals[use]
    base = contrast.Model(model.baseline).predict(x[:, :102])
    field = vector._field(c, base, n, w)
    evidence = _evidence(c, x, w, t, n)
    result = Model(**vars(model), field=field, evidence=evidence)
    _, info, step, local, _ = result.evaluate(x)
    proposed = MATERIAL_SHARE * step + _spatial(local) * info[:, 10:11]
    brake, pairs, before, after = _brake(c + base + result.common(x), proposed, n)
    result.graph = np.column_stack([n, w, w * brake])
    report.update(
        spatial_width=vector.WIDTH,
        increment_limit=LIMIT,
        material_share=MATERIAL_SHARE,
        independent_sites=int((info[:, 10] > 0).sum()),
        independent_weight=float(info[:, 10].mean()),
        neighbor_pairs=pairs,
        neighbor_before=before,
        neighbor_after=after,
        neighbor_gain=float(brake.mean()),
    )
    return result
