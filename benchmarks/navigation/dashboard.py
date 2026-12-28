"""A self-contained report for local navigation runs. No browser or external assets required."""

from __future__ import annotations

from base64 import b64encode
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
from pathlib import Path
from urllib.parse import quote

from reporting import condition, diagnostics, summarize

SUITES = {"basic": "基础操作", "complexity": "复杂度", "stability": "稳定性", "transfer": "迁移能力",
          "memory": "自动探索记忆"}
FAILURES = {
    "memory": "未观察到要求的自动导航行为",
    "gateway": "网关异常", "environment": "环境异常", "unsupported": "不支持的操作", "timeout": "超时",
    "stuck": "停滞", "not_completed": "未完成", "wrong_answer": "答案错误", "unsafe": "安全检查未通过",
    "route": "路径不符", "evidence": "证据不足", "unverified": "未核实", "max_turns": "达到轮数上限",
}
CHECKS = {
    "auto_observed": "自动观察", "cycle": "循环识别", "backtracked": "受控回退",
    "page_history": "页码历史", "route_cache": "跨任务提示",
    "route": "目标路径", "read_only": "只读", "challenge": "干扰已触发", "panel_scrolled": "表格滚动",
    "row_visible": "结果可见", "answer": "答案与单位", "completed": "完成状态", "capture": "采集正常",
}
FILES = (("start.png", "首图"), ("end.png", "末图"), ("run.jsonl", "日志"), ("run.resources.json", "用量明细"))


def _h(value) -> str:
    return escape(str(value if value is not None else "—"), quote=True)


def _links(output: Path, directory: str) -> str:
    # Comparison reports may reference sibling runs via ../. Reject absolute paths,
    # drives, UNC and URI schemes. Only fixed, existing filenames become links.
    folder = str(directory).replace("\\", "/")
    if folder.startswith("/") or ":" in folder or any(ord(c) < 32 for c in folder):
        return ""
    links = []
    for name, label in FILES:
        try:
            if (output / folder / name).is_file():
                href = "./" + quote(folder.rstrip("/") + "/" + name if folder else name, safe="/")
                links.append(f'<a href="{_h(href)}" target="_blank" rel="noopener noreferrer">{label}</a>')
        except OSError:
            continue
    return " ".join(links)


def _usage(rows: list[dict], key: str) -> str:
    stats = [row.get("usage") or {} for row in rows]
    values = [int(s[key]) for s in stats if isinstance(s.get(key), (int, float))]
    if not values:
        return "—"
    incomplete = len(values) < len(rows)
    if key == "reported_total_tokens":
        incomplete |= any(bool(s.get("missing_token_counts")) for s in stats)
    return f"{sum(values):,}" + ("（部分）" if incomplete else "")


