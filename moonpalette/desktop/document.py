"""Desktop state and in-process image pipeline. No HTTP, browser or Qt objects."""

import json
import os
import re
import tempfile
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from .. import orientation
from ..assets import asset
from ..core import Processor, Settings, develop
from ..files import encode, load
from ..grading import IDENTITY, Grade
from ..preview import (
    PreviewCache,
    appearance,
    display,
    edge_sample,
    film_preview,
    graded_preview,
    process_batch,
    reduced_layers,
)

PALETTES = dict(
    neutral="原色",
    pearl="低饱和",
    copper="暖色增强",
    ocean="冷色增强",
    mineral="冷暖对比",
    jade="青橙",
    iris="紫金",
    amber="琥珀",
)
NEGATIVES = dict(none="不反相", chroma="色度反相", negative="全图负片", negative_black="黑底负片")
MIXERS = {
    "不混色": IDENTITY,
    "弱化绿色": ((100, 0, 0), (20, 70, 10), (0, 0, 100)),
    "色差增强": ((120, -5, -15), (-6, 112, -6), (-15, -5, 120)),
    "三色混合": ((65, 35, 0), (0, 65, 35), (35, 0, 65)),
    "青紫": ((75, 0, 25), (28, 100, -28), (0, 0, 100)),
    "银灰": ((21.26, 71.52, 7.22),) * 3,
}
DIRECTIONS = dict(
    original="原始",
    north="北极朝上",
    south="南极朝上",
    zenith="天顶朝上",
    celestial="北天极朝上",
)
LIMBS = dict(adaptive="综合（推荐）", optical="仅光学补偿", local="仅邻色补偿")
MODELS = dict(surface="基础彩月", mixture="跨日期统一", contrast="近色保护")
RESEARCH = {
    "modes": "0.29 · 局部双峰色度与跨日期响应",
    "response": "0.28 · 局部色度分布与跨日期响应",
    "branches": "0.27 · 地貌与共享材质分项校正",
    "hybrid": "0.26 · 材质混合与双重约束",
    "dualgraph": "0.25 · 地理与近色双重约束",
    "neighbors": "0.24 · 独立空间校正与邻点约束",
    "vector": "0.23 · 空间与材质向量联合校正",
    "components": "0.22 · 分向色度可信度",
    "coverage": "0.21 · 材质覆盖与预测可信度",
    "material": "0.20 · 材质响应与蓝绿排序",
    "regional": "0.19 · 分区光谱校正与短向量保护",
    "prior": "0.18 · Clementine 光谱先验",
    "termwise": "0.15 · 逐项自适应",
    "interaction": "0.14 · 地貌与光照交互",
    "rangefield": "0.13 · 局部相关长度",
    "robust": "0.11 · 稳健代表色",
    "directional": "0.10 · 色差方向与边缘校正",
    "balanced": "0.9 · 分亮度近色保护",
    "local": "0.8 · 暗区近色保护",
    "adaptive": "0.7 · 两阶段联合",
    "protected": "0.6 · 区分度保护",
    "legacy": "0.5 · 旧版联合",
}
ALGORITHMS = {**MODELS, **RESEARCH}
SIDES = dict(
    top="上缘",
    right="右缘",
    bottom="下缘",
    left="左缘",
    north="北极侧",
    south="南极侧",
    middle="中部",
)
BASIC = ("palette", "order", "invert", "saturation")
AUTO = ("strength", "stretch", "sigma", "auto_sigma", "defringe", "limb_mode")
COLOR = ("mixer", "wheels", "hsl", "balance", "blending", "pivot", "preserve_luma")
DEFAULT = Settings(stretch=True, saturation=6, defringe=True)
POST = Settings(mode="post")
DEMO = asset("demo.png")
DATE = re.compile(
    r"(?<!\d)(20\d\d)(?:[-_. /年]+(\d{1,2})[-_. /月]+(\d{1,2})[-_. T/日]+|(\d\d)(\d\d)[-_. T/]*)(?=\d)",
    re.I,
)


def capture(name):
    """Ordinary names use local wall time. WinJUPOS encodes decimal minutes in UT."""
    stem = re.sub("[‐‑‒–—−]", "-", unicodedata.normalize("NFKC", Path(name).stem))
    for date in DATE.finditer(stem):
        year, m, d, mm, dd = date.groups()
        tail = stem[date.end() :]
        win = re.match(r"(\d\d)(\d\d)(?:[.,](\d{1,3})|_(\d))(?!\d)", tail)
        clock = (
            win
            or re.match(
                r"(\d{1,2})[-_. :时h]+(\d{1,2})(?:[-_. :分m]+(\d{1,2})[秒s]?|(?![-_. :分m]+\d))(?!\d)",
                tail,
                re.I,
            )
            or re.match(r"(\d\d)(\d\d)(\d\d)?(?!\d)", tail)
        )
        if not clock:
            continue
        try:
            t = datetime(int(year), int(m or mm), int(d or dd), int(clock[1]), int(clock[2]))
            if win:
                t += timedelta(seconds=int(float("0." + (win[3] or win[4])) * 60 + 0.5))
            else:
                t = t.replace(second=int(clock[3] or 0))
            if t.year > 2050:
                continue
        except ValueError:
            continue
        utc = win or re.match(r"[-_. ]*(UTC|UT|Z)(?![a-z])", tail[clock.end() :], re.I)
        return t.isoformat() + ("+00:00" if utc else "+08:00")
    return ""


