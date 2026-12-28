"""Local-only processing and portable single-observation full-disc calibration."""

import base64
import json
import math
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .analysis import Frame, luminance, preview


def post_frame(raw, encoding, footer=None):
    """No segmentation, sky subtraction, channel resampling or calibration."""
    rgb = preview(raw, encoding)
    body = np.ones(rgb.shape[:2], "u1")
    if footer:
        body[footer.start(len(rgb)) :] = 0
    return Frame(
        rgb,
        np.zeros((3, 3), "f"),
        body,
        body.astype(bool),
        1.0,
        np.zeros((2, 2), "f"),
        None,
        max(rgb.shape) / max(raw.shape),
        [],
        [0, 0],
        footer=footer,
        coverage=body,
    )


def identity(frame, method="post"):
    return dict(
        method=method,
        pairs=0,
        geodetic=False,
        center=[0, 0],
        target=[0, 0],
        matrix=[[1, 0], [0, 1]],
        field=[],
        field_geometry=[],
        field_weight=0.0,
        warnings=frame.notes.copy(),
    )


def local_fit(frame, model):
    if model["method"] == "lroc":
        return model
    # Do not turn a single terrain into the white point. Leave a bounded
    # fraction of the input cast, and never expand tiny spreads without an anchor.
    center = np.asarray(model["center"])
    residual = center * min(0.18, 0.009 / max(1e-8, np.linalg.norm(center)))
    model.update(
        method="unanchored",
        target=residual.tolist(),
        matrix=np.diag(np.clip(np.diag(model["matrix"]), 1.0, 2.0)).tolist(),
    )
    model["warnings"] = frame.notes + [
        "未能可靠定位，仅有限校正。可尝试保留更多有纹理的月面，或切换到「仅后期」。"
    ]
    return model


SIDE = 176


def dims(width, height):
    factor = SIDE / max(width, height)
    return max(1, round(width * factor)), max(1, round(height * factor))


def small(frame, size):
    return cv2.resize(luminance(frame.rgb), size, interpolation=cv2.INTER_AREA)


