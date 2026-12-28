"""Local Seestar observation records and the two-line footer on shared images."""

import io
import json
import re
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import cv2
import numpy as np
import tifffile
from PIL import Image

# Same display offset as the observation editor. An embedded UTC timestamp
# always denotes an instant, even if the site uses a different civil offset.
DISPLAY_ZONE = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class Capture:
    when: str
    lat: float
    lon: float
    source: str

    def fields(self, prefix=""):
        return {prefix + k: getattr(self, k) for k in ("when", "lat", "lon")}

    def web(self):
        return dict(
            time=self.when[:19],
            tz=self.when[19:],
            lat=self.lat,
            lon=self.lon,
            timeSource=self.source,
        )


def _capture(stamp, lon, lat, source, *, local=False):
    if (
        not isinstance(stamp, str)
        or "T" not in stamp
        or isinstance(lon, bool)
        or isinstance(lat, bool)
    ):
        return None
    try:
        lon, lat = float(lon), float(lat)
        dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=DISPLAY_ZONE if local else timezone.utc)
        dt = dt.astimezone(DISPLAY_ZONE)
        if not (2000 <= dt.astimezone(timezone.utc).year <= 2050 and 2000 <= dt.year <= 2050):
            return None
    except (ValueError, TypeError, OverflowError):
        return None
    if -180 <= lon <= 180 and -90 <= lat <= 90:
        return Capture(dt.isoformat(timespec="seconds"), round(lat, 6), round(lon, 6), source)
    return None


def fits_capture(description):
    """Siril embeds FITS cards as text in the TIFF ImageDescription tag."""
    if not isinstance(description, str) or "seestar" not in description[:65536].lower():
        return None
    cards = dict(re.findall(r"(?m)^([A-Z0-9_-]+) *=[ \t]*'?([^'\r\n/]+)", description[:65536]))
    if "seestar" not in cards.get("CREATOR", "").lower():
        return None
    return _capture(
        cards.get("DATE-OBS", "").strip(),
        cards.get("SITELONG"),
        cards.get("SITELAT"),
        "Seestar FITS · UTC 转 +08:00",
    )


def jpeg_capture(image):
    # The top-level date is the processing time. header_date is DATE-OBS.
    try:
        note = image.getexif().get_ifd(34665).get(37500)
        if isinstance(note, bytes):
            note = note.rstrip(b"\0").decode("utf8")
        if not isinstance(note, str) or len(note) > 65536:
            return None
        result = json.loads(note.rstrip("\0"))["result"]
        if "seestar" not in str(result.get("creator", "")).lower():
            return None
        point = result["lon_lat"]
        if isinstance(point, list) and len(point) == 2:
            return _capture(result.get("header_date"), *point, "Seestar EXIF · UTC 转 +08:00")
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        OSError,
        IndexError,
        struct.error,
        OverflowError,
    ):
        pass
    return None


@dataclass(frozen=True)
class Footer:
    top: int
    height: int

    def start(self, height):
        # Exclude mixed pixels when reducing the original to a preview.
        return self.top * height // self.height


