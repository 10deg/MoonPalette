"""Integration tests using the two original RGB TIFFs and lossless native crops."""

import io
import json
import zipfile
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import tifffile

from moonpalette.core import Processor, Settings
from moonpalette.crops import Disc, match_source
from moonpalette.files import read
from moonpalette.joint import InsufficientCoverage
from moonpalette.server import JointWorkspace, Workspace, studio_batch

ROOT = Path(__file__).parents[1]
MAY, NOV = ROOT / "2026-05-31.tif", ROOT / "2026-11-24.tif"
pytestmark = pytest.mark.skipif(
    not (MAY.is_file() and NOV.is_file()), reason="Requires both original local lunar TIFFs"
)
CFG = Settings(stretch=True, saturation=6)


def cut(path, x, y, w=256, h=256):
    """Retain the original integers and ICC. Do not supply a location or parent name."""
    with tifffile.TiffFile(path) as f:
        page = f.pages[0]
        rgb = page.asarray()[y : y + h, x : x + w]
        profile = page.tags[34675].value
    buf = io.BytesIO()
    tifffile.imwrite(buf, rgb, photometric="rgb", iccprofile=profile, metadata=None)
    np.testing.assert_array_equal(read(buf.getvalue()), rgb)
    return buf.getvalue()


def group(*files, cfg=CFG):
    return studio_batch([Processor.from_files(f) for f in files], [cfg] * len(files), "surface")


def test_two_nights_two_crops_use_correct_joint_solution_without_blind_fit(monkeypatch):
    def no_second_fit(*args):
        pytest.fail("a verified crop should not run a second blind search")

    monkeypatch.setattr("moonpalette.core.locate", no_second_fit)
    result = group(cut(NOV, 753, 1800), MAY, NOV, cut(MAY, 1795, 1369))
    assert result.diagnostics["indices"] == [1, 2]
    observations = result.report()["observations"]
    assert [o["independent"] is None for o in observations] == [True, False, False, True]
    for idx, source, x, y in [(0, 2, 753, 1800), (3, 1, 1795, 1369)]:
        proc, parent = result.calibrated[idx], result.calibrated[source]
        cfg, original = result.settings[idx], result.settings[source]
        report = proc.report(cfg)
        assert report["source_match"] == dict(
            index=source, origin=(x, y), joint=parent.model["joint_applied"]
        )
        assert report["method"] == "transferred"
        assert report["crop_origin"] == (x, y)
        assert report["pose"]["branch"] == "source"
        assert report["tone_gain"] == parent.report(original)["tone_gain"]
        assert cfg.calibration == parent.calibration(original)
        np.testing.assert_allclose(report["matrix"], parent.model["matrix"])
        np.testing.assert_allclose(report["target"], parent.model["target"])
        np.testing.assert_allclose(report["shifts_px"], parent.source.offsets)
        assert proc.model.get("surface_grid") == parent.model.get("surface_grid")
        crop = proc.render(cfg)
        expected = parent.render(original, rows=(y, y + 256))[:, x : x + 256]
        # Filter neighbourhoods are truncated near the crop boundary.
        np.testing.assert_allclose(crop[40:-40, 40:-40], expected[40:-40, 40:-40], atol=4)


def test_wrong_night_same_terrain_and_duplicate_parents_are_not_unique():
    crop = cut(MAY, 1795, 1369)
    result = group(crop, NOV)
    cfg = result.settings[0]
    assert cfg.mode == "partial" and cfg.calibration is None
    assert not result.calibrated[0].model.get("source_match")
    np.testing.assert_array_equal(
        result.calibrated[0].render(cfg), Processor.from_files(crop).render(cfg)
    )
    job = Processor.from_files(MAY)
    job.prepare_auto(CFG)
    source = Disc.from_job(0, job)
    assert source is not None
    _, pending = Processor.from_files(crop).plan_auto(CFG)
    assert match_source(pending, [source, replace(source, index=1)]) is None


def test_native_tiny_crops_verify_all_pixels_and_skip_empty_sky():
    job = Processor.from_files(MAY)
    job.prepare_auto(CFG)
    source = Disc.from_job(0, job)
    for x, y in ((1304, 1262), (408, 1208), (1732, 1197)):
        _, image = Processor.from_files(cut(MAY, x, y, 64, 64)).plan_auto(CFG)
        assert match_source(image, [source])[1] == (x, y)
        assert match_source(image, [source, replace(source, index=1)]) is None
    _, sky = Processor.from_files(cut(MAY, 992, 2307, 80, 80)).plan_auto(CFG)
    assert match_source(sky, [source]) is None


def test_fine_atlas_only_after_compact_search_and_no_forced_location(monkeypatch):
    from moonpalette import locator

    cfg = replace(CFG, orientation="north")

    def report(x, y, size):
        p = Processor.from_files(cut(NOV, x, y, size, size))
        return p.report(p.prepare_auto(cfg))

    locator.fine_landmarks.cache_clear()
    assert report(753, 1800, 256)["method"] == "lroc"
    assert locator.fine_landmarks.cache_info().misses == 0
    with monkeypatch.context() as m:
        m.setattr(locator, "fine_landmarks", lambda: None)
        assert report(849, 1896, 64)["method"] == "unanchored"
    tiny = report(849, 1896, 64)
    assert tiny["method"] == "lroc"
    assert tiny["pose"]["branch"] == "fine"
    assert not tiny["orientation"]["warning"]
    limb = report(217, 1872, 64)
    assert limb["method"] == "unanchored" and limb["orientation"]["warning"]
    assert locator.fine_landmarks.cache_info().misses == 1


