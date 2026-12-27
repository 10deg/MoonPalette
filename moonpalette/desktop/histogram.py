"""Floating RGB histogram with level selection and cursor-centred zoom."""

import math

from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from .ui import ACCENT, MUTED, RGB, TEXT, Qt, button, icon


def plot_hist(p, area, counts, visible=(True, True, True), low=0, high=255, marker=None):
    if counts is None:
        return
    p.save()
    p.setClipRect(area)
    p.setBrush(Qt.NoBrush)
    p.setPen(G.QColor("#32a8b2c2"))
    for j in range(1, 4):
        x = area.left() + j * area.width() / 4
        y = area.top() + j * area.height() / 4
        p.drawLine(C.QPointF(x, area.top()), C.QPointF(x, area.bottom()))
        p.drawLine(C.QPointF(area.left(), y), C.QPointF(area.right(), y))

    start, stop = math.floor(low), math.ceil(high) + 1
    channels = [(c, a) for c, a, show in zip(RGB, counts, visible) if show]
    peak = max([1] + [float(a[start:stop].max()) for _, a in channels])
    dx = area.width() / (high - low)
    dy = (area.height() - 3) / peak

    def point(i, v):
        return C.QPointF(area.left() + dx * (i - low), area.bottom() - dy * float(v))

    for color, array in channels:
        path = G.QPainterPath(point(start, 0))
        for i in range(start, stop):
            path.lineTo(point(i, array[i]))
        path.lineTo(point(stop - 1, 0))
        fill = G.QColor(color)
        fill.setAlpha(70)
        p.fillPath(path, fill)
        p.setPen(G.QPen(G.QColor(color), 1))
        p.drawPath(path)
    if marker is not None:
        at = point(marker, 0)
        p.setPen(G.QPen(G.QColor("#eff5ff"), 1.2))
        p.drawLine(C.QPointF(at.x(), area.top()), at)
        p.setPen(G.QPen(G.QColor("#111820"), 1))
        for color, array in channels:
            p.setBrush(G.QColor(color))
            p.drawEllipse(point(marker, array[marker]), 3, 3)
    p.restore()


