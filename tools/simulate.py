"""Produce a reproducible camera test fixture from NASA SVS CGI Moon Kit rasters."""

import argparse
from pathlib import Path

import cv2
import numpy as np
import tifffile


def render(root, size=1536, phase=22, lon=0, lat=0):
    # Orthographic rays in observer coordinates (east, north, observer).
    y, x = np.mgrid[:size, :size].astype("f")
    x = (x + 0.5 - size / 2) / (0.477 * size)
    y = (size / 2 - 0.5 - y) / (0.477 * size)
    z = np.sqrt(np.maximum(0, 1 - x * x - y * y))
    p, center_lon, b = np.deg2rad([phase, lon, lat]).astype("f")
    u = 0.5 + (np.arctan2(x, z * np.cos(b) - y * np.sin(b)) + center_lon) / (2 * np.pi)
    v = 0.5 - np.arcsin(np.clip(y * np.cos(b) + z * np.sin(b), -1, 1)) / np.pi

    def project(src, du=0, dv=0):
        return cv2.remap(
            src,
            u * src.shape[1] - 0.5 + du,
            v * src.shape[0] - 0.5 + dv,
            cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )

    albedo = cv2.imread(str(root / "lroc_color_16bit_srgb_8k.tif"), -1)
    rgb = project(albedo)[:, :, ::-1].astype("f") / 65535
    rgb = ((rgb + 0.055) / 1.055) ** 2.4
    dem = tifffile.memmap(root / "ldem_64.tif", mode="r")
    dx = (project(dem, 1) - project(dem, -1)) / (2 * 1737.4 * 2 * np.pi / dem.shape[1])
    dy = (project(dem, 0, -1) - project(dem, 0, 1)) / (2 * 1737.4 * np.pi / dem.shape[0])
    longitude = (u - 0.5) * 2 * np.pi
    latitude = (0.5 - v) * np.pi
    dx /= np.maximum(0.14, np.cos(latitude))

    def dot(angle):
        # Observer at angle 0, sunlight from the right for positive phase.
        direction = longitude - center_lon
        sx, sy, sz = np.sin(angle), np.cos(angle) * np.sin(b), np.cos(angle) * np.cos(b)
        c = sx * np.sin(direction) + sz * np.cos(direction)
        east = sx * np.cos(direction) - sz * np.sin(direction)
        north = sy * np.cos(latitude) - c * np.sin(latitude)
        return c * np.cos(latitude) + sy * np.sin(latitude) - dx * east - dy * north

    mu = np.maximum(dot(0), 0)
    sun = np.maximum(dot(p), 0)
    light = 2 * sun / (sun + mu + 0.004)
    light *= np.clip((x * np.sin(p) + z * np.cos(p)) * 10, 0, 1)
    light *= (0.64 + 0.36 * z) * (z > 0)
    rgb *= light[..., None]
    return np.clip(rgb, 0, 1)


def camera(rgb):
    rng = np.random.default_rng(82)
    signal = rgb * np.array([1.13, 0.97, 0.77], dtype="f")
    signal += 0.0006 * rng.standard_normal(signal.shape, dtype="f") + np.array(
        [0.001, 0.0015, 0.002]
    )
    for ch, shift in [(0, (0.52, -0.21)), (2, (-0.44, 0.32))]:
        signal[..., ch] = cv2.warpAffine(
            signal[..., ch],
            np.float32([[1, 0, shift[0]], [0, 1, shift[1]]]),
            signal.shape[1::-1],
            flags=cv2.INTER_CUBIC,
        )
    return np.clip(signal, 0, 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kernels", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    test = camera(render(args.kernels))
    cv2.imwrite(str(args.output), np.round(test[..., ::-1] * 65535).astype("uint16"))
