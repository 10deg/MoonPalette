"""RGB file I/O. All colour conversions are explicit and separate from decoding."""

import io
import struct
import zlib
from pathlib import Path

import cv2
import numpy as np
import tifffile
from PIL import Image, ImageCms


def read(data):
    if isinstance(data, (str, Path)):
        data = Path(data).read_bytes()
    try:
        if data[:2] in (b"II", b"MM"):
            with tifffile.TiffFile(io.BytesIO(data)) as tif:
                page = tif.pages[0]
                if (
                    page.photometric != 2
                    or page.samplesperpixel != 3
                    or page.imagewidth * page.imagelength > 100_000_000
                    or len(page.shape) != 3
                    or len(tif.pages) > 1
                ):
                    raise ValueError()
                try:
                    a = page.asarray()
                    if page.planarconfig == 2:
                        a = a.transpose(1, 2, 0)
                except (ValueError, KeyError):
                    a = cv2.imdecode(np.frombuffer(data, "u1"), -1)
                    if a is None or a.dtype != page.dtype:
                        raise ValueError()
                    a = cv2.cvtColor(a, cv2.COLOR_BGR2RGB)
        else:
            if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8")):
                raise ValueError()
            with Image.open(io.BytesIO(data)) as header:
                if header.mode != "RGB" or header.width * header.height > 100_000_000:
                    raise ValueError()
            a = cv2.imdecode(np.frombuffer(data, "u1"), -1)
            if a is None or a.ndim != 3 or a.shape[2] != 3:
                raise ValueError()
            a = cv2.cvtColor(a, cv2.COLOR_BGR2RGB)
        if a.dtype not in (np.uint8, np.uint16, np.float32) or min(a.shape[:2]) < 48:
            raise ValueError()
        if a.dtype == np.float32 and not (a.min() >= 0 and a.max() <= 1):
            raise ValueError()
        return a
    except Exception as exc:
        raise ValueError(
            "需要 48 像素以上的单张 RGB TIFF、PNG 或 JPEG（最多 1 亿像素，浮点范围 0–1）"
        ) from exc


def encode(rgb, fmt):
    """rgb is always linear uint16. Embed sRGB ICC only on encoded output."""
    if fmt not in ("png", "tiff", "linear"):
        raise ValueError("不支持该导出格式")
    if fmt != "linear":
        lut = np.rint(srgb(np.arange(65536, dtype="f") / 65535) * 65535).astype("uint16")
        rgb = lut[rgb]
    if fmt == "png":
        encoded = cv2.imencode(".png", rgb[..., ::-1])[1].tobytes()
        # sRGB chunk follows the 8-byte signature and 25-byte IHDR.
        payload = b"sRGB\x00"
        tag = struct.pack(">I", 1) + payload + struct.pack(">I", zlib.crc32(payload))
        return encoded[:33] + tag + encoded[33:]
    stream = io.BytesIO()
    profile = None
    if fmt == "tiff":
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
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

    def __init__(self, raw, fallback="linear", profile=None):
        self.raw = raw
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
            return InputImage(raw, "linear", tag.value if tag else None)
    with Image.open(io.BytesIO(data)) as image:
        fallback = "linear" if image.info.get("gamma") == 1 and "srgb" not in image.info else "srgb"
        return InputImage(raw, fallback, image.info.get("icc_profile"))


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
