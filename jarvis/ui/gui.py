"""The desktop window: arc reactor, transcript, controls.

Everything is drawn with Qt's painter, so there are no image assets to ship and
the reactor animates at whatever the machine can manage. The animation is
visual only: it reacts to the microphone level while listening and to a
synthetic envelope while speaking, because there is no cheap way to measure
what the sound card is playing.
"""

from __future__ import annotations

import math
import os
import sys
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

BG = "#05080d"
PANEL = "#0a1119"
LINE = "#12212e"
CYAN = "#38d9ff"
AMBER = "#ffb648"
GREEN = "#3ce8a4"
WHITE = "#e8f6ff"
DIM = "#5d7789"

STATE_COLORS = {
    "idle": CYAN,
    "listening": AMBER,
    "thinking": WHITE,
    "speaking": GREEN,
    "error": "#ff5f6d",
}


class Bridge(QObject):
    """Carries callbacks from worker threads onto the Qt thread."""

    partial = Signal(str)
    heard = Signal(str)
    reply = Signal(str)
    state = Signal(str)
    level = Signal(float)
    status = Signal(str)


def mono(size: int, bold: bool = False, spacing: float = 0.0) -> QFont:
    for family in ("Consolas", "DejaVu Sans Mono", "Liberation Mono", "Courier New"):
        font = QFont(family, size)
        if QFont(family).exactMatch() or family == "Courier New":
            font.setBold(bold)
            if spacing:
                font.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
            return font
    font = QFont()
    font.setPointSize(size)
    font.setBold(bold)
    return font


