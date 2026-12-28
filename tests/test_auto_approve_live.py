"""Windows LIVE with a simulated display, planner, input monitor and event recorder."""

import asyncio
import sys
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from brain_host import as_brain_host
from freefall import cli
from freefall.act.quartz import DryRunBackend
from freefall.config import Config
from freefall.decide.fake import FakeDecider
from freefall.providers.fake import FakeProvider
from freefall.safety import SafetyGate
from freefall.tasks import TaskStore
from test_voice_local import _fake_capture


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    as_brain_host(monkeypatch, "windows")
    monkeypatch.setattr(cli, "sys", SimpleNamespace(platform="win32", stderr=sys.stderr))
    _fake_capture(monkeypatch)
    cfg = Config(
        provider="openai-compatible:mock",
        decider="fake",
        data_dir=str(tmp_path),
        runs_dir=str(tmp_path / "runs"),
        auto_approve_live=True,
        desktop_confirmations=False,
        app_response_timeout_s=0.01,
        max_turns=1,
    )
    monkeypatch.setattr(cli, "load_config", lambda *_: cfg)
    planner = FakeProvider(script="click 50 60\npress ctrl+w\n")
    judge = FakeDecider({"risk": 4})
    monkeypatch.setattr("freefall.providers.get_provider", lambda *_: planner)
    monkeypatch.setattr("freefall.decide.get_decider", lambda *_: judge)
    recorder = DryRunBackend()
    monkeypatch.setattr("freefall.act.backend.make_input_backend", lambda _: recorder)
    monkeypatch.setattr("freefall.act.focus.make_front_app", lambda: None)
    monitor = Mock(error=None, confirm_key=None)
    monitor.start.return_value = monitor
    monitor.idle_for.return_value = 10
    create_monitor = Mock(return_value=monitor)
    monkeypatch.setattr("freefall.act.interrupt.UserInputMonitor", create_monitor)
    startup = Mock(return_value="live")
    confirm = AsyncMock(return_value=False)
    popup = Mock(side_effect=AssertionError("unexpected desktop confirmation"))
    monkeypatch.setattr("freefall.safety.terminal.ask_line", startup)
    monkeypatch.setattr("freefall.safety.terminal_confirm", confirm)
    monkeypatch.setattr("freefall.safety.desktop_confirm.DesktopConfirm", popup)
    yield SimpleNamespace(
        cfg=cfg,
        planner=planner,
        judge=judge,
        recorder=recorder,
        startup=startup,
        confirm=confirm,
        monitor=monitor,
        create_monitor=create_monitor,
    )
    popup.assert_not_called()
    assert monitor.confirm_key is None


@pytest.mark.parametrize("popup_setting", [False, True])
def test_live_approves_risky_click_and_close_after_one_startup_confirmation(desktop, popup_setting):
    desktop.cfg.desktop_confirmations = popup_setting
    assert cli.main(["run", "--live", "--text", "select and close the tab"]) == 0
    desktop.startup.assert_called_once()
    desktop.confirm.assert_not_awaited()
    assert any(e.kind == "mouse_down" for e in desktop.recorder.posted)
    assert any(e.kind == "key_down" and e.key == "w" for e in desktop.recorder.posted)
    assert callable(desktop.create_monitor.call_args.kwargs["on_user_input"])
    assert callable(desktop.create_monitor.call_args.kwargs["on_kill"])
    desktop.monitor.start.assert_called_once()
    desktop.monitor.stop.assert_called_once()


def test_cancelled_startup_never_begins_the_task(desktop):
    desktop.startup.return_value = ""
    assert cli.main(["run", "--live", "--text", "cancel"]) == 2
    assert not desktop.planner.calls and not desktop.recorder.posted
    desktop.create_monitor.assert_not_called()


def test_windows_cli_waits_for_a_concrete_action_even_when_no_app_was_named(desktop, monkeypatch):
    from freefall.brain import Brain

    review = AsyncMock()
    monkeypatch.setattr(Brain, "_review_input", review)
    monkeypatch.setattr(Brain, "_replan_watch", Mock(side_effect=AssertionError("old streaming watcher")))
    desktop.planner.scripts = ["click 50 60\n"]
    assert cli.main(["run", "--dry-run", "--text", "preview"]) == 0
    review.assert_not_awaited()
    assert cli.main(["run", "--live", "--text", "visit the company portal"]) == 0
    review.assert_awaited_once()
    assert review.await_args.args[0].verb == "click"


