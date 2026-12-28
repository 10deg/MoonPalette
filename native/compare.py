"""Benchmark full-resolution rendering only. Run with Windows embedded Python."""

import os
import sys
import time
from pathlib import Path
from statistics import median

import cv2
import numpy as np

from moonpalette.core import Processor, Settings
from moonpalette.selection import MoonMap

app = Path(sys.executable).parents[2]
os.environ["MOONPALETTE_DESKTOP_DATA"] = str(app / "data")
repo = Path(__file__).resolve().parents[1]
results = repo / "results/native"


def png(data):
    return cv2.imdecode(np.frombuffer(data, "u1"), -1)


def compare(name, path, repeats):
    rows = {}
    for line in (results / (name + ".txt")).read_text().splitlines():
        key, *vals = line.split()
        rows.setdefault(key, []).append([float(i) for i in vals])
    cfg = Settings(
        saturation=6,
        strength=1,
        stretch=True,
        sigma=2.5,
        auto_sigma=False,
        spatial=False,
        moon_only=True,
        defringe=False,
    )
    job = Processor.from_files(repo / path)
    f = job.prepare(cfg)
    f.plane = np.zeros((3, 3), "f")
    f.plane[0] = rows["sky"][0]
    f.offsets = np.array(rows["shifts"][0], "f").reshape(2, 2)
    f.peak = rows["peak"][0][0]
    f.stretch_peak = 0
    matte = png((results / (name + "-mask.png")).read_bytes())
    f.moon = MoonMap(matte.astype("f") / 65535, 1, (matte > 0).astype("u1"))
    job.model.update(
        center=rows["center"][0],
        target=rows["target"][0],
        matrix=np.array(rows["matrix"][0]).reshape(2, 2).T.tolist(),
        field=[],
    )
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        data = job.export(cfg, "png")
        times.append(time.perf_counter() - t0)
    py = png(data)
    native = png((results / (name + ".png")).read_bytes())
    assert py.dtype == native.dtype == np.uint16 and py.shape == native.shape
    original = job.input.raw[:, :, ::-1].astype("uint16")
    if job.input.raw.dtype == np.uint8:
        original *= 257
    assert np.array_equal(native[matte == 0], original[matte == 0])
    d = cv2.absdiff(py, native)
    delta = d.max(2)
    assert delta.max() <= 257, "A channel differed by more than one 8-bit step"
    assert delta[matte == 0].max() == 0, "Background changed"
    if name == "see":
        assert rows["footer"][0] == [182.0] and not matte[-182:].any()
    print(name, "Python export", times, "native export", [x[1] for x in rows["seconds"]])
    print(
        "median",
        median(times[1:] or times),
        median([x[1] for x in rows["seconds"][1:] or rows["seconds"]]),
    )
    print(
        "on-disc mean / p99 / p99.9 / max, pixels above 257, exterior",
        d[matte > 0].mean(),
        *np.percentile(delta[matte > 0], [99, 99.9, 100]),
        (delta > 257).sum(),
        delta[matte == 0].max(),
        flush=True,
    )


compare("nov", "2026-11-24.tif", 4)
compare("may", "2026-05-31.tif", 4)
compare("see", "seestar.JPG", 4)
