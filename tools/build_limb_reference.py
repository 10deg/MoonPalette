"""Relative colour evidence from NASA SVS CGI Moon Kit (2025), never polar RGB."""

import argparse
from pathlib import Path

import cv2
import numpy as np

from moonpalette.files import linear


def build(root, output):
    src = cv2.imread(str(root / "lroc_color_16bit_srgb_8k.tif"), -1)
    if src is None or src.shape != (4096, 8192, 3) or src.dtype != np.uint16:
        raise ValueError("Expected the 2025 8K 16-bit sRGB map")
    # Discard even partial rows of the monochromatic polar fill before filtering.
    src[:456] = src[-456:] = 0
    small = cv2.resize(src, (1440, 720), interpolation=cv2.INTER_AREA)
    rgb = linear(small[:, :, ::-1], "srgb")
    c = np.log(np.maximum(rgb[:, :, ::2], 1e-5) / np.maximum(rgb[:, :, 1:2], 1e-5))
    mask = np.zeros(c.shape[:2], "f")
    mask[84:-84] = 1  # one extra degree of clearance

    def blur(degrees):
        def filtered(a):
            extended = cv2.copyMakeBorder(a, 0, 0, 52, 52, cv2.BORDER_WRAP)
            return cv2.GaussianBlur(extended, (0, 0), 4 * degrees)[:, 52:-52]

        return filtered(c * mask[..., None]) / np.maximum(filtered(mask), 1e-5)[..., None]

    base = blur(3)
    fine, broad = blur(0.6) - base, blur(1.3) - base
    # Require agreement across two scales. Keep the smaller projected length.
    direction = fine / np.maximum(np.linalg.norm(fine, axis=2, keepdims=True), 1e-6)
    amplitude = np.clip((direction * broad).sum(2), 0, np.linalg.norm(fine, axis=2))
    vector = direction * (mask * amplitude)[..., None]
    np.savez_compressed(output, delta=np.clip(np.rint(vector * 3000), -127, 127).astype("i1"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kernels", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.kernels, args.output)
