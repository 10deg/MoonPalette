"""Local, portable processing reports. Never open a path supplied inside JSON."""

import base64
import json
import zlib
from copy import copy
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import numpy as np

from . import discs
from .analysis import PREVIEW_LIMIT
from .selection import MoonMap

if TYPE_CHECKING:
    from .core import Settings
    from .partial import Calibration

FORMAT = "MoonPalette-report-1"
LIMIT = 64 * 1024**2


def pack(proc, cfg):
    """Keep soft edges and stable IDs in the engine's unrotated coordinate system."""
    data = dict(
        format=FORMAT,
        image=proc.input.fingerprint,
        reference=proc.ref_input.fingerprint if proc.ref_input else None,
    )
    if cfg.moon_only or "moon" in vars(proc.source):
        m = proc.input.multiple if cfg.moon_index >= 0 else proc.source.moon
        raw = (
            m.labels.astype("u1", copy=False).tobytes()
            + m.alpha.astype("<f4", copy=False).tobytes()
        )
        data["mask"] = dict(
            shape=list(m.labels.shape),
            count=m.count,
            transform=m.pose["transform"] if m.pose else None,
            data=base64.b64encode(zlib.compress(raw, 6)).decode("ascii"),
        )
    return data


def unpack(data, image):
    # Bound decompression by the actual preview size, never a length in the file.
    h, w = image.raw.shape[:2]
    scale = min(1, PREVIEW_LIMIT / max(h, w))
    shape = (round(h * scale), round(w * scale))
    n = shape[0] * shape[1]
    count = data["count"]
    if (
        data["shape"] != list(shape)
        or type(count) is not int
        or not 0 <= count <= 9
        or not isinstance(data["data"], str)
        or len(data["data"]) > 7 * n + 1024
    ):
        raise ValueError("报告中的蒙版尺寸或编号无效")
    codec = zlib.decompressobj()
    raw = codec.decompress(base64.b64decode(data["data"], validate=True), n * 5 + 1)
    if len(raw) != n * 5 or not codec.eof or codec.unused_data:
        raise ValueError("报告中的蒙版不完整")
    labels = np.frombuffer(raw, "u1", n).reshape(shape)
    alpha = np.frombuffer(raw, "<f4", n, offset=n).reshape(shape)
    if (
        labels.max() != count
        or not np.bincount(labels.ravel())[1:].all()
        or not ((alpha >= 0) & (alpha <= 1)).all()
        or not np.array_equal(alpha > 0, labels > 0)
    ):
        raise ValueError("报告中的月盘编号与蒙版不一致")
    pose = None
    if data.get("transform") is not None:
        matrix = np.asarray(data["transform"], dtype=float)
        if matrix.shape != (2, 3) or not (np.abs(matrix) < 1e8).all():
            raise ValueError("报告中的月盘方向无效")
        pose = {"transform": matrix.tolist()}
    return MoonMap(alpha, count, labels, pose)


@dataclass(frozen=True, eq=False)
class SavedMask:
    fingerprint: str
    moon: MoonMap
    multiple: bool

    def attach(self, image):
        if image.fingerprint != self.fingerprint:
            raise ValueError("原图已更改，无法使用此蒙版")
        # Do not change the decoded image used by earlier undo states.
        result = copy(image)
        result.saved_mask = self
        if self.multiple:
            result.multiple = self.moon
        return result


def editor_state(cfg, enabled=True):
    return dict(look=dict(discs.controls(cfg), grade=asdict(cfg.grade)), enabled=enabled)


@dataclass
class Record:
    cfg: "Settings"
    mask: Optional[SavedMask]
    states: dict[int, tuple["Settings", bool]]
    legacy: bool
    reference: bool

    def image(self, image):
        if self.mask:
            return self.mask.attach(image)
        if image.saved_mask:
            image = copy(image)
            image.saved_mask = None
            vars(image).pop("multiple", None)
        return image

    def editor(self):
        return {str(i): editor_state(c, on) for i, (c, on) in self.states.items()}


@dataclass
class Session:
    records: list[Record]
    algorithm: str
    pin: Optional[int]
    calibration: Optional["Calibration"]

    def web(self):
        return dict(
            message=self.message,
            algorithm=self.algorithm,
            calibration=asdict(self.calibration) if self.calibration else None,
            editors=[row.editor() for row in self.records],
        )

    @property
    def message(self):
        if any(r.legacy for r in self.records):
            return "已恢复旧版参数。旧报告无法核验原图，蒙版按当前照片重新识别，请核对选区。"
        count = sum(r.mask is not None for r in self.records)
        if count:
            return "已恢复调整参数和报告中的月面蒙版"
        return "已恢复处理报告中的调整参数"


