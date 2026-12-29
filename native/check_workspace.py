"""Exercise the standalone Mac or Windows app with the desktop reader and independent image decoders.

Run python -m native.check_workspace [new-directory] --run <program> [launcher arguments].
Omit the directory to discard the diagnostics too. See BUILD.md for manual checks.
"""

import argparse
import base64
import csv
import json
import os
import subprocess
import tempfile
import zlib
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZipFile

import cv2
import numpy as np
import tifffile

from moonpalette import reports
from moonpalette.analysis import luminance
from moonpalette.core import Processor, Settings
from moonpalette.desktop.document import ALGORITHMS
from moonpalette.files import linear, load
from moonpalette.grading import Grade
from native.check_exports import check
from tools.observation_cases import CASES
from tools.stress_observations import heavy_inputs

SET = ["2026-11-24.tif", "2026-05-31.tif", "seestar.JPG", "IMG_7198.TIF"]
LEGACY_INPUTS = Path("results/observation-stress/tiff")


def samples(inputs):
    return dict(
        demo=Path("moonpalette/data/demo.png"),
        discs=inputs / f"{Path(SET[0]).stem}-multiple-2.tif",
        mono=Path("427238715190d3a9e38a1a1f52d0edaa.PNG"),
    )


@contextmanager
def temporary_inputs(folder, cases=CASES):
    """Own only the directory and TIFFs created for this run, including on failure."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    created = {}
    try:
        for name, data in heavy_inputs(Path(SET[0]), cases):
            path = folder / name
            with path.open("xb") as stream:
                created[path] = path.lstat()
                stream.write(data)
        yield folder
    finally:
        for path, original in created.items():
            try:
                if os.path.samestat(original, path.lstat()):
                    path.unlink()
            except FileNotFoundError:
                pass
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()


def prepare(root, inputs=LEGACY_INPUTS):
    for name, path in samples(inputs).items():
        p = Processor.from_files(Path(path))
        cfg = Settings(
            mode="post",
            moon_only=True,
            moon_index=2 if name == "discs" else -1,
            grade=Grade(brightness=21),
            moon_edits=(Settings(moon_index=1, grade=Grade(brightness=-12)),)
            if name == "discs"
            else (),
        )
        case = root / name
        case.mkdir(exist_ok=True, parents=True)
        with (case / "from-desktop.json").open("x", encoding="utf8") as f:
            json.dump(p.report(cfg), f)


def mask_bytes(doc):
    return zlib.decompress(base64.b64decode(doc["restoration"]["mask"]["data"], validate=True))


def check_seestar(folder, path, footer_rows):
    """Check --appearance on the two original 1080 × 1920 Seestar frames."""
    image = load(Path(path))
    doc = json.loads((folder / "report.json").read_text())
    record = reports.read(doc, [image]).records[0]
    assert record.cfg.encoding == "auto" and record.cfg.stretch and record.cfg.moon_only
    assert doc["input_profile"] == {"detected": "srgb", "applied": "srgb"}
    assert doc["footer_rows"] == footer_rows
    alpha = record.mask.moon.alpha
    h, w = alpha.shape

    def preview(rgb):
        return cv2.resize(linear(rgb, "srgb"), (w, h), interpolation=cv2.INTER_AREA)

    # Select the shadow from the original alone. A broken mask excludes the
    # entire band just below the 3.5% registration threshold.
    raw = image.raw
    rgb = preview(raw)
    sky = np.median(rgb[:80], axis=(0, 1))
    before = luminance(np.maximum(rgb - sky, 0))
    end = (len(raw) - doc["footer_rows"]) * h // len(raw)
    peak = np.percentile(before[:end], 99.8)
    y, x = np.ogrid[:h, :w]
    region = (y > 545) & (y < 805) & (x > 455) & (x < 565)
    shadow = region & (before > 0.016 * peak) & (before < 0.035 * peak)
    assert shadow.sum() > 3000 and np.mean(alpha[shadow] > 0.9) > 0.95
    assert not alpha[:400].any() and not alpha[end:].any()

    def read_png(name):
        return cv2.imread(str(folder / (name + ".png")), -1)[:, :, 2::-1]

    screen, output = read_png("preview"), read_png("output")
    assert screen.shape == rgb.shape and screen.dtype == np.uint8
    assert output.shape == raw.shape and output.dtype == np.uint16
    for name, pixels in (("preview", screen), ("output", output)):
        after = luminance(preview(pixels))
        gain = after[shadow] / before[shadow]
        assert np.percentile(gain, 10) > 4
        print(path, name, "shadow samples", shadow.sum(), "median gain", round(np.median(gain), 2))
    outside = cv2.resize(alpha, (raw.shape[1], raw.shape[0])) == 0
    original = raw.astype("uint16") * 257 if raw.dtype == np.uint8 else raw
    assert np.array_equal(output[outside], original[outside])


def confirm(root, name, path):
    r = root / name
    image = load(Path(path))
    cfg = reports.read(r / "report.json", [image]).records[0].cfg
    old = json.loads((r / "from-desktop.json").read_text())
    returned = json.loads((r / "roundtrip.json").read_text())
    assert returned["color_reference"] == "cgi"
    assert json.loads((r / "report.json").read_text())["color_reference"] == "wac2"
    assert mask_bytes(old) == mask_bytes(returned)
    restored = reports.read(returned, [image]).records[0]
    assert restored.cfg.grade.brightness == 21
    mask = cv2.imread(str(r / "mask.png"), -1)
    assert mask.ndim == 2 and mask.dtype == np.uint16 and mask.max() == 65535 and mask.min() == 0
    with tifffile.TiffFile(r / "cutout.tif") as tif:
        rgba = tif.asarray()
        assert tif.pages[0].extrasamples == (2,)
        assert rgba.dtype == np.uint8
        assert np.array_equal(rgba[:, :, 3], ((mask.astype("u4") + 128) // 257))
        assert not rgba[rgba[:, :, 3] == 0].any()
    raw = image.raw
    if name == "discs":
        raw = raw.transpose(1, 0, 2)
        rgba = tifffile.imread(r / "original.tif")
    else:
        rgba = cv2.imread(str(r / "original.png"), -1)[:, :, [2, 1, 0, 3]]
    assert rgba.dtype == raw.dtype
    interior = rgba[:, :, 3] > 0
    assert np.array_equal(rgba[interior, :3], raw[interior])
    assert not rgba[~interior].any()
    assert cv2.imread(str(r / "result.jpg")).shape[:2] == mask.shape
    if name == "discs":
        assert (
            cfg.moon_index == 2
            and cfg.grade.brightness == 17
            and cfg.moon_edits[0].grade.brightness == -23
        )
        assert restored.cfg.moon_index == 2 and restored.cfg.moon_edits[0].grade.brightness == -12
        merged = cv2.imread(str(r / "merged.png"), -1)
        with ZipFile(r / "discs.zip") as z:
            assert len(z.namelist()) == 3 and z.testzip() is None
            coverage = np.zeros(merged.shape[:2], bool)
            for i, item in enumerate(z.namelist()):
                single = cv2.imdecode(np.frombuffer(z.read(item), "u1"), -1)
                assert single.shape == (*merged.shape[:2], 4)
                inside = single[:, :, 3] == 255
                assert inside.any() and not (inside & coverage).any()
                coverage |= inside
                if i < 2:
                    # An 8-bit alpha of 255 also covers partially transparent 16-bit
                    # samples down to 65407. Only the true interior is exactly opaque.
                    opaque = inside & (mask.T == 65535)
                    assert opaque.any() and np.array_equal(single[opaque, :3], merged[opaque])
                    assert cv2.absdiff(single[:, :, :3], merged)[inside].max() <= 1
            print("3 nonoverlapping RGBA discs, 2 adjusted. Interior pixels match merged output.")
    else:
        grade = Settings.from_preset(r / "grade.json", mode="post")
        a = cv2.imdecode(np.frombuffer(Processor(image).export(grade, "png"), "u1"), -1)
        b = cv2.imread(str(r / "grade.png"), -1)
        diff = cv2.absdiff(a, b)
        print(name, "16-bit grade mean/max", diff.mean(), diff.max())
        assert diff.mean() < 0.02 and diff.max() <= 12
    print(name, "mask roundtrip, original pixels, alpha, JPG, settings OK")


def check_toggle(root):
    """Compare the bundled demo's default view, north-up view and preview toggles."""

    def preview(mode):
        image = cv2.imread(str(root / (mode + ".png")))
        assert image is not None and image.shape == (940, 1536, 3)
        # The 16 px single-view icon is centred on the same point we click.
        x, y = image.shape[1] - 668 - 3 - 61, image.shape[0] - 27
        icon = image[y - 8 : y + 8, x - 8 : x + 8]
        return image[240:740, 160:700], icon

    before, original = preview("toggle-original")
    after, effect = preview("effect")
    if (root / "demo-north.png").exists():
        assert np.array_equal(after, preview("demo-north")[0])
        print("Default demo preview matches north-up framing OK")
    assert cv2.absdiff(before, after).mean() > 5
    # Distinguish the two shapes even without a colour cue.
    photo_mask = original.max(axis=2) > 140
    spark_mask = effect.max(axis=2) > 140
    assert photo_mask.any() and spark_mask.any() and np.count_nonzero(photo_mask ^ spark_mask) > 20
    for mode in ("toggle-space", "toggle-compare", "toggle-effect"):
        image, icon = preview(mode)
        assert np.array_equal(image, after if mode == "toggle-effect" else before)
        assert np.array_equal(icon, effect if mode == "toggle-effect" else original)
    print("Preview icons, toggle, space and comparison cycle OK")


