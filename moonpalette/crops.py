"""Identify original-scale crops using only images in the current import."""

from dataclasses import dataclass
from functools import cached_property

import cv2
import numpy as np

from .analysis import Frame, luminance
from .files import linear
from .locator import map_pixels
from .partial import Calibration


@dataclass
class Image:
    raw: np.ndarray
    encoding: str
    preview: np.ndarray

    @cached_property
    def gray(self):
        return luminance(self.preview)

    def pixels(self, rows, cols):
        return linear(self.raw[rows, cols], self.encoding)

    def content(self):
        """Exclude added black margins from matching, never from rendering."""
        h, w = self.raw.shape[:2]
        if any(edge.any() for edge in (self.raw[0], self.raw[-1], self.raw[:, 0], self.raw[:, -1])):
            return 0, 0, w, h
        rows = np.flatnonzero(self.raw.any(axis=(1, 2)))
        cols = np.flatnonzero(self.raw.any(axis=(0, 2)))
        if not len(rows) or not len(cols):
            return 0, 0, w, h
        return int(cols[0]), int(rows[0]), int(np.ptp(cols) + 1), int(np.ptp(rows) + 1)


@dataclass
class Disc:
    index: int
    image: Image
    calibration: Calibration
    model: dict
    frame: Frame

    @classmethod
    def from_job(cls, index, job):
        try:
            profile = Calibration.extract(job.source, job.model, job.raw.shape)
        except ValueError:
            # The same eligibility checks apply to exporting a standalone profile.
            return None
        return cls(
            index,
            Image(job.raw, job.encoding, job.source.rgb),
            profile,
            job.model,
            job.source,
        )

    @cached_property
    def overview(self):
        gray = self.image.gray
        factor = min(1, 720 / max(gray.shape))
        if factor == 1:
            return gray
        return cv2.resize(gray, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)

    def exact_origin(self, crop, bounds):
        """A single native RGB sample can narrow a tiny lossless crop to one window."""
        left, top, w, h = bounds
        src = self.image.raw
        if crop.encoding != self.image.encoding or crop.raw.dtype != src.dtype:
            return None
        target = crop.raw[top : top + h, left : left + w]
        u, v = w // 2, h // 2
        pixel = tuple(target[v, u].tolist())
        centers = src[v : v + src.shape[0] - h + 1, u : u + src.shape[1] - w + 1]
        hits = cv2.inRange(centers, pixel, pixel)
        if cv2.countNonZero(hits) != 1:
            return None
        x, y = cv2.minMaxLoc(hits)[3]
        if np.array_equal(target, src[y : y + h, x : x + w]):
            return x - left, y - top
        return None

    def locate(self, crop, bounds):
        """Propose a unique position at low resolution, then verify native RGB."""
        left, top, w, h = bounds
        width, height = self.calibration.width, self.calibration.height
        if w > width or h > height or min(w, h) < 32:
            return None
        base = self.overview
        if min(w * base.shape[1] / width, h * base.shape[0] / height) < 20:
            base = self.image.gray
        sy, sx = height / base.shape[0], width / base.shape[1]
        tw, th = round(w / sx), round(h / sy)
        if min(tw, th) < 10:
            return None
        cy, cx = np.array(crop.gray.shape) / crop.raw.shape[:2]
        region = crop.gray[
            round(top * cy) : round((top + h) * cy),
            round(left * cx) : round((left + w) * cx),
        ]
        if min(region.shape) < 10:
            return None
        template = cv2.resize(region, (tw, th), interpolation=cv2.INTER_AREA)
        if template.std() < 0.001:
            return None
        # Downsampling tiny patches can erase texture or produce competing
        # peaks. Accept a unique lossless match only after checking every pixel.
        if max(w, h) <= 128 and cv2.Laplacian(template, cv2.CV_32F).std() >= 1e-5:
            exact = self.exact_origin(crop, bounds)
            if exact is not None:
                return exact
        scores = cv2.matchTemplate(base, template, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (x, y) = cv2.minMaxLoc(scores)
        if peak < 0.72:
            return None
        scores[max(0, y - 2) : y + 3, max(0, x - 2) : x + 3] = -1
        if scores.max() > peak - 0.025:
            return None

        # A broad albedo pattern can match on different nights. Refine on a
        # textured patch, then check the colour and fine detail across the crop.
        radius = int(np.ceil(2 * max(sx, sy))) + 1
        ox, oy = round((x + tw / 2) * sx - w / 2), round((y + th / 2) * sy - h / 2)
        xmin, xmax = max(0, ox - radius), min(width - w, ox + radius)
        ymin, ymax = max(0, oy - radius), min(height - h, oy + radius)
        size = min(144, w, h)
        detail = np.abs(cv2.Laplacian(template, cv2.CV_32F))
        _, _, _, (u, v) = cv2.minMaxLoc(cv2.blur(detail, (7, 7)))
        dx = int(np.clip(round((u + 0.5) * w / tw - size / 2), 0, w - size))
        dy = int(np.clip(round((v + 0.5) * h / th - size / 2), 0, h - size))
        target = crop.pixels(slice(top + dy, top + dy + size), slice(left + dx, left + dx + size))
        window = self.image.pixels(
            slice(ymin + dy, ymax + dy + size), slice(xmin + dx, xmax + dx + size)
        )
        scores = cv2.matchTemplate(luminance(window), luminance(target), cv2.TM_CCOEFF_NORMED)
        _, peak, _, (px, py) = cv2.minMaxLoc(scores)
        if peak < 0.99:
            return None
        x, y = xmin + px, ymin + py
        step = max(1, max(w, h) // 256)
        rows, cols = np.ogrid[0:h:step, 0:w:step]
        a = crop.pixels(rows + top, cols + left)
        b = self.image.pixels(rows + y, cols + x)
        delta = a - b
        rms = np.sqrt(np.mean(delta**2))
        if rms > min(0.003, 0.02 * a.mean(), 0.075 * luminance(a).std()):
            return None
        # Reject a differently sharpened, noisy or resampled observation even
        # when the low-frequency colour and the geography are almost identical.
        fine = cv2.Laplacian(luminance(target), cv2.CV_32F)
        patch = window[py : py + size, px : px + size]
        error = cv2.Laplacian(luminance(patch), cv2.CV_32F) - fine
        if fine.std() < 1e-5 or error.std() > 0.25 * fine.std():
            return None
        return x - left, y - top

    def inherit(self, frame, model, origin, shape):
        """Map the final disc solution (including any joint corrections) to the crop."""
        # The same native pixels have the same channel shifts and sky pedestal.
        # Express the source sky plane in the crop's normalized coordinates.
        h, w = shape[:2]
        size = np.array([self.calibration.width, self.calibration.height])
        ratio = np.array([w, h]) / size
        center = 2 * np.asarray(origin) / size + ratio - 1
        plane = self.frame.plane
        frame.plane[0] = plane[0] + center @ plane[1:]
        frame.plane[1:] = plane[1:] * ratio[:, None]
        frame.offsets = self.frame.offsets.copy()
        frame.counts = self.frame.counts.copy()
        if model["field"]:
            for name in ("surface_grid", "edge_terms", "paired_terms"):
                if name in self.model:
                    model[name] = self.model[name]
        model["source_match"] = dict(
            index=self.index, origin=origin, joint=bool(self.model.get("joint_applied"))
        )
        pose = self.model["pose"].copy()
        transform = np.array(pose["transform"]) / self.frame.scale
        transform[:, 2] -= origin
        pose.update(transform=(transform * frame.scale).tolist(), branch="source")
        h, w = frame.body.shape
        _, valid, lon, lat = map_pixels(np.array([[(w - 1) / 2, (h - 1) / 2]]), pose)
        if valid[0] and frame.body[h // 2, w // 2]:
            pose["location"] = dict(lon=float(lon[0]), lat=float(lat[0]), center=True)
        model.update(pose=pose, geodetic=True)


def match_source(crop, discs):
    """Ambiguous matches never depend on the order in which files were imported."""
    bounds = crop.content()
    match = None
    for disc in discs:
        origin = disc.locate(crop, bounds)
        if origin is not None:
            if match is not None:
                return None
            match = disc, origin
    return match
