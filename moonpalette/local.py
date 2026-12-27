"""Physical scale, independent exposure and evidence for a registered crop."""

import cv2
import numpy as np

from .analysis import luminance, ratios
from .locator import RADIUS, grid, sample
from .matching import anchor

MOON_KM = 1737.4
# Default Gaussian sigma in projected lunar km, before foreshortening.
SIGMA_KM = 3.55
BROAD_FACTOR = 1.04


def scale_model(frame, pose):
    """Match the angular bandwidth of the colour field, not the frame width."""
    radius = pose["radius_px"]
    km = MOON_KM / radius
    # The projected radial axis shortens by cos(emission), the tangential
    # axis does not. Use the geometric mean near the field centre. Bound
    # foreshortening since seeing and colour noise do not shrink at the limb.
    h, w = frame.body.shape
    xy = cv2.invertAffineTransform(np.array(pose["transform"])) @ np.array(
        [(w - 1) / 2, (h - 1) / 2, 1]
    )
    cosine = np.sqrt(max(0.0, 1 - float(xy @ xy)))
    projected = max(0.89, np.sqrt(cosine))
    noise = np.clip((pose.get("noise_estimate", 0) - 0.012) / 0.018, 0, 1)
    target = SIGMA_KM * projected / km * (1 + 0.16 * noise)
    # Retain a floor in sensor pixels and the old estimate for poorly
    # constrained views. Real fine structure limits smoothing at high sampling.
    legacy = pose["chroma_scale"]
    support = np.clip((pose["inliers"] - 4) / 10, 0, 1) * np.clip(
        (pose["texture_correlation"] - 0.38) / 0.30, 0, 1
    )
    factor = max(0.95 + 0.19 * noise, target / 2.5)
    factor = min(factor, max(1.4, legacy * 2.0))
    pose.update(
        km_per_pixel=float(km),
        projection_cosine=float(cosine),
        chroma_scale=float(legacy + support * (factor - legacy)),
    )


def smooth(rgb, lum, sigma):
    """Use a finer colour estimate across a resolved edge and a coarser one in flats."""
    if sigma < 0.65:
        return ratios(rgb, sigma)
    fine = max(0.55, sigma * 0.69)
    broad = BROAD_FACTOR * sigma
    # Local relative gradient at two resolutions. Structure must persist
    # across Gaussian scales. This suppresses isolated noisy guide pixels.
    a = cv2.GaussianBlur(rgb, (0, 0), fine)
    b = cv2.GaussianBlur(rgb, (0, 0), broad)
    y = luminance(a)
    mean = luminance(b)
    diff = np.abs(y - mean) / np.maximum(mean, 1e-4)
    gx = cv2.Sobel(mean, cv2.CV_32F, 1, 0, scale=0.125)
    gy = cv2.Sobel(mean, cv2.CV_32F, 0, 1, scale=0.125)
    gradient = cv2.magnitude(gx, gy) * sigma / np.maximum(mean, 1e-4)
    edge = np.clip((gradient + 0.5 * diff - 0.075) / 0.27, 0, 1)
    # Use the input luminance only to choose between measured chroma
    # estimates. Never synthesize colour from luminance or atlas detail.
    weight = edge * edge * (3 - 2 * edge)
    weight *= np.clip(lum / np.maximum(mean, 1e-4), 0, 1)
    coarse = ratios(b, 0)
    return coarse + weight[..., None] * (ratios(a, 0) - coarse)


def exposure(frame, pose):
    """Estimate an equivalent bright reference level from corresponding terrain."""
    pair = grid(frame, pose)
    if pair is None or pose["inliers"] < 6:
        return None
    pix, atlas = pair
    size = float(np.clip(pose["radius_px"] * frame.scale / 360, 1, 18))
    y = sample(cv2.GaussianBlur(luminance(frame.rgb), (0, 0), size), pix)
    ref = anchor()
    guide = sample(cv2.GaussianBlur(ref.rgb[..., 0], (0, 0), RADIUS / 360), atlas)
    keep = (guide > 0.12 * ref.peak) & (y > 0.07 * frame.peak) & (y < 0.94)
    if keep.sum() < 80:
        return None
    x = np.log(guide[keep] / ref.peak)
    z = np.log(y[keep])
    x0, z0 = np.median(x), np.median(z)
    dx, dz = x - x0, z - z0
    width = np.std(dx)
    corr = float(np.mean((dx - dx.mean()) * (dz - dz.mean())) / max(width * dz.std(), 1e-7))
    if corr < 0.50 or width < 0.045:
        return None
    # Fit a log response with shrinkage toward a common slope when the
    # observed albedo range is narrow. Reject shadows and saturated rays.
    slope = 1.45
    for _ in range(3):
        errors = dz - slope * dx
        errors -= np.median(errors)
        w = np.minimum(1.0, 0.10 / np.maximum(abs(errors), 1e-6))
        slope = np.clip(
            (np.mean(w * dx * dz) + 0.04 * 1.45) / (np.mean(w * dx * dx) + 0.04), 0.65, 1.95
        )
    level = z - slope * x
    midpoint = np.median(level)
    mad = np.median(abs(level - midpoint))
    trust = np.clip((corr - 0.5) / 0.38, 0, 1) * np.clip((0.17 - mad) / 0.10, 0, 1)
    trust *= np.clip((pose["texture_correlation"] - 0.38) / 0.35, 0, 1) * np.clip(
        (pose["inliers"] - 5) / 10, 0, 1
    )
    # Already representative wide fields should not inherit the extrapolation.
    span = min(frame.body.shape) / (pose["radius_px"] * frame.scale)
    trust *= np.clip((1.0 - span) / 0.5, 0, 1)
    if trust < 0.05:
        return None
    # Matched values are spatial averages. Leave modest headroom for
    # bright terrain missing from the patch, except in bright highlands.
    dark = np.clip((-x0 - 0.38) / 0.35, 0, 1)
    estimate = np.clip(
        np.exp(midpoint) * (1 + 0.09 * dark),
        frame.peak * (0.85 + 0.15 * dark),
        min(1, frame.peak * 3.8),
    )
    return dict(
        peak=float(frame.peak + trust * (estimate - frame.peak)),
        weight=float(trust),
        slope=float(slope),
        correlation=corr,
        scatter=float(mad),
    )


