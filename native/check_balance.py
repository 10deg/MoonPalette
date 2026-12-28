"""Build a portable histogram comparison and check the local Mac worker at export size."""
import base64
import json
from pathlib import Path

import cv2
import numpy as np

from .check_relief import gray
from .local_server import DATA, ROOT, render

OUT = ROOT / "results/highlight/balance"


def read(raw):
    return cv2.imdecode(np.frombuffer(raw, "u1"), -1)


def view(path, target):
    cfg = dict(relief=100, guard=True, stretch_percent=100, shoulder=0, moon_target=target)
    data, _, meta = render(path, dict(cfg, format="preview", histogram=True))
    hist = meta["histogram"]
    assert hist["count"] == sum(hist["before"]["bins"]) == sum(hist["after"]["bins"])
    assert all(hist["after"][k] <= hist["before"][k] for k in ("p50", "p90"))
    return data, hist, cfg


def export_check(path):
    mask = read(render(path, dict(format="mask", bits=16))[0])
    valid = mask == 65535
    medians = []
    previous = None
    for target in [0, 126]:
        png, hist, cfg = view(path, target)
        export = render(path, dict(cfg, format="png", bits=16))[0]
        full = read(export)
        y = gray(full)
        values = y[valid]
        medians.append(float(np.median(values)))
        p50, p90 = np.percentile(values, [50, 90])
        assert abs(hist["after"]["p50"] - p50) < 2
        assert abs(hist["after"]["p90"] - p90) < 2
        if not target:
            old = full
            original = y
        else:
            assert np.array_equal(old[mask == 0], full[mask == 0])
            dark = valid & (original < 25)
            delta = np.abs(old[dark].astype(int) - full[dark]).max(initial=0)
            print("shadow maximum delta (16-bit)", delta)
            assert delta == 0
            assert not np.any((values == 0) & (original[valid] > 0))
            report = render(path, dict(cfg, format="report"))[0]
            curve = json.loads(report)["editor"]["0"]["look"]["grade"]["curves"][0]
            assert curve[0] == [0, 0] and curve[-1] == [255, 255]
            assert np.all(np.diff(np.asarray(curve), axis=0) > 0)
            (OUT / (path.stem + "-126.json")).write_bytes(report)
        if path == DATA / "demo.png":
            assert np.abs(read(png)[:, :, :3].astype(float) - full / 257).max() <= 1.01
            if target:
                (OUT / "balanced-16bit.png").write_bytes(export)
            rays = y[209:227, 316:334]
            rms = (rays - cv2.GaussianBlur(rays, (0, 0), 1.5)).std()
            if target:
                assert previous is not None and rms >= previous * .98
            else:
                previous = rms
            print("ray texture", round(float(rms), 3))
        print(path.name, target, "full image median", round(float(np.median(y)), 1),
              "opaque Moon p10/50/90/99", np.round(np.percentile(values, [10, 50, 90, 99]), 1),
              "fraction above 170", round(float((values > 170).mean()), 4), flush=True)
    assert medians[1] < medians[0]


def panel(data, h, title, key):
    before = h["before"]["bins"]
    after = h["after"]["bins"]
    ceiling = max(max(before), max(after))
    def line(bins, color):
        pts = " ".join(f"{x},{92 - 85 * v / ceiling:.2f}" for x, v in enumerate(bins))
        return f'<polygon points="0,92 {pts} 255,92" stroke="{color}" stroke-width=".8" fill="{color}" fill-opacity=".19"/>'
    chart = line(before, "#b4bbc6") + line(after, "#8cc7ff")
    median = h["after"]["p50"]
    p90 = h["after"]["p90"]
    mode = int(np.argmax(np.convolve(after, np.ones(7), "valid")) + 3)
    print(key, "preview median", median, "mode", mode, "p90", p90)
    image = base64.b64encode(data).decode()
    return f"""<figure class="{key}"><figcaption><strong>{title}</strong><span>中位 {median}　主峰约 {mode}　P90 {p90}</span></figcaption>
    <div class="crop"><img src="data:image/png;base64,{image}" alt="{title}"></div>
    <svg viewBox="0 0 255 96" preserveAspectRatio="none" aria-label="月面直方图">
      <path stroke="#3b424c" stroke-width=".6" d="M64 0V92 M128 0V92 M192 0V92"/>
      {chart}<path stroke="#d7eaff" stroke-dasharray="3 2" d="M{median} 3V92"/>
    </svg><div class="ticks"><span>0</span><span>64</span><span>128</span><span>192</span><span>255</span></div></figure>"""


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    template = Path(__file__).with_name("balance_check.html").read_text()
    panels = []
    for target, title, key in [(0, "上版 · 层次＋护色", "base"), (140, "明亮", "light"),
                               (126, "均衡", "balanced"), (114, "深调", "deep")]:
        data, h, _ = view(DATA / "demo.png", target)
        (OUT / f"demo-{target}.png").write_bytes(data)
        panels.append(panel(data, h, title, key))
    (OUT / "MoonPalette-Histogram.html").write_text(template.replace("@@PANELS@@", "".join(panels)))
    probe = Path(__file__).with_name("display_probe.html").read_text()
    ref = base64.b64encode((OUT / "demo-126.png").read_bytes()).decode()
    (OUT / "MoonPalette-Display.html").write_text(probe.replace("@@MOON@@", ref))
    for source in (DATA / "demo.png", ROOT / "2026-05-31.tif", ROOT / "2026-11-24.tif"):
        export_check(source)
        if source.stem != "demo":
            for target in (0, 126):
                (OUT / f"{source.stem}-{target}.png").write_bytes(view(source, target)[0])
