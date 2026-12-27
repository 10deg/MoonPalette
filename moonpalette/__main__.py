import argparse
import json
from dataclasses import asdict, replace
from functools import lru_cache
from pathlib import Path

from . import optics
from .core import INVERT, ORDERS, PALETTES, Processor, Settings
from .crops import Disc
from .files import encode, load
from .orientation import MODES
from .partial import Calibration


def _auto_inputs(paths, defaults):
    """Allow a crop to precede its source without holding a whole directory in RAM."""
    excluded = set()

    # Keep two source exposures and the current crop across consecutive lookups.
    @lru_cache(maxsize=3)
    def plan(i):
        job = Processor.from_files(paths[i])
        cfg, crop = job.plan_auto(defaults)
        if crop is not None:
            excluded.add(i)
        return job, cfg, crop

    def candidates():
        for i in range(len(paths)):
            if i in excluded:
                continue
            job, _, crop = plan(i)
            if crop is None:
                disc = Disc.from_job(i, job)
                if disc is not None:
                    yield disc
                else:
                    excluded.add(i)

    for i in range(len(paths)):
        job, cfg, crop = plan(i)
        if crop is not None:
            cfg = job.prepare_crop(cfg, crop, candidates())
        yield job, cfg


def _settings(args, **options):
    """Leave absent CLI flags unset so they cannot erase the saved appearance."""
    for key in (
        "palette",
        "order",
        "invert",
        "limb_mode",
        "sigma",
        "strength",
        "saturation",
        "stretch",
        "defringe",
        "auto_sigma",
    ):
        value = getattr(args, key, None)
        if value is not None:
            options[key] = value
    if args.color_moon and options.get("mode") != "post":
        options.setdefault("saturation", 6)
        options.setdefault("stretch", True)
    if options.get("mode") == "post":
        options["stretch"] = False
    return Settings.from_preset(
        args.grade,
        encoding=args.encoding,
        orientation=args.orientation,
        rotation=args.rotate,
        flip_x=args.flip_x,
        flip_y=args.flip_y,
        **options,
    )


