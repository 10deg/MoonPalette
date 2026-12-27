"""Optional creative adjustments to finished, linear RGB. No calibration state."""

import colorsys
import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .analysis import luminance
from .files import linear, srgb

IDENTITY = ((100, 0, 0), (0, 100, 0), (0, 0, 100))
LINE = ((0, 0), (255, 255))
CURVES = (LINE,) * 4
LEVELS = (0, 1, 255)
REGIONS = (0, 0, 0, 0)
WHEELS = ((0, 0, 0),) * 3
HUES = (0, 30, 60, 120, 180, 240, 280, 325)
HSL = ((0, 0, 0),) * len(HUES)
BALANCE = ((0, 0, 0),) * 4


def checked(v, lo, hi):
    if type(v) not in (int, float) or not lo <= v <= hi or not math.isfinite(v):
        raise ValueError(f"后期参数应在 {lo} 到 {hi} 之间")
    return v


def group(value, lo, hi):
    if not isinstance(value, (list, tuple)) or not lo <= len(value) <= hi:
        raise ValueError("请检查调色参数和曲线控制点的数量")
    return value


@dataclass(frozen=True)
class Grade:
    # Rows describe output channels. Signed percentages, never silently normalized.
    mixer: tuple = IDENTITY
    brightness: float = 0
    contrast: float = 0
    shadows: float = 0
    highlights: float = 0
    curves: tuple = CURVES  # display-encoded Y, then independent R, G, B
    whites: float = 0
    blacks: float = 0
    levels: tuple = LEVELS  # input black, midtone gamma, input white
    regions: tuple = REGIONS  # highlights, lights, darks, shadows

    # HSL bands, then shadow / midtone / highlight wheels and colour balance.
    hsl: tuple = HSL
    wheels: tuple = WHEELS
    blending: float = 50
    pivot: float = 0
    balance: tuple = BALANCE  # master, shadows, midtones, highlights
    preserve_luma: bool = True

    def __post_init__(self):
        for name, count in (("hsl", len(HUES)), ("wheels", 3), ("balance", 4)):
            rows = group(getattr(self, name), count, count)
            limits = ((0, 360), (0, 100), (-100, 100)) if name == "wheels" else ((-100, 100),) * 3
            object.__setattr__(
                self,
                name,
                tuple(
                    tuple(checked(v, *limit) for v, limit in zip(group(row, 3, 3), limits))
                    for row in rows
                ),
            )
        checked(self.blending, 0, 100)
        checked(self.pivot, -100, 100)
        if type(self.preserve_luma) is not bool:
            raise ValueError("保持明度必须为开关值")
        for v in (
            self.brightness,
            self.contrast,
            self.shadows,
            self.highlights,
            self.whites,
            self.blacks,
        ):
            checked(v, -100, 100)
        lo, gamma, hi = group(self.levels, 3, 3)
        checked(lo, 0, 254)
        checked(gamma, 0.1, 3)
        checked(hi, lo + 1, 255)
        object.__setattr__(self, "levels", (lo, gamma, hi))
        regions = tuple(checked(v, -100, 100) for v in group(self.regions, 4, 4))
        object.__setattr__(self, "regions", regions)
        matrix = tuple(
            tuple(checked(v, -200, 200) for v in group(row, 3, 3))
            for row in group(self.mixer, 3, 3)
        )
        curves = []
        for line in group(self.curves, 4, 4):
            points = tuple(
                tuple(checked(v, 0, 255) for v in group(p, 2, 2)) for p in group(line, 2, 16)
            )
            if (
                points[0][0] != 0
                or points[-1][0] != 255
                or any(b[0] - a[0] < 1 for a, b in zip(points, points[1:]))
            ):
                raise ValueError("曲线输入需从 0 递增到 255，相邻点间隔至少 1")
            curves.append(points)
        object.__setattr__(self, "mixer", matrix)
        object.__setattr__(self, "curves", tuple(curves))

    @classmethod
    def parse(cls, data):
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict) or not data.keys() <= cls.__dataclass_fields__.keys():
            raise ValueError("无效的后期预设")
        return cls(**data)

    @classmethod
    def load(cls, path):
        """Read only the creative grade. Use Settings.from_preset for the complete look."""
        return cls.read_preset(path)[0]

    @classmethod
    def read_preset(cls, path):
        if path is None:
            return cls(), {}
        with Path(path).open("rb") as fp:
            raw = fp.read(65537)
        if len(raw) > 65536:
            raise ValueError("后期预设不能超过 64 KiB")
        data = json.loads(raw.decode("utf-8-sig"))
        appearance = {}
        if isinstance(data, dict) and data.get("format") == "MoonPalette-grade-1":
            if "appearance" in data:
                appearance = data["appearance"]
                common = {"palette", "invert", "order", "saturation"}
                auto = {"stretch", "strength", "sigma", "auto_sigma", "defringe", "limb_mode"}
                if not isinstance(appearance, dict) or set(appearance) not in (
                    common,
                    common | auto,
                ):
                    raise ValueError("无效的后期预设字段")
            data = data.get("grade")
        return cls.parse(data), appearance


