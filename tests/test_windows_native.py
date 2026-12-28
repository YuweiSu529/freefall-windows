"""Exercise the Windows desktop adapter without touching the desktop."""

import ctypes
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from freefall.act.windows_native import NativeDesktop, Window
from freefall.types import DisplayGeometry

DISPLAY = DisplayGeometry(2, -1600, 0, 1600, 900, scale=1)
MAIL = Window(1, 20, r"C:\Apps\Mail.exe")


@pytest.fixture
def desktop():
    d = NativeDesktop.__new__(NativeDesktop)
    d.c = SimpleNamespace(
        GWL_EXSTYLE=-20, WS_EX_TOOLWINDOW=128, WS_EX_NOACTIVATE=0x08000000, MONITOR_DEFAULTTONULL=0, SW_RESTORE=9
    )
    d.api = SimpleNamespace(
        error=OSError,
        MonitorFromWindow=lambda h, _: h,
        GetMonitorInfo=lambda h: {"Monitor": (0, 0, 1920, 1080) if h == 7 else (-1600, 0, 0, 900)},
    )
    d.gui = SimpleNamespace(
        EnumWindows=lambda callback, arg: all(callback(h, arg) for h in range(1, 9)),
        IsWindowVisible=lambda h: h != 2,
        GetClassName=lambda h: {3: "Shell_TrayWnd", 9: "#32768", 10: "#32768"}.get(h, "App"),
        GetWindowLong=lambda h, _: 128 if h == 4 else 0,
        IsIconic=lambda h: h == 6,
        GetForegroundWindow=lambda: 1,
        IsChild=lambda parent, child: parent == 1 and child == 11,
        WindowFromPoint=lambda point: point[0] + 100,
    )
    d._attribute = lambda h, *_: -1 if h == 5 else 0
    d.user = Mock()
    d.user.IsHungAppWindow.side_effect = lambda h: h == 8
    d.process = SimpleNamespace(
        GetWindowThreadProcessId=lambda h: (42, 21 if h == 10 else 20), EnumProcesses=lambda: [20]
    )
    d._image = lambda pid: MAIL.exe
    return d


def test_only_app_windows_in_z_order(desktop):
    assert desktop.windows(DISPLAY) == [
        MAIL,
        replace(MAIL, hwnd=6, minimized=True),
        replace(MAIL, hwnd=7, on_display=False),
        replace(MAIL, hwnd=8, hung=True),
    ]
    assert desktop.running(r"c:\apps\mail.EXE")
    assert not desktop.running(r"C:\Other\Mail.exe")


def test_cloaked_window_is_ineligible_even_if_visible(desktop):
    def cloaked(_hwnd, attribute, result, size):
        assert attribute == 14
        ctypes.memset(result, 1, size)
        return 0

    desktop._attribute = cloaked
    assert not desktop.windows(DISPLAY)
    assert not desktop.activate(MAIL, DISPLAY)
    desktop.user.SetForegroundWindow.assert_not_called()


@pytest.mark.parametrize(
    "window",
    [replace(MAIL, hwnd=h) for h in (2, 7, 8)] + [replace(MAIL, pid=21), replace(MAIL, exe=r"C:\Other\Mail.exe")],
)
def test_revalidate_before_activation(desktop, window):
    assert not desktop.activate(window, DISPLAY)
    desktop.user.ShowWindowAsync.assert_not_called()
    desktop.user.SetForegroundWindow.assert_not_called()


def test_async_restore_does_not_imply_ready(desktop):
    minimized = replace(MAIL, hwnd=6, minimized=True)
    assert desktop.activate(minimized, DISPLAY)
    desktop.user.ShowWindowAsync.assert_called_once_with(6, 9)
    desktop.user.SetForegroundWindow.assert_called_once_with(6)
    assert not desktop.ready(minimized, DISPLAY)
    desktop.gui.GetForegroundWindow = lambda: 6
    assert not desktop.ready(minimized, DISPLAY)
    desktop.gui.IsIconic = lambda h: False
    assert desktop.ready(minimized, DISPLAY)
    assert not desktop.ready(MAIL, DISPLAY)


def test_hit_testing_never_accepts_another_window_of_the_same_app(desktop):
    for hit in (1, 11, 9):  # target, child, native menu
        assert desktop.owns_point(MAIL, hit - 100, 50)
    for hit in (0, 3, 6, 10):  # missed, taskbar, sibling, foreign menu
        assert not desktop.owns_point(MAIL, hit - 100, 50)
