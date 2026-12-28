"""Measure high-frequency variations along the demo's outer rim at matched scales."""

import argparse
from pathlib import Path

import cv2
import numpy as np


def measure(root, name):
    data = cv2.imread(str(root / (name + ".png")), cv2.IMREAD_GRAYSCALE)
    if data is None:
        raise FileNotFoundError(root / (name + ".png"))
    h, w = data.shape
    assert (w, h) in ((1024, 993), (768, 744), (512, 496), (640, 620), (896, 869))
    # Sample the same radial band in each build, one pixel between adjacent rays.
    # Real surface relief contributes to this statistic. Compare only like inputs.
    scale = w / 1024
    theta = np.linspace(0, 2 * np.pi, round(2 * np.pi * 478 * scale), endpoint=False)
    radius = np.arange(478 * scale - 7, 478 * scale + 6, .5)[:, None]
    x = (516.5 * scale - .5 + radius * np.cos(theta)).astype("f")
    y = (497 * h / 993 - .5 + radius * np.sin(theta)).astype("f")
    band = cv2.remap(data.astype("f"), x, y, cv2.INTER_LINEAR)
    rough = abs(np.roll(band, 1, 1) + np.roll(band, -1, 1) - 2 * band)
    return w, np.sqrt(np.mean(rough**2))


def check(before, after):
    from native.check_limb import load

    mask = load(after, "mask")
    assert len(np.unique(mask)) > 256
    image = load(after, "adaptive-negative_black")
    for view in ("preview", "detail"):
        frame = load(after, view)[:, :, :3]
        h, w = frame.shape[:2]
        delta = cv2.absdiff(frame, image[:h, :w]).max()
        print(after, view, "max difference", delta)
        assert delta <= 1
    for name in ("adaptive-negative", "adaptive-negative_black", "black-sky"):
        w, old = measure(before, name)
        new_w, new = measure(after, name)
        assert w == new_w
        print(f"{w} {name} rim RMS {old:.2f} -> {new:.2f} ({new / old - 1:.1%})")
        assert new < old


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    check(args.before, args.after)
