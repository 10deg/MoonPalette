"""Build a portable Windows x64 ZIP and a self-contained, cached single EXE.

Run with Python 3.9+, Go and Node. --sources uses a directory of pinned archives
instead of downloading them. No development environment or user photos are copied.
"""

import argparse
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import tempfile
import urllib.request
from collections import defaultdict
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "moonpalette"
ASSETS = runpy.run_path(str(APP / "assets.py"))["ASSETS"]
METADATA = runpy.run_path(str(APP / "__init__.py"))
TITLE = METADATA["APP_NAME"]
VERSION = METADATA["__version__"]
WINDOWS = ROOT / "tools/windows"
QT = "pyside6_essentials-6.10.3-cp39-abi3-win_amd64.whl"
SHIBOKEN = "shiboken6-6.10.3-cp39-abi3-win_amd64.whl"
RUNTIME = "runtime/"
SITE = RUNTIME + "Lib/site-packages/"
PYTHON = "python-3.14.11-embed-amd64.zip"
# This portable build contains the same pinned CPython and six distributions.
RUNTIME_ZIP_SHA256 = "9b589d0b1f93af75b7a8109019de70e5827178a37db5a762176e2024058c3334"
# Pin the actual inputs, including the Python ABI and architecture.
ARCHIVES = {
    QT: "051a70e2df79cf1c012a208ad82a98e8de23ca7fe3b0f3344d07152d15705b59",
    SHIBOKEN: "38261c88e87a1c32d1302b642b755470d2369c78af3c7d7d9e95d631f79b556c",
    PYTHON: "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964",
    "numpy-2.5.5-cp314-cp314-win_amd64.whl": "20145b11776d2f7570cd61351b156a51d3a341822282095baa819d87272bc710",
    "opencv_python_headless-5.1.0.95-cp37-abi3-win_amd64.whl": "2fd11ce2e88feb28869ad5762a31546ce0062e7c55c130c425ccd3918a19e4fa",
    "pillow-13.0.0-cp314-cp314-win_amd64.whl": "f7cbb7a64e7ec664775195e4f81923bc8a93d9451b963f844e59118f63147a7a",
    "tifffile-2026.12.12-py3-none-any.whl": "3330e1fcafb4ac7f00f0519195fde10943bd2f35615b6ef3985a79e6ddbb5fb2",
}


def url_for(name):
    if name == PYTHON:
        return f"https://www.python.org/ftp/python/{name.split('-')[1]}/{name}"
    package, version, _ = name.split("-", 2)
    url = f"https://pypi.org/pypi/{package}/{version}/json"
    with urllib.request.urlopen(url, timeout=30) as response:
        files = json.load(response)["urls"]
    return next(entry["url"] for entry in files if entry["filename"] == name)


def sources(folder, download):
    for name, expected in ARCHIVES.items():
        file = folder / name
        if download:
            with (
                urllib.request.urlopen(url_for(name), timeout=90) as response,
                file.open("wb") as out,
            ):
                shutil.copyfileobj(response, out)
        if hashlib.sha256(file.read_bytes()).hexdigest() != expected:
            raise ValueError(f"SHA-256 校验失败 {name}")
        yield file


def build_launcher(output, bundle_id=None):
    entry = "launch.go" if bundle_id else "portable.go"
    flags = "-s -w -H windowsgui"
    if bundle_id:
        flags += f" -X main.bundleID={bundle_id}"
    subprocess.run(
        [
            "go",
            "build",
            "-trimpath",
            "-ldflags=" + flags,
            "-o",
            output,
            WINDOWS / entry,
            WINDOWS / "main_windows.go",
        ],
        env={**os.environ, "GOOS": "windows", "GOARCH": "amd64", "CGO_ENABLED": "0"},
        check=True,
    )
    subprocess.run(
        ["node", WINDOWS / "brand.mjs", output, WINDOWS / "app.ico", VERSION], check=True
    )


