"""URVideoPlayer: plays anything, sharpens it to your screen, and saves videos from links."""
import ctypes
import os
import random
import subprocess
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtCore import (QByteArray, QEvent, QPoint, QProcess, QSize, Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import (QAction, QActionGroup, QColor, QCursor, QDesktopServices, QIcon, QKeySequence, QPalette,
                           QPixmap, QShortcut)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSlider, QStackedWidget,
                               QToolButton, QVBoxLayout, QWidget)

from core import (APP, AUDIO_EXT, FFMPEG, MEDIA_EXT, REPO, ROOT, STORE, SUB_EXT, VERSION, VIDEO_EXT, WIN, Settings, ext,
                  fmt, is_url, list_gpus, log, natural)
from jobs import QUALITIES, TARGETS, Converter, Downloads, Resolver
from player import Player
from widgets import ACCENT, BAD, DIM, LINE, QSS, Elided, Preview, SeekBar, button, icon

MODES = [("auto", "Auto, best your GPU can sustain"), ("rtx", "RTX Super Resolution (NVIDIA)"),
         ("max", "AI for film, large model"), ("high", "AI for film, lighter"), ("fast", "AI, fastest"), ("anime", "AI for anime"),
         ("light", "Sharp scaling, no AI"), ("off", "Off, show the original")]


def col(*ws, m=(0, 0, 0, 0), s=8):
    l = QVBoxLayout()
    l.setContentsMargins(*m)
    l.setSpacing(s)
    fill(l, ws)
    return l


def row(*ws, m=(0, 0, 0, 0), s=6):
    l = QHBoxLayout()
    l.setContentsMargins(*m)
    l.setSpacing(s)
    fill(l, ws)
    return l


def fill(l, ws):
    for w in ws:
        if w is None:
            l.addStretch(1)
        elif isinstance(w, tuple):
            l.addWidget(w[0], w[1])
        elif isinstance(w, QWidget):
            l.addWidget(w)
        else:
            l.addLayout(w)


def label(text, name="", wrap=False):
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


class Video(QWidget):
    """The native window mpv draws into."""
    clicked, double, wheel, menu = Signal(), Signal(), Signal(int), Signal(QPoint)

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAutoFillBackground(True)
        p = self.palette()
        p.setColor(QPalette.ColorRole.Window, QColor("black"))
        self.setPalette(p)
        self.setMouseTracking(True)
        self.single = QTimer(self, singleShot=True, interval=220, timeout=self.clicked.emit)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not getattr(self, "_dbl", False):
            self.single.start()
        self._dbl = False

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._dbl = True
            self.single.stop()
            self.double.emit()

    def wheelEvent(self, e):
        self.wheel.emit(1 if e.angleDelta().y() > 0 else -1)

    def contextMenuEvent(self, e):
        self.menu.emit(e.globalPos())

    def let_mouse_through(self):
        """Disabled child windows hand their mouse input to the parent, which is us."""
        if WIN:
            proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

            def each(h, _):
                if ctypes.windll.user32.IsWindowEnabled(ctypes.c_void_p(h)):
                    ctypes.windll.user32.EnableWindow(ctypes.c_void_p(h), False)
                return True
            ctypes.windll.user32.EnumChildWindows(ctypes.c_void_p(int(self.winId())), proto(each), None)


class LinkBar(QWidget):
    play, download = Signal(str), Signal(str, str)

    def __init__(self, settings, stacked=False):
        super().__init__()
        self.settings = settings
        self.edit = QLineEdit(placeholderText="Paste a video link")
        self.edit.setClearButtonEnabled(True)
        self.edit.setAccessibleName("Video link")
        self.quality = QComboBox()
        self.quality.setAccessibleName("Download quality")
        for k, t in QUALITIES:
            self.quality.addItem(t, k)
        self.quality.setCurrentIndex(max(0, self.quality.findData(settings["quality"])))
        self.quality.currentIndexChanged.connect(
            lambda *_: settings.__setitem__("quality", self.quality.currentData()))
        self.dl = QPushButton("Download")
        self.dl.setObjectName("primary")
        self.pl = QPushButton("Play")
        self.hint = label("", "dim", True)
        self.hint.hide()
        self.dl.clicked.connect(lambda: self._go(True))
        self.pl.clicked.connect(lambda: self._go(False))
        self.edit.returnPressed.connect(lambda: self._go(True))
        self.edit.textChanged.connect(lambda *_: self.hint.hide())
        if stacked:
            self.setLayout(col(self.edit, self.quality, row((self.dl, 1), self.pl), self.hint))
        else:
            self.setLayout(col(row((self.edit, 1), self.quality, self.dl, self.pl), self.hint))

    def _go(self, dl):
        u = self.edit.text().strip()
        if u and "://" not in u and "." in u and " " not in u:
            u = "https://" + u
        if not is_url(u):
            self.hint.setText("Paste a full link, like https://example.com/video")
            self.hint.show()
            return
        self.edit.clear()
        if dl:
            self.download.emit(u, self.quality.currentData())
        else:
            self.play.emit(u)


class JobRow(QFrame):
    def __init__(self, job, win):
        super().__init__()
        self.job, self.win = job, win
        self.title, self.note = Elided(), Elided()
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.bar.setFixedHeight(4)
        self.a, self.b = button("x", "Cancel", self._a, 16), button("folder-open", "Show in folder", self._b, 16)
        self.setLayout(col(row((self.title, 1), self.b, self.a, s=0), self.bar, self.note, m=(0, 6, 0, 8), s=4))
        self.refresh()

    def refresh(self):
        j = self.job
        self.title.setText(j.title)
        self.title.setToolTip(j.title)
        self.note.setText(j.note)
        self.note.setToolTip(j.note)
        self.note.setStyleSheet(f"color:{BAD if j.state == 'failed' else DIM}")
        self.bar.setVisible(j.state in ("running", "waiting"))
        self.bar.setStyleSheet(f"QProgressBar{{background:{LINE};border:none;border-radius:2px}}"
                               f"QProgressBar::chunk{{background:{ACCENT};border-radius:2px}}")
        self.bar.setValue(int(j.pct * 10))
        live = j.state in ("running", "waiting")
        self.a.setIcon(icon("x" if live else "play" if j.state == "done" else "refresh-cw"))
        self.a.setToolTip("Cancel" if live else "Play" if j.state == "done" else "Try again")
        self.b.setVisible(j.state == "done")

    def _a(self):
        j, w = self.job, self.win
        src = w.downloads if j.kind == "download" else w.converter
        if j.state == "done":
            w.open_paths(getattr(j, "files", None) or [j.path])
        elif j.state in ("running", "waiting"):
            if j.kind == "convert":
                src.stop(j)
            else:
                j.cancel = True
                if j.state == "waiting":
                    j.state, j.note = "cancelled", "Cancelled"
                else:
                    j.note = "Cancelling"
        else:
            src.retry(j)
        self.refresh()

    def _b(self):
        reveal(self.job.path)


