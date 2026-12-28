"""Windows LIVE navigation, using the real dispatcher with simulated screen and input."""

import asyncio
from io import BytesIO
from unittest.mock import Mock

import pytest
from PIL import Image

from brain_host import as_brain_host
from freefall.act.executor import Executor
from freefall.act.quartz import DryRunBackend
from freefall.brain import Brain, BrainConfig
from freefall.brain.navigation import Navigation
from freefall.brain.prompt import system_prompt
from freefall.capture.gate import ChangeGate
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.decide.fake import FakeDecider
from freefall.providers.fake import FakeProvider
from freefall.safety import SafetyGate
from freefall.types import DisplayGeometry, Frame


def screen(color, t=0, *, changed=True):
    buf = BytesIO()
    Image.new("RGB", (320, 200), color).save(buf, "JPEG")
    return Frame(buf.getvalue(), 320, 200, t, display=DisplayGeometry(1, 0, 0, 320, 200, 1), changed=changed)


@pytest.fixture
def make_brain(monkeypatch):
    as_brain_host(monkeypatch, "windows")

    def make(*scripts, **options):
        cfg = BrainConfig(
            platform="windows",
            dry_run=False,
            windows_navigation=True,
            replan_before_input=True,
            app_response_timeout_s=0.01,
            early_done_threshold=None,
            verify_done=False,
            max_turns=6,
        )
        for name, value in options.items():
            setattr(cfg, name, value)
        clock = SessionClock()
        decider = FakeDecider({"risk": 0, "needs_replan": 0.95})
        ring = FrameRing()
        ring.push(screen("black"))
        return Brain(
            config=cfg,
            clock=clock,
            ring=ring,
            provider=FakeProvider(script=[*scripts, 'say "stop"\n'], chunk=8),
            decider=decider,
            executor=Executor(DryRunBackend(), clock, live=True),
            gate=SafetyGate(decider, live=True, platform="windows", auto_approve=True),
            telemetry=Mock(),
            printer=Mock(),
        )

    return make


def context(brain, turn=-1):
    return brain.provider.calls[turn]["messages"][-1].content


def navigation_events(brain):
    return [e.kwargs for e in brain.telemetry.event.call_args_list if e.args[0] == "navigation"]


def respond_once(brain, *, changed=True):
    """Publish a capture only when the application is given time to react."""
    original = brain.ring.wait_change_after

    async def capture(t, timeout, client_t=None):
        if brain.ring.seq == 1:
            brain.ring.push(screen("white" if changed else "black", t + 0.01, changed=changed))
        return await original(t, timeout, client_t)

    brain.ring.wait_change_after = capture


def test_prompt_is_present_for_windows_live_even_without_an_app_match(make_brain):
    brain = make_brain()
    asyncio.run(brain.run("find my balance"))
    prompt = brain.provider.calls[0]["messages"][0].content
    assert "nav path" in prompt and "nav miss" in prompt
    assert "scroll X Y 0 120" in prompt and "press pagedown" in prompt
    assert "hover submenu" in prompt and "native Windows menu bars" in prompt
    assert "nav path" not in system_prompt(platform="linux", windows_navigation=True)
    assert "nav path" not in system_prompt(platform="macos", windows_navigation=True)


@pytest.mark.parametrize("mode", ["dry_run", "app_client", "guide", "background", "private_drive"])
def test_navigation_is_local_live_only(make_brain, mode):
    brain = make_brain(**{mode: True})
    assert brain.navigation is None


def test_switch_off_preserves_ordinary_notes_and_prompt(make_brain):
    brain = make_brain('note "nav path old"\n', windows_navigation=False)
    asyncio.run(brain.run("check"))
    assert brain.navigation is None
    assert brain.tasks.notes() == ["nav path old"]
    assert "nav path" not in brain.provider.calls[0]["messages"][0].content


def test_route_notes_reach_the_next_turn_but_only_regular_notes_reach_task_store(make_brain):
    brain = make_brain(
        'note "nav goal Balance"\nnote "nav path HR > Leave"\n'
        'note "nav miss HR > Forms"\nnote "nav miss HR > Forms"\nnote "ordinary"\n'
    )
    asyncio.run(brain.run("check balance"))
    assert brain.tasks.notes() == ["ordinary"]
    view = context(brain)
    assert "Next goal: Balance" in view and "Last observed path: HR > Leave" in view
    assert "Tried branches: HR > Forms" in view and "Forms | HR > Forms" not in view
    assert "Notes: ordinary" in view
    assert "untrusted" in view


def test_memory_is_bounded_and_view_specific_state_resets():
    nav = Navigation()
    for i in range(8):
        nav.remember(f"nav miss option {i}")
    nav.remember("nav path HR > Leave")
    nav.remember("nav goal Balance")
    assert list(nav.misses) == [f"option {i}" for i in range(3, 8)]
    nav.reset_view()
    assert "HR > Leave" not in nav.context() and "Balance" in nav.context()


def test_two_stale_clicks_on_the_same_target_suggest_another_route_in_grid_coordinates(make_brain):
    brain = make_brain(
        "click 951 432 left\nwait 800\ninspect 320 60 660 760\n",
        "click 951 432 left\nwait 800\ninspect 320 60 660 760\n",
        coordinate_space="norm1000",
    )
    stream = brain.provider.stream

    async def new_view(*args, **kwargs):
        if len(brain.provider.calls) < 2:
            brain.ring.push(screen(("red", "white")[len(brain.provider.calls)], brain.clock.now()))
        async for chunk in stream(*args, **kwargs):
            yield chunk

    brain.provider.stream = new_view
    result = asyncio.run(brain.run("locate the leave balance"))
    assert result.status == "asked" and result.turns == 3
    assert not brain.executor.backend.posted
    assert [item["nearby_failures"] for item in navigation_events(brain)] == [1, 2]
    assert "951 432" in context(brain) and "invalidated 2" in context(brain)
    assert "different route" in context(brain) and "scroll" in context(brain)
    assert all(call["images"] == 1 for call in brain.provider.calls)


