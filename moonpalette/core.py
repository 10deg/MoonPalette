"""UI-independent analysis, reusable calibration and strip-wise rendering."""

import math
from dataclasses import dataclass, replace
from typing import NamedTuple, Optional

import cv2
import numpy as np

from . import (
    __version__,
    direction,
    discs,
    eclipse,
    limb,
    limb_geometry,
    limb_reference,
    local,
    optics,
    orientation,
    reports,
    selection,
    smoothing,
    surface,
)
from .analysis import (
    MissingSky,
    Y,
    align,
    analyse,
    framing,
    local_level,
    luminance,
    preview,
    ratios,
    subtract,
)
from .crops import Image, match_source
from .files import InputImage, encode, encode_cutout, encode_mask, linear, load, output_depth, srgb
from .geometry import ephemeris
from .grading import Grade, apply_grade
from .locator import locate
from .matching import fit
from .partial import Calibration, identity, local_fit, post_frame
from .selection import register_disc

# Display-only transforms of [ln(R/G), ln(B/G)], leaving neutral grey fixed.
PALETTES = {
    "neutral": ((1.0, 0.0), (0.0, 1.0)),
    "copper": ((1.22, -0.13), (0.06, 0.94)),
    "ocean": ((0.93, 0.07), (-0.16, 1.18)),
    "mineral": ((1.12, -0.14), (-0.09, 1.08)),
    "pearl": ((0.53, 0.05), (0.05, 0.55)),
    "jade": ((0.92, -0.38), (0.55, 0.81)),
    "iris": ((0.87, 0.66), (-0.48, 1.04)),
    "amber": ((0.75, -0.05), (-0.75, 0.81)),
    "classic": ((1.18, -0.25), (0.26, 1.06)),
}


ORDERS = ("RGB", "RBG", "GRB", "GBR", "BRG", "BGR")
INVERT = ("none", "chroma", "negative", "negative_black")


def style_output(rgb, order, negative):
    """True channel routing on finished RGB. A photographic negative inverts sRGB."""
    if order != "RGB":
        rgb = rgb[..., ["RGB".index(k) for k in order]]
    if negative:
        rgb = linear(1.0 - srgb(rgb), "srgb")
    return np.ascontiguousarray(rgb)


def tone_gain(peak):
    """Monotone midtone stretch, anchored at black and white."""
    return float(np.clip((0.65 / 0.35) * (1 - peak) / max(peak, 1e-6), 1, 8))


