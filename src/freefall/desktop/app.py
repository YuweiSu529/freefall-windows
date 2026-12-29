"""Freefall for Windows. Qt owns user interaction. Only the child engine can post desktop input."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import sys
import threading

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QLockFile, QSignalBlocker
from PySide6.QtGui import QFont
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from .controller import Controller
from .hotkeys import GlobalHotkeys
from .i18n import CODES, bind_ui, language, message, set_language, tr
from .jobs import IDLE, LABELS, PAUSED, Ledger
from .overlay import FloatingBar, exclude_window
from .preferences import load_preferences, load_profile, save_preferences
from .privacy import sensitive
from .spotlight import Spotlight
from .style import icon, stylesheet
from .voice import VoiceInput, speak
from .window import MainWindow, ResultCard

ROOT = Path(__file__).resolve().parents[3]


def _autostart(root, enable):
    import winreg

    exe = (root / "Freefall.exe").resolve()
    if enable and not exe.is_file():
        raise FileNotFoundError("未找到 Freefall.exe")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
        name = "FreefallDesktop"
        if enable:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, f'"{exe}" --tray')
        else:
            try:
                if winreg.QueryValueEx(key, name)[0] == f'"{exe}" --tray':
                    winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass


def single_instance(root):
    ident = hashlib.sha256((str(root).casefold() + str(Path.home())).encode()).hexdigest()[:24]
    name = "Freefall.UI." + ident
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    # Windows named pipes can have multiple listeners. Serialize competing launches.
    folder = Path(root) / ".scratch" / "desktop"
    folder.mkdir(parents=True, exist_ok=True)
    guard = QLockFile(str(folder / "instance.lock"))
    guard.setStaleLockTime(0)
    if not guard.tryLock(0):
        socket = QLocalSocket()
        socket.connectToServer(name)
        if socket.waitForConnected(1200):
            socket.write(b"raise\n")
            socket.flush()
            socket.waitForBytesWritten(250)
            socket.disconnectFromServer()
            return None
        raise OSError("已有实例未响应或无法写入桌面数据目录。")
    server._instance_guard = guard
    if not server.listen(name):
        raise OSError("无法建立本地单实例通道")
    return server


class Desktop(QObject):
    def __init__(self, app, root, *, fixture="", tray_only=False, test=False, onboarding=None):
        super().__init__()
        self.app, self.root, self.test = app, Path(root), test
        self.prefs = load_preferences(self.root)
        set_language(self.prefs["language"])
        self.auto_approve = bool(load_profile(self.root).get("auto_approve_live", False))
        self.store = Ledger(self.root)
        self.store.prune(self.prefs["retention"])
        self.controller = Controller(self.root, self.store, self.prefs, fixture=fixture, parent=self)
        self.controller.prepare = self.prepare
        self.recording = self.private = self.closing = self.hidden_by_user = False
        self._voice_source = "bar"
        self._after_pause = None
        self._alert_id = None
        self._last_state = "idle"
        self.cards = []
        self.confirm_box = None
        self.bar = FloatingBar()
        self.voice = VoiceInput(self.root, self)
        self.hotkeys = GlobalHotkeys(self)
        self.controller.registered = lambda: self.hotkeys.registered
        self._keys_pending = False
        self.main = MainWindow(self)
        self.guide = Spotlight(self.main)
        self._guide_pending = (not test if onboarding is None else onboarding) and not self.prefs["guide_seen"]
        self._guide_page = 0
        self._overview_started = False
        self._restore_bar = False
        self.guide.finished.connect(self._guide_finished)
        self.guide.library.requested.connect(self._open_guide)
        self.guide.directory_button.clicked.connect(self.open_library)
        self.main.settings.guide_button.clicked.connect(self.start_guide)
        self.main.settings.gateway_guide_button.clicked.connect(self.start_gateway_guide)
        self.guide.api_button.clicked.connect(self.start_gateway_guide)
        self.main.settings.save_failed.connect(self.guide.save_failed)
        self.main.pages.currentChanged.connect(self._guide_on_home)
        self.tray = QSystemTrayIcon(icon(size=40), self)
        self.menu = QMenu()
        self._tray_actions()
        for box in (self.guide.language_box, self.guide.library.language_box, self.main.settings.language_box):
            box.currentIndexChanged.connect(self.change_language)
        self._translate()
        self._connect()
        if not self.test and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        self._apply()
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.cleanup = QTimer(self, interval=12 * 3600 * 1000)
        self.cleanup.timeout.connect(lambda: self.store.prune(self.prefs["retention"]))
        self.cleanup.start()
        self.app.aboutToQuit.connect(self.shutdown)
        self.app.styleHints().colorSchemeChanged.connect(self._system_changed)
        self.app.installEventFilter(self)
        self.refresh()
        if self._guide_pending and not tray_only:
            self.show_main(0)
            self._restore_bar = True
        else:
            if not tray_only or not self.tray.isVisible():
                self.bar.show()
            if not self.tray.isVisible() and not self.test:
                self.main.show()

    @property
    def dark(self):
        return self.prefs["theme"] == "dark" or (
            self.prefs["theme"] == "system" and self.app.styleHints().colorScheme() == Qt.ColorScheme.Dark
        )

    def _system_changed(self, *_):
        if self.prefs["theme"] == "system":
            self._apply(activate_keys=False)

    def change_language(self, index):
        if not 0 <= index < len(CODES) or CODES[index] == language():
            return
        try:
            save_preferences(self.root, {"language": CODES[index]})
        except OSError:
            self.notify("无法保存语言设置。")
        else:
            self.prefs["language"] = CODES[index]
            set_language(CODES[index])
        self._translate()
        self._apply(activate_keys=False)
        self.refresh()

    def _translate(self):
        for box in (self.guide.language_box, self.guide.library.language_box, self.main.settings.language_box):
            with QSignalBlocker(box):
                box.setCurrentIndex(CODES.index(language()))
        bind_ui(self.main)
        self.main.settings.retranslate()
        bind_ui(self.bar)
        for action in self.menu.actions():
            if source := action.data():
                action.setText(tr(source))
        for card in self.cards:
            card.retranslate()
        if self.main.context:
            self.main.replying.setText(tr("继续提问　·　将带入上次任务与结果摘要"))

    def _apply(self, activate_keys=True):
        skin = stylesheet(self.dark)
        self.main.setStyleSheet(skin)
        if self.guide.simulation is None:
            self.main.go(self.main.pages.currentIndex())
        self.bar.apply_settings({**self.prefs, "theme": "dark" if self.dark else "light"})
        for card in self.cards:
            card.setStyleSheet(skin)
        if activate_keys and self.controller.active:
            self._keys_pending = True
        elif activate_keys and not self.test:
            self._keys_pending = False
            errors = self.hotkeys.register(self.prefs["hotkeys"])
            if errors:
                self.notify("快捷键冲突，请到设置中心调整。\n" + "\n".join(errors))
                self.main.settings._message("\n".join(errors), error=True)
        self.main.mode.blockSignals(True)
        self.main.mode.setCurrentIndex(int(self.prefs["mode"] == "dry-run"))
        self.main.mode.blockSignals(False)
        if self.guide.active:
            self.guide.render_step()

    def _tray_actions(self):
        def add(text, fn):
            a = self.menu.addAction(text)
            a.setData(text)
            a.triggered.connect(lambda _: fn())
            return a

        add("打开控制台", self.show_main)
        add("新建任务", lambda: self.show_main(0))
        self.toggle_action = add("显示悬浮条", self.toggle_bar)
        self.menu.addSeparator()
        self.pause_action = add("暂停任务", self.pause_or_resume)
        self.stop_action = add("停止任务", self.controller.stop)
        add("任务队列", lambda: self.show_main(1))
        add("历史记录", lambda: self.show_main(2))
        add("设置中心", lambda: self.show_main(6))
        self.menu.addSeparator()
        add("完全退出 Freefall", self.quit)
        self.menu.aboutToShow.connect(self._before_menu)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activate)
        self.tray.messageClicked.connect(self._open_alert)

    def _activate(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_main()

    def _before_menu(self):
        job = self.controller.active
        self.toggle_action.setText(tr("隐藏悬浮条" if self.bar.isVisible() else "显示悬浮条"))
        self.pause_action.setText(tr("继续任务" if job and job.state == "paused" else "暂停任务"))
        self.pause_action.setEnabled(bool(job and job.state not in ("asked", "confirm", "stopping", "pausing")))
        self.stop_action.setEnabled(bool(job))

    def _open_alert(self):
        if self._alert_id in self.store.jobs:
            self.show_result(self.store.jobs[self._alert_id])
        elif self.controller.active:
            self.input_bar()
        else:
            self.show_main(2)

    def _connect(self):
        self.controller.changed.connect(self.refresh)
        self.controller.result.connect(self.finished)
        self.controller.confirm.connect(self.confirm)
        self.controller.target.connect(self.bar.target)
        self.controller.message.connect(self.notify)
        self.bar.submit.connect(self.submit)
        self.bar.steer.connect(self.steer)
        self.bar.stop_requested.connect(self.controller.stop)
        self.bar.pause_requested.connect(self.pause_or_resume)
        self.bar.open_requested.connect(lambda: self.show_main(0))
        self.bar.position_changed.connect(self._position)
        self.bar.editing_started.connect(self.controller.pause)
        self.bar.voice_start.connect(lambda: self.record("bar"))
        self.bar.voice_stop.connect(self.voice.stop)
        self.voice.text.connect(self._transcribed)
        self.voice.error.connect(self.notify)
        self.voice.recording.connect(self._recording)
        self.voice.processing.connect(self._processing)
        self.hotkeys.triggered.connect(self._shortcut)
        self.hotkeys.voice_released.connect(self.voice.stop)

    def _shortcut(self, name):
        if self.guide.active:
            return
        if name == "toggle":
            if self.bar.isVisible():
                self.toggle_bar()
            else:
                self.input_bar()
        elif name == "pause":
            self.pause_or_resume()
        elif name == "voice":
            self.record("bar")
        elif name == "history":
            self.show_main(2)

    def _position(self, x, y):
        self.prefs["position"] = [x, y]
        save_preferences(self.root, {"position": [x, y]})

    def set_mode(self, value):
        save_preferences(self.root, {"mode": value})
        self.prefs["mode"] = value
        self.main.settings.reload()
        self.refresh()

    def settings_saved(self, data):
        previous = self.prefs["autostart"]
        self.prefs.update(data)
        if self.guide.active and self.guide.gateway:
            self.guide.end("saved")
        self.auto_approve = bool(load_profile(self.root).get("auto_approve_live", False))
        if previous != self.prefs["autostart"] and not self.test:
            try:
                _autostart(self.root, self.prefs["autostart"])
            except OSError:
                self.prefs["autostart"] = previous
                save_preferences(self.root, {"autostart": previous})
                self.main.settings.reload()
                self.notify("无法写入开机启动设置，已保留原值。")
        self.store.prune(self.prefs["retention"])
        self._apply()
        self.refresh()

    def notify(self, text):
        if self.test or self.closing:
            return
        text = message(str(text))
        if self.tray.isVisible():
            self.tray.showMessage("Freefall", str(text), QSystemTrayIcon.Information, 4500)
        else:
            QMessageBox.information(self.main, "Freefall", str(text))

    def protect(self, widget):
        return True if self.test else exclude_window(widget)

    def eventFilter(self, obj, event):
        if self.guide.active and self.guide.filter_input(obj, event):
            return True
        if (event.type() == QEvent.Show and not self.test and not self.closing
                and hasattr(obj, "isWindow") and obj.isWindow() and obj.isWidgetType()):
            if not self.protect(obj) and self.controller.active and self.controller.active.state not in PAUSED:
                self.private = True
                self.controller.send("ui_hidden", value=False)
                self.controller.pause()
                obj.hide()
                return True
        return False

    def prepare(self):
        """Hide every GUI view that could steal input. No capture starts before this succeeds."""
        if self.closing:
            return False
        self.guide.end()
        self.main.hide()
        for card in self.cards:
            card.hide()
        self.menu.hide()
        self.bar.return_focus()
        self.private = not self.protect(self.bar)
        if not self.test:
            for widget in self.app.topLevelWidgets():
                if widget is not self.bar and widget.isVisible() and not self.protect(widget):
                    widget.hide()
                    if widget.isVisible():
                        return False
        if self.private or self.hidden_by_user:
            self.bar.hide()
        else:
            self.bar.show()
        return not self.private or not self.bar.isVisible()

    def _paused_view(self, action):
        job = self.controller.active
        if job and job.state not in PAUSED:
            self._after_pause = action
            self.controller.pause()
        else:
            action()

    def show_main(self, page=None):
        def reveal():
            self.bar._remember_foreground()
            if page is not None:
                if self.guide.active and page != self.main.pages.currentIndex():
                    self.guide.end()
                self.main.go(page)
            self.main.showNormal()
            self.main.raise_()
            self.main.activateWindow()
            if self._guide_pending and self.main.pages.currentIndex() == 0:
                self.start_guide()
        self._paused_view(reveal)

    def _can_guide(self):
        return not (self.closing or self.controller.active or self.recording or self.voice.busy
                    or self.confirm_box or self.guide.active)

    def _guide_on_home(self, index):
        if index == 0 and self._guide_pending and not self.guide.active and self.main.isVisible():
            self.start_guide()

    def start_guide(self):
        self._open_guide("overview")

    def start_gateway_guide(self):
        self._open_guide("gateway")

    def open_library(self):
        self._open_guide("directory")

    def _open_guide(self, topic):
        if not self.main.isVisible() or self.closing:
            return
        tabs = self.main.settings.tabs
        if not self.guide.active:
            if not self._can_guide():
                return
            self._overview_started = False
            self._guide_page = self.main.pages.currentIndex()
            self._guide_tab = tabs.currentIndex()
            self._guide_scroll = [tabs.widget(i).verticalScrollBar().value() for i in range(tabs.count())]
            self._restore_bar = self.bar.isVisible()
            self.bar.hide()
        if topic == "overview":
            self._guide_pending = False
            self._overview_started = True
        self.main.activateWindow()
        self.guide.begin(topic)

    def _enable_guides(self, enabled):
        self.main.library_button.setEnabled(enabled)
        self.main.settings.guide_button.setEnabled(enabled)
        self.main.settings.gateway_guide_button.setEnabled(enabled)

    def _guide_finished(self, reason):
        if self.closing:
            return
        if self._overview_started and reason != "cancel" and not self.prefs["guide_seen"]:
            try:
                save_preferences(self.root, {"guide_seen": True})
            except OSError:
                self.notify("使用引导已关闭，未能保存进度。下次启动时会再次显示。")
            else:
                self.prefs["guide_seen"] = True
        if not self.controller.active:
            self._enable_guides(self._can_guide())
            tabs = self.main.settings.tabs
            if reason == "settings" or self.guide.gateway:
                self.main.go(6)
                tabs.setCurrentIndex(0)
            else:
                tabs.setCurrentIndex(self._guide_tab)
                self.main.go(self._guide_page)
                for i, scroll in enumerate(self._guide_scroll):
                    tabs.widget(i).verticalScrollBar().setValue(scroll)
            if self._restore_bar and not self.hidden_by_user:
                self.bar.show()

    def draft(self, text, context=""):
        self.main.context = context
        self.main.replying.setVisible(bool(context))
        self.main.clear_context.setVisible(bool(context))
        self.main.replying.setText(tr("继续提问　·　将带入上次任务与结果摘要"))
        self.main.edit.setPlainText(text)
        self.show_main(0)
        self.main.edit.setFocus()

    def input_bar(self):
        if self.guide.active:
            return
        self.hidden_by_user = False
        self._paused_view(self.bar.show_input)

    def toggle_bar(self):
        if self.guide.active:
            return
        if self.bar.isVisible():
            self.bar.hide()
            self.hidden_by_user = True
        elif self.private and self.controller.active:
            self.input_bar()
        else:
            self.hidden_by_user = False
            self.bar.show()

    def record(self, source):
        if self.guide.active:
            return
        if self.test or self.controller.fixture:
            self.notify("演示模式不采集麦克风。")
            return
        self.controller.pause()
        self._voice_source = source
        self.voice.start()

    def _recording(self, active):
        self.recording = active
        self._enable_guides(not active and not self.controller.active)
        self.main.mic.setText(tr("  松开转写" if active else "  按住说话"))
        self.main._enable()
        self.bar.set_recording(active)

    def _processing(self, active):
        self._enable_guides(not active and not self.controller.active)
        self.main.mic.setText(tr("正在转写" if active else "  按住说话"))
        self.main.mic.setEnabled(not active)

    def _transcribed(self, text):
        if self._voice_source == "bar":
            self._paused_view(lambda: self.bar.set_draft(text))
        else:
            self.main.edit.insertPlainText(text)
            self.main.edit.setFocus()

    def submit(self, text, checkpoint=""):
        if self.guide.active:
            return
        self.hidden_by_user = False
        self.controller.submit(text, self.prefs["mode"], checkpoint)

    def steer(self, text, replace=False):
        if self.controller.active:
            self._paused_view(lambda: self.controller.resume(text, replace))

    def pause_or_resume(self):
        if job := self.controller.active:
            if job.state == "paused":
                self.controller.resume()
            elif job.state == "asked":
                self.input_bar()
            else:
                self.controller.pause()

    def tick(self):
        self.controller.update_time()
        if self.controller.active:
            self.main.update_clock()
            self._bar_state()

    def _bar_state(self):
        job = self.controller.active
        data = {"state": "idle", "mode": self.prefs["mode"], "queued": len(self.store.queue),
                "demo": bool(self.controller.fixture)}
        if job:
            data.update(state=job.state, mode=job.mode, text=job.text, task=job.title, elapsed=int(job.elapsed),
                        turn=job.turns, tokens=job.tokens, steps=job.steps[-5:])
        self.bar.update_state(data)
        self.tray.setToolTip("Freefall · " + tr(LABELS[data["state"]]))

    def refresh(self):
        if self.closing:
            return
        if self.controller.active:
            self.guide.end()
        self._enable_guides(self._can_guide())
        self._bar_state()
        self.main.refresh()
        state = self.controller.active.state if self.controller.active else "idle"
        if self._last_state != state and state in ("asked", "paused"):
            if self.private or state == "asked":
                self.bar.show()
            if self.prefs["notifications"]:
                self._alert_id = None
                self.notify("任务需要补充信息，请打开悬浮条。" if state == "asked" else "任务已暂停，等待手动继续。")
        self._last_state = state
        if self._after_pause and state in PAUSED | {"idle"}:
            callback, self._after_pause = self._after_pause, None
            QTimer.singleShot(0, callback)

    def confirm(self, req_id, text):
        job = self.controller.active
        box = QMessageBox(QMessageBox.Question, tr("Freefall · 操作确认"), message(text), QMessageBox.Yes | QMessageBox.No)
        box.setTextFormat(Qt.PlainText)
        box.button(QMessageBox.Yes).setText(tr("允许本次操作"))
        box.button(QMessageBox.No).setText(tr("拒绝"))
        box.setDefaultButton(QMessageBox.No)
        box.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.confirm_box = box

        def answered(_):
            accepted = box.clickedButton() == box.button(QMessageBox.Yes)
            self.confirm_box = None
            if self.controller.active is job:
                self.controller.answer_confirmation(req_id, accepted)
            box.deleteLater()
        box.finished.connect(answered)
        if not self.protect(box):
            self.controller.answer_confirmation(req_id, False)
            self.confirm_box = None
            box.deleteLater()
            self.notify("无法隔离确认窗口，已拒绝本次操作。")
            return
        box.open()

    def show_result(self, job):
        def reveal():
            card = next((c for c in self.cards if c.job is job), None)
            if card is None:
                card = ResultCard(self, job)
                self.cards.append(card)
                card.finished.connect(lambda _: self.cards.remove(card) if card in self.cards else None)
            self.protect(card)
            card.show()
            card.raise_()
        self._paused_view(reveal)

    def finished(self, job):
        if self.confirm_box:
            self.confirm_box.close()
        if self._keys_pending:
            self._apply()
        self.private = False
        if not self.hidden_by_user:
            self.bar.show()
        self._alert_id = job.id
        if self.prefs["notifications"]:
            self.notify(tr("任务{0}，点击查看详情。", tr(LABELS[job.state])))
        if self.prefs["sound"] and not self.test:
            QApplication.beep()
        if self.prefs["speak"] and not self.test:
            line = job.answer if job.state in IDLE and not sensitive(job.task) else tr(LABELS[job.state])
            threading.Thread(target=speak, args=(line[:350],), daemon=True).start()
        if not self.store.queue or self.store.frozen:
            for card in self.cards:
                card.show()
        self.show_result(job)

    def quit(self):
        self.shutdown()
        self.app.quit()

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        self.guide.end()
        self.app.removeEventFilter(self)
        self.timer.stop()
        self.cleanup.stop()
        self.voice.cancel()
        self.hotkeys.close()
        self.controller.shutdown()
        self.tray.hide()
        self.store.close()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=ROOT)
    p.add_argument("--tray", action="store_true")
    p.add_argument("--demo", action="store_true", help="use isolated fixtures, without real capture or input")
    opts = p.parse_args()
    app = QApplication([sys.argv[0]])
    app.setApplicationName("Freefall")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setWindowIcon(icon(size=64))
    app.setQuitOnLastWindowClosed(False)
    root = opts.root.resolve()
    if root != ROOT:
        raise SystemExit("项目目录与运行时不匹配。")
    if opts.demo:
        import shutil
        root = ROOT / ".scratch" / "desktop-demo"
        root.mkdir(parents=True, exist_ok=True)
        if not (root / "freefall-windows.toml").exists():
            shutil.copyfile(ROOT / "freefall-windows.toml", root / "freefall-windows.toml")
    set_language(load_preferences(root)["language"])
    try:
        server = single_instance(root)
    except OSError as exc:
        QMessageBox.warning(None, "Freefall", tr("无法建立本地连接。") + "\n" + message(str(exc)))
        return 1
    if server is None:
        return 0
    try:
        ui = Desktop(app, root, fixture="normal" if opts.demo else "", tray_only=opts.tray)
    except Exception as exc:
        QMessageBox.critical(None, "Freefall", tr("启动失败。请检查本地环境和设置。") + "\n" + type(exc).__name__)
        return 1

    def wake():
        while server.hasPendingConnections():
            server.nextPendingConnection().deleteLater()
        ui.show_main(0)
    server.newConnection.connect(wake)
    if opts.demo and not opts.tray:
        ui.show_main(0)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
