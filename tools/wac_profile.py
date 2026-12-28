"""Make an isolated colour experiment from the native ZIP and build_wac output."""

import argparse
import struct
import zlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import cv2
import numpy as np


def pack(source, profile, side, gain):
    if profile == "CGI2":
        source = Path("moonpalette/data/lroc.npz")
    if side not in (64, 96, 128, 192, 256, 384) or not 0.5 <= gain <= 4:
        raise ValueError("invalid profile dimensions or gain")
    with np.load(source) as ref:
        table = ref["chroma"]
    assert table.shape == (384, 384, 2)
    small = cv2.resize(table.astype("f"), (side, side), interpolation=cv2.INTER_AREA)
    header = struct.pack("<4sHH", profile.encode(), side, round(gain * 1000))
    return zlib.compress(header + np.rint(small).astype("<i2").tobytes(), 9)


def build(args):
    table = pack(args.source, args.profile, args.side, args.gain)
    app = "MoonPalette-Native/"
    with (
        ZipFile(args.package) as src,
        ZipFile(args.output, "x", compression=ZIP_DEFLATED, compresslevel=9) as z,
    ):
        if app + "data/wac.dat" not in src.namelist():
            raise ValueError("Run bash native/build.sh --loose to prepare editable WAC data")
        replace = {app + key for key in ("data/wac.dat", "data/phase.dat", "licenses/WAC.txt")}
        for name in src.namelist():
            if name in replace:
                continue
            data = src.read(name)
            if name == app + "使用说明.txt":
                data = (
                    f"校色对照试验版  {args.profile}  {args.side} × {args.side}  相对色度增益 {args.gain:g}×\r\n"
                    "请单独解压，保留同一版本的数据文件。试验表替代默认校色表，恢复参数时请使用同一试验包。\r\n"
                    "单张自动校色开启空间校正和自动亮度梯度时，可在报告 spectral_profile.active 查看是否通过分区验证。\r\n"
                    + (
                        "侧光辅助地标来自 NASA CGI Moon Kit 与 LOLA 高程，仅协助配准。\r\n"
                        if args.phase
                        else ""
                    )
                    + "\r\n"
                ).encode() + data
            z.writestr(name, data)
        z.writestr(app + "data/wac.dat", table)
        if args.profile.startswith("WAC"):
            z.writestr(
                app + "licenses/WAC.txt",
                "Relative chroma derived from LROC WAC Hapke normalized mosaics, v1.2.\n"
                "643, 566 and 415 nm. NASA / GSFC / Arizona State University.\n"
                "https://data.lroc.im-ldi.com/lroc/view_rdr/WAC_HAPKE\n"
                "PDS LROLRC_2001 DATA/MDR/WAC_HAPKE, E350[N,S][0450,3150].\n"
                "Not an absolute reflectance or mineral abundance measurement.\n",
            )
        if args.phase:
            side = args.phase
            bits = 5 if side <= 576 else 6
            data = b"".join(
                zlib.decompress((args.maps / f"phase-{side}-{sign}.dat").read_bytes())
                for sign in (-1, 1)
            )
            assert len(data) == 2 * side * side
            z.writestr(
                app + "data/phase.dat",
                zlib.compress(struct.pack("<4sHBB", b"P077", side, bits, 0) + data, 9),
            )
    with ZipFile(args.output) as z:
        assert z.testzip() is None
    print(args.output, len(table), args.output.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--profile", choices=("WAC1", "WAC2", "CGI2"), default="WAC2")
    parser.add_argument("--gain", type=float, default=2.314)
    parser.add_argument("--side", type=int, default=192)
    parser.add_argument("--maps", type=Path, default=Path("build/wac2/phase"))
    parser.add_argument("--phase", type=int, choices=(384, 576, 768, 960))
    parser.add_argument("--source", type=Path, default=Path("build/wac/wac.npz"))
    parser.add_argument(
        "--package", type=Path, default=Path("build/native/loose.zip")
    )
    build(parser.parse_args())
