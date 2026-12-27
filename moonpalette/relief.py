"""Bounded terrain / albedo / illumination interactions for differential chroma."""

from functools import lru_cache

import cv2
import numpy as np

from . import surface
from .assets import asset
from .geometry import project, sunlight

TERMS = (
    "constant",
    "regional",
    "regional²",
    "roughness",
    "height",
    "albedo×roughness",
    "albedo×height",
    "roughness×light",
    "height×light",
    "albedo×light",
    "albedo×roughness×light",
    "albedo×height×light",
)
RIDGE = 0.20
GAIN = 0.5
LIMIT = 0.002


@lru_cache(maxsize=1)
def _maps():
    with np.load(asset("relief.npz")) as data:
        return data["maps"].astype("f")


def terrain(lon, lat):
    xy = np.column_stack([199.5 + 2 * lon, 179.5 - 2 * lat]).astype("f")
    samples = cv2.remap(
        _maps(), xy[:, None, :], None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
    )
    return (samples[:, 0] / [4096, 4096, 500, 2000]).T


def camera_coordinates(xy, pose):
    """Undo camera rotation/parity and perspective to get east longitude and latitude."""
    rotation = np.asarray(pose["transform"])[:, :2]
    rotation = rotation / np.linalg.norm(rotation[0])
    lo, b, d = pose["geometry"]
    x, y, z = surface.normals(np.einsum("ij,jk->ik", xy, rotation), d).T
    c, s = np.cos(np.radians(b)), np.sin(np.radians(b))
    return lo + np.degrees(np.arctan2(x, z * c + y * s)), np.degrees(
        np.arcsin(np.clip(s * z - c * y, -1, 1))
    )


class Context:
    def __init__(self, jobs, settings):
        self.poses = [job.model["pose"] for job in jobs]
        self.sun = np.stack([sunlight(cfg.when) for cfg in settings])

    def basis(self, lon, lat):
        lo, b = np.radians([lon, lat])
        n = np.column_stack([np.cos(lo) * np.cos(b), np.sin(lo) * np.cos(b), np.sin(b)])
        inc = np.einsum("nj,mj->nm", self.sun, n)
        emit = np.stack([project(lon, lat, p["geometry"])[1] for p in self.poses])
        # Fade outside the common well-illuminated near side. Date-independent
        # scaling keeps the correction zero-sum even near coverage boundaries.
        support = np.minimum(np.minimum(inc, emit).min(0), n[:, 0])
        taper = np.clip((support - 0.22) / 0.15, 0, 1) * np.clip((70 - np.abs(lat)) / 4, 0, 1)
        mu = np.maximum(inc, 0.05)
        light = np.log(2 * mu / (mu + np.maximum(emit, 0.05)))
        light = 20 * (light - light.mean(0))
        a, b, h, r = terrain(lon, lat)
        a, b = np.log(a / 0.4) / 0.4, np.log(b / 0.4) / 0.4
        h, r = (h + 1.5) / 1.5, np.log(r / 0.4)
        common = self.common(a, b, h, r)
        varying = [r, h, a, a * r, a * h]
        basis = np.stack([np.column_stack(common + [p * x for x in varying]) for p in light])
        return np.clip(basis, -2.5, 2.5) * taper[:, None]

    @staticmethod
    def common(a, b, h, r):
        return [np.ones_like(a), b, b * b - 1, r, h, a * r, a * h]

    @staticmethod
    def predict(basis, coeff):
        return predict(basis, coeff)

    def grids(self, coeff):
        side = surface.SIZE
        y, x = np.mgrid[-1 : 1 : complex(side), -1 : 1 : complex(side)]
        xy = np.column_stack([x.ravel(), y.ravel()])
        keep = np.sum(xy**2, axis=1) < 1
        for i, pose in enumerate(self.poses):
            basis = self.basis(*camera_coordinates(xy[keep], pose))
            arr = np.zeros((side * side, 2), "f")
            arr[keep] = self.predict(basis, coeff)[i]
            yield arr.reshape(side, side, 2)


def fit(colors, basis, confidence):
    """Fit only date differences. Each location carries one robust reliability."""
    good = confidence > 0
    if good.sum() < 10 * len(TERMS):
        return None
    target, w = surface.residuals(colors[:, good], confidence[good])
    x = basis[:, good]
    system = np.einsum("nmi,nmj,m->nij", x, x, w)
    rhs = np.einsum("nmi,nmj,m->nij", x, target, w)
    return np.linalg.solve(system + RIDGE * w.sum() * np.eye(len(TERMS)), rhs)


def predict(basis, coeff):
    delta = GAIN * np.einsum("nmp,npk->nmk", basis, coeff)
    delta -= delta.mean(0)
    bound = np.linalg.norm(delta, axis=2).max(0)
    return delta * (LIMIT / np.maximum(bound, LIMIT))[:, None]
