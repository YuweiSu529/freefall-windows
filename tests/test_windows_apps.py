"""Windows LIVE app routing with a fake desktop. No window, input or network calls."""

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest

from brain_host import as_brain_host
from freefall.act import windows_apps as apps
from freefall.act.events import OSEvent
from freefall.act.executor import Executor
from freefall.act.quartz import DryRunBackend
from freefall.act.windows import WindowsBackend
from freefall.act.windows_apps import WindowsApps
from freefall.act.windows_native import Window
from freefall.brain import Brain, BrainConfig
from freefall.brain.prompt import system_prompt
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import Command
from freefall.config import load_config
from freefall.decide.fake import FakeDecider
from freefall.providers.fake import FakeProvider
from freefall.safety import SafetyGate
from freefall.safety.gate import Verdict
from freefall.types import DisplayGeometry, Frame

DISPLAY = DisplayGeometry(1, 0, 0, 2560, 1600, 1)
MAIL = Window(12, 102, r"C:\Apps\网易灵犀办公.exe")
CHROME = Window(14, 104, r"C:\Apps\chrome.exe")
NAME = "网易灵犀办公"
TASK = "重新编辑网易灵犀的第一封草稿邮件，加上冬至传统和冬至关怀，然后保存"
PROFILE = {"网易灵犀办公|网易灵犀|灵犀邮箱": MAIL.exe, "Chrome|谷歌浏览器": CHROME.exe}


class Desktop:
    def __init__(self):
        self.items = [CHROME, MAIL]
        self.front = CHROME
        self.activations = []
        self.running = Mock(return_value=False)
        self.owns_point = Mock(return_value=True)

    def windows(self, display):
        return self.items

    def foreground(self):
        return self.front.hwnd

    def ready(self, window, display):
        return window == self.front and window in self.items and not window.hung and not window.minimized

    def activate(self, window, display):
        self.activations.append(window)
        self.front = replace(window, minimized=False)
        self.items = [self.front if w == window else w for w in self.items]
        return True


@pytest.fixture
def router(monkeypatch):
    as_brain_host(monkeypatch, "windows")
    monkeypatch.setattr(apps, "_launch", Mock(side_effect=AssertionError("unexpected launch")))
    monkeypatch.setattr("freefall.act.windows_controls.control_hints", lambda *_: "UIA hint")
    return WindowsApps(DISPLAY, PROFILE, desktop=Desktop())


def test_front_window_is_reused_and_no_unrelated_apps_or_paths_are_exposed(router):
    router.desktop.front = MAIL
    status, initial = router.observe(TASK)
    assert "verified foreground" in status and NAME in status and initial is None
    assert "chrome" not in status.lower() and "Apps" not in status
    assert not router.desktop.activations and not router.desktop.running.called


@pytest.mark.parametrize("minimized", [False, True])
def test_restore_before_launch(router, minimized):
    target = replace(MAIL, minimized=minimized)
    router.desktop.items = [CHROME, target]
    status, initial = router.observe("打开本机已安装的网易灵犀办公桌面客户端，禁止使用 Chrome。")
    assert initial == NAME and "Chrome" not in status
    method, error = asyncio.run(router.open(initial, lambda: False))
    assert method == ("restore" if minimized else "activate")
    assert not error and router.desktop.activations == [target] and router.front == MAIL
    router.desktop.running.assert_not_called()


@pytest.mark.parametrize("running", [True, False])
def test_wake_or_launch_only_once_then_check_front(router, running):
    router.desktop.running.return_value = running
    router.desktop.items = [CHROME]
    router.observe(TASK)

    def launch(exe):
        assert exe == MAIL.exe
        router.desktop.items.append(MAIL)
        router.desktop.front = MAIL

    apps._launch.side_effect = launch
    assert asyncio.run(router.open(NAME, lambda: False)) == ("wake" if running else "launch", None)
    router.desktop.items = [CHROME]
    assert asyncio.run(router.open(NAME, lambda: False))[0] == "missing"
    apps._launch.assert_called_once_with(MAIL.exe)


def test_user_takes_over_during_process_lookup(router):
    router.desktop.items = []
    router.observe(TASK)
    assert asyncio.run(router.open(NAME, lambda: router.desktop.running.called))[1]
    apps._launch.assert_not_called()


@pytest.mark.parametrize(
    "items, reason",
    [
        ([replace(MAIL, hung=True)], "hung"),
        ([replace(MAIL, on_display=False)], "other_display"),
        ([MAIL, replace(MAIL, hwnd=99)], "ambiguous"),
    ],
)
def test_unavailable_window_never_launches_a_duplicate(router, items, reason):
    router.desktop.items = items
    router.observe(TASK)
    assert asyncio.run(router.open(NAME, lambda: False))[0] == reason
    assert not router.desktop.activations and not router.desktop.running.called


