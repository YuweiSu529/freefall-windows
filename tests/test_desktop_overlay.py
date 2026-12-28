"""Qt offscreen checks. No desktop input, windows hooks, microphones or real hotkeys."""

import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QRect, QSize, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from freefall.desktop import hotkeys, overlay  # noqa: E402


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    if application.platformName() != "offscreen":
        pytest.skip("Only run these tests with Qt's offscreen platform")
    return application


@pytest.fixture
def bar(app):
    widget = overlay.FloatingBar()
    widget.show()
    app.processEvents()
    yield widget
    widget.hide()
    widget.deleteLater()
    app.processEvents()


def test_empty_and_multiline_input_routes_to_correct_action(bar, app):
    sent, steered = [], []
    bar.submit.connect(sent.append)
    bar.steer.connect(lambda t, replace: steered.append((t, replace)))
    assert not bar.send.isEnabled()
    bar.set_draft("first")
    QTest.keyClick(bar.edit, Qt.Key_Return, Qt.ShiftModifier)
    bar.edit.insertPlainText("second")
    assert not sent and bar.edit.toPlainText() == "first\nsecond"
    QTest.keyClick(bar.edit, Qt.Key_Return)
    assert sent == ["first\nsecond"] and not bar.edit.toPlainText()
    bar.update_state(dict(state="running", task="original"))
    bar.set_draft("hint")
    bar.update_state(dict(state="paused", text="please wait", turn=3))
    app.processEvents()
    assert bar.edit.toPlainText() == "hint" and bar.pause.kind == "play"
    bar.send.click()
    bar.choices[1].click()
    bar.set_draft("new objective")
    bar.send.click()
    bar.choices[2].click()
    bar.set_draft("queue this")
    bar.send.click()
    assert steered == [("hint", False), ("new objective", True)]
    assert sent == ["first\nsecond", "queue this"]


def test_no_html_even_in_untrusted_question_or_timeline(bar, app):
    bar.apply_settings({"theme": "dark", "opacity": 0.8})
    start_height = bar.height()
    bar.update_state(dict(state="asked", elapsed=72, task="<b>task</b>", text="question " * 20,
                          steps=[["00:02", "one"], ["00:05", "two"]], tokens=1245, mode="dry-run"))
    app.processEvents()
    assert bar.question.isVisible() and bar.question.height() >= bar.question.heightForWidth(bar.question.width())
    assert bar.task.textFormat() == Qt.PlainText and "<b>" in bar.task.text()
    assert "1,245" in bar.stats.text() and bar.elapsed.text() == "01:12"
    assert bar.badge.text() == "预演" and not bar.pause.isEnabled()
    assert bar.composer.isVisible() and bar.height() > start_height
    bar.update_state(dict(state="idle", mode="live"))
    app.processEvents()
    assert bar.height() == start_height
    assert bar.badge.text() == "LIVE" and not bar.drawer.isVisible()


def test_controls_and_voice_signals(bar):
    actions = []
    bar.pause_requested.connect(lambda: actions.append("pause"))
    bar.stop_requested.connect(lambda: actions.append("stop"))
    bar.open_requested.connect(lambda: actions.append("open"))
    bar.voice_start.connect(lambda: actions.append("start_voice"))
    bar.voice_stop.connect(lambda: actions.append("end_voice"))
    bar.voice.click()
    bar.menu.click()
    bar.update_state(dict(state="running"))
    bar.pause.click()
    bar.stop.click()
    assert actions == ["start_voice", "end_voice", "open", "pause", "stop"]
    bar.set_recording(True)
    assert bar.voice.kind == "recording" and not bar.send.isEnabled()
    bar.set_recording(False)
    assert bar.voice.kind == "mic"
    bar.update_state(dict(state="stopping"))
    assert not bar.stop.isEnabled() and not bar.pause.isEnabled()


def test_avoidance_never_moves_off_monitor_or_loses_permanent_position(bar, app):
    bar.apply_settings(dict(position=[0, 0], visuals=False))
    bar.update_state(dict(state="running"))
    app.processEvents()
    assert bar.pos() == QPoint(0, 0)
    original = bar.geometry().center()
    bar.target("click", original.x(), original.y())
    assert not bar.geometry().contains(original)
    moved = bar.pos()
    bar.update_state(dict(state="running", elapsed=42))
    assert bar.pos() == moved and not bar._indicator.isVisible()
    bar.update_state(dict(state="idle"))
    assert bar.pos() == QPoint(0, 0)