def runtime_files(inputs):
    for file in inputs:
        with ZipFile(file) as source:
            for item in source.infolist():
                name = item.filename
                if item.is_dir():
                    continue
                if ".data/" in name:
                    raise ValueError(f"需要安装器处理的 wheel 文件 {name}")
                if file.name in (QT, SHIBOKEN):
                    if name.startswith(("PySide6/", "shiboken6/")) and not qt_needed(name):
                        continue
                    if name.endswith((".pyc", ".pyi")):
                        continue
                    yield SITE + name, source.read(item), "Qt Widgets"
                    continue
                data = source.read(item)
                if file.name == PYTHON:
                    if name == "python314._pth":
                        data = b"python314.zip\r\n.\r\nLib\\site-packages\r\nimport site\r\n"
                    yield RUNTIME + name, data, "CPython"
                else:
                    yield SITE + name, data, file.name.split("-")[0]


def verified_runtime(path):
    """Reuse only third-party files. Always rebuild both launchers, code and data."""
    prefix = "彩月调色盘/app/"  # The pinned 0.43.0 archive used the previous name.
    with path.open("rb") as handle:
        digest = hashlib.sha256()
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
        if digest.hexdigest() != RUNTIME_ZIP_SHA256:
            raise ValueError("运行库来源必须是校验通过的 0.43.0 Windows x64 ZIP")
        with ZipFile(handle) as source:
            source.getinfo(prefix + RUNTIME + "pythonw.exe")
            for item in source.infolist():
                if item.is_dir() or not item.filename.startswith(prefix + RUNTIME):
                    continue
                name = item.filename[len(prefix) :]
                if not name.startswith(RUNTIME + "moonpalette/"):
                    yield name, source.read(item), "Windows 运行库"


def qt_needed(name):
    # Raster widgets and SVG icons only. No QML, OpenGL, WebEngine or network modules.
    if name.startswith("shiboken6/"):
        return not name.endswith(".pyi")
    if name.startswith("PySide6/support/") or name.endswith(".py") and name.count("/") == 1:
        return True
    if name == "PySide6/plugins/platforms/qwindows.dll":
        return True
    if name in {"PySide6/pyside6.abi3.dll", "PySide6/plugins/imageformats/qico.dll"}:
        return True
    return any(
        name in {f"PySide6/Qt6{mod}.dll", f"PySide6/Qt{mod}.pyd"}
        for mod in ("Core", "Gui", "Widgets", "Svg")
    )


def needed(name):
    # Keep ICC handling, numerical libraries,
    # image codecs and all licenses. Only omit components outside our file formats.
    if name in {RUNTIME + "_sqlite3.pyd", RUNTIME + "sqlite3.dll"}:
        return False
    if not name.startswith(SITE):
        return True
    module = name[len(SITE) :]
    if module.endswith(".pyi") or module.startswith("cv2/opencv_videoio_ffmpeg"):
        return False
    if module.startswith("numpy/"):
        return not any(
            x in module for x in ("/tests/", "/include/", "/_pyinstaller/")
        ) and not module.endswith(".lib")
    # files.read explicitly accepts TIFF, PNG and JPEG. No fonts or Tk UI.
    return not module.startswith(("PIL/_avif.", "PIL/_imagingft.", "PIL/_webp.", "PIL/_imagingtk."))


def application_files():
    yield "MoonPalette-LICENSE.txt", (ROOT / "LICENSE").read_bytes()
    for file in sorted((WINDOWS / "licenses").glob("*.txt")):
        yield "licenses/" + file.name, file.read_bytes()
    for pattern in ("*.py", "desktop/*.py", "desktop/*.json", "desktop/logo.png"):
        for file in sorted(APP.glob(pattern)):
            if file not in {APP / "server.py", APP / "__main__.py"}:
                yield RUNTIME + file.relative_to(ROOT).as_posix(), file.read_bytes()


def add(archive, name, data):
    info = ZipInfo(TITLE + "/" + name)
    info.create_system = 0
    info.external_attr = 0x20
    archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    return info.compress_size


def check_output(output):
    with ZipFile(output) as check:
        bad = check.testzip()
        if bad:
            raise ValueError(f"ZIP 校验失败 {bad}")
        count = len(check.filelist)
        total = sum(i.file_size for i in check.filelist)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    print(f"{output.name}: {count} files, {output.stat().st_size:,} B, extracted {total:,} B")
    print("SHA-256", digest)
    return digest


