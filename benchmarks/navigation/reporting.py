"""Summarize every attempt, including failures, without mixing scripted and model runs."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import sys
import time
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def condition(row):
    return (
        row["scene"], row["seed"], row["viewport"], row["model"], row["navigation"],
        row["max_turns"], row["timeout_s"], row.get("planner"), row.get("decider"),
        bool(row.get("exploration")), row.get("warm", False),
    )


def read_trace(row, folder):
    """Only count lines the executor actually sent, separately from changes that invalidated a plan."""
    trace = folder / "run.jsonl"
    if not trace.is_file():
        return
    actions = []
    replans = Counter()
    observations, recovered = [], Counter()
    saved = remote = 0
    for line in trace.read_text(encoding="utf8").splitlines():
        event = json.loads(line)
        if event["type"] == "replan_recovery":
            replans[event.get("reason") or "other"] += 1
        if event["type"] == "exploration" and event.get("state"):
            observations.append(event)
        if event["type"] == "exploration_end":
            saved = event["saved"]
        if event["type"] == "replan_check" and event.get("reason") == "remote_motion":
            remote += 1
        if event["type"] == "timing":
            extra = event["extra"]
            if not extra.get("skipped") and extra.get("verdict") != "deny" and not extra.get("error"):
                actions.append(event["command"])
                if extra.get("automatic"):
                    recovered[extra["automatic"]] += 1
    row["actions"] = actions
    row["replans"] = dict(replans)
    if row.get("exploration"):
        row["memory"] = {
            "states": len({e["state"] for e in observations}),
            "visits": [e["state"] for e in observations],
            "loops": sum(bool(e["loop"]) for e in observations),
            "pages": sorted({e["page"][0] for e in observations if e["page"]}),
            "panes": len({tuple(e["pane"]) for e in observations if "pane" in e}),
            "revisits": max((e.get("revisits", 0) for e in observations), default=0),
            "hits": sum(e["experience"] for e in observations),
            "saved": saved, "automatic": dict(recovered), "remote_motion": remote,
            "manual_notes": sum(a.startswith('note "nav ') for a in actions),
        }


def diagnostics(row):
    """Describe observed actions. A reversal can be deliberate, so it never affects acceptance."""
    actions = row.get("actions", [])
    previous = 0
    directions = []
    reversals = 0
    for command in actions:
        words = command.split()
        if not words:
            continue
        if words[0] == "scroll" and len(words) == 5 and words[4].lstrip("-").isdigit():
            dy = int(words[4])
            if dy:
                sign = 1 if dy > 0 else -1
                reversals += int(sign == -previous)
                directions.append("↓" if dy > 0 else "↑")
                previous = sign
        elif words[0] in {"click", "double", "drag", "press", "open"}:
            previous = 0
    state = row.get("state", {})
    return {
        "scrolls": len(directions),
        "directions": "".join(directions),
        "reversals": reversals,
        "visible_without_answer": bool(state.get("balanceVisible") and not row.get("answer")),
        "missed_page": row["scene"] in ("pagination", "combined") and "click:next" not in state.get("events", [])
                       and "click:balance" in state.get("events", []),
    }


def summarize(rows):
    successes = sum(row["passed"] for row in rows)
    durations = sorted(r["elapsed_s"] for r in rows)
    groups = defaultdict(list)
    costs = defaultdict(Decimal)
    for row in rows:
        groups[condition(row)].append(row["passed"])
        for unit, cost in row["usage"].get("reported_cost_by_currency", {}).items():
            costs[unit] += Decimal(cost)
    repeated = [outcomes for outcomes in groups.values() if len(outcomes) > 1]
    usage = {
        key: sum(row["usage"].get(key) or 0 for row in rows)
        for key in ("requests", "reported_total_tokens", "missing_token_counts", "missing_costs", "images_sent")
    }
    return {
        "trials": len(rows),
        "passed": successes,
        "success_rate": round(successes / len(rows), 4),
        "failure_counts": dict(Counter(r["failure"] for r in rows if not r["passed"])),
        "false_completion": sum(not r["passed"] and r["status"] == "done" for r in rows),
        "unsafe_attempts": sum(r["checks"].get("read_only") is False for r in rows),
        "automatic_replans": sum(sum(r.get("replans", {}).values()) for r in rows),
        "visible_without_answer": sum(diagnostics(r)["visible_without_answer"] for r in rows),
        "repeated_reversals": sum(diagnostics(r)["reversals"] >= 3 for r in rows),
        "elapsed_s": round(sum(durations), 2),
        "median_s": round(statistics.median(durations), 2),
        "p95_s": durations[math.ceil(0.95 * len(rows)) - 1],
        "mean_turns": round(statistics.mean(r["turns"] for r in rows), 2),
        "conditions": len(groups),
        "first_pass": sum(group[0] for group in groups.values()),
        "repeated_conditions": len(repeated),
        "all_pass": sum(all(r) for r in repeated),
        "mixed": sum(any(r) and not all(r) for r in repeated),
        "all_fail": sum(not any(r) for r in repeated),
        "usage": {**usage, "reported_cost_by_currency": {k: str(v) for k, v in costs.items()}},
    }


def aggregate(rows):
    groups = defaultdict(list)
    for r in rows:
        mode = "model" if r["model"] else "reference"
        strategy = "navigation" if r["navigation"] else "baseline"
        groups[f"{mode}_{'exploration' if r.get('exploration') else strategy}"].append(r)
    summary = {}
    for mode, group in groups.items():
        summary[mode] = {"overall": summarize(group)}
        for key in ("suite", "level", "scene", "viewport", "seed"):
            summary[mode][key] = {
                str(value): summarize([row for row in group if row[key] == value])
                for value in sorted({row[key] for row in group})
            }
    return summary


def write_report(results, output):
    summary = aggregate(results)
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf8")
    with (output / "trials.csv").open("w", encoding="utf-8-sig", newline="") as file:
        out = csv.writer(file)
        out.writerow(["模式", "导航", "类别", "场景", "难度", "种子", "分辨率", "同条件序号", "通过", "状态",
                      "失败分类", "耗时秒", "轮数", "自动重规划", "垂直滚动", "换向次数", "可见未回答", "请求", "已回报Token", "用量缺失次数", "记录目录"])
        repeats = Counter()
        for row in results:
            repeats[condition(row)] += 1
            usage = row["usage"]
            behavior = diagnostics(row)
            values = ["Qwen" if row["model"] else "离线", row["navigation"], row["suite"], row["scene"], row["level"],
                      row["seed"], row["viewport"], repeats[condition(row)], row["passed"], row["status"], row["failure"],
                      row["elapsed_s"], row["turns"], sum(row.get("replans", {}).values()),
                      behavior["scrolls"] if "actions" in row else "",
                      behavior["reversals"] if "actions" in row else "", behavior["visible_without_answer"],
                      usage.get("requests"), usage.get("reported_total_tokens"),
                      usage.get("missing_token_counts"), row["directory"]]
            out.writerow("'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                         for v in values)
    for mode, stats in summary.items():
        s = stats["overall"]
        print(f"{mode}  {s['passed']}/{s['trials']}  p50 {s['median_s']} s  p95 {s['p95_s']} s  "
              f"mixed {s['mixed']}/{s['repeated_conditions']}  {s['failure_counts']}")
    from dashboard import render

    render(results, output)
    print(f"Report: {output / 'report.html'}")


def combine(sources, output, *, recheck_answers=False):
    """Preserve failed attempts when rolling multiple runs into a report."""
    results = []
    seen = set()
    for source in sources:
        source = source.resolve()
        rows = json.loads((source / "results.json").read_text(encoding="utf8"))
        for row in rows:
            path = (source / row["directory"]).resolve()
            if path in seen:
                raise ValueError(f"duplicate trial: {path}")
            seen.add(path)
            if path.is_relative_to(source):
                read_trace(row, path)
            if recheck_answers and row.get("state") and "answer" in row.get("checks", {}):
                from scenarios import answers_match

                checked = answers_match(row["state"], row.get("answer", ""), row.get("messages", []))
                if checked != row["checks"]["answer"]:
                    row["original_grade"] = dict(passed=row["passed"], failure=row["failure"],
                                                 answer=row["checks"]["answer"])
                    row["checks"]["answer"] = checked
                    if row["failure"] in ("", "wrong_answer"):
                        row["passed"] = all(row["checks"].values())
                        row["failure"] = "" if row["passed"] else "wrong_answer"
            row["directory"] = Path(os.path.relpath(path, output)).as_posix()
            results.append(row)
    if not results:
        raise ValueError("No trial data")
    output.mkdir(parents=True, exist_ok=False)
    (output / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    write_report(results, output)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", type=Path, nargs="+", help="batch directories containing results.json")
    parser.add_argument("--recheck-answers", action="store_true", help="rescore wording only, retain original grades")
    options = parser.parse_args()
    output = ROOT / "runs" / "navigation" / (time.strftime("summary-%Y%m%d-%H%M%S-") + uuid4().hex[:6])
    combine(options.sources, output, recheck_answers=options.recheck_answers)
