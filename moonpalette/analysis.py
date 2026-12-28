"""Estimate nuisance parameters on bounded-size images and native-resolution patches."""

from dataclasses import dataclass, field
from functools import cached_property
from typing import Optional

import cv2
import numpy as np

from .files import linear
from .seestar import Footer

Y = np.float32([0.2126, 0.7152, 0.0722])


def luminance(rgb):
    return cv2.transform(rgb, Y[None, :])


def local_level(clean, peak, side):
    """Bound low-frequency log luminance to limit colour shifts near shadows."""
    smooth = cv2.GaussianBlur(luminance(clean), (0, 0), max(1.0, side / 360))
    return np.log(np.clip(smooth / peak, 0.09, 0.9) / 0.3)


PREVIEW_LIMIT = 1440


def preview(raw, encoding, limit=PREVIEW_LIMIT):
    h, w = raw.shape[:2]
    s = min(1.0, limit / max(h, w))
    if s == 1:
        return linear(raw, encoding)
    # Downsample after decoding, using a LUT for integer data.
    if encoding == "linear":
        return linear(cv2.resize(raw, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), encoding)
    if raw.dtype == np.float32:
        source = linear(raw, encoding)
    else:
        n = np.iinfo(raw.dtype).max
        lut = np.rint(linear(np.arange(n + 1, dtype=raw.dtype), encoding) * 65535).astype("uint16")
        source = lut[raw]
    return linear(cv2.resize(source, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), "linear")


def sky_field(rgb):
    # Robust fit to dark, low-variance outer cells. Coordinates span [-1, 1].
    small = cv2.resize(rgb, (96, 96), interpolation=cv2.INTER_AREA)
    cells = small.reshape(16, 6, 16, 6, 3).transpose(0, 2, 1, 3, 4)
    level = np.median(cells, axis=(2, 3))
    y, x = np.mgrid[:16, :16].astype("f") / 8 - 0.9375
    lum = luminance(level)
    peak = np.percentile(lum, 99.5)
    outer = np.maximum(abs(x), abs(y)) > 0.72
    dark = np.percentile(lum[outer], 18)
    good = outer & (lum < dark + 0.05 * peak) & (cells.std(axis=(2, 3)).max(2) < 0.014 * peak)
    if good.sum() < 9 or dark > 0.78 * peak:
        return np.zeros((3, 3), "f"), False
    if dark > 0.4 * peak:
        # Daylight sky can be brighter than the lunar contrast. Only accept
        # that pedestal if all four sides show the same quiet background.
        sides = (lum[0], lum[-1], lum[:, 0], lum[:, -1])
        if any(np.percentile(abs(side - dark), 90) > 0.05 * peak for side in sides):
            return np.zeros((3, 3), "f"), False
    basis = np.stack([np.ones_like(x), x, y], -1)[good]
    v = level[good]
    if np.linalg.cond(basis) > 4:
        return np.array([np.median(v, axis=0), [0] * 3, [0] * 3], "f"), True
    keep = np.ones(len(v), bool)
    for _ in range(3):
        plane = np.linalg.lstsq(basis[keep], v[keep], rcond=None)[0]
        err = np.linalg.norm(v - basis @ plane, axis=1)
        keep = err <= max(3 * np.median(err), 0.001 * peak)
    return plane, True


def subtract(rgb, plane, start=0, height=None):
    h, w = rgb.shape[:2]
    rows = (np.arange(start, start + h, dtype="f") + 0.5) * 2 / (height or h) - 1
    cols = (np.arange(w, dtype="f") + 0.5) * 2 / w - 1
    sky = plane[0] + cols[:, None] * plane[1] + rows[:, None, None] * plane[2]
    return np.maximum(rgb - np.maximum(0, sky), 0)


class MissingSky(ValueError):
    """The illuminated surface fills the field. Retry without a sky model."""


