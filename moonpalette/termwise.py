"""Shrink terrain terms by repeatable incremental benefit on training tiles."""

import numpy as np

from . import relief, surface

TERMS = ("local−regional", "bright", "dark", *relief.TERMS[3:])


class Context(relief.Context):
    @staticmethod
    def common(a, b, h, r):
        # The earlier passes already estimate white balance. No extra intercept
        # or nonzero quadratic offset at the middle of the albedo range.
        return [3 * (a - b), np.maximum(b, 0), np.minimum(b, 0), r, h, a * r, a * h]


def _evidence(colors, x, confidence, tiles, partition):
    """Marginal reduction in squared residual when adding one term back.

    Hold out whole tiles for this auxiliary ridge regression. Earlier calibration
    stages are fixed here, then refitted independently for outer validation.
    """
    parts = np.zeros((*x.shape, 2))
    for group in range(4):
        train = partition != group
        if train.all():
            continue
        coeff = relief.fit(colors[:, train], x[:, train], confidence[train])
        if coeff is None:
            return None
        parts[:, ~train] = x[:, ~train, :, None] * coeff[:, None]
    parts -= parts.mean(axis=0)
    parts *= relief.GAIN
    target, w = surface.residuals(colors, confidence)
    err = target - parts.sum(axis=2)
    # Unsaturated additive predictor for attribution; apply the original common
    # norm cap to the recombined prediction before validation and in rendering.
    benefit = 2 * np.einsum("nmpk,nmk->mp", parts, err) + np.sum(parts**2, axis=(0, 3))
    return np.stack([(benefit[tiles == t] * w[tiles == t, None]).sum(0) for t in np.unique(tiles)])


def fit(colors, basis, confidence, tiles, report):
    good = confidence > 0
    labels = tiles[good]
    if len(np.unique(labels)) < 12:
        return None
    x = basis[:, good]
    c = colors[:, good]
    w = confidence[good]
    # Two spatial blocking scales. Average repeated evidence for the same
    # tile before computing the support; they are not independent replicates.
    partitions = [(labels // 8 + 2 * labels) % 4, (labels // 16 + 2 * ((labels % 8) // 2)) % 4]
    evidence = []
    for partition in partitions:
        if len(np.unique(partition)) < 3:
            return None
        scores = _evidence(c, x, w, labels, partition)
        if scores is None:
            return None
        evidence.append(scores)
    pooled = np.mean(evidence, axis=0)
    signed = pooled.sum(0) / np.sqrt((pooled**2).sum(0) + 1e-23)
    positive = np.maximum(0, signed) ** 2
    # Preserve a weak terrain prior. Contrast and lighting terms must earn
    # their full contribution. All dates and both channels use one gate per term.
    prior = np.array([0] + [0.25] * 6 + [0] * 5)
    cost = np.array([0.5] * 7 + [1.0] * 5)
    weights = prior + (1 - prior) * positive / (positive + cost)
    coeff = relief.fit(c, x, w)
    report.update(
        term_support=signed.tolist(),
        term_weights=weights.tolist(),
        ungated_coefficients=coeff.tolist(),
        tiles_used=len(pooled),
    )
    return coeff * weights[:, None]
