"""Windows task overlay. All coordinates entering target() are physical desktop pixels."""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .i18n import message, tr

_TOOL = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
_STATES = {
    "starting": ("启动中", "#3b82f6"),
    "planning": ("规划中", "#3b82f6"),
    "running": ("执行中", "#14b889"),
    "waiting": ("等待中", "#e9ae29"),
    "recovering": ("恢复中", "#ee8730"),
    "paused": ("已暂停", "#e9ae29"),
    "pausing": ("暂停中", "#e9ae29"),
    "asked": ("需要协助", "#9669ef"),
    "confirm": ("待确认", "#9669ef"),
    "stopping": ("停止中", "#f05e6e"),
}


def exclude_window(widget: QWidget) -> bool:
    """Exclude this process's own top-level window. Older Windows builds only support black rectangles."""
    if sys.platform != "win32" or QApplication.platformName() != "windows":
        return False
    try:
        if sys.getwindowsversion().build < 19041:
            return False
        user = ctypes.windll.user32
        hwnd = wintypes.HWND(int(widget.window().winId()))
        actual = wintypes.DWORD()
        return bool(
            user.SetWindowDisplayAffinity(hwnd, 0x11)
            and user.GetWindowDisplayAffinity(hwnd, ctypes.byref(actual))
            and actual.value == 0x11
        )
    except (OSError, AttributeError, RuntimeError):
        return False


def _qt_position(x: int, y: int) -> QPoint:
    """Match by native monitor name before converting coordinates, including monitors left of the primary."""
    screens = QApplication.screens()
    if sys.platform == "win32" and QApplication.platformName() == "windows":
        try:
            import win32api

            monitor = win32api.GetMonitorInfo(win32api.MonitorFromPoint((x, y), 2))
            mx, my = monitor["Monitor"][:2]
            for screen in screens:
                if screen.name() == monitor["Device"] or screen.geometry().topLeft() == QPoint(mx, my):
                    scale = screen.devicePixelRatio()
                    return screen.geometry().topLeft() + QPoint(round((x - mx) / scale), round((y - my) / scale))
        except Exception:
            pass
    for screen in screens:
        scale = screen.devicePixelRatio()
        top = screen.geometry().topLeft()
        result = top + QPoint(round((x - top.x()) / scale), round((y - top.y()) / scale))
        if screen.geometry().contains(result):
            return result
    return QPoint(x, y)


def _inside(pos: QPoint, size: QSize, bounds: QRect) -> QPoint:
    return QPoint(
        max(bounds.left(), min(pos.x(), bounds.right() - size.width() + 1)),
        max(bounds.top(), min(pos.y(), bounds.bottom() - size.height() + 1)),
    )


def _avoid(rect: QRect, point: QPoint, bounds: QRect) -> QPoint:
    if not rect.adjusted(-28, -30, 28, 30).contains(point):
        return rect.topLeft()
    positions = [QPoint(rect.x(), y) for y in (bounds.top(), bounds.bottom() - rect.height() + 1)]
    positions += [QPoint(x, rect.y()) for x in (bounds.left(), bounds.right() - rect.width() + 1)]
    return max(positions, key=lambda p: (QRect(p, rect.size()).center() - point).manhattanLength())


def _line(p: QPainter, *points):
    for a, b in zip(points, points[1:]):
        p.drawLine(QPointF(*a), QPointF(*b))


def _pen(color, width=1.8):
    return QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


