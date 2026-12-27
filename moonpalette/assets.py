"""Names shared by the desktop packager and the offline resource readers."""

import os
from pathlib import Path

# The wheel keeps the existing flat data directory. Desktop releases put the
# reference files beside the application, grouped by what they are used for.
ASSETS = {
    "relief.npz": "terrain/relief.npz",
    "lroc.npz": "textures/lroc.npz",
    "lroc-fine.npz": "textures/lroc-fine.npz",
    "clem.npz": "textures/clem.npz",
    "limb.npz": "textures/limb.npz",
    "polar.npz": "textures/polar.npz",
    "geometry.npz": "ephemeris/geometry.npz",
    "sun.npz": "ephemeris/sun.npz",
    "demo.png": "demo.png",
}


def asset(name):
    root = os.environ.get("MOONPALETTE_DESKTOP_DATA")
    if root:
        return Path(root) / ASSETS[name]
    return Path(__file__).with_name("data") / name


def check_desktop_assets():
    if os.environ.get("MOONPALETTE_DESKTOP_DATA"):
        for name, relative in ASSETS.items():
            if not asset(name).is_file():
                raise FileNotFoundError(f"缺少 data/{relative}，请完整解压 MoonPalette。")
