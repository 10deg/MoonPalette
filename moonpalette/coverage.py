"""Trust the additional material response only where similar terrain predicts well."""

from dataclasses import dataclass

import numpy as np

from . import contrast, material, regional

Context = material.Context
TERMS = material.TERMS
RIDGE = material.RIDGE
SCALES = (0.35, 0.50, 0.50, 0.85, 0.35, 0.65)
BLOCKS = 4


def features(x):
    """Six fixed units in the normalized orbital feature space, without position."""
    t = x[:, :100].reshape(len(x), 10, 10).sum(1)
    z = np.column_stack([x[:, 100:102], t[:, [3, 6, 7, 9]]])
    return z / np.maximum(t[:, :1], 1e-8) / SCALES


def _moments(z, library):
    # Columns per group carry the total weight and the signed predictive gain.
    # A compact kernel prevents a multitude of distant examples faking coverage.
    axes = (library.shape[1] - 6) // BLOCKS - 1
    if not len(library) or not len(z):
        return np.zeros((len(z), 4)), np.zeros((len(z), axes)), np.zeros((len(z), axes))
    a = library[:, :6].astype("f")
    summary = library[:, 6:].astype("f")
    power = np.sum(a * a, axis=1)
    output = []
    for start in range(0, len(z), 256):
        q = z[start : start + 256].astype("f")
        d = contrast._product(q, a.T)
        d *= -2
        d += power
        d += np.sum(q * q, axis=1, keepdims=True)
        near = (d < 1.5**2).sum(1)
        weights = np.clip(1 - d / 2.5**2, 0, 1) ** 2
        sums = contrast._product(weights, summary).astype(float)
        w, *values = np.split(sums, axes + 1, axis=1)
        mass = w.sum(1)
        share = w / np.maximum(mass[:, None], 1e-10)
        groups = 1 / np.maximum(np.sum(share**2, axis=1), 0.25)
        groups[mass < 1e-9] = 0
        coverage = np.clip((mass - 3) / 24, 0, 1) * np.clip((groups - 1.5) / 1.5, 0, 1)
        # Standard error between held groups, not between correlated pixels.
        row = [near, mass, groups, coverage]
        for value in values:
            mean = value.sum(1) / np.maximum(mass, 1e-10)
            variance = (share * (value / np.maximum(w, 1e-10) - mean[:, None]) ** 2).sum(1)
            error = np.sqrt(variance / np.maximum(groups - 1, 1))
            row.extend([mean, error])
        output.append(np.column_stack(row))
    a = np.vstack(output)
    return a[:, :4], a[:, 4::2], a[:, 5::2]


def _support(z, library):
    support, mean, error = _moments(z, library)
    return np.column_stack([support, np.clip((mean - error) / 0.25, 0, 1)])


@dataclass
class Model(material.Model):
    baseline: np.ndarray
    library: np.ndarray
    use_density: bool = True
    use_confidence: bool = True

    def trust(self, x):
        values = _support(features(x), self.library)
        gate = np.clip((x[:, 102] - 0.7) / 0.28, 0, 1)
        if self.use_density:
            gate *= values[:, 3]
        if self.use_confidence:
            gate *= values[:, 4]
        return np.column_stack([values, gate])

    def predict(self, x):
        base = contrast.Model(self.baseline).predict(x[:, : len(regional.TERMS)])
        proposal = contrast.Model(self.coefficients).predict(material.design(x))
        gate = self.trust(x)[:, -1]
        # One convex weight shared across dates and chroma axes. Never change
        # the common field, the differential cap, or the saturation scale.
        return base + gate[:, None] * (proposal - base) + self.common(x)


def _fit_pair(c, x, w, t, n, report):
    base = contrast.fit(c, x[:, :102], w, t, {}, n, ridge=RIDGE, radial=1.5, protect_short=True)
    extra = contrast.fit(
        c,
        material.design(x),
        w,
        t,
        report,
        n,
        ridge=RIDGE,
        radial=1.5,
        protect_short=True,
        short_weight=0.8,
        order=material._order(x, 0.35),
    )
    return base, extra


def _library(c, x, w, t, n, *, by_axis=False):
    groups = (t // 8 + 3 * t) % BLOCKS
    rows = []
    for g in range(BLOCKS):
        train = groups != g
        held = (~train) & (x[:, 102] > 0.98)
        if not held.any():
            continue
        base, extra = _fit_pair(c[:, train], x[train], w[train], t[train], n[train], {})
        if base is None or extra is None:
            continue
        old = base.predict(x[held, :102])
        new = extra.predict(material.design(x[held]))
        y = c[:, held] - c[:, held].mean(0)

        def rms(v):
            return np.sqrt(np.mean(np.sum(v * v, axis=2), axis=0))

        # Bounded directional utility. Very small differences give weak evidence.
        gain = (rms(y + old) - rms(y + new)) / np.maximum(rms(old - new), 0.00005)
        mass = np.eye(BLOCKS)[groups[held]] * np.minimum(1, w[held, None] / 0.5)
        parts = [features(x[held]), mass, mass * gain[:, None]]
        if by_axis:

            def axis_rms(v):
                return np.sqrt(np.mean(v * v, axis=0))

            difference = axis_rms(y + old) - axis_rms(y + new)
            utility = difference / np.maximum(axis_rms(old - new), 0.00005)
            parts.extend(mass * score[:, None] for score in utility.T)
        rows.append(np.column_stack(parts))
    return np.vstack(rows) if rows else np.empty((0, 6 + (4 if by_axis else 2) * BLOCKS))


def fit(colors, basis, confidence, tiles, report, normals):
    use = confidence > 0
    c, x, w, t, n = colors[:, use], basis[use], confidence[use], tiles[use], normals[use]
    base, extra = _fit_pair(c, x, w, t, n, report)
    if base is None or extra is None:
        return None
    common = regional.shared_model(material.Model, extra, c, x, w, t, report, n)
    model = Model(**vars(common), baseline=base.coefficients, library=_library(c, x, w, t, n))
    trust = model.trust(x)
    report.update(
        training_library=len(model.library),
        coverage_mean=float(trust[:, 3].mean()),
        confidence_mean=float(trust[:, 4].mean()),
        weight_mean=float(trust[:, 5].mean()),
        active_fraction=float(np.mean(trust[:, 5] > 0)),
        blocks=BLOCKS,
        feature_scales=list(SCALES),
    )
    return model
