"""Compare native --geometry exports and Python poses at common lunar locations."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

DATES = ("2026-05-31", "2026-11-24")


def length(a):
    return np.linalg.norm(a, axis=1)


def spread(a):
    return np.median(length(a - np.median(a, axis=0)))


def difference(a, b):
    delta = np.median(length(a - b))
    amplitude = (spread(a) + spread(b)) / 2
    return dict(delta=delta, amplitude=amplitude, relative=delta / amplitude)


def validate(points):
    # Independent diagnostic. Hold out entire ~132-pixel atlas blocks,
    # with Huber-weighted regression on the three remaining folds.
    blocks = np.floor(points[:, :2] / 132).astype(int)
    fold = (blocks[:, 0] + 2 * blocks[:, 1]) % 4
    a = np.column_stack([points[:, 4:6], np.ones(len(points))])
    b = points[:, 6:]
    predicted = np.empty_like(b)
    baseline = np.empty_like(b)
    for k in range(4):
        train = fold != k
        x, y = a[train], b[train]
        baseline[~train] = np.median(y, axis=0)
        w = np.ones((len(x), 1))
        for _ in range(6):
            fit = np.linalg.lstsq(w * x, w * y, rcond=None)[0]
            e = length(np.einsum("ij,jk->ik", x, fit) - y)
            w = np.sqrt(np.minimum(1, 1.6 * np.median(e) / np.maximum(1e-9, e)))[:, None]
        predicted[~train] = np.einsum("ij,jk->ik", a[~train], fit)
    err = np.median(length(predicted - b))
    base = np.median(length(baseline - b))
    return dict(
        error=err,
        neutral=base,
        relative=err / base,
        correlation=[np.corrcoef(u, v)[0, 1] for u, v in zip(b.T, predicted.T)],
    )


def sample(image, pixels, scale):
    # Integrate an 11x11 preview-pixel neighbourhood in linear light.
    lut = np.arange(65536, dtype="f") / 65535
    lut = np.where(lut > 0.04045, ((lut + 0.055) / 1.055) ** 2.4, lut / 12.92)
    rgb = cv2.resize(lut[image[:, :, ::-1]], None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    values = cv2.GaussianBlur(rgb, (11, 11), 2.5)[pixels[:, 1], pixels[:, 0]]
    assert np.all(values > 0)
    return np.log(values[:, [0, 2]] / values[:, 1:2])


def clipping(a):
    assert a.dtype == np.uint16 and a.shape[2] == 3
    return [int((a.max(2) == 65535).sum()), int((a.min(2) == 65535).sum())]


def python_reference(root):
    from moonpalette.core import Processor, Settings
    from moonpalette.geometry import ephemeris, sky_roll, sunlight

    rows = {}
    for d, clock in zip(DATES, ("22:00", "22:55")):
        t = f"{d}T{clock}:00+08:00"
        for mode, when in (("timed", t), ("blind", "")):
            proc = Processor.from_files(Path(d + ".tif"))
            cfg = Settings(
                when=when, lat=31.23, lon=121.47, stretch=True, defringe=True, auto_sigma=True
            )
            f = proc.prepare(cfg)
            rows[d + mode] = dict(
                pose=proc.model["pose"],
                scale=f.scale,
                geo=ephemeris(t, 31.23, 121.47),
                north=sky_roll(t, 31.23, 121.47, "celestial"),
                zenith=sky_roll(t, 31.23, 121.47, "zenith"),
                sun=sunlight(t).tolist(),
                pairs=proc.model["pairs"],
            )
    (root / "reference.json").write_text(json.dumps(rows, indent=2, default=lambda v: v.tolist()))


def check(root):
    if not (root / "reference.json").exists():
        python_reference(root)
    reference = json.loads((root / "reference.json").read_text())
    results = {}
    for mode in ("timed", "blind"):
        for version in ("cgi", "wac"):
            pair = []
            stats = results[version + "-" + mode] = {}
            for d in DATES:
                folder = root / version / d / mode
                j = json.loads((folder / "report.json").read_text())
                p = j["pose"]
                base = reference[d + mode]
                scale = base["scale"]
                assert j["geodetic"] and j["method"] == "lroc"
                assert p["origin"] == base["pose"]["origin"]
                view_error = np.max(np.abs(np.subtract(p["geometry"], base["pose"]["geometry"])))
                if mode == "timed":
                    assert view_error < 1e-10
                    assert np.max(np.abs(np.subtract(p["sun"], base["sun"]))) < 1e-10
                    assert abs(p["celestial_deg"] - base["north"]) < 1e-9
                    assert abs(p["zenith_deg"] - base["zenith"]) < 1e-9
                else:
                    assert view_error < 0.2
                center = (
                    np.linalg.norm(np.subtract(p["transform"], base["pose"]["transform"])[:, 2])
                    / scale
                )
                assert center < 2 and p["median_px"] < 2
                pts = np.loadtxt(folder / "points.csv", delimiter=",", skiprows=1)
                if version == "wac":
                    original = root / "cgi" / d / mode
                    data = np.loadtxt(original / "points.csv", delimiter=",", skiprows=1)
                    assert np.array_equal(pts[:, :6], data[:, :6])
                    other = json.loads((original / "report.json").read_text())
                    assert (
                        p == other["pose"]
                        and j["restoration"]["mask"] == other["restoration"]["mask"]
                    )
                assert len(pts) == j["pairs"] and len(pts) > 4000
                calibrated = (
                    np.einsum("ij,jk->ik", pts[:, 4:6] - j["center"], j["matrix"]) + j["target"]
                )
                photo = cv2.imread(str(folder / "output.png"), -1)
                render = sample(photo, pts[:, 2:4].astype(int), scale)
                pair.append((pts, calibrated, render))
                stats[d] = dict(
                    points=len(pts),
                    inliers=p["inliers"],
                    median_px=p["median_px"],
                    view=p["geometry"],
                    center_error_px=center,
                    view_error_deg=view_error,
                    validation=validate(pts),
                    full_scale=clipping(photo),
                )
                if mode == "timed" and version == "cgi":
                    stats[d]["input_full"] = clipping(cv2.imread(d + ".tif", -1))
                    previous = root / "first" / d / mode
                    if previous.exists():
                        for name in ("report.json", "points.csv"):
                            assert (folder / name).read_bytes() == (previous / name).read_bytes()
                        stats[d]["previous_full"] = clipping(
                            cv2.imread(str(previous / "output.png"), -1)
                        )
                    assert stats[d]["full_scale"][0] <= stats[d]["input_full"][0]
            keys = [np.rint(p[0][:, 0]) * 1200 + np.rint(p[0][:, 1]) for p in pair]
            common, i, k = np.intersect1d(*keys, return_indices=True)
            assert len(common) > 4000
            stats["common"] = len(common)
            for label, values in (
                ("raw", [p[0][:, 4:6] for p in pair]),
                ("calibrated", [p[1] for p in pair]),
                ("export", [p[2] for p in pair]),
            ):
                stats[label] = difference(values[0][i], values[1][k])
    ramps = {}
    variants = ("before", "final") if (root / "ramp-before.png").exists() else ("final",)
    for variant in variants:
        a = cv2.imread(str(root / ("ramp-" + variant + ".png")), -1)
        assert a.shape == (4, 8193, 3) and a.dtype == np.uint16
        steps = np.diff(a.astype(int), axis=1)
        ramps[variant] = dict(
            full=(a.max(2) == 65535).sum(1).tolist(), jump=np.abs(steps).max((1, 2)).tolist()
        )
        if variant == "final":
            assert np.all(steps[[0, 3]] >= 0)
            assert ramps[variant]["full"] == [1, 0, 0, 1] and max(ramps[variant]["jump"]) <= 24
            if "before" not in ramps:
                continue
            old = cv2.imread(str(root / "ramp-before.png"), -1)
            diff = np.einsum("...j,j->...", a[:3].astype(float) - old[:3], [0.0722, 0.7152, 0.2126])
            ramps["max_linear_Y_change"] = float(np.max(np.abs(diff)))
            assert ramps["max_linear_Y_change"] < 1.1
    results["ramps"] = ramps
    joint = root / "joint-timed.json"
    if joint.exists():
        obs = json.loads(joint.read_text())["observations"]
        assert all(item["output"]["pose"]["origin"] == "ephemeris" for item in obs)
        weights = np.loadtxt(str(joint) + ".csv", delimiter=",", skiprows=1)[:, -1]
        assert (
            len(weights) > 1000 and np.all((weights > 0) & (weights <= 1)) and weights.std() > 0.01
        )
    (root / "comparison.json").write_text(
        json.dumps(results, indent=2, allow_nan=False, default=float)
    )
    for name, stats in results.items():
        if name != "ramps":
            print(
                name,
                stats["common"],
                "common sites, normalized export difference",
                round(float(stats["export"]["relative"]), 5),
            )
    print("Ramps", ramps)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    check(parser.parse_args().root)
