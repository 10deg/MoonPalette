import argparse
import json
import sys
from dataclasses import asdict, replace
from functools import lru_cache
from pathlib import Path

from . import optics
from .core import INVERT, ORDERS, PALETTES, Processor, Settings
from .crops import Disc
from .eclipse import NOTES
from .files import load, output_depth, output_extension
from .orientation import MODES
from .partial import Calibration


def _preflight(args):
    paths = list(args.images)
    if getattr(args, "reference", None):
        paths.append(args.reference)
    for path in paths:
        photo = load(path)
        if photo.monochrome and path in args.images and getattr(args, "mode", None) != "post":
            note = f"{path.name} · 黑白素材，彩月增强无法恢复原始颜色。"
            if (
                sys.stdin.isatty()
                and args.cmd == "process"
                and args.mode == "auto"
                and not (args.reference or args.calibration or args.save_calibration)
            ):
                scope = "这批照片" if len(args.images) > 1 else "这张照片"
                answer = input(note + f" {scope}是否切换到仅后期？[y/N] ")
                if answer.strip().lower() in ("y", "yes", "是"):
                    args.mode = "post"
            else:
                print(note + " 如需仅后期，可使用 process --mode post。", file=sys.stderr)
        if args.allow_blood_moon or photo.eclipse != "blood":
            continue
        note = f"{path.name} · {NOTES['blood']}"
        if not sys.stdin.isatty():
            raise ValueError(note + " 如确认继续，请添加 --allow-blood-moon")
        if input(note + " 继续处理？[y/N] ").strip().lower() not in ("y", "yes", "是"):
            raise ValueError("已取消处理")


def _observation(cfg, image, flags=None, prefix=""):
    """Apply file defaults once, before fitting. Explicit observations win."""
    if not getattr(cfg, prefix + "when") and image.capture:
        fields = image.capture.fields(prefix)
        # A coordinate override, including zero, can accompany the file time.
        for axis in ("lat", "lon"):
            key = prefix + axis
            if getattr(flags, key, None) is not None:
                del fields[key]
        cfg = replace(cfg, **fields)
    if not prefix and cfg.orientation in ("zenith", "celestial") and not cfg.when:
        raise ValueError("未识别到观测信息，天顶朝上或北天极朝上需要 --when、--lat 和 --lon")
    return cfg


def _auto_inputs(paths, defaults, flags=None):
    """Allow a crop to precede its source without holding a whole directory in RAM."""
    excluded = set()

    # Keep two source exposures and the current crop across consecutive lookups.
    @lru_cache(maxsize=3)
    def plan(i):
        job = Processor.from_files(paths[i])
        cfg, crop = job.plan_auto(_observation(defaults, job.input, flags))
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
        "moon_only",
        "moon_index",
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
    jobs = [Processor.from_files(p) for p in args.images]
    files = [
        args.out
        / f"{i:02d}_{path.stem}_joint.{output_extension(args.format, job.input.cutout_format)}"
        for i, (path, job) in enumerate(zip(args.images, jobs), 1)
    ]
    info, sites = args.out / "joint.json", args.out / "consensus.csv"
    for path in files + [info, sites]:
        if path.exists():
            raise ValueError(f"目标文件已存在 {path}")
    settings = [_observation(c, p.input, args) for c, p in zip(settings, jobs)]
    result = calibrate(
        jobs,
        # As in the studio, fit at full strength and scale only the final render.
        [replace(cfg, strength=1.0) for cfg in settings],
        algorithm=args.algorithm,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    for file, proc, cfg in zip(files, result.calibrated, settings):
        file.write_bytes(proc.export(cfg, args.format, bits=args.bits))
        print(file, *proc.report(cfg)["warnings"])
    doc = replace(result, settings=settings).report()
    for r, name, path in zip(doc["observations"], args.images, files):
        r.update(source=name.name, file=path.name, format=args.format, bits=args.bits)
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
    run.add_argument("--report", type=Path, help="从处理报告恢复单张原片的参数和蒙版")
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
    run.add_argument(
        "--format",
        choices=["linear", "tiff", "png", "jpg", "jpeg", "mask", "cutout", "original"],
        default="tiff",
    )
    run.add_argument("--sigma", type=float)
    run.add_argument("--moon-index", type=int, help="多月盘照片中选择一个月盘，0 表示全部统一处理")
    run.add_argument(
        "--fixed-sigma",
        action="store_false",
        dest="auto_sigma",
        default=None,
        help="Keep the exact chroma smoothing radius regardless of scale and sharpening",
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
    multi.add_argument("--fixed-sigma", action="store_false", dest="auto_sigma", default=None)
    multi.add_argument("--encoding", choices=["auto", "linear", "srgb"], default="auto")
    multi.add_argument(
        "--format",
        choices=["tiff", "linear", "png", "jpg", "jpeg", "mask", "cutout", "original"],
        default="tiff",
    )
    multi.add_argument("--out", required=True, type=Path)
    for command in (run, multi):
        command.add_argument(
            "--bits",
            "--bit-depth",
            type=int,
            choices=(8, 16),
            help="导出位深，JPG 仅限 8 位，原片月亮保留原位深",
        )
        command.add_argument(
            "--allow-blood-moon", action="store_true", help="确认继续处理疑似血月照片"
        )
        command.add_argument(
            "--moon-only", action="store_true", help="只在识别的月面应用处理，保留其他区域"
        )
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
    if args.cmd in ("joint", "process"):
        try:
            args.bits = output_depth(args.format, args.bits)
        except ValueError as exc:
            parser.error(str(exc))
    if args.cmd == "joint":
        try:
            _preflight(args)
            return _joint(args)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
    if args.cmd != "process":
        from .server import serve

        return serve(getattr(args, "port", 8917), not getattr(args, "no_browser", False))
    try:
        if args.report and (len(args.images) != 1 or args.grade or args.calibration):
            parser.error("--report 需要一张对应原片，不能同时指定后期预设或整月参数")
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
        _preflight(args)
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
        if ref:
            defaults = _observation(defaults, ref, args, "ref_")
        auto_group = (
            _auto_inputs(args.images, defaults, args)
            if args.mode == "auto"
            and len(args.images) > 1
            and ref is None
            and not args.calibration
            and defaults.use_anchor
            else None
        )
        args.out.mkdir(parents=True, exist_ok=True)
        for file in args.images:
            if auto_group is not None:
                proc, cfg = next(auto_group)
            else:
                proc = Processor(load(file), ref)
                if args.report:
                    proc, cfg = proc.restore_report(args.report)
                else:
                    cfg = _observation(defaults, proc.input, args)
                    if args.mode == "auto":
                        cfg = proc.prepare_auto(cfg)
            suffix = args.format if args.format in ("mask", "cutout", "original") else "palette"
            target = f"_moon{cfg.moon_index}" if cfg.moon_index > 0 else ""
            base = args.out / (file.stem + target + "_" + suffix)
            dst = Path(str(base) + "." + output_extension(args.format, proc.input.cutout_format))
            sidecar = Path(str(base) + ".json")
            if dst.exists() or sidecar.exists():
                parser.error(f"目标文件已存在 {base}")
            result = proc.export(cfg, args.format, bits=args.bits)
            report = dict(
                proc.report(cfg),
                source=file.name,
                format=args.format,
                bits=args.bits,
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
            dst.write_bytes(result)
            sidecar.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
            print(dst, *report["warnings"])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
