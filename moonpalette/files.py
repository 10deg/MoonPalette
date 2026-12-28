"""RGB file I/O. All colour conversions are explicit and separate from decoding."""

import io
import struct
import zlib
from functools import cached_property
from pathlib import Path

import cv2
import numpy as np
import tifffile
from PIL import Image, ImageCms

from . import seestar


def read(data):
    if isinstance(data, (str, Path)):
        data = Path(data).read_bytes()
    try:
        if data[:2] in (b"II", b"MM"):
            with tifffile.TiffFile(io.BytesIO(data)) as tif:
                page = tif.pages[0]
                gray = page.photometric in (0, 1) and page.samplesperpixel == 1
                if (
                    (not gray and (page.photometric != 2 or page.samplesperpixel != 3))
                    or page.imagewidth * page.imagelength > 100_000_000
                    or len(page.shape) != (2 if gray else 3)
                    or len(tif.pages) > 1
                ):
                    raise ValueError()
                try:
                    a = page.asarray()
                    if gray and page.photometric == 0:
                        a = (1.0 if a.dtype.kind == "f" else np.iinfo(a.dtype).max) - a
                    if page.planarconfig == 2:
                        a = a.transpose(1, 2, 0)
                except (ValueError, KeyError):
                    a = cv2.imdecode(np.frombuffer(data, "u1"), -1)
                    if a is None or a.dtype != page.dtype:
                        raise ValueError()
                    if not gray:
                        a = cv2.cvtColor(a, cv2.COLOR_BGR2RGB)
        else:
            if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8")):
                raise ValueError()
            with Image.open(io.BytesIO(data)) as header:
                gray = header.mode in ("L", "I", "I;16")
                if (
                    not gray and header.mode != "RGB"
                ) or header.width * header.height > 100_000_000:
                    raise ValueError()
            a = cv2.imdecode(np.frombuffer(data, "u1"), -1)
            if a is None or (not gray and (a.ndim != 3 or a.shape[2] != 3)):
                raise ValueError()
            if not gray:
                a = cv2.cvtColor(a, cv2.COLOR_BGR2RGB)
        if gray:
            if a.ndim != 2:
                raise ValueError()
            a = cv2.cvtColor(a, cv2.COLOR_GRAY2RGB)
        if a.dtype not in (np.uint8, np.uint16, np.float32) or min(a.shape[:2]) < 48:
            raise ValueError()
        if a.dtype == np.float32 and not (a.min() >= 0 and a.max() <= 1):
            raise ValueError()
        return a
    except Exception as exc:
        raise ValueError(
            "需要 48 像素以上的单张 RGB 或灰度 TIFF、PNG 或 JPEG（最多 1 亿像素，浮点范围 0–1）"
        ) from exc


def output_extension(fmt, cutout_format):
    if fmt in ("cutout", "original"):
        fmt = cutout_format
    return "png" if fmt in ("mask", "png") else "tif"


def _png(rgb, payload):
    encoded = cv2.imencode(".png", rgb)[1].tobytes()
    # Colour metadata follows the signature and 25-byte IHDR.
    chunk = struct.pack(">I", len(payload) - 4) + payload + struct.pack(">I", zlib.crc32(payload))
    return encoded[:33] + chunk + encoded[33:]


def _srgb16(rgb):
    lut = np.rint(srgb(np.arange(65536, dtype="f") / 65535) * 65535).astype("uint16")
    return lut[rgb]


def _profile():
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _native16(rgb):
    if rgb.dtype == np.uint8:
        return rgb.astype("uint16") * 257
    if rgb.dtype == np.float32:
        return np.rint(rgb * 65535).astype("uint16")
    return rgb


def encode_cutout(rgb, alpha, source, original, *, fmt="cutout", srgb_samples=False):
    """Straight alpha. Preserve native samples/profile for ungraded extracts."""
    tiff = output_extension(fmt, source.cutout_format) == "tif"
    if original:
        profile = source.profile
    elif fmt == "linear":
        profile = None
    else:
        rgb = _native16(rgb) if srgb_samples else _srgb16(rgb)
        profile = _profile() if tiff else None
    if rgb.dtype == np.uint8:
        alpha = np.rint(alpha / 257).astype("u1")
    elif rgb.dtype == np.float32:
        alpha = alpha.astype("f") / 65535
    rgba = cv2.merge((*cv2.split(rgb), alpha))
    rgba[alpha == 0] = 0
    if tiff:
        stream = io.BytesIO()
        tifffile.imwrite(
            stream,
            rgba,
            photometric="rgb",
            extrasamples=["unassalpha"],
            description="linear RGB (sRGB primaries)" if fmt == "linear" else None,
            iccprofile=profile,
            metadata=None,
        )
        return stream.getvalue()
    payload = b"sRGB\0"
    if profile:
        payload = b"iCCPICC\0\0" + zlib.compress(profile)
    elif original and source.encoding == "linear":
        payload = b"gAMA" + struct.pack(">I", 100000)
    return _png(cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGRA), payload)


