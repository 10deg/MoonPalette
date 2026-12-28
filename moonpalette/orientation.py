"""Output geometry in image coordinates, with positive angles clockwise."""

import math
from dataclasses import replace

import cv2
import numpy as np

from .geometry import sky_roll

MODES = ("original", "north", "south", "zenith", "celestial")


def original(cfg):
    return replace(cfg, orientation="original", rotation=0, flip_x=False, flip_y=False)


def size(matrix, shape):
    return np.ceil(np.abs(matrix) @ shape[1::-1] - 1e-9).astype(int).tolist()


def plan(cfg, pose, shape):
    auto = roll = 0.0
    mirror = False
    warning = ""
    if cfg.orientation != "original":
        if not pose:
            warning = "无可靠月面定位，已跳过自动定向，仍应用手动旋转与镜像。"
        elif cfg.orientation in ("zenith", "celestial") and not cfg.when:
            warning = "缺少拍摄时间和地点，已跳过自动定向。"
        else:
            if cfg.orientation in ("zenith", "celestial"):
                roll = sky_roll(cfg.when, cfg.lat, cfg.lon, cfg.orientation, cfg.elevation)
            elif cfg.orientation == "south":
                roll = 180.0
            if roll is None:
                warning = "月心过于接近天顶或天底，方向不稳定，已跳过自动定向。"
            else:
                # The second column points south. Undo optical reflection first.
                basis = np.asarray(pose["transform"])[:, :2]
                mirror = bool(np.linalg.det(basis) < 0)
                x, y = basis[:, 1]
                auto = roll + math.degrees(math.atan2(-x if mirror else x, y))
                auto = (auto + 180) % 360 - 180
    angle = math.radians((auto + cfg.rotation) % 360)
    c, s = math.cos(angle), math.sin(angle)
    mat = np.array([[c, -s], [s, c]])
    if mirror:
        mat[:, 0] *= -1
    if cfg.flip_x:
        mat[0] *= -1
    if cfg.flip_y:
        mat[1] *= -1
    mat = np.round(mat, 14)
    return dict(
        auto_clockwise=auto,
        auto_mirror=mirror,
        sky_roll=roll,
        matrix=mat.tolist(),
        output_size=size(mat, shape),
        changed=not np.array_equal(mat, np.eye(2)),
        warning=warning,
    )


def apply(image, transform, *, labels=False):
    if not transform["changed"]:
        return image
    m = np.asarray(transform["matrix"])
    if np.array_equal(m, m.round()):
        if m[0, 0] == 0:
            image = image.swapaxes(0, 1)
        x, y = m.sum(axis=1).astype(int)
        return np.ascontiguousarray(image[::y, ::x])
    w, h = size(m, image.shape)
    offset = (np.array([w, h]) - 1 - m @ (np.array(image.shape[1::-1]) - 1)) / 2
    mask = image.dtype == np.bool_
    result = cv2.warpAffine(
        image.astype("uint8") if mask else image,
        np.column_stack((m, offset)),
        (w, h),
        flags=cv2.INTER_NEAREST if mask or labels else cv2.INTER_CUBIC,
    )
    if mask:
        return result.astype(image.dtype)
    if result.dtype.kind == "f":
        np.clip(result, 0, 1, out=result)
    return result
