"""Small, high-DPI controls shared by the desktop workspace and its dialogs."""

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W
from PySide6.QtSvg import QSvgRenderer

Qt = C.Qt
HERE = Path(__file__).parent
SYMBOLS = json.loads((HERE / "symbols.json").read_text("utf8"))
ACCENT = "#9ec6ff"
MUTED = "#a2adbd"
TEXT = "#e1e6ee"
RGB = ("#ff827e", "#69dab0", "#7bb6ff")
LOGO_BG = "#0A0D14"
CSS = """
QWidget { color: #e1e6ee; font-size:13px; outline:0; }
QMainWindow, QDialog, QMenu, QWidget#pane, QWidget#floating {background:#17191d}
QFrame#sheet, QFrame#segment, QFrame#tile {background:#0e1014;border:1px solid #343943;border-radius:6px}
QFrame#float {background:#f2171a1f;border:1px solid #363b43;border-radius:7px}
QFrame#bar {background:#191c20;border-bottom:1px solid #30343b}
QFrame#panel {background:#15171b;border-bottom:1px solid #30333b}
QFrame#head {background:#1b1e23}
QFrame#rail {background:#13161a;border-top:1px solid #333842}
QFrame#sep {background:#383c44}
QLabel#muted {color:#9ba6b7;font-size:12px}
QLabel#blue {color:#a7cdff;font-size:12px}
QLabel#title {font-size:14px;font-weight:600}
QLabel#caption {font-size:11px;color:#aab5c5}
QLabel#error {background:#29222a;color:#ffc2ac;padding:7px 12px;border:1px solid #654839;border-radius:5px}
QLabel#msg {background:#212833;color:#cadffb;padding:7px 12px;border:1px solid #3c526d;border-radius:5px}
QToolButton, QPushButton {border:none; padding:4px 7px;background:transparent;border-radius:4px}
QToolButton {text-align:center}
QToolButton#heading {text-align:left;font-weight:600;padding:3px 4px}
QToolButton#link, QPushButton#link {color:#a6cafe;font-size:12px}
QToolButton#small {font-size:12px;padding:2px 3px;color:#c1cad6}
QToolButton#tile {background:#101216;border:1px solid #333941;border-radius:6px;padding:3px}
QToolButton#photoCard {background:#1b1f25;border:1px solid #363c45;border-radius:6px;padding:0}
QToolButton#photoCard:hover {background:#282f39;border-color:#647892}
QToolButton#photoCard:checked {background:#223955;border:1px solid #8cbbf8}
QToolButton#photoCard:focus {border-color:#c5deff}
QLabel#filmImage {background:#000;border-top-left-radius:5px;border-top-right-radius:5px}
QLabel#filmName {font-size:12px;padding-left:6px}
QToolButton#photoCard QToolButton {padding:0;border-radius:4px}
QToolButton#photoCard QToolButton#flag, QToolButton#photoCard QToolButton#remove {background:#a113171d}
QToolButton#photoCard QToolButton:hover, QToolButton#photoCard QToolButton:focus {background:#374a62}
QToolButton#photoCard QToolButton#flag:checked {background:#284974;border:1px solid #92bdff}
QToolButton#photoCard QToolButton#flag:hover {background:#365b88}
QToolButton#photoCard QToolButton#remove:hover {background:#8b3941}
QToolButton#effect {background:#111419;border:1px solid #343943;border-radius:6px;padding:0}
QToolButton#effect:hover {background:#222830;border-color:#63738b}
QToolButton#effect[editing="true"] {background:#1e2733;border-color:#a1c9ff}
QToolButton#effect[lit="true"] {background:#234263;border-color:#517eac}
QToolButton#effect[lit="true"]:hover {background:#2c5078}
QToolButton#effect[lit="true"][editing="true"], QToolButton#effect:focus {border-color:#a1c9ff}
QLabel#effectValue {font-size:13px;color:#c0cada}
QToolButton:hover,QPushButton:hover, QToolButton#tile:hover {background:#2a3039;color:#edf4ff}
QToolButton:pressed, QPushButton:pressed {background:#303e54}
QToolButton:checked, QPushButton:checked, QToolButton#tile:checked, QToolButton#small:checked {color:#c7e0ff;background:#213650;border:1px solid #4d719a}
QToolButton:disabled,QPushButton:disabled,QLabel:disabled{color:#676e7a}
QToolButton#primary,QPushButton#primary {background:#9ec6ff;color:#101f33;font-weight:bold;padding:5px 13px}
QToolButton#primary:hover,QPushButton#primary:hover {background:#b4d4ff}
QToolButton#primary:disabled,QPushButton#primary:disabled {background:#37475c;color:#91a5bd}
QLineEdit,QComboBox,QAbstractSpinBox,QPlainTextEdit {border:1px solid #393e47;border-radius:5px;padding:4px 6px;background:#0e1014;selection-background-color:#396299}
QAbstractSpinBox {font-size:12px;color:#b8d7ff;padding:2px 4px}
QAbstractSpinBox:focus,QComboBox:focus,QLineEdit:focus,QPlainTextEdit:focus {border:1px solid #80b4fd}
QComboBox::drop-down {border:none;width:20px}
QComboBox QAbstractItemView {background:#21252c;selection-background-color:#314a67;outline:0}
QMenu {padding:5px;border:1px solid #393e47}
QMenu::item {padding:7px 24px 7px 14px;border-radius:3px}
QMenu::item:selected {background:#2c4360}
QMenu::separator {height:1px;background:#363b44;margin:4px}
QScrollArea {border:none;background:transparent}
QScrollBar:vertical {width:8px;background:transparent;margin:0px}
QScrollBar:horizontal {height:8px;background:transparent;margin:0px}
QScrollBar::handle {background:#424954;border-radius:3px;min-height:28px;min-width:28px}
QScrollBar::handle:hover {background:#606d7d}
QScrollBar::add-line, QScrollBar::sub-line {height:0;width:0}
QScrollBar::add-page,QScrollBar::sub-page{background:none}
QSplitter::handle {background:#30343b}
QSplitter::handle:hover {background:#709ed9}
QToolTip {color:#e2ebfb;background:#22262e;border:1px solid #434c5e;padding:4px}
QCheckBox {spacing:7px}
QGroupBox {padding-top:16px;border:1px solid #313741;border-radius:6px}
"""


