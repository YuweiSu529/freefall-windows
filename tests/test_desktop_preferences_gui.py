"""Offscreen settings and audio tests. Never open a device or contact any provider."""

from __future__ import annotations

import os
import threading
import time
from unittest.mock import Mock

import pytest

from test_desktop_preferences import root as root

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("tomlkit")

from PySide6.QtGui import QKeySequence  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from freefall.desktop import preferences as prefs, voice  # noqa: E402
from freefall.desktop.settings_ui import SettingsPage  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_until(app, predicate):
    deadline = time.monotonic() + 3
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    assert predicate()


def test_real_widget_saves_changed_models_and_safety_controls(root, app):
    settings = SettingsPage(root)
    captured = []
    settings.saved.connect(captured.append)
    settings.resize(680, 570)
    settings.show()
    for i in range(settings.tabs.count()):
        settings.tabs.setCurrentIndex(i)
        app.processEvents()
        assert settings.tabs.widget(i).horizontalScrollBar().maximum() == 0
    assert settings.unlimited.isChecked() and not settings.turns.isEnabled()
    settings.unlimited.setChecked(False)
    settings.turns.setValue(17)
    settings.retries.setValue(3)
    settings.checks["auto_approve_live"].setChecked(False)
    settings.checks["windows_navigation"].setChecked(False)
    assert not settings.checks["windows_exploration"].isEnabled()
    settings.models["provider"].setText("qwen/local-choice")
    settings.opacity.setValue(75)
    settings.theme.setCurrentIndex(settings.theme.findData("dark"))
    settings.hotkeys["pause"].clear()
    settings.save_button.click()
    assert len(captured) == 1, settings.feedback.text()
    updated = prefs.load_profile(root)
    assert updated["provider"] == "openai-compatible:qwen/local-choice"
    assert updated["max_turns"] == 17 and not updated["unlimited_live_turns"]
    assert not updated["auto_approve_live"] and updated["confirmations"]
    assert not updated["windows_navigation"]
    assert captured[0]["opacity"] == 0.75 and captured[0]["theme"] == "dark"
    assert captured[0]["retries"] == 3 and not captured[0]["hotkeys"]["pause"]
    settings.reload()
    assert settings._bindings() == captured[0]["hotkeys"]
    settings.close()


def test_rejects_duplicate_keys_and_untrusted_gateway_without_key(root, app):
    page = SettingsPage(root)
    saved = Mock()
    page.saved.connect(saved)
    page.hotkeys["history"].setKeySequence(QKeySequence("Ctrl+Alt+P"))
    page.save()
    assert "重复" in page.feedback.text()
    page.reload()
    page.source.setCurrentIndex(1)
    page.url.setText("https://example.invalid/v1")
    page.save()
    assert "密钥" in page.feedback.text()
    saved.assert_not_called()
    page.close()


def test_never_overwrites_newer_profile_when_settings_stale(root, app):
    page = SettingsPage(root)
    file = root / "freefall-windows.toml"
    fresh = file.read_bytes() + b"\r\n# external edit\r\n"
    file.write_bytes(fresh)
    page.save()
    assert "重新加载" in page.feedback.text()
    assert file.read_bytes() == fresh
    page.close()


def test_push_to_talk_only_transcribes_after_release(root, app, monkeypatch):
    calls = []
    flags = []

    def record(stop):
        assert stop.wait(1)
        return b"\0" * 16000, 16000

    async def transcribe(folder, pcm, rate, cancelled):
        calls.append((folder, len(pcm), rate))
        return "  测试任务  "

    monkeypatch.setattr(voice, "_record", record)
    monkeypatch.setattr(voice, "_transcribe", transcribe)
    mic = voice.VoiceInput(root)
    messages = []
    mic.text.connect(messages.append)
    mic.recording.connect(flags.append)
    mic.start()
    mic.start()
    assert flags == [True] and not calls
    mic.stop()
    wait_until(app, lambda: bool(messages))
    assert messages == ["测试任务"] and flags == [True, False]
    assert calls == [(root, 16000, 16000)]


def test_cancellation_drops_late_transcription(root, app, monkeypatch):
    monkeypatch.setattr(voice, "_record", lambda stop: (b"\0"*16000, 16000))
    ready, complete = threading.Event(), threading.Event()

    async def late(folder, pcm, rate, cancelled):
        ready.set()
        cancelled.wait(1)
        complete.set()
        return "stale"

    monkeypatch.setattr(voice, "_transcribe", late)
    mic = voice.VoiceInput(root)
    text = Mock()
    mic.text.connect(text)
    mic.start()
    mic.stop()
    wait_until(app, ready.is_set)
    mic.cancel()
    wait_until(app, complete.is_set)
    app.processEvents()
    text.assert_not_called()


def test_microphone_error_does_not_leak_device_or_gateway_details(root, app, monkeypatch):
    monkeypatch.setattr(voice, "_record", Mock(side_effect=OSError("fixture-secret")))
    mic = voice.VoiceInput(root)
    errors = []
    mic.error.connect(errors.append)
    mic.start()
    wait_until(app, lambda: bool(errors))
    assert "麦克风" in errors[0] and "fixture-secret" not in errors[0]


def test_asr_uses_configured_model_without_saving_audio(root, app, monkeypatch):
    from freefall.audio import stt

    observed = []

    async def fake(self, pcm, rate):
        observed.append((self.name, self.base_url, len(pcm), rate))
        return "sample"

    monkeypatch.setattr(voice, "_record", lambda stop: (b"\0" * 48000, 48000))
    monkeypatch.setattr(voice, "read_gateway", lambda *_: ("https://mock.invalid/v1", "fake"))
    monkeypatch.setattr(stt.OpenAITranscription, "transcribe", fake)
    monkeypatch.setenv("NO_PROXY", "localhost")
    mic = voice.VoiceInput(root)
    messages = []
    mic.text.connect(messages.append)
    mic.start()
    mic.stop()
    wait_until(app, lambda: bool(messages))
    assert observed == [("openai-compatible:qwen/qwen3-asr", "https://mock.invalid/v1", 16000, 16000)]
    assert not list(root.glob("*.wav"))
