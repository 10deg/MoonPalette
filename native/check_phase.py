"""Check synthetic moon registration using known views and independent ground locations."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np

from tools.test_phase_atlas import ANGLES, error


def check(root, variants):
    rows = []
    for name in variants:
        folder = root / name
        with (folder / "cases.csv").open() as f:
            cases = {Path(stem).stem: status for stem, status, _ in csv.reader(f)}
        assert len(cases) == 4 * len(ANGLES)
        for stem, status in sorted(cases.items()):
            angle, idx = map(int, stem[1:].split("_"))
            lon, lat, side = [(4, -5, 1024), (-6, 3, 800)][idx]
            report = json.loads((folder / (stem + ".json")).read_text()) if status == "ok" else {}
            p = report.get("pose")
            e = None
            if p:
                assert p["origin"] != "ephemeris"
                e = error((np.array(p["transform"]), p["geometry"]), (lon, lat, 0), side, angle)
            rows.append(
                dict(
                    name=name,
                    angle=angle,
                    case=stem,
                    status=status,
                    origin=p["origin"] if p else "",
                    phase_ref=p.get("template_phase_deg", 9) if p else "",
                    median_px=e,
                    success=e is not None and e < 3,
                )
            )
        subset = [r for r in rows if r["name"] == name]
        ok = [r["median_px"] for r in subset if r["success"]]
        print(
            name,
            len(ok),
            np.median(ok),
            [sum(r["success"] for r in subset if abs(r["angle"]) == a) for a in ANGLES],
        )
        print(
            "added maps",
            [(r["case"], round(r["median_px"], 2)) for r in subset if r["phase_ref"] in (-77, 77)],
        )
        print(
            "bad pose",
            [
                (r["case"], round(r["median_px"], 2))
                for r in subset
                if not r["success"] and r["median_px"] is not None
            ],
        )
    with (root / "phases.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("variants", nargs="+")
    args = p.parse_args()
    check(args.root, args.variants)
