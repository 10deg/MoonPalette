"""Single-user loopback adapter. No file paths accepted from HTTP clients."""

import io
import json
import secrets
import threading
import traceback
import webbrowser
import zipfile
from base64 import b64encode
from copy import copy
from dataclasses import asdict, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import cv2
import numpy as np

from . import discs, reports
from .analysis import framing, preview
from .assets import asset, check_desktop_assets
from .core import (
    INVERT,
    ORDERS,
    PALETTES,
    Processor,
    Settings,
    black_sky,
    composite,
    develop,
    develop_base,
    finish,
    style_output,
)
from .files import load, output_extension
from .grading import apply_grade
from .joint import calibrate
from .matching import anchor
from .partial import Calibration
from .preview import (
    PreviewCache,
    appearance,
    display,
    display_variant,
    edge_sample,
    film_preview,
    graded_preview,
    studio_batch,
)
from .preview import reduced_layers as reduced_layers
from .seestar import read_capture

ROOT = Path(__file__).parent
STATIC = {
    "/joint.html": ("index.html", "text/html"),
    "/lab.html": ("joint.html", "text/html"),
    "/joint.css": ("joint.css", "text/css"),
    "/joint.js": ("joint.js", "text/javascript"),
    "/advanced.html": ("advanced.html", "text/html"),
    "/grading.css": ("grading.css", "text/css"),
    "/controls.css": ("controls.css", "text/css"),
    "/capture.js": ("capture.js", "text/javascript"),
    "/disc-picker.js": ("disc-picker.js", "text/javascript"),
    "/grading.js": ("grading.js", "text/javascript"),
    "/effects.js": ("effects.js", "text/javascript"),
    "/studio.css": ("studio.css", "text/css"),
    "/studio.js": ("studio.js", "text/javascript"),
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/logo.svg": ("logo.svg", "image/svg+xml"),
    "/moonpalette.svg": ("logo.svg", "image/svg+xml"),
}


def url(image):
    if image.ndim == 3:
        image = cv2.cvtColor(image, cv2.COLOR_RGB2BGR)
    return "data:image/png;base64," + b64encode(cv2.imencode(".png", image)[1]).decode()


def view(proc, cfg, initial, cache=None, studio=False):
    before, out, valid = graded_preview(proc, cfg, cache)
    rgb = display(out)
    result = dict(after=url(rgb), report=proc.report(cfg, portable=False))
    if cfg.moon_index > 0:
        result["disc_map"] = url(proc.disc_labels(cfg))
    if not studio:
        result["hist"] = [
            np.bincount(c[valid] // 2, minlength=128).tolist() for c in cv2.split(rgb)
        ]
    if initial or result["report"]["orientation"]["changed"]:
        result["before"] = url(display(before))
        if not studio:
            result["mask"] = url(valid.astype("uint8") * 255)
    return result


def inspect_image(payload):
    """Preview the decoded observation without fitting or replacing an existing session."""
    source = load(payload)
    raw, encoding = source.resolve("auto")
    image = preview(raw, encoding)
    # Keep the legacy border hint separate from the fit's padding and radius checks.
    kind = framing(source.photograph(image), check_padding=False)
    return json.dumps(
        dict(
            before=url(display(image)),
            framing=kind,
            suggest_partial=kind == "partial",
            size=list(raw.shape[1::-1]),
            dtype=str(source.raw.dtype),
            profile=source.description("auto"),
            capture=source.capture.web() if source.capture else None,
            warning=source.warning,
            eclipse=source.eclipse,
            monochrome=source.monochrome,
            detected_moons=source.multiple.count if source.multiple else None,
        )
    ).encode()


def palette_cards(proc, cfg, cache):
    layers = cache.layers(proc, cfg, small=True)
    transform = proc.transform(cfg)
    cards = {}
    for name in PALETTES:
        image = develop(layers, proc.source, replace(cfg, palette=name))
        cards[name] = url(display_variant(proc, cfg, image, transform))
    return json.dumps(cards).encode()


def look_cards(proc, cfg, payload, cache):
    """Render saved colour recipes with the current photo's own calibration."""
    rows = json.loads(payload)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 24:
        raise ValueError("配色预览数量无效")
    layers = cache.layers(proc, cfg, small=True)
    transform = proc.transform(cfg)
    cards = []
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"palette", "order", "invert", "grade"}:
            raise ValueError("配色参数不完整")
        image = develop(layers, proc.source, replace(cfg, **row))
        cards.append(url(display_variant(proc, cfg, image, transform)))
    return json.dumps(cards).encode()


