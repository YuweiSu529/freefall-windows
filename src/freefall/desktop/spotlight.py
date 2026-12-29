"""A keyboard-accessible, in-window tour. Only the current setup field accepts input."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF, QRegion
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QVBoxLayout, QWidget,
)

from .guide_library import GuideLibrary, PAGES, TABS, TOPICS, home_steps
from .guide_records import record_steps
from .guide_settings import settings_steps
from .guide_simulation import create_simulation
from .i18n import bind_ui, language, language_box, message, tr
from .preferences import check_gateway_key, gateway_base, model_spec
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
        self.gateway = False
        self.simulation = None
        self.topic = "overview"
        self.library = GuideLibrary(self)
        self.library.closed.connect(lambda: self.end("done"))
        self._error = ""
        self._overview = (
            (main.edit, "task", "写下你想完成的任务"),
            (main.mode, "check", "先确认执行模式"),
            (main.bar_button, "float", "随时暂停或接管"),
            (main.items[2], "history", "在历史记录里找回答案"),
            (main.items[6], "settings", "连接你的模型"),
        )
        settings = main.settings
        self.steps = self._overview
        self._setup = (
            (settings.source, "settings", "使用自己的 URL 和 Key",
             "选择「独立 HTTPS 网关」，无需 model_info.txt。可直接操作高亮区域。仅点击「保存设置」才会写入网关配置。"),
            (settings.url, "route", "填写接口地址",
             "填服务商提供的 HTTPS 基础地址，例如 https://api.example.com/v1。程序会自动追加 /chat/completions，地址里不要放密钥。"),
            (settings.secret, "check", "填写专用密钥",
             "粘贴原始 Key，不加 Bearer。首次配置或更换地址要填新密钥。同一地址留空会沿用已保存的密钥。"),
            (settings.models["provider"], "task", "选择规划模型",
             "填写新网关支持的模型 ID。规划模型要能看懂截图并决定下一步操作。请核对全部四个模型。"),
            (settings.models["decider"], "check", "选择判断模型",
             "这个模型负责判断风险和核验结果。选择能理解画面、稳定输出结构化结果的模型。"),
            (settings.models["grounder"], "route", "选择定位模型",
             "需要更精细的定位时会使用这个模型。请选择能读图并返回坐标的视觉模型。"),
            (settings.models["stt"], "mic", "选择语音模型",
             "填语音转写模型的 ID。只用键盘也要保留一个有效格式的 ID。使用语音时，网关需要支持 /audio/transcriptions。"),
            (settings.save_button, "check", "保存并验证",
             "点击高亮按钮保存所有设置。密钥框清空属正常。保存不测试连接，请在无敏感内容的画面上用「预演」验证。"),
        )
        self._layout_timer = QTimer(self, singleShot=True)
        self._layout_timer.timeout.connect(self.place)
        for i in range(settings.tabs.count()):
            area = settings.tabs.widget(i)
            area.verticalScrollBar().valueChanged.connect(self._schedule_place)
            area.viewport().installEventFilter(self)
        settings.source.currentIndexChanged.connect(self._source_changed)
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
        self.directory_button = self._button("教程目录", None, "guideLink")
        footer.addWidget(self.directory_button)
        self.progress = []
        for _ in self._overview:
            mark = QWidget()
            mark.setFixedSize(7, 7)
            mark.setAttribute(Qt.WA_StyledBackground)
            self.progress.append(mark)
            footer.addWidget(mark)
        self.api_button = self._button("配置 API", None, "guideLink")
        footer.addWidget(self.api_button)
        footer.addStretch()
        self.back_button = self._button("上一步", self.previous, "guideBack")
        self.next_button = self._button("下一步", self.advance, "guideNext")
        footer.addWidget(self.back_button)
        footer.addWidget(self.next_button)
        box.addLayout(footer)
        main.installEventFilter(self)
        for target, *_ in (*self._overview, *self._setup):
            target.installEventFilter(self)

    @staticmethod
    def _button(text, action, name):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setObjectName(name)
        button.setCursor(Qt.PointingHandCursor)
        if action is not None:
            button.clicked.connect(action)
        return button

    @property
    def target(self):
        widget = self.steps[self.index][0]
        if isinstance(widget, QTableWidget):
            return widget.horizontalHeader().viewport()
        return widget

    def _description(self):
        ui = self.main.ui
        if self.topic != "overview":
            if self._error:
                return message(self._error)
            text = tr(self.steps[self.index][3])
            if ui.controller.fixture and self.target is self.main.settings.secret:
                text = tr("演示使用独立配置。请勿在此填写真实密钥，请在正常启动后配置。") + "\n" + text
            return text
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

    def _source_changed(self):
        if self.active and self.gateway and self.index == 0:
            self.render_step()

    def save_failed(self, error):
        if self.active and self.gateway:
            self._error = error
            # A blank walkthrough is fine. Saving, however, needs a usable profile.
            settings = self.main.settings
            if not settings.url.text().strip():
                self.index = 1
            elif error == "启用或更换独立网关时，请输入该地址专用的密钥。":
                self.index = 2
            else:
                for index, field in enumerate(settings.models.values(), 3):
                    if not field.text().strip():
                        self.index = index
                        break
            self.render_step()

    def _remove_simulation(self):
        if self.simulation is not None:
            self.main.pages.removeWidget(self.simulation)
            self.simulation.deleteLater()
            self.simulation = None

    def begin(self, topic="overview"):
        self.active = True
        self.topic = topic
        self.gateway = topic == "gateway"
        self._error = ""
        self.clearMask()
        self._remove_simulation()
        self.index = 0
        main = self.main
        self.card.hide()
        self.library.hide()
        self.steps = self._overview
        if topic == "directory":
            main.go(self.main.ui._guide_page)
        elif topic in TABS:
            main.go(6)
            main.settings.tabs.setCurrentIndex(TABS[topic])
            self.steps = self._setup if self.gateway else settings_steps(main, topic)
        elif topic in ("bar", "result"):
            self.simulation, self.steps = create_simulation(main, topic)
            main.pages.addWidget(self.simulation)
            main.pages.setCurrentWidget(self.simulation)
        elif topic in PAGES:
            main.go(PAGES[topic])
            self.steps = home_steps(main) if topic == "home" else record_steps(main, topic)
        else:
            main.go(0)
        self.setGeometry(main.rect())
        self.render_step()
        self.show()
        self.raise_()
        if topic == "directory":
            self.library.show()
            self.library.buttons["gateway"].setFocus(Qt.OtherFocusReason)
        else:
            self.card.show()
            self.next_button.setFocus(Qt.OtherFocusReason)
        self._schedule_place()

    def end(self, reason="cancel"):
        if self.active:
            self.active = False
            self._layout_timer.stop()
            self.hide()
            self.clearMask()
            self._remove_simulation()
            self.finished.emit(reason)
            self.steps = self._overview
            self.index = 0

    def previous(self):
        if self.index:
            self._error = ""
            self.index -= 1
            self.render_step()

    def _check_field(self):
        if not isinstance(self.target, QLineEdit) or not self.target.text().strip():
            return
        settings = self.main.settings
        if self.target is settings.url:
            gateway_base(settings.url.text())
        elif self.target is settings.secret:
            check_gateway_key(settings.secret.text())
        else:
            for role, field in settings.models.items():
                if self.target is field:
                    model_spec(role, field.text())

    def advance(self):
        if self.gateway:
            try:
                self._check_field()
            except ValueError as exc:
                self._error = str(exc)
                self.render_step()
                return
        if self.gateway and self.index == 0:
            source = self.main.settings.source
            source.setCurrentIndex(source.findData("custom"))
        self._error = ""
        if self.index == len(self.steps) - 1:
            self.end("done")
        else:
            self.index += 1
            self.render_step()

    def render_step(self):
        if not self.active:
            return
        dark = self.main.ui.dark
        if self.topic == "directory":
            self.library.render(dark)
            self.place()
            return
        if self.simulation is not None:
            bind_ui(self.simulation)
            self.main.title.setText(tr(TOPICS[self.topic][1]))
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
        _, symbol, title = self.steps[self.index][:3]
        self.symbol.setPixmap(icon(symbol, accent, 19).pixmap(19))
        caption = tr("网关设置引导" if self.gateway else
                     "使用引导" if self.topic == "overview" else TOPICS[self.topic][1])
        count = f"{self.index + 1} / {len(self.steps)}"
        caption = self.counter.fontMetrics().elidedText(caption, Qt.ElideRight, 176)
        self.counter.setText(f"{caption}   {count}")
        self.directory_button.setText(tr("教程目录"))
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
        self.settings_button.setVisible(last and self.topic == "overview")
        self.api_button.setVisible(self.topic == "overview" and (self.index == 0 or last))
        self.api_button.setText(tr("配置 API"))
        self.api_button.setToolTip(tr("网关设置引导"))
        self.back_button.setVisible(self.index > 0)
        if self.gateway and last:
            action = "结束引导"
        elif self.gateway and self.index == 0 and self.main.settings.source.currentData() == "shared":
            action = "使用独立网关"
        else:
            action = "完成" if last else "下一步  →"
        self.next_button.setText(tr(action))
        self.body.setStyleSheet("color:#db5364;" if self._error else "")
        for i, mark in enumerate(self.progress):
            mark.setVisible(self.topic == "overview" and 0 < self.index < len(self.steps) - 1)
            mark.setFixedWidth(22 if i == self.index else 7)
            mark.setStyleSheet(f"background:{accent if i == self.index else edge};border-radius:3px;")
        self.place()
        self._schedule_place()
        focus = self.target if self.gateway and isinstance(self.target, QLineEdit) else self.next_button
        focus.setFocus(Qt.OtherFocusReason)

    def _schedule_place(self):
        if self.active:
            self._layout_timer.start(0)

    def place(self):
        """Use Qt logical coordinates, including when the window moves between displays."""
        if not self.active:
            return
        if self.topic == "directory":
            w, h = min(self.width() - 42, 870), min(self.height() - 36, 546)
            self.library.setGeometry((self.width() - w) // 2, (self.height() - h) // 2, w, h)
            self.update()
            return
        target = self.target
        w, pad, gap = (424 if language().startswith("zh") else 480), 18, 21
        if self.topic != "overview":
            w = min(self.width() - 2 * pad, 582)
        self.card.layout().invalidate()
        h = max(self.card.layout().totalHeightForWidth(w), self.card.minimumSizeHint().height())

        def bounds(widget):
            return QRect(widget.mapTo(self.main, QPoint()), widget.size())

        actual = bounds(target)
        if self.topic in TABS:
            area = self.main.settings.tabs.widget(TABS[self.topic])
            if area.isAncestorOf(target):
                area.widget().layout().activate()
                area.ensureWidgetVisible(target, 2, 14)
                actual = bounds(target)
                # Leave room above or below the field for a translated card on small screens.
                margin = h + gap + pad + 6
                if actual.top() < margin and self.height() - actual.bottom() < margin:
                    bar = area.verticalScrollBar()
                    delta = actual.bottom() + margin - self.height()
                    if bar.value() + delta > bar.maximum():
                        delta = actual.top() - margin
                    bar.setValue(bar.value() + delta)
                    actual = bounds(target)
                actual = actual.intersected(bounds(area.viewport()))
            if self.gateway:
                self.setMask(QRegion(self.rect()).subtracted(QRegion(actual)))
        self.highlight = actual.adjusted(-5, -5, 5, 5)
        rect = self.highlight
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
        if self.topic == "directory":
            p.fillRect(self.rect(), QColor(5, 14, 34, 155))
            p.end()
            return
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
        if self.active and event.type() in (QEvent.Move, QEvent.Resize):
            self._schedule_place()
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
        editing = self.gateway and obj is self.target
        if kind == QEvent.KeyPress:
            key = event.key()
            if editing and key not in (Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Escape):
                if key in (Qt.Key_Enter, Qt.Key_Return) and isinstance(obj, QLineEdit):
                    if not event.isAutoRepeat():
                        self.advance()
                    return True
                return False
            if key == Qt.Key_F1:
                self.main.ui.open_library()
                return True
            if obj in (self.language_box, self.library.language_box) and key not in (Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Escape):
                return False
            if key in (Qt.Key_Tab, Qt.Key_Backtab):
                controls = [self.language_box, self.skip_button, self.settings_button,
                            self.api_button, self.directory_button, self.back_button, self.next_button]
                if self.topic == "directory":
                    controls = self.library.controls()
                if self.gateway:
                    controls.insert(0, self.target)
                buttons = [b for b in controls if b.isVisible() and b.isEnabled()]
                current = buttons.index(obj) if obj in buttons else 0
                step = -1 if key == Qt.Key_Backtab or event.modifiers() & Qt.ShiftModifier else 1
                buttons[(current + step) % len(buttons)].setFocus(Qt.TabFocusReason)
            elif not event.isAutoRepeat():
                if key == Qt.Key_Escape:
                    self.end("skip")
                elif self.topic == "directory":
                    tiles = list(self.library.buttons.values())
                    shifts = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_Down: 3, Qt.Key_Up: -3}
                    if key in shifts and obj in tiles:
                        tiles[(tiles.index(obj) + shifts[key]) % len(tiles)].setFocus(Qt.TabFocusReason)
                    elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and isinstance(obj, QPushButton):
                        if self.library.isAncestorOf(obj):
                            obj.click()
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
        if not editing and not self.isAncestorOf(obj) and obj is not self:
            return kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick,
                            QEvent.Wheel, QEvent.ContextMenu, QEvent.InputMethod, QEvent.Drop, QEvent.Shortcut)
        return False
