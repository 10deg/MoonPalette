"""Per-exposure framing, routing and rendering contracts for automatic imports."""

import io
import json
import zipfile
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from moonpalette.analysis import framing
from moonpalette.core import Processor, Settings
from moonpalette.files import encode, read
from moonpalette.joint import InsufficientCoverage
from moonpalette.server import JointWorkspace, Workspace, inspect_image, studio_batch

BASE = Settings(encoding="linear", auto_align=False, stretch=True, saturation=6)
DEMO = Path(__file__).parents[1] / "tests/fixtures/legacy-disc.png"


def terrain():
    y, x = np.indices((152, 192), dtype="f")
    lum = 0.25 + 0.07 * np.sin(0.19 * x + 0.33 * y)
    return lum[..., None] * np.float32([0.98, 1, 1.02])


def disc():
    img = np.zeros((260, 320, 3), "f")
    cv2.circle(img, (160, 130), 110, (0.54, 0.48, 0.45), -1)
    return img


def blob(image):
    return encode(np.rint(65535 * image).astype("uint16"), "linear")


def test_whole_phase_bright_sky_isolated_edge_light_and_single_clipped_limb():
    img = disc()
    img[:, :160] = 0  # a contained half moon
    img[0, :110] = 0.5  # separate border artefact
    img += np.linspace(0.09, 0.14, img.shape[1], dtype="f")[None, :, None]
    assert framing(img) == "full"
    assert framing(disc()[:, :265]) == "partial"
    assert framing(terrain()) == "partial"


@pytest.mark.parametrize("angle", [0, 45, 90, 130, 150])
def test_uncropped_lunar_phases_in_daylight(angle):
    y, x = np.indices((512, 512), dtype="f") - 256
    edge = 218 - np.hypot(x, y)
    terminator = x + np.cos(np.deg2rad(angle)) * np.sqrt(np.maximum(0, 218**2 - y**2))
    lit = np.clip(np.minimum(edge, terminator) + 0.5, 0, 1)
    image = np.float32(0.45) + lit[..., None].astype("f") * np.float32([0.32, 0.3, 0.4])
    assert Processor(image).prepare_auto(replace(BASE, use_anchor=False)).mode == "full"


def test_padded_limb_has_multiple_straight_cuts_but_quarter_moon_has_one():
    moon = disc()
    quarter = moon.copy()
    quarter[:, :160] = 0
    assert framing(quarter) == "full"
    corner = moon[130:, 160:]
    padded = cv2.copyMakeBorder(corner, 30, 30, 30, 30, cv2.BORDER_CONSTANT)
    assert framing(padded, check_padding=False) == "full"
    assert framing(padded) == "partial"
    assert Processor(padded).prepare_auto(replace(BASE, use_anchor=False)).mode == "partial"
    # A few brighter pixels can extend the resampled boundary by one pixel.
    padded[29, 36] = padded[36, 29] = 0.5
    assert framing(padded) == "partial"


def test_imported_calibration_only_applies_to_crops():
    full = cv2.resize(read(DEMO), (540, 540), interpolation=cv2.INTER_AREA)
    profile = Processor(full).calibration(BASE)
    cfg = replace(BASE, mode="partial", calibration=profile)
    jobs = [Processor(full[160:380, 160:380]), Processor(full)]
    result = studio_batch(jobs, [cfg, cfg], "surface")
    assert [s.mode for s in result.settings] == ["partial", "full"]
    assert [s.calibration for s in result.settings] == [profile, None]
    assert jobs[0].model["method"] == "transferred"
    assert jobs[1].model["method"] == "lroc"


@pytest.mark.parametrize("border", [0, 26])
def test_crop_keeps_partial_model_on_edit_and_native_export(border):
    img = cv2.copyMakeBorder(terrain(), border, border, border, border, cv2.BORDER_CONSTANT)
    data = blob(img)
    cfg = replace(BASE, use_anchor=False)
    ws = Workspace()
    source = json.loads(inspect_image(data))
    assert source["framing"] == ("full" if border else "partial")
    photo = json.loads(ws.run("/open", None, cfg, data, "", studio=True))
    assert photo["report"]["settings"]["mode"] == "partial"
    assert not np.any(photo["report"]["sky_plane"])
    original = ws.current.model
    changed = replace(cfg, saturation=2.1, strength=0.83, palette="ocean")
    preview = json.loads(ws.run("/preview", ws.token, changed, b"", "", studio=True))
    assert preview["report"]["settings"]["mode"] == "partial"
    assert json.loads(ws.run("/palettes", ws.token, changed, b"", "", studio=True))["neutral"]
    exported = read(ws.run("/export", ws.token, changed, b"", "linear", studio=True))
    assert ws.current.model is original
    expected = Processor.from_files(data).render(replace(changed, mode="partial"))
    np.testing.assert_array_equal(exported, expected)


