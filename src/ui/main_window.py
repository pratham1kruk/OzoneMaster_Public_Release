"""ui/main_window.py — OzoneMaster QMainWindow."""

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QSplitter, QToolBar, QStatusBar,
    QLabel, QMenuBar, QMenu, QMessageBox,
)
from PySide6.QtCore import Qt, QSize, QThread
from PySide6.QtGui import QAction
from pathlib import Path

from src.ui.browser_panel import BrowserPanel
from src.ui.queue_panel import QueuePanel, DiskStatus
from src.ui.dialogs import (
    MFADialog, ModeDialog, SettingsDialog,
    OptimizeWarningDialog, EnvShutdownDialog, ScheduleDialog,
    load_settings, _enable_internet_os,
)
from src.core.logger import OzoneLogger
from src.core.scanner import ScannerWorker
from src.core.optimizer import OptimizerWorker
from src.core.env_detector import EnvDetectorWorker, running_environments, shutdown_all_running
from src.security.admin import (
    PrivilegeState, apply_mode, require_admin, is_elevated, get_signals,
)
from src.security.network import NetworkMonitor
from src.utils.platform import is_windows, is_linux, is_admin

APP_VERSION = "1.0.0"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._log = OzoneLogger.get()
        self._mode = ""
        self._cfg  = load_settings()
        self._is_pro = self._cfg.get("version", "free") == "pro"

        self.setWindowTitle(f"OzoneMaster v{APP_VERSION}")
        self.setMinimumSize(920, 640)
        self.resize(1120, 720)
        self.setAcceptDrops(True)   # accept drops anywhere on the main window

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

        # ── Launch sequence ───────────────────────────────────
        # Step 1: Login
        if not MFADialog.run_login(parent=self):
            import sys; sys.exit(0)

        # Step 2: Mode selection (no default — must choose)
        self._prompt_mode()

    # ─────────────────────────────────────────────────────────
    # Launch helpers
    # ─────────────────────────────────────────────────────────

    def _prompt_mode(self):
        """Show mode dialog. Apply saved default if set, otherwise always ask."""
        saved_default = self._cfg.get("default_mode", "")

        dlg = ModeDialog(parent=self)

        # If a default is saved, pre-select the right tab
        if saved_default == "main":
            dlg._tabs.setCurrentIndex(0)
        elif saved_default == "update":
            dlg._tabs.setCurrentIndex(1)
        # empty = always ask — leave on whatever tab shows first (no default)

        dlg.exec()
        self._mode = dlg.selected_mode()

        if not self._mode:
            # User somehow dismissed without confirming — force re-prompt
            self._prompt_mode()
            return

        self._apply_mode_ui()

    # ─────────────────────────────────────────────────────────
    # Mode UI enforcement
    # ─────────────────────────────────────────────────────────

    def _apply_mode_ui(self):
        is_main = self._mode == "main"

        # Toolbar — scan/optimize only in Main mode
        self.act_scan.setEnabled(is_main)
        self.act_optimize.setEnabled(is_main)
        self.act_add.setEnabled(True)   # adding to queue is always fine

        if is_main:
            self.act_scan.setToolTip("Scan queued disks for reclaimable space")
            self.act_optimize.setToolTip("Optimize checked disks")
        else:
            self.act_scan.setToolTip("Disabled in Update mode — switch to Main mode")
            self.act_optimize.setToolTip("Disabled in Update mode — switch to Main mode")

        # Status bar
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
        """Return True if allowed. Show warning and return False if in Update mode."""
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

        about = QMenu("About", self)
        about.addAction(f"Version {APP_VERSION}")
        about.addAction("Guide")
        about.addAction("Support")
        mb.addMenu(about)

        triggers = QMenu("Triggers", self)
        triggers.addAction("Scheduled scans & optimization", self._show_schedule)
        triggers.addAction("Schedule reminders", self._show_schedule)
        mb.addMenu(triggers)

        settings = QMenu("Settings", self)
        settings.addAction("Preferences", self._show_settings)
        settings.addAction("Switch mode", self._switch_mode)
        settings.addSeparator()
        if not self._is_pro:
            settings.addAction("Upgrade to Pro →")
        mb.addMenu(settings)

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
        self.lbl_platform = QLabel(f"  {'Windows' if is_windows() else 'Linux'}")
        self.lbl_mode     = QLabel("  Mode: —")
        self.lbl_internet = QLabel("  🌐 Online  ")
        self.lbl_admin    = QLabel("  🔓 Admin revoked  ")
        self.lbl_version  = QLabel(
            f"  OzoneMaster v{APP_VERSION} {'Pro' if self._is_pro else 'Free'}  "
        )
        for lbl in (self.lbl_platform, self.lbl_mode, self.lbl_internet,
                    self.lbl_admin, self.lbl_version):
            lbl.setStyleSheet("font-size:10px;color:#555;")
            sb.addWidget(lbl)
        sb.addPermanentWidget(QLabel(""))

    # ─────────────────────────────────────────────────────────
    # Toolbar actions
    # ─────────────────────────────────────────────────────────

    def _add_disk_from_browser(self):
        """Toolbar Add disk → same as Browse & add in the file browser."""
        self.browser._browse_and_add()

    def _on_add_to_queue(self, path: str):
        added = self.queue.add_disk(path)
        if not added:
            self._log.warn(f"Already in queue: {Path(path).name}")

    # ── Window-level drag-drop (user drops onto main window) ────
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
            self._log.warn("No disks checked in queue."); return

        # ── Pre-flight: check qemu-img for Pro formats on Linux or non-VHD on Windows ──
        import sys
        pro_exts   = {".vmdk", ".vdi", ".qcow2"}
        linux_vhd  = {".vhd", ".vhdx"}
        needs_qemu = any(
            Path(p).suffix.lower() in pro_exts
            or (sys.platform != "win32" and Path(p).suffix.lower() in linux_vhd)
            for p in paths
        )
        if needs_qemu:
            from src.core.optimizer import _find_tool
            from src.core.scanner   import _find_qemu_img
            if not _find_qemu_img():
                from src.ui.tool_installer import request_tool
                self._log.warn("qemu-img required for scan — requesting install permission")
                installed = request_tool("qemu-img", parent=self)
                if not installed:
                    self._log.warn("qemu-img not installed — Pro format disks will show errors in scan")
                    # Continue anyway — scanner will show per-disk error messages

        self.act_scan.setEnabled(False)
        self.act_stop.setEnabled(True)
        self._log.info(f"Scan started — {len(paths)} disk(s)")
        for p in paths:
            self.queue.update_entry(p, status=DiskStatus.SCANNING)
        self.queue.set_progress(5, "Detecting virtual environments…")

        self._env_worker = EnvDetectorWorker()
        self._env_worker.signals.finished.connect(
            lambda envs: self._on_env_detected(envs, paths)
        )
        self._env_worker.signals.error.connect(
            lambda e: self._log.error(f"Env detection: {e}")
        )
        self._env_worker.start()

    def _on_env_detected(self, envs, paths):
        active = running_environments(envs)
        if active:
            names = [e.kind.value for e in active]
            dlg = EnvShutdownDialog(names, parent=self)
            if dlg.exec() == dlg.DialogCode.Accepted:
                shutdown_all_running(envs)
            else:
                self._log.warn("Scan cancelled — environments still running")
                self.act_scan.setEnabled(True)
                self.act_stop.setEnabled(False)
                return

        self._scan_worker = ScannerWorker(paths)
        self._scan_worker.signals.progress.connect(
            lambda pct, lbl: self.queue.set_progress(pct, lbl)
        )
        self._scan_worker.signals.result.connect(self._on_scan_result)
        self._scan_worker.signals.finished.connect(self._on_scan_finished)
        self._scan_worker.signals.error.connect(
            lambda e: self._log.error(f"Scan error: {e}")
        )
        self._scan_worker.start()

    def _stop_scan(self):
        if hasattr(self, "_scan_worker") and self._scan_worker.isRunning():
            self._scan_worker.abort()
        self.act_scan.setEnabled(True)
        self.act_stop.setEnabled(False)
        self._log.warn("Scan stopped by user")
        self.queue.set_progress(0, "Idle")

    def _on_scan_result(self, result):
        from src.core.history import record_scan_from_result
        if result.virtual_gb > 0:
            self._log.info(
                f"{result.name}: virtual (max) = {result.virtual_gb:.2f} GB, "
                f"used on disk = {result.actual_gb:.2f} GB, "
                f"reclaimable = {result.reclaimable_gb:.2f} GB [{result.backend}]"
            )
        # Record in history DB
        try:
            record_scan_from_result(result)
        except Exception as e:
            self._log.warn(f"History record failed: {e}")

        self.queue.update_entry(
            result.path,
            status=DiskStatus.READY if result.ok else DiskStatus.ERROR,
            used_gb=result.actual_gb,
            virtual_gb=result.virtual_gb,
            reclaimable_gb=result.reclaimable_gb,
        )

    def _on_scan_finished(self):
        self.act_scan.setEnabled(True)
        self.act_stop.setEnabled(False)
        self._log.ok("Scan complete — results ready")

    def _run_optimize(self):
        if not self._guard_main_mode("Optimization"):
            return
        paths = self.queue.selected_paths()
        if not paths:
            self._log.warn("No disks checked in queue."); return

        # ── Pre-flight: check required tools are installed ────
        from src.core.optimizer import OptimizerWorker
        missing_tools = OptimizerWorker.required_tools(paths)
        for tool_name in missing_tools:
            from src.ui.tool_installer import request_tool
            self._log.warn(f"Required tool missing: {tool_name} — requesting install permission")
            installed = request_tool(tool_name, parent=self)

            # Refresh mode UI — mode may have changed during tool install flow
            from src.security.admin import PrivilegeState
            self._mode = PrivilegeState.mode()
            self._apply_mode_ui()

            if not installed:
                self._log.warn(
                    f"Tool '{tool_name}' not installed or Main mode not restored — "
                    "optimization of affected disks will be skipped"
                )
                # Filter out disks that need this tool and have no fallback
                paths = [
                    p for p in paths
                    if Path(p).suffix.lower() not in {".vmdk", ".vdi", ".qcow2"}
                       or self._has_fallback(p)
                ]
                if not paths:
                    self._log.warn("No disks left to optimize after tool check — aborting")
                    return

            # If mode is now Update mode (user declined to restore), stop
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
        """True if the disk can be handled without qemu-img (e.g. VHD/VHDX on Windows via diskpart)."""
        import sys
        ext = Path(path).suffix.lower()
        return ext in (".vhd", ".vhdx") and sys.platform == "win32"

    def _on_optimize_result(self, result):
        from src.core.history import record_operation_from_result
        # Record in history DB — this was missing before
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

            # If Pro status changed, rebuild browser panel so new extensions show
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
        """Replace the browser panel with a new one reflecting Pro status."""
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

    def _switch_mode(self):
        self._prompt_mode()

    def _switch_update_mode(self):
        apply_mode("update")
        self._mode = "update"
        self._apply_mode_ui()
        QMessageBox.information(
            self, "Update mode active",
            "Internet is now enabled and admin has been revoked.\n"
            "Switch back to Main mode when done."
        )

    # ── Disk health check ─────────────────────────────────────

    def _health_check(self):
        """
        Real disk integrity check for every disk in the queue.
        Checks: file exists, not locked, header magic valid, can be opened.
        For .vhdx/.vmdk also queries diskpart/qemu-img for corruption markers.
        """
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

    # ── Security check ────────────────────────────────────────

    def _security_check(self):
        from src.ui.security_dialog import SecurityDialog
        SecurityDialog(parent=self).exec()

    # ── Update profile ────────────────────────────────────────

    def _update_profile(self):
        from src.ui.profile_dialog import UpdateProfileDialog
        UpdateProfileDialog(parent=self).exec()

    # ─────────────────────────────────────────────────────────
    # Close event — full cleanup
    # ─────────────────────────────────────────────────────────

    def closeEvent(self, event):
        # Block if optimization running
        if hasattr(self, "_opt_worker") and self._opt_worker.isRunning():
            QMessageBox.warning(
                self, "Optimization in progress",
                "Optimization is running. Closing now may corrupt disk files.\n"
                "Please wait for it to complete."
            )
            event.ignore()
            return

        reply = QMessageBox.question(
            self, "Close OzoneMaster",
            "Close the app?\n\nInternet access will be restored and admin revoked.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            event.ignore()
            return

        # 1. Restore internet
        try:
            if not PrivilegeState.internet_allowed():
                ok, msg = _enable_internet_os()
                self._log.ok("Internet restored" if ok else f"Internet restore failed: {msg}")
        except Exception as e:
            self._log.warn(f"Internet restore error: {e}")

        # 2. Revoke all privilege flags
        PrivilegeState.revoke_all()
        self._log.ok("Privileges revoked")

        # 3. Logout
        try:
            from src.security.mfa import Session
            Session.logout()
            self._log.ok("Session ended")
        except Exception as e:
            self._log.warn(f"Logout error: {e}")

        self._log.info("OzoneMaster closed")
        event.accept()
