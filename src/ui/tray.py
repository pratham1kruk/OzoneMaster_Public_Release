"""
src/ui/tray.py
──────────────────────────────────────────────────────────────
System tray icon for OzoneMaster background mode.

When background running is enabled, closing the main window
minimizes to tray instead of quitting. The scheduler continues
running, reminders still fire, and the app wakes back up when
the user opens it from the tray.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations
from pathlib import Path
import sys

from PySide6.QtWidgets import QSystemTrayIcon, QMenu, QApplication
from PySide6.QtGui import QIcon
from PySide6.QtCore import QObject, Signal


class TrayIcon(QObject):
    """
    System tray icon. Connects to main window to show/hide it.
    """
    show_window    = Signal()
    quit_requested = Signal()

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self._win    = main_window
        self._icon   = self._load_icon()
        self._tray   = QSystemTrayIcon(self._icon, self)
        self._tray.setToolTip("OzoneMaster — running in background")

        menu = QMenu()
        menu.setStyleSheet(
            "QMenu{background:#1a1a1e;color:#e2e2e0;border:1px solid #2e2e3e;"
            "border-radius:6px;padding:4px;}"
            "QMenu::item{padding:6px 20px;font-size:12px;}"
            "QMenu::item:selected{background:#1e2a4a;color:#7ab4f8;}"
        )

        act_open = menu.addAction("Open OzoneMaster")
        act_open.triggered.connect(self._open)

        menu.addSeparator()

        act_disable = menu.addAction("Disable background mode")
        act_disable.triggered.connect(self._disable_background)

        menu.addSeparator()

        act_quit = menu.addAction("Quit")
        act_quit.triggered.connect(self.quit_requested.emit)

        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_activated)

    def show(self):
        self._tray.show()

    def hide(self):
        self._tray.hide()

    def show_message(self, title: str, message: str, icon=QSystemTrayIcon.MessageIcon.Information):
        """Show a system tray notification bubble."""
        if self._tray.isVisible():
            self._tray.showMessage(title, message, icon, 8000)

    def _open(self):
        self._win.showNormal()
        self._win.raise_()
        self._win.activateWindow()

    def _disable_background(self):
        from src.ui.dialogs import load_settings, save_settings
        cfg = load_settings()
        cfg["background_running"] = False
        save_settings(cfg)
        self.quit_requested.emit()

    def _on_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._open()

    def _load_icon(self) -> QIcon:
        candidates = [
            Path(getattr(sys, "_MEIPASS", "")) / "ozonemaster_icon.svg",
            Path(__file__).parent.parent.parent / "ozonemaster_icon.svg",
            Path(__file__).parent.parent.parent / "assets" / "icons" / "ozonemaster.ico",
        ]
        for p in candidates:
            if p.exists():
                return QIcon(str(p))
        return QIcon()
