"""Local mixtures of paired chroma, with prediction from orbital features only."""

from dataclasses import dataclass

import numpy as np

from . import (
    branches,
    components,
    contrast,
    dualgraph,
    hybrid,
    mixture,
    neighbors,
    regional,
    response,
)

Context = response.Context
TERMS = response.TERMS
RIDGE = response.RIDGE
TIED = response.TIED
LIMIT = response.LIMIT


def _probability(t):
    return 1 / (1 + np.exp(-np.clip(t, -24, 24)))


def _clusters(weight, z):
    """Two 2D Gaussian components per window, shared isotropic noise.

    Initialize along the local principal axis. A single diffuse population
    should give no increment, even though EM can always propose a split.
    """
    dot = contrast._product
    center = dot(weight, z)
    power = (z * z).sum(1)
    var = dot(weight, np.column_stack([z[:, 0] ** 2, z[:, 0] * z[:, 1], z[:, 1] ** 2]))
    xx, xy, yy = var.T
    a, b = center.T
    xx, xy, yy = xx - a * a, xy - a * b, yy - b * b
    theta = 0.5 * np.arctan2(2 * xy, xx - yy)
    spread = np.maximum(0, xx + yy)
    axis = np.column_stack([np.cos(theta), np.sin(theta)]) * np.sqrt(spread[:, None] * 0.5)
    left, right = center - axis, center + axis
    noise = np.maximum(0.25 * spread, 0.025)
    p = np.full(len(weight), 0.5)
    for _ in range(5):
        u = (right - left) / noise[:, None]
        intercept = np.log(p / (1 - p)) - 0.5 * ((left + right) * u).sum(1)
        high = weight * _probability(dot(u, z.T) + intercept[:, None])
        p = np.clip(high.sum(1), 1e-6, 1 - 1e-6)
        total = dot(high, z)
        right = total / p[:, None]
        left = (center - total) / (1 - p[:, None])
        scatter = (
            np.einsum("ij,j->i", weight, power) - p * (right**2).sum(1) - (1 - p) * (left**2).sum(1)
        )
        noise = np.maximum(0.5 * scatter, 0.025)
    distance = np.linalg.norm(right - left, axis=1) / np.sqrt(noise)
    return high, p, distance


def _bank(c, x, w):
    """Separate local mean from a bounded contrast between two responses."""
    strata, template, taper = response._features(x)
    centers = regional._centers()
    k = regional._kernel(centers, regional._directions(x), response.WIDTH)
    pooled = c.mean(0)
    mid = np.median(pooled, axis=0)
    scale = np.maximum(1.4826 * np.median(abs(pooled - mid), axis=0), 0.002)
    z = np.clip((pooled - mid) / scale, -2.5, 2.5)
    delta = components._bound(pooled - c).transpose(1, 0, 2).reshape(len(x), -1)
    banks = []
    for fraction in strata.T:
        weight = k * (w * taper * fraction)
        mass = weight.sum(1)
        weight /= np.maximum(mass[:, None], 1e-12)
        count = 1 / np.maximum((weight**2).sum(1), 1e-12)
        support = np.clip((count - 8) / 32, 0, 1) * np.clip(mass / 12, 0, 1)
        high, p, distance = _clusters(weight, z)
        mean = contrast._product(weight, delta)
        difference = (contrast._product(high, delta) - p[:, None] * mean) / (p * (1 - p))[:, None]
        # Estimate component membership from an independent template. A
        # diagonal noise floor prevents sharp changes at a template boundary.
        t = contrast._product(weight, template)
        s = contrast._product(high, template)
        a, b = (t - s) / (1 - p[:, None]), s / p[:, None]
        variance = (
            contrast._product(weight, template**2) - (1 - p[:, None]) * a * a - p[:, None] * b * b
        )
        coef = (b - a) / (np.maximum(variance, 0) + 0.12)
        bias = np.log(p / (1 - p)) - 0.5 * ((a + b) * coef).sum(1)
        prob = _probability(contrast._product(coef, template.T) + bias[:, None])
        avg = (weight * prob).sum(1)
        # Require separated chroma, two supported populations and actual
        # template discrimination. Center the increment on the fitted mean.
        separation = np.clip((distance - 2) / 2, 0, 1)
        coverage = np.clip((np.minimum(p, 1 - p) * count - 5) / 15, 0, 1)
        info = np.clip(((high - p[:, None] * weight) * prob).sum(1) / (p * (1 - p)), 0, 1)
        gate = separation * coverage * np.sqrt(info)
        banks.append(
            np.column_stack([support, gate, p, distance, coef, bias, avg, mean, difference])
        )
    return np.stack(banks)