@dataclass(frozen=True)
class Settings:
    encoding: str = "auto"
    ref_encoding: str = "auto"
    auto_align: bool = True
    remove_sky: bool = True
    sigma: float = 2.5
    strength: float = 1.0
    saturation: float = 1.0
    use_anchor: bool = True
    protect: bool = True
    spatial: bool = True
    when: str = ""
    ref_when: str = ""
    lat: float = 0.0
    lon: float = 0.0
    ref_lat: float = 0.0
    ref_lon: float = 0.0
    ref_crop: str = "full"
    gradient: str = "auto"
    palette: str = "neutral"
    stretch: bool = False
    defringe: bool = False
    order: str = "RGB"
    invert: str = "none"
    grade: Grade = Grade()
    mode: str = "full"
    calibration: Optional[Calibration] = None
    auto_sigma: bool = True
    orientation: str = "original"
    rotation: float = 0.0
    flip_x: bool = False
    flip_y: bool = False
    limb_mode: str = "adaptive"
    elevation: float = 0.0
    moon_only: bool = False
    # -1 regular image, 0 all confirmed discs, 1..9 one stable disc ID.
    moon_index: int = -1
    moon_edits: tuple = ()

    @classmethod
    def from_preset(cls, path, **overrides):
        """Load transferable edits only. Explicit arguments win over the file."""
        grade, values = Grade.read_preset(path)
        if values:
            for key, steps in (("saturation", 10), ("sigma", 10), ("strength", 100)):
                v = values.get(key, 0)
                if (
                    type(v) not in (int, float)
                    or not 0 <= v <= 12
                    or abs(v * steps - round(v * steps)) > 1e-7
                ):
                    raise ValueError("无效的预设滑块值")
            if not isinstance(values["palette"], str) or values.get(
                "limb_mode", "adaptive"
            ) not in ("adaptive", "optical", "local"):
                raise ValueError("无效的预设配色或月缘修复方案")
            cls(**values)  # Validate even the controls bypassed by post-only mode.
            if overrides.get("mode") == "post":
                values = {k: values[k] for k in ("palette", "invert", "order", "saturation")}
        return cls(**{"grade": grade, **values, **overrides})

    @property
    def analysis_key(self):
        return (
            self.mode,
            self.moon_index,
            self.calibration,
            self.encoding,
            self.ref_encoding,
            self.auto_align,
            self.remove_sky,
            self.use_anchor,
            self.protect,
            self.spatial,
            self.when,
            self.ref_when,
            self.elevation,
            self.lat,
            self.lon,
            self.ref_lat,
            self.ref_lon,
            self.ref_crop,
            self.gradient,
        )

    def __post_init__(self):
        if type(self.moon_index) is not int or not -1 <= self.moon_index <= 9:
            raise ValueError("无效月盘编号")
        if self.moon_index >= 0:
            object.__setattr__(self, "moon_only", True)
        if self.moon_edits != ():
            object.__setattr__(self, "moon_edits", discs.validate(self, self.moon_edits))
        if type(self.elevation) not in (float, int) or not -500 <= self.elevation <= 10000:
            raise ValueError("观测点海拔应在 -500 到 10000 米之间")
        if self.limb_mode not in optics.MODES:
            raise ValueError("未知月缘修复方式")
        if self.orientation not in orientation.MODES:
            raise ValueError("未知定向方式")
        if type(self.rotation) not in (float, int) or not -360 <= self.rotation <= 360:
            raise ValueError("旋转角度须在 -360° 到 360° 之间")
        if self.mode not in ("full", "partial", "post"):
            raise ValueError("未知输入模式")
        if self.calibration is not None:
            if self.mode != "partial":
                raise ValueError("仅局部月面模式可载入整月参数")
            object.__setattr__(self, "calibration", Calibration.parse(self.calibration))
        object.__setattr__(self, "grade", Grade.parse(self.grade))
        for key, limit in [("sigma", 12), ("strength", 1), ("saturation", 12)]:
            if not 0 <= getattr(self, key) <= limit:
                raise ValueError("参数超出范围")
        for key in (
            "auto_align",
            "auto_sigma",
            "remove_sky",
            "use_anchor",
            "protect",
            "spatial",
            "stretch",
            "defringe",
            "flip_x",
            "flip_y",
            "moon_only",
        ):
            if type(getattr(self, key)) is not bool:
                raise ValueError("无效开关")
        if {self.encoding, self.ref_encoding} - {"srgb", "linear", "auto"}:
            raise ValueError("未知输入曲线")
        if self.order not in ORDERS or self.invert not in INVERT:
            raise ValueError("无效的通道顺序或反相模式")
        if self.palette not in PALETTES:
            raise ValueError("未知配色方案")
        if self.gradient not in ("auto", "full", "off"):
            raise ValueError("未知亮度梯度模式")
        if self.ref_crop not in ("full", "left", "right"):
            raise ValueError("无效参考图区域")
        for k in ("lat", "lon", "ref_lat", "ref_lon"):
            if not math.isfinite(getattr(self, k)):
                raise ValueError("无效拍摄位置")


def effective_gain(frame, cfg):
    if not cfg.stretch or cfg.mode == "post":
        return 1.0
    gain = tone_gain(frame.stretch_peak or frame.peak)
    return min(4.0, gain) if cfg.mode == "partial" and cfg.calibration is None else gain


def effective_sigma(model, cfg):
    if not cfg.auto_sigma or cfg.mode == "post":
        return cfg.sigma
    estimate = model.get("smoothing")
    factor = estimate["scale"] if estimate else (model.get("pose") or {}).get("chroma_scale", 1.0)
    return min(12.0, cfg.sigma * factor)


def detail_gain(model, cfg):
    if (
        cfg.mode != "partial"
        or not cfg.auto_sigma
        or not cfg.strength
        or effective_sigma(model, cfg) <= 0.1
    ):
        return 0.0
    return (model.get("pose") or {}).get("detail_gain", 0.0)


def _align_with_halo(clean, offsets, window):
    """Keep the original warp origin for the output strip.

    Some OpenCV builds interpolate a translation with slightly different
    rounding if extra rows precede it. Align the additional context separately
    with overlap for a 5 px displacement and a cubic interpolation kernel.
    """
    if window is None or not offsets.any():
        return align(clean, offsets)
    a, b = window
    out = np.empty_like(clean)
    edge = 8
    if a:
        out[: a + edge] = align(clean[: a + 2 * edge], offsets)[: a + edge]
    if b < len(clean):
        out[b - edge :] = align(clean[b - 2 * edge :], offsets)[edge:]
    lo = edge if a else 0
    hi = b - a - (edge if b < len(clean) else 0)
    out[a + lo : a + hi] = align(clean[a:b], offsets)[lo:hi]
    return out