def check_band_luminance(folder, guide):
    result = cv2.imread(str(folder / "output.tif"), cv2.IMREAD_UNCHANGED)
    assert result.dtype == np.uint16 and result.shape == (*guide.shape, 3)
    rgb = result[:, :, ::-1].astype(float) / 65535
    planes = np.where(rgb < 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    recovered = np.sum(planes * [0.2126, 0.7152, 0.0722], axis=-1)
    meta = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    tone = meta["tone"]
    if tone["applied"]:
        levels = np.arange(65536) / 65535
        curve = np.zeros_like(levels)
        curve[1:] = tone["white"] / (
            1 + np.exp(-tone["offset"]) * ((1 - levels[1:]) / levels[1:]) ** tone["contrast"]
        )
        assert np.all(np.diff(curve) > 0) and 0.9 < curve[-1] < 1
        assert abs(curve[round(tone["mid"] * 65535)] - tone["target"]) < 0.001
        expected = curve[np.uint16(65535 * guide)]
        assert np.max(np.abs(recovered - expected)) < 4e-5
    else:
        assert np.max(np.abs(recovered - guide)) < 4e-5
    assert not np.any(result[guide == 0])
    return planes


def check_lrgb_shadows(folder, command, files, guide):
    """Dim one patch without changing its colour, and invalidate two small strips."""
    h, w = guide.shape
    y, x = np.ogrid[:h, :w]
    x, y = x - w // 2 + 95, y - h // 2
    patch = (abs(x) < 33) & (abs(y) < 75)
    missing = (abs(x) < 12) & (abs(y + 30) < 4)
    clipped = (abs(x) < 12) & (abs(y - 30) < 4)
    bands = [guide, *(tifffile.imread(p) / 65535 for p in files)]
    # Compare the same terrain at two illumination levels, staying away from
    # exposure boundaries and the intentionally invalid strips.
    interior = (abs(x) < 25) & (abs(y) < 65) & (abs(abs(y) - 30) > 18)

    def chroma(rgb, sample):
        pix = rgb[sample]
        return np.log(pix[:, [0, 2]] / pix[:, 1:2])

    reference = None
    for name, exposure, low, high in (
        ("control", 1.0, 0, 1),
        ("shade", 0.195, 0.10, 0.14),
        ("dim", 0.145, 0.08, 0.11),
    ):
        factor = np.where(patch, exposure, 1.0)
        dest = folder / name
        dest.mkdir()
        paths = [dest / (key + ".tif") for key in "LRGB"]
        for key, plane, path in zip("LRGB", bands, paths):
            values = np.uint16(65535 * plane * factor)
            if key == "B":
                values[missing] = 0
            elif key == "R":
                values[clipped] = 65535
            tifffile.imwrite(path, values)
        subprocess.run([*command, "--lrgb", *paths, dest, "auto-keep"], check=True)
        meta = json.loads((dest / "report.json").read_text(encoding="utf-8"))
        assert meta["method"] == "wac2-spatial"
        rgb = check_band_luminance(dest, guide * factor)
        # The original strip outline is in sensor coordinates. Interpolation
        # can move a corner just below the clipping threshold after alignment.
        invalid = missing | clipped
        core = cv2.erode(invalid.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        assert np.max(np.ptp(rgb[core], axis=1)) < 0.0001
        assert np.max(np.ptp(rgb[invalid], axis=1)) < 1 / 255
        if name == "control":
            reference = rgb
            continue
        level = guide * factor / meta["L"]["range"]
        sample = interior & (level > low) & (level < high)
        expected, got = chroma(reference, sample), chroma(rgb, sample)
        norm = np.linalg.norm(expected, axis=1)
        valid = norm > 0.035
        assert valid.sum() > 500
        # Penalize hue shifts as well as excessive attenuation or saturation.
        error = np.linalg.norm(got[valid] - expected[valid], axis=1) / norm[valid]
        assert np.median(error) < 0.4
        print("LRGB", name, "missing and clipped channels OK, median error", np.median(error))
        if name != "dim":
            continue
        # Only the extension above the conservative taper is user-adjustable.
        # Changing the controls must not train another fit or alter the L plane.
        for color, edge in ((100, 100), (0, 150), (150, 100), (100, 150), (100, 50)):
            variant = folder / f"shadow-{color}-{edge}"
            variant.mkdir()
            options = ["--shadow-color", str(color), "--edge-protection", str(edge)]
            subprocess.run([*command, "--lrgb", *paths, variant, "auto-keep", *options], check=True)
            info = json.loads((variant / "report.json").read_text(encoding="utf-8"))
            assert info["shadows"] == {
                "color_percent": color,
                "edge_protection_percent": edge,
                "applied": color != 0,
            }
            assert all(info[k] == meta[k] for k in ("method", "calibration", "strength", "tone"))
            tuned = check_band_luminance(variant, guide * factor)
            assert np.max(np.ptp(tuned[core], axis=1)) < 0.0001
            assert np.array_equal(tuned, rgb) == (color == edge == 100)
            if color == 0:
                previous = chroma(tuned, sample)
                assert np.median(np.linalg.norm(previous[valid], axis=1)) < np.median(
                    np.linalg.norm(got[valid], axis=1)
                )
        shot = dest / "live.png"
        subprocess.run(
            [*command, "--capture", dest / "output.tif", shot, "bands-live"],
            check=True,
            timeout=90,
        )
        assert shot.stat().st_size > 10000
        print("LRGB live drag, cache, reset, independent L and invalid channel guards OK")


def check_wac_bands(folder, command):
    """Use demo terrain with known synthetic chromatic mixing and broad gradients."""
    folder.mkdir()
    subprocess.run([*command, "--appearance", "@demo", folder], check=True)
    rows = np.loadtxt(folder / "points.csv", delimiter=",", skiprows=1)
    im = cv2.imread(str(folder / "output.png"), cv2.IMREAD_UNCHANGED)
    h, w = im.shape[:2]
    guide = (np.mean(im.astype(float) / 65535, axis=2) ** 2.2).clip(0, 0.68)
    sites = np.zeros((h, w, 3), dtype=np.float32)
    x, y = rows[:, 2:4].T.astype(int)
    sites[y, x, :2] = rows[:, 6:8]
    sites[y, x, 2] = 1
    values = cv2.GaussianBlur(sites, (0, 0), 5)
    u, v = (values[:, :, :2] / np.maximum(values[:, :, 2:], 0.00025)).transpose(2, 0, 1)
    yy, xx = np.mgrid[:h, :w]

    def inputs(root, gradient=1, signal=1, ripple=0):
        ir = guide * np.exp(
            signal * (1.8 * u + 0.8 * v)
            + 0.039 * gradient * (xx / w - 0.5)
            + ripple * np.cos(xx / 10)
        )
        uv = guide * np.exp(
            signal * (0.72 * v) + 0.025 * gradient * (yy / h - 0.5) + ripple * np.sin(yy / 10)
        )
        files = []
        for name, plane in zip(("moon_IR850_crop", "moon-L", "moon_uv_15"), (ir, guide, uv)):
            files.append(root / (name + ".tif"))
            tifffile.imwrite(files[-1], np.uint16(65535 * np.clip(plane, 0, 1)))
        return files

    files = inputs(folder)
    check_lrgb_shadows(folder, command, files, guide)
    for method, gain in (("wac2", 6), ("wac2-spatial", 4.5)):
        dest = folder / method
        dest.mkdir()
        subprocess.run([*command, "--bands", *files, dest, method], check=True)
        meta = json.loads((dest / "report.json").read_text(encoding="utf-8"))
        fit = meta["calibration"]
        assert meta["requested"] == meta["method"] == method
        assert "meter" not in fit and "fallback" not in meta
        assert meta["strength"] == gain and fit["profile"] == "WAC2"
        assert fit["heldout"] < fit["baseline"] and fit["sites"] > 600
        if method == "wac2-spatial":
            field = fit["spatial"]
            assert field["heldout"] < 0.9 * field["baseline"]
            assert field["heldout_p90"] < 0.95 * field["baseline_p90"]
        else:
            assert "spatial" not in fit
        planes = check_band_luminance(dest, guide)
        assert np.median(np.ptp(planes[guide > 0.1], axis=1)) > 0.01
    # Changing only the tone option must not change WAC2 fitting or the gain.
    dest = folder / "auto"
    dest.mkdir()
    subprocess.run([*command, "--bands", *files, dest, "auto-keep"], check=True)
    meta = json.loads((dest / "report.json").read_text(encoding="utf-8"))
    assert meta["requested"] == "auto" and meta["method"] == "wac2-spatial"
    assert meta["strength"] == 4.5 and "fallback" not in meta
    assert meta["calibration"]["meter"]["sites"] > 600
    assert np.array_equal(
        cv2.imread(str(dest / "output.tif"), -1),
        cv2.imread(str(folder / "wac2-spatial/output.tif"), -1),
    )
    # A palette must be applied once to the same calibrated base, outside
    # the gain meter. Verify the transform independently in linear log RGB.
    assert meta["palette"] == "classic"
    neutral = folder / "neutral"
    neutral.mkdir()
    subprocess.run(
        [*command, "--bands", *files, neutral, "auto-keep", "--palette", "neutral"], check=True
    )
    base = check_band_luminance(neutral, guide)
    styled = check_band_luminance(dest, guide)
    neutral_meta = json.loads((neutral / "report.json").read_text(encoding="utf-8"))
    assert neutral_meta["palette"] == neutral_meta["calibration"]["palette"] == "neutral"
    assert meta["strength"] == neutral_meta["strength"]
    assert meta["calibration"]["meter"] == neutral_meta["calibration"]["meter"]
    valid = (guide > 0.1) & (base.max(axis=2) < 0.7) & (styled.max(axis=2) < 0.7)

    def ratios(rgb):
        channels = rgb[valid]
        return np.log(channels[:, [0, 2]] / channels[:, 1:2])

    original = ratios(base)
    red, blue = original.T
    expected = np.column_stack((1.18 * red - 0.25 * blue, 0.26 * red + 1.06 * blue))
    assert np.isfinite(expected).all()
    assert np.median(np.abs(expected - original)) > 0.001
    assert np.quantile(np.abs(expected - ratios(styled)), 0.99) < 0.001
    for mode in ("bands-palette", "bands-editor", "bands-home"):
        shot = folder / (mode + ".png")
        subprocess.run(
            [*command, "--capture", neutral / "output.tif", shot, mode],
            check=True,
            timeout=90,
        )
        assert shot.stat().st_size > 10000
    print("Band palette, in-memory workspace, original export, report and undo OK")
    for name, kwargs, method in [
        ("weak", dict(gradient=0, signal=0.3), "wac2"),
        ("ripple", dict(gradient=0, ripple=0.012), "wac2"),
        ("broad", dict(gradient=3), "wac2-spatial"),
        ("excessive", dict(gradient=6), "relative"),
    ]:
        dest = folder / name
        dest.mkdir()
        group = inputs(dest, **kwargs)
        subprocess.run([*command, "--bands", *group, dest], check=True)
        meta = json.loads((dest / "report.json").read_text(encoding="utf-8"))
        assert meta["requested"] == "auto" and meta["method"] == method, (name, meta)
        check_band_luminance(dest, guide)
        assert meta["tone"]["applied"]
        if method == "relative":
            assert meta["fallback"] == "band_wac" and "calibration" not in meta
            assert meta["relative"]["sites"] > 100
            continue
        fit = meta["calibration"]
        assert fit["fit"] == ("standard" if name == "weak" else "precolored")
        assert fit["heldout"] < fit["baseline"] and fit["meter"]["sites"] >= 200
        if method == "wac2":
            assert meta["fallback"] == "band_field"
        else:
            assert 4.5 < meta["strength"] <= 6
    print("Automatic WAC2, standard and precolored fits, adaptive gain and linear L OK")


def check_bands(root, command):
    """Known shifts, unequal exposures, opposite absorption bands, linear L."""
    folder = root / "bands"
    folder.mkdir()
    rng = np.random.default_rng(512)
    y, x = np.mgrid[-320:320, -320:320]
    disc = x**2 + y**2 < 274**2
    texture = cv2.GaussianBlur(rng.standard_normal(disc.shape), (0, 0), 1.7)
    guide = np.clip(0.31 + 0.46 * texture, 0.09, 0.54) * disc
    step = np.tanh(x / 10)
    files = []
    for name, band, dx, dy in [
        ("IR", guide * 1.4 * (1 - 0.05 * step), 19, 14),
        ("L", guide, 0, 0),
        ("UV", guide * 0.6 * (1 + 0.05 * step), -12, 9),
    ]:
        files.append(folder / (name + ".tif"))
        data = np.roll(band, (dy, dx), (0, 1))
        tifffile.imwrite(files[-1], np.uint16(65535 * data))
    subprocess.run([*command, "--bands", *files, folder], check=True)
    meta = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    for name, shift in (("R", [19, 14]), ("B", [-12, 9])):
        assert np.allclose(np.array(meta[name]["affine"])[:, 2], shift, atol=0.35)
    planes = check_band_luminance(folder, guide)
    color = planes[:, :, 0] - planes[:, :, 2]
    assert np.median(color[disc & (x < -50)]) > 0.04
    assert np.median(color[disc & (x > 50)]) < -0.04
    assert meta["requested"] == "auto" and meta["method"] == "relative"
    assert meta["palette"] == "neutral"
    assert meta["tone"]["applied"] and meta["luminance"] == "G"
    for i, key in enumerate("RGB"):
        shared = folder / f"L-from-{key}"
        shared.mkdir()
        subprocess.run([*command, "--lrgb", files[i], *files, shared], check=True)
        info = json.loads((shared / "report.json").read_text(encoding="utf-8"))
        assert info["mapping"] == "LRGB" and info["luminance"] == "L"
        assert info["L"]["shared_with"] == key
        assert "affine" not in info[key] and "psf" not in info[key]
        observed = check_band_luminance(shared, tifffile.imread(files[i]) / 65535)
        if key == "G":
            assert np.array_equal(observed, planes)
    print("Shared R, G and B luminance, including implicit G equivalence OK")
    warm = folder / "warm"
    warm.mkdir()
    subprocess.run([*command, "--bands", *files, warm, "--palette", "copper"], check=True)
    warmer = check_band_luminance(warm, guide)
    assert np.mean(np.abs(warmer[disc] - planes[disc])) > 0.001
    fallback = folder / "relative-shadows"
    fallback.mkdir()
    options = ["--edge-protection", "50", "--palette", "neutral", "--shadow-color", "150"]
    subprocess.run([*command, "--bands", *files, fallback, *options], check=True)
    info = json.loads((fallback / "report.json").read_text(encoding="utf-8"))
    assert not info["shadows"]["applied"]
    assert np.array_equal(check_band_luminance(fallback, guide), planes)
    for i, options in enumerate(
        (
            ["--palette", "missing"],
            ["--shadow-color", "151"],
            ["--shadow-color", "-1"],
            ["--shadow-color", "1.5"],
            ["--edge-protection", "49"],
            ["--edge-protection", "151"],
            ["--shadow-color", "50", "--shadow-color", "100"],
            ["direct", "--edge-protection", "100"],
        )
    ):
        rejected = folder / f"invalid-option-{i}"
        rejected.mkdir()
        process = subprocess.run([*command, "--bands", *files, rejected, *options])
        assert process.returncode != 0 and not list(rejected.iterdir())
    assert "calibration" not in meta and meta["fallback"] == "band_wac"
    manual = folder / "manual"
    manual.mkdir()
    subprocess.run([*command, "--bands", *files, manual, "direct"], check=True)
    check_band_luminance(manual, guide)
    # Identical labels with explicitly reversed roles must reverse the colour.
    swapped = folder / "swapped"
    swapped.mkdir()
    subprocess.run([*command, "--bands", *reversed(files), swapped], check=True)
    planes = check_band_luminance(swapped, guide)
    assert np.median((planes[:, :, 0] - planes[:, :, 2])[disc & (x < -50)]) < -0.04
    retired = folder / "retired"
    retired.mkdir()
    process = subprocess.run([*command, "--bands-auto", *files, retired])
    assert process.returncode != 0 and not list(retired.iterdir())
    # The independent luminance has a different canvas and exposure.
    lrgb = folder / "lrgb"
    lrgb.mkdir()
    light = np.pad(guide * 0.67, ((14, 28), (22, 10)))
    luminance_file = lrgb / "arbitrary-name.tif"
    tifffile.imwrite(luminance_file, np.uint16(65535 * light))
    subprocess.run([*command, "--lrgb", luminance_file, *files, lrgb, "auto-keep"], check=True)
    info = json.loads((lrgb / "report.json").read_text(encoding="utf-8"))
    assert info["mapping"] == "LRGB" and info["luminance"] == "L"
    assert info["size"] == [672, 682] and info["G"]["size"] == [640, 640]
    assert np.allclose(np.array(info["G"]["affine"])[:, 2], [-22, -14], atol=0.35)
    assert all("psf" in info[k] for k in ("R", "G", "B"))
    assert not info["tone"]["applied"]
    check_band_luminance(lrgb, light)
    # This is a textured disc without lunar terrain. Reject the optional fit
    # instead of silently saving a direct composite under the WAC2 name.
    rejected = folder / "no-terrain"
    rejected.mkdir()
    process = subprocess.run([*command, "--bands", *files, rejected, "wac2"])
    assert process.returncode != 0 and not list(rejected.iterdir())
    assert rejected.with_suffix(".error").read_bytes() == b"band_wac"
    for bad in (files[0], folder / "blank.tif"):
        if bad != files[0]:
            tifffile.imwrite(bad, np.zeros_like(guide, dtype=np.uint16))
        rejected = folder / bad.stem
        rejected.mkdir()
        process = subprocess.run([*command, "--bands", files[0], files[1], bad, rejected])
        assert process.returncode != 0 and not list(rejected.iterdir())
        assert rejected.with_suffix(".error").read_bytes() in (b"bands", b"band_match")
    print("Manual RGB/LRGB roles, different sizes, luminance curve and invalid input checks OK")
    check_wac_bands(root / "bands-wac", command)


def verify(root, inputs=LEGACY_INPUTS):
    for name, path in samples(inputs).items():
        confirm(root, name, path)
    check(str(root / "format"))
    group = reports.read(root / "joint.json", [load(Path(p)) for p in SET])
    assert len(group.records) == 4
    a, b = (x.cfg for x in group.records[2:])
    expected = load(Path(SET[2])).capture
    assert expected and a.when == b.when == expected.when
    for cfg in (a, b):
        assert abs(cfg.lat - expected.lat) < 1e-5 and abs(cfg.lon - expected.lon) < 1e-5
    print("Seestar time and coordinates match source metadata")
    check_seestar(root / "jpeg", SET[2], footer_rows=182)
    check_seestar(root / "siril", SET[3], footer_rows=0)
    with (root / "methods.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert [row["method"] for row in rows] == list(ALGORITHMS)
    assert all(int(row["sites"]) > 100 and np.isfinite(float(row["after"])) for row in rows)
    print("Joint models", len(rows), "common sites", rows[0]["sites"])
    if (root / "dpi200.png").exists():
        for label, scale in [("workspace", 1), ("dpi125", 1.25), ("dpi150", 1.5), ("dpi200", 2)]:
            im = cv2.imread(str(root / (label + ".png")))
            assert im.shape[:2] == (round(940 * scale), round(1536 * scale))
            # This patch contains three neutral text labels on a solid background.
            # Coloured subpixel antialiasing can show strong red/blue edges here.
            patch = im[
                round(278 * scale) : round(390 * scale), round(878 * scale) : round(951 * scale)
            ]
            assert patch.std() > 35 and np.count_nonzero(np.ptp(patch, axis=2) > 22) == 0
            print(label, im.shape[:2], "neutral text edges OK")
        for label, size in (("small", (480, 720)), ("narrow", (754, 960))):
            assert cv2.imread(str(root / (label + ".png"))).shape[:2] == size
    if (root / "toggle-original.png").exists():
        check_toggle(root)
    if (root / "stress").exists():
        failed = {"empty", "lamp", "stars", "planet", "no_moon", "imitation", "blood"}
        cases = set(CASES)
        outputs = {
            p.stem.split("-")[-2]: json.loads(p.read_text())
            for p in (root / "stress").glob("*.json")
        }
        assert len(cases) == 29 and set(outputs) == cases - failed
        with (root / "stress/cases.csv").open() as f:
            decisions = {name.split("-")[-2]: status for name, status, _ in csv.reader(f)}
        assert set(decisions) == cases
        assert all(decisions[key] == "ok" for key in cases - failed)
        assert decisions["blood"] == "blood"
        assert all(decisions[key] == "unconfirmed" for key in failed - {"blood"})
        assert (
            outputs["eclipse"]["eclipse"] == "partial"
            and outputs["multiple"]["detected_moons"] == 3
        )
        print("Stress detection", len(outputs), "/", len(cases), "blocked", sorted(failed))


def run_workspace(root, command):
    def run(*args):
        subprocess.run([*command, *args], check=True)

    with temporary_inputs(root / "inputs") as inputs:
        prepare(root, inputs)
        for name in ("jpeg", "siril", "stress"):
            (root / name).mkdir()
        photos = samples(inputs)
        for name, path in photos.items():
            run("--verify", path, root / name)
        run("--formats", SET[0], root / "format")
        run("--inspect", root / "joint.json", *SET)
        run("--appearance", SET[2], root / "jpeg")
        run("--appearance", SET[3], root / "siril")
        run("--methods", root / "methods.csv", *SET[:2])
        run("--cases", inputs, root / "stress")
        with tempfile.TemporaryDirectory(dir=root, prefix="bands-") as tmp:
            check_bands(Path(os.path.relpath(tmp)), command)
        run("--capture", SET[0], root / "workspace.png", "north")
        for mode in (
            "dpi125",
            "dpi150",
            "dpi200",
            "small",
            "narrow",
            "gallery",
            "edge",
            "orient",
            "crop",
            "setup",
            "observation",
            "inspection",
            "export",
            "about",
            "bands",
            "bands-assigned",
        ):
            run("--capture", SET[0], root / (mode + ".png"), mode)
        run("--capture", photos["discs"], root / "multiple.png", "discs")
        run("--capture", photos["mono"], root / "confirm.png", "mono")
        run("--capture", "@demo", root / "demo-north.png", "north")
        for mode in (
            "effect",
            "toggle-original",
            "toggle-effect",
            "toggle-space",
            "toggle-compare",
        ):
            run("--capture", "@demo", root / (mode + ".png"), mode)
        verify(root, inputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?", help="retain outputs in a new directory")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--prepare", action="store_true", help="manual diagnostics inside --with-inputs"
    )
    modes.add_argument("--run", nargs=argparse.REMAINDER, help="run a desktop build or launcher")
    modes.add_argument("--with-inputs", nargs=argparse.REMAINDER, help="wrap a legacy test command")
    args = parser.parse_args()
    if args.run is not None:
        if not args.run:
            parser.error("--run requires a desktop executable or launcher")
        if args.root is not None:
            args.root.mkdir(parents=True, exist_ok=False)
            run_workspace(args.root, args.run)
        else:
            # Keep paths relative to the repository so Windows diagnostics work under Wine.
            Path("results").mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir="results", prefix="workspace-") as tmp:
                run_workspace(Path(os.path.relpath(tmp)), args.run)
    elif args.with_inputs is not None:
        if not args.with_inputs or args.root is not None:
            parser.error("use --with-inputs <command> [arguments]")
        with temporary_inputs(LEGACY_INPUTS):
            raise SystemExit(subprocess.run(args.with_inputs).returncode)
    elif args.root is None:
        parser.error("provide a diagnostic directory or use --run")
    elif args.prepare:
        if not samples(LEGACY_INPUTS)["discs"].is_file():
            parser.error("手动诊断需要模拟素材，请使用 --run 或在 --with-inputs 启动的终端中运行")
        prepare(args.root)
    elif not args.root.is_dir():
        parser.error("请提供已有的诊断结果目录")
    elif samples(LEGACY_INPUTS)["discs"].is_file():
        verify(args.root)
    else:
        # A saved run only needs the original multi-disc pixels. The remaining
        # scenarios are checked against CASES and the saved decisions.
        with temporary_inputs(args.root / "inputs", ("multiple",)) as inputs:
            verify(args.root, inputs)


if __name__ == "__main__":
    main()