@pytest.mark.parametrize("task", ["不要打开网易灵犀", "输入“打开网易灵犀”", "查看网易灵犀是否运行", "打开Chrome和网易灵犀"])
def test_no_automatic_switch_for_indirect_negated_or_multi_app_instructions(router, task):
    assert router.observe(task)[1] is None


def test_only_exact_names_in_scope_and_no_unconfigured_launch(router):
    router.desktop.items.append(Window(77, 10, r"C:\Local\example.exe"))
    assert router.observe("open example")[1] == "example"
    router.desktop.items.pop()
    for untrusted in ["Chrome", "https://example.com", "example.exe --other", MAIL.exe]:
        assert asyncio.run(router.open(untrusted, lambda: False))[0] == "unmatched"
    assert asyncio.run(router.open("example", lambda: False))[0] == "missing"


def test_guard_rechecks_focus_and_global_coordinates(router):
    router.desktop.front = MAIL
    router.observe(TASK)
    click = Command("click", {"x": 311, "y": 780}, "click 311 780")
    frame = Frame(b"", 1280, 800, 0, display=DISPLAY)
    router.desktop.owns_point.return_value = False
    assert "Outside" in router.input_error(click, frame)
    router.desktop.owns_point.assert_called_once_with(MAIL, 623, 1561)
    router.desktop.front = CHROME
    assert "focus" in router.input_error(Command("type", {"text": "test"}, "type"), frame)


def test_draft_count_question_is_a_direct_request_and_lost_focus_stays_protected(router):
    _, initial = router.observe("打开网易灵犀，告诉我有几封草稿？")
    assert initial == NAME
    assert asyncio.run(router.open(initial, lambda: False))[1] is None
    router.desktop.front = CHROME
    router.observe("打开网易灵犀，告诉我有几封草稿？")
    assert not router.typing_allowed()


def test_typing_stops_mid_chunk_if_another_app_takes_focus(router):
    router.desktop.front = MAIL
    router.observe(TASK)
    backend = WindowsBackend.__new__(WindowsBackend)
    backend.typing_allowed = router.typing_allowed
    backend._dispatch = Mock(side_effect=lambda _: setattr(router.desktop, "front", CHROME))
    with pytest.raises(InterruptedError):
        backend.post(OSEvent("unicode", text="abc"))
    backend._dispatch.assert_called_once()


def test_launch_passes_only_exe_and_no_gateway_credentials(monkeypatch):
    launch = Mock()
    monkeypatch.setattr(apps.subprocess, "Popen", launch)
    monkeypatch.setattr(apps.os.path, "isfile", lambda _: True)
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "fake")
    monkeypatch.setenv("FREEFALL_PROVIDER", "fake")
    apps._launch(MAIL.exe)
    assert launch.call_args.args == ([MAIL.exe],)
    assert not launch.call_args.kwargs["shell"]
    assert {"OPENAI_COMPATIBLE_API_KEY", "FREEFALL_PROVIDER"}.isdisjoint(launch.call_args.kwargs["env"])


def test_unsupported_or_indirect_task_cannot_force_open_a_path(router):
    assert router.observe("告诉我当前屏幕有几封草稿")[1] is None and router.matches == {}
    assert asyncio.run(router.open(MAIL.exe, lambda: False))[1]
    assert "stay there" in system_prompt(platform="windows", windows_app_priority=True)


def brain_for(router, script, **options):
    clock = SessionClock()
    ring = FrameRing()
    ring.push(Frame(b"initial", 1280, 800, clock.now(), display=DISPLAY))
    decider = FakeDecider({"risk": 0, "step_done": 0.99})
    backend = DryRunBackend()
    cfg = dict(
        platform="windows",
        dry_run=False,
        verify_done=False,
        early_done_threshold=None,
        replan_check=False,
        app_response_timeout_s=0.001,
        max_turns=3,
    )
    cfg.update(options)
    return Brain(
        clock=clock,
        ring=ring,
        provider=FakeProvider(script=script, chunk=9),
        decider=decider,
        gate=SafetyGate(decider, live=True, platform="windows", auto_approve=True),
        executor=Executor(backend, clock, live=True),
        windows_apps=router,
        config=BrainConfig(**cfg),
        telemetry=Mock(),
        printer=lambda *_: None,
    )