def theme(app):
    app.setStyle("Fusion")
    font = G.QFont(
        "Microsoft YaHei UI"
        if C.QOperatingSystemVersion.currentType() == C.QOperatingSystemVersion.Windows
        else "PingFang SC"
    )
    font.setPixelSize(13)
    app.setFont(font)
    pal = app.palette()
    for role, color in [
        (G.QPalette.Window, "#17191d"),
        (G.QPalette.WindowText, TEXT),
        (G.QPalette.Text, TEXT),
        (G.QPalette.ButtonText, TEXT),
        (G.QPalette.Button, "#20242a"),
        (G.QPalette.Base, "#111318"),
        (G.QPalette.Highlight, "#35567a"),
        (G.QPalette.HighlightedText, "#ffffff"),
        (G.QPalette.PlaceholderText, "#737d8d"),
    ]:
        pal.setColor(role, G.QColor(color))
    app.setPalette(pal)
    app.setStyleSheet(CSS)
    app.setWindowIcon(icon("logo"))


def app_icon():
    """Keep the original transparent artwork on a rounded tile at every UI scale."""
    art = G.QPixmap(str(HERE / "logo.png"))
    result = G.QIcon()
    for size in (16, 24, 29, 32, 48, 58, 64, 128, 256, 512, 1024):
        tile = G.QPixmap(size, size)
        tile.fill(Qt.transparent)
        p = G.QPainter(tile)
        p.setRenderHint(G.QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(G.QColor(LOGO_BG))
        p.drawRoundedRect(C.QRectF(0, 0, size, size), size * 0.225, size * 0.225)
        extent = size - 2 * max(1, round(size * 0.065))
        p.drawPixmap(
            (size - extent) // 2,
            (size - extent) // 2,
            art.scaled(extent, extent, Qt.KeepAspectRatio, Qt.SmoothTransformation),
        )
        p.end()
        result.addPixmap(tile)
    return result


def qimage(a):
    a = np.ascontiguousarray(a, dtype=np.uint8)
    return G.QImage(a.data, a.shape[1], a.shape[0], a.strides[0], G.QImage.Format_RGB888).copy()


def thumbnail(a, w, h):
    return G.QPixmap.fromImage(qimage(a)).scaled(w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation)


@lru_cache(maxsize=256)
def icon(key, color=TEXT):
    if key == "logo":
        return app_icon()
    data = SYMBOLS[key].replace("currentColor", color)
    src = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{data}</svg>'
    pix = G.QPixmap(64, 64)
    pix.fill(Qt.transparent)
    paint = G.QPainter(pix)
    QSvgRenderer(src.encode()).render(paint)
    paint.end()
    return G.QIcon(pix)


def box(vertical=False, kind="", margin=0, gap=5, parent=None):
    f = W.QFrame(parent)
    f.setObjectName(kind)
    layout = (W.QVBoxLayout if vertical else W.QHBoxLayout)(f)
    if isinstance(margin, int):
        margin = (margin,) * 4
    layout.setContentsMargins(*margin)
    layout.setSpacing(gap)
    return f


def add(parent, *children):
    layout = parent.layout()
    for w in children:
        if w is None:
            layout.addStretch()
        elif isinstance(w, int):
            layout.addSpacing(w)
        elif isinstance(w, tuple):
            layout.addWidget(*w)
        else:
            layout.addWidget(w)
    return parent


def toolbar(*items, margin, gap):
    bar = add(box(kind="bar", margin=margin, gap=gap), *items)
    bar.setFixedHeight(43)
    for item in items:
        if isinstance(item, (W.QToolButton, W.QComboBox, Segment)):
            item.setFixedHeight(32)
    return bar


def label(text="", kind="", tip=""):
    w = W.QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(kind)
    if tip:
        w.setToolTip(tip)
    return w


def button(text="", symbol="", tip="", fn=None, kind="", check=False, sz=17):
    w = W.QToolButton()
    w.setObjectName(kind)
    w.setCheckable(check)
    w.setText(text)
    if symbol:
        w.setIcon(icon(symbol, "#112337" if kind == "primary" else TEXT))
        w.setIconSize(C.QSize(sz, sz))
        w.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if text else Qt.ToolButtonIconOnly)
    else:
        w.setToolButtonStyle(Qt.ToolButtonTextOnly)
    w.setAutoRaise(True)
    w.setFocusPolicy(Qt.StrongFocus)
    if tip:
        w.setToolTip(tip)
    w.setAccessibleName(tip or text)
    w.setMinimumHeight(25 if kind == "small" else 28)
    if symbol and not text:
        w.setFixedWidth(max(27, sz + 11))
    if fn:
        w.clicked.connect(lambda _checked=False: fn())
    w.setCursor(Qt.PointingHandCursor)
    return w