class _Icon(QAbstractButton):
    """A small high-DPI vector control, so the UI never needs emoji fonts."""

    def __init__(self, kind, title, parent=None):
        super().__init__(parent)
        self.dark = False
        # These buttons change meaning while the bar stays open.
        self.setProperty("i18n_skip", True)
        self.set_kind(kind, title)
        self.setFixedSize(32, 32)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)

    def set_kind(self, kind, title):
        self.kind, self.title = kind, title
        self.setAccessibleName(tr(title))
        self.setToolTip(self.accessibleName())
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(0.4 if not self.isEnabled() else 0.8 if self.isDown() else 1)
        ink = "#d4e0f3" if self.dark else "#495e77"
        kind = self.kind
        p.setPen(Qt.NoPen)
        if kind == "send":
            p.setBrush(QColor("#417df5" if self.underMouse() else "#2563eb"))
            ink = "#ffffff"
        elif kind in ("stop", "recording"):
            p.setBrush(QColor("#502937" if self.dark else "#fff0f1"))
            ink = "#f55966" if self.dark else "#dd3446"
        elif self.underMouse():
            p.setBrush(QColor("#33445c" if self.dark else "#eaf1fc"))
        p.drawRoundedRect(QRectF(0, 0, 32, 32), 10, 10)
        p.setBrush(Qt.NoBrush)
        p.setPen(_pen(ink))
        if kind in ("mic", "recording"):
            p.drawRoundedRect(QRectF(13, 7, 6, 12), 3, 3)
            p.drawArc(QRectF(9, 8, 14, 14), 180 * 16, 180 * 16)
            _line(p, (16, 22), (16, 25))
            _line(p, (13, 25), (19, 25))
        elif kind == "send":
            _line(p, (9.5, 15.5), (16, 9), (22.5, 15.5))
            _line(p, (16, 9), (16, 23))
        elif kind == "menu":
            for y in (11, 16, 21):
                _line(p, (9, y), (23 if y != 21 else 19, y))
        elif kind in ("more", "less"):
            d = 1 if kind == "more" else -1
            _line(p, (10, 16 - 3 * d), (16, 16 + 3 * d), (22, 16 - 3 * d))
        elif kind == "play":
            _line(p, (12, 9), (23, 16), (12, 23), (12, 9))
        elif kind == "pause":
            p.setPen(_pen(ink, 2.8))
            for x in (12.5, 19.5):
                _line(p, (x, 10), (x, 22))
        elif kind == "stop":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(ink))
            p.drawRoundedRect(QRectF(10, 10, 12, 12), 2.5, 2.5)
        p.end()


