"""The Qt application's single-task worker. Only NDJSON travels over the two pipes."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ctypes
import json
import os
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace

from .i18n import CODES, set_language, tr
from .privacy import clean, risky
from .worker_control import DesktopControl, cost_label, risky_resume
from ..usage import ResourceReport, _peak_mib, current_run, totals

ROOT = Path(__file__).resolve().parents[3]


def _messages():
    # An os.read thread can be abandoned at process exit without holding the
    # buffered stdin lock. A single read may include multiple messages.
    pending = bytearray()
    while chunk := os.read(0, 32768):
        pending.extend(chunk)
        while b"\n" in pending:
            line, _, pending = pending.partition(b"\n")
            if not line.strip():
                continue
            event = json.loads(line.decode("utf8"))
            if not isinstance(event, dict):
                raise ValueError("消息格式错误")
            yield event
        if len(pending) > 256 * 1024:
            raise ValueError("消息过长")


def _write(event):
    data = memoryview((json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf8"))
    while data:
        data = data[os.write(1, data):]


def _owner(pid):
    """Hold a handle to the actual creator, allowing for the Windows venv launcher shim."""
    if sys.platform != "win32":
        if pid != os.getppid():
            raise ValueError("任务所属程序不匹配")
        return None
    import win32api
    import win32con

    parent = os.getppid()
    if pid != parent:
        launcher = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, parent)
        try:
            basic = (ctypes.c_size_t * 6)()
            status = ctypes.windll.ntdll.NtQueryInformationProcess(
                ctypes.c_void_p(int(launcher)), 0, ctypes.byref(basic), ctypes.sizeof(basic), None
            )
            if status or basic[5] != pid:
                raise ValueError("任务所属程序不匹配")
        finally:
            launcher.Close()
    return win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)


def _listen(control, messages):
    def closed():
        control.brake.set()
        if control.brain is not None:
            control.brain.killswitch.trigger("桌面程序连接已关闭")
        if not control.loop.is_closed():
            control.loop.call_soon_threadsafe(control.stop, "桌面程序连接已关闭")

    try:
        for event in messages:
            if control.finished:
                return
            op = event.get("op")
            steering = op == "steer" and isinstance(event.get("text"), str) and event["text"].strip()
            hiding = control.brain is not None and op == "ui_hidden" and event.get("value") is not True
            if op in ("pause", "stop") or steering or hiding:
                control.brake.set()
            if op == "stop" and control.brain is not None:
                control.brain.killswitch.trigger("用户已停止任务")
            control.loop.call_soon_threadsafe(control.receive, event)
    except (ValueError, OSError, RuntimeError):
        pass
    if not control.finished:
        closed()


async def _watch_owner(control, owner):
    """Pipe EOF is the primary brake. A process handle also covers inherited or duplicated pipes."""
    if owner is None:
        return
    import win32event

    while not control.finished:
        if win32event.WaitForSingleObject(owner, 0) != win32event.WAIT_TIMEOUT:
            control.stop("桌面程序已退出")
            return
        await asyncio.sleep(0.15)


async def _fixture(control, task, scenario):
    """Exercise real planner/IPC mechanics against synthetic frames and a recording backend only."""
    from io import BytesIO

    from PIL import Image

    from ..act.executor import Executor
    from ..act.quartz import DryRunBackend
    from ..brain import Brain, BrainConfig
    from ..capture.ring import FrameRing
    from ..clock import SessionClock
    from ..decide.fake import FakeDecider
    from ..providers.fake import FakeProvider
    from ..safety import SafetyGate
    from ..types import DisplayGeometry, Frame

    clock = SessionClock()
    ring = FrameRing()
    display = DisplayGeometry(1, 0, 0, 1280, 800, 1)
    stream = BytesIO()
    Image.new("RGB", (1280, 800), "white").save(stream, "JPEG")
    jpeg = stream.getvalue()
    def command(verb, text):
        return verb + " " + json.dumps(text, ensure_ascii=False) + "\n"

    actions = [
        command("note", "intent " + tr("展开考勤管理菜单")) + "click 148 218\n",
        command("note", "intent " + tr("进入假期余额页面")) + "click 176 306\n",
        command("note", "intent " + tr("滚动查找调休记录")) + "scroll 700 480 0 120\n",
        command("done", tr("剩余调休 13.5 小时\n总额度 24 小时，已使用 10.5 小时（模拟数据）")),
    ]
    if scenario == "slow":
        actions = ['wait 6000\n'] * 4 + actions
    elif scenario == "ask":
        actions.insert(1, command("say", tr("请选择要查询的年度（模拟）")))
    judge = FakeDecider({"step_done": 0.05 if scenario == "unverified" else 0.99,
                         "risk": 4 if scenario == "confirm" else 0})
    provider = FakeProvider(script=actions, first_token_s=1.05)
    class FixtureBrain(Brain):
        def acting(self):
            # No OS input path, no desktop capture and no real acting lock.
            return contextlib.nullcontext()

    brain = FixtureBrain(
        clock=clock, ring=ring, provider=provider, decider=judge, executor=Executor(DryRunBackend(), clock),
        gate=SafetyGate(judge, live=control.live, confirm=control.confirm, platform="windows",
                        auto_approve=scenario != "confirm"),
        config=BrainConfig(platform="windows", dry_run=not control.live,
                           max_turns=4 if scenario == "unverified" else None, app_response_timeout_s=0.2,
                           early_done_threshold=None, replan_check=False),
        printer=control.output,
    )
    control.attach(brain)

    async def capture():
        while True:
            ring.push(Frame(jpeg, 1280, 800, clock.now(), display=display))
            await asyncio.sleep(0.08)

    frames = asyncio.create_task(capture())
    try:
        control.result = await brain.run(task)
    finally:
        frames.cancel()
        await asyncio.gather(frames, return_exceptions=True)
        brain.tasks.close()


async def _real(control, task):
    from ..cli import _run_async
    from ..config import load_config, split_spec

    if sys.platform != "win32" or control.root.resolve() != ROOT:
        raise ValueError("请从已安装的 Windows 桌面程序启动任务")
    sys.path.insert(0, str(ROOT))
    import start_freefall

    start_freefall.configure()
    cfg = load_config(start_freefall.PROFILE)
    if control.language:
        cfg.stt_language = control.language
    cfg.dry_run = not control.live
    if not cfg.resource_report:
        current_run.set(None)
    if control.live and split_spec(cfg.provider)[0] == "fake":
        raise ValueError("脚本模型仅可用于预演")
    args = SimpleNamespace(
        live=control.live, text=task, capture_backend="auto", no_tap=False, voice=False, voice_file=None, quiet=True,
    )
    await _run_async(args, cfg, desktop=control)


def _metrics():
    """Only aggregate counters belong in desktop history, never request payloads."""
    report = current_run.get()
    if report is None:
        return {}
    groups = {}
    for req in report.requests:
        groups.setdefault((req.role, req.model), []).append(req)
    models = []
    for (role, model), calls in groups.items():
        stats = totals(calls)
        models.append(dict(model=clean(model, 180), role=clean(role, 40), requests=len(calls),
                           tokens=stats["reported_total_tokens"] or 0, cost=cost_label(stats)))
    return dict(
        process_cpu_s=round(time.process_time() - report.cpu_start, 3),
        process_peak_working_set_mib=_peak_mib(),
        capture={key: report.capture.get(key, 0) for key in ("grabs", "kept", "errors")},
        images_sent=sum(req.images for req in report.requests),
        by_model=models,
    )


async def _finish(control, fixture):
    result = control.result
    if result is None:
        status, answer, error, turns, commands = "error", "", control.problem or "执行引擎初始化失败", 0, 0
    else:
        status, answer, error = result.status, result.summary, result.error or ""
        turns, commands = result.turns, result.commands
    verified = bool(
        control.live and status == "done" and result is not None and result.verified_p is not None
        and result.verified_p >= control.brain.cfg.done_threshold
        and getattr(getattr(control.brain, "decider", None), "name", "") != "local"
    )
    if status == "done" and control.answer_card and control.answer_card not in answer:
        answer = control.answer_card if answer in control.answer_card else control.answer_card + "\n" + answer
    if control.stopped:
        status, answer, error, verified = "stopped", "", control.stop_reason or "已停止任务", False
    elif status == "stopped":
        error, answer = answer or "任务已停止", ""
    elif not control.live and status in {"done", "max_turns", "unverified"}:
        status, answer = "preview", answer or tr("预演已结束，未操作桌面")
    elif status == "done" and not verified:
        status, error = "unverified", "缺少有效的任务完成核验"
    elif status == "done" and answer.startswith("verified complete by step_done"):
        answer = tr("已根据最新画面核验任务完成")
    elif status == "timeout":
        error = "已达到任务执行时限"
    elif status == "asked":
        status, error = "max_turns", "任务需要补充信息，但已经达到执行轮次上限"
    elif status == "max_turns":
        error = "已达到执行轮次上限"
    elif status == "unverified":
        error = "当前画面未能核实结果，请检查实际状态。" + error
    elif status == "error" and control.inputs and control.live:
        status = "partial"
        error = "已经执行部分操作，最终结果未确认。" + error
    evidence = ""
    if (
        verified and control.evidence and not control.sensitive and not control.sensitive_screen
        and not control.blocked() and control.verified_frame and not fixture
    ):
        from .evidence import save_evidence

        with contextlib.suppress(Exception):
            evidence = await asyncio.to_thread(
                save_evidence, control.root, control.verified_frame, control.brain.task, answer, control.last_point
            )
    control.emit(
        "result", status=status, answer=clean(answer, 8000), error=clean(error, 500), verified=verified,
        evidence=evidence, turns=turns, commands=commands, restricted=control.restricted,
        metrics=_metrics(), **control.usage(),
    )
    control.finished = True


async def _main(start, messages, fixture, send):
    if start.get("op") != "start" or start.get("mode") not in {"live", "dry-run"}:
        raise ValueError("无效的启动参数")
    task = start.get("task", "")
    if not isinstance(task, str) or not task.strip() or len(task) > 12000:
        raise ValueError("请填写有效的任务内容")
    if start.get("resume") and (risky(task) or risky_resume(task, start["resume"])):
        raise ValueError("涉及写入、发送或敏感内容的任务不允许自动续跑")
    control = DesktopControl(send, start)
    requested = start.get("language")
    control.language = requested if requested in CODES else ""
    set_language(control.language)
    owner = _owner(control.owner_pid)
    monitor = asyncio.create_task(_watch_owner(control, owner))
    thread = threading.Thread(target=_listen, args=(control, messages), daemon=True)
    token = current_run.set(ResourceReport())
    try:
        thread.start()
        if not control.ui_ready:
            control.status("waiting", "正在等待桌面界面退出共享画面")
            while not control.ui_ready and not control.stopped:
                control.wakeup.clear()
                await control.wakeup.wait()
        if not control.stopped:
            control.status("planning", "正在准备任务环境", worker_pid=os.getpid())
            if fixture == "crash":
                # Exit without a terminal event, as when the engine crashes.
                await asyncio.sleep(0.6)
                return
            if fixture:
                await _fixture(control, task, fixture)
            else:
                await _real(control, task)
        await _finish(control, fixture)
    finally:
        control.finished = True
        current_run.reset(token)
        monitor.cancel()
        await asyncio.gather(monitor, return_exceptions=True)
        if owner is not None:
            owner.Close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", nargs="?", const="normal",
                        choices=("normal", "ask", "confirm", "slow", "unverified", "crash"))
    args = parser.parse_args()
    if sys.platform == "win32":
        import msvcrt

        for fd in (0, 1):
            msvcrt.setmode(fd, os.O_BINARY)
    messages = _messages()
    with open(os.devnull, "w", encoding="utf8") as discard, contextlib.redirect_stdout(discard):
        try:
            asyncio.run(_main(next(messages), messages, args.fixture, _write))
        except (BrokenPipeError, StopIteration):
            return 1
        except (Exception, SystemExit) as exc:
            message = clean(str(exc), 350) if isinstance(exc, (ValueError, SystemExit)) else type(exc).__name__
            _write(dict(type="result", status="error", error="无法完成任务。" + message, answer="", verified=False))
            return 1
    return 70 if args.fixture == "crash" else 0


if __name__ == "__main__":
    raise SystemExit(main())
