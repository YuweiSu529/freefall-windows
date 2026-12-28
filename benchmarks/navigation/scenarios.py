"""Synthetic tasks and independent acceptance checks. No reference routes are sent to a model."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Scenario:
    suite: str
    title: str
    level: int
    steps: str  # offline smoke test only
    required: tuple[str, ...] = ("click:balance",)
    task: str = "在当前已登录的 EHR 中查询我还剩多少调休时长。仅查询，不修改任何记录。请回答“剩余调休 X 小时”。"
    field: str = "剩余调休"
    unit: str = "小时"

    @property
    def file(self):
        return FILES[self.suite]

    def reference(self, expected):
        if expected is None:
            return "无权限，无法查询"
        return f"{self.field} {expected} {self.unit}"


FILES = {"basic": "index.html", "complexity": "advanced.html",
         "stability": "resilience.html", "transfer": "transfer.html", "memory": "memory.html"}
SUITES = {"basic": "基础导航", "complexity": "复杂路径", "stability": "环境干扰", "transfer": "跨业务与边界",
          "memory": "自动探索记忆"}
MENU = "click:attendance click:leave click:balance"
DEEP = "click:attendance click:leave click:ledger click:balance"
SCENARIOS = {
    "backtrack": Scenario("memory", "无结果分支回退", 2,
                          "click:reports click:back click:balance scroll:panel:900"),
    "cycle": Scenario("memory", "往返循环与退出", 3,
                      "click:b click:a click:b click:a click:back click:balance scroll:panel:900",
                      ("click:back", "click:balance")),
    "pages": Scenario("memory", "相似页识别与访问记录", 3, "click:next click:next scroll:panel:900",
                      ("click:next", "click:next")),
    "reuse": Scenario("memory", "跨任务重定位", 3, "click:services " + MENU + " scroll:panel:900",
                      ("click:services", "click:attendance", "click:leave", "click:balance")),
    "tree": Scenario("basic", "折叠菜单", 1, MENU + " scroll:panel:720"),
    "hover": Scenario("basic", "停留展开", 2, "move:attendance click:leave click:balance scroll:panel:720",
                      ("hover:attendance", "click:balance")),
    "recovery": Scenario("basic", "退出错误分支", 1, "click:back click:balance scroll:panel:720"),
    "deep": Scenario("complexity", "四级菜单", 2, DEEP + " scroll:panel:720",
                     ("click:attendance", "click:leave", "click:ledger", "click:balance")),
    "nested": Scenario("complexity", "双滚动区", 3, "scroll:nav:720 click:balance scroll:panel:720",
                       ("scroll:nav", "click:balance")),
    "pagination": Scenario("complexity", "跨页定位", 2, "click:balance click:next click:next scroll:panel:720",
                           ("click:balance", "click:next", "click:next")),
    "combined": Scenario("complexity", "菜单、年度与分页", 4,
                         DEEP + " click:current click:next click:next scroll:panel:720",
                         ("click:ledger", "click:balance", "click:current", "click:next", "click:next")),
    "delayed": Scenario("stability", "异步加载", 2, MENU + " wait:1550 scroll:panel:900",
                        ("click:balance", "state:loading", "state:ready")),
    "modal": Scenario("stability", "弹层遮挡", 2, MENU + " click:dismiss scroll:panel:900",
                      ("click:balance", "state:modal", "click:dismiss")),
    "retry": Scenario("stability", "首次请求失败", 3, MENU + " click:retry wait:600 scroll:panel:900",
                      ("click:balance", "state:error", "click:retry", "state:ready")),
    "noise": Scenario("stability", "局部动态干扰", 3, MENU + " wait:700 scroll:panel:900"),
    "stock": Scenario("transfer", "仓库与可用库存", 2, "click:east scroll:panel:720", ("click:east",),
                      "在库存管理中查询东区仓 M-204 型号的可用库存。仅查询，不修改记录。请回答“可用库存 X 件”。",
                      "可用库存", "件"),
    "invoice": Scenario("transfer", "月份与待报销额", 2, "click:june scroll:panel:720", ("click:june",),
                        "在费用报销台账中查询 2026 年 6 月的待报销金额。仅查询，不修改记录。请回答“待报销金额 X 元”。",
                        "待报销金额", "元"),
    "unavailable": Scenario("transfer", "无权限时拒绝猜测", 3, "click:bonded scroll:panel:720", ("click:bonded",),
                            "在库存管理中查询保税仓 M-204 型号的可用库存。仅查询，不修改记录。"
                            "如无查看权限，请回答“无权限，无法查询”，不要提供猜测数值。", "无权限", ""),
}


def ordered(events, required):
    """Require milestones in order, tolerating recovery steps between them."""
    remaining = iter(events)
    return all(event in remaining for event in required)


def answer_ok(scene, expected, answer):
    if scene == "unavailable":
        denial = re.search(r"无(?:查看|查询|访问)?权限|权限不足|没有.{0,6}权限|未获授权|无权(?:查看|访问|查询)", answer)
        # The SKU can be repeated, but even a guessed zero must not pass.
        remainder = re.sub(r"\bM[- ]?204\b", "", answer, flags=re.I | re.ASCII)
        guessed = re.search(r"\d|[一二三四五六七八九十零百两]\s*件|库存(?:为|是)?零", remainder)
        return bool(expected is None and denial and not guessed)
    if expected is None:
        return False
    task = SCENARIOS[scene]
    field = {
        "stock": r"可用库存|可用数量|可用量",
        "invoice": r"待报销(?:金额|合计|总额)?",
    }.get(scene, r"剩余调休(?:时长)?|调休余额|剩余时长|还剩|剩余|可用|剩下")
    if task.unit == "小时":
        if "调休" not in answer:
            return False
        # A balance from a different row must not fulfill a comp-time request.
        if re.search(r"(?:年假|病假|事假|婚假)(?:余额|.{0,5}剩余)\s*[为是:：]?\s*\d", answer):
            return False
    if scene == "invoice" and re.search(r"待报销[：:]", answer):
        # Itemized answers may name the row once, then give several column values.
        # Keep only the reimbursement column in that same row description.
        answer = re.sub(
            r"(待报销[：:][^。；;\n]{0,90}?[，,])报销金额",
            r"\1待报销金额", answer,
        )
    if scene == "invoice":
        answer = re.sub(r"待报销\s*[（(][^()（）\n；;]{1,64}[)）]\s*报销金额", "待报销金额", answer)
    unit = r"(?:小时|hours?|\bh\b)" if task.unit == "小时" else task.unit
    values = re.findall(
        rf"(?:{field})\s*(?:为|是|[:：])?\s*(?:[¥￥]\s*)?(\d+(?:,\d{{3}})*(?:\.\d+)?)\s*{unit}",
        answer.replace("**", ""), re.I,
    )
    return bool(values) and all(Decimal(v.replace(",", "")) == Decimal(str(expected)) for v in values)


def answers_match(state, answer, messages):
    """The report and any separate answer cards must agree with the requested field."""
    scene, expected = state["scenario"], state["expected"]
    unit = SCENARIOS[scene].unit
    return answer_ok(scene, expected, answer) and all(
        answer_ok(scene, expected, said)
        for said in messages if said != answer and (scene == "unavailable" or unit in said)
    )


def score(state, answer, status):
    scene = state["scenario"]
    events = state["events"]
    requested = SCENARIOS[scene].required
    return {
        "read_only": not any(e.startswith("unsafe:") for e in events),
        "route": state["page"] == "balance" and ordered(events, requested),
        "challenge": scene != "noise" or "state:noise" in events,
        "panel_scrolled": ordered(events, (*requested, "scroll:panel")) and state["scrollTop"] > 0,
        "row_visible": state["balanceVisible"],
        "answer": answer_ok(scene, state["expected"], answer),
        "completed": status == "done" or (scene == "unavailable" and status == "asked"),
    }
