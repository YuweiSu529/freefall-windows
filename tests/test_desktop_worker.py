"""Offline GUI/brain integration with recorded input and synthetic frames."""

import asyncio
import json
import os
import sys
from types import SimpleNamespace

import pytest

from brain_host import as_brain_host
from freefall import cli
from freefall.act.executor import Executor
from freefall.act.quartz import DryRunBackend
from freefall.brain import Brain, BrainConfig
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import Command
from freefall.decide.fake import FakeDecider
from freefall.desktop import worker
from freefall.desktop.worker_control import DesktopControl, _binding, risky_resume
from freefall.providers.fake import FakeProvider
from freefall.safety import SafetyGate
from freefall.types import DisplayGeometry, Frame
from freefall.usage import Request, ResourceReport, current_run
from test_auto_approve_live import desktop as desktop


def request(**options):
    return dict({"op": "start", "task": "读出余额", "owner_pid": os.getpid(), "mode": "live",
                 "root": ".", "ui_hidden": True}, **options)


@pytest.fixture(autouse=True)
def windows(monkeypatch):
    as_brain_host(monkeypatch, "windows")


async def session(script, *, intervene=None, maximum=10, tmax=5, delay=0, start=None, judge=None, setup=None):
    events = []
    control = DesktopControl(events.append, start or request())
    clock = SessionClock()
    ring = FrameRing()
    exe = Executor(DryRunBackend(), clock, live=True)
    decider = judge or FakeDecider({"risk": 0, "step_done": 0.97})
    planner = FakeProvider(script=script, first_token_s=delay)
    brain = Brain(
        clock=clock, ring=ring, executor=exe, provider=planner, decider=decider,
        gate=SafetyGate(decider, live=True, confirm=control.confirm, auto_approve=True, platform="windows"),
        printer=control.output,
        config=BrainConfig(platform="windows", max_turns=maximum, max_seconds=tmax, dry_run=False,
                           early_done_threshold=None, replan_check=False, app_response_timeout_s=0.002),
    )
    control.attach(brain)
    if setup:
        setup(control)

    async def capture():
        while True:
            jpeg = getattr(control, "test_jpeg", b"fixture")
            ring.push(Frame(jpeg, 800, 600, clock.now(), display=DisplayGeometry(1, 0, 0, 1600, 1200, 1)))
            await asyncio.sleep(0.012)

    feed = asyncio.create_task(capture())
    try:
        async with asyncio.timeout(5):
            run = asyncio.create_task(brain.run((start or request())["task"]))
            try:
                if intervene:
                    await intervene(control, events)
                result = control.result = await run
                await worker._finish(control, True)
            finally:
                run.cancel()
                await asyncio.gather(run, return_exceptions=True)
    finally:
        feed.cancel()
        await asyncio.gather(feed, return_exceptions=True)
        brain.tasks.close()
    return SimpleNamespace(result=result, events=events, planner=planner, control=control, posted=exe.backend.posted)


async def wait_for_state(events, state):
    while not any(e.get("state") == state for e in events):
        await asyncio.sleep(0.005)


def test_worker_never_sends_raw_typed_payload_or_unverified_progress():
    output = asyncio.run(session(['note "intent 打开菜单"\nclick 60 120\ntype "test@private.invalid"\n', 'done "已完成"\n']))
    assert output.result.status == "done" and output.events[-1]["verified"]
    assert any(e.get("text") == "打开菜单" and e["state"] == "running" for e in output.events)
    assert "test@private.invalid" not in json.dumps(output.events)
    assert any(e["type"] == "target" and (e["x"], e["y"]) == (121, 241) for e in output.events)
    assert len([e for e in output.events if e["type"] == "step"]) == 2


def test_desktop_answer_is_not_lost_behind_a_short_done_line():
    output = asyncio.run(session(['answer "剩余 8 小时"\ndone "查询完成"\n']))
    assert output.events[-1]["verified"] and "剩余 8 小时" in output.events[-1]["answer"]
    assert any("剩余 8 小时" in check["text"] for check in output.control.brain.decider.calls)


def test_local_decider_does_not_prove_a_visual_result():
    judge = FakeDecider({"step_done": .5})
    judge.name = "local"
    output = asyncio.run(session(['done "开好了"\n'], judge=judge))
    assert not output.events[-1]["verified"] and output.events[-1]["status"] == "unverified"


