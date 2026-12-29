"""A keyboard-accessible, in-window tour. The cutout is visual only, never click-through."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .i18n import language, language_box, tr
from .style import icon


class Spotlight(QWidget):
    finished = Signal(str)

    def __init__(self, main):
        super().__init__(main)
        self.hide()
        self.setProperty("i18n_skip", True)
        self.main = main
        self.active = False
        self.index = 0
        self.highlight = QRect()
        self.steps = (
            (main.edit, "task", "写下你想完成的任务"),
            (main.mode, "check", "先确认执行模式"),
            (main.bar_button, "float", "随时暂停或接管"),
            (main.items[2], "history", "在历史记录里找回答案"),
            (main.items[6], "settings", "连接你的模型"),
        )
        self.setAttribute(Qt.WA_NoMousePropagation)
        self.card = QFrame(self)
        self.card.setObjectName("guideCard")
        box = QVBoxLayout(self.card)
        box.setContentsMargins(23, 18, 23, 19)
        box.setSpacing(0)
        header = QHBoxLayout()
        header.setSpacing(9)
        self.symbol = QLabel()
        self.symbol.setAlignment(Qt.AlignCenter)
        self.symbol.setFixedSize(30, 30)
        self.symbol.setObjectName("guideIcon")
        self.counter = QLabel()
        self.counter.setObjectName("guideCount")
        self.language_box = language_box()
        self.language_box.setFixedWidth(131)
        self.language_box.setObjectName("guideLanguage")
        self.language_box.setCursor(Qt.PointingHandCursor)
        self.skip_button = self._button("跳过", lambda: self.end("skip"), "guideLink")
        self.settings_button = self._button("去设置", lambda: self.end("settings"), "guideLink")
        header.addWidget(self.symbol)
        header.addWidget(self.counter)
        header.addStretch()
        header.addWidget(self.language_box)
        header.addWidget(self.skip_button)
        header.addWidget(self.settings_button)
        box.addLayout(header)
        box.addSpacing(12)
        self.heading = QLabel()
        self.heading.setObjectName("guideTitle")
        box.addWidget(self.heading)
        box.addSpacing(7)
        self.body = QLabel()
        self.body.setObjectName("guideBody")
        self.body.setWordWrap(True)
        self.body.setTextFormat(Qt.PlainText)
        box.addWidget(self.body)
        box.addSpacing(19)
        footer = QHBoxLayout()
        footer.setSpacing(9)
        self.progress = []
        for _ in self.steps:
            mark = QWidget()
            mark.setFixedSize(7, 7)
            mark.setAttribute(Qt.WA_StyledBackground)
            self.progress.append(mark)
            footer.addWidget(mark)
        footer.addStretch()
        self.back_button = self._button("上一步", self.previous, "guideBack")
        self.next_button = self._button("下一步", self.advance, "guideNext")
        footer.addWidget(self.back_button)
        footer.addWidget(self.next_button)
        box.addLayout(footer)
        main.installEventFilter(self)
        for target, _, _ in self.steps:
            target.installEventFilter(self)

    @staticmethod
    def _button(text, action, name):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setObjectName(name)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(action)
        return button

    @property
    def target(self):
        return self.steps[self.index][0]

    def _description(self):
        ui = self.main.ui
        shortcut = ui.prefs["hotkeys"]["pause"]
        pause = tr("也可以按 {0} 暂停或继续。", shortcut) if shortcut else ""
        if ui.controller.fixture:
            mode = "演示使用模拟画面，不会操作电脑。正常使用时，预演只生成计划，LIVE 会实际操作桌面。"
        elif self.main.mode.currentIndex():
            mode = "当前为预演，只生成计划。切换到 LIVE 后，Freefall 会在桌面上点击和输入。"
        elif ui.auto_approve:
            mode = "当前为 LIVE，已开启自动同意。发送、删除等操作也可能自动执行。初次尝试建议先选「预演」。"
        else:
            mode = "当前为 LIVE，会在桌面上点击和输入。初次尝试建议先选「预演」，只看计划。"
        content = (
            "试试「列出今天的未读邮件，不要回复」。\n按 Enter 提交，Shift + Enter 换行。",
            mode,
            "打开悬浮条可以查看进度和补充指令。{0}连按两次 Esc 可紧急停止任务。",
            "双击记录，查看结果、操作步骤和资源用量。\n还在排队的任务可以去「任务队列」查看。",
            "在「模型与网关」中配置可信的服务。任务、画面和录制的语音可能发送到该网关。可从设置中心重看引导。",
        )[self.index]
        return tr(content, pause) if self.index == 2 else tr(content)

    def begin(self):
        self.active = True
        self.index = 0
        self.setGeometry(self.main.rect())
        self.render_step()
        self.show()
        self.raise_()
        self.next_button.setFocus(Qt.OtherFocusReason)

    def end(self, reason="cancel"):
        if self.active:
            self.active = False
            self.hide()
            self.finished.emit(reason)

    def previous(self):
        if self.index:
            self.index -= 1
            self.render_step()

    def advance(self):
        if self.index == len(self.steps) - 1:
            self.end("done")
        else:
            self.index += 1
            self.render_step()

    def render_step(self):
        if not self.active:
            return
        dark = self.main.ui.dark
        self.paper = QColor("#1c293e" if dark else "#ffffff")
        accent, tint, text, muted, edge = (
            ("#9ec6ff", "#283f63", "#f4f8ff", "#c0cfe4", "#425573") if dark else
            ("#205cd6", "#ebf2ff", "#132641", "#4d617f", "#d7e1f0")
        )
        self.card.setStyleSheet(f"""
            QFrame#guideCard {{background:transparent; border:0;}}
            QLabel#guideIcon {{background:{tint}; border-radius:9px;}}
            QLabel#guideCount {{font-size:13px; color:{accent}; font-weight:600;}}
            QLabel#guideTitle {{font-size:20px; font-weight:700; color:{text};}}
            QLabel#guideBody {{font-size:14px; color:{muted};}}
            QComboBox#guideLanguage {{font-size:13px; padding:5px 8px; background:{tint}; color:{text};
                                      border:none; border-radius:7px;}}
            QComboBox#guideLanguage:focus {{border:1px solid {accent};}}
            QPushButton#guideLink {{border:0; padding:5px 7px; background:transparent; color:{muted};}}
            QPushButton#guideBack {{background:transparent; border:1px solid {edge}; color:{text}; padding:7px 14px;}}
            QPushButton#guideLink:hover, QPushButton#guideBack:hover {{background:{tint};color:{accent};}}
            QPushButton#guideNext {{background:#2563eb;color:white;font-weight:600;border:0;padding:8px 19px;}}
            QPushButton#guideNext:hover {{background:#174dce;}}
            QPushButton#guideBack:focus, QPushButton#guideLink:focus {{background:{tint};color:{accent};}}
        """)
        _, symbol, title = self.steps[self.index]
        self.symbol.setPixmap(icon(symbol, accent, 19).pixmap(19))
        self.counter.setText(f"{tr('使用引导')}   {self.index + 1} / {len(self.steps)}")
        self.heading.setText(tr(title))
        self.body.setText(self._description())
        self.next_button.setAccessibleDescription("  ".join([self.counter.text(), self.heading.text(), self.body.text()]))
        self.skip_button.setText(tr("跳过"))
        self.skip_button.setToolTip(tr("跳过引导 (Esc)"))
        self.settings_button.setText(tr("去设置"))
        self.back_button.setText(tr("上一步"))
        self.back_button.setToolTip(tr("上一步 (←)"))
        self.next_button.setToolTip(tr("继续 (Enter 或 →)"))
        last = self.index == len(self.steps) - 1
        self.skip_button.setVisible(not last)
        self.settings_button.setVisible(last)
        self.back_button.setVisible(self.index > 0)
        self.next_button.setText(tr("完成" if last else "下一步  →"))
        for i, mark in enumerate(self.progress):
            mark.setFixedWidth(22 if i == self.index else 7)
            mark.setStyleSheet(f"background:{accent if i == self.index else edge};border-radius:3px;")
        self.place()
        self.next_button.setFocus(Qt.OtherFocusReason)

    def place(self):
        """Use Qt logical coordinates, including when the window moves between displays."""
        if not self.active:
            return
        target = self.target
        self.highlight = QRect(target.mapTo(self.main, QPoint()), target.size()).adjusted(-5, -5, 5, 5)
        rect = self.highlight
        w, pad, gap = (424 if language().startswith("zh") else 480), 18, 21
        self.card.layout().invalidate()
        h = self.card.layout().totalHeightForWidth(w)
        h = max(h, self.card.minimumSizeHint().height())
        center = rect.center()
        if target in (self.main.bar_button, self.main.items[2], self.main.items[6]):
            self.side = "right"
            x, y = rect.right() + gap, center.y() - h // 2
        else:
            x = center.x() - w // 2
            if rect.bottom() + gap + h <= self.height() - pad:
                self.side, y = "below", rect.bottom() + gap
            elif rect.top() >= h + gap + pad:
                self.side, y = "above", rect.top() - h - gap
            else:
                self.side = "right"
                x, y = rect.right() + gap, center.y() - h // 2
        x = max(pad, min(x, self.width() - w - pad))
        y = max(pad, min(y, self.height() - h - pad))
        self.card.setGeometry(x, y, w, h)
        self.card.layout().activate()
        self.update()

    def paintEvent(self, event):
        if not self.active:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mask = QPainterPath()
        mask.addRect(QRectF(self.rect()))
        hole = QRectF(self.highlight)
        mask.addRoundedRect(hole, 12, 12)
        p.fillPath(mask, QColor(5, 14, 34, 168 if self.main.ui.dark else 151))
        p.setBrush(Qt.NoBrush)
        for extent, pen in ((3, QPen(QColor(91, 150, 255, 68), 6)), (0, QPen(QColor("#78afff"), 2))):
            p.setPen(pen)
            p.drawRoundedRect(hole.adjusted(-extent, -extent, extent, extent), 12 + extent, 12 + extent)
        card = QRectF(self.card.geometry())
        p.setPen(Qt.NoPen)
        for offset in range(12, 0, -2):
            p.setBrush(QColor(3, 14, 42, 10))
            p.drawRoundedRect(card.adjusted(-offset, -offset + 5, offset, offset + 5), 16 + offset, 16 + offset)
        p.setBrush(self.paper)
        p.drawRoundedRect(card, 16, 16)
        if self.side == "right":
            x = card.left()
            y = max(card.top() + 25, min(hole.center().y(), card.bottom() - 25))
            tip = [(x + 1, y - 10), (x - 10, y), (x + 1, y + 10)]
        else:
            x = max(card.left() + 25, min(hole.center().x(), card.right() - 25))
            y, d = (card.top(), 1) if self.side == "below" else (card.bottom(), -1)
            tip = [(x - 10, y + d), (x, y - d * 10), (x + 10, y + d)]
        p.drawPolygon(QPolygonF([QPoint(round(x), round(y)) for x, y in tip]))
        p.end()

    def eventFilter(self, obj, event):
        if self.active and obj is self.target and event.type() in (QEvent.Move, QEvent.Resize):
            self.place()
        if self.active and obj is self.main:
            if event.type() == QEvent.Hide:
                self.end()
            elif event.type() in (QEvent.Resize, QEvent.LayoutRequest):
                self.setGeometry(self.main.rect())
                self.place()
        return False

    def filter_input(self, obj, event):
        if not self.active or not isinstance(obj, QWidget) or obj.window() is not self.main:
            return False
        kind = event.type()
        if kind == QEvent.KeyPress:
            key = event.key()
            if obj is self.language_box and key not in (Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Escape):
                return False
            if key in (Qt.Key_Tab, Qt.Key_Backtab):
                buttons = [b for b in (self.language_box, self.skip_button, self.settings_button,
                                       self.back_button, self.next_button)
                           if b.isVisible()]
                current = buttons.index(obj) if obj in buttons else 0
                step = -1 if key == Qt.Key_Backtab or event.modifiers() & Qt.ShiftModifier else 1
                buttons[(current + step) % len(buttons)].setFocus(Qt.TabFocusReason)
            elif not event.isAutoRepeat():
                if key == Qt.Key_Escape:
                    self.end("skip")
                elif key == Qt.Key_Left:
                    self.previous()
                elif key == Qt.Key_Right:
                    self.advance()
                elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                    if isinstance(obj, QPushButton) and self.card.isAncestorOf(obj):
                        obj.click()
                    else:
                        self.advance()
            return True
        if not self.isAncestorOf(obj) and obj is not self:
            return kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick,
                            QEvent.Wheel, QEvent.ContextMenu, QEvent.InputMethod, QEvent.Drop, QEvent.Shortcut)
        return False
