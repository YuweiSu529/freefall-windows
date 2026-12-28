"""Per-GUI-thread Windows hotkeys. Never install a second keyboard hook."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, QTimer, Signal

_MODS = {"ctrl": 2, "control": 2, "alt": 1, "shift": 4, "win": 8, "meta": 8}
_MOD_NOREPEAT = 0x4000
_WM_HOTKEY = 0x0312
_ACTIONS = {"toggle": "唤出助手", "voice": "按住说话", "pause": "暂停或继续", "history": "历史记录"}


def parse_hotkey(text: str) -> tuple[int, int]:
    parts = [part.strip().lower() for part in text.split("+")]
    key = parts.pop()
    modifiers = 0
    for part in parts:
        bit = _MODS.get(part, 0)
        if not bit or bit & modifiers:
            raise ValueError("组合键包含未知或重复的修饰键")
        modifiers |= bit
    if not modifiers:
        raise ValueError("需要搭配 Ctrl、Alt、Shift 或 Win")
    if key == "space":
        vk = 0x20
    elif len(key) == 1 and key.isascii() and key.isalnum():
        vk = ord(key.upper())
    elif key in {f"f{i}" for i in range(1, 25)}:
        vk = 0x6F + int(key[1:])
    else:
        raise ValueError("主键可用字母、数字、Space 或 F1–F24，Esc 保留给紧急停止")
    return modifiers, vk


class _NativeMessages(QAbstractNativeEventFilter):
    def __init__(self, hotkeys):
        super().__init__()
        self.hotkeys = hotkeys

    def nativeEventFilter(self, eventType, message):
        if bytes(eventType) == b"windows_dispatcher_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == _WM_HOTKEY and self.hotkeys.dispatch(msg.wParam, msg.lParam):
                return True, 0
        return False, 0


class GlobalHotkeys(QObject):
    triggered = Signal(str)
    voice_released = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._filter = _NativeMessages(self)
        self._attached = False
        self._active: dict[int, tuple[str, int, int, str]] = {}
        self._voice_key = None
        self._poll = QTimer(self)
        self._poll.setInterval(35)
        self._poll.timeout.connect(self._check_voice_release)
        app = QCoreApplication.instance()
        if app:
            app.aboutToQuit.connect(self.close)

    @property
    def registered(self) -> list[str]:
        """Only combinations Windows actually reserved, as an independent snapshot."""
        return [binding[3] for binding in self._active.values()]

    def register(self, bindings: dict) -> list[str]:
        self.close()
        app = QCoreApplication.instance()
        if sys.platform != "win32" or not app:
            return ["当前环境不支持 Windows 全局快捷键"]
        app.installNativeEventFilter(self._filter)
        self._attached = True
        errors = []
        for key_id, (action, title) in enumerate(_ACTIONS.items(), 0x4F20):
            combination = str(bindings.get(action) or "").strip()
            if not combination:
                continue
            try:
                mods, vk = parse_hotkey(combination)
            except ValueError as exc:
                errors.append(f"{title} · {exc}")
                continue
            if not ctypes.windll.user32.RegisterHotKey(None, key_id, mods | _MOD_NOREPEAT, vk):
                errors.append(f"{title} · {combination} 已被占用或被系统保留")
                continue
            self._active[key_id] = (action, mods, vk, combination)
        return errors

    def dispatch(self, key_id: int, data: int) -> bool:
        binding = self._active.get(key_id)
        if not binding:
            return False
        action, mods, vk, _ = binding
        if (data >> 16) & 0xFFFF != vk or data & 0xF != mods:
            return False
        if action == "voice":
            if self._voice_key is not None:
                return True
            self._voice_key = vk
            self._poll.start()
        self.triggered.emit(action)
        return True

    def _check_voice_release(self):
        if self._voice_key is not None and not ctypes.windll.user32.GetAsyncKeyState(self._voice_key) & 0x8000:
            self._finish_voice()

    def _finish_voice(self):
        self._poll.stop()
        if self._voice_key is not None:
            self._voice_key = None
            self.voice_released.emit()

    def close(self):
        self._finish_voice()
        app = QCoreApplication.instance()
        if self._attached and app:
            app.removeNativeEventFilter(self._filter)
        self._attached = False
        for key_id in self._active:
            ctypes.windll.user32.UnregisterHotKey(None, key_id)
        self._active.clear()
