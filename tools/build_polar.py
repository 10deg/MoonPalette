"""USGS Clementine UVVIS 200 m mosaic to a conservative, signed slope cue.

The two planes store no RGB or absolute spectra. Offline unless --fetch is set.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np

from .build_prior import fetch


def download(folder, *, validation=False):
    """Read sparse, disjoint rows of the ETag-pinned BigTIFF."""
    folder.mkdir(exist_ok=True, parents=True)
    header = fetch(folder, 0, 2184000)
    offsets = np.frombuffer(header, "<u8", 136365, 1091342).reshape(5, -1)
    step = np.frombuffer(header, "<f8", 3, 2183070)[0]
    x0, y0 = np.frombuffer(header, "<f8", 6, 2183094)[3:5]
    degree = np.pi * 1737400 / 180
    if validation:
        lat = -np.arange(67 * 6, 90 * 6) / 6
        left, right = np.rint((np.array([-142.0, 110.0]) * degree - x0) / step).astype(int)
        bands, prefix = (0, 1, 3), "band"
    else:
        lat = np.arange(63.125, 90, 0.25)
        lat = np.r_[-lat, lat]
        left, right = 0, 54545
        bands, prefix = (0, 1), "pole"
    rows = np.floor((y0 - lat * degree) / step).astype(int)
    lon = ((np.arange(left, right) + 0.5) * step + x0) / degree
    lat = (y0 - (rows + 0.5) * step) / degree

    def strip(offset):
        return np.frombuffer(fetch(folder, int(offset) + 2 * left, 2 * len(lon)), "<i2")

    with ThreadPoolExecutor(5) as pool:
        for band in bands:
            a = np.stack(list(pool.map(strip, offsets[band, rows])))
            np.savez(folder / f"{prefix}{band}.npz", dn=a, lon=lon, lat=lat)


def cells(bands, step):
    """Aggregate each parallel into nearly equal arc-length cells."""
    lat, lon = bands[0]["lat"], bands[0]["lon"]
    rows = []
    for j, b in enumerate(lat):
        width = round(step / ((lon[1] - lon[0]) * np.cos(np.deg2rad(b))))
        n = len(lon) // width
        a = lon[: n * width].reshape(n, width).mean(1)
        v = np.stack([z["dn"][j, : n * width].reshape(n, width) for z in bands], axis=2)
        ok = (v.min(2) > 155) & (v.max(2) < 2540)
        use = ok.mean(1) >= 0.5
        val = np.zeros((n, len(bands)))
        if use.any():
            val[use] = np.nanmedian(
                np.where(ok[use, :, None], v[use] * 0.000137 - 0.00103, np.nan), axis=1
            )
        rows.append(np.column_stack([a, b + 0 * a, use, val]))
    return np.vstack(rows).T


def plane(lon, lat, valid, u, v):
    # Azimuthal equidistant, quarter degree per pixel.
    r = (90 - np.abs(lat)) * 4
    x = np.rint(110 + r * np.sin(np.radians(lon))).astype(int)
    y = np.rint(110 + r * np.cos(np.radians(lon))).astype(int)
    slope = np.clip(np.log(np.maximum(v, 0.001) / np.maximum(u, 0.001)), -0.15, 0.55)
    good = valid * (slope > -0.15) * (slope < 0.55)

    def grid(values):
        return np.bincount(y * 221 + x, values, minlength=221**2).reshape(221, 221)

    def blur(image, sigma):
        return cv2.GaussianBlur(image, (0, 0), 4 * sigma, borderType=cv2.BORDER_CONSTANT)

    def smooth(weight, scale):
        count = blur(grid(weight), scale)
        return blur(grid(slope * weight), scale) / np.maximum(count, 1e-6), count

    base, density = smooth(good, 2.4)
    coverage = density / np.maximum(blur(grid(np.ones_like(good)), 2.4), 0.1)
    # Predict background slope using overlapping 750 nm reflectance classes.
    residual = np.zeros_like(good)
    total = np.zeros_like(good)
    for center in np.arange(0, 0.401, 0.04):
        weight = good * np.clip(1 - np.abs(v - center) / 0.04, 0, 1)
        model, count = smooth(weight, 2.4)
        reliable = weight * np.clip((count[y, x] - 0.015) / 0.04, 0, 1)
        residual += reliable * (slope - model[y, x])
        total += reliable
    votes = []
    for scale in (0.55, 1.15):
        local, n = smooth(good, scale)
        matched = blur(grid(residual), scale) / np.maximum(blur(grid(total), scale), 1e-6)
        votes.extend([local - base, matched])
        coverage = np.minimum(coverage, n / np.maximum(blur(grid(np.ones_like(good)), scale), 0.1))
    # A disagreement in sign cancels the cue, even for a large raw ratio.
    signed = np.maximum(np.min(votes, axis=0), 0) + np.minimum(np.max(votes, axis=0), 0)
    return np.rint(
        127
        * np.sign(signed)
        * np.clip((abs(signed) - 0.003) / 0.021, 0, 1)
        * np.clip((coverage - 0.5) / 0.35, 0, 1)
    ).astype("i1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument(
        "--fetch", action="store_true", help="Fetch missing USGS strips (about 49 MB)"
    )
    args = parser.parse_args()
    cache = args.cache
    if args.fetch:
        download(cache)
    bands = [np.load(cache / f"pole{k}.npz") for k in (0, 1)]
    p = cells(bands, 0.25)
    maps = np.stack([plane(*p[:, m]) for m in (p[1] < 0, p[1] > 0)])
    print(np.percentile(maps, [0, 10, 50, 90, 100]), np.count_nonzero(maps))
    np.savez_compressed(
        Path(__file__).resolve().parents[1] / "moonpalette/data/polar.npz", slope=maps
    )