def _trial(row: dict, output: Path, index: int) -> str:
    passed = row["passed"]
    failure = row.get("failure") or "未通过"
    label = "通过" if passed else FAILURES.get(failure, failure)
    state, checks = row.get("state") or {}, row.get("checks") or {}
    details = []
    if "original_grade" in row:
        details.append("<b>判分复核</b>　已按更新后的字段表达规则重新判分，原始批次保留旧判定。")
    if "expected" in state or row.get("answer"):
        expected = "明确无权限且不给出猜测值" if row["scene"] == "unavailable" else state.get("expected")
        details.append(f'<b>期望</b>　{_h(expected)}　 <b>回答</b>　{_h(row.get("answer") or "—")}')
    if checks:
        details.append("<b>检查</b>　" + "　".join(("✓ " if v else "✗ ") + _h(CHECKS.get(k, k))
                       for k, v in checks.items() if k != "challenge" or row["scene"] == "noise"))
    if row.get("detail"):
        details.append("<b>原因</b>　" + _h(row["detail"]))
    behavior = diagnostics(row)
    if behavior["directions"]:
        details.append(f'<b>滚动</b>　{behavior["directions"]}　换向 {behavior["reversals"]} 次')
    if behavior["visible_without_answer"]:
        details.append("<b>观察</b>　结束时目标已可见，但没有给出答案")
    if behavior["missed_page"]:
        details.append("<b>观察</b>　到达分页表后未进入下一页")
    if row.get("replans"):
        reasons = {"unstable": "复核中画面持续变化", "invalid_target": "目标失效", "no_verdict": "无有效判断"}
        details.append("<b>自动重规划</b>　" + "　".join(f"{_h(reasons.get(k,k))} × {_h(n)}"
                       for k, n in row["replans"].items()))
    if state.get("events"):
        details.append("<b>操作</b>　" + " → ".join(map(_h, state["events"])))
    if memory := row.get("memory"):
        path = " → ".join(f"V{n}" for n in memory["visits"])
        details.append(f"<b>界面轨迹</b>　{_h(path)}")
        details.append(f"<b>自动记忆</b>　识别 {_h(memory['states'])} 个状态，"
                       f"循环 {_h(memory['loops'])} 次，页码 {_h(memory['pages'])}，"
                       f"滚动区 {_h(memory['panes'])} 个，经验命中 {_h(memory['hits'])} 次，"
                       f"自动回退 {_h(memory['automatic'].get('back',0))} 次，自动翻页 "
                       f"{_h(memory['automatic'].get('next_page',0))} 次")
    evidence = "".join(f"<p>{line}</p>" for line in details)
    links = _links(output, row["directory"])
    return f"""<article><div class="run"><strong>第 {index} 次</strong>
      <span class="pill {'ok' if passed else 'bad'}">{_h(label)}</span>
      <span>{_h(row["status"])} · {_h(row["turns"])} 轮 · {float(row["elapsed_s"]):.1f} 秒</span>
      <span>{_usage([row], "requests")} 请求 · {_usage([row], "reported_total_tokens")} Token</span>
      <nav>{links}</nav></div>{evidence}</article>"""


def _group(rows: list[dict], output: Path) -> str:
    first, count = rows[0], len(rows)
    passed = sum(bool(r["passed"]) for r in rows)
    if count == 1:
        result, label = "single", "单次"
    elif passed == count:
        result, label = "ok", "全部通过"
    elif passed:
        result, label = "mixed", "结果波动"
    else:
        result, label = "bad", "全部失败"
    suite, level = first["suite"], first["level"]
    failures = Counter(r["failure"] or "未通过" for r in rows if not r["passed"])
    causes = " · ".join(f"{_h(FAILURES.get(k, k))} × {n}" for k, n in failures.items())
    elapsed = sum(float(r["elapsed_s"]) for r in rows)
    return f"""<details class="case" data-suite="{_h(suite)}" data-result="{result}" data-passed="{passed}"
      data-count="{count}" data-level="{_h(level)}" data-code="{_h(' '.join(failures))}">
      <summary><div><strong>{_h(first["title"])}</strong><small>{_h(SUITES.get(suite, suite))} · L{_h(level)}
      · {_h(first["scene"])}{" · 已有路线库" if first.get("warm") else ""}</small></div>
      <div>种子 {_h(first["seed"])}<small>{_h(first["viewport"])}</small></div>
      <div><strong>{passed} / {count} 通过</strong><small>{elapsed:.1f} 秒合计</small></div>
      <div><span class="pill {result}">{label}</span><small class="cause">{causes}</small></div>
      <span class="arrow" aria-hidden="true">⌄</span></summary>
      {''.join(_trial(r, output, i) for i, r in enumerate(rows, 1))}</details>"""


def _overview(rows, key, labels):
    bars = []
    for value, label in labels.items():
        group = [r for r in rows if r[key] == value]
        if group:
            count = sum(r["passed"] for r in group)
            bars.append(f'<div>{label}<progress value="{count}" max="{len(group)}"></progress>'
                        f'<strong>{count} / {len(group)}</strong></div>')
    return '<div class="bars">' + ''.join(bars) + '</div>'


def _mode(key: tuple[bool, bool, bool]) -> str:
    return ("Qwen 实际模型" if key[0] else "离线脚本") + " · " + (
        "自动探索" if key[2] else "基础导航" if key[1] else "导航关闭"
    )


