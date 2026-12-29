"""Build the native desktop resources and Windows application. Python and NumPy run only on the build host."""

import hashlib
import runpy
import shutil
import subprocess
import sys
import zlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np

build = Path("build/native")
out = build / "MoonPalette-Native"
src = build / "src/opencv"
mode, layout = sys.argv[1:]
if (
    layout not in ("", "--loose", "--local", "--macos")
    or mode not in ("--prepare", "--pack")
    or (layout in ("--macos", "--local") and mode != "--prepare")
):
    raise SystemExit("use native/build.sh, native/build-macos.sh or native/build-local.sh")
loose = layout == "--loose"
macos = layout == "--macos"
if macos:
    out = Path("build/macos/assets")
    (out / "data").mkdir(exist_ok=True, parents=True)
version = runpy.run_path("moonpalette/__init__.py")["__version__"]
name = f"MoonPalette-{version}-Windows-x64.exe"
header = build / "mp_version.hpp"
defines = f'#pragma once\n#define MP_VERSION "{version}"\n#define MP_VERSION_W L"{version}"\n'
if not header.exists() or header.read_text() != defines:
    header.write_text(defines)
if mode == "--pack" and not loose:
    exe = build / "MoonPalette.exe"
    dest = Path("dist") / name
    dest.parent.mkdir(exist_ok=True, parents=True)
    tmp = dest.with_suffix(".exe.tmp")
    shutil.copyfile(exe, tmp)
    tmp.replace(dest)
    print(dest, dest.stat().st_size, hashlib.sha256(dest.read_bytes()).hexdigest())
    sys.exit()

with np.load("moonpalette/data/lroc.npz") as z:
    gray = (z["gray"].astype("f") / 255 * 220 / float(z["peak"])).clip(0, 255).astype("u1")
    valid = np.unpackbits(z["valid"])
    chroma = z["chroma"].astype("<i2")
    assert gray.shape == (1152, 1152) and valid.size == gray.size and chroma.shape == (384, 384, 2)
    buf = gray.tobytes() + valid.tobytes() + chroma.tobytes()
    (out / "data/lroc.dat").write_bytes(zlib.compress(buf, 9))
with np.load("moonpalette/data/geometry.npz") as table:
    (out / "data/geometry.dat").write_bytes(
        zlib.compress(table["vectors"].astype("<f4").tobytes(), 9)
    )
with np.load("moonpalette/data/sun.npz") as table:
    assert table["vectors"].shape == (37265, 3)
    (out / "data/sun.dat").write_bytes(zlib.compress(table["vectors"].astype("<f4").tobytes(), 9))
with np.load("moonpalette/data/clem.npz") as table:
    bands = np.concatenate([table["bands"], table["support"][None]], axis=0)
    (out / "data/clem.dat").write_bytes(
        zlib.compress(bands.transpose(1, 2, 0).astype("<f4").tobytes(), 9)
    )
for table in ("wac.dat", "phase.dat", "crescent.dat"):
    shutil.copyfile(Path("native/data") / table, out / "data" / table)
shutil.copyfile("native/symbols.png", out / "data/symbols.png")
shutil.copyfile("moonpalette/desktop/logo.png", out / "data/logo.png")
subprocess.run(
    ["sips", "-Z", "768", "moonpalette/data/demo.png", "--out", out / "data/demo.png"],
    check=True, stdout=subprocess.DEVNULL,
)
if layout == "--local":
    sys.exit()
shutil.copyfile("native/preview.txt", out / "使用说明.txt")
notices = out / "licenses"
notices.mkdir(exist_ok=True)
shutil.copyfile("native/data/WAC.txt", notices / "WAC.txt")
(notices / "json.txt").write_text(
    "JSON for Modern C++\nCopyright (c) 2013-2025 Niels Lohmann\n"
    + (build / "tools/nlohmann_json-3.12.0.dist-info/licenses/LICENSE").read_text(),
    encoding="utf8",
)
shutil.copyfile("LICENSE", notices / "MoonPalette.txt")
shutil.copyfile(src / "LICENSE", notices / "OpenCV.txt")
if not macos:
    shutil.copyfile(build / "llvm/LICENSE.TXT", notices / "LLVM-MinGW.txt")