def mixer_cards(proc, cfg, payload, cache=None):
    """Compare matrices on the same observation with all other controls held fixed."""
    matrices = json.loads(payload)
    if not isinstance(matrices, list) or not 1 <= len(matrices) <= 6:
        raise ValueError("每次可预览 1 至 6 个混色方案")
    grades = [replace(cfg.grade, mixer=m) for m in matrices]
    layers = (cache or PreviewCache()).layers(proc, cfg, small=True)
    base = develop_base(layers, proc.source, cfg)
    transform = proc.transform(cfg)
    cards = [
        url(display_variant(proc, cfg, finish(base, proc.source, replace(cfg, grade=g)), transform))
        for g in grades
    ]
    return json.dumps(cards).encode()


def variations(proc, cfg, cache=None):
    """Render two chroma bases once and share them across channel permutations."""
    cards = {mode: {} for mode in INVERT}
    layers = (cache or PreviewCache()).layers(proc, cfg, small=True)
    transform = proc.transform(cfg)
    normal = develop_base(layers, proc.source, replace(cfg, order="RGB", invert="none"))
    chroma = develop_base(layers, proc.source, replace(cfg, order="RGB", invert="chroma"))
    for mode, base in (
        ("none", normal),
        ("chroma", chroma),
        ("negative", style_output(normal, "RGB", True)),
    ):
        for order in ORDERS:
            graded = apply_grade(style_output(base, order, False), cfg.grade)
            cards[mode][order] = url(
                display_variant(proc, cfg, composite(graded, proc.source, cfg), transform)
            )
            if mode == "negative":
                masked = black_sky(graded, proc.source)
                cards["negative_black"][order] = (
                    cards[mode][order]
                    if masked is graded
                    else url(
                        display_variant(proc, cfg, composite(masked, proc.source, cfg), transform)
                    )
                )
    return json.dumps(cards).encode()


def edge_preview(proc, cfg, side, cache=None):
    data = edge_sample(proc, cfg, side, cache)
    if "off" in data:
        data.update(off=url(data["off"]), on=url(data["on"]))
    return json.dumps(data).encode()


def studio_view(result, settings, token, cache=None, active=0, film=False):
    # The full spatial coefficients and independent renders belong in diagnostics,
    # not in each slider response.
    photos = []
    if not 0 <= active < len(settings):
        raise ValueError("无效图像序号")
    for i, (proc, cfg) in enumerate(zip(result.calibrated, settings)):
        doc = proc.report(cfg, portable=False)
        if doc.get("source_match"):
            # Do not resend the embedded full-disc thumbnail on every slider change.
            doc["settings"]["calibration"] = None
        proxy = film and i != active
        if proxy:
            before, after = film_preview(proc, cfg, cache)
        else:
            before, after, _ = graded_preview(proc, cfg, cache if i == active else None)
        photos.append(
            dict(
                proxy=proxy,
                before=url(display(before)) if proxy or doc["orientation"]["changed"] else None,
                after=url(display(after)),
                disc_map=url(proc.disc_labels(cfg)) if cfg.moon_index > 0 and not proxy else None,
                report={
                    k: doc.get(k)
                    for k in (
                        "warnings",
                        "eclipse",
                        "monochrome",
                        "detected_moons",
                        "smoothing",
                        "cutout_format",
                        "selected_moons",
                        "method",
                        "pairs",
                        "settings",
                        "input_profile",
                        "tone_gain",
                        "chroma_sigma_px",
                        "detail_cap",
                        "confidence",
                        "stretch_peak",
                        "limb_width_px",
                        "limb_arc",
                        "ridge_depth_px",
                        "limb_reference",
                        "optics",
                        "orientation",
                        "pose",
                        "peak",
                        "crop_origin",
                        "source_match",
                        "geodetic",
                    )
                },
            )
        )
    joint = (
        None
        if result.diagnostics.get("independent")
        else {
            key: result.diagnostics[key]
            for key in ("algorithm", "accepted", "applied", "common", "indices", "reference")
            if key in result.diagnostics
        }
    )
    return json.dumps(dict(token=token, joint=joint, photos=photos), allow_nan=False).encode()


