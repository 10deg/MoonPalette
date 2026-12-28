"""Build an offline comparison of paired default and lunar-only stress runs."""

import argparse
import json
from pathlib import Path

from .observation_cases import CASES
from .stress_observations import collect


def write_report(root):
    trials = {r["id"]: r for r in collect(root / "protected")}
    rows = collect(root)
    if not rows or {r["id"] for r in rows} != trials.keys():
        raise ValueError("普通处理和仅处理月亮的案例不一致")
    for r in rows:
        name = r["id"]
        test = trials[name]
        if any(r[k] != test[k] for k in ("source", "seed", "detail", "width", "height")):
            raise ValueError(f"对照条件不一致 {name}")
        if r.get("moon_only") or not test["moon_only"]:
            raise ValueError(f"处理模式不一致 {name}")
        r["protected"] = test
        r["retained"] = (root / "tiff" / (name + ".tif")).is_file()
        for row, base in ((r, root), (test, root / "protected")):
            for suffix in (
                ("in", "detail", "out", "mask", "crop")
                if row["stage"] == "done"
                else ("in", "detail")
            ):
                if not (base / "images" / f"{name}-{suffix}.jpg").is_file():
                    raise FileNotFoundError(f"{name}-{suffix}.jpg")
    order = ["clean", *CASES]
    rows.sort(key=lambda row: (order.index(row["case"]), row["id"]))
    payload = json.dumps(rows, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf8")
    (root / "index.html").write_text(template.replace("/*DATA*/", payload), encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    write_report(parser.parse_args().root)
