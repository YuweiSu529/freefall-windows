r"""Check real Qt/Win32 window properties on a new, non-interactive desktop.

Run from the project root with .venv\Scripts\python.exe -I -B -X utf8 scripts\verify_desktop_overlay_windows.py

No SwitchDesktop, mouse/keyboard injection, hooks, gateway or desktop capture.
Native display affinity is evidence of a Windows setting only. A recorder
must be tested separately before claiming its output will omit the window.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import sys
import uuid
from ctypes import wintypes
from pathlib import Path


def _desktop_api():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.CreateDesktopW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p
    ]
    user32.CreateDesktopW.restype = wintypes.HANDLE
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.GetActiveWindow.restype = wintypes.HWND
    user32.GetThreadDesktop.argtypes = [wintypes.DWORD]
    user32.GetThreadDesktop.restype = wintypes.HANDLE
    user32.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
    ]
    return user32


def _require_desktop(user32, name: str):
    if not re.fullmatch("FreefallOverlayCheck_[0-9a-f]{32}", name):
        raise RuntimeError("Invalid test desktop")
    handle = user32.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
    current = ctypes.create_unicode_buffer(512)
    needed = wintypes.DWORD()
    if not handle or not user32.GetUserObjectInformationW(
        handle, 2, current, ctypes.sizeof(current), ctypes.byref(needed)
    ) or current.value != name:
        raise RuntimeError("Not on the private test desktop. Refusing to create windows.")


def _native_checks(name: str) -> dict:
    user32 = _desktop_api()
    _require_desktop(user32, name)
    os.environ["QT_QPA_PLATFORM"] = "windows"
    import win32con
    import win32gui
    import win32process
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QWidget

    from freefall.desktop.overlay import FloatingBar, exclude_window

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    _require_desktop(user32, name)
    background = QWidget()
    background.setWindowTitle("Freefall isolated verification")
    background.setStyleSheet("background:#138899")
    background.setGeometry(app.primaryScreen().availableGeometry())
    bar = FloatingBar()
    checks = {"isolated": True}
    checks["scale"] = app.primaryScreen().devicePixelRatio()

    def handle(widget):
        hwnd = int(widget.winId())
        tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        if pid != os.getpid() or tid != ctypes.windll.kernel32.GetCurrentThreadId():
            raise RuntimeError("Only windows created by our GUI thread are eligible")
        return hwnd

    def affinity(widget):
        result = wintypes.DWORD()
        if not user32.GetWindowDisplayAffinity(wintypes.HWND(handle(widget)), ctypes.byref(result)):
            return None
        return result.value

    try:
        background.show()
        app.processEvents()
        handle(background)
        before = user32.GetActiveWindow()
        bar.update_state(dict(state="running", text="测试任务", mode="dry-run"))
        bar.show()
        app.processEvents()
        hwnd = handle(bar)
        checks["non_activating"] = bool(bar.testAttribute(Qt.WA_ShowWithoutActivating)) and (
            user32.GetActiveWindow() == before
        )
        checks["shown"] = bool(win32gui.IsWindowVisible(hwnd))
        checks["topmost"] = bool(win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE) & win32con.WS_EX_TOPMOST)
        checks["exclusion_set"] = exclude_window(bar)
        checks["affinity"] = affinity(bar)
        # Native rectangles deliberately exercise mixed physical/logical coordinate conversion.
        x0, y0, x1, y1 = win32gui.GetWindowRect(hwnd)
        point = ((x0 + x1) // 2, (y0 + y1) // 2)
        bar.target("click", *point)
        app.processEvents()
        x0, y0, x1, y1 = win32gui.GetWindowRect(hwnd)
        checks["avoids_native_point"] = not (x0 <= point[0] < x1 and y0 <= point[1] < y1)
        beacon = bar._indicator
        checks["indicator_shown"] = beacon.isVisible()
        checks["focus_preserved"] = user32.GetActiveWindow() == before
        if checks["indicator_shown"]:
            style = win32gui.GetWindowLong(handle(beacon), win32con.GWL_EXSTYLE)
            checks["indicator_transparent"] = bool(style & win32con.WS_EX_TRANSPARENT)
            checks["indicator_no_activate"] = bool(style & 0x08000000)
            checks["indicator_excluded"] = affinity(beacon) == 0x11
        # Test conservative fallback using only our own window's visibility.
        bar.hide()
        bar.target("scroll", *point, dy=120)
        app.processEvents()
        checks["hidden_fallback"] = not bar.isVisible() and not beacon.isVisible()
        # Only an explicit invocation should focus the composer. Simulate the
        # tray's show action and an edit through Qt's own document, never SendInput.
        bar.update_state(dict(state="idle", mode="dry-run"))
        bar.show_input()
        app.processEvents()
        checks["restored_from_hidden"] = bar.isVisible() and bar.edit.isVisible()
        checks["editor_activatable"] = not bool(win32gui.GetWindowLong(handle(bar), win32con.GWL_EXSTYLE) & 0x08000000)
        bar.edit.insertPlainText("仅测试输入")
        checks["editor_available"] = (
            bar.focusWidget() == bar.edit and bar.edit.toPlainText() == "仅测试输入" and bar.send.isEnabled()
        )
        checks["restored_affinity"] = affinity(bar)
        checks["desktop_pixels_read"] = False
        checks["recorder_verified"] = False
        checks["passed"] = all(checks[key] for key in (
            "isolated", "shown", "non_activating", "topmost", "focus_preserved", "avoids_native_point",
            "hidden_fallback", "restored_from_hidden", "editor_activatable", "editor_available",
        )) and (
            not checks["indicator_shown"]
            or (checks["indicator_transparent"] and checks["indicator_no_activate"] and checks["indicator_excluded"])
        )
        return checks
    finally:
        bar.hide()
        background.hide()
        bar.deleteLater()
        background.deleteLater()
        app.processEvents()


def main() -> int:
    if sys.platform != "win32":
        print("Windows only")
        return 2
    script = Path(__file__).resolve()
    root = script.parents[1]
    scratch = root / ".scratch"
    scratch.mkdir(exist_ok=True)
    if scratch.resolve().parent != root:
        raise RuntimeError("Expected workspace-local temporary folder")
    if len(sys.argv) == 3 and sys.argv[1] == "--isolated":
        name = sys.argv[2]
        _require_desktop(_desktop_api(), name)
        try:
            report = _native_checks(name)
        except Exception as exc:
            report = {"passed": False, "error": f"{type(exc).__name__}: {exc}"}
        with (scratch / (name + ".json")).open("x", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
        return 0 if report["passed"] else 1

    import argparse
    import win32con
    import win32event
    import win32process

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scale", choices=["1", "1.25", "1.5", "2"], default="1",
                        help="Extra Qt scale factor applied in the child only")
    args = parser.parse_args()
    user32 = _desktop_api()
    name = "FreefallOverlayCheck_" + uuid.uuid4().hex
    # No rights to switch desktops or attach input hooks.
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
        env["QT_SCALE_FACTOR"] = args.scale
        proc, thread, _, _ = win32process.CreateProcess(
            sys.executable, subprocess.list2cmdline(command), None, None, False, subprocess.CREATE_NO_WINDOW,
            env, str(root), startup,
        )
        thread.Close()
        try:
            if win32event.WaitForSingleObject(proc, 20_000) != win32event.WAIT_OBJECT_0:
                win32process.TerminateProcess(proc, 1)
                raise TimeoutError("Private desktop check timed out")
            result = scratch / (name + ".json")
            if not result.is_file():
                raise RuntimeError(f"Private desktop check failed ({win32process.GetExitCodeProcess(proc)})")
            print(result)
            print(result.read_text(encoding="utf-8"))
            return win32process.GetExitCodeProcess(proc)
        finally:
            proc.Close()
    finally:
        user32.CloseDesktop(desktop)


if __name__ == "__main__":
    sys.exit(main())