def encode(rgb, fmt, *, background=None, alpha=None):
    """rgb is always linear uint16. Embed sRGB ICC only on encoded output."""
    if fmt not in ("png", "tiff", "linear"):
        raise ValueError("不支持该导出格式")
    if fmt != "linear":
        rgb = _srgb16(rgb)
        if background is not None:
            np.copyto(rgb, _native16(background), where=(alpha == 0)[..., None])
    if fmt == "png":
        return _png(rgb[..., ::-1], b"sRGB\0")
    stream = io.BytesIO()
    profile = None
    if fmt == "tiff":
        profile = _profile()
    tifffile.imwrite(
        stream,
        rgb,
        photometric="rgb",
        iccprofile=profile,
        metadata=None,
        # TIFF ImageDescription is ASCII. Keep the colour space independent of the UI name.
        description="linear RGB (sRGB primaries)" if fmt == "linear" else "sRGB",
    )
    return stream.getvalue()


def linear(a, encoding):
    x = a.astype("f")
    if a.dtype != np.float32:
        x *= 1 / np.iinfo(a.dtype).max
    if encoding == "srgb":
        return np.where(x <= 0.04045, x / 12.92, ((x + 0.055) / 1.055) ** 2.4)
    if encoding != "linear":
        raise ValueError("请选择线性 RGB 或 sRGB")
    return x


def srgb(x):
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - 0.055)


