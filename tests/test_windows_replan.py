"""Exercise real stream/dispatch ordering with simulated capture, input and model replies."""

import asyncio
from unittest.mock import Mock

import pytest

from brain_host import as_brain_host
from freefall.act.executor import Executor
from freefall.act.quartz import DryRunBackend
from freefall.brain import Brain, BrainConfig
from freefall.brain.replan import wait_for_quiet
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.decide.fake import FakeDecider
from freefall.providers.fake import FakeProvider
from freefall.safety import SafetyGate
from freefall.types import DisplayGeometry, Frame

DISPLAY = DisplayGeometry(1, 0, 0, 1280, 800, 1)


def push(brain, jpeg=b"new", **kwargs):
    frame = Frame(jpeg, 1280, 800, brain.clock.now(), display=DISPLAY, **kwargs)
    return brain.ring.push(frame)


@pytest.fixture
def brain(monkeypatch):
    as_brain_host(monkeypatch, "windows")
    clock = SessionClock()
    decider = FakeDecider({"risk": 0, "needs_replan": 0.95})
    obj = Brain(
        provider=FakeProvider(script=['click 311 780\ntype "stale"\npress return\ndone "bad"\n', 'say "retry"\n']),
        decider=decider,
        ring=FrameRing(),
        executor=Executor(DryRunBackend(), clock, live=True),
        gate=SafetyGate(decider, live=True, platform="windows", auto_approve=True),
        clock=clock,
        telemetry=Mock(),
        printer=Mock(),
        config=BrainConfig(
            max_turns=8,
            platform="windows",
            dry_run=False,
            early_done_threshold=None,
            verify_done=False,
            replan_before_input=True,
            app_response_timeout_s=0.001,
        ),
    )
    push(obj, b"planner")
    return obj


def log(brain, event):
    return [c.kwargs for c in brain.telemetry.event.call_args_list if c.args[0] == event]


def change_while_planning(brain, predicate=lambda turn: turn == 1):
    stream = brain.provider.stream

    async def changed(*args, **kwargs):
        turn = len(brain.provider.calls) + 1
        if predicate(turn):
            push(brain, f"view{turn}".encode())
        async for chunk in stream(*args, **kwargs):
            yield chunk

    brain.provider.stream = changed


def test_pending_action_not_old_commands_and_no_cancellation_before_first_complete_line(brain):
    original = brain.decider.decide
    seen = []

    async def record(questions, **kwargs):
        if questions[0].name == "needs_replan":
            seen.append((questions[0].instructions, kwargs["text"], [f.jpeg for f in kwargs["images"]]))
        return await original(questions, **kwargs)

    brain.decider.decide = record
    brain.user_idle = Mock(return_value=10)
    brain.provider.first_token_s = 0.15  # exceeds the old background poll interval
    brain.cfg.coordinate_space = brain.space = "norm1000"
    brain.provider.scripts[0] = 'click 243 976 left\ntype "stale"\npress return\ndone "bad"\n'
    change_while_planning(brain)
    result = asyncio.run(brain.run("visit the portal"))
    assert result.status == "asked" and not brain.executor.backend.posted
    assert len(seen) == 1
    question, text, images = seen[0]
    assert images == [b"planner", b"view1"] and "Image 1" in question and "Image 2" in question
    assert "click 311 780" in text and "stale" not in text
    assert log(brain, "interrupt") == [dict(reason="needs_replan", source="replan")]
    assert result.timings[0].extra["skipped"] == "interrupted"
    assert brain.takeovers == 0 and brain.user_idle.call_count == 0
    context = brain.provider.calls[1]["messages"][-1].content
    assert "Automatic screen check" in context and "user interrupted" not in context
    assert "no valid command" not in context


def test_unrelated_change_does_not_cancel_an_action_or_expose_typed_text_to_review(brain):
    brain.decider.answers["needs_replan"] = 0.05
    brain.provider.scripts[0] = 'type "sample-private-input"\n'
    change_while_planning(brain)
    result = asyncio.run(brain.run("fill in the selected field"))
    assert result.status == "asked"
    assert any(ev.text == "sample-private-input" for ev in brain.executor.backend.posted)
    check, = [c for c in brain.decider.calls if "needs_replan" in c["questions"]]
    assert check["images"] == 2 and "type" in check["text"] and "sample-private-input" not in check["text"]
    assert not log(brain, "interrupt")
    assert log(brain, "replan_check")[0]["reason"] == "valid_target"


