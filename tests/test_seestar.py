"""Seestar imports, isolated footer compositing and shadow continuity."""

import io
import json
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
import tifffile
from PIL import Image

from moonpalette import seestar
from moonpalette.__main__ import _observation
from moonpalette.analysis import luminance, subtract
from moonpalette.core import Processor, Settings, effective_gain
from moonpalette.desktop.document import DEFAULT, Photo
from moonpalette.files import encode, linear, load, read
from moonpalette.grading import Grade
from moonpalette.preview import PreviewCache, display, film_preview, graded_preview
from moonpalette.server import Workspace, inspect_image

ROOT = Path(__file__).parents[1]
TIFF, JPEG = ROOT / "IMG_7198.TIF", ROOT / "seestar.JPG"
BASE = Settings(stretch=True, saturation=6, use_anchor=False, auto_align=False)


def example():
    rgb = np.full((720, 440, 3), (4, 5, 7), "u1")
    cv2.circle(rgb, (213, 303), 85, (104, 96, 88), -1)
    rgb[631:] = (16, 17, 21)
    for x, y, word, size, color in (
        (22, 667, "Seestar S50", 0.9, (182, 250, 215)),
        (340, 683, "Lunar", 0.8, (241, 200, 232)),
        (16, 709, "observer/stacked", 0.6, (96, 86, 70)),
    ):
        cv2.putText(rgb, word, (x, y), cv2.FONT_HERSHEY_SIMPLEX, size, color, 2)
    return rgb


def jpeg(result):
    exif = Image.Exif()
    exif[34665] = {37500: json.dumps(dict(result=result)).encode()}
    stream = io.BytesIO()
    Image.fromarray(example()).save(stream, format="JPEG", exif=exif, quality=96)
    return stream.getvalue()


def test_header_priority_local_date_rollover_and_overrides(tmp_path):
    fields = dict(when="2025-01-01T01:02:03+08:00", lat=-32.21, lon=110.065)
    date = "2024-12-31T17:02:03.012345"
    meta = dict(
        creator="ZWO Seestar S50",
        header_date=date,
        lon_lat=[110.065, -32.21],
        date="2025-01-01 01:41:02",
    )
    path = tmp_path / "2024-07-14_190312.JPG"
    path.write_bytes(jpeg(meta))
    tiff = tmp_path / "stack.tif"
    tifffile.imwrite(
        tiff,
        example()[:631].astype("uint16") * 257,
        photometric="rgb",
        description=f"CREATOR = 'ZWO Seestar S50' / Device\nDATE-OBS= '{date}'\n"
        "SITELAT = -32.21 / deg\nSITELONG= 110.065 / deg",
        metadata=None,
    )
    for source in (path, tiff):
        photo = Photo.open(source)
        assert photo.apply(BASE) == replace(BASE, **fields)
        image = load(source)
        assert image.capture.fields() == fields
        assert _observation(BASE, image) == photo.apply(BASE)
        forced = replace(BASE, when="2026-11-20T22:00:00+08:00", lat=0, lon=0)
        assert _observation(forced, image) is forced
        data = source.read_bytes()
        web = json.loads(inspect_image(data))
        assert web["capture"] == image.capture.web()
        assert json.loads(Workspace().run("/capture", None, BASE, data, "")) == web["capture"]
        assert web["framing"] == "full"
    assert not load(tiff).footer
    assert load(tiff).encoding == "linear"


@pytest.mark.parametrize(
    "bad",
    [
        dict(header_date="2026-02-30T03:30:00"),
        dict(header_date=None),
        dict(lon_lat=[70, -91]),
        dict(lon_lat=["nan", 54]),
        dict(lon_lat=[True, 1]),
        dict(creator="Other"),
    ],
)
def test_bad_record_does_not_prevent_footer_protection(bad):
    info = dict(creator="Seestar", header_date="2024-05-01T17:04:59", lon_lat=[11, 41])
    data = load(jpeg({**info, **bad}))
    assert data.capture is None and data.footer is not None