class Histogram(W.QWidget):
    DEFAULT_BOUNDS = (1, 0, 274, 147)
    modeChanged = C.Signal(str)

    def __init__(self, parent, prefs):
        super().__init__(parent)
        self.prefs = prefs
        self.bounds = prefs.get("histBounds", list(self.DEFAULT_BOUNDS))
        self.mode = prefs.get("histMode", "auto")
        self.compact = False
        self.counts = None
        self.drag = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("效果预览 RGB 直方图，忽略近黑天空")
        self.channels = []
        for letter, name, color in zip("RGB", ("红", "绿", "蓝"), RGB):
            b = button(letter, tip=name + "色通道", kind="small", check=True, fn=self.update)
            b.setStyleSheet(
                f"QToolButton#small{{color:#707d8d;padding:0}}"
                f"QToolButton#small:checked{{color:{color};border:none;background:transparent}}"
                "QToolButton#small:hover{background:#29323e}"
            )
            b.setChecked(True)
            self.channels.append(b)
        self.reset = button(
            symbol="reset", tip="复位直方图缩放和取样", fn=self.reset_view, kind="small", sz=15
        )
        self.close_btn = button(
            symbol="close",
            tip="隐藏直方图",
            fn=lambda: self.set_mode("hidden"),
            kind="small",
            sz=14,
        )
        self.controls = [*self.channels, self.reset, self.close_btn]
        for b in self.controls:
            b.setParent(self)
            b.setFixedSize(24, 25)
        self.reset_view()
        self.hide()

    def reset_view(self):
        self.zoom = 1.0
        self.low = 0.0
        self.selected = self.hover = None
        self.picking = False
        self.update()

    def reset_layout(self):
        self.bounds = list(self.DEFAULT_BOUNDS)
        self.prefs["histBounds"] = self.bounds
        for b in self.channels:
            b.setChecked(True)
        self.reset_view()
        self.set_mode("auto")

    def set_mode(self, mode):
        self.mode = mode
        self.hover = None
        if mode in ("small", "hidden"):
            self.clearFocus()
        self.prefs["histMode"] = mode
        self.place()
        self.modeChanged.emit(mode)

    def available(self):
        canvas = self.parentWidget()
        return canvas.width() - 20, canvas.center.y() - 18

    def place(self):
        canvas = self.parentWidget()
        show = canvas.before is not None and self.mode != "hidden"
        self.setVisible(show)
        if not show:
            return
        self.compact = self.mode == "small" or self.mode == "auto" and canvas.width() < 490
        x, y, w, h = self.bounds
        maxw, maxh = self.available()
        w, h = (32, 28) if self.compact else (min(max(248, w), maxw), min(max(120, h), maxh))
        self.setGeometry(round(10 + (maxw - w) * x), round(10 + (maxh - h) * y), w, h)
        for i, b in enumerate(self.controls):
            b.setVisible(not self.compact)
            b.move(w - 125 + 24 * i, 2)
        self.update()

    @property
    def high(self):
        return min(255.0, self.low + 255 / self.zoom)

    def plot(self):
        return C.QRectF(11, 32, self.width() - 22, self.height() - 59)

    def fraction(self, x):
        area = self.plot()
        return max(0, min(1, (x - area.left()) / area.width()))

    def level(self, x):
        value = round(self.low + self.fraction(x) * (self.high - self.low))
        return min(math.floor(self.high), max(math.ceil(self.low), value))

    def event(self, e):
        if e.type() == C.QEvent.ToolTip:
            if e.pos().y() < 28:
                tip = "展开直方图" if self.compact else "拖动移动 · 点击折叠 · 双击复位位置"
                W.QToolTip.showText(e.globalPos(), tip, self)
            elif e.pos().y() >= self.height() - 26:
                W.QToolTip.showText(
                    e.globalPos(),
                    "当前效果预览各通道的像素数，忽略近黑天空。左右键微调，Esc 取消取样。",
                    self,
                )
            return True
        return super().event(e)

    def paintEvent(self, e):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        p.setPen(G.QColor("#82495564"))
        p.setBrush(G.QColor(16, 19, 24, 206))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 7, 7)
        icon("hist").paint(p, 8, 6, 16, 16)
        if self.compact:
            return
        w, h = self.width(), self.height()
        p.setPen(G.QColor(TEXT))
        p.drawText(30, 19, "直方图")
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        p.setPen(G.QColor(ACCENT if self.zoom > 1 else MUTED))
        p.drawText(78, 19, f"{self.zoom:.1f}×" if self.zoom > 1 else "1×")
        marker = self.selected if self.selected is not None else self.hover
        show = [b.isChecked() for b in self.channels]
        plot_hist(p, self.plot(), self.counts, show, self.low, self.high, marker)
        if marker is None or self.counts is None:
            p.setPen(G.QColor(MUTED))
            p.drawText(16, h - 9, str(math.ceil(self.low)))
            p.drawText(C.QRect(0, h - 26, w, 24), Qt.AlignCenter, "滚轮缩放  ·  单击取样")
            p.drawText(
                C.QRect(w - 55, h - 26, 39, 24),
                Qt.AlignRight | Qt.AlignVCenter,
                str(math.floor(self.high)),
            )
        else:
            p.setPen(G.QColor(ACCENT if self.selected is not None else TEXT))
            p.drawText(16, h - 9, f"色阶 {marker}")
            for i, color in enumerate(RGB):
                p.setPen(G.QColor(color))
                p.drawText(
                    73 + i * (w - 85) // 3, h - 9, f"{'RGB'[i]} {int(self.counts[i, marker])}"
                )
        p.setPen(G.QColor("#8993a2"))
        for k in (0, 4):
            p.drawLine(4, h - 12 + k, 12 - k, h - 4)
            p.drawLine(w - 4, h - 12 + k, w - 12 + k, h - 4)

    def wheelEvent(self, e):
        e.accept()
        if self.compact:
            return
        pos = e.position()
        ratio = self.fraction(pos.x())
        anchor = self.low + ratio * (self.high - self.low)
        delta = e.pixelDelta() if not e.pixelDelta().isNull() else e.angleDelta()
        if abs(delta.y()) >= abs(delta.x()):
            steps = max(-10, min(10, delta.y() / 120))
            self.zoom = max(1.0, min(32.0, self.zoom * 1.5**steps))
            target = anchor - ratio * 255 / self.zoom
        else:
            target = self.low - delta.x() / self.plot().width() * (self.high - self.low)
        self.low = max(0.0, min(255 - 255 / self.zoom, target))
        if self.selected is not None and not self.low <= self.selected <= self.high:
            self.selected = None
        self.hover = self.level(pos.x()) if self.plot().contains(pos) else None
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.selected is not None:
            self.selected = self.hover = None
            self.clearFocus()
        elif e.key() in (Qt.Key_Left, Qt.Key_Right):
            v = self.selected if self.selected is not None else self.hover
            if v is None:
                v = round((self.low + self.high) / 2)
            self.selected = min(255, max(0, v + (1 if e.key() == Qt.Key_Right else -1)))
            self.low = max(self.selected - 255 / self.zoom, min(self.selected, self.low))
        else:
            return super().keyPressEvent(e)
        self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def edge(self, pos):
        if self.compact or pos.y() < self.height() - 16:
            return 0
        return -1 if pos.x() < 20 else (1 if pos.x() >= self.width() - 20 else 0)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        pos = e.position()
        edge = self.edge(pos)
        if edge or pos.y() < 28:
            self.drag = (e.globalPosition().toPoint(), self.geometry(), edge, False)
        elif self.plot().contains(pos):
            self.picking = True
            self.selected = self.level(pos.x())
            self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.picking:
            self.selected = self.level(pos.x())
            self.update()
            return
        if not self.drag:
            side = self.edge(pos)
            self.hover = (
                self.level(pos.x()) if not self.compact and self.plot().contains(pos) else None
            )
            self.setCursor(
                (Qt.SizeBDiagCursor if side < 0 else Qt.SizeFDiagCursor)
                if side
                else (
                    Qt.OpenHandCursor
                    if pos.y() < 28
                    else Qt.CrossCursor
                    if self.hover is not None
                    else Qt.ArrowCursor
                )
            )
            self.update()
            return
        start, r, edge, moved = self.drag
        d = e.globalPosition().toPoint() - start
        if not moved and d.manhattanLength() < 4:
            return
        self.drag = (start, r, edge, True)
        x, y, w, h = r.x(), r.y(), r.width(), r.height()
        mw, mh = self.available()
        if edge:
            right = x + w
            w = max(248, min(w + d.x() * edge, right - 10 if edge < 0 else mw - x + 10))
            if edge < 0:
                x = right - w
            h = max(120, min(h + d.y(), mh - y + 10))
        else:
            x += d.x()
            y += d.y()
        self.bounds = [
            min(1, max(0, (v - 10) / max(1, s))) for v, s in [(x, mw - w), (y, mh - h)]
        ] + ([w, h] if edge else self.bounds[2:])
        self.prefs["histBounds"] = self.bounds
        self.place()

    def mouseReleaseEvent(self, e):
        self.picking = False
        if self.drag:
            _, _, edge, moved = self.drag
            self.drag = None
            if not edge and not moved:
                self.set_mode("open" if self.compact else "small")

    def mouseDoubleClickEvent(self, e):
        self.drag = None
        if self.edge(e.position()) or e.position().y() < 28:
            self.reset_layout()
        else:
            self.reset_view()
