"""Model-bound desktop dialogs. Preview changes stay local until confirmed."""

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from .. import APP_NAME, __version__
from ..core import ORDERS
from ..eclipse import NOTES
from .document import (
    ALGORITHMS,
    COLOR,
    DEFAULT,
    LIMBS,
    MIXERS,
    MODELS,
    NEGATIVES,
    PALETTES,
    SIDES,
    Photo,
    apply_recipe,
    capture,
    recipe,
    save_json,
)
from .ui import (
    Qt,
    Segment,
    Spin,
    Toggle,
    actions,
    add,
    box,
    button,
    combo,
    label,
    popup,
    qimage,
    scroll,
    thumbnail,
)


def row(name, widget):
    caption = label(name, "muted")
    caption.setMinimumWidth(90)
    return add(box(), caption, (widget, 1))


def present(dialog):
    dialog.setAttribute(Qt.WA_DeleteOnClose)
    dialog.exec()


class PreviewDialog(W.QDialog):
    def __init__(self, host, title, key):
        super().__init__(host)
        self.host = host
        self.scene = host.scene
        self.index = host.index
        self.engine = host.engine
        self.setWindowTitle(title)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(15, 14, 15, 14)
        layout.setSpacing(12)
        self.note = label("", "muted")
        self.note.setWordWrap(True)
        self.key = key
        self.finished.connect(self.stop)

    def stop(self, *_):
        self.cancel(self.key)

    def cancel(self, key):
        task = self.host.callbacks.pop(key, None)
        if task:
            task[1].cancel()

    def task(self, worker, ready):
        self.note.setText("正在生成预览…")
        self.host.submit(self.key, worker, ready, self.note.setText)


class EffectStates(W.QFrame):
    """A filled tile indicates a non-neutral choice. The outline shows what is being edited."""

    titles = ("全局配色", "全局反相", "通道交换", "混色预设")
    choices = (PALETTES, NEGATIVES, {v: v for v in ORDERS}, {v: n for n, v in MIXERS.items()})

    def __init__(self, page):
        super().__init__()
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.items = []
        self.values = []
        for i, title in enumerate(self.titles):
            tile = button(tip=f"选择{title}方案", kind="effect", fn=lambda j=i: page(j))
            tile.setFixedHeight(44)
            tile.setMinimumWidth(142)
            tile.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
            row = W.QHBoxLayout(tile)
            row.setContentsMargins(9, 0, 9, 0)
            row.setSpacing(4)
            name = label(title, "title")
            value = label("", "effectValue")
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            for text in (name, value):
                text.setAttribute(Qt.WA_TransparentForMouseEvents)
                row.addWidget(text)
            layout.addWidget(tile, 1)
            self.items.append(tile)
            self.values.append(value)

    def sync(self, k, cfg):
        self.key = k
        for i, value in enumerate((cfg.palette, cfg.invert, cfg.order, cfg.grade.mixer)):
            options = self.choices[i]
            active = value != next(iter(options))
            name = options.get(value, "自定义混色")
            title = self.titles[i]
            self.values[i].setText(name)
            tile = self.items[i]
            tile.setAccessibleName(f"选择{title} · {name}")
            tile.setProperty("editing", i == k)
            tile.setProperty("lit", active)
            tile.style().unpolish(tile)
            tile.style().polish(tile)
            tile.update()


class EffectPreview(W.QLabel):
    """Resample from the selected full-size image for the actual display density."""

    def __init__(self):
        super().__init__()
        self.source = G.QImage()
        self.setAccessibleName("组合预览")
        self.setStyleSheet("background:#000;border-radius:6px")
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Ignored)

    def show_image(self, image):
        self.source = qimage(image)
        self.fit()

    def fit(self):
        if self.source.isNull():
            return
        scale = self.devicePixelRatioF()
        size = (self.size() - C.QSize(10, 10)) * scale
        if size.isEmpty():
            return
        image = self.source.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        image.setDevicePixelRatio(scale)
        self.setPixmap(G.QPixmap.fromImage(image))

    def event(self, e):
        result = super().event(e)
        if e.type() in (C.QEvent.Resize, C.QEvent.DevicePixelRatioChange):
            self.fit()
        return result