def test_navigation_profile_reaches_the_windows_live_cli_without_an_app_name(desktop):
    desktop.cfg.windows_navigation = True
    desktop.planner.scripts = ['say "ok"\n']
    assert cli.main(["run", "--dry-run", "--text", "查看余额"]) == 0
    assert "nav path" not in desktop.planner.calls[-1]["messages"][0].content
    assert cli.main(["run", "--live", "--text", "查看余额"]) == 0
    assert "nav path" in desktop.planner.calls[-1]["messages"][0].content


def test_windows_priority_enters_the_local_live_planner_only(desktop, monkeypatch):
    from freefall.act.windows_native import Window

    target = Window(8, 9, r"C:\Apps\Mail.exe")
    native = Mock()
    native.windows.return_value = [target]
    native.ready.return_value = True
    native.foreground.return_value = target.hwnd
    create = Mock(return_value=native)
    monkeypatch.setattr("freefall.act.windows_apps.NativeDesktop", create)
    monkeypatch.setattr("freefall.act.windows_controls.control_hints", lambda *_: "test-only controls")
    desktop.cfg.windows_app_priority = True
    desktop.cfg.windows_apps = {"Mail|邮件": target.exe}
    desktop.planner.scripts = ['say "ok"\n']
    assert cli.main(["run", "--dry-run", "--text", "打开邮件"]) == 0
    create.assert_not_called()
    assert cli.main(["run", "--live", "--text", "打开邮件"]) == 0
    create.assert_called_once()
    native.activate.assert_not_called()
    assert "test-only controls" in desktop.planner.calls[-1]["messages"][-1].content
    assert desktop.recorder.typing_allowed()
    native.foreground.return_value = 11
    assert not desktop.recorder.typing_allowed()


def test_user_takeover_during_risk_check_still_cancels_the_click(desktop, monkeypatch):
    decide = desktop.judge.decide

    async def take_over(questions, **kwargs):
        if questions[0].name == "risk":
            desktop.create_monitor.call_args.kwargs["on_user_input"]("mouse_down")
            await asyncio.sleep(0)
        return await decide(questions, **kwargs)

    monkeypatch.setattr(desktop.judge, "decide", take_over)
    cli.main(["run", "--live", "--text", "interrupt this click"])
    assert any("risk" in call["questions"] for call in desktop.judge.calls)
    assert not desktop.recorder.posted


def test_live_without_auto_approval_still_asks_and_respects_a_no(desktop):
    desktop.cfg.auto_approve_live = False
    assert cli.main(["run", "--live", "--text", "ask first"]) == 1
    desktop.confirm.assert_awaited_once()
    assert not desktop.recorder.posted


def test_dry_run_preserves_confirmation_verdicts(desktop, monkeypatch):
    finalize = SafetyGate.finalize
    actions = []

    async def record(self, cmd, verdict):
        result = await finalize(self, cmd, verdict)
        actions.append((cmd.verb, result.action))
        return result

    monkeypatch.setattr(SafetyGate, "finalize", record)
    assert cli.main(["run", "--dry-run", "--text", "preview"]) == 0
    assert actions == [("click", "confirm"), ("press", "confirm")]
    desktop.startup.assert_not_called()
    desktop.confirm.assert_not_awaited()
    assert desktop.create_monitor.call_args.kwargs["on_user_input"] is None


def test_auto_approval_keeps_hard_denials_and_skips_later_commands(desktop):
    desktop.planner.scripts = ['type "diskpart"\npress return\n']
    assert cli.main(["run", "--live", "--text", "check hard denial"]) == 1
    desktop.confirm.assert_not_awaited()
    assert not desktop.recorder.posted


def test_each_auto_approved_request_has_a_fresh_task_store(desktop, tmp_path):
    path = tmp_path / "tasks.sqlite"
    with closing(TaskStore(path)) as store:
        store.add("old active")
        store.add("old queued")
        before = store.list()
    desktop.planner.scripts = ['note "unfinished"\n']
    for title in ("first request", "second request"):
        assert cli.main(["run", "--live", "--text", title]) == 0
        prompt = desktop.planner.calls[-1]["messages"][-1].content
        assert title in prompt
        assert "old active" not in prompt and "old queued" not in prompt
    assert "first request" not in prompt
    assert len(list((tmp_path / "live").glob("*.sqlite"))) == 2
    with closing(TaskStore(path)) as store:
        assert store.list() == before
