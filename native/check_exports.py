"""Verify files written by the native --formats test using independent decoders."""

import argparse
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
import tifffile
from PIL import Image, ImageCms, JpegImagePlugin


def check_srgb(profile):
    assert (
        "srgb" in ImageCms.getProfileDescription(ImageCms.getOpenProfile(BytesIO(profile))).lower()
    )


def check(base):
    def png(name):
        return cv2.imread(base + name + ".png", cv2.IMREAD_UNCHANGED)

    for bits in (8, 16):
        stem = base + str(bits)
        image = png(str(bits))
        assert image.dtype == np.dtype(f"uint{bits}") and image.shape[2] == 3
        with Image.open(stem + ".png") as p:
            assert p.info["srgb"] == 0
        with tifffile.TiffFile(stem + ".tif") as f:
            t = f.pages[0]
            check_srgb(t.tags[34675].value)
            assert t.bitspersample == bits and np.array_equal(t.asarray(), image[:, :, ::-1])
        mask = png(str(bits) + "-mask")
        assert mask.dtype == image.dtype and mask.shape == image.shape[:2]
        print(stem, image.shape, image.dtype, "PNG == TIFF, sRGB OK")
    for suffix in ("", "-mask"):
        high, low = png("16" + suffix), png("8" + suffix)
        assert np.array_equal((high.astype("u4") + 128) // 257, low)
    with Image.open(base + "8.jpg") as jpg:
        check_srgb(jpg.info["icc_profile"])
        assert jpg.mode == "RGB" and JpegImagePlugin.get_sampling(jpg) == 0
        delta = cv2.absdiff(np.asarray(jpg), png("8")[:, :, ::-1])
        print("JPEG 4:4:4, sRGB OK, mean absolute channel error vs 8-bit PNG", delta.mean())
        assert delta.mean() < 4
    print("8/16 bit conversion OK for images and masks")


def check_mono(prefix):
    """Use the same dark mare and sky as the full desktop regression."""
    source = cv2.imread("427238715190d3a9e38a1a1f52d0edaa.PNG", -1)
    mask = cv2.imread(prefix + "-mask.png", -1)
    output = cv2.imread(prefix + ".png", -1)
    assert source.dtype == output.dtype == mask.dtype == np.uint16
    assert not mask[:42].any() and (mask == 65535).any()
    assert np.array_equal(output[mask == 0], source[mask == 0])
    assert np.ptp(output[mask == 65535], axis=1).max() == 0
    matte = cv2.resize(mask, (841, 1440), interpolation=cv2.INTER_AREA)
    coverage = matte[800:990, 220:395].mean() / 65535
    assert coverage > 0.96
    print("Monochrome OK. Mean opacity in dark mare", coverage)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--mono", type=Path, help="Prefix of the 427... PNG regression output")
    args = parser.parse_args()
    check(str(args.prefix))
    if args.mono:
        check_mono(str(args.mono))
