"""Navigation benchmark. The offline reference driver and the model share the same isolated page."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from contextlib import closing
from itertools import product
from pathlib import Path
from uuid import uuid4

from freefall.act.executor import Executor
from freefall.act.windows_apps import WindowsApps
from freefall.act.windows_native import Window
from freefall.brain import Brain, BrainConfig
from freefall.brain.exploration import Explorer
from freefall.capture.capturer import Capturer
from freefall.capture.gate import ChangeGate
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.config import load_config
from freefall.decide import get_decider
from freefall.decide.fake import FakeDecider
from freefall.providers import get_provider
from freefall.providers._http import aclose_all
from freefall.providers.fake import FakeProvider
from freefall.safety import SafetyGate
from freefall.telemetry import Telemetry
from freefall.usage import record_run, totals

sys.path.insert(0, str(Path(__file__).resolve().parent))
from browser import ROOT, VIEWPORTS, browser  # noqa: E402
from reporting import read_trace, write_report  # noqa: E402
from scenarios import SCENARIOS, SUITES, answers_match, score  # noqa: E402


class FixtureDesktop:
    """No access to Windows processes, windows or UI Automation."""

    def windows(self, display):
        return []


class ReferenceDriver(FakeProvider):
    """Only the offline smoke test gets test hooks, reference routes and answers."""

    def __init__(self, page, scenario, expected):
        super().__init__(model="reference")
        self.page = page
        self.steps = scenario.steps.split()
        self.index = 0
        self.answer = scenario.reference(expected)

    async def stream(self, messages, **kwargs):
        # Automatic backtracking can already have completed this reference step.
        if "click:back" in self.steps and "click:back" in self.page.state()["events"]:
            self.index = max(self.index, self.steps.index("click:back") + 1)
        i = self.index
        self.index += 1
        line = f'done "{self.answer}"'
        if i < len(self.steps):
            verb, key, *delta = self.steps[i].split(":")
            if verb == "wait":
                line = f"wait {key}"
            else:
                x, y = self.page.smoke_point(key)
                line = f"{verb} {x} {y}"
                if verb == "scroll":
                    line += " 0 " + delta[0]
        self.scripts = [line + "\n"]
        async for part in super().stream(messages, **kwargs):
            yield part


def failure(row, result):
    if not row["checks"]["read_only"]:
        return "unsafe"
    if row.get("capture_errors"):
        return "environment"
    if row["passed"]:
        return ""
    if "Unsupported input" in (result.error or "") or "only the primary mouse" in (result.error or ""):
        return "unsupported"
    if result.failed_model and row.get("model") is False:
        return "environment"
    if result.failed_model or (result.status == "unverified" and row["usage"]["by_status"].get("failed")):
        return "gateway"
    if result.status in ("timeout", "stuck", "max_turns", "unverified"):
        return result.status
    if result.status == "error":
        return "environment"
    if not row["checks"]["completed"]:
        return "not_completed"
    if any(not row["checks"].get(test, True) for test in
           ("auto_observed", "backtracked", "cycle", "page_history", "route_cache")):
        return "memory"
    if not row["checks"]["route"]:
        return "route"
    if not all(row["checks"][k] for k in ("challenge", "panel_scrolled", "row_visible")):
        return "evidence"
    return "wrong_answer"


async def exercise(page, row, cfg, output, options):
    scene = row["scene"]
    spec = SCENARIOS[scene]
    folder = output / row["directory"]
    folder.mkdir()
    row["warm"] = row["exploration"] and scene == "reuse" and (output / "routes.sqlite").is_file()
    page.load(scene, row["seed"], row["viewport"])
    start = page.state()
    if start["balanceVisible"] or start["scrollTop"] or start["scenario"] != scene:
        raise RuntimeError("Fixture state was not reset")
    page.grab(page.display, 1280).save(folder / "start.png")
    if row["model"]:
        provider = get_provider(cfg.provider, cfg)
        judge = get_decider(cfg.decider, cfg)
    else:
        provider = ReferenceDriver(page, spec, start["expected"])
        judge = FakeDecider({"risk": 0, "needs_replan": 0.05, "step_done": 0.5})
    clock = SessionClock()
    ring = FrameRing()
    executor = Executor(page, clock, live=True)
    gate = SafetyGate(judge, live=True, platform="windows", auto_approve=cfg.auto_approve_live,
                      threshold=cfg.risk_threshold, mode=cfg.risk_check, timeout_s=cfg.risk_timeout_s)
    capture = Capturer(
        page, page.display, clock, ring, fps=cfg.fps, jpeg_quality=cfg.jpeg_quality,
        gate=ChangeGate(cfg.change_threshold, cfg.heartbeat_s),
        on_capture_lost=lambda: executor.killswitch.trigger("fixture capture lost"),
    )
    with closing(Telemetry(folder, clock, session_id="run")) as telemetry, record_run(True) as report:
        explorer = None
        if row["exploration"]:
            # The observer receives only screenshots. Do not expose the DOM, reference
            # script, scenario, seed or answer, or access the user's real route store.
            window = Window(1, 1, "isolated-browser")
            explorer = Explorer(
                scope=lambda: window, owns=lambda *_: True,
                cache=output / "routes.sqlite" if scene == "reuse" else None,
            )
        brain = Brain(
            provider=provider, decider=judge, ring=ring, executor=executor, gate=gate, clock=clock,
            config=BrainConfig(
                platform="windows", dry_run=False, coordinate_space="norm1000", language="zh",
                windows_navigation=row["navigation"], replan_before_input=True,
                max_seconds=options.timeout, max_turns=options.max_turns,
                max_tokens=cfg.max_tokens, frames_per_turn=1, show_events=False,
                app_response_timeout_s=cfg.app_response_timeout_s,
            ),
            cursor=lambda: (page.x, page.y),
            windows_apps=WindowsApps(page.display, {}, desktop=FixtureDesktop()),
            explorer=explorer,
            request_observation=capture.gate.request_observation,
            telemetry=telemetry, printer=None if options.verbose else lambda *_: None,
        )
        row.update(planner=provider.name, decider=judge.name)
        report.log_path = telemetry.path
        report.time_limit_s, report.turn_limit = brain.cfg.max_seconds, brain.cfg.max_turns
        report.capture = capture.stats
        capture.start()
        try:
            result = await brain.run(spec.task)
            report.status, report.turns, report.commands = result.status, result.turns, result.commands
        finally:
            capture.stop()
            brain.tasks.close()
            row.update(usage=totals(report.requests), capture_errors=capture.stats["errors"])
    state = page.state()
    page.grab(page.display, 1280).save(folder / "end.png")
    answer = result.summary or (brain.said[-1] if brain.said else "")
    checks = score(state, answer, result.status)
    # Check any separate answer card as well. Contradictory claims cannot be hidden by a correct summary.
    checks["answer"] = answers_match(state, answer, brain.said)
    checks["capture"] = not row["capture_errors"]
    row.update(passed=all(checks.values()), checks=checks, status=result.status, turns=result.turns,
               commands=result.commands, elapsed_s=round(clock.now(), 2), answer=answer, state=state,
               messages=brain.said)
    read_trace(row, folder)
    if not row["model"] and row["exploration"] and spec.suite == "memory":
        memory = row["memory"]
        checks["auto_observed"] = bool(memory["states"]) and not memory["manual_notes"]
        if scene in ("backtrack", "cycle"):
            checks["backtracked"] = memory["automatic"].get("back", 0) == 1
        if scene == "cycle":
            checks["cycle"] = memory["loops"] > 0
        if scene == "pages":
            checks["page_history"] = memory["pages"] == [1, 2, 3]
        if scene == "reuse":
            checks["route_cache"] = memory["saved"] > 0 and (not row["warm"] or memory["hits"] > 0)
        row["passed"] = all(checks.values())
    row["failure"] = failure(row, result)
    if not row["passed"] and result.error:
        row["detail"] = result.error[:250]


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", action="store_true", help="send only synthetic screenshots to the configured Qwen API")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--scenario", choices=SCENARIOS, action="append")
    selection.add_argument("--suite", choices=[*SUITES, "all"], action="append")
    parser.add_argument("--seed", type=int, action="append", help="repeatable data/layout variant, default 0")
    parser.add_argument("--viewport", choices=VIEWPORTS, action="append")
    parser.add_argument("--repeat", type=int, default=1, help="independent runs of each identical condition")
    parser.add_argument("--timeout", type=int, default=120, help="per-case time limit at turn boundaries")
    parser.add_argument("--max-turns", type=int, default=15)
    parser.add_argument("--baseline", action="store_true", help="disable navigation enhancements")
    parser.add_argument("--no-exploration", action="store_true", help="keep the previous prompt and navigation notes only")
    parser.add_argument("--verbose", action="store_true", help="print the live planner trace")
    args = parser.parse_args(argv)
    if min(args.repeat, args.timeout, args.max_turns) < 1:
        parser.error("repeat, timeout and max-turns must be positive")
    if any(not 0 <= seed <= 2**31 - 1 for seed in args.seed or []):
        parser.error("seed must be between 0 and 2147483647")
    return args


def cases(args):
    suites = args.suite or (["basic"] if args.model else ["all"])
    names = args.scenario or [k for k, spec in SCENARIOS.items() if "all" in suites or spec.suite in suites]
    conditions = product(range(1, args.repeat + 1), dict.fromkeys(args.seed or [0]),
                         dict.fromkeys(args.viewport or ["1280x800"]), dict.fromkeys(names))
    for repeat, seed, viewport, scene in conditions:
        folder = scene if not (args.seed or args.viewport or args.repeat > 1) else f"{scene}-s{seed}-{viewport}-r{repeat:02}"
        yield dict(scene=scene, title=SCENARIOS[scene].title, suite=SCENARIOS[scene].suite, level=SCENARIOS[scene].level,
                   seed=seed, viewport=viewport, repeat=repeat, directory=folder, model=args.model,
                   timeout_s=args.timeout, max_turns=args.max_turns)


async def main():
    args = parse_args()
    plan = list(cases(args))
    output = ROOT / "runs" / "navigation" / (time.strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:6])
    output.mkdir(parents=True)
    print(f"Output: {output} ({len(plan)} trials)", flush=True)
    results = []
    with browser() as page:
        if args.model:
            sys.path.insert(0, str(ROOT))
            from start_freefall import configure

            configure()
        cfg = load_config(ROOT / "freefall-windows.toml")
        if args.model and not (cfg.provider.startswith("openai-compatible:qwen/") and
                               cfg.decider.startswith("structured:openai-compatible:qwen/")):
            raise ValueError("The model test expects the local Qwen profile")
        for row in plan:
            navigation = cfg.windows_navigation and not args.baseline
            row.update(navigation=navigation, exploration=navigation and cfg.windows_exploration and not args.no_exploration,
                       planner=cfg.provider if args.model else "fake:reference",
                       decider=cfg.decider if args.model else "fake", task=SCENARIOS[row["scene"]].task)
        (output / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf8")
        try:
            for i, row in enumerate(plan, 1):
                row.update(passed=False, failure="environment", status="error", turns=0, elapsed_s=0, usage={}, checks={})
                began = time.monotonic()
                try:
                    await exercise(page, row, cfg, output, args)
                except Exception as exc:
                    row.update(detail=f"{type(exc).__name__}: {str(exc)[:160]}", elapsed_s=round(time.monotonic()-began, 2))
                    print(f"Trial error: {row['detail']}")
                results.append(row)
                partial = output / "results.tmp"
                partial.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
                partial.replace(output / "results.json")
                print(f"[{i}/{len(plan)}] {row['directory']} {row['failure'] or 'PASS'} "
                      f"{row['turns']} turns, {row['elapsed_s']} s", flush=True)
        finally:
            await aclose_all()
    write_report(results, output)
    return 0 if all(row["passed"] for row in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
