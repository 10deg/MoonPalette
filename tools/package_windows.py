"""Build and verify the standalone MoonPalette Windows x64 release on macOS."""

import argparse
import hashlib
import runpy
import struct
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = runpy.run_path(str(ROOT / "moonpalette/__init__.py"))["__version__"]
FILENAME = f"MoonPalette-{VERSION}-Windows-x64.exe"


def verify(exe):
    data = exe.read_bytes()
    if len(data) < 64 or data[:2] != b"MZ":
        raise ValueError("无效的 Windows 可执行文件")
    start = struct.unpack_from("<I", data, 60)[0]
    if start + 26 > len(data) or data[start : start + 6] != b"PE\0\0\x64\x86":
        raise ValueError("需要 Windows x64 PE 文件")
    if struct.unpack_from("<H", data, start + 24)[0] != 0x20B:
        raise ValueError("需要 PE32+ 文件")
    if FILENAME.encode("utf-16le") not in data:
        raise ValueError("版本资源和发布文件名不匹配")
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify the current EXE without building")
    args = parser.parse_args()
    if not args.check:
        subprocess.run(["bash", "native/build.sh"], cwd=ROOT, check=True)
    exe = ROOT / "dist" / FILENAME
    print(f"{verify(exe)}  {exe.name}")


if __name__ == "__main__":
    main()
