"""Blend the terrain mixture into the dual graph using held-block evidence."""

from dataclasses import dataclass

import numpy as np

from . import contrast, coverage, dualgraph, mixture, neighbors, regional

Context = dualgraph.Context
TERMS = dualgraph.TERMS
RIDGE = dualgraph.RIDGE
MAX_SHARE = 0.60


def _design(x):
    # The ten local experts contain the shared terrain predictors multiplied
    # by membership and taper. Divide out exactly one taper in each product.
    local = x[:, :100]
    t = local.reshape(len(x), 10, 10).sum(1)
    modifiers = t[:, [1, 2, 8, 9]] / np.maximum(t[:, :1], 1e-12)
    return np.column_stack([local, mixture._cross(t[:, 3:8], modifiers)])


def _features(x):
    t = x[:, :100].reshape(len(x), 10, 10).sum(1)
    # Use the predictors of the mixture itself, including both template axes.
    return (
        t[:, [3, 5, 6, 7, 8, 9]] / np.maximum(t[:, :1], 1e-12) / [0.55, 1.2, 0.85, 0.45, 0.75, 0.7]
    )


def _library(c, x, w, t, n):
    """Refit both differential predictors, with no colours from the held tiles."""
    group = (t // 8 + 3 * t) % coverage.BLOCKS
    design = _design(x)
    rows = []
    for g in range(coverage.BLOCKS):
        train = group != g
        if train.all():
            continue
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
        held = ~train
        old = base.predict(x[held, :102])
        alt = candidate.predict(design[held])[0]
        residual = c[:, held] - c[:, held].mean(0)

        def rms(value):
            return np.sqrt(np.mean(np.sum(value**2, axis=2), axis=0))

        effect = rms(alt - old)
        utility = (rms(residual + old) - rms(residual + alt)) / np.maximum(effect, 0.0001)
        block = (
            np.eye(coverage.BLOCKS)[group[held]]
            * (w[held] * np.minimum(effect / 0.0002, 1))[:, None]
        )
        rows.append(np.column_stack([_features(x[held]), block, block * utility[:, None]]))
    return np.vstack(rows) if rows else np.empty((0, 14))


def _share(x, library):
    support, mean, error = coverage._moments(_features(x), library)
    mu, se = mean[:, 0], error[:, 0]
    gain = np.maximum(0, mu - 0.35 * se)
    share = MAX_SHARE * support[:, 3] * gain / (gain + se + 0.08)
    return np.column_stack([support[:, 1:4], mu, se, share])


@dataclass
class Model(dualgraph.Model):
    terrain: mixture.Model = None
    scores: np.ndarray = None
    protection: np.ndarray = None
    control: str = "both"
    constant: float = 0.0

    def evaluate(self, x):
        old, info, mat, local, change = super().evaluate(x)
        alt, stability, _ = self.terrain.predict(_design(x))
        score = _share(x, self.scores)
        values = neighbors._summarize(
            regional._directions(x), self.protection, 5.0, interpolate=True
        )
        index = {"geo": 2, "color": 3}.get(self.control, 1)
        brake = (1 + values[:, index]) / (1 + values[:, 0])
        share = score[:, 5] * brake
        if self.control == "free":
            share = score[:, 5]
        elif self.control == "constant":
            share = np.full(len(x), self.constant)
        delta = share[:, None] * (alt - old)
        diagnostic = np.column_stack(
            [info, score, brake, share, stability, np.linalg.norm(delta, axis=-1).max(0)]
        )
        return old + delta, diagnostic, mat, local, change + delta


def fit(colors, basis, confidence, tiles, report, normals):
    previous = dualgraph.fit(colors, basis, confidence, tiles, report, normals)
    if previous is None:
        return None
    use = confidence > 0
    c, x, w, t, n = colors[:, use], basis[use], confidence[use], tiles[use], normals[use]
    detail = {}
    terrain = mixture.fit(c, _design(x), w, t, detail)
    if terrain is None:
        return None
    scores = _library(c, x, w, t, n)
    score = _share(x, scores)
    old = previous.evaluate(x)[0]
    alt = terrain.predict(_design(x))[0]
    proposal = (alt - old) * score[:, 5:6]
    anchor = c + old + previous.common(x)
    fixed = np.zeros_like(proposal)
    geo = dualgraph._penalty(anchor, fixed, proposal, contrast._neighbours(n))
    near = dualgraph._penalty(anchor, fixed, proposal, dualgraph._chromatic(anchor))
    fidelity = 0.75 + 2 * score[:, 5] / MAX_SHARE
    g = dualgraph._solve(fidelity, geo, near)
    unit = np.ones_like(g)
    amplitude = np.linalg.norm(alt - old, axis=2).max(0)
    mass = w * (0.1 + np.minimum(1, amplitude * score[:, 5] / neighbors.LIMIT))
    protection = np.column_stack([n, mass, mass * g])
    if report.get("passed"):
        protection = np.column_stack(
            [
                protection,
                mass * dualgraph._solve(fidelity, geo),
                mass * dualgraph._solve(fidelity, near),
            ]
        )
    weight = g * score[:, 5]
    constant = float((weight * amplitude).sum() / max(amplitude.sum(), 1e-16))
    report.update(
        mixture_fit=detail,
        mixture_support=len(scores),
        mixture_proposed=float(score[:, 5].mean()),
        mixture_mean=float(weight.mean()),
        mixture_active=int((weight > 0).sum()),
        mixture_constant=constant,
        mixture_geo_pairs=len(geo[0]),
        mixture_color_pairs=len(near[0]),
        mixture_geo_before=dualgraph._energy(unit, geo),
        mixture_geo_after=dualgraph._energy(g, geo),
        mixture_color_before=dualgraph._energy(unit, near),
        mixture_color_after=dualgraph._energy(g, near),
    )
    return Model(
        **vars(previous), terrain=terrain, scores=scores, protection=protection, constant=constant
    )
