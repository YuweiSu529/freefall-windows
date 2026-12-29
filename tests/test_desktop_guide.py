"""Offscreen onboarding tests using an isolated profile, with no live desktop or API."""

from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from freefall.desktop.app import Desktop
from freefall.desktop.jobs import Job
from freefall.desktop.preferences import load_preferences, save_preferences

TEMPLATE = Path(__file__).resolve().parents[1] / "packaging/desktop/freefall-windows.default.toml"


@contextmanager
def desktop(root, **options):
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    profile = root / "freefall-windows.toml"
    if not profile.exists():
        shutil.copyfile(TEMPLATE, profile)
    ui = Desktop(app, root, test=True, fixture="normal", **options)
    try:
        app.processEvents()
        yield ui
    finally:
        ui.shutdown()
        app.removeEventFilter(ui)
        for widget in [*ui.cards, ui.bar, ui.main]:
            widget.hide()
            widget.deleteLater()
        ui.deleteLater()
        app.processEvents()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


def until(predicate):
    deadline = time.monotonic() + 3
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(10)
    assert predicate()


def positioned(g):
    if not g.active or not g.isVisible() or not g.target or not g.target.isVisible() or not g.card.isVisible():
        return False
    center = g.mapFromGlobal(g.target.mapToGlobal(g.target.rect().center()))
    card = QRect(g.card.mapTo(g, QPoint()), g.card.size())
    return (g.highlight.contains(center) and g.rect().contains(card)
            and not card.intersects(g.highlight))


def test_first_launch_skip_and_reopen(tmp_path):
    save_preferences(tmp_path, {"theme": "dark", "mode": "dry-run", "position": [18, 36]})
    with desktop(tmp_path, onboarding=True) as ui:
        g = ui.guide
        until(lambda: positioned(g))
        assert g.index == 0 and not ui.prefs["guide_seen"]
        QTest.mouseClick(g.skip_button, Qt.LeftButton)
        until(lambda: not g.active)
        assert ui.prefs["guide_seen"] and not ui.store.jobs
        assert (tmp_path / "freefall-windows.toml").read_bytes() == TEMPLATE.read_bytes()
    prefs = load_preferences(tmp_path)
    assert prefs["guide_seen"] and prefs["mode"] == "dry-run" and prefs["theme"] == "dark"
    with desktop(tmp_path, onboarding=True) as ui:
        ui.show_main(0)
        ui.app.processEvents()
        assert not ui.guide.active


def test_tray_defers_and_close_does_not_acknowledge(tmp_path):
    with desktop(tmp_path, onboarding=True, tray_only=True) as ui:
        assert not ui.guide.active and not ui.main.isVisible()
        ui.show_main(0)
        until(lambda: positioned(ui.guide))
        ui.main.close()
        until(lambda: not ui.guide.active)
        assert not ui.main.isVisible() and not load_preferences(tmp_path)["guide_seen"]
    with desktop(tmp_path, onboarding=True) as ui:
        until(lambda: positioned(ui.guide))
        QTest.keyClick(ui.app.focusWidget() or ui.guide, Qt.Key_Escape)
        until(lambda: not ui.guide.active)
        assert load_preferences(tmp_path)["guide_seen"]


@pytest.mark.parametrize("skip", [False, True])
def test_settings_replay_and_geometry(tmp_path, skip):
    with desktop(tmp_path) as ui:
        ui.show_main(6)
        settings, g = ui.main.settings, ui.guide
        ui.app.processEvents()
        assert not g.active and settings.guide_button.isVisible()
        settings.models["provider"].setText("example/unsaved")
        QTest.mouseClick(settings.guide_button, Qt.LeftButton)
        until(lambda: positioned(g))
        assert len(g.steps) > 1
        QTest.mouseClick(g.next_button, Qt.LeftButton)
        until(lambda: g.index == 1 and positioned(g))
        QTest.mouseClick(g.back_button, Qt.LeftButton)
        until(lambda: g.index == 0 and positioned(g))
        if skip:
            QTest.mouseClick(g.skip_button, Qt.LeftButton)
        else:
            for i in range(len(g.steps)):
                ui.prefs["theme"] = "light" if i % 2 else "dark"
                ui._apply(activate_keys=False)
                ui.main.resize(*((800, 560) if i % 2 else (1060, 738)))
                ui.app.processEvents()
                until(lambda: g.index == i and positioned(g))
                QTest.mouseClick(g.next_button, Qt.LeftButton)
        until(lambda: not g.active and ui.main.pages.currentIndex() == 6)
        assert settings.models["provider"].text() == "example/unsaved"
        assert load_preferences(tmp_path)["guide_seen"] and not ui.store.jobs


