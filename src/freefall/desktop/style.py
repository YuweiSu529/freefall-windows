"""Shared, DPI-aware vector icons and the two desktop palettes."""

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    "book": "M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5Q17 3 12 6v14",
    "task": "M4 4h11v5h5v11H4z M15 4l5 5 M8 12h6 M8 16h4",
    "queue": "M9 6h11M9 12h11M9 18h11M4 6h.5M4 12h.5M4 18h.5",
    "history": "M3 5v5h5 M4 10a8.5 8.5 0 1 1 1 7 M12 7v6l3 2",
    "route": "M7 19a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M22 5a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M7 19h9a3.5 3.5 0 0 0 0-7H8a3.5 3.5 0 0 1 0-7h9",
    "cache": "M12 2 2 7l10 5 10-5z M2 12l10 5 10-5 M2 17l10 5 10-5",
    "usage": "M3 3v18h18 M8 16v-4 M13 16V5 M18 16V9",
    "settings": "M3 6h9 M16 6h5M3 12h3 M10 12h11 M3 18h11 M18 18h3"
                "M12 6a2 2 0 1 1 4 0 2 2 0 1 1-4 0 M6 12a2 2 0 1 1 4 0 2 2 0 1 1-4 0"
                "M14 18a2 2 0 1 1 4 0 2 2 0 1 1-4 0",
    "mic": "M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z M5 11a7 7 0 0 0 14 0M12 18v4M9 22h6",
    "send": "M4 12h15M13 5l7 7-7 7",
    "float": "M3 6h18v12H3z M7 10h10 M7 14h5",
    "clock": "M12 3a9 9 0 1 1 0 18 9 9 0 1 1 0-18 M12 7v5l3 2",
    "list": "M4 6h16M4 12h12M4 18h8",
    "check": "M4 12l5 5L20 6",
}


def icon(name="logo", color="#637289", size=24):
    if name == "logo":
        shape = ('<rect x="0" y="0" width="24" height="24" rx="7" fill="#2563eb" stroke="none"/>'
                 '<path stroke="white" stroke-width="2.2" d="M5 7l7 4 7-4 M6 12l6 4 6-4"/>')
    else:
        shape = f'<path d="{PATHS[name]}"/>'
    xml = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{shape}</svg>')
    pic = QPixmap(size * 2, size * 2)
    pic.fill(Qt.transparent)
    painter = QPainter(pic)
    QSvgRenderer(QByteArray(xml.encode())).render(painter)
    painter.end()
    pic.setDevicePixelRatio(2)
    return QIcon(pic)


def stylesheet(dark):
    bg, pane, card, text, sub, edge, tint, blue, warn, hover = (
        ("#111725", "#161e2d", "#1b2638", "#eef3fc", "#a7b5c9", "#303e55", "#223e66", "#8dbaff", "#ffabb3", "#25334a")
        if dark else
        ("#f4f7fb", "#ffffff", "#ffffff", "#172941", "#62758e", "#dfe7f1", "#eaf1ff", "#215acd", "#bc3643", "#eef4fc")
    )
    return f"""
    QWidget {{ color:{text}; font:14px 'Microsoft YaHei UI'; }}
    QMainWindow, QDialog, QWidget#sheet, QScrollArea, QStackedWidget {{background:{bg};border:0;}}
    QFrame#sidebar {{background:{pane};border-right:1px solid {edge};}}
    QFrame#card {{background:{card};border:1px solid {edge};border-radius:14px;}}
    QFrame#inset {{background:{tint};border:0;border-radius:11px;}}
    QLabel {{border:0;background:transparent;}}
    QLabel#pageTitle {{font-size:24px;font-weight:700;}}
    QLabel#brand {{font-size:21px;font-weight:700;}}
    QLabel#sectionTitle {{font-size:16px;font-weight:600;}}
    QLabel#metric {{font-size:23px;font-weight:700;color:{blue};}}
    QLabel#muted {{font-size:13px;color:{sub};}}
    QLabel#hint {{font-size:12px;color:{sub};}}
    QLabel#alert {{color:{warn};font-size:13px;}}
    QLabel#status {{background:{tint};color:{blue};padding:4px 10px;border-radius:7px;font-weight:600;}}
    QPushButton {{background:{card};border:1px solid {edge};padding:8px 14px;border-radius:8px;min-height:19px;}}
    QPushButton:hover {{background:{hover};border-color:#8aaef3;}}
    QPushButton:pressed {{background:{tint};}}
    QPushButton#nav {{border:0;background:transparent;text-align:left;padding:12px 15px;color:{sub};font-size:15px;}}
    QPushButton#nav:hover {{background:{hover};}}
    QPushButton#example {{text-align:left;padding:11px;background:{bg};border:0;}}
    QPushButton#example:hover {{background:{tint};color:{blue};}}
    QPushButton#nav:checked {{background:{tint};color:{blue};font-weight:600;}}
    QPushButton#primary {{background:#2563eb;border:1px solid #2563eb;color:#fff;padding:9px 20px;font-weight:600;}}
    QPushButton#primary:hover {{background:#1c52c9;}}
    QPushButton#danger {{color:{warn};}}
    QPushButton#text {{border:0;color:{blue};background:transparent;padding:6px;}}
    QPushButton:disabled,QPushButton#primary:disabled {{background:{bg};border-color:{edge};color:{sub};}}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QKeySequenceEdit, QPlainTextEdit, QTextEdit {{
       background:{card};border:1px solid {edge};border-radius:8px;padding:7px 10px;selection-background-color:#3674de;}}
    QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QSpinBox:focus {{border:1px solid #5287ed;}}
    QPlainTextEdit#composer {{border:0;font-size:16px;padding:3px;}}
    QCheckBox {{spacing:8px;background:transparent;}}
    QComboBox QAbstractItemView,QMenu {{background:{card};color:{text};selection-background-color:{tint};
       selection-color:{blue};padding:6px;border:1px solid {edge};}}
    QComboBox::drop-down {{width:21px;border:0;}}
    QTableWidget {{background:{card};border:1px solid {edge};border-radius:10px;gridline-color:{edge};
       selection-background-color:{tint};selection-color:{blue};outline:0;}}
    QTableWidget::item {{padding:6px 8px;border-bottom:1px solid {edge};}}
    QHeaderView::section {{background:{hover};color:{sub};border:0;padding:11px;text-align:left;font-size:13px;}}
    QTabWidget::pane {{border:0;background:{bg};}}
    QTabBar::tab {{background:transparent;color:{sub};padding:10px 17px;border-bottom:2px solid transparent;}}
    QTabBar::tab:selected {{border-color:{blue};color:{blue};font-weight:bold;}}
    QScrollBar:vertical {{width:9px;background:transparent;margin:0;}}
    QScrollBar::handle:vertical {{background:{edge};min-height:24px;border-radius:4px;}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
    QSplitter::handle {{background:transparent;}}
    """
