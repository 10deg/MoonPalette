"""Create compact monochrome terrain predictors from NASA CGI Moon Kit rasters."""

import argparse
from pathlib import Path

import cv2
import numpy as np
import tifffile

from moonpalette.analysis import luminance


def build(root, output):
    dem = tifffile.imread(root / "ldem_16.tif")
    assert dem.shape == (2880, 5760)
    rgb = cv2.imread(str(root / "lroc_color_16bit_srgb_4k.tif"), -1)
    assert rgb.shape == (2048, 4096, 3)
    gray = luminance(((rgb[:, :, ::-1].astype("f") / 65535 + 0.055) / 1.055) ** 2.4)

    def smooth(image, degrees):
        # 2 samples/degree, pixel centres at -179.75, -179.25, ...
        small = cv2.resize(image, (720, 360), interpolation=cv2.INTER_AREA)
        return cv2.GaussianBlur(small, (0, 0), degrees * 2)

    mean = smooth(dem, 0.9)
    rough = np.sqrt(np.maximum(0, smooth(dem**2, 0.9) - mean**2))
    data = np.stack([smooth(gray, 0.65), smooth(gray, 2.5), mean, rough], axis=2)
    # Central 200 degrees of longitude only. No colour planes are stored.
    np.savez_compressed(
        output, maps=np.rint(data[:, 160:560] * [4096, 4096, 500, 2000]).astype("i2")
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kernels", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    build(args.kernels, args.output)
