"""Only signed, supported optical evidence may move a colour component."""

import numpy as np
import pytest

from moonpalette import limb
from moonpalette.analysis import luminance, ratios


@pytest.mark.parametrize("channel", [0, 1])
@pytest.mark.parametrize("sign", [-1, 1])
def test_chroma_axis_and_veto(channel, sign):
    unit = np.eye(2, dtype="f")[[channel]] * sign
    other = unit[:, ::-1]

    def amount(here, near, pred, vote=0):
        return limb.echo_correction(
            here * unit + other * 0.09, 0, unit, 0.05 * unit, pred, 0.02, 1, vote, near * unit
        )

    correction = amount(0.1, 0.08, 0.1 * unit)
    assert 0 < (correction * unit).sum() < 0.02
    assert (correction * other).sum() == 0
    for disabled in [
        amount(0.1, 0.08, -0.1 * unit),
        amount(0.1, 0.08, 0.1 * other),
        amount(0.1, 0.08, 0.1 * unit, 0.3),
        amount(0.1, 0.1, 0.1 * unit),
    ]:
        np.testing.assert_array_equal(disabled, 0)
    # Restore chroma if the predicted error suppressed a genuine colour.
    assert 0 < (amount(-0.1, -0.13, 0.1 * unit) * unit).sum() < 0.03


def test_real_smooth_blue_patch_without_optical_error():
    y, x = np.indices((150, 220), dtype="f")
    mask = (y > 10).astype("u1")
    g = mask * (0.25 + 0.34 * np.exp(-(((y - 39) / 2) ** 2)))
    tint = 0.1 * np.exp(-(((x - 110) / 36) ** 2))
    rgb = np.dstack([g * np.exp(-tint), g, g * np.exp(tint)])
    orig = ratios(rgb, 2.5)
    restored = orig.copy()
    limb.ridges(
        restored,
        rgb,
        luminance(rgb),
        mask,
        0.55,
        14,
        80,
        1,
        spectral=True,
        echo_transform=np.eye(2, dtype="f"),
    )
    np.testing.assert_array_equal(restored, orig)