def _predict(x, bank, gain):
    strata, template, taper = response._features(x)
    n = regional._directions(x)
    centers = regional._centers()
    nights = (bank.shape[-1] - 8) // 4
    parts = np.zeros((2, nights, len(x), 2))
    support = np.zeros((len(x), 2))
    for start in range(0, len(x), 512):
        idx = slice(start, start + 512)
        kernel = regional._kernel(n[idx], centers, response.WIDTH)
        kernel /= np.maximum(kernel.sum(1, keepdims=True), 1e-12)
        for j, rows in enumerate(bank):
            w = kernel * rows[:, 0] * (strata[idx, j] * taper[idx])[:, None]
            prob = _probability(contrast._product(template[idx], rows[:, 4:6].T) + rows[:, 6])
            contrast_weight = w * rows[:, 1]
            support[idx, 0] += w.sum(1)
            support[idx, 1] += contrast_weight.sum(1)
            for h, (weights, step) in enumerate(
                zip((w, contrast_weight * (prob - rows[:, 7])), np.split(rows[:, 8:], 2, axis=1))
            ):
                v = contrast._product(weights, step)
                parts[h, :, idx] += gain[h, j] * v.reshape(-1, nights, 2).transpose(1, 0, 2)
    return parts, support


def _cap(step):
    length = np.linalg.norm(step, axis=2).max(0)
    return step * (LIMIT / np.maximum(length, LIMIT))[:, None]


def _gain(c, x, w, t, n):
    """Measure the extra value of modes over offsets on the same held blocks."""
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
        terrain = mixture.fit(c[:, train], design[train], *args)
        if base is None or terrain is None:
            continue
        y = c + (1 - TIED) * base.predict(x[:, :102]) + TIED * terrain.predict(design)[0]
        bank = _bank(y[:, train], x[train], w[train])
        parts, support = _predict(x[~train], bank, np.full((2, 2), 0.20))
        err = y[:, ~train] - y[:, ~train].mean(0)
        score = []
        for h, trial in enumerate(parts):
            diff = branches._rms(err) - branches._rms(err + trial)
            weights = response._features(x[~train])[0].T * (w[~train] * support[:, h])
            score.append(
                np.einsum("ij,j->i", weights, diff)
                / np.maximum(
                    np.einsum("ij,j->i", weights, np.maximum(branches._rms(trial), 0.00001)), 1e-12
                )
            )
            err = err + trial
        values.append(score)
    if len(values) < 3:
        return np.zeros((2, 2)), values
    lower = np.mean(values, axis=0) - 0.5 * np.std(values, axis=0, ddof=1) / np.sqrt(len(values))
    gain = 0.30 * np.clip(lower / 0.20, 0, 1)
    gain[1] = np.minimum(gain[1], gain[0])
    return gain, values


@dataclass
class Model(response.Model):
    def evaluate(self, x):
        old, info, mat, spatial, change = dualgraph.Model.evaluate(self, x)
        mix, stability, _ = self.terrain.predict(hybrid._design(x))
        tied = TIED * (mix - old)
        (offset, mode), support = _predict(x, self.scores, self.response_gain)
        values = neighbors._summarize(
            regional._directions(x), self.protection, 5.0, interpolate=True
        )
        brake = (1 + values[:, 1]) / (1 + values[:, 0])
        if self.control == "offset":
            mode *= 0
        elif self.control == "free":
            brake[:] = 1
        elif self.control == "tied":
            offset *= 0
            mode *= 0
        step = _cap(offset + mode)
        delta = components._bound(old + (tied + step) * brake[:, None]) - old
        diagnostic = np.column_stack(
            [
                info,
                response._features(x)[0][:, 0],
                support[:, 0],
                brake,
                stability,
                branches._rms(tied),
                branches._rms(step),
                branches._rms(delta),
                support[:, 1],
                branches._rms(mode),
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
    parts, support = _predict(x, bank, gain)
    step = _cap(parts.sum(0))
    proposal = tied + step
    fixed = np.zeros_like(proposal)
    geo = dualgraph._penalty(anchor, fixed, proposal, contrast._neighbours(n))
    near = dualgraph._penalty(anchor, fixed, proposal, dualgraph._chromatic(anchor))
    # Give short chromatic edges extra influence relative to fidelity.
    near = (*near[:2], *(3 * v for v in near[2:]))
    g = dualgraph._solve(
        0.35 + support[:, 0] * np.einsum("ij,j->i", response._features(x)[0], gain[0]), geo, near
    )
    mass = w * (0.1 + np.minimum(1, np.linalg.norm(proposal, axis=2).max(0) / neighbors.LIMIT))
    protection = np.column_stack([n, mass, mass * g])
    unit = np.ones_like(g)
    report.update(
        mixture_fit=detail,
        response_gain=gain.tolist(),
        response_blocks=np.asarray(blocks).tolist(),
        response_support=float(support[:, 0].mean()),
        mode_support=float(support[:, 1].mean()),
        mode_windows=int((bank[:, :, 1] > 0).sum()),
        mode_rms=float(branches._rms(parts[1] * g[:, None]).mean()),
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
