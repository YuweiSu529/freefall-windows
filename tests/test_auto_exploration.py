"""Exercise local Windows navigation using simulated windows, OCR, input and planner replies."""

import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw

from brain_host import as_brain_host
from freefall import cli
from freefall.act.executor import Executor
from freefall.act.quartz import DryRunBackend
from freefall.act.windows_native import Window
from freefall.brain import Brain, BrainConfig
from freefall.brain.exploration import Explorer
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import parse_line
from freefall.decide.fake import FakeDecider
from freefall.providers.fake import FakeProvider
from freefall.safety import SafetyGate
from freefall.safety.gate import Verdict
from freefall.types import DisplayGeometry, Frame
from test_auto_approve_live import desktop as desktop

TASK = "查询还剩多少调休时间"
APP = Window(1, 1, "app")
DISPLAY = DisplayGeometry(1, 0, 0, 320, 200, 1)
HOME = [("考勤管理", 70, 50, 130, 70), ("工作台", 5, 90, 65, 110)]
EMPTY = [("返回", 5, 10, 35, 30), ("暂无结果", 120, 80, 200, 100)]
RESULT = [("假期余额", 20, 20, 100, 40), ("调休", 20, 70, 60, 90)]


def screen(labels, shade, t=0, *, blocked=False, thumb=None):
    image = Image.new("L", (320, 200), shade)
    if thumb is not None:
        draw = ImageDraw.Draw(image)
        draw.rectangle((285, 12, 298, 155), 205)
        draw.rectangle((288, thumb, 295, thumb + 55), 70)
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return Frame(buffer.getvalue(), 320, 200, t, display=DISPLAY, meta={"labels": labels, "blocked": blocked})


class Reader:
    blocked = False
    closed = False

    def read(self, frame):
        self.blocked = frame.meta["blocked"]
        return frame.meta["labels"]

    def close(self):
        self.closed = True


@pytest.fixture
def make_brain(monkeypatch, tmp_path):
    def make(*scripts, start=HOME, frames=(), window=APP, cache=True, **options):
        cfg = BrainConfig(
            platform="windows", dry_run=False, windows_navigation=True, replan_before_input=True,
            early_done_threshold=None, app_response_timeout_s=0.005, max_turns=5,
        )
        for key, value in options.items():
            setattr(cfg, key, value)
        as_brain_host(monkeypatch, cfg.platform)
        clock = SessionClock()
        ring = FrameRing()
        ring.push(screen(start, 245))
        current = SimpleNamespace(window=window, owns=True)
        explorer = Explorer(
            reader=Reader(),
            scope=lambda: current.window,
            owns=lambda w, x, y: w == current.window and current.owns,
            cache=tmp_path / "routes.sqlite" if cache else None,
        )
        judge = FakeDecider({"risk": 0, "step_done": 0.98, "needs_replan": 0.01})
        executor = Executor(DryRunBackend(), clock, live=True)
        execute = executor.execute
        replies = iter(frames)

        async def simulated_input(cmd, frame):
            result = await execute(cmd, frame)
            if result.injected and cmd.verb in ("click", "scroll"):
                response = next(replies, None)
                if response:
                    response.t = result.posted_t + 0.001
                    ring.push(response)
            return result

        monkeypatch.setattr(executor, "execute", simulated_input)
        brain = Brain(
            provider=FakeProvider(script=[*scripts, 'say "stop"\n']),
            executor=executor,
            clock=clock,
            decider=judge,
            ring=ring,
            gate=SafetyGate(judge, live=True, platform=cfg.platform, auto_approve=True),
            config=cfg,
            telemetry=Mock(),
            printer=Mock(),
            explorer=explorer,
        )
        return brain, current

    return make


def clicks(brain):
    return [(int(e.x), int(e.y)) for e in brain.executor.backend.posted if e.kind == "mouse_down"]


def events(brain, name):
    return [e.kwargs for e in brain.telemetry.event.call_args_list if e.args[0] == name]


def context(brain, index=-1):
    return brain.provider.calls[index]["messages"][-1].content


