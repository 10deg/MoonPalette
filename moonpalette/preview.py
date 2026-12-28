"""Reusable rendering and joint fitting for native and web workspaces."""

from dataclasses import replace

import cv2
import numpy as np

from . import discs as disc_layers
from . import limb_geometry, orientation
from .core import ColorLayers, develop, develop_base, finish
from .crops import Disc
from .files import srgb
from .grading import Grade
from .joint import InsufficientCoverage, JointResult, calibrate


def display(rgb):
    return np.rint(255 * srgb(rgb)).astype("uint8")


def display_variant(proc, cfg, active, transform):
    """Show a candidate look on the active disc alongside all saved edits."""
    return display(orientation.apply(disc_layers.preview(proc, cfg, active), transform))


class PreviewCache:
    """Keep calibrated planes for just the active photo, even in a large batch."""

    def __init__(self):
        self.model = None
        self.edge = None

    @staticmethod
    def key_for(cfg):
        return (cfg.sigma, cfg.auto_sigma, cfg.strength, cfg.defringe, cfg.limb_mode, cfg.moon_only)

    def layers(self, proc, cfg, *, small=False):
        proc.prepare(cfg)
        key = self.key_for(cfg)
        # A new fit replaces model, including when a joint solution replaces a single fit.
        if self.model is not proc.model or self.key != key:
            self.full = proc.preview_layers(cfg)
            self.model, self.key, self.small = proc.model, key, None
        if not small:
            return self.full
        if self.small is None:
            self.small = reduced_layers(self.full, 320)
        return self.small


def reduced_layers(layers, limit):
    h, w = layers.clean.shape[:2]
    scale = min(1.0, limit / max(w, h))
    if scale == 1:
        return layers
    size = max(1, round(w * scale)), max(1, round(h * scale))
    return ColorLayers(
        *(
            cv2.resize(a, size, interpolation=cv2.INTER_AREA) if a is not None else None
            for a in layers
        )
    )


def film_preview(proc, cfg, cache):
    """Only keep a small proxy per inactive photo. Never use it for the main canvas or export."""
    frame = proc.prepare(cfg)
    key = cache.key_for(cfg)
    old = getattr(proc, "_film", None)
    if old is None or old[0] is not proc.model or old[1] != key:
        if cache.model is proc.model and cache.key == key:
            layers = reduced_layers(cache.full, 144)
        else:
            layers = reduced_layers(proc.preview_layers(cfg), 144)
        raw = cv2.resize(frame.rgb, layers.clean.shape[1::-1], interpolation=cv2.INTER_AREA)
        proc._film = (proc.model, key, layers, raw)
    _, _, layers, raw = proc._film
    transform = proc.transform(cfg)
    before = orientation.apply(raw, transform)
    after = orientation.apply(
        disc_layers.preview(proc, cfg, develop(layers, frame, cfg)), transform
    )
    return before, after


def graded_preview(proc, cfg, cache=None):
    # Per-observation cache. Changing a grade must not refit or repeat alignment.
    base = replace(orientation.original(cfg), grade=Grade(), moon_edits=())
    if base.invert == "negative_black":
        base = replace(base, invert="negative")
    last = getattr(proc, "_studio_base", None)
    if last is None or last[0] != base or last[1] is not getattr(proc, "model", None):
        layers = cache.layers(proc, base) if cache else proc.preview_layers(base)
        image = develop_base(layers, proc.source, base)
        proc._studio_base = (base, proc.model, image)
    else:
        image = last[2]
    frame = proc.source
    return proc.orient_preview(cfg, frame.rgb, finish(image, frame, cfg), frame.valid)


def appearance(original, cfg):
    """Only the display controls may change after a successful fit."""
    return replace(
        original,
        orientation=cfg.orientation,
        rotation=cfg.rotation,
        flip_x=cfg.flip_x,
        flip_y=cfg.flip_y,
        saturation=cfg.saturation,
        sigma=cfg.sigma,
        auto_sigma=cfg.auto_sigma,
        strength=cfg.strength,
        palette=cfg.palette,
        invert=cfg.invert,
        order=cfg.order,
        defringe=cfg.defringe,
        limb_mode=cfg.limb_mode,
        grade=cfg.grade,
        stretch=cfg.stretch,
        moon_only=cfg.moon_only,
    )


