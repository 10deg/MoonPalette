"""Measure native chroma smoothing on downsampled and unsharp-masked observations."""

import argparse
import csv
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np

from moonpalette.analysis import ratios
from moonpalette.core import Processor
from moonpalette.desktop.document import DEFAULT
from moonpalette.files import linear, load


def fine_residual(job, cfg):
    """Mean absolute high-pass log-chroma on the central strip of valid terrain."""
    h, w = job.raw.shape[:2]
    y, end = max(0, h // 2 - 128), min(h, h // 2 + 128)
    rgb = job.render(cfg, rows=(y, end)).astype("f") / 65535
    valid = cv2.resize(job.source.valid.astype("u1"), (w, h), interpolation=cv2.INTER_NEAREST)
    valid = valid[y:end] & (np.min(rgb, axis=2) > 0.04) & (np.max(rgb, axis=2) < 0.98)
    interior = cv2.erode(valid, np.ones((13, 13), "u1")).astype(bool)
    if interior.sum() < 100:
        raise ValueError("中心条带的有效月面不足")
    chroma = ratios(rgb, 0)
    residual = chroma - cv2.GaussianBlur(chroma, (0, 0), 1.2)
    return float(np.mean(np.abs(residual[interior])))


def measure(source):
    rgb = linear(*load(source).resolve("auto"))
    h, w = rgb.shape[:2]
    for width in [n for n in (460, 850, 1520) if n < w] + [w]:
        base = cv2.resize(rgb, (width, round(h * width / w)), interpolation=cv2.INTER_AREA)
        baseline = Processor(base)
        cfg = baseline.prepare_auto(DEFAULT)
        original = baseline.report(cfg)
        sigma = original["chroma_sigma_px"]
        sharpened = np.clip(base + 2 * (base - cv2.GaussianBlur(base, (0, 0), 1.2)), 0, 1)
        job = Processor(sharpened)
        cfg = job.prepare_auto(DEFAULT)
        doc = job.report(cfg)
        fixed = fine_residual(job, replace(cfg, sigma=sigma, auto_sigma=False))
        adaptive = fine_residual(job, cfg)
        yield dict(
            source=source.name,
            width=width,
            diameter=round(original["smoothing"]["diameter_px"]),
            sigma=round(sigma, 3),
            sharpened_sigma=round(doc["chroma_sigma_px"], 3),
            fixed_residual=round(fixed, 7),
            adaptive_residual=round(adaptive, 7),
            reduction_pct=round(100 * (1 - adaptive / fixed), 1) if fixed else None,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = [row for path in args.sources for row in measure(path)]
    with args.out.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
