"""Main window, task details and persistent result cards."""

from __future__ import annotations

from datetime import datetime
from html import escape
import re
import sqlite3

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem,
    QTextBrowser, QVBoxLayout, QWidget,
)

from .i18n import bind_ui, message, tr
from .jobs import IDLE, LABELS, clock_text
from .settings_ui import SettingsPage
from .style import icon, stylesheet

PAGES = (("task", "任务工作台"), ("queue", "任务队列"), ("history", "历史记录"), ("route", "探索记录"),
         ("cache", "路线记忆"), ("usage", "资源统计"), ("settings", "设置中心"))


def label(text="", name="", wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(str(text))
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text, func=None, name="", symbol=""):
    w = QPushButton(text)
    w.setCursor(Qt.PointingHandCursor)
    w.setObjectName(name)
    w.setAutoDefault(False)
    if symbol:
        w.setIcon(icon(symbol, "#ffffff" if name == "primary" else "#6882aa", 18))
    if func:
        w.clicked.connect(lambda _=False: func())
    return w


def row(*entries, gap=10):
    box = QHBoxLayout()
    box.setSpacing(gap)
    for w in entries:
        if w is None:
            box.addStretch(1)
        elif isinstance(w, str):
            box.addWidget(label(w, "muted"))
        else:
            box.addWidget(w)
    return box


def card(inset=False, pad=20):
    w = QFrame()
    w.setObjectName("inset" if inset else "card")
    layout = QVBoxLayout(w)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(13)
    return w, layout


def stamp(t):
    return datetime.fromtimestamp(t).strftime("%m-%d  %H:%M")


def confirm_delete(parent, title, question):
    box = QMessageBox(QMessageBox.Question, tr(title), tr(question), QMessageBox.Yes | QMessageBox.No, parent)
    box.button(QMessageBox.Yes).setText(tr("删除"))
    box.button(QMessageBox.No).setText(tr("取消"))
    box.setDefaultButton(QMessageBox.No)
    return box.exec() == QMessageBox.Yes


class Editor(QPlainTextEdit):
    submitted = Signal()
    editing = Signal()

    def keyPressEvent(self, e):
        if (e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier
                and not e.isAutoRepeat()):
            self.submitted.emit()
            return
        super().keyPressEvent(e)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.editing.emit()


