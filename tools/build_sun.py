"""Generate geometric lighting vectors with the neighbouring Moon SPICE installation."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from moonlib.kernels import kernel_session, spice

start = datetime(2000, 1, 1, tzinfo=timezone.utc)
stop = datetime(2051, 1, 1, tzinfo=timezone.utc)
kernel_session()
records = []
for j in range(-4, 2 * (stop - start).days + 5):
    dt = start + timedelta(hours=12 * j)
    et = spice.str2et(dt.strftime("%Y-%m-%dT%H:%M:%S"))
    s = spice.spkpos("SUN", et, "MOON_ME", "LT+S", "MOON")[0]
    records.append(s / np.linalg.norm(s))
np.savez_compressed(
    Path(__file__).resolve().parents[1] / "moonpalette/data/sun.npz",
    vectors=np.float32(records),
)
