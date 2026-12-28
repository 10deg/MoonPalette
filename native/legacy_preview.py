"""Run with the archived v1.1.0 package on PYTHONPATH, separate from the working tree."""
import json
import sys
from pathlib import Path

import cv2

from moonpalette.core import INVERT, Processor, Settings
from moonpalette.preview import display, graded_preview


def main():
    source = Path(sys.argv[1])
    options = json.load(sys.stdin)
    p = Processor.from_files(source)
    if p.input.eclipse == "blood" and not options.get("allow_blood"):
        raise ValueError("blood")
    post = options.get("post", False)
    if p.input.monochrome and not post and not options.get("allow_mono"):
        raise ValueError("mono")
    fields = p.input.capture.fields() if p.input.capture else {}
    if source.stem == "demo":
        fields = dict(when="2026-11-24T22:55:00+08:00", lat=31.23, lon=121.47)
    cfg = p.prepare_auto(Settings(
        **fields, encoding=("auto", "linear", "srgb")[options.get("encoding", 0)],
        mode="post" if post else "full", stretch=options.get("stretch", True) and not post,
        saturation=options.get("saturation", 1 if post else 6), defringe=options.get("defringe", True),
        invert=INVERT[options.get("invert", 0)], moon_only=options.get("only", True),
    ))
    rgb = display(graded_preview(p, cfg)[1])
    print("{}", file=sys.stderr)
    sys.stdout.buffer.write(cv2.imencode(".png", rgb[..., ::-1])[1].tobytes())


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        sys.exit(1)
