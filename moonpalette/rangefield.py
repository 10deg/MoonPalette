"""Local correlation length and support for differential lunar colour fields."""

import cv2
import numpy as np

from . import surface


def _nearest(points, query, count):
    # Squared chord distance, in angular degrees to first order. Only local
    # separations enter the empirical covariance, not projected image distances.
    d2, index = cv2.batchDistance(
        np.ascontiguousarray(query, dtype="f"),
        np.ascontiguousarray(points, dtype="f"),
        cv2.CV_32F,
        normType=cv2.NORM_L2SQR,
        K=min(count, len(points)),
    )
    return d2.astype(float) * (180 / np.pi) ** 2, index


def correlation(points, residual, weight):
    """Fit a shared Gaussian length from paired power at ~2 and ~6 degrees."""
    d2, j = _nearest(points, points, 150)
    r = residual.transpose(1, 0, 2).reshape(len(points), -1)
    energy = np.einsum("ij,ij->i", r, r)
    auto = (energy[:, None] + energy[j]) * 0.5
    cross = np.einsum("ij,ikj->ik", r, r[j])
    pair = weight[:, None] * weight[j]

    def lag(lo, hi):
        weights = pair * ((d2 > lo**2) & (d2 < hi**2))
        return np.column_stack([(weights * cross).sum(1), (weights * auto).sum(1)])

    bins = np.stack([lag(0.5, 3), lag(4.5, 7.5)], axis=1)
    # Pool with 30 global training sites worth of evidence. If a band has no
    # power, its fitted correlation goes to zero instead of extrapolating.
    local = np.einsum("ij,ijkl->ikl", np.exp(-d2 / 100), bins[j]) + 30 * bins.mean(0)
    near, far = (local[..., 0] / np.maximum(local[..., 1], 1e-14)).T
    ratio = np.clip(far / np.maximum(near, 0.1), 0.05, 0.76)
    return np.sqrt(-16 / np.log(ratio)), np.clip(near, 0, 0.85)


class Field:
    def __init__(self, colors, confidence, normal):
        usable = confidence > 0
        self.usable = usable
        self.normal = normal[usable]
        self.delta, self.weights = (
            surface.residuals(colors[:, usable], confidence[usable])
            if usable.any()
            else (colors[:, :0], confidence[:0])
        )
        if usable.sum() >= 16:
            self.length, self.strength = correlation(self.normal, self.delta, self.weights)
        else:
            self.length = self.strength = None

    def report(self):
        if self.length is None:
            return dict(supported=False)
        return dict(
            supported=True,
            length_deg=np.percentile(self.length, [10, 50, 90]).tolist(),
            near_correlation=np.percentile(self.strength, [10, 50, 90]).tolist(),
        )

    def evaluate(self, query, *, camera=None, details=None):
        result = np.zeros((len(self.delta), len(query), 2))
        if self.length is None or not len(query):
            return result
        pts = self.normal if camera is None else camera[self.usable]
        for start in range(0, len(query), 512):
            sl = slice(start, start + 512)
            d2, j = _nearest(pts, query[sl], 128)
            weight = self.weights[j]
            local = np.exp(-(d2 - d2[:, :1]) / 50) * weight
            local /= np.maximum(local.sum(1, keepdims=True), 1e-12)
            length = np.sum(local * self.length[j], axis=1)
            corr = np.sum(local * self.strength[j], axis=1)
            width = 0.85 * length * np.sqrt(np.clip(corr / 0.45, 0.5, 1.4))

            def smooth(scale):
                k = np.exp(-0.5 * d2 / scale[:, None] ** 2) * weight
                mass = k.sum(1)
                return np.einsum("ij,nijk->nik", k, self.delta[:, j]) / (mass + 3)[:, None], mass

            target, mass = smooth(width)
            fine, support = smooth(0.6 * length)
            broad, _ = smooth(1.3 * length)
            # A scale-dependent reversal, or a small neighbourhood with mostly
            # uncorrelated residuals, makes extrapolation unreliable.
            agreement = (
                2
                * np.sum(fine * broad, axis=(0, 2))
                / np.maximum(1e-14, np.sum(fine**2 + broad**2, axis=(0, 2)))
            )
            odds = corr / (1 - corr)
            prior = np.minimum(1.5, odds**2) * (0.6 + 0.4 * np.clip(agreement, 0, 1))
            multiplier = (support + 6 * prior) / (support + 6)
            result[:, sl] = np.clip(target * multiplier[:, None], -0.006, 0.006)
            if details is not None:
                details.append(
                    np.column_stack(
                        [
                            np.sqrt(d2[:, 0]),
                            length,
                            corr,
                            width,
                            support,
                            mass,
                            agreement,
                            multiplier,
                            multiplier * mass / (mass + 3),
                        ]
                    )
                )
        return result

    def grids(self, design, jobs):
        side = surface.SIZE
        y, x = np.mgrid[-1 : 1 : complex(side), -1 : 1 : complex(side)]
        xy = np.column_stack([x.ravel(), y.ravel()])
        keep = np.sum(xy**2, axis=1) < 1
        for idx, job in enumerate(jobs):
            diameter = job.model["pose"]["geometry"][2]
            pts = surface.normals(design[idx, :, :2], diameter)
            values = np.zeros((side * side, 2), "f")
            values[keep] = self.evaluate(surface.normals(xy[keep], diameter), camera=pts)[idx]
            yield values.reshape(side, side, 2)
