"""Native workspace contracts, using real exposures and native TIFF crops only."""

import json
import os
import time
from dataclasses import replace
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pytest
import tifffile

from moonpalette.desktop.document import (
    DEFAULT,
    DEMO,
    POST,
    Engine,
    Photo,
    Scene,
    apply_recipe,
    capture,
    recipe,
    save_json,
)
from moonpalette.grading import Grade

ROOT = Path(__file__).parents[1]
MAY = ROOT / "2026-05-31.tif"
NOV = ROOT / "2026-11-24.tif"


def test_capture_and_demo():
    assert capture("2024-11-24-22-20-11.tif") == "2024-11-24T22:20:11+08:00"
    assert capture("2024年11月24日22时20分11秒.tif") == "2024-11-24T22:20:11+08:00"
    assert capture("2026-11-24-1455.5-L-Moon.tif") == "2026-11-24T14:55:30+00:00"
    assert capture("20261124_1455_5.tif") == "2026-11-24T14:55:30+00:00"
    assert not capture("2026-11-24.tif")
    assert Photo.open(DEMO).when == "2026-11-24T22:55:00+08:00"


def test_transferable_controls(tmp_path):
    grade = Grade(
        whites=-4,
        blacks=8,
        levels=(3, 1.16, 241),
        regions=(5, -4, 8, -3),
        wheels=((23, 50, 5), (100, 18, 4), (218, 33, -7)),
        hsl=((4, 2, -5),) * 8,
        balance=((1, 2, 3),) * 4,
        blending=42,
        pivot=8,
        preserve_luma=False,
    )
    cfg = replace(
        DEFAULT,
        grade=grade,
        orientation="north",
        palette="ocean",
        invert="negative_black",
        order="BGR",
    )
    stored = tmp_path / "后期.json"
    save_json(stored, Scene(cfg=cfg).preset())
    actual = Scene().restore(stored)
    assert actual.cfg == replace(cfg, orientation="original")
    entry = json.loads(json.dumps(recipe("冷调", cfg)))
    again = apply_recipe(DEFAULT, entry)
    assert again.grade.wheels == cfg.grade.wheels and again.grade.levels == DEFAULT.grade.levels
    assert again.grade.balance == cfg.grade.balance and again.grade.hsl == cfg.grade.hsl
    assert Scene(cfg=POST).restore(stored).cfg.mode == "post"


@pytest.mark.skipif(not (MAY.exists() and NOV.exists()), reason="Local lunar originals required")
def test_mixed_group_and_reuse(tmp_path):
    source_paths = [MAY, NOV]
    photos = []
    for src, x, y in [(NOV, 753, 1800), (MAY, 1795, 1369)]:
        path = tmp_path / f"{src.stem}_局部.tif"
        with tifffile.TiffFile(src) as f:
            rgb = f.asarray()[y : y + 256, x : x + 256]
            tifffile.imwrite(
                path, rgb, iccprofile=f.pages[0].tags[34675].value, photometric="rgb", metadata=None
            )
        photos.append(Photo.open(path))
    photos.extend(map(Photo.open, source_paths))
    scene = Scene(tuple(photos), pin=3)
    engine = Engine()
    result = engine.fit(scene)
    assert result.diagnostics["indices"] == [2, 3] and result.diagnostics["reference"] == 3
    assert engine.render(scene, 0).report["source_match"]["index"] == 3
    assert engine.render(scene, 1).report["source_match"]["index"] == 2
    engine.render(replace(scene, cfg=POST), 0)
    assert engine.fit(replace(scene, cfg=replace(DEFAULT, grade=Grade(contrast=5)))) is result
    output = tmp_path / "局部.tif"
    engine.export(scene, 1, output, "linear")
    np.testing.assert_array_equal(
        tifffile.imread(output), result.calibrated[1].render(result.settings[1])
    )
    with pytest.raises(ValueError, match="不能覆盖"):
        engine.export(scene, 1, photos[0].path, "tiff")


