"""Robust colour matching in log(R/G), log(B/G). No reference texture transfer."""

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from .analysis import local_level, luminance, subtract
from .assets import asset


@dataclass
class Template:
    rgb: np.ndarray
    valid: np.ndarray
    peak: float
    samples: np.ndarray

    @property
    def body(self):
        return self.valid


@lru_cache(maxsize=1)
def anchor():
    with np.load(asset("lroc.npz")) as data:
        gray = data["gray"].astype("f") / 255
        valid = np.unpackbits(data["valid"]).reshape(gray.shape).astype(bool)
        colors = cv2.resize(data["chroma"].astype("f") / 10000, gray.shape[::-1])
        return Template(cv2.merge([gray] * 3), valid, float(data["peak"]), colors)


def summary(points):
    q = np.percentile(points[:: max(1, len(points) // 80000)], [10, 50, 90], axis=0)
    return q[1], (q[2] - q[0]) / 2


def features(frame, flip=False):
    gray = np.uint8(np.clip(luminance(frame.rgb) * 220 / frame.peak, 0, 255))
    mask = frame.valid.astype("uint8")
    if flip:
        gray, mask = cv2.flip(gray, 1), cv2.flip(mask, 1)
    keys, desc = cv2.SIFT_create(nfeatures=2400, contrastThreshold=0.018).detectAndCompute(
        gray, mask
    )
    coords = np.float32([k.pt for k in keys]).reshape(-1, 2)
    if flip:
        coords[:, 0] = gray.shape[1] - 1 - coords[:, 0]
    return coords, desc


def pairs(source, ref):
    """Test both optical handednesses. Use affine consensus only to vet local pairs."""
    p, a = features(source)
    if len(p) < 12:
        return None
    best = None
    for flip in (False, True):
        q, b = features(ref, flip)
        if len(q) < 12:
            continue
        matches = cv2.BFMatcher().knnMatch(a, b, k=2)
        good = {i.trainIdx: i.queryIdx for i, j in matches if i.distance < 0.76 * j.distance}
        if len(good) < 12:
            continue
        x, y = p[list(good.values())], q[list(good)]
        mat, keep = cv2.estimateAffine2D(
            x, y, ransacReprojThreshold=max(3, max(ref.body.shape) * 0.015)
        )
        if mat is None or np.linalg.cond(mat[:, :2]) > 1.45:
            continue
        x, y = x[keep.ravel() > 0], y[keep.ravel() > 0]
        # SIFT may return several orientations for a single location.
        _, indices = np.unique(np.rint(x), axis=0, return_index=True)
        x, y = x[indices], y[indices]
        if len(x) < 12 or cv2.contourArea(cv2.convexHull(x)) < 0.06 * source.valid.sum():
            continue

        def colors(frame, points):
            values = cv2.GaussianBlur(frame.samples, (0, 0), max(1, max(frame.body.shape) / 300))
            i, j = np.rint(points).astype(int).T
            return values[j, i]

        if best is None or len(x) > len(best[0]):
            best = colors(source, x), colors(ref, y), x
    return best


def disc_basis(coords, shape, geometry):
    x, y = (2 * (coords + 0.5) / np.array(shape[::-1]) - 1).T
    if geometry:
        cx, cy, rx, ry = geometry
        x, y = (x - cx) / rx, (y - cy) / ry
    return np.column_stack([x, y, x * x, x * y, y * y, x**3, x * x * y, x * y * y, y**3])


def regress(x, y, prior, basis, confidence=None):
    """Joint robust ridge regression with an unpenalized intercept."""
    count = len(x)
    u = np.median(x, axis=0)
    design = np.column_stack([x - u, basis, np.ones(count)])
    reliability = np.ones((count, 1))
    if confidence is not None:
        reliability = confidence[:, None] / np.mean(confidence)
    w = reliability
    # Symmetric tensor penalties make the cost invariant under camera rotation.
    penalties = [1, 1, 1, 0.5, 1, 1, 1 / 3, 1 / 3, 1, 5, 5, 5]
    ridge = count * np.r_[[0.004**2] * 2, np.array(penalties[: basis.shape[1]]) * 0.001, 0]
    prior = np.vstack([prior, np.zeros((basis.shape[1] + 1, 2))])
    for _ in range(6):
        xt = (design * w).T
        normal = np.einsum("in,nj->ij", xt, design) + np.diag(ridge)
        rhs = np.einsum("in,nj->ij", xt, y) + ridge[:, None] * prior
        transform = np.linalg.solve(normal, rhs)
        err = np.linalg.norm(y - np.einsum("ni,ij->nj", design, transform), axis=1)
        w = reliability * np.minimum(1, (1.6 * np.median(err) + 1e-6) / (err[:, None] + 1e-6))
    return u, transform[-1], transform[:-1]


def _predict(x, y, prior, basis, folds, confidence=None):
    predictions = np.empty(y.shape, dtype=float)
    for fold in np.unique(folds):
        train = folds != fold
        u, v, mat = regress(
            x[train],
            y[train],
            prior,
            basis[train],
            None if confidence is None else confidence[train],
        )
        design = np.column_stack([x[~train] - u, basis[~train]])
        predictions[~train] = np.einsum("ni,ij->nj", design, mat) + v
    return predictions


def _select(x, y, prior, basis, folds, tiles, sizes):
    """Prefer a weaker field on near ties. Test tail risk and geographic coverage."""
    global_pred = _predict(x, y, prior, basis[:, :0], folds)
    err = np.linalg.norm(global_pred - y, axis=1)
    median, tail = np.percentile(err, [50, 90])
    best = median + 0.35 * tail
    regions = [tiles == t for t in np.unique(tiles) if (tiles == t).sum() >= 6]
    ref = np.array([np.median(err[r]) for r in regions])
    width, weight, residual = 0, 0.0, median
    for size in sizes:
        delta = _predict(x, y, prior, basis[:, :size], folds) - global_pred
        for strength in (0.5, 0.75, 0.9, 1.0):
            e = np.linalg.norm(global_pred + strength * delta - y, axis=1)
            mid, p90 = np.percentile(e, [50, 90])
            score = mid + 0.35 * p90
            if mid >= 0.98 * median or p90 > tail or score >= 0.99 * best:
                continue
            # A few dense tiles must not decide the result for the entire image.
            if len(regions) < 6 or np.mean([np.median(e[r]) for r in regions] < ref) < 0.6:
                continue
            width, weight, residual, best = size, strength, mid, score
    u, v, mat = regress(x, y, prior, basis[:, :width])
    if width and weight < 1:
        _, v0, m0 = regress(x, y, prior, basis[:, :0])
        mat *= weight
        mat[:2] += (1 - weight) * m0
        v = weight * v + (1 - weight) * v0
    return float(median), float(residual), (u, v, mat), weight


def _contrast(points):
    """Robust chroma spread around the centre, invariant to white balance."""
    return float(np.percentile(np.linalg.norm(points - np.median(points, axis=0), axis=1), 75))


def _apply(x, basis, params):
    u, v, coeff = params
    design = np.column_stack([x - u, basis[:, : len(coeff) - 2]])
    return np.einsum("ni,ij->nj", design, coeff) + v


def _guarded_fit(x, y, prior, expanded, confidence, baseline):
    # Only restore lost spread. Bounds prevent weak/noisy fields from attaining
    # apparent agreement by either desaturating or greatly amplifying colours.
    u, v, coeff = regress(x, y, prior, expanded, confidence)
    dark = expanded[:, 9] <= np.median(expanded[:, 9])
    before = _contrast(_apply(x[dark], expanded[dark], baseline))
    after = _contrast(_apply(x[dark], expanded[dark], (u, v, coeff)))
    gain = float(np.clip(before / max(after, 1e-8), 1, 1.04))
    return (u, v * gain, coeff * gain), gain


def _gradient_trial(x, y, prior, basis, folds, tiles, params, weight, mode):
    """Test a position-dependent exposure response without using the other night."""
    width = len(params[2]) - 2
    global_pred = np.empty(y.shape, dtype=float)
    baseline = np.empty_like(global_pred)
    trial = np.empty_like(global_pred)
    xy = basis[:, :2]
    # Approximate emission cosine. Downweight foreshortened training patches
    # but score every held-out tile, including the limb, at its original weight.
    confidence = np.clip(1 - np.sum(xy**2, axis=1), 0.125, 1) ** 0.75
    expanded = np.column_stack([basis, xy * basis[:, 9:10]])
    for fold in np.unique(folds):
        train = folds != fold
        tx, ty, b = x[train], y[train], basis[train]
        g = regress(tx, ty, prior, b[:, :0])
        u, v, c = regress(tx, ty, prior, b[:, :width])
        c *= weight
        c[:2] += (1 - weight) * g[2]
        original = (u, weight * v + (1 - weight) * g[1], c)
        adjusted, _ = _guarded_fit(tx, ty, prior, expanded[train], confidence[train], original)
        query = x[~train], expanded[~train]
        global_pred[~train] = _apply(*query, g)
        baseline[~train] = _apply(*query, original)
        trial[~train] = _apply(*query, adjusted)
    dark = basis[:, 9] <= np.median(basis[:, 9])
    ref = np.linalg.norm(baseline - y, axis=1)
    err = np.linalg.norm(trial - y, axis=1)
    base = np.linalg.norm(global_pred - y, axis=1)
    groups = [tiles == t for t in np.unique(tiles) if (tiles == t).sum() >= 6]
    wins = np.mean([np.median(err[g]) < np.median(base[g]) for g in groups])
    before = _contrast(baseline[dark])
    after = _contrast(trial[dark])
    report = dict(
        dark_spread_before=before,
        dark_spread_after=after,
        dark_error_before=float(np.median(ref[dark])),
        dark_error_after=float(np.median(err[dark])),
        p90_before=float(np.percentile(ref, 90)),
        p90_after=float(np.percentile(err, 90)),
        median_before=float(np.median(ref)),
        median_after=float(np.median(err)),
        winning_fraction=float(wins),
    )
    # A standardised spatial model can only replace the simpler one when
    # supported by the data. Reject contraction, excessive tails or weak effects.
    candidate, gain = _guarded_fit(x, y, prior, expanded, confidence, params)
    report["contrast_gain"] = gain
    interaction = np.linalg.norm(candidate[2][-2:])
    report["interaction_norm"] = float(interaction)
    accepted = bool(
        gain < 1.04
        and wins >= 0.60
        and np.median(err) < 0.98 * np.median(base)
        and np.percentile(err, 90) < np.percentile(base, 90)
        and after >= 0.98 * before
        and np.median(err) <= np.median(ref)
        and np.median(err[dark]) <= np.median(ref[dark])
        and np.percentile(err, 90) <= 1.04 * np.percentile(ref, 90)
        and interaction > 0.2 * np.median(ref)
    )
    fraction = 0.0
    if accepted:
        fraction = 1.0
        # In a near tie, average the two predictions in log chroma. Neither
        # observation is a target for the other. Both centres equal median(x).
        if mode == "auto" and np.median(err) > 0.98 * np.median(ref):
            fraction = 0.5
            u, v, c = candidate
            blended = c * fraction
            blended[: len(params[2])] += (1 - fraction) * params[2]
            candidate = (u, fraction * v + (1 - fraction) * params[1], blended)
            trial = fraction * trial + (1 - fraction) * baseline
    report["fraction"] = fraction
    report["selected_cv"] = (
        float(np.median(np.linalg.norm(trial - y, axis=1))) if accepted else report["median_before"]
    )
    report["accepted"] = accepted
    return candidate, report


def _calibrate(x, y, prior, pts, source, pose, spatial, standard, gradient):
    shape = source.body.shape
    geometry = []
    if pose:
        matrix = np.asarray(pose["transform"])
        center = (matrix[:, 2] + 0.5) * 2 / shape[::-1] - 1
        radii = 2 * np.linalg.norm(matrix[0, :2]) / np.array(shape[::-1])
        geometry = np.r_[center, radii].tolist()
    basis = disc_basis(pts, shape, geometry)
    tx, ty = np.floor((basis[:, :2] + 1) * 4).astype("i").T
    folds = (tx % 2) + 2 * (ty % 2)
    tiles = tx + 32 * ty
    sizes = []
    if len(np.unique(folds)) < 3:
        folds = np.arange(len(x)) % 4
    elif spatial and len(x) >= 72 and np.min(basis[:, :2].std(axis=0)) > 0.16:
        sizes.append(5)
        if pose and len(x) >= 500 and np.min(basis[:, :2].std(axis=0)) > 0.32:
            sizes.append(9)
            level = local_level(subtract(source.rgb, source.plane), source.peak, max(shape))
            local = cv2.remap(level, pts.astype("f")[:, None, :], None, cv2.INTER_LINEAR)
            basis = np.column_stack([basis, local.ravel()])
            sizes.append(10)
    global_cv, residual, params, weight = _select(x, y, prior, basis, folds, tiles, sizes)
    trial = None
    if standard and gradient != "off" and 10 in sizes and weight > 0 and len(x) >= 1000:
        candidate, trial = _gradient_trial(
            x, y, prior, basis, folds, tiles, params, weight, gradient
        )
        if trial["accepted"]:
            params, weight, residual = (
                candidate,
                weight + (1 - weight) * trial["fraction"],
                trial["selected_cv"],
            )
    return global_cv, residual, params, weight, geometry, trial


def fit(
    source, ref=None, use_anchor=True, *, spatial=True, pose=None, ref_pose=None, gradient="auto"
):
    from .geometry import geography_pairs

    a, sa = summary(source.samples[source.valid])
    notes = []
    baseline = residual = global_cv = None
    field = []
    field_geometry = []
    field_weight = 0.0
    trial = None
    count = 0
    standard = ref is None
    if standard:
        scale = np.clip([0.035, 0.057] / np.maximum(sa, 0.012), 0.4, 2.5)
        scale[sa < 0.004] = 1
        b = np.zeros(2)
        mat = np.diag(scale)
        method = "standard"
        if use_anchor:
            ref = anchor()
    else:
        b, sb = summary(ref.samples[ref.valid])
        mat = np.diag(np.clip(sb / np.maximum(sa, 0.003), 0.15, 24.0))
        method = "distribution"
    local = standard and pose is not None and "location" in pose
    geodetic = False
    if ref is not None:
        matched = None
        if local:
            from .locator import chroma_scale, local_pairs, regional_offset

            pose["chroma_scale"] = chroma_scale(source, pose)

            matched = local_pairs(source, pose)
            geodetic = matched is not None
        elif pose and (standard or ref_pose):
            matched = geography_pairs(source, ref, pose, ref_pose)
            geodetic = matched is not None
            if matched is None:
                notes.append("共同可见区域不足，改用图像特征匹配")
        if matched is None and not local:
            matched = pairs(source, ref)
        if matched is not None:
            x, y, pts = matched
            count = len(x)
            if local:
                _, sx = summary(x)
                _, sy = summary(y)
                # Broad colour populations can determine slopes from the data;
                # do not give a large ridge prior to an already steep response.
                support = np.clip((min(sx) - 0.006) / 0.003, 0.0, 1.0)
                cap = 3.0 - 0.5 * support * np.clip((sy - 0.024) / 0.01, 0.0, 1.0)
                mat = np.diag(np.clip(sy / np.maximum(sx, 0.006), 1.0, cap))
            global_cv, residual, params, weight, geometry, trial = _calibrate(
                x, y, mat, pts, source, pose if geodetic else None, spatial, standard, gradient
            )
            u, v, coeff = params
            transform = coeff[:2]
            baseline = float(np.median(np.linalg.norm(y - x, axis=1)))
            singular = np.linalg.svd(transform, compute_uv=False)
            reliable = singular[0] < 35 and singular[-1] > 0.05 and np.linalg.det(transform) > 0
            if standard:
                reliable &= singular[0] < 6 and singular[-1] > 0.20 and min(sa) > 0.003
            if reliable and residual < 0.9 * max(
                0.003, np.median(np.linalg.norm(y - np.median(y, axis=0), axis=1))
            ):
                a, b, mat, method = u, v, transform, "landmarks"
                field = coeff[2:].tolist()
                if field:
                    field_weight, field_geometry = weight, geometry
            elif local and max(sa) < 1e-5:
                # A replicated monochrome image carries no measured colour information.
                a = b = np.median(x, axis=0)
                mat = np.eye(2)
                method = "monochrome"
            elif local:
                # A small patch may constrain the offset but not both colour axes.
                # Keep a full-rank, bounded diagonal response in this case.
                a = np.median(x, axis=0)
                # In a broad field with a weak colour regression, do not use
                # the highest prior gains as an unconstrained final transform.
                span = min(source.body.shape) / (pose["radius_px"] * source.scale)
                risk = np.clip((span - 0.20) / 0.25, 0, 1)
                limit = np.clip(sy / np.maximum(sx, 0.01), 1.0, 2.5)

                # Only temper a fallback when its projected chroma dispersion
                # already approaches or exceeds the geographically matched signal.
                def dispersion(data):
                    return np.median(np.linalg.norm(data - np.median(data, axis=0), axis=1))

                prior = np.clip(sy / np.maximum(sx, 0.008), 1.0, 3.0)
                ratio = dispersion((x - a) * prior) / max(0.003, dispersion(y))
                risk *= np.clip((ratio - 0.85) / 0.25, 0.0, 1.0)
                pose["gain_guard"] = float(risk)
                mat = (1 - risk) * mat + risk * np.diag(limit)
                b = regional_offset(y - np.einsum("ni,ij->nj", x - a, mat), pts, pose)
                method = "regional"
        if standard:
            if method in ("landmarks", "regional", "monochrome"):
                if local:
                    scatter = np.median(np.linalg.norm(y - np.median(y, axis=0), axis=1))
                    pose["color_error_ratio"] = float(residual / max(0.003, scatter))
                    if method != "monochrome" and not field:
                        from .local import detail_support
                        from .locator import sample

                        projected = np.einsum("ni,ij->nj", x - a, mat)
                        level = sample(luminance(source.rgb), pts)
                        pose["detail_gain"] = detail_support(projected, y, pts, level, pose)
                        pose["detail_levels"] = np.percentile(level, [40, 85]).tolist()
                    pose["color_solution"] = {
                        "landmarks": "matrix",
                        "regional": "offset",
                        "monochrome": "none",
                    }[method]
                method = "lroc"
            else:
                notes.append("LROC 地貌或色彩相关性不足，已采用亮区统计标准化")
        else:
            if method == "distribution":
                notes.append("共同地貌或色彩相关性不足，已改用整体色彩分布匹配")
            notes.extend("参考图" + s for s in ref.notes)
    if max(sa) < 0.004:
        notes.append("月面色差很小，可能缺少可恢复的彩色信号")
    return dict(
        method=method,
        pairs=count,
        candidate_cv_error=residual,
        global_cv_error=global_cv,
        uncorrected_error=baseline,
        center=a.tolist(),
        target=b.tolist(),
        matrix=mat.tolist(),
        spread=sa.tolist(),
        warnings=source.notes + notes,
        field=field,
        field_geometry=field_geometry,
        field_weight=field_weight,
        gradient_trial=trial,
        geodetic=geodetic,
    )