@pytest.mark.parametrize("changed, image", [(True, b"planner"), (False, b"heartbeat")])
def test_identical_pixels_or_heartbeat_alone_do_not_upload_a_pair(brain, changed, image):
    brain.provider.scripts[0] = "click 311 780\n"
    assess = brain.gate.assess

    async def while_checking(*args, **kwargs):
        push(brain, image, changed=changed)
        return await assess(*args, **kwargs)

    brain.gate.assess = while_checking
    asyncio.run(brain.run("open the menu"))
    assert not log(brain, "replan_check") and brain.executor.backend.posted


def test_change_during_risk_assessment_followed_by_heartbeat_is_still_checked(brain):
    assess = brain.gate.assess
    brain.provider.scripts[0] = "click 311 780\n"

    async def during_risk(cmd, *args, **kwargs):
        if cmd.verb == "click":
            await asyncio.sleep(0.02)
            push(brain, b"dialog")
            push(brain, b"dialog", changed=False)
        return await assess(cmd, *args, **kwargs)

    brain.gate.assess = during_risk
    asyncio.run(brain.run("visit the portal"))
    assert not brain.executor.backend.posted and log(brain, "replan_check")[0]["after_seq"] == 3


def test_late_change_during_visual_judgment_invalidates_the_earlier_approval(brain):
    change_while_planning(brain)
    judge = brain.decider.decide
    checked = []

    async def change_again(questions, **kwargs):
        if questions[0].name == "needs_replan":
            checked.append([f.jpeg for f in kwargs["images"]])
            if len(checked) == 1:
                push(brain, b"new dialog")
            brain.decider.answers["needs_replan"] = 0.05 if len(checked) == 1 else 0.95
        return await judge(questions, **kwargs)

    brain.decider.decide = change_again
    asyncio.run(brain.run("click the menu"))
    assert checked == [[b"planner", b"view1"], [b"planner", b"new dialog"]]
    assert not brain.executor.backend.posted


def test_user_can_take_over_during_a_slow_decision_without_waiting_for_it(brain):
    change_while_planning(brain)
    judge = brain.decider.decide
    cancelled = []

    async def slow(questions, **kwargs):
        if questions[0].name == "needs_replan":
            brain.interrupt("user mouse_move")
            try:
                await asyncio.sleep(30)
            finally:
                cancelled.append(True)
        return await judge(questions, **kwargs)

    async def run():
        async with asyncio.timeout(2):
            return await brain.run("open a window")

    brain.decider.decide = slow
    result = asyncio.run(run())
    assert result.status == "asked" and cancelled and not brain.executor.backend.posted
    assert not log(brain, "replan_recovery")
    assert log(brain, "interrupt") == [dict(reason="user mouse_move", source="user")]


def test_change_during_confirmation_is_checked_before_posting(brain):
    brain.provider.scripts[0] = "click 311 780\n"
    brain.gate.auto_approve = False
    brain.decider.answers["risk"] = 4

    async def confirm(cmd, verdict):
        push(brain, b"modal dialog")
        return True

    brain.gate.confirm = confirm
    result = asyncio.run(brain.run("click the menu"))
    assert result.status == "asked" and not brain.executor.backend.posted
    assert log(brain, "replan_check")[0]["reason"] == "invalid_target"


def test_32_repaints_while_planning_are_coalesced_into_a_single_comparison(brain):
    brain.provider.scripts[0] = "click 311 780\n"
    brain.decider.answers["needs_replan"] = 0.01
    original = brain.provider.stream

    async def repaint(*args, **kwargs):
        if not brain.provider.calls:
            for index in range(32):
                push(brain, f"animation{index}".encode())
                await asyncio.sleep(0.005)
                assert not brain.decider.calls
        async for chunk in original(*args, **kwargs):
            yield chunk

    brain.provider.stream = repaint
    result = asyncio.run(brain.run("open the menu"))
    assert result.status == "asked"
    check, = log(brain, "replan_check")
    assert (check["before_seq"], check["after_seq"], check["reason"]) == (1, 33, "valid_target")
    assert sum(e.kind == "mouse_down" for e in brain.executor.backend.posted) == 1


