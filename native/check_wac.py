"""Measure the native 16-bit exports at matched geographic coordinates."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from .check_geometry import DATES, clipping, difference, length, sample, spread


def arrays(base, folder, mode):
    rows = []
    reference = json.loads((base / "reference.json").read_text())
    for d in DATES:
        data = folder / d / mode
        orig = base / "cgi" / d / mode
        cfg = json.loads((data / "report.json").read_text())
        legacy = json.loads((orig / "report.json").read_text())
        assert cfg["pose"] == legacy["pose"] and cfg["restoration"] == legacy["restoration"]
        assert cfg["settings"] == legacy["settings"]
        pts = np.loadtxt(data / "points.csv", skiprows=1, delimiter=",")
        control = np.loadtxt(orig / "points.csv", skiprows=1, delimiter=",")
        assert np.array_equal(pts[:, :6], control[:, :6])
        photo = cv2.imread(str(data / "output.png"), -1)
        assert photo.dtype == np.uint16
        colors = sample(photo, pts[:, 2:4].astype(int), reference[d + mode]["scale"])
        rows.append((pts, colors, clipping(photo), cfg.get("spectral_profile", {})))
    keys = [np.rint(r[0][:, 0]) * 1200 + np.rint(r[0][:, 1]) for r in rows]
    common, i, j = np.intersect1d(*keys, return_indices=True)
    assert len(common) > 4000
    assert np.array_equal(rows[0][0][i, :2], rows[1][0][j, :2])
    return rows[0][0][i, :2], rows[0][1][i], rows[1][1][j], rows


def metrics(base, folder, mode):
    loc, a, b, rows = arrays(base, folder, mode)
    report = difference(a, b)
    delta = length(a - b)
    report.update(
        points=len(a),
        p90=np.quantile(delta, 0.9),
        p95=np.quantile(delta, 0.95),
        by_date=[spread(a), spread(b)],
        clip=[r[2] for r in rows],
        correlation=[np.corrcoef(c, d)[0, 1] for c, d in zip(a.T, b.T)],
        profile=[{k: v for k, v in row[3].items() if k != "coefficients"} for row in rows],
    )
    return report, loc, delta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, default=Path("results/geometry/verified"))
    parser.add_argument("--root", type=Path, default=Path("results/wac2"))
    parser.add_argument("--mode", default="timed")
    parser.add_argument("names", nargs="+")
    args = parser.parse_args()
    deltas = {}
    result = {}
    for name in ["cgi", "wac", *args.names]:
        path = (args.base if name in ("cgi", "wac") else args.root) / name
        r, loc, delta = metrics(args.base, path, args.mode)
        if name == "cgi":
            ref = delta
            scale = r["amplitude"]
        deltas[name] = delta
        r["gain_vs_cgi"] = r["amplitude"] / scale
        r["better_fraction"] = float(np.mean(delta < ref))
        cells = (loc // 132).astype(int)
        ids = cells[:, 0] * 100 + cells[:, 1]
        groups = [ids == idx for idx in np.unique(ids) if (ids == idx).sum() >= 20]
        r["better_blocks"] = sum(int(np.median(delta[g]) < np.median(ref[g])) for g in groups)
        r["blocks"] = len(groups)
        result[name] = r
        print(
            name,
            *(
                round(float(r[k]), 5)
                for k in ["amplitude", "delta", "relative", "p90", "gain_vs_cgi", "better_fraction"]
            ),
            r["better_blocks"],
            r["blocks"],
            r["clip"],
        )
    np.savetxt(
        args.root / (args.mode + "-sites.csv"),
        np.column_stack([loc, *deltas.values()]),
        delimiter=",",
        header="atlas_x,atlas_y," + ",".join(deltas),
        comments="",
        fmt="%.7f",
    )
    (args.root / (args.mode + ".json")).write_text(
        json.dumps(result, indent=2, default=float, allow_nan=False)
    )


if __name__ == "__main__":
    main()
