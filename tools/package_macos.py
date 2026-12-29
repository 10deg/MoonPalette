"""Build and verify the universal macOS app and its standalone archive."""

import argparse
import hashlib
import plistlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

from tools.native_release import MACOS, ROOT, VERSION

BUILD = ROOT / "build/macos"
DIST = ROOT / "dist"
APP = "MoonPalette.app"
BINARY = "Contents/MacOS/MoonPalette"
DATA = "Contents/Resources/data"
MINIMUM = "13.0"


def metadata():
    return {
        "CFBundleDevelopmentRegion": "zh_CN",
        "CFBundleExecutable": "MoonPalette",
        "CFBundleIdentifier": "com.github.10deg.MoonPalette",
        "CFBundleName": "MoonPalette",
        "CFBundleDisplayName": "MoonPalette",
        "CFBundleIconFile": "MoonPalette.icns",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": MINIMUM,
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeName": "月面照片",
                "CFBundleTypeRole": "Viewer",
                "LSHandlerRank": "Alternate",
                "LSItemContentTypes": ["public.tiff", "public.png", "public.jpeg"],
            }
        ],
    }


def icon(target):
    from PIL import Image

    with Image.open(ROOT / "moonpalette/desktop/logo.png") as image:
        image.save(target, format="ICNS")


def verify(app, archive):
    info = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    if info != metadata():
        raise ValueError("Mac 应用信息或版本与源码不一致")
    binary = app / BINARY
    archs = subprocess.check_output(["lipo", "-archs", binary], text=True).split()
    if sorted(archs) != ["arm64", "x86_64"]:
        raise ValueError("Mac 通用包必须同时包含 Apple Silicon 和 Intel")
    for arch in archs:
        libs = subprocess.check_output(["otool", "-arch", arch, "-L", binary], text=True)
        for dep in libs.splitlines()[1:]:
            if not dep.strip().startswith(("/usr/lib/", "/System/Library/")):
                raise ValueError(f"包含非系统依赖 {dep}")
        build = subprocess.check_output(["vtool", "-arch", arch, "-show-build", binary], text=True)
        if f"minos {MINIMUM}\n" not in build:
            raise ValueError("最低系统版本与应用信息不一致")
    subprocess.run(["codesign", "--verify", "--strict", "--deep", app], check=True)
    with ZipFile(archive) as z:
        expected = {f.relative_to(app.parent).as_posix() for f in app.rglob("*") if f.is_file()}
        entries = [i.filename for i in z.infolist() if not i.is_dir()]
        if (
            sorted(entries) != sorted(expected)
            or not z.getinfo(f"{APP}/{BINARY}").external_attr >> 16 & 0o111
        ):
            raise ValueError("Mac 压缩包文件清单或执行权限异常")
        for entry in entries:
            if z.read(entry) != (app.parent / entry).read_bytes():
                raise ValueError(f"Mac 压缩包与应用不一致 {entry}")
    return hashlib.sha256(archive.read_bytes()).hexdigest()


def pack():
    DIST.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as temp:
        work = Path(temp)
        app = work / APP
        (app / BINARY).parent.mkdir(parents=True)
        (app / DATA).mkdir(parents=True)
        shutil.copy(BUILD / "MoonPalette", app / BINARY)
        (app / "Contents/Info.plist").write_bytes(plistlib.dumps(metadata()))
        icon(app / "Contents/Resources/MoonPalette.icns")
        for name in (BUILD / "assets/resources.txt").read_text().splitlines():
            shutil.copyfile(BUILD / "assets/data" / name, app / DATA / name)
        subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none", app], check=True)
        archive = work / MACOS
        subprocess.run(["ditto", "-c", "-k", "--keepParent", "--norsrc", app, archive], check=True)
        digest = verify(app, archive)
        if (DIST / APP).exists():
            (DIST / APP).rename(work / "previous.app")
        app.rename(DIST / APP)
        archive.replace(DIST / MACOS)
        return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--check", action="store_true", help="Verify the existing application and ZIP"
    )
    action.add_argument("--pack", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.pack:
        digest = pack()
        print(f"本机双击测试 MoonPalette {VERSION}  {DIST / APP}")
    elif args.check:
        digest = verify(DIST / APP, DIST / MACOS)
    else:
        subprocess.run(["bash", "native/build-macos.sh"], cwd=ROOT, check=True)
        return
    print(f"{digest}  {MACOS}")


if __name__ == "__main__":
    main()
