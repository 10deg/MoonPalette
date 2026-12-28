"""Desktop window, document history and a single serialized image worker."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

from PySide6 import QtCore as C
from PySide6 import QtGui as G
from PySide6 import QtWidgets as W

from .. import APP_NAME, PROJECT_URL, WINDOW_TITLE
from ..files import output_extension
from ..partial import Calibration
from . import dialogs
from .document import (
    ALGORITHMS,
    DEFAULT,
    DEMO,
    MODELS,
    POST,
    BloodMoon,
    Engine,
    ImportChoice,
    Photo,
    Scene,
    recipe,
    save_json,
)
from .inspector import Inspector
from .ui import (
    Qt,
    Segment,
    add,
    box,
    button,
    combo,
    icon,
    label,
    scroll,
    separator,
    thumbnail,
    toolbar,
)
from .viewer import Viewer

IMAGES = "照片 (*.tif *.tiff *.png *.jpg *.jpeg *.TIF *.TIFF *.PNG *.JPG *.JPEG)"


class PhotoCard(W.QToolButton):
    """One filmstrip item with actions that don't select or pan the main image."""

    WIDTH = 156

    def __init__(self, host, index, can_pin):
        super().__init__()
        name = host.scene.photos[index].name
        self.setObjectName("photoCard")
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.WIDTH, 80)
        self.clicked.connect(lambda: host.jump(index) if host.index != index else None)

        grid = W.QGridLayout(self)
        grid.setContentsMargins(2, 2, 2, 2)
        grid.setSpacing(0)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(0, 1)
        self.image = label("", "filmImage")
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Ignored)
        self.image.setAttribute(Qt.WA_TransparentForMouseEvents)
        grid.addWidget(self.image, 0, 0, 1, 3)
        caption = label("", "filmName")
        caption.setText(caption.fontMetrics().elidedText(name, Qt.ElideMiddle, self.WIDTH - 40))
        caption.setAttribute(Qt.WA_TransparentForMouseEvents)
        caption.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        grid.addWidget(caption, 1, 0, 1, 2)

        def action(symbol, title, fn, row, column, kind, check=False):
            b = button(symbol=symbol, tip=title, fn=fn, kind=kind, check=check, sz=15)
            b.setFixedSize(24, 24)
            b.setAccessibleName(f"{title} · {name}")
            grid.addWidget(b, row, column, Qt.AlignTop)
            return b

        self.flag = None
        if can_pin:
            self.flag = action("flag", "设为参考图", lambda: host.pin(index), 0, 0, "flag", True)
        self.remove = action("close", "从照片栏移除", lambda: host.remove(index), 0, 2, "remove")
        self.info = action("info", "照片与处理信息", lambda: host.photo_info(index), 1, 2, "info")

    def set_reference(self, pinned):
        if self.flag is not None:
            self.flag.setChecked(pinned)
            tip = "取消参考图" if pinned else "设为参考图"
            self.flag.setToolTip(tip)
            self.flag.setAccessibleName(f"{tip} · {self.accessibleName()}")

    def set_image(self, pixels):
        pixmap = thumbnail(pixels, 2 * (self.WIDTH - 4), 104)
        pixmap.setDevicePixelRatio(2)
        self.image.setPixmap(pixmap)


