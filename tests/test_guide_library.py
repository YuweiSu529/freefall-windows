"""Only synthetic settings and tasks. Cover the availability of every help topic."""
from __future__ import annotations

import os
from string import Formatter

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from freefall.desktop.guide_library import TOPICS
from freefall.desktop.i18n import CATALOG, CODES, GUIDE_RECORDS, GUIDE_SETTINGS, GUIDE_SIMULATION, set_language
from freefall.desktop.preferences import custom_endpoint
from freefall.desktop.style import PATHS
from test_desktop_guide import desktop, positioned, until


COUNTS = {
    "gateway": 8, "home": 7, "bar": 10, "queue": 6, "history": 6, "result": 9,
    "explore": 3, "routes": 3, "stats": 5, "safety": 12, "appearance": 8, "keys": 9,
}


def test_tutorial_catalog():
    def fields(s):
        return sorted(k for _, k, _, _ in Formatter().parse(s) if k is not None)

    assert set(COUNTS) == set(TOPICS)
    for symbol, title, labels in TOPICS.values():
        assert symbol in PATHS and title in CATALOG
        assert all(item in CATALOG or item in ("URL", "Key") for item in labels)
    for catalog in (GUIDE_RECORDS, GUIDE_SETTINGS, GUIDE_SIMULATION):
        for source, translations in catalog.items():
            assert len(translations) == len(CODES)-1
            assert all(t.strip() and fields(source) == fields(t) for t in translations)


@pytest.mark.parametrize("code", CODES)
def test_all_topics_can_be_viewed_without_changing_any_setting(tmp_path, code):
    try:
        with desktop(tmp_path) as ui:
            main, guide = ui.main, ui.guide
            ui.show_main(6)
            main.resize(800, 560)
            main.settings.tabs.setCurrentIndex(2)
            main.settings.models["provider"].setText("sample/draft")
            main.edit.setPlainText("draft")
            ui.app.processEvents()
            main.library_button.click()
            guide.library.language_box.setCurrentIndex(CODES.index(code))
            guide.library.language_box.setFocus()
            ui.app.processEvents()
            assert guide.topic == "directory" and guide.library.isVisible()
            profile = (tmp_path / "freefall-windows.toml").read_bytes()
            for topic, count in COUNTS.items():
                guide.library.buttons[topic].click()
                ui.app.processEvents()
                assert guide.topic == topic and len(guide.steps) == count
                for i, (_, symbol, title, body) in enumerate(guide.steps):
                    ui.app.processEvents()
                    ui.app.processEvents()
                    assert symbol in PATHS and title in CATALOG and body in CATALOG
                    assert positioned(guide), (topic, i, code, guide.highlight, guide.card.geometry())
                    target = guide.target
                    center = target.mapTo(main, target.rect().center())
                    hit = main.childAt(center)
                    if topic == "gateway":
                        assert hit is target
                    else:
                        assert hit is guide or guide.isAncestorOf(hit)
                    assert guide.body.text() and guide.body.height() >= guide.body.heightForWidth(guide.body.width())-1
                    if i + 1 < count:
                        guide.advance()
                guide.directory_button.click()
                ui.app.processEvents()
                assert main.pages.count() == 7 and guide.library.isVisible()
            guide.library.exit.click()
            assert not guide.active and not ui.store.jobs
            assert main.pages.currentIndex() == 6 and main.settings.tabs.currentIndex() == 2
            assert not custom_endpoint(tmp_path)
            assert (tmp_path / "freefall-windows.toml").read_bytes() == profile
            assert main.edit.toPlainText() == "draft" and main.settings.models["provider"].text() == "sample/draft"
    finally:
        set_language("zh-CN")


def test_help_keyboard_and_inert_destructive_buttons(tmp_path):
    with desktop(tmp_path) as ui:
        ui.show_main(0)
        ui.app.processEvents()
        g = ui.guide
        QTest.keyClick(ui.main, Qt.Key_F1)
        until(lambda: g.library.isVisible())
        QTest.keyClick(g.library.buttons["history"], Qt.Key_Return)
        until(lambda: g.topic == "history" and positioned(g))
        for i in range(len(g.steps)-1):
            g.advance()
        assert g.target is ui.main.delete_record
        clicks = []
        g.target.clicked.connect(lambda: clicks.append(True))
        point = g.target.mapTo(ui.main, g.target.rect().center())
        hit = ui.main.childAt(point)
        QTest.mouseClick(hit, Qt.LeftButton, pos=hit.mapFrom(ui.main, point))
        assert not clicks and not ui.store.jobs
        QTest.keyClick(g.next_button, Qt.Key_F1)
        until(lambda: g.library.isVisible())
        g.library.buttons["bar"].click()
        assert g.simulation is not None
        ui.change_language(CODES.index("en"))
        assert g.simulation and g.active
        ui.main.close()
        assert not g.active and g.simulation is None and ui.main.pages.count() == 7
        set_language("zh-CN")
