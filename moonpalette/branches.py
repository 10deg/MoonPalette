"""Partial pooling of out-of-block gains for terrain and shared interactions."""

from dataclasses import dataclass

import numpy as np

from . import (
    components,
    contrast,
    coverage,
    dualgraph,
    hybrid,
    mixture,
    neighbors,
    regional,
    relief,
)

Context = dualgraph.Context
TERMS = dualgraph.TERMS
RIDGE = dualgraph.RIDGE
BLOCKS = coverage.BLOCKS
MAX_SHARE = hybrid.MAX_SHARE


def _parts(model, design, baseline):
    """Split the *change* from the base, retaining the joint jackknife and cap."""
    full, stability, _ = model.predict(design)
    raw = np.einsum("mp,pnk->nmk", design, model.coefficients)
    shared = np.einsum("mp,pnk->nmk", design[:, 100:], model.coefficients[100:])
    factor = relief.GAIN * stability
    step = factor[:, None] * (raw - raw.mean(0))
    maximum = np.linalg.norm(step, axis=2).max(0)
    factor *= relief.LIMIT / np.maximum(maximum, relief.LIMIT)
    shared = (shared - shared.mean(0)) * factor[:, None]
    # The 0.25 prediction already models terrain. Replace it only once.
    return full - baseline - shared, shared, stability


def _rms(z):
    return np.sqrt(np.mean(np.sum(z * z, axis=-1), axis=0))


def _marginal(residual, baseline, local, shared):
    """Average both orders of adding the two terms to avoid favouring the first."""

    def cost(step):
        return _rms(residual + components._bound(step))

    before, after = cost(baseline), cost(baseline + local + shared)
    gap = cost(baseline + shared) - cost(baseline + local)
    return np.column_stack([before - after + gap, before - after - gap]) * 0.5