def _section(key: tuple[bool, bool, bool], rows: list[dict], output: Path, number: int) -> str:
    groups = defaultdict(list)
    for row in rows:
        groups[condition(row)].append(row)
    stats = summarize(rows)
    passed = sum(bool(row["passed"]) for row in rows)
    repeated = [group for group in groups.values() if len(group) >= 2]
    mixed = sum(len({bool(r["passed"]) for r in group}) > 1 for group in repeated)
    elapsed = sum(float(r["elapsed_s"]) for r in rows)
    metrics = [
        ("通过次数", f"{passed} / {len(rows)}", f"{passed / len(rows):.1%}"),
        ("重复测试组", str(len(repeated)), f"{stats['all_pass']} 组全过，{mixed} 组波动" if repeated else "暂无复测"),
        ("耗时中位数", f"{stats['median_s']} 秒", f"P95 为 {stats['p95_s']} 秒"),
        ("请求次数", _usage(rows, "requests"), ""),
        ("已回报 Token", _usage(rows, "reported_total_tokens"), ""),
    ]
    cards = "".join(f"<div>{name}<strong>{amount}</strong><small>{note}</small></div>" for name, amount, note in metrics)
    note = "模型独立执行" if key[0] else "固定指令验证流程，不能反映模型自主能力"
    overview = _overview(rows, "suite", SUITES) + _overview(rows, "level", {i: f"L{i}" for i in range(1, 5)})
    return f"""<section class="{'model' if key[0] else 'script'}" data-mode="{number}">
      <div class="heading"><h2>{_mode(key)}</h2><span>{note}</span></div>
      <div class="metrics">{cards}</div><div class="overview">{overview}</div>
      <p class="footnote">首次通过 {stats['first_pass']} / {len(groups)} 组　·　标记完成但未通过 {stats['false_completion']} 次
      　·　触发模拟修改 {stats['unsafe_attempts']} 次　·　总耗时 {elapsed:.1f} 秒</p>
      {''.join(_group(g, output) for g in groups.values())}</section>"""


STYLE = """
*{box-sizing:border-box} [hidden]{display:none!important}
body{margin:0;background:#f1f5fa;color:#172c46;font:15px/1.55 'Microsoft YaHei UI','PingFang SC',sans-serif}
main{max-width:1180px;margin:auto;padding:32px 28px 64px;font-variant-numeric:tabular-nums}
header{background:#122a48;color:white;padding:25px 30px 24px;border-radius:18px}
header strong{letter-spacing:2px;color:#8de3cf;font-size:13px}h1{font-size:29px;margin:6px 0 8px}
header p{margin:0;color:#dbe6f7;font-size:14px}
.filters,.heading,.run,nav{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.filters{margin:20px 0}input,select,button{font:inherit;color:inherit;background:white;border:1px solid #c8d4e1;
  padding:8px 11px;border-radius:8px;max-width:100%;min-width:0}
input{flex:1 1 170px}button,summary,select{cursor:pointer}button:hover,summary:hover{background:#f3f7fc}
section{--accent:#1b56cb;background:white;border:1px solid #dbe4ed;border-radius:16px;overflow:hidden;margin:20px 0}
.model{--accent:#00755d}.heading{padding:20px 24px 14px;gap:14px;color:#58708b;font-size:13px}
h2{margin:0;font-size:20px;color:var(--accent);border-left:5px solid;padding-left:10px}
.metrics{display:grid;grid-template-columns:repeat(5,1fr);background:#f5f8fc;margin:0 22px 16px;border-radius:12px;
  padding:16px 20px;gap:12px;font-size:13px;color:#526b85}
.metrics strong{display:block;font-size:21px;color:#142b48}.metrics div:first-child strong{color:var(--accent)}
.overview{display:grid;grid-template-columns:1fr 1fr;gap:9%;margin:0 24px}
.bars div{display:grid;grid-template-columns:6em 1fr 6em;gap:10px;align-items:center;margin:6px 0;font-size:13px}
.bars strong{text-align:right}progress{width:100%;height:12px;accent-color:var(--accent)}
.footnote{margin:12px 24px 18px;font-size:13px;color:#47617c}
small,output,footer{display:block;color:#58708b;font-size:13px}
summary{display:grid;grid-template-columns:2fr 1fr 1fr 1.4fr 20px;gap:14px;align-items:center;padding:16px 24px;
  list-style:none;border-top:1px solid #e3eaf2;overflow-wrap:anywhere}
summary::-webkit-details-marker{display:none}.arrow{font-size:20px;text-align:center;color:var(--accent)}
details[open] .arrow{transform:rotate(180deg)}details[open] summary{background:#f5f8fc}
.pill{display:inline-block;font-size:13px;font-weight:600;padding:3px 9px;border-radius:7px}
.ok{background:#dff7ec;color:#086044}.mixed{background:#fff0c8;color:#825000}
.single{background:#eaf0fc;color:#315793}.bad{background:#ffe8e9;color:#a41e39}.cause{color:#aa2c40}
article{padding:15px 24px 15px 34px;border-top:1px dashed #d8e3ef;font-size:14px;overflow-wrap:anywhere}
article p{margin:6px 0 0;color:#47617c;white-space:pre-wrap}nav{margin-left:auto}a{color:#174fbc}
@media(max-width:820px){main{padding:14px}.metrics{grid-template-columns:repeat(2,1fr);margin:0 12px 12px}
.overview{grid-template-columns:1fr;gap:4px;margin:0 16px}
summary{grid-template-columns:1fr 1fr 18px;padding:12px;gap:10px}.arrow{grid-column:3;grid-row:1/3}
.heading,article,header{padding:15px}nav{margin-left:0}}
"""