class ColorLayers(NamedTuple):
    """Linear image and calibrated planes, before the display controls."""

    clean: np.ndarray
    chroma: Optional[np.ndarray] = None
    lum: Optional[np.ndarray] = None
    shadow: Optional[np.ndarray] = None
    highlight: Optional[np.ndarray] = None
    alpha: Optional[np.ndarray] = None


def prepare_strip(
    rgb, mask, frame, model, cfg, scale, start, height, band=None, optical=None, window=None
):
    if cfg.mode == "post":
        return ColorLayers(rgb)
    clean = subtract(rgb, frame.plane, start, height)
    if frame.footer:
        clean[max(0, frame.footer.start(height) - start) :] = 0
    aligned = _align_with_halo(clean, frame.offsets * scale, window)
    lum = luminance(aligned)
    sigma = effective_sigma(model, cfg) * scale
    if cfg.auto_sigma and cfg.mode == "partial" and not cfg.calibration and model.get("pose"):
        c = local.smooth(aligned, lum, sigma)
    else:
        c = ratios(aligned, sigma)
    gain = detail_gain(model, cfg)
    optical_delta = None
    if band is not None:
        width = band.width * scale
        if optical is not None:
            # A local contrast estimate uses neighbouring pixels. Keep its
            # input unmodified so optical changes cannot spread off the arc.
            if gain:
                optical_delta = np.zeros_like(c)
            optics.compensate(
                optical_delta if gain else c,
                aligned,
                lum,
                band.mask,
                frame.peak,
                width,
                optical,
                sigma,
                scale,
                start,
                band.allowed,
            )
    center = np.float32(model["center"])
    target = np.float32(model["target"])
    transform = np.float32(model["matrix"])
    corrected = cv2.transform(c - center, transform.T) + target
    # A spatial polynomial fitted on one disc is not defined on its neighbours.
    if model["field"] and not (cfg.moon_only and frame.moon[1] > 1):
        coeff = np.float32(model["field"])
        x = (np.arange(rgb.shape[1], dtype="f") + 0.5) * 2 / rgb.shape[1] - 1
        y = (np.arange(start, start + len(rgb), dtype="f") + 0.5) * 2 / height - 1
        if model["field_geometry"]:
            cx, cy, rx, ry = model["field_geometry"]
            x, y = (x - cx) / rx, (y - cy) / ry
        across = x[:, None] * coeff[0] + (x * x)[:, None] * coeff[2]
        down = y[:, None] * coeff[1] + (y * y)[:, None] * coeff[4]
        field = across + down[:, None, :] + (y[:, None] * x)[..., None] * coeff[3]
        if len(coeff) >= 9:
            field += (x**3)[:, None] * coeff[5] + (y**3)[:, None, None] * coeff[8]
            field += y[:, None, None] * ((x * x)[:, None] * coeff[6])
            field += (y * y)[:, None, None] * (x[:, None] * coeff[7])
        if len(coeff) >= 10:
            side = (
                model["field_size"] * scale if "field_size" in model else max(height, rgb.shape[1])
            )
            level = local_level(clean, frame.peak, side)
            response = coeff[9]
            if len(coeff) == 12:
                response = response + x[:, None] * coeff[10] + y[:, None, None] * coeff[11]
            field += level[..., None] * response
        corrected += np.clip(field, -0.15, 0.15)
        if model.get("edge_terms"):
            corrected += direction.render(level, side, x, y, model["edge_terms"])
            if model.get("paired_terms"):
                corrected += direction.render(level, side, x, y, model["paired_terms"])
        if model.get("surface_grid"):
            corrected += surface.render(model["surface_grid"], x, y)
    if gain:
        corrected = local.restore(
            corrected, target, lum, sigma, gain, model["pose"]["detail_levels"]
        )
    c += cfg.strength * (corrected - c)
    if optical_delta is not None:
        c += optical_delta + cfg.strength * (
            cv2.transform(optical_delta, transform.T) - optical_delta
        )
    if band is not None and cfg.limb_mode != "optical":
        limb.repair(c, lum, band.mask, frame.peak, width, band.allowed)
        if cfg.limb_mode in ("adaptive", "spectral", "guarded", "ridge"):
            limb.ridges(
                c,
                aligned,
                lum,
                band.mask,
                frame.peak,
                width,
                band.reach * scale,
                scale,
                allowed=band.allowed,
                guarded=cfg.limb_mode in ("adaptive", "spectral", "guarded"),
                spectral=cfg.limb_mode in ("adaptive", "spectral"),
                echo_transform=(
                    np.eye(2, dtype="f") * (1 - cfg.strength) + transform * cfg.strength
                )
                if cfg.limb_mode == "adaptive"
                else None,
                chroma_sigma=sigma,
                pose=model.get("pose"),
                pixel_scale=frame.scale / scale,
                start=start,
            )
    # Taper enhancement at clipped highlights and faint shadows.
    shadow = np.clip((lum / frame.peak - 0.035) / 0.14, 0, 1)
    if cfg.protect:
        # Full colour in dim, well-supported maria. Fade near sky/terminator using
        # neighbourhood signal, to avoid treating individual dark details as noise.
        support = cv2.GaussianBlur(lum, (0, 0), max(0.65, 2.5 * scale))
        shadow = np.clip((support / frame.peak - 0.025) / 0.055, 0, 1)
        shadow *= np.clip(lum / (0.025 * frame.peak), 0, 1)
    highlight = np.clip((1 - rgb.max(2)) / 0.045, 0, 1)
    if cfg.moon_only:
        # The final compositor applies the mask once, after the entire grade.
        return ColorLayers(clean, c, lum, shadow, highlight, None)
    alpha = cv2.GaussianBlur(mask.astype("f"), (0, 0), max(1.0, scale / frame.scale))
    # Smoothstep gives a flat interior, including when saturation is zero.
    alpha = alpha * alpha * (3 - 2 * alpha)
    return ColorLayers(clean, c, lum, shadow, highlight, alpha)


