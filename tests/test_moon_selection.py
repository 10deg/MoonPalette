"""Lunar-only compositing and separate straight-alpha exports."""

import io
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

import cv2
import numpy as np
import pytest
import tifffile

from moonpalette.core import Processor, Settings
from moonpalette.desktop.document import DEFAULT, DEMO, Engine, Photo, Scene
from moonpalette.files import encode, linear, load
from moonpalette.grading import Grade
from moonpalette.preview import PreviewCache, graded_preview
from moonpalette.server import Workspace
from tools.observation_cases import CASES, Observation


def png(data):
    return cv2.imdecode(np.frombuffer(data, "u1"), -1)


@pytest.fixture(scope="module")
def obs():
    p = Processor.from_files(DEMO)
    p.prepare(DEFAULT)
    pose = p.model["pose"]
    return Observation(
        linear(p.raw, p.encoding), np.array(pose["transform"])[:, 2], pose["radius_px"]
    )


def test_deterministic_cases_do_not_mutate_inputs(obs):
    small = cv2.resize(obs.image, (320, 310))
    ref = small.copy()
    maker = Observation(small, (160, 155), 140)
    for case in CASES:
        for heavy in (False, True):
            scene = maker.generate(case, heavy)
            assert scene.image.shape == small.shape and np.isfinite(scene.image).all()
            if scene.mapping is not None:
                assert all(m.shape == small.shape[:2] for m in scene.mapping)
            if scene.opacity is not None:
                assert scene.opacity.min() >= 0 and scene.opacity.max() <= 1
            np.testing.assert_array_equal(scene.image, maker.generate(case, heavy).image)
    np.testing.assert_array_equal(small, ref)


@pytest.mark.parametrize("kind", ["aircraft", "station", "gap", "multiple", "cumulus"])
def test_protected_pixels_and_selection(obs, kind):
    scene = obs.generate(kind, True)
    raw = np.rint(scene.image * 65535).astype("uint16")
    p = Processor(raw)
    cfg = p.prepare_auto(
        replace(DEFAULT, moon_only=True, invert="negative", grade=Grade(brightness=16))
    )
    report = p.report(cfg)
    assert report["selected_moons"] == (3 if kind == "multiple" else 1)
    mask = png(p.export(cfg, "mask"))
    assert mask.dtype == np.uint16 and mask.shape == raw.shape[:2]
    assert (mask == 65535).mean() > 0.17 and (mask == 0).mean() > 0.18
    if kind == "gap":
        assert mask[obs.point(-0.5, 0)[1], obs.point(-0.5, 0)[0]] == 65535
        assert mask[obs.point(0.5, 0)[1], obs.point(0.5, 0)[0]] == 65535
    if scene.opacity is not None:
        blocked = scene.opacity > 0.96
        assert (mask[blocked] == 0).mean() > 0.85
    out = p.render(cfg)
    np.testing.assert_array_equal(out[mask == 0], raw[mask == 0])
    assert np.abs(out[mask == 65535].astype(float) - raw[mask == 65535]).mean() > 1000
    np.testing.assert_array_equal(p.render(cfg, rows=(198, 571)), out[198:571])
    cache = PreviewCache()
    graded_preview(p, replace(cfg, moon_only=False), cache)
    before, after, _ = graded_preview(p, cfg, cache)
    np.testing.assert_array_equal(before[mask == 0], after[mask == 0])


@pytest.mark.parametrize("kind", ["lamp", "planet", "imitation", "no_moon", "empty"])
def test_no_lunar_landmarks_means_no_edits(obs, kind):
    scene = obs.generate(kind, True)
    p = Processor(scene.image)
    cfg = p.prepare_auto(Settings(moon_only=True, invert="negative"))
    assert p.report(cfg)["selected_moons"] == 0
    np.testing.assert_array_equal(p.render(cfg), np.rint(scene.image * 65535).astype("uint16"))
    with pytest.raises(ValueError, match="无法确认月面"):
        p.export(cfg, "cutout")


