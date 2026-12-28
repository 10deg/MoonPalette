"""A saved report restores source-dependent adjustments, never files named by JSON."""

import json
from dataclasses import replace

import cv2
import numpy as np
import pytest

from moonpalette import reports, selection
from moonpalette.core import Processor, Settings
from moonpalette.desktop.document import DEMO, Engine, Photo, Scene
from moonpalette.files import load
from moonpalette.grading import Grade
from moonpalette.server import JointWorkspace, Workspace


def observation():
    return cv2.resize(load(DEMO).raw, (301, 265), interpolation=cv2.INTER_AREA)


def make_discs():
    p = Processor(observation())
    mask = np.zeros(p.raw.shape[:2], "u1")
    for i, x in enumerate((60, 150, 240), 1):
        cv2.circle(mask, (x, 94), 39, i, -1)
    alpha = (mask > 0).astype("f")
    alpha[94, 60] = 0.5384202
    p.input.multiple = selection.MoonMap(alpha, 3, mask, {"transform": [[-2, 1, 90], [1, 2, 80]]})
    return p


def test_mask_not_regenerated_and_unvisited_ids_retained(monkeypatch):
    p = make_discs()
    first = Settings(mode="post", moon_index=1, grade=Grade(brightness=-20))
    cfg = Settings(
        mode="post",
        rotation=90,
        flip_y=True,
        orientation="north",
        moon_index=2,
        moon_edits=(first,),
        grade=Grade(brightness=29),
    )
    doc = json.dumps(p.report(cfg)).encode()
    assert "restoration" not in p.report(cfg, portable=False)
    monkeypatch.setattr(selection, "discover", lambda *a: pytest.fail("should read mask"))
    q, restored = Processor(p.raw.copy()).restore_report(doc)
    assert q.input.multiple.count == 3
    np.testing.assert_array_equal(q.input.multiple.alpha, p.input.multiple.alpha)
    np.testing.assert_array_equal(q.input.multiple.labels, p.input.multiple.labels)
    assert restored.grade == cfg.grade and restored.moon_edits[0].grade == first.grade
    for fmt in ("png", "mask"):
        assert q.export(restored, fmt) == p.export(cfg, fmt)
    assert q.export(replace(restored, moon_index=3), "mask") == p.export(
        replace(cfg, moon_index=3), "mask"
    )


def test_mismatched_photo_and_broken_masks_rejected():
    p = make_discs()
    cfg = Settings(mode="post", moon_index=2)
    doc = p.report(cfg)
    for other in (p.raw[1:], p.raw.astype("f"), p.raw[::-1]):
        with pytest.raises(ValueError, match="原[图片]"):
            Processor(other).restore_report(doc)
    for changes in (dict(shape=[999999, 10]), dict(data="!"), dict(count=2), dict(data="eA==")):
        damaged = json.loads(json.dumps(doc))
        damaged["restoration"]["mask"].update(changes)
        with pytest.raises(ValueError):
            p.restore_report(damaged)
    for fake in (
        b"\xff",
        b"[]",
        {"format": "MoonPalette-grade-1"},
        dict(doc, settings={"moon_index": 3}),
        dict(doc, settings=dict(doc["settings"], rotation=401)),
        dict(doc, editor={"4": reports.editor_state(cfg)}),
        dict(doc, editor={"2": {"look": {}, "enabled": False}}),
    ):
        with pytest.raises(ValueError):
            p.restore_report(fake)


def test_reference_and_observation_metadata_must_match():
    raw = observation()
    ref = raw.copy()
    ref[0, 0] = 1
    cfg = Settings(when="2026-11-24T13:00:00+08:00", lat=30, lon=120, elevation=500)
    doc = Processor(raw, ref).report(cfg)
    doc["source"] = "renamed.png"
    doc["reference"] = "another-name.png"
    proc, restored = Processor(raw.copy(), ref.copy()).restore_report(doc)
    assert restored == cfg
    assert proc.ref_input.fingerprint == doc["restoration"]["reference"]
    for missing_or_wrong in (None, raw):
        with pytest.raises(ValueError, match="参考图"):
            Processor(raw, missing_or_wrong).restore_report(doc)
    for invalid in (dict(when="2026-11-24T13:00:00"), dict(lat=91), dict(lon=-181)):
        with pytest.raises(ValueError):
            proc.restore_report(dict(doc, settings={**doc["settings"], **invalid}))


