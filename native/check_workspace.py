"""Exercise the standalone Mac or Windows app with the desktop reader and independent image decoders.

From the repository root run python -m native.check_workspace <new-directory> --prepare,
then run the desktop diagnostics described in BUILD.md, and rerun without --prepare.
"""

import argparse
import base64
import csv
import json
import zlib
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

FILES = dict(
    demo="moonpalette/data/demo.png",
    discs="results/observation-stress/tiff/2026-11-24-multiple-2.tif",
    mono="427238715190d3a9e38a1a1f52d0edaa.PNG",
)
SET = ["2026-11-24.tif", "2026-05-31.tif", "seestar.JPG", "IMG_7198.TIF"]


def prepare(root):
    for name, path in FILES.items():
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
    """Use --capture @demo for all five images. Compare only the photo area."""

    def photo(mode):
        image = cv2.imread(str(root / (mode + ".png")))
        assert image is not None and image.shape == (940, 1536, 3)
        return image[240:740, 160:700]

    before, after = photo("toggle-original"), photo("effect")
    assert cv2.absdiff(before, after).mean() > 5
    assert np.array_equal(before, photo("toggle-space"))
    assert np.array_equal(before, photo("toggle-compare"))
    assert np.array_equal(after, photo("toggle-effect"))
    print("Preview toggle, space and comparison cycle OK")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    root = args.root
    if args.prepare:
        prepare(root)
        return
    for name, path in FILES.items():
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
        cases = {
            p.stem.split("-")[-2] for p in Path("results/observation-stress/tiff").glob("*.tif")
        }
        outputs = {
            p.stem.split("-")[-2]: json.loads(p.read_text())
            for p in (root / "stress").glob("*.json")
        }
        assert len(cases) == 29 and cases - set(outputs) == failed
        with (root / "stress/cases.csv").open() as f:
            decisions = {name.split("-")[-2]: status for name, status, _ in csv.reader(f)}
        assert set(decisions) == cases
        assert decisions["blood"] == "blood"
        assert all(decisions[key] == "unconfirmed" for key in failed - {"blood"})
        assert (
            outputs["eclipse"]["eclipse"] == "partial"
            and outputs["multiple"]["detected_moons"] == 3
        )
        print("Stress detection", len(outputs), "/", len(cases), "blocked", sorted(failed))


if __name__ == "__main__":
    main()