def test_straight_tiff_original_and_edited_share_mask(obs):
    data = encode(np.rint(obs.image * 65535).astype("uint16"), "tiff")
    p = Processor.from_files(data)
    cfg = Settings(moon_only=True, rotation=90, flip_y=True, grade=Grade(brightness=15))
    mask = png(p.export(cfg, "mask"))
    expected = np.swapaxes(p.input.raw, 0, 1)[::-1, ::-1]
    assert mask.shape == expected.shape[:2]
    for extension in ("png", "tiff"):
        exported = load(p.export(cfg, extension)).raw
        np.testing.assert_array_equal(exported[mask == 0], expected[mask == 0])
    for fmt in ("original", "cutout"):
        with tifffile.TiffFile(io.BytesIO(p.export(cfg, fmt))) as tf:
            page = tf.pages[0]
            assert page.extrasamples[0].name == "UNASSALPHA" and 34675 in page.tags
            rgba = page.asarray()
        np.testing.assert_array_equal(rgba[..., 3], mask)
        assert not rgba[mask == 0].any()
        if fmt == "original":
            np.testing.assert_array_equal(rgba[mask > 0, :3], expected[mask > 0])
        else:
            assert np.any(rgba[mask == 65535, :3] != expected[mask == 65535])


def test_jpeg_png_fallback_and_post_only_web():
    ws = Workspace()
    data = cv2.imencode(".jpg", load(DEMO).raw[..., ::-1])[1].tobytes()
    cfg = Settings(mode="post", moon_only=True, rotation=15)
    ws.run("/open", None, cfg, data, "")
    mask = png(ws.run("/export", ws.token, cfg, b"", "mask"))
    raw = png(ws.run("/export", ws.token, cfg, b"", "original"))
    out = png(ws.run("/export", ws.token, cfg, b"", "cutout"))
    assert raw.dtype == np.uint8 and out.dtype == np.uint16
    np.testing.assert_array_equal(raw[..., 3], np.rint(mask / 257).astype("u1"))
    np.testing.assert_array_equal(out[..., 3], mask)
    assert not out[mask == 0].any()


def test_desktop_export_mixed_inputs(tmp_path, obs):
    path = tmp_path / "lunar.tif"
    path.write_bytes(encode(np.rint(obs.image * 65535).astype("u2"), "linear"))
    scene = Scene((Photo.open(path), Photo.open(DEMO)), Settings(mode="post", moon_only=True))
    engine = Engine()
    target = tmp_path / "cutouts.zip"
    engine.export(scene, 0, target, "zip-original")
    with ZipFile(target) as z:
        assert any(name.endswith(".tif") for name in z.namelist())
        assert any(name.endswith(".png") for name in z.namelist())
    engine.export(scene, 0, tmp_path / "mask.png", "mask")
    assert png((tmp_path / "mask.png").read_bytes()).max() == 65535


@pytest.mark.parametrize(
    "kind, expected", [("warm", None), ("blood", "blood"), ("eclipse", "partial")]
)
def test_visual_eclipse_without_timestamp(obs, kind, expected):
    for heavy in (False, True):
        rgb = obs.generate(kind, heavy).image
        data = encode(np.rint(np.clip(rgb, 0, 1) * 65535).astype("u2"), "tiff")
        assert load(data).eclipse == expected
        if kind == "eclipse":
            p = Processor.from_files(data)
            cfg = p.prepare_auto(replace(DEFAULT, moon_only=True))
            assert p.report(cfg)["eclipse"] == expected
            assert p.source.moon[0].mean() > 0.6
    # A normal terminator does not leave a textured dim outer limb.
    cropped = obs.image.copy()
    cropped[:, :480] = 0
    assert Processor(cropped).input.eclipse is None


def test_batch_cli_pauses_before_first_export(obs, tmp_path, monkeypatch, capsys):
    import sys

    from moonpalette.__main__ import main

    file = tmp_path / "red.tif"
    file.write_bytes(
        encode(np.rint(obs.generate("blood", True).image * 65535).astype("u2"), "tiff")
    )
    args = [
        "moonpalette",
        "process",
        str(DEMO),
        str(file),
        "--out",
        str(tmp_path / "out"),
        "--format",
        "mask",
    ]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    with pytest.raises(SystemExit):
        main()
    assert "--allow-blood-moon" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
    args.append("--allow-blood-moon")
    main()
    assert len(list((tmp_path / "out").glob("*_mask.png"))) == 2


