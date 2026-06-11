"""
src/ui/reminder_dialog.py
──────────────────────────────────────────────────────────────
Reminder-only schedule dialog.
Sets a recurring reminder (notification) at a specified time.
Does NOT trigger scan or optimize — just a notification.

Saved to settings.json under "reminder_schedule":
  {
    "frequency":          "Daily" | "Weekly" | "Monthly" | "Disabled",
    "time":               "11:00",
    "timezone":           "IST" | "UTC",
    "background_running": true,
    "next_remind_at":     "2026-06-12T05:30:00+00:00",
  }
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
    QCheckBox, QPushButton, QFrame, QWidget, QTimeEdit, QButtonGroup, QRadioButton,
)
from PySide6.QtCore import QTime, Qt
from PySide6.QtGui import QFont

from src.ui.dialogs import load_settings, save_settings, _h, _body, _btn, _divider


_IST_OFFSET = timedelta(hours=5, minutes=30)


def _to_utc(time_str: str, tz: str) -> str:
    """Convert HH:MM in given tz to UTC ISO string for today."""
    h, m = map(int, time_str.split(":"))
    now   = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    local = now.replace(hour=h, minute=m)
    if tz == "IST":
        local = local - _IST_OFFSET
    if local <= now:
        local += timedelta(days=1)
    return local.isoformat()


class ReminderDialog(QDialog):
    """Schedule a reminder notification — no scan, no optimize."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Schedule reminder")
        self.setMinimumWidth(420)
        self.setStyleSheet("QDialog{background:#1a1a1e;}")

        cfg   = load_settings()
        sched = cfg.get("reminder_schedule", {})

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 20)
        root.setSpacing(14)

        root.addWidget(_h("🔔  Schedule reminder"))
        root.addWidget(_body(
            "Get a notification at the configured time reminding you to "
            "run a disk scan or check your virtual disks. No automatic "
            "action is taken — it's just a reminder."
        ))
        root.addWidget(_divider())

        # ── Frequency ─────────────────────────────────────────
        freq_row = QHBoxLayout()
        fl = QLabel("Frequency:")
        fl.setStyleSheet("font-size:12px;color:#c0c0bc;min-width:110px;")
        self._freq = QComboBox()
        self._freq.addItems(["Disabled", "Daily", "Weekly", "Monthly"])
        saved_freq = sched.get("frequency", "Disabled")
        self._freq.setCurrentText(saved_freq)
        freq_row.addWidget(fl)
        freq_row.addWidget(self._freq)
        freq_row.addStretch()
        root.addLayout(freq_row)

        # ── Time ──────────────────────────────────────────────
        time_row = QHBoxLayout()
        tl = QLabel("Remind at:")
        tl.setStyleSheet("font-size:12px;color:#c0c0bc;min-width:110px;")
        self._time_edit = QTimeEdit()
        self._time_edit.setDisplayFormat("HH:mm")
        self._time_edit.setTime(QTime.fromString(sched.get("time", "09:00"), "HH:mm"))
        time_row.addWidget(tl)
        time_row.addWidget(self._time_edit)
        time_row.addStretch()
        root.addLayout(time_row)

        # ── Timezone ──────────────────────────────────────────
        tz_row = QHBoxLayout()
        tzl = QLabel("Timezone:")
        tzl.setStyleSheet("font-size:12px;color:#c0c0bc;min-width:110px;")
        self._tz_ist = QRadioButton("IST (India Standard Time)")
        self._tz_utc = QRadioButton("UTC")
        self._tz_ist.setStyleSheet("font-size:12px;color:#c0c0bc;")
        self._tz_utc.setStyleSheet("font-size:12px;color:#c0c0bc;")
        bg = QButtonGroup(self)
        bg.addButton(self._tz_ist)
        bg.addButton(self._tz_utc)
        if sched.get("timezone", "IST") == "IST":
            self._tz_ist.setChecked(True)
        else:
            self._tz_utc.setChecked(True)
        tz_row.addWidget(tzl)
        tz_row.addWidget(self._tz_ist)
        tz_row.addWidget(self._tz_utc)
        tz_row.addStretch()
        root.addLayout(tz_row)

        # ── Background running ────────────────────────────────
        root.addWidget(_divider())
        self._chk_bg = QCheckBox(
            "Run OzoneMaster in background (required for reminders to fire)"
        )
        self._chk_bg.setChecked(cfg.get("background_running", False))
        self._chk_bg.setStyleSheet("font-size:12px;color:#7ab4f8;")
        root.addWidget(self._chk_bg)

        # ── Preview ───────────────────────────────────────────
        self._preview = QLabel("")
        self._preview.setStyleSheet("font-size:11px;color:#1D9E75;")
        root.addWidget(self._preview)
        self._update_preview()
        self._freq.currentIndexChanged.connect(lambda _: self._update_preview())
        self._time_edit.timeChanged.connect(lambda _: self._update_preview())
        self._tz_ist.toggled.connect(lambda _: self._update_preview())

        # ── Buttons ───────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        bc = _btn("Cancel")
        bc.clicked.connect(self.reject)
        bs = _btn("Save reminder", primary=True)
        bs.clicked.connect(self._save)
        btn_row.addWidget(bc)
        btn_row.addWidget(bs)
        root.addLayout(btn_row)

    def _tz(self) -> str:
        return "IST" if self._tz_ist.isChecked() else "UTC"

    def _update_preview(self):
        freq = self._freq.currentText()
        if freq == "Disabled":
            self._preview.setText("Reminders disabled")
            self._preview.setStyleSheet("font-size:11px;color:#555;")
            return
        t  = self._time_edit.time().toString("HH:mm")
        tz = self._tz()
        self._preview.setText(f"Next reminder: {freq} at {t} {tz}")
        self._preview.setStyleSheet("font-size:11px;color:#1D9E75;")

    def _save(self):
        cfg  = load_settings()
        t    = self._time_edit.time().toString("HH:mm")
        tz   = self._tz()
        freq = self._freq.currentText()

        next_remind = _to_utc(t, tz) if freq != "Disabled" else None

        cfg["reminder_schedule"] = {
            "frequency":    freq,
            "time":         t,
            "timezone":     tz,
            "next_remind_at": next_remind,
        }
        cfg["background_running"] = self._chk_bg.isChecked()
        save_settings(cfg)

        from src.core.logger import OzoneLogger
        OzoneLogger.get().ok(f"Reminder saved: {freq} at {t} {tz}")
        self.accept()