def separator():
    s = box(kind="sep")
    s.setFixedSize(1, 18)
    return s


def scroll(child):
    s = W.QScrollArea()
    s.setWidgetResizable(True)
    s.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    s.setWidget(child)
    return s


def popup(parent, title, width=420):
    w = W.QDialog(parent)
    w.setWindowTitle(title)
    w.setWindowModality(Qt.WindowModal)
    w.resize(width, 100)
    layout = W.QVBoxLayout(w)
    layout.setSpacing(12)
    layout.setContentsMargins(15, 14, 15, 14)
    return w


def actions(w, text="应用", apply=None, extra=None):
    ok = button(text, fn=apply or w.accept, kind="primary")
    row = box()
    if extra:
        add(row, (extra, 1))
    if not extra:
        add(row, None)
    add(row, button("取消", fn=w.reject), ok)
    add(w, row)
    return ok


def combo(items, fn=None):
    w = Choice()
    for k, v in items.items():
        w.addItem(v, k)
    if fn:
        w.activated.connect(lambda _: fn(w.currentData()))
    return w


class Choice(W.QComboBox):
    def paintEvent(self, e):
        super().paintEvent(e)
        p = G.QPainter(self)
        icon("down", MUTED).paint(p, self.width() - 19, (self.height() - 14) // 2, 14, 14)

    def wheelEvent(self, e):
        e.ignore()

    def choose(self, key):
        self.setCurrentIndex(self.findData(key))


class Segment(W.QFrame):
    def __init__(self, choices, fn, icons=None, vertical=False):
        super().__init__()
        self.setObjectName("segment")
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(1)
        self.items = {}
        for k, name in choices.items():
            b = button(
                name,
                icons.get(k, "") if icons else "",
                fn=lambda v=k: self.activate(v),
                kind="small",
                check=True,
            )
            b.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Preferred)
            if vertical:
                b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                b.setMinimumHeight(46)
            layout.addWidget(b, 1)
            self.items[k] = b
        self.fn = fn
        self.select(next(iter(choices)))

    def select(self, key):
        self.key = key
        for k, b in self.items.items():
            b.setChecked(k == key)

    def activate(self, k):
        self.select(k)
        self.fn(k)


