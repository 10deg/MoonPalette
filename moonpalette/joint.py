"""Multi-epoch relative lunar colour calibration on common selenographic samples."""

import csv
import io
from copy import copy
from dataclasses import dataclass

import cv2
import numpy as np

from . import (
    branches,
    components,
    contrast,
    coverage,
    direction,
    dualgraph,
    hybrid,
    material,
    mixture,
    modes,
    neighbors,
    rangefield,
    regional,
    relief,
    response,
    robust,
    surface,
    termwise,
    vector,
)
from . import prior as spectral
from .analysis import local_level, subtract
from .geometry import _sample, sampling_grid
from .matching import _contrast, anchor, disc_basis


def _norm(x):
    return np.linalg.norm(x, axis=-1)


def _scatter(colors):
    """RMS pairwise discrepancy at each site. For two epochs this is their distance."""
    return np.sqrt(2 * np.var(colors, axis=0, ddof=1).sum(axis=1))


def _robust(errors):
    return np.minimum(1, (1.5 * np.median(errors, axis=-1, keepdims=True) + 1e-6) / (errors + 1e-6))


def _design(frame, model, lon, lat, *, legacy=False):
    pose = model["pose"]
    raw, good, coords = _sample(frame, pose, lon, lat)
    geometry = model["field_geometry"]
    if not geometry:
        mat = np.asarray(pose["transform"])
        size = np.array(frame.body.shape[::-1])
        geometry = np.r_[
            2 * (mat[:, 2] + 0.5) / size - 1, 2 * np.linalg.norm(mat[0, :2]) / size
        ].tolist()
    b = disc_basis(coords, frame.body.shape, geometry)
    level = local_level(subtract(frame.rgb, frame.plane), frame.peak, max(frame.body.shape))
    light = cv2.remap(level, coords.astype("f")[:, None, :], None, cv2.INTER_LINEAR)
    xy = b[:, :2]
    field = np.column_stack([b, light, xy * light])
    c = raw - model["center"]
    base = np.einsum("ij,jk->ik", c, model["matrix"]) + model["target"]
    if model["field"]:
        base += np.clip(
            np.einsum("ij,jk->ik", field[:, : len(model["field"])], model["field"]), -0.15, 0.15
        )
    if legacy:
        return base, np.column_stack([xy, light, xy * light, c, np.ones(len(c))]), good, geometry
    # Separate the already calibrated chroma from its smooth field. This avoids
    # trying to infer the shape of the independent correction from raw RGB again.
    smooth = base - np.einsum("ij,jk->ik", c, model["matrix"])
    design = np.column_stack([xy, light, base, smooth, np.ones(len(c))])
    return base, design, good, geometry


def _dark_pairs(base, design, tiles):
    """Contrasts of the dim quartile in each tile, using common sites on all dates."""
    groups = []
    for tile in np.unique(tiles):
        idx = np.flatnonzero(tiles == tile)
        if len(idx) >= 8:
            light = design[:, idx, 2].mean(0)
            groups.append(idx[light <= np.percentile(light, 25)])
    if len(groups) < 4:
        return None
    i, j = np.triu_indices(len(groups), 1)

    def differences(x):
        means = np.stack([x[:, idx].mean(1) for idx in groups], axis=1)
        return means[:, i] - means[:, j]

    colors = differences(base)
    length = _norm(colors.mean(0))
    # Ignore near-neutral differences and pairs whose directions disagree.
    keep = (
        (length > max(1e-6, 0.5 * np.median(length)))
        & (length > 0.93 * _norm(colors).mean(0))
        & (_norm(colors).min(0) > 1e-6)
    )
    if keep.sum() < 6:
        return None
    return colors[:, keep], differences(design)[:, keep]


def _near_pairs(base, design, cells, *, stratified=False):
    """Dim sites in finer geographic cells. Select by distance, not direction."""
    light = design[:, :, 2].mean(0)
    if stratified:
        # Keep separate representatives of different albedos in the same cell.
        # The common cut points and cell membership use training sites only.
        band = np.searchsorted(np.percentile(light, [25, 50, 75]), light)
        cells = 4 * cells + band
        eligible = np.ones(len(light), dtype=bool)
    else:
        eligible = light <= np.median(light)
    groups = []
    for cell in np.unique(cells[eligible]):
        idx = np.flatnonzero(eligible & (cells == cell))
        if len(idx) >= 4:
            groups.append(idx)
    if len(groups) < 4:
        return None
    i, j = np.triu_indices(len(groups), 1)

    def means(values):
        return np.stack([values[:, idx].mean(1) for idx in groups], axis=1)

    c = means(base)
    colors = c[:, i] - c[:, j]
    size = _norm(colors)
    scale = np.median(size)
    # Each date supplies its own projection. Avoid almost coincident points
    # where noise alone could determine the direction of the constraint.
    use = (size.mean(0) <= 0.5 * scale) & (size.min(0) > max(1e-6, 0.08 * scale))
    if use.sum() < 6:
        return None
    x = means(design)
    return colors[:, use], x[:, i[use]] - x[:, j[use]]


def _pair_penalty(pairs):
    colors, dx = pairs
    directions = colors / _norm(colors)[..., None]
    # Project a change in each pair on its original direction. Penalizing only
    # negative projections protects the separation without forcing an expansion.
    return (dx[..., None] * directions[:, :, None]).reshape(*dx.shape[:2], -1)


def _residual_basis(colors, design):
    """Second pass in the image plane. Keep the calibrated colour as a covariate."""
    x, y, light = design[:, :, :3].transpose(2, 0, 1)
    return np.stack(
        [
            x,
            y,
            light,
            colors[:, :, 0],
            colors[:, :, 1],
            np.ones_like(x),
            x * light,
            y * light,
            x * x,
            x * y,
            y * y,
            x**3,
            x * x * y,
            x * y * y,
            y**3,
        ],
        axis=2,
    )