def framing(image, *, check_padding=True):
    """Classify framing, not lunar phase, from a bounded linear RGB preview."""
    h, w = image.shape[:2]
    if max(h, w) > 512:
        scale = 512 / max(h, w)
        image = cv2.resize(
            image,
            (max(1, round(w * scale)), max(1, round(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    # A raised or sloping sky can light up every edge of a complete disc.
    plane, ok = sky_field(image)
    level = luminance(subtract(image, plane) if ok else image)
    peak = np.percentile(level, 99.8)
    mask = (level > max(0.065 * peak, 1e-6)).astype("uint8")
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    if count < 2:
        return "partial"
    # Ignore isolated stars and strokes in the margins. Test each side separately
    # so a short cut through a single limb isn't diluted by three dark sides.
    largest = 1 + stats[1:, cv2.CC_STAT_AREA].argmax()
    body = labels == largest
    span = max(stats[largest, cv2.CC_STAT_WIDTH], stats[largest, cv2.CC_STAT_HEIGHT])
    sides = (body[0], body[-1], body[:, 0], body[:, -1])
    if any(edge.sum() >= max(3, 0.06 * min(span, len(edge))) for edge in sides):
        return "partial"
    if check_padding:
        # Added black margins move the original cuts inside the canvas. A
        # quarter moon can have one long straight terminator, but not two.
        x, y, width, height = stats[largest, :4]
        box = body[y : y + height, x : x + width]
        # Resampling can blend a cut over two rows. On small discs the
        # second row can already be a large chord of the true limb.
        depth = 2 if span >= 96 else 1
        cuts = (box, box[::-1], box.T, box.T[::-1])
        lengths = (side[:depth].any(axis=0).sum() for side in cuts)
        if sum(length >= max(6, 0.35 * span) for length in lengths) >= 2:
            return "partial"
    return "full"


def _footprint(lum, threshold):
    binary = (lum > threshold).astype("uint8")
    r = max(1, round(min(lum.shape) / 320))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(binary)
    if n < 2:
        return None, kernel
    return (labels == 1 + stats[1:, 4].argmax()).astype("uint8"), kernel


def disc(rgb, protect=True, *, partial=False):
    lum = luminance(rgb)
    peak = np.percentile(lum, 99.8)
    if peak < 1.0e-5:
        raise ValueError("未检测到有效月面")
    body, kernel = _footprint(lum, (0.035 if protect else 0.075) * peak)
    if body is None:
        raise ValueError("未检测到有效月面")
    if not partial and body.mean() > 0.98:
        raise MissingSky("无法可靠分离月面和天空，请保留月缘外的背景")
    if body.sum() < 256:
        raise ValueError("无法可靠分离月面和天空，请保留月缘外的背景")
    inner = cv2.erode(body, kernel, iterations=2).astype(bool)
    valid = (
        inner
        & (lum > (0.075 if protect else 0.18) * peak)
        & (rgb.max(2) < 0.997)
        & (rgb.min(2) > 0.025 * peak)
    )
    if valid.sum() < 128:
        raise ValueError("可用于校色的亮部过少，请检查曝光或输入曲线")
    return body, valid, float(peak)


def silhouette(body):
    # Do not treat dark craters or gaps surrounded by lunar terrain as sky.
    contours, _ = cv2.findContours(body, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    return cv2.drawContours(np.zeros_like(body), contours, -1, 1, cv2.FILLED)


def render_mask(clean, body, peak):
    """Follow dim terrain connected to the disc, independently of calibration.

    The sample threshold cuts across real shadows. Growing from the existing
    footprint keeps isolated lights out. Reject growth into a raised sky or
    diffuse halo, then fill enclosed crater floors before feathering.
    """
    if body.all():
        return body
    lum = luminance(clean)
    area = cv2.countNonZero(body)
    _, y, w, h = cv2.boundingRect(body)
    seed = (int(body[y].argmax()), y)
    for fraction in (0.003, 0.012, 0.022):
        region = body | (lum > fraction * peak)
        size, _, _, bounds = cv2.floodFill(region, None, seed, 2, flags=8)
        if size <= 1.18 * area and max(bounds[2:]) <= 1.05 * max(w, h):
            return silhouette((region == 2).astype("u1"))
    return silhouette(body)


def shifts(raw, encoding, mask):
    """Measure relative to green. Report the actual translation applied (x right, y down)."""
    h, w = raw.shape[:2]
    m, n = mask.shape
    tile = min(h, w, 384)
    ys, xs = np.nonzero(mask)
    centers = []
    for i in np.linspace(0, len(xs) - 1, min(150, len(xs)), dtype=int):
        a = int(np.clip(xs[i] * w / n - tile // 2, 0, w - tile))
        b = int(np.clip(ys[i] * h / m - tile // 2, 0, h - tile))
        if all(abs(a - u) + abs(b - v) > tile * 0.85 for u, v in centers):
            centers.append((a, b))
    values = [[], []]
    for i in np.linspace(0, len(centers) - 1, min(len(centers), 9), dtype=int):
        a, b = centers[i]
        patch = linear(raw[b : b + tile, a : a + tile], encoding)
        high = patch - cv2.GaussianBlur(patch, (0, 0), 4)
        red, green, blue = cv2.split(high)
        for scores, channel in zip(values, [red, blue]):
            try:
                cc, t = cv2.findTransformECC(
                    green,
                    channel,
                    np.eye(2, 3, dtype="f"),
                    cv2.MOTION_TRANSLATION,
                    (cv2.TERM_CRITERIA_COUNT | cv2.TERM_CRITERIA_EPS, 35, 1e-5),
                    None,
                    5,
                )
                if cc > 0.72 and np.linalg.norm(t[:, 2]) <= 5:
                    scores.append(-t[:, 2])
            except cv2.error:
                continue
    out = np.zeros((2, 2), "f")
    for i, scores in enumerate(values):
        if scores:
            out[i] = np.median(scores, axis=0)
    return out, [len(s) for s in values]


def align(rgb, offsets):
    if not offsets.any():
        return rgb
    result = rgb.copy()
    for ch, (x, y) in zip([0, 2], offsets):
        result[..., ch] = cv2.warpAffine(
            rgb[..., ch],
            np.float32([[1, 0, x], [0, 1, y]]),
            rgb.shape[1::-1],
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )
    return np.clip(result, 0, 1)


def ratios(rgb, sigma):
    smooth = cv2.GaussianBlur(rgb, (0, 0), sigma) if sigma > 0.1 else rgb
    r, g, b = cv2.split(np.maximum(smooth, 1e-7))
    return np.dstack((np.log(r / g), np.log(b / g)))


@dataclass
class Frame:
    rgb: np.ndarray
    plane: np.ndarray
    body: np.ndarray
    valid: np.ndarray
    peak: float
    offsets: np.ndarray
    samples: np.ndarray
    scale: float
    notes: list
    counts: list
    coverage: np.ndarray
    stretch_peak: float = 0.0
    footer: Optional[Footer] = None
    _matte_sizes: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    eclipse: Optional[str] = field(default=None, init=False)
    moon_pose: Optional[dict] = field(default=None, init=False, repr=False, compare=False)

    @cached_property
    def moon(self):
        from .selection import lunar_alpha

        return lunar_alpha(self, self.moon_pose)

    @cached_property
    def negative_matte(self):
        """Coverage of the lunar surface, or None if no exterior sky is visible."""
        body, peak = self.body, self.peak
        end = self.footer.start(len(body)) if self.footer else len(body)
        if self.samples is not None and body[:end].all():
            return None
        lum = luminance(self.rgb)
        if self.plane.any():
            h, w = lum.shape
            a, b, c = self.plane @ Y
            x = (np.arange(w, dtype="f") + 0.5) * (2 / w) - 1
            y = (np.arange(h, dtype="f") + 0.5) * (2 / h) - 1
            lum -= np.maximum(0, a + b * x + c * y[:, None])
        lum, body = lum[:end], body[:end]
        if self.samples is None:
            # Post-only may be a tight crop. Estimating a new sky plane on
            # smooth, dark maria can incorrectly turn them into background.
            peak = np.percentile(lum, 99.8)
            if peak < 1e-5:
                return None
            body, _ = _footprint(lum, 0.035 * peak)
            if body is None or body.all():
                return None
        # Don't punch holes in dark maria or crater floors. Require a patch of
        # genuinely dark exterior connected to a frame edge, even for a crop.
        dark = lum < 0.015 * peak
        sky = (body == 0) & dark
        if sky.sum() < max(32, sky.size * 0.001) or max(
            sky[0].sum(), sky[-1].sum(), sky[:, 0].sum(), sky[:, -1].sum()
        ) < max(6, min(sky.shape) * 0.04):
            return None
        # Recover small gaps open to sky which the calibration mask closed.
        surface = silhouette(body & ~dark)
        # A symmetric blur would turn faint off-limb scatter into a white halo.
        # Keep exact zeros outside and taper only the first few pixels inside.
        distance = cv2.distanceTransform(surface, cv2.DIST_L2, 5)
        distance = cv2.GaussianBlur(distance, (5, 5), 0.7) * surface
        t = np.clip((distance - 0.8) / 1.8, 0, 1)
        matte = t * t * (3 - 2 * t)
        if self.footer:
            matte = np.pad(matte, ((0, len(self.rgb) - end), (0, 0)))
        return matte

    def preview_matte(self, shape):
        """Share the same reduced coverage across palette, mixer and channel cards."""
        matte = self.negative_matte
        if matte is None or matte.shape == shape:
            return matte
        if shape not in self._matte_sizes:
            self._matte_sizes[shape] = cv2.resize(matte, shape[::-1], interpolation=cv2.INTER_AREA)
        return self._matte_sizes[shape]


def analyse(
    raw,
    encoding,
    auto_align,
    remove_sky,
    protect=True,
    *,
    partial=False,
    rgb=None,
    footer=None,
    focus=None,
):
    if rgb is None:
        rgb = preview(raw, encoding)
    scale = max(rgb.shape) / max(raw.shape)
    end = footer.start(len(rgb)) if footer else len(rgb)
    plane, ok = (np.zeros((3, 3), "f"), False) if partial else sky_field(rgb[:end])
    if footer:
        # Sky fitting uses the photograph's coordinates, whereas subtraction
        # and all geometric transforms use the original, uncropped canvas.
        ratio = len(rgb) / end
        plane[0] += (ratio - 1) * plane[2]
        plane[2] *= ratio
    notes = []
    if partial or not remove_sky:
        plane.fill(0)
    elif not ok:
        notes.append("背景样本不足，未扣除天光")
    clean = subtract(rgb, plane)
    # Keep the whole canvas (including unselected discs) for display and
    # compositing. Measure calibration and exposure only on the chosen disc.
    training = clean if focus is None else clean * focus[..., None]
    body, valid, peak = disc(training[:end], protect, partial=partial)
    if footer:
        clean[end:] = 0
        padding = ((0, len(rgb) - end), (0, 0))
        body, valid = np.pad(body, padding), np.pad(valid, padding)
    if not partial and float(plane[0] @ Y) > 0.10 * peak:
        notes.append("估计的天光较亮，请检查暗月海是否变黑。")
    valid &= rgb.max(2) < 0.997
    if valid.sum() < 128:
        raise ValueError("月面过曝，缺少可用色彩样本")
    offsets, counts = np.zeros((2, 2), "f"), [0, 0]
    if auto_align:
        offsets, counts = shifts(raw[: footer.top] if footer else raw, encoding, valid[:end])
        if not min(counts):
            notes.append("部分通道未可靠配准，已保留原位")
    smoothed = ratios(align(clean, offsets * scale), max(1.0, max(rgb.shape) / 520))
    return Frame(
        rgb,
        plane,
        body,
        valid,
        peak,
        offsets,
        smoothed,
        scale,
        notes,
        counts,
        footer=footer,
        coverage=render_mask(clean, body, peak),
    )
