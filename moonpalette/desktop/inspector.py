"""Reorderable one- or two-column processing inspector."""

from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from ..grading import Grade
from .document import DEFAULT, LIMBS, MIXERS, NEGATIVES, PALETTES, POST
from .editors import Curves, Levels, WheelGroup
from .ui import (
    RGB,
    Adjust,
    Qt,
    Segment,
    Spin,
    Toggle,
    add,
    box,
    button,
    combo,
    icon,
    label,
    scroll,
    thumbnail,
    toolbar,
)


class Grip(W.QLabel):
    def __init__(self, name, owner):
        super().__init__()
        self.setPixmap(icon("grip").pixmap(19, 19))
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("拖动排序 · 方向键上下移动")
        self.setFocusPolicy(Qt.StrongFocus)
        self.name = name
        self.owner = owner

    def mousePressEvent(self, e):
        self.start = e.position()

    def mouseMoveEvent(self, e):
        if not e.buttons() & Qt.LeftButton or (e.position() - self.start).manhattanLength() < 5:
            return
        drag = G.QDrag(self)
        mime = C.QMimeData()
        mime.setData("application/x-moon-tool", self.name.encode())
        drag.setMimeData(mime)
        drag.setPixmap(self.parentWidget().grab())
        drag.exec(Qt.MoveAction)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Down, Qt.Key_Up):
            index = self.owner.order.index(self.name)
            self.owner.move_panel(self.name, index + (-1 if e.key() == Qt.Key_Up else 1))
            self.setFocus()
        else:
            super().keyPressEvent(e)


class Panel(W.QFrame):
    def __init__(self, owner, key, name, body, reset=None, extra=None, switch=None):
        super().__init__()
        self.setObjectName("panel")
        self.key = key
        self.owner = owner
        self.body = body
        self.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Maximum)
        self.setAcceptDrops(True)
        layout = W.QVBoxLayout(self)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)
        self.head = box(kind="head", margin=(5, 3, 7, 3), gap=3)
        self.fold = button(name, "down", fn=self.toggle, kind="heading", sz=14)
        self.fold.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.grip = Grip(key, owner)
        self.grip.hide()
        add(self.head, self.fold)
        if switch:
            add(self.head, switch)
        add(self.head, None)
        self.reset = None
        if reset:
            self.reset = button(symbol="reset", tip="复位" + name, fn=reset, kind="small", sz=15)
            add(self.head, self.reset)
        if extra:
            add(self.head, extra)
        add(self.head, self.grip)
        add(self, self.head, body)
        self.anim = C.QPropertyAnimation(body, b"maximumHeight", self)
        self.anim.setDuration(145)
        self.anim.setEasingCurve(C.QEasingCurve.InOutCubic)
        self.anim.finished.connect(self.finish)
        self.open = owner.host.prefs.get("expanded", {}).get(
            key, key in ("effects", "edge", "base", "tone")
        )
        self.finish()

    def finish(self):
        self.body.setVisible(self.open)
        self.body.setMaximumHeight(16777215)
        self.fold.setIcon(icon("down" if self.open else "right"))

    def toggle(self):
        self.anim.stop()
        start = self.body.height() if self.body.isVisible() else 0
        self.open = not self.open
        self.owner.host.prefs.setdefault("expanded", {})[self.key] = self.open
        self.body.setMaximumHeight(start)
        self.body.show()
        self.anim.setStartValue(start)
        self.anim.setEndValue(self.body.sizeHint().height() if self.open else 0)
        self.anim.start()

    def dragEnterEvent(self, e):
        if isinstance(e.source(), Grip):
            e.acceptProposedAction()
            self.head.setStyleSheet("QFrame#head{background:#243951}")

    def dragLeaveEvent(self, e):
        self.head.setStyleSheet("")

    def dropEvent(self, e):
        self.head.setStyleSheet("")
        if isinstance(e.source(), Grip):
            self.owner.move_panel(e.source().name, self.owner.order.index(self.key))
            e.acceptProposedAction()