class ExampleButton(QPushButton):
    """Keep full example prompts reachable even in compact layouts."""

    def __init__(self, editor, heading, prompt):
        super().__init__()
        self.heading, self.prompt = heading, prompt
        self.setObjectName("example")
        self.setCursor(Qt.PointingHandCursor)
        self.setProperty("i18n_skip", True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.clicked.connect(lambda: editor.setPlainText(tr(self.prompt)))

    def retranslate(self):
        text = f"   {tr(self.heading)}　　{tr(self.prompt)}"
        self.setToolTip(text.strip())
        self.setAccessibleName(text.strip())
        self.setText(self.fontMetrics().elidedText(text, Qt.ElideRight, max(0, self.width() - 26)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.retranslate()


class Table(QTableWidget):
    def __init__(self, titles, stretch=0):
        super().__init__(0, len(titles))
        self.setHorizontalHeaderLabels(titles)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(45)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideRight)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
        self.horizontalHeader().setMinimumSectionSize(70)
        self._rows = []
        self.setMinimumHeight(100)
        self.placeholder = label("暂无记录", "muted")
        self.placeholder.setParent(self.viewport())
        self.placeholder.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.placeholder.setAlignment(Qt.AlignCenter)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "placeholder"):
            self.placeholder.setGeometry(self.viewport().rect())

    def fill(self, records):
        rows = list(records)
        self.placeholder.setVisible(not rows)
        self.placeholder.setGeometry(self.viewport().rect())
        if rows == self._rows:
            return
        key = self.key()
        self._rows = rows
        self.setUpdatesEnabled(False)
        self.setRowCount(len(rows))
        selected = 0
        for i, (k, *values) in enumerate(rows):
            if k == key:
                selected = i
            for j, v in enumerate(values):
                item = QTableWidgetItem(str(v).replace("\n", "  "))
                self.setItem(i, j, item)
        if rows:
            self.selectRow(selected)
        self.setUpdatesEnabled(True)

    def key(self):
        i = self.currentRow()
        return self._rows[i][0] if 0 <= i < len(self._rows) else None


def answer_html(value, accent):
    """Render constrained tables. Model-provided markup and external links are inert."""
    lines = value.splitlines()
    output = []
    in_table = False
    for line in lines:
        is_table = line.strip().startswith("|") and line.count("|") >= 2
        if in_table and not is_table:
            output.append("</table>")
            in_table = False
        if is_table:
            if re.fullmatch(r"[-\s|:]+", line):
                continue
            if not in_table:
                output.append('<table cellpadding="6" cellspacing="2" width="100%">')
            cells = (escape(cell.strip().replace("**", "")) for cell in line.strip().strip("|").split("|"))
            output.append("<tr>" + "".join(f"<td>{c}</td>" if in_table else f"<th>{c}</th>" for c in cells) + "</tr>")
            in_table = True
        else:
            safe = escape(line)
            safe = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", safe)
            safe = re.sub(r"(?<![0-9.])(\d+(?:[,.]\d+)*\s*(?:小时|分钟|天|份|封|次|件|元|条|%))",
                          rf'<span style="color:{accent};font-size:19px;font-weight:600">\1</span>', safe)
            output.append(f"<div>{safe or '&nbsp;'}</div>")
    if in_table:
        output.append("</table>")
    return "".join(output)


class ResultCard(QDialog):
    def __init__(self, ui, job):
        super().__init__(None, Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.ui, self.job = ui, job
        self.setWindowTitle("Freefall · 任务详情")
        self.setWindowIcon(icon())
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(stylesheet(ui.dark))
        self.resize(566, 466)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 19, 22, 18)
        layout.setSpacing(13)
        title = label(LABELS[job.state], "pageTitle")
        title.setStyleSheet("color:" + (("#37bd96" if ui.dark else "#0b876e") if job.state in IDLE else "#d88532"))
        mode_name = "模拟演示" if ui.controller.fixture else "LIVE" if job.mode == "live" else "预演"
        layout.addLayout(row(title, None, label(mode_name, "status")))
        task = label(job.title, "muted", True)
        task.setProperty("i18n_skip", True)
        layout.addWidget(task)
        self.body = QTextBrowser()
        self.body.setOpenLinks(False)
        self.body.setOpenExternalLinks(False)
        layout.addWidget(self.body, 1)
        self.summary = label("", "muted", True)
        layout.addWidget(self.summary)
        self.cost = label("", "muted", True)
        self.cost.setVisible(bool(job.cost))
        layout.addWidget(self.cost)
        actions = row(gap=7)
        if job.answer or job.error:
            actions.addWidget(button("复制结果", self.copy))
        if ui.store.evidence_path(job.evidence):
            actions.addWidget(button("查看依据", self.inspect))
        actions.addStretch()
        if job.can_resume:
            actions.addWidget(button("从当前画面继续", self.resume, "primary"))
        elif job.state in IDLE:
            actions.addWidget(button("继续提问", self.follow, "primary"))
        else:
            actions.addWidget(button("编辑后重试", self.retry))
        actions.addWidget(button("关闭", self.close))
        layout.addLayout(actions)
        self.retranslate()

    def retranslate(self):
        bind_ui(self)
        ui, job = self.ui, self.job
        details = answer_html(job.answer or "", "#8dbaff" if ui.dark else "#245dcc")
        if job.error:
            details += f'<p style="color:#d67a33"><b>{escape(message(job.error))}</b></p>'
        if job.state == "unverified":
            details = f"<p><b>{tr('以下为模型报告的内容，尚未核实。')}</b></p>" + details
        if job.state == "preview":
            details = f"<p><b>{tr('这是预演，未向桌面派发输入。')}</b></p>" + details
        if job.state not in IDLE:
            advice = ("可以从当前画面重新核对后继续。" if job.can_resume
                      else "请先核对已经执行的操作。需要再次执行时，请检查并重新提交任务。")
            details += f"<p>{tr(advice)}</p>"
        if job.steps:
            details += f"<p><b>{tr('操作时间线')}</b></p>" + "".join(
                f"<div>{escape(t)}　{escape(message(s))}</div>" for t, s in job.steps
            )
        if job.metrics:
            stats = job.metrics
            cpu, peak = stats.get("process_cpu_s"), stats.get("process_peak_working_set_mib")
            capture = stats.get("capture") or {}
            details += f"<p><b>{tr('执行进程用量')}</b></p>"
            if cpu is not None and peak is not None:
                usage = tr("CPU {0} 秒　·　峰值内存 {1} MiB", f"{float(cpu):.2f}", f"{float(peak):.1f}")
                details += f"<div>{usage}</div>"
            counts = tr("采集 {0} 帧　·　保留 {1} 帧　·　上传 {2} 张次", int(capture.get("grabs", 0)),
                        int(capture.get("kept", 0)), int(stats.get("images_sent", 0)))
            details += f"<div>{counts}</div>"
            for line in stats.get("by_model", []):
                usage = tr("{0} 次　{1} Token", int(line["requests"]), f"{int(line['tokens'] or 0):,}")
                details += f"<div>{escape(line['model'])}　{usage}　{escape(line.get('cost') or '')}</div>"
        if job.missing_tokens:
            details += f"<p>{tr('有 {0} 次请求没有回报完整用量。', int(job.missing_tokens))}</p>"
        if job.state == "done" and not job.evidence and self.ui.prefs["evidence"] and not ui.controller.fixture:
            details += f"<p>{tr('未保存截图。敏感页面或无法唯一定位的内容将跳过留图。')}</p>"
        scroll = self.body.verticalScrollBar().value()
        self.body.setHtml(details or f"<p>{tr('未返回更多信息')}</p>")
        self.body.verticalScrollBar().setValue(scroll)
        self.summary.setText(tr("耗时 {0}　·　{1} 轮　·　{2} 条指令　·　{3} Token　·　{4} 次请求",
                                clock_text(job.elapsed), job.turns, job.commands, f"{job.tokens:,}", job.requests))
        if job.cost:
            self.cost.setText(tr("网关回报费用　{0}", job.cost))

    def copy(self):
        QApplication.clipboard().setText(self.job.answer or self.job.error)

    def inspect(self):
        path = self.ui.store.evidence_path(self.job.evidence)
        if not path:
            self.ui.notify(tr("该结果截图已清理。"))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("本地结果依据")
        area = QVBoxLayout(dlg)
        pic = label()
        image = QPixmap(str(path))
        pic.setPixmap(image.scaledToWidth(780, Qt.SmoothTransformation) if image.width() > 780 else image)
        area.addWidget(pic)
        area.addWidget(label("仅显示识别到的局部区域。请结合任务结果核对。", "muted", True))
        area.addWidget(button("关闭", dlg.close))
        bind_ui(dlg)
        self.ui.protect(dlg)
        dlg.exec()

    def resume(self):
        self.close()
        self.ui.controller.submit(self.job.task, self.job.mode, self.job.resume_text())

    def retry(self):
        self.close()
        self.ui.draft(self.job.task)

    def follow(self):
        self.close()
        self.ui.draft("", tr("上次任务：{0}\n结果摘要：{1}", self.job.title, self.job.answer[:640]))


class MainWindow(QMainWindow):
    def __init__(self, ui):
        super().__init__()
        self.ui, self.ctrl, self.store = ui, ui.controller, ui.store
        self.setWindowTitle("Freefall  ·  桌面助手")
        self.setWindowIcon(icon())
        self.setMinimumSize(800, 560)
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1060, available.width() - 20), min(738, available.height() - 54))
        self.context = ""
        sheet = QWidget()
        sheet.setObjectName("sheet")
        self.setCentralWidget(sheet)
        main = QHBoxLayout(sheet)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(193)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(15, 26, 15, 20)
        nav.setSpacing(5)
        mark = label()
        mark.setPixmap(icon(size=36).pixmap(36))
        nav.addLayout(row(mark, label("Freefall", "brand"), None))
        nav.addSpacing(25)
        self.items = []
        for i, (k, title) in enumerate(PAGES):
            if k == "settings":
                nav.addStretch()
            b = button("  " + title, lambda n=i: self.go(n), "nav")
            b.setCheckable(True)
            b.setIconSize(QSize(19, 19))
            b.setStyleSheet("padding-left: 10px; padding-right: 4px;")
            self.items.append(b)
            nav.addWidget(b)
        nav.addSpacing(7)
        self.bar_button = button("  显示悬浮条", ui.input_bar, symbol="float")
        self.bar_button.setStyleSheet("padding-left: 6px; padding-right: 6px;")
        nav.addWidget(self.bar_button)
        main.addWidget(side)
        content = self.content = QVBoxLayout()
        content.setContentsMargins(30, 25, 30, 23)
        content.setSpacing(16)
        self.title = label("", "pageTitle")
        self.state = label("就绪", "status")
        self.library_button = button("教程目录", ui.open_library, "text", "book")
        self.library_button.setToolTip("F1")
        content.addLayout(row(self.title, None, self.library_button, self.state))
        self.pages = QStackedWidget()
        content.addWidget(self.pages, 1)
        main.addLayout(content, 1)
        self._home()
        self._queue()
        self._history()
        self._explore()
        self._routes()
        self._stats()
        self.settings = SettingsPage(ui.root)
        self.settings.title.hide()
        self.settings.saved.connect(ui.settings_saved)
        self.pages.addWidget(self.settings)
        self.mode.setCurrentIndex(int(ui.prefs["mode"] == "dry-run"))
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.go(0)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F1 and not event.isAutoRepeat():
            self.ui.open_library()
            return
        super().keyPressEvent(event)

    def _page(self):
        page = QWidget()
        stack = QVBoxLayout(page)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(15)
        self.pages.addWidget(page)
        return stack

    def _home(self):
        body = self.home_layout = self._page()
        panel, form = card()
        self.form_layout = form
        self.edit = Editor()
        self.edit.setObjectName("composer")
        self.edit.setPlaceholderText("输入任务，例如「查询本月剩余的调休时长」")
        self.edit.setMinimumHeight(58)
        self.edit.setMaximumHeight(101)
        self.edit.textChanged.connect(self._enable)
        self.edit.submitted.connect(self.send)
        self.edit.editing.connect(self.ctrl.pause)
        self.replying = label("", "muted", True)
        self.clear_context = button("移除上下文", self.clear_followup, "text")
        self.clear_context.hide()
        self.replying.hide()
        form.addLayout(row(label("新建任务", "sectionTitle"), None, "Enter 提交  ·  Shift + Enter 换行"))
        form.addLayout(row(self.replying, None, self.clear_context))
        form.addWidget(self.edit)
        self.mode = QComboBox()
        self.mode.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.mode.addItems(["LIVE  实际操作", "预演  仅规划"])
        self.mic = button("  按住说话", symbol="mic")
        self.mic.setStyleSheet("padding-left: 6px; padding-right: 6px;")
        self.mic.pressed.connect(lambda: self.ui.record("main"))
        self.mic.released.connect(self.ui.voice.stop)
        self.submit = button("开始任务", self.send, "primary", "send")
        self.submit.setStyleSheet("padding-left: 12px; padding-right: 12px;")
        form.addLayout(row(self.mode, None, self.mic, self.submit))
        body.addWidget(panel)
        self.notice = label("", "muted", True)
        body.addWidget(self.notice)
        self.active_panel, active = card()
        self.intent = label("等待下一项任务", "sectionTitle", True)
        self.intent.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.runtime = label("", "muted")
        active.addLayout(row(self.intent, self.runtime))
        self.goal = label("", "muted", True)
        active.addWidget(self.goal)
        self.examples = QWidget()
        examples = QVBoxLayout(self.examples)
        examples.setContentsMargins(0, 0, 0, 0)
        examples.setSpacing(5)
        for heading, prompt in (
            ("查看信息", "看看当前页面，告诉我有哪些需要处理的事项。"),
            ("查找入口", "帮我找到当前应用里的设置入口，暂时不要修改任何设置。"),
            ("整理内容", "把当前页面的关键信息整理成一张表格。"),
        ):
            examples.addWidget(ExampleButton(self.edit, heading, prompt))
        active.addWidget(self.examples, 1)
        self.log = Table(["时间", "最近操作"], 1)
        self.log.placeholder.setText("正在等待第一条执行记录…")
        self.log.cellDoubleClicked.connect(lambda *_: self.ui.show_result(self.store.jobs[self.log.key()])
                                         if not self.ctrl.active and self.log.key() in self.store.jobs else None)
        active.addWidget(self.log, 1)
        self.steer = button("补充指令", self.ui.input_bar)
        self.pause = button("暂停", self.ui.pause_or_resume)
        self.stop = button("停止", self.ctrl.stop, "danger")
        self.last = button("打开最近结果", self._last)
        self.queued = button("任务队列", lambda: self.go(1), "text")
        active.addLayout(row(self.queued, None, self.last, self.steer, self.pause, self.stop))
        body.addWidget(self.active_panel, 1)
        self._enable()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = event.size().height() < 655 or event.size().width() < 840
        if getattr(self, "_compact", None) == compact:
            return
        self._compact = compact
        self.content.setContentsMargins(*((18, 12, 18, 12) if compact else (30, 25, 30, 23)))
        self.content.setSpacing(8 if compact else 16)
        self.home_layout.setSpacing(8 if compact else 15)
        for layout in (self.form_layout, self.active_panel.layout()):
            layout.setContentsMargins(*((12, 9, 12, 9) if compact else (20, 20, 20, 20)))
            layout.setSpacing(6 if compact else 13)
        self.examples.setStyleSheet("QPushButton#example {padding: 6px;}" if compact else "")

    def _queue(self):
        body = self._page()
        self.queue_info = label("", "muted", True)
        body.addWidget(self.queue_info)
        self.queue = Table(["顺序", "任务", "模式", "加入时间"], 1)
        body.addWidget(self.queue)
        self.continue_queue = button("继续队列", self.continue_pending, "primary")
        self.move_up = button("上移", lambda: self.move_job(-1))
        self.move_down = button("下移", lambda: self.move_job(1))
        self.cancel_queued = button("取消排队", self.cancel, "danger")
        body.addLayout(row(self.move_up, self.move_down, self.cancel_queued, None, self.continue_queue))

    def _history(self):
        body = self._page()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("搜索任务或结果")
        self.filter.textChanged.connect(self.refresh)
        self.details_button = button("打开详情", self.show_history)
        self.reuse_button = button("编辑重跑", self.reuse)
        body.addLayout(row(self.filter, self.details_button, self.reuse_button))
        self.past = Table(["任务", "结果", "完成时间", "耗时", "Token"])
        self.past.cellDoubleClicked.connect(lambda *_: self.show_history())
        body.addWidget(self.past)
        self.retention = label("", "muted", True)
        self.delete_image = button("删除截图", lambda: self.remove(True))
        self.delete_record = button("删除记录", lambda: self.remove(False), "danger")
        body.addLayout(row(self.retention, None, self.delete_image, self.delete_record))

    def _explore(self):
        body = self._page()
        self.route_select = QComboBox()
        self.route_select.currentIndexChanged.connect(self.route_view)
        body.addWidget(self.route_select)
        self.route_hint = label("记录本次访问过的界面和页码。", "muted", True)
        body.addWidget(self.route_hint)
        self.trace = Table(["轮次", "界面路径", "访问", "页码", "观察"], 1)
        body.addWidget(self.trace)

    def _routes(self):
        body = self._page()
        body.addWidget(label("成功路线只保存本地摘要。下次出现相同任务和导航标签时，程序重新定位界面。"
                             "不保存旧坐标或页面文字。", "muted", True))
        self.routes = Table(["匹配状态", "累计核验次数", "最近核验"])
        body.addWidget(self.routes)
        self.route_count = label("", "muted")
        self.clear_routes = button("清空路线记忆", self.forget, "danger")
        body.addLayout(row(self.route_count, None, self.clear_routes))

    def _stats(self):
        body = self._page()
        self.metrics = []
        top = row()
        for title in ["任务数", "完成率", "网关请求", "已回报 Token"]:
            panel, stack = card(pad=14)
            value = label("—", "metric")
            stack.addWidget(label(title, "muted", True))
            stack.addWidget(value)
            self.metrics.append(value)
            top.addWidget(panel, 1)
        body.addLayout(top)
        self.usage = Table(["任务", "轮数", "请求", "Token", "网关回报费用", "耗时"])
        self.usage.cellDoubleClicked.connect(lambda *_: self.ui.show_result(self.store.jobs[self.usage.key()])
                                             if self.usage.key() in self.store.jobs else None)
        body.addWidget(self.usage)
        body.addWidget(label("双击任务查看进程和模型用量。预演和取消排队不参与 LIVE 完成率统计。"
                             "网关没有回报的用量不计入合计。", "muted", True))

    def _mode_changed(self):
        self.ui.set_mode("dry-run" if self.mode.currentIndex() else "live")
        self.refresh()

    def _enable(self):
        self.submit.setEnabled(bool(self.edit.toPlainText().strip()) and not self.ui.recording)

    def send(self):
        if not self.submit.isEnabled():
            return
        text = self.edit.toPlainText().strip()
        if len(text) > 12000:
            self.ui.notify(tr("请将任务缩短至 12000 字以内。"))
            return
        self.ui.submit(text, self.context)
        self.clear_followup()
        self.edit.clear()

    def clear_followup(self):
        self.context = ""
        self.replying.hide()
        self.clear_context.hide()

    def _last(self):
        if history := self.store.history():
            self.ui.show_result(history[0])

    def go(self, index):
        self.pages.setCurrentIndex(index)
        self.title.setText(tr(PAGES[index][1]))
        for item in self.examples.findChildren(ExampleButton):
            item.retranslate()
        for i, b in enumerate(self.items):
            b.setChecked(i == index)
            color = ("#86baff" if self.ui.dark else "#235fda") if i == index else "#8496af"
            b.setIcon(icon(PAGES[i][0], color))
        self.refresh()

    def move_job(self, offset):
        self.store.move(self.queue.key(), offset)
        self.refresh()

    def cancel(self):
        self.store.cancel(self.queue.key())
        self.refresh()
        self.ui.refresh()

    def continue_pending(self):
        self.store.frozen = not self.store.frozen
        self.ctrl.next_job()
        self.refresh()

    def show_history(self):
        if job := self.store.jobs.get(self.past.key()):
            self.ui.show_result(job)

    def reuse(self):
        if job := self.store.jobs.get(self.past.key()):
            self.ui.draft(job.task)

    def remove(self, image_only):
        job = self.store.jobs.get(self.past.key())
        if not job:
            return
        question = "仅删除这项任务的截图？" if image_only else "删除这项任务及结果截图？"
        if confirm_delete(self, "删除本地记录", question):
            for dialog in list(self.ui.cards):
                if dialog.job.id == job.id:
                    dialog.close()
            self.store.remove(job, image_only=image_only)
            self.refresh()

    def forget(self):
        if self.ctrl.active:
            self.ui.notify(tr("请在任务结束后清理路线记忆。"))
            return
        if confirm_delete(self, "清空本地路线", "清除所有已学习的路线？"):
            self.store.routes(clear=True)
            self.refresh()

    def route_view(self):
        job = self.store.jobs.get(self.route_select.currentData())
        records = job.views if job else []
        self.route_hint.setText(tr("观察 {0} 次　·　发现循环 {1} 次　·　历史提示命中 {2} 次", len(records),
                                   sum(bool(r.get("loop")) for r in records),
                                   sum(bool(r.get("experience")) for r in records)))

        def record(i, view):
            path = " → ".join(f"V{n}" for n in view.get("path", []))
            page = "/".join(map(str, view.get("page") or []))
            detail = "循环" if view.get("loop") else "路线命中" if view.get("experience") else {
                "no movement": "内容未动", "seen before": "已看过", "new content": "新内容",
                "moved against request": "反向移动",
            }.get(view.get("scroll"), "观察界面")
            return i, i, path or "—", view.get("visits", 0), page or "—", tr(detail)
        self.trace.fill(record(i, view) for i, view in enumerate(records, 1))

    def update_clock(self):
        active = self.ctrl.active
        if active:
            self.runtime.setText(tr("{0}  ·  第 {1} 轮  ·  {2} Token", clock_text(active.elapsed),
                                    active.turns, f"{active.tokens:,}"))

    def refresh(self):
        active = self.ctrl.active
        pending = self.store.queue
        state = LABELS[active.state] if active else "队列已暂停" if self.store.frozen else "就绪"
        self.state.setText(tr(state) + ("  ·  " + tr("演示") if self.ctrl.fixture else ""))
        n = self.pages.currentIndex()
        if n == 0:
            self.submit.setText(tr("加入队列" if active or pending or self.store.frozen else "开始任务"))
            if self.ctrl.fixture:
                self.notice.setText(tr("本地演示 · 模拟画面和输入，不连接模型网关，不控制桌面。"))
            elif self.mode.currentIndex() == 0:
                consent = " · " + tr("自动同意已开启") if self.ui.auto_approve else ""
                self.notice.setText(tr("LIVE 将操作桌面{0}。连按两次 Esc 停止。任务和屏幕会发送至配置的模型网关。", consent))
            else:
                self.notice.setText(tr("预演只规划，不会控制桌面。任务和屏幕会发送至配置的模型网关。"))
            self.queued.setText(tr("排队中  {0} 项  ›", len(pending)))
            for b in (self.pause, self.stop, self.steer):
                b.setVisible(bool(active))
            history = self.store.history()
            self.log.setVisible(bool(history or active))
            self.examples.setVisible(not history and not active)
            self.last.setVisible(not active and bool(history))
            self.update_clock()
            if active:
                self.intent.setText(message(active.text))
                self.goal.setText(active.title)
                self.pause.setText(tr("继续" if active.state == "paused" else "暂停"))
                self.pause.setEnabled(active.state not in {"stopping", "confirm", "pausing", "asked"})
                self.log.fill((i, t, message(s)) for i, (t, s) in enumerate(reversed(active.steps)))
            else:
                self.runtime.setText("")
                self.intent.setText(tr("最近任务" if history else "从一个示例开始"))
                self.goal.setText(tr("双击记录可查看完整结果。" if history else "点选示例填入输入框，编辑后再提交。"))
                self.log.fill((j.id, stamp(j.updated), f"{tr(LABELS[j.state])}  ·  {j.title}") for j in history[:6])
        elif n == 1:
            info = tr("已暂停自动执行，点击继续队列后按顺序处理。" if self.store.frozen else
                      "按顺序一次执行一个任务。中断或失败会暂停后续任务。")
            self.queue_info.setText(info + ("\n" + tr("当前任务　{0}", active.title) if active else ""))
            self.queue.fill((key, i, self.store.jobs[key].title, "LIVE" if self.store.jobs[key].mode == "live"
                             else tr("预演"), stamp(self.store.jobs[key].created)) for i, key in enumerate(pending, 1))
            self.continue_queue.setText(tr("继续队列" if self.store.frozen else "暂停队列"))
            self.continue_queue.setEnabled(bool(pending) or self.store.frozen)
        elif n == 2:
            q = self.filter.text().casefold()
            self.past.fill((j.id, j.title, tr(LABELS[j.state]), stamp(j.updated), clock_text(j.elapsed), f"{j.tokens:,}")
                           for j in self.store.history() if q in (j.task + j.answer + j.error).casefold())
            self.retention.setText(tr("保留 {0} 天　·　共 {1} 项", self.ui.prefs["retention"], self.past.rowCount()))
        elif n == 3:
            previous = self.route_select.currentData()
            self.route_select.blockSignals(True)
            self.route_select.clear()
            for job in ([active] if active else []) + self.store.history():
                self.route_select.addItem(f"{stamp(job.updated)}　{job.title[:48]}", job.id)
            self.route_select.setCurrentIndex(max(0, self.route_select.findData(previous)))
            self.route_select.blockSignals(False)
            self.route_view()
        elif n == 4:
            try:
                rows = self.store.routes()
                self.routes.fill((i, tr("可用" if valid else "存在冲突，已停用"), count, stamp(saved))
                                 for i, (count, saved, valid) in enumerate(rows))
                self.route_count.setText(tr("共 {0} 项　·　保留 30 天", len(rows)))
            except sqlite3.Error:
                self.route_count.setText(tr("暂时无法读取路线库"))
        elif n == 5:
            history = self.store.history()
            live = [j for j in history if j.mode == "live" and j.state != "cancelled"]
            ratio = f"{sum(j.state == 'done' for j in live) / len(live):.0%}" if live else "—"
            values = [len(history), ratio, f"{sum(j.requests for j in history):,}", f"{sum(j.tokens for j in history):,}"]
            for widget, value in zip(self.metrics, values):
                widget.setText(str(value))
            self.usage.fill((j.id, j.title, j.turns, j.requests, f"{j.tokens:,}", j.cost or "—", clock_text(j.elapsed))
                            for j in history)

    def closeEvent(self, event):
        self.hide()
        event.ignore()
