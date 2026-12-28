"""Deterministic perturbations of an actual lunar observation, in linear light.

These are visual stress fixtures, not physical atmosphere or sensor models.
Coordinates and lengths are relative to the clean disc radius, except where
the defect is tied to the pixel grid. No contaminated fit is used to place it.
"""

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

CASES = {
    "cumulus": "积云遮挡",
    "cirrus": "薄卷云",
    "ghost": "叠加重影",
    "aircraft": "飞机凌月",
    "station": "ISS 凌月",
    "gap": "拼接缺口",
    "buildings": "楼群遮挡",
    "branches": "草木遮挡",
    "mountain": "山峰遮挡",
    "checker": "去马赛克格子",
    "stripes": "去马赛克横纹",
    "horizon": "低空折射畸变",
    "multiple": "多个月亮",
    "eyepiece": "目镜色差与畸变",
    "shadow": "不规则中心暗斑",
    "phone": "手机目镜复合缺陷",
    "dusk": "低空、山峰与卷云",
    "empty": "纯黑与灰场",
    "stars": "无月星空",
    "no_moon": "无月云层与地景",
    "lamp": "圆灯与失焦光斑",
    "planet": "条纹行星",
    "imitation": "人造环形山圆盘",
    "clone": "复制亮坑与辐射纹",
    "erase": "抹除局部地貌",
    "swap": "调换两片地貌",
    "eclipse": "月偏食",
    "blood": "血月",
    "warm": "暖色满月对照",
}


@dataclass
class Scene:
    image: np.ndarray
    detail: str
    # Opacity and inverse warp are scoring data only. Never give them to the processor.
    opacity: Optional[np.ndarray] = None
    mapping: Optional[tuple] = None
    focus: tuple = (0.0, 0.0)


def smooth(x):
    t = np.clip(x, 0, 1)
    return t * t * (3 - 2 * t)


def remap(image, mapping, interpolation=cv2.INTER_LINEAR):
    if mapping is None:
        return image
    return cv2.remap(image, *mapping, interpolation, borderMode=cv2.BORDER_CONSTANT)


