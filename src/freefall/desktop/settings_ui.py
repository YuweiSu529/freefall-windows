"""Desktop settings. Apply appearance immediately and execution changes to subsequent sessions."""

from __future__ import annotations

import tomllib
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFrame, QHBoxLayout, QKeySequenceEdit, QLabel, QLineEdit,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QSpinBox, QStyle, QStyleOptionButton, QTabWidget, QVBoxLayout,
    QWidget,
)

from .hotkeys import parse_hotkey
from .i18n import bind_ui, language_box, message, tr
from .preferences import (
    DEFAULTS, MODELS, custom_endpoint, load_preferences, load_profile, model_spec, save_settings,
)
from .voice import _MODEL_INFO

_ACTIONS = {"toggle": "唤出或隐藏悬浮条", "voice": "按住说话", "pause": "暂停或继续", "history": "历史记录"}
_ROLE_TITLES = {"provider": "画面理解与规划", "decider": "安全与结果判断", "grounder": "备用视觉定位", "stt": "语音转写"}
_STRATEGIES = {
    "windows_app_priority": "优先切换到已打开的目标窗口",
    "windows_navigation": "引导模型探索菜单、页签与滚动区域",
    "windows_exploration": "自动追踪界面变化，必要时受控回退或翻页",
    "windows_route_memory": "复用已核验的路线提示，保留 30 天",
}


class _Switch(QCheckBox):
    """Draw a visible on/off switch while keeping checkbox keyboard and accessibility semantics."""

    def __init__(self, text):
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setStyleSheet(
            "QCheckBox { spacing: 10px; padding: 2px 0; }"
            "QCheckBox::indicator { width: 32px; height: 18px; border: none; background: transparent; }"
        )

    def minimumSizeHint(self):
        return QSize(160, max(22, self.fontMetrics().height() + 4))

    def heightForWidth(self, width):
        text = self.fontMetrics().boundingRect(0, 0, max(1, width - 44), 10000, Qt.TextWordWrap, self.text())
        return max(self.minimumSizeHint().height(), text.height() + 4)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            self.setMinimumHeight(self.heightForWidth(event.size().width()))

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        painter = QPainter(self)
        # Qt's single-line checkbox clips longer translations in the scroll area.
        option.text = ""
        self.style().drawControl(QStyle.ControlElement.CE_CheckBox, option, painter, self)
        painter.setPen(self.palette().windowText().color())
        painter.drawText(self.rect().adjusted(44, 0, 0, 0), Qt.AlignVCenter | Qt.TextWordWrap, self.text())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setOpacity(1 if self.isEnabled() else 0.38)
        painter.setBrush(QColor("#2563EB" if self.isChecked() else "#94A3B8"))
        painter.drawRoundedRect(rect, 9, 9)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(rect.x() + (17 if self.isChecked() else 3), rect.y() + 3, 12, 12)
        painter.end()


def _label(text, name=""):
    item = QLabel(text)
    item.setTextFormat(Qt.TextFormat.PlainText)
    item.setObjectName(name)
    item.setWordWrap(True)
    return item


def _combo(items):
    widget = QComboBox()
    for label, value in items:
        widget.addItem(label, value)
    widget.setMinimumWidth(180)
    return widget


def _spin(minimum, maximum, suffix, *, decimal=False):
    widget = QDoubleSpinBox() if decimal else QSpinBox()
    if decimal:
        widget.setDecimals(2)
        widget.setSingleStep(0.5)
    widget.setRange(minimum, maximum)
    widget.setSuffix(suffix)
    widget.setMinimumWidth(150)
    return widget


def _row(layout, caption, widget, *, wide=False):
    line = QHBoxLayout()
    text = _label(caption)
    text.setMinimumWidth(136)
    line.addWidget(text, 0 if wide else 1)
    line.addWidget(widget, 1 if wide else 0)
    widget.setAccessibleName(caption)
    layout.addLayout(line)


def _card(page, title, info=""):
    card = QFrame()
    card.setObjectName("card")
    content = QVBoxLayout(card)
    content.setContentsMargins(18, 15, 18, 17)
    content.setSpacing(10)
    content.addWidget(_label(title, "sectionTitle"))
    if info:
        content.addWidget(_label(info, "muted"))
    page.addWidget(card)
    return content