@dataclass(frozen=True)
class Photo:
    path: Path
    when: str = ""
    lat: float = 31.23
    lon: float = 121.47
    elevation: float = 0

    @classmethod
    def open(cls, path):
        p = Path(path).absolute()
        return cls(p, "2026-11-24T22:55:00+08:00" if p == DEMO else capture(p.name))

    @property
    def name(self):
        return "2026-11-24 · 实拍示例.png" if self.path == DEMO else self.path.name

    def apply(self, cfg):
        return replace(cfg, when=self.when, lat=self.lat, lon=self.lon, elevation=self.elevation)


@dataclass(frozen=True)
class Scene:
    photos: tuple = ()
    cfg: Settings = DEFAULT
    enabled: bool = True
    algorithm: str = "surface"
    reference: Optional[Path] = None
    pin: Optional[int] = None

    @property
    def effective(self):
        return self.cfg if self.enabled else replace(self.cfg, grade=Grade())

    @property
    def post(self):
        return self.cfg.mode == "post"

    def preset(self):
        cfg = self.cfg
        keys = BASIC if self.post else BASIC + AUTO
        return dict(
            format="MoonPalette-grade-1",
            appearance={k: getattr(cfg, k) for k in keys},
            grade=asdict(cfg.grade),
        )

    def restore(self, path):
        grade, values = Grade.read_preset(path)
        # Reuse CLI validation, including the complete legacy preset format.
        Settings.from_preset(path)
        if self.post:
            values = {k: v for k, v in values.items() if k in BASIC}
        return replace(self, cfg=replace(self.cfg, grade=grade, **values), enabled=True)

    def check_destination(self, path):
        inputs = {p.path.resolve() for p in self.photos}
        if self.reference:
            inputs.add(self.reference.resolve())
        if Path(path).resolve() in inputs:
            raise ValueError("导出文件不能覆盖输入原片")


def recipe(name, cfg):
    return dict(
        name=name,
        palette=cfg.palette,
        order=cfg.order,
        invert=cfg.invert,
        grade={k: getattr(cfg.grade, k) for k in COLOR},
        rgb=cfg.grade.curves[1:],
    )


def apply_recipe(cfg, item):
    grade = replace(
        cfg.grade,
        curves=(cfg.grade.curves[0], *item["rgb"]),
        **{k: item["grade"][k] for k in COLOR},
    )
    return replace(
        cfg, grade=grade, palette=item["palette"], order=item["order"], invert=item["invert"]
    )


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf8")


def atomic_file(path, writer):
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        writer(temp)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def save_json(path, data):
    atomic_file(path, lambda p: p.write_bytes(json_bytes(data)))


@dataclass
class Frame:
    before: np.ndarray
    after: np.ndarray
    report: dict
    modes: tuple
    joint: dict
    strip: list
    counts: np.ndarray


