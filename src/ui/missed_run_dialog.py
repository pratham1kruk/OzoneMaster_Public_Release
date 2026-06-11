"""
src/ui/missed_run_dialog.py
──────────────────────────────────────────────────────────────
Dialog shown when OzoneMaster detects a missed scheduled run.

Options:
  - Run now      → execute pipeline immediately
  - Reschedule   → pick a new date/time
  - Skip         → dismiss, advance next_run_at

Shown on app startup and on Update mode entry.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QDateTimeEdit,
)
from PySide6.QtCore import Qt, QDateTime
from PySide6.QtGui import QFont


_BG     = "#1a1a1e"
_BORDER = "#2e2e3e"
_TEXT   = "#e2e2e0"
_MUTED  = "#888884"
_GOLD   = "#E59F00"
_ACCENT = "#1D9E75"
_DANGER = "#f07070"


class MissedRunDialog(QDialog):
    """
    Shows when a scheduled run was missed (app was closed at run time).
    """

    def __init__(self, missed_at: str, label: str,
                 on_run_now, on_reschedule, on_skip,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Missed scheduled task")
        self.setMinimumWidth(420)
        self.setStyleSheet(f"QDialog{{background:{_BG};}}")
        self._on_run        = on_run_now
        self._on_reschedule = on_reschedule
        self._on_skip       = on_skip
        self._new_dt: QDateTime | None = None
        self._build_ui(missed_at, label)

    def _build_ui(self, missed_at: str, label: str):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)

        title = QLabel(f"📅  Missed scheduled {label}")
        f = title.font()
        f.setPointSize(13); f.setWeight(QFont.Weight.Bold)
        title.setFont(f)
        title.setStyleSheet(f"color:{_GOLD};")
        root.addWidget(title)

        # Parse and format the missed datetime
        try:
            dt   = datetime.fromisoformat(missed_at.replace("Z", "+00:00"))
            fmt  = dt.strftime("%d %b %Y at %H:%M")
        except Exception:
            fmt  = missed_at

        msg = QLabel(
            f"OzoneMaster was closed when a scheduled <b>{label}</b> was due to run<br>"
            f"on <b>{fmt}</b>.<br><br>"
            "What would you like to do?"
        )
        msg.setWordWrap(True)
        msg.setTextFormat(Qt.TextFormat.RichText)
        msg.setStyleSheet(f"font-size:12px;color:{_MUTED};")
        root.addWidget(msg)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{_BORDER};"); root.addWidget(sep)

        # Reschedule date picker (shown when "Reschedule" clicked)
        self._dt_widget = QDateTimeEdit()
        self._dt_widget.setDisplayFormat("dd/MM/yyyy HH:mm")
        self._dt_widget.setCalendarPopup(True)
        self._dt_widget.setDateTime(QDateTime.currentDateTime().addSecs(3600))
        self._dt_widget.setMinimumDateTime(QDateTime.currentDateTime())
        self._dt_widget.hide()
        root.addWidget(self._dt_widget)

        self._confirm_btn = QPushButton("Confirm new time")
        self._confirm_btn.setStyleSheet(
            f"background:#0e2318;color:{_ACCENT};border:1px solid {_ACCENT};"
            "border-radius:5px;padding:7px 16px;font-size:12px;"
        )
        self._confirm_btn.hide()
        self._confirm_btn.clicked.connect(self._do_reschedule_confirm)
        root.addWidget(self._confirm_btn)

        # Buttons
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)

        btn_skip = QPushButton("Skip")
        btn_skip.setStyleSheet(
            f"background:#222230;color:{_MUTED};border:1px solid {_BORDER};"
            "border-radius:5px;padding:7px 16px;font-size:12px;"
        )
        btn_skip.clicked.connect(self._do_skip)

        self._btn_resched = QPushButton("Reschedule →")
        self._btn_resched.setStyleSheet(
            f"background:#1a2a40;color:#7ab4f8;border:1px solid #2a4a70;"
            "border-radius:5px;padding:7px 16px;font-size:12px;"
        )
        self._btn_resched.clicked.connect(self._toggle_reschedule)

        btn_run = QPushButton("Run now →")
        btn_run.setStyleSheet(
            f"background:#0e2318;color:{_ACCENT};border:1px solid {_ACCENT};"
            "border-radius:5px;padding:7px 20px;font-size:12px;font-weight:600;"
        )
        btn_run.clicked.connect(self._do_run)

        btn_row.addWidget(btn_skip)
        btn_row.addWidget(self._btn_resched)
        btn_row.addStretch()
        btn_row.addWidget(btn_run)
        root.addLayout(btn_row)

    def _toggle_reschedule(self):
        if self._dt_widget.isHidden():
            self._dt_widget.show()
            self._confirm_btn.show()
            self._btn_resched.setText("Cancel")
        else:
            self._dt_widget.hide()
            self._confirm_btn.hide()
            self._btn_resched.setText("Reschedule →")

    def _do_run(self):
        self.accept()
        self._on_run()

    def _do_skip(self):
        self.reject()
        self._on_skip()

    def _do_reschedule_confirm(self):
        qt_dt    = self._dt_widget.dateTime()
        new_iso  = qt_dt.toPython().replace(tzinfo=timezone.utc).isoformat()
        self.accept()
        self._on_reschedule(new_iso)