class Inspector(W.QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setObjectName("pane")
        self.setMinimumWidth(296)
        self.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Expanding)
        layout = W.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.enabled = Toggle("应用后期", lambda v: host.modify(enabled=v))
        self.undo = button(symbol="undo", tip="撤销  Ctrl+Z", fn=host.undo)
        self.redo = button(symbol="redo", tip="重做  Ctrl+Y", fn=host.redo)
        self.revert = button(symbol="reset", tip="复位全部调整", fn=host.reset)
        self.edit = button(symbol="sort", tip="编辑工具顺序", fn=self.toggle_order, check=True)
        self.preset = button("预设", "bookmark", fn=host.presets, kind="small", sz=14)
        self.bar = toolbar(
            self.enabled,
            label("应用后期"),
            self.preset,
            None,
            self.undo,
            self.redo,
            self.revert,
            self.edit,
            margin=(9, 5, 7, 5),
            gap=2,
        )
        self.columns = [box(True, gap=0), box(True, gap=0)]
        self.scrollers = [scroll(c) for c in self.columns]
        for c in self.columns:
            c.layout().setAlignment(Qt.AlignTop)
        self.area = add(box(gap=1), *((w, 1) for w in self.scrollers))
        add(self, self.bar, (self.area, 1))
        self.panels = {}
        self.titles = {}
        self.dual = False
        self.output = 1
        self.hue = 0
        self.balance = 0
        self.create()
        order = host.prefs.get("order", [])
        self.order = (
            order
            if len(order) == len(self.panels) and set(order) == self.panels.keys()
            else list(self.panels)
        )
        self.arrange()
        self.sync()

    def move_panel(self, key, index):
        self.order.remove(key)
        self.order.insert(max(0, index), key)
        self.host.prefs["order"] = self.order
        self.arrange()

    def toggle_order(self):
        for p in self.panels.values():
            p.grip.setVisible(self.edit.isChecked())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "order") and self.dual != (self.width() >= 590):
            self.arrange()

    def arrange(self):
        self.dual = self.width() >= 590
        self.scrollers[1].setVisible(self.dual)
        for i, k in enumerate(self.order):
            col = self.columns[int(self.dual and i >= 5)]
            col.layout().addWidget(self.panels[k])
            self.panels[k].show()
        self.panels["edge"].setVisible(not self.host.scene.post)

    def panel(self, key, name, fields=(), extra=None, toggle=None, reset=None):
        body = box(True, margin=(12, 9, 12, 11), gap=7)
        if fields:

            def reset():
                self.host.grade(**{v: getattr(Grade(), v) for v in fields})

        self.panels[key] = Panel(self, key, name, body, reset, extra, toggle)
        return body

    def choose_effect(self, kind=0):
        self.host.effects(kind)

    def reset_base(self):
        default = POST if self.host.scene.post else DEFAULT
        self.host.change(
            saturation=default.saturation,
            stretch=default.stretch,
            strength=default.strength,
            sigma=default.sigma,
            auto_sigma=True,
        )

    def create(self):
        h = self.host
        self.save_look = button("存为配色", "bookmark", fn=h.save_look, kind="small", sz=14)
        effects = self.panel("effects", "效果预览", extra=self.save_look)
        self.effect = button(
            "选择照片后预览",
            "logo",
            tip="查看全部配色与通道组合",
            fn=self.choose_effect,
            kind="tile",
            sz=43,
        )
        self.effect.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Fixed)
        self.effect.setStyleSheet("QToolButton{text-align:left;padding:5px 9px;font-size:13px}")
        self.effect.setFixedHeight(54)
        add(effects, self.effect)
        self.defringe = Toggle("修复色边", lambda v: h.change(defringe=v))
        edge = self.panel("edge", "月缘修复", toggle=self.defringe)
        self.limb = combo(LIMBS, lambda v: h.change(limb_mode=v, defringe=True))
        add(
            edge,
            add(
                box(),
                label("修复方案", "muted"),
                (self.limb, 1),
                button("对比预览", fn=h.edge, kind="link"),
            ),
        )
        base = self.panel("base", "基础调整", reset=self.reset_base)
        self.moon_only = Toggle("仅处理月亮", lambda v: h.change(moon_only=v))
        self.moon_only.setToolTip("仅在识别出的月面应用校色和后期，保留天空和前景")
        self.moon_status = label("", "muted")
        add(base, add(box(), label("仅处理月亮"), None, self.moon_status, self.moon_only))
        self.stretch = Toggle("自动拉伸明度", lambda v: h.change(stretch=v))
        self.stretch_row = add(box(), label("自动拉伸明度"), None, self.stretch)
        self.sat = Adjust(
            "饱和度增益",
            0,
            12,
            lambda v: h.change(saturation=v),
            6,
            1,
            "×",
            ["#7b8490", "#8adaea", "#f4da78", "#ee8f72"],
        )
        self.strength = Adjust(
            "校色强度", 0, 100, lambda v: h.change(strength=v / 100), 100, 0, "%"
        )
        self.sigma = Adjust(
            "色度平滑", 0, 12, lambda v: h.change(sigma=v, auto_sigma=False), 2.5, 1, "px"
        )
        self.adaptive = Toggle("自适应色度平滑", lambda checked: h.change(auto_sigma=checked))
        self.adaptive.setToolTip("根据原片月盘直径和高频锐化程度调整平滑半径。关闭后可手动设置。")
        self.adaptive_row = add(box(), label("自适应色度平滑"), None, self.adaptive)
        add(base, self.stretch_row, self.sat, self.strength, self.adaptive_row, self.sigma)

        names = dict(
            brightness="亮度",
            contrast="对比度",
            highlights="高光",
            shadows="阴影",
            whites="白点",
            blacks="黑点",
        )
        tone = self.panel("tone", "明暗调整", (*names, "levels"))
        self.levels = Levels(lambda v: h.grade(levels=v))
        self.fields = [Spin(0, 254), Spin(0.1, 3, 2, 0.01), Spin(1, 255)]
        for i, b in enumerate(self.fields):
            b.setAccessibleName(("输入黑点", "中间调", "输入白点")[i])
            b.valueChanged.connect(lambda v, j=i: self.levels.edit(j, v))
        add(tone, self.levels, add(box(), label("色阶", "muted"), None, *self.fields))
        self.tones = {}
        for key, title in names.items():
            row = Adjust(title, -100, 100, lambda v, k=key: h.grade(**{k: v}))
            self.tones[key] = row
            add(tone, row)
        self.curves = Curves(h)
        add(self.panel("curves", "曲线", reset=self.reset_curve), self.curves)
        mixer = self.panel("mixer", "通道混合器", ("mixer",))
        self.mixes = combo({k: k for k in MIXERS}, self.apply_mix)
        self.mixes.addItem("自定义混色", "custom")
        self.channels = Segment({0: "输出 R", 1: "输出 G", 2: "输出 B"}, self.select_output)
        self.channels.select(self.output)
        self.lock = W.QCheckBox("自动补足至 100%")
        self.lock.setChecked(True)
        self.lock.clicked.connect(self.locked)
        self.sum = label("", "muted")
        self.mixers = [
            Adjust(
                c + " (%)",
                -200,
                200,
                lambda v, j=i: self.mix_change(j, v),
                dec=2,
                colors=("#545a62", RGB[i]),
            )
            for i, c in enumerate("RGB")
        ]
        add(
            mixer,
            add(
                box(),
                label("效果", "muted"),
                (self.mixes, 1),
                button("对比", kind="link", fn=lambda: self.choose_effect(3)),
            ),
            self.channels,
            *self.mixers,
            add(box(), self.lock, None, self.sum),
        )
        balance = self.panel("balance", "色彩平衡", ("balance", "preserve_luma"))
        self.band = Segment({0: "全局", 1: "阴影", 2: "中间调", 3: "高光"}, self.select_balance)
        self.axes = [
            Adjust(n, -100, 100, lambda v, k=i: h.matrix("balance", self.balance, k, v), colors=col)
            for i, (n, col) in enumerate(
                [
                    ("青 − 红", ["#54d4ee", "#ef6667"]),
                    ("洋红 − 绿", ["#dd66d7", "#75da87"]),
                    ("黄 − 蓝", ["#edde64", "#688ffa"]),
                ]
            )
        ]
        self.luma = Toggle("保持明度", lambda v: h.grade(preserve_luma=v))
        add(balance, self.band, *self.axes, add(box(), label("保持明度"), None, self.luma))
        self.wheels = WheelGroup(h)
        add(self.panel("wheels", "颜色分级", ("wheels", "blending", "pivot")), self.wheels)
        hsl = self.panel("hsl", "颜色混合器", ("hsl",))
        names = ("红", "橙", "黄", "绿", "青", "蓝", "紫", "洋红")
        self.bands = Segment(dict(enumerate(names)), self.select_hue)
        for b, c in zip(
            self.bands.items.values(),
            (
                "#ff766f",
                "#efab60",
                "#e7df5d",
                "#69dc80",
                "#65e0db",
                "#80a4ff",
                "#cc8df6",
                "#ff80c3",
            ),
        ):
            b.setStyleSheet(f"QToolButton{{color:{c};padding:1px;font-size:12px}}")
        self.hsl = [
            Adjust(n, -100, 100, lambda v, k=i: h.matrix("hsl", self.hue, k, v))
            for i, n in enumerate(("色相", "饱和度", "明度"))
        ]
        add(hsl, self.bands, *self.hsl)

    def reset_curve(self):
        cur = self.curves.tabs.key
        if cur < 0:
            self.host.grade(regions=Grade().regions)
        else:
            self.host.array("curves", cur, Grade().curves[cur])

    def select_output(self, v):
        self.output = v
        self.sync()

    def select_hue(self, v):
        self.hue = v
        self.sync()

    def select_balance(self, v):
        self.balance = v
        self.sync()

    def apply_mix(self, name):
        if name in MIXERS:
            self.host.grade(mixer=MIXERS[name])
        else:
            self.lock.setChecked(False)
            self.sync()

    def mix_change(self, i, v):
        row = list(self.host.scene.cfg.grade.mixer[self.output])
        row[i] = v
        if self.lock.isChecked():
            j = 3 - i - self.output
            if j < 0 or j > 2 or i == self.output:
                return
            row[j] = max(-200, min(200, max(-100 - v, min(row[j], 300 - v))))
            row[self.output] = round(100 - row[j] - v, 3)
        self.host.array("mixer", self.output, tuple(row))

    def locked(self, checked):
        if checked:
            i = (self.output + 1) % 3
            self.mix_change(i, self.host.scene.cfg.grade.mixer[self.output][i])
        self.sync()

    def sync_adaptive(self):
        s = self.host.scene
        f = self.host.frame
        auto = self.host.current_frame() and not s.post and bool(f.report.get("smoothing"))
        self.adaptive_row.setVisible(bool(auto))
        self.adaptive.setChecked(s.cfg.auto_sigma)
        self.sigma.setEnabled(not auto or not s.cfg.auto_sigma)
        self.sigma.set(f.report["chroma_sigma_px"] if auto and s.cfg.auto_sigma else s.cfg.sigma)
        if auto:
            info = f.report["smoothing"]
            self.sigma.setToolTip(
                f"月盘直径约 {info['diameter_px']:.0f} px · 高频补偿 ×{info['sharpening_gain']:.2f}"
            )
        else:
            self.sigma.setToolTip("")

    def show_frame(self, frame):
        count = frame.report.get("selected_moons")
        lunar = []
        if frame.report.get("monochrome"):
            lunar.append("黑白素材")
        if frame.report.get("eclipse"):
            lunar.append("疑似血月" if frame.report["eclipse"] == "blood" else "疑似月偏食")
        if frame.report.get("detected_moons"):
            number = frame.report["settings"]["moon_index"]
            lunar.append(
                f"已处理 {count}/{frame.report['detected_moons']}"
                if number
                else f"全部 {count} 个月盘"
            )
        elif count is not None:
            lunar.append(f"已识别 {count} 个月盘" if count else "未确认，保留原图")
        self.moon_status.setText(" · ".join(lunar))
        self.moon_status.setVisible(bool(lunar))
        self.effect.setIcon(G.QIcon(thumbnail(frame.after, 86, 86)))
        self.curves.plot.counts = frame.counts
        self.curves.plot.update()

    def sync(self):
        s = self.host.scene
        cfg = s.cfg
        grade = cfg.grade
        loaded = bool(s.photos)
        self.undo.setEnabled(bool(self.host.past))
        self.redo.setEnabled(bool(self.host.future))
        self.save_look.setEnabled(loaded and s.enabled)
        self.enabled.setChecked(s.enabled)
        self.revert.setEnabled(loaded)
        self.defringe.setEnabled(loaded)
        self.defringe.setChecked(cfg.defringe)
        self.limb.choose(cfg.limb_mode)
        self.panels["edge"].setVisible(not s.post)
        for key, panel in self.panels.items():
            can = loaded and (key in ("effects", "edge", "base") or s.enabled)
            panel.body.setEnabled(can)
            if panel.reset:
                panel.reset.setEnabled(can)
        for item in (self.stretch_row, self.sigma, self.strength):
            item.setVisible(not s.post)
        multi = loaded and s.photos[self.host.index].moon_index >= 0
        self.moon_only.setEnabled(not multi)
        self.moon_only.setChecked(bool(multi or cfg.moon_only))
        self.moon_status.setVisible(loaded and bool(self.moon_status.text()))
        self.stretch.setChecked(cfg.stretch)
        self.sat.set(cfg.saturation)
        self.sat.track.reset = 10 if s.post else 60
        self.strength.set(cfg.strength * 100)
        self.sync_adaptive()
        self.levels.values = grade.levels
        self.levels.update()
        for b, v in zip(self.fields, grade.levels):
            b.set(v)
        for k, r in self.tones.items():
            r.set(getattr(grade, k))
        self.curves.sync()
        mix = next((k for k, m in MIXERS.items() if m == grade.mixer), "custom")
        summary = [PALETTES[cfg.palette], cfg.order]
        if cfg.invert != "none":
            summary.append(NEGATIVES[cfg.invert])
        if s.enabled and mix != "不混色":
            summary.append("自定义" if mix == "custom" else mix)
        self.effect.setText("   " + "  ·  ".join(summary) if loaded else "   选择照片后预览")
        self.effect.setToolTip("  ·  ".join(summary) + "   查看全部效果")
        self.mixes.choose(mix)
        row = grade.mixer[self.output]
        if abs(sum(row) - 100) > 0.001:
            self.lock.setChecked(False)
        for i, (r, v) in enumerate(zip(self.mixers, row)):
            r.set(v)
            r.setEnabled(not self.lock.isChecked() or i != self.output)
            r.track.reset = 10000 if i == self.output else 0
        self.sum.setText(f"合计 {sum(row):g}%")
        for r, v in zip(self.axes, grade.balance[self.balance]):
            r.set(v)
        self.luma.setChecked(grade.preserve_luma)
        self.wheels.sync()
        for r, v in zip(self.hsl, grade.hsl[self.hue]):
            r.set(v)
