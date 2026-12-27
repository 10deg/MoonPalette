"""Spatial evidence for Clementine increments, with protection for short colour vectors."""

from dataclasses import dataclass

import numpy as np

from . import contrast, prior, surface

TERMS = prior.TERMS
Context = prior.Context
RIDGE = 0.10
WIDTH = 8.0
LIMIT = 0.00024
MAX_GAIN = 0.025


def _directions(x):
    # Recover the same projected coordinates as joint.calibrate. The weights
    # in each soft class already include the shared illumination taper.
    fields = x[:, :100].reshape(len(x), 10, 10).sum(1)
    u, v = (fields[:, 1:3] / np.maximum(fields[:, 0:1], 1e-12)).T
    return np.column_stack([u, -v, np.sqrt(np.maximum(0, 1 - u * u - v * v))])


def _centers():
    x, y = np.mgrid[-1:1:17j, -1:1:17j].reshape(2, -1)
    x, y = x[x * x + y * y < 0.96], y[x * x + y * y < 0.96]
    return np.column_stack([x, y, np.sqrt(1 - x * x - y * y)])


def _kernel(a, b, width):
    d = np.maximum(0.0, 1 - contrast._product(a, b.T)) / np.radians(width) ** 2
    return np.maximum(np.exp(-d) - np.exp(-4.5), 0)


def _moments(weights, values):
    # One 2x2 second moment per date and spatial centre.
    products = values[:, :, :, None] * values[:, :, None, :]
    return np.stack([contrast._product(weights, v.reshape(len(v), 4)) for v in products]).reshape(
        len(values), len(weights), 2, 2
    )


def _filters(before, after, support):
    # Use the pooled axes, but only keep a component if *each* date improves
    # on that axis and the total out-of-fold prediction error also drops.
    delta = before - after
    _, axis = np.linalg.eigh(delta.mean(0))
    energy = np.trace(before, axis1=-2, axis2=-1)
    denom = np.maximum(energy, 1e-14)
    improvement = np.einsum("dnij,njk,nik->dnk", delta, axis, axis)
    score = (improvement / denom[:, :, None]).min(0)
    overall = ((energy - np.trace(after, axis1=-2, axis2=-1)) / denom).min(0)
    gain = MAX_GAIN * np.clip((score - 0.01) / 0.12, 0, 1)
    gain *= (support * np.clip((overall - 0.01) / 0.06, 0, 1))[:, None]
    return np.einsum("nik,nk,njk->nij", axis, gain, axis)


@dataclass
class Model(contrast.Model):
    shared: np.ndarray
    deleted: np.ndarray
    filters: np.ndarray
    brake: np.ndarray

    def components(self, x):
        predictors = prior.Model.predictors(x)
        raw = np.einsum("ij,jk->ik", predictors, self.shared)
        h = _kernel(_directions(x), _centers(), 5.0)
        h /= np.maximum(h.sum(1, keepdims=True), 1e-12)
        field = contrast._product(h, self.filters.reshape(len(self.filters), 4)).reshape(-1, 2, 2)
        step = np.einsum("mij,mj->mi", field, raw)
        # Evaluate block-deletion variability in the same supported directions.
        z = np.einsum("mp,bpk->bmk", predictors, self.deleted)
        z = np.einsum("mij,bmj->bmi", field, z)
        var = (len(z) - 1) * z.var(0).sum(1)
        power = np.sum(step**2, axis=1)
        certainty = power / (power + var + 1e-18)
        brake = np.einsum("ij,j->i", h, self.brake)
        return step, certainty, brake

    def common(self, x):
        step, certainty, brake = self.components(x)
        step *= (certainty * brake)[:, None]
        return step * (LIMIT / np.maximum(LIMIT, np.linalg.norm(step, axis=1)))[:, None]

    def predict(self, x):
        return super().predict(x[:, : len(TERMS)]) + self.common(x)


