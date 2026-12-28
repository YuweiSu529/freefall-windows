"""Synthetic events and windows only. Never install hooks or post OS input."""

import asyncio
import sys
from unittest.mock import Mock

import pytest

from freefall.commands import parse_line
from freefall.safety import Verdict, desktop_confirm
from freefall.safety.desktop_confirm import APPROVE, DECLINE, DesktopConfirm
from brain_host import as_brain_host
from test_stop_before_send import build, dispatch


class Panel:
    def __init__(self):
        self.is_open = False
        self.matches = True
        self.held = False
        self.on_close = None

    def show(self, cleanup):
        self.is_open = True
        cleanup.callback(self.close)

    def close(self):
        self.is_open = False
        if self.on_close:
            self.on_close()

    def visible(self):
        return self.is_open

    def target_unchanged(self):
        return self.matches

    def key_held(self):
        return self.held

    def messages(self):
        return []


@pytest.fixture
def setup(monkeypatch):
    panel = Panel()
    events = []
    prompt = DesktopConfirm(lambda: None, lambda: False, lambda event, **data: events.append(data))
    monkeypatch.setattr(desktop_confirm, "_Panel", lambda *args: panel)
    return prompt, panel, events


def respond(prompt, panel, key=APPROVE):
    def messages():
        assert not prompt.key_down(0x41, 19)
        assert prompt.key_down(key, 20)
        return [(key, 20)]
    panel.messages = messages


def ask(prompt):
    return asyncio.run(prompt(parse_line("click 10 10"), Verdict("confirm", "risk 0.8")))


def test_only_approve_once_after_physical_key_and_hotkey_message(setup):
    prompt, panel, events = setup
    assert not prompt.key_down(APPROVE, 15)
    respond(prompt, panel)
    assert ask(prompt)
    assert not panel.is_open and not prompt.key_down(APPROVE, 22)
    assert events[-1]["result"] == "approved"
    panel.held = True
    assert not ask(prompt)  # a held F8 can never approve the next prompt
    assert not panel.is_open


@pytest.mark.parametrize("case", ["focus_before", "focus_after", "stop", "decline", "two_keys", "old_message"])
def test_cannot_approve_a_stale_prompt(setup, case):
    prompt, panel, events = setup
    respond(prompt, panel)
    if case == "focus_before":
        panel.matches = False
    elif case == "focus_after":
        panel.on_close = lambda: setattr(panel, "matches", False)
    elif case == "stop":
        panel.on_close = lambda: setattr(prompt, "stopping", lambda: True)
    elif case == "decline":
        respond(prompt, panel, DECLINE)
    elif case == "two_keys":
        panel.messages = lambda: [(APPROVE, 30), (DECLINE, 30)] if prompt.key_down(APPROVE, 30) else []
    else:
        panel.messages = lambda: [(APPROVE, 10)] if prompt.key_down(APPROVE, 5000) else []
    assert not ask(prompt)
    assert not panel.is_open and not prompt.key_down(APPROVE, 200)
    assert events[-1]["result"] in ("declined", "interrupted")


@pytest.mark.parametrize("case", ["no_input", "physical_only", "message_only"])
def test_missing_either_signal_times_out(setup, case):
    prompt, panel, _ = setup
    panel.is_open = True
    if case == "physical_only":
        panel.messages = lambda: [] if prompt.key_down(APPROVE, 42) else []
    if case == "message_only":
        panel.messages = lambda: [(APPROVE, 42)]
    assert asyncio.run(prompt._wait(panel, timeout=0.04)) == "timeout"
    assert not prompt.key_down(APPROVE, 42)


def test_message_first_and_wait_for_release(setup):
    prompt, panel, _ = setup
    ticks = []

    def events():
        ticks.append(1)
        if len(ticks) == 1:
            return [(APPROVE, 777)]
        if len(ticks) == 2:
            assert prompt.key_down(APPROVE, 777)
            panel.held = True
        else:
            panel.held = False
        return []

    panel.messages = events
    assert ask(prompt) and len(ticks) == 3


def test_setup_failure_cleans_up_and_never_approves(setup):
    prompt, panel, events = setup

    def fail(cleanup):
        panel.is_open = True
        cleanup.callback(panel.close)
        raise OSError("key unavailable")

    panel.show = fail
    assert not ask(prompt) and not panel.is_open
    assert events[-1]["result"] == "unavailable"


@pytest.mark.parametrize("reason", ["user key_down", "user mouse_move", "needs_replan", "escape", None])
def test_approval_race_with_real_brain_and_synthetic_backend(setup, reason, monkeypatch):
    as_brain_host(monkeypatch, "windows")
    prompt, panel, events = setup
    brain, _, sink, killswitch = build(risk=4, confirm=prompt, platform="windows")
    brain.cfg.desktop_confirmations = True
    prompt.stopping = brain._stopping
    respond(prompt, panel)
    if reason == "escape":
        panel.on_close = lambda: (killswitch.on_escape(1), killswitch.on_escape(1.3))
    elif reason:
        panel.on_close = lambda: brain.interrupt(reason)
    dispatch(brain, "click 10 10")
    assert len(sink.sent) == int(reason is None)
    assert events[-1]["result"] == ("approved" if reason is None else "interrupted")


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 key structures")
def test_injected_key_does_not_count_as_physical():
    from freefall.act import interrupt_win as hook

    monitor = Mock()
    monitor.confirm_key.return_value = True
    info = hook.KBDLLHOOKSTRUCT(vkCode=APPROVE, time=123, flags=hook.LLKHF_INJECTED)
    hook.handle_key(monitor, hook.WM_KEYDOWN, info)
    monitor.confirm_key.assert_not_called()
    monitor.handle.assert_called_once_with("key_down", APPROVE, False)
    info.flags = 0
    hook.handle_key(monitor, hook.WM_KEYDOWN, info)
    monitor.confirm_key.assert_called_once_with(APPROVE, 123)
    assert monitor.handle.call_count == 1
