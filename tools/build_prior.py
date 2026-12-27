"""Build the compact near-side prior from sparse USGS Clementine UVVIS BigTIFF strips."""

import argparse
import subprocess
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

URL = "https://asc-pds-services.s3.us-west-2.amazonaws.com/mosaic/Lunar_Clementine_UVVIS_WarpMosaic_5Bands_200m.tif"
ETAG = '"6e4aac890e6be48019538a4564898063-1774"'
DIGEST = "76b7fe71bd4ea1d4a62bd3a7eaaf34520bc6485109a8bd2513ba29ef164644f8"


def fetch(cache, start, size):
    p = cache / f"{start}-{size}"
    if not p.exists():
        buf = subprocess.check_output(
            [
                "curl",
                "-fsSL",
                "--retry",
                "3",
                "--max-time",
                "30",
                "--max-filesize",
                str(size),
                "-H",
                "If-Match: " + ETAG,
                "--range",
                f"{start}-{start + size - 1}",
                URL,
            ]
        )
        if len(buf) != size:
            raise ValueError("Unexpected USGS range response")
        p.write_bytes(buf)
    return p.read_bytes()


def build(cache):
    cache.mkdir(exist_ok=True, parents=True)
    header = fetch(cache, 0, 2184000)
    offsets = np.frombuffer(header, "<u8", 136365, 1091342).reshape(5, -1)
    step = np.frombuffer(header, "<f8", 3, 2183070)[0]
    x0, y0 = np.frombuffer(header, "<f8", 6, 2183094)[3:5]
    degree = np.pi * 1737400 / 180
    lon = np.arange(-85, 85.1, 0.5)
    lat = np.arange(-70, 71)
    edges = np.rint(((np.r_[lon, 85.5] - 0.25) * degree - x0) / step).astype(int)
    rows = np.floor((y0 - lat * degree) / step).astype(int)

    def read(offset):
        dn = np.frombuffer(
            fetch(cache, int(offset) + 2 * edges[0], 2 * (edges[-1] - edges[0])), "<i2"
        )
        return dn.astype(float) * 0.000137 - 0.00103

    with ThreadPoolExecutor(6) as pool:
        strips = np.stack(list(pool.map(read, offsets[[0, 1, 3]][:, rows].ravel()))).reshape(
            3, len(lat), -1
        )
    valid = np.all((strips > 0.015) & (strips < 0.6), axis=0)

    def avg(data):
        return np.add.reduceat(data, edges[:-1] - edges[0], axis=-1) / np.diff(edges)

    support = avg(valid.astype(float))
    means = avg(np.where(valid, strips, 0)) / np.maximum(support, 0.01)
    arrays = dict(lon=lon, lat=lat, bands=means.astype("f"), support=support.astype("f"))
    if sha256(b"".join(v.tobytes() for v in arrays.values())).hexdigest() != DIGEST:
        raise ValueError("UVVIS subset differs from the validated reference")
    np.savez_compressed(Path(__file__).resolve().parents[1] / "moonpalette/data/clem.npz", **arrays)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, help="Keep downloaded ranges for a later rebuild")
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        build(args.cache or Path(tmp))
