"""Product comparison on a common, immutable set of 78 held-out protocols."""

import csv
from pathlib import Path

import numpy as np

root = Path(__file__).resolve().parents[1]
src = root / "docs/comparison.csv"
with src.open(encoding="utf-8-sig") as f:
    rows = list(csv.reader(f))[1:]
versions = {v: f"0.{n}" for v, n in zip(dict.fromkeys(r[1] for r in rows), [12, *range(16, 29)])}
assert len(versions) == 14
d = {m: {r[0]: np.array(r[2:9], float) for r in rows if r[1] == m} for m in versions}
keys = list(d["surface"])
assert len(keys) == 78 and "all" not in keys
with (root / "docs/product_scores.csv").open("w", encoding="utf-8-sig", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(
        [
            "版本",
            "方案",
            "平均色差",
            "中位色差",
            "P90",
            "等间距平均色差",
            "近色P10",
            "区对角",
            "近色点对角",
            "最低P10",
            "均值优于0.12组",
            "均值差于0.12组",
            "原十区均值",
            "新增中心均值",
        ]
    )
    for m, v in versions.items():
        assert list(d[m]) == keys
        x = np.stack(list(d[m].values()))
        delta = x[:, 0] - np.stack(list(d["surface"].values()))[:, 0]
        writer.writerow(
            [
                v,
                m,
                *x.mean(0),
                min(x[:, 4]),
                (delta < 0).sum(),
                (delta > 0).sum(),
                d[m]["simul"][0],
                d[m]["central"][0],
            ]
        )
