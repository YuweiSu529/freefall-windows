r"""Exercise the actual desktop shell with a dry-run fixture on a disposable Win32 desktop.

Run .venv\Scripts\python.exe -I -B -X utf8 scripts\verify_desktop_shell_windows.py
No screen reading, external API, microphone, taskbar changes or OS input injection.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_desktop_overlay_windows import _desktop_api, _require_desktop  # noqa: E402


def _check(name, root, work):
    user32 = _desktop_api()
    _require_desktop(user32, name)
    os.environ["QT_QPA_PLATFORM"] = "windows"
    import win32gui
    import win32process
    from PySide6.QtCore import QProcess
    from PySide6.QtGui import QFont
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    from freefall.desktop import app as shell, controller, preferences
    from freefall.desktop.worker_control import DesktopControl

    config = (root / "freefall-windows.toml").read_bytes()
    (work / "freefall-windows.toml").write_bytes(
        preferences._render_profile(config, {"auto_approve_live": False, "confirmations": True})
    )
    disabled_keys = {k: "" for k in ("voice", "history", "pause", "toggle")}
    preferences.save_preferences(work, {
        "mode": "dry-run", "autostart": False, "hotkeys": disabled_keys, "notifications": False,
        "speak": False, "sound": False, "evidence": False,
    })
    app = QApplication([])
    app.setApplicationName("Freefall isolated shell test")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    _require_desktop(user32, name)
    alarms, failures, checks = [], [], {}
    sys.excepthook = lambda exc, value, tb: failures.append(f"{exc.__name__}: {value}")

    def hwnd(widget):
        handle = int(widget.winId())
        tid, pid = win32process.GetWindowThreadProcessId(handle)
        if (tid, pid) != (ctypes.windll.kernel32.GetCurrentThreadId(), os.getpid()):
            raise RuntimeError("Unowned window")
        return handle

    def excluded(widget):
        result = wintypes.DWORD()
        return bool(user32.GetWindowDisplayAffinity(wintypes.HWND(hwnd(widget)), ctypes.byref(result))
                    and result.value == 0x11)

    def until(condition, timeout=2):
        limit = time.monotonic() + timeout
        while time.monotonic() < limit:
            QTest.qWait(30)
            if condition():
                return True
        return False

    class FixtureProcess(QProcess):
        def start(self, program, arguments):
            if arguments[-4:] != ["-m", "freefall.desktop.worker", "--fixture", "normal"]:
                raise RuntimeError("Only a synthetic fixture is permitted")
            return super().start(program, arguments)

    class NoTrayIcon(QSystemTrayIcon):
        @staticmethod
        def isSystemTrayAvailable():
            return False

        def show(self):
            raise AssertionError("The test must not create a real tray icon")

    def denied(*_):
        raise RuntimeError("System configuration is disabled in this test")

    with (
        patch.object(shell, "QSystemTrayIcon", NoTrayIcon),
        patch.object(shell, "_autostart", denied),
        patch.object(controller, "QProcess", FixtureProcess),
        patch.object(shell.Desktop, "notify", lambda _, text: alarms.append(str(text))),
    ):
        server = shell.single_instance(work)
        if server is None:
            raise RuntimeError("Failed to create private instance endpoint")
        ui = shell.Desktop(app, work, fixture="normal", tray_only=True, test=False)
        try:
            main, bar = ui.main, ui.bar
            QTest.qWait(150)
            checks["dry_run"] = ui.prefs["mode"] == "dry-run" and not ui.prefs["autostart"]
            checks["tray_absent_fallback"] = not ui.tray.isVisible() and main.isVisible() and bar.isVisible()
            checks["main_excluded"] = excluded(main)
            checks["bar_excluded"] = excluded(bar)
            main.close()
            QTest.qWait(60)
            checks["close_keeps_shell"] = not main.isVisible() and bar.isVisible() and not ui.closing
            ui.tray.activated.emit(QSystemTrayIcon.DoubleClick)
            checks["tray_double_click"] = until(main.isVisible)
            checks["restored_exclusion"] = excluded(main) and excluded(bar)
            main.close()
            activations = []

            def wake():
                while server.hasPendingConnections():
                    server.nextPendingConnection().deleteLater()
                activations.append(True)
                ui.show_main(0)

            server.newConnection.connect(wake)
            second = shell.single_instance(work)
            checks["single_instance_raise"] = second is None and until(lambda: bool(activations) and main.isVisible())
            if second:
                second.close()
            checks["main_thread_focus"] = until(lambda: user32.GetActiveWindow() == hwnd(main))
            checks["foreground_is_main"] = win32gui.GetForegroundWindow() == hwnd(main)
            main.close()
            ui.toggle_bar()
            checks["bar_hidden"] = not bar.isVisible()
            ui.input_bar()
            checks["bar_input_focus"] = until(lambda: bar.focusWidget() is bar.edit)
            checks["bar_still_excluded"] = excluded(bar)

            async def ownership():
                # Exercise the real WindowFromPoint owner check. No listener or hooks are installed.
                control = DesktopControl(lambda *_: None, dict(owner_pid=os.getpid(), task="演示", root=str(work),
                                                              mode="dry-run", hotkeys=[]))
                probe = SimpleNamespace()
                control.monitor(probe)
                x, y, r, b = win32gui.GetWindowRect(hwnd(bar))
                center = ((x + r) // 2, (y + b) // 2)
                checks["pointer_owned"] = probe.ignore_ui_input(None, center)
                checks["not_takeover"] = not control.brake.is_set()
                checks["keyboard_owned"] = probe.ignore_ui_input(65, None)
                # The private desktop has no system keyboard focus. Check the
                # predicate itself against both a real owned HWND and a missing
                # foreground HWND, without claiming actual foreground activation.
                with patch.object(win32gui, "GetForegroundWindow", return_value=hwnd(bar)):
                    checks["simulated_keyboard_owner"] = probe.ignore_ui_input(65, None)
                with patch.object(win32gui, "GetForegroundWindow", return_value=0):
                    checks["simulated_keyboard_unowned"] = not probe.ignore_ui_input(65, None)
                return center

            point = asyncio.run(ownership())
            # Conflict registration is transient on this private desktop; no hotkey is sent.
            try:
                chord = "Ctrl+Alt+Shift+F24"
                errors = ui.hotkeys.register({"toggle": chord, "history": chord})
                checks["hotkey_conflict_detected"] = len(errors) == 1 and len(ui.hotkeys._active) == 1
            finally:
                ui.hotkeys.close()
            checks["hotkeys_cleared"] = not ui.hotkeys._active
            bar.target("click", *point)
            QTest.qWait(80)
            checks["animation_nonactivating"] = not bar._indicator.isActiveWindow()
            with patch.object(ui, "protect", return_value=False):
                checks["exclusion_failure_hides"] = ui.prepare() and not bar.isVisible() and ui.private
            checks["prepare_recovers"] = ui.prepare() and bar.isVisible() and not ui.private and excluded(bar)

            ui.input_bar()
            bar.edit.setPlainText("查询剩余调休时长（离线验证）")
            progress = []
            ctrl = ui.controller
            ctrl.changed.connect(lambda: progress.append(ctrl.active.state if ctrl.active else "idle"))
            if not checks["dry_run"] or ctrl.fixture != "normal":
                raise RuntimeError("Untrusted task mode")
            bar.send.click()
            checks["worker_running"] = until(lambda: ctrl.active and ctrl.active.state == "planning", 5)
            checks["worker_is_fixture"] = bool(ctrl.proc and ctrl.proc.arguments()[-2:] == ["--fixture", "normal"])
            if checks["worker_running"]:
                bar.more.click()
                QTest.qWait(80)
                checks["own_control_not_paused"] = bool(ctrl.active and ctrl.active.state not in ("paused", "pausing"))
                bar.pause.click()
                checks["manual_pause"] = until(lambda: ctrl.active and ctrl.active.state == "paused", 4)
                if checks["manual_pause"]:
                    bar.pause.click()
            checks["worker_finished"] = until(lambda: ctrl.active is None and bool(ui.cards), 16)
            if checks["worker_finished"]:
                card = ui.cards[-1]
                checks["preview_answer"] = card.job.state == "preview" and "13.5" in card.job.answer
                checks["result_excluded"] = card.isVisible() and excluded(card)
                checks["result_no_evidence"] = not card.job.evidence
                checks["main_and_bar_reopen"] = not main.isVisible() and bar.isVisible() and excluded(bar)
                card.close()
            # Foreground may be unavailable on an isolated non-input desktop.
            optional = {"foreground_is_main", "keyboard_owned"}
            passed = not failures and not alarms and all(value for key, value in checks.items() if key not in optional)
            return {
                "isolated": True, "passed": passed, "checks": checks, "progress": progress,
                "signals": failures, "alerts": alarms,
                "unverified": sorted(k for k in optional if not checks[k]),
                "limitations": [
                    "tray availability and double-click simulated", "no actual system input", "no recorder captured",
                    "a private non-input desktop need not have a system foreground window",
                ],
            }
        finally:
            ui.shutdown()
            server.close()
            ui.bar.hide()
            ui.main.hide()
            app.processEvents()


def main():
    if sys.platform != "win32":
        raise SystemExit("Windows only")
    import win32con
    import win32event
    import win32process

    script = Path(__file__).resolve()
    root = script.parents[1]
    scratch = root / ".scratch"
    scratch.mkdir(exist_ok=True)
    if scratch.resolve().parent != root:
        raise RuntimeError("Expected workspace-local temporary folder")
    user32 = _desktop_api()
    if len(sys.argv) == 3 and sys.argv[1] == "--isolated":
        name = sys.argv[2]
        _require_desktop(user32, name)
        with tempfile.TemporaryDirectory(dir=scratch, prefix="desktop-shell-", ignore_cleanup_errors=True) as tmp:
            try:
                checks = _check(name, root, Path(tmp))
            except Exception as exc:
                checks = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}
        with (scratch / (name + "-shell.json")).open("x", encoding="utf8") as file:
            json.dump(checks, file, ensure_ascii=False, indent=2)
        return 0 if checks["passed"] else 1
    name = "FreefallOverlayCheck_" + uuid.uuid4().hex
    access = (win32con.DESKTOP_CREATEWINDOW | win32con.DESKTOP_CREATEMENU | win32con.DESKTOP_READOBJECTS
              | win32con.DESKTOP_WRITEOBJECTS | win32con.DESKTOP_ENUMERATE)
    desktop = user32.CreateDesktopW(name, None, None, 0, access, None)
    if not desktop:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        startup = win32process.STARTUPINFO()
        startup.lpDesktop = name
        command = [sys.executable, "-I", "-B", "-X", "utf8", str(script), "--isolated", name]
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith(("_KEY", "_TOKEN", "_SECRET"))}
        proc, thread, _, _ = win32process.CreateProcess(
            sys.executable, subprocess.list2cmdline(command), None, None, False, subprocess.CREATE_NO_WINDOW,
            env, str(root), startup,
        )
        thread.Close()
        try:
            if win32event.WaitForSingleObject(proc, 45_000) != win32event.WAIT_OBJECT_0:
                win32process.TerminateProcess(proc, 1)
                raise TimeoutError("Private desktop test timed out")
            result = scratch / (name + "-shell.json")
            print(result)
            print(result.read_text(encoding="utf-8"))
            return win32process.GetExitCodeProcess(proc)
        finally:
            proc.Close()
    finally:
        user32.CloseDesktop(desktop)


if __name__ == "__main__":
    sys.exit(main())
