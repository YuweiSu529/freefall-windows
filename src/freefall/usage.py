"""Per-run resource accounting for the CLI and compatible gateway adapters."""

from __future__ import annotations

import asyncio
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from pathlib import Path

current_run: ContextVar[ResourceReport | None] = ContextVar("freefall_resources", default=None)
decision_kind: ContextVar[str | None] = ContextVar("freefall_decision", default=None)


def _peak_mib() -> float | None:
    if sys.platform != "win32":
        return None
    try:
        import win32api
        import win32process

        peak = win32process.GetProcessMemoryInfo(win32api.GetCurrentProcess())["PeakWorkingSetSize"]
        return round(peak / (1024 * 1024), 2)
    except (ImportError, OSError, KeyError):
        return None


@dataclass
class Request:
    model: str
    role: str
    decision: str | None = None
    images: int = 0
    audio_seconds: float = 0
    status: str = "pending"
    elapsed_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost: float | None = None
    currency: str | None = None

    def update(self, usage) -> None:
        # SSE usage events are cumulative. Never add two snapshots of the same request.
        if not isinstance(usage, dict):
            return
        for key, alias in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens")):
            value = usage.get(key, usage.get(alias))
            if type(value) is int and value >= 0:
                setattr(self, key, value)
        cost = usage.get("cost")
        if isinstance(cost, str):
            try:
                cost = float(cost)
            except ValueError:
                return
        if type(cost) in (int, float) and 0 <= cost < math.inf:
            self.cost = cost
            unit = usage.get("currency")
            if isinstance(unit, str) and len(unit) == 3 and unit.isascii() and unit.isalpha():
                self.currency = unit.upper()


@contextmanager
def track_request(model: str, *, images: int = 0, audio_seconds: float | None = None):
    report = current_run.get()
    if report is None:
        yield None
        return
    decision = decision_kind.get()
    role = "transcription" if audio_seconds is not None else ("decider" if decision else "planner")
    request = Request(model, role, decision, images, audio_seconds or 0)
    report.requests.append(request)
    start = time.perf_counter()
    try:
        yield request
        request.status = "completed"
    except (GeneratorExit, asyncio.CancelledError, KeyboardInterrupt):
        request.status = "interrupted"
        raise
    except Exception:
        request.status = "failed"
        raise
    finally:
        request.elapsed_ms = round((time.perf_counter() - start) * 1000, 1)


def totals(requests: list[Request]) -> dict:
    inputs = [r.input_tokens for r in requests if r.input_tokens is not None]
    outputs = [r.output_tokens for r in requests if r.output_tokens is not None]
    costs = defaultdict(Decimal)
    for r in requests:
        if r.cost is not None:
            costs[r.currency or "unspecified"] += Decimal(str(r.cost))
    return {
        "requests": len(requests),
        "by_status": dict(Counter(r.status for r in requests)),
        "by_decision": dict(Counter(r.decision for r in requests if r.decision)),
        "images_sent": sum(r.images for r in requests),
        "audio_seconds_sent": round(sum(r.audio_seconds for r in requests), 3),
        "reported_input_tokens": sum(inputs) if inputs else None,
        "reported_output_tokens": sum(outputs) if outputs else None,
        "reported_total_tokens": sum(inputs) + sum(outputs) if inputs or outputs else None,
        "missing_token_counts": sum(r.input_tokens is None or r.output_tokens is None for r in requests),
        "reported_cost_by_currency": {unit: str(value) for unit, value in costs.items()},
        "missing_costs": sum(r.cost is None for r in requests),
    }


@dataclass
class ResourceReport:
    log_path: Path | None = None
    turn_limit: int | None = None
    time_limit_s: float | None = None
    status: str = "error"
    turns: int | None = None
    commands: int | None = None
    capture: dict = field(default_factory=dict)
    requests: list[Request] = field(default_factory=list)
    started: float = field(default_factory=time.perf_counter)
    cpu_start: float = field(default_factory=time.process_time)

    def save(self) -> None:
        if self.log_path is None:
            return
        path = self.log_path.with_suffix(".resources.json")
        elapsed = time.perf_counter() - self.started
        cpu = time.process_time() - self.cpu_start
        peak = _peak_mib()
        groups = defaultdict(list)
        for req in self.requests:
            groups[req.role, req.model].append(req)
        usage = totals(self.requests)
        data = {
            "session": self.log_path.stem,
            "status": self.status,
            "turn_limit": self.turn_limit,
            "time_limit_s": self.time_limit_s,
            "turns": self.turns,
            "commands": self.commands,
            "elapsed_s": round(elapsed, 3),
            "process_cpu_s": round(cpu, 3),
            "process_peak_working_set_mib": peak,
            "capture": {k: self.capture[k] for k in ("grabs", "kept", "errors") if k in self.capture},
            "gateway": usage,
            "by_model": [{"role": role, "model": model, **totals(calls)} for (role, model), calls in groups.items()],
            "requests": [asdict(r) for r in self.requests],
        }
        # No prompts, API keys, screenshots, transcripts, response bodies or task labels.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
        memory = f"，进程峰值内存 {peak:.1f} MiB" if peak is not None else ""
        print(f"资源统计  耗时 {elapsed:.1f} 秒，CPU 时间 {cpu:.2f} 秒{memory}")
        tokens = usage["reported_total_tokens"]
        print(
            f"网关请求 {len(self.requests)} 次，已回报 Token {tokens if tokens is not None else '未知'}"
            f"，用量不完整 {usage['missing_token_counts']} 次"
        )
        for unit, cost in usage["reported_cost_by_currency"].items():
            label = unit if unit != "unspecified" else "网关未标明单位"
            print(f"网关已回报费用 {cost}（{label}）")
        if usage["missing_costs"]:
            print(f"有 {usage['missing_costs']} 次请求未回报费用。")
        print(f"资源报告  {path}")


@contextmanager
def record_run(enabled: bool):
    report = ResourceReport() if enabled else None
    token = current_run.set(report)
    try:
        yield report
    except (KeyboardInterrupt, asyncio.CancelledError):
        if report is not None:
            report.status = "interrupted"
        raise
    finally:
        current_run.reset(token)
        if report is not None:
            try:
                report.save()
            except Exception as exc:
                # A reporting problem must never replace a task error or interrupt.
                print(f"资源报告未能完成（{type(exc).__name__}）", file=sys.stderr)