class SettingsPage(QWidget):
    saved = Signal(dict)
    save_failed = Signal(str)

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self.setObjectName("sheet")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.root = Path(root)
        self._profile = {}
        self._snapshot = b""
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        self.title = _label("设置中心", "pageTitle")
        body.addWidget(self.title)
        toolbar = QHBoxLayout()
        language_label = _label("界面语言")
        self.language_box = language_box()
        self.language_box.setAccessibleName("界面语言")
        self.language_box.setToolTip("选择后立即生效并自动保存。")
        self.language_box.setMinimumWidth(130)
        language_label.setBuddy(self.language_box)
        toolbar.addWidget(language_label)
        toolbar.addWidget(self.language_box)
        toolbar.addStretch(1)
        self.guide_button = QPushButton("重看使用引导")
        self.guide_button.setObjectName("text")
        self.guide_button.setCursor(Qt.PointingHandCursor)
        self.gateway_guide_button = QPushButton("配置 API")
        self.gateway_guide_button.setToolTip("网关设置引导")
        self.gateway_guide_button.setObjectName("text")
        self.gateway_guide_button.setCursor(Qt.PointingHandCursor)
        toolbar.addWidget(self.gateway_guide_button)
        toolbar.addWidget(self.guide_button)
        body.addLayout(toolbar)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.tabBar().setStyleSheet("QTabBar::tab { padding: 9px 11px; }")
        body.addWidget(self.tabs, 1)
        self.checks = {}
        self._models(self._tab("模型与网关"))
        self._engine(self._tab("执行与安全"))
        self._appearance(self._tab("外观与通知"))
        self._keyboard(self._tab("快捷键与数据"))
        footer = QHBoxLayout()
        footer.setSpacing(10)
        self.feedback = _label("", "muted")
        self.feedback.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer.addWidget(self.feedback, 1)
        reload_button = QPushButton("重新加载")
        self.reload_button = reload_button
        reload_button.clicked.connect(self.reload)
        footer.addWidget(reload_button)
        self.save_button = QPushButton("保存设置")
        self.save_button.setObjectName("primary")
        self.save_button.clicked.connect(self.save)
        footer.addWidget(self.save_button)
        body.addLayout(footer)
        self.reload()
        bind_ui(self)
        self.retranslate()

    def _tab(self, title):
        area = QScrollArea()
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        widget = QWidget()
        widget.setObjectName("sheet")
        area.viewport().setObjectName("sheet")
        area.setWidget(widget)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 12, 8, 6)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.setSpacing(12)
        self.tabs.addTab(area, title)
        return layout

    def _check(self, layout, name, caption):
        item = _Switch(caption)
        self.checks[name] = item
        layout.addWidget(item)
        return item

    def _models(self, page):
        models = _card(page, "模型分工", "使用兼容接口的模型 ID。普通桌面任务由规划模型直接定位。")
        self.models = {}
        for field, label in _ROLE_TITLES.items():
            control = QLineEdit()
            control.setMaxLength(200)
            control.setPlaceholderText("供应商/模型标识")
            _row(models, label, control, wide=True)
            self.models[field] = control
        api = _card(page, "API 网关", "任务、画面及录制的语音会发送至选定的网关。请仅使用可信服务。")
        self.source = _combo([("共享配置", "shared"), ("独立 HTTPS 网关", "custom")])
        _row(api, "连接方式", self.source)
        self.shared = _label("", "muted")
        api.addWidget(self.shared)
        self.custom = QWidget()
        custom = QVBoxLayout(self.custom)
        custom.setContentsMargins(0, 0, 0, 0)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://gateway.example.com/v1")
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        # A draft key must not follow the user to a different server.
        self.url.textEdited.connect(self.secret.clear)
        self.secret.setPlaceholderText("更换网关后需输入新密钥")
        _row(custom, "接口地址", self.url, wide=True)
        _row(custom, "专用密钥", self.secret, wide=True)
        custom.addWidget(_label("密钥由本机 Windows 账户加密保护。切回共享配置后保存，会清除独立密钥。", "muted"))
        api.addWidget(self.custom)
        self.source.currentIndexChanged.connect(self._source_changed)

    def _source_changed(self):
        custom = self.source.currentData() == "custom"
        self.custom.setVisible(custom)
        self.shared.setVisible(not custom)
        self.secret.clear()
        if custom and self._feedback_text == "切换到共享配置并保存会清除独立密钥。":
            self._message("模型与执行设置对后续任务生效。")
        if not custom and getattr(self, "_saved_custom", False):
            self._message("切换到共享配置并保存会清除独立密钥。")

    def _engine(self, page):
        execution = _card(page, "任务执行", "暂停期间不计时。模型连接仅在本轮尚未派发操作时自动重试。")
        self.mode = _combo([("LIVE · 控制桌面", "live"), ("预演 · 仅规划", "dry-run")])
        self.timeout = _spin(1, 86400, " 秒")
        self.turns = _spin(1, 9999, " 轮")
        self.retries = _spin(0, 5, " 次")
        self.response = _spin(0.05, 60, " 秒", decimal=True)
        self.risk_timeout = _spin(0.1, 120, " 秒", decimal=True)
        _row(execution, "默认模式", self.mode)
        _row(execution, "任务时限", self.timeout)
        _row(execution, "连接重试", self.retries)
        _row(execution, "界面响应等待", self.response)
        _row(execution, "判断模型超时", self.risk_timeout)
        self.unlimited = self._check(execution, "unlimited_live_turns", "LIVE 不限制执行轮数")
        self.unlimited.toggled.connect(self.turns.setDisabled)
        _row(execution, "轮数上限", self.turns)
        nav = _card(page, "导航与恢复")
        for key, title in _STRATEGIES.items():
            self._check(nav, key, title)
        self.checks["windows_navigation"].toggled.connect(self._sync_navigation)
        self.checks["windows_exploration"].toggled.connect(self._sync_navigation)
        safety = _card(page, "操作确认", "使用真实桌面时，连按两次 Esc 可紧急停止。")
        self._check(safety, "auto_approve_live", "LIVE 自动同意可确认的操作")
        safety.addWidget(_label("自动同意包括发送、删除、付款等敏感操作。关闭后逐项处理确认请求。", "muted"))
        self._check(safety, "resource_report", "记录资源用量和网关回报的费用")

    def _sync_navigation(self):
        on = self.checks["windows_navigation"].isChecked()
        self.checks["windows_exploration"].setEnabled(on)
        self.checks["windows_route_memory"].setEnabled(on and self.checks["windows_exploration"].isChecked())

    def _appearance(self, page):
        ui = _card(page, "桌面与悬浮条")
        self.theme = _combo([("跟随系统", "system"), ("浅色", "light"), ("深色", "dark")])
        _row(ui, "主题", self.theme)
        slider_box = QWidget()
        line = QHBoxLayout(slider_box)
        line.setContentsMargins(0, 0, 0, 0)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(40, 100)
        self.percent = _label("")
        self.percent.setMinimumWidth(52)
        self.opacity.valueChanged.connect(lambda value: self.percent.setText(f"{value} %"))
        line.addWidget(self.opacity, 1)
        line.addWidget(self.percent)
        _row(ui, "悬浮条不透明度", slider_box, wide=True)
        self._check(ui, "visuals", "显示点击、滚动、输入与回退提示")
        self._check(ui, "autostart", "登录 Windows 后启动 Freefall")
        alerts = _card(page, "任务通知", "系统通知只显示状态，结果内容在本机查看。")
        self._check(alerts, "notifications", "发送系统通知")
        self._check(alerts, "sound", "播放完成提示音")
        self._check(alerts, "speak", "使用本机语音朗读结果")
        alerts.addWidget(_label("使用公共设备或共享办公空间时，请注意朗读内容可能被他人听见。", "muted"))

    def _keyboard(self, page):
        shortcuts = _card(page, "全局快捷键", "选择输入框后按下组合键。清空可停用。双击 Esc 始终保留为紧急停止。")
        self.hotkeys = {}
        for key, title in _ACTIONS.items():
            edit = QKeySequenceEdit()
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            edit.setMinimumWidth(196)
            self.hotkeys[key] = edit
            _row(shortcuts, title, edit)
        reset = QPushButton("恢复默认快捷键")
        self.reset_hotkeys = reset
        reset.clicked.connect(lambda: self._set_hotkeys(DEFAULTS["hotkeys"]))
        shortcuts.addWidget(reset, alignment=Qt.AlignmentFlag.AlignRight)
        data = _card(page, "本地数据", "仅保留必要的任务与结果摘要。缩短保留期可能使较早的记录被清理。")
        self.retention = _spin(1, 3650, " 天")
        _row(data, "历史保留时间", self.retention)
        self._check(data, "evidence", "保存核验成功时的结果区域截图")
        data.addWidget(_label("关闭后不再新增结果截图。密码、验证码等敏感画面不应留存。", "muted"))

    def _set_hotkeys(self, keys):
        for name, edit in self.hotkeys.items():
            edit.setKeySequence(QKeySequence.fromString(keys[name].replace("Win+", "Meta+")))

    def _bindings(self):
        bindings, used = {}, {}
        for name, edit in self.hotkeys.items():
            value = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText).replace("Meta+", "Win+")
            if value:
                binding = parse_hotkey(value)
                if binding in used:
                    raise ValueError(f"“{_ACTIONS[used[binding]]}”与“{_ACTIONS[name]}”的快捷键重复。")
                used[binding] = name
            bindings[name] = value
        return bindings

    def _message(self, text, *, error=False):
        self._feedback_text = text
        self.feedback.setStyleSheet("color: #DC5347;" if error else "")
        self._refresh_feedback()

    def _refresh_feedback(self):
        text = message(self._feedback_text)
        self.feedback.setText(text)
        self.feedback.setToolTip(text)

    def retranslate(self):
        path = _MODEL_INFO
        if path.is_relative_to(Path.home()):
            path = Path("%USERPROFILE%") / path.relative_to(Path.home())
        self.shared.setText(tr("使用 {0} 中的网关与密钥。此处不会修改该文件。", str(path)))
        for item in self.checks.values():
            item.setMinimumHeight(item.heightForWidth(item.width()))
        self._refresh_feedback()

    def reload(self):
        prefs = load_preferences(self.root)
        self.secret.clear()
        self._message("模型与执行设置对后续任务生效。")
        try:
            self._snapshot = (self.root / "freefall-windows.toml").read_bytes()
            config = self._profile = load_profile(self.root)
            for name, field in self.models.items():
                field.setText(config[name].removeprefix(MODELS[name]))
            self.timeout.setValue(round(config.get("max_seconds", 120)))
            self.response.setValue(config.get("app_response_timeout_s", 1.5))
            self.risk_timeout.setValue(config.get("risk_timeout_s", 2.5))
            self.turns.setValue(config.get("max_turns") or 10)
            self.retries.setValue(prefs["retries"])
            self.retention.setValue(prefs["retention"])
            self.mode.setCurrentIndex(self.mode.findData(prefs["mode"]))
            self.theme.setCurrentIndex(self.theme.findData(prefs["theme"]))
            self.opacity.setValue(round(prefs["opacity"] * 100))
            self._set_hotkeys(prefs["hotkeys"])
            for name, widget in self.checks.items():
                active = prefs[name] if name in prefs else config.get(name, False)
                if name == "unlimited_live_turns" and config.get("max_turns"):
                    active = False
                widget.setChecked(active)
            self._sync_navigation()
            self.save_button.setEnabled(True)
        except (KeyError, ValueError, TypeError, AttributeError, OSError):
            self._message("无法读取 freefall-windows.toml，请检查配置后重新加载。", error=True)
            self.save_button.setEnabled(False)
            return
        try:
            current = custom_endpoint(self.root)
        except ValueError as exc:
            self._message(str(exc), error=True)
            current = ""
        self._saved_custom = bool(current)
        self.url.setText(current)
        self.source.setCurrentIndex(int(bool(current)))
        self._source_changed()

    def save(self):
        try:
            if (self.root / "freefall-windows.toml").read_bytes() != self._snapshot:
                raise ValueError("配置文件刚被修改，请先重新加载。")
            custom = self.source.currentData() == "custom"
            if custom and not self.url.text().strip():
                raise ValueError("请填写独立网关的 HTTPS 地址。")
            prefs = dict(
                mode=self.mode.currentData(), theme=self.theme.currentData(), opacity=self.opacity.value() / 100,
                retries=self.retries.value(), retention=self.retention.value(), hotkeys=self._bindings(),
            )
            changes = {k: model_spec(k, edit.text()) for k, edit in self.models.items()}
            changes.update(
                max_turns=0 if self.unlimited.isChecked() else self.turns.value(),
                max_seconds=self.timeout.value(), app_response_timeout_s=self.response.value(),
                risk_timeout_s=self.risk_timeout.value(), confirmations=True,
            )
            for name, widget in self.checks.items():
                (prefs if name in DEFAULTS else changes)[name] = widget.isChecked()
            saved = save_settings(
                self.root, prefs, changes, self.url.text() if custom else "", self.secret.text() if custom else ""
            )
            self.secret.clear()
            self._saved_custom = custom
            if not custom:
                self.url.clear()
            self._snapshot = (self.root / "freefall-windows.toml").read_bytes()
            self._message("已保存。模型与执行设置将从下一项任务生效。")
            self.saved.emit(saved)
        except (OSError, tomllib.TOMLDecodeError):
            self._message("保存失败，请检查配置文件格式和目录写入权限。", error=True)
            self.save_failed.emit(self._feedback_text)
        except ValueError as exc:
            self._message(str(exc), error=True)
            self.save_failed.emit(self._feedback_text)
