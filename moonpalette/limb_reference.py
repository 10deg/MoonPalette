"""Conservative retention of observed colour at high-contrast lunar ridges."""

from functools import lru_cache

import numpy as np

from .assets import asset
from .locator import unproject


@lru_cache(maxsize=1)
def atlas():
    with np.load(asset("limb.npz")) as data:
        return data["delta"].astype("f") / 3000


def usable(pose):
    return bool(
        pose
        and "geometry" in pose
        and pose.get("inliers", 0) >= 16
        and pose["median_px"] < 0.004 * pose["radius_px"]
    )


def coordinates(pose, x, y, pixel_scale, *, all_latitudes=False):
    """Map full-canvas pixel centres to the sphere in the registered camera frame."""
    matrix = np.asarray(pose["transform"])
    pixels = (np.column_stack((x, y)) + 0.5) * pixel_scale - 0.5
    xy = np.einsum("ij,kj->ki", np.linalg.inv(matrix[:, :2]), pixels - matrix[:, 2])
    lon, lat, visible = unproject(xy, pose["geometry"])
    # An error in image radius is strongly magnified at grazing incidence.
    mu = np.sqrt(np.maximum(0, 1 - np.sum(xy * xy, axis=1)))
    error = max(1.0, pose["median_px"]) / pose["radius_px"]
    weight = np.clip((mu - 0.08) / 0.14, 0, 1) * np.clip((0.025 * mu - error) / 0.003, 0, 1)
    weight *= visible
    if not all_latitudes:
        weight *= np.clip((68 - np.abs(lat)) / 4, 0, 1)
    return lon, lat, weight.astype("f")


def sample(lon, lat):
    """Bilinear cyclic longitude, no data in the polar fill."""
    data = atlas()
    h, w = data.shape[:2]
    u, v = (lon + 180) * (w / 360) - 0.5, np.clip((90 - lat) * (h / 180) - 0.5, 0, h - 2)
    i, j = np.floor(u).astype(int), v.astype(int)
    dx, dy = (u - i)[:, None].astype("f"), (v - j)[:, None].astype("f")

    def row(k):
        return (1 - dx) * data[k, i % w] + dx * data[k, (i + 1) % w]

    return (1 - dy) * row(j) + dy * row(j + 1)


def evidence(pose, x, y, pixel_scale, direction, *, polar=False):
    support = np.zeros(len(x), "f")
    if usable(pose):
        lon, lat, weight = coordinates(pose, x, y, pixel_scale, all_latitudes=polar)
        if polar:
            polar_vote = polar_support(lon, lat, weight, direction)
            weight = weight * np.clip((68 - np.abs(lat)) / 4, 0, 1)
        keep = weight > 0
        if keep.any():
            v = sample(lon[keep], lat[keep])
            length = np.linalg.norm(v, axis=1)
            cosine = np.sum(direction[keep] * v, axis=1) / np.maximum(length, 1e-6)
            support[keep] = (
                weight[keep]
                * np.clip((length - 0.003) / 0.012, 0, 1)
                * np.clip((cosine - 0.5) / 0.5, 0, 1)
            )
        if polar:
            support = np.maximum(support, 0.6 * polar_vote)
    return support


def retain(source, delta, norm, amount, support, confidence):
    """Only shorten the proposed repair vector, never rotate or add atlas colour."""
    length = norm * amount
    # Guard against pulling a strong measured colour through neutral towards
    # the surrounding terrain. The modest target is in unenhanced log chroma.
    strength = np.linalg.norm(source, axis=1)
    projection = np.sum(source * (source - delta * amount[:, None]), axis=1) / np.maximum(
        strength, 1e-6
    )
    risk = np.clip((np.minimum(0.018, 0.1 * strength) - projection) / 0.030, 0, 1)
    # Saturating allowance. No incentive to keep an arbitrarily large spike.
    allowance = np.minimum(0.040, 0.003 + 0.029 * risk + 0.020 * support)
    saved = np.minimum(0.16 * length, allowance)
    return amount - confidence * saved / np.maximum(norm, 1e-6)


@lru_cache(maxsize=1)
def polar_atlas():
    with np.load(asset("polar.npz")) as data:
        return data["slope"].astype("f") / 127


def polar_sample(lon, lat):
    """Signed relative ln(750/415) cue. South first, pole at the centre."""
    planes = polar_atlas()
    r = (90 - np.abs(lat)) * 4
    x = 110 + r * np.sin(np.radians(lon))
    y = 110 + r * np.cos(np.radians(lon))
    j, i = np.floor(x).astype(int), np.floor(y).astype(int)
    dx, dy = x - j, y - i
    valid = (i >= 0) & (j >= 0) & (i < 220) & (j < 220)
    i, j = i.clip(0, 219), j.clip(0, 219)
    k = (lat > 0).astype(int)

    def row(t):
        return planes[k, t, j] * (1 - dx) + planes[k, t, j + 1] * dx

    return np.where(valid & (r < 108), (1 - dy) * row(i) + dy * row(i + 1), 0)


def polar_support(lon, lat, weight, direction):
    """Only guard a measured red-vs-blue difference of the same sign."""
    support = np.zeros(len(lon), "f")
    weight = weight * np.clip((abs(lat) - 66) / 3, 0, 1) * np.clip((88 - abs(lat)) / 5, 0, 1)
    keep = weight > 0
    if keep.any():
        cue = polar_sample(lon[keep], lat[keep])
        rb = (direction[keep, 0] - direction[keep, 1]) / np.sqrt(2)
        support[keep] = weight[keep] * np.maximum(0, rb * cue)
    return support
