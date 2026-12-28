"""One Windows LIVE approval, without switching focus to the terminal."""

from __future__ import annotations

import asyncio
import ctypes
import time
from contextlib import ExitStack
from textwrap import fill

from ..act.mapping import Mapping
from ..commands import describe_command

APPROVE, DECLINE = 0x77, 0x78  # F8, F9
KEYS = (APPROVE, DECLINE)


class DesktopConfirm:
    def __init__(self, newest, stopping, log):
        self.newest = newest
        self.stopping = stopping
        self.log = log
        self._physical = None

    def key_down(self, key, stamp):
        """The listen-only hook calls this for physical key presses only."""
        active = self._physical
        if active is None or key not in KEYS:
            return False
        active.setdefault(key, stamp)
        return True

    async def __call__(self, cmd, verdict):
        start = time.monotonic()
        result = "unavailable"
        try:
            if self.stopping():
                result = "interrupted"
            else:
                panel = _Panel(self.newest(), cmd, verdict)
                with ExitStack() as cleanup:
                    panel.show(cleanup)
                    result = await self._wait(panel)
                # The prompt is gone and the keys are unregistered before any action.
                if result == "approved":
                    await asyncio.sleep(0)
                    if self.stopping() or not panel.target_unchanged():
                        result = "interrupted"
        except asyncio.CancelledError:
            result = "interrupted"
            raise
        except Exception as exc:
            result = "unavailable"
            reason = "F8 或 F9 已被占用" if getattr(exc, "winerror", None) == 1409 else type(exc).__name__
            print(f"无法使用确认浮窗（{reason}），操作已取消。可将 desktop_confirmations 改为 false 后重启。")
        finally:
            self.log("desktop_confirmation", verb=cmd.verb, result=result, elapsed_s=round(time.monotonic() - start, 3))
        if result in ("interrupted", "timeout", "declined"):
            print("本次确认已取消或失效，未执行该操作。")
        return result == "approved"

    async def _wait(self, panel, timeout=60):
        # I/O callbacks may arrive in either order. A posted window message
        # alone cannot approve anything. Require the matching physical event.
        physical = {}
        posted = {}
        deadline = time.monotonic() + timeout
        if panel.key_held():
            return "declined"
        self._physical = physical
        try:
            while time.monotonic() < deadline:
                if self.stopping() or not panel.visible() or not panel.target_unchanged():
                    return "interrupted"
                for key, stamp in panel.messages():
                    posted.setdefault(key, stamp)
                if DECLINE in physical or DECLINE in posted:
                    return "declined"
                if APPROVE in physical and APPROVE in posted:
                    delta = (physical[APPROVE] - posted[APPROVE]) & 0xFFFFFFFF
                    if min(delta, 2**32 - delta) > 100:
                        return "declined"
                    if not panel.key_held():
                        return "approved"
                await asyncio.sleep(0.025)
            return "timeout"
        finally:
            self._physical = None


