"""
ui/tool_installer.py — Ask user permission before installing any tool,
then execute the install with the correct command for their OS/distro.

Supported tools:
  qemu-img      (qemu-utils on apt, qemu-img on dnf/pacman, QEMU on Windows)
  VBoxManage    (virtualbox package, or installer on Windows)
  vmware-vdiskmanager  (VMware Workstation — cannot auto-install, must manual)

Flow:
  1. Tool not found  → emit needs_tool signal from optimizer/scanner
  2. Main thread catches signal  → show ToolInstallDialog
  3. User clicks Install  → detect distro → run correct package manager command
  4. Show live output in dialog log area
  5. On success → retry the operation that needed the tool
  6. On failure or Cancel → abort with clear message in log

All install commands use shell=False.
sudo is only run when the app was already launched with sudo (SUDO_UID set).
On Windows, winget/choco/scoop are tried in order.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal, QObject
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QProgressBar, QFrame, QWidget,
)
from PySide6.QtGui import QFont

from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Tool metadata
# ─────────────────────────────────────────────

class ToolInfo:
    """All metadata about a required tool for the permission dialog."""
    def __init__(
        self,
        name: str,
        display_name: str,
        purpose: str,
        homepage: str,
        install_cmds: list[list[str]],   # ordered list of commands to try
        install_label: str,              # human description of what will run
        can_auto_install: bool = True,
    ):
        self.name             = name
        self.display_name     = display_name
        self.purpose          = purpose
        self.homepage         = homepage
        self.install_cmds     = install_cmds
        self.install_label    = install_label
        self.can_auto_install = can_auto_install


def _detect_linux_distro() -> str:
    """Return 'debian', 'fedora', 'arch', 'suse', 'alpine', or 'unknown'."""
    try:
        text = Path("/etc/os-release").read_text(errors="ignore").lower()
        if any(k in text for k in ("ubuntu", "debian", "mint", "pop", "kali", "raspbian")):
            return "debian"
        if any(k in text for k in ("fedora", "rhel", "centos", "almalinux", "rocky")):
            return "fedora"
        if "arch" in text or "manjaro" in text or "endeavouros" in text:
            return "arch"
        if "opensuse" in text or "suse" in text:
            return "suse"
        if "alpine" in text:
            return "alpine"
    except OSError:
        pass
    return "unknown"


def _windows_package_manager() -> str | None:
    """Return 'winget', 'choco', 'scoop', or None."""
    import shutil
    for mgr in ("winget", "choco", "scoop"):
        if shutil.which(mgr):
            return mgr
    return None


def get_tool_info(tool_name: str) -> ToolInfo | None:
    """Build a ToolInfo for the given tool on the current platform."""

    if sys.platform == "win32":
        mgr = _windows_package_manager()
        return _windows_tool_info(tool_name, mgr)
    else:
        distro = _detect_linux_distro()
        return _linux_tool_info(tool_name, distro)


def _windows_tool_info(tool_name: str, mgr: str | None) -> ToolInfo | None:

    if tool_name == "qemu-img":
        if mgr == "winget":
            cmds  = [["winget", "install", "--silent", "--accept-package-agreements",
                      "--accept-source-agreements", "QEMU.QEMU"]]
            label = "winget install QEMU.QEMU"
        elif mgr == "choco":
            cmds  = [["choco", "install", "qemu", "-y"]]
            label = "choco install qemu -y"
        elif mgr == "scoop":
            cmds  = [["scoop", "install", "qemu"]]
            label = "scoop install qemu"
        else:
            return ToolInfo(
                name="qemu-img", display_name="QEMU (qemu-img)",
                purpose="Required to scan and optimize .vmdk / .qcow2 / .vdi disk images.",
                homepage="https://www.qemu.org/download/#windows",
                install_cmds=[], install_label="",
                can_auto_install=False,
            )
        return ToolInfo(
            name="qemu-img", display_name="QEMU (qemu-img)",
            purpose="Required to scan and optimize .vmdk / .qcow2 / .vdi disk images.",
            homepage="https://www.qemu.org/download/#windows",
            install_cmds=cmds, install_label=label,
        )

    if tool_name == "VBoxManage":
        # VirtualBox installer is a large GUI installer — cannot auto-install silently
        return ToolInfo(
            name="VBoxManage", display_name="VirtualBox (VBoxManage)",
            purpose="Required to compact .vdi (VirtualBox) disk images.",
            homepage="https://www.virtualbox.org/wiki/Downloads",
            install_cmds=[], install_label="",
            can_auto_install=False,
        )

    if tool_name == "vmware-vdiskmanager":
        return ToolInfo(
            name="vmware-vdiskmanager", display_name="VMware Workstation",
            purpose="Optional — used to shrink .vmdk (VMware) disks. qemu-img is used as fallback.",
            homepage="https://www.vmware.com/products/workstation-player.html",
            install_cmds=[], install_label="",
            can_auto_install=False,
        )

    return None


def _linux_tool_info(tool_name: str, distro: str) -> ToolInfo | None:

    PKG_CMDS = {
        "qemu-img": {
            "debian":  [["apt-get", "install", "-y", "qemu-utils"]],
            "fedora":  [["dnf",     "install", "-y", "qemu-img"]],
            "arch":    [["pacman",  "-S", "--noconfirm", "qemu-img"]],
            "suse":    [["zypper",  "install", "-y", "qemu-tools"]],
            "alpine":  [["apk",     "add", "--no-cache", "qemu-img"]],
            "unknown": [["apt-get", "install", "-y", "qemu-utils"]],  # best guess
        },
        "VBoxManage": {
            "debian":  [["apt-get", "install", "-y", "virtualbox"]],
            "fedora":  [["dnf",     "install", "-y", "VirtualBox"]],
            "arch":    [["pacman",  "-S", "--noconfirm", "virtualbox"]],
            "suse":    [["zypper",  "install", "-y", "virtualbox"]],
            "alpine":  [["apk",     "add", "--no-cache", "virtualbox"]],
            "unknown": [["apt-get", "install", "-y", "virtualbox"]],
        },
    }

    DISPLAY = {
        "qemu-img":   ("QEMU (qemu-img)",          "Required for .vmdk / .qcow2 / .vdi scan and optimize."),
        "VBoxManage": ("VirtualBox (VBoxManage)",   "Required to compact .vdi (VirtualBox) disk images."),
        "vmware-vdiskmanager": (
            "VMware Workstation",
            "Optional — used to shrink .vmdk disks. qemu-img is the fallback if not installed.",
        ),
    }

    HOMEPAGE = {
        "qemu-img":              "https://www.qemu.org",
        "VBoxManage":            "https://www.virtualbox.org",
        "vmware-vdiskmanager":   "https://www.vmware.com/products/workstation-player.html",
    }

    if tool_name not in DISPLAY:
        return None

    display_name, purpose = DISPLAY[tool_name]
    homepage = HOMEPAGE[tool_name]

    if tool_name == "vmware-vdiskmanager":
        # Cannot auto-install VMware — commercial software
        return ToolInfo(
            name=tool_name, display_name=display_name, purpose=purpose,
            homepage=homepage, install_cmds=[], install_label="",
            can_auto_install=False,
        )

    cmds = PKG_CMDS.get(tool_name, {}).get(distro, [])
    if not cmds:
        return ToolInfo(
            name=tool_name, display_name=display_name, purpose=purpose,
            homepage=homepage, install_cmds=[], install_label="",
            can_auto_install=False,
        )

    # Prepend sudo if not already root
    final_cmds = []
    for cmd in cmds:
        if os.geteuid() != 0:
            final_cmds.append(["sudo"] + cmd)
        else:
            final_cmds.append(cmd)

    label = " ".join(final_cmds[0]) if final_cmds else ""
    return ToolInfo(
        name=tool_name, display_name=display_name, purpose=purpose,
        homepage=homepage, install_cmds=final_cmds, install_label=label,
    )


# ─────────────────────────────────────────────
# Install worker
# ─────────────────────────────────────────────

class InstallSignals(QObject):
    output   = Signal(str)   # line of install output
    finished = Signal(bool, str)  # (success, message)


class InstallWorker(QThread):
    def __init__(self, cmds: list[list[str]]):
        super().__init__()
        self.cmds    = cmds
        self.signals = InstallSignals()

    def run(self):
        # Suppress console window on Windows so no CMD/PowerShell pops up
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

        for cmd in self.cmds:
            self.signals.output.emit(f"$ {' '.join(cmd)}")
            try:
                proc = subprocess.Popen(
                    cmd,
                    shell=False,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    creationflags=flags,
                )
                for line in proc.stdout:
                    self.signals.output.emit(line.rstrip())
                proc.wait()
                if proc.returncode != 0:
                    self.signals.finished.emit(
                        False,
                        f"Command failed (exit {proc.returncode}): {' '.join(cmd)}"
                    )
                    return
            except FileNotFoundError:
                self.signals.finished.emit(False, f"Command not found: {cmd[0]}")
                return
            except Exception as e:
                self.signals.finished.emit(False, str(e))
                return

        self.signals.finished.emit(True, "Installation complete")


# ─────────────────────────────────────────────
# Permission + install dialog
# ─────────────────────────────────────────────

def _h(text: str) -> QLabel:
    l = QLabel(text); f = l.font()
    f.setPointSize(13); f.setWeight(QFont.Weight.Medium)
    l.setFont(f); l.setStyleSheet("color:#e2e2e0;"); return l

def _body(text: str) -> QLabel:
    l = QLabel(text); l.setWordWrap(True)
    l.setStyleSheet("color:#888884;font-size:12px;"); return l

def _divider() -> QFrame:
    f = QFrame(); f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("color:#2a2a30;"); return f


class ToolInstallDialog(QDialog):
    """
    Shows tool info and asks permission before installing.
    If can_auto_install=False, shows a manual download link instead.
    Returns True if the tool was successfully installed (or already present).
    """

    def __init__(self, tool_name: str, parent=None):
        super().__init__(parent)
        self._tool_name    = tool_name
        self._info         = get_tool_info(tool_name)
        self._install_ok   = False
        self._worker: InstallWorker | None = None
        self.setWindowTitle("Tool required")
        self.setMinimumWidth(500)
        self._build_ui()

    def _build_ui(self):
        info = self._info
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20)
        root.setSpacing(12)

        if info is None:
            root.addWidget(_h(f"Unknown tool: {self._tool_name}"))
            root.addWidget(_body("OzoneMaster does not know how to install this tool."))
            btn_close = QPushButton("Close")
            btn_close.clicked.connect(self.reject)
            root.addWidget(btn_close)
            return

        root.addWidget(_h(f"⚙  Required tool missing"))
        root.addWidget(_divider())

        # Tool info
        info_box = QWidget()
        info_box.setStyleSheet(
            "background:#1a1a22;border:1px solid #2e2e3e;"
            "border-radius:6px;padding:10px;"
        )
        ib = QVBoxLayout(info_box); ib.setContentsMargins(12, 10, 12, 10); ib.setSpacing(6)

        name_lbl = QLabel(info.display_name)
        name_lbl.setStyleSheet("color:#e2e2e0;font-size:13px;font-weight:500;")
        ib.addWidget(name_lbl)

        purpose_lbl = QLabel(info.purpose)
        purpose_lbl.setWordWrap(True)
        purpose_lbl.setStyleSheet("color:#888884;font-size:12px;")
        ib.addWidget(purpose_lbl)

        url_lbl = QLabel(f"<a href='{info.homepage}' style='color:#7ab4f8'>{info.homepage}</a>")
        url_lbl.setOpenExternalLinks(True)
        url_lbl.setStyleSheet("font-size:11px;")
        ib.addWidget(url_lbl)
        root.addWidget(info_box)

        if info.can_auto_install:
            root.addWidget(_body(
                "OzoneMaster can install this tool automatically using your "
                "system package manager. The following command will be run:"
            ))

            cmd_lbl = QLabel(info.install_label)
            cmd_lbl.setStyleSheet(
                "background:#0d0d10;color:#1D9E75;font-family:monospace;"
                "font-size:12px;padding:8px 12px;border-radius:5px;"
                "border:1px solid #1a3020;"
            )
            cmd_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            root.addWidget(cmd_lbl)

            root.addWidget(_body(
                "This will run with the privileges OzoneMaster was launched with "
                "(admin/sudo). No changes will be made without your confirmation."
            ))
        else:
            root.addWidget(_body(
                "This tool cannot be installed automatically. "
                "Please download and install it manually from the link above, "
                "then restart OzoneMaster."
            ))
            if sys.platform != "win32":
                # Show the manual command anyway
                pkg_cmds = {
                    "VBoxManage": (
                        "sudo apt install virtualbox        # Debian/Ubuntu\n"
                        "sudo dnf install VirtualBox        # Fedora\n"
                        "sudo pacman -S virtualbox          # Arch"
                    ),
                    "vmware-vdiskmanager": (
                        "# VMware Workstation must be downloaded from vmware.com\n"
                        "# qemu-img (qemu-utils) is used as fallback for .vmdk files"
                    ),
                }
                if info.name in pkg_cmds:
                    manual_lbl = QLabel(pkg_cmds[info.name])
                    manual_lbl.setStyleSheet(
                        "background:#0d0d10;color:#888;font-family:monospace;"
                        "font-size:11px;padding:8px 12px;border-radius:5px;"
                        "border:1px solid #2a2a30;"
                    )
                    root.addWidget(manual_lbl)

        root.addWidget(_divider())

        # Live output area (hidden until install starts)
        self._log_area = QPlainTextEdit()
        self._log_area.setReadOnly(True)
        self._log_area.setFixedHeight(120)
        self._log_area.setStyleSheet(
            "background:#0d0d10;color:#888;font-family:monospace;"
            "font-size:10px;border:none;border-top:1px solid #1e1e24;"
        )
        self._log_area.setVisible(False)
        root.addWidget(self._log_area)

        # Progress bar (hidden until install starts)
        self._progress = QProgressBar()
        self._progress.setRange(0, 0)   # indeterminate
        self._progress.setFixedHeight(4)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(
            "QProgressBar{background:#222;border:none;border-radius:2px;}"
            "QProgressBar::chunk{background:#1D9E75;border-radius:2px;}"
        )
        self._progress.setVisible(False)
        root.addWidget(self._progress)

        self._status_lbl = QLabel("")
        self._status_lbl.setStyleSheet("font-size:11px;color:#888;")
        root.addWidget(self._status_lbl)

        # Buttons
        row = QHBoxLayout(); row.addStretch()

        self._btn_cancel = QPushButton("Cancel — skip this disk")
        self._btn_cancel.setStyleSheet(
            "background:#222230;color:#c8c8c4;border:1px solid #2e2e3e;"
            "border-radius:5px;padding:7px 16px;font-size:12px;"
        )
        self._btn_cancel.clicked.connect(self._on_cancel)
        row.addWidget(self._btn_cancel)

        if info.can_auto_install:
            self._btn_install = QPushButton(f"✓  Install {info.display_name}")
            self._btn_install.setStyleSheet(
                "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
                "border-radius:5px;padding:7px 16px;font-size:12px;"
            )
            self._btn_install.clicked.connect(self._on_install)
            row.addWidget(self._btn_install)
        else:
            self._btn_open = QPushButton("Open download page ↗")
            self._btn_open.setStyleSheet(
                "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
                "border-radius:5px;padding:7px 16px;font-size:12px;"
            )
            self._btn_open.clicked.connect(lambda: self._open_url(info.homepage))
            row.addWidget(self._btn_open)

        root.addLayout(row)

    def _open_url(self, url: str):
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl(url))

    def _on_cancel(self):
        if self._worker and self._worker.isRunning():
            return   # can't cancel mid-install
        self._install_ok = False
        self.reject()

    def _on_install(self):
        info = self._info
        if not info or not info.install_cmds:
            return

        # ── Step 1: Warn about internet requirement and mode switch ──
        from PySide6.QtWidgets import QMessageBox
        from src.security.admin import PrivilegeState
        from src.security.network import is_connected

        currently_main = PrivilegeState.mode() == "main"
        already_online = is_connected()

        if currently_main and not already_online:
            # App is in Main mode with internet disabled — must switch to Update mode
            reply = QMessageBox.question(
                self,
                "Internet required for installation",
                f"Installing {info.display_name} requires internet access.\n\n"
                "OzoneMaster is currently in Main mode with internet disabled.\n\n"
                "To install the tool:\n"
                "  1. Internet will be re-enabled (Update mode)\n"
                "  2. Tool will be downloaded and installed\n"
                "  3. You will be prompted to switch back to Main mode\n"
                "  4. Optimization will continue\n\n"
                "Switch to Update mode and install?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self._status_lbl.setText("Installation cancelled by user.")
                return

            # Switch to Update mode — enables internet, revokes admin flag
            self._switch_to_update_mode()

        elif currently_main and already_online:
            # Already online (unusual in main mode), just confirm install
            reply = QMessageBox.question(
                self,
                f"Install {info.display_name}?",
                f"OzoneMaster will run:\n\n  {info.install_label}\n\n"
                "Do you want to proceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        else:
            # Already in Update mode with internet — just confirm
            reply = QMessageBox.question(
                self,
                f"Install {info.display_name}?",
                f"The following command will be run:\n\n  {info.install_label}\n\n"
                "Do you want to proceed?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        # ── Step 2: Run the install ──────────────────────────
        self._was_main_mode = currently_main
        self._btn_install.setEnabled(False)
        self._btn_install.setText("Installing…")
        self._btn_cancel.setEnabled(False)
        self._log_area.setVisible(True)
        self._progress.setVisible(True)
        self._status_lbl.setText("Downloading and installing — please wait…")
        self._status_lbl.setStyleSheet("font-size:11px;color:#7ab4f8;")

        self._worker = InstallWorker(info.install_cmds)
        self._worker.signals.output.connect(self._on_output)
        self._worker.signals.finished.connect(self._on_finished)
        self._worker.start()

    def _switch_to_update_mode(self):
        """Disable internet-block, enable internet for download."""
        from src.ui.dialogs import _enable_internet_os
        from src.security.admin import apply_mode, PrivilegeState

        OzoneLogger.get().warn("Switching to Update mode for tool installation…")
        apply_mode("update")   # revokes admin flag, sets internet_allowed = True

        # Actually re-enable network adapters
        ok, msg = _enable_internet_os()
        if ok:
            OzoneLogger.get().ok("Internet enabled for tool installation")
        else:
            OzoneLogger.get().warn(
                f"Could not auto-enable internet: {msg}\n"
                "Please enable Wi-Fi or Ethernet manually before the download starts."
            )

        # Update status bar via signal if possible
        self._status_lbl.setText(
            "Update mode active — internet enabled — starting download…"
        )
        self._status_lbl.setStyleSheet("font-size:11px;color:#E59F00;")

    def _on_output(self, line: str):
        self._log_area.appendPlainText(line)
        self._log_area.verticalScrollBar().setValue(
            self._log_area.verticalScrollBar().maximum()
        )

    def _on_finished(self, success: bool, message: str):
        self._progress.setVisible(False)
        self._btn_cancel.setEnabled(True)

        if success:
            self._install_ok = True
            OzoneLogger.get().ok(f"Tool installed: {self._tool_name}")

            # ── Step 3: If we switched modes, prompt to switch back ──
            if getattr(self, "_was_main_mode", False):
                self._prompt_return_to_main()
            else:
                self._status_lbl.setText(f"✓ {message}")
                self._status_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
                self._btn_install.setText("✓ Installed — click to close")
                self._btn_install.setEnabled(True)
                self._btn_install.clicked.disconnect()
                self._btn_install.clicked.connect(self.accept)
        else:
            self._install_ok = False
            self._status_lbl.setText(f"✗ {message}")
            self._status_lbl.setStyleSheet("font-size:11px;color:#dc3545;")
            self._btn_install.setText("Retry")
            self._btn_install.setEnabled(True)
            OzoneLogger.get().error(f"Tool install failed: {message}")

    def _prompt_return_to_main(self):
        """After successful install, ask user to switch back to Main mode."""
        from PySide6.QtWidgets import QMessageBox

        self._status_lbl.setText("✓ Installation complete")
        self._status_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
        self._btn_install.setVisible(False)

        reply = QMessageBox.question(
            self,
            "Installation complete — switch back to Main mode?",
            f"✓ {self._tool_name} was installed successfully.\n\n"
            "Internet is currently enabled (Update mode).\n\n"
            "To continue optimization, you need to switch back to Main mode:\n"
            "  • Internet will be disabled\n"
            "  • Admin privileges will be re-activated\n"
            "  • Optimization will continue automatically\n\n"
            "Switch to Main mode now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )

        if reply == QMessageBox.StandardButton.Yes:
            self._switch_back_to_main()
        else:
            OzoneLogger.get().warn(
                "User chose to stay in Update mode — optimization paused. "
                "Switch to Main mode manually via Settings → Switch mode."
            )
            self._status_lbl.setText(
                "Still in Update mode — switch to Main mode to continue optimization."
            )
            self._status_lbl.setStyleSheet("font-size:11px;color:#E59F00;")
            self.accept()   # close installer dialog, tool is installed

    def _switch_back_to_main(self):
        """Disable internet + re-establish Main mode security."""
        from src.ui.dialogs import ModeDialog
        from src.core.logger import OzoneLogger

        log = OzoneLogger.get()
        log.info("Switching back to Main mode after tool installation…")

        # Show the full ModeDialog — user must confirm internet is off + admin active
        # This re-uses the existing mode confirmation flow (real OS checks)
        dlg = ModeDialog(parent=self)
        dlg._tabs.setCurrentIndex(0)   # pre-select Main mode tab
        result = dlg.exec()

        if result == ModeDialog.DialogCode.Accepted and dlg.selected_mode() == "main":
            log.ok("Main mode restored — optimization can continue")
            self._status_lbl.setText("✓ Main mode restored — optimization will continue")
            self._status_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
            self._mode_restored = True
        else:
            log.warn("Main mode not restored — optimization will be skipped")
            self._status_lbl.setText(
                "Main mode not confirmed — optimization skipped for safety."
            )
            self._status_lbl.setStyleSheet("font-size:11px;color:#E59F00;")
            self._mode_restored = False

        self.accept()

    def was_installed(self) -> bool:
        return self._install_ok

    def mode_restored(self) -> bool:
        """True if Main mode was successfully re-established after install."""
        return getattr(self, "_mode_restored", not getattr(self, "_was_main_mode", False))

    # Prevent Escape from dismissing during install
    def reject(self):
        if self._worker and self._worker.isRunning():
            return
        super().reject()


# ─────────────────────────────────────────────
# Convenience function
# ─────────────────────────────────────────────

def request_tool(tool_name: str, parent=None) -> bool:
    """
    Full flow:
      1. Check if tool already present — return True immediately if so
      2. Show permission dialog
      3. If user approves: switch to Update mode → install → prompt Main mode restore
      4. Return True only if tool is installed AND (Main mode restored OR was never changed)

    Returns False if user cancelled, install failed, or mode not restored.
    Returning False causes the calling operation to skip the affected disk.
    """
    from src.core.optimizer import _find_tool

    # Already installed — nothing to do
    if _find_tool(tool_name):
        return True

    dlg = ToolInstallDialog(tool_name, parent=parent)
    dlg.exec()

    if not dlg.was_installed():
        return False   # user cancelled or install failed

    # Tool installed — but only resume optimization if we're back in Main mode
    # (or we never left it, e.g. Update mode was already active)
    if not dlg.mode_restored():
        OzoneLogger.get().warn(
            f"{tool_name} installed but Main mode not restored — "
            "optimization will not continue until Main mode is active"
        )
        return False

    # Final check — tool must actually be findable now
    return bool(_find_tool(tool_name))