def test_real_monochrome_phase_recovers_pose_and_dim_mare():
    source = Path(__file__).parents[1] / "427238715190d3a9e38a1a1f52d0edaa.PNG"
    if not source.is_file():
        pytest.skip("Requires the local monochrome phase observation")
    p = Processor.from_files(source)
    cfg = p.prepare_auto(replace(DEFAULT, moon_only=True))
    report = p.report(cfg)
    assert report["eclipse"] is None and report["selected_moons"] == 1
    assert report["pose"]["inliers"] >= 12 and report["pose"]["median_px"] < 3
    assert report["pose"]["mirrored"]
    assert p.source.moon[0][800:990, 220:395].mean() > 0.96
    assert not p.source.moon[0][:42].any()
    assert report["monochrome"]
    original = p.source.moon.alpha
    post = replace(cfg, mode="post")
    assert p.report(post)["method"] == "post"
    np.testing.assert_array_equal(p.source.moon.alpha, original)


@pytest.mark.parametrize("fmt", ["png", "jpg", "tiff"])
def test_gray_import_and_replicated_rgb(tmp_path, obs, fmt):
    gray = np.rint(obs.image[..., 1] * 65535).astype("uint16")
    path = tmp_path / ("gray." + fmt)
    if fmt == "tiff":
        tifffile.imwrite(path, gray)
    else:
        if fmt == "jpg":
            gray = (gray >> 8).astype("u1")
        assert cv2.imwrite(str(path), gray)
    source = load(path)
    assert source.monochrome and source.raw.dtype == gray.dtype
    assert source.raw.shape == obs.image.shape
    np.testing.assert_array_equal(source.raw[..., 0], source.raw[..., 2])
    if fmt != "jpg":
        np.testing.assert_array_equal(source.raw[..., 0], gray)
    assert Processor(source.raw).input.monochrome
    assert not Processor(obs.image).input.monochrome
    assert not Processor(obs.image[..., 1:2] * np.float32([1, 1, 0.96])).input.monochrome


def test_adaptive_radius_uses_disc_scale_and_native_sharpening(obs):
    small = cv2.resize(obs.image, (488, 473), interpolation=cv2.INTER_AREA)
    cfg = Settings(auto_align=False, use_anchor=False)
    radii = []
    for raw in [small, obs.image]:
        p = Processor(raw)
        baseline = p.report(cfg)
        radii.append(baseline["chroma_sigma_px"])
        assert baseline["smoothing"]["diameter_px"] < raw.shape[1]
        unsharp = np.clip(raw + 2 * (raw - cv2.GaussianBlur(raw, (0, 0), 1.2)), 0, 1)
        q = Processor(unsharp)
        assert q.report(cfg)["chroma_sigma_px"] > 1.15 * radii[-1]
        assert q.report(replace(cfg, auto_sigma=False, sigma=1.7))["chroma_sigma_px"] == 1.7
        assert q.report(replace(cfg, sigma=0))["chroma_sigma_px"] == 0
        assert q.report(replace(cfg, sigma=12))["chroma_sigma_px"] <= 12
    assert radii[0] < radii[1]
    padded = Processor(np.pad(small, ((110, 110), (120, 120), (0, 0))))
    assert padded.report(cfg)["chroma_sigma_px"] == pytest.approx(radii[0], rel=0.06)