def test_watermark_only_west_south_and_calendar_validation():
    raw = np.zeros((1024, 1184, 3), "u1")
    raw[-150:] = 17
    band = seestar.Footer(len(raw) - 150, len(raw))
    for date in ("2035-03-29", "2035-02-29"):
        line = np.zeros((60, raw.shape[1]), "u1")
        x = 55
        for ch in f"/53°W,37°S/{date} 23:56":
            if ch == "°":
                cv2.circle(line, (x + 7, 17), 5, 1, 2)
                x += 16
            else:
                cv2.putText(line, ch, (x, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.3, 1, 2)
                x += cv2.getTextSize(ch, cv2.FONT_HERSHEY_SIMPLEX, 1.3, 2)[0][0] + 1
        raw[-60:] = (17 + 84 * line)[..., None]
        found = seestar.footer_capture(raw, band)
        if date == "2035-03-29":
            assert found.fields() == dict(when="2035-03-29T23:56:00+08:00", lat=-37, lon=-53)
        else:
            assert found is None


@pytest.mark.parametrize("mode", ["full", "post"])
def test_protect_whole_footer_including_after_grading_and_inversion(mode):
    raw = example()
    proc = Processor(raw)
    cfg = replace(BASE, mode=mode, encoding="srgb", order="BGR", grade=Grade(brightness=32))
    cache = PreviewCache()
    for invert in ("none", "negative", "negative_black"):
        opt = replace(cfg, invert=invert)
        before, after, valid = graded_preview(proc, opt, cache)
        assert proc.report(opt)["protected_footer_rows"] == 89
        assert not valid[631:].any()
        np.testing.assert_array_equal(before[631:], after[631:])
        assert np.any(before[280:320, 200:230] != after[280:320, 200:230])
        film, edited = film_preview(proc, opt, cache)
        np.testing.assert_array_equal(film[-17:], edited[-17:])
        original = np.rint(linear(raw[631:], "srgb") * 65535).astype("uint16")
        out = proc.render(opt, strip=67, rows=(614, 720))
        np.testing.assert_array_equal(out[17:], original)
    if mode == "full":
        assert not proc.source.coverage[631:].any()
        assert proc.source.peak == pytest.approx(0.12, abs=0.02)
    rotated = proc.render(replace(cfg, rotation=90))
    np.testing.assert_array_equal(rotated[:, :89], np.rot90(original, -1))


def test_ramp_through_sample_threshold_preserves_stretch_but_not_detached_light():
    # Open shadow, darker than 3.5% of peak near the terminator, plus a crater.
    y, x = np.indices((360, 360))
    disc = np.hypot(x - 180, y - 180) < 150
    image = np.minimum(0.32, np.maximum(0, (266 - x) * 0.0007)).astype("f") * disc
    image[:, :160] = 0.32 * disc[:, :160]
    image[(x - 105) ** 2 + (y - 162) ** 2 < 19**2] = 0.005
    rgb = np.repeat(image[..., None], 3, axis=2)
    rgb[324:334, 320:345] = [0.023, 0.06, 0.07]
    proc = Processor(rgb)
    cfg = proc.prepare_auto(BASE)
    f = proc.source
    assert cfg.mode == "full" and not proc.input.footer
    assert not f.body[162, 105] and not f.body[180, 256]
    assert f.coverage[162, 105] and f.coverage[180, 256]
    a, b, _ = proc.preview(cfg)
    gain = effective_gain(f, cfg)
    expected = gain * image / (1 + (gain - 1) * image)
    np.testing.assert_allclose(luminance(b)[180, 235:260], expected[180, 235:260], atol=1e-5)
    np.testing.assert_allclose(luminance(b)[162, 105], expected[162, 105], atol=1e-6)
    np.testing.assert_array_equal(a[324:334, 320:345], b[324:334, 320:345])


@pytest.mark.skipif(not JPEG.exists(), reason="Requires local Seestar shared JPEG")
def test_shared_jpeg_and_stripped_copy():
    proc = Processor.from_files(JPEG)
    record = proc.input.capture
    assert "EXIF" in record.source
    cfg = proc.prepare_auto(Photo.open(JPEG).apply(DEFAULT))
    assert cfg.mode == "full" and proc.model["pose"]["origin"] == "ephemeris"
    assert proc.input.footer.top == 1738
    out = proc.render(replace(cfg, palette="mineral", grade=Grade(shadows=28)))
    np.testing.assert_array_equal(display(linear(out[-182:], "linear")), proc.raw[-182:])
    png = read(encode(out, "png"))
    np.testing.assert_array_equal(np.rint(png[-182:] / 257), proc.raw[-182:])
    for scale in (1, 0.75, 0.5):
        raw = cv2.resize(proc.raw, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        data = cv2.imencode(".jpg", raw[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 96])[1].tobytes()
        approx = seestar.read_capture(data)
        assert approx == load(data).capture and "水印" in approx.source
        assert approx.when[:16] == record.when[:16]
        assert (approx.lat, approx.lon) == (int(record.lat), int(record.lon))


@pytest.mark.skipif(not TIFF.exists(), reason="Requires local Seestar Siril TIFF")
def test_siril_automatic_curve_keeps_terminator_continuous():
    p = Processor.from_files(TIFF)
    if JPEG.exists():
        assert p.input.capture.fields() == load(JPEG).capture.fields()
    cfg = p.prepare_auto(Photo.open(TIFF).apply(DEFAULT))
    assert cfg.mode == "full" and p.encoding == "srgb" and not p.input.footer
    frame = p.source
    before = luminance(subtract(frame.rgb, frame.plane))
    y, x = np.indices(before.shape)
    shadow = (x > 455) & (y > 545) & (y < 805) & (before > 0.016 * frame.peak) & (frame.body == 0)
    assert shadow.sum() > 500
    after = luminance(p.preview(cfg)[1])
    assert np.median(after[shadow] / before[shadow]) > 4
    assert p.input.resolve("linear")[1] == "linear"
