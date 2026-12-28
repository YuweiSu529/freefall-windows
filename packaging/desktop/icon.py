"""Render the launcher's multi-resolution icon from the desktop application's own vector logo."""

import io
import os
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from freefall.desktop.style import icon  # noqa: E402


def build():
    app = QGuiApplication.instance() or QGuiApplication([])
    root = Path(__file__).resolve().parents[2]
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not icon(size=256).pixmap(256, 256).save(buf, "PNG"):
        raise RuntimeError("Unable to render Freefall logo")
    sizes = [(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)]
    with Image.open(io.BytesIO(bytes(buf.data()))) as logo:
        logo.convert("RGBA").save(root / "Freefall.ico", format="ICO", sizes=sizes, bitmap_format="bmp")
    app.quit()


if __name__ == "__main__":
    build()