def test_held_input_is_released_and_old_commands_discarded_on_takeover():
    async def intervene(ctrl, events):
        await wait_for_state(events, "waiting")
        ctrl.pause("takeover")
        await asyncio.sleep(0.22)
        assert ctrl.paused and not ctrl.brain.executor.held.keys
        assert len(ctrl.brain.provider.calls) == 1
        ctrl.receive({"op": "resume"})

    output = asyncio.run(session(
        ['hold shift\nwait 9500\nclick 80 40\ntype "bad"\n', 'done "新画面"\n'],
        tmax=0.16, intervene=intervene,
    ))
    assert output.result.status == "done"
    assert [e.kind for e in output.posted] == ["key_down", "key_up"]
    assert any(e.get("reason") == "takeover" for e in output.events)
    assert output.control.paused_s > 0.20
    assert len(output.planner.calls) == 2
    assert "Resuming after a pause" in output.planner.calls[1]["messages"][-1].content


@pytest.mark.parametrize("replace", [False, True])
def test_supplied_answer_and_change_of_goal_are_part_of_the_next_plan(replace):
    async def respond(ctrl, events):
        await wait_for_state(events, "asked")
        await asyncio.sleep(0.04)
        assert len(ctrl.brain.provider.calls) == 1
        ctrl.receive({"op": "steer", "text": "看年假", "replace": replace})

    out = asyncio.run(session(['say "请选择账号"\n', 'done "剩余 8 天"\n'], intervene=respond))
    new_context = out.planner.calls[1]["messages"][-1].content
    assert "看年假" in new_context
    assert ("读出余额" in new_context) != replace
    assert out.result.status == "done"
    assert not out.posted


def test_stop_after_pause_never_restarts_input():
    async def stop(ctrl, events):
        await wait_for_state(events, "waiting")
        ctrl.receive({"op": "pause"})
        await asyncio.sleep(0.04)
        ctrl.receive({"op": "stop"})
        ctrl.receive({"op": "resume"})

    out = asyncio.run(session(['wait 9500\npress return\n', 'click 75 30\n'], intervene=stop))
    assert out.result.status == "stopped" and not out.posted
    assert out.events[-1]["status"] == "stopped"


def test_resume_does_not_silently_reapprove_a_repeated_critical_action():
    async def respond(ctrl, events):
        while not any(e["type"] == "confirm" for e in events):
            await asyncio.sleep(0.005)
        assert not ctrl.brain.executor.backend.posted
        ctrl.receive({"op": "confirm", "request_id": -1, "accept": True})
        assert not ctrl.pending_confirm.done()
        ctrl.receive({"op": "confirm", "request_id": ctrl.confirm_serial, "accept": False})

    out = asyncio.run(session(
        ['click 80 20\npress return\n'], start=request(resume="已到达列表"),
        intervene=respond, judge=FakeDecider({"risk": 4}),
    ))
    assert out.result.status == "stopped" and not out.posted
    assert risky_resume("检查发件箱", "已经发送")


def test_pause_prevents_an_inflight_risk_approval_and_blocks_queued_input():
    async def steer(ctrl, events):
        await wait_for_state(events, "running")
        ctrl.receive({"op": "steer", "text": "只读取信息", "replace": True})

    out = asyncio.run(session(
        ['click 32 32\ntype "should not arrive"\n', 'done "ok"\n'],
        intervene=steer, judge=FakeDecider({"risk": 0, "step_done": 0.95}, delay_s=0.25),
    ))
    assert not out.posted and out.result.status == "done"
    assert not [e for e in out.events if e["type"] == "step"]


def test_gui_focus_and_pointer_targets_are_never_injected():
    async def check():
        ctrl = DesktopControl(lambda event: None, request())
        ctrl.on_gui = lambda x=None, y=None: (x, y) == (3, 5)
        frame = Frame(b"", 640, 480, 0, display=DisplayGeometry(1, 0, 0, 1280, 960, 1))
        assert ctrl.targets_owner(Command("click", {"x": 1, "y": 2}, ""), frame)
        assert not ctrl.targets_owner(Command("click", {"x": 10, "y": 20}, ""), frame)
        ctrl.on_gui = lambda *_: True
        assert ctrl.targets_owner(Command("type", {"text": "private"}, ""), frame)
        assert not ctrl.targets_owner(Command("release", {"key": "shift"}, ""), frame)

    asyncio.run(check())


