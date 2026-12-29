"""Run the desktop defaults on real 16-bit observations with known perturbations.

python -m tools.stress_observations 2026-11-24.tif 2026-05-31.tif --out results/stress
"""

import argparse
import csv
import io
import json
import time
import traceback
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import tifffile

from moonpalette.core import Processor
from moonpalette.desktop.document import DEFAULT
from moonpalette.files import linear, read, srgb
from moonpalette.geometry import project, sampling_grid
from moonpalette.preview import display

from .observation_cases import CASES, Observation, remap

NEGATIVE = {"empty", "stars", "no_moon", "lamp", "planet", "imitation"}
ALTERED = {"clone", "erase", "swap"}


def serialize(rgb, profile):
    buf = io.BytesIO()
    raw = np.rint(65535 * srgb(np.clip(rgb, 0, 1))).astype("uint16")
    tifffile.imwrite(buf, raw, photometric="rgb", iccprofile=profile, metadata=None)
    return buf.getvalue()


def disc_center(pose, scale):
    return (np.asarray(pose["transform"])[:, 2] + 0.5) / scale - 0.5


def observation_source(source):
    src = Processor.from_files(source)
    if src.input.encoding != "srgb" or not src.input.profile:
        raise ValueError("本测试针对带 sRGB 标记的原片")
    return src, linear(src.raw, "srgb"), src.input.profile


def heavy_inputs(source, cases=CASES, seed=21):
    """Yield just the second-level inputs, without running the scoring/export pipeline."""
    job, base, profile = observation_source(source)
    cfg = job.prepare_auto(replace(DEFAULT, moon_only=False))
    pose = job.report(cfg).get("pose")
    if not pose:
        raise RuntimeError("原片无法定位，不能建立对照")
    obs = Observation(base, disc_center(pose, job.source.scale), pose["radius_px"], seed)
    del job
    for kind in cases:
        yield f"{source.stem}-{kind}-2.tif", serialize(obs.generate(kind, True).image, profile)


def jpeg(path, rgb, side=740):
    h, w = rgb.shape[:2]
    if max(h, w) > side:
        scale = side / max(h, w)
        rgb = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    if rgb.dtype != np.uint8:
        rgb = display(np.clip(rgb, 0, 1))
    if not cv2.imwrite(str(path), rgb[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 95]):
        raise OSError(path)


def sample_at(image, x, y, mode=cv2.INTER_LINEAR):
    return cv2.remap(image, x.reshape(-1, 1).astype("f"), y.reshape(-1, 1).astype("f"), mode)[:, 0]


def landmarks(pose, scale):
    lon, lat = sampling_grid()
    xy, z = project(lon, lat, pose["geometry"])
    pts = cv2.transform(xy[:, None, :], np.array(pose["transform"]))[:, 0]
    return (pts + 0.5) / scale - 0.5, z > 0.48


def q(a, p=95):
    return round(float(np.percentile(a, p)), 3) if len(a) else None


def registration_error(clean, frame, pose, scene):
    """Reproject the same atlas grid through both fits into source pixels."""
    if not pose:
        return None
    predict, good = landmarks(pose, frame.scale)
    ref, ok = clean["landmarks"]
    good &= ok
    xx, yy = predict.T
    if scene.mapping:
        predict = np.stack([sample_at(a, xx, yy) for a in scene.mapping], axis=1)
    good &= (predict > 0).all(axis=1)
    if scene.opacity is not None:
        good &= sample_at(scene.opacity, xx, yy) < 0.5
    return q(np.linalg.norm((predict - ref)[good], axis=1)) if good.sum() > 50 else None


def lab(rgb):
    return cv2.cvtColor(rgb.astype("f").reshape(-1, 1, 3), cv2.COLOR_LRGB2Lab)[:, 0]


