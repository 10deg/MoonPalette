"""Verify WAC2 calibration invariance and compare the display palette to legacy CGI."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from .check_geometry import DATES, clipping, length


def compare(root, baseline, date, mode):
    rows = []
    for name in ("wac2", "classic", "cgi"):
        folder = root / name / date / mode
        doc = json.loads((folder / "report.json").read_text())
        expected = "cgi" if name == "cgi" else "wac2"
        assert doc["color_reference"] == expected
        assert doc["settings"]["palette"] == ("classic" if name == "classic" else "neutral")
        if name == "wac2":
            standard = doc
        if name == "classic":
            for field in ("matrix", "center", "target", "pose", "spectral_profile", "restoration"):
                assert doc[field] == standard[field], field
            assert (folder / "points.csv").read_bytes() == (
                root / "wac2" / date / mode / "points.csv"
            ).read_bytes()
        elif baseline:
            for filename in ("output.png", "preview.png"):
                assert (folder / filename).read_bytes() == (
                    baseline / name / date / mode / filename
                ).read_bytes()
        rgb = cv2.imread(str(folder / "output.png"), -1)
        assert rgb.dtype == np.uint16
        rows.append((rgb[::4, ::4, ::-1].astype("f") / 65535, clipping(rgb)))

    (std, before), (art, after), (cgi, _) = rows
    assert after == before
    # Fixed sample mask based on references only, excluding sky and highlights.
    mask = (np.minimum(std, cgi).min(2) > 0.19) & (np.maximum(std, cgi).max(2) < 0.96)
    assert mask.sum() > 100000
    lab, classic, ref = [cv2.cvtColor(a, cv2.COLOR_RGB2Lab)[mask] for a in (std, art, cgi)]
    y = np.array([0.2126, 0.7152, 0.0722])
    luma = [np.einsum("ij,j->i", ((a[mask] + 0.055) / 1.055) ** 2.4, y) for a in (std, art)]
    delta_y = float(np.abs(luma[1] - luma[0]).max())
    assert delta_y < 4e-5
    standard_err, classic_err = [np.quantile(length(a - ref), [0.5, 0.9]) for a in (lab, classic)]
    assert np.all(classic_err < standard_err)
    return dict(
        date=date,
        mode=mode,
        points=int(mask.sum()),
        clipped=before,
        max_luminance_change=delta_y,
        standard_de76=standard_err.tolist(),
        classic_de76=classic_err.tolist(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    data = []
    for date in DATES:
        for mode in ("blind", "timed"):
            row = compare(args.root, args.baseline, date, mode)
            print(row)
            data.append(row)
    (args.root / "appearance.json").write_text(json.dumps(data, indent=2))
