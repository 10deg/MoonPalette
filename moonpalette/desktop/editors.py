"""Direct manipulation of levels, per-channel curves and colour wheels."""

import math

import numpy as np
from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from ..grading import curve, regional_curve
from .histogram import plot_hist
from .ui import ACCENT, RGB, Adjust, Qt, Segment, Spin, Track, add, box, button, label


class Levels(W.QWidget):
    def __init__(self, change):
        super().__init__()
        self.values = (0, 1, 255)
        self.fn = change
        self.setFixedHeight(23)
        self.target = None
        self.setCursor(Qt.SizeHorCursor)
        self.setToolTip("输入黑点 · 中间调 · 输入白点，双击复位")

    def points(self):
        lo, g, hi = self.values
        x = lo + (hi - lo) * (0.5**g)
        return [6 + (self.width() - 12) * v / 255 for v in (lo, x, hi)]

    def edit(self, i, v):
        lo, g, hi = self.values
        if i == 0:
            lo = max(0, min(hi - 1, round(v)))
        elif i == 2:
            hi = min(255, max(lo + 1, round(v)))
        else:
            g = min(3, max(0.1, round(v, 2)))
        self.fn((lo, g, hi))

    def mousePressEvent(self, e):
        self.target = min(range(3), key=lambda i: abs(self.points()[i] - e.position().x()))
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if self.target is None:
            return
        x = (e.position().x() - 6) * 255 / (self.width() - 12)
        lo, _, hi = self.values
        self.edit(
            self.target, math.log(max(0.001, (x - lo) / (hi - lo)), 0.5) if self.target == 1 else x
        )

    def mouseReleaseEvent(self, e):
        self.target = None

    def mouseDoubleClickEvent(self, e):
        self.target = None
        self.fn((0, 1, 255))

    def paintEvent(self, e):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        grad = G.QLinearGradient(6, 0, self.width() - 6, 0)
        grad.setColorAt(0, G.QColor("black"))
        grad.setColorAt(1, G.QColor("white"))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(C.QRectF(5, 2, self.width() - 10, 7), 2, 2)
        for x, c in zip(self.points(), ("#050609", "#787e89", "#ffffff")):
            p.setPen(G.QColor("#a3abb6"))
            p.setBrush(G.QColor(c))
            p.drawPolygon(
                G.QPolygonF(
                    [
                        C.QPointF(x + dx, y)
                        for dx, y in ((0, 10), (4, 15), (4, 20), (-4, 20), (-4, 15))
                    ]
                )
            )


class ToneCurve(W.QWidget):
    def __init__(self, change):
        super().__init__()
        self.setMinimumHeight(166)
        self.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
        self.setToolTip("单击添加，拖动调整，双击或按 Delete 删除中间点")
        self.setFocusPolicy(Qt.StrongFocus)
        self.fn = change
        self.points = ((0, 0), (255, 255))
        self.index = 0
        self.down = False
        self.channel = 0
        self.counts = None

    def position(self, x, y):
        return C.QPointF(
            9 + x / 255 * (self.width() - 18), self.height() - 9 - y / 255 * (self.height() - 18)
        )

    def read(self, pos):
        return tuple(
            min(255, max(0, round(v * 255)))
            for v in (
                (pos.x() - 9) / (self.width() - 18),
                (self.height() - pos.y() - 9) / (self.height() - 18),
            )
        )

    def near(self, pos):
        return next(
            (
                i
                for i, pt in enumerate(self.points)
                if (self.position(*pt) - pos).manhattanLength() <= 12
            ),
            None,
        )

    def move_point(self, x, y):
        pts = list(self.points)
        i = self.index
        x = (
            pts[i][0]
            if i in (0, len(pts) - 1)
            else min(pts[i + 1][0] - 1, max(pts[i - 1][0] + 1, x))
        )
        pts[i] = (int(x), int(max(0, min(255, y))))
        self.fn(tuple(pts))

    def remove_point(self):
        if 0 < self.index < len(self.points) - 1:
            pts = list(self.points)
            pts.pop(self.index)
            self.index -= 1
            self.fn(tuple(pts))

    def keyPressEvent(self, e):
        if self.channel < 0:
            return
        if e.key() in (Qt.Key_Backspace, Qt.Key_Delete):
            self.remove_point()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if self.channel < 0:
            return
        hit = self.near(e.position())
        if hit is None:
            x, y = self.read(e.position())
            if len(self.points) >= 16 or any(x == p[0] for p in self.points):
                return
            pts = sorted([*self.points, (x, y)])
            self.index = pts.index((x, y))
            self.fn(tuple(pts))
        else:
            self.index = hit
            self.fn(self.points)
        self.down = True
        self.update()

    def mouseMoveEvent(self, e):
        if self.down:
            self.move_point(*self.read(e.position()))

    def mouseReleaseEvent(self, e):
        self.down = False

    def mouseDoubleClickEvent(self, e):
        self.down = False
        hit = self.near(e.position())
        if hit is not None and self.channel >= 0:
            self.index = hit
            self.remove_point()

    def paintEvent(self, e):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        p.fillRect(self.rect(), G.QColor("#0d1015"))
        a = C.QRectF(9, 9, self.width() - 18, self.height() - 18)
        p.setOpacity(0.4)
        plot_hist(p, a, self.counts)
        p.setOpacity(1)
        p.setPen(G.QPen(G.QColor("#4a5461"), 1, Qt.DashLine))
        p.drawLine(a.bottomLeft(), a.topRight())
        color = G.QColor((ACCENT, *RGB)[max(0, self.channel)])
        values = np.linspace(0, 1, 201)
        line = G.QPainterPath()
        for x, y in zip(values, curve(values, self.points)):
            point = self.position(x * 255, y * 255)
            if x == 0:
                line.moveTo(point)
            else:
                line.lineTo(point)
        p.setPen(G.QPen(color, 1.8))
        p.drawPath(line)
        if self.channel >= 0:
            for i, pt in enumerate(self.points):
                p.setBrush(color if self.index == i else G.QColor("#15181c"))
                p.drawEllipse(self.position(*pt), 4, 4)