def _constrain_response(system, coeff, transition):
    """Refit all terms with a linear lower bound along each weak colour axis.

    Use the normal matrix as the metric. Independent clipping of the SVD
    would change the response without readjusting the correlated spatial terms.
    """
    for _ in range(3):
        net = np.einsum("nij,njk->nik", transition, np.eye(2) + coeff[:, 3:5])
        u, singular, vt = np.linalg.svd(net)
        ids = np.flatnonzero(singular[:, 1] < 0.60 - 1e-10)
        if not len(ids):
            break
        gradients = np.zeros((len(ids), *coeff.shape))
        for j, i in enumerate(ids):
            gradients[j, i, 3:5] = np.outer(u[i, :, 1] @ transition[i], vt[i, 1])
        c = gradients.reshape(len(ids), -1)
        directions = np.linalg.solve(system, c.T)
        normal = np.einsum("ij,jk->ik", c, directions)
        weights = np.linalg.solve(normal, 0.60 - singular[ids, 1])
        coeff += np.einsum("ij,j->i", directions, weights).reshape(coeff.shape)
    return coeff


def _solve(
    base, design, tiles=None, *, legacy=False, transition=None, cells=None, spatial_prior=None
):
    """IRLS, eliminating the common latent colour analytically at every iteration.

    Minimize deviations from the initial calibration plus deviations from the
    per-site consensus. Site weights are shared across epochs for the latter.
    """
    n, m, p = design.shape
    coeff = np.zeros((n, p, 2))
    penalty = m * np.diag([0.001, 0.001, 0.02, 0.0001, 0.0001, 0.0002, 0.0002, 0])
    residual = transition is not None
    if residual:
        # Tensor weights make the spatial penalty invariant to camera rotation.
        penalty = m * 0.001 * np.diag([1, 1, 5, 0.1, 0.1, 0, 1, 1, 1, 0.5, 1, 1, 1 / 3, 1 / 3, 1])
    if legacy:
        penalty = m * np.diag([0.001, 0.001, 0.005, 0.005, 0.005, 0.00002, 0.00002, 0])
    pairs = _dark_pairs(base, design, tiles) if tiles is not None and not legacy else None
    projection = _pair_penalty(pairs) if pairs is not None else None
    if residual and pairs is not None:
        # Weight the contraction loss inversely by distance. Limit the influence
        # of almost coincident colours and retain leverage on long pairs.
        lengths = _norm(pairs[0])
        relative = np.median(lengths, axis=1, keepdims=True) / lengths
        projection *= np.sqrt(np.clip(relative, 0.35, 2))[..., None]
    penalties = []
    if projection is not None:
        penalties.append((projection, 2 if residual else 1))
    reliability = 1.0
    if residual and cells is not None:
        near = _near_pairs(base, design, cells)
        if near is not None:
            penalties.append((_pair_penalty(near), 2))
            # Preserve repeatability on the same dim population.
            light = design[:, :, 2].mean(0)
            reliability = np.where(light < np.median(light), 1.2, 1.0)
    if spatial_prior is not None:
        # Penalize relative contraction over the full luminance range, in
        # addition to the dim-only penalty. Do not include these in gain.
        pairs_by_band = _near_pairs(base, design, cells, stratified=True)
        if pairs_by_band is not None:
            lengths = _norm(pairs_by_band[0])
            scale = np.clip(np.median(lengths) / lengths, 0.5, 2.0)
            penalties.append((_pair_penalty(pairs_by_band) * scale[..., None], 3))
        # Limit drift from the same fold's unstratified 0.7 spatial fit.
        # The symmetric tensor metric is invariant to sensor rotation.
        ridge = m * 0.1 * np.array([1, 0.5, 1, 1, 1 / 3, 1 / 3, 1])
        penalty[8:, 8:] += np.diag(ridge)
    if not (legacy or residual):
        initial = _scatter(base)
        reliability = (0.5 + np.minimum(2, np.median(initial) / (initial + 1e-7))) ** 2
    eye = np.eye(n)
    projector = eye - 1 / n
    centered = base - base.mean(axis=0)
    for _ in range(5 if legacy else 8):
        delta = np.einsum("nmp,npk->nmk", design, coeff)
        w0 = _robust(_norm(delta))
        error = _scatter(base + delta)
        # The residual pass does not downweight large initial differences a
        # second time. Robust weights still suppress isolated erroneous sites.
        w = (5 if residual else 7) * reliability * _robust(error)
        normal = np.einsum("nmp,smq,m->npsq", design, design, w, optimize=True)
        normal *= projector[:, None, :, None]
        own = np.einsum("nmp,nmq,nm->npq", design, design, w0)
        normal[np.arange(n), :, np.arange(n), :] += own + penalty
        rhs = -np.einsum("nmp,nmk,m->npk", design, centered, w)
        if spatial_prior is not None:
            rhs[:, 8:] += ridge[None, :, None] * spatial_prior[:, 8:]
        if projection is None and not residual:
            coeff = np.linalg.solve(normal.reshape(n * p, n * p), rhs.reshape(n * p, 2)).reshape(
                n, p, 2
            )
            continue
        system = np.kron(normal.reshape(n * p, n * p), np.eye(2))
        for projections, weight in penalties:
            for i, proj in enumerate(projections):
                losing = np.einsum("ij,j->i", proj, coeff[i].ravel()) <= 0
                block = slice(2 * p * i, 2 * p * (i + 1))
                active = proj[losing]
                system[block, block] += (
                    weight * m / len(proj) * np.einsum("ij,ik->jk", active, active)
                )
        coeff = np.linalg.solve(system, rhs.ravel()).reshape(n, p, 2)
        if residual:
            coeff = _constrain_response(system, coeff, transition)
    # Back off towards the identity if a colour direction would collapse.
    # Bound the step before applying the common contrast compensation.
    for _ in range(12):
        if legacy:
            break
        singular = np.linalg.svd(np.eye(2) + coeff[:, 3:5], compute_uv=False)
        if singular.min() >= 0.60 and singular.max() <= 1.35:
            break
        coeff *= 0.95
    else:
        return np.zeros_like(coeff), 1.0
    corrected = base + np.einsum("nmp,npk->nmk", design, coeff)
    # A single scale preserves relative colours across all epochs. Never reduce
    # chroma to optimize repeatability. Reject large restorations downstream.
    gain = 1.0
    for start, end, light in zip(base, corrected, design[:, :, 2]):
        dark = light <= np.median(light)
        for a, b in [
            (_contrast(start), _contrast(end)),
            (_contrast(start[dark]), _contrast(end[dark])),
            (np.median(_norm(start)), np.median(_norm(end))),
        ]:
            gain = max(gain, float(a / max(1e-8, b)))
    if pairs is not None:
        colors, dx = pairs
        end = colors + np.einsum("nmp,npk->nmk", dx, coeff)
        ratios = _norm(colors) / np.maximum(1e-8, _norm(end))
        gain = max(gain, float(np.percentile(ratios, 95, axis=1).max()))
    return coeff, gain


