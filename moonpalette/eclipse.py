"""Visual eclipse candidates, independent of predicted lunar phase or filename."""

import cv2
import numpy as np

from .analysis import _footprint, luminance, subtract

NOTES = {
    "partial": "疑似月偏食，地影可能遮住部分月面，请核对暗区和蒙版。",
    "blood": "疑似血月，自动校色和饱和度增强可能改变月食原有的红色。",
}


def detect(rgb):
    """Use a faint outer limb, then test red coverage or a curved internal shadow.

    This is a photograph-only warning, not an ephemeris or authenticity test.
    A bright crescent alone cannot establish the shape of Earth's shadow.
    """
    y = luminance(rgb)
    peak = np.percentile(y, 99.8)
    if peak < 1e-5:
        return None
    level = y / peak
    sky = max(0, np.percentile(level, 5))
    if sky > 0.45:
        return None
    level -= sky
    foreground = (level > 0.005).astype("u1")
    contours, _ = cv2.findContours(foreground, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    contour = max(contours, key=cv2.contourArea)
    (cx, cy), r = cv2.minEnclosingCircle(contour)
    if r < 16 or cv2.contourArea(contour) < 0.72 * np.pi * r * r:
        return None
    yy, xx = np.ogrid[: len(y), : y.shape[1]]
    distance = ((xx - cx) ** 2 + (yy - cy) ** 2) / (r * r)
    inner = distance < 0.84**2
    if inner.sum() < 0.55 * np.pi * r * r or foreground[inner].mean() < 0.92:
        return None
    # Require texture to avoid a smooth coloured disk or a flat lamp.
    detail = np.abs(level - cv2.GaussianBlur(level, (0, 0), 1.2))
    if np.percentile(detail[inner], 80) < 0.002:
        return None
    red, green, blue = rgb[inner].T
    copper = (red > green * 2.1) & (red > blue * 4.6) & (red > 0.01 * peak)
    if copper.mean() > 0.50:
        return "blood"

    # Isolate a broad low-light lobe and fit its boundary well away from
    # the lunar limb. The boundary should curve around an *external* centre.
    smooth = cv2.GaussianBlur(level, (0, 0), max(1.0, 0.035 * r))
    lo, hi = np.percentile(smooth[inner], [5, 90])
    if lo < 0.002 or lo > 0.13 * hi:
        return None
    dark = (smooth < hi * 0.165).astype("u1")
    rim = cv2.morphologyEx(dark, cv2.MORPH_GRADIENT, np.ones((3, 3), "u1"))
    j, i = np.nonzero((rim != 0) & inner)
    if len(i) < 0.8 * r:
        return None
    x, z = (i - cx) / r, (j - cy) / r
    # An unconstrained circle fit is ill-conditioned on a short arc.
    # Search over plausible shadow radii and the direction of its dark cap.
    u, v = np.nonzero(inner & (dark > 0))
    if len(u) < 0.045 * inner.sum() or len(u) > 0.85 * inner.sum():
        return None
    angle = np.arctan2(u.mean() - cy, v.mean() - cx)
    for theta in angle + np.linspace(-0.2, 0.2, 7):
        dx, dy = np.cos(theta), np.sin(theta)
        along, across = x * dx + z * dy, x * dy - z * dx
        for size in (2.4, 1.8, 3.2):
            centres = along + np.sqrt(size**2 - across**2)
            t = np.median(centres)
            if t < 1 or np.mean(np.abs(centres - t) < 0.085) < 0.75:
                continue
            shadow = ((xx - cx) / r - t * dx) ** 2 + ((yy - cy) / r - t * dy) ** 2 < size**2
            if np.mean((shadow == dark)[inner]) > 0.945:
                return "partial"
    return None


def extend_shadow(frame):
    """Use faint contiguous terrain for the silhouette, not for colour samples."""
    level = luminance(subtract(frame.rgb, frame.plane))
    if frame.footer:
        level[frame.footer.start(len(level)) :] = 0
    body, _ = _footprint(level, frame.peak * 0.004)
    if body is not None and np.count_nonzero(body & frame.body) > 0.65 * frame.body.sum():
        frame.coverage |= body
