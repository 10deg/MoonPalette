"""Build an experimental LROC WAC Hapke colour table from 12 NASA PDS3 tiles.

Keep the shipping SIFT image and registration mask unchanged. Work on an
isolated copy of a native package so the normal reference stays untouched.
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import zlib
from pathlib import Path

import cv2
import numpy as np

URL = (
    "https://pds.mcp.nasa.gov/data/store/img/lunar_reconnaissance_orbiter/"
    "pds4/lroc/lro-l-lroc-5-rdr/LROLRC_2001/DATA/MDR/WAC_HAPKE/"
)


def read_tile(root, band, lat, lon, records, fetch):
    name = f"WAC_HAPKE_{band}NM_E350{lat}{lon}.IMG"
    p = root / name
    if fetch and not p.exists():
        tmp = p.with_suffix(".part")
        subprocess.run(
            ["curl", "-fSL", "--retry", "3", "-C", "-", URL + name, "-o", str(tmp)], check=True
        )
        tmp.replace(p)
    with p.open("rb") as stream:
        label = stream.read(27360).decode("ascii")
        stream.seek(0)
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)

    def value(key):
        return re.search(r"(?m)^\s*" + re.escape(key) + r"\s*=\s*(\S+)", label)[1].strip('"')

    assert value("PRODUCT_ID") == p.stem and int(value("FILTER_NAME")) == band
    assert value("SAMPLE_TYPE") == "PC_REAL" and int(value("SAMPLE_BITS")) == 32
    assert value("MAP_PROJECTION_TYPE") == "EQUIRECTANGULAR"
    assert value("POSITIVE_LONGITUDE_DIRECTION") == "EAST"
    assert abs(float(value("MAP_RESOLUTION")) - 76) < 1e-6
    assert int(value("^IMAGE")) == 2 and int(value("RECORD_BYTES")) == 27360
    h, w = int(value("LINES")), int(value("LINE_SAMPLES"))
    assert w == 6840 and h in (5320, 5321) and p.stat().st_size == (h + 1) * w * 4
    assert (
        abs(float(value("SAMPLE_PROJECTION_OFFSET")) + 0.5 + (20520 if lon == "3150" else 0)) < 1e-4
    )
    assert abs(float(value("LINE_PROJECTION_OFFSET")) + 0.5 - (h if lat == "N" else 0)) < 1e-4
    records[name] = dict(
        url=URL + name,
        version=value("PRODUCT_VERSION_ID"),
        bytes=p.stat().st_size,
        sha256=digest.hexdigest(),
    )
    # North products have one redundant row above 70 deg. The remaining
    # pixels are centred half a sample inwards on either side of the equator.
    raw = np.memmap(p, mode="r", dtype="<f4", offset=w * 4, shape=(h, w))[-5320:]
    assert lat == "N" or h == 5320
    return raw


def build(root, package, output, fetch=False):
    root.mkdir(parents=True, exist_ok=True)
    if package.resolve() == output.resolve():
        raise ValueError("Use an isolated test package")
    records = {}
    # Area prefilter in map space with a shared validity mask across all bands.
    mosaic = np.zeros((2660, 3420, 4), "f")
    for i, lat in enumerate(["N", "S"]):
        for j, lon in enumerate(["3150", "0450"]):
            images = [read_tile(root, b, lat, lon, records, fetch) for b in (643, 566, 415)]
            good = np.ones(images[0].shape, bool)
            for image in images:
                good &= (image > 0) & (image < 1) & np.isfinite(image)
            dest = mosaic[i * 1330 : (i + 1) * 1330, j * 1710 : (j + 1) * 1710]
            for k, image in enumerate(images):
                dest[:, :, k] = cv2.resize(
                    np.where(good, image, 0.0), (1710, 1330), interpolation=cv2.INTER_AREA
                )
            dest[:, :, 3] = cv2.resize(good.astype("f"), (1710, 1330), interpolation=cv2.INTER_AREA)
    # Project radiance factors at twice the atlas resolution, then integrate.
    y, x = (np.indices((2304, 2304), dtype="f") + 0.5 - 1152) / (2304 * 0.477)
    lon = np.degrees(np.arctan2(x, np.sqrt(np.maximum(0, 1 - x * x - y * y))))
    lat = np.degrees(np.arcsin(np.clip(-y, -1, 1)))
    proj = cv2.remap(mosaic, (lon + 90) * 19 - 0.5, (70 - lat) * 19 - 0.5, cv2.INTER_LINEAR)
    proj[x * x + y * y >= 1] = 0
    proj = cv2.resize(proj, (1152, 1152), interpolation=cv2.INTER_AREA)
    ref = zlib.decompress((package / "data/lroc.dat").read_bytes())
    start = 1152**2
    original = np.frombuffer(ref, np.uint8, start, start).reshape(1152, 1152) > 0
    valid = original & (proj[:, :, 3] > 0.98)
    # Never take a logarithm of a PDS special value. Shared coverage cancels
    # in each ratio. Keep the same relative neutral convention as build_anchor.
    ratios = np.zeros((1152, 1152, 2), "f")
    data = proj[valid, :3]
    log = np.log(data[:, [0, 2]] / data[:, 1:2])
    center = np.median(log[:: max(1, len(log) // 80000)], axis=0)
    ratios[valid] = log - center
    small = cv2.resize(ratios, (384, 384), interpolation=cv2.INTER_AREA)
    # Correct only for missing WAC data inside the existing template mask.
    missing = cv2.resize((original & ~valid).astype("f"), (384, 384), interpolation=cv2.INTER_AREA)
    assert np.max(missing) < 1
    small /= 1 - missing[:, :, None]
    assert np.isfinite(small).all() and np.abs(small).max() < 3
    colour = np.rint(small * 10000).astype("<i2")
    # Report missing data. Identical coverage is required for the A/B test.
    print("valid", valid.sum(), "excluded", (original & ~valid).sum(), "center", center, flush=True)
    assert np.mean(valid[original]) > 0.99
    packed = zlib.compress(ref[: 2 * start] + colour.tobytes(), 9)
    output.mkdir(exist_ok=True, parents=True)
    shutil.copytree(package, output, dirs_exist_ok=True)
    (output / "data/lroc.dat").write_bytes(packed)
    np.savez_compressed(root / "wac.npz", chroma=colour, valid=valid, center=center)
    (root / "manifest.json").write_text(
        json.dumps(
            dict(
                files=records,
                valid=int(valid.sum()),
                missing=int((original & ~valid).sum()),
                center=center.tolist(),
                size=len(packed),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    build(args.root, args.package, args.output, args.fetch)
