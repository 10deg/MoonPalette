"""Exercise the running loopback workbench. Run from the repository root."""
import json
import urllib.request
from pathlib import Path
from urllib.error import HTTPError

import cv2
import numpy as np

BASE = "http://127.0.0.1:8918"


def request(opts, body=b"", origin=BASE):
    headers = {"Origin": origin, "X-Render": json.dumps(opts)}
    req = urllib.request.Request(BASE + "/render", body, headers=headers)
    with urllib.request.urlopen(req, timeout=120) as response:
        raw = response.read()
        meta = json.loads(response.headers["X-Result"])
        if opts.get("format") == "report":
            return json.loads(raw), meta
        a = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
        assert a is not None and a.size
        return a, meta


def linear_y(im):
    x = im[:, :, :3][:, :, ::-1].astype(float) / np.iinfo(im.dtype).max
    rgb = np.where(x > .04045, ((x + .055) / 1.055) ** 2.4, x / 12.92)
    return np.sum(rgb * [.2126, .7152, .0722], axis=-1)


def check():
    for path in ("/", "/studio", "/local.js", "/studio.js"):
        with urllib.request.urlopen(BASE + path) as response:
            assert response.status == 200 and len(response.read()) > 1024
    try:
        request({}, origin="http://example.invalid")
        raise AssertionError("foreign origin")
    except HTTPError as e:
        assert e.code == 403
    for width in (768, 1024):
        cfg = dict(original=width == 1024)
        preview, info = request(cfg)
        assert preview.shape[1] == width and info["spectral"] and info["moons"] == 1
        image, _ = request(dict(cfg, format="png"))
        mask, _ = request(dict(cfg, format="mask"))
        legacy, _ = request(dict(cfg, format="legacy"))
        soft, _ = request(dict(cfg, format="png", shoulder=60))
        assert image.dtype == soft.dtype == mask.dtype == np.uint16
        assert np.array_equal(image[mask == 0], soft[mask == 0])
        assert np.abs(preview[:, :, :3].astype(float) - image / 257).max() <= 1.01
        inside = cv2.erode((mask == 65535).astype("u1"), np.ones((7, 7), "u1")) > 0
        y0, y1, y2 = (linear_y(im)[inside] for im in [legacy, image, soft])
        assert abs(np.percentile(y0, 99) - np.percentile(y1, 99)) < .004
        assert abs(np.median(y1) - np.median(y2)) < .003 and np.percentile(y1-y2, 99) > .04
        print(width, "gain", round(info["gain"], 4), "legacy/native/soft Y50,Y99",
              np.round([np.percentile(y, [50, 99]) for y in [y0, y1, y2]], 4).tolist())
        win = Path("results/single") / ("demo" if width == 768 else "limb") / "adaptive-none.png"
        if win.exists():
            diff = cv2.absdiff(preview[:, :, :3], cv2.imread(str(win)))
            print("Windows vs Mac preview MAE", round(diff.mean(), 4), "codes; p99", np.percentile(diff, 99))
            assert diff.mean() < 1
    for fmt, bits in (("tiff", 16), ("jpg", 8), ("cutout", 8)):
        im, _ = request(dict(format=fmt, bits=bits, shoulder=60))
        assert im.dtype.itemsize * 8 == bits
        assert im.shape[2] == (4 if fmt == "cutout" else 3)
    report, _ = request(dict(format="report", shoulder=60))
    assert report["restoration"]["mask"]
    body = Path("moonpalette/data/demo.png").read_bytes()
    _, info = request(dict(cgi=True, palette=0), body)
    assert info["width"] == 1024 and not info["spectral"]
    print("Origins, source upload, CGI, 8/16 bit exports, report OK")


if __name__ == "__main__":
    check()
