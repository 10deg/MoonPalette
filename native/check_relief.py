"""Compare local contrast and clipping at unchanged full auto stretch on real files."""
import base64
import json
from pathlib import Path

import cv2
import numpy as np

from .local_server import DATA, ROOT, render

OUT = ROOT / "results/highlight/relief"
MODES = {"baseline": (0, False), "guard": (0, True), "texture": (100, False), "new": (100, True)}


def gray(im):
    a = im[:, :, :3].astype(np.float32) / np.iinfo(im.dtype).max
    y = np.sum(np.where(a > .04045, ((a + .055) / 1.055)**2.4, a / 12.92) *
               np.array([.0722, .7152, .2126], 'f'), axis=2)
    return 255 * np.where(y <= .0031308, 12.92*y, 1.055*y**(1/2.4) - .055)


def check(path, demo=False):
    def output(fmt, options=None, bits=16):
        raw = render(path, dict(options or {}, format=fmt, bits=bits))[0]
        return cv2.imdecode(np.frombuffer(raw, 'u1'), -1)

    mask = output("mask")
    body = mask == 65535
    print(path.name, "opaque pixels", body.sum(), flush=True)
    for name, (relief, guard) in MODES.items():
        if not demo and name in {"guard", "texture"}:
            continue
        opts = dict(relief=relief, guard=guard, stretch_percent=100, shoulder=0)
        im = output("png", opts)
        y = gray(im)
        if name == "baseline":
            source, orig = im, y
        else:
            untouched = (orig < 165) | ~body
            assert np.array_equal(source[untouched], im[untouched])
        if name == "guard":
            assert np.abs(y - orig).max() < .05
        high = (orig > 196) & body
        residual = y - cv2.GaussianBlur(y, (0, 0), 1.5)
        print(name, "Y50/99", np.round(np.percentile(y[body], [50, 99]), 2),
              "bright sample count", high.sum(), "high texture", round(float(residual[high].std()), 3),
              "pixels with a channel >245", (im.max(2)[body] > 245 * 257).sum())
        if demo:
            assert abs(np.median(y[body]) - np.median(orig[body])) < .01
            data = render(path, dict(opts, format="png", bits=8))[0]
            (OUT / (name + ".png")).write_bytes(data)
            view = output("preview", opts)[:, :, :3]
            assert np.max(np.abs(im.astype('f') / 257 - view)) < 1.01
            for tag, patch in [
                ("upper", np.s_[92:284, 221:413]),
                ("crater", np.s_[150:166, 329:345]),
                ("rays", np.s_[209:227, 316:334]),
            ]:
                local = y[patch]
                def rms(a):
                    return float(np.std(a - cv2.GaussianBlur(a, (0, 0), 1.5)))
                print(tag, "Y50/99", np.round(np.percentile(local, [50, 99]), 2),
                      "detail", round(rms(local), 3), "any>245",
                      round(100 * (im[patch].max(2) > 245 * 257).mean(), 2))
                if name == "new":
                    assert rms(local) > rms(orig[patch])
                    assert np.median(local) < np.median(orig[patch])
            if name == "new":
                report = render(path, dict(opts, format="report"))[0]
                state = json.loads(report)["editor"]["0"]
                assert state["highlight_guard"] and state["highlight_relief"] == 1
                (OUT / "report.json").write_bytes(report)
        elif name == "new":
            # Check block boundaries for abrupt changes in the adjustment.
            change = y - orig
            jumps = np.mean(np.abs(change[1:] - change[:-1]), axis=1)
            assert np.max(jumps[383::384]) <= np.percentile(jumps, 99.9) * 1.5
            print("max mean change across strip seams", round(float(max(jumps[383::384])), 3))


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    check(DATA / "demo.png", True)
    panels = []
    for key, title in (("baseline", "C++ 原版"), ("new", "层次＋护色"),
                       ("texture", "仅调亮区层次"), ("guard", "仅保护颜色通道")):
        data = base64.b64encode((OUT / (key + ".png")).read_bytes()).decode()
        panels.append(f'<figure class="{key}"><figcaption>{title}</figcaption>'
                      f'<div class="crop"><img alt="{title}" src="data:image/png;base64,{data}">'
                      '</div></figure>')
    html = Path(__file__).with_name("relief_check.html").read_text()
    (OUT / "MoonPalette-Detail.html").write_text(html.replace("@@PANELS@@", "".join(panels)))
    for day in ["2026-05-31", "2026-11-24"]:
        check(Path(day + ".tif"))