def score(clean, frame, pose, scene, output, row, overlay_path):
    # Sample 350k native pixels without locking to any Bayer lattice.
    h, w = output.shape[:2]
    rng = np.random.default_rng(404)
    ys = rng.integers(0, h, 350000)
    xs = rng.integers(0, w, 350000)
    if scene.mapping is not None:
        xx, yy = (a[ys, xs] for a in scene.mapping)
    else:
        xx, yy = xs, ys
    valid = clean["valid"]
    # Clean valid sampling area, mapped onto the current frame. Use the same
    # evaluation population even when the algorithm drops part of the moon.
    safe = valid[yy.round().astype(int).clip(0, h - 1), xx.round().astype(int).clip(0, w - 1)] > 0
    safe &= (xx >= 0) & (yy >= 0) & (xx < w) & (yy < h)
    if scene.opacity is not None:
        safe &= scene.opacity[ys, xs] < 0.02
    if safe.sum() > 100:
        reference = clean["output"]
        if scene.mapping is not None:
            # cv2.remap dimensions are limited to 32767. Sample in batches.
            reference = remap(reference, scene.mapping)
        a = lab(reference[ys[safe], xs[safe]].astype("f") / 65535)
        b = lab(output[ys[safe], xs[safe]].astype("f") / 65535)
        diff = np.abs(b - a)
        ab = np.linalg.norm(diff[:, 1:], axis=1)
        row.update(
            n=int(safe.sum()),
            ab50=q(ab, 50),
            ab95=q(ab),
            l95=q(diff[:, 0]),
            black=round(100 * float(np.mean((b[:, 0] < 6) & (a[:, 0] > 25))), 3),
        )
    expected = remap(clean["mask"], scene.mapping, cv2.INTER_NEAREST)
    size = frame.body.shape[::-1]
    target = cv2.resize(expected, size, interpolation=cv2.INTER_NEAREST) > 0
    before = target.copy()
    blocked = np.zeros_like(target)
    if scene.opacity is not None:
        alpha = cv2.resize(scene.opacity, size, interpolation=cv2.INTER_AREA)
        blocked = target & (alpha >= 0.65)
        if row["case"] not in ALTERED:
            target &= ~blocked
        if blocked.any():
            row["sample_on_change"] = round(100 * frame.valid[blocked].mean(), 2)
            row["change_area"] = round(100 * blocked.sum() / before.sum(), 3)
            # How much was a known foreground actually changed by the look?
            pick = (scene.opacity[ys, xs] >= 0.65) & (expected[ys, xs] > 0)
            if pick.sum() >= 10:
                a = lab(scene.image[ys[pick], xs[pick]])
                b = lab(output[ys[pick], xs[pick]].astype("f") / 65535)
                row["change_ab95"] = q(np.linalg.norm((b - a)[:, 1:], axis=1))
    covered = frame.moon[0] >= 0.5 if row.get("moon_only") else frame.coverage > 0
    if blocked.any():
        row["change_selected"] = round(100 * covered[blocked].mean(), 2)
    row.update(
        recall=round(100 * float(covered[target].mean()), 3) if target.any() else None,
        iou=round(100 * np.sum(covered & target) / max(1, np.sum(covered | target)), 3),
        shift95=registration_error(clean, frame, pose, scene),
    )
    overlay = display(frame.rgb)
    overlay[covered & target] = overlay[covered & target] * 0.57 + np.array([56, 213, 149]) * 0.43
    overlay[covered & ~target] = (248, 88, 99)
    overlay[~covered & target] = (255, 198, 64)
    overlay[(covered if row.get("moon_only") else frame.valid) & blocked] = (234, 86, 232)
    jpeg(overlay_path, overlay)


