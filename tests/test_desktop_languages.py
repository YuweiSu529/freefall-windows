"""Offline desktop localization checks for all shipped languages."""

import os
import re
import sys
from string import Formatter

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel

from freefall.brain.prompt import _language_hint
from freefall.desktop.i18n import APP, CODES, FEEDBACK, SETTINGS, WINDOW, language, message, set_language, tr
from freefall.desktop.jobs import Job
from freefall.desktop.preferences import load_preferences
from test_desktop_guide import desktop, positioned


@pytest.fixture(autouse=True)
def reset_language():
    original = language()
    yield
    set_language(original)


def test_catalogs_are_complete_and_keep_arguments():
    def fields(value):
        return sorted(field for _, field, _, _ in Formatter().parse(value) if field is not None)
    assert CODES == ("zh-CN", "zh-TW", "en", "ja", "ko", "fr", "de", "es", "ru")
    for group in (APP, SETTINGS, FEEDBACK, WINDOW):
        for source, translations in group.items():
            assert len(translations) == len(CODES) - 1, source
            for text in translations:
                assert text.strip() and fields(source) == fields(text), (source, text)


def test_protocol_feedback_keeps_values_and_localizes_nested_action():
    for code in CODES:
        set_language(code)
        assert "370" in message("已加入队列，当前等待 370 项")
        assert message("user input {0} <raw>") == "user input {0} <raw>"
        confirmation = message("允许执行「向下滚动（截图像素 840, 920）」吗？请核对目标及操作影响，确认此前没有执行过此项操作。")
        assert "840" in confirmation and "920" in confirmation and tr("向下滚动") in confirmation
        if code in ("fr", "en", "de", "ru", "es"):
            assert not re.search("[一-龥]", confirmation)
    assert "Traditional Chinese" in _language_hint("zh-TW")
    assert "Russian" in _language_hint("ru")


def test_switch_from_tour_then_settings_and_restart(tmp_path):
    with desktop(tmp_path, onboarding=True) as ui:
        panel = ui.main.settings
        guide = ui.guide
        ui.main.resize(800, 560)
        ui.main.edit.setPlainText("任务工作台")
        ui.bar.edit.setPlainText("提交任务")
        panel.models["provider"].setText("custom/model")
        panel.secret.setText("example-untouched")
        for i, code in enumerate(CODES):
            guide.language_box.setCurrentIndex(i)
            assert language() == panel.language_box.currentData() == code
            assert guide.active and guide.index == 0 and guide.heading.text() == tr("写下你想完成的任务")
            assert guide.body.text() != ""
            for step in range(len(guide.steps)):
                guide.index = step
                guide.render_step()
                ui.app.processEvents()
                assert positioned(guide), (code, step)
                assert guide.body.height() >= guide.body.heightForWidth(guide.body.width()) - 1
            guide.index = 0
            guide.render_step()
        assert guide.language_box.currentText() == "Русский"
        assert "Опишите" in guide.heading.text()
        guide.end("done")
        assert ui.main.edit.toPlainText() == "任务工作台"
        assert ui.bar.edit.toPlainText() == "提交任务"
        assert panel.models["provider"].text() == "custom/model"
        assert panel.secret.text() == "example-untouched"
        assert load_preferences(tmp_path)["language"] == "ru"
    with desktop(tmp_path, onboarding=True) as ui:
        assert language() == "ru" and not ui.guide.active
        ui.show_main(6)
        assert ui.main.title.text() == tr("设置中心") and "Настр" in ui.main.title.text()
        ui.main.settings.language_box.setCurrentIndex(CODES.index("en"))
        assert language() == "en" and ui.guide.language_box.currentData() == "en"
        assert ui.main.settings.save_button.text() == tr("保存设置")


def test_language_switch_all_pages_tray_bar_and_results(tmp_path):
    with desktop(tmp_path) as ui:
        ui.show_main(0)
        job = Job("操作确认", state="done", answer="预演", steps=[("10:15", "向下滚动")])
        ui.show_result(job)
        card = ui.cards[-1]
        for i, code in enumerate(CODES):
            ui.main.settings.language_box.setCurrentIndex(i)
            assert ui.bar.badge.text() == tr("演示")
            assert ui.menu.actions()[0].text() == tr("打开控制台")
            assert ui.main.mode.currentText() == tr("LIVE  实际操作")
            for page in range(7):
                ui.main.go(page)
                ui.app.processEvents()
                if code in ("fr", "en", "de", "ru", "es"):
                    for cls in (QLabel, QAbstractButton, QComboBox):
                        for widget in ui.main.findChildren(cls):
                            if not widget.isVisible():
                                continue
                            text = widget.currentText() if cls is QComboBox else widget.text()
                            assert not re.search("[一-龥]", text), (code, page, text)
            assert "预演" in card.body.toPlainText()
            assert tr("向下滚动") in card.body.toPlainText()
            assert job.task == "操作确认" and job.answer == "预演"
        card.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows worker fixture")
def test_russian_demo_worker_returns_a_localized_result(tmp_path):
    with desktop(tmp_path) as ui:
        ui.main.settings.language_box.setCurrentIndex(CODES.index("ru"))
        ui.show_main(0)
        ui.main.edit.setPlainText("Сколько осталось часов?")
        ui.main.submit.click()
        for _ in range(300):
            QTest.qWait(100)
            if ui.cards:
                break
        assert ui.cards and ui.cards[-1].job.state == "done"
        assert "Остаток" in ui.cards[-1].job.answer
        assert not re.search("[一-龥]", ui.cards[-1].body.toPlainText())
        ui.cards[-1].close()


def test_busy_preference_file_is_retried_without_losing_other_settings(tmp_path, monkeypatch):
    from freefall.desktop import preferences

    preferences.save_preferences(tmp_path, {"language": "ru", "mode": "dry-run"})
    real = os.replace
    attempts = []

    def busy_once(src, dst):
        attempts.append(dst)
        if len(attempts) == 1:
            exc = PermissionError("synthetic sharing violation")
            exc.winerror = 5
            raise exc
        return real(src, dst)

    monkeypatch.setattr(os, "replace", busy_once)
    preferences.save_preferences(tmp_path, {"guide_seen": True})
    updated = load_preferences(tmp_path)
    assert len(attempts) >= 2 and updated["mode"] == "dry-run"
    assert updated["guide_seen"] and updated["language"] == "ru"
