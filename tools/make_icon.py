#!/usr/bin/env python3
"""Render the app icon from the reactor itself, so there is no binary asset to
keep in sync. Writes docs/icon.png and build/icon.ico.

    python tools/make_icon.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from jarvis.ui.gui import ArcReactor  # noqa: E402

SIZE = 512


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    reactor = ArcReactor()
    reactor.resize(SIZE, SIZE)
    reactor.state = "idle"
    for _ in range(40):
        reactor._tick()
        app.processEvents()

    image = QImage(SIZE, SIZE, QImage.Format_ARGB32)
    image.fill(QColor("#05080d"))
    reactor.render(image)
    png = ROOT / "docs" / "icon.png"
    png.parent.mkdir(exist_ok=True)
    image.save(str(png))
    print(f"wrote {png}")

    try:
        from PIL import Image
    except ImportError:
        print("Pillow not installed, skipping the .ico (Windows icon)")
        return 0
    ico = ROOT / "build" / "icon.ico"
    with Image.open(png) as source:
        source.save(ico, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"wrote {ico}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