def reveal(path):
    if WIN:
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


class JobList(QScrollArea):
    def __init__(self, win, empty):
        super().__init__()
        self.win, self.rows = win, {}
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.empty = label(empty, "dim", True)
        w = QWidget(objectName="jobs")
        self.l = col(self.empty, None, s=0, m=(0, 0, 8, 0))
        w.setLayout(self.l)
        self.setWidget(w)

    def update_job(self, j):
        if j.id not in self.rows:
            self.empty.hide()
            self.rows[j.id] = JobRow(j, self.win)
            self.l.insertWidget(0, self.rows[j.id])
        self.rows[j.id].refresh()


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("URVideoPlayer")
        self.setAcceptDrops(True)
        self.setMinimumSize(560, 380)
        self.settings = Settings()
        self.gpus = list_gpus()
        self.queue, self.index, self.shuffle, self.loop = [], -1, False, "off"
        self.current, self.token, self.fullscreen, self.mini = None, 0, False, None
        self.errors = 0
        self.downloads = Downloads(self.settings)
        self.converter = Converter(self.settings, self.gpus)
        self.resolver = Resolver()
        self._build()
        self.player = Player(self.video.winId(), self.gpus, self.settings)
        self._wire()
        self._shortcuts()
        self._load_recent()
        if not self.restoreGeometry(QByteArray.fromHex(self.settings["geometry"].encode())):
            a = QApplication.primaryScreen().availableGeometry()
            w, h = min(1180, int(a.width() * .85)), min(740, int(a.height() * .82))
            self.setGeometry(a.x() + (a.width() - w) // 2, a.y() + (a.height() - h) // 2, w, h)
        self.tick = QTimer(self, interval=150, timeout=self._tick)
        self.tick.start()
        self.saver = QTimer(self, interval=10000, timeout=self._remember)
        self.saver.start()
        self._cursor, self._moved = QPoint(), time.monotonic()
        self._screen_changed()

    # ---------------------------------------------------------------- layout
    def _build(self):
        self.video = Video()
        self.stack = QStackedWidget()
        self.stack.addWidget(self._home())
        self.stack.addWidget(self.video)
        self.controls = self._controls()
        self.panel = self._panel()
        left = QWidget()
        self.left = col((self.stack, 1), self.controls, s=0)
        left.setLayout(self.left)
        c = QWidget()
        c.setLayout(row((left, 1), self.panel, s=0))
        self.setCentralWidget(c)
        self.overlay = QWidget(self, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint, objectName="overlay")
        self.overlay.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.overlay.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.overlay.setLayout(col())
        self.preview = Preview(self)
        self.controls.hide()
        self.panel.hide()

    def _home(self):
        w = QWidget(objectName="home")
        self.home_link = LinkBar(self.settings)
        self.recent = QListWidget()
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.recent.itemActivated.connect(self._recent_clicked)
        self.recent.itemClicked.connect(self._recent_clicked)
        self.recent_head = label("Continue watching", "section")
        op, fo = QPushButton("  Open files"), QPushButton("  Open folder")
        for b, i, s in ((op, "film", self.open_dialog), (fo, "folder-open", self.open_folder)):
            b.setIcon(icon(i))
            b.clicked.connect(lambda _=0, s=s: s())
        more = button("settings", "Settings", None)
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more.setMenu(self._settings_menu())
        show = button("download", "Downloads and conversions", lambda: self.show_panel(1))
        inner = QWidget()
        inner.setMaximumWidth(760)
        inner.setLayout(col(
            row(label("Play or save any video", "h1"), None, show, more),
            label("Drop a file here, or paste a link with Ctrl+V.", "dim"),
            self.home_link, row(op, fo, None), self.recent_head, (self.recent, 1),
            m=(28, 40, 28, 20), s=14))
        w.setLayout(row((inner, 1)))
        w.layout().setAlignment(Qt.AlignmentFlag.AlignHCenter)
        return w

    def _controls(self):
        w = QWidget(objectName="controls")
        self.seek = SeekBar()
        self.b_play = button("play", "Play or pause (Space)", lambda: self.toggle_pause(), 22)
        self.b_mute = button("volume-2", "Mute (M)", lambda: self.player.cmd("cycle", "mute"))
        self.vol = QSlider(Qt.Orientation.Horizontal, maximum=200)
        self.vol.setFixedWidth(96)
        self.vol.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.vol.setAccessibleName("Volume")
        self.time = label("0:00 / 0:00", "time")
        self.chip = QToolButton(objectName="chip", text="")
        self.chip.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.chip.setMenu(self._menu(self._fill_upscale))
        self.chip.setFocusPolicy(Qt.FocusPolicy.TabFocus)

        def pop(i, tip, filler):
            b = button(i, tip)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            b.setMenu(self._menu(filler))
            return b
        self.b_full = button("maximize", "Full screen (F)", self.toggle_full)
        self.extra = [
            pop("captions", "Subtitles", self._fill_subs), pop("audio-lines", "Audio", self._fill_audio),
            pop("gauge", "Speed", self._fill_speed), pop("sliders-horizontal", "Picture and more", self._fill_more),
            button("picture-in-picture-2", "Mini player (P)", self.toggle_mini),
            button("list-video", "Queue, downloads, conversions (Q)", self.toggle_panel)]
        w.setLayout(col(self.seek, row(
            button("skip-back", "Previous (Page Up)", self.prev), self.b_play,
            button("skip-forward", "Next (Page Down)", lambda: self.next(True)), self.b_mute, self.vol, self.time,
            None, self.chip, *self.extra, self.b_full, s=2), m=(14, 6, 14, 8), s=2))
        return w

    def _panel(self):
        w = QWidget(objectName="panel")
        w.setFixedWidth(360)
        self.tabs, self.pages = [], QStackedWidget()
        tabrow = row(m=(16, 0, 8, 0), s=14)
        for i, t in enumerate(("Queue", "Downloads", "Convert")):
            b = QPushButton(t, objectName="tab", checkable=True, autoExclusive=True)
            b.clicked.connect(lambda _=0, i=i: self.show_panel(i))
            self.tabs.append(b)
            tabrow.addWidget(b)
        tabrow.addStretch(1)
        tabrow.addWidget(button("x", "Close panel", lambda: self.panel.hide(), 17))

        # queue
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(lambda it: self.play_index(self.list.row(it)))
        self.list.model().rowsMoved.connect(self._reordered)
        self.b_shuffle = button("shuffle", "Shuffle", self._toggle_shuffle)
        self.b_shuffle.setCheckable(True)
        self.b_loop = button("repeat", "Repeat: off", self._cycle_loop)
        self.b_loop.setCheckable(True)
        q = QWidget()
        q.setLayout(col((self.list, 1), row(
            button("plus", "Add files", self.add_dialog), button("trash-2", "Remove selected (Del)", self._remove), None,
            self.b_shuffle, self.b_loop), m=(10, 10, 10, 10)))
        # downloads
        self.panel_link = LinkBar(self.settings, True)
        self.c_auto = QCheckBox("Convert each download to the highest resolution")
        self.c_auto.setChecked(self.settings["autoconvert"])
        self.c_auto.toggled.connect(lambda v: self.settings.__setitem__("autoconvert", v))
        self.folder = Elided(self.settings["folder"], Qt.TextElideMode.ElideMiddle)
        self.folder.setObjectName("dim")
        self.dl_list = JobList(self, "Downloads appear here.")
        d = QWidget()
        d.setLayout(col(self.panel_link, self.c_auto, row(
            (self.folder, 1), button("folder-open", "Change download folder", self.pick_folder, 16)),
            (self.dl_list, 1), m=(16, 16, 16, 10), s=12))
        # convert
        self.target, self.look = QComboBox(), QComboBox()
        for k, t in TARGETS:
            self.target.addItem(t, k)
        for k, t in (("film", "AI model for film and real footage"), ("anime", "AI model for anime")):
            self.look.addItem(t, k)
        for cb, key in ((self.target, "target"), (self.look, "look")):
            cb.setCurrentIndex(max(0, cb.findData(self.settings[key])))
            cb.currentIndexChanged.connect(lambda *_, cb=cb, key=key: self.settings.__setitem__(key, cb.currentData()))
        self.b_conv = QPushButton("Convert this video", objectName="primary")
        self.b_conv.clicked.connect(self.convert_current)
        pick = QPushButton("Choose files")
        pick.clicked.connect(self.convert_dialog)
        self.cv_list = JobList(self, "Conversions appear here.")
        c = QWidget()
        c.setLayout(col(
            label("Playback is already upscaled live. Convert only when you want a 4K file to keep or share. "
                  "The original is never changed.", "dim", True),
            self.target, self.look, row((self.b_conv, 1), pick), (self.cv_list, 1), m=(16, 16, 16, 10), s=12))
        for p in (q, d, c):
            self.pages.addWidget(p)
        w.setLayout(col(tabrow, (self.pages, 1), s=0))
        return w

    def _wire(self):
        p = self.player
        p.prop.connect(self._prop)
        p.ended.connect(self._ended)
        p.loaded.connect(self._loaded)
        p.upscale_changed.connect(self._chip)
        p.start()
        self.seek.sought.connect(p.seek)
        self.seek.hovered.connect(self._hover)
        self.vol.setValue(self.settings["volume"])
        self.vol.valueChanged.connect(self._set_volume)
        self.video.clicked.connect(self.toggle_pause)
        self.video.double.connect(self.toggle_full)
        self.video.wheel.connect(lambda d: self.vol.setValue(self.vol.value() + 5 * d))
        self.video.menu.connect(self._context)
        for lb in (self.home_link, self.panel_link):
            lb.play.connect(lambda u: self.play_items([dict(path=u, title=u)]))
            lb.download.connect(self.download)
        self.resolver.ready.connect(self._resolved)
        self.resolver.failed.connect(self._resolve_failed)
        self.downloads.changed.connect(self.dl_list.update_job)
        self.downloads.finished.connect(self._download_done)
        self.converter.changed.connect(self.cv_list.update_job)
        self.thumb, self.thumbs, self.thumb_want = None, {}, None
        self.thumb_wait = QTimer(self, singleShot=True, interval=90, timeout=self._grab_thumb)

    def _shortcuts(self):
        p = self.player
        keys = {
            "Space": self.toggle_pause, "K": self.toggle_pause, "F": self.toggle_full, "F11": self.toggle_full,
            "M": lambda: p.cmd("cycle", "mute"), "Left": lambda: self.skip(-5), "Right": lambda: self.skip(5),
            "J": lambda: self.skip(-10), "L": lambda: self.skip(10), "Ctrl+Left": lambda: self.skip(-60),
            "Ctrl+Right": lambda: self.skip(60), "Up": lambda: self.vol.setValue(self.vol.value() + 5),
            "Down": lambda: self.vol.setValue(self.vol.value() - 5), "PgUp": self.prev,
            "PgDown": lambda: self.next(True), ".": lambda: p.cmd("frame-step"), ",": lambda: p.cmd("frame-back-step"),
            "]": lambda: self._speed(round(p.get("speed", 1) + .1, 2)),
            "[": lambda: self._speed(round(max(.1, p.get("speed", 1) - .1), 2)), "Backspace": lambda: self._speed(1),
            "S": self.screenshot, "V": lambda: p.cmd("cycle", "sub"), "B": lambda: p.cmd("cycle", "audio"),
            "Z": lambda: self._delay("sub-delay", -.1), "X": lambda: self._delay("sub-delay", .1),
            "A": self._ab, "P": self.toggle_mini, "Q": self.toggle_panel, "U": self._toggle_upscale,
            "Ctrl+O": self.open_dialog, "Ctrl+Shift+O": self.open_folder, "Ctrl+L": self.focus_link,
            "Ctrl+V": self.paste, "Home": lambda: p.seek(0), "Delete": self._remove,
            "I": lambda: p.cmd("script-binding", "stats/display-stats-toggle"), "Escape": self._escape}
        self.keys = []
        for k, f in keys.items():
            s = QShortcut(QKeySequence(k), self, activated=f)
            s.setContext(Qt.ShortcutContext.ApplicationShortcut)
            self.keys.append(s)
        QApplication.instance().focusChanged.connect(self._focus)

    def _focus(self, _old, new):
        typing = isinstance(new, QLineEdit)
        for s in self.keys:
            s.setEnabled(not typing or s.key().toString() == "Esc")

    # ---------------------------------------------------------------- menus
    def _menu(self, filler):
        m = QMenu(self)
        m.aboutToShow.connect(lambda: (m.clear(), filler(m)))
        return m

    def _choice(self, m, g, text, on, fn):
        a = QAction(text, m, checkable=True, checked=on)
        g.addAction(a)
        m.addAction(a)
        a.triggered.connect(lambda *_: fn())

    def _fill_upscale(self, m):
        g = QActionGroup(m)
        rtx = bool(self.gpus and self.gpus[0].rtx)
        for k, t in MODES:
            if k != "rtx" or rtx:
                self._choice(m, g, t, self.settings["upscale"] == k, lambda k=k: self.player.set_mode(k))
        m.addSeparator()
        m.addAction("Convert this video to a file").triggered.connect(lambda: self.show_panel(2))

    def _tracks(self, kind):
        return [t for t in self.player.get("track-list") or [] if t.get("type") == kind and not t.get("albumart")]

    def _fill_tracks(self, m, kind, prop):
        g = QActionGroup(m)
        ts = self._tracks(kind)
        self._choice(m, g, "Off", not any(t.get("selected") for t in ts), lambda: self.player.set(prop, "no"))
        for t in ts:
            name = "  ".join(str(x) for x in (t.get("lang", "").upper(), t.get("title"), t.get("codec")) if x)
            self._choice(m, g, name or f"Track {t['id']}", bool(t.get("selected")),
                         lambda t=t: self.player.set(prop, t["id"]))

    def _fill_subs(self, m):
        self._fill_tracks(m, "sub", "sid")
        m.addSeparator()
        m.addAction("Load subtitle file").triggered.connect(lambda: self.load_track(True))
        m.addAction("Show earlier by 0.1 s  (Z)").triggered.connect(lambda: self._delay("sub-delay", -.1))
        m.addAction("Show later by 0.1 s  (X)").triggered.connect(lambda: self._delay("sub-delay", .1))
        m.addAction("Bigger text").triggered.connect(lambda: self.player.cmd("add", "sub-scale", .1))
        m.addAction("Smaller text").triggered.connect(lambda: self.player.cmd("add", "sub-scale", -.1))

    def _fill_audio(self, m):
        self._fill_tracks(m, "audio", "aid")
        m.addSeparator()
        m.addAction("Load audio file").triggered.connect(lambda: self.load_track(False))
        a = m.addAction("Even out loud and quiet parts")
        a.setCheckable(True)
        a.setChecked(self.settings["loudness"])
        a.triggered.connect(self._loudness)
        m.addAction("Audio earlier by 0.1 s").triggered.connect(lambda: self._delay("audio-delay", -.1))
        m.addAction("Audio later by 0.1 s").triggered.connect(lambda: self._delay("audio-delay", .1))

    def _fill_speed(self, m):
        g = QActionGroup(m)
        for s in (.25, .5, .75, 1, 1.25, 1.5, 1.75, 2, 3, 4):
            self._choice(m, g, f"{s:g}×", abs(self.player.get("speed", 1) - s) < .01, lambda s=s: self._speed(s))

    def _fill_more(self, m):
        p = self.player
        m.addAction("Save a screenshot  (S)").triggered.connect(self.screenshot)
        m.addAction("Repeat a section, set A then B  (A)").triggered.connect(self._ab)
        ch = p.get("chapter-list") or []
        if ch:
            s = m.addMenu("Chapters")
            for c in ch[:80]:
                s.addAction(f"{fmt(c.get('time'))}  {c.get('title') or ''}").triggered.connect(
                    lambda *_, c=c: p.seek(c["time"]))
        s = m.addMenu("Aspect ratio")
        for t, v in (("Original", "no"), ("16:9", "16:9"), ("4:3", "4:3"), ("21:9", "2.35"), ("1:1", "1:1")):
            s.addAction(t).triggered.connect(lambda *_, v=v: p.set("video-aspect-override", v))
        s = m.addMenu("Fit")
        s.addAction("Whole picture").triggered.connect(lambda: p.set("panscan", 0))
        s.addAction("Fill the screen, crop edges").triggered.connect(lambda: p.set("panscan", 1))
        for name, prop in (("Brightness", "brightness"), ("Contrast", "contrast"), ("Colour", "saturation")):
            s = m.addMenu(name)
            s.addAction("More").triggered.connect(lambda *_, q=prop: self._adjust(q, 5))
            s.addAction("Less").triggered.connect(lambda *_, q=prop: self._adjust(q, -5))
            s.addAction("Reset").triggered.connect(lambda *_, q=prop: p.set(q, 0))
        m.addAction("Rotate 90°").triggered.connect(lambda: p.cmd("cycle-values", "video-rotate", 90, 180, 270, 0))
        m.addAction("Deinterlace on or off").triggered.connect(lambda: p.cmd("cycle", "deinterlace"))
        m.addAction("Playback statistics  (I)").triggered.connect(
            lambda: p.cmd("script-binding", "stats/display-stats-toggle"))
        m.addSeparator()
        m.addAction("Open files").triggered.connect(self.open_dialog)
        m.addAction("Back to start screen").triggered.connect(self.go_home)
        m.addMenu(self._settings_menu())

    def _settings_menu(self):
        m = QMenu("Settings", self)

        def build():
            m.clear()
            m.addAction(f"Graphics: {self.gpus[0].name}" if self.gpus else "Graphics: not detected").setEnabled(False)
            m.addAction("Change download folder").triggered.connect(self.pick_folder)
            a = m.addAction("Resume videos where I left off")
            a.setCheckable(True)
            a.setChecked(self.settings["resume"])
            a.triggered.connect(lambda v: self.settings.__setitem__("resume", v))
            m.addAction("Clear watch history").triggered.connect(self._clear_recent)
            m.addSeparator()
            if not STORE:
                m.addAction("Update the downloader").triggered.connect(self.update_downloader)
            if WIN and not STORE:
                m.addAction("Add a desktop shortcut").triggered.connect(self.add_shortcut)
                m.addAction("Add URVideoPlayer to Windows \"Open with\"").triggered.connect(self.register)
            m.addSeparator()
            m.addAction(f"URVideoPlayer {VERSION}, source and licenses").triggered.connect(
                lambda: QDesktopServices.openUrl(QUrl(REPO)))
        m.aboutToShow.connect(build)
        build()
        return m

    def _context(self, pos):
        m = QMenu(self)
        for t, f in (("Upscaling", self._fill_upscale), ("Subtitles", self._fill_subs), ("Audio", self._fill_audio),
                     ("Speed", self._fill_speed)):
            f(m.addMenu(t))
        m.addSeparator()
        self._fill_more(m)
        m.exec(pos)

    # ---------------------------------------------------------------- opening things
    def _filter(self):
        return ("Media (" + " ".join("*." + e for e in sorted(MEDIA_EXT)) + ");;All files (*)")

    def open_dialog(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "Open files", "", self._filter())
        if fs:
            self.open_paths(fs)

    def add_dialog(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "Add files", "", self._filter())
        if fs:
            self._enqueue([self._item(f) for f in fs])

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Open folder")
        if d:
            self.open_paths([d])

    @staticmethod
    def _item(p):
        p = str(p)
        return dict(path=p, title=p if is_url(p) else Path(p).name)

    def open_paths(self, paths):
        items, subs = [], []
        for p in paths:
            if is_url(str(p)):
                items.append(self._item(p))
            elif os.path.isdir(p):
                fs = [os.path.join(r, f) for r, _, n in os.walk(p) for f in n if ext(f) in MEDIA_EXT]
                items += [self._item(f) for f in sorted(fs, key=natural)]
            elif ext(p) in SUB_EXT:
                subs.append(p)
            elif os.path.exists(p):
                items.append(self._item(os.path.abspath(p)))
        if items:
            start = 0
            if len(items) == 1 and not is_url(items[0]["path"]):    # bring the rest of the folder along
                me = Path(items[0]["path"])
                kind = VIDEO_EXT if ext(me) in VIDEO_EXT else AUDIO_EXT
                try:
                    sib = sorted((x for x in me.parent.iterdir() if ext(x) in kind), key=lambda x: natural(x.name))
                    if me in sib and len(sib) <= 500:
                        items, start = [self._item(x) for x in sib], sib.index(me)
                except OSError:
                    pass
            self.play_items(items, start)
        elif subs and self.current:
            for s in subs:
                self.player.cmd("sub-add", s, "select")
        elif not subs:
            self.toast("Nothing playable there.")

    def play_items(self, items, start=0):
        self.queue = items
        self._fill_queue()
        self.play_index(start)

    def _enqueue(self, items):
        idle = self.current is None
        at = len(self.queue)
        self.queue += items
        self._fill_queue()
        if idle:
            self.play_index(at)

    def play_index(self, i):
        if not 0 <= i < len(self.queue):
            return
        self._remember()
        self.index = i
        it = self.current = self.queue[i]
        self.seek.pos = self.seek.dur = self.seek.cached = 0
        self.seek.chapters, self.seek.ab = [], (None, None)
        self.player.set("ab-loop-a", "no")
        self.player.set("ab-loop-b", "no")
        self.thumbs.clear()
        self.stack.setCurrentWidget(self.video)
        if not self.fullscreen:
            self.controls.show()
        self._mark()
        self.setWindowTitle(f"{it['title']} - URVideoPlayer")
        self.token += 1
        if is_url(it["path"]):
            self.player.stop()
            self.chip.hide()
            self.time.setText("Opening link")
            self.resolver.resolve(self.token, it["path"])
        else:
            self._load(it["path"], it["title"])

    def _start_at(self):
        r = self.settings.position(self.current["path"]) if self.settings["resume"] else 0
        return r if r > 15 else 0

    def _load(self, src, title, **kw):
        self.player.load(src, title, self._start_at(), **kw)

    def _resolved(self, token, r):
        if token != self.token or not self.current:
            return
        if r.get("entries"):
            self.queue[self.index:self.index + 1] = [dict(path=e["url"], title=e["title"]) for e in r["entries"]]
            self._fill_queue()
            self.play_index(self.index)
            return
        self.current["title"] = r["title"]
        self.setWindowTitle(f"{r['title']} - URVideoPlayer")
        self._fill_queue()
        self._load(r["src"], r["title"], audio=r.get("audio"), headers=r.get("headers"))

    def _resolve_failed(self, token, msg):
        if token == self.token:
            self.go_home()
            self.toast(msg)

    def _loaded(self):
        self.errors = 0
        QTimer.singleShot(0, self, self.video.let_mouse_through)
        if self.settings["loudness"]:
            self._loudness(True)

    def _ended(self, reason, err):
        if reason == 4 and "audio output" in err and self.player.source():
            reason = 0                              # no sound device, but the picture played to the end
        if reason == 4:
            name = self.current["title"] if self.current else "file"
            log.warning("cannot play %s: %s", name, err)
            self.errors += 1
            if self.errors >= 3 or len(self.queue) < 2:
                self.go_home()
                self.toast(f"Can't play {name}. {err}".strip())
            else:
                self.next()
        elif reason == 0 and self.current:
            self.settings.remember(self.current["path"], self.current["title"], 0, self.player.get("duration", 0))
            self.player.state["time-pos"] = None
            if self.loop == "one":
                self.play_index(self.index)
            else:
                self.next()

    def next(self, manual=False):
        n = len(self.queue)
        if self.shuffle and n > 1:
            self.play_index(random.choice([i for i in range(n) if i != self.index]))
        elif self.index + 1 < n:
            self.play_index(self.index + 1)
        elif self.loop == "all" and n:
            self.play_index(0)
        elif not manual:
            self.go_home()

    def prev(self):
        if self.player.get("time-pos", 0) > 5 or self.index <= 0:
            self.player.seek(0)
        else:
            self.play_index(self.index - 1)

    def go_home(self):
        self._remember()
        self.token += 1
        self.current = None
        self.player.stop()
        if self.fullscreen:
            self.toggle_full()
        self.controls.hide()
        self._load_recent()
        self.stack.setCurrentIndex(0)
        self.setWindowTitle("URVideoPlayer")

    # ---------------------------------------------------------------- queue
    def _fill_queue(self):
        self.list.clear()
        for it in self.queue:
            li = QListWidgetItem(it["title"])
            li.setData(Qt.ItemDataRole.UserRole, it)
            li.setToolTip(it["title"])
            self.list.addItem(li)
        self._mark()

    def _mark(self):
        for i in range(self.list.count()):
            f = self.list.item(i).font()
            f.setBold(i == self.index)
            self.list.item(i).setFont(f)
        if 0 <= self.index < self.list.count():
            self.list.setCurrentRow(self.index)

    def _reordered(self, *_):
        self.queue = [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]
        if self.current:
            self.index = next((i for i, q in enumerate(self.queue) if q["path"] == self.current["path"]), self.index)

    def _remove(self):
        i = self.list.currentRow()
        if not self.panel.isVisible() or self.pages.currentIndex() or i < 0 or i == self.index and self.current:
            return
        del self.queue[i]
        if i < self.index:
            self.index -= 1
        self._fill_queue()

    def _toggle_shuffle(self):
        self.shuffle = self.b_shuffle.isChecked()

    def _cycle_loop(self):
        self.loop = {"off": "all", "all": "one", "one": "off"}[self.loop]
        self.b_loop.setChecked(self.loop != "off")
        self.b_loop.setIcon(icon("repeat-1" if self.loop == "one" else "repeat"))
        self.b_loop.setToolTip(f"Repeat: {self.loop}")

    # ---------------------------------------------------------------- history
    def _remember(self):
        if self.current:
            pos, dur = self.player.get("time-pos", 0), self.player.get("duration", 0)
            if dur > 60 and pos > 5:
                done = pos > dur - max(20, dur * .03)
                self.settings.remember(self.current["path"], self.current["title"], 0 if done else pos, dur)
        self.settings.save()

    def _load_recent(self):
        self.recent.clear()
        for r in self.settings["recent"]:
            if not is_url(r["path"]) and not os.path.exists(r["path"]):
                continue
            left = f"{fmt(r['dur'] - r['pos'])} left" if r.get("pos") else "Watched"
            li = QListWidgetItem(icon("clock" if r.get("pos") else "check", DIM), f"{r['title']}\n{left}")
            li.setData(Qt.ItemDataRole.UserRole, r["path"])
            li.setSizeHint(QSize(0, 54))
            self.recent.addItem(li)
        self.recent_head.setVisible(self.recent.count() > 0)

    def _recent_clicked(self, it):
        if self.current is None:
            self.open_paths([it.data(Qt.ItemDataRole.UserRole)])

    def _clear_recent(self):
        self.settings["recent"] = []
        self.settings.save()
        self._load_recent()

    # ---------------------------------------------------------------- playback controls
    def toggle_pause(self):
        if self.current:
            self.player.cmd("cycle", "pause")

    def skip(self, s):
        if self.current:
            self.player.seek(s, "relative")
            self.player.text(f"{s:+d} s")

    def _speed(self, s):
        self.player.set("speed", s)
        self.player.text(f"{s:g}× speed")

    def _delay(self, prop, d):
        def shown(err):
            if not err:
                self.player.cmd("expand-properties", "show-text",
                                ("Subtitles " if prop == "sub-delay" else "Audio ") + "${" + prop + "}")
        self.player.cmd("add", prop, d, done=shown)

    def _adjust(self, prop, d):
        self.player.cmd("add", prop, d)
        self.player.cmd("expand-properties", "show-text", f"{prop.title()} ${{{prop}}}")

    def _set_volume(self, v):
        self.settings["volume"] = v
        self.player.set("volume", v)
        if self.current:
            self.player.text(f"Volume {v}%")

    def _loudness(self, on):
        self.settings["loudness"] = on
        self.player.set("af", "lavfi=[dynaudnorm=f=250:g=15]" if on else "")

    def _toggle_upscale(self):
        m = "auto" if self.settings["upscale"] == "off" else "off"
        self.player.set_mode(m)
        self.player.text("Upscaling " + ("off" if m == "off" else "on"))

    def _ab(self):
        t, (a, b) = self.player.get("time-pos", 0), self.seek.ab
        if a is None:
            self.seek.ab = (t, None)
            self.player.set("ab-loop-a", t)
            self.player.text("Repeat from here. Press A again at the end point.")
        elif b is None and t > a:
            self.seek.ab = (a, t)
            self.player.set("ab-loop-b", t)
            self.player.text("Repeating section")
        else:
            self.seek.ab = (None, None)
            self.player.set("ab-loop-a", "no")
            self.player.set("ab-loop-b", "no")
            self.player.text("Repeat off")
        self.seek.update()

    def screenshot(self):
        if not self.current:
            return
        Path(self.settings["folder"]).mkdir(parents=True, exist_ok=True)
        name = "".join(c if c not in '<>:"/\\|?*' else "_" for c in Path(self.current["title"]).stem)[:100]
        t = fmt(self.player.get("time-pos", 0)).replace(":", ".")
        f = Path(self.settings["folder"]) / f"{name} {t} {int(time.time())}.png"
        self.player.cmd("screenshot-to-file", f, "subtitles",
                        done=lambda e: self.player.text("Screenshot failed" if e else f"Saved to {f.parent}"))

    def load_track(self, sub):
        flt = "Subtitles (" + " ".join("*." + e for e in sorted(SUB_EXT)) + ")" if sub else self._filter()
        f, _ = QFileDialog.getOpenFileName(self, "Load subtitles" if sub else "Load audio", "", flt)
        if f:
            self.player.cmd("sub-add" if sub else "audio-add", f, "select")

    # ---------------------------------------------------------------- state from the engine
    def _prop(self, name, v):
        if name == "time-pos" and v is not None and self.current:
            self.seek.pos = v
            self._time()
        elif name == "duration" and self.current:
            self.seek.dur = v or 0
            self._time()
        elif name == "demuxer-cache-time":
            self.seek.cached = v or 0
        elif name == "chapter-list":
            self.seek.chapters = [c.get("time", 0) for c in v or []]
        elif name == "pause":
            self.b_play.setIcon(icon("play" if v else "pause"))
        elif name in ("volume", "mute"):
            m, x = self.player.get("mute"), self.player.get("volume", 100)
            self.b_mute.setIcon(icon("volume-x" if m or not x else "volume-1" if x < 50 else "volume-2"))
        elif name == "track-list":
            has = any(t.get("type") == "video" for t in v or [])
            self.chip.setVisible(has)
        elif name == "osd-dimensions":
            self.video.let_mouse_through()

    def _time(self):
        if self.seek.drag is None:
            self.time.setText(f"{fmt(self.seek.pos)} / {fmt(self.seek.dur)}" if self.seek.dur else fmt(self.seek.pos))
        self.seek.update()

    def _chip(self):
        t, tip = self.player.describe()
        on = "→" in t
        self.chip.setVisible(bool(t))
        self.chip.setText(t)
        self.chip.setToolTip(tip)
        if self.chip.property("on") != on:
            self.chip.setProperty("on", on)
            self.chip.style().unpolish(self.chip)
            self.chip.style().polish(self.chip)

    # ---------------------------------------------------------------- seek previews
    def _hover(self, t, x):
        self.thumb_want = t if t >= 0 else None
        if t < 0:
            self.preview.hide()
            return
        step = max(1, self.seek.dur / 150)
        key = round(t / step)
        names = [c for c in self.player.get("chapter-list") or [] if c.get("time", 0) <= t]
        at = self.seek.mapToGlobal(QPoint(x, -8))
        pix = self.thumbs.get(key)
        self.preview.show_at(at.x(), at.y(), t, pix, names[-1].get("title") or "" if names else "")
        if not pix and self.current and ext(self.current["path"]) in VIDEO_EXT and not is_url(self.current["path"]):
            self._thumb_key = (key, key * step, t, x)
            self.thumb_wait.start()

    def _grab_thumb(self):
        if self.thumb or not self.current or self.thumb_want is None:
            return
        key, at, t, x = self._thumb_key
        src, p = self.current["path"], QProcess(self)
        self.thumb = p

        def done(*_):
            pm = QPixmap()
            ok = pm.loadFromData(bytes(p.readAllStandardOutput()))
            p.deleteLater()
            self.thumb = None
            if ok and self.current and self.current["path"] == src:
                self.thumbs[key] = pm
                if self.thumb_want is not None:
                    self._hover(self.thumb_want, self.seek.hover or x)
        p.finished.connect(done)
        p.errorOccurred.connect(lambda *_: setattr(self, "thumb", None))
        p.start(FFMPEG, ["-nostdin", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", src, "-map", "0:V:0", "-frames:v",
                         "1", "-vf", "scale=240:180:force_original_aspect_ratio=decrease", "-c:v", "mjpeg", "-q:v", "4",
                         "-strict", "-1", "-f", "image2pipe", "-"])

    # ---------------------------------------------------------------- links
    def focus_link(self):
        if self.current:
            self.show_panel(1)
            self.panel_link.edit.setFocus()
        else:
            self.home_link.edit.setFocus()

    def paste(self):
        md = QApplication.clipboard().mimeData()
        if md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
            self.open_paths([u.toLocalFile() for u in md.urls() if u.isLocalFile()])
        elif is_url(md.text()):
            self.focus_link()
            bar = self.panel_link if self.current else self.home_link
            bar.edit.setText(md.text().strip())
        else:
            self.toast("The clipboard has no link.")

    def download(self, url, quality):
        self.show_panel(1)
        self.downloads.add(url, quality)

    def _download_done(self, j):
        if j.state == "done" and self.settings["autoconvert"] and j.quality not in ("mp3", "audio"):
            for f in j.files:
                self.converter.add(f)

    def pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Download folder", self.settings["folder"])
        if d:
            self.settings["folder"] = str(Path(d))
            self.folder.setText(self.settings["folder"])
            self.settings.save()

    def update_downloader(self):
        p = QProcess(self)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.toast("Updating the downloader")
        p.finished.connect(lambda c, _s: (log.info("pip: %s", bytes(p.readAll()).decode("utf-8", "replace")[-800:]),
                                          self.toast("Downloader is up to date. Restart URVideoPlayer to use it." if c == 0
                                                     else "Update failed. Check your connection.")))
        exe = str(Path(sys.executable).with_name("python.exe")) if WIN else sys.executable
        p.start(exe, ["-m", "pip", "install", "-U", "--no-input", "--disable-pip-version-check", "yt-dlp[default]"])

    # ---------------------------------------------------------------- converting
    def convert_current(self):
        if self.current and not is_url(self.current["path"]):
            self.converter.add(self.current["path"])
        else:
            self.convert_dialog()

    def convert_dialog(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "Choose videos to convert", "", self._filter())
        for f in fs:
            self.converter.add(f)

    # ---------------------------------------------------------------- window
    def show_panel(self, i):
        if self.fullscreen:
            self.toggle_full()
        self.pages.setCurrentIndex(i)
        self.tabs[i].setChecked(True)
        self.b_conv.setText("Convert this video" if self.current and not is_url(self.current["path"])
                            else "Choose a video")
        self.panel.show()

    def toggle_panel(self):
        if self.panel.isVisible() and not self.fullscreen:
            self.panel.hide()
        else:
            self.show_panel(self.pages.currentIndex())

    def toggle_full(self):
        if not self.fullscreen and not self.current:
            return
        if self.mini:
            self.toggle_mini()
        self.fullscreen = not self.fullscreen
        if self.fullscreen:
            self._was_max, self._had_panel = self.isMaximized(), self.panel.isVisible()
            self.panel.hide()
            self.overlay.layout().addWidget(self.controls)
            self.controls.show()
            self.showFullScreen()
            self._moved = time.monotonic()
        else:
            self.overlay.hide()
            self.left.addWidget(self.controls)
            self.controls.show()
            self.panel.setVisible(self._had_panel)
            self.showMaximized() if self._was_max else self.showNormal()
            self.video.unsetCursor()
        self.b_full.setIcon(icon("minimize" if self.fullscreen else "maximize"))
        self._screen_changed()

    def toggle_mini(self):
        """Small window that stays above everything else."""
        if not self.mini and not self.current:
            return
        if self.fullscreen:
            self.toggle_full()
        on = not self.mini
        if on:
            self.mini = (self.saveGeometry(), self.panel.isVisible())
            self.panel.hide()
            self.showNormal()
            self.setMinimumSize(320, 220)
            for w in (*self.extra[:4], self.extra[5], self.chip, self.vol):
                w.hide()
            a = self.screen().availableGeometry()
            self.setGeometry(a.right() - 500, a.bottom() - 340, 480, 320)
        else:
            geo, pan = self.mini
            self.mini = None
            for w in (*self.extra, self.chip, self.vol):
                w.show()
            self.setMinimumSize(560, 380)
            self.restoreGeometry(geo)
            self.panel.setVisible(pan)
        if WIN:
            ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(int(self.winId())),
                                              ctypes.c_void_p(-1 if on else -2), 0, 0, 0, 0, 0x13)

    def _escape(self):
        if self.fullscreen:
            self.toggle_full()
        elif self.mini:
            self.toggle_mini()
        elif isinstance(QApplication.focusWidget(), QLineEdit):
            QApplication.focusWidget().clearFocus()

    def _tick(self):
        """Show the full screen controls on mouse movement, hide them when idle."""
        if not self.fullscreen:
            return
        pos, now = QCursor.pos(), time.monotonic()
        if pos != self._cursor:
            self._cursor, self._moved = pos, now
        over = self.overlay.isVisible() and self.overlay.geometry().contains(pos)
        busy = over or QApplication.activePopupWidget() or self.player.get("pause") or self.seek.drag is not None
        show = (busy or now - self._moved < 2) and QApplication.activeWindow() is not None
        if show != self.overlay.isVisible():
            if show:
                g = self.geometry()
                w, h = min(1100, g.width() - 40), self.controls.sizeHint().height()
                self.overlay.setGeometry(g.x() + (g.width() - w) // 2, g.bottom() - h - 22, w, h)
                self.overlay.show()
                self.video.unsetCursor()
            else:
                self.overlay.hide()
                self.preview.hide()
                self.video.setCursor(Qt.CursorShape.BlankCursor)

    def _screen_changed(self, *_):
        s = self.screen()
        size = (round(s.size().width() * s.devicePixelRatio()), round(s.size().height() * s.devicePixelRatio()))
        if size != self.player.screen:
            self.player.screen = size
            self.player.refresh_upscale()

    def toast(self, text):
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().showMessage(text, 6000)
        self.statusBar().show()
        self._toast = getattr(self, "_toast", None) or QTimer(self, singleShot=True, timeout=self.statusBar().hide)
        self._toast.start(6000)

    def add_shortcut(self):
        """Ask the Windows shell for a .lnk on whichever folder is the user's desktop."""
        q = str(ROOT).replace("'", "''")
        script = ("$d=[Environment]::GetFolderPath('Desktop');$s=(New-Object -ComObject WScript.Shell)"
                  ".CreateShortcut(\"$d\\URVideoPlayer.lnk\");"
                  f"$s.TargetPath='{q}\\URVideoPlayer.exe';$s.WorkingDirectory='{q}';$s.Save()")
        p = QProcess(self)
        p.finished.connect(lambda c, _s: self.toast("Shortcut added to your desktop." if c == 0
                                                    else "Windows refused to create the shortcut."))
        p.start("powershell.exe", ["-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", script])

    def register(self):
        import winreg
        exe, base = str(ROOT / "URVideoPlayer.exe"), r"Software\Classes"

        def put(key, val="", name=""):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
        put(base + r"\URVideoPlayer.Media", "Media file")
        put(base + r"\URVideoPlayer.Media\DefaultIcon", exe + ",0")
        put(base + r"\URVideoPlayer.Media\shell\open\command", f'"{exe}" "%1"')
        put(base + r"\Applications\URVideoPlayer.exe\shell\open\command", f'"{exe}" "%1"')
        for e in MEDIA_EXT:
            put(base + rf"\Applications\URVideoPlayer.exe\SupportedTypes", "", "." + e)
            put(base + rf"\.{e}\OpenWithProgids", "", "URVideoPlayer.Media")
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
        self.toast("Added. Right-click a video, choose Open with, then URVideoPlayer.")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or is_url(e.mimeData().text()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        files = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        web = [u.toString() for u in md.urls() if not u.isLocalFile()] or ([md.text()] if is_url(md.text()) else [])
        if files:
            self.open_paths(files)
        elif web:
            self.play_items([self._item(web[0])])
        self.activateWindow()

    def moveEvent(self, e):
        super().moveEvent(e)
        if hasattr(self, "player"):
            self._screen_changed()

    def from_outside(self, args):
        if args:
            self.open_paths(args)
        self.showNormal() if self.isMinimized() else None
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        live = [j for j in self.downloads.jobs + self.converter.jobs if j.state == "running"]
        if live and not getattr(self, "_sure", False):
            r = QMessageBox.question(self, "Close URVideoPlayer?", f"{len(live)} download or conversion still running. "
                                     "Closing stops it.")
            if r != QMessageBox.StandardButton.Yes:
                e.ignore()
                return
        for j in live:
            j.cancel = True
        self._remember()
        if not self.fullscreen and not self.mini:
            self.settings["geometry"] = bytes(self.saveGeometry().toHex()).decode()
        self.settings.save()
        if self.converter.proc:
            self.converter.proc.kill()
            self.converter.proc.waitForFinished(2000)
        self.tick.stop()
        self.saver.stop()
        self.player.watch.stop()
        self.overlay.hide()
        self.hide()
        import threading
        t = threading.Thread(target=self.player.close, daemon=True)
        t.start()
        end = time.monotonic() + 4
        while t.is_alive() and time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(.01)
        e.accept()
        log.info("closed")
        os._exit(0)


def dark_title(win):
    if WIN:
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(win.winId())), 20,
                                                       ctypes.byref(ctypes.c_int(1)), 4)
        except Exception:
            pass


