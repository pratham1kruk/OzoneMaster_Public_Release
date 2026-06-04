"""main.py — OzoneMaster entry point.

shell=False enforced everywhere — no shell string execution.

Fixes applied (2026-05-30):
  • Icon loading: resolves SVG and ICO via PyInstaller _MEIPASS + project root
    fallback chain so the top-left window icon is always visible.
  • Linux / WSL path compatibility: no Windows-only assumptions at import time.
"""

import sys
import os
from pathlib import Path


# ─────────────────────────────────────────────────────────────────────
# Icon resolution — called before QApplication to locate the file,
# but QIcon is created after QApplication exists.
# ─────────────────────────────────────────────────────────────────────

def _resolve_icon() -> Path | None:
    """
    Return the best available icon path, or None if nothing is found.

    Search order (first match wins):
      1. PyInstaller bundle root (_MEIPASS)         — SVG preferred, then ICO
      2. Project root next to main.py               — SVG preferred, then ICO
      3. assets/icons/ relative to project root     — ICO
    """
    # PyInstaller bundles assets relative to _MEIPASS
    bundle = Path(getattr(sys, "_MEIPASS", ""))

    candidates: list[Path] = []

    if bundle.exists():
        candidates += [
            bundle / "ozonemaster_icon.svg",
            bundle / "assets" / "icons" / "ozonemaster.ico",
        ]

    # Project root (running from source or as installed package)
    root = Path(__file__).parent.resolve()
    candidates += [
        root / "ozonemaster_icon.svg",
        root / "assets" / "icons" / "ozonemaster.ico",
        root / "assets" / "icons" / "ozonemaster.png",   # Linux fallback
    ]

    for p in candidates:
        if p.exists():
            return p

    return None


# ─────────────────────────────────────────────────────────────────────
# Privilege helpers
# ─────────────────────────────────────────────────────────────────────

def _check_privileges() -> bool:
    if sys.platform == "win32":
        import ctypes
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return os.geteuid() == 0


def _relaunch_as_admin():
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, " ".join(sys.argv), None, 1
        )
        sys.exit(0)
    else:
        os.execvp("sudo", ["sudo", sys.executable] + sys.argv)


# ─────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────

def main():
    import argparse

    parser = argparse.ArgumentParser(description="OzoneMaster — Virtual disk optimizer")
    parser.add_argument(
        "--pro", action="store_true",
        help="Enable Pro tier for this session (.vmdk/.vdi/.qcow2 unlocked). "
             "Permanently saves version=pro to settings.json."
    )
    parser.add_argument(
        "--skip-admin-check", action="store_true",
        help="[DEV] Skip admin/root privilege check. Use for UI testing only."
    )
    args, _ = parser.parse_known_args()

    force_pro  = args.pro or os.environ.get("OZONEMASTER_PRO", "").strip() == "1"
    skip_admin = getattr(args, "skip_admin_check", False) \
                 or os.environ.get("OZONEMASTER_SKIP_ADMIN", "").strip() == "1"

    # ── Privilege gate ─────────────────────────────────────────
    if not skip_admin and not _check_privileges():
        from PySide6.QtWidgets import QApplication, QMessageBox
        _app = QApplication(sys.argv)
        reply = QMessageBox.question(
            None,
            "Admin privileges required",
            "OzoneMaster requires administrator / root privileges to optimize virtual disks.\n\n"
            "Relaunch with elevated privileges?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            _relaunch_as_admin()
        sys.exit(1)

    # ── Resolve icon path before QApplication (path search only) ──
    icon_path = _resolve_icon()

    # ── Qt application ─────────────────────────────────────────
    # QApplication MUST be created before any PySide6 widget imports.
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setApplicationName("OzoneMaster")

    from src.version import APP_VERSION
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("OzoneMaster")

    # ── Apply icon ─────────────────────────────────────────────
    # Must happen after QApplication is created.
    # SVG works on Linux natively; on Windows PySide6 renders SVG via QtSvg.
    # ICO is the reliable Windows fallback — both are tried above.
    if icon_path:
        from PySide6.QtGui import QIcon
        icon = QIcon(str(icon_path))
        if not icon.isNull():
            app.setWindowIcon(icon)
        else:
            # SVG may fail on minimal Windows builds without QtSvg — try ICO
            root = Path(__file__).parent.resolve()
            ico  = root / "assets" / "icons" / "ozonemaster.ico"
            if ico.exists():
                app.setWindowIcon(QIcon(str(ico)))

    # Safe to import now — QApplication exists
    from src.ui.theme import apply_theme
    from src.ui.dialogs import load_settings, save_settings

    apply_theme(app)

    # ── Sync Pro tier from cached JWT token ───────────────────
    from src.security.pro_auth import get_cached_tier
    if force_pro:
        cfg = load_settings()
        cfg["version"] = "pro"
        save_settings(cfg)
    else:
        real_tier = get_cached_tier()
        cfg = load_settings()
        if cfg.get("version") != real_tier:
            cfg["version"] = real_tier
            save_settings(cfg)

    # ── Init history DB + session ──────────────────────────────
    from src.core.history import init_db, start_session
    from src.utils.platform import os_name
    init_db()
    cfg = load_settings()
    start_session(platform=os_name(), version=cfg.get("version", "free"))

    # ── First-run wizard ───────────────────────────────────────
    from src.ui.setup_wizard import SetupWizard
    SetupWizard.run_if_needed()

    # ── Main window ────────────────────────────────────────────
    from src.ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