def assess(frame, pose, model):
    """Qualitative evidence levels. They are not success probabilities."""
    if not pose:
        return dict(
            location="未确认", color="有限", reason="未确认月面位置，仅作有限校正。请保留更多地貌。"
        )
    scale_model(frame, pose)
    tone = exposure(frame, pose)
    if tone:
        frame.stretch_peak = tone["peak"]
        pose["exposure"] = tone
    n = pose["inliers"]
    quality = pose["texture_correlation"]
    residual = pose["median_px"] / pose["radius_px"] * RADIUS
    high = n >= 18 and quality > 0.70 and pose["coverage"] >= 0.20 and residual < 1.5
    loc = "高" if high else ("中" if n >= 6 and quality > 0.53 and residual < 2 else "低")
    solution = pose.get("color_solution")
    if solution == "none":
        color, reason = "无信号", "输入缺少可恢复的色度。"
    elif solution == "offset":
        color, reason = "有限", "色彩样本不足以拟合矩阵，仅校正区域偏色。"
    elif not solution:
        color, reason = "有限", "缺少可用的色度样本，已限制校色增益。"
    elif loc == "低" or min(model["spread"]) < 0.003:
        color, reason = "低", "地标或色度变化不足，请检查局部偏色。"
    elif high and pose.get("color_error_ratio", 1) < 0.58:
        color, reason = "高", "地标分布较广，区域色度拟合残差较小。"
    else:
        color, reason = "中", "已拟合区域色度，建议检查暗部与边缘。"
    return dict(location=loc, color=color, reason=reason)


def detail_support(measured, reference, pixels, level, pose):
    """Estimate missing contrast from matched, low-pass colour vectors.

    The slope is measured about the median of each population, so a white
    balance difference cannot create support. Check stability under spatial
    block deletion before extrapolating a dark-terrain response.
    """
    if len(level) < 160 or pose["inliers"] < 8 or pose["texture_correlation"] < 0.58:
        return 0.0

    def response(use):
        a, b = measured[use], reference[use]
        if len(a) < 60:
            return 0.0
        a = a - np.median(a, axis=0)
        b = b - np.median(b, axis=0)
        # Clip the leverage of outliers without changing vector directions.
        energy = (a * a + b * b).sum(axis=1)
        w = np.minimum(1, np.percentile(energy, 95) / np.maximum(energy, 1e-10))
        aa, ab, bb = [np.sum(w * (u * v).sum(axis=1)) for u, v in ((a, a), (a, b), (b, b))]
        if min(aa, bb) < len(a) * 0.004**2:
            return 0.0
        cosine = ab / np.sqrt(aa * bb)
        shortage = 1 - np.sqrt(aa / bb)
        return float(
            np.clip((cosine - 0.55) / 0.21, 0, 1) * np.clip(min(ab / aa - 0.98, shortage), 0, 0.24)
        )

    dark = level <= np.percentile(level, 45)
    # Omit interleaved spatial cells instead of whole quadrants: a single
    # basin can occupy just one side of the field.
    xx, yy = np.floor((pixels - pixels.min(0)) * 6 / (np.ptp(pixels, axis=0) + 1)).astype(int).T
    tile = xx % 2 + 2 * (yy % 2)
    scores = []
    for k in range(4):
        keep = tile != k
        scores.append(max(response(keep), response(keep & dark)))
    supported = np.percentile(scores, 30)
    a = measured - np.median(measured, axis=0)
    b = reference - np.median(reference, axis=0)
    ratio = np.sqrt(np.sum(a * a) / max(np.sum(b * b), 1.0e-8))
    # Do not expand an already full or noisy colour distribution.
    guard = np.clip((0.89 - ratio) / 0.10, 0, 1)
    gain = float(min(0.16, 0.86 * supported) * guard)
    return gain if gain >= 0.01 else 0.0


def detail_radius(sigma):
    return max(1, round(2 * sigma))


def restore(chroma, center, lum, sigma, gain, levels):
    """Boost only spatially supported variation about the fitted pivot."""
    radius = detail_radius(sigma)
    width = 2 * radius + 1
    # Downweight deep shadow or sky without scaling the colour by brightness.
    light = cv2.blur(lum, (width, width))
    base = cv2.blur(chroma, (width, width))
    difference = base - np.float32(center)
    # Avoid amplifying colour spikes and disagreements near strong edges.
    signal = np.sum(difference**2, axis=2)
    noise = np.sum((chroma - base) ** 2, axis=2)
    support = signal / (signal + 0.25 * noise + 1.0e-5)
    support *= np.minimum(1, lum / np.maximum(light, 1e-6))
    # A slope supported by the darker population must not be extrapolated
    # at full weight onto the bright rim and ejecta.
    bottom, top = levels
    support *= np.clip((top - light) / max(top - bottom, 1e-6), 0.15, 1.0)
    # An isolated colour reversal is never evidence for a local boost.
    agreement = np.sum((chroma - np.float32(center)) * difference, axis=2)
    support *= np.clip(agreement / (signal + 1e-7), 0, 1)
    support *= np.minimum(1, 0.045 / np.sqrt(signal + 1e-9))
    return chroma + (gain * support)[..., None] * difference