def test_protect_original_and_external_reference(tmp_path):
    scene = Scene((Photo.open(MAY),), reference=NOV)
    for original in (MAY, NOV):
        with pytest.raises(ValueError, match="不能覆盖"):
            scene.check_destination(original)
    scene.check_destination(tmp_path / "后期预设.json")


@pytest.mark.skipif(not (MAY.exists() and NOV.exists()), reason="Local lunar originals required")
def test_joint_archive_matches_report(tmp_path):
    scene = Scene((Photo.open(MAY), Photo.open(NOV)), pin=1)
    engine = Engine()
    report = tmp_path / "联合报告.json"
    archive = tmp_path / "联合导出.zip"
    engine.export(scene, 0, report, "report")
    engine.export(scene, 0, archive, "zip-tiff")
    with ZipFile(archive) as z:
        doc = json.loads(z.read("joint.json"))
        assert doc == json.loads(report.read_bytes())
        assert [row["source"] for row in doc["observations"]] == [MAY.name, NOV.name]
        assert doc["joint"]["reference"] == 1
        assert z.read("consensus.csv").count(b"\n") > 1


def test_export_whole_archive(tmp_path):
    scene = Scene((Photo.open(DEMO),))
    engine = Engine()
    archive = tmp_path / "输出.zip"
    engine.export(scene, 0, archive, "zip-tiff")
    with ZipFile(archive) as z:
        assert z.testzip() is None
        assert len(z.namelist()) == 2
        report = json.loads(z.read(next(n for n in z.namelist() if n.endswith(".json"))))
        assert report["settings"]["when"] == scene.photos[0].when


@pytest.fixture
def desktop(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")

    from moonpalette.desktop.ui import theme
    from moonpalette.desktop.window import Window

    app = widgets.QApplication.instance() or widgets.QApplication([])
    theme(app)
    w = Window(tmp_path)

    def wait():
        finish = time.monotonic() + 35
        while w.callbacks or w.preview_timer.isActive():
            app.processEvents()
            time.sleep(0.005)
            assert time.monotonic() < finish
        app.processEvents()

    try:
        w.resize(1310, 775)
        w.show()
        yield app, w, wait
    finally:
        w.close()


def test_workspace_name_change(desktop, tmp_path, monkeypatch):
    from PySide6.QtCore import QStandardPaths

    from moonpalette.desktop.window import Window

    previous = tmp_path / "彩月调色盘" / "workspace.json"
    previous.parent.mkdir()
    previous.write_text('{"width": 390}', encoding="utf8")
    current = tmp_path / "MoonPalette"
    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda _: str(current))
    window = Window()
    try:
        assert window.storage == current / "workspace.json"
        assert window.prefs["width"] == 390
        window.prefs["looks"] = [{"name": "新版配色"}]
    finally:
        window.close()
    assert json.loads(previous.read_text("utf8")) == {"width": 390}
    reopened = Window()
    try:
        assert reopened.prefs["looks"] == [{"name": "新版配色"}]
    finally:
        reopened.close()


