"""Local Windows app discovery and activation. Never read titles or synthesize input."""

from __future__ import annotations

import ctypes
import ntpath
from ctypes import wintypes
from dataclasses import dataclass

from .._win32 import ensure_dpi_aware
from ..types import DisplayGeometry

_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
_DWMWA_CLOAKED = 14


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    exe: str
    minimized: bool = False
    hung: bool = False
    on_display: bool = True


class NativeDesktop:
    def __init__(self) -> None:
        import win32api
        import win32con
        import win32gui
        import win32process

        ensure_dpi_aware()
        self.api, self.c, self.gui, self.process = win32api, win32con, win32gui, win32process
        self.user = ctypes.WinDLL("user32")
        self.user.IsHungAppWindow.argtypes = [wintypes.HWND]
        self.user.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user.SetForegroundWindow.argtypes = [wintypes.HWND]
        self._attribute = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
        self._attribute.argtypes = [wintypes.HWND, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD]
        self._query_image = ctypes.WinDLL("kernel32").QueryFullProcessImageNameW
        self._query_image.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.LPDWORD]

    def _image(self, pid: int) -> str:
        try:
            handle = self.api.OpenProcess(self.c.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        except self.api.error:
            return ""  # protected process, or already gone
        try:
            path = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(path))
            return path.value if self._query_image(int(handle), 0, path, ctypes.byref(size)) else ""
        finally:
            handle.Close()

    def running(self, exe: str) -> bool:
        """Also find tray-only processes. A basename alone cannot identify an app."""
        path = ntpath.normcase(exe)
        return bool(path) and any(ntpath.normcase(self._image(pid)) == path for pid in self.process.EnumProcesses())

    def foreground(self) -> int:
        return self.gui.GetForegroundWindow() or 0

    def current_window(self, display: DisplayGeometry) -> Window | None:
        window = self._window(self.foreground(), display)
        if window and window.on_display and not window.minimized and not window.hung:
            return window
        return None

    def _window(self, hwnd: int, display: DisplayGeometry) -> Window | None:
        try:
            if not self.gui.IsWindowVisible(hwnd) or self.gui.GetClassName(hwnd) in _SHELL_CLASSES:
                return None
            style = self.gui.GetWindowLong(hwnd, self.c.GWL_EXSTYLE)
            if style & (self.c.WS_EX_TOOLWINDOW | self.c.WS_EX_NOACTIVATE):
                return None
            cloaked = wintypes.DWORD()
            if self._attribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) or cloaked.value:
                return None  # another virtual desktop, or unknown visibility
            _, pid = self.process.GetWindowThreadProcessId(hwnd)
            exe = self._image(pid)
            if not exe:
                return None
            # For minimized windows Windows uses the rectangle before minimization.
            monitor = self.api.MonitorFromWindow(hwnd, self.c.MONITOR_DEFAULTTONULL)
            bounds = (display.x, display.y, display.x + display.width_pt, display.y + display.height_pt)
            same = bool(monitor) and self.api.GetMonitorInfo(monitor)["Monitor"] == bounds
            return Window(hwnd, pid, exe, bool(self.gui.IsIconic(hwnd)), bool(self.user.IsHungAppWindow(hwnd)), same)
        except self.api.error:
            return None  # the window can disappear between any two calls

    def windows(self, display: DisplayGeometry) -> list[Window]:
        handles: list[int] = []
        self.gui.EnumWindows(lambda hwnd, _: handles.append(hwnd) or True, None)
        return [w for hwnd in handles if (w := self._window(hwnd, display)) is not None]

    def _target(self, window: Window, display: DisplayGeometry) -> Window | None:
        if window.hung or not window.on_display:
            return None
        current = self._window(window.hwnd, display)
        if not current or current.hung or not current.on_display:
            return None
        if current.pid != window.pid or ntpath.normcase(current.exe) != ntpath.normcase(window.exe):
            return None
        return current

    def ready(self, window: Window, display: DisplayGeometry) -> bool:
        current = self._target(window, display)
        return current is not None and not current.minimized and self.foreground() == current.hwnd

    def owns_point(self, window: Window, x: int, y: int) -> bool:
        """Hit-test physical screen coordinates, including native popup menus."""
        try:
            _, pid = self.process.GetWindowThreadProcessId(window.hwnd)
            if pid != window.pid or ntpath.normcase(self._image(pid)) != ntpath.normcase(window.exe):
                return False
            hit = self.gui.WindowFromPoint((x, y))
            if not hit:
                return False
            if hit == window.hwnd or self.gui.IsChild(window.hwnd, hit):
                return True
            return self.gui.GetClassName(hit) == "#32768" and self.process.GetWindowThreadProcessId(hit)[1] == pid
        except self.api.error:
            return False

    def activate(self, window: Window, display: DisplayGeometry) -> bool:
        """Request activation. The caller must poll ready() before sending input."""
        current = self._target(window, display)
        if not current:
            return False
        if current.minimized and not self.user.ShowWindowAsync(current.hwnd, self.c.SW_RESTORE):
            return False
        return bool(self.user.SetForegroundWindow(current.hwnd)) or current.minimized
