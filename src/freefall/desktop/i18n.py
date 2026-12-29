"""Runtime UI language. Only program-owned strings are translated, locally, without model calls."""
from __future__ import annotations

from functools import lru_cache
import re
from string import Formatter

from .guide_records import STRINGS as GUIDE_RECORDS
from .guide_settings import STRINGS as GUIDE_SETTINGS
from .guide_simulation import STRINGS as GUIDE_SIMULATION
from .strings_app import STRINGS as APP
from .strings_settings import STRINGS as SETTINGS
from .strings_feedback import STRINGS as FEEDBACK
from .strings_window import STRINGS as WINDOW

LANGUAGES = {
    "zh-CN": "简体中文", "zh-TW": "繁體中文", "en": "English", "ja": "日本語",
    "ko": "한국어", "fr": "Français", "de": "Deutsch", "es": "Español", "ru": "Русский",
}
CODES = tuple(LANGUAGES)
CATALOG = {**GUIDE_RECORDS, **GUIDE_SETTINGS, **GUIDE_SIMULATION, **SETTINGS, **FEEDBACK, **WINDOW, **APP}
_current = CODES[0]


def language() -> str:
    return _current


def set_language(code: str) -> None:
    global _current
    _current = code if isinstance(code, str) and code in LANGUAGES else CODES[0]


def language_box():
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
    from PySide6.QtWidgets import QComboBox

    class LanguageBox(QComboBox):
        def paintEvent(self, event):
            super().paintEvent(event)
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor("#8096b3"), 1.6))
            x, y = self.width() - 15, self.height() / 2
            painter.drawPolyline(QPolygonF([QPointF(x-4, y-2), QPointF(x, y+2), QPointF(x+4, y-2)]))
            painter.end()

    box = LanguageBox()
    box.setStyleSheet("QComboBox::down-arrow { image: none; width: 0; height: 0; }")
    for code, name in LANGUAGES.items():
        box.addItem(name, code)
    box.setCurrentIndex(CODES.index(language()))
    box.setAccessibleName("Language / 语言")
    box.setToolTip("Language / 语言")
    box.setMaxVisibleItems(len(CODES))
    return box


def tr(text: str, *values) -> str:
    key = text if text in CATALOG else text.strip()
    if _current != CODES[0] and key in CATALOG:
        value = CATALOG[key][CODES.index(_current) - 1]
        text = text.replace(key, value, 1)
    return text.format(*values) if values else text


@lru_cache(maxsize=1)
def _templates():
    """Recognize status templates stored in older histories and the worker protocol."""
    templates = []
    for source in CATALOG:
        if "{" not in source:
            continue
        parts, fields, size = [], [], 0
        for literal, field, _, _ in Formatter().parse(source):
            parts.append(re.escape(literal))
            size += len(literal)
            if field is not None:
                fields.append(int(field) if field else len(fields))
                parts.append("(.+?)")
        if size > 1 and fields and len(fields) <= 3 and len(fields) == len(set(fields)):
            templates.append((size, re.compile("".join(parts)), source, fields))
    return sorted(templates, key=lambda item: -item[0])


def message(text: str, depth=0) -> str:
    """Translate system status and error strings, never task text, model answers or editor data."""
    if not text or _current == CODES[0] or depth >= 4:
        return text
    if text in CATALOG or text.strip() in CATALOG:
        return tr(text)
    if "\n" in text:
        return "\n".join(message(line, depth + 1) for line in text.split("\n"))
    if len(text) <= 1000 and re.search(r"[\u3400-\u9fff]", text):
        for _, pattern, source, fields in _templates():
            if found := pattern.fullmatch(text):
                args = [""] * (max(fields) + 1)
                for idx, val in zip(fields, found.groups()):
                    args[idx] = message(val, depth + 1)
                return tr(source, *args)
    if " · " in text:
        return " · ".join(message(part, depth + 1) for part in text.split(" · "))
    return text


def bind_ui(root):
    """Remember source labels once. Avoid reverse translation and preserve all user-entered values."""
    from PySide6.QtCore import QSignalBlocker
    from PySide6.QtWidgets import (
        QAbstractButton, QAbstractSpinBox, QComboBox, QDoubleSpinBox, QLabel, QLineEdit,
        QPlainTextEdit, QSpinBox, QTabWidget, QTableWidget, QTextEdit, QWidget,
    )

    def bind(widget, getter, setter, *args):
        value = getter(*args)
        if value and (value.strip() in CATALOG or value in CATALOG):
            entries.append((widget, setter, args, value))

    def register(widget):
        if widget.property("i18n_skip"):
            return
        if widget is not root and hasattr(widget, "_translation_entries"):
            nested.append(widget)
            return
        if widget is root:
            bind(widget, widget.windowTitle, widget.setWindowTitle)
        bind(widget, widget.toolTip, widget.setToolTip)
        bind(widget, widget.accessibleName, widget.setAccessibleName)
        if isinstance(widget, (QLabel, QAbstractButton)):
            bind(widget, widget.text, widget.setText)
        elif isinstance(widget, (QLineEdit, QPlainTextEdit, QTextEdit)):
            bind(widget, widget.placeholderText, widget.setPlaceholderText)
            return
        elif isinstance(widget, QComboBox):
            if not widget.isEditable():
                for i in range(widget.count()):
                    bind(widget, widget.itemText, widget.setItemText, i)
            return
        elif isinstance(widget, QTabWidget):
            for i in range(widget.count()):
                bind(widget, widget.tabText, widget.setTabText, i)
        elif isinstance(widget, QTableWidget):
            for i in range(widget.columnCount()):
                item = widget.horizontalHeaderItem(i)
                if item is not None:
                    bind(widget, item.text, item.setText)
        elif isinstance(widget, QAbstractSpinBox):
            if isinstance(widget, (QDoubleSpinBox, QSpinBox)):
                bind(widget, widget.suffix, widget.setSuffix)
                bind(widget, widget.prefix, widget.setPrefix)
            return
        for child in widget.children():
            if isinstance(child, QWidget) and not child.isWindow():
                register(child)

    if not hasattr(root, "_translation_entries"):
        entries, nested = [], []
        register(root)
        root._translation_entries = entries, nested
    entries, nested = root._translation_entries
    for widget, setter, args, source in entries:
        with QSignalBlocker(widget):
            setter(*args, tr(source))
    for section in nested:
        bind_ui(section)