def test_manual_calibration_post_only_and_unusable_parent_are_respected():
    crop = cut(NOV, 753, 1800)
    manual = Processor.from_files(NOV).calibration(CFG)
    cfg = replace(CFG, mode="partial", calibration=manual)
    result = group(crop, NOV, cfg=cfg)
    assert result.settings[0].calibration is manual
    assert result.calibrated[0].model["target"] == manual.target
    assert "source_match" not in result.calibrated[0].model
    for cfg in (replace(CFG, use_anchor=False), replace(CFG, mode="post")):
        result = group(crop, NOV, cfg=cfg)
        assert not result.settings[0].calibration
        assert not result.calibrated[0].model.get("source_match")


def test_insufficient_joint_coverage_still_checks_individually_calibrated_parents(monkeypatch):
    def reject(*args, **kwargs):
        raise InsufficientCoverage("no overlap")

    monkeypatch.setattr("moonpalette.preview.calibrate", reject)
    result = group(NOV, MAY, cut(MAY, 1303, 384, 384, 384))
    assert result.diagnostics["independent"]
    assert result.calibrated[2].model["source_match"] == dict(
        index=1, origin=(1303, 384), joint=False
    )


def test_one_parent_reuse_survives_preview_effects_report_and_zip(monkeypatch):
    ws = JointWorkspace()
    parts = [cut(NOV, 753, 1800, 241, 210), NOV.read_bytes()]
    query = dict(index=["0"], studio=["1"], film=["1"], fmt=["linear"])
    metadata = json.dumps([dict(size=len(p)) for p in parts])
    data = json.loads(ws.run("/joint/fit", None, CFG, b"".join(parts), query, metadata))
    assert data["joint"] is None
    info = data["photos"][0]["report"]
    assert info["method"] == "transferred"
    assert info["source_match"] == dict(index=1, origin=[753, 1800], joint=False)
    assert info["settings"]["calibration"] is None  # no thumbnail in the slider response
    monkeypatch.setattr("moonpalette.core.match_source", lambda *_: pytest.fail("repeated search"))
    edited = replace(CFG, rotation=90, strength=0.73, palette="ocean", saturation=4)

    def run(route):
        return ws.run("/joint/" + route, ws.token, edited, b"", query, "")

    assert json.loads(run("preview"))["photos"][0]["report"]["source_match"] == info["source_match"]
    assert "neutral" in json.loads(run("palettes"))
    report = json.loads(run("report"))["observations"][0]["output"]
    assert report["source_match"] == info["source_match"]
    assert report["settings"]["strength"] == 0.73
    assert report["settings"]["calibration"]["width"] == 2812
    assert report["size"] == [241, 210]
    native = read(run("export"))
    assert native.shape[:2] == (241, 210)
    with zipfile.ZipFile(io.BytesIO(run("archive"))) as files:
        np.testing.assert_array_equal(read(files.read(files.namelist()[0])), native)


def test_bypass_single_shares_original_and_preserves_fitted_model(monkeypatch):
    ws = Workspace()
    first = json.loads(ws.run("/open", None, CFG, MAY.read_bytes(), "tiff", studio=True))
    original_model = ws.current.model
    post = replace(CFG, mode="post", saturation=1, stretch=False)
    monkeypatch.setattr("moonpalette.core.analyse", lambda *a, **k: pytest.fail("refit"))

    def render(cfg):
        return json.loads(
            ws.run(
                "/preview", first["token"], cfg, b"", "tiff", studio=True, bypass=cfg.mode == "post"
            )
        )

    assert render(post)["report"]["method"] == "post"
    assert ws.post_only.input is ws.current.input
    assert render(CFG)["after"] == first["after"]
    assert render(replace(post, rotation=90))["report"]["settings"]["rotation"] == 90
    assert render(replace(CFG, palette="ocean"))["report"]["method"] == first["report"]["method"]
    assert ws.current.model is original_model


def test_bypass_mixed_group_keeps_source_joint_solution_and_export(monkeypatch):
    ws = JointWorkspace()
    files = [cut(NOV, 753, 1800), NOV.read_bytes(), MAY.read_bytes()]
    query = dict(index=["0"], studio=["1"], film=["1"], fmt=["linear"])
    post_query = dict(query, bypass=["1"])
    metadata = json.dumps([dict(size=len(p)) for p in files])
    data = json.loads(ws.run("/joint/fit", None, CFG, b"".join(files), query, metadata))
    post = replace(CFG, mode="post", saturation=1, stretch=False)
    monkeypatch.setattr("moonpalette.core.analyse", lambda *a, **k: pytest.fail("refit"))
    monkeypatch.setattr("moonpalette.core.match_source", lambda *a: pytest.fail("rematch"))

    def run(route, cfg, params):
        return ws.run("/joint/" + route, data["token"], cfg, b"", params, "")

    with pytest.raises(ValueError):
        run("preview", post, query)
    for _ in range(2):
        bypass = json.loads(run("preview", post, post_query))
        assert bypass["joint"] is None
        assert all(p["report"]["method"] == "post" for p in bypass["photos"])
        assert ws.post_only.calibrated[1].input is ws.result.independent[1].input
        assert json.loads(run("preview", CFG, query)) == data
    assert data["joint"]["indices"] == [1, 2]
    assert data["photos"][0]["report"]["source_match"]["index"] == 1
    native = read(run("export", post, post_query))
    np.testing.assert_array_equal(native, Processor.from_files(files[0]).render(post))
    assert not np.array_equal(read(run("export", CFG, query)), native)
