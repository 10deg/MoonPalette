"""Estimate differential edge displacement and effective PSF moments on a lunar limb.

These are *relative*, post-stack quantities. We predict the resulting false
log chroma rather than deconvolving an unknown absolute PSF.
"""

from dataclasses import dataclass

import cv2
import numpy as np

from .analysis import align
from .files import linear
from .limb import smooth
from .limb_geometry import detect

SCALES = (1.25, 2.5)
MODES = ("adaptive", "spectral", "guarded", "ridge", "hybrid", "optical", "local")


def moments(image, nx, ny, peak):
    """Fit C - G ~ gain * M + d * D_normal M + 0.5 * dv * Laplacian M.

    M is the midpoint of photometrically normalized C and G. Fitting gain
    separately prevents local white balance being interpreted as blur.
    """
    green = image[:, :, 1]
    out = []
    s = np.s_[2:-2, 2:-2]
    for channel in (0, 2):
        c = image[:, :, channel]
        ratio = float(green.sum()) / max(float(c.sum()), 1e-8)
        if not 0.25 < ratio < 4:
            return None
        c = c * ratio
        mid = (c + green) * 0.5
        gy, gx = np.gradient(mid)
        grad = (nx * gx + ny * gy)[s]
        lap = cv2.Laplacian(mid, -1)[s] * 0.5
        design = np.stack([mid[s], grad, lap], -1).reshape(-1, 3).astype(float)
        target = (c - green)[s].ravel()
        params, _, _, singular = np.linalg.lstsq(design, target, rcond=None)
        if (
            np.linalg.norm(grad) < peak * 0.16
            or singular[-1] < 0.002 * singular[0]
            or abs(params[1]) > 1.5
            or abs(params[2]) > 5
        ):
            return None
        out.append(params[1:])
    return np.asarray(out)


def measure(raw, encoding, f, pose, arc=None):
    """Collect native samples once, even when rendering a downscaled preview."""
    h, w = raw.shape[:2]
    if arc is None:
        arc = detect(f, pose)
    if arc is None:
        return np.zeros(2), []
    center = (arc.center + 0.5) / f.scale - 0.5
    if arc.diameter(f) < 360:
        return center, []
    x, y = arc.xy.T
    x = (x + 0.5) / f.scale - 0.5
    y = (y + 0.5) / f.scale - 0.5
    angles = np.degrees(np.arctan2(y - center[1], x - center[0])) % 360
    records = []
    if not len(x):
        return center, records
    v, u = np.mgrid[-16:17, -16:17]
    # Sample the contour at regular azimuths. Reject cut-off sky,
    # saturation, faint terminators and patches with little radial structure.
    # On a clipped arc sample by native length. Avoid counting the same
    # patch repeatedly when a high-magnification limb spans very few degrees.
    bins = max(144, round(2 * np.pi * arc.radius / (30 * f.scale))) if arc.clipped else 144
    spacing = 360 / bins
    for angle in np.unique(np.rint(angles / spacing) % bins) * spacing:
        i = np.argmin(abs((angles - angle + 180) % 360 - 180))
        if abs((angles[i] - angle + 180) % 360 - 180) > min(0.8, spacing * 0.32):
            continue
        a, b = round(x[i]), round(y[i])
        # An ephemeris/landmark circle excludes the interior terminator.
        if (
            pose
            and pose.get("radius_px")
            and abs(np.hypot(a - center[0], b - center[1]) - pose["radius_px"])
            > max(12, pose["radius_px"] * 0.025)
        ):
            continue
        r = 36
        if not r <= a < w - r or not r <= b < h - r:
            continue
        theta = np.deg2rad(angles[i])
        nx, ny = np.cos(theta), np.sin(theta)
        if arc.allowed is not None:
            # A second edge in the inward half of the PSF patch biases both
            # fitted moments, even when the sampled centre is on the limb.
            u0, v0 = np.rint(arc.xy[i] - 12 * f.scale * np.array([nx, ny])).astype(int)
            if not arc.allowed[v0, u0]:
                continue
        patch = linear(raw[b - r : b + r + 1, a - r : a + r + 1], encoding)
        if np.mean(patch.max(2) > 0.995) > 0.01:
            continue
        sky = (
            f.plane[0] + f.plane[1] * (2 * (a + 0.5) / w - 1) + f.plane[2] * (2 * (b + 0.5) / h - 1)
        )
        patch = align(np.maximum(patch - np.maximum(0, sky), 0), f.offsets)
        normal = u * nx + v * ny
        green = patch[r - 16 : r + 17, r - 16 : r + 17, 1]
        if (
            np.median(green[normal > 7]) > 0.04 * f.peak
            or np.median(green[normal < -7]) < 0.10 * f.peak
        ):
            continue
        values = [
            moments(cv2.GaussianBlur(patch, (0, 0), sigma)[18:-18, 18:-18], nx, ny, f.peak)
            for sigma in SCALES
        ]
        if all(v is not None for v in values):
            records.append((angles[i], np.stack(values)))
    return center, records


