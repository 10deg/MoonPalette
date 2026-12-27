"""Cross-phase synthetic reference check. Requires local NASA SVS rasters."""

import argparse
from pathlib import Path

import cv2
import numpy as np

from moonpalette.analysis import ratios
from moonpalette.core import Processor, Settings

from .simulate import camera, render


def check(root):
    target = render(root, 1024, -36, 3, 1)
    # Deliberately present the reference in a different orientation and scale.
    target = cv2.rotate(target[:, ::-1], cv2.ROTATE_90_CLOCKWISE)
    for phase in [22, 72, 112]:
        ideal = render(root, 960, phase)
        # A channel-dependent response, cross-talk and an elevated sky floor.
        raw = camera(ideal)
        raw = np.einsum(
            "ijk,kl->ijl",
            raw,
            np.float32([[0.92, 0.03, 0.01], [0.06, 0.94, 0.07], [0.02, 0.03, 0.92]]),
        )
        raw = raw ** np.float32([1.02, 1.0, 0.98])
        proc = Processor(raw, target)
        cfg = Settings()
        before, after, valid = proc.preview(cfg)
        report = proc.report(cfg)
        truth = ratios(ideal, 4)
        region = valid & (raw.max(2) < 0.93) & (ideal.min(2) > 0.10)

        def error(img):
            return np.median(np.linalg.norm(ratios(img, 4)[region] - truth[region], axis=1))

        print(
            f"{phase:3} deg  {report['method']:12}  {report['pairs']:4} pairs  "
            f"median log-ratio error {error(before):.5f} -> {error(after):.5f}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kernels", type=Path)
    check(parser.parse_args().kernels)
