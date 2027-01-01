"""Custom drawn controls and the stylesheet."""
from functools import lru_cache

from PySide6.QtCore import QByteArray, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QSizePolicy, QToolButton, QWidget

from core import APP, fmt

BG, PANEL, RAISED, LINE = "#0D0F12", "#14171B", "#1E2227", "#2A2F36"
TEXT, DIM, ACCENT, BAD = "#E9ECEF", "#98A1AB", "#7CC7FF", "#FF8A80"

_I = (APP / "icons").as_posix()
QSS = f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI", "Inter"; font-size: 13px; color: {TEXT}; }}
QMainWindow, #home, #controls {{ background: {BG}; }}
#overlay #controls {{ background: rgba(13,15,18,235); border-radius: 12px; }}
#panel {{ background: {PANEL}; border-left: 1px solid {LINE}; }}
QToolButton {{ background: transparent; border: none; border-radius: 6px; padding: 7px; }}
QToolButton:hover {{ background: {RAISED}; }}
QToolButton:pressed, QToolButton:checked {{ background: {LINE}; }}
QToolButton:focus, QPushButton:focus {{ outline: none; border: 1px solid {ACCENT}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
#chip {{ border: 1px solid {LINE}; border-radius: 6px; padding: 5px 10px; font-weight: 600; }}
#chip[on="true"] {{ color: {ACCENT}; border-color: #35536B; }}
#time {{ color: {DIM}; }}
QPushButton {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 7px; padding: 8px 14px; font-weight: 600; }}
QPushButton:hover {{ background: {LINE}; }}
QPushButton:disabled {{ color: #5D656E; }}
QPushButton#primary {{ background: {ACCENT}; color: #08131C; border: 1px solid {ACCENT}; }}
QPushButton#primary:hover {{ background: #A3D8FF; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0;
  color: {DIM}; padding: 12px 4px; }}
QPushButton#tab:checked {{ color: {TEXT}; border-bottom-color: {ACCENT}; }}
QLineEdit {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 7px; padding: 9px 12px;
  selection-background-color: #2F5C7E; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 7px; padding: 7px 10px; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{_I}/chevron-down.svg"); width: 14px; height: 14px; }}
QComboBox QAbstractItemView {{ background: {RAISED}; border: 1px solid {LINE}; selection-background-color: {LINE}; outline: 0; }}
QCheckBox {{ spacing: 8px; color: {DIM}; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid #55606B; border-radius: 4px; background: {RAISED}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{_I}/check-dark.svg"); }}
QMenu {{ background: {RAISED}; border: 1px solid {LINE}; padding: 6px; }}
QMenu::item {{ padding: 7px 26px 7px 24px; border-radius: 5px; }}
QMenu::item:selected {{ background: {LINE}; }}
QMenu::item:disabled {{ color: {DIM}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 6px 8px; }}
QListWidget, QScrollArea, #jobs {{ background: transparent; border: none; outline: 0; }}
QListWidget::item {{ padding: 9px 10px; border-radius: 6px; }}
QListWidget::item:hover {{ background: {RAISED}; }}
QListWidget::item:selected {{ background: {RAISED}; color: {ACCENT}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 4px; min-height: 30px; margin: 1px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {TEXT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; background: {TEXT}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 5px; }}
#h1 {{ font-size: 26px; font-weight: 600; }}
#dim {{ color: {DIM}; }}
#section {{ font-weight: 600; }}
"""


@lru_cache(maxsize=None)
def icon(name, color=TEXT):
    svg = (APP / "icons" / f"{name}.svg").read_text("utf-8").replace("currentColor", color)
    pm = QPixmap(60, 60)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    return QIcon(pm)


def button(name, tip, slot=None, size=19):
    b = QToolButton()
    b.setIcon(icon(name))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    if slot:
        b.clicked.connect(lambda *_: slot())
    return b


class Elided(QLabel):
    def __init__(self, text="", mode=Qt.TextElideMode.ElideRight):
        super().__init__(text)
        self.mode = mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(self.rect(), int(self.alignment() | Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(self.font()).elidedText(self.text(), self.mode, self.width()))


class SeekBar(QWidget):
    sought = Signal(float)
    hovered = Signal(float, int)     # time, x. time is -1 when the pointer leaves

    def __init__(self):
        super().__init__()
        self.pos = self.dur = self.cached = 0.0
        self.chapters, self.ab = [], (None, None)
        self.hover = self.drag = None
        self.setMouseTracking(True)
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _t(self, x):
        return max(0.0, min(1.0, x / max(1, self.width()))) * self.dur

    def _x(self, t):
        return self.width() * min(1, max(0, t / self.dur)) if self.dur else 0

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        thick = 6 if self.hover is not None or self.drag is not None else 4
        y = (self.height() - thick) / 2

        def bar(a, b, c):
            if b > a:
                p.setBrush(QColor(c))
                p.drawRoundedRect(QRectF(a, y, b - a, thick), thick / 2, thick / 2)
        bar(0, self.width(), LINE)
        t = self.drag if self.drag is not None else self.pos
        bar(0, self._x(self.cached), "#454D57")
        bar(0, self._x(t), ACCENT)
        a, b = self.ab
        if a is not None:
            p.setBrush(QColor(255, 255, 255, 70))
            p.drawRect(QRectF(self._x(a), y, self._x(b if b is not None else t) - self._x(a), thick))
        p.setBrush(QColor(BG))
        for c in self.chapters:
            if 0 < c < self.dur:
                p.drawRect(QRectF(self._x(c) - 1, y, 2, thick))
        if self.dur and thick == 6:
            p.setBrush(QColor(TEXT))
            p.drawEllipse(QPointF(max(7, min(self.width() - 7, self._x(t))), self.height() / 2), 7, 7)

    def mouseMoveEvent(self, e):
        self.hover = e.position().x()
        if self.drag is not None:
            self.drag = self._t(self.hover)
        if self.dur:
            self.hovered.emit(self._t(self.hover), int(self.hover))
        self.update()

    def mousePressEvent(self, e):
        if self.dur and e.button() == Qt.MouseButton.LeftButton:
            self.drag = self._t(e.position().x())
            self.update()

    def mouseReleaseEvent(self, _):
        if self.drag is not None:
            self.pos, self.drag = self.drag, None
            self.sought.emit(self.pos)
            self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.hovered.emit(-1, 0)
        self.update()


class Preview(QWidget):
    """Thumbnail and time that follow the pointer along the seek bar."""

    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.pix, self.label = None, ""

    def show_at(self, x, bottom, t, pix, chapter=""):
        self.pix = pix
        self.label = fmt(t) + (f"  {chapter}" if chapter else "")
        tw = QFontMetrics(self.font()).horizontalAdvance(self.label) + 20
        w = max(pix.width() if pix else 0, min(tw, 340))
        h = (pix.height() if pix else 0) + 26
        self.setGeometry(x - w // 2, bottom - h, w, h)
        self.show()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(RAISED))
        if self.pix:
            p.drawPixmap((self.width() - self.pix.width()) // 2, 0, self.pix)
        p.setPen(QColor(TEXT))
        r = self.rect().adjusted(6, self.height() - 26, -6, 0)
        p.drawText(r, Qt.AlignmentFlag.AlignCenter,
                   QFontMetrics(self.font()).elidedText(self.label, Qt.TextElideMode.ElideRight, r.width()))