class _Emblem(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(34, 34)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip("拖动助手")

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        grad = QLinearGradient(7, 2, 28, 33)
        grad.setColorAt(0, QColor("#538cff"))
        grad.setColorAt(1, QColor("#1b4eda"))
        p.setBrush(grad)
        p.drawRoundedRect(QRectF(0, 0, 34, 34), 11, 11)
        p.setPen(_pen("#ffffff", 3.1))
        _line(p, (7.5, 11), (17, 16.5), (26.5, 11))
        p.setPen(_pen("#cbe5ff", 3.1))
        _line(p, (11, 20), (17, 23.5), (23, 20))
        p.end()


class _Indicator(QWidget):
    """Transparent input surface, hidden by default; no frames or screenshots are captured here."""

    def __init__(self, parent):
        super().__init__(parent, _TOOL | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(84, 84)
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.setDuration(520)
        self.animation.valueChanged.connect(self._advance)
        self.animation.finished.connect(self.hide)
        self.progress = 0.0
        self.kind, self.dy = "click", 0

    def start(self, point, action, dy):
        self.animation.stop()
        self.hide()
        self.move(point - QPoint(42, 42))
        if not exclude_window(self):
            return
        if sys.platform == "win32" and QApplication.platformName() == "windows":
            # Qt's WindowDoesNotAcceptFocus can omit WS_EX_NOACTIVATE for a
            # tool window. Protect only the animation; the editor needs focus.
            import win32con
            import win32gui

            try:
                hwnd = int(self.winId())
                styles = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                flags = 0x08000000 | win32con.WS_EX_TRANSPARENT
                if styles & flags != flags:
                    win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, styles | flags)
                if win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & flags != flags:
                    return
            except win32gui.error:
                return
        self.kind, self.dy, self.progress = action, dy, 0.0
        self.show()
        self.animation.start()

    def _advance(self, value):
        self.progress = float(value)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(42, 42)
        t = self.progress
        primary = "#f07822" if self.kind == "back" else "#2563eb"
        p.setOpacity(min(1, (1 - t) * 1.5))
        for color, stroke in (("#ffffff", 5.4), (primary, 2.7)):
            p.setPen(_pen(color, stroke))
            if self.kind == "scroll":
                direction = 1 if self.dy >= 0 else -1
                for offset in (-12, 1):
                    y = (offset + 11 * t) * direction
                    _line(p, (-9, y), (0, y + 7 * direction), (9, y))
            elif self.kind == "type":
                for sign in (-1, 1):
                    _line(p, (sign * 19, -12), (sign * 27, -12), (sign * 27, 12), (sign * 19, 12))
            else:
                radius = 7 + 29 * t
                p.drawEllipse(QPointF(0, 0), radius, radius)
                if self.kind == "back":
                    _line(p, (4, -6), (-3, 0), (4, 6))
        p.end()


class _Edit(QPlainTextEdit):
    submit_requested = Signal()
    editing_started = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("floatInput")
        self.setFrameShape(QFrame.NoFrame)
        self.setFocusPolicy(Qt.ClickFocus)
        self.setTabChangesFocus(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.document().setDocumentMargin(3)
        self.setFixedHeight(34)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setAccessibleName("任务或补充指令")

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() == Qt.NoModifier:
            self.submit_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.editing_started.emit()


def _row(layout, gap=5):
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(gap)
    return layout


class _Label(QLabel):
    """Render plain data and elide on actual layout changes, not on the previous geometry."""

    _source = None

    def elide(self, text):
        self._source = " ".join(str(text).split())
        self.setText(self.fontMetrics().elidedText(self._source, Qt.ElideRight, self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._source is not None:
            self.elide(self._source)


def _label(name=""):
    widget = _Label()
    # Dynamic labels may contain task text. Only translate known status values in _refresh.
    widget.setProperty("i18n_skip", True)
    widget.setObjectName(name)
    widget.setTextFormat(Qt.PlainText)
    widget.setAttribute(Qt.WA_TransparentForMouseEvents)
    widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    widget.setMinimumWidth(0)
    return widget


class FloatingBar(QWidget):
    submit = Signal(str)
    steer = Signal(str, bool)
    pause_requested = Signal()
    stop_requested = Signal()
    open_requested = Signal()
    voice_start = Signal()
    voice_stop = Signal()
    position_changed = Signal(int, int)
    editing_started = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, _TOOL)
        self.setObjectName("floatingAssistant")
        self.setWindowTitle("Freefall · 桌面助手")
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_QuitOnClose, False)
        self._home: QPoint | None = None
        self._drag: QPoint | None = None
        self._avoiding = False
        self._previous = None
        self._data = {}
        self._expanded = self._busy = self._recording = False
        self._dark = False
        self._mode = 0
        self._opacity = .93
        self._visuals = True
        self._indicator = _Indicator(self)
        self._build()
        self.apply_settings({})
        self.update_state({"state": "idle"})

        app = QApplication.instance()
        app.screenRemoved.connect(self._screens_changed)
        app.screenAdded.connect(self._screens_changed)

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 10, 14, 18)
        self.surface = QFrame()
        self.surface.setObjectName("floatSurface")
        outer.addWidget(self.surface)
        self.shadow = QGraphicsDropShadowEffect(self.surface)
        self.shadow.setBlurRadius(24)
        self.shadow.setOffset(0, 4)
        self.shadow.setColor(QColor(18, 37, 74, 48))
        self.surface.setGraphicsEffect(self.shadow)
        main = QVBoxLayout(self.surface)
        main.setContentsMargins(12, 10, 10, 10)
        main.setSpacing(10)
        head = _row(QHBoxLayout(), 8)
        main.addLayout(head)
        head.addWidget(_Emblem())
        self.badge = _label("floatBadge")
        self.badge.setFixedWidth(42)
        self.badge.setAlignment(Qt.AlignCenter)
        head.addWidget(self.badge)
        self.work = QWidget()
        work = _row(QHBoxLayout(self.work), 4)
        self.dot = _label()
        self.dot.setFixedSize(8, 8)
        work.addWidget(self.dot)
        titles = _row(QVBoxLayout(), 0)
        self.status, self.intent = _label("floatTitle"), _label("floatDetail")
        titles.addWidget(self.status)
        titles.addWidget(self.intent)
        work.addLayout(titles, 1)
        self.elapsed = _label("floatTimer")
        self.elapsed.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.elapsed.setFixedWidth(61)
        work.addWidget(self.elapsed)
        self.pause = _Icon("pause", "暂停任务")
        self.pause.clicked.connect(self._pause)
        self.stop = _Icon("stop", "停止任务")
        self.stop.clicked.connect(self.stop_requested.emit)
        self.more = _Icon("more", "展开进度和补充指令")
        self.more.clicked.connect(lambda: self._expand(not self._expanded))
        for button in (self.pause, self.stop, self.more):
            work.addWidget(button)
        head.addWidget(self.work, 1)

        self.composer = QWidget()
        compose = _row(QHBoxLayout(self.composer))
        self.edit = _Edit()
        self.edit.submit_requested.connect(self._send)
        self.edit.editing_started.connect(self._enter_editor)
        self.edit.textChanged.connect(self._resize_editor)
        self.voice = _Icon("mic", "按住说话")
        self.voice.pressed.connect(self.voice_start.emit)
        self.voice.released.connect(self.voice_stop.emit)
        self.send = _Icon("send", "提交任务")
        self.send.clicked.connect(self._send)
        compose.addWidget(self.edit, 1)
        compose.addWidget(self.voice)
        compose.addWidget(self.send)
        head.addWidget(self.composer, 1)
        self.menu = _Icon("menu", "打开 Freefall 主窗口")
        self.menu.clicked.connect(self.open_requested.emit)
        head.addWidget(self.menu)
        self._header = head

        self.drawer = QWidget()
        detail = _row(QVBoxLayout(self.drawer), 7)
        detail.setContentsMargins(5, 4, 5, 2)
        main.addWidget(self.drawer)
        self.task = _label("floatTask")
        detail.addWidget(self.task)
        self.question = _label("floatQuestion")
        self.question.setWordWrap(True)
        self.question.setFixedWidth(435)
        self.question.hide()
        detail.addWidget(self.question)
        self.steps = [_label("floatDetail") for _ in range(4)]
        for line in self.steps:
            detail.addWidget(line)
        self.stats = _label("floatStats")
        detail.addWidget(self.stats)
        modes = _row(QHBoxLayout(), 6)
        self.choices = []
        for i, title in enumerate(("补充指令", "更改目标", "加入队列")):
            button = QPushButton(title)
            button.setObjectName("floatMode")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda _checked, index=i: self._choose(index))
            modes.addWidget(button)
            self.choices.append(button)
        modes.addStretch()
        detail.addLayout(modes)
        self._body = detail
        self.drawer.hide()
        self.work.hide()

    def apply_settings(self, prefs: dict):
        self._dark = prefs.get("theme") == "dark"
        self._opacity = min(1.0, max(0.4, float(prefs.get("opacity", .93))))
        self._visuals = bool(prefs.get("visuals", True))
        if not self._visuals:
            self._indicator.hide()
        pos = prefs.get("position")
        if isinstance(pos, (list, tuple)) and len(pos) == 2 and all(isinstance(k, int) for k in pos):
            self._home = QPoint(*pos)
        dark = self._dark
        surface = "#1b263a" if dark else "#ffffff"
        border = "#36455c" if dark else "#dbe4f1"
        text = "#edf4ff" if dark else "#192a42"
        muted = "#a1b3cf" if dark else "#60748e"
        accent = "#aac9ff" if dark else "#1e59cb"
        tint = "#263e64" if dark else "#eaf2ff"
        self.setStyleSheet(f"""
            QWidget#floatingAssistant {{background:transparent;}}
            QFrame#floatSurface {{background:{surface}; border:1px solid {border}; border-radius:20px;}}
            #floatSurface QWidget {{background:transparent; border:0; color:{text}; padding:0;
                                    font:14px "Microsoft YaHei UI";}}
            #floatSurface QLabel#floatTitle, #floatSurface QLabel#floatTask {{font-weight:600;}}
            #floatSurface QLabel#floatQuestion {{font-size:13px; color:{accent}; background:{tint};
                                                border-radius:8px; padding:9px;}}
            #floatSurface QLabel#floatDetail, #floatSurface QLabel#floatStats {{font-size:12px; color:{muted};}}
            #floatSurface QLabel#floatStats {{padding:5px 0;}}
            #floatSurface QLabel#floatTimer {{font:13px "Consolas"; color:{muted};}}
            #floatSurface QPushButton#floatMode {{font-size:12px; padding:4px 9px; border-radius:7px;
                                                min-height:16px; color:{muted};}}
            #floatSurface QPushButton#floatMode:checked, #floatSurface QPushButton#floatMode:hover {{
                color:{accent}; background:{tint};
            }}
            #floatSurface QPlainTextEdit#floatInput {{font-size:14px; selection-background-color:#2563eb;
                                                     padding:4px 0 0 0;}}
        """)
        for icon in self.findChildren(_Icon):
            icon.dark = dark
            icon.set_kind(icon.kind, icon.title)
        self._opacity_for_state()
        self._refresh()
        self._fit(reset=True)

    def _enter_editor(self):
        if self._busy and self._data.get("state") not in ("paused", "pausing", "asked", "confirm", "stopping"):
            self.editing_started.emit()
        self._opacity_for_state()

    def _opacity_for_state(self):
        dimmed = not self._busy and not self.underMouse() and not self.edit.hasFocus() and not self._recording
        self.setWindowOpacity(self._opacity * (.83 if dimmed else 1.0))

    def enterEvent(self, event):
        self._opacity_for_state()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._opacity_for_state()
        super().leaveEvent(event)

    def _expand(self, value: bool):
        self._expanded = value and self._busy
        self.drawer.setVisible(self._expanded)
        self.more.set_kind("less" if self._expanded else "more", "收起" if self._expanded else "展开进度和补充指令")
        if not self._expanded and self.edit.hasFocus() and self._busy:
            self.return_focus()
        self._fit()
        self._refresh()

    def _choose(self, index):
        self._mode = index
        for i, button in enumerate(self.choices):
            button.setChecked(i == index)
        self._refresh()

    def update_state(self, data: dict):
        previous = self._data.get("state", "idle")
        if data.get("state") == "idle":
            self._data = {"mode": self._data.get("mode", "live")}
        self._data.update(data)
        state = self._data.get("state", "idle")
        busy = state != "idle"
        if self._busy != busy:
            self._busy = busy
            self._avoiding = False
            self.work.setVisible(busy)
            if busy:
                self._header.removeWidget(self.composer)
                self._body.addWidget(self.composer)
            else:
                self._body.removeWidget(self.composer)
                self._header.insertWidget(3, self.composer, 1)
                self._indicator.hide()
            self.composer.show()
            self._choose(0)
            self._expand(False)
            self._fit(reset=True)
        if state == "asked" and previous != "asked":
            self._choose(0)
            self._expand(True)
        self._opacity_for_state()
        self._refresh()

    def _refresh(self):
        state = self._data.get("state", "idle")
        live = self._data.get("mode", "live") == "live"
        self.badge.setText(tr("演示") if self._data.get("demo") else "LIVE" if live else tr("预演"))
        self.badge.setFixedHeight(22)
        ink, bg = ("#ffb5ba", "#502739") if self._dark else ("#cc3346", "#fff0f2")
        if not live:
            ink, bg = ("#abcfff", "#263e64") if self._dark else ("#235fce", "#e9f2ff")
        self.badge.setStyleSheet(f"color:{ink}; background:{bg}; border-radius:7px; font-size:11px; font-weight:700;")
        self.badge.setFixedWidth(max(42, self.badge.fontMetrics().horizontalAdvance(self.badge.text()) + 12))
        prompt = "交给 Freefall 的任务…"
        if self._busy:
            prompt = ("补充新的信息或要求…", "输入新的任务目标…", "输入下一个任务…")[self._mode]
            if state == "asked" and not self._mode:
                prompt = "输入回复后继续…"
        if self._recording:
            prompt = "正在听，松开后转写…"
        self.edit.setPlaceholderText(tr(prompt))
        self.send.setEnabled(bool(self.edit.toPlainText().strip()) and not self._recording
                             and (state not in ("pausing", "confirm", "stopping") or self._mode == 2))
        self.send.setAccessibleName(tr("提交任务") if not self._busy else self.choices[self._mode].text())
        self.send.setToolTip(self.send.accessibleName())
        if not self._busy:
            return
        label, color = _STATES.get(state, ("执行中", "#14b889"))
        self.dot.setStyleSheet(f"background:{color};border-radius:4px;")
        self.status.setText(tr(label))
        detail = self._data.get("text") or ""
        # The worker can also ask an arbitrary question. Keep the model's wording.
        if state != "asked" or detail in (
            "请在目标应用中手动完成验证，再点击继续。请勿在此输入私人凭据。", "请选择要查询的年度（模拟）",
        ):
            detail = message(detail)
        self.intent.elide(detail or self._data.get("task") or tr("正在准备"))
        seconds = int(self._data.get("elapsed") or 0)
        self.elapsed.setText(f"{seconds // 60:02d}:{seconds % 60:02d}")
        self.pause.setEnabled(state not in ("asked", "confirm", "stopping", "pausing"))
        self.stop.setEnabled(state != "stopping")
        self.pause.set_kind("play" if state == "paused" else "pause", "继续任务" if state == "paused" else "暂停任务")
        if not self._expanded:
            return
        self.task.elide(self._data.get("task") or tr("当前任务"))
        self.question.setVisible(state == "asked")
        if state == "asked":
            question = " ".join(str(detail or tr("请补充本次任务的信息")).split())
            self.question.setText(question if len(question) <= 150 else question[:150] + "…")
        steps = list(self._data.get("steps") or [])[-len(self.steps):]
        for i, line in enumerate(self.steps):
            line.setVisible(i < len(steps))
            if i < len(steps):
                item = steps[i]
                if isinstance(item, (tuple, list)):
                    line.elide("   ".join(message(str(part)) for part in item))
                else:
                    line.elide("·   " + message(str(item)))
        turn = self._data.get("turn") or self._data.get("turns") or 0
        stats = tr("第 {0} 轮", turn) + f"     ·     {int(self._data.get('tokens') or 0):,} {tr('Token')}"
        if self._data.get("queued"):
            stats += "     ·     " + tr("排队 {0} 项", self._data["queued"])
        self.stats.elide(stats)
        self._fit()

    def _resize_editor(self):
        lines = max(1, min(4, self.edit.document().lineCount()))
        self.edit.setFixedHeight(34 + (lines - 1) * self.edit.fontMetrics().lineSpacing())
        self._refresh()
        self._fit()

    def _send(self):
        value = self.edit.toPlainText().strip()
        if not value or not self.send.isEnabled():
            return
        self.return_focus()
        self.edit.clear()
        if self._busy and self._mode != 2:
            self.steer.emit(value, self._mode == 1)
        else:
            self.submit.emit(value)

    def _pause(self):
        self.return_focus()
        self.pause_requested.emit()

    def show_input(self):
        self._remember_foreground()
        self.show()
        self._expand(self._busy)
        self.raise_()
        self.activateWindow()
        self.edit.setFocus(Qt.ShortcutFocusReason)

    def set_draft(self, text: str):
        self.show_input()
        self.edit.setPlainText(text)
        self.edit.moveCursor(self.edit.textCursor().MoveOperation.End)

    def set_recording(self, recording: bool):
        self._recording = recording
        self.voice.set_kind("recording" if recording else "mic", "松开后转写" if recording else "按住说话")
        self._opacity_for_state()
        self._refresh()

    def _remember_foreground(self, hwnd=None):
        if sys.platform == "win32" and QApplication.platformName() == "windows":
            try:
                import win32gui
                import win32process

                hwnd = hwnd or win32gui.GetForegroundWindow()
                if hwnd:
                    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
                    if pid != os.getpid():
                        self._previous = hwnd, pid
            except Exception:
                pass

    def return_focus(self):
        self.edit.clearFocus()
        if self._previous:
            import win32gui
            import win32process

            try:
                hwnd, pid = self._previous
                front = win32gui.GetForegroundWindow()
                if front and win32process.GetWindowThreadProcessId(front)[1] == os.getpid():
                    if win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
                        win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass
            self._previous = None
        self._opacity_for_state()

    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and bytes(eventType) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0006 and msg.wParam & 0xFFFF:  # WM_ACTIVATE
                self._remember_foreground(msg.lParam)
            if msg.message == 0x0021:  # WM_MOUSEACTIVATE
                if not self.edit.isVisible() or not self.edit.rect().contains(self.edit.mapFromGlobal(QCursor.pos())):
                    return True, 3  # MA_NOACTIVATE
                self._remember_foreground()
        return super().nativeEvent(eventType, message)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.pos()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            cursor = event.globalPosition().toPoint()
            screen = QApplication.screenAt(cursor) or self.screen()
            self.move(_inside(cursor - self._drag, self.size(), screen.availableGeometry()))
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag is not None and event.button() == Qt.LeftButton:
            self._home = self.pos()
            self._avoiding = False
            self._drag = None
            self.position_changed.emit(self.x(), self.y())
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _fit(self, reset=False):
        screen = QApplication.screenAt(self._home) if self._home is not None else QApplication.primaryScreen()
        screen = screen or QApplication.primaryScreen()
        bounds = screen.availableGeometry()
        # Leave space for the longest translation of the preview badge and mode buttons.
        editor = max(self.edit.fontMetrics().horizontalAdvance(tr(prompt)) for prompt in (
            "交给 Freefall 的任务…", "正在听，松开后转写…",
        ))
        needed = max(518, sum(b.sizeHint().width() for b in self.choices) + 84,
                     476 + self.badge.width(), 232 + editor + self.badge.width())
        width = min(needed, bounds.width())
        self.question.setFixedWidth(max(140, width - 70))
        if self.question.isVisible():
            self.question.setFixedHeight(self.question.heightForWidth(self.question.width()))
        # Reparenting the composer and toggling the drawer both post a layout
        # request. Clear cached child hints before freezing the new bar height.
        self.composer.updateGeometry()
        self._body.invalidate()
        self.drawer.updateGeometry()
        self.surface.layout().invalidate()
        self.surface.updateGeometry()
        self.layout().invalidate()
        self.layout().activate()
        self.setFixedSize(width, self.sizeHint().height())
        if reset or not self._avoiding:
            position = self._home if self._home is not None else QPoint(bounds.center().x() - width // 2, bounds.y() + 10)
        else:
            position = self.pos()
        self.move(_inside(position, self.size(), bounds))

    def _screens_changed(self, *_):
        self._fit(reset=True)

    def showEvent(self, event):
        super().showEvent(event)
        self._fit(reset=True)
        self._refresh()

    def hideEvent(self, event):
        self._indicator.animation.stop()
        self._indicator.hide()
        super().hideEvent(event)

    def target(self, action: str, x: int, y: int, dy: int = 0):
        if not self.isVisible():
            return
        point = _qt_position(x, y)
        if self._drag is None:
            bounds = self.screen().availableGeometry()
            destination = _avoid(self.frameGeometry(), point, bounds)
            if destination != self.pos():
                self._avoiding = True
                self.move(destination)
        if action == "avoid":
            self._indicator.animation.stop()
            self._indicator.hide()
        elif self._visuals:
            self._indicator.start(point, action, dy)