def footer(raw):
    """Look for a full-width dark step, flat panel and separated label rows.

    Measure the transition on the original row grid. Do not reserve a fixed
    fraction of every portrait or infer the presence of a banner from EXIF.
    """
    h, w = raw.shape[:2]
    if min(h, w) < 160:
        return None
    y = 3 * h // 4
    scale = 255 if raw.dtype == np.float32 else 255 / np.iinfo(raw.dtype).max
    strip = raw[y:, :: max(1, w // 512), 1].astype("f") * scale
    med = np.median(strip, axis=1)
    # A limb crossing half the width can flip a row's median abruptly.
    # The panel transition must occur in the same columns on both rows.
    step = np.median(np.diff(strip, axis=0), axis=1)
    stop = len(step) - max(14, h // 32)
    if stop <= 0:
        return None
    i = int(step[:stop].argmax()) + 1
    panel = strip[i:]
    level = np.median(med[i:])
    if step[i - 1] < 4 or level > 60 or abs(med[i] - level) > 9:
        return None
    if (np.abs(panel - level) < 5).mean() < 0.65:
        return None
    # A bright wordmark at left, a subject label to the right, and a fainter
    # line with the observer and the exposure details below.
    rows, cols = panel.shape
    upper = panel[: rows * 2 // 3]
    bottom = panel[rows * 2 // 3 :]
    if (
        (upper[:, : cols // 2] > level + 80).mean() < 0.008
        or (upper[:, 2 * cols // 3 :] > level + 80).mean() < 0.003
        or (bottom[:, : 3 * cols // 4] > level + 24).mean() < 0.01
    ):
        return None
    return Footer(y + i, h)


def read_capture(path):
    """Read headers without decoding large TIFFs on desktop import."""
    try:
        with io.BytesIO(path) if isinstance(path, bytes) else open(path, "rb") as stream:
            signature = stream.read(2)
            stream.seek(0)
            if signature in (b"II", b"MM"):
                with tifffile.TiffFile(stream) as tif:
                    return fits_capture(tif.pages[0].description)
            if signature == b"\xff\xd8":
                with Image.open(stream) as image:
                    found = jpeg_capture(image)
                    if found or image.mode != "RGB" or image.width * image.height > 100_000_000:
                        return found
                    image.draft("RGB", (960, 960))
                    raw = np.asarray(image)
                    return footer_capture(raw, footer(raw))
    except (
        ValueError,
        OSError,
        IndexError,
        TypeError,
        Image.DecompressionBombError,
        struct.error,
        OverflowError,
    ):
        # Image validity and decode errors are handled by the normal loader.
        pass
    return None


def _glyph(mask):
    x, y, w, h = cv2.boundingRect(mask)
    mask = mask[y : y + h, x : x + w]
    small = cv2.resize(mask.astype("f"), (12, 18), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(small, (3, 3), 0.65)


@lru_cache(maxsize=1)
def _templates():
    # OpenCV's built-in strokes keep the fallback independent of installed
    # fonts and OCR runtimes, including the portable Windows build.
    result = {}
    # The narrow numeral 1, rounded 0 and flat baselines need sans-serif
    # shapes instead of the Hershey versions, especially after downsampling.
    strokes = {
        "1": [(3, 7), (10, 3), (10, 31)],
        "2": [(3, 10), (5, 5), (11, 3), (17, 4), (20, 8), (19, 14), (3, 31), (21, 31)],
        "E": [(21, 3), (3, 3), (3, 17), (19, 17), (3, 17), (3, 31), (21, 31)],
    }
    for ch in "0123456789NSEW/":
        image = np.zeros((64, 64), "u1")
        cv2.putText(image, ch, (4, 45), cv2.FONT_HERSHEY_SIMPLEX, 1.3, 1, 2)
        result[ch] = [_glyph(image)]
        image.fill(0)
        if ch in strokes:
            cv2.polylines(image, [np.int32(strokes[ch])], False, 1, 2)
        elif ch == "0":
            cv2.ellipse(image, (12, 17), (9, 14), 0, 0, 360, 1, 2)
        elif ch == "8":
            cv2.ellipse(image, (12, 10), (8, 7), 0, 0, 360, 1, 2)
            cv2.ellipse(image, (12, 24), (9, 7), 0, 0, 360, 1, 2)
        if image.any():
            result[ch].append(_glyph(image))
    return result


def _recognize(mask):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    boxes = sorted((x, y, w, h, i) for i, (x, y, w, h, area) in enumerate(stats) if i and area >= 2)
    if len(boxes) < 22 or len(boxes) > 160:
        return ""
    size = np.median([b[3] for b in boxes[-22:]])
    if size < 9:
        return ""
    templates = _templates()
    text = ""
    for x, y, w, h, i in boxes[-31:]:
        if h < 0.65 * size:
            text += "-" if w > 2 * h else "°" if w > size * 0.33 else "."
            continue
        crop = labels[y : y + h, x : x + w] == i
        g = _glyph(crop.astype("u1"))
        errors = sorted(
            (min(np.mean((g - v) ** 2) for v in forms), k) for k, forms in templates.items()
        )
        score, ch = errors[0]
        text += ch if score < 0.17 and errors[1][0] - score > 0.015 else "?"
    return text


def footer_capture(raw, band):
    """Only trust a complete, plausible coordinate and date suffix."""
    if band is None or raw.dtype != np.uint8:
        return None
    line = raw[band.top + (band.height - band.top) * 3 // 5 :, :, 1]
    bg = np.median(line)
    ink = np.percentile(line, 97)
    if ink - bg < 22:
        return None
    mask = (line > (bg + ink) / 2).astype("u1")
    text = _recognize(mask)
    match = re.search(
        r"/(\d{1,3})°([EW])\.(\d{1,2})°([NS])/(20\d\d-\d\d-\d\d)(\d\d)\.\.(\d\d)$", text
    )
    if not match:
        return None
    x, ew, y, ns, date, hour, minute = match.groups()
    return _capture(
        f"{date}T{hour}:{minute}",
        int(x) * (-1 if ew == "W" else 1),
        int(y) * (-1 if ns == "S" else 1),
        "Seestar 水印 · 整度、分钟，时区请核对",
        local=True,
    )
