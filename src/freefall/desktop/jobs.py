"""Single-owner task ledger. Pending commands never survive an application restart."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4

from ..brain.navigation import needs_answer
from .privacy import clean, risky, sensitive

LABELS = {
    "idle": "就绪", "queued": "排队中", "starting": "正在启动", "planning": "规划中", "running": "执行中",
    "pausing": "暂停中", "paused": "已暂停", "waiting": "等待中", "asked": "需要协助", "confirm": "需要确认",
    "recovering": "恢复中", "stopping": "停止中", "stopped": "已停止", "interrupted": "意外中断",
    "done": "已完成", "partial": "部分完成", "unverified": "结果未核实", "error": "执行失败",
    "timeout": "执行超时", "stuck": "未能继续", "max_turns": "达到轮次上限", "cancelled": "已取消",
    "preview": "预演结束",
}
FINAL = {"stopped", "interrupted", "done", "partial", "unverified", "error", "timeout",
         "stuck", "max_turns", "cancelled", "preview"}
PAUSED = {"paused", "asked", "confirm"}
IDLE = {"done", "preview"}


def clock_text(seconds):
    m, s = divmod(max(0, int(seconds)), 60)
    h, m = divmod(m, 60)
    return (f"{h:02}:" if h else "") + f"{m:02}:{s:02}"


@dataclass
class Job:
    task: str
    mode: str = "live"
    id: str = field(default_factory=lambda: uuid4().hex)
    state: str = "queued"
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    elapsed: float = 0.0
    text: str = "等待执行"
    answer: str = ""
    error: str = ""
    evidence: str = ""
    tokens: int = 0
    requests: int = 0
    cost: str = ""
    metrics: dict = field(default_factory=dict)
    missing_tokens: int = 0
    turns: int = 0
    commands: int = 0
    steps: list = field(default_factory=list)
    views: list = field(default_factory=list)
    restricted: bool = False
    checkpoint: str = ""

    def __post_init__(self):
        self.restricted |= risky(self.task) or clean(self.task, 12000) != self.task

    @property
    def title(self):
        return clean(self.task, 120).replace("\n", " ")

    @property
    def can_resume(self):
        return (self.mode == "live" and self.state in FINAL - IDLE - {"cancelled"}
                and not self.restricted and needs_answer(self.task) and not sensitive(self.answer))

    def step(self, text):
        text = clean(text, 250)
        if text:
            self.steps.append([clock_text(self.elapsed), text])
            self.steps = self.steps[-250:]

    def resume_text(self):
        lines = [s[1] for s in self.steps[-12:]]
        if self.views:
            latest = self.views[-1]
            lines.append(f"前次探索到界面 V{latest.get('state', '?')}，已查看页码 {latest.get('seen_pages', [])}。")
        return "\n".join([*lines, self.answer[:450], self.error[:300]]).strip() or "上次任务未完成，先核对当前画面。"

    def record(self):
        data = asdict(self)
        data.update(task=clean(self.task, 2400), text=clean(self.text, 300), answer=clean(self.answer, 5000),
                    error=clean(self.error, 1000), checkpoint="")
        if data["task"] != self.task:
            data["restricted"] = True
        return json.dumps(data, ensure_ascii=False)


class Ledger:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.path = self.root / ".scratch" / "desktop"
        self.path.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path / "history.sqlite", timeout=2)
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, updated REAL, data TEXT)")
        self.db.execute("CREATE INDEX IF NOT EXISTS recent ON jobs(updated)")
        self.db.commit()
        self.jobs: dict[str, Job] = {}
        self.queue: list[str] = []
        self.frozen = False
        for key, data in self.db.execute("SELECT id,data FROM jobs ORDER BY updated DESC").fetchall():
            try:
                job = Job(**json.loads(data))
                if job.id != key:
                    continue
            except (TypeError, ValueError):
                continue
            self.jobs[key] = job
            if job.state not in FINAL:
                job.error = ("上次退出前尚未开始，已移出执行队列。" if job.state == "queued"
                             else "上次会话未正常结束。请检查当前画面和已经完成的操作。")
                job.state = "interrupted"
                self.save(job)

    def save(self, job):
        job.updated = time.time()
        self.jobs[job.id] = job
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO jobs VALUES (?,?,?)", (job.id, job.updated, job.record()))

    def enqueue(self, text, mode, checkpoint=""):
        if not text.strip() or len(text) > 12000 or mode not in ("live", "dry-run"):
            raise ValueError("请填写 1 至 12000 字的任务，并选择执行模式。")
        job = Job(text.strip(), mode, checkpoint=checkpoint)
        self.save(job)
        self.queue.append(job.id)
        return job

    def move(self, key, delta):
        if key in self.queue:
            i = self.queue.index(key)
            j = max(0, min(i + delta, len(self.queue)-1))
            self.queue.insert(j, self.queue.pop(i))

    def cancel(self, key):
        if key in self.queue:
            self.queue.remove(key)
            job = self.jobs[key]
            job.state, job.text = "cancelled", "已取消排队"
            job.task = clean(job.task, 2400)
            self.save(job)

    def history(self):
        return sorted((j for j in self.jobs.values() if j.state in FINAL), key=lambda j: j.updated, reverse=True)

    def evidence_path(self, path):
        if not path:
            return None
        folder = self.path / "evidence"
        p = Path(path)
        try:
            if (re.fullmatch(r"[a-f0-9]{32}\.png", p.name) and folder.resolve() == folder.absolute()
                    and p.resolve().parent == folder.absolute() and not p.is_symlink() and p.is_file()):
                return p
        except (OSError, RuntimeError):
            pass
        return None

    def remove(self, job, *, image_only=False):
        if job.state not in FINAL:
            return
        if path := self.evidence_path(job.evidence):
            path.unlink(missing_ok=True)
        job.evidence = ""
        if image_only:
            self.save(job)
            return
        with self.db:
            self.db.execute("DELETE FROM jobs WHERE id=?", (job.id,))
        self.jobs.pop(job.id, None)

    def prune(self, days):
        cutoff = time.time() - 86400 * days
        for job in self.history():
            if job.updated < cutoff:
                self.remove(job)

    def routes(self, clear=False):
        path = self.root / ".scratch" / "data" / "navigation.sqlite"
        if not path.is_file():
            return []
        db = sqlite3.connect(path, timeout=1)
        try:
            with db:
                if clear:
                    db.execute("DELETE FROM nav_routes")
                return db.execute(
                    "SELECT confirmations, saved_at, target IS NOT NULL FROM nav_routes "
                    "WHERE saved_at > ? ORDER BY saved_at DESC", (time.time()-30*86400,),
                ).fetchall()
        finally:
            db.close()

    def close(self):
        self.db.close()
