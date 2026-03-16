"""ui/theme.py — Load and apply the QSS stylesheet."""

from pathlib import Path
from PySide6.QtWidgets import QApplication


THEME_PATH = Path(__file__).parent.parent.parent / "assets" / "themes" / "ozone.qss"


def apply_theme(app: QApplication) -> None:
    if THEME_PATH.exists():
        app.setStyleSheet(THEME_PATH.read_text(encoding="utf-8"))
    else:
        print(f"[theme] Warning: stylesheet not found at {THEME_PATH}")