def develop_base(layers, frame, cfg):
    """Apply the look and channel routing, before grading and sky compositing."""
    negative = cfg.invert in ("negative", "negative_black")
    if cfg.mode == "post":
        rgb = layers.clean
        # Standalone colour enhancement is opt-in and does not analyse the moon.
        if cfg.saturation != 1 or cfg.palette != "neutral" or cfg.invert == "chroma":
            y = luminance(rgb)[..., None]
            delta = (rgb - y) * cfg.saturation
            if cfg.palette != "neutral" or cfg.invert == "chroma":
                c = cv2.transform(ratios(rgb, 0), np.float32(PALETTES[cfg.palette]))
                c *= (-1 if cfg.invert == "chroma" else 1) * cfg.saturation
                r, b = cv2.split(np.exp(np.clip(c, -8, 8)))
                g = y[..., 0] / (Y[0] * r + Y[1] + Y[2] * b)
                delta = cv2.merge((r * g, g, b * g)) - y
            cap = np.minimum(
                (1 - y) / np.maximum(delta.max(2, keepdims=True), 1e-8),
                y / np.maximum(-delta.min(2, keepdims=True), 1e-8),
            )
            rgb = np.clip(y + delta * np.minimum(cap, 1), 0, 1)
        return style_output(rgb, cfg.order, negative)
    clean, c, lum, shadow, highlight, alpha = layers
    if cfg.palette != "neutral":
        c = cv2.transform(c, np.float32(PALETTES[cfg.palette]))
    else:
        c = c.copy()
    if cfg.invert == "chroma":
        c *= -1
    if cfg.stretch:
        gain = effective_gain(frame, cfg)
        lum = (gain * lum) / (1 + (gain - 1) * lum)
    c *= (cfg.saturation * shadow * highlight)[..., None]
    np.clip(c, -5, 5, out=c)
    np.exp(c, out=c)
    r, b = cv2.split(c)
    g = lum / (Y[0] * r + Y[1] + Y[2] * b)
    color = cv2.merge([g * r, g, g * b])
    # Desaturate along constant Y until all channels fit. Avoid RGB clipping.
    peak = color.max(2)
    gain = np.minimum(1, (1 - lum) / np.maximum(peak - lum, 1.0e-7))
    color = lum[..., None] + (color - lum[..., None]) * gain[..., None]
    out = color if alpha is None else clean + (color - clean) * alpha[..., None]
    return style_output(np.clip(out, 0, 1), cfg.order, negative)


def black_sky(rgb, frame, start=0, height=None):
    """Composite a graded negative over black, preserving the cached RGB base."""
    h, w = rgb.shape[:2]
    matte = frame.preview_matte((h, w)) if height is None else frame.negative_matte
    if matte is None:
        return rgb
    matte = selection.band(matte, (h, w), start, height)
    return rgb * matte[..., None]


def restore_footer(image, frame, start=0, height=None, original=None):
    """Restore the source after all grading, before any canvas rotation."""
    if not frame.footer:
        return image
    top = max(0, frame.footer.start(height or len(image)) - start)
    if top >= len(image):
        return image
    if original is None:
        original = frame.rgb
        if original.shape != image.shape:
            original = cv2.resize(original, image.shape[1::-1], interpolation=cv2.INTER_AREA)
    # A no-op grade can return a cached base shared by multiple looks.
    result = image.copy()
    result[top:] = original[top:]
    return result


