"""
src/ui/schedule_warn_dialog.py
──────────────────────────────────────────────────────────────
Warning dialog shown N minutes before a scheduled scan/optimize.

Shows:
  - What will run (scan / optimize / both)
  - Countdown timer
  - Warning that internet will be disabled and VMs shut down
  - Three buttons: Run now / Skip today / Snooze 30 min

If user doesn't respond, auto-fires when countdown reaches 0.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
)
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFont


_BG     = "#1a1a1e"
_CARD   = "#1e1e26"
_BORDER = "#2e2e3e"
_TEXT   = "#e2e2e0"
_MUTED  = "#888884"
_GOLD   = "#E59F00"
_DANGER = "#f07070"
_ACCENT = "#1D9E75"


class ScheduleWarnDialog(QDialog):
    """
    Non-blocking warning dialog — fires signals to the scheduler.
    Counts down and auto-fires if not dismissed.
    """

    def __init__(self, seconds_remaining: int, label: str,
                 on_run_now, on_skip, on_snooze,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Scheduled task starting soon")
        self.setMinimumWidth(440)
        self.setWindowFlags(
            Qt.WindowType.Dialog |
            Qt.WindowType.WindowStaysOnTopHint |
            Qt.WindowType.WindowCloseButtonHint
        )
        self.setStyleSheet(f"QDialog{{background:{_BG};}}")

        self._seconds   = seconds_remaining
        self._on_run    = on_run_now
        self._on_skip   = on_skip
        self._on_snooze = on_snooze

        self._build_ui(label)

        # Countdown timer — ticks every second
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._tick)
        self._tick_timer.start()

    def _build_ui(self, label: str):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)

        # Icon + title
        title = QLabel(f"⏰  Scheduled {label} starting soon")
        f = title.font()
        f.setPointSize(14)
        f.setWeight(QFont.Weight.Bold)
        title.setFont(f)
        title.setStyleSheet(f"color:{_GOLD};")
        root.addWidget(title)

        # Countdown
        self._countdown_lbl = QLabel("")
        self._countdown_lbl.setStyleSheet(f"font-size:28px;font-weight:700;color:{_TEXT};")
        self._countdown_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._update_countdown_label()
        root.addWidget(self._countdown_lbl)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{_BORDER};"); root.addWidget(sep)

        # Warning message
        warn = QLabel(
            "⚠  The following will happen automatically:\n\n"
            "  • Internet access will be <b>disabled</b>\n"
            "  • Running virtual environments (WSL, Docker, VMs) will be <b>shut down</b>\n"
            "  • Disk optimization will begin\n\n"
            "Save any open work before the timer runs out."
        )
        warn.setWordWrap(True)
        warn.setTextFormat(Qt.TextFormat.RichText)
        warn.setStyleSheet(f"font-size:12px;color:{_MUTED};line-height:1.6;")
        root.addWidget(warn)

        sep2 = QFrame(); sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"color:{_BORDER};"); root.addWidget(sep2)

        # Buttons
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)

        btn_skip = QPushButton("Skip today")
        btn_skip.setStyleSheet(
            f"background:#2a1010;color:{_DANGER};border:1px solid #4a2020;"
            "border-radius:5px;padding:8px 16px;font-size:12px;"
        )
        btn_skip.clicked.connect(self._do_skip)

        btn_snooze = QPushButton("Snooze 30 min")
        btn_snooze.setStyleSheet(
            f"background:#222230;color:{_MUTED};border:1px solid {_BORDER};"
            "border-radius:5px;padding:8px 16px;font-size:12px;"
        )
        btn_snooze.clicked.connect(self._do_snooze)

        btn_run = QPushButton("Run now →")
        btn_run.setStyleSheet(
            f"background:#0e2318;color:{_ACCENT};border:1px solid {_ACCENT};"
            "border-radius:5px;padding:8px 20px;font-size:12px;font-weight:600;"
        )
        btn_run.clicked.connect(self._do_run)

        btn_row.addWidget(btn_skip)
        btn_row.addWidget(btn_snooze)
        btn_row.addStretch()
        btn_row.addWidget(btn_run)
        root.addLayout(btn_row)

    def _update_countdown_label(self):
        m = self._seconds // 60
        s = self._seconds % 60
        self._countdown_lbl.setText(f"{m:02d}:{s:02d}")
        # Color shifts red as time runs out
        if self._seconds <= 60:
            self._countdown_lbl.setStyleSheet(f"font-size:28px;font-weight:700;color:{_DANGER};")
        elif self._seconds <= 180:
            self._countdown_lbl.setStyleSheet(f"font-size:28px;font-weight:700;color:{_GOLD};")

    def _tick(self):
        self._seconds -= 1
        self._update_countdown_label()
        if self._seconds <= 0:
            self._tick_timer.stop()
            self._do_run()

    def _do_run(self):
        self._tick_timer.stop()
        self.accept()
        self._on_run()

    def _do_skip(self):
        self._tick_timer.stop()
        self.reject()
        self._on_skip()

    def _do_snooze(self):
        self._tick_timer.stop()
        self.reject()
        self._on_snooze(30)

    def closeEvent(self, event):
        # Closing dialog = snooze
        self._tick_timer.stop()
        self._on_snooze(30)
        event.accept()
