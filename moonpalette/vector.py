"""Blend the material increment with a local, two-dimensional residual forecast."""

from dataclasses import dataclass

import numpy as np

from . import components, contrast, material, regional, surface

Context = material.Context
TERMS = material.TERMS
RIDGE = material.RIDGE
WIDTH = 5.0
LIMIT = 0.00024


def _field(colors, base, normals, weights):
    # Coordinates, robust mass and a date-centred correction vector. Keep this
    # separate from the orbital library: no query colour enters either one.
    residual, w = surface.residuals(colors + base, weights)
    return np.column_stack([normals, w, residual.transpose(1, 0, 2).reshape(len(w), -1)])


def _local(query, field):
    """Compact spherical kernel. Estimate precision from directional scatter."""
    dates = (field.shape[1] - 4) // 2
    if not len(field) or not len(query):
        return np.zeros((dates, len(query), 2)), np.zeros((len(query), 3))
    v = field[:, 4:]
    power = np.sum(v * v, axis=1) / dates
    values = np.column_stack([np.ones(len(v)), power, v])
    blocks = []
    for start in range(0, len(query), 256):
        h = regional._kernel(query[start : start + 256], field[:, :3], WIDTH)
        h *= field[:, 3]
        summary = contrast._product(h, values)
        mass = summary[:, 0].copy()
        count = mass**2 / np.maximum(np.sum(h * h, axis=1), 1e-16)
        summary /= np.maximum(mass[:, None], 1e-12)
        signal = np.sum(summary[:, 2:] ** 2, axis=1) / dates
        scatter = np.maximum(0, summary[:, 1] - signal)
        # Correlated neighbours cannot buy unlimited precision. Cap effective
        # replication and reject kernels supported by only a handful of sites.
        noise = scatter / np.clip(count, 1, 8)
        precision = signal / (signal + noise + 0.00025**2)
        strength = precision * np.clip((count - 4) / 12, 0, 1) * np.clip(mass / 4, 0, 1)
        blocks.append(np.column_stack([mass, count, strength, summary[:, 2:]]))
    z = np.vstack(blocks)
    correction = z[:, 3:].reshape(-1, dates, 2).transpose(1, 0, 2)
    return correction - correction.mean(0), z[:, :3]


def _merge(step, local, confidence, mode):
    # One angle across the date-centred vectors. For two nights this is the
    # ordinary 2-D angle. The same coefficients apply to all dates.
    def length(x):
        return np.sqrt(np.mean(np.sum(x * x, axis=2), axis=0))

    size = length(step)
    distance = length(local)
    dot = np.mean(np.sum(step * local, axis=2), axis=0)
    cosine = np.clip(dot / np.maximum(size * distance, 1e-18), -1, 1)
    gate = confidence * np.maximum(cosine, 0)
    # A bounded projection toward the spatial estimate, never an independent
    # correction in an unsupported material or against the material direction.
    reach = np.minimum(LIMIT, 2 * size)
    other = local * np.minimum(0.10, reach / np.maximum(distance, 1e-12))[:, None]
    if mode == "gate":
        blend = step
    elif mode == "unsigned":
        gate = confidence
        blend = (step + other) / 2
    else:
        blend = (step + other) / 2
    return blend * gate[:, None], np.column_stack([cosine, gate])


@dataclass
class Model(components.Model):
    field: np.ndarray = None
    mode: str = "vector"

    def evaluate(self, x):
        base = contrast.Model(self.baseline).predict(x[:, : len(regional.TERMS)])
        material_step = contrast.Model(self.coefficients).predict(material.design(x)) - base
        z = self.trust(x)
        step = components._bound(base + material_step * z[:, 6:8]) - base
        local, support = _local(regional._directions(x), self.field)
        change, agreement = _merge(step, local, support[:, 2], self.mode)
        result = components._bound(base + change)
        return result, np.column_stack([support, agreement]), step, local, result - base

    def predict(self, x):
        return self.evaluate(x)[0] + self.common(x)


def fit(colors, basis, confidence, tiles, report, normals):
    model = components.fit(colors, basis, confidence, tiles, report, normals)
    if model is None:
        return None
    use = confidence > 0
    x = basis[use]
    base = contrast.Model(model.baseline).predict(x[:, : len(regional.TERMS)])
    field = _field(colors[:, use], base, normals[use], confidence[use])
    result = Model(**vars(model), field=field)
    _, info, step, _, _ = result.evaluate(x)
    active = np.linalg.norm(step, axis=2).max(0) > 1e-12
    report.update(
        spatial_width=WIDTH,
        increment_limit=LIMIT,
        agreement_fraction=float(np.mean(info[active, 3] > 0)) if active.any() else 0.0,
        spatial_gate=float(info[:, 4].mean()),
        spatial_confidence=float(info[:, 2].mean()),
    )
    return result
