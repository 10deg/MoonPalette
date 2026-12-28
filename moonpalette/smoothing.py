"""Choose a native-pixel chroma radius without changing luminance detail."""

import cv2
import numpy as np

from .analysis import luminance
from .files import linear


def fine_contrast(raw, encoding, frame):
    """Compare native high-pass bands in representative interior tiles.

    Small craters, limb transitions, lettering and the black background can
    dominate whole-frame gradients. Use a median over equally spaced samples
    of valid terrain. Bound the work even for a very large mosaic.
    """
    h, w = raw.shape[:2]
    side = min(80, min(h, w))
    valid = cv2.erode(frame.valid.astype("u1"), np.ones((5, 5), "u1"))
    ys, xs = np.nonzero(valid)
    if len(xs) < 128:
        return 0.0, 0.0
    values = []
    for i in np.linspace(0, len(xs) - 1, 26, dtype=int)[1:-1]:
        x = min(w - side, max(0, round(xs[i] / frame.scale) - side // 2))
        y = min(h - side, max(0, round(ys[i] / frame.scale) - side // 2))
        tile = luminance(linear(raw[y : y + side, x : x + side], encoding))
        inner = tile[8:-8, 8:-8]
        good = (inner > 0.15 * frame.peak) & (inner < 0.99)
        if good.sum() < 0.5 * good.size:
            continue
        level = np.mean(inner[good])

        def detail(sigma):
            residual = (tile - cv2.GaussianBlur(tile, (0, 0), sigma))[8:-8, 8:-8]
            return np.mean(np.abs(residual[good]))

        fine = detail(0.7)
        values.append((fine / max(level, 1e-6), fine / max(detail(4.5), 1e-6)))
    if not values:
        return 0.0, 0.0
    return tuple(map(float, np.median(values, axis=0)))


def estimate(raw, encoding, frame, pose, partial):
    """Keep the local physical-scale estimate when one is available."""
    if pose:
        diameter = 2 * float(pose["radius_px"])
    elif not partial:
        diameter = max(cv2.boundingRect(frame.body)[2:]) / frame.scale
    else:
        return None  # Unknown magnification, do not infer scale from the crop.
    if partial:
        scale = pose.get("chroma_scale", 1.0)
    else:
        # Sublinear scaling keeps a modest noise floor on small discs.
        scale = np.clip((diameter / 2500) ** 0.55, 0.42, 2.8)
    contrast, ratio = fine_contrast(raw, encoding, frame)
    # High relative fine contrast AND a concentration of energy near the
    # pixel scale suggest an unsharp mask, ringing, or amplified grain.
    # Small, well sampled discs naturally have a higher fine-band fraction.
    threshold = np.interp(diameter, [600, 2600], [0.35, 0.22])
    excess = np.clip((ratio - threshold) / 0.14, 0, 1) * np.clip((contrast - 0.019) / 0.03, 0, 1)
    return dict(
        diameter_px=diameter,
        fine_contrast=contrast,
        fine_fraction=ratio,
        sharpening_gain=float(1 + 0.8 * excess),
        scale=float(scale * (1 + 0.8 * excess)),
    )