def _regional_evidence(x, c, w, groups, normals):
    y = c.mean(0)
    base = np.empty_like(y)
    extra = np.empty_like(y)
    deleted = []
    for g in np.unique(groups):
        held = groups == g
        a, b, r = x[~held], y[~held], w[~held]
        coef = prior._innovation(a, b, r)
        deleted.append(coef)
        base[held] = np.einsum("ij,jk->ik", x[held, :4], prior._transfer(a[:, :4], b, r))
        extra[held] = np.einsum("ij,jk->ik", x[held], coef)
    h = _kernel(_centers(), normals, WIDTH)
    weights = h * w
    mass = weights.sum(1)
    effective = mass**2 / np.maximum((weights**2).sum(1), 1e-12)
    blocks = np.stack([weights[:, groups == g].sum(1) for g in np.unique(groups)])
    diversity = mass**2 / np.maximum((blocks**2).sum(0), 1e-12)
    support = np.clip((effective - 24) / 50, 0, 1) * np.clip((diversity - 1.5) / 1.5, 0, 1)
    support *= np.clip((h.sum(1) - 6) / 28, 0, 1)
    residual = c - base
    field = _filters(_moments(weights, residual), _moments(weights, residual - extra), support)
    return np.stack(deleted), field


def _short_brake(model, x, colors, normals):
    # Local RMS budget on relative displacement, penalising rotation as
    # well as shrinkage. Use each edge's shorter reliable date as its scale.
    i, j, rel = contrast._near(colors)
    if not len(i):
        return np.zeros(len(model.filters))
    v = colors[:, i] - colors[:, j]
    lengths = np.linalg.norm(v, axis=2)
    short = np.where((rel > 0.16) & (rel <= 1), lengths, np.inf).min(0)
    delta = model.common(x)
    stress = np.linalg.norm(delta[i] - delta[j], axis=1) / np.maximum(short, 1e-9)
    h = _kernel(_centers(), normals, WIDTH)
    weights = h[:, i] + h[:, j]
    rms = np.sqrt(np.einsum("ij,j->i", weights, stress**2) / np.maximum(weights.sum(1), 1e-12))
    return np.minimum(1, 0.004 / np.maximum(rms, 1e-12))


def fit(colors, basis, confidence, tiles, report, normals, *, guard=True):
    diff = contrast.fit(
        colors,
        basis[:, : len(TERMS)],
        confidence,
        tiles,
        report,
        normals,
        radial=1.5 if guard else 1.0,
        ridge=RIDGE if guard else prior.RIDGE,
        protect_short=guard,
    )
    if diff is None:
        return None
    return shared_model(Model, diff, colors, basis, confidence, tiles, report, normals, guard)


def shared_model(model_type, diff, colors, basis, confidence, tiles, report, normals, guard=True):
    n = len(_centers())
    model = model_type(
        diff.coefficients, np.zeros((6, 2)), np.zeros((1, 6, 2)), np.zeros((n, 2, 2)), np.ones(n)
    )
    predictors = prior.Model.predictors(basis)
    use = (confidence > 0) & (predictors[:, 0] > 0.98)
    groups = (tiles[use] // 8 + 3 * tiles[use]) % 8
    _, counts = np.unique(groups, return_counts=True)
    report.update(
        spectral_sites=int(use.sum()),
        regions=n,
        active_regions=0,
        shared_rms=0.0,
        width_deg=WIDTH,
        shared_limit=LIMIT,
        max_gain=MAX_GAIN,
    )
    if use.sum() < 300 or len(counts) < 6 or use.sum() - counts.max() < 150:
        return model
    c = colors[:, use]
    x = predictors[use]
    _, w = surface.residuals(c, confidence[use])
    model.shared = prior._innovation(x, c.mean(0), w)
    model.deleted, model.filters = _regional_evidence(x, c, w, groups, normals[use])
    if guard:
        model.brake = _short_brake(model, basis[use], c, normals[use])
    raw, certainty, brake = model.components(basis[use])
    active = np.linalg.norm(model.filters, axis=(1, 2)) > 0
    supported = np.linalg.norm(raw, axis=1) > 1e-8
    step = model.common(basis[use])
    report.update(
        active_regions=int(active.sum()),
        shared_terms=list(prior.TRANSFER),
        shared_coefficients=model.shared.tolist(),
        deleted=model.deleted.tolist(),
        filters=model.filters.tolist(),
        brake=model.brake.tolist(),
        median_certainty=float(np.median(certainty[supported])) if supported.any() else 0.0,
        mean_brake=float(brake.mean()),
        shared_rms=float(np.sqrt(np.mean(np.sum(step**2, axis=1)))),
    )
    return model