def test_post_only_never_attempts_framing(monkeypatch):
    monkeypatch.setattr("moonpalette.core.framing", lambda *_: pytest.fail("unexpected detection"))
    cfg = replace(BASE, mode="post")
    job = Processor(terrain())
    assert job.prepare_auto(cfg) is cfg
    assert job.model["method"] == "post"


def test_missing_sky_retries_only_the_framing_error(monkeypatch):
    monkeypatch.setattr("moonpalette.core.framing", lambda *_: "full")
    cfg = replace(BASE, use_anchor=False)
    assert Processor(terrain()).prepare_auto(cfg).mode == "partial"
    with pytest.raises(ValueError, match="未检测到"):
        Processor(np.zeros_like(terrain())).prepare_auto(cfg)


def test_independent_mixed_pair_and_post_only_do_not_offer_joint_data():
    parts = [blob(disc()), blob(terrain())]
    meta = json.dumps([dict(size=len(p)) for p in parts])
    ws = JointWorkspace()
    query = dict(studio=["1"], film=["1"])
    cfg = replace(BASE, use_anchor=False)
    result = json.loads(ws.run("/joint/fit", None, cfg, b"".join(parts), query, meta))
    assert result["joint"] is None
    assert [p["report"]["settings"]["mode"] for p in result["photos"]] == ["full", "partial"]
    with pytest.raises(ValueError, match="共同位置"):
        ws.run("/joint/csv", ws.token, cfg, b"", query, "")
    report = json.loads(ws.run("/joint/report", ws.token, cfg, b"", query, ""))
    assert report["joint"] is None and len(report["observations"]) == 2
    with pytest.raises(ValueError, match="模式"):
        ws.run("/joint/preview", ws.token, replace(cfg, mode="post"), b"", query, "")


def test_two_discs_and_a_crop_use_only_discs_for_joint_then_export_in_input_order():
    full = cv2.resize(read(DEMO), (540, 540), interpolation=cv2.INTER_AREA)
    parts = [encode(full, "linear"), blob(terrain()), encode(np.rot90(full).copy(), "linear")]
    ws = JointWorkspace()
    query = dict(studio=["1"], index=["1"], film=["1"], fmt=["linear"])
    meta = json.dumps([dict(size=len(p)) for p in parts])
    cfg = replace(BASE, strength=0.8)
    data = json.loads(ws.run("/joint/fit", None, cfg, b"".join(parts), query, meta))
    assert data["joint"]["indices"] == [0, 2]
    assert [p["proxy"] for p in data["photos"]] == [True, False, True]
    edited = replace(cfg, saturation=4, sigma=2, rotation=90)

    def run(route):
        return ws.run("/joint/" + route, ws.token, edited, b"", query, "")

    report = json.loads(run("report"))
    assert report["joint"]["indices"] == [0, 2]
    assert len(run("csv").splitlines()) == data["joint"]["common"] + 1
    outputs = [o["output"]["settings"] for o in report["observations"]]
    assert [s["mode"] for s in outputs] == ["full", "partial", "full"]
    assert all(s["strength"] == 0.8 for s in outputs)
    archive = zipfile.ZipFile(io.BytesIO(run("archive")))
    for i, name in enumerate(archive.namelist()):
        query["index"] = [str(i)]
        native = read(run("export"))
        np.testing.assert_array_equal(read(archive.read(name)), native)
        assert native.shape[:2] == read(parts[i]).shape[1::-1]
        if i == 1:
            expected = Processor.from_files(parts[i]).render(replace(edited, mode="partial"))
            np.testing.assert_array_equal(native, expected)


def test_joint_coverage_failure_keeps_single_fits(monkeypatch):
    def insufficient(*args, **kwargs):
        raise InsufficientCoverage("no overlap")

    monkeypatch.setattr("moonpalette.preview.calibrate", insufficient)
    raw = cv2.resize(read(DEMO), (512, 512), interpolation=cv2.INTER_AREA)
    jobs = [Processor(raw), Processor(raw)]
    result = studio_batch(jobs, [BASE, BASE], "surface")
    assert result.diagnostics["independent"]
    for proc in result.calibrated:
        assert "已分别校色" in proc.model["warnings"][-1]