@dataclass(frozen=True)
class Calibration:
    """Global log-colour transform and an optional verified detector-space field."""

    format: str
    width: int
    height: int
    peak: float
    center: tuple
    target: tuple
    matrix: tuple
    field: tuple
    geometry: tuple
    thumbnail: str

    def __post_init__(self):
        if self.format != "MoonPalette-disc-1":
            raise ValueError("请选择整月校色参数 JSON")
        for x in [self.width, self.height]:
            if type(x) is not int or not 48 <= x <= 2100000:
                raise ValueError("整月尺寸无效")
        if self.width * self.height > 100_000_000:
            raise ValueError("整月尺寸超出范围")
        if type(self.peak) not in (int, float) or not 1e-5 <= self.peak <= 1.01:
            raise ValueError("明度参数无效")

        def vector(v, n):
            if (
                not isinstance(v, (list, tuple))
                or len(v) != n
                or any(type(x) not in (int, float) or not -50 <= x <= 50 for x in v)
            ):
                raise ValueError("整月校色系数无效")
            return tuple(v)

        for k in ("center", "target"):
            object.__setattr__(self, k, vector(getattr(self, k), 2))
        for k, lengths in (("matrix", (2,)), ("field", (0, 5, 9, 10, 12))):
            v = getattr(self, k)
            if not isinstance(v, (list, tuple)) or len(v) not in lengths:
                raise ValueError("整月校色矩阵无效")
            object.__setattr__(self, k, tuple(vector(r, 2) for r in v))
        geometry = vector(self.geometry, 4 if self.field else 0)
        if self.field and min(geometry[2:]) < 0.01:
            raise ValueError("整月几何参数无效")
        object.__setattr__(self, "geometry", geometry)
        if not isinstance(self.thumbnail, str) or len(self.thumbnail) > 42000:
            raise ValueError("整月定位图无效")
        if len(base64.b64decode(self.thumbnail, validate=True)) != math.prod(
            dims(self.width, self.height)
        ):
            raise ValueError("整月定位图尺寸无效")

    @classmethod
    def parse(cls, obj):
        if isinstance(obj, cls):
            return obj
        if not isinstance(obj, dict) or obj.keys() != cls.__dataclass_fields__.keys():
            raise ValueError("需要整月校色参数文件，请检查文件类型")
        return cls(**obj)

    @classmethod
    def load(cls, path):
        return cls.parse(json.loads(Path(path).read_text(encoding="utf-8-sig")))

    @classmethod
    def extract(cls, frame, model, shape):
        if model["method"] != "lroc" or not model["geodetic"] or not model["pose"]:
            raise ValueError("请使用已通过地理配准及 LROC 校色的整月单图")
        h, w = shape[:2]
        pose = model["pose"]
        x, y = np.array(pose["transform"])[:, 2] / frame.scale
        r = pose["radius_px"]
        if min(x, y, w - x, h - y) < 0.95 * r:
            raise ValueError("整月范围不足，不能保存为整月参数")
        thumb = small(frame, dims(w, h))
        grid = np.rint(255 * np.sqrt(np.clip(thumb, 0, 1))).astype("u1")
        return cls(
            "MoonPalette-disc-1",
            w,
            h,
            frame.peak,
            model["center"],
            model["target"],
            model["matrix"],
            model["field"],
            model["field_geometry"] if model["field"] else [],
            base64.b64encode(grid.tobytes()).decode("ascii"),
        )

    def locate(self, frame, shape):
        """Use a position only for a unique match at the original pixel scale."""
        h, w = shape[:2]
        if w > self.width or h > self.height:
            return None
        a, b = dims(self.width, self.height)
        tw, th = round(a * w / self.width), round(b * h / self.height)
        if min(tw, th) < 12:
            return None
        grid = np.frombuffer(base64.b64decode(self.thumbnail), dtype="u1").reshape(b, a)
        base = (grid.astype("f") / 255) ** 2
        target = small(frame, (tw, th))
        if target.std() < 0.003:
            return None
        scores = cv2.matchTemplate(base, target, cv2.TM_CCOEFF_NORMED)
        _, best, _, (x, y) = cv2.minMaxLoc(scores)
        if best < 0.68:
            return None
        scores[max(0, y - 2) : y + 3, max(0, x - 2) : x + 3] = -1
        if scores.max() > best - 0.05:
            return None
        # Re-sample the crop on the parent pixel grid. An unknown fractional
        # cell shift can otherwise invalidate matches for a 12–20 cell crop.
        patch = base[y + 1 : y + th - 1, x + 1 : x + tw - 1]

        def axis(start, count, source, n, span, preview_n):
            edges = np.arange(1, count) * source / n
            left = (start + count * 0.5) * source / n - span * 0.5
            for delta in np.linspace(-0.65, 0.65, 11):
                origin = round(np.clip(left + delta * source / n, 0, source - span))
                pixels = np.rint((edges + start * source / n - origin) * preview_n / span).astype(
                    int
                )
                if pixels[0] >= 0 and pixels[-1] <= preview_n and np.all(np.diff(pixels) > 0):
                    yield origin, pixels

        h0, w0 = frame.body.shape
        xs = list(axis(x, tw, self.width, a, w, w0))
        ys = list(axis(y, th, self.height, b, h, h0))
        integral = cv2.integral(luminance(frame.rgb), sdepth=cv2.CV_64F)

        def candidates():
            for oy, j in ys:
                bands = np.diff(integral[j], axis=0) / np.diff(j)[:, None]
                for ox, i in xs:
                    samples = np.diff(bands[:, i], axis=1) / np.diff(i)
                    yield np.mean((samples - patch) ** 2), ox, oy

        err, ox, oy = min(candidates(), default=(np.inf, 0, 0))
        if np.sqrt(err) > min(0.1 * patch.mean(), 0.38 * patch.std()):
            return None
        return ox, oy

    def transfer(self, frame, shape, spatial, *, origin=None):
        model = identity(frame, "transferred")
        model.update(center=self.center, target=self.target, matrix=self.matrix)
        frame.peak = self.peak
        offset = None
        if self.field and spatial:
            offset = origin if origin is not None else self.locate(frame, shape)
        if offset is not None:
            h, w = shape[:2]
            x, y = offset
            cx, cy, rx, ry = self.geometry
            geometry = [
                ((cx + 1) * self.width - 2 * x) / w - 1,
                ((cy + 1) * self.height - 2 * y) / h - 1,
                rx * self.width / w,
                ry * self.height / h,
            ]
            model.update(
                field=self.field,
                field_geometry=geometry,
                field_weight=1.0,
                crop_origin=offset,
                field_size=max(self.width, self.height),
            )
        elif self.field and spatial:
            model["warnings"].append("未确认同尺度裁剪位置，仅复用整月全局颜色与拉伸基准。")
        return model