class Curves(W.QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        layout = W.QVBoxLayout(self)
        layout.setSpacing(7)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = Segment({-1: "区域", 0: "明度", 1: "R", 2: "G", 3: "B"}, self.pick)
        self.plot = ToneCurve(self.apply)
        self.xy = [Spin(0, 255), Spin(0, 255)]
        for spin in self.xy:
            spin.valueChanged.connect(lambda _: self.plot.move_point(*[x.value() for x in self.xy]))
        self.values = add(
            box(), label("输入", "muted"), self.xy[0], None, label("输出", "muted"), self.xy[1]
        )
        self.regions = box(True)
        self.rows = []
        for i, k in enumerate(("高光", "亮部", "暗部", "阴影")):
            adj = Adjust(k, -100, 100, lambda v, j=i: host.array("regions", j, v))
            self.rows.append(adj)
            add(self.regions, adj)
        add(self, self.tabs, self.plot, self.values, self.regions)

    def pick(self, k):
        self.plot.index = 0
        self.sync()

    def apply(self, pts):
        self.host.array("curves", self.tabs.key, pts)
        self.sync()

    def sync(self):
        g = self.host.scene.cfg.grade
        k = self.tabs.key
        self.plot.channel = k
        self.plot.points = regional_curve(g.regions) if k < 0 else g.curves[k]
        self.plot.index = min(self.plot.index, len(self.plot.points) - 1)
        self.plot.setCursor(Qt.ArrowCursor if k < 0 else Qt.CrossCursor)
        self.plot.update()
        self.regions.setVisible(k < 0)
        self.values.setVisible(k >= 0)
        for w, v in zip(self.rows, g.regions):
            w.set(v)
        for w, v in zip(self.xy, self.plot.points[self.plot.index]):
            w.set(v)
        self.xy[0].setEnabled(0 < self.plot.index < len(self.plot.points) - 1)


class Wheel(W.QWidget):
    def __init__(self, host, index, fn):
        super().__init__()
        self.host = host
        self.index = index
        self.fn = fn
        self.drag = None
        self.setCursor(Qt.CrossCursor)
        self.setToolTip("拖动圆心调整色相与饱和度，外环只改色相。按住 Shift 锁定色相，双击复位。")
        self.setFixedSize(114, 114)

    def polar(self, pos):
        x, y = pos.x() - self.width() / 2, self.height() / 2 - pos.y()
        return math.degrees(math.atan2(y, x)) % 360, math.hypot(x, y) / (self.width() / 2 - 8)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.fn(self.index)
        self.drag = self.polar(e.position())[1] >= 1
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if self.drag is None:
            return
        h, r = self.polar(e.position())
        old, s, v = self.host.scene.cfg.grade.wheels[self.index]
        if e.modifiers() & Qt.ShiftModifier:
            h = old
        if not self.drag and not (e.modifiers() & Qt.ControlModifier):
            s = min(100, round(r * 100))
        self.host.array("wheels", self.index, (round(h) % 360, s, v))

    def mouseReleaseEvent(self, e):
        self.drag = None

    def mouseDoubleClickEvent(self, e):
        self.drag = None
        self.host.array("wheels", self.index, (0, 0, 0))

    def paintEvent(self, e):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        center = C.QPointF(self.width() / 2, self.height() / 2)
        r = self.width() / 2 - 8
        hue, s, lum = self.host.scene.cfg.grade.wheels[self.index]
        p.setPen(G.QColor("#424852"))
        p.setBrush(G.QColor("#0b0e11"))
        p.drawEllipse(center, r + 5, r + 5)
        hueGrad = G.QConicalGradient(center, 0)
        for i in range(13):
            hueGrad.setColorAt(i / 12, G.QColor.fromHsv(i * 30 % 360, 190, 228))
        p.setPen(Qt.NoPen)
        p.setBrush(hueGrad)
        p.drawEllipse(center, r, r)
        grad = G.QRadialGradient(center, r)
        grad.setColorAt(0, G.QColor("#acb0b4"))
        grad.setColorAt(1, G.QColor(170, 170, 170, 0))
        p.setBrush(grad)
        p.drawEllipse(center, r, r)
        v = C.QPointF(math.cos(math.radians(hue)), -math.sin(math.radians(hue)))
        if s > 0:
            p.setPen(G.QPen(G.QColor("#70556376"), 1))
            p.drawLine(center, center + v * r)
            p.setBrush(G.QColor("white"))
            p.drawEllipse(center + v * (r + 4), 2.6, 2.6)
        p.setPen(G.QPen(G.QColor("black"), 3))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(center + v * (s * r / 100), 4.4, 4.4)
        p.setPen(G.QPen(G.QColor("#f9fbff"), 1.6))
        p.drawEllipse(center + v * (s * r / 100), 4.4, 4.4)


class WheelGroup(W.QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.active = 1
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self.switch = Segment({-1: "三色轮", 0: "阴影", 1: "中间调", 2: "高光"}, self.select)
        self.grid = W.QGridLayout()
        self.grid.setSpacing(4)
        self.sets = []
        add(self, self.switch)
        layout.addLayout(self.grid)
        for i, name in enumerate(("阴影", "中间调", "高光")):
            col = box(True, gap=0)
            wheel = Wheel(host, i, self.focus)
            title = button(
                name, tip="单独调整" + name, fn=lambda j=i: self.switch.activate(j), kind="small"
            )
            track = Track(-100, 100)
            track.setAccessibleName(name + "明度")
            track.valueChanged.connect(lambda v, j=i: host.matrix("wheels", j, 2, v))
            add(col, title, (wheel, 0, Qt.AlignHCenter), track)
            self.sets.append((col, wheel, track, title))
            self.grid.addWidget(
                col, 0 if i == 1 else 1, 0 if i < 2 else 1, 1, 2 if i == 1 else 1, Qt.AlignHCenter
            )
        spectrum = ["#ff5858", "#ffe450", "#53ea66", "#4fe6e8", "#7666ed", "#f162ce", "#ff5858"]
        self.rows = [
            Adjust(k, lo, hi, lambda v, j=i: host.matrix("wheels", self.active, j, v), colors=col)
            for i, (k, lo, hi, col) in enumerate(
                [("色相", 0, 360, spectrum), ("饱和度", 0, 100, None), ("明度", -100, 100, None)]
            )
        ]
        self.info = button("", fn=lambda: self.switch.activate(self.active), kind="small")
        self.info.setMinimumWidth(200)
        self.blend = Adjust("混合", 0, 100, lambda v: host.grade(blending=v), 50)
        self.pivot = Adjust("平衡", -100, 100, lambda v: host.grade(pivot=v))
        add(self, self.info, *self.rows, self.blend, self.pivot)
        self.select(-1)

    def focus(self, k):
        self.active = k
        self.sync()

    def select(self, k):
        if k != -1:
            self.active = k
        for i, (col, w, tr, b) in enumerate(self.sets):
            col.setVisible(k in (-1, i))
            tr.setVisible(k < 0)
            b.setVisible(k < 0)
            size = 112 if k < 0 else 210
            w.setFixedSize(size, size)
            col.setFixedWidth(size + 4)
        self.info.setVisible(k < 0)
        for row in self.rows:
            row.setVisible(k >= 0)
        self.sync()

    def sync(self):
        g = self.host.scene.cfg.grade
        for (_, w, tr, _), (_, _, v) in zip(self.sets, g.wheels):
            w.update()
            with C.QSignalBlocker(tr):
                tr.setValue(round(v))
        hue, sat, light = g.wheels[self.active]
        self.info.setText(
            f"{('阴影', '中间调', '高光')[self.active]}      H {hue:g}°    S {sat:g}    L {light:g}    ›"
        )
        for w, v in zip(self.rows, g.wheels[self.active]):
            w.set(v)
        self.blend.set(g.blending)
        self.pivot.set(g.pivot)
