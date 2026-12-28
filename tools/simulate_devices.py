"""Deterministic camera and geometry stress set. Only the evaluator reads truth.npz."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from moonpalette.analysis import luminance

from .simulate import render

VIEWS = [(-6.7, 4.6), (1.7, -6.1), (5.3, 1.9)]
PHASES = [17, 68, 111, 136, 149, 158]
CAMERAS = ["astro", "tele", "phone"]
SIZE = 1000


def surface(grid):
    x, y = grid.T
    return np.degrees(np.arctan2(x, np.sqrt(np.maximum(0, 1 - x * x - y * y)))), np.degrees(
        np.arcsin(-y)
    )


def neutral(xy, wac, cgi):
    p = (xy * 0.477 + 0.5) * 384 - 0.5
    a = cv2.remap(cgi, p.astype("f"), None, cv2.INTER_LINEAR)
    b = cv2.remap(wac, p.astype("f"), None, cv2.INTER_LINEAR)
    # Intermediate relative-colour target with an extra signal outside both atlases.
    x, y = xy[:, :, 0], xy[:, :, 1]
    delta = np.stack([0.004 * np.sin(13 * x + 4 * y), 0.005 * np.cos(7 * y - 9 * x)], axis=-1)
    return 0.5 * (a + 2.314 * b) + delta


def capture(src, d, seed):
    rng = np.random.default_rng(seed)
    side = [1000, 800, 576][d]
    gain = np.float32([[1.08, 0.99, 0.89], [0.93, 1, 1.18], [1.15, 0.96, 0.83]][d])
    strength = [1.05, 1.35, 1.2][d]
    y, x = np.mgrid[-1 : 1 : complex(side), -1 : 1 : complex(side)].astype("f")
    a = cv2.resize(src, (side, side), interpolation=cv2.INTER_AREA)
    a = cv2.GaussianBlur(a, (0, 0), [0.45, 0.64, 0.8][d])
    if d:
        mat = np.float32([[0.92, 0.08, 0], [0.025, 0.955, 0.02], [0, 0.05, 0.95]])
        a = cv2.transform(a, mat)
    a *= gain * strength
    a *= 1 - [0.02, 0.12, 0.23][d] * (x * x + y * y)[:, :, None]
    a[:, :, 0] *= 1 + [0.002, 0.006, -0.01][d] * x
    a[:, :, 2] *= 1 + [0.003, -0.008, 0.013][d] * y
    for c in (0, 2):
        shift = [0.16, 0.48, 0.68][d] * (1 - c)
        a[:, :, c] = cv2.warpAffine(
            a[:, :, c],
            np.float32([[1, 0, shift], [0, 1, -shift * 0.43]]),
            (side, side),
            flags=cv2.INTER_CUBIC,
        )
    a = np.maximum(0, a)
    noise = np.sqrt(a / [130000, 56000, 23000][d] + [0.00008, 0.00025, 0.00055][d] ** 2)
    a += noise * rng.standard_normal(a.shape, dtype="f") + 0.0007
    if d == 2:
        a += 0.48 * (a - cv2.GaussianBlur(a, (0, 0), 1.1))
    # Rotation and parity are not disclosed to the detector.
    a = np.rot90(a, d)
    if d == 1:
        a = a[:, ::-1]
    a = np.clip(a, 0, 1)
    srgb = np.where(a <= 0.0031308, 12.92 * a, 1.055 * a ** (1 / 2.4) - 0.055)
    if d == 2:
        _, jpg = cv2.imencode(
            ".jpg", np.uint8(srgb[:, :, ::-1] * 255 + 0.5), [cv2.IMWRITE_JPEG_QUALITY, 92]
        )
        return cv2.imdecode(jpg, cv2.IMREAD_COLOR)
    return np.uint16(srgb[:, :, ::-1] * 65535 + 0.5)


def pixel(xy, d, side, roll=0):
    x, y = xy.T
    a = np.radians(roll)
    x, y = x * np.cos(a) + y * np.sin(a), -x * np.sin(a) + y * np.cos(a)
    p = [(x, y), (-y, -x), (-x, -y)][d]
    return np.stack(p, axis=1) * (0.477 * side) + (side - 1) / 2


def truth(out, wac, cgi):
    # Stay inside supported terrain, including the thin illuminated strip.
    grid = np.mgrid[-0.99:0.99:0.008, -0.99:0.99:0.008].reshape(2, -1).T
    grid = grid[np.sum(grid**2, axis=1) < 0.986**2]
    valid = np.load("build/wac/wac.npz")["valid"].astype("uint8")
    valid = cv2.erode(valid, np.ones((7, 7), np.uint8))
    q = np.rint((grid * 0.477 + 0.5) * 1152 - 0.5).astype(int)
    grid = grid[valid[q[:, 1], q[:, 0]] > 0]
    target = np.vstack(
        [neutral(part[:, None, :], wac, cgi)[:, 0] for part in np.array_split(grid, 3)]
    )
    np.savez_compressed(out / "truth.npz", grid=grid, target=target)


def negatives(out):
    # Same circular limb as positives, no lunar terrain.
    dest = out / "negatives"
    dest.mkdir(exist_ok=True)
    y, x = (np.indices((800, 800), dtype="f") - 399.5) / 381.6
    z = np.sqrt(np.maximum(0, 1 - x * x - y * y))
    rng = np.random.default_rng(12345)
    for angle in (136, 149, 158):
        a = np.radians(angle)
        mu = np.maximum(0, x * np.sin(a) + z * np.cos(a))
        arc = (z > 0) * mu / (mu + z + 0.003)
        for k in range(4):
            v = rng.standard_normal(z.shape, dtype="f")
            blur = cv2.GaussianBlur(v, (0, 0), [1, 3, 9, 16][k])
            texture = 1 + (0.0 if k == 0 else 0.13) * blur / blur.std()
            scene = (arc * texture)[:, :, None] * np.float32([0.85, 0.92, 1.0])
            frame = capture(scene.astype("f"), 1, angle + k)
            assert cv2.imwrite(str(dest / f"artificial_{angle}_{k}.tif"), frame)


def make(root, out, holdout=False):
    out.mkdir(exist_ok=True, parents=True)
    (out / "frames").mkdir(exist_ok=True)
    wac = np.load("build/wac/wac.npz")["chroma"].astype("f") * 0.0001
    cgi = np.load("moonpalette/data/lroc.npz")["chroma"].astype("f") * 0.0001
    truth(out, wac, cgi)
    negatives(out)
    y, x = (np.indices((SIZE, SIZE), dtype="f") + 0.5 - SIZE / 2) / (0.477 * SIZE)
    z = np.sqrt(np.maximum(0, 1 - x * x - y * y))
    records = {}
    views = [(-3.1, -5.2), (6.4, 3.7)] if holdout else VIEWS
    phases = [144, 153, 161] if holdout else PHASES
    for i, (lo, b) in enumerate(views):
        roll = [37, -63][i] if holdout else 0
        earth_l = np.arctan2(x, z * np.cos(np.radians(b)) + y * np.sin(np.radians(b))) + np.radians(
            lo
        )
        earth_b = np.arcsin(np.clip(z * np.sin(np.radians(b)) - y * np.cos(np.radians(b)), -1, 1))
        xy = np.stack([np.sin(earth_l) * np.cos(earth_b), -np.sin(earth_b)], axis=2)
        color = neutral(xy, wac, cgi)
        rel = np.exp(np.stack([color[:, :, 0], np.zeros_like(x), color[:, :, 1]], axis=2))
        rel /= luminance(rel)[:, :, None]
        for a in phases:
            for sign in (-1, 1):
                angle = sign * a
                level = luminance(render(root, SIZE, angle, lo, b))
                src = (level[:, :, None] * rel).astype("f")
                if roll:
                    mat = cv2.getRotationMatrix2D(((SIZE - 1) / 2,) * 2, roll, 1)
                    src = cv2.warpAffine(src, mat, (SIZE, SIZE))
                for d, cam in enumerate(CAMERAS):
                    key = f"{cam}_{i}_{angle}"
                    photo = capture(src, d, 9000 + i * 500 + angle + d * 2000)
                    assert cv2.imwrite(str(out / "frames" / (key + ".tif")), photo)
                    records[key] = dict(
                        angle=angle, view=i, device=d, side=len(photo), libration=[lo, b], roll=roll
                    )
            print(i, a, flush=True)
    (out / "cases.json").write_text(json.dumps(records, indent=2))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--holdout", action="store_true")
    a = p.parse_args()
    make(a.root, a.out, a.holdout)