@pytest.mark.parametrize("problem", ["windows_changed", "display_changed", "no_verdict"])
def test_lost_context_or_failed_judge_cannot_authorize_input(brain, problem):
    brain.provider.scripts[0] = "click 311 780\n"
    assess = brain.gate.assess

    async def change_context(cmd, *args, **kwargs):
        verdict = await assess(cmd, *args, **kwargs)
        if cmd.verb == "click":
            frame = push(brain)
            if problem == "windows_changed":
                frame.meta.update(windows=2, changed_rect=[])
            if problem == "display_changed":
                frame.width = 1024
        return verdict

    if problem == "no_verdict":
        brain.decider.answers["needs_replan"] = "malformed"
    brain.gate.assess = change_context
    result = asyncio.run(brain.run("click the menu"))
    assert result.status == "asked" and not brain.executor.backend.posted
    assert log(brain, "replan_check")[0]["reason"] == problem


def test_repeated_invalidations_pause_then_stop_without_disabling_the_guard(brain):
    brain.provider.scripts = ["click 311 780\npress return\n"] * 32
    brain.cfg.max_turns = None
    brain.cfg.max_seconds = 4
    change_while_planning(brain, lambda _: True)
    result = asyncio.run(brain.run("visit the portal"))
    assert result.status == "stuck" and result.turns == 3 and "自动重规划" in result.error
    assert [x["streak"] for x in log(brain, "replan_recovery")] == [1, 2, 3]
    assert log(brain, "replan_settle") == [{"quiet": True}]
    assert "one different" in brain.provider.calls[2]["messages"][-1].content
    assert not brain.executor.backend.posted


def test_a_new_action_resets_the_streak_and_waits_do_not(brain):
    brain.provider.scripts = ["wait 1\nclick 311 780\n"] * 5 + ['say "ok"\n']
    change_while_planning(brain, lambda n: n in (1, 2, 4, 5))
    result = asyncio.run(brain.run("open the menu"))
    assert result.status == "asked" and [x["streak"] for x in log(brain, "replan_recovery")] == [1, 2, 1, 2]
    assert sum(e.kind == "mouse_down" for e in brain.executor.backend.posted) == 1


@pytest.mark.parametrize("reasons", [("needs_replan", "user key_down"), ("user mouse_move", "needs_replan")])
def test_user_takeover_wins_both_races_and_still_waits_for_idle(brain, reasons):
    brain.user_idle = Mock(return_value=10)
    brain.provider.scripts = ['say "ok"\n']
    for reason in reasons:
        brain.interrupt(reason)
    result = asyncio.run(brain.run("check the page"))
    assert result.status == "asked" and brain.takeovers == brain.user_idle.call_count == 1
    assert "The user interrupted" in brain.provider.calls[0]["messages"][-1].content
    assert not log(brain, "replan_recovery")


def test_system_rejection_is_not_user_input(brain):
    brain.user_idle = Mock(return_value=10)
    brain.provider.scripts = ['say "ok"\n']
    brain.interrupt("command rejected")
    asyncio.run(brain.run("read it"))
    assert not brain.takeovers and not brain.user_idle.called
    assert "system interrupted" in brain.provider.calls[0]["messages"][-1].content


def test_interrupt_before_first_token_has_no_invalid_reply_feedback(brain):
    stream = brain.provider.stream

    async def takeover(*args, **kwargs):
        if not brain.provider.calls:
            brain.interrupt("user mouse_down")
        async for chunk in stream(*args, **kwargs):
            yield chunk

    brain.provider.stream = takeover
    result = asyncio.run(brain.run("press a button"))
    assert result.status == "asked" and not brain.executor.backend.posted
    feedback = brain.provider.calls[1]["messages"][-1].content
    assert "The user interrupted" in feedback and "no valid command" not in feedback


def test_wait_for_quiet_is_bounded_and_interruptible():
    updates = iter(range(100))
    assert not asyncio.run(wait_for_quiet(lambda: next(updates), lambda: False, timeout_s=0.03))
    assert not asyncio.run(wait_for_quiet(lambda: 1, lambda: True))
