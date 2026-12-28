"""Conservative lunar alpha, independent of the calibration footprint."""

from typing import NamedTuple

import cv2
import numpy as np

from . import eclipse, limb_geometry
from .analysis import analyse, luminance, preview, ratios, subtract
from .geometry import register
from .locator import locate
from .matching import Template, anchor, pairs


def register_disc(frame, geo):
    pose = register(frame, geo)
    if pose:
        return pose
    # An obliquely illuminated disc may have too few global descriptor
    # matches. Require independent agreement with the visible outer limb.
    arc = limb_geometry.detect(frame, None)
    if not arc or arc.clipped or frame.body.sum() > 0.84 * np.pi * arc.radius**2:
        return None
    local_pose = locate(frame, geo)
    if not local_pose:
        return None
    center = np.asarray(local_pose["transform"])[:, 2]
    tolerance = max(4, 0.025 * arc.radius)
    if (
        abs(local_pose["radius_px"] * frame.scale - arc.radius) > tolerance
        or np.linalg.norm(center - arc.center) > tolerance
    ):
        return None
    # Keep the full-disc sampling and calibration contract.
    local_pose.pop("location", None)
    local_pose["origin"] = "ephemeris" if geo else "estimated"
    local_pose["registration"] = "texture_limb"
    return local_pose


class MoonMap(NamedTuple):
    alpha: np.ndarray
    count: int
    labels: np.ndarray
    pose: object = None

    def select(self, index):
        if not 0 <= index <= self.count:
            raise ValueError("月盘编号超出识别范围")
        if index == 0:
            return self
        return MoonMap(self.alpha * (self.labels == index), 1, self.labels, self.pose)


def discover(source):
    """Check for multiple verified discs once, before any per-disc edits."""
    # Avoid doing a second full fit for ordinary single-disc observations.
    # This is only a candidate test. Use the larger preview for landmark checks.
    lum = luminance(source.eclipse_preview)
    threshold = max(1e-5, np.percentile(lum, 99.8) * 0.055)
    _, _, stats, _ = cv2.connectedComponentsWithStats((lum > threshold).astype("u1"))
    if np.count_nonzero(stats[1:, 4] >= max(32, lum.size * 0.0008)) < 2:
        return None
    raw, encoding = source.resolve("auto")
    rgb = preview(raw, encoding)
    moons = _registered_mask(rgb, max(rgb.shape) / max(raw.shape), source.footer, source.eclipse)
    return moons if moons and moons.count > 1 else None


def _registered_mask(rgb, scale, footer, phase):
    """Find terrain and limb geometry without applying any colour correction."""
    try:
        frame = analyse(rgb, "linear", False, True, rgb=rgb, footer=footer)
    except ValueError:
        return None
    frame.scale = scale
    frame.eclipse = phase
    if phase:
        eclipse.extend_shadow(frame)
    # One registered limb can cover several discontinuous mosaic pieces.
    return lunar_alpha(frame, register_disc(frame, None))


def _matches(rgb, valid, peak):
    """Require spatially consistent lunar landmarks, not just a circular outline."""
    if valid.sum() < 256:
        return False
    # Only the feature positions matter. No reference colours enter this mask.
    candidate = Template(rgb, valid, peak, rgb[:, :, :2])
    return pairs(candidate, anchor()) is not None