def main():
    def hook(t, v, tb):
        log.error("".join(traceback.format_exception(t, v, tb)))
    sys.excepthook = hook
    if WIN:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("URVideoPlayer.Player")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("URVideoPlayer")
    app.setStyle("Fusion")
    import locale
    locale.setlocale(locale.LC_NUMERIC, "C")        # libmpv requires this
    args = [a if is_url(a) else os.path.abspath(a) for a in sys.argv[1:]]
    name = "urvideoplayer-" + "".join(c for c in (os.environ.get("USERNAME") or "user") if c.isalnum())
    s = QLocalSocket()
    s.connectToServer(name)
    if s.waitForConnected(200):                     # already open: hand the files over
        if WIN:
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        s.write(("\n".join(args) or "\n").encode())
        s.waitForBytesWritten(1000)
        return 0
    app.setStyleSheet(QSS)
    app.setWindowIcon(QIcon(str(APP / "urvideoplayer.ico")))
    w = Window()
    QLocalServer.removeServer(name)
    srv = QLocalServer(w)
    srv.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

    def incoming():
        c = srv.nextPendingConnection()
        c.readyRead.connect(lambda: w.from_outside([a for a in bytes(c.readAll()).decode().split("\n") if a]))
    srv.newConnection.connect(incoming)
    srv.listen(name)
    w.statusBar().hide()
    dark_title(w)
    w.show()
    w.home_link.edit.setFocus()
    w._focus(None, w.home_link.edit)
    if args:
        w.open_paths(args)
    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        log.exception("startup failed")
        raise