def composite(image, frame, cfg, start=0, height=None, original=None):
    if not cfg.moon_only:
        return restore_footer(image, frame, start, height, original)
    if original is None:
        original = frame.rgb
        if original.shape != image.shape:
            original = cv2.resize(original, image.shape[1::-1], interpolation=cv2.INTER_AREA)
    alpha = selection.alpha(frame, image.shape[:2], start, height).astype("f") / 65535
    result = original + (image - original) * alpha[..., None]
    # Preserve the exact straight-alpha result in the opaque interior.
    # Subtracting and adding the background can otherwise shift uint16 rounding.
    np.copyto(result, image, where=(alpha == 1)[..., None])
    return result


def finish(base, frame, cfg, start=0, height=None, original=None, *, isolated=False):
    # A lifted curve endpoint must never brighten a masked sky pixel.
    image = apply_grade(base, cfg.grade)
    if cfg.invert == "negative_black":
        image = black_sky(image, frame, start, height)
    return image if isolated else composite(image, frame, cfg, start, height, original)


def develop(layers, frame, cfg, start=0, height=None, original=None):
    return finish(develop_base(layers, frame, cfg), frame, cfg, start, height, original)


class Processor:
    """Retain calibration when only display controls change. Input RGB arrays stay immutable."""

    def __init__(self, raw: np.ndarray, reference: Optional[np.ndarray] = None):
        self.input = raw if isinstance(raw, InputImage) else InputImage(raw)
        self.ref_input = (
            reference
            if reference is None or isinstance(reference, InputImage)
            else InputImage(reference)
        )
        self.raw = self.input.raw
        self._key = None

    @classmethod
    def from_files(cls, source, reference=None):
        return cls(load(source), load(reference) if reference is not None else None)

    def restore_report(self, source):
        """Return a new processor and settings, leaving this preview untouched."""
        row = reports.read(source, [self.input], self.ref_input).records[0]
        return Processor(row.image(self.input), self.ref_input if row.reference else None), row.cfg

    def calibration_frame(self, frame, pose):
        """Override to restrict valid training samples after geometric registration."""
        return frame

    def prepare_auto(self, cfg):
        """Fit this observation once and return the concrete settings for all later renders."""
        settings, crop = self.plan_auto(cfg)
        return self.prepare_crop(settings, crop) if crop is not None else settings

    def plan_auto(self, cfg):
        """Fit discs first. Keep crops decoded until the batch's final disc models are ready."""
        if cfg.mode == "post" or self.ref_input is not None:
            self.prepare(cfg)
            return cfg, None
        # Convert ICC data and build the linear preview only once, even when
        # the preliminary framing estimate needs correction.
        resolved = self.input.resolve(cfg.encoding)
        image = preview(*resolved)
        if cfg.moon_index >= 0 or framing(self.input.photograph(image)) == "full":
            full = replace(cfg, mode="full", calibration=None)
            try:
                frame = self._prepare(full, resolved, image)
            except MissingSky:
                pass
            else:
                # A black border around a crop can mimic sky. A rectangular footprint
                # or a registered disc far larger than the frame resolves that ambiguity.
                _, _, width, height = cv2.boundingRect(frame.body)
                rectangular = frame.body.sum() > 0.94 * width * height
                pose = self.model.get("pose")
                oversized = pose and 2 * pose["radius_px"] > 1.1 * max(resolved[0].shape[:2])
                if not rectangular and not oversized:
                    return full, None
        return replace(cfg, mode="partial"), Image(*resolved, image)

    def prepare_crop(self, cfg, crop, discs=()):
        match = match_source(crop, discs) if discs and cfg.calibration is None else None
        if match:
            cfg = replace(cfg, calibration=match[0].calibration)
        self._prepare(cfg, (crop.raw, crop.encoding), crop.preview, match)
        return cfg

    def prepare(self, cfg):
        return self._prepare(cfg)

    def _prepare(self, cfg, resolved=None, image=None, match=None):
        if cfg.moon_edits and (
            not self.input.multiple or cfg.moon_edits[-1].moon_index > self.input.multiple.count
        ):
            raise ValueError("月盘编号超出识别范围")
        key = cfg.analysis_key
        # An explicit manual load can supply the same profile previously found
        # in a group, but it must not retain that group's pose or source index.
        if (
            self._key != key
            or match is not None
            or (resolved is not None and self.model.get("source_match"))
        ):
            raw, enc = resolved if resolved is not None else self.input.resolve(cfg.encoding)
            moons = None
            if cfg.moon_index >= 0:
                if self.input.multiple is None:
                    raise ValueError("未确认多个独立月盘，请重新导入照片")
                moons = self.input.multiple.select(cfg.moon_index)
            if self.ref_input is not None and cfg.mode != "full":
                raise ValueError("参考图匹配仅用于整月模式")
            if cfg.mode == "post":
                src = post_frame(raw, enc, self.input.footer)
            else:
                src = analyse(
                    raw,
                    enc,
                    cfg.auto_align and match is None,
                    cfg.remove_sky,
                    cfg.protect,
                    partial=cfg.mode == "partial",
                    rgb=image,
                    footer=self.input.footer,
                    focus=moons.labels == cfg.moon_index if cfg.moon_index > 0 else None,
                )
            src.eclipse = self.input.eclipse
            if src.eclipse:
                src.notes.append(eclipse.NOTES[src.eclipse])
                if cfg.mode != "post":
                    eclipse.extend_shadow(src)
            if cfg.encoding == "auto" and self.input.warning:
                src.notes.append(self.input.warning)
            pose = ref_pose = ref = None
            if (
                cfg.mode != "post"
                and not cfg.calibration
                and (cfg.use_anchor or self.ref_input is not None)
            ):
                locate_fn = locate if cfg.mode == "partial" else register_disc
                pose = locate_fn(
                    src, ephemeris(cfg.when, cfg.lat, cfg.lon, cfg.elevation) if cfg.when else None
                )
                if cfg.when and not pose and cfg.mode == "full":
                    src.notes.append("未能可靠定位月面，改用图像特征")
            if self.ref_input is not None:
                other, ref_enc = self.ref_input.resolve(cfg.ref_encoding)
                if cfg.ref_crop != "full":
                    mid = other.shape[1] // 2
                    other = other[:, :mid] if cfg.ref_crop == "left" else other[:, mid:]
                ref = analyse(
                    other,
                    ref_enc,
                    cfg.auto_align,
                    cfg.remove_sky,
                    cfg.protect,
                    footer=self.ref_input.footer,
                )
                if cfg.ref_encoding == "auto" and self.ref_input.warning:
                    ref.notes.append(self.ref_input.warning)
                if pose or cfg.ref_when:
                    ref_pose = register_disc(
                        ref,
                        ephemeris(cfg.ref_when, cfg.ref_lat, cfg.ref_lon) if cfg.ref_when else None,
                    )
                if cfg.when and not ref_pose:
                    src.notes.append("参考图无有效星历定位，改用图像特征")
            src = self.calibration_frame(src, pose)
            if cfg.mode == "post":
                model = identity(src)
            elif cfg.calibration:
                model = cfg.calibration.transfer(
                    src, raw.shape, cfg.spatial, origin=match[1] if match else None
                )
            else:
                model = fit(
                    src,
                    ref,
                    cfg.use_anchor and (cfg.mode == "full" or pose is not None),
                    spatial=cfg.spatial,
                    gradient=cfg.gradient,
                    pose=pose,
                    ref_pose=ref_pose,
                )
                if cfg.mode == "partial":
                    model = local_fit(src, model)
                    model["confidence"] = local.assess(src, pose, model)
            self.raw, self.encoding = raw, enc
            self.model = dict(model, pose=pose, reference_pose=ref_pose)
            if match:
                match[0].inherit(src, self.model, match[1], raw.shape)
                self.model["smoothing"] = match[0].model.get("smoothing")
            elif cfg.mode != "post" and not cfg.calibration:
                self.model["smoothing"] = smoothing.estimate(
                    raw, enc, src, pose, cfg.mode == "partial"
                )
            src.moon_pose = self.model.get("pose")
            if moons is not None:
                src.moon = moons
            elif self.input.saved_mask:
                src.moon = self.input.saved_mask.moon
            self.source = src
            self._optical = None
            self._arc = None
            self._arc_checked = False
            self._key = key
        return self.source

    def calibration(self, cfg):
        if cfg.mode != "full" or self.ref_input is not None:
            raise ValueError("只可从整月单图导出参数")
        return Calibration.extract(self.prepare(cfg), self.model, self.raw.shape)

    def limb_arc(self, cfg):
        if cfg.mode == "post" or not cfg.defringe:
            return None
        f = self.prepare(cfg)
        if not self._arc_checked:
            self._arc = limb_geometry.detect(f, self.model.get("pose"))
            self._arc_checked = True
        return self._arc

    def optical_profile(self, cfg):
        arc = self.limb_arc(cfg)
        if arc is None or cfg.limb_mode == "local":
            return None
        f = self.prepare(cfg)
        if self._optical is None:
            self._optical = optics.fit(
                *optics.measure(self.raw, self.encoding, f, self.model.get("pose"), arc)
            )
        return self._optical

    def transform(self, cfg):
        self.prepare(cfg)
        pose = self.input.multiple.pose if cfg.moon_index > 0 else self.model.get("pose")
        return orientation.plan(cfg, pose, self.raw.shape)

    def disc_labels(self, cfg, shape=None):
        """Preview-only ID plane in the same orientation as the displayed photo."""
        if cfg.moon_index < 0:
            return None
        labels = self.prepare(cfg).moon.labels
        if shape and shape != labels.shape:
            labels = cv2.resize(labels, shape[::-1], interpolation=cv2.INTER_NEAREST)
        return orientation.apply(labels, self.transform(cfg), labels=True)

    def report(self, cfg, *, portable=True):
        f = self.prepare(cfg)
        transform = self.transform(cfg)
        model = dict(self.model)
        profile = self.optical_profile(cfg)
        sigma = effective_sigma(model, cfg)
        diagnostics = profile.report(sigma) if profile is not None else None
        arc = self.limb_arc(cfg)
        band = arc.band(f, sigma) if arc else None
        if cfg.defringe and cfg.mode != "post" and arc is None:
            model["warnings"] = model["warnings"] + [limb_geometry.SKIPPED]
        if diagnostics and not diagnostics["active"]:
            fallback = (
                "跳过光学补偿，仍按所选模式检查邻色"
                if cfg.limb_mode != "optical"
                else "未作月缘修复"
            )
            model["warnings"] = model["warnings"] + ["未检出可靠月缘光学差异，" + fallback]
        if transform["warning"]:
            model["warnings"] = model["warnings"] + [transform["warning"]]
        if cfg.moon_only and not f.moon[1]:
            model["warnings"] = model["warnings"] + ["无法确认月面，已保留原图"]
        doc = dict(
            eclipse=f.eclipse,
            monochrome=self.input.monochrome,
            detected_moons=self.input.multiple.count if cfg.moon_index >= 0 else None,
            selected_moons=f.moon[1] + len(cfg.moon_edits) if cfg.moon_only else None,
            cutout_format=self.input.cutout_format,
            orientation=transform,
            optics=diagnostics,
            limb_arc=arc.report() if arc else None,
            version=__version__,
            settings=discs.report(cfg),
            tone_gain=effective_gain(f, cfg),
            stretch_peak=f.stretch_peak or f.peak,
            detail_cap=detail_gain(self.model, cfg) * cfg.strength,
            chroma_sigma_px=effective_sigma(self.model, cfg) if cfg.mode != "post" else 0.0,
            palette_matrix=PALETTES[cfg.palette],
            limb_reference=(
                ("svs_polar" if cfg.limb_mode in ("adaptive", "spectral") else "svs_local")
                if limb_reference.usable(model.get("pose"))
                else "image_only"
            )
            if band is not None and cfg.limb_mode in ("adaptive", "spectral", "guarded")
            else None,
            ridge_depth_px=band.reach
            if band is not None and cfg.limb_mode in ("adaptive", "spectral", "guarded", "ridge")
            else 0,
            limb_width_px=band.width if band else 0,
            input_profile=self.input.description(cfg.encoding),
            protected_footer_rows=f.footer.height - f.footer.top if f.footer else 0,
            reference_profile=self.ref_input.description(cfg.ref_encoding)
            if self.ref_input
            else None,
            size=list(self.raw.shape[1::-1]),
            dtype=str(self.raw.dtype),
            sky_plane=f.plane.tolist(),
            peak=f.peak,
            shifts_px=f.offsets.tolist(),
            alignment_patches=f.counts,
            valid_fraction=float(f.valid.mean()),
            **model,
        )
        if portable:
            doc["restoration"] = reports.pack(self, cfg)
        return doc

    def preview_layers(self, cfg):
        f = self.prepare(cfg)
        arc = self.limb_arc(cfg)
        return prepare_strip(
            f.rgb,
            f.coverage,
            f,
            self.model,
            cfg,
            f.scale,
            0,
            len(f.body),
            band=arc.band(f, effective_sigma(self.model, cfg)) if arc else None,
            optical=self.optical_profile(cfg),
        )

    def preview(self, cfg):
        layers = self.preview_layers(cfg)
        f = self.source
        return self.orient_preview(cfg, f.rgb, develop(layers, f, cfg), f.valid)

    def orient_preview(self, cfg, before, after, valid):
        transform = self.transform(cfg)
        after = discs.preview(self, cfg, after)
        return tuple(orientation.apply(a, transform) for a in (before, after, valid))

    def render(self, cfg, strip=256, *, rows=None):
        """Intervals refer to rows in the final output canvas."""
        transform = self.transform(cfg)
        if not transform["changed"]:
            return self._native(cfg, strip, rows)
        w, h = transform["output_size"]
        if w * h > 200_000_000:
            raise ValueError("旋转后画布超过 2 亿像素，请缩小原片或使用直角旋转")
        top, bottom = rows if rows is not None else (0, h)
        if not 0 <= top < bottom <= h:
            raise ValueError("无效渲染范围")
        return orientation.apply(self._native(cfg, strip, None), transform)[top:bottom]

    def encode_render(self, cfg, rgb, fmt, *, bits=None):
        """Encode a full render, preserving untouched sRGB samples exactly."""
        transform = self.transform(cfg)
        if cfg.moon_only and fmt in ("png", "tiff", "jpg", "jpeg") and self.encoding == "srgb":
            # A linear uint16 round trip loses up to six sRGB codes near
            # black. Restore original codes when no resampling is required.
            matrix = np.asarray(transform["matrix"])
            if np.array_equal(matrix, matrix.round()):
                alpha = self.export_alpha(cfg)
                background = orientation.apply(self.raw, transform)
                return encode(
                    rgb,
                    fmt,
                    background=background,
                    alpha=orientation.apply(alpha, transform),
                    bits=bits,
                )
        return encode(rgb, fmt, bits=bits)

    def export_alpha(self, cfg):
        return selection.alpha(
            self.source, self.raw.shape[:2], height=len(self.raw), matte=discs.matte(self, cfg)
        )

    def export(self, cfg, fmt, *, bits=None):
        bits = output_depth(fmt, bits)
        if fmt not in ("mask", "cutout", "original"):
            return self.encode_render(cfg, self.render(cfg), fmt, bits=bits)
        transform = self.transform(cfg)
        w, h = transform["output_size"]
        if w * h > 200_000_000:
            raise ValueError("旋转后画布超过 2 亿像素，请缩小原片或使用直角旋转")
        if not self.source.moon[1]:
            raise ValueError("无法确认月面，未导出蒙版或透明图")
        alpha = self.export_alpha(cfg)
        alpha = orientation.apply(alpha, transform)
        if fmt == "mask":
            return encode_mask(alpha, bits)
        if fmt == "original":
            rgb = self.input.raw
        else:
            rgb = self._native(replace(cfg, moon_only=True), 256, None, isolated=True)
        return encode_cutout(
            orientation.apply(rgb, transform), alpha, self.input, fmt == "original", bits=bits
        )

    def _native(self, cfg, strip, rows, *, isolated=False):
        f = self.prepare(cfg)
        h, w = self.raw.shape[:2]
        sigma = effective_sigma(self.model, cfg)
        if (
            cfg.auto_sigma
            and cfg.mode == "partial"
            and not cfg.calibration
            and self.model.get("pose")
        ):
            sigma *= local.BROAD_FACTOR
        margin = 10 + math.ceil(4 * max(sigma, 1 / f.scale))
        if detail_gain(self.model, cfg):
            margin += local.detail_radius(effective_sigma(self.model, cfg))
        if len(self.model["field"]) >= 10:
            margin = max(
                margin, 4 + math.ceil(4 * max(h, w, self.model.get("field_size", 0)) / 360)
            )
        mask = cv2.resize(f.coverage, (w, h), interpolation=cv2.INTER_NEAREST)
        optical = self.optical_profile(cfg)
        arc = self.limb_arc(cfg)
        band = arc.band(f, effective_sigma(self.model, cfg), (w, h)) if arc else None
        context = 0
        if band is not None:
            context = math.ceil(2 * band.width)
            if cfg.limb_mode in ("adaptive", "spectral", "guarded", "ridge"):
                context = max(
                    math.ceil(band.reach) + 2,
                    math.ceil(5 * band.width) + max(28, math.ceil(4 * sigma) + 8),
                )
        top, bottom = rows if rows is not None else (0, h)
        if not 0 <= top < bottom <= h or strip <= 0:
            raise ValueError("无效渲染范围")
        out = np.empty((bottom - top, w, 3), dtype="uint16")
        # Snap to export strip boundaries so native crops have identical rounding.
        for i in range(top // strip * strip, bottom, strip):
            j = min(h, i + strip)
            pad = max(context, margin)
            a, b = max(0, i - pad), min(h, j + pad)
            window = (max(0, i - margin) - a, min(h, j + margin) - a) if pad > margin else None
            rgb = linear(self.raw[a:b], self.encoding)
            layers = prepare_strip(
                rgb,
                mask[a:b],
                f,
                self.model,
                cfg,
                1.0,
                a,
                h,
                band.strip(a, b) if band else None,
                optical,
                window,
            )
            piece = finish(develop_base(layers, f, cfg), f, cfg, a, h, rgb, isolated=isolated)
            first, last = max(i, top), min(j, bottom)
            out[first - top : last - top] = np.rint(piece[first - a : last - a] * 65535)
        return discs.native(self, cfg, out, strip, rows, isolated)