@pytest.mark.parametrize("outcome", ["allowed", "denied", "lost_focus", "covered", "screen_changed"])
def test_automatic_return_is_gated_and_revalidated_at_dispatch(make_brain, outcome):
    brain, state = make_brain("click 100 60\n", frames=[screen(EMPTY, 100), screen(HOME, 245)])
    assess = brain.gate.assess
    checked = []

    async def gate(cmd, *args, **kwargs):
        verdict = await assess(cmd, *args, **kwargs)
        if cmd.verb == "click":
            point = (cmd.args["x"], cmd.args["y"])
            checked.append(point)
            if point == (20, 20):
                if outcome == "denied":
                    return Verdict("deny", "test denial")
                if outcome == "lost_focus":
                    state.window = Window(2, 2, "other")
                if outcome == "covered":
                    state.owns = False
                if outcome == "screen_changed":
                    brain.ring.push(screen(RESULT, 55, brain.clock.now()))
        return verdict

    brain.gate.assess = gate
    result = asyncio.run(brain.run(TASK))
    assert checked == [(100, 60), (20, 20)]
    assert clicks(brain) == (checked if outcome == "allowed" else [(100, 60)])
    assert events(brain, "exploration_recovery")[0]["reason"] == "back"
    assert result.timings[1].extra["automatic"] == "back"
    if outcome == "allowed":
        assert "Already tried here" in context(brain)
        assert result.status == "asked"
    elif outcome == "denied":
        assert result.status == "stopped" and len(brain.provider.calls) == 1
    else:
        assert result.timings[1].extra.get("skipped") == "interrupted"
    assert events(brain, "exploration_end")[0]["saved"] == 0
    assert brain.explorer.reader.closed


@pytest.mark.parametrize(
    "task,blocked,labels",
    [
        ("查看余额，不要返回", False, EMPTY),
        ("查询余额并提交申请", False, EMPTY),
        (TASK, True, EMPTY),
        (TASK, False, [*EMPTY, ("返回", 100, 20, 160, 40)]),
        (TASK, False, [*EMPTY, ("取消", 160, 140, 220, 160)]),
    ],
)
def test_no_unrequested_return_from_restricted_unsafe_or_ambiguous_view(make_brain, task, blocked, labels):
    brain, _ = make_brain("click 100 60\n", frames=[screen(labels, 90, blocked=blocked)])
    asyncio.run(brain.run(task))
    assert clicks(brain) == [(100, 60)]
    assert not events(brain, "exploration_recovery")


def test_rejected_first_action_and_its_queue_do_not_become_history(make_brain):
    brain, _ = make_brain("click 100 60\nclick 35 100\n", frames=[screen(RESULT, 110)])

    async def deny(*args, **kwargs):
        return Verdict("deny", "test denial")

    brain.gate.assess = deny
    result = asyncio.run(brain.run(TASK))
    assert result.status == "stopped" and not brain.executor.backend.posted
    assert brain.explorer.pending is None and brain.explorer.links == []
    assert events(brain, "exploration_end")[0]["saved"] == 0


@pytest.mark.parametrize("verify,cache", [(True, True), (False, True), (True, False)])
def test_learns_without_notes_and_uses_only_current_positions_for_hints(make_brain, verify, cache):
    first, _ = make_brain(
        "click 100 60\n", 'done "剩余 10 小时"\n', frames=[screen(RESULT, 120)], verify_done=verify, cache=cache
    )
    result = asyncio.run(first.run(TASK))
    assert result.status == "done" and not first.tasks.notes()
    assert [e["path"] for e in events(first, "exploration")] == [[1], [1, 2]]
    assert "考勤管理" in context(first) and "→V2" in context(first)
    assert bool(events(first, "exploration_end")[0]["saved"]) == (verify and cache)

    moved = [HOME[1], ("考勤管理", 180, 120, 240, 140)]
    followup, _ = make_brain(start=moved)
    asyncio.run(followup.run(TASK))
    assert not followup.executor.backend.posted
    assert events(followup, "exploration")[0]["experience"] == (verify and cache)
    if verify and cache:
        assert "Previously successful route suggests 考勤管理 @210 130" in context(followup)
        assert "@100 60" not in context(followup)
        for task, window in [("查询年假余额", APP), (TASK, Window(2, 2, "other"))]:
            unrelated, _ = make_brain(start=moved, window=window)
            asyncio.run(unrelated.run(task))
            assert not events(unrelated, "exploration")[0]["experience"]