def curve(x, points):
    """Piecewise cubic Hermite with harmonic slopes and flat local extrema."""
    if points == LINE:
        return x
    knots, values = np.asarray(points, dtype=float).T / 255
    slopes = np.diff(values) / np.diff(knots)
    tangents = np.zeros(len(knots))
    tangents[0], tangents[-1] = slopes[0], slopes[-1]
    for i, (a, b) in enumerate(zip(slopes, slopes[1:]), 1):
        if a * b > 0:
            tangents[i] = 2 * a * b / (a + b)
    idx = np.clip(np.searchsorted(knots, x, side="right") - 1, 0, len(slopes) - 1)
    span = knots[idx + 1] - knots[idx]
    t = np.clip((x - knots[idx]) / span, 0, 1)
    return (
        values[idx]
        + (values[idx + 1] - values[idx]) * t * t * (3 - 2 * t)
        + span * t * (1 - t) * ((1 - t) * tangents[idx] - t * tangents[idx + 1])
    )


def regional_curve(regions):
    """Keep neighbouring knots ordered even at opposite slider extremes."""
    knots = tuple((x, x + v * 0.28) for x, v in zip((32, 96, 159, 223), reversed(regions)))
    return ((0, 0), *knots, (255, 255))


@lru_cache(maxsize=24)
def table(
    points,
    brightness=0,
    contrast=0,
    shadows=0,
    highlights=0,
    whites=0,
    blacks=0,
    levels=LEVELS,
    regions=REGIONS,
):
    # Compose all luminance adjustments into one cached 16-bit lookup table.
    x = srgb(np.linspace(0, 1, 65536, dtype="d"))
    if levels != LEVELS:
        lo, gamma, hi = levels
        x = np.clip((255 * x - lo) / (hi - lo), 0, 1) ** (1 / gamma)
    x += brightness / 105 * x * (1 - x)
    x += contrast / 110 * x * (1 - x) * (2 * x - 1)
    split = x * x * (3 - 2 * x)
    x += (shadows * (1 - split) + highlights * split) / 130 * x * (1 - x)
    if whites or blacks:
        x = np.clip(x + 0.0016 * (blacks * (1 - x) ** 4 + whites * x**4), 0, 1)
    if regions != REGIONS:
        x = curve(x, regional_curve(regions))
    return linear(np.clip(curve(x, points), 0, 1).astype("f"), "srgb")


def lookup(x, lut):
    # Interpolate between 16-bit levels, including near-black linear values.
    scaled = np.clip(x * 65535, 0, 65535)
    low = np.minimum(scaled.astype("i"), 65534)
    return lut[low] + (lut[low + 1] - lut[low]) * (scaled - low.astype("f"))


@lru_cache(maxsize=32)
def _hue_lut(hsl):
    # Interpolate through red at both ends of the hue circle. The support
    # of each band stops at the neighbouring colour, with a smooth boundary.
    hue = np.arange(3601, dtype="f") / 10
    knots = np.float32((*HUES, 360))
    idx = np.clip(knots.searchsorted(hue, side="right") - 1, 0, len(HUES) - 1)
    t = (hue - knots[idx]) / (knots[idx + 1] - knots[idx])
    weight = (t * t * (3 - 2 * t))[:, None]
    values = np.float32((*hsl, hsl[0])) / 100
    return values[idx] * (1 - weight) + values[idx + 1] * weight


