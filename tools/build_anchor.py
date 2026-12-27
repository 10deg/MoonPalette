"""Prepare a compact, neutral-centred LROC template. Run from repo root as a module."""

import argparse
from pathlib import Path

import cv2
import numpy as np

from moonpalette.analysis import analyse, luminance
from moonpalette.matching import summary

from .simulate import render


def build(root, out, fine=None):
    rgb = render(root, 1152, 9)
    # Keep the reference mask independent of the default protection for camera images.
    frame = analyse(rgb, "linear", False, False, protect=False)
    rows = (np.arange(1152) + 0.5 - 576) / (0.477 * 1152)
    valid = frame.valid & (np.abs(rows[:, None]) < np.sin(np.deg2rad(68)))
    mid, width = summary(frame.samples[valid])
    colors = np.where(valid[..., None], frame.samples - mid, 0)
    small = cv2.resize(colors, (384, 384), interpolation=cv2.INTER_AREA)
    np.savez_compressed(
        out,
        gray=np.rint(luminance(rgb) * 255).astype("uint8"),
        valid=np.packbits(valid),
        chroma=np.rint(small * 10000).astype("int16"),
        peak=frame.peak,
    )
    print("Template centre and half-width", mid, width)
    if fine is not None:
        # Match the optional dense search grid, with real detail from the source
        # rasters. The colour model and projection stay on the original grid.
        gray = luminance(render(root, round(1152 * 1.8), 9))
        np.savez_compressed(fine, gray=np.rint(gray * 255).astype("uint8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kernels", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fine", type=Path, help="Additional grayscale atlas for tight crops")
    args = parser.parse_args()
    build(args.kernels, args.output, args.fine)
