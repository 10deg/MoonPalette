"""Check native --limb output for the original 1024-pixel unrotated demo.png, not arbitrary discs."""

import argparse
from pathlib import Path

import cv2
import numpy as np


def load(root, name):
    a = cv2.imread(str(root / (name + ".png")), cv2.IMREAD_UNCHANGED)
    assert a is not None, name
    return a


def coverage(path, source):
    alpha = load(path, "mask")
    assert alpha.shape == source.shape[:2] and alpha.dtype == np.uint16
    n, _, stats, _ = cv2.connectedComponentsWithStats((alpha == 0).astype("u1"))
    assert stats[1, 0] == stats[1, 1] == 0  # exterior
    missed = np.count_nonzero((alpha == 0) & (source.max(2) >= 10))
    print(path, "enclosed holes", n - 2, "hole pixels", stats[2:, 4].sum(), "missed >= 10", missed)
    return alpha, n - 2, missed


def check(root, before=None):
    src = load(Path("moonpalette/data"), "demo")
    mask, holes, missed = coverage(root, src)
    assert not holes and not missed
    assert not mask[src.max(2) <= 3].any()
    common = mask == 65535
    if before:
        common &= coverage(before, src)[0] == 65535
    # Fixed coordinates measured on the original demo, independent of the registration.
    # Compare fully opaque points to a sample six pixels toward the centre. This
    # measures a visible colour discontinuity, not an absolute colorimetric error.
    yy, xx = np.indices(mask.shape)
    y, x = yy - 496.5, xx - 516
    r = np.hypot(x, y)
    v, u = np.where(common & (r > 471) & (r < 475))
    assert len(v) > 9000
    cy = v - np.rint(y[v, u] * 6 / r[v, u]).astype(int)
    cx = u - np.rint(x[v, u] * 6 / r[v, u]).astype(int)

    def jump(im):
        diff = im[v, u].astype(float) - im[cy, cx]
        return np.linalg.norm(diff - diff.mean(1, keepdims=True), axis=1).mean()

    print("Common opaque samples", len(v))
    for style in ("none", "chroma", "negative", "negative_black"):
        for mode in ("off", "adaptive", "optical", "local"):
            name = mode + "-" + style
            im = load(root, name)
            assert np.array_equal(im[mask == 0], src[mask == 0])
            assert not np.any(im[common].max(1) == 0)
            score = jump(im)
            if mode == "off":
                baseline = score
            else:
                assert score < baseline
            if before:
                old = jump(load(before, name))
                print(name, f"{old:.3f} -> {score:.3f}")
                if mode != "off":
                    assert score < old
            else:
                print(name, f"{score:.3f}")
    black = load(root, "adaptive-negative_black")
    sky = load(root, "black-sky")
    assert not sky[mask == 0].any()
    assert np.array_equal(black[mask == 65535], sky[mask == 65535])
    for name in ("preview", "detail"):
        frame = load(root, name)[:, :, :3]
        h, w = frame.shape[:2]
        delta = cv2.absdiff(frame, black[:h, :w])
        print(name, "max difference from export", delta.max())
        assert delta.max() <= 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--before", type=Path)
    args = parser.parse_args()
    check(args.root, args.before)
