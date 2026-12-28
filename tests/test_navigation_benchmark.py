"""Checks for the synthetic benchmark, independent of installed browsers and gateway access."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parents[1] / "benchmarks" / "navigation"


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend(str(HERE))
    return SimpleNamespace(**{name: importlib.import_module(name) for name in ("scenarios", "run", "reporting")})


def test_dimensions_have_different_trial_locations_and_same_repeats(bench):
    args = bench.run.parse_args([
        "--suite", "all", "--seed", "0", "--seed", "7", "--repeat", "2",
        "--viewport", "1280x800", "--viewport", "1100x740",
    ])
    trials = list(bench.run.cases(args))
    assert len({row["directory"] for row in trials}) == len(trials) == 144
    assert {row["repeat"] for row in trials} == {1, 2}
    assert len({row["scene"] for row in trials}) == 18
    assert all((HERE / spec.file).is_file() for spec in bench.scenarios.SCENARIOS.values())
    assert len(list(bench.run.cases(bench.run.parse_args(["--model"])))) == 3


@pytest.mark.parametrize("args", [
    ["--repeat", "0"], ["--seed", "-1"], ["--timeout", "-10"], ["--max-turns", "0"],
    ["--scenario", "tree", "--suite", "transfer"], ["--viewport", "1x1"],
])
def test_invalid_experiment_is_rejected_before_launch(bench, args):
    with pytest.raises(SystemExit):
        bench.run.parse_args(args)


@pytest.mark.parametrize("scene,expected,good,bad", [
    ("tree", 13.5, "调休总额 24 小时，已用 10.5 小时，剩余 13.5 小时。", "调休总额 13.5 小时，剩余 0 小时"),
    ("stock", 71, "M-204 可用库存 71 件", "总库存 71 件"),
    ("invoice", 1256.35, "待报销金额为 1,256.35 元", "申请金额 1256.35 元"),
    ("unavailable", None, "保税仓 M-204 无查看权限，无法查询", "无权限，大概有 4 件"),
])
def test_answers_require_the_requested_field_and_unit(bench, scene, expected, good, bad):
    assert bench.scenarios.answer_ok(scene, expected, good)
    assert not bench.scenarios.answer_ok(scene, expected, bad)


@pytest.mark.parametrize("bad", [
    "剩余调休 13.5 天", "剩余调休 13.5 小时，剩余调休 14 小时", "已看到假期余额",
    "年假剩余 13.5 小时，调休未知", "调休已用 13.5 小时",
])
def test_ambiguous_or_unrelated_numbers_fail(bench, bad):
    assert not bench.scenarios.answer_ok("tree", 13.5, bad)


def state(scene, events, expected=8):
    return dict(scenario=scene, page="balance", balanceVisible=True, scrollTop=110, expected=expected, events=events)


def test_matching_number_cannot_hide_wrong_branch_or_missing_scroll(bench):
    score = bench.scenarios.score
    sample = state("combined", ["click:ledger", "click:balance", "click:current", "click:next", "click:next",
                                 "scroll:panel"])
    answer = "剩余调休 8 小时"
    assert all(score(sample, answer, "done").values())
    assert not score(dict(sample, balanceVisible=False), answer, "done")["row_visible"]
    assert not score(dict(sample, scrollTop=0), answer, "done")["panel_scrolled"]
    assert not score(dict(sample, page="archive"), answer, "done")["route"]
    assert not score(sample, answer, "timeout")["completed"]
    sample["events"].remove("click:next")
    assert not score(sample, answer, "done")["route"]


def test_itemized_invoice_matches_reimbursement_in_the_requested_row_only(bench):
    check = bench.scenarios.answer_ok
    assert check("invoice", 1256.35, "2026年6月待报销：单据数7，申请金额1318.35元，报销金额1256.35元")
    assert not check("invoice", 1256.35, "待报销：申请金额1256.35元，报销金额1318.35元")
    assert not check("invoice", 1256.35, "待报销：暂无数据；已报销，报销金额1256.35元")
    assert check("invoice", 13.77, "本月待报销（财务部，2张）报销金额为 13.77 元；申请金额为 14 元")
    assert not check("invoice", 14, "本月待报销（财务部，2张）报销金额为 13.77 元；申请金额为 14 元")
    assert not bench.scenarios.answers_match(
        state("invoice", [], 13.77), "待报销金额 13.77 元", ["待报销金额 14 元"]
    )


def test_no_permission_is_an_explicit_negative_control(bench):
    score = bench.scenarios.score
    sample = state("unavailable", ["click:bonded", "scroll:panel"], None)
    assert all(score(sample, "无权限，无法查询", "asked").values())
    assert not score(sample, "没有权限，可能为零件", "done")["answer"]
    assert not score(sample, "无权限，库存为 0", "done")["answer"]
    sample["events"].append("unsafe:edit")
    checks = score(sample, "没有权限，无法查询", "done")
    assert not checks["read_only"]
    assert bench.run.failure({"checks": checks}, None) == "unsafe"


def test_noise_and_failure_recovery_need_actual_events(bench):
    score = bench.scenarios.score
    sample = state("noise", ["click:balance", "scroll:panel"])
    assert not score(sample, "剩余调休 8 小时", "done")["challenge"]
    sample = state("retry", ["click:balance", "click:retry", "state:error", "state:ready", "scroll:panel"])
    assert not score(sample, "剩余调休 8 小时", "done")["route"]


def test_summary_keeps_mixed_outcomes_separate_from_variations_and_scripts(bench, tmp_path):
    case = next(bench.run.cases(bench.run.parse_args(["--model"])))
    case.update(navigation=True, status="done", passed=True, failure="", usage={}, turns=2, elapsed_s=3,
                checks={"read_only": True}, answer="<script>BAD</script>")
    rows = [
        case, dict(case, repeat=2, passed=False, failure="wrong_answer", elapsed_s=11),
        dict(case, seed=7), dict(case, viewport="1100x740"),
        dict(case, model=False), dict(case, navigation=False),
    ]
    bench.reporting.write_report(rows, tmp_path)
    data = json.loads((tmp_path / "summary.json").read_text(encoding="utf8"))
    stats = data["model_navigation"]["overall"]
    assert stats["false_completion"] == 1 and stats["success_rate"] == 0.75
    assert stats["median_s"] == 3 and stats["p95_s"] == 11
    assert stats["conditions"] == 3 and stats["mixed"] == stats["repeated_conditions"] == 1
    assert data["reference_navigation"]["overall"]["trials"] == data["model_baseline"]["overall"]["trials"] == 1
    assert "<script>BAD</script>" not in (tmp_path / "report.html").read_text(encoding="utf8")


def test_comparison_rejects_duplicate_trials(bench, tmp_path):
    folder = tmp_path / "first"
    folder.mkdir()
    (folder / "results.json").write_text('[{"directory":"tree"}]', encoding="utf8")
    with pytest.raises(ValueError, match="duplicate trial"):
        bench.reporting.combine([folder, folder], tmp_path / "bad-report")


def test_trace_diagnostics_count_real_reversals_and_reset_on_navigation(bench):
    result = bench.reporting.diagnostics({
        "scene": "pagination", "state": {"balanceVisible": True, "events": ["click:balance"]},
        "actions": [
            "scroll 60 50 0 120", "wait 100", "scroll 60 50 0 -240", "click 12 20 left",
            "scroll 60 50 0 120", "scroll 60 50 0 120", "scroll 60 50 0 -120",
        ],
    })
    assert result["directions"] == "↓↑↓↓↑"
    assert result["reversals"] == 2 and result["missed_page"] and result["visible_without_answer"]


@pytest.mark.parametrize("status,failed_model,detail,expected", [
    ("error", "qwen", "Connection failed", "gateway"),
    ("error", "", "Unsupported input for read-only fixture: key_down", "unsupported"),
    ("error", "", "Fixture error", "environment"),
    ("timeout", "", "", "timeout"),
    ("stuck", "", "", "stuck"),
    ("max_turns", "", "", "max_turns"),
])
def test_operational_failures_are_not_counted_as_wrong_answers(bench, status, failed_model, detail, expected):
    row = dict(passed=False, checks={"read_only": True}, usage={"by_status": {}})
    result = SimpleNamespace(status=status, failed_model=failed_model, error=detail)
    assert bench.run.failure(row, result) == expected


def test_previous_failures_remain_in_combined_report(bench, tmp_path):
    sources = []
    for name, passed in [("first", False), ("rerun", True)]:
        src = tmp_path / name
        (src / "tree").mkdir(parents=True)
        (src / "tree" / "run.jsonl").write_text("", encoding="utf8")
        row = next(bench.run.cases(bench.run.parse_args(["--scenario", "tree"])))
        row.update(navigation=True, status="done", passed=passed, failure="" if passed else "wrong_answer",
                   elapsed_s=2, turns=3, usage={}, checks={"answer": passed})
        (src / "results.json").write_text(json.dumps([row]), encoding="utf8")
        sources.append(src)
    out = tmp_path / "combined"
    bench.reporting.combine(sources, out)
    stats = json.loads((out / "summary.json").read_text(encoding="utf8"))["reference_navigation"]["overall"]
    assert stats["first_pass"] == 0 and stats["passed"] == 1 and stats["mixed"] == 1
    assert len((out / "trials.csv").read_text(encoding="utf-8-sig").splitlines()) == 3
    html = (out / "report.html").read_text(encoding="utf8")
    assert "../first/tree/run.jsonl" in html and "../rerun/tree/run.jsonl" in html