class InputImage:
    """Keep the original samples for manual overrides; auto reads tagged matrix RGB."""

    def __init__(self, raw, fallback="linear", profile=None, *, capture=None, cutout_format="png"):
        self.cutout_format = cutout_format
        self.profile = profile
        self.raw = raw
        self._capture = capture
        self.encoding = fallback
        self.label = "未标记"
        self.warning = None
        self.convert = None
        if profile:
            try:
                cms = ImageCms.ImageCmsProfile(io.BytesIO(profile))
                self.label = ImageCms.getProfileDescription(cms).strip()[:100]
                self.encoding, self.convert = matrix_profile(cms, profile)
            except (
                ValueError,
                TypeError,
                AttributeError,
                IndexError,
                KeyError,
                struct.error,
                OSError,
                RuntimeError,
                ArithmeticError,
                np.linalg.LinAlgError,
            ):
                self.warning = "ICC 不支持或已损坏，已按格式推定曲线，请检查输入"
                self.encoding = fallback

    @cached_property
    def eclipse_preview(self):
        # Bound the preflight cost even for 100 MP frames. No calibration
        # or white balance may precede the blood-moon confirmation.
        rgb = self.photograph(self.raw)
        scale = min(1, 512 / max(rgb.shape[:2]))
        if scale < 1:
            rgb = cv2.resize(
                rgb,
                (max(1, round(rgb.shape[1] * scale)), max(1, round(rgb.shape[0] * scale))),
                interpolation=cv2.INTER_AREA,
            )
        return linear(rgb, "linear" if self.encoding == "linear" else "srgb")

    @cached_property
    def eclipse(self):
        from .eclipse import detect

        return detect(self.eclipse_preview)

    @cached_property
    def monochrome(self):
        # Inspect original channel values before ICC conversion, resampling
        # or alignment. Ignore black sky, clipped highlights and the footer.
        rgb = self.photograph(self.raw)
        step = max(1, max(rgb.shape) // 768)
        pixels = linear(rgb[::step, ::step], "linear")
        high = pixels.max(axis=2)
        lit = (high > max(1e-5, 0.1 * np.percentile(high, 99.9))) & (high < 0.998)
        if lit.sum() < 32:
            return bool(np.all(np.ptp(pixels, axis=2) == 0))
        delta = np.ptp(pixels[lit], axis=1)
        return bool(np.mean(delta <= 2 / 65535) >= 0.985 and np.percentile(delta, 99) < 0.004)

    @cached_property
    def multiple(self):
        from .selection import discover

        return discover(self)

    @cached_property
    def footer(self):
        return seestar.footer(self.raw)

    @cached_property
    def capture(self):
        return self._capture or seestar.footer_capture(self.raw, self.footer)

    def photograph(self, image):
        return image[: self.footer.start(len(image))] if self.footer else image

    def resolve(self, choice):
        if choice == "auto":
            if self.convert is not None:
                levels, matrix = self.convert
                result = np.empty(self.raw.shape, "f")
                for i in range(0, len(result), 256):
                    piece = self.raw[i : i + 256]
                    if piece.dtype != np.uint16:
                        piece = np.rint(linear(piece, "linear") * 65535).astype("uint16")
                    rgb = cv2.merge([levels[j][ch] for j, ch in enumerate(cv2.split(piece))])
                    result[i : i + 256] = np.clip(cv2.transform(rgb, matrix), 0, 1)
                return result, "linear"
            return self.raw, self.encoding
        return self.raw, choice

    def description(self, choice):
        return dict(
            icc=self.label,
            detected=self.encoding,
            applied=self.encoding if choice == "auto" else choice,
        )


def load(data):
    if isinstance(data, (str, Path)):
        data = Path(data).read_bytes()
    raw = read(data)
    if data[:2] in (b"II", b"MM"):
        with tifffile.TiffFile(io.BytesIO(data)) as tif:
            tag = tif.pages[0].tags.get(34675)
            capture = seestar.fits_capture(tif.pages[0].description)
            return InputImage(
                raw, "linear", tag.value if tag else None, capture=capture, cutout_format="tiff"
            )
    with Image.open(io.BytesIO(data)) as image:
        fallback = "linear" if image.info.get("gamma") == 1 and "srgb" not in image.info else "srgb"
        capture = seestar.jpeg_capture(image) if image.format == "JPEG" else None
        return InputImage(raw, fallback, image.info.get("icc_profile"), capture=capture)


def tone_curve(tag, x):
    """Sample ICC curveType or parametricCurveType without reducing to 8-bit."""
    if tag[:4] == b"curv":
        n = struct.unpack_from(">I", tag, 8)[0]
        if not n:
            return x
        if n == 1:
            return x ** (struct.unpack_from(">H", tag, 12)[0] / 256)
        values = np.frombuffer(tag, dtype=">u2", offset=12, count=n)
        return np.interp(x, np.linspace(0, 1, n), values / 65535)
    if tag[:4] != b"para":
        raise ValueError()
    kind = struct.unpack_from(">H", tag, 8)[0]
    params = np.zeros(7)
    n = (1, 3, 4, 5, 7)[kind]
    params[:n] = np.frombuffer(tag, dtype=">i4", offset=12, count=n) / 65536
    g, a, b, c, d, e, f = params
    if kind == 0:
        return x**g
    if kind < 3:
        if a <= 0:
            raise ValueError()
        return np.maximum(a * x + b, 0) ** g + c
    return np.where(x >= d, np.maximum(a * x + b, 0) ** g + e, c * x + f)


def matrix_profile(cms, profile):
    # Matrix-shaper profiles have D50 PCS colorants. Reject LUT-based workflows.
    tags = {}
    n = struct.unpack_from(">I", profile, 128)[0]
    if n > 512:
        raise ValueError()
    for j in range(n):
        name, start, length = struct.unpack_from(">4sII", profile, 132 + 12 * j)
        if start + length > len(profile) or name in (b"A2B0", b"D2B0"):
            raise ValueError()
        tags[name] = memoryview(profile)[start : start + length]

    def colorants(p):
        return np.array([p.red_colorant[0], p.green_colorant[0], p.blue_colorant[0]]).T

    matrix = np.linalg.solve(colorants(ImageCms.createProfile("sRGB")), colorants(cms.profile))
    x = np.linspace(0, 1, 65536)
    with np.errstate(all="raise"):
        levels = np.array([tone_curve(tags[ch + b"TRC"], x) for ch in (b"r", b"g", b"b")])
    if not np.isfinite(levels).all() or levels.min() < -0.01 or levels.max() > 1.1:
        raise ValueError()
    if np.max(abs(matrix - np.eye(3))) < 0.003:
        if np.max(abs(levels - linear(x.astype("f"), "srgb"))) < 0.0005:
            return "srgb", None
        if np.max(abs(levels - x)) < 0.0005:
            return "linear", None
    return "icc", (levels.astype("f"), matrix.astype("f"))