class Toggle(W.QAbstractButton):
    def __init__(self, name, fn):
        super().__init__()
        self.setFixedSize(32, 22)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setCheckable(True)
        self.clicked.connect(fn)

    def paintEvent(self, e):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.38)
        on = self.isChecked()
        p.setPen(G.QColor("#709acf" if on else "#58606a"))
        p.setBrush(G.QColor("#273c57" if on else "#30353e"))
        p.drawRoundedRect(C.QRectF(1, 2.5, 30, 17), 5, 5)
        p.setPen(Qt.NoPen)
        p.setBrush(G.QColor(ACCENT if on else "#b1bac8"))
        p.drawRoundedRect(C.QRectF(16 if on else 4, 5, 12, 12), 3, 3)


class Spin(W.QDoubleSpinBox):
    def __init__(self, lo, hi, precision=0, step=1, width=56):
        super().__init__()
        self.setDecimals(precision)
        self.setRange(lo, hi)
        self.setSingleStep(step)
        self.setAlignment(Qt.AlignCenter)
        self.setButtonSymbols(W.QAbstractSpinBox.NoButtons)
        self.setKeyboardTracking(False)
        if width:
            self.setFixedWidth(width)
        self.setFixedHeight(24)

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()

    def set(self, value):
        with C.QSignalBlocker(self):
            self.setValue(value)


class Track(W.QSlider):
    def __init__(self, lo, hi, reset=0, colors=None):
        super().__init__(Qt.Horizontal)
        self.setRange(lo, hi)
        self.reset = reset
        self.colors = colors
        self.setFixedHeight(24)
        self.setMinimumWidth(32)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)

    def wheelEvent(self, e):
        e.ignore()

    def move_to(self, x):
        self.setValue(
            round(
                self.minimum()
                + (self.maximum() - self.minimum()) * (x - 7) / max(1, self.width() - 14)
            )
        )

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self.move_to(e.position().x())

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self.move_to(e.position().x())

    def mouseReleaseEvent(self, e):
        self.setSliderDown(False)

    def mouseDoubleClickEvent(self, e):
        self.setValue(self.reset)

    def paintEvent(self, e):
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.35)
        w = self.width() - 14

        def point(v):
            return 7 + (v - self.minimum()) * w / max(1, self.maximum() - self.minimum())

        x = point(self.value())
        x0 = point(self.reset)
        p.setPen(Qt.NoPen)
        if self.colors:
            grad = G.QLinearGradient(7, 0, w + 7, 0)
            for i, c in enumerate(self.colors):
                grad.setColorAt(i / (len(self.colors) - 1), G.QColor(c))
            p.setBrush(grad)
        else:
            p.setBrush(G.QColor("#41474f"))
        p.drawRoundedRect(C.QRectF(7, 10.5, w, 3), 1.5, 1.5)
        if not self.colors:
            p.setBrush(G.QColor(ACCENT))
            p.drawRoundedRect(C.QRectF(min(x0, x), 10.5, abs(x - x0), 3), 1.5, 1.5)
        p.setPen(G.QColor("#101216"))
        p.setBrush(G.QColor("#edf3ff"))
        p.drawEllipse(C.QPointF(x, 12), 6, 6)


class Adjust(W.QWidget):
    def __init__(self, name, lo, hi, fn, default=0, dec=0, suffix="", colors=None):
        super().__init__()
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.caption = label(name)
        self.caption.setMinimumWidth(68)
        self.scale = 10**dec
        self.track = Track(
            round(lo * self.scale), round(hi * self.scale), round(default * self.scale), colors
        )
        self.spin = Spin(lo, hi, dec, 1 / self.scale, 59 if dec > 1 else 52)
        self.track.setAccessibleName(name)
        self.spin.setAccessibleName(name + "数值")
        self.fn = fn
        add(self, self.caption, (self.track, 1), self.spin)
        if suffix:
            add(self, label(suffix, "caption"))
        self.track.valueChanged.connect(lambda v: self.edit(v / self.scale))
        self.spin.valueChanged.connect(self.edit)
        self.set(default)

    def edit(self, v):
        self.set(v)
        self.fn(v)

    def set(self, v):
        self.spin.set(v)
        with C.QSignalBlocker(self.track):
            self.track.setValue(round(v * self.scale))