def _predict(base, design, coeff, gain):
    return gain * (base + np.einsum("nmp,npk->nmk", design, coeff))


def _near_score(
    first, previous, candidate, design, cells, *, stratified=False, labels=("adaptive", "local")
):
    """Evaluate identical cell pairs out of fold; divide out overall contrast."""
    values = np.concatenate([design[:, :, :3], previous, candidate], axis=2)
    pairs = _near_pairs(first, values, cells, stratified=stratified)
    if pairs is None:
        return dict(count=0, passed=False)
    start, dx = pairs
    report = dict(count=start.shape[1])
    for key, output, change in [
        (labels[0], previous, dx[:, :, 3:5]),
        (labels[1], candidate, dx[:, :, 5:7]),
    ]:
        ratio = _norm(change) / _norm(start)
        scale = np.array([_contrast(x) / max(_contrast(y), 1e-8) for x, y in zip(first, output)])
        normalized = ratio * scale[:, None]
        report[key] = dict(
            p10=np.percentile(ratio, 10, axis=1).tolist(),
            normalized_p10=np.percentile(normalized, 10, axis=1).tolist(),
            loss=float(np.mean(np.maximum(0.9 - normalized, 0) ** 2)),
        )
    report["passed"] = report[labels[1]]["loss"] < report[labels[0]]["loss"]
    return report


def _edge_features(frame, model, lon, lat, xy):
    _, _, coords = _sample(frame, model["pose"], lon, lat)
    side = max(frame.body.shape)
    level = local_level(subtract(frame.rgb, frame.plane), frame.peak, side)
    gradients = cv2.merge(direction.derivatives(level, side))
    values = cv2.remap(gradients, coords.astype("f")[:, None, :], None, cv2.INTER_LINEAR)[:, 0]
    return direction.basis(*xy.T, *values.T)


def _edge_fit(colors, design, fields, cells):
    pairs = _near_pairs(
        colors, np.concatenate([design[:, :, :3], fields], axis=2), cells, stratified=True
    )
    return direction.fit(colors, fields, pairs, _robust(_scatter(colors)))


def _edge_predict(colors, fields, coeff):
    return colors + direction.apply_delta(np.einsum("nmp,npk->nmk", fields, coeff))


def _edge_validation(old, output, design, cells):
    # Pair membership, including the near-zero exclusion, is fixed before
    # evaluating the candidate. Test both dim-only and stratified populations.
    scores = {}
    for name, stratified in (("dark", False), ("bands", True)):
        inputs = np.concatenate([design[:, :, :3], output], axis=2)
        pairs = _near_pairs(old, inputs, cells, stratified=stratified)
        if pairs is None:
            return dict(passed=False)
        start, change = pairs
        end = change[:, :, 3:]
        ratios = _norm(end) / _norm(start)
        scores[name] = dict(
            count=start.shape[1],
            before=direction.disagreement(start),
            after=direction.disagreement(end),
            p10=np.percentile(ratios, 10, axis=1).tolist(),
            median=np.median(ratios, axis=1).tolist(),
        )
    scores["passed"] = bool(
        all(
            min(v["p10"]) >= 0.95 and min(v["median"]) >= 0.99 and v["after"] <= 1.01 * v["before"]
            for v in scores.values()
        )
        and scores["bands"]["after"] < scores["bands"]["before"]
    )
    return scores


