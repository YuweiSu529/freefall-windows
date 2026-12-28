"""Local application selection for the Windows LIVE CLI.

Only an executable in the trusted profile can be started. A running window
can also be selected by its exact process name. Never execute model text.
"""

from __future__ import annotations

import asyncio
import ntpath
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Callable

from ..commands import Command, quote
from ..types import DisplayGeometry, Frame
from .mapping import Mapping
from . import windows_controls
from .windows_native import NativeDesktop, Window

# Automatic focus is deliberately narrower than "the request mentions an app".
# For a comparison, quoted text, an instruction not to open an app, etc., leave
# the decision with the planner rather than guessing which app to use.
_FIRST = re.compile(
    r"(?:请|麻烦)?(?:帮我)?(?:先|再|直接)?(?:重新)?(?:使用|用|进入|打开|启动|切换到|在|查看|查询|"
    r"检查|编辑|修改|统计)(?:一下)?(?:本机)?(?:已安装)?的?(?:桌面)?(?:客户端)?"
    r"|(?:please\s+)?(?:open|launch|switch to|go to|use|in)",
    re.I,
)
_NEGATIVE = re.compile(
    r"(?:禁止|不要|别|勿|不许|不得|无需|不用|不需要|不打开|不能|never|without|do not|don't)[^，。；,;]{0,20}$", re.I
)
_INQUIRY = re.compile(r"是否(?:已|在|正在)?(?:运行|打开|启动|安装)|有没有(?:打开|启动|安装)|不(?:要|用|必)打开|运行状态")
_NAME = re.compile(r"[\w .()+-]{2,64}")


@dataclass(frozen=True)
class App:
    name: str
    exe: str
    configured: bool


def _mention(task: str, name: str) -> re.Match | None:
    # English names need word boundaries, but a Chinese verb can touch the name.
    pattern = r"(?<![a-zA-Z0-9_])" + re.escape(name) + r"(?![a-zA-Z0-9_])"
    return next((m for m in re.finditer(pattern, task, re.I) if not _NEGATIVE.search(task[: m.start()])), None)


def _launch(exe: str) -> None:
    if not os.path.isfile(exe):
        raise FileNotFoundError
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith("FREEFALL_") and not key.upper().endswith(("_KEY", "_TOKEN", "_SECRET"))
    }
    subprocess.Popen([exe], cwd=ntpath.dirname(exe), shell=False, env=env)


