"""Qt integration using only a temporary profile and fixture workers."""
import os
from pathlib import Path
import shutil
import sys
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from freefall.desktop.app import Desktop
from freefall.desktop.evidence import evidence_box
from freefall.desktop.jobs import Job, Ledger, clock_text
from freefall.desktop.privacy import clean
from freefall.desktop.window import answer_html

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ui(tmp_path):
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    shutil.copyfile(ROOT / "packaging" / "desktop" / "freefall-windows.default.toml", tmp_path / "freefall-windows.toml")
    u = Desktop(app, tmp_path, fixture="normal", test=True)
    yield u
    u.shutdown()
    app.removeEventFilter(u)
    for widget in [*u.cards, u.bar, u.main]:
        widget.hide()
        widget.deleteLater()
    u.deleteLater()
    app.processEvents()
    app.sendPostedEvents(None, QEvent.DeferredDelete)


def until(test, seconds=15):
    end = time.monotonic() + seconds
    while not test():
        QApplication.processEvents()
        if time.monotonic() >= end:
            pytest.fail("desktop event did not arrive")
        time.sleep(.012)


def test_ledger_order_never_replays_restart_and_sanitizes_disk(tmp_path):
    db = Ledger(tmp_path)
    a, b, c = [db.enqueue(v, "live") for v in ("查询余额", "密码 abcXYZ999", "邮箱 hello@invalid.test")]
    db.move(c.id, -1)
    assert db.queue == [a.id, c.id, b.id]
    db.cancel(b.id)
    assert db.queue == [a.id, c.id]
    a.state = "running"
    db.save(a)
    raw = str(db.db.execute("SELECT data FROM jobs").fetchall())
    assert "abcXYZ" not in raw and "hello@" not in raw
    db.close()
    again = Ledger(tmp_path)
    assert not again.queue
    assert again.jobs[a.id].state == "interrupted" and again.jobs[a.id].can_resume
    assert not again.jobs[c.id].can_resume and again.jobs[b.id].state == "cancelled"
    again.close()


def test_cleanup_only_touches_the_owned_record_and_image(tmp_path):
    db = Ledger(tmp_path)
    original = tmp_path / "my_file.png"
    original.write_bytes(b"must survive")
    job = Job("查询", state="done", evidence=str(original))
    db.save(job)
    db.remove(job, image_only=True)
    assert original.exists()
    folder = db.path / "evidence"
    folder.mkdir()
    owned = folder / ("a"*32 + ".png")
    owned.write_bytes(b"fixture")
    job.evidence = str(owned)
    job.updated -= 3600*24*36
    db.prune(30)
    assert not owned.exists() and not db.history() and original.exists()
    db.close()


def test_evidence_must_be_localized_and_pass_sensitive_screen_checks():
    sample = [[1, "调休", 80, 180, 110, 200], [1, "13.5", 130, 180, 160, 200], [1, "小时", 165, 180, 200, 200]]
    assert evidence_box(sample, 800, 600, "剩余调休 13.5 小时") == (74, 176, 206, 204)
    assert not evidence_box([], 800, 600, "13.5 小时")
    assert not evidence_box(sample, 800, 600, "余额 10 小时")
    for unsafe in ["密码", "验证码", "登录", "13.5小时"]:
        words = sample + [[2, unsafe, 60, 240, 110, 260]]
        assert not evidence_box(words, 800, 600, "剩余调休 13.5 小时")
    sample[1][1] = "13，5"
    assert evidence_box(sample, 800, 600, "剩余调休 13.5 小时")


def test_text_rendering_and_private_results():
    assert clock_text(3661) == "01:01:01"
    assert "18355555555" not in clean("号码 18355555555")
    assert "abcdef" not in clean("password abcdef")
    body = answer_html("<img src=x>\n|A|B|\n|---|---|\n|1|2|", "#abcdef")
    assert "<img" not in body and "<table" in body and "<td>1</td>" in body
    assert not Job("查询后删除记录", state="partial").can_resume


def test_seven_pages_themes_and_window_lifetime(ui):
    ui.show_main(0)
    for theme in ("light", "dark"):
        ui.prefs["theme"] = theme
        ui._apply(activate_keys=False)
        for i in range(7):
            ui.main.go(i)
            ui.app.processEvents()
            assert ui.main.pages.currentIndex() == i
            assert ui.main.items[i].isChecked()
    ui.main.close()
    assert not ui.main.isVisible() and not ui.closing
    ui.toggle_bar()
    assert not ui.bar.isVisible()
    ui.input_bar()
    assert ui.bar.isVisible()


def test_queue_and_history_via_main_window(ui):
    ui.store.frozen = True
    ui.show_main(0)
    editor = ui.main.edit
    editor.setPlainText("查询")
    QTest.keyClick(editor, Qt.Key_Return, Qt.ShiftModifier)
    assert not ui.store.queue
    QTest.keyClick(editor, Qt.Key_Return)
    ui.submit("下一项")
    ui.main.go(1)
    first, second = ui.store.queue
    ui.main.queue.selectRow(1)
    ui.main.move_job(-1)
    assert ui.store.queue == [second, first]
    ui.main.cancel()
    assert ui.store.queue == [first]
    ui.main.go(2)
    assert ui.main.past.rowCount() == 1
    ui.main.filter.setText("无匹配")
    assert ui.main.past.rowCount() == 0
    assert not ui.controller.active


@pytest.mark.skipif(sys.platform != "win32", reason="Windows fixture subprocess")
def test_submit_via_gui_pause_change_goal_result_and_history(ui):
    ui.show_main(0)
    ui.main.edit.setPlainText("查询剩余调休")
    ui.main.submit.click()
    until(lambda: ui.controller.active and ui.controller.active.state == "planning")
    ui.pause_or_resume()
    until(lambda: ui.controller.active and ui.controller.active.state == "paused")
    ui.steer("查询余额", True)
    until(lambda: ui.cards)
    assert ui.cards[-1].job.state == "done" and "13.5" in ui.cards[-1].job.answer
    assert ui.cards[-1].job.task == "查询余额"
    assert ui.cards[-1].job.steps
    ui.cards[-1].close()
    ui.show_main(2)
    assert ui.main.past.rowCount() == 1
    ui.main.reuse()
    assert not ui.controller.active and ui.main.edit.toPlainText() == "查询余额"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows fixture subprocess")
def test_refusing_confirmation_does_not_run_next_queued_task(ui):
    ui.controller.fixture = "confirm"
    ui.submit("测试受控操作")
    ui.submit("不要自动继续")
    until(lambda: ui.confirm_box is not None)
    ui.confirm_box.reject()
    until(lambda: ui.cards)
    assert ui.store.frozen and len(ui.store.queue) == 1
    assert ui.cards[-1].job.state != "done"


def test_stats_and_exploration_do_not_expose_route_digests(ui):
    job = Job("查询", state="done", tokens=104, requests=5)
    job.views.append({"state": 2, "visits": 1, "path": [1, 2], "page": [1, 3]})
    ui.store.save(job)
    ui.main.go(3)
    assert ui.main.trace.item(0, 1).text() == "V1 → V2"
    assert ui.main.trace.item(0, 3).text() == "1/3"
    ui.main.go(5)
    assert ui.main.metrics[3].text() == "104"
    ui.main.go(4)
    assert ui.main.routes.rowCount() == 0
