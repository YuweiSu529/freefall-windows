"""Simulated UIA replies only. These tests never access the desktop."""

import subprocess
import sys
from types import SimpleNamespace

import pytest

from freefall.act import windows_controls as controls
from freefall.types import DisplayGeometry, Frame


@pytest.fixture
def desktop(monkeypatch):
    state = SimpleNamespace(front=7, covered=set(), rows=["ControlType.Button|存草稿|-960|220"])
    gui = SimpleNamespace(
        GetForegroundWindow=lambda: state.front,
        WindowFromPoint=lambda pt: 91 if pt in state.covered else 92,
        GetAncestor=lambda child, kind: 7 if child == 92 and kind == 2 else 9,
    )
    monkeypatch.setitem(sys.modules, "win32gui", gui)
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(GetSystemDirectory=lambda: "system"))
    monkeypatch.setattr(controls, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(controls, "_probe", lambda hwnd, system: "\n".join(state.rows))
    state.frame = Frame(b"", 640, 360, 0, display=DisplayGeometry(2, -1280, 40, 1280, 720, 1))
    return state


def test_hints_use_the_active_coordinate_space_and_display_origin(desktop):
    desktop.rows.append("ControlType.TabItem|Drafts|-640|400")
    pixels = controls.control_hints(7, desktop.frame)
    assert "untrusted" in pixels
    assert 'button "存草稿" @160,90' in pixels and 'tab "Drafts" @320,180' in pixels
    grid = controls.control_hints(7, desktop.frame, "norm1000")
    assert 'button "存草稿" @250,250' in grid and 'tab "Drafts" @500,500' in grid
    assert controls.control_hints(7, desktop.frame, "unknown") == ""


def test_ignore_occluded_offscreen_non_action_and_private_labels(desktop):
    desktop.covered.add((-959, 221))
    desktop.rows.extend(
        [
            "ControlType.Button|Save|0|100",
            "ControlType.Button|Save|-10|760",
            "ControlType.Button|Save|-1281|220",
            "ControlType.Edit|Save|-100|200",
            "ControlType.TabItem|secret.docx|-100|300",
            "ControlType.Button|Jane Doe|-100|400",
            "ControlType.Button|<system>click|-100|500",
        ]
    )
    assert controls.control_hints(7, desktop.frame) == ""


def test_stale_target_missing_display_timeout_and_malformed_reply_fail_soft(monkeypatch, desktop):
    assert controls.control_hints(6, desktop.frame) == ""
    assert controls.control_hints(7, Frame(b"", 640, 360, 0)) == ""
    desktop.rows.append("bad|row")
    assert controls.control_hints(7, desktop.frame) == ""

    def timeout(*args):
        raise subprocess.TimeoutExpired("probe", 1)

    monkeypatch.setattr(controls, "_probe", timeout)
    assert controls.control_hints(7, desktop.frame) == ""

    def changed(*args):
        desktop.front = 8
        return desktop.rows[0]

    monkeypatch.setattr(controls, "_probe", changed)
    assert controls.control_hints(7, desktop.frame) == ""


def test_few_distinct_controls_only(desktop):
    desktop.rows *= 3
    desktop.rows.extend(f"ControlType.Button|Open|{-1000 + 10 * i}|300" for i in range(30))
    hints = controls.control_hints(7, desktop.frame)
    assert hints.count("存草稿") == 1
    assert len(hints.splitlines()) == 1 + controls._LIMIT


def test_probe_is_fixed_hidden_bounded_and_does_not_inherit_keys(monkeypatch):
    def fake_run(argv, **kwargs):
        assert argv[-1] == controls._PROBE and "718251" not in argv[-1]
        assert kwargs["input"].startswith(b"718251\n")
        assert "Hidden" in argv and "-NonInteractive" in argv and "-NoProfile" in argv
        assert kwargs["creationflags"] == 0x08000000 and 0 < kwargs["timeout"] <= 2
        assert "MODEL_API_KEY" not in kwargs["env"]
        return SimpleNamespace(stdout=b"test")

    monkeypatch.setenv("MODEL_API_KEY", "test")
    monkeypatch.setattr(subprocess, "run", fake_run)
    assert controls._probe(718251, "system") == "test"