def run_one(data, scene, row, root, clean, focus):
    name = row["id"]

    def photo(suffix):
        return root / "images" / f"{name}-{suffix}.jpg"

    x, y = focus
    h, w = scene.image.shape[:2]
    side = min(384, w, h)
    x, y = np.clip([x - side // 2, y - side // 2], 0, [w - side, h - side])
    region = np.s_[y : y + side, x : x + side]
    jpeg(photo("in"), scene.image)
    jpeg(photo("detail"), scene.image[region])
    start = time.perf_counter()
    row["stage"] = "decode"
    job = Processor.from_files(data)
    row["stage"] = "fit"
    cfg = job.prepare_auto(replace(DEFAULT, moon_only=row["moon_only"]))
    report = job.report(cfg)
    f = job.source
    pose = report.get("pose")
    row.update(
        mode=cfg.mode,
        selected_moons=report["selected_moons"],
        eclipse=report["eclipse"],
        method=report["method"],
        registered=bool(pose),
        inliers=pose["inliers"] if pose else 0,
        median_px=pose["median_px"] if pose else None,
        limb=bool(report["limb_arc"]),
        valid_pct=round(100 * float(f.valid.mean()), 3),
        warnings=report["warnings"],
        peak=round(f.peak, 4),
        gain=round(report["tone_gain"], 3),
    )
    row["stage"] = "preview"
    _, result, _ = job.preview(cfg)
    if not np.isfinite(result).all() or result.min() < -1e-5 or result.max() > 1.00001:
        raise AssertionError("预览有非有限值或超出色域")
    row["stage"] = "render"
    out = job.render(cfg)
    if out.shape != scene.image.shape or out.dtype != np.uint16:
        raise AssertionError("原尺寸渲染的尺寸或位深异常")
    row["stage"] = "export"
    png = job.encode_render(cfg, out, "png")
    decoded = read(png)
    if decoded.shape != out.shape or decoded.dtype != np.uint16:
        raise AssertionError("16 位 PNG 回读失败")
    if cfg.moon_only:
        mask = np.zeros(out.shape[:2], "uint16")
        if report["selected_moons"]:
            mask = cv2.imdecode(np.frombuffer(job.export(cfg, "mask"), "u1"), -1)
            assert mask.shape == out.shape[:2] and mask.dtype == np.uint16 and mask.any()
        baseline = np.rint(linear(job.raw, job.encoding) * 65535).astype("uint16")
        row["changed_outside"] = int(np.sum((mask == 0) & np.any(out != baseline, axis=2)))
        if row["changed_outside"]:
            raise AssertionError("蒙版外像素发生改变")
        if job.encoding == "srgb" and job.raw.dtype == np.uint16:
            row["changed_after_export"] = int(
                np.sum((mask == 0) & np.any(decoded != job.raw, axis=2))
            )
            if row["changed_after_export"]:
                raise AssertionError("PNG 编码改变了蒙版外的像素")
        del baseline, mask
    row["seconds"] = round(time.perf_counter() - start, 2)
    row["stage"] = "score"
    jpeg(
        photo("out"),
        np.rint(
            cv2.resize(
                decoded,
                (round(740 * w / max(w, h)), round(740 * h / max(w, h))),
                interpolation=cv2.INTER_AREA,
            )
            / 257
        ).astype("u1"),
    )
    jpeg(photo("crop"), np.rint(decoded[region] / 257).astype("u1"))
    del decoded, png
    if row["case"] == "clean":
        if not pose:
            raise RuntimeError("原片无法定位，不能建立对照")
        clean.update(
            output=out,
            mask=cv2.resize(f.coverage, (w, h), interpolation=cv2.INTER_NEAREST),
            valid=cv2.resize(
                cv2.erode(f.valid.astype("u1"), np.ones((11, 11), "u1")),
                (w, h),
                interpolation=cv2.INTER_NEAREST,
            ),
            landmarks=landmarks(pose, f.scale),
            center=disc_center(pose, f.scale),
            radius=pose["radius_px"],
        )
    if row["case"] not in NEGATIVE:
        score(clean, f, pose, scene, out, row, photo("mask"))
    else:
        overlay = display(f.rgb)
        overlay[f.moon[0] > 0 if cfg.moon_only else f.valid] = (234, 86, 232)
        jpeg(photo("mask"), overlay)
    row["stage"] = "done"


def run(source, root, items, save_cases, seed, moon_only=False):
    src, base, profile = observation_source(source)
    del src
    clean = {}
    obs = Observation(base, (base.shape[1] / 2, base.shape[0] / 2), min(base.shape[:2]) / 2, seed)
    for kind in ["clean"] + items:
        for level in [0] if kind == "clean" else [1, 2]:
            name = f"{source.stem}-{kind}-{level}"
            record = root / "records" / f"{name}.json"
            row = dict(
                id=name,
                moon_only=moon_only,
                source=source.name,
                case=kind,
                level=level,
                title=CASES.get(kind, "原片对照"),
                group="negative"
                if kind in NEGATIVE
                else "altered"
                if kind in ALTERED
                else "clean"
                if not level
                else "moon",
                width=base.shape[1],
                height=base.shape[0],
                seed=seed,
            )
            try:
                row["stage"] = "simulate"
                scene = obs.generate(kind, level == 2)
                row["detail"] = scene.detail
                data = serialize(scene.image, profile) if level else source.read_bytes()
                if level and (save_cases == "all" or (save_cases == "heavy" and level == 2)):
                    (root / "tiff" / (name + ".tif")).write_bytes(data)
                run_one(data, scene, row, root, clean, obs.point(*scene.focus))
                del data, scene
            except ValueError as exc:
                if row["stage"] != "fit":
                    row["trace"] = traceback.format_exc()
                row["error"] = str(exc)
            except Exception as exc:
                row.update(error=str(exc), trace=traceback.format_exc())
            print(
                name,
                row["stage"],
                row.get("error", row.get("method")),
                row.get("registered"),
                row.get("recall"),
                row.get("ab95"),
                row.get("shift95"),
                flush=True,
            )
            record.write_text(
                json.dumps(row, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8"
            )
            if not level:
                if row["stage"] != "done":
                    raise RuntimeError("对照异常，检查输入和日志")
                obs = Observation(base, clean["center"], clean["radius"], seed)


def collect(root):
    rows = [
        json.loads(p.read_text(encoding="utf8")) for p in sorted((root / "records").glob("*.json"))
    ]
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with (root / "scores.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cases", choices=CASES, nargs="+", default=list(CASES))
    parser.add_argument("--keep", choices=["none", "heavy", "all"], default="none")
    parser.add_argument("--seed", type=int, default=21)
    parser.add_argument("--moon-only", action="store_true")
    args = parser.parse_args()
    for sub in ("tiff", "images", "records"):
        (args.out / sub).mkdir(parents=True, exist_ok=True)
    for i, path in enumerate(args.sources):
        run(
            path,
            args.out,
            args.cases,
            args.keep if i == 0 or args.keep == "all" else "none",
            args.seed,
            args.moon_only,
        )
    collect(args.out)


if __name__ == "__main__":
    main()