def edge_sample(proc, cfg, side, cache=None):
    """Pair of actual native TIFF render crops, aligned to the user's image axes."""
    f = proc.prepare(cfg)
    h, w = proc.raw.shape[:2]
    enabled_cfg = replace(cfg, defringe=True)
    arc = proc.limb_arc(enabled_cfg)
    if arc is None:
        return dict(unavailable=limb_geometry.SKIPPED)
    xx, yy = arc.xy.T
    cx, cy = xx - arc.center[0], yy - arc.center[1]
    norm = np.maximum(1, np.hypot(cx, cy))
    directions = {"top": (0, -1), "right": (1, 0), "bottom": (0, 1), "left": (-1, 0)}
    pose = proc.model.get("pose")
    if pose:
        axis = np.asarray(pose["transform"])[:, 1]
        directions["south"] = axis / np.linalg.norm(axis)
        directions["north"] = -directions["south"]
    elif side in ("south", "north"):
        raise ValueError("需要可靠的月面定位才能检查极区")
    targets = {}
    if arc.clipped:
        # Describe the arc in image coordinates even if its centre is off-screen.
        horizontal = np.ptp(xx) >= np.ptp(yy)
        order = np.argsort(xx if horizontal else yy)
        targets["middle"] = order[len(order) // 2]
        if max(np.ptp(xx), np.ptp(yy)) / f.scale > 180:
            targets["left" if horizontal else "top"] = order[len(order) // 8]
            targets["right" if horizontal else "bottom"] = order[-1 - len(order) // 8]
    for name, (dx, dy) in directions.items():
        if arc.clipped and name not in ("south", "north"):
            continue
        agreement = (dx * cx + dy * cy) / norm
        k = int(np.argmax(agreement))
        if agreement[k] > 0.90:
            targets[name] = k
    if not targets:
        targets["middle"] = len(xx) // 2
    if side == "auto":
        side = next(iter(targets))
        if not arc.clipped and arc.allowed is not None:
            # Start on the illuminated flank rather than at a thin horn.
            axis = np.array([np.mean(cx / norm), np.mean(cy / norm)])
            if np.linalg.norm(axis) > 0.1:
                side = max(
                    targets,
                    key=lambda key: (
                        (axis[0] * cx[targets[key]] + axis[1] * cy[targets[key]])
                        / norm[targets[key]]
                    ),
                )
    if side in targets:
        k = targets[side]
    elif side in directions:
        # Older clients always request the four compass points.
        dx, dy = directions[side]
        k = int(np.argmax((dx * cx + dy * cy) / norm))
    else:
        raise ValueError("无效月缘方位")
    dx, dy = cx[k] / norm[k], cy[k] / norm[k]
    polar = side in ("south", "north")
    outline = arc.mask
    width, height = (min(360, w), min(220, h)) if polar else (min(240, w), min(156, h))
    left = int(
        np.clip((xx[k] + 0.5) * w / outline.shape[1] - width * (0.5 + 0.20 * dx), 0, w - width)
    )
    top = int(
        np.clip((yy[k] + 0.5) * h / outline.shape[0] - height * (0.5 + 0.20 * dy), 0, h - height)
    )
    data = dict(rect=[left, top, width, height], sides=list(targets), side=side)
    # All seven repair methods share the exact same native "before" crop.
    plain = replace(orientation.original(cfg), defringe=False, limb_mode="adaptive")
    for enabled, key in [(False, "off"), (True, "on")]:
        if not enabled and cache is not None and cache.edge is not None:
            model, settings, rect, crop = cache.edge
            if model is proc.model and settings == plain and rect == data["rect"]:
                data[key] = crop
                continue
        rows = proc.render(
            replace(orientation.original(cfg), defringe=enabled), rows=(top, top + height)
        )
        data[key] = display(rows[:, left : left + width].astype("f") / 65535)
        if not enabled and cache is not None:
            cache.edge = (proc.model, plain, data["rect"], data[key])
    doc = proc.report(enabled_cfg, portable=False)
    data["radius"] = doc["limb_width_px"]
    data["optics"] = doc["optics"]
    data["ridge_depth_px"] = doc["ridge_depth_px"]
    data["limb_reference"] = doc["limb_reference"]
    return data


def studio_batch(jobs, configs, algorithm, reference=None):
    """Route each exposure first, then fit only the eligible discs, in import order."""
    if algorithm not in ("surface", "mixture", "contrast"):
        raise ValueError("请选择基础彩月、跨日期统一或近色保护")
    return process_batch(jobs, configs, algorithm, reference)


def process_batch(jobs, configs, algorithm, reference=None):
    """The desktop research dialog also permits historical solvers."""
    plans = [p.plan_auto(c) for p, c in zip(jobs, configs)]
    settings = [cfg for cfg, _ in plans]
    result = JointResult(jobs, jobs.copy(), settings, dict(independent=True), np.empty((0, 6)))
    _combine_discs(result, algorithm, reference)
    discs = []
    if any(crop is not None and not cfg.calibration for cfg, crop in plans):
        for i, cfg in enumerate(settings):
            if cfg.mode == "full" and cfg.moon_index <= 0:
                disc = Disc.from_job(i, result.calibrated[i])
                if disc is not None:
                    discs.append(disc)
    for i, (cfg, crop) in enumerate(plans):
        if crop is not None:
            settings[i] = jobs[i].prepare_crop(cfg, crop, discs)
    return result


def _combine_discs(result, algorithm, reference=None):
    jobs, settings = result.independent, result.settings
    indices = [
        i
        for i, (job, cfg) in enumerate(zip(jobs, settings))
        if cfg.mode == "full"
        and cfg.moon_index <= 0
        and cfg.spatial
        and job.model["geodetic"]
        and job.model["method"] == "lroc"
    ]
    if len(indices) < 2:
        return
    if reference not in indices:
        reference = None
    if algorithm in ("mixture", "contrast") and any(not settings[i].when for i in indices):
        raise ValueError("请补全参与联合校色的整月照片的拍摄时间，或选择基础彩月")
    try:
        joint = calibrate(
            [jobs[i] for i in indices],
            # Fit the physical model at full strength. The slider scales the render.
            [replace(settings[i], strength=1.0) for i in indices],
            algorithm=algorithm,
            reference=indices.index(reference) if reference is not None else None,
        )
    except InsufficientCoverage:
        for i in indices:
            jobs[i].model["warnings"].append("共同月面覆盖不足，已分别校色。")
        return
    for i, job in zip(indices, joint.calibrated):
        result.calibrated[i] = job
    result.diagnostics = dict(joint.diagnostics, indices=indices)
    if reference is not None:
        # UI and report use import order, including any intervening crops.
        result.diagnostics["reference"] = reference
    result.sites = joint.sites
