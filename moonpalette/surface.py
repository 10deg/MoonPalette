"""Local field of differential colour residuals on the visible lunar sphere."""

import cv2
import numpy as np

from .analysis import luminance, subtract
from .geometry import project, sunlight

WIDTH = np.radians(4.0)
SIZE = 97


def _texture(job, lon, lat):
    # Tangent-plane log-light patches at identical surface coordinates. Never
    # sample an excluded patch for estimation of the alignment confidence.
    frame = job.source
    pose = job.model["pose"]
    level = np.log(np.maximum(luminance(subtract(frame.rgb, frame.plane)) / frame.peak, 0.03))
    high = level - cv2.GaussianBlur(level, (0, 0), max(1, max(level.shape) / 360))
    y, x = np.mgrid[-6:7, -6:7] * 0.16
    lng, b = lon[:, None, None], lat[:, None, None]
    xy, _ = project(lng + x / np.cos(np.radians(b)), b - y, pose["geometry"])
    pix = cv2.transform(xy.astype("f").reshape(len(lng), -1, 2), np.array(pose["transform"]))
    good = cv2.remap(frame.valid.astype("u1"), pix, None, cv2.INTER_NEAREST).all(1)
    patch = cv2.remap(high, pix, None, cv2.INTER_LINEAR)
    patch -= patch.mean(1, keepdims=True)
    patch[~good] = 0
    return patch


def reliability(jobs, settings, lon, lat):
    """Shared weights reduce the influence of steep lighting and mismatched relief."""
    lo, la = np.radians([lon, lat])
    normal = np.column_stack([np.cos(lo) * np.cos(la), np.sin(lo) * np.cos(la), np.sin(la)])
    geometry = []
    patches = []
    for job, cfg in zip(jobs, settings):
        patches.append(_texture(job, lon, lat))
        if cfg.when:
            inc = np.einsum("ij,j->i", normal, sunlight(cfg.when))
            _, emit = project(lon, lat, job.model["pose"]["geometry"])
            # Lommel-Seeliger proxy. No assumed intrinsic colour or albedo.
            geometry.append(
                np.log(2 * np.maximum(inc, 0.01) / (np.maximum(inc, 0.01) + np.maximum(emit, 0.01)))
            )
    patch = np.stack(patches)
    texture = np.sqrt(np.mean(patch**2, axis=2))
    unit = patch / np.maximum(texture[:, :, None], 0.003)
    mismatch = np.var(unit, axis=0, ddof=1).mean(1)
    light = np.ptp(geometry, axis=0) if len(geometry) == len(jobs) else np.zeros(len(lon))
    weight = 1 / (1 + mismatch / 0.18 + (light / 0.22) ** 2 + (texture.mean(0) / 0.24) ** 2)
    weight[texture.min(0) < 0.003] = 0
    return weight, dict(
        solar_geometry=len(geometry) == len(jobs),
        median_light_range=float(np.median(light)),
        median_texture_mismatch=float(np.median(mismatch)),
        reliable=int((weight > 0).sum()),
    )


def normals(xy, diameter):
    """Invert the perspective projection in the observer's camera frame."""
    s = np.sin(np.radians(diameter) * 0.5)
    r2 = np.sum(xy**2, axis=1)
    z = (s * r2 + (1 - s * s) * np.sqrt(np.maximum(0, 1 - r2))) / (1 - s * s + s * s * r2)
    return np.column_stack([xy * ((1 - s * z) / np.sqrt(1 - s * s))[:, None], z])


def residuals(colors, confidence):
    # Subtract only the date-dependent component. Use a single robust weight
    # per geographic location, independent of any held-out target colour.
    dz = colors.mean(0) - colors
    distance = np.sqrt(np.mean(np.sum(dz**2, axis=2), axis=0))
    weights = confidence * np.minimum(1, (1.5 * np.median(distance) + 1e-7) / (distance + 1e-7))
    return dz, weights


def kernel(pts, query, delta, weight):
    """Gaussian on 3D chord distance with zero-bias prior for sparse coverage."""
    if not len(query):
        return np.empty((0, 2), "f")
    result = []
    a = np.ascontiguousarray(pts.T, dtype="f")
    b = np.column_stack([weight, delta * weight[:, None]]).astype("f")
    for q in np.array_split(np.asarray(query, dtype="f"), max(1, (len(query) + 511) // 512)):
        k = cv2.gemm(q, a, 1, None, 0)
        k -= 1
        k *= 1 / WIDTH**2
        np.exp(np.maximum(k, -40, out=k), out=k)
        sums = cv2.gemm(k, b, 1, None, 0)
        result.append(sums[:, 1:] / (sums[:, :1] + 4))
    return np.clip(np.vstack(result), -0.006, 0.006)


def predict(colors, confidence, normal, query):
    delta, w = residuals(colors, confidence)
    return np.stack([kernel(normal, query, d, w) for d in delta])


def grids(colors, confidence, design, jobs):
    delta, w = residuals(colors, confidence)
    y, x = np.mgrid[-1 : 1 : complex(SIZE), -1 : 1 : complex(SIZE)]
    xy = np.column_stack([x.ravel(), y.ravel()])
    keep = np.sum(xy**2, axis=1) < 1
    for idx, job in enumerate(jobs):
        diameter = job.model["pose"]["geometry"][2]
        pts = normals(design[idx, :, :2], diameter)
        values = np.zeros((SIZE * SIZE, 2), "f")
        values[keep] = kernel(pts, normals(xy[keep], diameter), delta[idx], w)
        yield values.reshape(SIZE, SIZE, 2)


def render(grid, x, y):
    pts = np.stack(np.meshgrid(x, y), axis=-1).astype("f")
    pts += 1
    pts *= (SIZE - 1) * 0.5
    return cv2.remap(np.asarray(grid, "f"), pts, None, cv2.INTER_LINEAR)