def test_discs_share_id_plane_but_not_calibration_or_exports(obs):
    raw = np.rint(obs.generate("multiple", True).image * 65535).astype("uint16")
    p = Processor(raw)
    opts = replace(DEFAULT, moon_index=0, invert="negative")
    assert opts.moon_only
    assert p.input.multiple.count == 3
    combined = png(p.export(opts, "mask"))
    masks = []
    diameters = []
    for n in (1, 2, 3):
        cfg = replace(opts, moon_index=n)
        doc = p.report(cfg)
        assert doc["selected_moons"] == 1 and doc["detected_moons"] == 3
        diameters.append(doc["smoothing"]["diameter_px"])
        ids = p.disc_labels(cfg)
        assert np.all(ids[p.source.valid] == n)
        mask = png(p.export(cfg, "mask"))
        masks.append(mask)
        np.testing.assert_array_equal(mask > 0, ids == n)
        rendered = p.render(cfg)
        np.testing.assert_array_equal(rendered[mask == 0], raw[mask == 0])
        assert not np.array_equal(rendered[mask == 65535], raw[mask == 65535])
        for kind in ["original", "cutout"]:
            np.testing.assert_array_equal(png(p.export(cfg, kind))[..., 3], mask)
    assert diameters[0] > diameters[1] > diameters[2]
    np.testing.assert_array_equal(sum(masks), combined)
    post = replace(opts, mode="post", moon_index=2, rotation=90, flip_y=True)
    assert p.report(post)["chroma_sigma_px"] == 0
    np.testing.assert_array_equal(p.disc_labels(post) == 2, png(p.export(post, "mask")) > 0)
    with pytest.raises(ValueError, match="月盘编号"):
        p.render(replace(opts, moon_index=4))
    with pytest.raises(ValueError, match="月盘编号"):
        replace(opts, moon_index=True)


@pytest.mark.parametrize("kind", ["gap", "branches", "imitation", "no_moon"])
def test_split_disc_or_artificial_light_does_not_prompt(obs, kind):
    assert Processor(obs.generate(kind, True).image).input.multiple is None


def test_server_propagates_individual_selection_and_mono_preflight(obs):
    import json

    raw = obs.generate("multiple", True).image
    data = encode(np.rint(raw * 65535).astype("uint16"), "tiff")
    ws = Workspace()
    inspected = json.loads(ws.run("/inspect", "", DEFAULT, data, ""))
    assert inspected["detected_moons"] == 3 and not inspected["monochrome"]
    gray = cv2.imencode(".png", np.rint(obs.image[..., 1] * 65535).astype("uint16"))[1]
    checked = json.loads(ws.run("/inspect", "", DEFAULT, gray.tobytes(), ""))
    assert checked["monochrome"] and not checked["detected_moons"]
    cfg = replace(DEFAULT, moon_index=3)
    frame = json.loads(ws.run("/open", "", cfg, data, "", studio=True))
    assert frame["report"]["selected_moons"] == 1 and frame["disc_map"].startswith("data:image/png")
    single = png(ws.run("/export", ws.token, cfg, b"", "mask", studio=True))
    np.testing.assert_array_equal(single > 0, ws.current.disc_labels(cfg) == 3)
    cfg = replace(cfg, moon_index=0)
    all_discs = json.loads(ws.run("/preview", ws.token, cfg, b"", "", studio=True))
    assert "disc_map" not in all_discs and all_discs["report"]["selected_moons"] == 3


def test_interactive_cli_gray_can_switch_to_post(tmp_path, monkeypatch, obs):
    import json
    import sys

    from moonpalette.__main__ import main

    path = tmp_path / "moon.png"
    assert cv2.imwrite(str(path), np.rint(obs.image[..., 1] * 65535).astype("uint16"))
    out = tmp_path / "out"
    prompts = []
    monkeypatch.setattr(sys, "argv", ["moonpalette", "process", str(path), "--out", str(out)])
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "y")
    main()
    assert "黑白素材" in prompts[0] and "仅后期" in prompts[0]
    doc = json.loads(next(out.glob("*.json")).read_text())
    assert doc["method"] == "post" and doc["monochrome"]


