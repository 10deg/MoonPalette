"""Names shared by the two desktop builds and their source branches."""

import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = runpy.run_path(str(ROOT / "moonpalette/__init__.py"))["__version__"]
WINDOWS = f"MoonPalette-{VERSION}-Windows-x64.exe"
MACOS = f"MoonPalette-{VERSION}-macOS-universal.zip"