def compress_portable(archive_file, seven_zip):
    """Recompress the verified portable tree without changing the app or the launcher."""
    extracted = archive_file.parent / "expanded"
    with ZipFile(archive_file) as archive:
        archive.extractall(extracted)
    output = archive_file.with_suffix(".7z")
    subprocess.run(
        [seven_zip, "a", "-t7z", "-mx=9", "-mmt=4", "-ms=on", output, TITLE],
        cwd=extracted,
        check=True,
    )
    subprocess.run([seven_zip, "t", output], check=True)
    print(f"{output.name}: {output.stat().st_size:,} B")
    print("SHA-256", hashlib.sha256(output.read_bytes()).hexdigest())
    return output


def build(folder, components, targets, seven_zip=None):
    """Write the common payload once. The ZIP launcher never opens an archive."""
    archive_file = folder / "portable.zip"
    sizes = defaultdict(lambda: [0, 0])
    names = set()

    def save(name, data, group):
        key = name.casefold()
        if (
            key in names
            or "\\" in name
            or ":" in name
            or any(part in ("", ".", "..") for part in name.split("/"))
        ):
            raise ValueError(name)
        names.add(key)
        sizes[group][0] += add(archive, name, data)
        sizes[group][1] += len(data)

    with ZipFile(archive_file, "w") as archive:
        for name, data, group in components:
            if needed(name):
                save("app/" + name, data, group)
        for name, data in application_files():
            save("app/" + name, data, "程序与界面")
        for name, relative in ASSETS.items():
            save("data/" + relative, (APP / "data" / name).read_bytes(), "离线数据与示例")
    for label, (zipped, original) in sizes.items():
        print(f"{label}  {zipped:,} / {original:,} B")

    outputs = {}
    if "exe" in targets:
        # The ZIP's offsets remain relative to its start. Go's archive/zip
        # and Python's zipfile both support an executable prefix.
        bundle_id = hashlib.sha256(archive_file.read_bytes()).hexdigest()[:24]
        print("Bundle", bundle_id)
        binary = folder / "desktop.exe"
        build_launcher(binary, bundle_id)
        with binary.open("ab") as out, archive_file.open("rb") as payload:
            shutil.copyfileobj(payload, out)
        check_output(binary)
        outputs["exe"] = binary
    if "zip" in targets:
        entry = folder / "starter.exe"
        build_launcher(entry)
        with ZipFile(archive_file, "a") as archive:
            add(archive, TITLE + ".exe", entry.read_bytes())
        check_output(archive_file)
        outputs["zip"] = archive_file
        if seven_zip:
            outputs["7z"] = compress_portable(archive_file, seven_zip)

    for kind, file in outputs.items():
        file.replace(targets[kind])
        print(targets[kind])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--sources", type=Path, help="Read verified archives from this directory")
    inputs.add_argument("--runtime-zip", type=Path, help="Reuse the pinned 0.43.0 x64 ZIP runtime")
    parser.add_argument("--out", type=Path, help="Build just one .zip or .exe at this path")
    parser.add_argument("--seven-zip", metavar="PATH", help="Also make a .7z using 7zz or 7z.exe")
    args = parser.parse_args()
    folder = ROOT / "dist"
    targets = {
        "zip": folder / f"{TITLE}-{VERSION}-Windows-x64.zip",
        "exe": folder / f"{TITLE}.exe",
    }
    if args.out:
        kind = args.out.suffix.lower().lstrip(".")
        if kind not in targets:
            parser.error("--out 需要指定 .exe 或 .zip 文件")
        folder = args.out.parent
        targets = {kind: args.out}
    if args.seven_zip:
        if "zip" not in targets:
            parser.error("--seven-zip 需要同时生成目录版 ZIP")
        executable = shutil.which(args.seven_zip)
        if not executable:
            parser.error("未找到指定的 7-Zip 命令行程序")
        args.seven_zip = Path(executable).resolve()
        targets["7z"] = targets["zip"].with_suffix(".7z")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.resolve()) as tmp:
        tmp = Path(tmp)
        if args.runtime_zip:
            components = verified_runtime(args.runtime_zip)
        else:
            components = runtime_files(sources(args.sources or tmp, args.sources is None))
        build(tmp, components, targets, args.seven_zip)


if __name__ == "__main__":
    main()
