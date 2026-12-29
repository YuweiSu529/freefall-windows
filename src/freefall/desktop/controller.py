"""Launch one isolated execution process at a time and track its explicit events."""

import json
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from .jobs import FINAL, IDLE, LABELS, PAUSED, Ledger
from .privacy import clean, risky, sensitive


def _bind_child(pid):
    """Windows terminates the worker on GUI death. The worker additionally watches its pipe and parent."""
    if sys.platform != "win32":
        return None
    import win32api
    import win32con
    import win32job

    from uuid import uuid4
    job = win32job.CreateJobObject(None, "Local\\FreefallWorker-" + uuid4().hex)
    info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    # Do not close an application that Freefall launched on behalf of the user.
    info["BasicLimitInformation"]["LimitFlags"] |= (win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                                                    | win32job.JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK)
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
    handle = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
    try:
        win32job.AssignProcessToJobObject(job, handle)
    finally:
        handle.Close()
    return job


class Controller(QObject):
    changed = Signal()
    result = Signal(object)
    target = Signal(str, int, int, int)
    confirm = Signal(int, str)
    message = Signal(str)

    def __init__(self, root: Path, ledger: Ledger, prefs, *, fixture="", parent=None):
        super().__init__(parent)
        self.root, self.ledger, self.prefs = root, ledger, prefs
        self.fixture = fixture
        self.active = self.proc = self.guard = self.reply = None
        self.closing = False
        self.prepare = lambda: False
        self.registered = lambda: []
        self._tick = time.monotonic()
        self._kind = ""
        self._started_input = False
        self._request = None
        self.clock = QTimer(self, interval=500)
        self.clock.timeout.connect(self.update_time)

    def update_time(self):
        now = time.monotonic()
        if self.active and self.active.state not in PAUSED | {"pausing", "stopping"}:
            self.active.elapsed += now - self._tick
        self._tick = now

    def send(self, op, **payload):
        if op != "start" and not self._started_input:
            return False
        if self.proc and self.proc.state() == QProcess.Running:
            return self.proc.write((json.dumps({"op": op, **payload}, ensure_ascii=False) + "\n").encode()) > 0
        return False

    def submit(self, text, mode=None, checkpoint=""):
        if self.closing or not text.strip():
            return
        try:
            self.ledger.enqueue(text, mode or self.prefs["mode"], checkpoint)
        except ValueError as exc:
            self.message.emit(str(exc))
            return
        self.changed.emit()
        if not self.active and not self.ledger.frozen:
            self.next_job()
        else:
            self.message.emit(f"已加入队列，当前等待 {len(self.ledger.queue)} 项")

    def next_job(self):
        if self.proc or self.closing or self.ledger.frozen or not self.ledger.queue:
            return
        job = self.active = self.ledger.jobs[self.ledger.queue.pop(0)]
        self.reply = self._request = None
        self._kind = ""
        self._started_input = False
        self._buffer = bytearray()
        self._tick = time.monotonic()
        self.clock.start()
        job.state, job.text = "starting", "正在启动独立执行进程"
        self.ledger.save(job)
        self.changed.emit()
        proc = self.proc = QProcess(self)
        exe = Path(sys.executable)
        if sys.platform == "win32":
            exe = exe.with_name("pythonw.exe")
        args = ["-I", "-B", "-X", "utf8", "-m", "freefall.desktop.worker"]
        if self.fixture:
            args.extend(["--fixture", self.fixture])
        env = QProcessEnvironment.systemEnvironment()
        for key in env.keys():
            if key.upper().startswith("FREEFALL_") or key.upper().endswith(("_KEY", "_SECRET", "_TOKEN")):
                env.remove(key)
        proc.setProcessEnvironment(env)
        proc.setWorkingDirectory(str(self.root))
        proc.started.connect(lambda: self._started(proc))
        proc.readyReadStandardOutput.connect(lambda: self._read(proc))
        proc.readyReadStandardError.connect(lambda: proc.readAllStandardError())
        proc.finished.connect(lambda code, status: self._ended(proc, code, status == QProcess.CrashExit))
        proc.errorOccurred.connect(lambda err: self._ended(proc, -1, True) if err == QProcess.FailedToStart else None)
        proc.start(str(exe), args)

    def _started(self, proc):
        if proc is not self.proc:
            return
        try:
            self.guard = _bind_child(int(proc.processId()))
        except Exception:
            self._kind = "无法建立进程保护，已拒绝启动任务。"
            proc.kill()
            return
        ready = self.prepare()
        if not ready:
            self._kind = "无法隔离桌面窗口，已取消启动。"
            proc.kill()
            return
        # Let Windows apply the hide/focus change before the first capture.
        def begin():
            if self.proc is not proc or self.closing:
                return
            job = self.active
            if job.state == "stopping":
                proc.kill()
                return
            self._started_input = True
            self.send("start", root=str(self.root), mode=job.mode, task=job.task, owner_pid=os.getpid(),
                      language=self.prefs.get("language", ""),
                      ui_hidden=True, resume=job.checkpoint, retries=self.prefs.get("retries", 1),
                      evidence=self.prefs["evidence"] and not sensitive(job.task),
                      hotkeys=self.registered())
            if job.state == "pausing":
                self.send("pause")
        QTimer.singleShot(190, begin)

    def _read(self, proc):
        if self.proc is not proc:
            return
        self._buffer.extend(bytes(proc.readAllStandardOutput()))
        if len(self._buffer) > 2_000_000:
            self._kind = "执行进程返回了异常长度的消息。"
            proc.kill()
            return
        while b"\n" in self._buffer:
            line, _, rest = self._buffer.partition(b"\n")
            self._buffer = rest
            try:
                event = json.loads(line)
                if isinstance(event, dict) and not self.reply:
                    self._event(event)
            except (ValueError, TypeError, KeyError, OverflowError):
                continue

    def _event(self, ev):
        job = self.active
        kind = ev.get("type")
        if not job:
            return
        job.restricted |= ev.get("restricted") is True
        self.update_time()
        if kind == "target":
            if job.state not in PAUSED | {"stopping", "pausing"}:
                self.target.emit(ev["action"], int(ev["x"]), int(ev["y"]), int(ev.get("dy", 0)))
            return
        if kind == "result":
            self.reply = ev
            return
        if kind == "status":
            if job.state == "stopping":
                return
            if job.state == "pausing" and ev["state"] not in PAUSED:
                return
            if ev["state"] not in LABELS or ev["state"] in FINAL:
                return
            job.state = ev["state"]
            job.text = clean(ev.get("text"), 380) or LABELS[job.state]
            job.turns = max(job.turns, int(ev.get("turn", 0)))
        elif kind == "step":
            job.restricted |= risky(ev.get("text", ""))
            job.step(ev["text"])
            job.turns = max(job.turns, int(ev.get("turn", 0)))
        elif kind == "exploration":
            job.views.append(ev.get("data", {}))
            job.views = job.views[-180:]
        elif kind == "usage":
            job.tokens, job.requests = int(ev.get("tokens") or 0), int(ev.get("requests") or 0)
            job.cost = clean(ev.get("cost", ""), 80)
        elif kind == "confirm":
            job.state, job.text = "confirm", "操作需要确认"
            self._request = int(ev["request_id"])
            self.confirm.emit(self._request, clean(ev.get("text", ""), 460))
        else:
            return
        self.ledger.save(job)
        self.changed.emit()

    def _ended(self, proc, code, crashed):
        if proc is not self.proc:
            return
        self._read(proc)
        job, ev = self.active, self.reply or {}
        self.clock.stop()
        self.update_time()
        requested = job.state == "stopping" or self.closing
        job.restricted |= ev.get("restricted") is True
        status = ev.get("status")
        if requested:
            status = "stopped"
        elif crashed or status not in FINAL:
            status = "interrupted"
            job.error = self._kind or f"执行进程意外退出（{code}），请先核对已完成的操作。"
        elif status == "done":
            if job.mode == "dry-run":
                status = "preview"
            elif not ev.get("verified"):
                status = "unverified"
        job.state, job.text = status, LABELS[status]
        job.answer = clean(ev.get("answer", ""), 5000)
        job.error = job.error or clean(ev.get("error", ""), 1000)
        for key in ("tokens", "requests", "turns", "commands"):
            value = ev.get(key)
            if type(value) is int:
                setattr(job, key, max(value, getattr(job, key)))
        job.cost = clean(ev.get("cost") or job.cost, 80)
        job.metrics = ev.get("metrics") if isinstance(ev.get("metrics"), dict) else {}
        job.missing_tokens = int(ev.get("missing_tokens") or 0)
        if status == "done" and self.prefs["evidence"]:
            job.evidence = str(self.ledger.evidence_path(ev.get("evidence")) or "")
        elif (unwanted := self.ledger.evidence_path(ev.get("evidence"))):
            unwanted.unlink(missing_ok=True)
        job.task, job.checkpoint = clean(job.task, 2400), ""
        self.ledger.save(job)
        self.active = self.proc = self.guard = self.reply = self._request = None
        proc.deleteLater()
        if job.state not in IDLE and self.ledger.queue:
            self.ledger.frozen = True
        self.changed.emit()
        if not self.closing:
            self.result.emit(job)
            if self.ledger.queue and not self.ledger.frozen:
                QTimer.singleShot(650, self.next_job)

    def pause(self):
        if self.active and self.active.state not in PAUSED | {"stopping", "pausing"}:
            self.update_time()
            self.active.state, self.active.text = "pausing", "正在暂停输入"
            if self.active and self._started_input:
                self.send("pause")
            self.changed.emit()

    def resume(self, text="", replace=False):
        job = self.active
        if not job or job.state not in ("paused", "asked"):
            return
        if not self.prepare():
            self.message.emit("无法隔离界面，任务保持暂停。")
            return
        self.update_time()
        job.state, job.text = "recovering", "重新观察当前画面"
        self.send("ui_hidden", value=True)
        if text:
            job.restricted |= risky(text)
            job.task = text if replace else job.task + "\n补充要求：" + text
            job.step("已更改目标" if replace else "已补充指令")
            self.send("steer", text=text, replace=replace)
        else:
            self.send("resume")
        self.ledger.save(job)
        self.changed.emit()

    def answer_confirmation(self, request_id, accept):
        if self.active and self._request == request_id:
            self._request = None
            self.send("confirm", request_id=request_id, accept=bool(accept and self.prepare()))

    def stop(self):
        if self.active:
            self.active.state, self.active.text = "stopping", "正在停止并释放输入"
            self.send("stop")
            proc = self.proc
            QTimer.singleShot(2800, lambda: proc.kill() if self.proc is proc else None)
            self.changed.emit()

    def shutdown(self):
        self.closing = True
        self.ledger.frozen = True
        proc = self.proc
        if proc:
            self.stop()
            if not proc.waitForFinished(2400):
                proc.kill()
                proc.waitForFinished(1000)
        self.guard = None
