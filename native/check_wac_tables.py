"""Independent geographic holdout. Always score against the 384px WAC target."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from tools.wac_profile import pack

from .check_geometry import DATES, length, spread


def camera_terms(date, pts):
    im = cv2.imread(date + ".tif", -1)
    scale = 1440 / max(im.shape)
    lut = np.arange(65536, dtype="f") / 65535
    lut = np.where(lut < 0.04045, lut / 12.92, ((lut + 0.055) / 1.055) ** 2.4)
    y = np.einsum("ijk,k->ij", lut[im], np.float32([0.0722, 0.7152, 0.2126]))
    level = cv2.resize(y, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    peak = np.quantile(level, 0.998)
    level = cv2.GaussianBlur(level, (0, 0), 4)
    x, y = pts[:, 2:4].astype(int).T
    u, v = x * 2 / level.shape[1] - 1, y * 2 / level.shape[0] - 1
    light = np.log(np.clip(level[y, x] / peak, 0.09, 0.9) / 0.3)
    return np.column_stack(
        [
            pts[:, 4:6],
            np.ones(len(pts)),
            u,
            v,
            u * u - 0.2,
            v * v - 0.2,
            u * v,
            light,
            u * light,
            v * light,
        ]
    )


def predict(x, y, fold):
    pred = np.empty_like(y)
    for k in range(4):
        test = fold == k
        p = x[~test].copy()
        q = y[~test].copy()
        center = np.median(p[:, :2], axis=0)
        p[:, :2] -= center
        reg = np.diag([0.0012**2] * 2 + [0] + [0.0007] * (p.shape[1] - 3)) * len(p)
        prior = np.zeros((p.shape[1], 2))

        def width(a):
            return np.diff(np.percentile(a, [10, 90], axis=0), axis=0)[0] / 2

        prior[:2] = np.diag(np.clip(width(q) / np.maximum(0.012, width(p[:, :2])), 0.25, 2.5))
        weights = np.ones(len(p))
        for _ in range(6):
            w = np.einsum("ij,i->ji", p, weights)
            fit = np.linalg.solve(
                np.einsum("ij,jk->ik", w, p) + reg,
                np.einsum("ij,jk->ik", w, q) + np.einsum("ij,jk->ik", reg, prior),
            )
            err = length(np.einsum("ij,jk->ik", p, fit) - q)
            weights = np.minimum(1, (np.median(err) * 1.6 + 1e-6) / (err + 1e-6))
        held = x[test].copy()
        held[:, :2] -= center
        pred[test] = np.einsum("ij,jk->ik", held, fit)
    return pred


def reference(raw, side, xy):
    t = cv2.resize(raw.astype("f"), (side, side), interpolation=cv2.INTER_AREA)
    t = cv2.resize(np.rint(t) * 0.0001, (1152, 1152))
    t = cv2.GaussianBlur(t, (0, 0), 1152 / 360)
    return cv2.remap(t, xy[:, None, :].astype("f"), None, cv2.INTER_LINEAR)[:, 0]


def run(source, base, out):
    raw = np.load(source)["chroma"]
    rows = {}
    for d in DATES:
        pts = np.loadtxt(base / "wac" / d / "timed/points.csv", delimiter=",", skiprows=1)
        truth = pts[:, 6:8]
        x = camera_terms(d, pts)
        ij = (pts[:, :2] // 132).astype(int)
        fold = (ij[:, 0] + 2 * ij[:, 1]) % 4
        for side in (384, 192, 128, 96, 64):
            ref = reference(raw, side, pts[:, :2])
            if side == 384:
                assert np.max(np.abs(ref - truth)) < 1e-6
            gain = 2.314
            entry = rows.setdefault(side, dict(bytes=len(pack(source, "WAC2", side, gain))))
            pred = predict(x, ref * gain, fold) / gain
            entry[d] = dict(
                map_error=float(np.median(length(ref - truth)) / spread(truth)),
                relative=float(np.median(length(pred - truth)) / spread(truth)),
            )
            if side == 384:
                entry[d]["global_only"] = float(
                    np.median(length(predict(x[:, :3], ref * gain, fold) / gain - truth))
                    / spread(truth)
                )
    out.write_text(json.dumps(rows, indent=2))
    for side, row in rows.items():
        print(
            side,
            row["bytes"],
            [(round(row[d]["map_error"], 4), round(row[d]["relative"], 4)) for d in DATES],
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=Path("build/wac/wac.npz"))
    p.add_argument("--base", type=Path, default=Path("results/geometry/verified"))
    p.add_argument("--out", type=Path, default=Path("results/wac2/tables.json"))
    cfg = p.parse_args()
    run(cfg.source, cfg.base, cfg.out)
