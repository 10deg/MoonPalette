"""One image surface for inspection, synchronized comparison and direct manipulation."""

import math

import cv2
import numpy as np
from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from .document import DIRECTIONS
from .histogram import Histogram
from .ui import ACCENT, Qt, Segment, Spin, Track, add, box, button, combo, icon, label, qimage


class Viewer(W.QWidget):
    def __init__(self, host, prefs):
        super().__init__()
        self.host = host
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(365, 270)
        self.before = self.after = None
        self.original = False
        self.peek = False
        self.view = 0
        self.zoom = 1.0
        self.frac = 0.5
        self.offset = C.QPointF()
        self.drag = None
        self.disc_ids = None
        self.disc_bar = box(kind="float", margin=4, gap=6, parent=self)
        self.disc_choice = combo({}, host.select_moon)
        self.disc_choice.setAccessibleName("选择处理的月盘")
        self.disc_choice.setMinimumWidth(148)
        self.overlay_toggle = button("显示蒙版", check=True, fn=self.update, kind="small")
        self.overlay_toggle.setChecked(True)
        add(self.disc_bar, self.disc_choice, self.overlay_toggle)
        self.welcome = box(True, parent=self, gap=9)
        self.welcome.setFixedWidth(310)
        add(
            self.welcome,
            add(
                box(),
                None,
                button("导入照片", "photos", fn=host.choose, kind="primary", sz=18),
                label("或拖放到这里", "muted"),
                None,
            ),
            3,
        )
        formats = label("RGB / 灰度  ·  TIFF  ·  PNG  ·  JPEG", "caption")
        formats.setAlignment(Qt.AlignCenter)
        add(
            self.welcome,
            formats,
            9,
            (
                button("试用示例文件", "right", fn=host.sample, kind="link", sz=14),
                0,
                Qt.AlignHCenter,
            ),
        )
        self.left = box(kind="float", margin=3, gap=1, parent=self)
        self.percent = button(
            "100%", tip="100% 适合窗口 · 点击按预览像素 1:1 查看", fn=self.actual, kind="small"
        )
        self.percent.setFixedWidth(46)
        self.enlarge = button(symbol="enlarge", tip="展开画面  F11", fn=host.focus_mode)
        add(
            self.left,
            button(symbol="minus", tip="缩小", fn=lambda: self.scale(0.8)),
            self.percent,
            button(symbol="plus", tip="放大", fn=lambda: self.scale(1.25)),
            button(symbol="fit", tip="适合窗口 · 100%", fn=self.fit),
            self.enlarge,
        )
        self.center = box(kind="float", margin=3, gap=1, parent=self)
        self.direction = button(
            symbol="compass",
            tip=DIRECTIONS["original"] + " · 定向与旋转",
            fn=self.popup_turn,
            check=True,
        )
        self.flips = []
        add(
            self.center,
            self.direction,
            button(symbol="left90", tip="逆时针旋转 90°", fn=lambda: self.rotate(-90)),
            button(symbol="right90", tip="顺时针旋转 90°", fn=lambda: self.rotate(90)),
        )
        for key, symbol, title in [
            ("flip_x", "flipX", "左右镜像"),
            ("flip_y", "flipY", "上下镜像"),
        ]:
            b = button(
                symbol=symbol,
                tip=title,
                fn=lambda k=key: host.change(**{k: not getattr(host.scene.cfg, k)}),
                check=True,
            )
            self.flips.append(b)
            add(self.center, b)
        self.right = box(kind="float", margin=3, gap=2, parent=self)
        self.single = button(
            symbol="picture",
            tip="原图 / 效果 · 按住空格查看原图",
            fn=self.toggle_single,
            check=True,
        )
        self.compare = button(symbol="split", tip="滑动对比", fn=self.toggle_compare, check=True)
        add(self.right, self.single, self.compare)
        self.hist = Histogram(self, prefs)
        self.turn = box(True, "float", 9, 6, self)
        self.turn.setFixedWidth(354)
        self.directions = Segment(
            DIRECTIONS,
            self.auto,
            dict(
                original="compass",
                north="north",
                south="south",
                zenith="zenith",
                celestial="celestial",
            ),
            True,
        )
        for i, choice in enumerate(self.directions.items.values()):
            self.directions.layout().setStretch(i, max(4, len(choice.text()) + 1))
        self.rotation = Track(-3600, 3600)
        self.rotation.setAccessibleName("旋转角度")
        self.rotation.valueChanged.connect(lambda v: self.set_angle(v / 10))
        self.angle = Spin(-360, 360, 3, 0.1, 70)
        self.angle.valueChanged.connect(self.set_angle)
        self.angle.setAccessibleName("旋转数值")
        add(
            self.turn,
            self.directions,
            add(
                box(),
                label("旋转", "muted"),
                (self.rotation, 1),
                self.angle,
                label("°", "muted"),
                button(
                    symbol="reset",
                    tip="复位方向与镜像",
                    fn=lambda: host.change(
                        orientation="original", rotation=0, flip_x=False, flip_y=False
                    ),
                    sz=15,
                ),
            ),
        )
        self.turn.hide()
        self.message = label("", "msg")
        self.message.setParent(self)
        self.message.hide()
        self.timeout = C.QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.message.hide)
        self.update_buttons()
        self.arrange()

    def say(self, text, error=False, duration=3600):
        self.timeout.stop()
        self.message.setObjectName("error" if error else "msg")
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)
        self.message.setToolTip(text)
        self.message.setVisible(bool(text))
        self.message.raise_()
        self.arrange()
        if duration:
            self.timeout.start(duration)

    def popup_turn(self):
        self.turn.setVisible(self.turn.isHidden())
        self.turn.raise_()
        self.arrange()

    def auto(self, mode):
        if mode in ("zenith", "celestial") and any(not p.when for p in self.host.scene.photos):
            self.host.observations(mode)
            self.sync()
            return
        self.host.change(orientation=mode, rotation=0)

    def rotate(self, delta):
        angle = self.host.scene.cfg.rotation + delta
        self.set_angle(math.fmod(angle, 360))

    def set_angle(self, degree):
        self.host.change(orientation="original", rotation=degree)

    def sync(self):
        scene = self.host.scene
        cfg = scene.cfg
        self.direction.setIcon(
            icon(
                "rotate"
                if scene.post
                else ("compass" if cfg.orientation == "original" else cfg.orientation),
                ACCENT,
            )
        )
        self.direction.setToolTip(DIRECTIONS[cfg.orientation] + " · 定向与旋转")
        self.direction.setAccessibleName(self.direction.toolTip())
        self.directions.setVisible(not scene.post)
        self.directions.select(cfg.orientation)
        with C.QSignalBlocker(self.rotation):
            self.rotation.setValue(round(cfg.rotation * 10))
        self.angle.set(cfg.rotation)
        for b, v in zip(self.flips, (cfg.flip_x, cfg.flip_y)):
            b.setChecked(v)
        self.arrange()

    def set_frame(self, f, fit=False):
        self.before, self.after = qimage(f.before), qimage(f.after)
        self.set_discs(f)
        self.hist.counts = f.counts
        self.sync()
        if fit:
            self.fit()
        self.update()

    def set_discs(self, frame):
        ids = frame.labels
        self.disc_ids = ids
        self.markers = {}
        self.disc_overlay = None
        if ids is None:
            return
        count = frame.report["detected_moons"]
        selected = frame.report["settings"]["moon_index"]
        self.adjusted = {edit["moon_index"] for edit in frame.report["settings"]["moon_edits"]}
        self.disc_choice.clear()
        self.disc_choice.addItem(f"统一处理 · 全部 {count} 个", 0)
        for number in range(1, count + 1):
            mark = " ✓" if number in self.adjusted else ""
            self.disc_choice.addItem(f"逐个处理 · 月盘 {number}{mark}", number)
        self.disc_choice.choose(selected)
        self.overlay_toggle.setVisible(bool(selected))
        if not selected:
            return
        if self.host.fit_next:
            self.overlay_toggle.setChecked(True)
        h, w = ids.shape
        overlay = G.QImage(ids.data, w, h, ids.strides[0], G.QImage.Format_Indexed8)
        colors = [0]
        for n in range(1, count + 1):
            region = (ids == n).astype(np.uint8)
            moment = cv2.moments(region)
            if moment["m00"]:
                self.markers[n] = C.QPointF(moment["m10"], moment["m01"]) / moment["m00"]
            # Leave previously developed discs untinted for comparison.
            colors.append(
                0
                if n in self.adjusted
                else G.QColor("#493be4d8" if selected == n else "#365f8cff").rgba()
            )
        overlay.setColorTable(colors)
        self.disc_overlay = overlay.copy()

    def arrange(self):
        w, h = self.width(), self.height()
        empty = self.before is None
        self.disc_bar.setVisible(not empty and self.disc_ids is not None)
        self.disc_bar.adjustSize()
        self.disc_bar.move((w - self.disc_bar.width()) // 2, 10)
        self.welcome.setVisible(empty)
        self.welcome.adjustSize()
        self.welcome.move(
            (w - self.welcome.width()) // 2, max(12, (h - self.welcome.height()) // 2)
        )
        compact = w < 530
        for group in [self.left, self.center, self.right]:
            group.setVisible(not empty)
            group.adjustSize()
        y = h - max(self.left.height(), self.right.height(), self.center.height()) - 9
        self.left.move(9, y)
        self.right.move(w - 9 - self.right.width(), y)
        if compact:
            y -= self.center.height() + 5
        self.center.move((w - self.center.width()) // 2, y)
        self.turn.adjustSize()
        self.turn.move((w - self.turn.width()) // 2, self.center.y() - self.turn.height() - 5)
        self.direction.setChecked(
            not self.turn.isHidden() or self.host.scene.cfg.orientation != "original"
        )
        self.hist.place()
        self.message.setMaximumWidth(max(100, w - 24))
        self.message.adjustSize()
        self.message.move((w - self.message.width()) // 2, 13 if self.disc_bar.isHidden() else 54)
        self.update()

    def resizeEvent(self, e):
        self.arrange()

    def toggle_single(self):
        if not self.view:
            self.original = not self.original
        self.view = 0
        self.update_buttons()

    def toggle_compare(self):
        self.view = (self.view + 1) % 4
        self.update_buttons()

    def update_buttons(self):
        self.single.setChecked(not self.view)
        self.single.setIcon(icon("picture", TEXT_COLOR if self.original else "#88e0bf"))
        self.single.setToolTip("查看效果" if self.original else "查看原图 · 按住空格临时对照")
        self.compare.setChecked(bool(self.view))
        self.compare.setIcon(icon(("split", "split", "compare", "stacked")[self.view]))
        self.compare.setToolTip(
            ("滑动对比", "切换到左右对比", "切换到上下对比", "退出对比")[self.view]
        )
        self.update()

    def fit(self):
        self.zoom = 1.0
        self.offset = C.QPointF()
        self.update()

    def actual(self):
        if self.before is not None:
            self.zoom = 1 / self.base_scale()
            self.offset = C.QPointF()
            self.update()

    def image_area(self):
        # All panes, including split handles and pointer anchors, share this space.
        bottom = self.center.y() if self.turn.isHidden() else self.turn.y()
        return C.QRectF(0, 0, self.width(), max(24, bottom))

    def panes(self):
        r = self.image_area()
        if self.view == 2:
            return [C.QRectF(i * r.width() / 2, 0, r.width() / 2, r.height()) for i in range(2)]
        if self.view == 3:
            return [C.QRectF(0, i * r.height() / 2, r.width(), r.height() / 2) for i in range(2)]
        return [r]

    def base_scale(self):
        pane = self.panes()[0]
        return min(
            (pane.width() - 12) / self.before.width(), (pane.height() - 12) / self.before.height()
        )

    def scale(self, k, pos=None):
        value = max(0.15, min(35.0, self.zoom * k))
        if pos is None:
            delta = C.QPointF()
        else:
            pane = next(r for r in self.panes() if r.contains(pos))
            delta = (pos - pane.center()) / (self.zoom * self.base_scale())
        self.offset += delta * (1 - self.zoom / value)
        self.zoom = value
        self.update()

    def wheelEvent(self, e):
        if self.before is not None and self.image_area().contains(e.position()):
            self.scale(1.12 ** (e.angleDelta().y() / 120), e.position())
        e.accept()

    def mouseDoubleClickEvent(self, e):
        if not self.image_area().contains(e.position()):
            return
        if self.zoom == 1:
            self.actual()
        else:
            self.fit()

    def mousePressEvent(self, e):
        self.turn.hide()
        self.arrange()
        if self.before is None or not self.image_area().contains(e.position()):
            return
        self.drag = (
            e.position(),
            self.offset,
            self.view == 1 and abs(e.position().x() - self.width() * self.frac) < 14,
        )

    def mouseMoveEvent(self, e):
        split = (
            self.view == 1
            and self.image_area().contains(e.position())
            and abs(e.position().x() - self.width() * self.frac) < 14
        )
        self.setCursor(
            Qt.SplitHCursor if split else (Qt.ClosedHandCursor if self.drag else Qt.OpenHandCursor)
        )
        if not self.drag:
            return
        start, offset, moving = self.drag
        if moving:
            self.frac = max(0.025, min(0.975, e.position().x() / self.width()))
        else:
            self.offset = offset - (e.position() - start) / (self.zoom * self.base_scale())
        self.update()

    def mouseReleaseEvent(self, e):
        drag = self.drag
        self.drag = None
        if not drag or drag[2] or e.button() != Qt.LeftButton or not self.show_discs():
            return
        pos = e.position()
        if (pos - drag[0]).manhattanLength() > 4:
            return
        for pane in self.panes():
            if not pane.contains(pos):
                continue
            scale = self.zoom * self.base_scale()
            point = (pos - pane.center()) / scale + self.offset
            point += C.QPointF(self.before.width() / 2, self.before.height() / 2)
            for n, center in self.markers.items():
                if C.QLineF(point, center).length() * scale <= 15:
                    return self.host.select_moon(n)
            x, y = math.floor(point.x()), math.floor(point.y())
            if 0 <= x < self.before.width() and 0 <= y < self.before.height():
                n = int(self.disc_ids[y, x])
                if n:
                    self.host.select_moon(n)

    def show_discs(self):
        return (
            self.disc_ids is not None
            and self.disc_overlay is not None
            and self.overlay_toggle.isChecked()
            and not self.peek
        )

    def paintEvent(self, e):
        p = G.QPainter(self)
        p.fillRect(self.rect(), G.QColor("#0c0e11" if self.before is None else "#000000"))
        if self.before is None:
            return
        scale = self.zoom * self.base_scale()
        self.percent.setText(f"{round(self.zoom * 100)}%")
        p.setRenderHint(G.QPainter.SmoothPixmapTransform, scale < 2)

        def paint(pic, pane, clip):
            p.save()
            p.setClipRect(clip)
            size = C.QSizeF(pic.size()) * scale
            r = C.QRectF(C.QPointF(), size)
            r.moveCenter(pane.center() - self.offset * scale)
            p.drawImage(r, pic)
            if self.show_discs():
                p.drawImage(r, self.disc_overlay)
                p.setRenderHint(G.QPainter.Antialiasing)
                font = p.font()
                font.setBold(True)
                font.setPixelSize(14)
                p.setFont(font)
                for n, center in self.markers.items():
                    pos = r.topLeft() + center * scale
                    selected = n == self.disc_choice.currentData()
                    p.setBrush(G.QColor("#55e5d1" if selected else "#1d2c42"))
                    p.setPen(G.QPen(G.QColor("#55e5d1" if n in self.adjusted else "#ecfaff"), 1.5))
                    p.drawEllipse(pos, 14, 14)
                    p.setPen(G.QColor("#0d272a" if selected else "#ffffff"))
                    p.drawText(C.QRectF(pos.x() - 15, pos.y() - 15, 30, 30), Qt.AlignCenter, str(n))
            p.restore()

        panes = self.panes()
        w = self.width()
        h = int(self.image_area().height())
        r = panes[0]
        img = self.before if self.original or self.peek else self.after
        if self.view == 0:
            paint(img, r, r)
        elif self.view == 1:
            edge = w * self.frac
            paint(self.before, r, C.QRectF(0, 0, edge, h))
            paint(self.after, r, C.QRectF(edge, 0, w - edge, h))
            p.setRenderHint(G.QPainter.Antialiasing)
            p.setPen(G.QPen(G.QColor("#dbe3ee"), 1.4))
            p.drawLine(C.QPointF(edge, 0), C.QPointF(edge, h))
            p.setBrush(G.QColor("#ecf1f8"))
            p.drawEllipse(C.QPointF(edge, h / 2), 13, 13)
            icon("arrows", "#1c2938").paint(p, round(edge) - 9, h // 2 - 9, 18, 18)
        else:
            for img, pane, name in zip((self.before, self.after), panes, ("原图", "效果")):
                paint(img, pane, pane)
                p.setPen(G.QColor("#c9d4e4"))
                p.drawText(pane.adjusted(14, 12, 0, 0), Qt.AlignLeft | Qt.AlignTop, name)
            p.setPen(G.QColor("#4b535f"))
            if self.view == 2:
                p.drawLine(w // 2, 0, w // 2, h)
            else:
                p.drawLine(0, h // 2, w, h // 2)


TEXT_COLOR = "#c7cbd0"
