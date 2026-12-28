"""Evaluate compact side-lit landmark maps on synthetic views with known geometry."""

import argparse
import csv
import zlib
from pathlib import Path

import cv2
import numpy as np

from moonpalette.analysis import luminance
from moonpalette.geometry import project
from tools.simulate import camera, render

ANGLES = (35, 60, 80, 100, 120, 135)
SIZE = 1152
R = SIZE * 0.477


def gray(rgb):
    y = luminance(rgb)
    peak = np.quantile(y, 0.998)
    return np.clip(y * 220 / peak, 0, 255).astype("u1")


def fixture(root, out):
    out.mkdir(parents=True, exist_ok=True)
    (out / "tiff").mkdir(exist_ok=True)
    for sign in (-1, 1):
        template = gray(render(root, SIZE, sign * 77))
        cv2.imwrite(str(out / f"map{sign}.png"), template)
        for angle in ANGLES:
            for i, (lon, lat, side) in enumerate([(4, -5, 1024), (-6, 3, 800)]):
                rgb = camera(render(root, side, sign * angle, lon, lat))
                src = gray(rgb)
                # Store the same scene as auto-detected 16-bit sRGB TIFF.
                rgb = np.where(rgb <= 0.0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - 0.055)
                cv2.imwrite(
                    str(out / "tiff" / f"g{sign * angle}_{i}.tif"),
                    np.rint(rgb[:, :, ::-1] * 65535).astype("u2"),
                )
                cv2.imwrite(str(out / f"g{sign * angle}_{i}.png"), src)
    print("generated", flush=True)


def sift(img, valid):
    points, desc = cv2.SIFT_create(2400, 3, 0.018).detectAndCompute(img, valid.astype("u1"))
    return np.float32([p.pt for p in points]), desc


def candidates(scene, target):
    a, x = scene
    b, y = target
    if x is None or y is None or len(x) < 16 or len(y) < 2:
        return None
    hits = cv2.BFMatcher().knnMatch(x, y, k=2)
    keep = [i for i, j in hits if i.distance < 0.74 * j.distance]
    if len(keep) < 16:
        return None
    pix = a[[i.queryIdx for i in keep]]
    _, ids = np.unique(np.rint(pix), axis=0, return_index=True)
    if len(ids) < 16:
        return None
    atlas = b[[i.trainIdx for i in keep]][ids]
    return pix[ids], (atlas - 575.5) / R


def match(points, geo, side):
    from moonpalette.geometry import estimate_view

    if points is None:
        return 0, None
    pix, xy = points
    x, y = xy.T
    view = geo or estimate_view(x, y, pix)
    if view is None:
        return 0, None
    lon = np.degrees(np.arctan2(x, np.sqrt(np.maximum(1 - x * x - y * y, 0))))
    lat = np.degrees(np.arcsin(-y))
    q = project(lon, lat, view)[0].astype("f")
    transform, ok = cv2.estimateAffinePartial2D(
        q, pix, ransacReprojThreshold=side * 0.0026, maxIters=5000
    )
    if transform is None or ok.sum() < max(16, 0.3 * len(q)):
        return 0, None
    if cv2.contourArea(cv2.convexHull(q[ok.ravel() > 0])) < 0.12:
        return 0, None
    return int(ok.sum()), (transform, view)


def error(fit, geo, side, angle):
    if fit is None:
        return None
    # Independent geometric checks on visible, illuminated ground, away from the limb.
    mat, view = fit
    lon, lat = np.mgrid[-75:76:4, -65:66:4].reshape(2, -1)
    truth, z = project(lon, lat, geo)
    light = truth[:, 0] * np.sin(np.deg2rad(angle)) + z * np.cos(np.deg2rad(angle))
    use = (light > 0.06) & (z > 0.18)
    xy = project(lon, lat, view)[0]
    predicted = np.einsum("ij,kj->ki", mat[:, :2], xy) + mat[:, 2]
    return float(
        np.median(
            np.linalg.norm(predicted[use] - (truth[use] * (0.477 * side) + (side - 1) / 2), axis=1)
        )
    )


def check(out):
    raw = np.load("moonpalette/data/lroc.npz")
    mask = np.unpackbits(raw["valid"]).reshape(SIZE, SIZE) > 0
    ref = np.clip(raw["gray"].astype("f") / 255 * 220 / float(raw["peak"]), 0, 255).astype("u1")
    references = [sift(ref, mask)]
    cost = [0]
    options = [(384, 5), (576, 5), (768, 6), (960, 6)]
    for side, bits in options:
        size = 0
        for sign in (-1, 1):
            template = cv2.imread(str(out / f"map{sign}.png"), 0)
            small = cv2.resize(template, (side, side), interpolation=cv2.INTER_AREA)
            q = np.rint(small.astype("f") * ((1 << bits) - 1) / 255).astype("u1")
            packed = zlib.compress(q.tobytes(), 9)
            (out / f"phase-{side}-{sign}.dat").write_bytes(packed)
            size += len(packed)
            restored = cv2.resize(
                np.rint(q * (255.0 / ((1 << bits) - 1))).astype("u1"), (SIZE, SIZE)
            )
            references.append(sift(restored, mask & (restored > 12)))
        cost.append(size)
    records = []
    for sign in (-1, 1):
        for a in ANGLES:
            angle = sign * a
            for i, (lon, lat, side) in enumerate([(4, -5, 1024), (-6, 3, 800)]):
                g = cv2.imread(str(out / f"g{angle}_{i}.png"), 0)
                geo = (lon, lat, 0.0)
                scene = sift(g, cv2.erode((g > 16).astype("u1"), np.ones((7, 7), "u1")))
                pairs = [candidates(scene, ref) for ref in references]
                for timed in (True, False):
                    solves = [match(p, geo if timed else None, side) for p in pairs]
                    for k, (width, bits) in enumerate([(0, 0)] + options):
                        ids = [0, 2 * k - 1, 2 * k] if k else [0]
                        best = max(ids, key=lambda j: solves[j][0])
                        n, fit = solves[best]
                        e = error(fit, geo, side, angle)
                        records.append(
                            dict(
                                phase=angle,
                                view=i,
                                width=width,
                                bits=bits,
                                bytes=cost[k],
                                timed=timed,
                                chosen=best,
                                inliers=n,
                                median_px=e,
                                success=e is not None and e < 3,
                            )
                        )
    with (out / "phase.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=records[0])
        w.writeheader()
        w.writerows(records)
    for timed in (True, False):
        for width, bits in [(0, 0)] + options:
            rows = [r for r in records if r["timed"] == timed and r["width"] == width]
            ok = [r["median_px"] for r in rows if r["success"]]
            print(
                timed,
                width,
                rows[0]["bytes"],
                len(ok),
                np.median(ok) if ok else None,
                [sum(r["success"] for r in rows if abs(r["phase"]) == a) for a in ANGLES],
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    if args.prepare:
        fixture(args.root, args.out)
    check(args.out)