def test_raw_telemetry_and_private_database_are_disabled_for_gui_tasks(desktop, monkeypatch, tmp_path):
    monkeypatch.setattr(DesktopControl, "monitor", lambda *_: None)
    desktop.planner.scripts = ['note "intent 读取页面"\ndone "模拟完成"\n']
    desktop.judge.answers["step_done"] = 0.97
    args = SimpleNamespace(live=True, no_tap=False, quiet=True, text="模拟任务", voice=False, voice_file=None,
                           capture_backend="auto")

    async def run():
        events = []
        ctrl = DesktopControl(events.append, request())
        assert await cli._run_async(args, desktop.cfg, desktop=ctrl) == 0
        assert ctrl.result.status == "done"
        assert not list(tmp_path.rglob("*.jsonl")) and not list(tmp_path.rglob("*.sqlite"))

    asyncio.run(run())


def test_parent_eof_is_a_stop_signal(monkeypatch):
    async def run():
        ctrl = DesktopControl(lambda event: None, request())
        worker._listen(ctrl, iter(()))
        assert ctrl.brake.is_set()
        await asyncio.sleep(0)
        assert ctrl.stopped

    asyncio.run(run())


def test_registered_shortcut_parsing():
    assert _binding("Ctrl+Alt+Space") == (3, 0x20)
    assert _binding("Ctrl+Alt+P") == (3, 80)
    assert _binding("Win+Shift+F10") == (12, 0x79)
    assert _binding("Esc") is None


def test_metrics_only_expose_aggregates_and_obey_disabled_setting():
    token = current_run.set(None)
    try:
        assert worker._metrics() == {}
        report = ResourceReport(capture={"grabs": 18, "kept": 9, "text": "private"})
        report.requests.extend([
            Request("qwen/a", "planner", images=2, input_tokens=100, output_tokens=2, cost=0.04, currency="USD"),
            Request("qwen/a", "planner", images=1, input_tokens=20, output_tokens=3, cost=0.01, currency="USD"),
            Request("qwen/b", "decider", decision="step_done", images=1),
        ])
        current_run.set(report)
        metrics = worker._metrics()
        assert metrics["capture"] == {"grabs": 18, "kept": 9, "errors": 0}
        assert metrics["images_sent"] == 4 and metrics["process_cpu_s"] >= 0
        assert metrics["by_model"] == [
            dict(model="qwen/a", role="planner", requests=2, tokens=125, cost="0.05 USD"),
            dict(model="qwen/b", role="decider", requests=1, tokens=0, cost=""),
        ]
        assert "private" not in json.dumps(metrics) and "step_done" not in json.dumps(metrics)
    finally:
        current_run.reset(token)


def test_hidden_window_guard_requires_explicit_resume_and_sends_no_new_requests():
    async def intervene(ctrl, events):
        await wait_for_state(events, "waiting")
        ctrl.receive({"op": "ui_hidden", "value": False})
        ctrl.brain.extra_images.append(Frame(b"old-zoom", 20, 10, 0))
        await asyncio.sleep(.08)
        assert ctrl.paused and len(ctrl.brain.provider.calls) == 1
        ctrl.receive({"op": "resume"})
        await asyncio.sleep(.08)
        assert ctrl.paused and len(ctrl.brain.provider.calls) == 1
        ctrl.receive({"op": "ui_hidden", "value": True})

    out = asyncio.run(session(['wait 9500\ntype "stale"\n', 'done "ok"\n'], intervene=intervene))
    assert out.result.status == "done" and not out.posted
    assert out.planner.calls[1]["images"] == 1 and not out.control.brain.extra_images


