"""Make a self-contained, offline Windows display check using the actual native exports."""
import base64
from pathlib import Path

import cv2
import numpy as np

from .check_local import linear_y
from .local_server import DATA, ROOT, render

OUT = ROOT / "results/highlight/windows"


def generate():
    OUT.mkdir(exist_ok=True, parents=True)
    cards = []
    metrics = ["name,median,p99,detail_rms"]
    for key, title, percent, bits in [
        ("source", "示例原片", 0, 8),
        ("35", "轻拉伸 35%", 35, 8),
        ("65", "中拉伸 65%", 65, 8),
        ("100", "原版 100%", 100, 8),
        ("0", "彩月 · 不拉伸", 0, 8),
        ("35-16bit", "轻拉伸 35% · 16 位", 35, 16),
    ]:
        data, _, meta = render(DATA / "demo.png", dict(
            format="source" if key == "source" else "png",
            stretch_percent=percent, bits=bits, shoulder=0,
        ))
        (OUT / (key + ".png")).write_bytes(data)
        im = cv2.imdecode(np.frombuffer(data, np.uint8), -1)
        assert im.shape[:2] == (744, 768) and im.dtype.itemsize * 8 == bits
        y = linear_y(im[92:284, 221:413])
        code = 255 * np.where(y <= .0031308, 12.92*y, 1.055*y**(1/2.4)-.055)
        mid, peak = np.percentile(code, [50, 99])
        detail = np.std(code - cv2.GaussianBlur(code, (0, 0), 1.5))
        metrics.append(f"{key},{mid:.2f},{peak:.2f},{detail:.3f}")
        if key == "35":
            light = code
            assert abs(meta["gain"] - 1.71) < .02 and 135 < mid < 145
        elif key == "35-16bit":
            assert np.max(np.abs(code - light)) < 1
        elif key == "100":
            assert mid > 180 and np.median(light) < mid - 40
        elif key == "0":
            assert meta["gain"] == 1 and mid < 120
        gain = "未处理" if key == "source" else f"{meta['gain']:.2f}×"
        uri = base64.b64encode(data).decode()
        group = "alt" if key in ("0", "35-16bit") else "main"
        cards.append(f'<figure class="{group} card-{key}"><figcaption>{title}</figcaption>'
                     f'<div class="crop"><img src="data:image/png;base64,{uri}" alt="{title}"></div>'
                     f'<small>{gain}　上部中值 {mid:.0f}</small></figure>')
    (OUT / "metrics.csv").write_text("\n".join(metrics)+"\n")
    (OUT / "35.json").write_bytes(render(DATA / "demo.png", dict(
        format="report", stretch_percent=35, shoulder=0))[0])
    grey = "".join(f'<span><i style="background:rgb({v},{v},{v})"></i>{v}</span>'
                   for v in (96,116,140,162,186,200,212,224,235,245,250,255))
    template = Path(__file__).with_name("display_check.html").read_text()
    page = template.replace("@@CARDS@@", "".join(cards)).replace("@@GREY@@", grey)
    (OUT / "MoonPalette-SDR.html").write_text(page, encoding="utf-8")
    print("\n".join(metrics))


if __name__ == "__main__":
    generate()