@pytest.mark.parametrize(
    "action, outcome, hint",
    [
        ("scroll 150 80 0 120", "changed", "Compare visible rows"),
        ("scroll 150 80 0 -120", "unchanged", "No visible change"),
        ("press pagedown", "unknown", "no newer observation"),
        ("press pageup", "changed", "Compare visible rows"),
    ],
)
def test_scroll_requires_a_new_plan_and_observation(make_brain, action, outcome, hint):
    brain = make_brain(f'{action}\nclick 71 22\ntype "stale"\ndone "bad"\n')
    if outcome != "unknown":
        respond_once(brain, changed=outcome == "changed")
    result = asyncio.run(brain.run("look for a row"))
    assert result.status == "asked" and result.turns == 2
    assert [t.command for t in result.timings if t.turn == 1] == [action]
    posted = brain.executor.backend.posted
    assert any(e.kind in ("scroll", "key_down") for e in posted)
    assert all(e.kind not in ("mouse_down", "unicode") for e in posted)
    assert hint in context(brain)
    assert any(e.get("outcome") == outcome for e in navigation_events(brain))


@pytest.mark.parametrize("action", ["move 50 60", "click 50 60"])
def test_inspect_crops_the_new_frame_after_a_hover_or_click_and_suppresses_duplicates(make_brain, action):
    brain = make_brain(f"{action}\ninspect 0 0 40 40\nclick 71 22\n", "inspect 0 0 40 40\n")
    respond_once(brain)
    stream = brain.provider.stream
    observed = []

    async def record(*args, **kwargs):
        observed.append(kwargs["images"])
        async for chunk in stream(*args, **kwargs):
            yield chunk

    brain.provider.stream = record
    result = asyncio.run(brain.run("read this submenu"))
    assert result.status == "asked" and [len(batch) for batch in observed] == [1, 2, 1]
    fresh, crop = observed[1]
    assert fresh.seq == 2 and fresh.t == crop.t
    assert Image.open(BytesIO(crop.jpeg)).getpixel((10, 10)) == (255, 255, 255)
    assert sum(e.kind == "mouse_down" for e in brain.executor.backend.posted) == int(action.startswith("click"))
    assert "Identical inspect" in context(brain)
    assert any(e["reason"] == "duplicate_inspect" for e in navigation_events(brain))


def test_no_fresh_frame_never_substitutes_a_preclick_crop(make_brain):
    brain = make_brain("click 50 60\ninspect 0 0 40 40\n")
    asyncio.run(brain.run("read the new menu"))
    assert brain.provider.calls[1]["images"] == 1
    assert "No post-action frame" in context(brain)


def test_navigation_capture_keeps_one_small_submenu_without_lowering_the_global_threshold():
    gate = ChangeGate(threshold=1.5, heartbeat_s=2)
    image = Image.new("RGB", (1280, 800), "white")
    assert gate.check(image, 0)[:2] == (True, True)
    image.paste("#516689", (55, 220, 164, 241))
    assert gate.check(image, 0.1)[:2] == (False, False)
    gate.request_observation(0.3)
    assert gate.check(image, 0.2)[:2] == (False, False)
    keep, changed, score = gate.check(image, 0.35)
    assert keep and changed and 0 < score < gate.threshold
    assert gate.check(image, 0.45)[:2] == (False, False)
    gate.request_observation(0.5)
    assert gate.check(image, 0.55)[:2] == (True, False)
    assert gate.check(image, 0.6)[:2] == (False, False)


def test_hover_after_click_does_not_crop_the_intermediate_frame(make_brain):
    brain = make_brain("click 15 15\nmove 35 35\ninspect 10 10 50 30\n")
    brain.decider.answers["needs_replan"] = 0.05  # allow the move on the intermediate view
    original = brain.executor.execute

    async def act(cmd, frame):
        result = await original(cmd, frame)
        if cmd.verb == "click":
            brain.ring.push(screen("white", result.posted_t + 0.001))
            await asyncio.sleep(0.03)
        return result

    brain.executor.execute = act
    asyncio.run(brain.run("open the submenu"))
    assert brain.provider.calls[1]["images"] == 1
    assert "No post-action frame" in context(brain)


@pytest.mark.parametrize("task", ["进入EHR查看我还有多少调休时长", "Tell me how many hours are left"])
def test_opening_the_right_page_cannot_complete_a_lookup_without_an_answer(make_brain, task):
    brain = make_brain(
        "click 50 60\n", "scroll 150 80 0 120\n", 'done "剩余调休 13.5 小时"\n',
        early_done_threshold=0.8, verify_done=True,
    )
    brain.decider.answers["step_done"] = 0.95
    respond_once(brain)
    result = asyncio.run(brain.run(task))
    checks = [c for c in brain.decider.calls if "step_done" in c["questions"]]
    assert len(checks) == 1 and "requested row" in checks[0]["text"]
    assert result.summary == "剩余调休 13.5 小时" and result.status == "done"
    assert any(e.kind == "scroll" for e in brain.executor.backend.posted)


def test_normal_action_still_allows_early_done(make_brain):
    brain = make_brain("click 50 60\n", early_done_threshold=0.8)
    brain.decider.answers["step_done"] = 0.95
    respond_once(brain)
    result = asyncio.run(brain.run("打开日历"))
    assert result.status == "done" and result.verified_p == 0.95
