from src.core.scanner import ScannerWorker
from src.core.optimizer import OptimizerWorker
from src.core.env_detector import EnvDetectorWorker, running_environments, shutdown_all_running
from src.security.admin import (
    PrivilegeState, apply_mode, require_admin, is_elevated, get_signals,
)
from src.security.network import NetworkMonitor
from src.utils.platform import is_windows, is_linux, is_admin
from src.version import APP_VERSION
from src.core.scheduler import Scheduler
from src.ui.tray import TrayIcon
from src.ui.background_dialog import BackgroundRunDialog
from src.ui.schedule_warn_dialog import ScheduleWarnDialog
from src.ui.missed_run_dialog import MissedRunDialog
from PySide6.QtCore import Qt, QObject, QThread, Signal, QTimer
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QFrame, QScrollArea, QSplitter, QApplication, QMessageBox,
    QMenu, QSizePolicy,
)
from PySide6.QtCore import Qt, QObject, QThread, Signal, QTimer, QSize
from PySide6.QtGui import QIcon, QFont, QAction
from pathlib import Path
from src.core.logger import OzoneLogger
from src.core.scanner import DiskStatus
from src.ui.browser_panel import BrowserPanel
from src.ui.queue_panel import QueuePanel
from src.ui.dialogs import (
    MFADialog, ModeDialog, SettingsDialog, ScheduleDialog,
    OptimizeWarningDialog, load_settings,
)
from src.security.network import _enable_internet_os
from src.ui.queue_panel import QueuePanel, DiskStatus
# ─────────────────────────────────────────────────────────
# Update mode background worker
# ─────────────────────────────────────────────────────────

class _UpdateModeSignals(QObject):
    done = Signal(str)   # emits final tier


class _UpdateModeWorker(QThread):
    """
    Runs pro_check (license verify) and update_check in the background
    so the UI stays responsive while network calls happen.
    """
    def __init__(self, parent_widget):
        super().__init__()
        self.parent_widget = parent_widget
        self.signals = _UpdateModeSignals()

    def run(self):
        from src.update.update_dialog import run_pro_check, run_update_check
        from src.security.pro_auth import _get_valid_access_token, _backend_base
        from src.core.logger import OzoneLogger
        log = OzoneLogger.get()

        tier = run_pro_check(parent=self.parent_widget)
        run_update_check(parent=self.parent_widget)

        # Get a valid (auto-refreshed) access token for syncs
        access_token = _get_valid_access_token()
        backend_url  = _backend_base()

        if not access_token:
            log.warn("No valid access token — skipping history and schedule sync")
            self.signals.done.emit(tier)
            return

        # Sync local optimization history to backend (best-effort)
        try:
            from src.core.history_sync import sync_history
            sync_history(access_token=access_token, backend_url=backend_url)
        except Exception as e:
            log.warn(f"History sync skipped: {e}")

        # Sync schedule to backend (best-effort)
        try:
            from src.core.schedule_sync import sync_schedule
            sync_schedule(access_token=access_token, backend_url=backend_url)
        except Exception as e:
            log.warn(f"Schedule sync skipped: {e}")

        self.signals.done.emit(tier)


# ─────────────────────────────────────────────────────────
# Loading overlay — shown during mode switch
# ─────────────────────────────────────────────────────────

class _LoadingOverlay(QWidget):
    def __init__(self, parent, message: str = "Switching mode…"):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setStyleSheet("background:rgba(20,20,26,0.82);")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        lbl = QLabel(message)
        lbl.setStyleSheet("color:#e2e2e0;font-size:14px;font-weight:600;")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(lbl)

        self._dots = QLabel("●")
        self._dots.setStyleSheet("color:#1D9E75;font-size:20px;")
        self._dots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._dots)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._animate)
        self._timer.start(400)
        self._step = 0

        self.resize(parent.size())
        self.show()
        self.raise_()

    def _animate(self):
        dots = ["●", "● ●", "● ● ●", "● ●"]
        self._dots.setText(dots[self._step % len(dots)])
        self._step += 1

    def dismiss(self):
        self._timer.stop()
        self.hide()
        self.deleteLater()