class JointWorkspace:
    def __init__(self, cache=None):
        self.cache = cache or PreviewCache()
        self.token = None
        self.result = None
        self.post_only = None

    def run(self, route, token, cfg, payload, query, metadata, disc_settings=None):
        if route == "/joint/fit":
            rows = json.loads(metadata)
            if not isinstance(rows, list) or len(rows) < 2:
                raise ValueError("需要多幅图像")
            jobs = []
            configs = []
            start = 0
            for row in rows:
                if (
                    not isinstance(row, dict)
                    or type(row.get("size")) is not int
                    or row["size"] <= 0
                ):
                    raise ValueError("无效图像长度")
                stop = start + row["size"]
                if stop > len(payload):
                    raise ValueError("图像传输不完整")
                job = Processor.from_files(payload[start:stop])
                if self.result and token == self.token and len(jobs) < len(self.result.calibrated):
                    saved = self.result.calibrated[len(jobs)].input.saved_mask
                    if saved and saved.fingerprint == job.input.fingerprint:
                        job = Processor(saved.attach(job.input))
                jobs.append(job)
                configs.append(
                    replace(
                        cfg,
                        when=row.get("when", ""),
                        moon_index=row.get("moon_index", -1),
                        lat=float(row.get("lat", 0)),
                        lon=float(row.get("lon", 0)),
                        elevation=float(row.get("elevation", 0)),
                    )
                )
                start = stop
            if start != len(payload):
                raise ValueError("无效数据长度")
            algorithm = query.get("algorithm", ["surface"])[0]
            if "studio" in query:
                selected = int(query.get("reference", ["-1"])[0])
                result = studio_batch(
                    jobs, configs, algorithm, None if selected == -1 else selected
                )
                self.batch = (configs, algorithm)
            elif cfg.mode == "full":
                result = calibrate(jobs, configs, algorithm=algorithm)
            else:
                raise ValueError("请在主工作区处理局部或仅后期批次")
            self.requested = (cfg.mode == "post", cfg.calibration)
            self.result = result
            self.post_only = None
            self.token = secrets.token_hex(16)
        elif self.result is None or self.token != token:
            raise ValueError("联合工作区已更新，请重新计算")
        elif route == "/joint/restore":
            images = [p.input for p in self.result.calibrated]
            session = reports.read(payload, images)
            jobs = [Processor(row.image(image)) for row, image in zip(session.records, images)]
            configs = [
                replace(row.cfg, calibration=session.calibration, mode="partial")
                if row.cfg.mode == "partial"
                else row.cfg
                for row in session.records
            ]
            result = studio_batch(jobs, configs, session.algorithm, session.pin)
            new_token = secrets.token_hex(16)
            data = json.loads(
                studio_view(
                    result,
                    result.settings,
                    new_token,
                    self.cache,
                    int(query.get("index", ["0"])[0]),
                    film=True,
                )
            )
            data["restored"] = session.web()
            response = json.dumps(data, allow_nan=False).encode()
            self.token, self.result, self.post_only = new_token, result, None
            self.requested = (configs[0].mode == "post", session.calibration)
            self.batch = (configs, session.algorithm)
            return response
        elif route == "/joint/reference":
            if "studio" not in query or self.requested[0] or cfg.mode == "post":
                raise ValueError("仅联合校色可选参考图")
            selected = int(query.get("reference", ["-1"])[0])
            eligible = self.result.diagnostics.get("indices", [])
            if not eligible or (selected != -1 and selected not in eligible):
                raise ValueError("请从参与联合校色的整月照片中选择参考图")
            configs, algorithm = self.batch
            # Reuse the decoded inputs and individual fits. A crop must inherit
            # the *new* final model of its verified source, never the old one.
            jobs = [
                copy(p) if i in eligible else Processor(p.input)
                for i, p in enumerate(self.result.independent)
            ]
            self.result = studio_batch(jobs, configs, algorithm, None if selected < 0 else selected)
            self.token = secrets.token_hex(16)
        result = self.result
        if (
            "studio" in query
            and query.get("bypass") == ["1"]
            and cfg.mode == "post"
            and not self.requested[0]
        ):
            # Share decoded originals. Preparing a post frame on a fitted processor
            # would replace its model and lose joint corrections and source matches.
            if self.post_only is None:
                jobs = [Processor(p.input) for p in result.independent]
                settings = [
                    replace(
                        cfg,
                        when=c.when,
                        lat=c.lat,
                        lon=c.lon,
                        elevation=c.elevation,
                        moon_index=c.moon_index,
                    )
                    for c in result.settings
                ]
                self.post_only = studio_batch(jobs, settings, "surface")
            result = self.post_only
        elif (cfg.mode == "post", cfg.calibration) != self.requested:
            raise ValueError("处理模式或整月参数已变化，请重新处理")
        if route == "/joint/csv":
            if result.diagnostics.get("independent"):
                raise ValueError("独立处理没有共同位置")
            return result.site_csv()
        settings = [appearance(c, cfg) for c in result.settings]
        # Per-file looks must survive proxy refreshes and switching the active
        # photo. Joint fitting and global canvas controls remain shared.
        if disc_settings:
            if not isinstance(disc_settings, dict):
                raise ValueError("无效月盘设置")
            for j, opt in enumerate(settings):
                key = str(j) if opt.moon_index > 0 else "shared"
                look = disc_settings.get(key, {})
                if not isinstance(look, dict) or set(look) - set(discs.CONTROLS) - {"moon_edits"}:
                    raise ValueError("无效月盘调整参数")
                settings[j] = replace(opt, **look)
        fmt = query.get("fmt", ["tiff"])[0]
        bits = int(query["bits"][0]) if "bits" in query else None
        if route in (
            "/joint/export",
            "/joint/edge",
            "/joint/variations",
            "/joint/mixers",
            "/joint/palettes",
            "/joint/looks",
        ):
            i = int(query.get("index", ["-1"])[0])
            if not 0 <= i < len(settings):
                raise ValueError("无效图像序号")
            if route == "/joint/edge":
                return edge_preview(
                    result.calibrated[i], settings[i], query.get("side", ["top"])[0], self.cache
                )
            if route == "/joint/variations":
                return variations(result.calibrated[i], settings[i], self.cache)
            if route == "/joint/looks":
                return look_cards(result.calibrated[i], settings[i], payload, self.cache)
            if route == "/joint/palettes":
                return palette_cards(result.calibrated[i], settings[i], self.cache)
            if route == "/joint/mixers":
                return mixer_cards(result.calibrated[i], settings[i], payload, self.cache)
            return discs.export(
                result.calibrated[i], settings[i], fmt, query.get("scope", ["merged"])[0], bits=bits
            )
        if route == "/joint/archive":
            # Keep archive names independent of user-provided paths.
            if (
                sum(
                    np.prod(p.transform(c)["output_size"])
                    * (16 if fmt == "original" else 8 if fmt == "cutout" else 6)
                    for p, c in zip(result.calibrated, settings)
                )
                > 640 * 1024**2
            ):
                raise ValueError("整组导出超过 640 MiB，请切换到逐张导出")
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, "w") as archive:
                for i, (proc, opts) in enumerate(zip(result.calibrated, settings), 1):
                    ext = output_extension(fmt, proc.input.cutout_format)
                    name = f"{i:02d}_{opts.when[:10] or 'moon'}_{opts.palette}_{fmt}.{ext}"
                    if opts.invert != "none" or opts.order != "RGB":
                        name = name.replace(f"_{fmt}.", f"_{opts.order}_{opts.invert}_{fmt}.")
                    archive.writestr(name, proc.export(opts, fmt, bits=bits))
            return stream.getvalue()
        if route == "/joint/report":
            if result.diagnostics.get("independent"):
                report = dict(
                    joint=None,
                    observations=[
                        dict(output=p.report(c)) for p, c in zip(result.calibrated, settings)
                    ],
                )
            else:
                report = replace(result, settings=settings).report()
            return json.dumps(report, ensure_ascii=False, allow_nan=False).encode()
        if route not in ("/joint/fit", "/joint/preview", "/joint/reference"):
            raise ValueError("未知联合操作")
        if "studio" in query:
            return studio_view(
                result,
                settings,
                self.token,
                self.cache,
                int(query.get("index", ["0"])[0]),
                film=query.get("film") == ["1"],
            )
        previews = []
        report = replace(result, settings=settings).report()
        for a, b, opts in zip(result.independent, result.calibrated, settings):
            pair = []
            for proc in (a, b):
                image = proc.preview(opts)[1]
                scale = min(1.0, 1000 / max(image.shape))
                small = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                pair.append(url(display(small)))
            previews.append(pair)
        return json.dumps(
            dict(token=self.token, report=report, previews=previews),
            ensure_ascii=False,
            allow_nan=False,
        ).encode()


