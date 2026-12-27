"""Blind local registration against the bundled near-side atlas.

Only intensities and feature geometry enter the search. Colour samples are
looked up after a physical projection has passed independent texture checks.
"""

from dataclasses import replace
from functools import lru_cache

import cv2
import numpy as np

from .analysis import luminance
from .assets import asset
from .geometry import project
from .matching import anchor

SIZE = 1152
RADIUS = 0.477 * SIZE
CENTER = (SIZE - 1) / 2


def texture(level, peak):
    log = np.log(np.maximum(level, 0.04 * peak))
    high = log - cv2.GaussianBlur(log, (0, 0), 18)
    return np.clip(128 + 95 * high, 0, 255).astype("u1")


def descriptors(gray, mask, limit):
    keys, vec = cv2.SIFT_create(nfeatures=limit, contrastThreshold=0.012).detectAndCompute(
        gray, mask.astype("u1")
    )
    xy = np.float32([k.pt for k in keys]).reshape(-1, 2)
    if vec is None:
        return xy, None
    return xy, np.sqrt(vec / (vec.sum(1)[:, None] + 1e-6))


@lru_cache(maxsize=2)
def landmarks(dense=False):
    ref = anchor()
    if not dense:
        return descriptors(texture(luminance(ref.rgb), ref.peak), ref.valid, 30000)
    # A finer sampling phase reveals small extrema in the same bundled atlas.
    # Build this index lazily only for unresolved crops.
    side = round(SIZE * 1.8)
    gray = cv2.resize(luminance(ref.rgb), (side, side), interpolation=cv2.INTER_CUBIC)
    return dense_descriptors(gray)


def dense_descriptors(gray):
    ref = anchor()
    side = gray.shape[0]
    valid = cv2.resize(ref.valid.astype("u1"), (side, side), interpolation=cv2.INTER_NEAREST)
    pts, desc = descriptors(texture(gray, ref.peak), valid, 40000)
    return (pts + 0.5) * (SIZE / side) - 0.5, desc


@lru_cache(maxsize=1)
def fine_landmarks():
    """Load native fine detail only if all compact-atlas searches failed."""
    path = asset("lroc-fine.npz")
    if not path.is_file():
        return None
    with np.load(path) as data:
        return dense_descriptors(data["gray"].astype("f") / 255)


def unproject(xy, geo):
    """Normalized image coordinates to east longitude, north latitude, near hemisphere only."""
    x, y = xy.T
    lon0, lat0, diam = np.radians(geo)
    r = np.hypot(x, y)
    k = np.cos(diam / 2)
    t = r * np.sin(diam / 2)
    angle = np.arcsin(np.clip(r / np.hypot(k, t), 0, 1)) - np.arctan2(t, k)
    z = np.cos(angle)
    factor = np.sin(angle) / np.maximum(r, 1e-12)
    east, north = x * factor, -y * factor
    lon = lon0 + np.arctan2(east, z * np.cos(lat0) - north * np.sin(lat0))
    lat = np.arcsin(np.clip(north * np.cos(lat0) + z * np.sin(lat0), -1, 1))
    return np.degrees(lon), np.degrees(lat), r <= 1


def similarity(points, pix, weights):
    # Rotation, isotropic scale and translation. Handedness is tested separately.
    x = points[:, 0] + 1j * points[:, 1]
    y = pix[:, 0] + 1j * pix[:, 1]
    w = weights / weights.sum()
    u, v = np.sum(w * x), np.sum(w * y)
    den = np.sum(w * abs(x - u) ** 2)
    if den < 1e-8:
        raise ValueError("月面特征过于集中")
    a = np.sum(w * (x - u).conj() * (y - v)) / den
    b = v - a * u
    return np.array([[a.real, -a.imag, b.real], [a.imag, a.real, b.imag]])