class VersionDialog(QDialog):
    """Shows what this version of OzoneMaster offers."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"OzoneMaster v{APP_VERSION} — What's in this version")
        self.setMinimumWidth(480)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(24, 20, 24, 20)

        title = QLabel(f"OzoneMaster v{APP_VERSION}")
        title.setStyleSheet("font-size:16px;font-weight:700;color:#e2e2e0;")
        layout.addWidget(title)

        subtitle = QLabel("Optimization Zone Master — Initial Release")
        subtitle.setStyleSheet("font-size:11px;color:#888884;margin-bottom:8px;")
        layout.addWidget(subtitle)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color:#2a2a30;")
        layout.addWidget(sep)

        features = [
            ("🗂  Virtual disk support",
             "Optimize .vhd and .vhdx files (Free), plus .vmdk, .vdi, and .qcow2 (Pro)."),
            ("🐧  WSL & Docker",
             "Detect and reclaim wasted space in WSL2 ext4.vhdx and Docker data-root disks."),
            ("🛡  Security-first design",
             "Two-factor MFA login (TOTP), admin/sudo elevation, internet lock in Main mode."),
            ("⚙  Dual-mode operation",
             "Main mode disables internet and enforces admin for safe optimization. "
             "Update mode re-enables internet for tool installs without compromising your disks."),
            ("📊  Optimization queue",
             "Add multiple disks, scan for reclaimable space, then optimize in one pass."),
            ("📋  History & logging",
             "Every optimization session is recorded with before/after sizes and timestamps."),
            ("🔍  Disk health check",
             "Validates file headers and integrity before any operation to prevent corruption."),
            ("⏰  Scheduled scans  [v2 preview]",
             "Schedule reminders and automated scans — full automation coming in v2."),
        ]

        for icon_title, desc in features:
            row = QVBoxLayout()
            row.setSpacing(2)
            t = QLabel(icon_title)
            t.setStyleSheet("font-size:12px;font-weight:600;color:#c8c8c4;")
            d = QLabel(desc)
            d.setWordWrap(True)
            d.setStyleSheet("font-size:11px;color:#888884;")
            row.addWidget(t)
            row.addWidget(d)
            wrapper = QWidget()
            wrapper.setLayout(row)
            layout.addWidget(wrapper)

        layout.addSpacing(4)


class GuideDialog(QDialog):
    """Floating user guide window with a close button."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OzoneMaster — User Guide")
        self.setMinimumSize(540, 560)
        self.setModal(False)   # non-modal so user can keep it open alongside the app

        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)

        # ── Header ──
        header = QWidget()
        header.setStyleSheet("background:#111114;border-bottom:1px solid #2a2a30;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(20, 12, 16, 12)
        title_lbl = QLabel("User Guide")
        title_lbl.setStyleSheet("font-size:14px;font-weight:700;color:#e2e2e0;")
        h_layout.addWidget(title_lbl)
        root.addWidget(header)

        # ── Scrollable content ──
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet("QScrollArea{border:none;background:#1a1a1e;}")

        content = QWidget()
        content.setStyleSheet("background:#1a1a1e;")
        c_layout = QVBoxLayout(content)
        c_layout.setSpacing(16)
        c_layout.setContentsMargins(24, 20, 24, 24)

        sections = [
            ("1 — Getting started",
             "Launch OzoneMaster with administrator (Windows) or sudo (Linux) privileges. "
             "On first run you will be asked to create a username, password, and set up "
             "TOTP two-factor authentication using any authenticator app (Google Authenticator, "
             "Authy, etc.). Keep your recovery key in a safe place."),

            ("2 — Choosing a mode",
             "After login you must select a mode:\n\n"
             "• Main mode — internet is disabled and admin is active. Use this for all "
             "scanning and optimization tasks. This is the safe, locked-down state.\n\n"
             "• Update mode — internet is re-enabled and admin is revoked. Use this only "
             "when you need to install missing tools (e.g. qemu-img) or check for app updates. "
             "Optimization is blocked in this mode."),

            ("3 — Adding disks to the queue",
             "Use the file browser on the left to navigate to your virtual disk files "
             "(.vhd, .vhdx, or Pro: .vmdk, .vdi, .qcow2). Double-click or use the "
             "＋ Add disk toolbar button to add them to the optimization queue. "
             "You can also drag-and-drop disk files directly onto the application window."),

            ("4 — Scanning",
             "Click ⬤ Scan to analyse every disk in the queue. OzoneMaster will report "
             "how much reclaimable space each disk has. WSL and Docker virtual disks are "
             "detected automatically — you do not need to locate the .vhdx files manually."),

            ("5 — Optimizing",
             "Select the disks you want to optimize (or check all) and click ⚡ Optimize. "
             "A confirmation dialog will list what will happen. Do not close the application "
             "during optimization — interrupting the process may corrupt disk files. "
             "Results (before/after size) are saved to the history log automatically."),

            ("6 — Disk health check",
             "Use Checkup → Disk health check to validate file headers and detect corruption "
             "before running optimization. This is recommended for disks that have not been "
             "accessed recently or that were involved in a previous interrupted operation."),

            ("7 — Pro formats",
             "The free tier supports .vhd, .vhdx, WSL, and Docker disks. "
             "Pro unlocks .vmdk (VMware), .vdi (VirtualBox), and .qcow2 (QEMU/KVM). "
             "Go to Settings → Preferences to toggle Pro mode (for development/testing)."),

            ("8 — Missing tools",
             "Some operations require external tools such as qemu-img (Linux) or diskpart "
             "(Windows — built-in). If a required tool is missing, OzoneMaster will ask "
             "permission to switch to Update mode, download and install the tool, then "
             "prompt you to return to Main mode before resuming."),

            ("9 — Security & MFA",
             "Your password is stored as a salted hash. Your TOTP secret is encrypted at "
             "rest. If you lose access to your authenticator app, use the recovery key "
             "generated during setup. Use Checkup → MFA & admin security check to verify "
             "your current security posture at any time."),
        ]

        for heading, body in sections:
            h = QLabel(heading)
            h.setStyleSheet("font-size:12px;font-weight:700;color:#7ab4f8;")
            b = QLabel(body)
            b.setWordWrap(True)
            b.setStyleSheet("font-size:11px;color:#c0c0bc;line-height:1.5;")
            b.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            c_layout.addWidget(h)
            c_layout.addWidget(b)

        c_layout.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll)


