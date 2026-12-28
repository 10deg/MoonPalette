"""Loopback-only Mac workbench. Each render runs in a short-lived, isolated process."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from moonpalette.server import Handler, Workspace

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "build/local"
DATA = ROOT / "build/native/MoonPalette-Native/data"
PAGES = {"/": ("local.html", "text/html"), "/local.js": ("local.js", "text/javascript")}
FORMATS = {
    "preview": "image/png", "legacy": "image/png", "source": "image/png",
    "png": "image/png", "mask": "image/png", "cutout": "image/png",
    "tiff": "image/tiff", "jpg": "image/jpeg", "report": "application/json",
}
SLOTS = threading.BoundedSemaphore(2)


def render(file, options):
    fmt = options.get("format", "preview")
    if fmt not in FORMATS or options.get("bits", 16) not in (8, 16):
        raise ValueError("format")
    env = dict(os.environ, OPENCV_IO_MAX_IMAGE_PIXELS="100000000")
    if fmt == "legacy":
        env["PYTHONPATH"] = str(LOCAL / "v110")
        cmd = [sys.executable, "-B", ROOT / "native/legacy_preview.py", file]
    else:
        cmd = [LOCAL / "moon-render", file, DATA]
    job = subprocess.run(cmd, input=json.dumps(options, allow_nan=False).encode(), cwd=ROOT,
                         env=env, capture_output=True, timeout=120)
    try:
        meta = json.loads(job.stderr.splitlines()[-1])
    except (IndexError, ValueError):
        raise ValueError("render") from None
    if job.returncode or not job.stdout:
        raise ValueError(meta.get("error", "render"))
    return job.stdout, "image/tiff" if fmt == "cutout" and meta["tiff"] else FORMATS[fmt], meta


class Local(Handler):
    def do_GET(self):
        if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
            return self.send_error(403)
        if self.path in PAGES:
            file, mime = PAGES[self.path]
            return self.reply((ROOT / "native" / file).read_bytes(), mime + "; charset=utf-8")
        if self.path == "/studio":
            return self.reply((ROOT / "moonpalette/web/index.html").read_bytes(), "text/html; charset=utf-8")
        super().do_GET()

    def do_POST(self):
        if self.path != "/render":
            return super().do_POST()
        host = f"127.0.0.1:{self.server.server_port}"
        if (self.headers.get("Host") != host or self.headers.get("Origin", "http://" + host) != "http://" + host
                or not self.headers.get("X-Render")):
            return self.send_error(403)
        try:
            opts = json.loads(self.headers["X-Render"])
            length = int(self.headers.get("Content-Length", "0"))
            if not isinstance(opts, dict) or not 0 <= length <= 640 << 20:
                raise ValueError("format")
            with SLOTS, tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
                if length:
                    # Never expose an endpoint which accepts a filesystem path.
                    file = Path(tmp) / "upload"
                    with file.open("wb") as out:
                        while length:
                            chunk = self.rfile.read(min(length, 1 << 20))
                            if not chunk:
                                raise ValueError("upload")
                            out.write(chunk)
                            length -= len(chunk)
                else:
                    file = (ROOT / "moonpalette/data" if opts.get("original") else DATA) / "demo.png"
                payload, mime, meta = render(file, opts)
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("X-Result", json.dumps(meta, allow_nan=False))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ValueError, TypeError, OSError, subprocess.TimeoutExpired) as e:
            self.reply(json.dumps({"error": str(e)}).encode(), status=400)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8918)
    args = parser.parse_args()
    if not (LOCAL / "moon-render").is_file() or not (LOCAL / "v110/moonpalette/core.py").is_file():
        parser.error("请先运行 bash native/build-local.sh")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Local) as server:
        server.workspace, server.studio = Workspace(), Workspace()
        print(f"MoonPalette  http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
