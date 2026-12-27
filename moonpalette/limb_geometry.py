"""Find the illuminated outer limb, independently of the colour repair method."""

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

from .analysis import luminance, subtract
from .limb import ridge_depth, silhouette, width

SKIPPED = "未确认受光外月缘，已跳过修复。请保留一段清晰弧线和外侧天空。"


@dataclass
class Band:
    mask: np.ndarray
    allowed: Optional[np.ndarray]
    width: float
    reach: float

    def strip(self, a, b):
        return Band(
            self.mask[a:b],
            None if self.allowed is None else self.allowed[a:b],
            self.width,
            self.reach,
        )


@dataclass
class Arc:
    mask: np.ndarray
    allowed: Optional[np.ndarray]
    center: np.ndarray
    radius: float
    xy: np.ndarray
    source: str
    clipped: bool

    def diameter(self, frame):
        if self.allowed is None:
            return max(cv2.boundingRect(self.mask)[2:]) / frame.scale
        return 2 * self.radius / frame.scale

    def band(self, frame, sigma, size=None):
        diameter = self.diameter(frame)

        def resize(a):
            if size is None or a is None:
                return a
            return cv2.resize(a, size, interpolation=cv2.INTER_NEAREST)

        return Band(
            resize(self.mask),
            resize(self.allowed),
            width(frame, sigma, diameter),
            ridge_depth(frame, sigma, diameter),
        )

    def report(self):
        return dict(source=self.source, clipped=self.clipped, points=len(self.xy))