def test_position_clamp_negative_displays():
    desktop = QRect(-1600, 260, 1600, 900)
    size = QSize(510, 112)
    assert overlay._inside(QPoint(-2000, -1), size, desktop) == desktop.topLeft()
    far = overlay._inside(QPoint(1000, 1900), size, desktop)
    assert QRect(far, size).bottomRight() == desktop.bottomRight()
    placed = QRect(far, size)
    assert overlay._avoid(placed, desktop.topLeft(), desktop) == far
    moved = overlay._avoid(placed, placed.center(), desktop)
    assert desktop.contains(QRect(moved, size)) and not QRect(moved, size).contains(placed.center())


def test_animation_requires_exclusion_passes_input_and_stops_on_hide(bar, app, monkeypatch):
    assert not overlay.exclude_window(bar)
    bar.target("click", 12, 200)
    assert not bar._indicator.isVisible()
    monkeypatch.setattr(overlay, "exclude_window", lambda _: True)
    for kind in ("click", "scroll", "type", "back"):
        bar.target(kind, 80, 220, 120)
        app.processEvents()
        assert bar._indicator.isVisible() and not bar._indicator.grab().isNull()
        assert bar._indicator.testAttribute(Qt.WA_TransparentForMouseEvents)
        assert bar._indicator.windowFlags() & Qt.WindowDoesNotAcceptFocus
    bar.hide()
    assert not bar._indicator.isVisible()
    bar.target("click", 30, 30)
    assert not bar._indicator.isVisible()


def test_avoid_without_drawing_clears_a_previous_indicator(bar, app, monkeypatch):
    monkeypatch.setattr(overlay, "exclude_window", lambda _: True)
    bar.target("click", 50, 200)
    assert bar._indicator.isVisible()
    p = bar.frameGeometry().center()
    monkeypatch.setattr(overlay, "_qt_position", lambda x, y: QPoint(x, y))
    bar.target("avoid", p.x(), p.y())
    app.processEvents()
    assert not bar.frameGeometry().contains(p)
    assert not bar._indicator.isVisible()


@pytest.mark.parametrize("text,mods,vk", [
    ("Ctrl+Alt+Space", 3, 32), ("ctrl+alt+v", 3, 86), ("Win+Shift+F3", 12, 114), ("Ctrl+1", 2, 49)
])
def test_hotkey_parsing(text, mods, vk):
    assert hotkeys.parse_hotkey(text) == (mods, vk)


@pytest.mark.parametrize("text", ["", "Escape", "Alt+Esc", "P", "Ctrl+Ctrl+P", "X+B", "Alt+F25", "Alt++A"])
def test_never_take_unmodified_keys_or_escape(text):
    with pytest.raises(ValueError):
        hotkeys.parse_hotkey(text)


def test_hotkey_conflicts_release_and_unregistration(app, monkeypatch):
    user = Mock()
    user.RegisterHotKey.side_effect = [True, False, True]
    user.GetAsyncKeyState.side_effect = [0x8000, 0]
    monkeypatch.setattr(hotkeys, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(hotkeys, "ctypes", SimpleNamespace(windll=SimpleNamespace(user32=user)))
    handler = hotkeys.GlobalHotkeys()
    actions = []
    handler.triggered.connect(actions.append)
    handler.voice_released.connect(lambda: actions.append("release"))
    try:
        conflicts = handler.register({"voice": "Ctrl+Alt+V", "pause": "Ctrl+Alt+P", "history": "Esc"})
        assert len(conflicts) == 2
        snapshot = handler.registered
        assert snapshot == ["Ctrl+Alt+V"]
        snapshot.append("Ctrl+Alt+P")
        assert handler.registered == ["Ctrl+Alt+V"]
        key_id, = handler._active
        assert not handler.dispatch(key_id, 0)
        assert handler.dispatch(key_id, 86 << 16 | 3)
        assert handler.dispatch(key_id, 86 << 16 | 3)
        handler._check_voice_release()
        assert actions == ["voice"]
        handler._check_voice_release()
        assert actions == ["voice", "release"]
        assert handler.register({"history": "Ctrl+Shift+H"}) == []
        assert handler.registered == ["Ctrl+Shift+H"]
    finally:
        handler.close()
    assert handler.registered == [] and user.UnregisterHotKey.call_count == 2
