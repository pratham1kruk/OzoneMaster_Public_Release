"""main.py — OzoneMaster entry point.

shell=False enforced everywhere — no shell string execution.
"""

import sys
import os
from pathlib import Path


def _check_privileges() -> bool:
    if sys.platform == "win32":
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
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

    # ── Qt application ─────────────────────────────────────────
    from PySide6.QtWidgets import QApplication
    from src.ui.theme import apply_theme
    from src.ui.dialogs import load_settings, save_settings

    app = QApplication(sys.argv)
    app.setApplicationName("OzoneMaster")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("OzoneMaster")

    apply_theme(app)

    # ── App icon ───────────────────────────────────────────────
    from PySide6.QtGui import QIcon
    from PySide6.QtCore import QDir
    import sys as _sys
    # Icon is next to main.py in the project root — works both in dev and PyInstaller
    _icon_path = str(Path(__file__).parent / "ozonemaster_icon.svg")
    if Path(_icon_path).exists():
        app.setWindowIcon(QIcon(_icon_path))

    # ── Apply --pro flag ───────────────────────────────────────
    if force_pro:
        cfg = load_settings()
        if cfg.get("version") != "pro":
            cfg["version"] = "pro"
            save_settings(cfg)
            print("[OzoneMaster] Pro tier enabled — .vmdk/.vdi/.qcow2 unlocked")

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
    # The splash overlay is created inside MainWindow.__init__
    # and starts automatically on first window show.
    # It calls run_startup_sequence() (login + mode) when done.
    from src.ui.main_window import MainWindow
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()