class Engine:
    """Accessed on one worker thread. Cache calibration separately from display edits."""

    def __init__(self):
        self.decoded = {}
        self.fits = {}
        self.cache = PreviewCache()

    def fit(self, scene):
        cfg = scene.effective
        paths = [p.path for p in scene.photos]
        reference = scene.reference if len(paths) == 1 and not scene.post else None
        originals = set(paths)
        if reference:
            originals.add(reference)
        stamps = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in originals}
        key = (
            scene.photos,
            cfg.analysis_key,
            reference,
            stamps,
            (scene.algorithm, scene.pin) if not scene.post else None,
        )
        hit = self.fits.get(scene.post)
        if hit and key == hit[0]:
            return hit[1]
        images = {}
        for path, stamp in stamps.items():
            previous = self.decoded.get(path)
            images[path] = previous if previous and previous[0] == stamp else (stamp, load(path))
        ref = images[reference][1] if reference else None
        jobs = [Processor(images[path][1], ref) for path in paths]
        opts = [photo.apply(cfg) for photo in scene.photos]
        result = process_batch(
            jobs,
            opts,
            "surface" if scene.post else scene.algorithm,
            None if scene.post else scene.pin,
        )
        self.decoded = images
        self.fits = {k: v for k, v in self.fits.items() if v[0][0] == scene.photos}
        self.fits[scene.post] = (key, result)
        self.cache = PreviewCache()
        return result

    def current(self, scene, i):
        result = self.fit(scene)
        return result.calibrated[i], appearance(result.settings[i], scene.effective)

    def render(self, scene, i, fast=False, film=True):
        result = self.fit(scene)
        proc, cfg = self.current(scene, i)
        if fast:
            layers = reduced_layers(self.cache.layers(proc, cfg), 660)
            thumb = develop(layers, proc.source, cfg)
            shape = thumb.shape[1::-1]
            raw = cv2.resize(proc.source.rgb, shape, interpolation=cv2.INTER_AREA)
            trans = proc.transform(cfg)
            before, after = orientation.apply(raw, trans), orientation.apply(thumb, trans)
        else:
            before, after, _ = graded_preview(proc, cfg, self.cache)
        small = []
        if film and len(result.settings) > 1:
            for job, base in zip(result.calibrated, result.settings):
                small.append(
                    display(film_preview(job, appearance(base, scene.effective), self.cache)[1])
                )
        pixels = display(after)
        # One bin per displayed level, counting all preview pixels except black sky.
        mask = cv2.bitwise_not(cv2.inRange(pixels, (0, 0, 0), (6, 6, 6)))
        counts = np.array(
            [cv2.calcHist([pixels], [k], mask, [256], [0, 256]).ravel() for k in range(3)]
        )
        return Frame(
            display(before),
            pixels,
            proc.report(cfg),
            tuple(s.mode for s in result.settings),
            result.diagnostics,
            small,
            counts,
        )

    def effect_preview(self, scene, i, option):
        """Develop only the chosen look from full preview planes, without touching the canvas."""
        proc, base = self.current(scene, i)
        cfg = appearance(base, option)
        layers = self.cache.layers(proc, cfg)
        image = develop(layers, proc.source, cfg)
        return display(orientation.apply(image, proc.transform(cfg)))

    def variants(self, scene, i, options):
        """The selection grid alone uses the 320 px planes."""
        proc, cfg = self.current(scene, i)
        layers = self.cache.layers(proc, cfg, small=True)
        transform = proc.transform(cfg)
        return [
            display(
                orientation.apply(develop(layers, proc.source, appearance(cfg, opt)), transform)
            )
            for opt in options
        ]

    def inspect(self, scene, i):
        result = self.fit(scene)
        proc, cfg = self.current(scene, i)
        _, output, valid = graded_preview(proc, cfg, self.cache)
        colored = display(output)
        if i in result.diagnostics.get("indices", ()):
            independent = display(graded_preview(result.independent[i], cfg)[1])
        else:
            independent = colored
        mask = colored.copy()
        mask[valid] = mask[valid] * 0.53 + np.array([45, 225, 171]) * 0.47
        return independent, colored, mask, proc.report(cfg), result.diagnostics

    def edge(self, scene, i, side):
        proc, cfg = self.current(scene, i)
        views = []
        for mode in LIMBS:
            data = edge_sample(proc, replace(cfg, limb_mode=mode), side, self.cache)
            if "unavailable" in data:
                raise ValueError(data["unavailable"])
            if not views:
                views.append(data["off"])
            views.append(data["on"])
        return data, views

    def export(self, scene, i, dest, kind):
        scene.check_destination(dest)
        result = self.fit(scene)
        settings = [appearance(s, scene.effective) for s in result.settings]

        def batch_report():
            doc = replace(result, settings=settings).report()
            for row, photo in zip(doc["observations"], scene.photos):
                row["source"] = photo.name
            return doc

        def output(path):
            if kind == "report":
                doc = batch_report()
                path.write_bytes(
                    json_bytes(doc if len(settings) > 1 else doc["observations"][0]["output"])
                )
            elif kind == "csv":
                path.write_bytes(result.site_csv())
            elif kind == "calibration":
                path.write_bytes(json_bytes(asdict(result.calibrated[i].calibration(settings[i]))))
            elif kind.startswith("zip-"):
                fmt = kind[4:]
                ext = ".png" if fmt == "png" else ".tif"
                with zipfile.ZipFile(
                    path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=2
                ) as z:
                    for j, (proc, opt, photo) in enumerate(
                        zip(result.calibrated, settings, scene.photos)
                    ):
                        name = f"{j + 1:02d}_{photo.path.stem}_palette"
                        z.writestr(name + ext, encode(proc.render(opt), fmt))
                        z.writestr(
                            name + ".json", json_bytes(dict(proc.report(opt), source=photo.name))
                        )
                    if len(result.sites):
                        z.writestr("consensus.csv", result.site_csv())
                        z.writestr("joint.json", json_bytes(batch_report()))
            else:
                path.write_bytes(encode(result.calibrated[i].render(settings[i]), kind))

        atomic_file(dest, output)
        return dest
