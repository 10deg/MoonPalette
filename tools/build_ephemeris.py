"""Run with the neighbouring Moon checkout's Python. No SPICE dependency at runtime."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from moonlib.frames import earth_fixed_frame
from moonlib.kernels import kernel_session, spice

start = datetime(2000, 1, 1, tzinfo=timezone.utc)
stop = datetime(2051, 1, 1, tzinfo=timezone.utc)
kernel_session()
records = []
for j in range(-4, 2 * (stop - start).days + 5):
    dt = start + timedelta(hours=12 * j)
    et = spice.str2et(dt.strftime("%Y-%m-%dT%H:%M:%S"))
    apparent = spice.spkpos("MOON", et, "J2000", "LT+S", "EARTH")[0]
    earth = -spice.pxform("J2000", "MOON_ME", et) @ apparent
    # Remove one cycle per UTC day before sampling Earth orientation.
    axes = spice.pxform(earth_fixed_frame(et), "MOON_ME", et)
    axes[:, :2] *= (-1) ** j
    records.append(np.r_[earth, axes.ravel()])
np.savez_compressed(
    Path(__file__).resolve().parents[1] / "moonpalette/data/geometry.npz",
    vectors=np.float32(records),
)