class Workspace:
    def __init__(self):
        self.lock = threading.Lock()
        self.cache = PreviewCache()
        self.joint = JointWorkspace(self.cache)
        self.current = None
        self.fitted = None
        self.token = None
        self.post_only = None

    def run(
        self,
        route,
        token,
        cfg,
        payload,
        fmt,
        side="top",
        *,
        studio=False,
        ref_size=0,
        bypass=False,
        scope="merged",
        bits=None,
    ):
        if route == "/validate-calibration":
            if len(payload) > 65536:
                raise ValueError("请选择整月参数文件")
            return json.dumps(asdict(Calibration.parse(json.loads(payload)))).encode()
        if route == "/inspect":
            return inspect_image(payload)
        if route == "/capture":
            capture = read_capture(payload)
            return json.dumps(capture.web() if capture else None).encode()
        proc = self.current
        opening = route in ("/open", "/demo")
        if not opening and (proc is None or token != self.token):
            raise ValueError("工作区已更新，请重新导入图像")
        if studio and not opening and bypass and cfg.mode == "post":
            if self.fitted.mode != "post":
                if self.post_only is None:
                    self.post_only = Processor(proc.input)
                proc = self.post_only
        elif studio and not opening and self.fitted is not None:
            # Never switch a fitted crop back to the default disc pipeline on an
            # effect change, a native-size export or the edge inspection path.
            cfg = replace(cfg, mode=self.fitted.mode, calibration=self.fitted.calibration)
        if opening:
            # Fit both files atomically, retaining the previous session on failure.
            ref = None
            if ref_size:
                if not 0 < ref_size <= len(payload) or cfg.mode != "full":
                    raise ValueError("参考图仅适用于整月单图，请检查文件大小")
                ref = load(payload[-ref_size:])
                payload = payload[:-ref_size]
            raw = load(asset("demo.png")) if route == "/demo" else load(payload)
            if studio and proc and token == self.token and proc.input.saved_mask:
                saved = proc.input.saved_mask
                if saved.fingerprint == raw.fingerprint:
                    raw = saved.attach(raw)
            proc = Processor(raw, ref)
            if studio and route == "/open":
                cfg = proc.prepare_auto(cfg)
        elif route == "/report":
            return json.dumps(proc.report(cfg), ensure_ascii=False, allow_nan=False).encode()
        elif route == "/restore":
            proc = self.current
            session = reports.read(payload, [proc.input], proc.ref_input)
            row = session.records[0]
            cfg = row.cfg
            if not studio and cfg.mode == "partial":
                raise ValueError("请在主工作区恢复局部月面报告")
            proc = Processor(row.image(proc.input), proc.ref_input if row.reference else None)
            data = view(proc, cfg, True, self.cache, studio)
            new_token = secrets.token_hex(16)
            response = json.dumps(
                dict(data, token=new_token, restored=session.web()), allow_nan=False
            ).encode()
            self.current, self.fitted, self.token, self.post_only = proc, cfg, new_token, None
            return response
        elif route == "/calibration":
            return json.dumps(asdict(proc.calibration(cfg))).encode()
        elif route == "/reference":
            proc = Processor(self.current.input, load(payload))
        elif route == "/standard":
            proc = Processor(self.current.input)
        elif route == "/variations":
            return variations(proc, cfg, self.cache)
        elif route == "/looks":
            return look_cards(proc, cfg, payload, self.cache)
        elif route == "/palettes":
            return palette_cards(proc, cfg, self.cache)
        elif route == "/mixers":
            return mixer_cards(proc, cfg, payload, self.cache)
        elif route == "/edge":
            return edge_preview(proc, cfg, side, self.cache)
        elif route == "/export":
            return discs.export(proc, cfg, fmt, scope, bits=bits)
        elif route != "/preview":
            raise ValueError("无效操作")
        replace_source = opening or route in ("/reference", "/standard")
        initial = replace_source or proc._key != cfg.analysis_key
        # The studio already has the unrotated original from /inspect.
        need_before = (initial and (not studio or route == "/demo")) or (
            studio and cfg.encoding != "auto"
        )
        result = view(proc, cfg, need_before, self.cache, studio)
        if replace_source:
            self.token = secrets.token_hex(16)
            self.current = proc
            self.fitted = cfg
            self.post_only = None
        return json.dumps(
            dict(result, token=self.token), ensure_ascii=False, allow_nan=False
        ).encode()


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, mime="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/atlas.png":
            gray = cv2.resize(anchor().rgb[..., 0], (224, 224), interpolation=cv2.INTER_AREA)
            return self.reply(cv2.imencode(".png", np.uint8(gray * 255))[1].tobytes(), "image/png")
        if self.path not in STATIC:
            return self.send_error(404)
        file, mime = STATIC[self.path]
        self.reply((ROOT / "web" / file).read_bytes(), mime + "; charset=utf-8")

    def do_POST(self):
        expected = "127.0.0.1:" + str(self.server.server_port)
        if (
            self.headers.get("Host") != expected
            or self.headers.get("Origin", "http://" + expected) != "http://" + expected
            or "X-Settings" not in self.headers
        ):
            return self.send_error(403)
        try:
            options = json.loads(self.headers["X-Settings"])
            if not isinstance(options, dict):
                raise ValueError("设置格式错误")
            disc_settings = options.pop("disc_settings", None)
            cfg = Settings(**options)
            length = int(self.headers.get("Content-Length", 0))
            route = urlsplit(self.path)
            if route.path in ("/restore", "/joint/restore") and length > reports.LIMIT:
                raise ValueError("处理报告超过 64 MiB，请检查文件")
            query = parse_qs(route.query)
            fmt = query.get("fmt", ["tiff"])[0]
            if not 0 <= length <= 640 * 1024 * 1024:
                raise ValueError("文件超过 640 MiB")
            ws = self.server.studio if "studio" in parse_qs(route.query) else self.server.workspace
            with ws.lock:
                if route.path.startswith("/joint/"):
                    data = ws.joint.run(
                        route.path,
                        self.headers.get("X-Token"),
                        cfg,
                        self.rfile.read(length),
                        parse_qs(route.query),
                        self.headers.get("X-Observations", "[]"),
                        disc_settings,
                    )
                else:
                    data = ws.run(
                        route.path,
                        self.headers.get("X-Token"),
                        cfg,
                        self.rfile.read(length),
                        fmt,
                        parse_qs(route.query).get("side", ["top"])[0],
                        studio=ws is self.server.studio,
                        bypass=parse_qs(route.query).get("bypass") == ["1"],
                        ref_size=int(parse_qs(route.query).get("ref_size", ["0"])[0]),
                        scope=query.get("scope", ["merged"])[0],
                        bits=int(query["bits"][0]) if "bits" in query else None,
                    )
            self.reply(
                data,
                "application/octet-stream"
                if route.path in ("/export", "/joint/export", "/joint/archive", "/joint/csv")
                else "application/json",
            )
        except (ValueError, TypeError, OverflowError) as exc:
            self.reply(json.dumps(dict(error=str(exc))).encode(), status=400)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            traceback.print_exc()
            self.reply(
                json.dumps(dict(error="处理失败，请检查文件格式、图像尺寸和内存")).encode(),
                status=500,
            )


def serve(port, launch, *, parent=None):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.workspace = Workspace()
        server.studio = Workspace()
        url = "http://127.0.0.1:" + str(server.server_port) + "/"
        print("MoonPalette  " + url, flush=True)
        if launch:
            webbrowser.open(url)
        if parent is not None:
            # The desktop window owns this pipe. EOF also covers a crashed parent.
            def watch_window():
                parent.read(1)
                server.shutdown()

            threading.Thread(target=watch_window, daemon=True).start()
        try:
            server.serve_forever(poll_interval=0.15)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    import errno
    import sys

    check_desktop_assets()
    # Prefer the same isolated origin between launches for locally saved looks.
    try:
        serve(18917, False, parent=sys.stdin.buffer)
    except OSError as exc:
        if exc.errno not in (errno.EADDRINUSE, errno.EACCES):
            raise
        serve(0, False, parent=sys.stdin.buffer)
