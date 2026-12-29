"""The desktop tutorial index. Tiles open an inspect-only tour or the opt-in API editor."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
)

from .i18n import language_box, tr
from .style import icon


# Keep topic names independent of translated labels and stack indices.
TOPICS = {
    "gateway": ("settings", "配置 API", ("URL", "Key", "模型分工")),
    "home": ("task", "任务工作台", ("新建任务", "预演")),
    "bar": ("float", "悬浮条与接管", ("暂停", "补充指令")),
    "queue": ("queue", "任务队列", ("上移", "取消排队")),
    "history": ("history", "历史记录", ("打开详情", "编辑重跑")),
    "result": ("list", "结果卡片", ("查看依据", "继续提问")),
    "explore": ("route", "探索记录", ("界面路径", "页码")),
    "routes": ("cache", "路线记忆", ("匹配状态", "最近核验")),
    "stats": ("usage", "资源统计", ("完成率", "Token")),
    "safety": ("check", "执行与安全", ("轮数上限", "操作确认")),
    "appearance": ("settings", "外观与通知", ("主题", "任务通知")),
    "keys": ("clock", "快捷键与数据", ("全局快捷键", "本地数据")),
}
PAGES = {"home": 0, "queue": 1, "history": 2, "explore": 3, "routes": 4, "stats": 5}
TABS = {"gateway": 0, "safety": 1, "appearance": 2, "keys": 3}


def home_steps(main):
    return (
        (main.title, "book", "打开与退出",
         "关闭主窗口后，Freefall 会留在系统托盘。单击托盘图标打开工作台，右键可以新建任务、打开设置或完全退出。"),
        (main.state, "task", "先用演示练习",
         "在程序目录运行 Freefall.exe --demo 可离线练习。演示使用模拟数据，正常任务和演示任务分开保存。"),
        (main.edit, "task", "新建任务",
         "写明应用、目标和限制。点示例可以填入草稿。按 Shift + Enter 换行，按 Enter 提交。"),
        (main.mic, "mic", "按住说话",
         "按住麦克风说话，松开后等待转写。检查或修改文字，再提交。语音会发给转写服务，演示模式不录音。"),
        (main.mode, "check", "先确认执行模式",
         "预演也会把任务和屏幕发给网关，但不会操作桌面。LIVE 会点击和输入，请先隐藏敏感内容。连按两次 Esc 紧急停止。"),
        (main.submit, "send", "提交任务",
         "输入内容后按钮才会启用。已有任务时会加入队列。继续提问会带上上次摘要，点「移除上下文」可改为独立任务。"),
        (main.queued, "queue", "最近操作",
         "执行时查看当前步骤和耗时。任务结束后，双击记录查看结果。想调整后续顺序，点下方的排队数量。"),
    )


class TopicButton(QPushButton):
    def __init__(self):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("topic")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.image = QLabel(self)
        self.title = QLabel(self)
        self.title.setObjectName("topicTitle")
        self.summary = QLabel(self)
        self.summary.setObjectName("topicSummary")
        for label in (self.image, self.title, self.summary):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        top = max(4, (self.height() - 48) // 2)
        self.image.setGeometry(14, top + 2, 20, 20)
        self.title.setGeometry(41, top, max(0, self.width() - 51), 24)
        self.summary.setGeometry(14, top + 27, max(0, self.width() - 28), 21)
        for label in (self.title, self.summary):
            width = label.width()
            if value := label.property("fullText"):
                label.setText(label.fontMetrics().elidedText(value, Qt.ElideRight, max(width, 1)))

    def translate(self, record, accent):
        symbol, source, details = record
        title = tr(source)
        summary = "  ·  ".join(tr(k) for k in details)
        self.setAccessibleName(title)
        self.setAccessibleDescription(summary)
        self.setToolTip(f"{title}\n{summary}")
        self.image.setPixmap(icon(symbol, accent, 18).pixmap(18))
        self.title.setProperty("fullText", title)
        self.summary.setProperty("fullText", summary)
        self.fit()


class GuideLibrary(QFrame):
    requested = Signal(str)
    closed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.hide()
        self.setObjectName("library")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 20)
        layout.setSpacing(12)
        header = QHBoxLayout()
        header.setSpacing(12)
        self.badge = QLabel()
        self.badge.setPixmap(icon(size=32).pixmap(32))
        self.heading = QLabel()
        self.heading.setObjectName("pageTitle")
        self.language_box = language_box()
        self.language_box.setFixedWidth(136)
        self.overview = QPushButton()
        self.overview.setObjectName("text")
        self.overview.clicked.connect(lambda: self.requested.emit("overview"))
        self.exit = QPushButton("×")
        self.exit.setObjectName("closeGuide")
        self.exit.setFixedSize(36, 36)
        self.exit.clicked.connect(self.closed)
        for item in (self.overview, self.exit, self.language_box):
            item.setCursor(Qt.PointingHandCursor)
        for item in (self.badge, self.heading, None, self.overview, self.language_box, self.exit):
            if item is None:
                header.addStretch()
            else:
                header.addWidget(item)
        layout.addLayout(header)
        self.tip = QLabel()
        self.tip.setWordWrap(True)
        self.tip.setObjectName("muted")
        layout.addWidget(self.tip)
        grid = QGridLayout()
        grid.setSpacing(10)
        self.buttons = {}
        for index, name in enumerate(TOPICS):
            tile = TopicButton()
            tile.clicked.connect(lambda _, key=name: self.requested.emit(key))
            self.buttons[name] = tile
            grid.addWidget(tile, index // 3, index % 3)
        layout.addLayout(grid, 1)

    def render(self, dark):
        self.heading.setText(tr("教程目录"))
        self.overview.setText(tr("入门导览"))
        self.exit.setAccessibleName(tr("关闭"))
        self.exit.setToolTip(tr("关闭") + " (Esc)")
        self.tip.setText(tr("点击一个主题逐步查看。仅「配置 API」允许填写设置，其余教程只演示操作。"))
        paper, tile, border, accent, hover, subtle = (
            ("#18243a", "#202f46", "#324869", "#98c1ff", "#293f61", "#b8c8de") if dark
            else ("#ffffff", "#f6f9fe", "#dfe8f5", "#2563eb", "#ebf2ff", "#58708e")
        )
        self.setStyleSheet(f"""
            QFrame#library {{background:{paper}; border-radius:18px;}}
            QPushButton#topic {{background:{tile}; border:1px solid {border}; padding:0; border-radius:12px;}}
            QPushButton#topic:hover, QPushButton#topic:focus {{background:{hover};border-color:{accent};}}
            QLabel#topicTitle {{font-size:15px;font-weight:600;}}
            QLabel#topicSummary {{font-size:12px;color:{subtle};}}
            QPushButton#closeGuide {{background:transparent;border:0;font-size:22px;padding:0;}}
            QPushButton#closeGuide:hover, QPushButton#closeGuide:focus {{background:{hover};color:{accent};}}
        """)
        for key, tile_widget in self.buttons.items():
            tile_widget.translate(TOPICS[key], accent)

    def controls(self):
        return [self.overview, self.language_box, self.exit, *self.buttons.values()]