def test_task_switch_clears_pending_actions_and_route_before_the_next_observation(make_brain):
    brain, _ = make_brain(cache=False)
    explorer = brain.explorer

    async def switch():
        explorer.begin(TASK)
        await explorer.observe(screen(HOME, 245), "pixels")
        explorer.posted(parse_line("click 100 60"), 0.1)
        assert explorer.pending is not None
        brain.task = "查看年假余额"
        brain.ring.push(screen(EMPTY, 160, 1.0))
        await brain._turn(1)

    asyncio.run(switch())
    assert explorer.task == brain.task and explorer.pending is None
    assert not explorer.links and len(explorer.path) == 1
    assert not clicks(brain)


def test_scroll_history_survives_an_inspection_and_next_page_uses_its_own_pane(make_brain):
    labels = [("第1/3页", 110, 170, 170, 190), ("下一页", 200, 170, 260, 190)]
    brain, _ = make_brain(cache=False)
    explorer = brain.explorer

    async def scroll():
        explorer.begin(TASK)
        await explorer.observe(screen(labels, 250, thumb=15), "pixels")
        wheel = parse_line("scroll 180 100 0 120")
        explorer.posted(wheel, 0.1)
        bottom = screen(labels, 250, 0.3, thumb=97)
        moved = await explorer.observe(bottom, "pixels")
        explorer.posted(parse_line("inspect 80 70 100 80"), 0.4)
        stationary = await explorer.observe(bottom, "pixels")
        assert moved["state"] == stationary["state"] and moved["position"] == 1
        assert explorer.redirect(wheel)[1] == "next_page"
        outside = [labels[0], ("下一页", 300, 170, 318, 190)]
        explorer.labels = outside
        assert explorer.redirect(wheel) is None

    asyncio.run(scroll())


@pytest.mark.parametrize("denied", [False, True])
def test_end_of_list_next_page_uses_the_gate_and_discards_the_queued_click(make_brain, denied):
    labels = [("第1/3页", 110, 170, 170, 190), ("下一页", 200, 170, 260, 190)]
    page2 = [("第2/3页", 110, 170, 170, 190), ("下一页", 200, 170, 260, 190)]
    brain, _ = make_brain(
        "scroll 180 100 0 120\n", "scroll 180 100 0 120\nclick 15 15\n",
        frames=[screen(labels, 250, thumb=97), screen(page2, 250, thumb=15)], cache=False,
    )
    brain.ring.push(screen(labels, 250, thumb=15))
    original = brain.gate.assess
    targets = []

    async def assess(cmd, *args, **kwargs):
        if cmd.verb == "click":
            targets.append((cmd.args["x"], cmd.args["y"]))
            if denied:
                return Verdict("deny", "blocked by fixture")
        return await original(cmd, *args, **kwargs)

    brain.gate.assess = assess
    result = asyncio.run(brain.run(TASK))
    assert targets == [(230, 180)]
    assert clicks(brain) == ([] if denied else targets)
    assert result.timings[1].extra["automatic"] == "next_page"
    if not denied:
        assert events(brain, "exploration")[-1]["seen_pages"] == [1, 2]


@pytest.mark.parametrize(
    "config",
    [
        {"windows_navigation": False}, {"platform": "macos"}, {"dry_run": True},
        {"guide": True}, {"background": True}, {"app_client": True}, {"private_drive": True},
    ],
)
def test_explorer_is_scoped_to_windows_local_live(make_brain, config):
    brain, _ = make_brain(**config)
    assert brain.explorer is None


def test_cli_disabling_exploration_avoids_ocr_and_its_prompt(desktop, monkeypatch):
    desktop.cfg.windows_exploration = False
    desktop.cfg.windows_navigation = True
    desktop.planner.scripts = ['say "stop"\n']
    blocked = Mock(side_effect=AssertionError("unexpected native window enumeration"))
    monkeypatch.setattr("freefall.act.windows_native.NativeDesktop", blocked)
    assert cli.main(["run", "--live", "--text", TASK]) == 0
    assert "automatic exploration observations" not in desktop.planner.calls[0]["messages"][0].content
    blocked.assert_not_called()
