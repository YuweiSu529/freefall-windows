"""Gateway setup tour with a temporary profile and no network, model or desktop access."""

import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit

from freefall.desktop.i18n import CODES, language, set_language
from freefall.desktop.preferences import MODELS, custom_endpoint, load_profile, read_gateway
from test_desktop_guide import desktop, positioned, until


URL = "https://gateway.example.invalid/v1"
SAMPLE = "synthetic-value"


@pytest.fixture(autouse=True)
def reset_language():
    original = language()
    yield
    set_language(original)


def at(ui, widget):
    g = ui.guide
    ui.app.processEvents()
    until(lambda: g.gateway and g.target is widget and positioned(g))
    assert ui.main.pages.currentWidget() is ui.main.settings
    assert ui.main.settings.tabs.currentIndex() == 0


def click_target(ui):
    """Click the actual widget at the cutout, including when its parent was scrolled."""
    target = ui.guide.target
    point = target.mapToGlobal(target.rect().center())
    hit = ui.main.childAt(ui.main.mapFromGlobal(point))
    assert hit is not None
    QTest.mouseClick(hit, Qt.LeftButton, pos=hit.mapFromGlobal(point))
    ui.app.processEvents()


def type_at(ui, widget, value):
    at(ui, widget)
    click_target(ui)
    until(widget.hasFocus)
    QTest.keyClick(widget, Qt.Key_A, Qt.ControlModifier)
    QTest.keyClicks(widget, value)
    assert widget.text() == value


def choose_custom(ui):
    s, g = ui.main.settings, ui.guide
    at(ui, s.source)
    assert len(g.steps) == 8
    if s.source.currentData() == "shared" and language() == "zh-CN":
        assert "使用独立网关" in g.next_button.text()
    QTest.mouseClick(g.next_button, Qt.LeftButton)
    at(ui, s.url)
    assert s.source.currentData() == "custom"
    assert s.secret.echoMode() == QLineEdit.Password


@pytest.mark.parametrize("last", [False, True])
def test_gateway_from_first_launch(tmp_path, last):
    with desktop(tmp_path, onboarding=True) as ui:
        g = ui.guide
        until(lambda: positioned(g))
        if last:
            for _ in range(len(g.steps) - 1):
                g.advance()
        assert g.api_button.isVisible()
        QTest.mouseClick(g.api_button, Qt.LeftButton)
        choose_custom(ui)
        assert not custom_endpoint(tmp_path) and not ui.store.jobs


def test_gateway_settings_entry_and_scrolling_in_all_languages(tmp_path):
    with desktop(tmp_path) as ui:
        s, g = ui.main.settings, ui.guide
        ui.show_main(6)
        ui.main.resize(800, 560)
        s.tabs.setCurrentIndex(2)
        for i, code in enumerate(CODES):
            s.language_box.setCurrentIndex(i)
            ui.app.processEvents()
            assert language() == code and s.gateway_guide_button.isVisible()
            QTest.mouseClick(s.gateway_guide_button, Qt.LeftButton)
            choose_custom(ui)
            for widget in (s.secret, s.models["provider"], s.models["decider"],
                           s.models["grounder"], s.models["stt"], s.save_button):
                g.advance()
                at(ui, widget)
                assert g.body.height() >= g.body.heightForWidth(g.body.width()) - 1, code
            g.end("done")
            assert not g.active and ui.main.pages.currentWidget() is s
            assert not custom_endpoint(tmp_path)
            s.reload()


@pytest.mark.parametrize("exit_via", ["skip", "close", "done"])
def test_leaving_tour_never_commits_edits(tmp_path, exit_via):
    with desktop(tmp_path) as ui:
        s, g = ui.main.settings, ui.guide
        ui.show_main(6)
        original = load_profile(tmp_path)
        saved = []
        s.saved.connect(saved.append)
        ui.start_gateway_guide()
        choose_custom(ui)
        type_at(ui, s.url, URL)
        g.advance()
        type_at(ui, s.secret, SAMPLE)
        if exit_via == "close":
            ui.main.close()
        elif exit_via == "skip":
            QTest.mouseClick(g.skip_button, Qt.LeftButton)
        else:
            g.end("done")
        until(lambda: not g.active)
        assert not saved and not custom_endpoint(tmp_path)
        assert load_profile(tmp_path) == original and not ui.store.jobs
        if exit_via != "close":
            assert ui.main.pages.currentWidget() is s


def test_invalid_save_never_marks_the_connection_as_configured(tmp_path):
    with desktop(tmp_path) as ui:
        s, g = ui.main.settings, ui.guide
        ui.show_main(6)
        ui.start_gateway_guide()
        choose_custom(ui)
        s.url.setText(URL)
        for _ in range(6):
            g.advance()
        at(ui, s.save_button)
        click_target(ui)
        assert g.active and "密钥" in s.feedback.text()
        assert not custom_endpoint(tmp_path) and not ui.store.jobs


@pytest.mark.skipif(sys.platform != "win32", reason="Windows current-user DPAPI")
def test_explicit_save_without_a_shared_file(tmp_path):
    with desktop(tmp_path) as ui:
        s, g = ui.main.settings, ui.guide
        ui.show_main(6)
        ui.start_gateway_guide()
        choose_custom(ui)
        type_at(ui, s.url, URL)
        g.advance()
        type_at(ui, s.secret, SAMPLE)
        for role in MODELS:
            g.advance()
            type_at(ui, s.models[role], "example/" + role)
        g.advance()
        at(ui, s.save_button)
        assert not custom_endpoint(tmp_path)
        click_target(ui)
        until(lambda: not g.active)
        assert not s.secret.text() and not ui.store.jobs
        assert read_gateway(tmp_path, tmp_path / "absent.txt") == (URL, SAMPLE)
        profile = load_profile(tmp_path)
        for name, prefix in MODELS.items():
            assert profile[name] == prefix + "example/" + name
        s.reload()
        assert s.source.currentData() == "custom" and s.url.text() == URL and not s.secret.text()
        s.source.setCurrentIndex(s.source.findData("shared"))
        assert custom_endpoint(tmp_path) == URL
        s.save_button.click()
        assert not custom_endpoint(tmp_path)


@pytest.mark.parametrize("suffix", ["/chat/completions", "/audio/transcriptions/"])
def test_invalid_endpoint_and_bearer_prefix_stay_on_correct_step(tmp_path, suffix):
    with desktop(tmp_path) as ui:
        ui.show_main(6)
        ui.start_gateway_guide()
        choose_custom(ui)
        s, g = ui.main.settings, ui.guide
        s.url.setText(URL + suffix)
        g.advance()
        assert g.target is s.url and "基础地址" in g.body.text()
        s.url.setText(URL)
        g.advance()
        s.secret.setText("Bearer " + SAMPLE)
        g.advance()
        assert g.target is s.secret and "Bearer" in g.body.text()
        assert SAMPLE not in g.body.text()
        g.previous()
        QTest.keyClicks(s.url, "/new")
        assert not s.secret.text()
        assert not custom_endpoint(tmp_path)
