"""Conditional transfer of within-terrain chroma distributions across dates."""

from dataclasses import dataclass

import numpy as np

from . import branches, components, contrast, dualgraph, hybrid, mixture, neighbors, regional

Context = dualgraph.Context
TERMS = dualgraph.TERMS
RIDGE = dualgraph.RIDGE
TIED = 0.20
WIDTH = 10.0
LIMIT = 0.00035


def _features(x):
    local = x[:, :100].reshape(len(x), 10, 10).sum(1)
    taper = local[:, 0]
    # Regional reflectance proxy, with a smooth transition at grey 0.4.
    dark = np.clip(0.5 - local[:, 3] / np.maximum(1e-10, taper), 0, 1)
    return np.column_stack([dark, 1 - dark]), hybrid._features(x)[:, 4:], taper


def _bank(c, x, w):
    """Local moments of (template, pooled chroma, same-site date deviations).

    Two ridge regressions per neighbourhood. Compose them at fit time so
    the camera grid never has to provide measured chroma at a query site.
    """
    strata, template, taper = _features(x)
    centers = regional._centers()
    k = regional._kernel(centers, regional._directions(x), WIDTH)
    pooled = c.mean(0)
    # Winsorize only the conditioning variable. Shrink the signed response
    # with a single radial factor across dates to preserve its zero sum.
    mid = np.median(pooled, axis=0)
    scale = np.maximum(1.4826 * np.median(abs(pooled - mid), axis=0), 0.002)
    chroma = np.clip((pooled - mid) / scale, -2.5, 2.5)
    delta = components._bound(pooled - c).transpose(1, 0, 2).reshape(len(x), -1)
    z = np.column_stack([template, chroma, delta])
    banks = []
    for fraction in strata.T:
        weight = k * (w * taper * fraction)
        mass = weight.sum(1)
        weight /= np.maximum(mass[:, None], 1e-12)
        count = 1 / np.maximum((weight**2).sum(1), 1e-12)
        support = np.clip((count - 8) / 32, 0, 1) * np.clip(mass / 12, 0, 1)
        mean = contrast._product(weight, z)

        def cov(a, b):
            second = z[:, a, None] * z[:, None, b]
            exy = contrast._product(weight, second.reshape(len(x), -1))
            return exy.reshape(len(mean), 2, -1) - mean[:, a, None] * mean[:, None, b]

        def slope(a, b):
            # Solve all 2x2 systems together, with a floor in normalized units.
            return np.linalg.solve(cov(a, a) + 0.08 * np.eye(2), cov(a, b))

        u, v = slice(2), slice(2, 4)
        transfer = np.einsum("ijk,ikl->ijl", slope(u, v), slope(v, slice(4, None)))
        intercept = mean[:, 4:]
        # Center the slope on the template centroid, keeping a separate
        # column block for a fixed-fit offset-only counterfactual.
        shift = -np.einsum("ij,ijk->ik", mean[:, :2], transfer)
        banks.append(np.column_stack([support, intercept, shift, transfer.reshape(len(mean), -1)]))
    return np.stack(banks)


def _predict(x, bank, gain, offset_only=False):
    strata, template, taper = _features(x)
    centers = regional._centers()
    n = regional._directions(x)
    nights = (bank.shape[-1] - 1) // 8
    result = np.zeros((nights, len(x), 2))
    support = np.zeros(len(x))
    for start in range(0, len(x), 512):
        idx = slice(start, start + 512)
        kernel = regional._kernel(n[idx], centers, WIDTH)
        kernel /= np.maximum(kernel.sum(1, keepdims=True), 1e-12)
        for j, rows in enumerate(bank):
            w = kernel * rows[:, 0] * (strata[idx, j] * taper[idx])[:, None]
            support[idx] += w.sum(1)
            mean, shift, rg, bg = np.split(contrast._product(w, rows[:, 1:]), 4, axis=1)
            if not offset_only:
                mean += shift + rg * template[idx, :1] + bg * template[idx, 1:]
            result[:, idx] += gain[j] * mean.reshape(-1, nights, 2).transpose(1, 0, 2)
    maxlen = np.linalg.norm(result, axis=2).max(0)
    return result * (LIMIT / np.maximum(maxlen, LIMIT))[:, None], support