def _joint(args):
    from .joint import calibrate

    n = len(args.images)
    if n < 2:
        raise ValueError("请提供至少两幅观测图")
    if args.when and (len(args.when) != n or args.lat is None or args.lon is None):
        raise ValueError("请为每幅图按顺序提供 --when，并设置拍摄地点 --lat 和 --lon")

    def expand(values):
        if not values:
            return [0.0] * n
        if len(values) == 1:
            return values * n
        if len(values) != n:
            raise ValueError("坐标数量须为一组或与输入图像数量一致")
        return values

    defaults = _settings(args)
    settings = [
        replace(defaults, when=t, lat=lat, lon=lon)
        for t, lat, lon in zip(args.when or [""] * n, expand(args.lat), expand(args.lon))
    ]
    ext = ".png" if args.format == "png" else ".tif"
    files = [args.out / f"{i:02d}_{path.stem}_joint{ext}" for i, path in enumerate(args.images, 1)]
    info, sites = args.out / "joint.json", args.out / "consensus.csv"
    for path in files + [info, sites]:
        if path.exists():
            raise ValueError(f"目标文件已存在 {path}")
    result = calibrate(
        [Processor.from_files(p) for p in args.images],
        # As in the studio, fit at full strength and scale only the final render.
        [replace(cfg, strength=1.0) for cfg in settings],
        algorithm=args.algorithm,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    for file, proc, cfg in zip(files, result.calibrated, settings):
        file.write_bytes(encode(proc.render(cfg), args.format))
        print(file, *proc.report(cfg)["warnings"])
    doc = replace(result, settings=settings).report()
    for r, name, path in zip(doc["observations"], args.images, files):
        r.update(source=name.name, file=path.name, format=args.format)
    info.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf8")
    sites.write_bytes(result.site_csv())
    print(
        f"共同位置 {result.diagnostics['common']}，",
        ("联合校准 " + result.diagnostics["applied"])
        if result.diagnostics["accepted"]
        else "保留单图结果",
    )


def main():
    parser = argparse.ArgumentParser(
        prog="moonpalette", description="MoonPalette · 月面校色与后期处理"
    )
    commands = parser.add_subparsers(dest="cmd")
    web = commands.add_parser("serve")
    web.add_argument("--port", type=int, default=8917)
    web.add_argument("--no-browser", action="store_true")
    run = commands.add_parser("process")
    run.add_argument("images", type=Path, nargs="+")
    run.add_argument("--reference", type=Path)
    run.add_argument("--mode", choices=["auto", "full", "partial", "post"], default="auto")
    run.add_argument(
        "--calibration", type=Path, help="Load a full-disc calibration in partial mode"
    )
    run.add_argument(
        "--save-calibration", type=Path, help="Save a full-disc calibration from one image"
    )
    run.add_argument("--out", type=Path, required=True)
    run.add_argument("--encoding", choices=["auto", "linear", "srgb"], default="auto")
    run.add_argument("--ref-encoding", choices=["auto", "linear", "srgb"], default="auto")
    run.add_argument("--format", choices=["linear", "tiff", "png"], default="tiff")
    run.add_argument("--sigma", type=float)
    run.add_argument(
        "--fixed-sigma",
        action="store_false",
        dest="auto_sigma",
        default=None,
        help="Keep the exact chroma smoothing radius for independent lunar crops",
    )
    run.add_argument("--saturation", type=float)
    run.add_argument("--strength", type=float)
    run.add_argument("--no-anchor", action="store_true")
    run.add_argument("--no-align", action="store_true")
    run.add_argument("--no-sky", action="store_true")
    run.add_argument(
        "--gradient",
        choices=["auto", "full", "off"],
        default="auto",
        help="LROC exposure gradient model",
    )
    run.add_argument("--no-spatial", action="store_true")
    run.add_argument("--no-protect", action="store_true")
    run.add_argument("--ref-crop", choices=["full", "left", "right"], default="full")
    for prefix in ["", "ref-"]:
        run.add_argument("--" + prefix + "when", default="", help="Timestamp with UTC offset")
        run.add_argument("--" + prefix + "lat", type=float)
        run.add_argument("--" + prefix + "lon", type=float)
    multi = commands.add_parser("joint", help="Joint LROC calibration of independent observations")
    multi.add_argument("images", type=Path, nargs="+")
    multi.add_argument("--when", action="append", help="Repeat per input, ISO 8601 with UTC offset")
    multi.add_argument("--lat", type=float, action="append")
    multi.add_argument("--lon", type=float, action="append")
    multi.add_argument(
        "--algorithm",
        choices=[
            "modes",
            "response",
            "branches",
            "hybrid",
            "dualgraph",
            "neighbors",
            "vector",
            "components",
            "coverage",
            "material",
            "regional",
            "prior",
            "contrast",
            "mixture",
            "termwise",
            "interaction",
            "rangefield",
            "surface",
            "robust",
            "directional",
            "balanced",
            "local",
            "adaptive",
            "protected",
            "legacy",
        ],
        default="surface",
        help="Local chroma modes 0.29, conditional chroma response 0.28, separate terrain and shared gains 0.27, adaptive terrain mixture and dual graph 0.26, dual graph regularization 0.25, independent spatial evidence and neighbor constraints 0.24, spatial and material vector agreement 0.23, chroma component confidence 0.22, material coverage and prediction confidence 0.21, material response and blue/green order 0.20, regional spectral uncertainty 0.19, Clementine spectral prior 0.18, spatial and contrast constraints 0.17, terrain mixture 0.16, adaptive terms 0.15, terrain interaction 0.14, local correlation 0.13, surface 0.12, robust 0.11, directional 0.10, stratified 0.9, local dark contrast 0.8, two-pass 0.7, protected 0.6 or legacy 0.5",
    )
    multi.add_argument("--saturation", type=float)
    multi.add_argument("--sigma", type=float)
    multi.add_argument("--encoding", choices=["auto", "linear", "srgb"], default="auto")
    multi.add_argument("--format", choices=["tiff", "linear", "png"], default="tiff")
    multi.add_argument("--out", required=True, type=Path)
    for command in (run, multi):
        command.add_argument(
            "--grade", type=Path, help="载入 MoonPalette 后期预设（JSON），显式参数优先"
        )
        command.add_argument("--orientation", choices=MODES, default="original")
        command.add_argument(
            "--rotate", type=float, default=0, help="Additional clockwise rotation in degrees"
        )
        command.add_argument(
            "--flip-x", action="store_true", help="Mirror left to right after rotation"
        )
        command.add_argument(
            "--flip-y", action="store_true", help="Mirror top to bottom after rotation"
        )
        command.add_argument("--order", choices=ORDERS)
        command.add_argument("--invert", choices=INVERT)
        command.add_argument(
            "--defringe",
            action=argparse.BooleanOptionalAction,
            help="Clean colour fringes at the lunar limb",
        )
        command.add_argument("--limb-mode", choices=optics.MODES, help="Method for --defringe")
        command.add_argument("--palette", choices=tuple(PALETTES))
        command.add_argument(
            "--stretch",
            action=argparse.BooleanOptionalAction,
            help="Apply gentle automatic luminance stretch",
        )
        command.add_argument(
            "--color-moon",
            action="store_true",
            help="Stretch luminance and enhance chroma (default 6x)",
        )
    args = parser.parse_args()
    if getattr(args, "orientation", None) in ("zenith", "celestial") and not args.when:
        parser.error("天顶朝上或北天极朝上需要 --when、--lat 和 --lon")
    if args.cmd == "joint":
        try:
            return _joint(args)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.cmd != "process":
        from .server import serve

        return serve(getattr(args, "port", 8917), not getattr(args, "no_browser", False))
    try:
        if args.when and (args.lat is None or args.lon is None):
            parser.error("--when requires --lat and --lon")
        if args.ref_when and (args.ref_lat is None or args.ref_lon is None or not args.reference):
            parser.error("--ref-when requires --reference, --ref-lat and --ref-lon")
        if args.when and len(args.images) > 1:
            parser.error("Supply one observation per --when")
        if args.save_calibration and (
            len(args.images) != 1
            or args.mode not in ("auto", "full")
            or args.save_calibration.exists()
        ):
            parser.error("请用一张整月图导出参数到新文件")
        defaults = _settings(
            args,
            ref_encoding=args.ref_encoding,
            auto_align=not args.no_align,
            remove_sky=not args.no_sky,
            use_anchor=not args.no_anchor,
            protect=not args.no_protect,
            mode=("partial" if args.calibration else "full") if args.mode == "auto" else args.mode,
            calibration=Calibration.load(args.calibration) if args.calibration else None,
            spatial=not args.no_spatial,
            gradient=args.gradient,
            when=args.when,
            lat=args.lat or 0.0,
            lon=args.lon or 0.0,
            ref_when=args.ref_when,
            ref_lat=args.ref_lat or 0.0,
            ref_lon=args.ref_lon or 0.0,
            ref_crop=args.ref_crop,
        )
        ref = load(args.reference) if args.reference else None
        auto_group = (
            _auto_inputs(args.images, defaults)
            if args.mode == "auto"
            and len(args.images) > 1
            and ref is None
            and not args.calibration
            and defaults.use_anchor
            else None
        )
        args.out.mkdir(parents=True, exist_ok=True)
        for file in args.images:
            base = args.out / (file.stem + "_palette")
            dst = Path(str(base) + (".png" if args.format == "png" else ".tif"))
            sidecar = Path(str(base) + ".json")
            if dst.exists() or sidecar.exists():
                parser.error(f"目标文件已存在 {base}")
            if auto_group is not None:
                proc, cfg = next(auto_group)
            else:
                proc = Processor(load(file), ref)
                cfg = proc.prepare_auto(defaults) if args.mode == "auto" else defaults
            result = proc.render(cfg)
            report = dict(
                proc.report(cfg),
                source=file.name,
                format=args.format,
                reference=args.reference.name if ref is not None else None,
            )
            if report.get("source_match"):
                report["source_match"] = dict(
                    report["source_match"],
                    file=args.images[report["source_match"]["index"]].name,
                )
            if args.save_calibration:
                profile = asdict(proc.calibration(cfg))
                if args.save_calibration.resolve() in [dst.resolve(), sidecar.resolve()]:
                    parser.error("整月参数路径与输出冲突")
                with args.save_calibration.open("x") as f:
                    json.dump(profile, f)
            dst.write_bytes(encode(result, args.format))
            sidecar.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
            print(dst, *report["warnings"])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