def test_overlay_intercepts_input_and_global_shortcuts(tmp_path, monkeypatch):
    with desktop(tmp_path) as ui:
        ui.show_main(0)
        assert not ui.guide.active
        ui.main.edit.setPlainText("未提交的任务")
        ui.main.edit.setFocus()
        ui.store.frozen = True
        attempts = []
        monkeypatch.setattr(ui, "record", lambda *args: attempts.append("record"))
        monkeypatch.setattr(ui.controller, "submit", lambda *args: attempts.append("submit"))
        ui.start_guide()
        g = ui.guide
        until(lambda: positioned(g) and ui.app.focusWidget() is not None)
        focus = ui.app.focusWidget() or g
        QTest.keyClick(focus, Qt.Key_Right)
        until(lambda: g.index == 1 and positioned(g))
        QTest.keyClick(ui.app.focusWidget() or g, Qt.Key_Left)
        until(lambda: g.index == 0 and positioned(g))
        center = ui.main.mapFromGlobal(g.target.mapToGlobal(g.target.rect().center()))
        hit = ui.main.childAt(center)
        assert hit is not None and (hit is g or g.isAncestorOf(hit))
        QTest.mouseClick(hit, Qt.LeftButton, pos=hit.mapFrom(ui.main, center))
        page = ui.main.pages.currentIndex()
        for hotkey in ("history", "voice", "toggle"):
            ui._shortcut(hotkey)
        assert g.active and ui.main.pages.currentIndex() == page and not ui.bar.isVisible()
        QTest.keyClick(ui.app.focusWidget() or g, Qt.Key_Return)
        until(lambda: g.index == 1 and positioned(g))
        for _ in range(5):
            QTest.keyClick(ui.app.focusWidget() or g, Qt.Key_Tab)
            focused = ui.app.focusWidget()
            assert focused is not None and (focused is g or g.isAncestorOf(focused))
        QTest.keyClick(focused, Qt.Key_Escape)
        until(lambda: not g.active)
        assert ui.main.edit.toPlainText() == "未提交的任务"
        assert not attempts and not ui.store.jobs


def test_cannot_start_over_a_running_task(tmp_path):
    with desktop(tmp_path) as ui:
        ui.show_main(0)
        ui.controller.active = Job("模拟任务", state="running")
        try:
            ui.start_guide()
            ui.app.processEvents()
            assert not ui.guide.active and ui.controller.active.state == "running"
        finally:
            ui.controller.active = None


def test_finish_at_settings_and_keep_hidden_bar_hidden(tmp_path):
    with desktop(tmp_path) as ui:
        ui.show_main(0)
        ui.toggle_bar()
        assert not ui.bar.isVisible()
        ui.main.settings.tabs.setCurrentIndex(1)
        ui.start_guide()
        g = ui.guide
        for i in range(len(g.steps)):
            until(lambda: positioned(g) and g.index == i)
            if i + 1 < len(g.steps):
                g.advance()
        QTest.mouseClick(g.settings_button, Qt.LeftButton)
        assert not g.active and not ui.bar.isVisible() and ui.hidden_by_user
        assert ui.main.pages.currentIndex() == 6 and ui.main.settings.tabs.currentIndex() == 0
        assert load_preferences(tmp_path)["guide_seen"] and not ui.store.jobs


def test_voice_and_work_interlock_and_unsaved_guide(tmp_path, monkeypatch):
    with desktop(tmp_path) as ui:
        ui.show_main(0)
        ui.voice._processing = True
        ui.start_guide()
        assert not ui.guide.active
        ui.voice._processing = False
        ui.start_guide()
        assert ui.guide.active
        ui.controller.active = Job("模拟任务", state="running")
        ui.refresh()
        assert not ui.guide.active and not load_preferences(tmp_path)["guide_seen"]
        ui.controller.active = None
        ui.refresh()
        ui.start_guide()
        messages = []
        monkeypatch.setattr(ui, "notify", messages.append)

        def fail_save(*args):
            raise OSError("read-only profile")

        monkeypatch.setattr("freefall.desktop.app.save_preferences", fail_save)
        ui.guide.end("skip")
        assert not ui.guide.active and not ui.prefs["guide_seen"] and messages


def test_normal_profile_explains_approval_without_changing_it(tmp_path):
    with desktop(tmp_path, onboarding=True) as ui:
        ui.controller.fixture = ""
        ui.auto_approve = True
        ui.guide.advance()
        assert "自动同意" in ui.guide.body.text() and ui.auto_approve
        assert ui.main.mode.currentIndex() == 0
        ui.guide.end("skip")
        assert ui.bar.isVisible() and ui.prefs["mode"] == "live"
