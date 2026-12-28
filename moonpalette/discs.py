"""Compose independently developed lunar discs in the unrotated source canvas."""

import io
import zipfile
from dataclasses import asdict, replace

import cv2
import numpy as np

from . import orientation, selection
from .files import encode_cutout, encode_mask, linear, output_depth, output_extension

# Geometry, profile interpretation and observation metadata belong to the photo.
ANALYSIS = ("auto_align", "remove_sky", "protect", "use_anchor", "spatial", "gradient")
CONTROLS = ANALYSIS + (
    "saturation",
    "sigma",
    "auto_sigma",
    "strength",
    "palette",
    "invert",
    "order",
    "defringe",
    "limb_mode",
    "grade",
    "stretch",
)


def controls(cfg):
    return {key: getattr(cfg, key) for key in CONTROLS}


def validate(cfg, edits):
    """Accept snapshots from the UI or a JSON report, never nested edit trees."""
    if not isinstance(edits, (list, tuple)) or len(edits) > 8:
        raise ValueError("无效的月盘调整列表")
    seen = {cfg.moon_index}
    out = []
    for edit in edits:
        if isinstance(edit, dict):
            if set(edit) - set(CONTROLS) - {"moon_index"}:
                raise ValueError("无效的月盘调整参数")
            edit = type(cfg)(**edit)
        if (
            not isinstance(edit, type(cfg))
            or edit.moon_edits
            or cfg.moon_index <= 0
            or edit.moon_index <= 0
            or edit.moon_index in seen
        ):
            raise ValueError("月盘编号重复或无效")
        seen.add(edit.moon_index)
        out.append(edit)
    return tuple(sorted(out, key=lambda c: c.moon_index))


def report(cfg):
    data = asdict(replace(cfg, moon_edits=()))
    data["moon_edits"] = [
        dict(controls(edit), moon_index=edit.moon_index, grade=asdict(edit.grade))
        for edit in cfg.moon_edits
    ]
    return data


def targets(cfg):
    return sorted([cfg.moon_index, *(c.moon_index for c in cfg.moon_edits)])


def other_jobs(proc, cfg):
    for edit in cfg.moon_edits:
        opt = replace(cfg, moon_edits=(), moon_index=edit.moon_index, **controls(edit))
        # Never replace the active processor's fit or grade caches.
        yield type(proc)(proc.input, proc.ref_input), opt


def preview(proc, cfg, active):
    """Cache the other discs only. Slider drags never refit inactive discs."""
    if not cfg.moon_edits:
        return active
    key = (cfg.analysis_key, cfg.moon_edits)
    cached = getattr(proc, "_other_discs", None)
    if cached is None or cached[0] != key:
        combined = proc.source.rgb.copy()
        labels = proc.input.multiple.labels
        for job, opt in other_jobs(proc, cfg):
            _, image, _ = job.preview(orientation.original(opt))
            np.copyto(combined, image, where=(labels == opt.moon_index)[..., None])
        mask = np.isin(labels, [c.moon_index for c in cfg.moon_edits])
        proc._other_discs = (key, combined, mask)
    _, background, mask = proc._other_discs
    if active.shape != background.shape:
        size = active.shape[1::-1]
        background = cv2.resize(background, size, interpolation=cv2.INTER_AREA)
        mask = cv2.resize(mask.astype("u1"), size, interpolation=cv2.INTER_NEAREST).astype(bool)
    result = active.copy()
    np.copyto(result, background, where=mask[..., None])
    return result


def matte(proc, cfg):
    if not cfg.moon_edits:
        return proc.source.moon.alpha
    moons = proc.input.multiple
    return moons.alpha * np.isin(moons.labels, targets(cfg))


def native(proc, cfg, active, strip, rows, isolated):
    """Copy each disc's already feathered result once, before rotating the canvas."""
    if not cfg.moon_edits:
        return active
    h, w = proc.raw.shape[:2]
    start, stop = (0, h) if rows is None else rows
    for job, opt in other_jobs(proc, cfg):
        f = job.prepare(opt)
        # Only render the native rows intersecting this disc, including the
        # half-pixel interpolation footprint when upscaling the ID plane.
        _, y, _, height = cv2.boundingRect((f.moon.labels == opt.moon_index).astype("u1"))
        scale = h / len(f.moon.labels)
        top = max(start, int((y - 1) * scale))
        bottom = min(stop, int((y + height + 1) * scale) + 1)
        if top >= bottom:
            continue
        alpha = selection.alpha(f, (bottom - top, w), top, h)
        image = job._native(opt, strip, (top, bottom), isolated=isolated)
        np.copyto(active[top - start : bottom - start], image, where=(alpha > 0)[..., None])
    return active


def write_separate(archive, proc, cfg, fmt, prefix, *, bits=None):
    """One straight-alpha original-size file per ID. Unvisited discs use the source."""
    if fmt in ("jpg", "jpeg"):
        raise ValueError("逐盘透明图不支持 JPG，请选择 PNG 或 TIFF")
    bits = output_depth(fmt, bits)
    if cfg.moon_index < 1 or fmt not in ("mask", "png", "tiff", "linear", "cutout", "original"):
        raise ValueError("请在逐个处理模式选择月盘导出格式")
    transform = proc.transform(cfg)
    if np.prod(transform["output_size"]) > 200_000_000:
        raise ValueError("旋转后画布超过 2 亿像素，请缩小原片或使用直角旋转")
    moons = proc.input.multiple
    edits = {c.moon_index: c for c in cfg.moon_edits}
    ext = output_extension(fmt, proc.input.cutout_format)
    for n in range(1, moons.count + 1):
        alpha = selection.alpha(
            proc.source, proc.raw.shape[:2], height=len(proc.raw), matte=moons.select(n).alpha
        )
        alpha = orientation.apply(alpha, transform)
        if fmt == "mask":
            data = encode_mask(alpha, bits)
        else:
            original_srgb = False
            if fmt == "original":
                rgb = proc.input.raw
            elif n == cfg.moon_index:
                rgb = proc._native(replace(cfg, moon_edits=()), 256, None, isolated=True)
            elif n in edits:
                opt = replace(cfg, moon_edits=(), moon_index=n, **controls(edits[n]))
                job = type(proc)(proc.input, proc.ref_input)
                rgb = job._native(opt, 256, None, isolated=True)
            elif proc.encoding == "srgb" and fmt != "linear":
                original_srgb = True
                rgb = proc.raw
            else:
                rgb = np.rint(linear(proc.raw, proc.encoding) * 65535).astype("u2")
            data = encode_cutout(
                orientation.apply(rgb, transform),
                alpha,
                proc.input,
                fmt == "original",
                fmt=fmt,
                srgb_samples=original_srgb,
                bits=bits,
            )
            del rgb
        archive.writestr(f"{prefix}_moon{n}.{ext}", data)
        del data


def export(proc, cfg, fmt, scope="merged", *, bits=None):
    if scope == "merged":
        return proc.export(cfg, fmt, bits=bits)
    if scope == "current":
        return proc.export(replace(cfg, moon_edits=()), fmt, bits=bits)
    if scope != "separate" or cfg.moon_index < 1:
        raise ValueError("无效的月盘导出范围")
    size = np.prod(proc.transform(cfg)["output_size"])
    if size * proc.input.multiple.count * (16 if fmt == "original" else 8) > 640 * 1024**2:
        raise ValueError("分盘导出超过 640 MiB，请用桌面版或逐盘选择当前月盘导出")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
        write_separate(archive, proc, cfg, fmt, "MoonPalette", bits=bits)
    return stream.getvalue()