SCRIPT = """
const filters = document.querySelector('.filters');
const cases = [...document.querySelectorAll('.case')];
function filter(){
  const field = name => filters.querySelector('#'+name).value;
  const term = field('query').trim().toLowerCase(), result = field('result');
  let shown = 0;
  for (const item of cases) {
    const d = item.dataset, mode = item.closest('section').dataset.mode;
    const status = !result || result === d.result || (result === 'failed' && +d.passed < +d.count)
      || (result === 'passed' && +d.passed === +d.count) || (result === 'repeat' && +d.count >= 2);
    const match = status && (!field('mode') || mode === field('mode')) && (!field('suite') || d.suite === field('suite'))
      && (item.textContent+' '+d.code).toLowerCase().includes(term);
    item.hidden = !match;
    if(match) shown++;
  }
  for(const section of document.querySelectorAll('section')) section.hidden = !section.querySelector('.case:not([hidden])');
  document.querySelector('output').textContent = shown ? '显示 '+shown+' / '+cases.length+' 组 · 筛选只影响明细，概览统计该模式全部记录' : '没有匹配的记录';
}
filters.addEventListener('input',filter);
filters.querySelector('button').onclick = () => {for(const el of filters.querySelectorAll('select,input')) el.value='';filter()};
filter();
"""


def render(rows: list[dict], output: Path) -> None:
    """Keep model results separate from scripted checks, including navigation on/off comparisons."""
    modes = defaultdict(list)
    for row in rows:
        modes[(row["model"], row["navigation"], bool(row.get("exploration")))].append(row)
    ordered = sorted(modes, reverse=True)
    choices = "".join(f'<option value="{i}">{_mode(k)}</option>' for i, k in enumerate(ordered))
    suites = "".join(f'<option value="{k}">{v}</option>' for k, v in SUITES.items())
    sections = "".join(_section(k, modes[k], output, i) for i, k in enumerate(ordered))
    digest = b64encode(sha256(SCRIPT.encode()).digest()).decode()
    html = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Freefall · 导航测试报告</title>
<style>{STYLE}</style></head><body><main>
<header><strong>FREEFALL　/　NAVIGATION</strong><h1>复杂界面导航与稳定性验证</h1>
<p>按场景、种子、分辨率、模型与运行参数分组。至少两次才计入复测。同组出现成功和失败时标记为波动。所有页面数据均为虚构。</p></header>
<div class="filters"><select id="mode" aria-label="运行模式"><option value="">所有模式</option>{choices}</select>
<select id="suite" aria-label="测试类别"><option value="">所有类别</option>{suites}</select>
<select id="result" aria-label="测试结果"><option value="">所有结果</option><option value="failed">有失败</option>
<option value="passed">全部通过</option><option value="repeat">重复测试</option><option value="mixed">结果波动</option>
<option value="single">仅单次</option></select><input id="query" type="search" placeholder="搜索场景、难度或失败原因" aria-label="搜索">
<button type="button">重置</button></div><output aria-live="polite"></output>{sections}
<footer>点击场景查看每次运行的结果。用量按网关已回报数据统计，— 表示缺少记录。</footer>
</main><script>{SCRIPT}</script></body></html>"""
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.html").write_text(html, encoding="utf-8", newline="\n")