class Gallery(PreviewDialog):
    PREVIEW_KEY = "gallery-detail"

    def __init__(self, host, k=0):
        super().__init__(host, "配色方案", "gallery")
        self.draft = self.scene.effective
        self.steps = EffectStates(self.page)
        add(self, self.steps)
        self.preview = EffectPreview()
        self.preview_note = label("", "muted")
        header = add(box(), label("组合预览", "title"), None, self.preview_note)
        header.setFixedHeight(32)
        left = add(box(True, gap=9), header, (self.preview, 1))
        self.requested = None
        self.details = {}
        self.finished.connect(lambda: self.cancel(self.PREVIEW_KEY))
        if (
            host.frame is not None
            and host.last_good == (self.scene, self.index)
            and host.fast_preview is None
            and "render" not in host.callbacks
        ):
            self.details[self.draft] = host.frame.after
        self.source = Segment({0: "基础配色", 1: "我的配色"}, lambda _: self.page(0))
        self.source.setMaximumWidth(185)
        self.page_title = label("", "title")
        self.page_title.setFixedHeight(32)
        self.grid = W.QGridLayout()
        self.grid.setSpacing(6)
        self.grid.setContentsMargins(0, 0, 0, 0)
        body = box(True, gap=0)
        body.layout().addLayout(self.grid)
        add(body, None)
        self.browser = scroll(body)
        self.browser.setMinimumSize(270, 200)
        choices = add(box(True, gap=9), self.source, self.page_title, (self.browser, 1))
        add(self, (add(box(gap=14), (left, 45), (choices, 55)), 1))
        footer = add(box(), button("还原", "reset", fn=self.reset, kind="small"), (self.note, 1))
        actions(self, "应用到照片", self.apply, footer)
        self.resize(min(1080, max(630, host.width() - 65)), min(628, max(390, host.height() - 85)))
        self.pages = {}
        self.page(k)

    def reset(self):
        self.draft = self.scene.effective
        self.source.select(0)
        self.page(self.steps.key)

    def request_preview(self):
        cfg = self.output_settings(self.draft)
        if cfg == self.requested:
            return
        self.requested = cfg
        self.cancel(self.PREVIEW_KEY)
        if cfg in self.details:
            self.preview.show_image(self.details[cfg])
            self.preview_note.clear()
            return
        self.preview_note.setText("正在更新…")

        def ready(image):
            if len(self.details) >= 3:
                self.details.pop(next(iter(self.details)))
            self.details[cfg] = image
            self.preview.show_image(image)
            self.preview_note.clear()

        def failed(message):
            self.requested = None
            self.preview_note.setText("预览失败")
            self.note.setText(message)

        self.host.submit(
            self.PREVIEW_KEY,
            lambda: self.engine.effect_preview(self.scene, self.index, cfg),
            ready,
            failed,
        )

    def page(self, k):
        self.stop()
        self.steps.sync(k, self.draft)
        self.request_preview()
        self.source.setVisible(k == 0)
        self.page_title.setVisible(k != 0)
        self.page_title.setText(["", "反相方式", "通道顺序", "混色预设"][k])
        cfg = self.draft
        if k == 0 and self.source.key:
            self.options = [
                (r["name"], apply_recipe(cfg, r)) for r in self.host.prefs.get("looks", [])
            ]
        elif k == 0:
            self.options = [(name, replace(cfg, palette=v)) for v, name in PALETTES.items()]
        elif k == 1:
            self.options = [(name, replace(cfg, invert=v)) for v, name in NEGATIVES.items()]
        elif k == 2:
            self.options = [(v, replace(cfg, order=v)) for v in ORDERS]
        else:
            self.options = [
                (name, replace(cfg, grade=replace(cfg.grade, mixer=v)))
                for name, v in MIXERS.items()
            ]
        while self.grid.count():
            child = self.grid.takeAt(0).widget()
            child.hide()
            child.deleteLater()
        self.cards = []
        self.pictures = []
        self.cols = 4 if len(self.options) >= 8 else (3 if len(self.options) > 4 else 2)
        for i, (name, _) in enumerate(self.options):
            card = button(name, tip=name, kind="tile", check=True, fn=lambda j=i: self.select(j))
            card.setEnabled(False)
            card.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            card.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Fixed)
            self.cards.append(card)
            self.grid.addWidget(card, i // self.cols, i % self.cols)
        if not self.cards:
            self.grid.addWidget(
                label("在右栏调好颜色后，点「存为配色」即可添加。", "muted"), 0, 0, 1, 3
            )
        self.browser.verticalScrollBar().setValue(0)
        key = tuple(self.output_settings(opt) for _, opt in self.options)
        if not key:
            self.loaded([])
        elif key in self.pages:
            self.loaded(self.pages[key])
        else:

            def ready(images):
                if len(self.pages) >= 6:
                    self.pages.pop(next(iter(self.pages)))
                self.pages[key] = images
                self.loaded(images)

            self.task(lambda: self.engine.variants(self.scene, self.index, key), ready)

    def loaded(self, images):
        self.pictures = images
        for b, array in zip(self.cards, images):
            b.setIcon(G.QIcon(thumbnail(array, 320, 320)))
            b.setEnabled(True)
        self.reflow()
        selected = next((i for i, (_, opt) in enumerate(self.options) if opt == self.draft), -1)
        self.show_choice(selected)

    def select(self, i):
        self.draft = self.options[i][1]
        self.steps.sync(self.steps.key, self.draft)
        self.request_preview()
        self.show_choice(i)

    def show_choice(self, i):
        for j, card in enumerate(self.cards):
            card.setChecked(i == j)
        self.note.clear()

    def reflow(self):
        room = (self.browser.width() - 12) // self.cols - 14
        dim = max(58, min(room, (self.browser.height() - 6) // 2 - 38, 204))
        for b in self.cards:
            b.setFixedHeight(dim + 38)
            b.setIconSize(C.QSize(dim, dim))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "cards"):
            self.reflow()

    def output_settings(self, cfg):
        if self.scene.enabled or cfg.grade == DEFAULT.grade:
            return cfg
        # A mixer or custom look resumes the paused tone tools on apply.
        # Include those same levels and curves in both kinds of preview.
        base = self.scene.cfg.grade
        grade = replace(
            base,
            curves=(base.curves[0], *cfg.grade.curves[1:]),
            **{k: getattr(cfg.grade, k) for k in COLOR},
        )
        return replace(cfg, grade=grade)

    def apply(self):
        cfg = self.output_settings(self.draft)
        enable = self.scene.enabled or self.draft.grade != DEFAULT.grade
        if not enable:
            cfg = replace(cfg, grade=self.scene.cfg.grade)
        self.host.modify(cfg=cfg, enabled=enable)
        self.accept()


class EdgeStrip(W.QWidget):
    """Four always aligned crops. A drag pans all four without selecting a method."""

    def __init__(self, parent):
        super().__init__()
        self.dialog = parent
        self.setMinimumSize(460, 145)
        self.offset = C.QPointF()
        self.limits = (0, 0)
        self.images = []
        self.drag = None
        self.zoom = 1
        self.setMouseTracking(True)

    def set_zoom(self, n):
        self.zoom = n
        self.offset = C.QPointF()
        self.setCursor(Qt.OpenHandCursor if n > 1 else Qt.PointingHandCursor)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.drag = (e.position(), self.offset)
            if self.zoom > 1:
                self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.drag and self.zoom > 1:
            delta = self.drag[1] + e.position() - self.drag[0]
            x, y = self.limits
            self.offset = C.QPointF(max(-x, min(x, delta.x())), max(-y, min(y, delta.y())))
            self.update()

    def mouseReleaseEvent(self, e):
        if self.drag and (e.position() - self.drag[0]).manhattanLength() <= 3:
            self.dialog.methods.activate(min(3, max(0, int(e.position().x() * 4 / self.width()))))
        self.drag = None
        if self.zoom > 1:
            self.setCursor(Qt.OpenHandCursor)

    def paintEvent(self, e):
        if not self.images:
            return
        p = G.QPainter(self)
        p.setRenderHint(G.QPainter.SmoothPixmapTransform, self.zoom == 1)
        cell = self.width() / 4
        w, h = cell - 6, self.height() - 4
        src = self.images[0]
        factor = min(w / src.width(), h / src.height()) * self.zoom
        iw, ih = src.width() * factor, src.height() * factor
        self.limits = (max(0, (iw - w) / 2), max(0, (ih - h) / 2))
        for i, img in enumerate(self.images):
            rect = C.QRectF(cell * i + 3, 2, w, h)
            p.setClipRect(rect)
            p.fillRect(rect, G.QColor("#08090b"))
            pos = rect.center() + self.offset - C.QPointF(iw / 2, ih / 2)
            p.drawImage(C.QRectF(pos, C.QSizeF(iw, ih)), img)


class Edge(PreviewDialog):
    def __init__(self, host):
        super().__init__(host, "月缘修复 · 对比预览", "edge")
        self.row = box()
        self.zoom = Segment({1: "1×", 2: "2×", 4: "4×"}, lambda v: self.strip.set_zoom(v))
        self.zoom.setFixedWidth(139)
        add(self.row, None, self.zoom)
        self.strip = EdgeStrip(self)
        self.methods = Segment(dict(enumerate(["修复前", *LIMBS.values()])), self.describe)
        cfg = self.scene.cfg
        self.methods.select(
            list(LIMBS).index(cfg.limb_mode) + 1 if cfg.defringe and cfg.limb_mode in LIMBS else 1
        )
        self.info = label("", "muted")
        add(self, self.row, self.info, (self.strip, 1), self.methods)
        self.ok = actions(self, "应用修复", self.apply, self.note)
        self.resize(max(590, min(host.width() - 64, 1200)), max(330, min(410, host.height() - 60)))
        self.sides = None
        self.load("auto")

    def describe(self, i):
        self.note.setText(
            [
                "保留原始月缘。",
                "结合光学补偿和邻近区域的颜色去除色边，尽量保留月面本色。",
                "校正由光学系统导致的色边。",
                "使用相邻区域的颜色修复残留色边。",
            ][i]
        )
        self.ok.setText("应用修复" if i else "关闭修复")

    def load(self, side):
        self.ok.setEnabled(False)
        self.methods.setEnabled(False)
        self.task(lambda: self.engine.edge(self.scene, self.index, side), self.loaded)

    def loaded(self, pair):
        data, images = pair
        if self.sides is None:
            self.sides = Segment({k: SIDES[k] for k in data["sides"]}, self.load)
            self.row.layout().insertWidget(0, self.sides)
        self.sides.select(data["side"])
        _, _, w, h = data["rect"]
        self.info.setText(
            f"原片方向   ·   {w} × {h} px   ·   修复宽度 {data['radius']:.1f} px   ·   放大后可同步拖动四张图"
        )
        self.strip.images = [qimage(a) for a in images]
        self.strip.set_zoom(self.zoom.key)
        self.methods.setEnabled(True)
        self.ok.setEnabled(True)
        self.describe(self.methods.key)

    def apply(self):
        i = self.methods.key
        self.host.change(
            defringe=bool(i), limb_mode=list(LIMBS)[i - 1] if i else self.scene.cfg.limb_mode
        )
        self.accept()


class TimeEdit(W.QFrame):
    def __init__(self, when):
        super().__init__()
        layout = W.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.time = W.QLineEdit()
        self.time.setPlaceholderText("年-月-日 时:分:秒")
        self.time.setMinimumWidth(163)
        self.time.setAccessibleName("当地拍摄时间")
        self.zone = W.QLineEdit()
        self.zone.setAccessibleName("UTC 偏移")
        self.zone.setFixedWidth(71)
        add(self, (self.time, 1), label("UTC", "muted"), self.zone)
        self.set(when)

    def set(self, when):
        self.time.setText(when[:19].replace("T", " "))
        self.zone.setText(when[19:] or "+08:00")

    def get(self):
        if not self.time.text().strip():
            return ""
        try:
            local = datetime.fromisoformat(self.time.text().strip())
            if local.tzinfo or len(self.time.text().strip()) < 15:
                raise ValueError()
            value = datetime.fromisoformat(
                local.isoformat(timespec="seconds") + self.zone.text().strip()
            )
            if not value.tzinfo or not 2000 <= value.year <= 2050:
                raise ValueError()
            return value.isoformat(timespec="seconds")
        except ValueError:
            raise ValueError(
                "请填写 2000 至 2050 年间的当地日期和时间，并核对 UTC 偏移。"
            ) from None


def observations(host, direction=None, algorithm=None):
    s = host.scene
    if not s.photos:
        return
    d = popup(host, "观测信息设置", 472)
    content = box(True, gap=7)
    entries = []
    shared = W.QCheckBox("所有照片使用同一观测地点")
    locations = {(p.lat, p.lon, p.elevation) for p in s.photos}
    shared.setChecked(len(locations) == 1)
    shared.setVisible(len(s.photos) > 1)
    for i, photo in enumerate(s.photos):
        entry = box(True, "sheet", 10, 8)
        clock = TimeEdit(photo.when)
        name = label(
            d.fontMetrics().elidedText(photo.name, Qt.ElideMiddle, 285),
            "blue" if i == host.index else "",
            photo.name,
        )
        head = add(box(), name, None)
        read = capture(photo.path.name)
        if read:
            add(head, button("从文件名读取", kind="link", fn=lambda x=read, c=clock: c.set(x)))
        add(entry, head, row("拍摄时间", clock))
        if photo.capture_source:
            add(entry, label("来自 " + photo.capture_source, "muted"))
        fields = []
        place = box()
        for title, lo, hi, value in [
            ("纬度 °N", -90, 90, photo.lat),
            ("经度 °E", -180, 180, photo.lon),
            ("海拔 m", -500, 10000, photo.elevation),
        ]:
            v = Spin(lo, hi, 6 if hi < 181 else 0, 0.01 if hi < 181 else 1, width=0)
            v.set(value)
            v.setAccessibleName(title)
            fields.append(v)
            add(place, (add(box(True), label(title, "muted"), v), 1))
        add(entry, place)
        entries.append((clock, place, fields))
        add(content, entry)

    def share(on):
        for _, place, _ in entries[1:]:
            place.setVisible(not on)

    shared.toggled.connect(share)
    share(shared.isChecked())
    add(content, None)
    if len(entries) > 1:
        container = scroll(content)
        container.setMinimumHeight(min(400, len(entries) * 147))
        add(d, shared, container)
    else:
        add(d, content)
    error = label("", "blue")
    error.setWordWrap(True)
    add(d, error)

    def apply():
        photos = []
        scheme = algorithm or s.algorithm
        way = direction or s.cfg.orientation
        try:
            for i, (clock, _, fields) in enumerate(entries):
                if shared.isChecked():
                    fields = entries[0][2]
                when = clock.get()
                full = not host.frame or i >= len(host.frame.modes) or host.frame.modes[i] == "full"
                if not when and (
                    way in ("zenith", "celestial") or (scheme in ("mixture", "contrast") and full)
                ):
                    clock.time.setFocus()
                    raise ValueError("当前定向或联合校色需要拍摄时间")
                lat, lon, elev = [v.value() for v in fields]
                photo = s.photos[i]
                source = (
                    photo.capture_source
                    if (when, lat, lon) == (photo.when, photo.lat, photo.lon)
                    else ""
                )
                photos.append(
                    replace(
                        photo, when=when, lat=lat, lon=lon, elevation=elev, capture_source=source
                    )
                )
        except ValueError as exc:
            error.setText(f"第 {i + 1} 张   {exc}")
            return
        cfg = replace(s.cfg, orientation=direction, rotation=0) if direction else s.cfg
        host.modify(photos=tuple(photos), cfg=cfg, algorithm=scheme)
        d.accept()

    actions(d, apply=apply)
    present(d)


def setup(host):
    from .window import IMAGES

    scene = host.scene
    many = len(scene.photos) > 1
    d = popup(host, "自动校色设置", 470)
    ref = scene.reference
    enc = dict(auto="自动识别", linear="线性 RGB", srgb="sRGB")
    choices = {
        "encoding": combo(enc),
        "gradient": combo(dict(auto="自动平衡", full="完整补偿", off="关闭")),
        "ref_crop": combo(dict(full="整张", left="左半幅", right="右半幅")),
        "ref_encoding": combo(enc),
    }
    reset = button("复位", "reset", kind="small")
    add(d, add(box(), label("校色与预处理", "title"), None, reset))
    models = combo(
        MODELS
        if scene.algorithm in MODELS
        else {**MODELS, scene.algorithm: ALGORITHMS[scene.algorithm]}
    )
    models.choose(scene.algorithm)
    if many:
        add(d, row("联合校色方案", models))
    add(
        d,
        add(
            box(gap=16),
            (row("原图输入曲线", choices["encoding"]), 1),
            (row("亮度梯度", choices["gradient"]), 1),
        ),
    )
    checks = {}
    panel = box(True, "sheet", 10, 9)
    for key, text in [
        ("auto_align", "通道对齐"),
        ("remove_sky", "天光扣除"),
        ("protect", "暗月海保护"),
        ("spatial", "空间校正"),
        ("use_anchor", "内置 LROC 地貌匹配"),
    ]:
        checks[key] = Toggle(text, lambda *_: update_ref())
        add(panel, add(box(), label(text), None, checks[key]))
    add(d, panel)
    ref_label = label("", "muted")
    ref_label.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
    remove = button("移除", kind="small")
    options = box(True, "sheet", 10, 8)
    ref_time = TimeEdit(scene.cfg.ref_when)
    lat, lon = Spin(-90, 90, 6, 0.01, width=0), Spin(-180, 180, 6, 0.01, width=0)
    add(
        options,
        row("输入曲线", choices["ref_encoding"]),
        row("参考区域", choices["ref_crop"]),
        row("当地时间", ref_time),
        add(box(), label("纬度 °N", "muted"), (lat, 1), label("经度 °E", "muted"), (lon, 1)),
    )

    def update_ref():
        ref_label.setToolTip(str(ref or ""))
        ref_label.setText(
            d.fontMetrics().elidedText(ref.name, Qt.ElideMiddle, 220)
            if ref
            else "未选择，使用内置月面数据"
        )
        options.setVisible(bool(ref))
        remove.setVisible(bool(ref))
        choices["gradient"].setEnabled(
            not ref and checks["use_anchor"].isChecked() and checks["spatial"].isChecked()
        )
        C.QTimer.singleShot(0, d, lambda: d.resize(d.width(), d.minimumSizeHint().height()))

    def choose():
        nonlocal ref
        path, _ = W.QFileDialog.getOpenFileName(d, "选择参考图", "", IMAGES)
        if path:
            ref = Path(path)
            photo = Photo.open(ref)
            ref_time.set(photo.when)
            lat.set(photo.lat)
            lon.set(photo.lon)
            update_ref()

    def clear():
        nonlocal ref
        ref = None
        ref_time.set("")
        update_ref()

    def sync(cfg):
        for k, b in checks.items():
            b.setChecked(getattr(cfg, k))
        for k, v in choices.items():
            v.choose(getattr(cfg, k))
        lat.set(cfg.ref_lat)
        lon.set(cfg.ref_lon)
        update_ref()

    def defaults():
        models.choose("surface")
        clear()
        sync(DEFAULT)

    reset.clicked.connect(defaults)
    remove.clicked.connect(clear)
    if not many:
        add(
            d,
            add(
                box(), button("选择参考图", "open", fn=choose, kind="tile"), (ref_label, 1), remove
            ),
            options,
        )
    else:
        add(d, label("在照片栏点击旗标，可将对应整月设为联合校色参考图。", "muted"))
    sync(scene.cfg)
    error = label("", "blue")
    error.setWordWrap(True)

    def apply():
        params = {k: b.isChecked() for k, b in checks.items()}
        params.update({k: v.currentData() for k, v in choices.items()})
        try:
            cfg = replace(
                scene.cfg,
                **params,
                ref_lat=lat.value(),
                ref_lon=lon.value(),
                ref_when=ref_time.get() if ref else "",
            )
        except ValueError as exc:
            error.setText(str(exc))
            return
        host.modify(cfg=cfg, reference=ref)
        d.accept()
        if many:
            host.set_model(models.currentData())

    actions(d, apply=apply, extra=error)
    present(d)


def confirm_blood_moon(host, warning):
    d = popup(host, "疑似血月", 390)
    picture = W.QLabel()
    picture.setAlignment(Qt.AlignCenter)
    picture.setPixmap(thumbnail(warning.preview, 346, 232))
    name = label(warning.key[0].name)
    name.setTextFormat(Qt.PlainText)
    name.setWordWrap(True)
    text = label(NOTES["blood"] + " 低空或偏暖的照片也可能触发提示。是否继续处理？")
    text.setWordWrap(True)
    add(d, picture, name, text)
    actions(d, "继续处理")
    confirmed = d.exec() == W.QDialog.Accepted
    d.deleteLater()
    return confirmed


def import_choice(host, warning):
    multi = warning.count > 1
    title = f"检测到 {warning.count} 个月盘" if multi else "检测到黑白素材"
    d = popup(host, title, 422)
    picture = W.QLabel()
    picture.setAlignment(Qt.AlignCenter)
    picture.setPixmap(thumbnail(warning.preview, 388, 230))
    name = label(warning.key[0].name)
    name.setTextFormat(Qt.PlainText)
    name.setWordWrap(True)
    if multi:
        prompt = "全部统一处理会对所有月盘使用同一组参数。逐个处理会分别记住每个月盘的调整，支持合并成片或逐盘导出。"
    else:
        prompt = "这张照片没有可用的色差信息，彩月增强无法恢复原始颜色。是否切换到仅后期，直接调整明暗和色调？"
        if len(host.scene.photos) > 1:
            prompt += " 切换会应用于工作区的所有照片。"
    text = label(prompt)
    text.setWordWrap(True)
    add(d, picture, name, text)
    other = button("全部统一处理" if multi else "继续彩月处理", fn=lambda: d.done(2))
    actions(d, "逐个处理" if multi else "切换到仅后期", extra=other)
    result = d.exec()
    d.deleteLater()
    return {1: 1, 2: 0}.get(result)


def export_dialog(host):
    d = popup(host, "导出图像", 362)
    fmt = combo(
        dict(
            tiff="TIFF  ·  sRGB",
            linear="TIFF  ·  线性 RGB",
            png="PNG  ·  sRGB",
            jpg="JPG  ·  sRGB",
            mask="月面蒙版  ·  PNG",
            cutout="处理后月亮  ·  透明底",
            original="原片月亮  ·  透明底",
        )
    )
    individual = host.scene.photos[host.index].moon_index > 0
    target = combo({"": "合并到原图", "separate-": "逐盘导出 · ZIP", "current-": "仅当前月盘"})
    target.setAccessibleName("月盘导出方式")
    target_row = row("月盘导出", target)
    explanation = label("", "muted")
    explanation.setWordWrap(True)

    def update_scope(*_):
        show = individual and not scope.key
        target_row.setVisible(show)
        explanation.setVisible(show)
        if target.currentData() == "separate-":
            text = "每个月盘独立保存为透明图或蒙版，保留原尺寸与位置。未选过的月盘保留原样。"
        elif target.currentData() == "current-":
            text = "只应用当前月盘的调整。其他月盘在成片中保留原样。"
        else:
            text = "成片保留画面中的全部调整。蒙版和透明图包含已选过的月盘。"
        separate = show and target.currentData() == "separate-"
        fmt.model().item(fmt.findData("jpg")).setEnabled(not separate)
        if separate and fmt.currentData() == "jpg":
            fmt.choose("png")
        update_format()

        explanation.setText(text)

    scope = Segment({0: "当前照片", 1: f"全部 {len(host.scene.photos)} 张  ·  ZIP"}, update_scope)
    if len(host.scene.photos) > 1:
        add(d, scope)
    add(d, target_row, explanation)
    fmt.setAccessibleName("图像格式")
    add(d, row("图像格式", fmt))
    depth = combo({16: "16 位", 8: "8 位"})
    depth.setAccessibleName("导出位深")
    depth_row = row("位深", depth)
    tip = label("", "muted")
    tip.setWordWrap(True)
    add(d, depth_row, tip)
    preferred = 16

    def remember_depth(index):
        nonlocal preferred
        if depth.isEnabled():
            preferred = depth.itemData(index)

    def update_format(*_):
        kind = fmt.currentData()
        depth_row.setVisible(kind != "original")
        depth.setEnabled(kind != "jpg")
        depth.choose(8 if kind == "jpg" else preferred)
        note = {
            "jpg": "JPG 仅支持 8 位有损压缩，不支持透明背景。",
            "cutout": "保留透明背景。TIFF 原片导出 TIFF，其余导出 PNG。",
            "original": "保留原片位深。TIFF 原片导出 TIFF，其余导出透明 PNG。",
        }.get(kind, "")
        tip.setText(note)
        tip.setVisible(bool(note))

    depth.currentIndexChanged.connect(remember_depth)
    fmt.currentIndexChanged.connect(update_format)
    target.currentIndexChanged.connect(update_scope)
    update_scope()

    def export(kind):
        bits = None if fmt.currentData() == "original" else depth.currentData()
        d.accept()
        if kind in ("report", "csv"):
            host.export(kind)
        else:
            host.export(kind, bits=bits)

    other = add(box(), button("处理报告", kind="link", fn=lambda: export("report")))
    if host.frame.joint.get("indices"):
        add(other, button("联合数据", kind="link", fn=lambda: export("csv")))
    actions(
        d,
        "导出…",
        lambda: export(("zip-" if scope.key else target.currentData()) + fmt.currentData()),
        other,
    )
    present(d)


def information(host, index, doc):
    s = host.scene
    p = s.photos[index]
    d = popup(host, "照片与处理信息", 478)
    add(d, label(d.fontMetrics().elidedText(p.name, Qt.ElideMiddle, 416), "title", p.name))
    size = doc.get("size", [])
    method = {
        "lroc": "LROC 月面匹配",
        "standard": "亮区统计标准化",
        "post": "仅后期",
        "partial": "局部独立校色",
        "reference": "参考图",
    }.get(doc["method"], doc["method"])
    if doc.get("source_match"):
        method = "复用  " + s.photos[doc["source_match"]["index"]].name
    for name, value in [
        ("原片", " × ".join(map(str, size)) + "   ·   " + doc.get("dtype", "")),
        ("拍摄时间", p.when.replace("T", "  ") or "未填写"),
        ("处理方式", method),
        ("通道顺序", s.cfg.order),
    ]:
        add(d, row(name, label(str(value))))
    if doc.get("monochrome"):
        add(d, row("原片颜色", label("黑白素材")))
    if doc.get("detected_moons"):
        number = doc["settings"]["moon_index"]
        add(d, row("选中月盘", label(f"月盘 {number}" if number else "全部统一处理")))
    if s.cfg.mode != "post":
        tag = "自适应" if doc.get("smoothing") and s.cfg.auto_sigma else "固定"
        add(d, row("色度平滑", label(f"{doc['chroma_sigma_px']:.2f} px · {tag}")))
    if p.capture_source:
        add(d, row("观测来源", label(p.capture_source)))
        latitude = f"{abs(p.lat):.6f}° {'N' if p.lat >= 0 else 'S'}"
        longitude = f"{abs(p.lon):.6f}° {'E' if p.lon >= 0 else 'W'}"
        add(d, row("观测地点", label(f"{latitude}   {longitude}")))
    if doc.get("pose"):
        pose = doc["pose"]
        add(
            d,
            row(
                "地标定位",
                label(f"{pose['inliers']} 个地标 · 残差中位数 {pose['median_px']:.2f} px"),
            ),
        )
    if doc.get("eclipse"):
        add(d, row("月食检查", label("疑似血月" if doc["eclipse"] == "blood" else "疑似月偏食")))
    if doc.get("protected_footer_rows"):
        add(d, row("自动遮罩", label(f"已保护底部水印（{doc['protected_footer_rows']} 行）")))
    if index in host.frame.joint.get("indices", ()):
        add(d, row("联合校色", label(ALGORITHMS[s.algorithm])))
    orientation = doc["orientation"]
    if s.cfg.orientation != "original":
        angle = orientation["auto_clockwise"]
        value = ("顺时针" if angle >= 0 else "逆时针") + f" {abs(angle):.2f}°"
        add(d, row("自动定向", label(orientation.get("warning") or value)))
    for warning in doc.get("warnings", []):
        note = label(warning, "blue")
        note.setWordWrap(True)
        add(d, note)
    raw = W.QPlainTextEdit()
    raw.setReadOnly(True)
    raw.setPlainText(json.dumps(doc, ensure_ascii=False, indent=2))
    raw.setMinimumHeight(174)
    raw.hide()

    def more():
        raw.setVisible(raw.isHidden())
        d.resize(d.width(), d.minimumSizeHint().height())

    add(
        d,
        raw,
        add(
            box(),
            button("处理详情", fn=more, kind="link"),
            None,
            button("关闭", fn=d.accept, kind="primary"),
        ),
    )
    present(d)


def manage_looks(host):
    d = popup(host, "管理我的配色", 390)
    items = list(host.prefs.get("looks", []))
    names = W.QListWidget()
    names.addItems([x["name"] for x in items])
    status = label("", "blue")
    status.setWordWrap(True)
    names.setMaximumHeight(190)
    add(d, names, status)

    def load():
        path, _ = W.QFileDialog.getOpenFileName(d, "导入配色", "", "配色 (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text("utf8"))
            name = data["name"].strip()
            if data["format"] != "MoonPalette-look-1" or not 0 < len(name) <= 32:
                raise ValueError()
            new = recipe(name, apply_recipe(DEFAULT, data))
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            status.setText("无法读取配色，请使用导出的配色 JSON 文件。")
            return
        if any(x["name"] == name for x in items):
            status.setText("已有同名配色")
            return
        items.append(new)
        names.addItem(name)
        names.setCurrentRow(len(items) - 1)
        status.setText("点击完成后保留更改")

    def dump():
        entry = items[names.currentRow()]
        path, _ = W.QFileDialog.getSaveFileName(d, "导出配色", "我的配色.json", "配色 (*.json)")
        if path:
            try:
                host.scene.check_destination(path)
                save_json(path, dict(format="MoonPalette-look-1", **entry))
                status.setText("配色已导出")
            except (OSError, ValueError) as exc:
                status.setText(str(exc))

    def remove():
        i = names.currentRow()
        if i >= 0:
            items.pop(i)
            names.takeItem(i)
            status.setText("点击完成后保留更改")

    def commit():
        host.prefs["looks"] = items
        d.accept()

    export = button("导出", fn=dump)
    delete = button("移除", fn=remove)

    def update(i):
        export.setEnabled(i >= 0)
        delete.setEnabled(i >= 0)

    names.currentRowChanged.connect(update)
    names.setCurrentRow(0)
    update(names.currentRow())
    actions(d, "完成", commit, add(box(), button("导入", fn=load), export, delete))
    present(d)


def about(host):
    d = popup(host, f"关于 {APP_NAME}", 360)
    logo = label("")
    logo.setPixmap(host.windowIcon().pixmap(46, 46))
    add(
        d,
        add(
            box(gap=12),
            logo,
            add(
                box(True),
                label(f"{APP_NAME}    {__version__}", "title"),
                label("月面校色与后期处理", "muted"),
            ),
            None,
        ),
    )
    text = label(
        "在本机离线处理。月面地貌参考来自 LROC。Qt / PySide6 以动态库提供，许可及源码信息见程序目录中的 app/licenses。",
        "muted",
    )
    text.setWordWrap(True)
    add(d, text, add(box(), None, button("关闭", fn=d.accept, kind="primary")))
    present(d)


class Inspection(PreviewDialog):
    """Compare the active joint model with each input's own fit at the same grade."""

    def __init__(self, host):
        super().__init__(host, "校色与采样检查", "inspect")
        self.pair = host.frame.joint.get("indices", [])
        self.model = combo(ALGORITHMS)
        self.model.choose(self.scene.algorithm)
        if self.pair:
            self.setWindowTitle("联合校准研究与采样检查")
            self.select = combo({i: self.scene.photos[i].name for i in self.pair}, self.refresh)
            self.select.choose(self.index if self.index in self.pair else self.pair[0])
            add(
                self,
                add(
                    box(),
                    (self.select, 1),
                    (self.model, 2),
                    button("应用方案", fn=self.apply, kind="tile"),
                ),
            )
            self.index = self.select.currentData()
        self.result = None
        self.compare = Segment(
            {0: "单图 / 联合", 1: "效果 / 采样区"} if self.pair else {1: "效果 / 采样区"},
            lambda _: self.show_pair(),
        )
        self.compare.setMaximumWidth(244)
        self.views = [label("") for _ in range(2)]
        for view in self.views:
            view.setStyleSheet("background:#000;border-radius:6px")
            view.setAlignment(Qt.AlignCenter)
            view.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Ignored)
        self.status = label("", "blue")
        self.status.setWordWrap(True)
        self.detail = W.QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(155)
        self.detail.hide()
        add(
            self,
            add(box(), self.compare, (self.status, 1)),
            (add(box(), *((v, 1) for v in self.views)), 1),
            self.note,
            self.detail,
            add(
                box(),
                button(
                    "验证详情",
                    kind="link",
                    fn=lambda: self.detail.setVisible(self.detail.isHidden()),
                ),
                None,
                button("关闭", fn=self.accept, kind="primary"),
            ),
        )
        self.resize(min(910, host.width() - 60), min(652, host.height() - 45))
        self.refresh(self.index)

    def apply(self):
        key = self.model.currentData()
        self.accept()
        self.host.set_model(key)

    def refresh(self, i):
        self.task(lambda: self.engine.inspect(self.scene, i), self.loaded)

    def loaded(self, result):
        self.result = result
        doc, joint = result[-2:]
        self.detail.setPlainText(
            json.dumps({"joint": joint, "photo": doc}, ensure_ascii=False, indent=2)
        )
        self.show_pair()

    def show_pair(self):
        if not self.result:
            return
        doc, joint = self.result[-2:]
        if self.compare.key == 0:
            current = ALGORITHMS[self.scene.algorithm]
            self.status.setText(f"当前方案   {current}   ·   {joint['common']:,} 个共同位置")
            self.note.setText(
                f"左侧单张校色，右侧联合结果。分区验证的色差中位数   {joint['before']['median']:.5f}  →  {joint['after']['median']:.5f}"
            )
        else:
            self.status.setText(f"校色采样区占画面 {100 * doc['valid_fraction']:.1f}%")
            self.note.setText("右侧绿色标出了参与校色统计的区域。")
        self.scale_pair()

    def scale_pair(self):
        if not self.result:
            return
        for i, v in enumerate(self.views):
            v.setPixmap(
                thumbnail(
                    self.result[self.compare.key + i], max(1, v.width() - 4), max(1, v.height() - 4)
                )
            )

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "views"):
            self.scale_pair()