@dataclass
class Profile:
    center: np.ndarray
    samples: int
    curve: np.ndarray

    def at(self, sigma):
        frac = np.clip((sigma - SCALES[0]) / (SCALES[1] - SCALES[0]), 0, 1)
        return self.curve[:, 0] * (1 - frac) + self.curve[:, 1] * frac

    def report(self, sigma):
        curve = self.at(sigma)
        support = np.any(curve != 0, axis=(1, 2))
        result = dict(
            samples=self.samples, coverage=float(support.mean()), active=bool(support.any())
        )
        if result["active"]:
            for i, channel in enumerate(("red", "blue")):
                result[channel] = dict(
                    zip(
                        ("shift_px", "variance_px2"),
                        np.percentile(curve[support, i], [10, 50, 90], axis=0).T.tolist(),
                    )
                )
        return result


def fit(center, records):
    """Periodic local estimate, with separate uncertainty for each moment."""
    curve = np.zeros((360, 2, 2, 2), "f")
    profile = Profile(center, len(records), curve)
    if len(records) < 12:
        return profile
    angle = np.array([a for a, v in records])
    values = np.array([v for a, v in records])
    floor = np.array([0.015, 0.055])
    for i in range(360):
        dist = abs((angle - i + 180) % 360 - 180)
        near = dist < 24
        if near.sum() < 5 or dist.min() > 13:
            continue
        local = values[near]
        med = np.median(local, axis=0)
        mad = 1.4826 * np.median(abs(local - med), axis=0)
        w = np.exp(-0.5 * (dist[near] / 10) ** 2)[:, None, None, None]
        weight = w / np.maximum(1, abs(local - med) / (2 * mad + floor))
        mean = (local * weight).sum(0) / weight.sum(0)
        err = mad / np.sqrt(max(1, float(w.sum()) / 2)) + floor
        trust = mean**2 / (mean**2 + err**2)
        trust *= smooth((15 - dist.min()) / 6)
        trust *= smooth((abs(mean) / err - 0.65) / 1.35)
        curve[i] = np.clip(mean * trust, [-0.9, -3], [0.9, 3])
    return profile


def compensate(c, aligned, lum, exterior, peak, width, profile, sigma, scale, start, allowed=None):
    """Remove the predicted optical component from log ratios only."""
    if width < 2 or not np.any(profile.curve) or not exterior.any() or exterior.all():
        return
    distance = cv2.distanceTransform(exterior, cv2.DIST_L2, 5)
    y, x = np.nonzero((distance > 0) & (distance < width) & (lum > 0.015 * peak))
    valid = (x > 0) & (y > 0) & (x < lum.shape[1] - 1) & (y < lum.shape[0] - 1)
    if allowed is not None:
        valid &= allowed[y, x] != 0
    x, y = x[valid], y[valid]
    if not len(x):
        return
    cx, cy = (profile.center + 0.5) * scale - 0.5
    angle = np.arctan2(y + start - cy, x - cx)
    nx, ny = np.cos(angle), np.sin(angle)
    deg = np.degrees(angle) % 360
    i = np.floor(deg).astype(int) % 360
    frac = (deg % 1)[:, None, None]
    curve = profile.at(sigma / scale)
    coeff = curve[i] * (1 - frac) + curve[(i + 1) % 360] * frac
    # Additional preview downsampling also broadens the edge. Scale first
    # moments in pixels and second moments in pixels squared.
    level = cv2.GaussianBlur(aligned, (0, 0), max(0.8, sigma, scale * SCALES[0]))

    def derivatives(ch):
        a = level[:, :, ch]
        val = np.maximum(a[y, x], 0.055 * peak)
        grad = (nx * (a[y, x + 1] - a[y, x - 1]) + ny * (a[y + 1, x] - a[y - 1, x])) * 0.5
        lap = (a[y, x + 1] + a[y, x - 1] + a[y + 1, x] + a[y - 1, x] - 4 * a[y, x]) * 0.5
        return np.stack([grad * scale / val, lap * scale**2 / val], axis=1)

    weight = smooth((width - distance[y, x] + 0.5) / (0.60 * width))
    weight *= smooth((lum[y, x] / peak - 0.015) / 0.07)
    g = derivatives(1)
    for j, ch in enumerate((0, 2)):
        pred = np.sum(0.5 * (g + derivatives(ch)) * coeff[:, j], axis=1)
        c[y, x, j] -= np.clip(pred, -0.18, 0.18) * weight
