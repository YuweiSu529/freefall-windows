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
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem,
    QTextBrowser, QVBoxLayout, QWidget,
)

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
        layout.addWidget(label(job.title, "muted", True))
        body = QTextBrowser()
        body.setOpenLinks(False)
        body.setOpenExternalLinks(False)
        details = answer_html(job.answer or "", "#8dbaff" if ui.dark else "#245dcc")
        if job.error:
            details += f'<p style="color:#d67a33"><b>{escape(job.error)}</b></p>'
        if job.state == "unverified":
            details = "<p><b>以下为模型报告的内容，尚未核实。</b></p>" + details
        if job.state == "preview":
            details = "<p><b>这是预演，未向桌面派发输入。</b></p>" + details
        if job.state not in IDLE:
            advice = ("可以从当前画面重新核对后继续。" if job.can_resume
                      else "请先核对已经执行的操作。需要再次执行时，请检查并重新提交任务。")
            details += f"<p>{advice}</p>"
        if job.steps:
            details += "<p><b>操作时间线</b></p>" + "".join(
                f"<div>{escape(t)}　{escape(s)}</div>" for t, s in job.steps
            )
        if job.metrics:
            stats = job.metrics
            cpu, peak = stats.get("process_cpu_s"), stats.get("process_peak_working_set_mib")
            capture = stats.get("capture") or {}
            details += "<p><b>执行进程用量</b></p>"
            if cpu is not None and peak is not None:
                details += f"<div>CPU {float(cpu):.2f} 秒　·　峰值内存 {float(peak):.1f} MiB</div>"
            details += (f"<div>采集 {int(capture.get('grabs', 0))} 帧　·　保留 {int(capture.get('kept', 0))} 帧"
                        f"　·　上传 {int(stats.get('images_sent', 0))} 张次</div>")
            for line in stats.get("by_model", []):
                details += (f"<div>{escape(line['model'])}　{int(line['requests'])} 次　"
                            f"{int(line['tokens'] or 0):,} Token　{escape(line.get('cost') or '')}</div>")
        if job.missing_tokens:
            details += f"<p>有 {job.missing_tokens} 次请求没有回报完整用量。</p>"
        if job.state == "done" and not job.evidence and self.ui.prefs["evidence"] and not ui.controller.fixture:
            details += "<p>未保存截图。敏感页面或无法唯一定位的内容将跳过留图。</p>"
        body.setHtml(details or "<p>未返回更多信息</p>")
        layout.addWidget(body, 1)
        layout.addWidget(label(f"耗时 {clock_text(job.elapsed)}　·　{job.turns} 轮　·　{job.commands} 条指令　·　"
                              f"{job.tokens:,} Token　·　{job.requests} 次请求", "muted", True))
        if job.cost:
            layout.addWidget(label("网关回报费用　" + job.cost, "muted", True))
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

    def copy(self):
        QApplication.clipboard().setText(self.job.answer or self.job.error)

    def inspect(self):
        path = self.ui.store.evidence_path(self.job.evidence)
        if not path:
            self.ui.notify("该结果截图已清理。")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("本地结果依据")
        area = QVBoxLayout(dlg)
        pic = label()
        image = QPixmap(str(path))
        pic.setPixmap(image.scaledToWidth(780, Qt.SmoothTransformation) if image.width() > 780 else image)
        area.addWidget(pic)
        area.addWidget(label("仅显示识别到的局部区域。请结合任务结果核对。", "muted"))
        area.addWidget(button("关闭", dlg.close))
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
        self.ui.draft("", f"上次任务：{self.job.title}\n结果摘要：{self.job.answer[:640]}")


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
            self.items.append(b)
            nav.addWidget(b)
        nav.addSpacing(7)
        nav.addWidget(button("  显示悬浮条", ui.input_bar, symbol="float"))
        main.addWidget(side)
        content = QVBoxLayout()
        content.setContentsMargins(30, 25, 30, 23)
        content.setSpacing(16)
        self.title = label("", "pageTitle")
        self.state = label("就绪", "status")
        content.addLayout(row(self.title, None, self.state))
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

    def _page(self):
        page = QWidget()
        stack = QVBoxLayout(page)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(15)
        self.pages.addWidget(page)
        return stack

    def _home(self):
        body = self._page()
        panel, form = card()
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
        self.mode.addItems(["LIVE  实际操作", "预演  仅规划"])
        self.mic = button("  按住说话", symbol="mic")
        self.mic.pressed.connect(lambda: self.ui.record("main"))
        self.mic.released.connect(self.ui.voice.stop)
        self.submit = button("开始任务", self.send, "primary", "send")
        form.addLayout(row(self.mode, None, self.mic, self.submit))
        body.addWidget(panel)
        self.notice = label("", "muted", True)
        body.addWidget(self.notice)
        self.active_panel, active = card()
        self.intent = label("等待下一项任务", "sectionTitle", True)
        self.runtime = label("", "muted")
        active.addLayout(row(self.intent, None, self.runtime))
        self.goal = label("", "muted", True)
        active.addWidget(self.goal)
        self.examples = QWidget()
        examples = QVBoxLayout(self.examples)
        examples.setContentsMargins(0, 0, 0, 0)
        for heading, prompt in (
            ("查看信息", "看看当前页面，告诉我有哪些需要处理的事项。"),
            ("查找入口", "帮我找到当前应用里的设置入口，暂时不要修改任何设置。"),
            ("整理内容", "把当前页面的关键信息整理成一张表格。"),
        ):
            item = button(f"   {heading}　　{prompt}", lambda t=prompt: self.edit.setPlainText(t), "example")
            examples.addWidget(item)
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

    def _queue(self):
        body = self._page()
        self.queue_info = label("", "muted", True)
        body.addWidget(self.queue_info)
        self.queue = Table(["顺序", "任务", "模式", "加入时间"], 1)
        body.addWidget(self.queue)
        self.continue_queue = button("继续队列", self.continue_pending, "primary")
        body.addLayout(row(button("上移", lambda: self.move_job(-1)), button("下移", lambda: self.move_job(1)),
                           button("取消排队", self.cancel, "danger"), None, self.continue_queue))

    def _history(self):
        body = self._page()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("搜索任务或结果")
        self.filter.textChanged.connect(self.refresh)
        body.addLayout(row(self.filter, button("打开详情", self.show_history), button("编辑重跑", self.reuse)))
        self.past = Table(["任务", "结果", "完成时间", "耗时", "Token"])
        self.past.cellDoubleClicked.connect(lambda *_: self.show_history())
        body.addWidget(self.past)
        self.retention = label("", "muted")
        body.addLayout(row(self.retention, None, button("删除截图", lambda: self.remove(True)),
                           button("删除记录", lambda: self.remove(False), "danger")))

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
        body.addLayout(row(self.route_count, None, button("清空路线记忆", self.forget, "danger")))

    def _stats(self):
        body = self._page()
        self.metrics = []
        top = row()
        for title in ["任务数", "完成率", "网关请求", "已回报 Token"]:
            panel, stack = card(pad=14)
            value = label("—", "metric")
            stack.addWidget(label(title, "muted"))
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
            self.ui.notify("请将任务缩短至 12000 字以内。")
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
        self.title.setText(PAGES[index][1])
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
        what = "仅删除这项任务的截图" if image_only else "删除这项任务及结果截图"
        if QMessageBox.question(self, "删除本地记录", f"{what}？", QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            for dialog in list(self.ui.cards):
                if dialog.job.id == job.id:
                    dialog.close()
            self.store.remove(job, image_only=image_only)
            self.refresh()

    def forget(self):
        if self.ctrl.active:
            self.ui.notify("请在任务结束后清理路线记忆。")
            return
        if QMessageBox.question(self, "清空本地路线", "清除所有已学习的路线？", QMessageBox.Yes | QMessageBox.No,
                                QMessageBox.No) == QMessageBox.Yes:
            self.store.routes(clear=True)
            self.refresh()

    def route_view(self):
        job = self.store.jobs.get(self.route_select.currentData())
        records = job.views if job else []
        self.route_hint.setText(f"观察 {len(records)} 次　·　发现循环 {sum(bool(r.get('loop')) for r in records)} 次　·　"
                                f"历史提示命中 {sum(bool(r.get('experience')) for r in records)} 次")
        def record(i, view):
            path = " → ".join(f"V{n}" for n in view.get("path", []))
            page = "/".join(map(str, view.get("page") or []))
            detail = "循环" if view.get("loop") else "路线命中" if view.get("experience") else {
                "no movement": "内容未动", "seen before": "已看过", "new content": "新内容",
                "moved against request": "反向移动",
            }.get(view.get("scroll"), "观察界面")
            return i, i, path or "—", view.get("visits", 0), page or "—", detail
        self.trace.fill(record(i, view) for i, view in enumerate(records, 1))

    def update_clock(self):
        active = self.ctrl.active
        if active:
            self.runtime.setText(f"{clock_text(active.elapsed)}  ·  第 {active.turns} 轮  ·  {active.tokens:,} Token")

    def refresh(self):
        active = self.ctrl.active
        pending = self.store.queue
        self.state.setText((LABELS[active.state] if active else "队列已暂停" if self.store.frozen else "就绪")
                           + ("  ·  演示" if self.ctrl.fixture else ""))
        n = self.pages.currentIndex()
        if n == 0:
            self.submit.setText("加入队列" if active or pending or self.store.frozen else "开始任务")
            consent = " · 自动同意已开启" if self.ui.auto_approve else ""
            self.notice.setText((f"LIVE 将操作桌面{consent}。连按两次 Esc 停止。" if self.mode.currentIndex() == 0
                                 else "预演只规划，不会控制桌面。") + "任务和屏幕会发送至配置的模型网关。")
            if self.ctrl.fixture:
                self.notice.setText("本地演示 · 模拟画面和输入，不连接模型网关，不控制桌面。")
            self.queued.setText(f"排队中  {len(pending)} 项  ›")
            for b in (self.pause, self.stop, self.steer):
                b.setVisible(bool(active))
            history = self.store.history()
            self.log.setVisible(bool(history or active))
            self.examples.setVisible(not history and not active)
            self.last.setVisible(not active and bool(history))
            self.update_clock()
            if active:
                self.intent.setText(active.text)
                self.goal.setText(active.title)
                self.pause.setText("继续" if active.state == "paused" else "暂停")
                self.pause.setEnabled(active.state not in {"stopping", "confirm", "pausing", "asked"})
                self.log.fill((i, t, s) for i, (t, s) in enumerate(reversed(active.steps)))
            else:
                self.runtime.setText("")
                self.intent.setText("最近任务" if history else "从一个示例开始")
                self.goal.setText("双击记录可查看完整结果。" if history else "点选示例填入输入框，编辑后再提交。")
                self.log.fill((j.id, stamp(j.updated), f"{LABELS[j.state]}  ·  {j.title}") for j in history[:6])
        elif n == 1:
            self.queue_info.setText(("已暂停自动执行，点击继续队列后按顺序处理。" if self.store.frozen else
                                     "按顺序一次执行一个任务。中断或失败会暂停后续任务。")
                                    + (f"\n当前任务　{active.title}" if active else ""))
            self.queue.fill((key, i, self.store.jobs[key].title, "LIVE" if self.store.jobs[key].mode == "live"
                             else "预演", stamp(self.store.jobs[key].created)) for i, key in enumerate(pending, 1))
            self.continue_queue.setText("继续队列" if self.store.frozen else "暂停队列")
            self.continue_queue.setEnabled(bool(pending) or self.store.frozen)
        elif n == 2:
            q = self.filter.text().casefold()
            self.past.fill((j.id, j.title, LABELS[j.state], stamp(j.updated), clock_text(j.elapsed), f"{j.tokens:,}")
                           for j in self.store.history() if q in (j.task + j.answer + j.error).casefold())
            self.retention.setText(f"保留 {self.ui.prefs['retention']} 天　·　共 {self.past.rowCount()} 项")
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
                self.routes.fill((i, "可用" if valid else "存在冲突，已停用", count, stamp(saved))
                                 for i, (count, saved, valid) in enumerate(rows))
                self.route_count.setText(f"共 {len(rows)} 项　·　保留 30 天")
            except sqlite3.Error:
                self.route_count.setText("暂时无法读取路线库")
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