class AboutDialog(QDialog):
    """Developer / contact info dialog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("About OzoneMaster")
        self.setMinimumWidth(420)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(28, 24, 28, 20)

        app_name = QLabel("OzoneMaster")
        app_name.setStyleSheet("font-size:20px;font-weight:700;color:#e2e2e0;")
        layout.addWidget(app_name)

        ver_lbl = QLabel(f"Version {APP_VERSION}  •  Optimization Zone Master")
        ver_lbl.setStyleSheet("font-size:11px;color:#888884;margin-bottom:6px;")
        layout.addWidget(ver_lbl)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet("color:#2a2a30;")
        layout.addWidget(sep)

        desc = QLabel(
            "OzoneMaster is a cross-platform virtual disk optimizer built for Windows and Linux. "
            "It reclaims wasted space inside .vhd, .vhdx, WSL, Docker, and Pro virtual disk formats "
            "without requiring manual command-line work.\n\n"
            "Designed with a security-first approach — internet lockdown, MFA authentication, "
            "and admin privilege management are built into the core workflow."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("font-size:12px;color:#c0c0bc;line-height:1.6;")
        layout.addWidget(desc)

        layout.addSpacing(6)

        sep2 = QFrame()
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet("color:#2a2a30;")
        layout.addWidget(sep2)

        dev_heading = QLabel("Developer")
        dev_heading.setStyleSheet("font-size:11px;font-weight:700;color:#7ab4f8;margin-top:4px;")
        layout.addWidget(dev_heading)

        dev_name = QLabel("Pratham Kumar Uikey")
        dev_name.setStyleSheet("font-size:14px;font-weight:700;color:#e2e2e0;")
        layout.addWidget(dev_name)

        dev_role = QLabel("DevOps & Cloud Practitioner  •  Backend Engineer")
        dev_role.setStyleSheet("font-size:11px;color:#7ab4f8;margin-bottom:4px;")
        layout.addWidget(dev_role)

        dev_edu = QLabel("B.Tech ECE (IoT) — IIIT Nagpur  •  Aug 2023 – May 2027")
        dev_edu.setStyleSheet("font-size:11px;color:#888884;")
        layout.addWidget(dev_edu)

        dev_loc = QLabel("📍  Nagpur, Maharashtra, India")
        dev_loc.setStyleSheet("font-size:11px;color:#888884;margin-bottom:6px;")
        layout.addWidget(dev_loc)

        focus_heading = QLabel("Focus Areas")
        focus_heading.setStyleSheet("font-size:11px;font-weight:700;color:#7ab4f8;margin-top:4px;")
        layout.addWidget(focus_heading)

        focus_areas = (
            "Cloud Infrastructure & AWS Architecture  •  "
            "Containerized Deployments (Docker, Kubernetes)  •  "
            "Backend Systems & REST API Design  •  "
            "CI/CD Pipelines & DevOps Automation  •  "
            "System Design & Distributed Systems"
        )
        focus_lbl = QLabel(focus_areas)
        focus_lbl.setWordWrap(True)
        focus_lbl.setStyleSheet("font-size:11px;color:#c0c0bc;")
        layout.addWidget(focus_lbl)

        superpower_lbl = QLabel(
            "💡  \"Making complex infrastructure reliable, automated, and production-ready\""
        )
        superpower_lbl.setWordWrap(True)
        superpower_lbl.setStyleSheet(
            "font-size:11px;color:#888884;font-style:italic;margin-top:6px;margin-bottom:4px;"
        )
        layout.addWidget(superpower_lbl)

        sep3 = QFrame()
        sep3.setFrameShape(QFrame.Shape.HLine)
        sep3.setStyleSheet("color:#2a2a30;")
        layout.addWidget(sep3)

        links_heading = QLabel("Contact & Links")
        links_heading.setStyleSheet("font-size:11px;font-weight:700;color:#7ab4f8;margin-top:4px;")
        layout.addWidget(links_heading)

        links = [
            ("✉  Email",        "mailto:prathamkruk41@gmail.com",                              "prathamkruk41@gmail.com"),
            ("🔗  LinkedIn",    "https://www.linkedin.com/in/prathamkruikey31",                "linkedin.com/in/prathamkruikey31"),
            ("🏅  Certifications", "https://www.credly.com/users/pratham-kumar-uikey/badges#credly", "Credly Badges"),
            ("📁  Projects (Drive)", "https://drive.google.com/drive/folders/1YnEg4I8yFt3KyDKx9DHNTecfETsGt2BO?usp=drive_link", "Google Drive"),
            ("🐳  Docker Hub",  "https://hub.docker.com/u/pratham1uk",                         "hub.docker.com/u/pratham1uk"),
        ]

        for label, url, display in links:
            row_lbl = QLabel(
                f'{label}:  <a href="{url}" style="color:#7ab4f8;">{display}</a>'
            )
            row_lbl.setOpenExternalLinks(True)
            row_lbl.setStyleSheet("font-size:11px;color:#c0c0bc;")
            layout.addWidget(row_lbl)

        layout.addSpacing(4)

        layout.addSpacing(6)


# ─────────────────────────────────────────────────────────
# Main window
# ─────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._log = OzoneLogger.get()
        self._mode = ""
        self._cfg  = load_settings()
        self._is_pro = self._cfg.get("version", "free") == "pro"
        self._update_worker: "_UpdateModeWorker | None" = None
        self._loading_overlay: "_LoadingOverlay | None" = None
        self._auto_updating: bool = False
        # Scheduler + tray
        self._scheduler: Scheduler | None = None
        self._tray:      TrayIcon  | None = None
        self._minimized_to_tray: bool = False
        self.setWindowTitle(f"OzoneMaster v{APP_VERSION}")
        self.setMinimumSize(920, 640)
        self.resize(1120, 720)
        self.setAcceptDrops(True)

        self._build_menu()
        self._build_toolbar()
        self._build_central()
        self._build_statusbar()

        # Connect privilege signals to UI
        sig = get_signals()
        sig.mode_changed.connect(self._on_mode_changed)
        sig.admin_changed.connect(self._on_admin_changed)

        self._log.info(
            f"Platform: {'Windows' if is_windows() else 'Linux'}  "
            f"Elevated: {'yes' if is_elevated() else 'no'}"
        )
        # Splash overlay — starts after event loop is running
        # (QTimer 0ms fires after window is fully painted).
        from src.ui.splash import OzoneSplashOverlay
        from PySide6.QtCore import QTimer as _QTimer
        self._splash = OzoneSplashOverlay(self)
        _QTimer.singleShot(0, self._start_splash)

    def _start_splash(self):
        # No on_done callback — splash stays until we manually dismiss it
        self._splash.start()
        # Immediately kick off login; splash remains visible behind the dialog
        self.run_startup_sequence()

    def run_startup_sequence(self):
        """Login + mode select — splash stays up the whole time, dismissed at end."""
        if not self._run_login_positioned():
            import sys; sys.exit(0)
        self._prompt_mode()
        # Both login and mode selection are done — now dismiss the splash
        if hasattr(self, "_splash"):
            self._splash.dismiss()
        # Start scheduler after login + mode select
        self._start_scheduler()

    def _run_login_positioned(self) -> bool:
        from src.security.mfa import Session, credentials_exist
        from PySide6.QtCore import QPoint
        if Session.is_authenticated():
            return True
        if not credentials_exist():
            return True
        dlg = MFADialog(self)
        dlg.adjustSize()
        dw = dlg.width()
        dh = dlg.height()
        x  = (self.width()  - dw) // 2
        y = int(self.height() * 0.65) - dh // 2
        dlg.move(self.mapToGlobal(QPoint(x, y)))
        return dlg.exec() == dlg.DialogCode.Accepted

    # ─────────────────────────────────────────────────────────
    # Launch helpers
    # ─────────────────────────────────────────────────────────

    def _prompt_mode(self):
        saved_default = self._cfg.get("default_mode", "")
        dlg = ModeDialog(parent=self)
        if saved_default == "main":
            dlg._tabs.setCurrentIndex(0)
        elif saved_default == "update":
            dlg._tabs.setCurrentIndex(1)
        dlg.exec()
        self._mode = dlg.selected_mode()
        if not self._mode:
            self._prompt_mode()
            return
        self._apply_mode_ui()
        # If user chose Update mode at launch, trigger pro + update checks
        if self._mode == "update":
            self._on_entered_update_mode()

    # ─────────────────────────────────────────────────────────
    # Mode UI enforcement
    # ─────────────────────────────────────────────────────────

    def _apply_mode_ui(self):
        is_main = self._mode == "main"
        self.act_scan.setEnabled(is_main)
        self.act_optimize.setEnabled(is_main)
        self.act_add.setEnabled(True)
        if is_main:
            self.act_scan.setToolTip("Scan queued disks for reclaimable space")
            self.act_optimize.setToolTip("Optimize checked disks")
        else:
            self.act_scan.setToolTip("Disabled in Update mode — switch to Main mode")
            self.act_optimize.setToolTip("Disabled in Update mode — switch to Main mode")
        self.lbl_mode.setText(f"  Mode: {'Main ✓' if is_main else 'Update ⚠'}")
        self.lbl_mode.setStyleSheet(
            "font-size:10px;color:#1D9E75;" if is_main
            else "font-size:10px;color:#E59F00;"
        )
        self.lbl_internet.setText("  🔒 Offline  " if is_main else "  🌐 Online  ")
        self.lbl_admin.setText(
            "  🛡 Admin active  " if is_main else "  🔓 Admin revoked  "
        )
        self._log.ok(f"Mode confirmed: {self._mode.upper()}")

    def _on_mode_changed(self, mode: str):
        self._mode = mode
        self._apply_mode_ui()

    def _on_admin_changed(self, allowed: bool):
        self.lbl_admin.setText(
            "  🛡 Admin active  " if allowed else "  🔓 Admin revoked  "
        )

    def _guard_main_mode(self, action: str) -> bool:
        if self._auto_updating:
            QMessageBox.information(
                self, f"{action} not available",
                "OzoneMaster is currently checking for updates.\n\n"
                "Please wait a moment and try again."
            )
            return False
        if self._mode != "main":
            QMessageBox.warning(
                self, f"{action} blocked",
                f"{action} is only available in Main mode.\n\n"
                "Go to Settings → Switch mode to switch back to Main mode."
            )
            self._log.warn(f"{action} blocked — currently in Update mode")
            return False
        if not require_admin():
            QMessageBox.warning(
                self, "Admin required",
                f"{action} requires admin/sudo privileges.\n\n"
                "You are in Main mode but admin is not active. "
                "Restart the app with administrator / sudo."
            )
            self._log.warn(f"{action} blocked — admin not active")
            return False
        return True

    # ─────────────────────────────────────────────────────────
    # Menu bar
    # ─────────────────────────────────────────────────────────

    def _build_menu(self):
        mb = self.menuBar()

        profile = QMenu("Profile", self)
        profile.addAction("Login / Logout", self._action_login_logout)
        profile.addAction("Update profile (username / password)", self._update_profile)
        profile.addAction("Optimization history", self._show_history)
        profile.addSeparator()
        profile.addAction("Check for updates", self._switch_update_mode)
        mb.addMenu(profile)

        checkup = QMenu("Checkup", self)
        checkup.addAction("Disk health check", self._health_check)
        checkup.addAction("MFA & admin security check", self._security_check)
        mb.addMenu(checkup)

        # ── About menu ──
        about = QMenu("About", self)

        act_version = QAction(f"Version {APP_VERSION}", self)
        act_version.triggered.connect(self._show_version_dialog)
        about.addAction(act_version)

        act_guide = QAction("Guide", self)
        act_guide.triggered.connect(self._show_guide_dialog)
        about.addAction(act_guide)

        act_about = QAction("About", self)
        act_about.triggered.connect(self._show_about_dialog)
        about.addAction(act_about)

        mb.addMenu(about)

        triggers = QMenu("Triggers", self)
        triggers.addAction("Auto scan / optimize", self._show_schedule)
        triggers.addAction("Schedule reminder", self._show_reminder)
        mb.addMenu(triggers)

        settings = QMenu("Settings", self)
        settings.addAction("Preferences", self._show_settings)
        settings.addAction("Switch mode", self._switch_mode)
        settings.addSeparator()
        if self._is_pro:
            act_pro = QAction("⭐ Pro Account…", self)
            act_pro.triggered.connect(self._show_pro_dialog)
            settings.addAction(act_pro)
        else:
            act_upgrade = QAction("⭐ Upgrade to Pro…", self)
            act_upgrade.triggered.connect(self._show_pro_dialog)
            settings.addAction(act_upgrade)
        mb.addMenu(settings)

    # ─────────────────────────────────────────────────────────
    # About actions
    # ─────────────────────────────────────────────────────────

    def _show_version_dialog(self):
        VersionDialog(parent=self).exec()

    def _show_guide_dialog(self):
        """Non-modal guide window — user can keep it open while using the app."""
        if not hasattr(self, "_guide_win") or not self._guide_win.isVisible():
            self._guide_win = GuideDialog(parent=self)
        self._guide_win.show()
        self._guide_win.raise_()
        self._guide_win.activateWindow()

    def _show_about_dialog(self):
        AboutDialog(parent=self).exec()

    # ─────────────────────────────────────────────────────────
    # Toolbar
    # ─────────────────────────────────────────────────────────

    def _build_toolbar(self):
        tb = self.addToolBar("Main")
        tb.setMovable(False)
        tb.setIconSize(QSize(16, 16))
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

        self.act_add = QAction("＋  Add disk", self)
        self.act_add.triggered.connect(self._add_disk_from_browser)
        tb.addAction(self.act_add)
        tb.addSeparator()

        self.act_scan = QAction("⬤  Scan", self)
        self.act_scan.triggered.connect(self._run_scan)
        tb.addAction(self.act_scan)

        self.act_stop = QAction("■  Stop scan", self)
        self.act_stop.triggered.connect(self._stop_scan)
        self.act_stop.setEnabled(False)
        tb.addAction(self.act_stop)
        tb.addSeparator()

        self.act_optimize = QAction("⚡  Optimize", self)
        self.act_optimize.triggered.connect(self._run_optimize)
        tb.addAction(self.act_optimize)
        tb.addSeparator()

        self.act_recover = QAction("⎋  Recover disk  [v2]", self)
        self.act_recover.setEnabled(False)
        tb.addAction(self.act_recover)

    # ─────────────────────────────────────────────────────────
    # Central widget
    # ─────────────────────────────────────────────────────────

    def _build_central(self):
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.browser = BrowserPanel(is_pro=self._is_pro)
        self.browser.add_to_queue.connect(self._on_add_to_queue)
        self.queue = QueuePanel()
        splitter.addWidget(self.browser)
        splitter.addWidget(self.queue)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([380, 640])
        self.setCentralWidget(splitter)

    # ─────────────────────────────────────────────────────────
    # Status bar
    # ─────────────────────────────────────────────────────────

    def _build_statusbar(self):
        sb = self.statusBar()
        self.lbl_platform      = QLabel(f"  {'Windows' if is_windows() else 'Linux'}")
        self.lbl_mode          = QLabel("  Mode: —")
        self.lbl_internet      = QLabel("  🌐 Online  ")
        self.lbl_admin         = QLabel("  🔓 Admin revoked  ")
        self.lbl_version       = QLabel(
            f"  OzoneMaster v{APP_VERSION} {'Pro' if self._is_pro else 'Free'}  "
        )
        self.lbl_update_status = QLabel("")   # shows "Checking for updates…" while _auto_updating
        for lbl in (self.lbl_platform, self.lbl_mode, self.lbl_internet,
                    self.lbl_admin, self.lbl_version):
            lbl.setStyleSheet("font-size:10px;color:#555;")
            sb.addWidget(lbl)
        self.lbl_update_status.setStyleSheet("font-size:10px;color:#E59F00;")
        sb.addPermanentWidget(self.lbl_update_status)

    # ─────────────────────────────────────────────────────────
    # Toolbar actions
    # ─────────────────────────────────────────────────────────

    def _add_disk_from_browser(self):
        self.browser._browse_and_add()

    def _on_add_to_queue(self, path: str):
        added = self.queue.add_disk(path)
        if not added:
            self._log.warn(f"Already in queue: {Path(path).name}")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            for url in e.mimeData().urls():
                if url.isLocalFile():
                    fpath = url.toLocalFile()
                    from src.utils.validator import allowed_extension
                    if allowed_extension(fpath, pro=self._is_pro):
                        self.queue.add_disk(str(Path(fpath).resolve()))
                    else:
                        self._log.warn(f"Dropped file not supported: {Path(fpath).name}")
            e.acceptProposedAction()

    def _run_scan(self):
        if not self._guard_main_mode("Scan"):
            return
        paths = self.queue.selected_paths()
        if not paths:
            QMessageBox.information(
                self, "Nothing selected",
                "Select at least one disk in the queue to scan."
            )
            return
        self.act_scan.setEnabled(False)
        self.act_stop.setEnabled(True)
        self._scan_worker = ScannerWorker(paths)
        self._scan_worker.signals.result.connect(self._on_scan_result)
        self._scan_worker.signals.finished.connect(self._on_scan_finished)
        self._scan_worker.start()

    def _stop_scan(self):
        if hasattr(self, "_scan_worker"):
            self._scan_worker.cancel()

    def _on_scan_result(self, result):
        self.queue.update_entry(result.path, reclaimable_gb=result.reclaimable_gb)

    def _on_scan_finished(self):
        self.act_scan.setEnabled(True)
        self.act_stop.setEnabled(False)
        self._log.ok("Scan complete")

    def _run_optimize(self):
        if not self._guard_main_mode("Optimize"):
            return
        paths = self.queue.selected_paths()
        if not paths:
            QMessageBox.information(
                self, "Nothing selected",
                "Select at least one disk in the queue to optimize."
            )
            return

        from src.core.optimizer import _find_tool
        missing_tool_paths = []
        for p in paths:
            ext = Path(p).suffix.lower()
            if ext in (".vmdk", ".vdi", ".qcow2") and not _find_tool("qemu-img"):
                missing_tool_paths.append(p)

        if missing_tool_paths:
            from src.ui.tool_installer import request_tool
            paths = [
                p for p in paths
                if p not in missing_tool_paths or request_tool("qemu-img", parent=self)
            ]
            if not paths:
                self._log.warn("No disks left to optimize after tool check — aborting")
                return

        if self._mode != "main":
            self._log.warn(
                "Still in Update mode — optimization requires Main mode. "
                "Switch to Main mode via Settings → Switch mode, then retry."
            )
            return

        names = [p.replace("\\", "/").split("/")[-1] for p in paths]
        dlg = OptimizeWarningDialog(names, parent=self)
        if dlg.exec() != dlg.DialogCode.Accepted:
            return

        self._log.warn("Optimization started — do NOT close the application")
        for p in paths:
            self.queue.update_entry(p, status=DiskStatus.OPTIMIZING)

        self._opt_worker = OptimizerWorker(paths, make_backup=False)
        self._opt_worker.signals.progress.connect(
            lambda pct, lbl: self.queue.set_progress(pct, lbl)
        )
        self._opt_worker.signals.result.connect(self._on_optimize_result)
        self._opt_worker.signals.finished.connect(
            lambda: self._log.ok("All optimization tasks complete")
        )
        self._opt_worker.start()

    @staticmethod
    def _has_fallback(path: str) -> bool:
        import sys
        ext = Path(path).suffix.lower()
        return ext in (".vhd", ".vhdx") and sys.platform == "win32"

    def _on_optimize_result(self, result):
        from src.core.history import record_operation_from_result
        try:
            record_operation_from_result(result)
        except Exception as e:
            self._log.warn(f"History record failed: {e}")
        self.queue.update_entry(
            result.path,
            status=DiskStatus.DONE if result.ok else DiskStatus.ERROR,
        )
        if result.ok:
            self._log.ok(
                f"{result.name}: saved {result.saved_gb:.2f} GB "
                f"({result.size_before_bytes/1_073_741_824:.2f} → "
                f"{result.size_after_bytes/1_073_741_824:.2f} GB)"
            )

    # ─────────────────────────────────────────────────────────
    # Menu actions
    # ─────────────────────────────────────────────────────────

    def _action_login_logout(self):
        from src.security.mfa import Session
        if Session.is_authenticated():
            reply = QMessageBox.question(
                self, "Logout",
                f"Logged in as '{Session.username()}'.\nLog out now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply == QMessageBox.StandardButton.Yes:
                Session.logout()
                self._log.info("User logged out")
                if not MFADialog.run_login(parent=self):
                    import sys; sys.exit(0)
                self._prompt_mode()
        else:
            if not MFADialog.run_login(parent=self):
                import sys; sys.exit(0)

    def _show_history(self):
        from src.core.history import HistoryDialog
        HistoryDialog.show(parent=self)

    def _show_settings(self):
        dlg = SettingsDialog(is_pro=self._is_pro, parent=self)
        if dlg.exec() == dlg.DialogCode.Accepted:
            old_pro = self._is_pro
            self._cfg    = load_settings()
            self._is_pro = self._cfg.get("version", "free") == "pro"
            if self._is_pro != old_pro:
                self._log.ok(
                    f"Version changed to {'Pro' if self._is_pro else 'Free'} — "
                    f"rebuilding file browser…"
                )
                self._rebuild_browser()
                self.lbl_version.setText(
                    f"  OzoneMaster v{APP_VERSION} {'Pro' if self._is_pro else 'Free'}  "
                )

    def _rebuild_browser(self):
        splitter = self.centralWidget()
        if not hasattr(splitter, "widget"):
            return
        old_browser = splitter.widget(0)
        new_browser = BrowserPanel(is_pro=self._is_pro)
        new_browser.add_to_queue.connect(self._on_add_to_queue)
        splitter.replaceWidget(0, new_browser)
        old_browser.deleteLater()
        self.browser = new_browser

    def _show_schedule(self):
        ScheduleDialog(parent=self).exec()

    def _show_reminder(self):
        from src.ui.reminder_dialog import ReminderDialog
        ReminderDialog(parent=self).exec()

    def _switch_mode(self):
        # Show spinner immediately before the (potentially blocking) mode dialog
        overlay = _LoadingOverlay(self, "Switching mode…")
        QApplication.processEvents()
        self._prompt_mode()
        overlay.dismiss()

    def _switch_update_mode(self):
        overlay = _LoadingOverlay(self, "Switching to Update mode…")
        QApplication.processEvents()
        apply_mode("update")
        self._mode = "update"
        self._apply_mode_ui()
        overlay.dismiss()
        self._on_entered_update_mode()

    def _on_entered_update_mode(self):
        """
        Called every time the app enters Update mode.
        Runs pro_check + update_check in a background thread so the UI
        never freezes during network calls.
        """
        self._auto_updating = True

        # Disable scan/optimize while update check is running
        self.act_scan.setEnabled(False)
        self.act_optimize.setEnabled(False)

        # Show status bar indicator
        self.lbl_update_status.setText("  ⟳ Checking for updates…  ")

        # Show loading overlay so user knows something is happening
        self._loading_overlay = _LoadingOverlay(self, "Entering Update mode…")

        # Run pro check + update check in background
        self._update_worker = _UpdateModeWorker(self)
        self._update_worker.signals.done.connect(self._on_update_mode_done)
        self._update_worker.start()

    def _on_update_mode_done(self, tier: str):
        """Called on the main thread when background update-mode work finishes."""
        self._auto_updating = False

        # Clear status bar indicator
        self.lbl_update_status.setText("")

        # Dismiss loading overlay
        if self._loading_overlay:
            self._loading_overlay.dismiss()
            self._loading_overlay = None

        # Scan/optimize stay disabled in update mode — _apply_mode_ui already handles this
        # Sync tier into settings so validator and BrowserPanel see it
        from src.ui.dialogs import load_settings, save_settings
        cfg = load_settings()
        if cfg.get("version") != tier:
            cfg["version"] = tier
            save_settings(cfg)
            self._is_pro = (tier == "pro")
            self._rebuild_browser()
            self.lbl_version.setText(
                f"  OzoneMaster v{APP_VERSION} "
                f"{'Pro' if self._is_pro else 'Free'}  "
            )
            self._log.ok(f"Tier updated: {tier.upper()}")

        # Restart scheduler if not running (e.g. first Update mode entry after login)
        if self._scheduler is None:
            self._start_scheduler()
        elif not self._scheduler._timer.isActive():
            self._scheduler.start()

    def _health_check(self):
        from src.ui.health_dialog import DiskHealthDialog
        queued = [e.path for e in self.queue._entries]
        if not queued:
            QMessageBox.information(
                self, "Disk health check",
                "No disks in the queue to check.\n\n"
                "Add disks to the queue first, then run the health check."
            )
            return
        DiskHealthDialog(queued, parent=self).exec()

    def _security_check(self):
        from src.ui.security_dialog import SecurityDialog
        SecurityDialog(parent=self).exec()

    def _update_profile(self):
        from src.ui.profile_dialog import ProfileDialog
        ProfileDialog(parent=self).exec()

    # ─────────────────────────────────────────────────────────
    # Close event
    # ─────────────────────────────────────────────────────────

    def _show_pro_dialog(self):
        """Open Pro account dialog from Settings menu."""
        from src.update.update_dialog import ProLoginDialog
        from src.security.pro_auth import token_expiry_info
        from src.ui.dialogs import load_settings, save_settings

        _, expiry = token_expiry_info()
        dlg = ProLoginDialog(parent=self, expired=(expiry is None))
        dlg.exec()
        tier = dlg.result_tier

        cfg = load_settings()
        if cfg.get("version") != tier:
            cfg["version"] = tier
            save_settings(cfg)
            self._is_pro = (tier == "pro")
            self._rebuild_browser()
            self.lbl_version.setText(
                f"  OzoneMaster v{APP_VERSION} "
                f"{'Pro' if self._is_pro else 'Free'}  "
            )

    # ─────────────────────────────────────────────────────────
    # Scheduler
    # ─────────────────────────────────────────────────────────

    def _start_scheduler(self):
        """Start scheduler and check for missed runs."""
        cfg = load_settings()
        sched = cfg.get("schedule", {})
        if sched.get("frequency", "Disabled") == "Disabled":
            return

        self._scheduler = Scheduler(self)
        self._scheduler.signals.warn_firing.connect(self._on_schedule_warn)
        self._scheduler.signals.run_starting.connect(self._on_schedule_starting)
        self._scheduler.signals.run_finished.connect(self._on_schedule_finished)
        self._scheduler.signals.missed_run.connect(self._on_missed_run)
        self._scheduler.start()

        # Check for missed runs immediately
        self._scheduler.check_missed_on_startup()

        # Setup tray if background running enabled
        if cfg.get("background_running", False):
            self._setup_tray()

    def _setup_tray(self):
        """Initialize system tray icon."""
        if self._tray is None:
            self._tray = TrayIcon(self, self)
            self._tray.show_window.connect(self._restore_from_tray)
            self._tray.quit_requested.connect(self._quit_app)
            self._tray.show()
            self._log.info("System tray active")

    def _restore_from_tray(self):
        self._minimized_to_tray = False
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_schedule_warn(self, seconds: int, label: str):
        """Called by scheduler when a run is approaching — show warning dialog."""
        # Show tray notification if minimized
        if self._tray and self._minimized_to_tray:
            self._tray.show_message(
                "OzoneMaster — Scheduled task",
                f"{label} will run in {seconds // 60} min. "
                "Internet will be disabled. Save your work.",
            )

        # Show warning dialog
        dlg = ScheduleWarnDialog(
            seconds_remaining = seconds,
            label             = label,
            on_run_now        = self._scheduler.run_now,
            on_skip           = self._scheduler.skip_today,
            on_snooze         = self._scheduler.snooze,
            parent            = self,
        )
        # Restore window if in tray so user can see the dialog
        if self._minimized_to_tray:
            self._restore_from_tray()
        dlg.show()

    def _on_schedule_starting(self, label: str):
        self._log.warn(f"Scheduled {label} starting…")
        # Disable manual scan/optimize during scheduled run
        self.act_scan.setEnabled(False)
        self.act_optimize.setEnabled(False)
        self.lbl_update_status.setText(f"  ⚙ Running scheduled {label}…  ")
        self.lbl_update_status.setStyleSheet("font-size:10px;color:#E59F00;")

    def _on_schedule_finished(self, ok: bool, message: str):
        self._log.ok(message) if ok else self._log.warn(message)
        self._apply_mode_ui()
        self.lbl_update_status.setText("")
        if ok and self._tray:
            self._tray.show_message("OzoneMaster", message)

    def _on_missed_run(self, missed_at: str):
        """Called when a scheduled run was missed — show recovery dialog."""
        cfg   = load_settings()
        sched = cfg.get("schedule", {})
        label = "Scan"
        if sched.get("auto_optimize"): label = "Scan + Optimize"

        def do_run():
            if self._scheduler:
                self._scheduler.run_now()

        def do_reschedule(new_iso: str):
            c = load_settings()
            c["schedule"]["next_run_at"] = new_iso
            from src.ui.dialogs import save_settings
            save_settings(c)
            self._log.info(f"Schedule rescheduled to {new_iso}")

        def do_skip():
            if self._scheduler:
                self._scheduler.skip_today()

        dlg = MissedRunDialog(
            missed_at     = missed_at,
            label         = label,
            on_run_now    = do_run,
            on_reschedule = do_reschedule,
            on_skip       = do_skip,
            parent        = self,
        )
        dlg.exec()

    def _quit_app(self):
        """Force quit regardless of background mode."""
        self._minimized_to_tray = False
        self.close()

    def closeEvent(self, event):
        if hasattr(self, "_opt_worker") and self._opt_worker.isRunning():
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "Optimization in progress",
                "Optimization is running. Closing now may corrupt disk files.\n"
                "Please wait for it to complete."
            )
            event.ignore()
            return

        cfg = load_settings()

        # ── Background mode: minimize to tray ────────────────
        if cfg.get("background_running", False) and not self._minimized_to_tray:
            has_schedule = cfg.get("schedule", {}).get("frequency", "Disabled") != "Disabled"
            if has_schedule:
                # First time: ask if not already asked
                if not cfg.get("background_running_asked", False):
                    dlg = BackgroundRunDialog(self)
                    dlg.exec()
                    cfg = load_settings()  # reload after dialog saves

                if cfg.get("background_running", False):
                    self._setup_tray()
                    self.hide()
                    self._minimized_to_tray = True
                    if self._tray:
                        self._tray.show_message(
                            "OzoneMaster",
                            "Running in background. Scheduled tasks will fire at the set time.",
                        )
                    event.ignore()
                    return

        # ── Normal close ──────────────────────────────────────
        from PySide6.QtWidgets import QMessageBox
        reply = QMessageBox.question(
            self, "Close OzoneMaster",
            "Close the app?\n\nInternet access will be restored and admin revoked.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            event.ignore()
            return

        # Stop scheduler
        if self._scheduler:
            self._scheduler.stop()

        # Hide tray
        if self._tray:
            self._tray.hide()

        # Stop background update worker
        if self._update_worker and self._update_worker.isRunning():
            self._update_worker.quit()
            self._update_worker.wait(2000)

        try:
            if not PrivilegeState.internet_allowed():
                ok, msg = _enable_internet_os()
                self._log.ok("Internet restored" if ok else f"Internet restore failed: {msg}")
        except Exception as e:
            self._log.warn(f"Internet restore error: {e}")

        PrivilegeState.revoke_all()
        self._log.ok("Privileges revoked")

        try:
            from src.security.mfa import Session
            Session.logout()
            self._log.ok("Session ended")
        except Exception as e:
            self._log.warn(f"Logout error: {e}")

        self._log.info("OzoneMaster closed")
        event.accept()