class ArcReactor(QWidget):
    """Concentric rotating rings around a pulsing core."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(360, 360)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.state = "idle"
        self.phase = 0.0
        self.amplitude = 0.0
        self._target = 0.0
        self._levels = deque([0.0] * 64, maxlen=64)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)

    def set_state(self, state: str) -> None:
        self.state = state if state in STATE_COLORS else "idle"
        self.update()

    def set_level(self, value: float) -> None:
        self._target = max(self._target, max(0.0, min(1.0, value)))

    def _tick(self) -> None:
        speed = {"idle": 0.35, "listening": 0.9, "thinking": 1.6, "speaking": 1.1}.get(self.state, 0.4)
        self.phase = (self.phase + speed) % 360.0
        if self.state == "speaking":
            wobble = 0.35 + 0.35 * abs(math.sin(time.time() * 9.0)) + 0.2 * abs(math.sin(time.time() * 23.0))
            self.amplitude += (wobble - self.amplitude) * 0.25
            self._target = max(self._target, self.amplitude * 0.8)
        elif self.state == "thinking":
            self.amplitude += (0.45 + 0.15 * math.sin(time.time() * 3)) - self.amplitude
            self.amplitude *= 0.9
        else:
            self.amplitude += (self._target - self.amplitude) * 0.35
        self._levels.append(self._target)
        self._target *= 0.88
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect()
        cx, cy = rect.center().x(), rect.center().y() - 8
        radius = min(rect.width(), rect.height()) / 2 - 26
        if radius <= 10:
            return
        accent = QColor(STATE_COLORS.get(self.state, CYAN))

        # background glow
        glow = QRadialGradient(QPointF(cx, cy), radius * 1.1)
        inner = QColor(accent)
        inner.setAlpha(28 + int(self.amplitude * 46))
        glow.setColorAt(0.0, inner)
        mid = QColor(accent)
        mid.setAlpha(14)
        glow.setColorAt(0.5, mid)
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(cx, cy), radius * 1.1, radius * 1.1)

        # three rotating rings
        rings = (
            (1.0, 4.0, 1.0, 120.0, 40.0),
            (0.84, 2.6, -1.4, 90.0, 26.0),
            (0.66, 1.6, 2.1, 60.0, 18.0),
        )
        for factor, width, direction, span, gap in rings:
            r = radius * factor
            color = QColor(accent)
            color.setAlpha(150 if factor == 1.0 else 110)
            pen = QPen(color, width)
            pen.setCapStyle(Qt.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            offset = self.phase * direction
            angle = offset
            while angle < offset + 360:
                painter.drawArc(
                    QRectF(cx - r, cy - r, 2 * r, 2 * r),
                    int(angle * 16),
                    int(span * 16),
                )
                angle += span + gap

        # tick ring
        ticks = 72
        for index in range(ticks):
            angle = math.radians(index * 360.0 / ticks - self.phase * 0.35)
            long_tick = index % 6 == 0
            outer = radius * 1.08
            inner_r = radius * (1.02 if long_tick else 1.045)
            color = QColor(accent)
            color.setAlpha(190 if long_tick else 70)
            painter.setPen(QPen(color, 2.0 if long_tick else 1.0))
            painter.drawLine(
                QPointF(cx + math.cos(angle) * inner_r, cy + math.sin(angle) * inner_r),
                QPointF(cx + math.cos(angle) * outer, cy + math.sin(angle) * outer),
            )

        # core
        core = radius * (0.26 + 0.05 * self.amplitude)
        core_gradient = QRadialGradient(QPointF(cx, cy), core * 1.45)
        bright = QColor(accent).lighter(150)
        bright.setAlpha(230)
        core_gradient.setColorAt(0.0, bright)
        core_gradient.setColorAt(0.45, QColor(accent))
        core_gradient.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(core_gradient)
        painter.drawEllipse(QPointF(cx, cy), core * 1.45, core * 1.45)

        white = QColor(255, 255, 255, 235)
        painter.setBrush(white)
        painter.drawEllipse(QPointF(cx, cy), core * 0.30, core * 0.30)

        # equaliser under the reactor
        bars = 56
        base_y = cy + radius * 1.30
        width = max(2.0, (radius * 1.55) / (bars * 1.7))
        levels = list(self._levels)[-bars:]
        for index, value in enumerate(levels):
            height = 2.0 + value * radius * 0.26
            x = cx - (bars * width * 1.7) / 2 + index * width * 1.7
            color = QColor(accent)
            color.setAlpha(45 + int(value * 185))
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(x, base_y - height, width, height), width / 2, width / 2)


class JarvisWindow(QMainWindow):
    listen_requested = Signal()
    stop_requested = Signal()
    text_submitted = Signal(str)
    wake_toggled = Signal(bool)

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("Tito Jarvis")
        self.resize(1180, 760)
        self.setMinimumSize(920, 620)
        self._build()
        self._clock = QTimer(self)
        self._clock.timeout.connect(self._update_clock)
        self._clock.start(1000)
        self._update_clock()
        self.set_state("idle")
        self.show_message(
            "JARVIS",
            "Local core online. No network connection is used. Say \"Jarvis\" or press Listen, "
            "or type a command below. Say \"help\" for what I can do.",
        )

    # -- construction ------------------------------------------------------
    def _build(self) -> None:
        self.setStyleSheet(f"QMainWindow {{ background: {BG}; }}")
        root = QWidget()
        root.setStyleSheet(f"background: {BG}; color: {WHITE};")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 12)
        outer.setSpacing(12)
        outer.addWidget(self._header())

        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self._left_column(), 5)
        body.addWidget(self._right_column(), 6)
        outer.addLayout(body, 1)
        outer.addWidget(self._controls())
        outer.addWidget(self._footer())

    def _header(self) -> QWidget:
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(4, 0, 4, 0)
        title = QLabel("TITO JARVIS")
        title.setFont(mono(15, bold=True, spacing=6))
        title.setStyleSheet(f"color: {CYAN};")
        subtitle = QLabel("// OFFLINE VOICE CORE")
        subtitle.setFont(mono(9, spacing=2))
        subtitle.setStyleSheet(f"color: {DIM};")
        left = QHBoxLayout()
        left.setSpacing(12)
        left.addWidget(title)
        left.addWidget(subtitle)
        left.addStretch(1)
        layout.addLayout(left, 1)
        self.clock_label = QLabel("--:--:--")
        self.clock_label.setFont(mono(13, spacing=3))
        self.clock_label.setStyleSheet(f"color: {WHITE};")
        layout.addWidget(self.clock_label)
        self.pill = QLabel("IDLE")
        self.pill.setFont(mono(9, bold=True, spacing=3))
        self.pill.setAlignment(Qt.AlignCenter)
        self.pill.setFixedWidth(110)
        self._style_pill(CYAN)
        layout.addWidget(self.pill)
        return bar

    def _left_column(self) -> QWidget:
        panel = QFrame()
        panel.setStyleSheet(f"background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px;")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 12)
        self.reactor = ArcReactor()
        layout.addWidget(self.reactor, 1)
        self.state_label = QLabel("STANDBY")
        self.state_label.setFont(mono(11, bold=True, spacing=4))
        self.state_label.setAlignment(Qt.AlignCenter)
        self.state_label.setStyleSheet(f"color: {CYAN}; border: none;")
        layout.addWidget(self.state_label)
        self.hint_label = QLabel("say: jarvis, what time is it")
        self.hint_label.setFont(mono(9))
        self.hint_label.setAlignment(Qt.AlignCenter)
        self.hint_label.setStyleSheet(f"color: {DIM}; border: none;")
        layout.addWidget(self.hint_label)
        return panel

    def _right_column(self) -> QWidget:
        panel = QFrame()
        panel.setStyleSheet(f"background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px;")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        caption = QLabel("TRANSCRIPT")
        caption.setFont(mono(9, bold=True, spacing=4))
        caption.setStyleSheet(f"color: {DIM}; border: none;")
        layout.addWidget(caption)
        self.transcript = QTextBrowser()
        self.transcript.setOpenExternalLinks(False)
        self.transcript.setFrameShape(QFrame.NoFrame)
        self.transcript.setStyleSheet(
            f"QTextBrowser {{ background: transparent; color: {WHITE}; border: none; "
            f"font-family: 'Consolas','DejaVu Sans Mono','Liberation Mono',monospace; font-size: 12pt; }}"
        )
        layout.addWidget(self.transcript, 1)
        self.partial_label = QLabel("")
        self.partial_label.setFont(mono(10))
        self.partial_label.setWordWrap(True)
        self.partial_label.setStyleSheet(f"color: {AMBER}; border: none;")
        layout.addWidget(self.partial_label)
        return panel

    def _controls(self) -> QWidget:
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setSpacing(10)
        self.input = QLineEdit()
        self.input.setPlaceholderText("type a command and press Enter")
        self.input.setFont(mono(11))
        self.input.setStyleSheet(
            f"QLineEdit {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 8px; "
            f"padding: 10px 12px; color: {WHITE}; }}"
            f"QLineEdit:focus {{ border: 1px solid {CYAN}; }}"
        )
        self.input.returnPressed.connect(self._submit)
        layout.addWidget(self.input, 1)
        self.listen_button = self._button("LISTEN  (F2)", CYAN)
        self.listen_button.clicked.connect(self.listen_requested.emit)
        layout.addWidget(self.listen_button)
        self.stop_button = self._button("STOP  (Esc)", "#ff6b7a")
        self.stop_button.clicked.connect(self.stop_requested.emit)
        layout.addWidget(self.stop_button)
        return bar

    def _button(self, text: str, color: str) -> QPushButton:
        button = QPushButton(text)
        button.setFont(mono(9, bold=True, spacing=2))
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(
            f"QPushButton {{ background: transparent; border: 1px solid {color}; color: {color}; "
            f"border-radius: 8px; padding: 10px 16px; }}"
            f"QPushButton:hover {{ background: rgba(255,255,255,0.06); }}"
            f"QPushButton:pressed {{ background: rgba(255,255,255,0.12); }}"
        )
        return button

    def _footer(self) -> QWidget:
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(4, 0, 4, 0)
        self.status_label = QLabel("")
        self.status_label.setFont(mono(8))
        self.status_label.setStyleSheet(f"color: {DIM};")
        layout.addWidget(self.status_label, 1)
        return bar

    # -- behaviour ---------------------------------------------------------
    def _submit(self) -> None:
        text = self.input.text().strip()
        if text:
            self.input.clear()
            self.text_submitted.emit(text)

    def _update_clock(self) -> None:
        self.clock_label.setText(time.strftime("%H:%M:%S"))

    def _style_pill(self, color: str) -> None:
        self.pill.setStyleSheet(
            f"color: {color}; border: 1px solid {color}; border-radius: 10px; padding: 3px 0;"
        )

    def set_state(self, state: str) -> None:
        color = STATE_COLORS.get(state, CYAN)
        self.reactor.set_state(state)
        self._style_pill(color)
        self.pill.setText(state.upper())
        self.state_label.setText(
            {
                "idle": "STANDBY",
                "listening": "LISTENING",
                "thinking": "PROCESSING",
                "speaking": "SPEAKING",
                "error": "ERROR",
            }.get(state, state.upper())
        )
        self.state_label.setStyleSheet(f"color: {color}; border: none;")
        self.listen_button.setEnabled(state in ("idle", "error"))
        self.input.setEnabled(state != "listening")

    def set_partial(self, text: str) -> None:
        self.partial_label.setText(f"hearing: {text}" if text else "")

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def set_hint(self, text: str) -> None:
        self.hint_label.setText(text)

    def show_message(self, speaker: str, text: str) -> None:
        color = CYAN if speaker == "JARVIS" else AMBER
        safe = (
            text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
        )
        html = (
            f"<div style='margin-top:14px;'>"
            f"<span style='color:{color}; font-size:9pt; letter-spacing:3px;'>{speaker}</span>"
            f"<div style='color:#d7ecf7; margin-top:4px;'>{safe}</div></div>"
        )
        self.transcript.append(html)
        bar = self.transcript.verticalScrollBar()
        bar.setValue(bar.maximum())

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_F2:
            self.listen_requested.emit()
            return
        if event.key() == Qt.Key_Escape:
            self.stop_requested.emit()
            return
        super().keyPressEvent(event)


def _ensure_app() -> QApplication:
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    return app


def run(app_controller, self_test_path: str = "") -> int:
    """Start the window. `app_controller` is a jarvis.app.AssistantApp."""
    qt_app = _ensure_app()
    window = JarvisWindow(app_controller)
    app_controller.attach_window(window)
    window.listen_requested.connect(app_controller.start_listening)
    window.stop_requested.connect(app_controller.stop_all)
    window.text_submitted.connect(app_controller.handle_text)
    window.set_status(app_controller.status_line())

    if self_test_path:
        window.show_message("YOU", "jarvis, system status")
        window.show_message(
            "JARVIS",
            "System status: memory 3.1 of 15.5 GB, disk 92.4 GB free, up 4 hours, 12 minutes, "
            "battery 87 percent, host thinkpad.",
        )
        shots = []
        base = Path(self_test_path)
        for state, path in (("speaking", base), ("listening", base.with_name(base.stem + "-listening" + base.suffix))):
            window.set_state(state)
            window.set_partial("what time is it" if state == "listening" else "")
            for step in range(40):
                qt_app.processEvents()
                window.reactor.set_level(0.25 + 0.55 * abs(math.sin(step / 4.0)))
                window.reactor._tick()
                time.sleep(0.012)
            window.grab().save(str(path))
            shots.append(str(path))
        window.close()
        print("self test wrote " + ", ".join(shots))
        return 0

    window.show()
    return qt_app.exec()
