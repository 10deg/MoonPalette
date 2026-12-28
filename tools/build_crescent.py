"""Limb strips in angle along the arc and angular distance from the limb."""

import argparse
import zlib
from pathlib import Path

import cv2
import numpy as np

from moonpalette.analysis import luminance


def build(root, dest):
    im = cv2.imread(str(root / "lroc_color_16bit_srgb_8k.tif"), -1)
    # Sample an oversampled strip on each side, also retaining longitude
    # beyond the mean limb where libration can expose normally hidden terrain.
    y, x = np.indices((1440, 576), dtype="f")
    t = np.deg2rad((y + 0.5) / 8 - 90)
    h = np.deg2rad((x + 0.5) / 8 - 14)
    lat = -np.arcsin(np.sin(t) * np.cos(h))
    lon = np.arctan2(np.cos(t) * np.cos(h), np.sin(h))
    data = []
    for sign in (-1, 1):
        pixels = cv2.remap(
            im,
            (0.5 + sign * lon / (2 * np.pi)) * im.shape[1] - 0.5,
            (0.5 - lat / np.pi) * im.shape[0] - 0.5,
            cv2.INTER_LINEAR,
        )
        y = luminance(((pixels[:, :, ::-1].astype("f") / 65535 + 0.055) / 1.055) ** 2.4)
        y = cv2.resize(y, (288, 720), interpolation=cv2.INTER_AREA)
        log = np.log(np.maximum(0.005, y))
        # Remove the broad appearance of maria while keeping crater-scale structure.
        v = cv2.GaussianBlur(log, (0, 0), 1.3) - cv2.GaussianBlur(log, (0, 0), 11)
        data.append(np.uint8(np.rint(np.clip(31.5 + v * 66, 0, 63))))
    dest.write_bytes(zlib.compress(np.stack(data).tobytes(), 9))
    print(dest, dest.stat().st_size)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    build(args.root, args.output)