def _fit(points, span, clipped):
    """Robust outer circle. A line, concave shadow or small bright island is insufficient."""
    p = points[:: max(1, len(points) // 450)].astype(float)
    # Three-point hypotheses, scored against the whole exposed contour.
    a, b, c = p[np.random.default_rng(42).integers(len(p), size=(3, 384))]
    u, v = b - a, c - a
    det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    ok = abs(det) > 0.001 * span**2
    if not ok.any():
        return None
    u, v = u[ok], v[ok]
    d = np.sum(u * u, axis=1)[:, None] * v - np.sum(v * v, axis=1)[:, None] * u
    offset = d[:, ::-1] * [1, -1] / (2 * det[ok, None])
    centers = a[ok] + offset
    radii = np.linalg.norm(offset, axis=1)
    valid = (radii > span * 0.43) & (radii < span * (10 if clipped else 0.65))
    if not valid.any():
        return None
    centers, radii = centers[valid], radii[valid]
    err = np.linalg.norm(p[None, :, :] - centers[:, None, :], axis=2) - radii[:, None]
    tol = max(2, span * (0.007 if clipped else 0.004))
    score = np.maximum(0, 1 - (err / tol) ** 2).sum(axis=1) - 2 * (err > 2 * tol).sum(axis=1)
    idx = int(np.argmax(score))
    center, r = centers[idx], radii[idx]
    for _ in range(3):
        delta = p - center
        dist = np.linalg.norm(delta, axis=1)
        use = abs(dist - r) < tol * 1.5
        if use.sum() < max(12, 0.18 * len(p)):
            return None
        jac = np.column_stack((delta[use] / dist[use, None], np.ones(use.sum())))
        step = np.linalg.lstsq(jac, dist[use] - r, rcond=None)[0]
        center = center + step[:2]
        r += step[2]
    # The measured sagitta must resolve the curvature above pixel and terrain scatter.
    extent = np.linalg.norm(np.ptp(p[use], axis=0))
    scatter = np.median(abs(np.linalg.norm(p[use] - center, axis=1) - r))
    if r < 0.43 * span or extent**2 < 8 * r * max(4, 4 * scatter):
        return None
    return center, float(r)


def detect(frame, pose):
    mask = silhouette(frame.body)
    h, w = mask.shape
    x, y, bw, bh = cv2.boundingRect(mask)
    clipped = min(x, y, w - x - bw, h - y - bh) < 2
    edge = mask - cv2.erode(mask, np.ones((3, 3), "uint8"))
    yy, xx = np.nonzero(edge)
    points = np.column_stack((xx, yy))
    if len(points) < 24:
        return None
    center = np.array([x + bw / 2, y + bh / 2]) - 0.5
    span = max(bw, bh)
    # Keep the original sampling and repair exactly for closed near-full discs.
    if not clipped:
        rho = np.linalg.norm((points - center) / [bw / 2, bh / 2], axis=1)
        if min(bw, bh) > 0.99 * span and np.percentile(abs(rho - 1), 99.5) < 0.014:
            if pose:
                center = np.asarray(pose["transform"])[:, 2]
            return Arc(mask, None, center, span / 2, points, "disc", False)
    margin = np.minimum.reduce((xx, yy, w - 1 - xx, h - 1 - yy))
    exposed = points[margin >= 3]
    if len(exposed) < 24:
        return None
    if pose and pose.get("radius_px"):
        center = np.asarray(pose["transform"])[:, 2]
        radius = pose["radius_px"] * frame.scale
        source = "registered"
    else:
        circle = _fit(exposed, span, clipped)
        if circle is None:
            return None
        center, radius = circle
        source = "arc"
    delta = points - center
    dist = np.linalg.norm(delta, axis=1)
    tol = max(3, 0.011 * radius)
    # Include the illuminated frame borders in the containment check. They
    # constrain which side of an open arc can possibly contain the lunar disc.
    border = np.zeros_like(mask)
    border[[0, -1], :] = mask[[0, -1], :]
    border[:, [0, -1]] = mask[:, [0, -1]]
    rim = np.column_stack(np.nonzero(border)[::-1])
    if max(dist.max(), np.linalg.norm(rim - center, axis=1).max(initial=0)) > radius + 2 * tol:
        return None
    normal = delta / np.maximum(dist[:, None], 1)
    keep = (abs(dist - radius) < tol) & (margin >= 3)
    if not clipped:
        # For an unclipped phase the area centroid is displaced sunward.
        # Reject the night half even where a gibbous terminator grazes the limb.
        m = cv2.moments(mask, binaryImage=True)
        sun = np.array([m["m10"], m["m01"]]) / m["m00"] - center
        length = np.linalg.norm(sun)
        if length > 0.006 * radius:
            keep &= np.sum(normal * sun, axis=1) > 0.055 * length

    # Require visible dark sky and sustained illuminated terrain inwards.
    lum = luminance(subtract(frame.rgb, frame.plane, 0, h)) / frame.peak
    step = max(3, min(12, 0.009 * radius))

    def sample(d):
        j, i = np.rint(points + d * normal).astype(int).T
        inside = (i >= 0) & (j >= 0) & (i < h) & (j < w)
        return np.where(inside, lum[i.clip(0, h - 1), j.clip(0, w - 1)], -1)

    sky = sample(step)
    bright = np.maximum(sample(-step), sample(-0.6 * step))
    keep &= (sky >= 0) & (sky < 0.05) & (bright > 0.10) & (sample(-2 * step) > 0.055)
    # A convex gibbous terminator alone can fit a circle too. Without a
    # landmark solution require a sustained steep rise across most of that arc.
    if clipped and source == "arc":
        candidate = abs(dist - radius) < tol
        if keep.sum() < 0.52 * candidate.sum() or np.median(bright[candidate]) < 0.14:
            return None
    # Vote along the contour to bridge isolated dark pits, not the horns.
    votes = np.zeros_like(mask)
    votes[yy, xx] = keep
    size = 2 * int(step) + 1

    def count(a):
        return cv2.boxFilter(
            a, cv2.CV_32F, (size, size), normalize=False, borderType=cv2.BORDER_CONSTANT
        )[yy, xx]

    good = (count(votes) >= 0.56 * count(edge)) & (abs(dist - radius) < tol) & (margin >= 3)
    if good.sum() < max(20, 0.06 * span):
        return None
    # Never use the permission mask as the silhouette: that would create
    # artificial edges across the image. Keep a guard band to rejected outlines.
    accepted = np.zeros_like(mask)
    accepted[yy[good], xx[good]] = 1
    rejected = edge - accepted
    near = cv2.distanceTransform(1 - accepted, cv2.DIST_L2, 5)
    away = cv2.distanceTransform(1 - rejected, cv2.DIST_L2, 5)
    allowed = mask & (away > near * 1.15 + step)
    xy = points[good & allowed[yy, xx].astype(bool)]
    if len(xy) < max(20, 0.22 * span if clipped and source == "arc" else 0):
        return None
    return Arc(mask, allowed, center, radius, xy, source, clipped)