def _settings(values):
    from .core import Settings

    if not isinstance(values, dict) or not {"grade", "saturation", "mode"} <= values.keys():
        raise ValueError("请选择完整的 MoonPalette 处理报告 JSON")
    cfg = Settings(**values)
    for key in ("when", "ref_when"):
        stamp = getattr(cfg, key)
        if not isinstance(stamp, str) or len(stamp) > 40:
            raise ValueError("报告中的拍摄时间无效")
        if stamp and datetime.fromisoformat(stamp.replace("Z", "+00:00")).tzinfo is None:
            raise ValueError("报告中的拍摄时间需要 UTC 偏移")
    for key in ("lat", "lon", "ref_lat", "ref_lon"):
        if abs(getattr(cfg, key)) > (90 if key.endswith("lat") else 180):
            raise ValueError("报告中的拍摄地点无效")
    return cfg


def _record(doc, image, ref):
    from .core import Settings

    cfg = _settings(doc.get("settings"))
    if doc.get("size") != list(image.raw.shape[1::-1]) or doc.get("dtype") != str(image.raw.dtype):
        raise ValueError("报告中的原图尺寸或位深不符，请先打开对应原片")
    data = doc.get("restoration")
    mask = None
    reference = doc.get("reference_profile") is not None
    if reference and ref is None:
        raise ValueError("请先载入本报告所用的参考图")
    if data is not None:
        if data.get("format") != FORMAT:
            raise ValueError("不支持此处理报告版本")
        if data["image"] != image.fingerprint:
            raise ValueError("处理报告与当前原片不匹配，请核对照片和导入顺序")
        if data["reference"] != (ref.fingerprint if reference else None):
            raise ValueError("处理报告与当前参考图不匹配")
        if "mask" in data:
            mask = SavedMask(image.fingerprint, unpack(data["mask"], image), cfg.moon_index >= 0)
        elif cfg.moon_only:
            raise ValueError("处理报告缺少月面蒙版")
    elif not doc.get("version") or not doc.get("method"):
        raise ValueError("请选择 MoonPalette 处理报告，后期预设请用「载入后期预设」")
    count = 0
    if cfg.moon_index >= 0:
        moons = mask.moon if mask else image.multiple
        if (
            not moons
            or moons.count < 2
            or moons.count != doc.get("detected_moons")
            or max(discs.targets(cfg)) > moons.count
        ):
            raise ValueError("报告中的月盘数量或编号不匹配")
        count = moons.count
    states = {max(cfg.moon_index, 0): (cfg, True)}
    states.update((c.moon_index, (c, True)) for c in cfg.moon_edits)
    # Additional UI state stores suspended grades and edits parked in unified mode.
    allowed = {str(i) for i in range(count + 1)}
    for key, row in doc.get("editor", {}).items():
        if key not in allowed or type(row["enabled"]) is not bool:
            raise ValueError("报告中的月盘编辑状态无效")
        i, look = int(key), row["look"]
        if not isinstance(look, dict) or set(look) - set(discs.CONTROLS):
            raise ValueError("报告中的调整参数无效")
        if not row["enabled"] and "grade" not in look:
            raise ValueError("报告中缺少已暂停的后期参数")
        stored = Settings(**look)
        if i in states:
            if not row["enabled"]:
                states[i] = replace(states[i][0], grade=stored.grade), False
        elif not i or cfg.moon_index == 0:
            states[i] = stored, row["enabled"]
        else:
            raise ValueError("报告中的月盘设置与选区不符")
    return Record(cfg, mask, states, data is None, reference)


def read(source, images, reference=None):
    """Validate all observations before the caller commits a new workspace."""
    try:
        if isinstance(source, (str, Path)):
            with open(source, "rb") as f:
                source = f.read(LIMIT + 1)
        if isinstance(source, bytes):
            if len(source) > LIMIT:
                raise ValueError("处理报告超过 64 MiB，请检查文件")
            source = json.loads(source)
        if not isinstance(source, dict):
            raise ValueError("请选择 MoonPalette 处理报告 JSON")
        docs = (
            [r["output"] for r in source["observations"]] if "observations" in source else [source]
        )
        if not images or len(docs) != len(images):
            raise ValueError("请按报告中的顺序打开相同数量的原片")
        records = [_record(doc, image, reference) for doc, image in zip(docs, images)]
        if len({r.cfg.mode == "post" for r in records}) != 1:
            raise ValueError("同一组照片不能混合自动校色和仅后期模式")
        joint = source.get("joint") or {}
        algorithm, pin = joint.get("algorithm", "surface"), joint.get("reference")
        if not isinstance(algorithm, str) or (
            pin is not None and (type(pin) is not int or not 0 <= pin < len(records))
        ):
            raise ValueError("报告中的联合校色设置无效")
        manual = [
            r.cfg.calibration
            for r, doc in zip(records, docs)
            if r.cfg.calibration and (len(records) == 1 or not doc.get("source_match"))
        ]
        return Session(records, algorithm, pin, manual[0] if manual else None)
    except (
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        OverflowError,
        RecursionError,
        UnicodeError,
        json.JSONDecodeError,
        zlib.error,
    ) as exc:
        raise ValueError("处理报告格式或蒙版数据无效，原有调整未更改") from exc