def _library(c, x, w, t, n):
    group = (t // 8 + 3 * t) % BLOCKS
    design = hybrid._design(x)
    rows = []
    for g in range(BLOCKS):
        held = group == g
        if not held.any():
            continue
        train = ~held
        base = contrast.fit(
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
        candidate = mixture.fit(c[:, train], design[train], w[train], t[train], {})
        if base is None or candidate is None:
            continue
        old = base.predict(x[held, :102])
        local, shared, _ = _parts(candidate, design[held], old)
        residual = c[:, held] - c[:, held].mean(0)
        gain = _marginal(residual, old, local, shared)
        # Aggregate gains in colour units rather than averaging ratios that
        # give a microscopic displacement the same vote as a large one.
        size = np.column_stack([_rms(local), _rms(shared)])
        block = np.eye(BLOCKS)[group[held]] * w[held, None]
        rows.append(
            np.column_stack(
                [
                    hybrid._features(x[held]),
                    block,
                    *[block * v[:, None] for v in np.column_stack([gain, size]).T],
                ]
            )
        )
    return np.vstack(rows) if rows else np.empty((0, 6 + 5 * BLOCKS))


def _stats(library):
    sums = library[:, 6:].sum(0).reshape(5, BLOCKS)
    w = sums[0]
    if (w > 0).sum() < 2:
        return np.zeros(2), np.zeros(2)
    fraction = w / w.sum()
    values = sums[1:3] / np.maximum(sums[3:], np.maximum(w * 0.0001, 1e-12))
    mean = values @ fraction
    variance = ((values - mean[:, None]) ** 2) @ fraction
    return mean, np.sqrt(variance / max(1, 1 / (fraction @ fraction) - 1))


def _local(z, library):
    support, mean, error = coverage._moments(z, library)
    scale = np.maximum(mean[:, 2:], 0.0001)
    return support[:, 1:4], mean[:, :2] / scale, error[:, :2] / scale


def _pool(library):
    """Use regional heterogeneity only if it predicts another block's gains."""
    num, den = np.zeros(2), np.zeros(2)
    for g in range(BLOCKS):
        held = library[:, 6 + g] > 0
        if not held.any() or not (~held).any():
            continue
        train = library[~held]
        test = library[held]
        mean, _ = _stats(train)
        support, local, _ = _local(test[:, :6], train)
        step = (local - mean) * support[:, 2:3]
        w = test[:, 6 + g, None]
        actual = test[:, 6 + BLOCKS + g :: BLOCKS]
        truth = actual[:, :2] / np.maximum(actual[:, 2:], 0.0001 * w)
        num += np.sum(w * step * (truth - mean), axis=0)
        den += np.sum(w * (step**2 + 0.04**2), axis=0)
    return np.clip(num / np.maximum(den, 1e-12), 0, 1)


def _weight(mu, se):
    gain = np.maximum(mu - 0.35 * se, 0)
    return MAX_SHARE * gain / (gain + se + 0.08)


def _proposal(x, library, pool):
    support, mu, se = _local(hybrid._features(x), library)
    avg, err = _stats(library)
    # Shrink local gain estimates, not signed chroma vectors.
    amount = pool * support[:, 2:3]
    weight = _weight(avg + amount * (mu - avg), err + amount * (se - err))
    return np.column_stack([support, mu, se, weight])


def _mix(old, local, shared, weight):
    return components._bound(old + weight[:, 0:1] * local + weight[:, 1:2] * shared) - old


@dataclass
class Model(dualgraph.Model):
    terrain: mixture.Model = None
    scores: np.ndarray = None
    protection: np.ndarray = None
    pool: np.ndarray = None
    constant: np.ndarray = None
    control: str = "both"

    def evaluate(self, x):
        old, info, mat, spatial, change = super().evaluate(x)
        local, shared, stability = _parts(self.terrain, hybrid._design(x), old)
        score = _proposal(x, self.scores, self.pool)
        values = neighbors._summarize(
            regional._directions(x), self.protection, 5.0, interpolate=True
        )
        brake = (1 + values[:, 1]) / (1 + values[:, 0])
        weight = score[:, 7:9] * brake[:, None]
        if self.control == "free":
            weight = score[:, 7:9]
        elif self.control == "constant":
            weight = np.broadcast_to(self.constant, weight.shape)
        elif self.control == "tied":
            weight = np.broadcast_to(weight.mean(1, keepdims=True), weight.shape)
        elif self.control == "local":
            weight[:, 1] = 0
        elif self.control == "shared":
            weight[:, 0] = 0
        delta = _mix(old, local, shared, weight)
        diagnostic = np.column_stack(
            [
                info,
                score,
                brake,
                weight,
                stability,
                np.linalg.norm(delta, axis=2).max(0),
                _rms(local),
                _rms(shared),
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
    terrain = mixture.fit(c, hybrid._design(x), w, t, detail)
    if terrain is None:
        return None
    scores = _library(c, x, w, t, n)
    pool = _pool(scores)
    score = _proposal(x, scores, pool)
    old = previous.evaluate(x)[0]
    local, shared, _ = _parts(terrain, hybrid._design(x), old)
    proposal = _mix(old, local, shared, score[:, 7:9])
    anchor = c + old + previous.common(x)
    fixed = np.zeros_like(proposal)
    geo = dualgraph._penalty(anchor, fixed, proposal, contrast._neighbours(n))
    near = dualgraph._penalty(anchor, fixed, proposal, dualgraph._chromatic(anchor))
    fidelity = 0.25 + score[:, 7:9].mean(1) / MAX_SHARE
    g = dualgraph._solve(fidelity, geo, near)
    mass = w * (0.1 + np.minimum(1, np.linalg.norm(proposal, axis=2).max(0) / neighbors.LIMIT))
    protection = np.column_stack([n, mass, mass * g])
    weight = score[:, 7:9] * g[:, None]
    size = np.column_stack([_rms(local), _rms(shared)])
    constant = (weight * size).sum(0) / np.maximum(size.sum(0), 1e-16)
    unit = np.ones_like(g)
    mu, se = _stats(scores)
    report.update(
        mixture_fit=detail,
        mixture_support=len(scores),
        branch_gain=mu.tolist(),
        branch_error=se.tolist(),
        branch_pool=pool.tolist(),
        branch_constant=constant.tolist(),
        branch_mean=weight.mean(0).tolist(),
        branch_proposed=score[:, 7:9].mean(0).tolist(),
        mixture_geo_pairs=len(geo[0]),
        mixture_color_pairs=len(near[0]),
        mixture_geo_before=dualgraph._energy(unit, geo),
        mixture_geo_after=dualgraph._energy(g, geo),
        mixture_color_before=dualgraph._energy(unit, near),
        mixture_color_after=dualgraph._energy(g, near),
    )
    return Model(
        **vars(previous),
        terrain=terrain,
        scores=scores,
        protection=protection,
        pool=pool,
        constant=constant,
    )
