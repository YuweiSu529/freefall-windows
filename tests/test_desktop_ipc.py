"""End-to-end Qt/QProcess tests using a disposable ledger and synthetic workers only."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from freefall.desktop.controller import Controller  # noqa: E402
from freefall.desktop.jobs import Ledger  # noqa: E402
from freefall.desktop.preferences import DEFAULTS  # noqa: E402


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows worker lifecycle")


def wait_for(predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while not predicate():
        QCoreApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        if time.monotonic() > deadline:
            pytest.fail(f"Desktop worker did not reach the expected state within {timeout}s")
        time.sleep(0.01)


def pump(seconds):
    start = time.monotonic()
    wait_for(lambda: time.monotonic() - start >= seconds, timeout=seconds + 2)


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    if application.platformName() != "offscreen":
        pytest.skip("Requires Qt offscreen rendering")
    return application


@pytest.fixture
def desktop(app, tmp_path):
    db = Ledger(tmp_path)
    controller = Controller(tmp_path, db, copy.deepcopy(DEFAULTS), fixture="normal")
    controller.prepare = lambda: True
    results, observed = [], []
    controller.result.connect(results.append)
    event = controller._event

    def record(message):
        observed.append(message)
        event(message)

    controller._event = record
    try:
        yield controller, results, observed
    finally:
        controller.shutdown()
        pump(0.03)
        db.close()


def test_normal_then_preview_are_separate_processes_and_usage_is_persisted(desktop):
    controller, results, observed = desktop
    controller.submit("测试查询")
    controller.submit("再预演一次", mode="dry-run")
    assert controller.active and len(controller.ledger.queue) == 1
    wait_for(lambda: len(results) == 2, timeout=32)
    assert [job.state for job in results] == ["done", "preview"]
    assert len({m["worker_pid"] for m in observed if "worker_pid" in m}) == 2
    assert any(m["type"] == "target" and m["action"] == "scroll" for m in observed)
    assert all("13.5" in job.answer for job in results)
    assert all(job.steps and job.turns == 4 and job.commands == 4 and job.elapsed > 0 for job in results)
    assert all(job.tokens == 0 and job.requests == 0 and not job.evidence for job in results)
    assert any(m["type"] == "usage" for m in observed)
    assert not controller.active and not controller.proc and not controller.ledger.queue
    assert len(controller.ledger.history()) == 2


def test_question_and_steering_resume_in_the_original_worker(desktop):
    controller, results, observed = desktop
    controller.fixture = "ask"
    controller.submit("查看年假")
    wait_for(lambda: controller.active is not None and controller.active.state == "asked")
    assert "年度" in controller.active.text
    controller.resume("改为查询调休", replace=True)
    wait_for(lambda: results)
    assert len([ev for ev in observed if "worker_pid" in ev]) == 1
    assert results[0].task == "改为查询调休" and results[0].state == "done"
    assert "13.5" in results[0].answer


def test_confirmation_must_match_and_denial_freezes_the_queue(desktop):
    controller, results, observed = desktop
    controller.fixture = "confirm"
    prompts = []
    controller.confirm.connect(lambda request, text: prompts.append((request, text)))
    controller.submit("查询余额")
    controller.submit("后续测试")
    wait_for(lambda: prompts)
    key, label = prompts[0]
    assert label and controller.active.state == "confirm"
    controller.answer_confirmation(key + 1, True)
    pump(0.12)
    assert controller.active.state == "confirm" and not results
    controller.answer_confirmation(key, False)
    wait_for(lambda: results)
    assert results[0].state == "stopped" and not results[0].steps
    assert controller.ledger.frozen and len(controller.ledger.queue) == 1
    assert not any(e["type"] == "step" for e in observed)


@pytest.mark.parametrize(("mode", "expected"), [("crash", "interrupted"), ("unverified", "unverified")])
def test_failure_does_not_start_the_next_job_or_restart_it_after_relaunch(desktop, mode, expected):
    controller, results, observed = desktop
    controller.fixture = mode
    controller.submit("测试异常退出")
    controller.submit("不可自动开始")
    pending = controller.ledger.queue[0]
    wait_for(lambda: results)
    pump(0.85)
    assert results[0].state == expected and results[0].error
    assert controller.ledger.frozen and controller.ledger.queue == [pending]
    assert len([m for m in observed if "worker_pid" in m]) == 1
    reopened = Ledger(controller.root)
    try:
        assert reopened.jobs[pending].state == "interrupted" and reopened.queue == []
    finally:
        reopened.close()


def test_long_job_pause_excludes_elapsed_time_and_stop_disarms_queue(desktop):
    controller, results, observed = desktop
    controller.fixture = "slow"
    controller.submit("测试长等待")
    controller.submit("等候下一次明确操作")
    wait_for(lambda: controller.active is not None and controller.active.state == "waiting")
    controller.pause()
    wait_for(lambda: controller.active is not None and controller.active.state == "paused")
    elapsed = controller.active.elapsed
    count = len(observed)
    pump(1.7)  # longer than the old CLI auto-resume interval
    assert controller.active.state == "paused" and controller.active.elapsed == elapsed
    assert not [ev for ev in observed[count:] if ev["type"] in ("step", "target")]
    controller.resume()
    wait_for(lambda: controller.active is not None and controller.active.state == "waiting")
    controller.stop()
    wait_for(lambda: results, timeout=5)
    assert results[0].state == "stopped" and not controller.active and not controller.proc
    assert controller.ledger.frozen and len(controller.ledger.queue) == 1


def test_terminating_the_gui_process_ends_both_the_launcher_and_the_actual_worker(tmp_path):
    # No widgets are shown. The test owns the child application; this deliberately
    # bypasses its shutdown handlers to exercise the job and pipe watchdogs.
    import win32api
    import win32con
    import win32event

    script = """