for item in (
    "libtiff/LICENSE.md",
    "libpng/LICENSE",
    "libjpeg-turbo/LICENSE.md",
    "libjpeg-turbo/README.ijg",
    "zlib/LICENSE",
    "harfbuzz/COPYING",
):
    shutil.copyfile(src / "3rdparty" / item, notices / (item.replace("/", "-") + ".txt"))
dest = build / "loose.zip"
files = [
    out / "MoonPalette-Native.exe",
    out / "data/demo.png",
    out / "data/lroc.dat",
    out / "data/wac.dat",
    out / "data/phase.dat",
    out / "data/crescent.dat",
    notices / "WAC.txt",
    out / "data/geometry.dat",
    out / "data/sun.dat",
    out / "data/clem.dat",
    out / "data/symbols.png",
    out / "data/logo.png",
    notices / "json.txt",
    out / "使用说明.txt",
]
files.extend(
    notices / name
    for name in [
        "MoonPalette.txt",
        "OpenCV.txt",
        *([] if macos else ["LLVM-MinGW.txt"]),
        "libtiff-LICENSE.md.txt",
        "libpng-LICENSE.txt",
        "libjpeg-turbo-LICENSE.md.txt",
        "libjpeg-turbo-README.ijg.txt",
        "zlib-LICENSE.txt",
        "harfbuzz-COPYING.txt",
    ]
)
text = "\n\n".join(
    f"{f.name}\n\n{f.read_text(encoding='utf-8-sig')}"
    for f in [out / "使用说明.txt", *(p for p in files if p.parent == notices)]
)
notice = out / "data/notices.txt"
notice.write_bytes(text.replace("\n", "\r\n").encode("utf-8-sig"))
files.append(notice)
if mode == "--prepare":
    assets = [p for p in files if p.parent == out / "data"]
    if macos:
        (out / "resources.txt").write_text("".join(f"{p.name}\n" for p in assets))
        sys.exit()
    # Derive both the loader table and the PE resource IDs from the same allowlist.
    names = "".join(f'L"{p.name}",\n' for p in assets)
    inc = build / "resources.inc"
    if not inc.exists() or inc.read_text() != names:
        inc.write_text(names)
    rc = '1 ICON "tools/windows/app.ico"\n'
    parts = version.replace(".", ",") + ",0"
    rc += f'''1 VERSIONINFO
FILEVERSION {parts}
PRODUCTVERSION {parts}
FILEFLAGSMASK 0x3fL
FILEFLAGS 0
FILEOS 0x40004L
FILETYPE 0x1L
FILESUBTYPE 0
BEGIN
    BLOCK "StringFileInfo"
    BEGIN
        BLOCK "040904B0"
        BEGIN
            VALUE "CompanyName", "10deg"
            VALUE "FileDescription", "MoonPalette"
            VALUE "FileVersion", "{version}"
            VALUE "InternalName", "MoonPalette"
            VALUE "OriginalFilename", "{name}"
            VALUE "ProductName", "MoonPalette"
            VALUE "ProductVersion", "{version}"
        END
    END
    BLOCK "VarFileInfo"
    BEGIN
        VALUE "Translation", 0x0409, 1200
    END
END
'''
    if not loose:
        rc += "".join(f'{i} RCDATA "{p}"\n' for i, p in enumerate(assets, 101))
    (build / "icon.rc").write_text(rc)
    sys.exit()
with ZipFile(dest, "w", compression=ZIP_DEFLATED, compresslevel=9) as z:
    for f in files:
        z.write(f, f.relative_to(build))
with ZipFile(dest) as z:
    assert z.testzip() is None
    for item in z.infolist():
        print(item.filename, item.file_size, item.compress_size)
    print(dest, dest.stat().st_size, sum(i.file_size for i in z.infolist()))
