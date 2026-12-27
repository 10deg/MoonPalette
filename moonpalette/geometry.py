"""Topocentric lunar geometry and robust registration to a near-side template."""

from datetime import datetime, timezone
from functools import lru_cache

import cv2
import numpy as np

from .assets import asset
from .matching import anchor, features


@lru_cache(maxsize=1)
def _table():
    with np.load(asset("geometry.npz")) as data:
        return data["vectors"]


@lru_cache(maxsize=1)
def _solar_table():
    with np.load(asset("sun.npz")) as data:
        return data["vectors"]


def sunlight(when):
    """Apparent unit vector toward the Sun in MOON_ME, as seen from the Moon."""
    days, weights, i = _interpolation(when, 0, 0)
    s = np.einsum("i,ij->j", weights, _solar_table()[i + 1 : i + 9])
    return s / np.linalg.norm(s)


def _interpolation(when, lat, lon):
    try:
        t = datetime.fromisoformat(when.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as e:
        raise ValueError("需要 ISO 日期、时间和时区") from e
    if t.tzinfo is None or not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError("请检查纬度、经度和时间的 UTC 偏移")
    days = (t - datetime(2000, 1, 1, tzinfo=timezone.utc)).total_seconds() / 86400
    if not 0 <= days < (_table().shape[0] - 9) / 2:
        raise ValueError("离线星历覆盖 2000 至 2050 年（UTC）")
    # Eight-point Lagrange interpolation of slow quantities, including the
    # terrestrial basis after removing one full turn per mean solar day.
    i = int(2 * days)
    knots = np.arange(-3, 5)
    delta = knots[:, None] - knots
    weights = np.prod(
        np.where(delta == 0, 1.0, (2 * days - i - knots) / np.where(delta == 0, 1, delta)), axis=1
    )
    return days, weights, i


def _observer(when, lat, lon, elevation=0):
    days, weights, i = _interpolation(when, lat, lon)
    v = np.einsum("i,ij->j", weights, _table()[i + 1 : i + 9])
    b = np.radians(lat)
    longitude = np.radians(lon) + 2 * np.pi * (days % 1)
    e2 = 1 - (6356.7519 / 6378.1366) ** 2
    n = 6378.1366 / np.sqrt(1 - e2 * np.sin(b) ** 2)
    site = n * np.array(
        [np.cos(longitude) * np.cos(b), np.sin(longitude) * np.cos(b), (1 - e2) * np.sin(b)]
    )
    axes = v[3:].reshape(3, 3)
    normal = np.array([np.cos(longitude) * np.cos(b), np.sin(longitude) * np.cos(b), np.sin(b)])
    return v[:3] + axes @ (site + normal * (elevation / 1000)), axes, normal


def sky_roll(when, lat, lon, mode, elevation=0):
    """Clockwise from a lunar north-up disk to the requested sky orientation."""
    obs, axes, normal = _observer(when, lat, lon, elevation)
    u = obs / np.linalg.norm(obs)
    right = np.cross([0, 0, 1], u)
    right /= np.linalg.norm(right)
    up = np.cross(u, right)
    target = axes @ normal if mode == "zenith" else axes[:, 2]
    x, y = target @ right, target @ up
    if np.hypot(x, y) < 1e-5:
        return None
    return float(-np.degrees(np.arctan2(x, y)))


def ephemeris(when, lat, lon, elevation=0):
    obs, _, _ = _observer(when, lat, lon, elevation)
    dist = np.linalg.norm(obs)
    return tuple(
        np.degrees(
            [np.arctan2(obs[1], obs[0]), np.arcsin(obs[2] / dist), 2 * np.arcsin(1737.4 / dist)]
        ).tolist()
    )


def project(lon, lat, geo):
    lon0, b, d = np.deg2rad(geo)
    l1 = np.deg2rad(lon) - lon0
    b1 = np.deg2rad(lat)
    z = np.sin(b1) * np.sin(b) + np.cos(b1) * np.cos(b) * np.cos(l1)
    k = np.cos(d / 2) / (1 - z * np.sin(d / 2))
    x = k * np.cos(b1) * np.sin(l1)
    y = k * (np.sin(b) * np.cos(b1) * np.cos(l1) - np.cos(b) * np.sin(b1))
    return np.stack((x, y), axis=-1), z


def estimate_view(x, y, pix):
    """Fit camera rows to sphere points when there is no timestamp.

    The common orthographic scale cancels in their cross product. Final pose is
    re-estimated with perspective and must pass the same inlier checks.
    """
    if len(x) < 40:
        return None
    z = np.sqrt(np.maximum(1 - x * x - y * y, 0))
    design = np.column_stack([x, y, z, np.ones_like(z)])
    keep = np.ones(len(x), bool)
    for _ in range(6):
        if keep.sum() < 30 or np.ptp(z[keep]) < 0.22:
            return None
        rows = np.linalg.lstsq(design[keep], pix[keep], rcond=None)[0]
        errors = np.linalg.norm(np.einsum("ij,jk->ik", design, rows) - pix, axis=1)
        keep = errors < max(2.0, 2.8 * np.median(errors))
    view = np.cross(*rows[:3].T)
    if abs(view[2]) < 1:
        return None
    view *= np.sign(view[2]) / np.linalg.norm(view)
    lon, lat = np.degrees([np.arctan2(view[0], view[2]), -np.arcsin(view[1])])
    if abs(lon) > 11 or abs(lat) > 10:
        return None
    return float(lon), float(lat), 0.52


def register(frame, geo):
    """Fit disk position, scale, orientation and parity in preview pixels."""
    p, a = features(frame)
    if len(p) < 16:
        return None
    best = None
    for flip in [False, True]:
        q, b = features(anchor(), flip)
        matches = cv2.BFMatcher().knnMatch(a, b, k=2)
        m = [i for i, j in matches if i.distance < 0.74 * j.distance]
        if len(m) < 16:
            continue
        pix = p[[i.queryIdx for i in m]]
        _, ids = np.unique(np.rint(pix), axis=0, return_index=True)
        pix = pix[ids]
        dst = q[[i.trainIdx for i in m]][ids]
        x, y = ((dst + 0.5 - 576) / (1152 * 0.477)).T
        lon = np.degrees(np.arctan2(x, np.sqrt(np.maximum(1 - x * x - y * y, 0))))
        lat = np.degrees(np.arcsin(-y))
        viewpoint = geo or estimate_view(x, y, pix)
        if viewpoint is None:
            continue
        loc, _ = project(lon, lat, viewpoint)
        if flip:
            loc[:, 0] *= -1
        threshold = max(1.5, max(frame.body.shape) * 0.0026)
        mat, chosen = cv2.estimateAffinePartial2D(
            loc, pix, ransacReprojThreshold=threshold, maxIters=5000
        )
        if mat is None or chosen.sum() < max(16, 0.3 * len(ids)):
            continue
        keep = chosen.ravel() > 0
        if cv2.contourArea(cv2.convexHull(loc[keep].astype("f"))) < 0.12:
            continue
        residual = np.linalg.norm(cv2.transform(loc[:, None, :], mat)[:, 0] - pix, axis=1)[keep]
        if flip:
            mat[:, 0] *= -1
        if best is None or int(keep.sum()) > best["inliers"]:
            best = dict(
                geometry=viewpoint,
                origin="ephemeris" if geo else "estimated",
                transform=mat.tolist(),
                mirrored=flip,
                inliers=int(keep.sum()),
                median_px=float(np.median(residual) / frame.scale),
                radius_px=float(np.linalg.norm(mat[0, :2]) / frame.scale),
            )
    return best


def _sample(frame, pose, lon, lat):
    if pose is None:  # orthographic LROC template
        xy, z = project(lon, lat, (0, 0, 0))
        coords = xy * (1152 * 0.477) + 575.5
    else:
        xy, z = project(lon, lat, pose["geometry"])
        coords = cv2.transform(xy[:, None, :], np.array(pose["transform"]))[:, 0]
    pts = coords.astype("f")[:, None, :]
    mask = cv2.erode(frame.valid.astype("uint8"), np.ones((7, 7), "u1"))
    good = cv2.remap(mask, pts, None, cv2.INTER_NEAREST).ravel().astype(bool) & (z > 0.34)
    smooth = cv2.GaussianBlur(frame.samples, (0, 0), max(1, max(frame.body.shape) / 360))
    c = cv2.remap(smooth, pts, None, cv2.INTER_LINEAR)[:, 0]
    return c, good, coords


def sampling_grid():
    """Common near-side grid in east longitude and north latitude."""
    xy = np.mgrid[-0.95:0.95:0.024, -0.95:0.95:0.024].reshape(2, -1)
    x, y = xy[:, np.sum(xy**2, axis=0) < 0.92**2]
    lat = np.degrees(np.arcsin(-y))
    lon = np.degrees(np.arctan2(x, np.sqrt(1 - x * x - y * y)))
    return lon, lat


def geography_pairs(src, target, pose, ref_pose):
    lon, lat = sampling_grid()
    a, m, pts = _sample(src, pose, lon, lat)
    b, n, _ = _sample(target, ref_pose, lon, lat)
    keep = m & n
    if keep.sum() < 100:
        return None
    return a[keep], b[keep], pts[keep]