def _validate(
    base,
    design,
    tiles,
    reference,
    *,
    legacy=False,
    refine=False,
    cells=None,
    stratified=False,
    edges=None,
    paired=False,
    terrain=None,
    variable=False,
    interaction=None,
):
    folds = tiles % 2 + 2 * ((tiles // 8) % 2)
    pred = np.empty_like(base)
    refined = np.empty_like(base) if refine else None
    local = np.empty_like(base) if cells is not None else None
    balanced = np.empty_like(base) if stratified else None
    candidates = {}
    if edges is not None:
        candidates = {name: np.empty_like(base) for name in ("local", "balanced")}
    trials = {key: np.empty_like(base) for key in candidates} if paired else {}
    patches = {k: [] for k in candidates}
    if paired:
        features = robust.basis(edges, design)
    for i in range(4):
        train = folds != i
        coeff, gain = _solve(base[:, train], design[:, train], tiles[train], legacy=legacy)
        pred[:, ~train] = _predict(base[:, ~train], design[:, ~train], coeff, gain)
        if refine:
            # Both passes exclude this fold, including the contrast multipliers.
            first = _predict(base, design, coeff, gain)
            fields = _residual_basis(first, design)
            prior = None
            for output, grid in ((refined, None), (local, cells), (balanced, cells)):
                if output is None:
                    continue
                t, g = _solve(
                    first[:, train],
                    fields[:, train],
                    tiles[train],
                    transition=gain * (np.eye(2) + coeff[:, 3:5]),
                    cells=None if grid is None else grid[train],
                    spatial_prior=prior if output is balanced else None,
                )
                if output is refined:
                    prior = t
                output[:, ~train] = _predict(first[:, ~train], fields[:, ~train], t, g)
                if edges is not None and grid is not None:
                    method = "local" if output is local else "balanced"
                    corrected = _predict(first[:, train], fields[:, train], t, g)
                    edge = _edge_fit(corrected, design[:, train], edges[:, train], cells[train])
                    if edge is None:
                        candidates.pop(method, None)
                    elif method in candidates:
                        candidates[method][:, ~train] = _edge_predict(
                            output[:, ~train], edges[:, ~train], edge
                        )
                        if method in trials:
                            train_colors = _edge_predict(corrected, edges[:, train], edge)
                            coeffs = robust.fit(
                                train_colors, features[:, train], design[:, train], cells[train]
                            )
                            if coeffs is None:
                                trials.pop(method)
                            else:
                                trials[method][:, ~train] = robust.predict(
                                    candidates[method][:, ~train], features[:, ~train], coeffs
                                )
                                if terrain is not None:
                                    colors = robust.predict(
                                        train_colors, features[:, train], coeffs
                                    )
                                    patches[method].append((train, colors))
    report, passed = _score(base, pred, design, tiles, reference, legacy)
    for key, output in (("refinement", refined), ("local", local), ("balanced", balanced)):
        if output is None:
            continue
        trial, safe = _score(base, output, design, tiles, reference, False)
        a, b = report["after"], trial["after"]
        # Compare the same geographic pairs before/after pass two.
        pairs = _dark_pairs(pred, np.concatenate([design, output], axis=2), tiles)
        retention = None
        if pairs is not None:
            colors, change = pairs
            retention = _norm(change[:, :, -2:]) / _norm(colors)
            trial["vs_protected_p05"] = np.percentile(retention, 5, axis=1).tolist()
            trial["vs_protected_median"] = np.median(retention, axis=1).tolist()
        trial["passed"] = bool(
            safe
            and retention is not None
            and min(trial["vs_protected_p05"]) >= 0.95
            and min(trial["vs_protected_median"]) >= 0.99
            and b["median"] <= 1.01 * a["median"]
            and b["p90"] <= 1.01 * a["p90"]
            and b["median"] + 0.35 * b["p90"] < a["median"] + 0.35 * a["p90"]
            and b["anchor_error"] <= 1.04 * a["anchor_error"] + 1e-5
        )
        if key == "local":
            prev = report["refinement"]["after"]
            near = _near_score(pred, refined, local, design, cells)
            trial["near"] = near
            trial["passed"] = bool(
                trial["passed"]
                and near["passed"]
                and report["refinement"]["passed"]
                and b["median"] <= 1.005 * prev["median"]
                and b["p90"] <= 1.005 * prev["p90"]
            )
        if key == "balanced":
            labels = ("local", "balanced")
            for name, by_band in (("dark", False), ("bands", True)):
                trial[name] = _near_score(
                    pred, local, balanced, design, cells, stratified=by_band, labels=labels
                )
            trial["passed"] = bool(
                trial["passed"]
                and report["local"]["passed"]
                and trial["dark"]["passed"]
                and trial["bands"]["passed"]
                and all(
                    b[metric] <= 1.005 * report[version]["after"][metric]
                    for metric in ("median", "p90")
                    for version in ("local", "refinement")
                )
            )
        report[key] = trial
    if edges is not None:
        key = "balanced" if report["balanced"]["passed"] else "local"
        trial = dict(passed=False, baseline=key)
        if key in candidates and report[key]["passed"]:
            output = candidates[key]
            old = balanced if key == "balanced" else local
            validation = _edge_validation(old, output, design, cells)
            score, safe = _score(base, output, design, tiles, reference, False)
            a, b = report[key]["after"], score["after"]
            trial.update(
                score,
                direction=validation,
                passed=bool(
                    safe
                    and validation["passed"]
                    and b["median"] < a["median"]
                    and b["p90"] <= 1.005 * a["p90"]
                    and b["anchor_error"] <= 1.02 * a["anchor_error"] + 1e-5
                    and all(q >= 0.995 * r for q, r in zip(b["spread"], a["spread"]))
                ),
            )
        report["directional"] = trial
        if paired:
            extra = dict(passed=False)
            if trial["passed"] and key in trials:
                candidate = trials[key]
                extra, safe = _score(base, candidate, design, tiles, reference, False)
                check = _edge_validation(candidates[key], candidate, design, cells)
                a, b = trial["after"], extra["after"]
                extra.update(
                    direction=check,
                    passed=bool(
                        safe
                        and check["passed"]
                        and b["median"] < a["median"]
                        and b["p90"] <= 1.005 * a["p90"]
                        and b["anchor_error"] <= 1.02 * a["anchor_error"] + 1e-5
                        and all(q >= 0.995 * r for q, r in zip(b["spread"], a["spread"]))
                    ),
                )
            report["robust"] = extra
            if terrain is not None:
                normals, confidence, info = terrain
                trial = dict(passed=False, accepted=False, **info)
                if extra["passed"] and len(patches[key]) == 4:
                    step = np.zeros_like(candidate)
                    for mask, training in patches[key]:
                        if variable:
                            field = rangefield.Field(training, confidence[mask], normals[mask])
                            step[:, ~mask] = field.evaluate(normals[~mask])
                        else:
                            step[:, ~mask] = surface.predict(
                                training, confidence[mask], normals[mask], normals[~mask]
                            )
                    trial["candidates"] = _surface_checks(
                        candidate, step, design, cells, tiles, reference, base
                    )
                    trial["passed"] = any(v["passed"] for v in trial["candidates"])
                report["rangefield" if variable else "surface"] = trial
                if interaction is not None and trial["passed"]:
                    interaction.update(old=candidate, step=step, patches=patches[key])
    return report, passed


def _interaction_check(
    old,
    patches,
    gain,
    normals,
    confidence,
    features,
    design,
    cells,
    tiles,
    reference,
    base,
    *,
    gated=False,
    mixed=False,
    constrained=False,
    family=None,
):
    # Refit the geographic field and the interaction using just the training
    # portion of each split. Do not regress against stitched out-of-fold errors.
    output = old.copy()
    fold_reports = []
    for mask, training in patches:
        pts = normals[mask]
        on_train = training + gain * surface.predict(training, confidence[mask], pts, pts)
        if mixed:
            diag = {}
            args = (on_train, features[mask], confidence[mask], tiles[mask], diag)
            coeff = family.fit(*args, normals[mask]) if constrained else mixture.fit(*args)
            fold_reports.append(diag)
        elif gated:
            diag = {}
            coeff = termwise.fit(on_train, features[:, mask], confidence[mask], tiles[mask], diag)
            fold_reports.append(diag)
        else:
            coeff = relief.fit(on_train, features[:, mask], confidence[mask])
        if coeff is None:
            return dict(passed=False)
        if mixed:
            output[:, ~mask] += family.Context.predict(features[~mask], coeff)
        else:
            output[:, ~mask] += relief.predict(features[:, ~mask], coeff)
    trial, safe = _score(base, output, design, tiles, reference, False)
    check = _edge_validation(old, output, design, cells)
    before, after = _scatter(old), _scatter(output)
    trial.update(
        surface_gain=gain,
        direction=check,
        mean_before=float(before.mean()),
        mean_after=float(after.mean()),
        passed=bool(
            safe
            and check["passed"]
            and after.mean() < before.mean()
            and np.median(after) <= 1.005 * np.median(before)
            and np.percentile(after, 90) <= 1.005 * np.percentile(before, 90)
            and all(q >= 0.995 * _contrast(r) for q, r in zip(trial["after"]["spread"], old))
        ),
    )
    if gated or mixed:
        trial["term_folds"] = fold_reports
    return trial


def _sample_grids(grids, design):
    steps = []
    for grid, fields in zip(grids, design):
        coords = ((fields[:, :2] + 1) * ((surface.SIZE - 1) / 2)).astype("f")[:, None, :]
        steps.append(cv2.remap(grid, coords, None, cv2.INTER_LINEAR)[:, 0])
    return np.stack(steps)


def _surface_checks(old, step, design, cells, tiles, reference, base):
    trials = []
    for gain in (1.0, 0.75, 0.5, 0.4, 0.3, 0.2):
        result = old + step * gain
        trial, safe = _score(base, result, design, tiles, reference, False)
        check = _edge_validation(old, result, design, cells)
        previous = _scatter(old)
        after = trial["after"]
        trial.update(
            direction=check,
            gain=gain,
            passed=bool(
                safe
                and check["passed"]
                and after["median"] < np.median(previous)
                and after["p90"] <= 1.005 * np.percentile(previous, 90)
                and all(q >= 0.995 * _contrast(r) for q, r in zip(after["spread"], old))
            ),
        )
        trials.append(trial)
    return trials


def _score(base, pred, design, tiles, reference, legacy):
    before, after = _scatter(base), _scatter(pred)
    groups = [tiles == j for j in np.unique(tiles) if np.sum(tiles == j) >= 6]
    wins = float(np.mean([np.median(after[g]) < np.median(before[g]) for g in groups]))
    report = dict(tiles=len(groups), winning_fraction=wins)
    for name, values, err in [("before", base, before), ("after", pred, after)]:
        report[name] = dict(
            median=float(np.median(err)),
            p90=float(np.percentile(err, 90)),
            anchor_error=float(np.median(_norm(values.mean(axis=0) - reference))),
            spread=[_contrast(v) for v in values],
        )
    a, b = report["before"], report["after"]
    passed = (
        wins >= 0.60
        and b["median"] < 0.98 * a["median"]
        and b["p90"] <= a["p90"]
        and b["anchor_error"] <= 1.08 * a["anchor_error"] + 1e-5
        and all(q >= 0.97 * r for q, r in zip(b["spread"], a["spread"]))
    )
    pairs = _dark_pairs(base, np.concatenate([design, pred], axis=2), tiles)
    report["dark_pairs"] = 0
    if pairs is not None:
        original, change = pairs
        # Use exactly the same pair membership in the held-out predictions.
        final = change[:, :, -2:]
        ratio = _norm(final) / _norm(original)
        report.update(
            dark_pairs=ratio.shape[1],
            retention_p05=np.percentile(ratio, 5, axis=1).tolist(),
            retention_median=np.median(ratio, axis=1).tolist(),
        )
        if not legacy:
            passed &= (
                min(report["retention_p05"]) >= 0.95 and min(report["retention_median"]) >= 0.99
            )
    return report, passed


def _merge(model, geometry, t, gain, *, legacy=False):
    # Compose with the independent calibration. No resampling of another date's image.
    field = np.zeros((12, 2))
    if model["field"]:
        field[: len(model["field"])] = model["field"]
    if legacy:
        field[[0, 1, 9, 10, 11]] += t[:5]
        return dict(
            model,
            field_geometry=geometry,
            field=(gain * field).tolist(),
            target=(gain * (np.asarray(model["target"]) + t[7])).tolist(),
            matrix=(gain * (np.asarray(model["matrix"]) + t[5:7])).tolist(),
        )
    response = np.eye(2) + t[3:5]
    smooth = response + t[5:7]
    field = np.einsum("ij,jk->ik", field, smooth)
    field[[0, 1, 9]] += t[:3]
    return dict(
        model,
        field_geometry=geometry,
        field=(gain * field).tolist(),
        target=(gain * (np.einsum("i,ij->j", model["target"], smooth) + t[7])).tolist(),
        matrix=(gain * (np.einsum("ij,jk->ik", model["matrix"], response))).tolist(),
    )


def _merge_residual(model, t, gain):
    response = np.eye(2) + t[3:5]
    field = np.einsum("ij,jk->ik", model["field"], response)
    field[[0, 1, 9, 10, 11, 2, 3, 4, 5, 6, 7, 8]] += t[[0, 1, 2, 6, 7, 8, 9, 10, 11, 12, 13, 14]]
    return dict(
        model,
        field=(gain * field).tolist(),
        matrix=(gain * np.einsum("ij,jk->ik", model["matrix"], response)).tolist(),
        target=(gain * (np.einsum("i,ij->j", model["target"], response) + t[5])).tolist(),
    )


def _safe_response(jobs, models):
    for job, model in zip(jobs, models):
        transition = np.linalg.solve(job.model["matrix"], model["matrix"])
        singular = np.linalg.svd(transition, compute_uv=False)
        if np.linalg.det(transition) <= 0 or singular.min() <= 0.6 or singular.max() >= 1.5:
            return False
    return True


@dataclass
class JointResult:
    independent: list
    calibrated: list
    settings: list
    diagnostics: dict
    sites: np.ndarray

    def report(self):
        return dict(
            joint=self.diagnostics,
            observations=[
                # A verified crop uses its source directly. It has no independent fit.
                dict(output=p.report(c), independent=None if p.model.get("source_match") else b.report(c, portable=False))
                for p, b, c in zip(self.calibrated, self.independent, self.settings)
            ],
        )

    def site_csv(self):
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(
            [
                "longitude_east",
                "latitude_north",
                "mean_ln_R_G",
                "mean_ln_B_G",
                "rms_before",
                "rms_after",
            ]
        )
        writer.writerows(self.sites)
        return buf.getvalue().encode("utf-8")


class InsufficientCoverage(ValueError):
    """Individually valid photographs have insufficient common illuminated terrain."""


def _pin_reference(base, prediction, models, jobs, ref, tiles):
    """Keep the reference at its single-image calibration. Recenter other
    dates using only co-visible terrain. A global shift preserves local contrast.
    Select the source of the shift on held-out spatial tiles.
    """
    target = base[ref]
    out = base.copy()
    selected, checks = [], []
    training = (tiles + tiles // 8) % 2 == 0
    if min(training.sum(), (~training).sum()) < 50:
        training = np.arange(len(tiles)) % 2 == 0
    for i, job in enumerate(jobs):
        if i == ref:
            selected.append(job.model)
            checks.append(dict(source="reference"))
            continue

        def offset(values, mask):
            return np.clip(np.median(target[mask] - values[mask], axis=0), -0.025, 0.025)

        def score(values):
            return float(np.median(_norm(values[~training] - target[~training])))

        choices = [(score(base[i]), "single", job.model, base[i], False)]
        for source, model, values in (
            ("single", job.model, base[i]),
            ("joint", models[i], prediction[i]),
        ):
            if source == "joint":
                choices.append((score(values), source, model, values, False))
            shifted = values + offset(values, training)
            choices.append((score(shifted), source, model, values, True))
        error, source, model, values, shift = min(choices, key=lambda x: x[0])
        delta = offset(values, slice(None)) if shift else np.zeros(2)
        out[i] = values + delta
        selected.append(dict(model, target=(np.asarray(model["target"]) + delta).tolist()))
        checks.append(
            dict(source=source, offset=delta.tolist(), held_out=error, baseline=choices[0][0])
        )
    return out, selected, checks


def calibrate(processors, settings, *, algorithm="surface", reference=None):
    """Fit two or more registered, independently calibrated observations, symmetrically."""
    if algorithm not in (
        "modes",
        "response",
        "branches",
        "hybrid",
        "dualgraph",
        "neighbors",
        "vector",
        "components",
        "coverage",
        "material",
        "regional",
        "prior",
        "contrast",
        "mixture",
        "termwise",
        "interaction",
        "rangefield",
        "surface",
        "robust",
        "directional",
        "balanced",
        "local",
        "adaptive",
        "protected",
        "legacy",
    ):
        raise ValueError("未知联合校准算法")
    legacy = algorithm == "legacy"
    refine = algorithm in (
        "modes",
        "response",
        "branches",
        "hybrid",
        "dualgraph",
        "neighbors",
        "vector",
        "components",
        "coverage",
        "material",
        "regional",
        "prior",
        "contrast",
        "mixture",
        "termwise",
        "interaction",
        "rangefield",
        "surface",
        "robust",
        "directional",
        "balanced",
        "local",
        "adaptive",
    )
    jobs = [copy(p) for p in processors]
    configs = list(settings)
    if len(jobs) < 2 or len(configs) != len(jobs):
        raise ValueError("联合校准需要至少两幅图，每幅图对应一组拍摄参数")
    lon, lat = sampling_grid()
    ref, keep, _ = _sample(anchor(), None, lon, lat)
    samples = []
    for i, (job, cfg) in enumerate(zip(jobs, configs)):
        if cfg.mode!="full":
            raise ValueError("联合校准仅支持整月模式")
        if job.ref_input or not cfg.use_anchor or not cfg.spatial or cfg.strength != 1:
            raise ValueError("联合校准只支持启用 LROC、空间校正和 100% 校色强度的独立观测")
        frame = job.prepare(cfg)
        if not job.model["geodetic"] or job.model["method"] != "lroc":
            raise ValueError(f"第 {i + 1} 幅图缺少可靠的月面地理配准或 LROC 颜色基准")
        sample = _design(frame, job.model, lon, lat, legacy=legacy)
        samples.append(sample)
        keep &= sample[2]
    lon, lat = lon[keep], lat[keep]
    u = np.sin(np.radians(lon)) * np.cos(np.radians(lat))
    v = -np.sin(np.radians(lat))
    tiles = np.floor((u + 1) * 4).astype(int) + 8 * np.floor((v + 1) * 4).astype(int)
    if len(lon) < 300 or np.sum(np.bincount(tiles) >= 6) < 12 or min(np.std(u), np.std(v)) < 0.22:
        raise InsufficientCoverage("共同月面覆盖不足，请使用亮面重叠更广的观测")
    base = np.stack([s[0][keep] for s in samples])
    design = np.stack([s[1][keep] for s in samples])
    cells = None
    edges = None
    if algorithm in (
        "directional",
        "robust",
        "surface",
        "rangefield",
        "interaction",
        "termwise",
        "modes",
        "response",
        "branches",
        "hybrid",
        "dualgraph",
        "neighbors",
        "vector",
        "components",
        "coverage",
        "material",
        "regional",
        "prior",
        "contrast",
        "mixture",
    ):
        edges = np.stack(
            [
                _edge_features(job.source, job.model, lon, lat, x[:, :2])
                for job, x in zip(jobs, design)
            ]
        )
    if algorithm in (
        "local",
        "balanced",
        "directional",
        "robust",
        "surface",
        "rangefield",
        "modes",
        "response",
        "branches",
        "hybrid",
        "dualgraph",
        "neighbors",
        "vector",
        "components",
        "coverage",
        "material",
        "regional",
        "prior",
        "contrast",
        "mixture",
        "termwise",
        "interaction",
    ):
        cells = np.floor((u + 1) * 8).astype(int) + 16 * np.floor((v + 1) * 8).astype(int)
    terrain = None
    if algorithm in (
        "rangefield",
        "surface",
        "interaction",
        "termwise",
        "mixture",
        "contrast",
        "modes",
        "response",
        "branches",
        "hybrid",
        "dualgraph",
        "neighbors",
        "vector",
        "components",
        "coverage",
        "material",
        "regional",
        "prior",
    ):
        confidence, info = surface.reliability(jobs, configs, lon, lat)
        normals = np.column_stack([u, v, np.sqrt(np.maximum(0, 1 - u * u - v * v))])
        terrain = normals, confidence, info
    gated = algorithm == "termwise"
    family = {
        "modes": modes,
        "response": response,
        "branches": branches,
        "hybrid": hybrid,
        "dualgraph": dualgraph,
        "neighbors": neighbors,
        "vector": vector,
        "components": components,
        "coverage": coverage,
        "material": material,
        "regional": regional,
        "prior": spectral,
        "contrast": contrast,
        "mixture": mixture,
    }.get(algorithm)
    mixed = family is not None
    constrained = mixed and family is not mixture
    model_terrain = mixed or gated or algorithm == "interaction"
    context = validation = None
    if model_terrain and info["solar_geometry"]:
        context = (family.Context if mixed else termwise.Context if gated else relief.Context)(
            jobs, configs
        )
        validation = {}
    report, passed = _validate(
        base,
        design,
        tiles,
        ref[keep],
        legacy=legacy,
        refine=refine,
        cells=cells,
        stratified=algorithm
        in (
            "balanced",
            "directional",
            "robust",
            "surface",
            "rangefield",
            "interaction",
            "modes",
            "response",
            "branches",
            "hybrid",
            "dualgraph",
            "neighbors",
            "vector",
            "components",
            "coverage",
            "material",
            "regional",
            "prior",
            "contrast",
            "mixture",
            "termwise",
        ),
        edges=edges,
        paired=algorithm
        in (
            "robust",
            "surface",
            "rangefield",
            "interaction",
            "termwise",
            "mixture",
            "contrast",
            "modes",
            "response",
            "branches",
            "hybrid",
            "dualgraph",
            "neighbors",
            "vector",
            "components",
            "coverage",
            "material",
            "regional",
            "prior",
        ),
        terrain=terrain,
        variable=algorithm == "rangefield",
        interaction=validation,
    )
    coeff, gain = _solve(base, design, tiles, legacy=legacy)
    models = [
        _merge(job.model, s[3], t, gain, legacy=legacy) for job, s, t in zip(jobs, samples, coeff)
    ]
    accepted = bool(passed and gain <= 1.10 and _safe_response(jobs, models))
    after = _predict(base, design, coeff, gain) if accepted else base
    applied = ("legacy" if legacy else "protected") if accepted else "single"
    # All candidates refine the same first pass. Never re-enable a second
    # pass rejected by the reference algorithm, even at full-fit safety checks.
    first, initial_models = after, models
    for key, grid, required, method in (
        ("refinement", None, "protected", "adaptive"),
        ("local", cells, "adaptive", "local"),
        ("balanced", cells, "local", "balanced"),
    ):
        if key not in report:
            continue
        trial = report[key]
        trial["accepted"] = False
        if applied == required and trial["passed"]:
            fields = _residual_basis(first, design)
            if grid is not None and _near_pairs(first, fields, grid) is None:
                continue
            prior = None
            if key == "balanced":
                if _near_pairs(first, fields, grid, stratified=True) is None:
                    continue
                prior = np.asarray(report["refinement"]["coefficients"])
            t, g = _solve(
                first,
                fields,
                tiles,
                transition=gain * (np.eye(2) + coeff[:, 3:5]),
                cells=grid,
                spatial_prior=prior,
            )
            candidates = [_merge_residual(model, r, g) for model, r in zip(initial_models, t)]
            trial.update(
                coefficients=t.tolist(),
                incremental_gain=g,
                total_gain=gain * g,
                terms=[
                    "x",
                    "y",
                    "log_light",
                    "protected_rg",
                    "protected_bg",
                    "offset",
                    "x_light",
                    "y_light",
                    "xx",
                    "xy",
                    "yy",
                    "xxx",
                    "xxy",
                    "xyy",
                    "yyy",
                ],
            )
            if np.any(t) and gain * g <= 1.10 and _safe_response(jobs, candidates):
                models = candidates
                after = _predict(first, fields, t, g)
                if grid is not None:
                    report["refinement" if required == "adaptive" else "local"]["accepted"] = False
                trial["accepted"] = True
                applied = method
    if edges is not None:
        trial = report["directional"]
        trial["accepted"] = False
        if trial["passed"] and applied == trial["baseline"]:
            t = _edge_fit(after, design, edges, cells)
            if t is not None:
                output = _edge_predict(after, edges, t)
                check = _edge_validation(after, output, design, cells)
                trial["full"] = check
                if check["passed"] and np.max(np.abs(t)) <= 0.05:
                    models = [dict(model, edge_terms=r.tolist()) for model, r in zip(models, t)]
                    after = output
                    trial.update(
                        accepted=True,
                        coefficients=t.tolist(),
                        terms=["offset", "dx", "dy", "laplacian", "x_dx", "y_dx", "x_dy", "y_dy"],
                    )
                    report[applied]["accepted"] = False
                    applied = "directional"
    if algorithm in (
        "robust",
        "surface",
        "rangefield",
        "interaction",
        "termwise",
        "mixture",
        "modes",
        "response",
        "branches",
        "hybrid",
        "dualgraph",
        "neighbors",
        "vector",
        "components",
        "coverage",
        "material",
        "regional",
        "prior",
        "contrast",
    ):
        trial = report["robust"]
        trial["accepted"] = False
        if applied == "directional" and trial["passed"]:
            features = robust.basis(edges, design)
            t = robust.fit(after, features, design, cells)
            if t is not None:
                output = robust.predict(after, features, t)
                check = _edge_validation(after, output, design, cells)
                trial["full"] = check
                if check["passed"] and np.max(np.abs(t)) <= 0.025:
                    models = [dict(model, paired_terms=r.tolist()) for model, r in zip(models, t)]
                    trial.update(
                        accepted=True,
                        coefficients=t.tolist(),
                        terms=report["directional"]["terms"] + ["x", "y", "x_light", "y_light"],
                    )
                    report["directional"]["accepted"] = False
                    after = output
                    applied = "robust"
    spatial = "surface" if model_terrain else algorithm
    if model_terrain:
        report[algorithm] = dict(passed=False)
        report[algorithm].update(accepted=False, solar_geometry=context is not None)
    if terrain is not None and applied == "robust" and report[spatial]["passed"]:
        trial = report[spatial]
        if algorithm == "rangefield":
            field = rangefield.Field(after, confidence, normals)
            trial.update(field.report())
            grids = list(field.grids(design, jobs))
        else:
            grids = list(surface.grids(after, confidence, design, jobs))
        step = _sample_grids(grids, design)
        for option in trial["candidates"]:
            if not option["passed"]:
                continue
            amount = option["gain"]
            output = after + amount * step
            check = _edge_validation(after, output, design, cells)
            option["full"] = check
            if check["passed"]:
                models = [
                    dict(m, surface_grid=(amount * g).tolist()) for m, g in zip(models, grids)
                ]
                trial.update(option, accepted=True)
                report["robust"]["accepted"] = False
                after = output
                applied = spatial
                break
    if context is not None and applied == "surface":
        trial = report[algorithm]
        amount = report["surface"]["gain"]
        interaction_basis = context.basis(lon, lat)
        trial.update(
            _interaction_check(
                validation["old"] + amount * validation["step"],
                validation["patches"],
                amount,
                normals,
                confidence,
                interaction_basis,
                design,
                cells,
                tiles,
                ref[keep],
                base,
                gated=gated,
                mixed=mixed,
                constrained=constrained,
                family=family,
            )
        )
        if trial["passed"]:
            if constrained:
                interaction_coeff = family.fit(
                    after, interaction_basis, confidence, tiles, trial, normals
                )
            elif mixed:
                interaction_coeff = mixture.fit(after, interaction_basis, confidence, tiles, trial)
            elif gated:
                interaction_coeff = termwise.fit(after, interaction_basis, confidence, tiles, trial)
            else:
                interaction_coeff = relief.fit(after, interaction_basis, confidence)
            if interaction_coeff is not None:
                grids = list(context.grids(interaction_coeff))
                step = _sample_grids(grids, design)
                check = _edge_validation(after, after + step, design, cells)
                trial["full"] = check
                if check["passed"]:
                    for model, grid in zip(models, grids):
                        model["surface_grid"] = (np.asarray(model["surface_grid"]) + grid).tolist()
                    trial.update(
                        accepted=True,
                        coefficients=(
                            interaction_coeff.coefficients.transpose(1, 0, 2)
                            if mixed
                            else interaction_coeff
                        ).tolist(),
                        terms=list(
                            family.TERMS if mixed else termwise.TERMS if gated else relief.TERMS
                        ),
                        gain=relief.GAIN,
                        limit=relief.LIMIT,
                        ridge=family.RIDGE if mixed else relief.RIDGE,
                    )
                    if family in (hybrid, branches, response, modes):
                        trial.update(
                            mixture_coefficients=interaction_coeff.terrain.coefficients.tolist(),
                            mixture_deleted=interaction_coeff.terrain.deleted.tolist(),
                            mixture_scores=interaction_coeff.scores.tolist(),
                            mixture_graph=interaction_coeff.protection.tolist(),
                        )
                    if family in (neighbors, dualgraph, hybrid, branches, response, modes):
                        trial.update(
                            evidence_library=interaction_coeff.evidence.tolist(),
                            neighbor_graph=(
                                interaction_coeff.gains
                                if family in (dualgraph, hybrid, branches, response, modes)
                                else interaction_coeff.graph
                            ).tolist(),
                        )
                    if family in (vector, neighbors, dualgraph, hybrid, branches, response, modes):
                        trial["residual_field"] = interaction_coeff.field.tolist()
                    if family in (
                        coverage,
                        components,
                        vector,
                        neighbors,
                        dualgraph,
                        hybrid,
                        modes,
                        response,
                        branches,
                    ):
                        trial.update(
                            baseline=interaction_coeff.baseline.tolist(),
                            library=interaction_coeff.library.tolist(),
                        )
                    after = after + step
                    applied = algorithm
    report["applied"] = applied
    report.update(
        accepted=accepted,
        dates=len(jobs),
        common=len(lon),
        candidate_gain=gain,
        coefficients=coeff.tolist(),
        algorithm=algorithm,
        terms=["x", "y", "log_light", "x_light", "y_light", "raw_rg", "raw_bg", "offset"]
        if legacy
        else [
            "x",
            "y",
            "log_light",
            "calibrated_rg",
            "calibrated_bg",
            "field_rg",
            "field_bg",
            "offset",
        ],
    )
    if reference is not None:
        if type(reference) is not int or not 0 <= reference < len(jobs):
            raise ValueError("参考图必须是参与联合校色的整月照片")
        after, models, checks = _pin_reference(
            base, after, models if accepted else [job.model for job in jobs], jobs, reference, tiles
        )
        report.update(reference=reference, alignment=checks)
    outputs = []
    for i, (job, model) in enumerate(zip(jobs, models)):
        clone = copy(job)
        if reference is not None:
            checked = checks[i]
            used = checked["source"] == "joint" or any(checked.get("offset", []))
            clone.model = dict(model, joint_applied=used)
        else:
            clone.model = dict(model if accepted else job.model, joint_applied=accepted)
        if not accepted and reference is None:
            clone.model["warnings"] = job.model["warnings"] + ["联合校准未通过验证，保留单图校准"]
        outputs.append(clone)
    sites = np.column_stack([lon, lat, after.mean(axis=0), _scatter(base), _scatter(after)])
    return JointResult(jobs, outputs, configs, report, sites)