def test_gui_mouse_and_bound_shortcuts_are_filtered_but_outside_input_stops_immediately(monkeypatch):
    monkeypatch.setitem(sys.modules, "win32api", SimpleNamespace(GetAsyncKeyState=lambda k: 32768 if k in (17, 18) else 0))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(
        GetForegroundWindow=lambda: 99, WindowFromPoint=lambda point: point[0],
    ))
    monkeypatch.setitem(sys.modules, "win32process", SimpleNamespace(
        GetWindowThreadProcessId=lambda hwnd: (1, os.getpid() if hwnd == 1 else 0),
    ))

    async def check():
        events = []
        ctrl = DesktopControl(events.append, request())
        monitor = SimpleNamespace()
        ctrl.monitor(monitor)
        assert monitor.ignore_ui_input(None, (1, 100))
        assert not monitor.ignore_ui_input(None, (2, 100))
        assert monitor.ignore_ui_input(17, None) and monitor.ignore_ui_input(ord("P"), None)
        assert not monitor.ignore_ui_input(ord("B"), None)
        empty = DesktopControl(events.append, request(hotkeys=[]))
        empty_monitor = SimpleNamespace()
        empty.monitor(empty_monitor)
        assert not empty_monitor.ignore_ui_input(ord("P"), None)
        monitor.on_user_input("mouse_move")
        assert ctrl.blocked()
        await asyncio.sleep(0)
        assert events[-1]["reason"] == "takeover" and ctrl.paused
        monitor.on_kill()
        await asyncio.sleep(0)
        assert ctrl.stopped

    asyncio.run(check())


def test_move_and_drag_notify_the_bar_before_posting_both_physical_endpoints():
    output = asyncio.run(session(["move 30 40\ndrag 10 20 50 70\n", 'done "ok"\n']))
    assert [(ev["x"], ev["y"]) for ev in output.events if ev.get("action") == "avoid"] == [
        (61, 81), (21, 41), (101, 141)
    ]


def test_no_owner_collision_never_waits():
    def install(ctrl):
        ctrl.wait_clear = lambda *_: pytest.fail("unexpected owner collision")

    output = asyncio.run(session(["click 50 80\n", 'done "ok"\n'], setup=install))
    assert any(e.kind == "mouse_down" for e in output.posted)


@pytest.mark.parametrize("case", ["clear", "still_covered", "takeover", "screen_changed"])
def test_avoidance_requires_current_target_and_live_user_permission(case):
    def install(ctrl):
        covered = True
        pending = False

        def after():
            nonlocal covered
            if case == "takeover":
                ctrl.pause("takeover")
            if case == "screen_changed":
                ctrl.test_jpeg = b"changed"
                ctrl.brain.ring.push(Frame(b"changed", 800, 600, ctrl.brain.clock.now()))
            covered = case == "still_covered"

        def own(x=None, y=None):
            nonlocal pending
            if x is None:
                return False
            if not pending:
                pending = True
                ctrl.loop.call_soon(after)
            return covered

        ctrl.on_gui = own

    async def intervene(ctrl, events):
        if case in ("still_covered", "takeover"):
            await wait_for_state(events, "paused")
            ctrl.receive({"op": "stop"})

    out = asyncio.run(session(["click 40 70\n", 'done "ok"\n'], setup=install, intervene=intervene))
    assert any(ev.kind == "mouse_down" for ev in out.posted) == (case == "clear")


def test_no_unverified_done_and_no_evidence_when_a_task_is_sensitive(monkeypatch):
    def forbidden(*_):
        pytest.fail("must not save sensitive evidence")

    monkeypatch.setattr("freefall.desktop.evidence.save_evidence", forbidden)

    async def check():
        events = []
        ctrl = DesktopControl(events.append, request(task="检查验证码", evidence=True))
        ctrl.brain = SimpleNamespace(task="检查验证码", cfg=SimpleNamespace(done_threshold=0.5))
        ctrl.verified_frame = Frame(b"", 120, 80, 0)
        ctrl.result = SimpleNamespace(status="done", summary="验证码是 ABCDEF", verified_p=0.96,
                                      error="", turns=1, commands=1)
        await worker._finish(ctrl, False)
        assert events[-1]["answer"] == "敏感内容已隐藏" and not events[-1]["evidence"]
        ctrl.finished = False
        ctrl.result.verified_p = None
        await worker._finish(ctrl, False)
        assert events[-1]["status"] == "unverified" and not events[-1]["verified"]
        ctrl.finished = False
        ctrl.result.summary = "剩余 3 小时"
        ctrl.result.verified_p = 0.98
        ctrl.sensitive = False
        ctrl.sensitive_screen = True
        await worker._finish(ctrl, False)
        assert events[-1]["verified"] and not events[-1]["evidence"]

    asyncio.run(check())
