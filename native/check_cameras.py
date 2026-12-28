"""Score native registrations and exports against independent simulation coordinates."""

import argparse
import csv
import json
from pathlib import Path

import cv2
import numpy as np

from moonpalette.geometry import project
from tools.simulate_devices import VIEWS, pixel, surface

from .check_geometry import difference, length, spread


def geometry(p, case):
    lon, lat = np.deg2rad(case.get("libration", VIEWS[case["view"]]))
    y, x = np.mgrid[-1:1:0.01, -1:1:0.01]
    z = np.sqrt(np.maximum(0, 1 - x * x - y * y))
    a = np.deg2rad(case["angle"])
    keep = (x * np.sin(a) + z * np.cos(a) > 0.06) & (z > 0.09)
    x, y, z = x[keep], y[keep], z[keep]
    longitude = np.arctan2(x, z * np.cos(lat) + y * np.sin(lat)) + lon
    b = np.arcsin(z * np.sin(lat) - y * np.cos(lat))
    q = project(np.degrees(longitude), np.degrees(b), p["geometry"])[0]
    expected = pixel(np.stack([x, y], axis=1), case["device"], case["side"], case.get("roll", 0))
    mat = np.asarray(p["transform"])
    actual = np.einsum("ij,kj->ki", mat[:, :2], q) + mat[:, 2]
    return float(np.median(length(actual - expected)))


def measured(path, case, grid, expected):
    xy, z = project(*surface(grid), [*case.get("libration", VIEWS[case["view"]]), 0])
    a = np.deg2rad(case["angle"])
    light = xy[:, 0] * np.sin(a) + np.cos(a) * z
    indices = np.flatnonzero((light > 0.09) & (z > 0.16))
    if len(indices) < 30:
        return dict(points=len(indices)), None
    p = pixel(xy[indices], case["device"], case["side"], case.get("roll", 0)).astype("f")
    photo = cv2.imread(str(path), -1)
    assert photo.dtype == np.uint16
    lut = np.arange(65536, dtype="f") / 65535
    lut = np.where(lut <= 0.04045, lut / 12.92, ((lut + 0.055) / 1.055) ** 2.4)
    rgb = lut[photo[:, :, ::-1]]
    blur = cv2.GaussianBlur(rgb, (0, 0), max(1, case["side"] / 480))
    vals = np.vstack(
        [cv2.remap(blur, q[:, None, :], None, cv2.INTER_LINEAR)[:, 0] for q in np.array_split(p, 3)]
    )
    good = np.min(vals, axis=1) > 0.001
    indices = indices[good]
    colors = np.log(vals[good][:, [0, 2]] / vals[good, 1:2]) / 6
    ref = expected[indices]
    if len(colors) < 30:
        return dict(points=len(colors)), None
    errors = length(colors - ref)
    return dict(
        points=len(indices),
        error=float(np.median(errors)),
        p90=float(np.quantile(errors, 0.9)),
        amplitude=float(spread(colors) / spread(ref)),
        bias=float(np.linalg.norm(np.median(colors - ref, axis=0))),
    ), (indices, colors)


def check(root, inputs, do_color):
    truth = np.load(inputs / "truth.npz")
    grid, target = truth["grid"], truth["target"]
    cases = json.loads((inputs / "cases.json").read_text())
    with (root / "cases.csv").open() as f:
        outcomes = {Path(name).stem: s for name, s, n in csv.reader(f)}
    assert outcomes.keys() == cases.keys()
    rows = []
    colors = {}
    for key, c in cases.items():
        for flavor in ["wac2", "cgi"] if do_color else ["wac2"]:
            stem = key if flavor == "wac2" else key + ".cgi"
            data = (
                root / key.split("_")[0]
                if do_color and not (root / (stem + ".json")).exists()
                else root
            )
            report = (
                json.loads((data / (stem + ".json")).read_text()) if outcomes[key] == "ok" else {}
            )
            p = report.get("pose")
            err = geometry(p, c) if p else None
            success = err is not None and err < 3
            item = dict(
                key=key,
                **c,
                profile=flavor,
                status=outcomes[key],
                origin=p["origin"] if p else "",
                px=err,
                success=success,
                method=report.get("method", ""),
                correlation=p.get("arc_correlation") if p else None,
            )
            if do_color and report:
                assert report["color_reference"] == flavor
                assert (
                    report["settings"]["saturation"] == 6
                    and report["settings"]["palette"] == "neutral"
                )
                item["fallback"] = report["color_fallback"]
                item["spectral"] = report.get("spectral_profile", {}).get("active", False)
                if success:
                    m, values = measured(data / (stem + ".png"), c, grid, target)
                    item.update(m)
                    if values is not None:
                        colors[(c["view"], c["angle"], flavor, c["device"])] = values
            rows.append(item)

    def save(path, rows):
        with path.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
            w.writeheader()
            w.writerows(rows)

    save(root / "measurements.csv", rows)
    phases = sorted({abs(c["angle"]) for c in cases.values()})
    for a in phases:
        group = [r for r in rows if abs(r["angle"]) == a and r["profile"] == "wac2"]
        ok = [r["px"] for r in group if r["success"]]
        print(
            a,
            "ok",
            len(ok),
            "median",
            round(float(np.median(ok)), 3) if ok else None,
            "bad",
            [
                (r["key"], round(r["px"], 2))
                for r in group
                if r["px"] is not None and not r["success"]
            ],
        )
    if not do_color:
        return
    pairs = []
    for key, (idx, v) in colors.items():
        for key2, (idx2, v2) in colors.items():
            if key >= key2 or key[2] != key2[2]:
                continue
            changes = [k for k in [0, 1, 3] if key[k] != key2[k]]
            if len(changes) != 1:
                continue
            common, a, b = np.intersect1d(idx, idx2, return_indices=True)
            if len(common) < 50:
                continue
            pairs.append(
                dict(
                    profile=key[2],
                    kind={0: "view", 1: "phase", 3: "device"}[changes[0]],
                    a=key,
                    b=key2,
                    n=len(common),
                    **difference(v[a], v2[b]),
                )
            )
    save(root / "consistency.csv", pairs)
    for profile in ("wac2", "cgi"):
        for category, names in [("device", range(3)), ("angle", phases), ("view", range(3))]:
            for n in names:
                selected = [
                    r
                    for r in rows
                    if r["profile"] == profile and abs(r[category]) == n and "error" in r
                ]
                if selected:
                    print(
                        profile,
                        category,
                        n,
                        len(selected),
                        np.round(
                            [
                                np.median([r[k] for r in selected])
                                for k in ("error", "amplitude", "bias")
                            ],
                            5,
                        ),
                    )
        print(
            profile,
            [
                (s, len(q), np.median(q))
                for s in ["view", "phase", "device"]
                if (q := [p["delta"] for p in pairs if p["kind"] == s and p["profile"] == profile])
            ],
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--inputs", type=Path, default=Path("build/crescent"))
    p.add_argument("--color", action="store_true")
    a = p.parse_args()
    check(a.root, a.inputs, a.color)