class _Panel:
    """A non-activating static window and an optional outline around the target."""

    def __init__(self, frame, cmd, verdict):
        import win32api
        import win32con
        import win32gui

        self.gui, self.c, self.api = win32gui, win32con, win32api
        self.display = frame.display
        self.point = None
        if "x" in cmd.args and "y" in cmd.args:
            xy = Mapping.for_frame(frame).to_global(cmd.args["x"], cmd.args["y"])
            self.point = tuple(round(value) for value in xy)
        self.front = win32gui.GetForegroundWindow()
        self.target = win32gui.WindowFromPoint(self.point) if self.point else self.front
        if not self.front or not self.target:
            raise RuntimeError("no target window")
        self.bounds = win32gui.GetWindowRect(self.target)
        self.action = describe_command(cmd)
        self.reason = verdict.reason

    def target_unchanged(self):
        gui = self.gui
        return (
            gui.GetForegroundWindow() == self.front
            and gui.IsWindow(self.target)
            and gui.GetWindowRect(self.target) == self.bounds
            and (not self.point or gui.WindowFromPoint(self.point) == self.target)
        )

    def _static(self, cleanup, style, x, y, width, height):
        gui, c = self.gui, self.c
        hwnd = gui.CreateWindowEx(
            c.WS_EX_TOPMOST | c.WS_EX_NOACTIVATE | c.WS_EX_TOOLWINDOW,
            "STATIC", "", c.WS_POPUP | style, x, y, width, height, 0, 0, 0, None,
        )
        cleanup.callback(gui.DestroyWindow, hwnd)
        # Keep the approval UI out of the frames sent to the planner. Drawing
        # the prompt itself must not be mistaken for a changed target.
        if not ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), 0x11):
            raise ctypes.WinError()
        return hwnd

    def show(self, cleanup):
        gui, c, d = self.gui, self.c, self.display
        hwnd = self.hwnd = self._static(
            cleanup, c.SS_CENTER | c.SS_NOPREFIX | c.WS_BORDER, int(d.x), int(d.y), 1, 1
        )
        dpi = ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(hwnd)) or 96
        scale = dpi / 96
        font = gui.LOGFONT()
        font.lfFaceName = "Microsoft YaHei UI"
        font.lfHeight = -round(17 * scale)
        handle = gui.CreateFontIndirect(font)
        cleanup.callback(gui.DeleteObject, handle)
        cleanup.callback(gui.SendMessage, hwnd, c.WM_SETFONT, 0, 0)
        gui.SendMessage(hwnd, c.WM_SETFONT, handle, 0)
        width = min(int(d.width_pt) - 20, round((540 if len(self.action) < 120 else 820) * scale))
        verb = "请核对方框内的目标" if self.point else "请核对当前活动窗口"
        action = "".join(ch if ch.isprintable() else " " for ch in self.action)
        reason = "".join(ch if ch.isprintable() else " " for ch in self.reason)
        if reason.startswith("risk "):
            reason = "风险评分 " + reason[5:]
        # Hard-wrap uninterrupted text such as URLs, so the user can inspect
        # the whole command before agreeing to type it.
        columns = max(1, int((width - 18) / (18 * scale)))
        action = fill(action, width=columns, replace_whitespace=False, drop_whitespace=False)
        action = action.replace("\n", "\r\n")
        text = (
            f"\r\nFreefall   ·   {verb}\r\n{action}\r\n{reason[:95]}\r\n"
            "\r\nF8  同意本次操作       F9  拒绝\r\n请勿移动鼠标，60 秒内未选择将取消"
        )
        dc = gui.GetDC(hwnd)
        old = gui.SelectObject(dc, handle)
        try:
            _, bounds = gui.DrawText(
                dc, text, -1, (0, 0, width - 12, 0), c.DT_CALCRECT | c.DT_WORDBREAK | c.DT_NOPREFIX | c.DT_EDITCONTROL
            )
            height = bounds[3] + round(24 * scale)
        finally:
            gui.SelectObject(dc, old)
            gui.ReleaseDC(hwnd, dc)
        if height >= d.height_pt - 40 * scale or width < 200:
            raise RuntimeError("insufficient display area")
        x = int(d.x + (d.width_pt - width) / 2)
        y = int(d.y + 20 * scale)
        if self.point and self.point[1] < d.y + d.height_pt / 2:
            y = int(d.y + d.height_pt - height - 20 * scale)
        if self.point and x <= self.point[0] < x + width and y <= self.point[1] < y + height:
            raise RuntimeError("prompt would cover the target")
        gui.SetWindowPos(hwnd, c.HWND_TOPMOST, x, y, width, height, c.SWP_NOACTIVATE)
        gui.SetWindowText(hwnd, text)
        for key in KEYS:
            gui.RegisterHotKey(hwnd, key, c.MOD_NOREPEAT, key)
            cleanup.callback(gui.UnregisterHotKey, hwnd, key)
        if self.point:
            px, py = self.point
            radius = round(14 * scale)
            size, stroke = 2 * radius + 1, max(4, round(3 * scale))
            # Only the four edges are windows. The centre remains the target.
            x, y = px - radius, py - radius
            for area in (
                (x, y, size, stroke), (x, y + size - stroke, size, stroke),
                (x, y, stroke, size), (x + size - stroke, y, stroke, size),
            ):
                edge = self._static(cleanup, c.SS_WHITERECT | c.WS_BORDER, *area)
                gui.ShowWindow(edge, c.SW_SHOWNOACTIVATE)
                gui.UpdateWindow(edge)
        gui.ShowWindow(hwnd, c.SW_SHOWNOACTIVATE)
        gui.UpdateWindow(hwnd)

    def visible(self):
        return self.gui.IsWindowVisible(self.hwnd)

    def key_held(self):
        return any(self.api.GetAsyncKeyState(k) & 0x8000 for k in KEYS)

    def messages(self):
        while True:
            found, msg = self.gui.PeekMessage(self.hwnd, 0, 0, self.c.PM_REMOVE)
            if not found:
                return
            _, kind, ident, data, stamp, _ = msg
            if kind == self.c.WM_HOTKEY and ident in KEYS and (data >> 16) == ident:
                yield ident, stamp
            elif kind == self.c.WM_QUIT:
                raise RuntimeError("window closed")
            else:
                self.gui.TranslateMessage(msg)
                self.gui.DispatchMessage(msg)