def lunar_alpha(frame, pose):
    """Return a soft, inward-only mask and the number of verified discs.

    A single registered disc can contain several disconnected mosaic tiles.
    Outside that disc, test other large islands separately against lunar terrain.
    """
    if frame.samples is None:
        # Post-only bypasses calibration. Run geometry on a private preview
        # only when a matte is explicitly requested, retaining dim maria.
        registered = _registered_mask(frame.rgb, frame.scale, frame.footer, frame.eclipse)
        if registered is not None:
            return registered
    clean = subtract(frame.rgb, frame.plane)
    if frame.footer:
        clean[frame.footer.start(len(clean)) :] = 0
    lum = luminance(clean)
    peak = frame.peak if frame.samples is not None else float(np.percentile(lum, 99.8))
    mask = np.zeros(lum.shape, "u1")
    if peak < 1e-5:
        return MoonMap(mask.astype("f"), 0, mask)
    level = lum / peak
    # Avoid filling internal holes (aircraft, satellites and black seams).
    # Detached bright objects and through-cuts must not define a new moon.
    visible = level > (0.004 if frame.eclipse else 0.055)
    # A bright, smooth cloud can exceed the brightness of a dark mare.
    # Only test fine texture if the outer sky is actually illuminated.
    edges = np.concatenate((level[0], level[-1], level[:, 0], level[:, -1]))
    luminous_sky = np.mean(edges > 0.035) > 0.06
    if luminous_sky:
        ceiling = np.clip(np.percentile(edges, 95) * 1.7, 0.115, 0.35)
        detail = np.abs(level - cv2.GaussianBlur(level, (0, 0), 1.6))
        contrast = cv2.boxFilter(detail, -1, (11, 11))
        visible &= (level > ceiling) | (contrast > 0.002)
    n = 0
    if pose:
        center = np.asarray(pose["transform"])[:, 2]
        radius = pose["radius_px"] * frame.scale
        y, x = np.ogrid[: len(mask), : mask.shape[1]]
        inside = (x - center[0]) ** 2 + (y - center[1]) ** 2 <= (radius * 1.009) ** 2
        if luminous_sky and not frame.eclipse:
            sky = ~inside & (level > 0.065)
            bright = inside & (level > 0.4)
            if sky.sum() > 0.02 * mask.size and bright.sum() > 256:
                # Colour along the illuminated sky's direction is evidence of
                # veiling only where terrain contrast is also suppressed.
                chroma = ratios(clean, 1.5)
                neutral = np.median(chroma[bright], axis=0)
                delta = np.median(chroma[sky], axis=0) - neutral
                if delta @ delta > 0.0025:
                    veil = (chroma - neutral) @ delta > 0.31 * (delta @ delta)
                    visible &= ~(veil & (contrast < 0.028 * (level + 0.02)) & (level < 0.38))
        if not luminous_sky and frame.body.sum() < 0.8 * np.pi * radius**2:
            # Near the terminator the usual foreground threshold can slice
            # through an entire mare. Keep faint connected terrain, while
            # respecting large internal holes and hard foreground silhouettes.
            moment = cv2.moments(frame.body, binaryImage=True)
            centroid = np.array([moment["m10"], moment["m01"]]) / moment["m00"]
            if np.linalg.norm(centroid - center) > 0.22 * radius:
                faint = (level > 0.006).astype("u1")
                filled = cv2.morphologyEx(faint, cv2.MORPH_CLOSE, np.ones((5, 5), "u1"))
                visible |= (filled & frame.coverage).astype(bool)
        mask[inside & visible] = 1
        n = int(mask.any())
        visible &= ~inside
    # A distorted disc may lack a precise pose. Accept affine feature
    # consensus on individual components, never brightness alone.
    # Thin branches can divide a single unregistered disc into many
    # pieces. Bridge them for grouping only, never in the exported matte.
    groups = visible.astype("u1")
    if not pose:
        r = max(1, round(min(mask.shape) * 0.009))
        groups = cv2.morphologyEx(groups, cv2.MORPH_CLOSE, np.ones((2 * r + 1, 2 * r + 1), "u1"))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(groups)
    for i in (np.argsort(-stats[1:, 4]) + 1)[:8]:
        x, y, w, h, area = stats[i]
        if area < max(256, mask.size * 0.001):
            break
        if min(w, h) < 24:
            continue
        region = np.s_[y : y + h, x : x + w]
        candidate = (labels[region] == i) & visible[region]
        valid = candidate & (level[region] > 0.09)
        if _matches(clean[region], valid, peak):
            n += 1
            mask[region][candidate] = n
    # Feather only the last two pixels on the inside of each boundary.
    distance = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    t = np.clip((distance - 0.85) / 1.7, 0, 1)
    return MoonMap(t * t * (3 - 2 * t), n, mask, pose)


def band(matte, shape, start=0, height=None):
    """Sample the same pixel centres for partial and full-resolution exports."""
    h, w = shape
    if height is None:
        if matte.shape == shape:
            return matte
        return cv2.resize(matte, (w, h), interpolation=cv2.INTER_AREA)
    if matte.shape == (height, w):
        return matte[start : start + h]
    rows = (np.arange(start, start + h) + 0.5) * (len(matte) / height) - 0.5
    rows = np.clip(rows, 0, len(matte) - 1)
    lo = rows.astype(int)
    hi = np.minimum(lo + 1, len(matte) - 1)
    weight = (rows - lo).astype("f")[:, None]
    strip = matte[lo] * (1 - weight) + matte[hi] * weight
    return cv2.resize(strip, (w, h), interpolation=cv2.INTER_LINEAR)


def alpha(frame, shape, start=0, height=None, *, matte=None):
    matte = band(frame.moon[0] if matte is None else matte, shape, start, height)
    if frame.footer:
        top = max(0, frame.footer.start(height or shape[0]) - start)
        if top < len(matte):
            matte = matte.copy()
            matte[top:] = 0
    return np.rint(matte * 65535).astype("uint16")
