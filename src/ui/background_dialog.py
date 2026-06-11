"""
src/ui/background_dialog.py
──────────────────────────────────────────────────────────────
First-time dialog asking the user to allow background running.

Shown once when user has a schedule configured and tries to
close the window for the first time.

Also used from Settings to toggle background_running on/off.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from src.ui.dialogs import load_settings, save_settings


_BG     = "#1a1a1e"
_BORDER = "#2e2e3e"
_TEXT   = "#e2e2e0"
_MUTED  = "#888884"
_ACCENT = "#1D9E75"


class BackgroundRunDialog(QDialog):
    """
    Asks user permission to run in background (minimize to tray).
    Returns True if user accepted.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Allow background running?")
        self.setMinimumWidth(440)
        self.setStyleSheet(f"QDialog{{background:{_BG};}}")
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)

        title = QLabel("🔄  Keep OzoneMaster running in background?")
        f = title.font()
        f.setPointSize(13); f.setWeight(QFont.Weight.Bold)
        title.setFont(f)
        title.setStyleSheet(f"color:{_TEXT};")
        root.addWidget(title)

        desc = QLabel(
            "You have scheduled scans or reminders configured.\n\n"
            "To run them automatically, OzoneMaster needs to stay active "
            "in the background when you close this window.\n\n"
            "When enabled:\n"
            "  • Closing the window minimizes to the system tray\n"
            "  • Scheduled scans and reminders fire at the configured time\n"
            "  • You can disable this anytime from Settings or the tray menu\n\n"
            "If disabled, scheduled tasks will be detected as missed on next launch."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet(f"font-size:12px;color:{_MUTED};line-height:1.5;")
        root.addWidget(desc)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{_BORDER};"); root.addWidget(sep)

        btn_row = QHBoxLayout(); btn_row.setSpacing(8)

        btn_no = QPushButton("No, quit when closed")
        btn_no.setStyleSheet(
            f"background:#222230;color:{_MUTED};border:1px solid {_BORDER};"
            "border-radius:5px;padding:8px 16px;font-size:12px;"
        )
        btn_no.clicked.connect(self._deny)

        btn_yes = QPushButton("Yes, run in background")
        btn_yes.setStyleSheet(
            f"background:#0e2318;color:{_ACCENT};border:1px solid {_ACCENT};"
            "border-radius:5px;padding:8px 20px;font-size:12px;font-weight:600;"
        )
        btn_yes.clicked.connect(self._allow)

        btn_row.addWidget(btn_no)
        btn_row.addStretch()
        btn_row.addWidget(btn_yes)
        root.addLayout(btn_row)

    def _allow(self):
        cfg = load_settings()
        cfg["background_running"]        = True
        cfg["background_running_asked"]  = True
        save_settings(cfg)
        self.accept()

    def _deny(self):
        cfg = load_settings()
        cfg["background_running"]        = False
        cfg["background_running_asked"]  = True
        save_settings(cfg)
        self.reject()