def solve(points, pix, seed, geo, minimum=9):
    """Fit libration in two dimensions, eliminating the similarity parameters at each step."""
    lon, lat, _ = unproject((points - CENTER) / RADIUS, (0, 0, 0))
    view = np.array(geo if geo else (0.0, 0.0, 0.52), dtype=float)
    weights = seed.astype(float)

    def fit(v):
        pos = project(lon, lat, v)[0]
        mat = similarity(pos, pix, weights)
        return np.einsum("ij,kj->ik", pos, mat[:, :2]) + mat[:, 2] - pix, mat

    for step in range(9):
        residual, mat = fit(view)
        if not geo:
            jac = np.stack(
                [(fit(view + d)[0] - residual) / 0.02 for d in np.eye(3)[:2] * 0.02], axis=-1
            ).reshape(-1, 2)
            h = jac.T * np.repeat(weights, 2)
            delta = np.linalg.solve(
                np.einsum("ij,jk->ik", h, jac) + np.eye(2) * 0.002,
                -np.einsum("ij,j->i", h, residual.ravel()),
            )
            view[:2] = np.clip(view[:2] + np.clip(delta, -5, 5), [-11, -10], [11, 10])
            residual, mat = fit(view)
        # Admit matches far from the initial local affine patch after refinement.
        dist = np.linalg.norm(residual, axis=1) / max(0.01, np.linalg.norm(mat[0, :2]) / RADIUS)
        limit = 4.5 if step < 3 else 2.6
        weights = np.maximum(0, 1 - (dist / limit) ** 2) ** 2
        if (weights > 0).sum() < minimum:
            return None
    residual, mat = fit(view)
    return tuple(view.tolist()), mat, np.linalg.norm(residual, axis=1), weights > 0


def map_pixels(pixels, pose):
    mat = np.array(pose["transform"])
    inverse = cv2.invertAffineTransform(mat)
    xy = np.einsum("ij,kj->ik", pixels, inverse[:, :2]) + inverse[:, 2]
    lon, lat, visible = unproject(xy, pose["geometry"])
    coords, z = project(lon, lat, (0, 0, 0))
    return coords * RADIUS + CENTER, visible & (z > 0.14), lon, lat


def sample(image, xy):
    return cv2.remap(image, np.float32(xy)[:, None, :], None, cv2.INTER_LINEAR)[:, 0]


