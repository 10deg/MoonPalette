"""Repair colour fringes along the external lunar silhouette only."""

import cv2
import numpy as np

from . import limb_reference


def silhouette(body):
    # Do not treat dark craters or gaps surrounded by lunar terrain as sky.
    contours, _ = cv2.findContours(body, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return cv2.drawContours(np.zeros_like(body), contours, -1, 1, cv2.FILLED)


def width(frame, sigma, diameter=None):
    """Width of the taper, in original pixels."""
    if diameter is None:
        diameter = max(cv2.boundingRect(frame.body)[2:]) / frame.scale
    return float(min(24, 0.021 * diameter, max(6, 0.0065 * diameter, 1.6 * sigma)))


def smooth(t):
    u = np.clip(t, 0, 1)
    return u * u * (3 - 2 * u)


def repair(c, lum, exterior, peak, radius, allowed=None):
    """Interpolate log chroma along the inward normal, leaving luminance untouched.

    Only accept illuminated edges with a dark exterior and reliable interior
    support. A large disagreement with the interior is required away from the
    silhouette. Work on sparse boundary indices, not a stack of full frames.
    """
    if radius < 2 or not exterior.any() or exterior.all():
        return
    dist = cv2.distanceTransform(exterior, cv2.DIST_L2, 5)
    select = (dist > 0) & (dist < radius)
    if allowed is not None:
        select &= allowed != 0
    y, x = np.nonzero(select)
    if not len(y):
        return
    # The distance gradient is noisy at the jagged outline of a sharpened image.
    base = cv2.GaussianBlur(exterior.astype("f"), (0, 0), radius * 0.35)
    nx = cv2.Sobel(base, -1, 1, 0)[y, x]
    ny = cv2.Sobel(base, -1, 0, 1)[y, x]
    length = np.maximum(np.hypot(nx, ny), 1e-6)
    nx, ny = nx / length, ny / length
    depth = dist[y, x] - 0.5
    h, w = lum.shape

    def at(d, tangent=0):
        delta = d * radius - depth
        i = np.rint(y + ny * delta + nx * tangent * radius).astype("i")
        j = np.rint(x + nx * delta - ny * tangent * radius).astype("i")
        return np.clip(i, 0, h - 1), np.clip(j, 0, w - 1)

    outside = at(-0.30)
    valid = (exterior[outside] == 0) & (lum[outside] < 0.07 * peak)
    # Reject diffuse terminators and narrow sunlit slivers.
    # A single inward sample often lands on a dark crater floor immediately
    # behind a sunlit ridge. Pool nearby depths, without accepting isolated spikes.
    level = cv2.GaussianBlur(lum, (0, 0), max(0.65, radius * 0.07))
    ridge = np.maximum.reduce([level[at(d)] for d in (0.18, 0.32, 0.48)])
    lit = smooth((ridge / peak - 0.045) / 0.115)
    if not (valid & (lit > 0)).any():
        return
    total = np.zeros_like(nx)
    ref = np.zeros((len(x), 2), "f")
    for d in (0.72, 0.90, 1.08):
        for t in (-0.16, 0, 0.16):
            pos = at(d, t)
            level = lum[pos]
            good = (dist[pos] > 0.58 * radius) & (level > 0.09 * peak) & (level < 0.98)
            if allowed is not None:
                good &= allowed[pos] != 0
            weight = good / (1 + ((level - lum[y, x]) / (0.25 * peak)) ** 2)
            ref += weight[:, None] * c[pos]
            total += weight
    ref /= np.maximum(total, 1e-6)[:, None]
    delta = ref - c[y, x]
    mismatch = np.hypot(delta[:, 0], delta[:, 1])
    amount = valid * lit * smooth(total / 0.65)
    amount *= smooth((radius - depth) / (0.73 * radius))
    amount *= smooth((mismatch - 0.008) / 0.044)
    c[y, x] += (amount * 0.96)[:, None] * delta


def ridge_depth(frame, sigma, diameter=None):
    """Maximum search depth. This is not the unconditional repair width."""
    if diameter is None:
        diameter = max(cv2.boundingRect(frame.body)[2:]) / frame.scale
    return min(7 * width(frame, sigma, diameter), 0.047 * diameter)


def ridges(
    c,
    aligned,
    lum,
    exterior,
    peak,
    width,
    reach,
    scale,
    *,
    guarded=False,
    spectral=False,
    echo_transform=None,
    chroma_sigma=2.5,
    pose=None,
    pixel_scale=1.0,
    start=0,
    allowed=None,
):
    """Reject chromatic spikes co-located with high-contrast, mismatched channel detail."""
    if width < 2 or not exterior.any() or exterior.all():
        return
    depth = cv2.distanceTransform(exterior, cv2.DIST_L2, 5)
    select = (depth > 0) & (depth < reach) & (lum > peak * 0.02)
    if allowed is not None:
        select &= allowed != 0
    y, x = np.nonzero(select)
    if not len(x):
        return

    # Remove the local colour gain before measuring differential fine structure.
    # A strongly coloured material with identical edge responses should be spared.
    base = cv2.GaussianBlur(aligned, (0, 0), max(0.75, 2.1 * scale))
    g = aligned[:, :, 1]
    mean = np.maximum(base[:, :, 1], 0.055 * peak)
    residual = (aligned[:, :, ::2] * base[:, :, 1:2] - base[:, :, ::2] * g[:, :, None]) / mean[
        :, :, None
    ]

    def rms(a):
        return np.sqrt(cv2.GaussianBlur(a * a, (0, 0), max(1.0, 3.2 * scale)))

    # Area resampling reduces the native high-frequency contrast and,
    # more strongly, inter-channel differences. Bound preview compensation.
    contrast = rms(g - base[:, :, 1]) / mean / max(0.78, scale**0.25)
    channels = rms(residual)
    mismatch = channels.max(2) / mean / max(0.55, scale**0.62)
    # Find nearby well-lit, stable pixels. Give little weight to other
    # sharpened peaks or to the same fringe along the limb.
    support = smooth((depth - width) / (0.65 * width)) * smooth((lum / peak - 0.09) / 0.22)
    if allowed is not None:
        support *= allowed
    support /= 1 + (contrast / 0.22) ** 4 + (mismatch / 0.10) ** 4
    size = 2 * round(1.55 * width) + 1

    def pool(a):
        return cv2.blur(cv2.blur(a, (size, size)), (size, size))[y, x]

    total = pool(support)
    ref = pool(c * support[:, :, None]) / np.maximum(total[:, None], 1e-6)
    delta = c[y, x] - ref
    norm = np.linalg.norm(delta, axis=1)
    local = smooth((contrast[y, x] - 0.075) / 0.145) * smooth((mismatch[y, x] - 0.035) / 0.07)
    trust = smooth((reach - depth[y, x]) / (0.29 * reach)) * smooth(total / 0.035)
    # Retain variation where neighbouring materials genuinely differ.
    second = pool((c[:, :, 0] ** 2 + c[:, :, 1] ** 2) * support) / np.maximum(total, 1e-6)
    spread = np.sqrt(np.maximum(second - np.sum(ref**2, axis=1), 0))
    limit = np.clip(0.013 + 0.55 * spread, 0.022, 0.070)
    amount = local * trust * np.clip(1 - limit / np.maximum(norm, 1e-6), 0, 1)
    if guarded or spectral:
        if spectral:
            active = (amount > 0) | (
                (depth[y, x] < 1.25 * width) & (trust > 0) & (norm > limit * 0.55)
            )
        else:
            active = amount > 0
        if active.any():
            i, j = y[active], x[active]
            direction = delta[active] / norm[active, None]
            evidence = limb_reference.evidence(
                pose, j, i + start, pixel_scale, direction, polar=spectral
            )
            # Avoid reviving optical fringes close to the sky boundary.
            confidence = smooth((depth[i, j] / width - 0.45) / 0.33)
            amount[active] = limb_reference.retain(
                c[i, j], delta[active], norm[active], amount[active], evidence, confidence
            )
            if spectral:
                shallow = depth[i, j] < 1.25 * width
                if shallow.any():
                    k = np.flatnonzero(active)[shallow]
                    a, b = y[k], x[k]
                    cross = cv2.GaussianBlur(
                        residual[:, :, 0] * residual[:, :, 1], (0, 0), max(1.0, 3.2 * scale)
                    )
                    amount[k] = residual_repair(
                        c[a, b],
                        delta[k],
                        norm[k],
                        amount[k],
                        limit[k],
                        depth[a, b],
                        width,
                        trust[k],
                        contrast[a, b],
                        mismatch[a, b],
                        channels[a, b] ** 2,
                        cross[a, b],
                        evidence[shallow],
                    )
    c[y, x] -= delta * amount[:, None]
    if echo_transform is not None:
        # In the outermost band the sky can dominate the derivative estimates.
        weight = trust * smooth((depth[y, x] / width - 0.28) / 0.65)
        weight *= smooth((contrast[y, x] - 0.06) / 0.10) * smooth((mismatch[y, x] - 0.025) / 0.05)
        keep = (weight > 0) & (norm > limit * 0.5)
        if keep.any():
            a, b = y[keep], x[keep]
            observed, predicted = detail_echo(
                aligned,
                residual,
                g - base[:, :, 1],
                a,
                b,
                scale,
                peak,
                chroma_sigma,
                echo_transform,
            )
            axis = observed / np.maximum(np.linalg.norm(observed, axis=1, keepdims=True), 1e-7)
            evidence = limb_reference.evidence(pose, b, a + start, pixel_scale, axis, polar=True)
            # Smoothly varying local colour on well exposed, nearby terrain.
            size = 2 * max(3, round(9 * scale)) + 1
            stable = smooth((lum / peak - 0.055) / 0.16) * exterior / (1 + (mismatch / 0.09) ** 2)
            if allowed is not None:
                stable *= allowed
            density = cv2.blur(stable, (size, size))[a, b]
            nearby = cv2.blur(c * stable[:, :, None], (size, size))[a, b] / np.maximum(
                density[:, None], 1e-6
            )
            c[a, b] -= echo_correction(
                c[a, b],
                ref[keep],
                axis,
                observed,
                predicted,
                limit[keep],
                weight[keep] * smooth(density / 0.16),
                evidence,
                nearby,
            )


def detail_echo(rgb, residual, detail, y, x, scale, peak, sigma, transform):
    """Compare measured channel residuals with a local derivative model.

    A displacement couples to the first derivatives of green. A blur mismatch
    couples to high-pass detail. Fit each term separately with a noise floor,
    using the prediction only as corroboration, never as a new colour.
    """
    size = 2 * max(3, round(8 * scale)) + 1

    def moment(v):
        return cv2.blur(v, (size, size))[y, x]

    def at_scale(v):
        return cv2.GaussianBlur(v, (0, 0), max(0.65, sigma))[y, x]

    green = cv2.GaussianBlur(rgb[:, :, 1], (0, 0), max(0.6, scale))
    pred = np.zeros((len(y), 2), "f")
    for feature in (
        detail,
        cv2.Sobel(green, -1, 1, 0, scale=0.125),
        cv2.Sobel(green, -1, 0, 1, scale=0.125),
    ):
        cov = moment(residual * feature[:, :, None])
        pred += cov * (at_scale(feature) / (moment(feature**2) + (0.01 * peak) ** 2))[:, None]
    # The hue comparison has to be in the same calibrated space as the image.
    denom = np.maximum(at_scale(rgb[:, :, ::2]), 0.05 * peak)

    def calibrated(v):
        return np.einsum("ij,jk->ik", v / denom, transform)

    return calibrated(at_scale(residual)), calibrated(pred)


def echo_correction(source, background, axis, observed, predicted, limit, weight, evidence, nearby):
    """Remove only a supported, signed echo. Leave orthogonal colour intact."""

    def along(a):
        return np.sum(axis * a, axis=1)

    projection = along(predicted)
    agree = projection / np.maximum(np.linalg.norm(predicted, axis=1), 1e-7)
    trust = weight * smooth((agree - 0.35) / 0.55) * smooth((projection - 0.002) / 0.012)
    # The measured echo cannot consume the local material allowance or
    # reverse the hue. Protect either sign of a supported spectral slope.
    # The spectral vote has already been tapered for projection error
    # and colour direction. Treat reliable agreement as a veto.
    protection = smooth((evidence - 0.005) / 0.075)
    reserve = limit * (0.55 + 0.5 * protection)
    # Permit restoring a suppressed colour when the neighbouring hue
    # corroborates it. Do not force these changes to point toward grey.
    here = along(source)
    local = along(source - nearby)
    wide = along(source - background)
    headroom = np.maximum(
        np.minimum(local, np.minimum(here, wide - reserve)), local * smooth(-here / 0.012)
    )
    amount = np.minimum.reduce(
        [along(observed), projection, 0.55 * headroom, np.full_like(projection, 0.025)]
    )
    return axis * (np.maximum(amount, 0) * trust * (1 - protection))[:, None]


def residual_repair(
    source,
    delta,
    norm,
    amount,
    limit,
    depth,
    width,
    trust,
    contrast,
    mismatch,
    energy,
    cross,
    support,
):
    """Attenuate remaining edge colour only along measured channel discrepancies."""
    # The fraction of local chromatic detail energy along the candidate
    # colour error limits correction of unrelated hue differences.
    unit = delta / np.maximum(norm[:, None], 1e-6)
    along = np.sum(energy * unit**2, axis=1) + 2 * cross * unit[:, 0] * unit[:, 1]
    share = along / np.maximum(energy.sum(1), 1e-12)
    confidence = smooth((share - 0.48) / 0.42) * smooth((mismatch - 0.015) / 0.06)
    confidence *= smooth((contrast - 0.035) / 0.105) * smooth((1.25 - depth / width) / 0.65)
    # Keep more of the remaining colour where local material varies or
    # independent measurements support the same direction.
    reserve = limit * 0.55 + 0.012 * support
    extra = np.clip(1 - amount - reserve / np.maximum(norm, 1e-6), 0, 1)
    # Stop short of crossing neutral along the proposed correction axis.
    current = source - amount[:, None] * delta
    room = np.maximum(0, np.sum(current * unit, axis=1)) / np.maximum(norm, 1e-6)
    return amount + 0.75 * np.minimum(extra, room) * confidence * trust * (1 - 0.75 * support)