def _gain(c, x, w, t, n):
    # Cross-fit the tied anchor and the full response on spatial tiles.
    # Evaluate a *small* joint update rather than separate full displacements.
    group = (t // 8 + 3 * t) % branches.BLOCKS
    design = hybrid._design(x)
    values = []
    for g in range(branches.BLOCKS):
        train = group != g
        if train.all() or not train.any():
            continue
        args = (w[train], t[train], {})
        base = contrast.fit(
            c[:, train],
            x[train, :102],
            *args,
            n[train],
            ridge=RIDGE,
            radial=1.5,
            protect_short=True,
        )
        terrain = mixture.fit(c[:, train], design[train], w[train], t[train], {})
        if base is None or terrain is None:
            continue
        y = c + (1 - TIED) * base.predict(x[:, :102]) + TIED * terrain.predict(design)[0]
        bank = _bank(y[:, train], x[train], w[train])
        trial, support = _predict(x[~train], bank, [0.25, 0.25])
        err = y[:, ~train] - y[:, ~train].mean(0)
        diff = branches._rms(err) - branches._rms(err + trial)
        weight = _features(x[~train])[0].T * (w[~train] * support)
        values.append(
            np.einsum("ij,j->i", weight, diff)
            / np.maximum(
                np.einsum("ij,j->i", weight, np.maximum(branches._rms(trial), 0.00002)), 1e-12
            )
        )
    if len(values) < 3:
        return np.zeros(2), values
    lower = np.mean(values, axis=0) - 0.5 * np.std(values, axis=0, ddof=1) / np.sqrt(len(values))
    return 0.35 * np.clip(lower / 0.20, 0, 1), values


@dataclass
class Model(dualgraph.Model):
    terrain: mixture.Model = None
    scores: np.ndarray = None
    protection: np.ndarray = None
    response_gain: np.ndarray = None
    control: str = "both"

    def evaluate(self, x):
        old, info, mat, spatial, change = super().evaluate(x)
        mix, stability, _ = self.terrain.predict(hybrid._design(x))
        tied = TIED * (mix - old)
        step, support = _predict(x, self.scores, self.response_gain, self.control == "offset")
        values = neighbors._summarize(
            regional._directions(x), self.protection, 5.0, interpolate=True
        )
        brake = (1 + values[:, 1]) / (1 + values[:, 0])
        if self.control == "tied":
            step *= 0
        if self.control == "free":
            brake[:] = 1
        delta = components._bound(old + (tied + step) * brake[:, None]) - old
        diagnostic = np.column_stack(
            [
                info,
                _features(x)[0][:, 0],
                support,
                brake,
                stability,
                branches._rms(tied),
                branches._rms(step),
                branches._rms(delta),
            ]
        )
        return old + delta, diagnostic, mat, spatial, change + delta


def fit(colors, basis, confidence, tiles, report, normals):
    previous = dualgraph.fit(colors, basis, confidence, tiles, report, normals)
    if previous is None:
        return None
    use = confidence > 0
    c, x, w, t, n = colors[:, use], basis[use], confidence[use], tiles[use], normals[use]
    detail = {}
    design = hybrid._design(x)
    terrain = mixture.fit(c, design, w, t, detail)
    if terrain is None:
        return None
    old = previous.evaluate(x)[0]
    tied = TIED * (terrain.predict(design)[0] - old)
    anchor = c + old + previous.common(x)
    bank = _bank(c + old + tied, x, w)
    gain, blocks = _gain(c, x, w, t, n)
    step, support = _predict(x, bank, gain)
    proposal = tied + step
    fixed = np.zeros_like(proposal)
    geo = dualgraph._penalty(anchor, fixed, proposal, contrast._neighbours(n))
    near = dualgraph._penalty(anchor, fixed, proposal, dualgraph._chromatic(anchor))
    g = dualgraph._solve(0.5 + support * np.einsum("ij,j->i", _features(x)[0], gain), geo, near)
    mass = w * (0.1 + np.minimum(1, np.linalg.norm(proposal, axis=2).max(0) / neighbors.LIMIT))
    protection = np.column_stack([n, mass, mass * g])
    unit = np.ones_like(g)
    report.update(
        mixture_fit=detail,
        response_gain=gain.tolist(),
        response_blocks=np.asarray(blocks).tolist(),
        response_support=float(support.mean()),
        response_rms=float(branches._rms(step * g[:, None]).mean()),
        mixture_mean=float(TIED * g.mean()),
        mixture_geo_pairs=len(geo[0]),
        mixture_color_pairs=len(near[0]),
        mixture_geo_before=dualgraph._energy(unit, geo),
        mixture_geo_after=dualgraph._energy(g, geo),
        mixture_color_before=dualgraph._energy(unit, near),
        mixture_color_after=dualgraph._energy(g, near),
    )
    return Model(
        **vars(previous), terrain=terrain, scores=bank, protection=protection, response_gain=gain
    )