def test_first_planner_frame_after_local_open_is_fresh_and_uses_control_hints(router):
    brain = brain_for(router, 'done "ok"\n')
    brain.gate.assess = AsyncMock(wraps=brain.gate.assess)

    async def run():
        async def capture():
            while not router.desktop.activations:
                await asyncio.sleep(0.001)
            await asyncio.sleep(0.12)
            brain.ring.push(Frame(b"new", 1280, 800, brain.clock.now(), display=DISPLAY))

        async with asyncio.timeout(5):
            result, _ = await asyncio.gather(brain.run(TASK), capture())
        return result

    result = asyncio.run(run())
    assert result.status == "done" and len(brain.provider.calls) == 1
    assert brain.gate.assess.await_args_list[0].args[0].verb == "open"
    assert router.desktop.activations == [MAIL]
    assert result.timings[1].frame_t > result.timings[0].dispatched_t
    system, context = brain.provider.calls[0]["messages"]
    assert "never blindly" in system.content.lower()
    assert "verified foreground" in context.content and "UIA hint" in context.content
    assert "UIA hint" not in str(brain.telemetry.mock_calls)
    assert not brain.executor.backend.posted


def test_deny_prevents_local_open(router):
    brain = brain_for(router, 'done "ok"\n')
    brain.gate.assess = AsyncMock(return_value=Verdict("deny", "no"))
    result = asyncio.run(brain.run(TASK))
    assert result.status == "stopped"
    assert not brain.provider.calls and not router.desktop.activations


def test_a_switch_discards_all_later_lines_including_future_chunks(router):
    brain = brain_for(router, f'open "{NAME}"\ntype "wrong app"\npress return\ndone "x"\n')
    brain.task = "比较 Chrome 和网易灵犀"
    assert asyncio.run(brain._turn(1))[0] == 1
    assert router.desktop.activations == [MAIL]
    assert not brain.executor.backend.posted and brain._done_summary is None


def test_taskbar_misclick_skips_queued_text_and_replans(router):
    router.desktop.front = MAIL
    router.desktop.owns_point.return_value = False
    brain = brain_for(router, ['click 311 780\ntype "wrong app"\ndone "x"\n', 'say "blocked"\n'])
    result = asyncio.run(brain.run(TASK))
    assert result.status == "asked" and not brain.executor.backend.posted
    assert "Outside the requested window" in brain.provider.calls[1]["messages"][-1].content


def test_no_blind_alt_tab_with_correct_foreground(router):
    router.desktop.front = MAIL
    brain = brain_for(router, ['press alt+tab\ntype "oops"\n', 'say "check"\n'])
    result = asyncio.run(brain.run(TASK))
    assert result.status == "asked" and not brain.executor.backend.posted


def test_no_controls_back_off_and_use_vision_without_reprobing_every_turn(router, monkeypatch):
    router.desktop.front = MAIL
    probe = Mock(return_value="")
    monkeypatch.setattr("freefall.act.windows_controls.control_hints", probe)
    brain = brain_for(router, ['note "seen"\n', 'say "ok"\n'])
    assert asyncio.run(brain.run(TASK)).status == "asked"
    assert len(brain.provider.calls) == 2 and probe.call_count == 1
    assert all(call["images"] == 1 for call in brain.provider.calls)


def test_start_search_must_wait_for_another_observation(router):
    brain = brain_for(router, 'press win\ntype "wrong app"\npress return\n')
    brain.task = "打开一个没有匹配窗口的程序"
    assert asyncio.run(brain._turn(1))[0] == 1
    assert [(e.kind, e.key) for e in brain.executor.backend.posted] == [("key_down", "cmd"), ("key_up", "cmd")]


def test_missing_post_switch_frame_fails_closed(router):
    brain = brain_for(router, 'type "bad"\n')
    brain.ring.wait_for = AsyncMock(return_value=None)
    brain.ring.wait_first = AsyncMock(return_value=brain.ring.newest())
    result = asyncio.run(brain.run(TASK))
    assert result.status == "stopped" and not brain.provider.calls and not brain.executor.backend.posted


@pytest.mark.parametrize("mode", ["dry_run", "app_client", "background", "guide", "private_drive"])
def test_other_modes_do_not_probe_the_desktop(router, mode):
    assert brain_for(router, "", **{mode: True}).windows_apps is None
    assert "Windows matches" not in system_prompt(platform="windows")


def test_profile_is_opt_in_and_not_logged(tmp_path):
    profile = tmp_path / "profile.toml"
    profile.write_text("windows_app_priority=true\n[windows_apps]\nMail='C:\\Apps\\Mail.exe'\n", encoding="utf8")
    cfg = load_config(profile)
    assert cfg.windows_app_priority and cfg.windows_apps == {"Mail": r"C:\Apps\Mail.exe"}
    assert "windows_apps" not in cfg.public_dict()