class Observation:
    def __init__(self, rgb, center, radius, seed=21):
        self.image = rgb
        self.h, self.w = rgb.shape[:2]
        self.cx, self.cy = map(float, center)
        self.r = float(radius)
        self.seed = seed
        self.x = (np.arange(self.w, dtype="f")[None, :] - self.cx) / self.r
        self.y = (np.arange(self.h, dtype="f")[:, None] - self.cy) / self.r

    def point(self, x, y):
        return round(self.cx + x * self.r), round(self.cy + y * self.r)

    def noise(self, rng, nx, ny, octaves=4):
        field = np.zeros((self.h, self.w), "f")
        for i in range(octaves):
            grid = rng.standard_normal((ny << i, nx << i), dtype="f")
            field += (0.53**i) * cv2.resize(grid, (self.w, self.h), interpolation=cv2.INTER_CUBIC)
        return field

    def cover(self, opacity, color, detail, focus, image=None, mapping=None):
        base = self.image if image is None else image
        mixed = base + opacity[..., None] * (np.asarray(color, "f") - base)
        return Scene(mixed, detail, opacity, mapping, focus)

    def cloud(self, rng, heavy, wisps=False, image=None):
        x, y = self.x, self.y
        source = self.image if image is None else image
        if wisps:
            # Long, sheared filaments with a broad translucent veil.
            u = x + 0.45 * y
            v = y - 0.32 * x + 0.08 * np.sin(x * 4 + y * 2)
            texture = self.noise(rng, 6, 60)
            streaks = cv2.remap(
                texture,
                (u + 2) * self.w / 4,
                (v + 2) * self.h / 4,
                cv2.INTER_LINEAR,
                borderMode=cv2.BORDER_REFLECT,
            )
            tau = (0.44 if heavy else 0.16) * smooth(0.47 + streaks * 0.25)
            tau *= 0.26 + 0.74 * np.cos(3.4 * v + 0.3) ** 2
            haze = np.float32([0.068, 0.077, 0.10])
            return Scene(
                source + tau[..., None] * (haze - source), f"丝状云幕，最高不透明度 {tau.max():.0%}"
            )
        texture = self.noise(rng, 9, 9, 6)
        edge = x + 0.44 * y + (0.06 if heavy else 0.55)
        d = edge - 0.19 * texture - 0.12 * np.cos(7 * y)
        opacity = (0.99 if heavy else 0.89) * smooth(0.52 - 3.6 * d)
        # Scatter adjacent lunar light back into the cloud edge.
        small = cv2.resize(source, (192, 192), interpolation=cv2.INTER_AREA)
        halo = cv2.resize(cv2.GaussianBlur(small, (0, 0), 10), (self.w, self.h))
        light = 0.018 + 0.009 * np.clip(texture + 1, 0, 3)
        cloud = light[..., None] * np.float32([1.04, 0.96, 0.88]) + halo * (
            0.48 - 0.32 * opacity[..., None]
        )
        return self.cover(
            opacity,
            cloud,
            f"团状云与散射光，最高不透明度 {opacity.max():.0%}",
            (-0.15 if heavy else -0.56, -0.18),
        )

    def transit(self, station, heavy):
        mask = np.zeros((self.h, self.w), "u1")
        center = (0.13, -0.16) if station else (-0.16, 0.15)
        span = (0.063 if heavy else 0.029) if station else (0.45 if heavy else 0.16)
        size = self.r * span
        a = np.deg2rad(-23 if station else 32)
        rotation = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])

        def shape(points):
            p = np.rint(self.point(*center) + size * np.asarray(points) @ rotation.T)
            cv2.fillPoly(mask, [p.astype("i")], 255, lineType=cv2.LINE_AA)

        def box(x, y, w, h):
            shape([(x - w, y - h), (x + w, y - h), (x + w, y + h), (x - w, y + h)])

        if station:
            box(0, 0, 0.5, 0.023)
            box(0, 0, 0.045, 0.20)
            box(0, 0.135, 0.12, 0.03)
            for sign in (-1, 1):
                for u in (0.33, 0.45):
                    box(sign * u, 0, 0.041, 0.275)
                box(0.17 * sign, 0, 0.032, 0.12)
        else:
            # Swept wings, fuselage, tailplane and two engine nacelles.
            half = [
                (0, -0.57),
                (0.028, -0.54),
                (0.041, -0.46),
                (0.041, -0.15),
                (0.49, 0.10),
                (0.50, 0.15),
                (0.04, 0.025),
                (0.029, 0.35),
                (0.17, 0.45),
                (0.17, 0.49),
                (0.02, 0.45),
                (0, 0.53),
            ]
            shape(half + [(-x, y) for x, y in reversed(half[1:-1])])
            for sign in (-1, 1):
                box(sign * 0.185, -0.053, 0.026, 0.074)
        alpha = cv2.GaussianBlur(mask.astype("f") / 255, (0, 0), 0.65 if station else 1.3)
        return self.cover(alpha, [0.0012, 0.0011, 0.0014], f"剪影跨度约 {size:.0f} px", center)

    def foreground(self, rng, kind, heavy, image=None, mapping=None):
        mask = np.zeros((self.h, self.w), "u1")
        y0 = 0.46 if heavy else 0.80

        def point(a, b):
            return self.point(a, b)

        if kind == "mountain":
            xx = self.x.ravel()
            ridge = y0 + 0.06 * np.cos(11 * xx) - 0.22 * np.exp(-(((xx + 0.26) / 0.23) ** 2))
            for k in range(5):
                n = 40 << k
                ridge += (
                    0.05
                    * 0.58**k
                    * np.interp(
                        np.arange(self.w), np.linspace(0, self.w, n), rng.standard_normal(n)
                    )
                )
            mask[:] = (self.y >= ridge[None, :]) * 255
            color = [0.002, 0.0025, 0.004]
            focus = (-0.25, y0 - 0.18)
        elif kind == "buildings":
            x = -1.4
            while x < 1.4:
                w = rng.uniform(0.09, 0.25)
                top = y0 + rng.uniform(-0.23, 0.18)
                cv2.rectangle(mask, point(x, top), point(x + w, 1.6), 255, -1)
                cv2.rectangle(
                    mask, point(x + w * 0.2, top - 0.037), point(x + w * 0.8, top), 255, -1
                )
                cv2.line(
                    mask,
                    point(x + w / 2, top - 0.13),
                    point(x + w / 2, top),
                    255,
                    max(1, round(self.r / 430)),
                )
                x += w + 0.012
            color = [0.003, 0.0027, 0.0035]
            focus = (0.15, y0)
        elif kind == "branches":

            def twig(x, y, length, angle, depth):
                end = (x + np.sin(angle) * length, y - np.cos(angle) * length)
                cv2.line(
                    mask,
                    point(x, y),
                    point(*end),
                    255,
                    max(1, round(self.r * length * 0.12)),
                    lineType=cv2.LINE_AA,
                )
                if depth:
                    for sign in (-1, 1):
                        twig(
                            *end,
                            length * rng.uniform(0.59, 0.81),
                            angle + sign * rng.uniform(0.17, 0.78),
                            depth - 1,
                        )
                else:
                    cv2.ellipse(
                        mask,
                        point(*end),
                        (max(1, round(self.r * 0.016)), max(1, round(self.r * 0.005))),
                        np.degrees(angle) - 90,
                        0,
                        360,
                        255,
                        -1,
                    )

            for x in (-0.86, -0.57, -0.03, 0.45, 0.74):
                twig(x, 1.11, 0.35 if heavy else 0.22, rng.uniform(-0.35, 0.35), 7)
            for _ in range(150):
                x = rng.uniform(-1, 1)
                cv2.line(
                    mask,
                    point(x, 1.1),
                    point(x + rng.normal(0, 0.06), rng.uniform(y0, 1)),
                    255,
                    max(1, round(self.r * 0.003)),
                )
            color = [0.001, 0.002, 0.0013]
            focus = (0, 0.33 if heavy else 0.64)
        else:
            raise ValueError(kind)
        alpha = cv2.GaussianBlur(mask.astype("f") / 255, (0, 0), 1.7)
        return self.cover(
            alpha, color, f"前景基线位于月心下方 {y0:.0%} 半径", focus, image, mapping
        )

    def distort(self, horizon, heavy):
        x, y = self.x, self.y
        if horizon:
            compression = 0.12 if heavy else 0.035
            u = x + compression * 0.029 * np.sin(y * 81)
            v = (y + compression * 0.13 * y * y) / (1 - compression) + compression * 0.055 * np.sin(
                21 * x + 3 * y
            )
            dx = 0
            dy = 4.8 if heavy else 1.5
            detail = f"纵向压缩 {compression:.1%}，红蓝垂直分离 {2 * dy:g} px，叠加波纹"
        else:
            k = 0.075 if heavy else 0.023
            factor = 1 + k * ((x - 0.15) ** 2 + (y + 0.09) ** 2)
            u = (x - 0.15) * factor + 0.15
            v = (y + 0.09) * factor - 0.09
            sep = 7.5 if heavy else 2.0
            dx = sep * (x - 0.15)
            dy = sep * (y + 0.09)
            detail = f"偏心径向畸变系数 {k}，半径处红蓝分离 {2 * sep:g} px"
        mx, my = u * self.r + self.cx, v * self.r + self.cy
        out = np.empty_like(self.image)
        for i, sign in enumerate((-1, 0, 1)):
            out[..., i] = remap(self.image[..., i], (mx + dx * sign, my + dy * sign))
        return Scene(out, detail, mapping=(mx, my), focus=(0.73, -0.34))

    def negative(self, rng, kind, heavy):
        # Preserve the original framing. Estimate the empty sky level from
        # the corners, but do not include a single lunar feature.
        x, y = self.x, self.y
        floor = np.median(self.image[:32, :32], axis=(0, 1))
        sky = np.full_like(self.image, floor)
        if kind == "empty":
            sky.fill(0.12 if heavy else 0.0)
            return Scene(sky, "均匀灰场" if heavy else "全黑空帧")
        if kind == "stars":
            n = 2900 if heavy else 260
            for _ in range(n):
                center = (int(rng.integers(self.w)), int(rng.integers(self.h)))
                color = rng.uniform(0.7, 1, 3) * rng.uniform(0.1, 0.9)
                cv2.circle(sky, center, int(rng.integers(1, 4)), color.tolist(), -1)
            return Scene(cv2.GaussianBlur(sky, (0, 0), 1.45), f"仅 {n} 颗模拟星点，无月盘")
        if kind == "no_moon":
            sky += np.maximum(0, 0.032 + 0.011 * self.noise(rng, 7, 6))[..., None] * np.float32(
                [0.74, 0.84, 1]
            )
            result = self.foreground(rng, "buildings" if heavy else "mountain", True, sky)
            result.detail = "云层下的楼群" if heavy else "云层与山峰"
            return result
        r = np.hypot(x, y) / (0.91 if heavy else 0.59)
        if kind == "lamp":
            bulb = (0.27 + 0.05 * np.maximum(0, 1 - r * r)) * smooth(
                (1 - r) / (0.2 if heavy else 0.006)
            )
            halo = 0.022 * np.exp(-5 * abs(r - 1))
            sky += (bulb + halo)[..., None] * np.float32([1.0, 0.86, 0.59])
            return Scene(sky, "失焦光斑与泛光" if heavy else "圆形暖光灯与泛光")
        z = np.sqrt(np.maximum(0, 1 - r * r))
        if kind == "planet":
            lat = y + 0.025 * np.sin(x * 8) + 0.035 * z
            a = lat * (43 if heavy else 22)
            band = 0.4 * np.cos(a) + 0.2 * np.cos(a * 2.3) + 0.16 * self.noise(rng, 9, 75)
            surface = (0.1 + 0.11 * z) * (1 + band * 0.35)
            color = np.float32([1.05, 0.96, 0.83]) + band[..., None] * np.float32([0.09, 0, -0.12])
            sky += (surface * smooth((1 - r) * 200))[..., None] * color
            return Scene(sky, "无月面地标，弯曲云带与球面明暗")
        # A fabricated pockmarked surface; no reference or source tiles.
        texture = self.noise(rng, 9, 8, 6)
        albedo = 0.18 + 0.021 * texture + 0.038 * np.tanh(self.noise(rng, 5, 5))
        n = 1400 if heavy else 230
        relief = np.zeros_like(r)
        for _ in range(n):
            cx, cy = rng.uniform(-0.86, 0.86, 2)
            radius = max(2, int(self.r * 0.003 * rng.pareto(1.4)))
            radius = min(radius, round(self.r * 0.07))
            center = self.point(cx, cy)
            cv2.circle(relief, center, radius, -0.045, -1)
            cv2.ellipse(relief, center, (radius, radius), 0, 75, 230, 0.064, max(1, radius // 5))
        albedo += cv2.GaussianBlur(relief, (0, 0), 1.25)
        color = np.float32([1.01, 1, 0.99]) + np.tanh(texture[..., None]) * np.float32(
            [0.011, 0, -0.014]
        )
        sky += (np.maximum(albedo, 0.01) * (0.7 + 0.3 * z) * smooth((1 - r) * 200))[
            ..., None
        ] * color
        return Scene(sky, f"随机地形与 {n} 次模拟撞击，未使用真实月面纹理")

    def modify(self, kind, heavy):
        # The same conspicuous ray crater, selected by hand in each orientation.
        origin = (-0.138, -0.595) if self.w / self.h < 1.1 else (-0.576, 0.538)
        target = (0.28, 0.16)
        radius = 0.19 if heavy else 0.064
        changed = np.zeros((self.h, self.w), "f")
        out = self.image.copy()

        def patch(center, src=None):
            px, py = self.point(*center)
            d = round(radius * self.r)
            dst = np.s_[py - d : py + d + 1, px - d : px + d + 1]
            if src is not None:
                sx, sy = self.point(*src)
                replacement = self.image[sy - d : sy + d + 1, sx - d : sx + d + 1]
            else:
                # Suppress resolved crater structure but retain broad illumination.
                tile = self.image[dst]
                replacement = cv2.resize(
                    cv2.resize(tile, (5, 5), interpolation=cv2.INTER_AREA),
                    tile.shape[1::-1],
                    interpolation=cv2.INTER_CUBIC,
                )
            v = np.arange(-d, d + 1, dtype="f") / d
            alpha = smooth((1 - np.hypot(v[:, None], v[None, :])) / 0.25)
            changed[dst] = alpha
            out[dst] += alpha[..., None] * (replacement - self.image[dst])

        if kind in ("clone", "swap"):
            patch(target, origin)
        if kind in ("erase", "swap"):
            patch(origin, target if kind == "swap" else None)
        return Scene(
            out,
            f"手选亮坑，羽化半径 {radius * self.r:.0f} px"
            + ("，双向置换" if kind == "swap" else ""),
            changed,
            focus=origin if kind == "erase" else target,
        )

    def generate(self, kind, heavy):
        # Reset on every call so the same case is independent of run order.
        rng = np.random.default_rng(self.seed)
        x, y = self.x, self.y
        if kind in ("empty", "stars", "no_moon", "lamp", "planet", "imitation"):
            return self.negative(rng, kind, heavy)
        if kind in ("clone", "erase", "swap"):
            return self.modify(kind, heavy)
        if kind == "clean":
            return Scene(self.image, "未经扰动的实拍原片")
        if kind in ("cumulus", "cirrus"):
            return self.cloud(rng, heavy, kind == "cirrus")
        if kind == "warm":
            gains = [1.85, 1, 0.55] if heavy else [1.35, 1, 0.76]
            return Scene(self.image * np.float32(gains), "整盘均匀暖色，无地影")
        if kind == "eclipse":
            d = np.hypot(x + (2.12 if heavy else 2.83), y - 0.27)
            light = smooth((d - 2.23) / 0.33)
            faint = np.float32([0.078, 0.032, 0.018]) if heavy else np.float32([0.065] * 3)
            return Scene(
                self.image * (faint + (1 - faint) * light[..., None]),
                "弧形地影与渐变半影，保留暗面纹理",
                focus=(0.2 if heavy else -0.48, 0),
            )
        if kind == "blood":
            strength = smooth(0.48 + 0.39 * x - 0.19 * y)
            tint = np.float32([0.18, 0.043, 0.019] if heavy else [0.45, 0.143, 0.056])
            gains = tint * (0.3 + strength[..., None] * 1.5)
            gains[..., 1:] *= 0.67 + 0.60 * strength[..., None]
            return Scene(self.image * gains, "红铜色本影，叠加不均匀照明与色温梯度")
        if kind == "ghost":
            dx, dy, weight = (32, -16, 0.32) if heavy else (6, -3, 0.16)
            ghost = cv2.warpAffine(
                self.image, np.float32([[1, 0, dx], [0, 1, dy]]), (self.w, self.h)
            )
            return Scene(
                cv2.addWeighted(self.image, 1 - weight, ghost, weight, 0),
                f"副像偏移 ({dx}, {dy}) px，权重 {weight:.0%}",
                focus=(0.9, 0.0),
            )
        if kind in ("aircraft", "station"):
            return self.transit(kind == "station", heavy)
        if kind == "gap":
            width = 0.055 if heavy else 0.009
            gap = (abs(x + 0.16) < width) & (abs(y) < (1.2 if heavy else 0.49))
            gap |= (abs(y - 0.2) < width) & (x > -0.16) & (x < 0.53)
            return self.cover(
                gap.astype("f"),
                0,
                f"黑缝宽约 {2 * width * self.r:.0f} px，" + ("贯穿月盘" if heavy else "位于盘内"),
                (-0.16, 0.2),
            )
        if kind in ("buildings", "branches", "mountain"):
            return self.foreground(rng, kind, heavy)
        if kind in ("checker", "stripes"):
            strength = 0.17 if heavy else 0.048
            rows = (np.arange(self.h, dtype="f")[:, None] % 2) * 2 - 1
            cols = (np.arange(self.w, dtype="f")[None, :] % 2) * 2 - 1
            if kind == "checker":
                pattern = rows * cols
                detail = "2×2 周期棋盘格"
            else:
                pattern = 0.72 * rows + 0.28 * np.sin(
                    np.arange(self.h, dtype="f")[:, None] * np.pi / 6
                )
                detail = "隔行增益与 12 行低频带"
            value = self.image * (1 + strength * pattern[..., None] * np.float32([1, -0.73, 0.87]))
            return Scene(value, f"{detail}，最大通道增益偏差 {strength:.1%}")
        if kind in ("horizon", "eyepiece"):
            return self.distort(kind == "horizon", heavy)
        if kind == "multiple":
            discs = (
                [(0.305, 0.37, 0.50), (0.766, 0.37, 0.39), (0.56, 0.795, 0.33)]
                if heavy
                else [(0.32, 0.5, 0.625), (0.813, 0.52, 0.33)]
            )
            mx = np.full((self.h, self.w), -1, "f")
            my = np.full_like(mx, -1)
            for x0, y0, s in discs:
                u = (np.arange(self.w, dtype="f")[None, :] - self.w * x0) / s
                v = (np.arange(self.h, dtype="f")[:, None] - self.h * y0) / s
                select = u * u + v * v < (1.016 * self.r) ** 2
                np.copyto(mx, u + self.cx, where=select)
                np.copyto(my, v + self.cy, where=select)
            return Scene(
                remap(self.image, (mx, my)),
                f"{len(discs)} 个分离月盘，同源、不同尺度",
                mapping=(mx, my),
                focus=(
                    (discs[1][0] * self.w - self.cx) / self.r,
                    (discs[1][1] * self.h - self.cy) / self.r,
                ),
            )
        if kind in ("shadow", "phone"):
            base = self.distort(False, heavy) if kind == "phone" else Scene(self.image, "")
            r = np.sqrt(((x - 0.065) * 0.93) ** 2 + ((y + 0.08) * 1.11) ** 2)
            shape = r + 0.041 * self.noise(rng, 6, 6)
            opacity = (0.994 if heavy else 0.62) * smooth((0.48 - shape) / 0.26)
            detail = (
                "偏心色差与畸变，" if kind == "phone" else ""
            ) + f"中心消光最高 {opacity.max():.1%}"
            return self.cover(opacity, 0, detail, (0.08, 0.13), base.image, base.mapping)
        if kind == "dusk":
            base = self.distort(True, heavy)
            cloud = self.cloud(rng, heavy, True, base.image)
            scene = self.foreground(rng, "mountain", heavy, cloud.image, base.mapping)
            scene.detail = base.detail + "，叠加山峰与丝状云幕"
            return scene
        raise ValueError(kind)
