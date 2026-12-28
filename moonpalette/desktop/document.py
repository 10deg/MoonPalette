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

from .. import discs, orientation, reports
from ..assets import asset
from ..core import Processor, Settings, develop
from ..files import load, output_extension
from ..grading import IDENTITY, Grade
from ..preview import (
    PreviewCache,
    appearance,
    display,
    display_variant,
    edge_sample,
    film_preview,
    graded_preview,
    process_batch,
    reduced_layers,
)
from ..seestar import read_capture

PALETTES = dict(
    neutral="标准色",
    pearl="低饱和",
    copper="暖色增强",
    ocean="冷色增强",
    mineral="冷暖对比",
    jade="青橙",
    iris="紫金",
    amber="琥珀",
    classic="经典彩月",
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
    capture_source: str = ""
    moon_index: int = -1
    mono_checked: tuple = ()
    mask: Optional[reports.SavedMask] = None

    @classmethod
    def open(cls, path):
        p = Path(path).absolute()
        if p == DEMO:
            return cls(p, "2026-11-24T22:55:00+08:00")
        record = read_capture(p)
        if record:
            return cls(p, **record.fields(), capture_source=record.source)
        return cls(p, capture(p.name))

    @property
    def name(self):
        return "2026-11-24 · 实拍示例.png" if self.path == DEMO else self.path.name

    def apply(self, cfg):
        return replace(
            cfg,
            when=self.when,
            lat=self.lat,
            lon=self.lon,
            elevation=self.elevation,
            moon_index=self.moon_index,
        )


@dataclass(frozen=True)
class Scene:
    photos: tuple = ()
    cfg: Settings = DEFAULT
    enabled: bool = True
    algorithm: str = "surface"
    reference: Optional[Path] = None
    pin: Optional[int] = None
    # The inspector edits the focused entry. The remaining snapshots are
    # immutable so undo/redo can recover an entire multi-disc edit.
    target: Optional[tuple] = None
    saved: tuple = ()

    def bank(self):
        values = dict(self.saved)
        values[self.target] = self.cfg, self.enabled
        return values

    def focus(self, i):
        photo = self.photos[i]
        target = (photo.path, photo.moon_index) if photo.moon_index > 0 else None
        paths = {photo.path for photo in self.photos}
        if self.target == target and all(key is None or key[0] in paths for key, _ in self.saved):
            return self
        values = self.bank()
        previous, enabled = values.get(target, values[None])
        saved = tuple(
            (key, val)
            for key, val in values.items()
            if key != target and (key is None or key[0] in paths)
        )
        return replace(
            self,
            target=target,
            saved=saved,
            enabled=enabled,
            cfg=replace(self.cfg, **discs.controls(previous)),
        )

    def options(self, base, i):
        values = self.bank()
        photo = self.photos[i]
        target = (photo.path, photo.moon_index) if photo.moon_index > 0 else None
        current, enabled = values.get(target, values[None])
        cfg = appearance(base, self.cfg)
        cfg = replace(cfg, **discs.controls(current))
        if not enabled:
            cfg = replace(cfg, grade=Grade())
        if target is None:
            return cfg
        edits = []
        for key, (option, on) in values.items():
            if key and key[0] == photo.path and key != target:
                edits.append(
                    replace(option, moon_index=key[1], grade=option.grade if on else Grade())
                )
        return replace(cfg, moon_edits=tuple(edits))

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

    def report_editor(self, i):
        photo = self.photos[i]
        # The effective settings already include all enabled, visible edits.
        return {
            str(key[1] if key else 0): reports.editor_state(cfg, on)
            for key, (cfg, on) in self.bank().items()
            if (key is None or key[0] == photo.path)
            and (not on or bool(key) != (photo.moon_index > 0))
        }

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
    labels: Optional[np.ndarray] = None


class ImportChoice(ValueError):
    """Pause before calibration to let the user choose a processing scope."""

    def __init__(self, index, path, stamp, image, count=0):
        super().__init__("请选择月盘处理方式" if count else "检测到黑白素材")
        self.index = index
        self.key = path, stamp
        self.preview = display(image.eclipse_preview)
        self.count = count


class BloodMoon(ValueError):
    """Pass a preflight preview from the worker to the desktop UI."""

    def __init__(self, path, stamp, image):
        super().__init__(f"{path.name} 疑似血月，请先确认是否继续")
        self.key = (path, stamp)
        self.preview = display(image.eclipse_preview)


class Engine:
    """Accessed on one worker thread. Cache calibration separately from display edits."""

    def __init__(self, interactive=False):
        self.interactive = interactive
        self.pending = {}
        self.decoded = {}
        self.approved = set()
        self.fits = {}
        self.cache = PreviewCache()

    def fit(self, scene):
        cfg = scene.effective
        opts = [scene.options(photo.apply(cfg), i) for i, photo in enumerate(scene.photos)]
        paths = [p.path for p in scene.photos]
        reference = scene.reference if len(paths) == 1 and not scene.post else None
        originals = set(paths)
        if reference:
            originals.add(reference)
        stamps = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in originals}
        key = (
            scene.photos,
            tuple(c.analysis_key for c in opts),
            reference,
            stamps,
            (scene.algorithm, scene.pin) if not scene.post else None,
        )
        hit = self.fits.get(scene.post)
        if hit and key == hit[0]:
            return hit[1]
        images = {}
        for path, stamp in stamps.items():
            previous = self.pending.get(path) or self.decoded.get(path)
            images[path] = previous if previous and previous[0] == stamp else (stamp, load(path))
        for path in paths + ([reference] if reference else []):
            stamp, image = images[path]
            if (path, stamp) not in self.approved and image.eclipse == "blood":
                self.pending = images
                raise BloodMoon(path, stamp, image)
        if self.interactive:
            for i, photo in enumerate(scene.photos):
                stamp, image = images[photo.path]
                if not scene.post and photo.mono_checked != stamp and image.monochrome:
                    self.pending = images
                    raise ImportChoice(i, photo.path, stamp, image)
                if photo.moon_index < 0 and image.multiple:
                    self.pending = images
                    raise ImportChoice(i, photo.path, stamp, image, image.multiple.count)
        self.pending = {}
        ref = images[reference][1] if reference else None
        jobs = [
            Processor(p.mask.attach(images[p.path][1]) if p.mask else images[p.path][1], ref)
            for p in scene.photos
        ]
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
        return result.calibrated[i], scene.options(result.settings[i], i)

    def restore_report(self, scene, index, path):
        if not scene.photos:
            raise ValueError("请先打开处理报告对应的原片")
        self.fit(scene)
        images = [self.decoded[p.path][1] for p in scene.photos]
        ref = self.decoded[scene.reference][1] if scene.reference in self.decoded else None
        session = reports.read(path, images, ref)
        if session.algorithm not in ALGORITHMS:
            raise ValueError("当前版本不支持该联合校色方案")
        rows = session.records
        shared = next((row for row in rows if row.cfg.moon_index <= 0), rows[0])
        base = shared.cfg
        common, enabled = shared.states.get(0, (POST if base.mode == "post" else DEFAULT, True))
        # Automatically matched crops inherit their original parent during fitting.
        calibration = session.calibration
        cfg = replace(
            base,
            mode="post" if base.mode == "post" else "partial" if calibration else "full",
            calibration=calibration,
            moon_index=-1,
            moon_edits=(),
            moon_only=any(r.cfg.moon_only and r.cfg.moon_index < 0 for r in rows),
            when="",
            **discs.controls(common),
        )
        photos, saved = [], []
        for photo, row in zip(scene.photos, rows):
            c = row.cfg
            photos.append(
                replace(
                    photo,
                    when=c.when,
                    lat=c.lat,
                    lon=c.lon,
                    elevation=c.elevation,
                    capture_source="处理报告",
                    moon_index=c.moon_index,
                    mask=row.mask,
                )
            )
            for number, (look, on) in row.states.items():
                if number:
                    saved.append(((photo.path, number), (replace(cfg, **discs.controls(look)), on)))
        restored = Scene(
            tuple(photos),
            cfg,
            enabled,
            session.algorithm,
            scene.reference if rows[0].reference else None,
            session.pin,
            saved=tuple(saved),
        ).focus(index)
        return restored, session.message

    def render(self, scene, i, fast=False, film=True):
        result = self.fit(scene)
        proc, cfg = self.current(scene, i)
        if fast:
            layers = reduced_layers(self.cache.layers(proc, cfg), 660)
            thumb = discs.preview(proc, cfg, develop(layers, proc.source, cfg))
            shape = thumb.shape[1::-1]
            raw = cv2.resize(proc.source.rgb, shape, interpolation=cv2.INTER_AREA)
            trans = proc.transform(cfg)
            before, after = orientation.apply(raw, trans), orientation.apply(thumb, trans)
        else:
            before, after, _ = graded_preview(proc, cfg, self.cache)
        small = []
        if film and len(result.settings) > 1:
            for j, (job, base) in enumerate(zip(result.calibrated, result.settings)):
                small.append(display(film_preview(job, scene.options(base, j), self.cache)[1]))
        pixels = display(after)
        # One bin per displayed level, counting all preview pixels except black sky.
        mask = cv2.bitwise_not(cv2.inRange(pixels, (0, 0, 0), (6, 6, 6)))
        counts = np.array(
            [cv2.calcHist([pixels], [k], mask, [256], [0, 256]).ravel() for k in range(3)]
        )
        return Frame(
            display(before),
            pixels,
            proc.report(cfg, portable=False),
            tuple(s.mode for s in result.settings),
            result.diagnostics,
            small,
            counts,
            proc.disc_labels(cfg, shape[::-1] if fast else None),
        )

    def effect_preview(self, scene, i, option):
        """Develop only the chosen look from full preview planes, without touching the canvas."""
        proc, base = self.current(scene, i)
        cfg = appearance(base, option)
        layers = self.cache.layers(proc, cfg)
        image = develop(layers, proc.source, cfg)
        return display_variant(proc, cfg, image, proc.transform(cfg))

    def variants(self, scene, i, options):
        """The selection grid alone uses the 320 px planes."""
        proc, cfg = self.current(scene, i)
        layers = self.cache.layers(proc, cfg, small=True)
        transform = proc.transform(cfg)
        return [
            display_variant(
                proc, cfg, develop(layers, proc.source, appearance(cfg, opt)), transform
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

    def export(self, scene, i, dest, kind, *, bits=None):
        scene.check_destination(dest)
        result = self.fit(scene)
        settings = [scene.options(s, j) for j, s in enumerate(result.settings)]

        def batch_report():
            doc = replace(result, settings=settings).report()
            for j, (row, photo) in enumerate(zip(doc["observations"], scene.photos)):
                row["source"] = photo.name
                row["output"].update(source=photo.name, editor=scene.report_editor(j))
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
            elif kind.startswith("separate-"):
                with zipfile.ZipFile(
                    path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=2
                ) as z:
                    discs.write_separate(
                        z,
                        result.calibrated[i],
                        settings[i],
                        kind[9:],
                        scene.photos[i].path.stem,
                        bits=bits,
                    )
            elif kind.startswith("zip-"):
                fmt = kind[4:]
                with zipfile.ZipFile(
                    path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=2
                ) as z:
                    for j, (proc, opt, photo) in enumerate(
                        zip(result.calibrated, settings, scene.photos)
                    ):
                        ext = "." + output_extension(fmt, proc.input.cutout_format)
                        name = f"{j + 1:02d}_{photo.path.stem}_palette"
                        z.writestr(name + ext, proc.export(opt, fmt, bits=bits))
                        z.writestr(
                            name + ".json",
                            json_bytes(
                                dict(
                                    proc.report(opt),
                                    source=photo.name,
                                    editor=scene.report_editor(j),
                                )
                            ),
                        )
                    if len(result.sites):
                        z.writestr("consensus.csv", result.site_csv())
                        z.writestr("joint.json", json_bytes(batch_report()))
            else:
                current = kind.startswith("current-")
                path.write_bytes(
                    discs.export(
                        result.calibrated[i],
                        settings[i],
                        kind.removeprefix("current-"),
                        "current" if current else "merged",
                        bits=bits,
                    )
                )

        atomic_file(dest, output)
        return dest