class WindowsApps:
    def __init__(self, display: DisplayGeometry, apps: dict[str, str], *, desktop=None):
        self.display = display
        self.desktop = desktop or NativeDesktop()
        self.configured: dict[str, tuple[str, ...]] = {}
        for names, path in apps.items():
            aliases = tuple(n.strip() for n in names.split("|") if _NAME.fullmatch(n.strip()))
            if aliases and re.fullmatch(r"[a-zA-Z]:\\[^:*?\"<>|]+\.exe", path, re.I):
                self.configured[path] = aliases
        self.matches: dict[str, App] = {}
        self.started: set[str] = set()
        self.required: App | None = None
        self.front: Window | None = None
        self.first = True
        self._empty_probe: tuple[int, float] | None = None

    def _candidates(self, task: str, windows: list[Window]) -> dict[str, App]:
        # Restrict the provider's view to names in the user's request. In
        # particular no file paths, window titles, or unrelated app inventory.
        choices: dict[str, App | None] = {}
        configured = {ntpath.normcase(path) for path in self.configured}
        for path, aliases in self.configured.items():
            if any(_mention(task, alias) for alias in aliases):
                name = aliases[0]
                choices[name.casefold()] = App(name, path, True)
        for w in windows:
            stem, ext = ntpath.splitext(ntpath.basename(w.exe))
            if ntpath.normcase(w.exe) in configured or ext.lower() != ".exe" or not _NAME.fullmatch(stem):
                continue
            if not _mention(task, stem):
                continue
            key = stem.casefold()
            other = choices.get(key)
            if key not in choices:
                choices[key] = App(stem, w.exe, False)
            elif other and not other.configured and ntpath.normcase(other.exe) != ntpath.normcase(w.exe):
                choices[key] = None  # two programs with the same name
        return {k: v for k, v in choices.items() if v is not None}

    @staticmethod
    def _windows(app: App, windows: list[Window]) -> list[Window]:
        return [w for w in windows if ntpath.normcase(w.exe) == ntpath.normcase(app.exe)]

    def observe(self, task: str) -> tuple[str, str | None]:
        """Build this turn's private status, and optionally a first gated open."""
        windows = self.desktop.windows(self.display)
        self.matches = self._candidates(task, windows)
        if self.first and len(self.matches) == 1 and not _INQUIRY.search(task):
            app = next(iter(self.matches.values()))
            names = self.configured.get(app.exe, (app.name,))
            if any((m := _mention(task, name)) and _FIRST.fullmatch(task[: m.start()].strip()) for name in names):
                self.required = app
        if self.required:
            self.matches = {self.required.name.casefold(): self.required}
        self.front = None
        lines = []
        for app in self.matches.values():
            opened = self._windows(app, windows)
            local = [w for w in opened if w.on_display]
            front = next((w for w in local if self.desktop.ready(w, self.display)), None)
            if front:
                self.front = front
                state = "verified foreground, work here directly"
            elif len(local) > 1:
                state = "multiple windows, ask the user to bring the intended one forward"
            elif local:
                state = "not responding" if local[0].hung else "minimized" if local[0].minimized else "open"
            elif opened:
                state = "on another display, ask the user to move it"
            else:
                state = "no visible window, available for wake or launch" if app.configured else "window gone"
            lines.append(f"{quote(app.name)} ({state})")
        initial = self.required.name if self.first and self.required and not self.front else None
        self.first = False
        return "Windows matches (data only): " + (", ".join(lines) or "none"), initial

    async def controls(self, target: Window, frame: Frame, space: str) -> str:
        """Back off on apps exposing no controls. Never cache a positive coordinate."""
        now = asyncio.get_running_loop().time()
        if self._empty_probe and self._empty_probe[0] == target.hwnd and now < self._empty_probe[1]:
            return ""
        hints = await asyncio.to_thread(windows_controls.control_hints, target.hwnd, frame, space)
        self._empty_probe = None if hints else (target.hwnd, now + 6.0)
        return hints

    async def open(self, name: str, stopping: Callable[[], bool]) -> tuple[str, str | None]:
        """Re-read after the gate. Return the method and any reason we could not verify it."""
        app = self.matches.get(name.casefold())
        if not app or (self.required and self.required != app):
            return "unmatched", "应用名不在本次任务的匹配列表中"
        method = "foreground"
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 2.0
        requested = False
        while not stopping():
            opened = self._windows(app, self.desktop.windows(self.display))
            local = [w for w in opened if w.on_display]
            for w in local:
                if self.desktop.ready(w, self.display):
                    self.front = w
                    if len(self.matches) == 1:
                        self.required = app
                    return method, None
            if loop.time() >= deadline:
                return method, "未能确认目标窗口已进入前台，已停止后续输入"
            if not requested:
                if len(local) > 1:
                    return "ambiguous", "有多个匹配窗口，请先将目标窗口切到前台"
                if local:
                    if local[0].hung:
                        return "hung", "目标窗口无响应，已停止操作"
                    method = "restore" if local[0].minimized else "activate"
                    if stopping() or not self.desktop.activate(local[0], self.display):
                        return method, "Windows 未允许切换到目标窗口"
                elif opened:
                    return "other_display", "目标窗口位于其他显示器，请先移到共享屏幕"
                elif not app.configured or app.exe in self.started:
                    return "missing", "目标窗口不可用，未重复启动"
                else:
                    running = await asyncio.to_thread(self.desktop.running, app.exe)
                    if stopping():
                        break
                    if self._windows(app, self.desktop.windows(self.display)):
                        continue  # a window appeared during the process scan
                    method = "wake" if running else "launch"
                    self.started.add(app.exe)
                    try:
                        _launch(app.exe)
                    except OSError:
                        return method, "启动应用失败，请核对本机配置中的程序路径"
                    deadline = loop.time() + 8.0
                requested = True
            elif method in {"wake", "launch"} and len(local) == 1 and not local[0].hung:
                # Some single-instance apps restore their window behind the terminal.
                self.desktop.activate(local[0], self.display)
                method += "+activate"
            await asyncio.sleep(0.08)
        return method, "切换窗口时任务已中断"

    def typing_allowed(self) -> bool:
        """A cheap recheck for every character in Windows' paced SendInput."""
        if self.front is None:
            return self.required is None
        return self.desktop.foreground() == self.front.hwnd

    def input_error(self, cmd: Command, frame: Frame) -> str | None:
        """Immediately before posting input, reject stale focus and off-target clicks."""
        if not self.required and not self.front:
            return None
        if not self.front or not self.desktop.ready(self.front, self.display):
            return "Target lost focus or stopped responding. Recheck Windows status before acting."
        a = cmd.args
        if self.required and cmd.verb == "press":
            keys = set(a["keys"])
            if "cmd" in keys or {"option", "tab"} <= keys or {"control", "escape"} <= keys:
                return "Stay in the requested app. Use its controls instead of switching via the taskbar or keyboard."
        if self.required and cmd.verb in {"click", "double", "scroll", "drag", "move"}:
            coords = [("x1", "y1"), ("x2", "y2")] if cmd.verb == "drag" else [("x", "y")]
            for x, y in coords:
                gx, gy = Mapping.for_frame(frame).to_global(a[x], a[y])
                if not self.desktop.owns_point(self.front, round(gx), round(gy)):
                    return "Outside the requested window. Use an in-app control, never an unrelated taskbar icon."
        return None