def test_single_mask_and_legacy_reports(monkeypatch):
    p = Processor(observation())
    c = Settings(mode="post", moon_only=True, grade=Grade(brightness=32))
    p.prepare(c).moon = make_discs().input.multiple
    report = p.report(c)
    legacy = dict(report)
    del legacy["restoration"]
    old = reports.read(legacy, [p.input])
    assert old.records[0].cfg == c
    assert "旧版" in old.message
    monkeypatch.setattr(selection, "lunar_alpha", lambda *args: pytest.fail("unexpected detection"))
    job, cfg = Processor(p.raw).restore_report(report)
    assert job.export(cfg, "mask") == p.export(c, "mask")
    assert job.export(cfg, "png") == p.export(c, "png")


def test_desktop_saved_bank_when_unified(tmp_path):
    path = tmp_path / "test.png"
    p = make_discs()
    assert cv2.imwrite(str(path), p.raw[..., ::-1])
    photo = replace(Photo.open(path), moon_index=0)
    e = Engine()
    src = load(path)
    src.multiple = p.input.multiple
    e.decoded[path] = ((path.stat().st_size, path.stat().st_mtime_ns), src)
    base = Settings(mode="post", rotation=90)
    scene = Scene(
        (photo,), base, saved=(((path, 2), (replace(base, grade=Grade(contrast=-24)), False)),)
    )
    report = tmp_path / "paused.json"
    e.export(scene, 0, report, "report")
    current = Scene((replace(photo, moon_index=-1),), base)
    restored, _ = Engine().restore_report(current, 0, report)
    assert restored.photos[0].mask.moon.count == 3 and restored.cfg.rotation == 90
    s = replace(restored, photos=(replace(restored.photos[0], moon_index=2),)).focus(0)
    assert not s.enabled and s.cfg.grade.contrast == -24
    assert s.options(s.photos[0].apply(s.cfg), 0).grade == Grade()


def test_web_transactional_restore_and_batch():
    before = Settings(mode="post", grade=Grade(shadows=15), rotation=90)
    ws = Workspace()
    result = json.loads(ws.run("/demo", None, before, b"", "", studio=True))
    saved = ws.run("/report", result["token"], before, b"", "", studio=True)
    assert "restoration" not in result["report"]
    assert json.loads(saved)["restoration"]["image"]
    changed = replace(before, grade=Grade())
    preview = ws.run("/preview", ws.token, changed, b"", "", studio=True)
    token = ws.token
    with pytest.raises(ValueError):
        ws.run("/restore", token, changed, b"{}", "", studio=True)
    assert token == ws.token and preview == ws.run("/preview", token, changed, b"", "", studio=True)
    again = json.loads(ws.run("/restore", token, changed, saved, "", studio=True))
    assert result["after"] == again["after"] and token != again["token"]
    batch = JointWorkspace()
    image = observation()
    blobs = [cv2.imencode(".png", img)[1].tobytes() for img in (image, image[::-1])]
    meta = json.dumps([dict(size=len(b)) for b in blobs])
    query = {"studio": ["1"], "film": ["1"]}
    expected = json.loads(batch.run("/joint/fit", None, before, b"".join(blobs), query, meta))
    document = batch.run("/joint/report", batch.token, before, b"", query, "")
    broken = json.loads(document)
    broken["observations"].reverse()
    old_token = batch.token
    with pytest.raises(ValueError, match="原片"):
        batch.run("/joint/restore", batch.token, changed, json.dumps(broken).encode(), query, "")
    assert batch.token == old_token
    data = json.loads(batch.run("/joint/restore", batch.token, changed, document, query, ""))
    assert data["photos"] == expected["photos"]