def test_project_link_and_menu(desktop, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QDesktopServices

    app, w, _ = desktop
    urls, actions = [], []

    def open_url(url):
        urls.append(url.toString())
        return True

    def read_menu():
        menu = app.activePopupWidget()
        if menu:
            actions.extend(action.text() for action in menu.actions())
            menu.close()

    monkeypatch.setattr(QDesktopServices, "openUrl", open_url)
    w.logo.click()
    assert urls == ["https://github.com/10deg/MoonPalette"]
    QTimer.singleShot(0, read_menu)
    w.more.click()
    assert "试用示例文件" in actions and len(urls) == 1


def test_native_preview(desktop):
    from PySide6.QtWidgets import QLabel

    app, w, wait = desktop
    w.sample()
    wait()
    assert w.frame.report["method"] == "lroc"
    assert not w.tray.isVisible()
    w.viewer.popup_turn()
    assert w.windowTitle() == "MoonPalette 彩月调色盘 ©10deg"
    buttons = w.viewer.directions.items
    assert [b.text() for b in buttons.values()] == [
        "原始",
        "北极朝上",
        "南极朝上",
        "天顶朝上",
        "北天极朝上",
    ]
    angles, icons = {}, {}
    for key, button in buttons.items():
        button.click()
        wait()
        assert w.frame.report["settings"]["orientation"] == key
        assert button.isChecked() and button.width() > button.fontMetrics().horizontalAdvance(
            button.text()
        )
        assert not w.viewer.direction.text()
        assert w.viewer.direction.toolTip().startswith(button.text())
        assert w.viewer.direction.accessibleName() == w.viewer.direction.toolTip()
        angles[key] = w.frame.report["orientation"]["auto_clockwise"]
        icons[key] = w.viewer.direction.icon().pixmap(48, 48).toImage()
    # The selected poles are opposite on the photo but both point up in the UI.
    assert abs(angles["north"] - angles["south"]) == pytest.approx(180)
    assert icons["north"] != icons["south"]
    assert icons["north"].copy(0, 0, 48, 17) == icons["south"].copy(0, 0, 48, 17)
    w.viewer.angle.setValue(7.5)
    wait()
    assert w.scene.cfg.orientation == "original" and w.scene.cfg.rotation == 7.5
    assert not any("顺时针" in x.text() for x in w.viewer.turn.findChildren(QLabel))
    for mode in [1, 2, 3, 0]:
        w.viewer.compare.click()
        assert w.viewer.view == mode
    w.splitter.setSizes([670, 637])
    app.processEvents()
    assert w.inspector.dual
    for key in ["effects", "edge", "base", "tone", "curves"]:
        assert w.inspector.panels[key].parentWidget() == w.inspector.columns[0]


def test_failed_import_keeps_edit_history(desktop, tmp_path):
    _, w, wait = desktop
    w.sample()
    wait()
    w.grade(contrast=19)
    wait()
    w.grade(blacks=-6)
    wait()
    w.undo()
    wait()
    w.viewer.scale(2)
    w.tray_toggle.click()
    frame, scene = w.frame, w.scene
    for append in (False, True):
        w.open_files([tmp_path / "文件已移动.tif"], append=append)
        wait()
        assert w.frame is frame and w.scene is scene
        assert w.tray.isVisible() and len(w.cards) == 1
        assert w.viewer.zoom == 2 and w.export_btn.isEnabled()
    w.redo()
    wait()
    assert w.scene.cfg.grade.blacks == -6
    w.undo()
    w.undo()
    wait()
    assert w.scene.cfg.grade == Grade() and w.viewer.zoom == 2


@pytest.mark.skipif(not NOV.exists(), reason="November original required")
def test_native_fit_and_toolbar(desktop):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QToolButton

    app, w, wait = desktop
    w.open_files([NOV])
    wait()
    v = w.viewer
    assert NOV.name in w.open_file.text()
    assert v.percent.text() == "100%"
    assert not w.layout_reset.text() and not w.layout_reset.icon().isNull()
    assert not w.tray.isVisible()
    for width in (1420, 1310, 860, 737, 723):
        w.resize(width, 592)
        w.splitter.setSizes([width - 327, 324])
        app.processEvents()
        assert all(
            b.isVisible() for b in (w.setup, w.geo, w.hist_toggle, w.tray_toggle, w.layout_reset)
        )
        for left, right in ((w.setup, w.geo), (w.side_toggle, w.layout_reset)):
            assert 0 < right.x() - left.geometry().right() <= 5
        for bar in (w.bar, w.inspector.bar):
            buttons = bar.findChildren(QToolButton, options=Qt.FindDirectChildrenOnly)
            assert {(b.y(), b.height()) for b in buttons if b.isVisible()} == {(5, 32)}
            assert bar.layout().minimumSize().width() <= bar.width()
        assert w.mode.height() == w.setup.height()
        assert w.mode.geometry().right() < w.setup.x()
        assert w.export_btn.geometry().right() < w.bar.width()
        for expanded in (False, True):
            if expanded:
                v.popup_turn()
            top = min(b.y() for b in (v.left, v.center, v.right, v.turn) if b.isVisible())
            for _ in range(4):
                for pane in v.panes():
                    assert pane.center().y() + v.before.height() * v.base_scale() / 2 < top
                    assert pane.bottom() <= top
                v.toggle_compare()
        v.popup_turn()
    v.actual()
    assert v.zoom * v.base_scale() == pytest.approx(1.0)
    v.fit()
    assert v.zoom == 1
    w.tray_toggle.click()
    app.processEvents()
    assert w.cards[0].info.isVisible() and w.cards[0].flag is None


@pytest.mark.skipif(not (MAY.exists() and NOV.exists()), reason="Local lunar originals required")
def test_native_filmstrip_actions(desktop, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    from moonpalette.desktop import dialogs

    _, w, wait = desktop
    w.open_files([MAY, NOV])
    wait()
    first, second = w.cards
    for card in w.cards:
        assert card.flag.x() < card.width() / 2 < card.remove.x()
        assert card.flag.y() == card.remove.y() < card.height() / 2 < card.info.y()
        assert card.info.x() == card.remove.x()
        for action in (card.flag, card.remove, card.info):
            assert action.parentWidget() is card and card.rect().contains(action.geometry())
    messages = []

    def inspect(dialog):
        messages.append([item.text() for item in dialog.findChildren(QLabel)])
        dialog.reject()

    monkeypatch.setattr(dialogs, "present", inspect)
    w.viewer.scale(2)
    before = w.frame
    QTest.mouseClick(second.info, Qt.LeftButton)
    wait()
    assert messages[-1][0] == NOV.name
    with tifffile.TiffFile(NOV) as f:
        height, width = f.pages[0].shape[:2]
    assert messages[-1][2].startswith(f"{width} × {height}")
    assert w.frame is before and w.index == 0 and w.viewer.zoom == 2
    QTest.mouseClick(second.flag, Qt.LeftButton)
    wait()
    assert w.scene.pin == 1 and w.frame.joint["reference"] == 1
    assert w.index == 0 and first.isChecked() and second.flag.isChecked()
    previous = w.frame
    history = list(w.past)
    w.open_files([MAY], append=True)
    wait()
    assert w.index == 0 and w.frame is previous and w.past == history and history
    QTest.mouseClick(second, Qt.LeftButton)
    wait()
    assert w.index == 1 and second.isChecked()
    QTest.mouseClick(first.remove, Qt.LeftButton)
    wait()
    assert [photo.name for photo in w.scene.photos] == [NOV.name]
    assert w.scene.pin is None and w.index == 0 and not w.tray_open
    assert MAY.exists()
    w.tray_toggle.click()
    w.cards[0].remove.click()
    wait()
    assert not w.cards and not w.tray_open and not w.tray_toggle.isChecked()
    assert w.viewer.hist.counts is None and not w.status.text()
    assert not w.export_btn.isEnabled() and w.viewer.welcome.isVisible()


@pytest.mark.skipif(not MAY.exists(), reason="May original required")
def test_native_histogram(desktop):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest

    app, w, wait = desktop
    w.open_files([MAY])
    wait()
    h = w.viewer.hist
    pixels = w.frame.after
    included = pixels[np.any(pixels > 6, axis=2)]
    for channel in range(3):
        np.testing.assert_array_equal(
            h.counts[channel], np.bincount(included[:, channel], minlength=256)
        )
    pos = QPoint(174, 65)
    level = h.level(pos.x())
    for pixel, angle in [(0, 120), (50, 0)]:
        wheel = QWheelEvent(
            QPointF(pos),
            QPointF(h.mapToGlobal(pos)),
            QPoint(0, pixel),
            QPoint(0, angle),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.NoScrollPhase,
            False,
        )
        before = h.zoom
        app.sendEvent(h, wheel)
        assert h.zoom > before and h.level(pos.x()) == level
    assert w.viewer.zoom == 1
    QTest.mouseClick(h, Qt.LeftButton, pos=pos)
    assert h.selected == level
    QTest.keyClick(h, Qt.Key_Right)
    assert h.selected == level + 1
    QTest.mousePress(h, Qt.LeftButton, pos=pos)
    drag_to = pos + QPoint(35, 0)
    QTest.mouseMove(h, drag_to)
    QTest.mouseRelease(h, Qt.LeftButton, pos=drag_to)
    assert h.selected == h.level(drag_to.x())
    assert w.viewer.offset.isNull()
    h.close_btn.click()
    assert h.isHidden() and not w.hist_toggle.isChecked()
    w.hist_toggle.click()
    assert h.isVisible() and h.selected == h.level(drag_to.x())
    assert w.hist_toggle.isChecked()
    h.reset.click()
    assert (h.low, h.high, h.selected) == (0, 255, None)


def test_native_layout_reset_preserves_edits(desktop):
    app, w, wait = desktop
    w.sample()
    wait()
    w.grade(contrast=8)
    wait()
    dock = w.inspector
    for p in dock.panels.values():
        if p.reset:
            assert not p.reset.text() and not p.reset.icon().isNull()
            assert p.reset.toolTip() == "复位" + p.fold.text()
    assert dock.limb.currentText() == "综合（推荐）"
    dock.move_panel("curves", 0)
    dock.panels["tone"].toggle()
    w.viewer.hist.close_btn.click()
    w.side_toggle.click()
    w.tray_toggle.click()
    app.processEvents()
    scene, frame = w.scene, w.frame
    w.layout_reset.click()
    app.processEvents()
    assert dock.isVisible() and not w.tray.isVisible()
    assert w.viewer.hist.isVisible() and w.hist_toggle.isChecked()
    assert dock.order == list(dock.panels) and dock.panels["tone"].open
    assert w.scene is scene and w.frame is frame and w.past


def test_native_effect_states(desktop):
    from moonpalette.desktop.dialogs import Gallery
    from moonpalette.desktop.ui import Toggle

    _, w, wait = desktop
    w.sample()
    wait()
    gallery = Gallery(w)
    gallery.show()
    wait()
    assert w.inspector.panels["effects"].fold.text() == "配色方案"
    assert gallery.windowTitle() == "配色方案"
    assert len(gallery.cards) == 9
    assert gallery.cards[-1].text() == "经典彩月"
    assert not gallery.steps.findChildren(Toggle)
    gallery.cards[1].click()
    assert gallery.draft.palette == "pearl" and w.scene.cfg.palette == "neutral"
    steps = gallery.steps
    steps.items[1].click()
    wait()
    assert gallery.draft.invert == "none"
    gallery.cards[3].click()
    assert [b.property("lit") for b in steps.items] == [True, True, False, False]
    chosen = gallery.draft
    assert steps.values[1].text() == "黑底负片"
    steps.items[0].click()
    wait()
    assert gallery.draft == chosen and steps.key == 0
    gallery.cards[0].click()
    assert gallery.draft == replace(chosen, palette="neutral")
    assert [b.property("lit") for b in steps.items] == [False, True, False, False]
    gallery.reject()
    assert w.scene.cfg == DEFAULT and gallery.PREVIEW_KEY not in w.callbacks


@pytest.mark.skipif(not NOV.exists(), reason="November original required")
def test_native_detail_preview_matches_applied_frame(desktop):
    from moonpalette.desktop.dialogs import Gallery
    from moonpalette.desktop.ui import qimage

    _, w, wait = desktop
    w.open_files([NOV])
    wait()
    w.modify(cfg=replace(w.scene.cfg, rotation=90, grade=Grade(contrast=18)), enabled=False)
    wait()
    gallery = Gallery(w)
    gallery.show()
    wait()
    assert gallery.preview.source == qimage(w.frame.after)
    assert max(gallery.pictures[0].shape) <= 320
    for i in [3, 5, 6, 4]:
        gallery.cards[i].click()
    gallery.steps.items[3].click()
    wait()
    gallery.cards[1].click()
    wait()
    assert gallery.draft.palette == "mineral"
    detail = gallery.preview.source
    assert max(detail.width(), detail.height()) == 1440
    assert detail != qimage(w.frame.after)
    gallery.apply()
    wait()
    assert w.scene.enabled and w.scene.cfg.grade.contrast == 18
    assert detail == qimage(w.frame.after)


def test_blood_moon_requires_confirmation_before_fit(desktop, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QAbstractButton

    from moonpalette.files import encode, linear, load

    app, w, wait = desktop
    w.sample()
    wait()
    scene, frame = w.scene, w.frame
    blood = tmp_path / "blood.tif"
    rgb = linear(load(DEMO).raw, "srgb") * np.float32([0.31, 0.076, 0.029])
    blood.write_bytes(encode(np.rint(rgb * 65535).astype("uint16"), "tiff"))
    clicked = []

    def choose(text):
        dialog = app.activeModalWidget()
        if not dialog:
            QTimer.singleShot(20, lambda: choose(text))
            return
        clicked.append((dialog.windowTitle(), text))
        next(b for b in dialog.findChildren(QAbstractButton) if b.text() == text).click()

    for button in ["取消", "继续处理"]:
        QTimer.singleShot(20, lambda: choose(button))
        w.open_files([blood])
        wait()
        assert clicked[-1] == ("疑似血月", button)
        if button == "取消":
            assert w.scene is scene and w.frame is frame
            assert blood not in w.engine.decoded
        else:
            assert w.frame.report["eclipse"] == "blood"
            w.inspector.moon_only.click()
            wait()
            assert w.frame.report["selected_moons"] == 1
    assert len(clicked) == 2


def test_choose_disc_on_rotated_canvas_and_return_to_all(desktop, tmp_path):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractButton

    from moonpalette.core import Processor
    from moonpalette.files import linear
    from tools.observation_cases import Observation

    app, w, wait = desktop
    p = Processor.from_files(DEMO)
    p.prepare(DEFAULT)
    pose = p.model["pose"]
    source = Observation(
        linear(p.raw, p.encoding), np.array(pose["transform"])[:, 2], pose["radius_px"]
    )
    path = tmp_path / "three.tif"
    tifffile.imwrite(path, source.generate("multiple", True).image, photometric="rgb")
    titles = []

    def choose():
        d = app.activeModalWidget()
        if not d:
            QTimer.singleShot(20, choose)
            return
        titles.append(d.windowTitle())
        next(b for b in d.findChildren(QAbstractButton) if b.text() == "逐个处理").click()

    QTimer.singleShot(20, choose)
    w.open_files([path])
    wait()
    assert titles == ["检测到 3 个月盘"]
    assert w.frame.report["settings"]["moon_index"] == 1
    assert w.frame.report["selected_moons"] == 1
    assert not w.inspector.moon_only.isEnabled()
    assert w.inspector.adaptive.isChecked() and not w.inspector.sigma.isEnabled()
    w.change(rotation=90, flip_x=True, saturation=2, sigma=4.1, auto_sigma=False)
    w.grade(brightness=22)
    wait()
    first = w.frame.after.copy()
    viewer = w.viewer
    viewer.scale(1.1)
    assert viewer.show_discs() and len(viewer.markers) == 3
    center = viewer.markers[2]
    move = center - viewer.offset
    move.setX(move.x() - viewer.before.width() / 2)
    move.setY(move.y() - viewer.before.height() / 2)
    pos = viewer.panes()[0].center() + move * (viewer.zoom * viewer.base_scale())
    QTest.mouseClick(viewer, Qt.LeftButton, pos=pos.toPoint())
    wait()
    assert w.frame.report["settings"]["moon_index"] == 2
    assert w.scene.cfg.grade.brightness == 0 and w.scene.cfg.saturation == DEFAULT.saturation
    assert w.scene.cfg.auto_sigma and w.scene.cfg.rotation == 90
    w.grade(brightness=-18)
    wait()
    second = w.frame.after.copy()
    ids = w.frame.labels
    np.testing.assert_array_equal(second[ids == 1], first[ids == 1])
    assert not np.array_equal(second[ids == 2], first[ids == 2])
    np.testing.assert_array_equal(second[ids == 3], w.frame.before[ids == 3])
    w.select_moon(1)
    wait()
    assert w.scene.cfg.saturation == 2 and w.scene.cfg.grade.brightness == 22
    assert not w.scene.cfg.auto_sigma and w.scene.cfg.sigma == 4.1
    np.testing.assert_array_equal(w.frame.after, second)
    w.select_moon(2)
    wait()
    assert w.scene.cfg.grade.brightness == -18
    viewer.overlay_toggle.click()
    assert not viewer.show_discs()
    w.select_moon(0)
    wait()
    assert w.frame.report["selected_moons"] == 3 and not viewer.show_discs()
    w.undo()
    wait()
    assert w.frame.report["settings"]["moon_index"] == 2
    np.testing.assert_array_equal(w.frame.after, second)
    archive = tmp_path / "discs.zip"
    w.engine.export(w.scene, 0, archive, "separate-mask")
    with ZipFile(archive) as z:
        assert z.namelist() == [f"three_moon{i}.png" for i in (1, 2, 3)]
    report = tmp_path / "恢复报告.json"
    w.engine.export(w.scene, 0, report, "report")
    w.select_moon(0)
    wait()
    w.change(rotation=0)
    wait()
    w.open_files([report])
    wait()
    assert w.scene.photos[0].moon_index == 2 and w.scene.cfg.rotation == 90
    assert w.scene.cfg.grade.brightness == -18
    assert w.scene.photos[0].mask is not None
    np.testing.assert_array_equal(w.frame.after, second)
    np.testing.assert_array_equal(w.frame.labels, ids)
    w.undo()
    wait()
    assert w.scene.photos[0].moon_index == 0 and w.scene.photos[0].mask is None
    w.redo()
    wait()
    w.select_moon(1)
    wait()
    assert w.scene.cfg.saturation == 2 and w.scene.cfg.grade.brightness == 22
    np.testing.assert_array_equal(w.frame.after, second)
    report.write_text("{}", encoding="utf-8")
    previous = w.scene
    w.import_report(report)
    wait()
    assert w.scene == previous
    np.testing.assert_array_equal(w.frame.after, second)


def test_mono_import_decisions(desktop, tmp_path):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QAbstractButton

    from moonpalette.files import load

    app, w, wait = desktop
    w.sample()
    wait()
    scene = w.scene
    decisions = []

    def respond(text):
        d = app.activeModalWidget()
        if not d:
            QTimer.singleShot(20, lambda: respond(text))
            return
        decisions.append((d.windowTitle(), text))
        next(b for b in d.findChildren(QAbstractButton) if b.text() == text).click()

    for n, button in enumerate(["取消", "继续彩月处理", "切换到仅后期"]):
        path = tmp_path / f"gray{n}.tif"
        tifffile.imwrite(path, load(DEMO).raw[..., 1])
        QTimer.singleShot(20, lambda: respond(button))
        w.open_files([path])
        wait()
        assert decisions[-1] == ("检测到黑白素材", button)
        if button == "取消":
            assert w.scene == scene
        else:
            assert w.frame.report["monochrome"]
            assert w.scene.post == (button == "切换到仅后期")
            assert (w.frame.report["method"] == "post") == w.scene.post
    assert len(decisions) == 3


def test_export_depth_selection(desktop, monkeypatch):
    from PySide6.QtWidgets import QAbstractButton, QComboBox

    from moonpalette.desktop import dialogs

    _, w, wait = desktop
    w.open_files([DEMO])
    wait()
    exports = []
    monkeypatch.setattr(w, "export", lambda fmt, **kw: exports.append((fmt, kw)))

    def choose(d):
        boxes = {c.accessibleName(): c for c in d.findChildren(QComboBox)}
        fmt, depth = boxes["图像格式"], boxes["导出位深"]
        assert depth.currentData() == 16
        fmt.choose("jpg")
        assert depth.currentData() == 8 and not depth.isEnabled()
        fmt.choose("png")
        assert depth.currentData() == 16 and depth.isEnabled()
        depth.choose(8)
        fmt.choose("tiff")
        assert depth.currentData() == 8
        next(b for b in d.findChildren(QAbstractButton) if b.text() == "导出…").click()

    monkeypatch.setattr(dialogs, "present", choose)
    w.export_dialog()
    assert exports == [("tiff", {"bits": 8})]