def _selective_color(display, hsl):
    # OpenCV's float HLS uses degrees, with L and S on [0, 1].
    h, light, sat = cv2.split(cv2.cvtColor(display, cv2.COLOR_RGB2HLS))
    dh, ds, dl = cv2.split(_hue_lut(hsl)[np.rint(h * 10).astype("i").clip(0, 3600)])
    # Avoid staining the sky or changing grey crater walls on a hue adjustment.
    mask = np.minimum(sat * 8, 1)
    h += dh * 30
    h[h < 0] += 360
    h[h >= 360] -= 360
    light += dl * mask * 1.4 * light * (1 - light)
    sat = np.clip(sat * (1 + ds), 0, 1)
    return cv2.cvtColor(cv2.merge((h, light, sat)), cv2.COLOR_HLS2RGB)


@lru_cache(maxsize=32)
def _tint_lut(wheels, blending, pivot, balance, preserve_luma):
    # Work in display lightness. Evaluate all masks once per slider position.
    y = np.linspace(0, 1, 16385, dtype="f")
    luma = np.float32([0.2126, 0.7152, 0.0722])

    def weights(x, spread):
        d = (x[:, None] - np.float32([0.12, 0.5, 0.88])) / spread
        w = np.exp(-0.5 * d * d)
        return w / w.sum(axis=1, keepdims=True)

    tint = np.array([colorsys.hsv_to_rgb(h / 360, s / 100, 1) for h, s, _ in wheels], dtype="f")
    tint -= (np.einsum("ij,j->i", tint, luma))[:, None]
    tint += np.float32([v for _, _, v in wheels])[:, None] / 100
    # Positive pivot extends highlight toning into the midtones.
    x = y + pivot / 100 * y * (1 - y)
    delta = np.einsum("ij,jk->ik", weights(x, 0.105 + blending * 0.0019), tint) * 0.25
    axes = np.float32(balance) / 100
    correction = axes[0] + np.einsum("ij,jk->ik", weights(y, 0.19), axes[1:])
    if preserve_luma:
        correction -= (np.einsum("ij,j->i", correction, luma))[:, None]
    return (delta + 0.24 * correction) * (4 * y * (1 - y))[:, None]


def _color_grade(rgb, grade):
    tint = grade.balance != BALANCE or any(s or v for _, s, v in grade.wheels)
    if grade.hsl == HSL and not tint:
        return rgb
    display = srgb(rgb).astype("f", copy=False)
    if grade.hsl != HSL:
        display = _selective_color(display, grade.hsl)
    if tint:
        lut = _tint_lut(
            grade.wheels, grade.blending, grade.pivot, grade.balance, grade.preserve_luma
        )
        bins = np.rint(luminance(display) * (len(lut) - 1)).astype("i")
        display += lut[bins.clip(0, len(lut) - 1)]
    return linear(np.clip(display, 0, 1), "srgb")


def apply_grade(rgb, grade):
    """Read every mixer row from the same input and retain float precision."""
    if grade.mixer != IDENTITY:
        rgb = np.clip(cv2.transform(rgb, np.float32(grade.mixer) / 100), 0, 1)
    tone = (
        grade.brightness,
        grade.contrast,
        grade.shadows,
        grade.highlights,
        grade.whites,
        grade.blacks,
    )
    if any(tone) or grade.curves[0] != LINE or grade.levels != LEVELS or grade.regions != REGIONS:
        y = luminance(rgb)
        target = lookup(y, table(grade.curves[0], *tone, grade.levels, grade.regions))
        # Scale chroma with luminance, then roll back toward grey at the gamut edge.
        span = np.maximum(rgb.max(2) - y, 0)
        gain = np.minimum(target / np.maximum(y, 1e-8), (1 - target) / np.maximum(span, 1e-8))
        rgb = np.clip(target[..., None] + (rgb - y[..., None]) * gain[..., None], 0, 1)
    if any(points != LINE for points in grade.curves[1:]):
        rgb = rgb.copy()
        for ch, points in enumerate(grade.curves[1:]):
            if points != LINE:
                rgb[..., ch] = lookup(rgb[..., ch], table(points))
    return _color_grade(rgb, grade)