class Window(W.QMainWindow):
    delivered = C.Signal(str, int, object)

    def __init__(self, storage=None):
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        self.storage = (
            Path(storage or C.QStandardPaths.writableLocation(C.QStandardPaths.AppConfigLocation))
            / "workspace.json"
        )
        source = self.storage
        # Read the previous Qt app directory once. Save only to the new location.
        if storage is None and source.parent.name == APP_NAME and not source.exists():
            source = source.parent.parent / "彩月调色盘" / source.name
        try:
            self.prefs = json.loads(source.read_text("utf8"))
            if not isinstance(self.prefs, dict):
                self.prefs = {}
        except (OSError, ValueError):
            self.prefs = {}
        self.scene = Scene()
        self.index = 0
        self.frame = None
        self.past = []
        self.future = []
        self.views = {}
        self.tray_open = False
        self.remember_scene()
        self.sequence = 0
        self.callbacks = {}
        self.worker = ThreadPoolExecutor(1, thread_name_prefix="moon-image")
        self.delivered.connect(self.done, Qt.QueuedConnection)
        self.engine = Engine(interactive=True)
        self.last_edit = 0
        self.last_key = None
        self.fit_next = True
        self.fast_preview = None
        self.focused = False
        self.side_open = True
        self.film_key = None
        self.film_index = None
        self.cards = []
        self.preview_timer = C.QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self.request_frame)
        self.splitter = W.QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(3)
        self.workspace = box(True, gap=0)
        self.workspace.setMinimumWidth(372)
        self.splitter.addWidget(self.workspace)
        self.setCentralWidget(self.splitter)
        self.viewer = Viewer(self, self.prefs)
        self.viewer.setSizePolicy(W.QSizePolicy.Expanding, W.QSizePolicy.Expanding)
        self.logo = button(
            symbol="logo", tip=f"打开 {APP_NAME} 的 GitHub 主页", fn=self.open_project, sz=29
        )
        self.logo.setStyleSheet("padding:0")
        self.more = button(symbol="down", tip="更多操作", fn=self.menu, sz=14)
        self.more.setStyleSheet("padding:0")
        self.more.setFixedWidth(18)
        self.open_file = button("导入照片", "open", tip="导入或更换照片  Ctrl+O", fn=self.choose)
        self.open_file.setStyleSheet("padding:2px 3px")
        self.add_file = button(symbol="plus", tip="追加照片", fn=lambda: self.choose(True))
        self.mode = Segment({False: "自动校色", True: "仅后期"}, self.switch)
        self.mode.setFixedWidth(151)
        self.setup = button(
            "自动校色设置", "tune", tip="自动校色设置", fn=self.setup_open, kind="small", sz=16
        )
        self.models = combo(MODELS, self.set_model)
        self.models.setToolTip("联合校色方案")
        self.models.setFixedWidth(113)
        self.busy = label("", "blue")
        self.busy.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        self.geo = button(
            "观测信息设置", "clock", tip="观测信息设置", fn=self.observations, kind="small", sz=15
        )
        self.hist_toggle = button("直方图", "hist", fn=self.toggle_hist, check=True, kind="small")
        self.viewer.hist.modeChanged.connect(self.sync_hist_toggle)
        self.sync_hist_toggle(self.viewer.hist.mode)
        self.tray_toggle = button(
            symbol="tray", tip="显示或收起照片栏", fn=self.toggle_tray, check=True
        )
        self.side_toggle = button(
            symbol="sidebar", tip="显示或收起调整栏", fn=self.toggle_side, check=True
        )
        self.layout_reset = button(
            symbol="layoutReset",
            tip="布局复位 · 恢复面板和直方图，保留照片调整",
            fn=self.reset_layout,
            kind="small",
            sz=18,
        )
        self.export_btn = button(
            "导出", "download", tip="导出图像  Ctrl+S", fn=self.export_dialog, kind="primary", sz=16
        )
        self.sep = separator()
        self.bar = toolbar(
            self.logo,
            self.more,
            self.open_file,
            self.add_file,
            self.sep,
            self.mode,
            self.models,
            self.setup,
            self.geo,
            (self.busy, 1),
            self.hist_toggle,
            self.tray_toggle,
            self.side_toggle,
            self.layout_reset,
            self.export_btn,
            margin=(7, 5, 8, 5),
            gap=4,
        )
        self.tray = box(True, kind="rail", margin=(9, 4, 9, 3), gap=1)
        self.strip = box(gap=8)
        self.strip_view = scroll(self.strip)
        self.strip_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.strip_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.strip_view.setFixedHeight(90)
        self.source_btn = button("复用参考图", kind="link", fn=self.jump_source)
        self.source_btn.setMaximumWidth(195)
        self.source_btn.hide()
        self.status = label("", "muted")
        self.status.setSizePolicy(W.QSizePolicy.Ignored, W.QSizePolicy.Preferred)
        add(
            self.tray,
            self.strip_view,
            add(
                box(),
                self.source_btn,
                (self.status, 1),
                button("追加", "plus", fn=lambda: self.choose(True), kind="small", sz=14),
            ),
        )
        self.tray.setFixedHeight(126)
        add(self.workspace, self.bar, (self.viewer, 1), self.tray)
        self.inspector = Inspector(self)
        self.inspector.setMaximumWidth(884)
        self.splitter.addWidget(self.inspector)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.splitterMoved.connect(self.remember_width)
        self.workspace.installEventFilter(self)
        self.splitter.handle(1).installEventFilter(self)
        self.setAcceptDrops(True)
        self.setMinimumSize(720, 480)
        area = W.QApplication.primaryScreen().availableSize()
        self.resize(min(1350, int(area.width() * 0.92)), min(900, int(area.height() * 0.93)))
        self.splitter.setSizes(
            [max(380, self.width() - self.prefs.get("width", 324)), self.prefs.get("width", 324)]
        )
        for short, call in (
            ("Ctrl+O", self.choose),
            ("Ctrl+I", self.photo_info),
            ("Ctrl+S", self.export_dialog),
            ("Ctrl+Z", self.undo),
            ("Ctrl+Y", self.redo),
            ("Ctrl+Shift+Z", self.redo),
            ("F11", self.focus_mode),
            ("Ctrl+0", self.viewer.fit),
            ("Ctrl+1", self.viewer.actual),
            ("Ctrl+=", lambda: self.viewer.scale(1.25)),
            ("Ctrl+-", lambda: self.viewer.scale(0.8)),
        ):
            G.QShortcut(G.QKeySequence(short), self, activated=call)
        self.sync()

    def eventFilter(self, obj, e):
        if obj is self.workspace and e.type() == C.QEvent.Resize:
            self.compact()
            C.QTimer.singleShot(0, self, self.update_status)
        if e.type() == C.QEvent.MouseButtonDblClick and obj is self.splitter.handle(1):
            self.splitter.setSizes([self.width() - 327, 324])
            self.remember_width()
            return True
        return super().eventFilter(obj, e)

    def remember_width(self, *_):
        if self.inspector.isVisible():
            self.prefs["width"] = self.inspector.width()

    def compact(self):
        w = self.workspace.width()
        s = self.scene
        many = len(s.photos) > 1
        loaded = bool(s.photos)
        automatic = loaded and not s.post
        tiny = w < 430
        icon_width = 28 if tiny else 32
        # A joint model also remains available inside the settings dialog.
        joint = many and automatic and w >= 1020
        space = w - (117 if joint else 0)
        for b, limit in [
            (self.setup, 778),
            (self.geo, 860),
            (self.hist_toggle, 918),
            (self.export_btn, 682),
        ]:
            b.setToolButtonStyle(
                Qt.ToolButtonTextBesideIcon if space >= limit else Qt.ToolButtonIconOnly
            )
            width = icon_width + 8 if b == self.export_btn else icon_width
            b.setFixedWidth(b.sizeHint().width() if space >= limit else width)
        self.logo.setFixedWidth(30 if tiny else 32)
        for b in (self.add_file, self.tray_toggle, self.side_toggle, self.layout_reset):
            b.setFixedWidth(icon_width)
        self.sep.setVisible(w >= 640)
        self.add_file.setVisible(loaded and w >= 640)
        short = loaded and w < 545
        self.mode.setFixedWidth(90 if short else 139)
        for key, name, brief in [(False, "自动校色", "自动"), (True, "仅后期", "后期")]:
            self.mode.items[key].setText(brief if short else name)
            self.mode.items[key].setToolTip(name if short else "")
        self.models.setVisible(joint)
        self.setup.setVisible(automatic)
        self.geo.setVisible(automatic)
        self.hist_toggle.setVisible(loaded)
        self.tray_toggle.setVisible(loaded)
        layout = self.bar.layout()
        layout.setContentsMargins(2 if tiny else 7, 5, 3 if tiny else 8, 5)
        layout.setSpacing(4 if w >= 602 else 1)
        # The filename uses the space left by the two groups of controls.
        used = layout.contentsMargins().left() + layout.contentsMargins().right()
        for i in range(layout.count()):
            b = layout.itemAt(i).widget()
            if b is not self.open_file and not b.isHidden():
                used += b.minimumWidth() + layout.spacing()
        room = min(260, w - used)
        name = s.photos[self.index].name if s.photos else "导入照片"
        self.open_file.setToolTip(f"{name} · 更换照片" if s.photos else "导入照片")
        self.open_file.setAccessibleName(self.open_file.toolTip())
        if room < 72 and loaded:
            self.open_file.setToolButtonStyle(Qt.ToolButtonIconOnly)
            self.open_file.setText(name.replace("&", "&&"))
            self.open_file.setFixedWidth(29)
            return
        metrics = self.open_file.fontMetrics()
        with_icon = room >= min(145, metrics.horizontalAdvance(name) + 32) or not s.photos
        self.open_file.setToolButtonStyle(
            Qt.ToolButtonTextBesideIcon if with_icon else Qt.ToolButtonTextOnly
        )
        padding = 32 if with_icon else 10
        title = metrics.elidedText(name, Qt.ElideMiddle, room - padding)
        self.open_file.setText(title.replace("&", "&&"))
        self.open_file.setFixedWidth(metrics.horizontalAdvance(title) + padding)

    def closeEvent(self, e):
        if "export" in self.callbacks:
            self.viewer.say("正在导出，完成后即可关闭")
            e.ignore()
            return
        self.closing = True
        self.remember_width()
        try:
            self.storage.parent.mkdir(exist_ok=True, parents=True)
            save_json(self.storage, self.prefs)
        except OSError:
            pass
        self.preview_timer.stop()
        self.worker.shutdown(wait=False, cancel_futures=True)
        super().closeEvent(e)

    def submit(self, key, fn, ok, fail=None):
        if key in self.callbacks:
            self.callbacks[key][1].cancel()
        self.sequence += 1
        n = self.sequence
        future = self.worker.submit(fn)
        self.callbacks[key] = (n, future, ok, fail)

        def signal(result):
            if not getattr(self, "closing", False):
                self.delivered.emit(key, n, result)

        future.add_done_callback(signal)

    def done(self, key, n, result):
        if key not in self.callbacks or self.callbacks[key][0] != n:
            return
        _, _, ok, fail = self.callbacks.pop(key)
        try:
            data = result.result()
        except Exception as exc:
            if fail:
                fail(str(exc))
            else:
                self.viewer.say(str(exc), True, 8400)
            return
        ok(data)

    def remember_scene(self):
        # Scenes are immutable. Keep the history for the last successful preview
        # until a new file or batch has actually been decoded and processed.
        self.last_good = (self.scene, self.index)
        self.last_history = (self.past.copy(), self.future.copy(), self.views.copy())
        self.last_tray_open = self.tray_open

    def current_frame(self):
        previous, index = self.last_good
        return self.frame is not None and (index, previous.photos, previous.post) == (
            self.index,
            self.scene.photos,
            self.scene.post,
        )

    def update_status(self):
        if "export" in self.callbacks:
            text = "正在导出…"
        elif "render" in self.callbacks:
            text = "正在处理…" if self.frame is None else "更新预览…"
        else:
            text = ""
        self.busy.setToolTip(text)
        self.busy.setText(
            self.busy.fontMetrics().elidedText(text, Qt.ElideMiddle, self.busy.width() - 2)
            if self.busy.width() >= 72
            else ""
        )
        self.export_btn.setEnabled(self.current_frame() and "export" not in self.callbacks)
        self.strip_view.setEnabled(self.last_good[0].photos == self.scene.photos)
        self.source_btn.setEnabled(self.current_frame())

    def request_frame(self):
        s = self.scene
        i = self.index
        if not s.photos:
            return
        # Do not let a stream of slider changes queue up expensive full renders.
        # Let the current worker finish, then render the newest state only.
        if "render" in self.callbacks:
            self.preview_timer.start(24)
            return
        engine = self.engine
        fast = bool(
            self.current_frame()
            and self.fast_preview != (s, i)
            and W.QApplication.mouseButtons() & Qt.LeftButton
        )
        self.fast_preview = (s, i) if fast else None
        if fast:
            self.preview_timer.start(110)

        def ready(f):
            if s != self.scene or self.index != i:
                if (
                    fast
                    and self.current_frame()
                    and s.photos == self.scene.photos
                    and self.index == i
                    and s.post == self.scene.post
                ):
                    self.viewer.set_frame(f)
                self.update_status()
                return
            self.remember_scene()
            self.frame = f
            self.viewer.set_frame(f, self.fit_next)
            self.fit_next = False
            self.inspector.show_frame(f)
            self.inspector.sync_adaptive()
            self.update_film()
            if self.viewer.message.text() in ("正在打开照片…", "正在自动校色…"):
                self.viewer.say("")
            self.update_status()

        def fail(reason):
            if s != self.scene or self.index != i:
                self.update_status()
                return
            self.scene, self.index = self.last_good
            self.preview_timer.stop()
            self.past, self.future, self.views = (items.copy() for items in self.last_history)
            self.last_key = None
            self.fit_next = False
            self.fast_preview = None
            self.tray_open = self.last_tray_open
            self.sync()
            if self.frame is not None:
                self.viewer.set_frame(self.frame)
                self.update_film()
            self.viewer.say(reason, True, 10000)
            self.update_status()

        def render():
            try:
                return engine.render(s, i, fast, not fast)
            except (BloodMoon, ImportChoice) as warning:
                return warning

        def checked(result):
            if not isinstance(result, (BloodMoon, ImportChoice)):
                return ready(result)
            if s != self.scene or self.index != i:
                self.update_status()
                return
            if isinstance(result, ImportChoice):
                choice = dialogs.import_choice(self, result)
                if choice is None:
                    engine.pending = {}
                    return fail("已取消导入")
                photos = list(s.photos)
                values = (
                    dict(moon_index=choice) if result.count else dict(mono_checked=result.key[1])
                )
                photos[result.index] = replace(photos[result.index], **values)
                self.scene = replace(s, photos=tuple(photos))
                if not result.count and choice:
                    self.switch(True)
                else:
                    self.refresh(True)
            elif dialogs.confirm_blood_moon(self, result):
                engine.approved.add(result.key)
                self.request_frame()
            else:
                engine.pending = {}
                fail("已取消导入，未处理疑似血月照片")

        self.submit("render", render, checked, fail)
        self.update_status()

    def refresh(self, now=False):
        if self.scene.photos:
            self.scene = self.scene.focus(self.index)
        self.sync()
        if self.scene.photos:
            if now:
                self.preview_timer.stop()
                self.request_frame()
            elif not self.preview_timer.isActive() or self.preview_timer.remainingTime() > 43:
                self.preview_timer.start(43)

    def sync(self):
        if self.scene.photos == self.last_good[0].photos:
            self.last_tray_open = self.tray_open
        self.compact()
        self.mode.select(self.scene.post)
        if self.models.count() > len(MODELS):
            self.models.removeItem(len(MODELS))
        if self.scene.algorithm not in MODELS:
            self.models.addItem(
                "研究 " + ALGORITHMS[self.scene.algorithm].split()[0], self.scene.algorithm
            )
        self.models.choose(self.scene.algorithm)
        self.inspector.sync()
        self.viewer.sync()
        self.inspector.setVisible(self.side_open and not self.focused)
        self.bar.setVisible(not self.focused)
        self.tray.setVisible(self.tray_open and bool(self.scene.photos) and not self.focused)
        self.tray_toggle.setChecked(self.tray_open)
        self.side_toggle.setChecked(self.side_open)
        if self.film_key and self.film_key[0] == self.scene.photos:
            for i, card in enumerate(self.cards):
                card.set_reference(self.scene.pin == i)
        self.update_status()

    def modify(self, key=None, **changes):
        target = replace(self.scene, **changes)
        if target == self.scene:
            return
        now = time.monotonic()
        if not key or self.last_key != key or now - self.last_edit > 0.55:
            self.past = (self.past + [self.scene])[-60:]
        self.last_key = key
        self.last_edit = now
        self.future = []
        self.scene = target
        self.refresh()

    def select_moon(self, number):
        if not self.current_frame() or self.frame.labels is None:
            return
        photos = list(self.scene.photos)
        photos[self.index] = replace(photos[self.index], moon_index=number)
        self.modify(photos=tuple(photos))

    def change(self, **changes):
        self.modify(key=tuple(changes), cfg=replace(self.scene.cfg, **changes))

    def grade(self, **changes):
        self.modify(
            key=tuple(changes),
            cfg=replace(self.scene.cfg, grade=replace(self.scene.cfg.grade, **changes)),
        )

    def array(self, name, index, value):
        array = list(getattr(self.scene.cfg.grade, name))
        array[index] = value
        self.grade(**{name: tuple(array)})

    def matrix(self, name, index, component, value):
        row = list(getattr(self.scene.cfg.grade, name)[index])
        row[component] = value
        self.array(name, index, tuple(row))

    def undo(self):
        if self.past:
            self.future.append(self.scene)
            self.scene = self.past.pop()
            self.last_key = None
            self.refresh()

    def redo(self):
        if self.future:
            self.past.append(self.scene)
            self.scene = self.future.pop()
            self.last_key = None
            self.refresh()

    def reset(self):
        cfg = self.scene.cfg
        default = POST if self.scene.post else DEFAULT
        from ..preview import appearance

        self.modify(cfg=appearance(cfg, default), enabled=True)

    def switch(self, post):
        s = self.scene
        if post == s.post:
            return
        self.views[s.post] = s
        other = self.views.get(post, Scene(s.photos, POST if post else DEFAULT))
        other = replace(other, photos=s.photos)
        if s.photos:
            other = other.focus(self.index)
        cfg = replace(
            other.cfg,
            grade=other.cfg.grade if s.target else s.cfg.grade,
            rotation=s.cfg.rotation,
            flip_x=s.cfg.flip_x,
            flip_y=s.cfg.flip_y,
            orientation="original" if s.cfg.rotation else other.cfg.orientation,
        )
        self.scene = replace(other, cfg=cfg, enabled=other.enabled if s.target else s.enabled)
        self.past = []
        self.future = []
        self.refresh(True)

    def choose(self, append=False):
        files, _ = W.QFileDialog.getOpenFileNames(
            self, "追加照片" if append else "导入照片", "", IMAGES
        )
        if files:
            self.open_files(files, append)

    def sample(self):
        self.open_files([DEMO])

    def open_files(self, files, append=False):
        if any(Path(f).suffix.lower() == ".json" for f in files):
            if len(files) == 1:
                self.import_report(files[0])
            else:
                self.viewer.say("请先打开原片，再单独拖入一份处理报告 JSON", True)
            return
        photos = list(self.scene.photos if append else [])
        first_new = len(photos)
        paths = {p.path for p in photos}
        for f in files:
            p = Photo.open(f)
            if p.path not in paths:
                photos.append(p)
                paths.add(p.path)
        if len(photos) == first_new:
            if first_new:
                self.viewer.say("照片已在工作区中")
            return
        self.index = first_new
        self.views = {}
        self.past = []
        self.future = []
        if append:
            self.scene = replace(
                self.scene,
                photos=tuple(photos),
                reference=None,
                cfg=replace(
                    self.scene.cfg, mode="post" if self.scene.post else "full", calibration=None
                ),
            )
        else:
            self.scene = Scene(tuple(photos), POST if self.scene.post else DEFAULT)
        self.tray_open = len(photos) > 1
        self.fit_next = True
        self.film_key = None
        self.viewer.turn.hide()
        self.viewer.say("正在打开照片…" if self.scene.post else "正在自动校色…", duration=0)
        self.refresh(True)

    def remove(self, i):
        photos = list(self.scene.photos)
        photos.pop(i)
        if not photos:
            self.preview_timer.stop()
            self.scene = Scene()
            self.frame = None
            self.index = 0
            self.past = []
            self.future = []
            self.views = {}
            self.tray_open = False
            self.clear_film()
            self.viewer.turn.hide()
            self.viewer.before = self.viewer.after = None
            self.viewer.hist.counts = None
            self.viewer.hist.reset_view()
            self.viewer.say("")
            self.inspector.effect.setIcon(icon("logo"))
            self.viewer.update()
            self.remember_scene()
            self.engine = Engine(interactive=True)
            self.sync()
            return
        pin = self.scene.pin
        self.index = max(0, min(self.index - (i < self.index), len(photos) - 1))
        self.scene = replace(
            self.scene,
            photos=tuple(photos),
            pin=pin - (i < pin) if pin is not None and pin != i and len(photos) > 1 else None,
        )
        self.past = []
        self.future = []
        self.views = {}
        self.fit_next = True
        self.tray_open = len(photos) > 1
        self.refresh(True)

    def jump(self, i):
        self.last_key = None
        self.index = i
        self.fit_next = True
        self.refresh(True)

    def jump_source(self):
        if self.frame:
            match = self.frame.report.get("source_match")
            if match:
                self.jump(match["index"])

    def pin(self, i):
        self.modify(pin=None if self.scene.pin == i else i)

    def photo_info(self, index=None):
        scene = self.scene
        if self.frame is None or self.last_good[0].photos != scene.photos:
            return
        i = self.index if index is None else index
        pending = self.callbacks.pop("photo-info", None)
        if pending:
            pending[1].cancel()
        if self.last_good == (scene, i):
            dialogs.information(self, i, self.frame.report)
            return
        engine = self.engine

        def report():
            processor, settings = engine.current(scene, i)
            return processor.report(settings)

        def show(doc):
            if self.scene == scene:
                dialogs.information(self, i, doc)

        self.submit("photo-info", report, show)

    def clear_film(self):
        self.film_key = self.film_index = None
        self.cards = []
        self.source_btn.hide()
        self.status.clear()
        self.status.setToolTip("")
        while self.strip.layout().count():
            prev = self.strip.layout().takeAt(0).widget()
            if prev:
                prev.hide()
                prev.deleteLater()

    def update_film(self):
        f = self.frame
        if f is None:
            return
        eligible = f.joint.get("indices", [])
        signature = (self.scene.photos, f.modes, eligible)
        rebuild = self.film_key != signature
        if rebuild:
            self.clear_film()
            self.film_key = signature
        match = f.report.get("source_match")
        self.source_btn.setVisible(bool(match))
        if match:
            name = self.scene.photos[match["index"]].name
            self.source_btn.setToolTip("转到原片  " + name)
            self.source_btn.setText(
                "复用 " + self.fontMetrics().elidedText(name, Qt.ElideMiddle, 140)
            )
        dims = f.report["size"]
        status = f"{self.index + 1} / {len(self.scene.photos)}     {dims[0]} × {dims[1]}"
        if f.joint.get("indices"):
            status += "   ·   " + ALGORITHMS[self.scene.algorithm]
        self.status.setText(status)
        self.status.setToolTip(f"{self.scene.photos[self.index].name}    {status}")
        if rebuild:
            for j, mode in enumerate(f.modes):
                card = PhotoCard(self, j, mode == "full" and j in eligible)
                add(self.strip, card)
                self.cards.append(card)
            add(self.strip, None)
            count = len(self.cards)
            self.strip.setMinimumWidth(
                count * PhotoCard.WIDTH + (count - 1) * self.strip.layout().spacing()
            )
        for j, card in enumerate(self.cards):
            card.setChecked(j == self.index)
            card.set_reference(self.scene.pin == j)
            if f.strip:
                card.set_image(f.strip[j])
            elif j == self.index:
                card.set_image(f.after)
        if rebuild or self.film_index != self.index:
            self.film_index = self.index
            C.QTimer.singleShot(0, self, self.reveal_card)

    def reveal_card(self):
        if self.index < len(self.cards):
            self.strip_view.ensureWidgetVisible(self.cards[self.index], 8, 0)

    def set_model(self, k):
        if k in ("mixture", "contrast") and any(
            not p.when
            for i, p in enumerate(self.scene.photos)
            if self.frame is None or i >= len(self.frame.modes) or self.frame.modes[i] == "full"
        ):
            self.observations(algorithm=k)
            self.models.choose(self.scene.algorithm)
            return
        self.modify(algorithm=k)

    def toggle_side(self):
        self.side_open = not self.side_open
        self.sync()

    def toggle_tray(self):
        self.tray_open = not self.tray_open
        self.sync()
        if self.tray_open:
            self.reveal_card()

    def focus_mode(self):
        self.focused = not self.focused
        self.viewer.enlarge.setIcon(icon("shrink" if self.focused else "enlarge"))
        self.viewer.enlarge.setToolTip("恢复工作区" if self.focused else "展开画面  F11")
        self.sync()

    def toggle_hist(self):
        graph = self.viewer.hist
        graph.set_mode("open" if graph.mode == "hidden" else "hidden")

    def sync_hist_toggle(self, mode):
        self.hist_toggle.setChecked(mode != "hidden")
        tip = "显示直方图" if mode == "hidden" else "隐藏直方图"
        self.hist_toggle.setToolTip(tip)
        self.hist_toggle.setAccessibleName(tip)

    def open_project(self):
        if not G.QDesktopServices.openUrl(C.QUrl(PROJECT_URL)):
            self.viewer.say(f"无法打开浏览器，请访问 {PROJECT_URL}")

    def menu(self):
        m = W.QMenu(self)
        m.addAction("导入照片…", self.choose)
        m.addAction("追加照片…", lambda: self.choose(True))
        m.addAction("试用示例文件", self.sample)
        if self.scene.photos:
            m.addSeparator()
            m.addAction("导入处理报告 JSON…", self.load_report)
            m.addAction("照片与处理信息", lambda: self.photo_info())
            m.addAction("观测信息设置", self.observations)
            if not self.scene.post:
                m.addAction("自动校色设置", self.setup_open)
                if self.current_frame():
                    m.addAction(
                        "联合校准研究与采样检查"
                        if self.frame.joint.get("indices")
                        else "校色与采样检查",
                        lambda: dialogs.present(dialogs.Inspection(self)),
                    )
                m.addAction("保存整月校色参数…", lambda: self.export("calibration"))
                m.addAction("载入整月校色参数…", self.load_calibration)
                if self.scene.cfg.calibration:
                    m.addAction(
                        "取消复用整月参数", lambda: self.change(calibration=None, mode="full")
                    )
            m.addAction("收起照片栏" if self.tray_open else "展开照片栏", self.toggle_tray)
            m.addAction("移除当前照片", lambda: self.remove(self.index))
        m.addSeparator()
        m.addAction(
            "显示直方图" if self.viewer.hist.mode == "hidden" else "隐藏直方图", self.toggle_hist
        )
        m.addAction("布局复位", self.reset_layout)
        m.addAction(f"关于 {APP_NAME}", lambda: dialogs.about(self))
        m.exec(self.more.mapToGlobal(C.QPoint(0, self.more.height() + 3)))

    def reset_layout(self):
        dock = self.inspector
        dock.order = list(dock.panels)
        self.prefs.pop("order", None)
        self.prefs.pop("expanded", None)
        for k, p in dock.panels.items():
            p.anim.stop()
            p.open = k in ("effects", "edge", "base", "tone")
            p.finish()
        dock.edit.setChecked(False)
        dock.toggle_order()
        self.viewer.hist.reset_layout()
        self.side_open = True
        self.tray_open = len(self.scene.photos) > 1
        self.sync()
        self.splitter.setSizes([self.width() - 327, 324])
        self.remember_width()
        dock.arrange()
        for area in dock.scrollers:
            area.verticalScrollBar().setValue(0)

    def load_calibration(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "载入整月校色参数", "", "参数 (*.json)")
        if path:
            try:
                self.change(mode="partial", calibration=Calibration.load(path))
            except Exception as exc:
                self.viewer.say(str(exc), True)

    def presets(self):
        m = W.QMenu(self)
        m.addAction("保存后期预设…", self.save_preset)
        m.addAction("载入后期预设…", self.load_preset)
        m.addAction("导入处理报告 JSON…", self.load_report)
        m.addSeparator()
        m.addAction("存为我的配色…", self.save_look)
        m.addAction("管理我的配色…", lambda: dialogs.manage_looks(self))
        m.exec(self.inspector.preset.mapToGlobal(C.QPoint(0, 31)))

    def load_report(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "导入处理报告", "", "处理报告 (*.json)")
        if path:
            self.import_report(path)

    def import_report(self, path):
        if not self.current_frame():
            self.viewer.say("请先打开对应的原片，等预览完成后再导入处理报告", True)
            return
        scene, i, engine = self.scene, self.index, self.engine

        def apply(result):
            if self.scene != scene or self.index != i:
                self.viewer.say("工作区已更改，未应用报告")
                return
            target, message = result
            self.views.clear()
            self.modify(
                photos=target.photos,
                cfg=target.cfg,
                enabled=target.enabled,
                saved=target.saved,
                target=target.target,
                algorithm=target.algorithm,
                pin=target.pin,
                reference=target.reference,
            )
            self.viewer.say(message, duration=7000)

        self.submit("restore", lambda: engine.restore_report(scene, i, path), apply)

    def save_preset(self):
        path, _ = W.QFileDialog.getSaveFileName(
            self, "保存后期预设", "后期预设.json", "预设 (*.json)"
        )
        if path:
            try:
                self.scene.check_destination(path)
                save_json(path, self.scene.preset())
                self.viewer.say("已保存后期预设")
            except Exception as exc:
                self.viewer.say(str(exc), True)

    def load_preset(self):
        path, _ = W.QFileDialog.getOpenFileName(self, "载入后期预设", "", "预设 (*.json)")
        if path:
            try:
                self.modify(cfg=self.scene.restore(path).cfg, enabled=True)
            except Exception as exc:
                self.viewer.say(str(exc), True)

    def save_look(self):
        name, ok = W.QInputDialog.getText(self, "存为我的配色", "配色名称")
        if ok and name.strip():
            items = self.prefs.setdefault("looks", [])
            name = name.strip()[:32]
            if any(row["name"] == name for row in items):
                self.viewer.say("已有同名配色", True)
                return
            items.insert(0, recipe(name, self.scene.cfg))
            self.viewer.say("已保存配色  " + name)

    def observations(self, direction=None, algorithm=None):
        dialogs.observations(self, direction, algorithm)

    def setup_open(self):
        dialogs.setup(self)

    def effects(self, k=0):
        dialogs.present(dialogs.Gallery(self, k))

    def edge(self):
        dialogs.present(dialogs.Edge(self))

    def export_dialog(self):
        if self.current_frame() and "export" not in self.callbacks:
            dialogs.export_dialog(self)

    def export(self, kind, *, bits=None):
        fmt = kind.removeprefix("current-")
        ext = {"report": "json", "calibration": "json", "csv": "csv", "png": "png"}.get(
            fmt, "zip" if kind.startswith(("zip-", "separate-")) else "tif"
        )
        if fmt in ("mask", "cutout", "original", "jpg", "jpeg"):
            ext = output_extension(fmt, self.frame.report["cutout_format"])
        name = self.scene.photos[self.index].path.stem
        number = self.scene.photos[self.index].moon_index
        if number > 0 and not kind.startswith("zip-"):
            name += (
                f"_月盘{number}"
                if kind.startswith("current-")
                else ("_逐盘" if kind.startswith("separate-") else "_合并")
            )
        title = {
            "report": "处理报告",
            "calibration": "整月参数",
            "csv": "联合校色数据",
            "mask": "月面蒙版",
            "cutout": "彩月透明底",
            "original": "原片月亮透明底",
        }.get(fmt, "彩月")
        path, _ = W.QFileDialog.getSaveFileName(
            self, "导出" + title, name + "_" + title + "." + ext, f"{ext.upper()} (*.{ext})"
        )
        if not path:
            return
        if not Path(path).suffix:
            path += "." + ext
        s = self.scene
        i = self.index

        def finish(result, error=False):
            self.viewer.say(result if error else "已导出  " + Path(result).name, error)
            self.update_status()

        engine = self.engine
        self.submit(
            "export",
            lambda: engine.export(s, i, path, kind, bits=bits),
            finish,
            lambda reason: finish(reason, True),
        )
        self.update_status()
        self.viewer.say("正在导出…", duration=0)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            if self.viewer.turn.isVisible():
                self.viewer.turn.hide()
                self.viewer.arrange()
            elif self.focused:
                self.focus_mode()
        elif e.key() == Qt.Key_Space:
            self.viewer.peek = True
            self.viewer.update()
        elif e.key() in (Qt.Key_Left, Qt.Key_Right) and len(self.scene.photos) > 1:
            self.jump((self.index + (-1 if e.key() == Qt.Key_Left else 1)) % len(self.scene.photos))
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space:
            self.viewer.peek = False
            self.viewer.update()
        else:
            super().keyReleaseEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [v.toLocalFile() for v in e.mimeData().urls() if v.isLocalFile()]
        if paths:
            self.open_files(paths, bool(e.modifiers() & Qt.ShiftModifier))
            e.acceptProposedAction()