import json, os, sys
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from freefall.desktop.controller import Controller
from freefall.desktop.jobs import Ledger
from freefall.desktop.preferences import DEFAULTS
app = QApplication([])
root = Path(sys.argv[1])
c = Controller(root, Ledger(root), DEFAULTS, fixture="slow")
c.prepare = lambda: True
event = c._event
def record(msg):
    event(msg)
    if 'worker_pid' in msg:
        (root / 'owned-pids.json').write_text(json.dumps([int(c.proc.processId()), msg['worker_pid']]))
c._event = record
c.submit('synthetic long job')
c.submit('must not run')
death = QTimer()
death.setInterval(20)
death.timeout.connect(lambda: os._exit(73) if (root / "exit-test").is_file() else None)
death.start()
QTimer.singleShot(20000, lambda: os._exit(79))
sys.exit(app.exec())
"""
    process = subprocess.Popen(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", script, str(tmp_path)],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        creationflags=subprocess.CREATE_NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    # When using a venv, the child above can itself be a redirector.
    handles = []
    try:
        deadline = time.monotonic() + 15
        record = tmp_path / "owned-pids.json"
        while not record.exists() and time.monotonic() < deadline and process.poll() is None:
            time.sleep(0.05)
        assert record.exists(), f"GUI fixture failed at startup, exit {process.poll()}"
        launcher, actual = json.loads(record.read_text())
        for pid in {launcher, actual}:
            handles.append(win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid))
        (tmp_path / "exit-test").touch()
        assert process.wait(timeout=5) == 73
        for handle in handles:
            assert win32event.WaitForSingleObject(handle, 5000) == win32event.WAIT_OBJECT_0
        ledger = Ledger(tmp_path)
        try:
            assert not ledger.queue and len(ledger.history()) == 2
            assert all(job.state == "interrupted" for job in ledger.history())
        finally:
            ledger.close()
    finally:
        if process.poll() is None:
            (tmp_path / "exit-test").touch()
            process.wait(timeout=22)
        for handle in handles:
            handle.Close()