def grid(frame, pose):
    """Sample on a regular image grid, excluding the black sky and missing atlas pixels."""
    h, w = frame.body.shape
    step = max(3, round(np.sqrt(frame.valid.sum() / 1600)))
    pixels = np.mgrid[step // 2 : w : step, step // 2 : h : step].reshape(2, -1).T
    safe = cv2.erode(frame.valid.astype("u1"), np.ones((5, 5), "u1"))
    pixels = pixels[safe[pixels[:, 1], pixels[:, 0]] > 0]
    if len(pixels) < 40:
        return None
    atlas, good, _, _ = map_pixels(pixels, pose)
    mask = cv2.erode(anchor().valid.astype("u1"), np.ones((9, 9), "u1"))
    good &= sample(mask, atlas) > 0
    if good.sum() < 40 or good.mean() < 0.35:
        return None
    return pixels[good], atlas[good]


def verify(frame, pose):
    pair = grid(frame, pose)
    if pair is None:
        return False
    pix, atlas = pair

    def detail(f, coords, sigma):
        y = np.log(np.maximum(luminance(f.rgb), 0.04 * f.peak))
        return sample(
            cv2.GaussianBlur(y, (0, 0), max(0.6, sigma / 5)) - cv2.GaussianBlur(y, (0, 0), sigma),
            coords,
        )

    a = detail(frame, pix, np.clip(pose["radius_px"] * frame.scale / 70, 2, 35))
    b = detail(anchor(), atlas, RADIUS / 70)
    a, b = [np.clip(c, *np.percentile(c, [4, 96])).astype(float) for c in (a, b)]
    score = correlation(a, b)
    pose["texture_correlation"] = score
    return score > 0.35


def correlation(a, b):
    a = a.astype(float) - a.mean()
    b = b.astype(float) - b.mean()
    return float(np.sum(a * b) / max(1e-9, np.linalg.norm(a) * np.linalg.norm(b)))


def fine_detail(frame, scale):
    level = np.log(np.maximum(luminance(frame.rgb), 0.04 * frame.peak))
    return cv2.GaussianBlur(level, (0, 0), max(0.55, 0.85 * scale)) - cv2.GaussianBlur(
        level, (0, 0), max(1.0, 3.5 * scale)
    )


@lru_cache(maxsize=1)
def atlas_detail():
    return fine_detail(anchor(), 1.0)


def refine(frame, pose, wide=False):
    """Register the *whole* field, including areas outside the landmark hull.

    Solve for a local similarity about the image centre. A very sparse fit can
    have a good point residual and still have a scale/rotation bias at centre.
    """
    pair = grid(frame, pose)
    if pair is None:
        return
    pix, atlas = pair
    scale = pose["radius_px"] * frame.scale / RADIUS
    if not 0.4 <= scale <= 16:
        return
    signal = fine_detail(frame, scale)
    h, w = signal.shape
    keep = np.all((pix > 1.6 * scale) & (pix < [w - 1.6 * scale, h - 1.6 * scale]), axis=1)
    if keep.sum() < 80:
        return
    pix, atlas = pix[keep], atlas[keep]
    target = sample(atlas_detail(), atlas)
    target = (target - target.mean()) / max(1.0e-6, target.std())
    corr = correlation(sample(signal, pix), target)
    if corr < (0.28 if wide else 0.48):
        return
    gradient = cv2.merge([cv2.Sobel(signal, cv2.CV_32F, a, 1 - a, scale=0.125) for a in (1, 0)])
    centre = (np.array([w, h]) - 1) / 2
    arm = pix - centre
    span = max(w, h)
    # Positions are tied to the initial projection. No cumulative image resampling.
    param = np.zeros(4)

    def warp(v):
        dx, dy, s, r = v
        delta = np.array([[s, -r], [r, s]]) / span
        return pix + np.einsum("ij,kj->ik", arm, delta) + [dx, dy]

    for _ in range(10 if wide else 1):
        coords = warp(param)
        source = sample(signal, coords)
        gx, gy = sample(gradient, coords).T
        x, y = (arm / span).T
        jac = np.column_stack([gx, gy, gx * x + gy * y, gy * x - gx * y])
        jac -= jac.mean(0)
        residual = target * source.std() - (source - source.mean())
        weights = np.minimum(
            1.0, (1.7 * np.median(abs(residual)) + 1.0e-6) / (abs(residual) + 1.0e-6)
        )
        if not wide:
            jac[:, 2:] = 0
        else:
            # A centre estimate should not be dominated by relief or a bright
            # crater confined to one edge of a small field.
            weights *= np.exp(-2.0 * (x * x + y * y))
        delta = np.linalg.lstsq(jac * weights[:, None], residual * weights, rcond=None)[0]
        step = param + delta
        if (
            np.linalg.norm(step[:2]) > (3 if wide else 1) * scale
            or np.linalg.norm(step[2:]) > 0.14 * span
        ):
            break
        score = correlation(sample(signal, warp(step)), target)
        if score <= corr:
            break
        param, corr = step, score
        if np.linalg.norm(delta) < 0.025 * scale:
            break
    if not param.any():
        return
    dx, dy, s, r = param
    change = np.array([[s, -r], [r, s]]) / span
    mat = np.array(pose["transform"])
    mat += np.einsum("ij,jk->ik", change, mat)
    mat[:, 2] += param[:2] - np.einsum("ij,j->i", change, centre)
    pose.update(
        transform=mat.tolist(),
        radius_px=float(np.linalg.norm(mat[0, :2]) / frame.scale),
        refinement_px=(param[:2] / frame.scale).tolist(),
    )


def check_sparse(frame, pose):
    # The extra matches only nominate a location. Require independent spatial
    # support from finer intensity structure in at least three quadrants.
    pair = grid(frame, pose)
    if pair is None:
        return False
    pix, atlas = pair
    scale = pose["radius_px"] * frame.scale / RADIUS
    if min(frame.body.shape) / scale < 19:
        return False
    a = sample(fine_detail(frame, scale), pix)
    b = sample(atlas_detail(), atlas)
    mid = np.median(pix, axis=0)
    quads = (pix[:, 0] > mid[0]) + 2 * (pix[:, 1] > mid[1])
    scores = [
        correlation(a[quads == q], b[quads == q]) for q in range(4) if (quads == q).sum() >= 20
    ]
    score = correlation(a, b)
    pose["fine_correlation"] = score
    strict = pose["inliers"] < 4
    if (
        score < (0.72 if strict else 0.57)
        or sum(v > (0.54 if strict else 0.40) for v in scores) < 3
    ):
        return False
    return verify(frame, pose) and pose["texture_correlation"] > 0.56


def correspondences(frame, gray, mask, reference=None):
    points, des = descriptors(gray, mask, 1800)
    if des is None:
        return []
    # Map pyramid keypoints back before measuring coverage or estimating the camera.
    points = (points + 0.5) * (np.array(frame.body.shape[::-1]) / gray.shape[::-1]) - 0.5
    coords, ref = landmarks() if reference is None else reference
    matches = cv2.BFMatcher().knnMatch(des, ref, k=2)
    return [
        (a.distance / max(b.distance, 1e-6), a.distance, points[a.queryIdx], coords[a.trainIdx])
        for a, b in matches
        if b.distance > 0 and a.distance < 0.96 * b.distance
    ]


def unique_pairs(matches, sparse):
    # Repeated SIFT orientations and pyramid levels are not independent votes.
    used = set()
    pairs = []
    for ratio, _, src, dst in sorted(matches, key=lambda p: p[0] if sparse else p[1]):
        if not sparse and ratio >= 0.85:
            continue
        keys = ((0, *np.rint(src)), (1, *np.rint(dst)))
        if any(k in used for k in keys):
            continue
        used.update(keys)
        pairs.append((src, dst))
        if sparse and len(pairs) >= 120:
            break
    return pairs


def candidate(frame, geo, matches, flip, sparse=False):
    pairs = unique_pairs(matches, sparse)
    minimum = 3 if sparse else 12
    if len(pairs) < minimum:
        return None
    pix, atlas = np.asarray(pairs, dtype=float).transpose(1, 0, 2).copy()
    # A two-point similarity hypothesis is better conditioned on short arcs.
    estimate = cv2.estimateAffinePartial2D if sparse else cv2.estimateAffine2D
    initial, seed = estimate(pix, atlas, ransacReprojThreshold=2, maxIters=5000)
    if (
        initial is None
        or seed.sum() < (3 if sparse else 9)
        or np.linalg.det(initial[:, :2]) <= 0
        or np.linalg.cond(initial[:, :2]) > 2
    ):
        return None
    try:
        fit = solve(atlas, pix, seed.ravel() > 0, geo, 3 if sparse else 9)
    except (ValueError, np.linalg.LinAlgError):
        return None
    if fit is None:
        return None
    view, mat, errors, keep = fit
    radius = np.linalg.norm(mat[0, :2])
    if keep.sum() < (minimum if sparse else max(minimum, 0.2 * len(pix))):
        return None
    if not 0.28 * min(frame.body.shape) < radius < 25 * max(frame.body.shape):
        return None
    hull = cv2.convexHull(np.float32(pix[keep]))
    coverage = cv2.contourArea(hull) / frame.valid.sum()
    if coverage < (0.012 if sparse else 0.08):
        return None
    if flip:
        mat[0] *= -1
        mat[0, 2] += frame.body.shape[1] - 1
    pose = dict(
        branch="sparse" if sparse else "direct",
        geometry=view,
        origin="ephemeris" if geo else "local",
        transform=mat.tolist(),
        mirrored=flip,
        inliers=int(keep.sum()),
        median_px=float(np.median(errors[keep]) / frame.scale),
        radius_px=float(radius / frame.scale),
        coverage=float(coverage),
    )
    if (
        sparse
        or radius > 2.8 * RADIUS
        or np.linalg.norm(mat[:, 2] - np.array(frame.body.shape[::-1]) / 2) > 0.85 * radius
    ):
        refine(frame, pose, sparse or coverage < 0.24)
    if "refinement_px" in pose:
        lon, lat, _ = unproject((atlas[keep] - CENTER) / RADIUS, (0, 0, 0))
        predicted = project(lon, lat, view)[0]
        updated = np.array(pose["transform"])
        shifted = np.einsum("ij,kj->ik", predicted, updated[:, :2]) + updated[:, 2]
        observed = pix[keep].copy()
        if flip:
            observed[:, 0] = frame.body.shape[1] - 1 - observed[:, 0]
        pose["median_px"] = float(
            np.median(np.linalg.norm(shifted - observed, axis=1)) / frame.scale
        )
    if sparse and not check_sparse(frame, pose):
        return None
    h, w = frame.body.shape
    point = np.array([[(w - 1) / 2, (h - 1) / 2]])
    _, good, lon, lat = map_pixels(point, pose)
    centered = bool(good[0]) and bool(frame.body[h // 2, w // 2])
    if not centered:
        point = np.median(pix[keep], axis=0)[None, :]
        if flip:
            point[:, 0] = w - 1 - point[:, 0]
        _, valid, lon, lat = map_pixels(point, pose)
        if not valid[0]:
            return None
    pose["location"] = dict(lon=float(lon[0]), lat=float(lat[0]), center=centered)
    return pose if sparse or verify(frame, pose) else None


def patch_search(frame, geo, pool, flip):
    """Rank two-landmark proposals by patch texture before any local optimization."""
    pairs = unique_pairs(pool, True)
    if len(pairs) < 2:
        return None
    h, w = frame.body.shape
    if min(h, w) < 48 or max(h, w) > 4 * min(h, w):
        return None
    pix, atlas = np.array(pairs, dtype=float).transpose(1, 0, 2)
    view = geo or (0.0, 0.0, 0.52)
    lon, lat, _ = unproject((atlas - CENTER) / RADIUS, (0.0, 0.0, 0.0))
    xy = project(lon, lat, view)[0]
    a = pix[:, 0] + 1j * pix[:, 1]
    b = atlas[:, 0] + 1j * atlas[:, 1]
    i, j = np.triu_indices(len(pix), 1)
    baseline = abs(a[i] - a[j])
    d = abs(b[i] - b[j])
    # Plausible template span and separation of the two distinct locations.
    sides = d * min(w, h) / np.maximum(baseline, 1)
    use = (baseline > 0.23 * min(w, h)) & (d > 8) & (sides > 20) & (sides < 145)
    i, j = i[use], j[use]
    if not len(i):
        return None
    order = np.argsort(i + j)[:1500]
    i, j = i[order], j[order]
    rot = (b[i] - b[j]) / (a[i] - a[j])
    # Cheap coarse search at a bounded resolution. The original image is used
    # for the subsequent fit and the more stringent quadrant checks.
    small = cv2.resize(luminance(frame.rgb), (40, 40), interpolation=cv2.INTER_AREA)
    if flip:
        small = small[:, ::-1].copy()
    mask = cv2.resize(frame.valid.astype("u1"), (40, 40), interpolation=cv2.INTER_NEAREST)
    if flip:
        mask = mask[:, ::-1]
    v, u = np.where(mask[3:-3:2, 3:-3:2])
    if len(u) < 150:
        return None
    u, v = 2 * u + 3, 2 * v + 3
    log = np.log(np.maximum(small, 0.04 * frame.peak))
    source = (cv2.GaussianBlur(log, (0, 0), 0.7) - cv2.GaussianBlur(log, (0, 0), 3))[v, u]
    source -= source.mean()
    q = (u + 0.5) * w / 40 - 0.5 + 1j * ((v + 0.5) * h / 40 - 0.5)
    loc = rot[:, None] * (q - a[i, None]) + b[i, None]
    reference = cv2.remap(
        atlas_detail(), np.float32(loc.real), np.float32(loc.imag), cv2.INTER_LINEAR
    )
    reference -= reference.mean(1, keepdims=True)
    scores = np.einsum("ij,j->i", reference, source) / np.maximum(
        np.linalg.norm(reference, axis=1) * np.linalg.norm(source), 1.0e-8
    )
    for k in np.argsort(-scores)[:4]:
        if scores[k] < 0.38:
            break
        seed = [i[k], j[k]]
        try:
            mat = similarity(xy[seed], pix[seed], np.ones(2))
        except ValueError:
            continue
        if flip:
            mat[0] *= -1
            mat[0, 2] += w - 1
        pose = dict(
            branch="patch",
            geometry=view,
            origin="ephemeris" if geo else "local",
            transform=mat.tolist(),
            mirrored=flip,
            radius_px=float(np.linalg.norm(mat[0, :2]) / frame.scale),
            inliers=2,
            coverage=0.0,
        )
        refine(frame, pose, True)
        if not check_sparse(frame, pose):
            continue
        updated = np.array(pose["transform"])
        measured = pix.copy()
        if flip:
            measured[:, 0] = w - 1 - measured[:, 0]
        err = np.linalg.norm(
            np.einsum("ij,kj->ik", xy, updated[:, :2]) + updated[:, 2] - measured, axis=1
        )
        keep = err < 2.0 * pose["radius_px"] * frame.scale / RADIUS
        if not keep[seed].all():
            continue
        _, valid, longitude, latitude = map_pixels(np.array([[(w - 1) / 2, (h - 1) / 2]]), pose)
        if not valid[0] or not frame.body[h // 2, w // 2]:
            continue
        pose.update(
            location=dict(lon=float(longitude[0]), lat=float(latitude[0]), center=True),
            median_px=float(np.median(err[keep]) / frame.scale),
            inliers=int(keep.sum()),
        )
        return pose
    return None


def locate(frame, geo=None):
    """Ignore black padding during texture search, retaining the original pixel coordinates."""
    h, w = frame.body.shape
    x, y, width, height = cv2.boundingRect(frame.body)
    if min(x, y, w - x - width, h - y - height) > 0:
        roi = np.s_[y : y + height, x : x + width]
        margins = (
            frame.rgb[:y],
            frame.rgb[y + height :],
            frame.rgb[:, :x],
            frame.rgb[:, x + width :],
        )
        if frame.body[roi].mean() > 0.94 and not any(edge.any() for edge in margins):
            content = replace(
                frame,
                rgb=frame.rgb[roi],
                body=frame.body[roi],
                valid=frame.valid[roi],
                samples=frame.samples[roi],
            )
            pose = _locate(content, geo)
            if pose is not None:
                transform = np.asarray(pose["transform"])
                transform[:, 2] += [x, y]
                pose["transform"] = transform.tolist()
                center = np.array([[(w - 1) / 2, (h - 1) / 2]])
                _, valid, lon, lat = map_pixels(center, pose)
                if valid[0] and frame.body[h // 2, w // 2]:
                    pose["location"] = dict(lon=float(lon[0]), lat=float(lat[0]), center=True)
                else:
                    pose["location"]["center"] = False
                return pose
    return _locate(frame, geo)


def _locate(frame, geo):
    intensity = luminance(frame.rgb)
    mask = frame.valid
    pool = [[], []]
    for level in range(2):
        if level:
            if min(intensity.shape) < 224:
                break
            intensity = cv2.resize(intensity, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            mask = cv2.resize(
                mask.astype("u1"), intensity.shape[::-1], interpolation=cv2.INTER_NEAREST
            )
        # Recompute the detail band at each scale before extracting features.
        gray = texture(intensity, frame.peak)
        for flip in (False, True):
            step = -1 if flip else 1
            matches = correspondences(frame, gray[:, ::step], mask[:, ::step])
            pool[flip].extend(matches)
            pose = candidate(frame, geo, matches, flip)
            if pose is not None:
                return pose
    # Normalize the short side, independently of the camera sampling. In a
    # magnified patch several hundred sensor pixels may span only 40 atlas pixels.
    short = min(intensity.shape)
    levels = []
    for side in (128, 85, 66, 53, 44, 37, 31):
        if side > short * 1.05 or max(intensity.shape) * side / short > 512:
            continue
        g = cv2.resize(
            intensity, None, fx=side / short, fy=side / short, interpolation=cv2.INTER_AREA
        )
        m = cv2.resize(mask.astype("u1"), g.shape[::-1], interpolation=cv2.INTER_NEAREST)
        gray = texture(g, frame.peak)
        levels.append((gray, m))
        for flip in (False, True):
            step = -1 if flip else 1
            pool[flip].extend(correspondences(frame, gray[:, ::step], m[:, ::step]))
    for flip in (False, True):
        pose = candidate(frame, geo, pool[flip], flip, True)
        if pose is not None:
            return pose
    if levels:
        pose = search_index(frame, geo, levels, landmarks(True), "dense", pool)
        if pose is not None:
            return pose
    for flip in (False, True):
        pose = patch_search(frame, geo, pool[flip], flip)
        if pose is not None:
            return pose

    # Preserve all compact-atlas results. Do not mix the native and interpolated
    # indexes as votes or relax the geometric and texture checks for tiny crops.
    if levels:
        fine = fine_landmarks()
        if fine is not None:
            return search_index(frame, geo, levels, fine, "fine")
    return None


def search_index(frame, geo, levels, reference, branch, pool=None):
    for flip in (False, True):
        step = -1 if flip else 1
        matches = []
        for gray, mask in levels:
            matches.extend(correspondences(frame, gray[:, ::step], mask[:, ::step], reference))
        if pool is not None:
            pool[flip].extend(matches)
        pose = candidate(frame, geo, matches, flip, True)
        if pose is not None:
            pose["branch"] = branch
            return pose
    return None


def local_pairs(frame, pose):
    # Match the two smoothing scales in angular units even for a tight crop.
    pair = grid(frame, pose)
    if pair is None:
        return None
    pixels, atlas = pair
    sigma = max(1.0, pose["radius_px"] * frame.scale / 180)
    # Restrict the work grid, not the angular bandwidth. A fixed 12 px
    # ceiling previously changed the training distribution on oversampled crops.
    coords, source = pixels, frame.samples
    if sigma > 12:
        shape = np.array(source.shape[1::-1])
        size = np.maximum(1, np.rint(shape * 8 / sigma)).astype(int)
        source = cv2.resize(source, tuple(size), interpolation=cv2.INTER_AREA)
        coords = (pixels + 0.5) * (size / shape) - 0.5
        sigma = 8.0
    x = sample(cv2.GaussianBlur(source, (0, 0), sigma), coords)
    y = sample(cv2.GaussianBlur(anchor().samples, (0, 0), RADIUS / 180), atlas)
    return x, y, pixels


def chroma_scale(frame, pose):
    """Separate fine structure from pixel noise before selecting a smoothing radius."""
    sampling = pose["radius_px"] / (2.5 * RADIUS)
    lum = luminance(frame.rgb)
    mask = frame.valid
    kernel = np.float32([[1, -2, 1], [-2, 4, -2], [1, -2, 1]]) / 6

    def noise(im):
        # Unit-energy second difference, MAD scaled for independent Gaussian noise.
        return float(np.median(abs(cv2.filter2D(im, -1, kernel)[mask])) / 0.67449)

    pixel = noise(lum)
    chroma = noise(frame.rgb[..., 0] - frame.rgb[..., 1]) / max(1.0e-6, np.median(lum[mask]))

    def detail(sigma, noise_factor):
        mad = np.median(np.abs(lum - cv2.GaussianBlur(lum, (0, 0), sigma))[mask])
        return np.sqrt(max(mad**2 - (noise_factor * pixel) ** 2, 0.0))

    fine = detail(0.85, 0.55)
    broad = detail(3.4, 0.67)
    ratio = fine / max(broad, 1.0e-7)
    # Do not treat fine grain as optical resolution. Keep more spatial bandwidth
    # for small, quiet patches and do not scale sharpening noise with magnification.
    excess = np.clip((chroma - 0.018) / 0.010, 0.0, 1.0)
    base = np.clip(sampling, 0.7, 1.0) if sampling < 0.8 else 1.0
    undersampled = (1 - base) * np.clip((0.018 - chroma) / 0.01, 0, 1)
    factor = (
        np.clip(min(sampling, 0.28 / max(ratio, 0.001) / frame.scale), 1.0, 4.0)
        if sampling > 1.15
        else 1.0
    )
    scale = 1.0 + 0.47 * (factor - 1.0) - 0.55 * undersampled + 0.23 * excess
    pose["noise_estimate"] = float(chroma)
    return float(scale)


def regional_offset(differences, pixels, pose):
    """Downweight poorly resolved terrain in both source and atlas projections."""
    mat = np.asarray(pose["transform"])
    radius = np.linalg.norm(mat[0, :2])
    r2 = np.sum(((pixels - mat[:, 2]) / radius) ** 2, axis=1)
    if np.percentile(r2, 90) < 0.9**2:
        return np.median(differences, axis=0)
    atlas = map_pixels(pixels, pose)[0]
    rho2 = np.sum(((atlas - CENTER) / RADIUS) ** 2, axis=1)
    # Product of the projected area factors. Cap leverage of any one cell.
    weights = np.sqrt(np.maximum(1 - r2, 0) * np.maximum(1 - rho2, 0))
    weights = np.clip(weights, 0.025, 0.5)
    pose["limb_weighted"] = True
    out = []
    for col in differences.T:
        order = np.argsort(col)
        cum = np.cumsum(weights[order])
        out.append(np.interp(0.5 * cum[-1], cum - 0.5 * weights[order], col[order]))
    return np.array(out)