def test_persistent_edits_render_merge_and_split(obs):
    import json

    from moonpalette import discs

    raw = np.rint(obs.generate("multiple", True).image * 65535).astype("uint16")
    p = Processor(raw)
    a = replace(DEFAULT, moon_index=1, grade=Grade(brightness=18), saturation=1.7)
    b = replace(DEFAULT, moon_index=2, grade=Grade(brightness=-27), invert="negative")
    merged = replace(b, moon_edits=(a,))
    switched = replace(a, moon_edits=(b,))
    masks = [png(p.export(c, "mask")) for c in (a, b)]
    individual = [p.render(c) for c in (a, b)]
    combined = p.render(merged)
    for mask, rgb in zip(masks, individual):
        np.testing.assert_array_equal(combined[mask > 0], rgb[mask > 0])
    union = np.maximum(*masks)
    np.testing.assert_array_equal(combined[union == 0], raw[union == 0])
    np.testing.assert_array_equal(png(p.export(merged, "mask")), union)
    np.testing.assert_array_equal(p.render(merged, rows=(300, 520)), combined[300:520])
    np.testing.assert_array_equal(p.render(switched), combined)
    np.testing.assert_array_equal(png(discs.export(p, merged, "mask", "current")), masks[1])
    preview = graded_preview(p, merged)[1]
    np.testing.assert_array_equal(graded_preview(p, switched)[1], preview)
    restored = Settings(**json.loads(json.dumps(p.report(merged)["settings"])))
    np.testing.assert_array_equal(graded_preview(p, restored)[1], preview)
    # Automatic and manual orientation are both applied once to the full canvas.
    rotated = replace(merged, rotation=90, flip_y=True)
    combined_rgb = png(p.export(rotated, "png"))
    alpha = png(p.export(rotated, "mask"))
    with ZipFile(io.BytesIO(discs.export(p, rotated, "png", "separate"))) as z:
        assert len(z.namelist()) == 3
        for i, name in enumerate(z.namelist(), 1):
            image = png(z.read(name))
            assert image.dtype == np.uint16 and image.shape == (*alpha.shape, 4)
            single = png(p.export(replace(rotated, moon_edits=(), moon_index=i), "mask"))
            np.testing.assert_array_equal(image[..., 3], single)
            assert not image[single == 0].any()
            interior = single == 65535
            np.testing.assert_array_equal(image[interior, :3], combined_rgb[interior])
    with pytest.raises(ValueError, match="编号"):
        replace(merged, moon_edits=(b,))
    with pytest.raises(ValueError, match="编号"):
        p.render(replace(merged, moon_edits=(replace(a, moon_index=4),)))


def test_post_per_disc_zip_and_mixed_photo_scopes(obs, tmp_path):
    from moonpalette import discs

    raw = np.rint(obs.generate("multiple", True).image * 65535).astype("uint16")
    path = tmp_path / "multi.tif"
    tifffile.imwrite(path, raw, photometric="rgb")
    image = replace(Photo.open(path), moon_index=1)
    s = Scene((image, Photo.open(DEMO)), Settings(mode="post")).focus(0)
    s = replace(s, cfg=replace(s.cfg, grade=Grade(contrast=-20)), enabled=False)
    s = replace(s, photos=(replace(image, moon_index=2), s.photos[1])).focus(0)
    s = replace(s, cfg=replace(s.cfg, grade=Grade(brightness=35)))
    engine = Engine()
    p, cfg = engine.current(s.focus(1), 0)
    assert cfg.grade.brightness == 35 and cfg.moon_edits[0].grade == Grade()
    assert engine.current(s, 1)[1].grade == Grade()
    assert s.focus(1).cfg.grade == Grade()
    assert s.focus(1).focus(0).cfg.grade.brightness == 35
    # An effect grid changes only the focused disc. Removing another photo
    # also discards its saved targets when focus stays on the shared controls.
    back = replace(s, photos=(image, s.photos[1])).focus(0)
    card, other = engine.variants(back, 0, (back.cfg, replace(back.cfg, invert="negative")))
    ids = p.disc_labels(cfg, card.shape[:2])
    np.testing.assert_array_equal(card[ids == 2], other[ids == 2])
    assert not np.array_equal(card[ids == 1], other[ids == 1])
    clean = replace(back, saved=tuple(entry for entry in back.saved if entry[0] is None))
    baseline = engine.variants(clean, 0, (back.cfg,))[0]
    assert not np.array_equal(card[ids == 2], baseline[ids == 2])
    removed = replace(s.focus(1), photos=(s.photos[1],)).focus(0)
    assert not removed.saved
    original = p.render(cfg)
    with ZipFile(io.BytesIO(discs.export(p, cfg, "linear", "separate"))) as z:
        for i, name in enumerate(z.namelist(), 1):
            rgba = tifffile.imread(io.BytesIO(z.read(name)))
            assert name.endswith(f"moon{i}.tif")
            mask = rgba[..., 3] == 65535
            np.testing.assert_array_equal(rgba[mask, :3], original[mask])
            if i != 2:
                np.testing.assert_array_equal(rgba[mask, :3], raw[mask])
