"""ui/dialogs.py — All application dialogs (rewritten for correct security model)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QCheckBox, QComboBox, QTabWidget, QWidget,
    QFormLayout, QGroupBox, QFrame, QDateEdit, QTimeEdit,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont


# ─────────────────────────────────────────────
# UI helpers
# ─────────────────────────────────────────────

def _h(text: str, size: int = 14) -> QLabel:
    lbl = QLabel(text)
    f = lbl.font()
    # Guard: pointSize can be -1 when the font is pixel-sized (stylesheet driven).
    # Fall back to setPixelSize if pointSize is not usable.
    if f.pointSize() > 0:
        f.setPointSize(size)
    else:
        f.setPixelSize(size + 4)   # pixel size roughly equivalent
    f.setWeight(QFont.Weight.Medium)
    lbl.setFont(f)
    lbl.setStyleSheet("color: #e2e2e0;")
    return lbl

def _body(text: str) -> QLabel:
    lbl = QLabel(text); lbl.setWordWrap(True)
    lbl.setStyleSheet("color: #888884; font-size: 12px; line-height:1.6;")
    return lbl

def _divider() -> QFrame:
    f = QFrame(); f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("color: #2a2a30;"); return f

def _btn(text: str, primary: bool = False, danger: bool = False) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setStyleSheet(
            "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            "border-radius:5px;padding:7px 20px;font-size:12px;"
        )
    elif danger:
        b.setStyleSheet(
            "background:#3a1010;color:#f07070;border:1px solid #6a2020;"
            "border-radius:5px;padding:7px 20px;font-size:12px;"
        )
    else:
        b.setStyleSheet(
            "background:#222230;color:#c8c8c4;border:1px solid #2e2e3e;"
            "border-radius:5px;padding:7px 20px;font-size:12px;"
        )
    return b

def _inp(placeholder: str = "", password: bool = False) -> QLineEdit:
    e = QLineEdit(); e.setPlaceholderText(placeholder)
    e.setMinimumHeight(34)
    if password: e.setEchoMode(QLineEdit.EchoMode.Password)
    return e

def _status(text: str, ok: bool | None = None) -> QLabel:
    lbl = QLabel(text)
    colour = "#1D9E75" if ok is True else "#dc3545" if ok is False else "#888884"
    lbl.setStyleSheet(f"font-size:11px;color:{colour};")
    return lbl


# ═══════════════════════════════════════════════════════════════
# 1. MFA LOGIN DIALOG
#    - Shown first on every launch
#    - Cannot be dismissed without valid credentials
#    - Sets Session token on success
# ═══════════════════════════════════════════════════════════════

class MFADialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OzoneMaster — Login")
        self.setMinimumWidth(380)
        self.setWindowFlags(
            Qt.WindowType.Dialog |
            Qt.WindowType.FramelessWindowHint
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 32, 32, 24)
        root.setSpacing(14)

        root.addWidget(_h("🔒  Login to OzoneMaster", 15))
        root.addWidget(_body("Enter your credentials. You cannot proceed without authentication."))
        root.addWidget(_divider())

        form = QFormLayout(); form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._user = _inp("Username")
        self._pass = _inp("Password", password=True)
        self._totp = _inp("6-digit code from authenticator app")
        self._totp.setMaxLength(6)
        self._totp.textChanged.connect(self._strip_non_digits)

        form.addRow("Username", self._user)
        form.addRow("Password", self._pass)
        form.addRow("MFA code",  self._totp)
        root.addLayout(form)

        self._err = QLabel("")
        self._err.setStyleSheet("color:#dc3545;font-size:11px;")
        self._err.setWordWrap(True)
        root.addWidget(self._err)

        self._btn = _btn("Login", primary=True)
        self._btn.clicked.connect(self._attempt)
        self._pass.returnPressed.connect(self._attempt)
        self._totp.returnPressed.connect(self._attempt)

        row = QHBoxLayout(); row.addStretch(); row.addWidget(self._btn)
        root.addLayout(row)

        # Pre-fill username
        try:
            from src.security.mfa import load_credentials
            c = load_credentials()
            if c and c.get("username"):
                self._user.setText(c["username"])
                self._pass.setFocus()
        except Exception:
            pass

    def _strip_non_digits(self, t: str):
        clean = "".join(c for c in t if c.isdigit())
        if clean != t: self._totp.setText(clean)

    def _attempt(self):
        from src.security.mfa import authenticate, Session
        u = self._user.text().strip()
        p = self._pass.text()
        t = self._totp.text().strip()
        if not u or not p or not t:
            self._err.setText("All three fields are required.")
            return
        self._btn.setEnabled(False); self._btn.setText("Verifying…")
        self._err.setText("")
        ok, reason = authenticate(u, p, t)
        if ok:
            Session.login(u)
            self.accept()
        else:
            self._err.setText(f"✗  {reason}")
            self._totp.clear(); self._totp.setFocus()
            self._btn.setEnabled(True); self._btn.setText("Login")

    # Cannot dismiss without authenticating
    def reject(self): pass
    def closeEvent(self, e): e.ignore()

    @classmethod
    def run_login(cls, parent=None) -> bool:
        """Show login if not already authenticated. Returns True on success."""
        from src.security.mfa import Session, credentials_exist
        if Session.is_authenticated():
            return True
        if not credentials_exist():
            return True   # first-run wizard handles this
        dlg = cls(parent)
        return dlg.exec() == QDialog.DialogCode.Accepted


# ═══════════════════════════════════════════════════════════════
# 2. MODE DIALOG
#    - Shown AFTER login, BEFORE main window is usable
#    - Actively disables/enables internet via OS commands
#    - Actively revokes/grants admin flag
#    - Continue locked until OS state matches chosen mode
#    - No default — user must consciously pick
# ═══════════════════════════════════════════════════════════════

class ModeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OzoneMaster — Select mode")
        self.setMinimumWidth(440)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)

        self._mode = ""   # empty = not yet chosen

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 32, 32, 24)
        root.setSpacing(14)

        root.addWidget(_h("Select operating mode", 15))
        root.addWidget(_body(
            "Choose a mode before using the app. "
            "You must actively confirm each condition — nothing is assumed."
        ))
        root.addWidget(_divider())

        tabs = QTabWidget()
        tabs.setStyleSheet(
            "QTabBar::tab{padding:7px 22px;font-size:12px;}"
            "QTabBar::tab:selected{color:#7ab4f8;border-bottom:2px solid #7ab4f8;}"
        )

        # ── Main mode ──────────────────────────────────────────
        main_w = QWidget()
        ml = QVBoxLayout(main_w); ml.setSpacing(12)
        ml.addWidget(_body(
            "Main mode: internet OFF, admin/sudo active.\n"
            "Required for scanning and optimizing virtual disks."
        ))

        # Internet row
        ir = QHBoxLayout(); ir.setSpacing(10)
        self._btn_off = QPushButton("Disable internet now")
        self._btn_off.setFixedWidth(180)
        self._btn_off.setStyleSheet(
            "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            "border-radius:5px;padding:6px 12px;font-size:12px;"
        )
        self._btn_off.clicked.connect(self._do_disable_inet)
        self._inet_lbl = QLabel("● Checking…")
        self._inet_lbl.setStyleSheet("font-size:11px;color:#888;")
        ir.addWidget(self._btn_off); ir.addWidget(self._inet_lbl); ir.addStretch()
        ml.addLayout(ir)

        # Admin row
        ar = QHBoxLayout(); ar.setSpacing(10)
        al = QLabel("Admin / sudo status:")
        al.setStyleSheet("font-size:12px;color:#c0c0bc;")
        self._admin_lbl = QLabel("● Checking…")
        self._admin_lbl.setStyleSheet("font-size:11px;color:#888;")
        ar.addWidget(al); ar.addStretch(); ar.addWidget(self._admin_lbl)
        ml.addLayout(ar)

        self._main_hint = QLabel("")
        self._main_hint.setWordWrap(True)
        self._main_hint.setStyleSheet("font-size:11px;color:#E59F00;")
        ml.addWidget(self._main_hint)
        ml.addStretch()
        tabs.addTab(main_w, "Main mode")

        # ── Update mode ─────────────────────────────────────────
        upd_w = QWidget()
        ul = QVBoxLayout(upd_w); ul.setSpacing(12)
        ul.addWidget(_body(
            "Update mode: internet ON, admin revoked.\n"
            "Only for checking/downloading updates. Scan and optimize are blocked."
        ))

        er = QHBoxLayout(); er.setSpacing(10)
        self._btn_on = QPushButton("Enable internet")
        self._btn_on.setFixedWidth(160)
        self._btn_on.setStyleSheet(
            "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            "border-radius:5px;padding:8px 14px;font-size:12px;font-weight:500;"
        )
        self._btn_on.clicked.connect(self._do_enable_inet)
        self._upd_lbl = QLabel("● Checking…")
        self._upd_lbl.setStyleSheet("font-size:11px;color:#888;")
        er.addWidget(self._btn_on); er.addWidget(self._upd_lbl); er.addStretch()
        ul.addLayout(er)

        # Plain text hint so user always knows what to do
        self._upd_hint = QLabel(
            "If internet is already on, 'Confirm mode' will activate below.\n"
            "If it was disabled by Main mode, click 'Enable internet' first."
        )
        self._upd_hint.setWordWrap(True)
        self._upd_hint.setStyleSheet("font-size:11px;color:#555;")
        ul.addWidget(self._upd_hint)

        # Revoke notice
        self._revoke_lbl = QLabel("")
        self._revoke_lbl.setWordWrap(True)
        self._revoke_lbl.setStyleSheet("font-size:11px;color:#888;")
        ul.addWidget(self._revoke_lbl)
        ul.addStretch()
        tabs.addTab(upd_w, "Update mode")

        tabs.currentChanged.connect(self._on_tab)
        root.addWidget(tabs)
        self._tabs = tabs

        self._cont = _btn("Confirm mode", primary=True)
        self._cont.setEnabled(False)
        self._cont.clicked.connect(self._confirm)

        # Exit button — closes the whole app (not dismiss to Update mode)
        self._exit_btn = _btn("Exit app")
        self._exit_btn.setToolTip("Close OzoneMaster without selecting a mode")
        self._exit_btn.clicked.connect(self._exit_app)

        foot = QHBoxLayout()
        foot.addWidget(self._exit_btn)
        foot.addStretch()
        foot.addWidget(self._cont)
        root.addLayout(foot)

        # Poll every 1.5s
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(1500)
        self._refresh()

    # ── Status refresh ────────────────────────────────────────

    def _refresh(self):
        from src.security.network import is_connected
        from src.security.admin import is_elevated
        connected = is_connected()
        elevated  = is_elevated()
        tab = self._tabs.currentIndex()

        # Internet labels
        if connected:
            self._inet_lbl.setText("● Internet ON")
            self._inet_lbl.setStyleSheet("font-size:11px;color:#dc3545;")
            self._btn_off.setEnabled(True)
            self._upd_lbl.setText("✓ Internet ON")
            self._upd_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
            self._btn_on.setEnabled(False)
        else:
            self._inet_lbl.setText("✓ Internet OFF")
            self._inet_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
            self._btn_off.setEnabled(False)
            self._upd_lbl.setText("● Internet OFF")
            self._upd_lbl.setStyleSheet("font-size:11px;color:#dc3545;")
            self._btn_on.setEnabled(True)

        # Admin label
        if elevated:
            self._admin_lbl.setText("✓ Elevated (admin/sudo)")
            self._admin_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
        else:
            self._admin_lbl.setText("✗ Not elevated — restart as admin/sudo")
            self._admin_lbl.setStyleSheet("font-size:11px;color:#dc3545;")

        # Revoke notice for update mode
        if elevated and sys.platform == "win32":
            self._revoke_lbl.setText(
                "ℹ Windows: Admin token will be software-blocked (OS limitation — "
                "restart without 'Run as administrator' to fully drop elevation)."
            )
        elif elevated and sys.platform != "win32":
            self._revoke_lbl.setText(
                "✓ Linux: Root will be fully dropped (setresuid) when you confirm."
            )
        else:
            self._revoke_lbl.setText("No elevation to revoke.")

        # Hint for main mode
        if tab == 0:
            hints = []
            if connected: hints.append("Turn off internet using the button above.")
            if not elevated: hints.append("Restart with admin/sudo privileges.")
            self._main_hint.setText("  ".join(hints))

        self._update_continue(connected, elevated)

    def _update_continue(self, connected: bool, elevated: bool):
        if self._tabs.currentIndex() == 0:
            ready = (not connected) and elevated
        else:
            ready = connected
        self._cont.setEnabled(ready)

    def _on_tab(self, _):
        self._refresh()

    # ── Actions ──────────────────────────────────────────────

    def _do_disable_inet(self):
        self._btn_off.setEnabled(False)
        self._btn_off.setText("Disabling…")
        ok, msg = _disable_internet_os()
        if not ok:
            self._main_hint.setText(
                f"Auto-disable failed: {msg}\n"
                "Please turn off Wi-Fi / unplug Ethernet manually."
            )
        self._btn_off.setText("Disable internet now")
        self._refresh()

    def _do_enable_inet(self):
        self._btn_on.setEnabled(False)
        self._btn_on.setText("Enabling…")
        ok, msg = _enable_internet_os()
        if not ok:
            self._revoke_lbl.setText(
                f"Auto-enable failed: {msg}\nTurn on Wi-Fi manually."
            )
        self._btn_on.setText("Enable internet now")
        self._refresh()

    def _confirm(self):
        from src.security.admin import apply_mode
        mode = "main" if self._tabs.currentIndex() == 0 else "update"
        apply_mode(mode)   # THIS is where privileges are actually set
        self._mode = mode
        self._timer.stop()
        self.accept()

    def selected_mode(self) -> str:
        return self._mode

    def _exit_app(self):
        """User chose to exit rather than pick a mode."""
        import sys
        self._timer.stop()
        self._mode = ""
        self.done(QDialog.DialogCode.Rejected)
        sys.exit(0)

    # Cannot silently dismiss — either confirm a mode or exit
    def reject(self):
        self._exit_app()

    def closeEvent(self, e):
        self._timer.stop()
        super().closeEvent(e)


# ─────────────────────────────────────────────
# OS internet helpers
# ─────────────────────────────────────────────

def _disable_internet_os() -> tuple[bool, str]:
    def run(cmd):
        try:
            r = subprocess.run(cmd, shell=False, capture_output=True, text=True, timeout=15)
            return r.returncode, r.stderr.strip()
        except Exception as e:
            return -1, str(e)

    if sys.platform == "win32":
        rc, err = run([
            "powershell", "-NonInteractive", "-Command",
            "Get-NetAdapter | Where-Object {$_.Status -eq 'Up' -and "
            "$_.Name -notmatch 'Loopback'} | Disable-NetAdapter -Confirm:$false"
        ])
        return rc == 0, err
    else:
        try:
            res = subprocess.run(
                ["ip", "-o", "link", "show", "up"],
                shell=False, capture_output=True, text=True, timeout=5
            )
            for line in res.stdout.splitlines():
                name = line.split(":")[1].strip().split("@")[0]
                if name not in ("lo",) and not name.startswith(("veth", "docker", "br-")):
                    subprocess.run(["ip", "link", "set", name, "down"],
                                   shell=False, capture_output=True, timeout=5)
            return True, ""
        except Exception as e:
            return False, str(e)


def _enable_internet_os() -> tuple[bool, str]:
    def run(cmd):
        try:
            r = subprocess.run(cmd, shell=False, capture_output=True, text=True, timeout=15)
            return r.returncode, r.stderr.strip()
        except Exception as e:
            return -1, str(e)

    if sys.platform == "win32":
        rc, err = run([
            "powershell", "-NonInteractive", "-Command",
            "Get-NetAdapter | Where-Object {$_.Status -eq 'Disabled'} | "
            "Enable-NetAdapter -Confirm:$false"
        ])
        return rc == 0, err
    else:
        try:
            res = subprocess.run(
                ["ip", "-o", "link", "show"],
                shell=False, capture_output=True, text=True, timeout=5
            )
            for line in res.stdout.splitlines():
                parts = line.split(":")
                if len(parts) >= 2:
                    name = parts[1].strip().split("@")[0]
                    if name not in ("lo",) and not name.startswith(("veth", "docker", "br-")):
                        subprocess.run(["ip", "link", "set", name, "up"],
                                       shell=False, capture_output=True, timeout=5)
            return True, ""
        except Exception as e:
            return False, str(e)


# ═══════════════════════════════════════════════════════════════
# 3. SETTINGS DIALOG  — changes actually persist to ~/.ozonemaster/settings.json
# ═══════════════════════════════════════════════════════════════

SETTINGS_PATH = Path.home() / ".ozonemaster" / "settings.json"

def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text())
    except Exception:
        return {
            "auto_detect_envs": True,
            "auto_shutdown_envs": False,
            "enable_hyperv": False,
            "default_mode": "",         # empty = always ask
            "version": "free",
        }

def save_settings(s: dict):
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(s, indent=2))


class SettingsDialog(QDialog):
    def __init__(self, is_pro: bool = False, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(400)
        self._cfg = load_settings()

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20)
        root.setSpacing(14)
        root.addWidget(_h("⚙  Settings"))
        root.addWidget(_divider())

        # ── Privileges group ──────────────────────────────────
        priv = QGroupBox("Privileges")
        priv.setStyleSheet(
            "QGroupBox{color:#888;font-size:11px;border:1px solid #2e2e3e;"
            "border-radius:5px;margin-top:6px;padding-top:10px;}"
        )
        pl = QVBoxLayout(priv)

        # Show current actual state
        from src.security.admin import is_elevated, PrivilegeState
        elevated = is_elevated()
        mode = PrivilegeState.mode()
        admin_active = PrivilegeState.admin_allowed()

        pl.addWidget(_status(
            f"OS elevation: {'✓ Elevated (admin/sudo)' if elevated else '✗ Not elevated'}",
            ok=elevated
        ))
        pl.addWidget(_status(
            f"Mode: {mode if mode != 'none' else 'not set'}",
            ok=(mode == "main")
        ))
        pl.addWidget(_status(
            f"Admin flag: {'✓ Allowed' if admin_active else '✗ Revoked'}",
            ok=admin_active
        ))

        if sys.platform == "win32" and elevated and not admin_active:
            pl.addWidget(_body(
                "ℹ Windows: OS token is elevated but mode has revoked the admin flag. "
                "Restart without 'Run as administrator' to fully drop elevation."
            ))

        root.addWidget(priv)

        # ── Environment group ─────────────────────────────────
        env = QGroupBox("Virtual environments")
        env.setStyleSheet(priv.styleSheet())
        el = QVBoxLayout(env)
        self._chk_detect = QCheckBox("Auto-detect WSL / Docker / VMware / VirtualBox")
        self._chk_detect.setChecked(self._cfg.get("auto_detect_envs", True))
        self._chk_shutdown = QCheckBox("Auto-shutdown detected environments before scan")
        self._chk_shutdown.setChecked(self._cfg.get("auto_shutdown_envs", False))
        self._chk_hyperv = QCheckBox("Enable Hyper-V (Windows — requires reboot)")
        self._chk_hyperv.setChecked(self._cfg.get("enable_hyperv", False))
        el.addWidget(self._chk_detect)
        el.addWidget(self._chk_shutdown)
        el.addWidget(self._chk_hyperv)
        root.addWidget(env)

        # ── Default mode ──────────────────────────────────────
        dm_row = QHBoxLayout()
        dm_row.addWidget(QLabel("Default mode on launch:"))
        self._combo_mode = QComboBox()
        self._combo_mode.addItems(["Always ask", "Main mode", "Update mode"])
        default_map = {"": 0, "main": 1, "update": 2}
        self._combo_mode.setCurrentIndex(
            default_map.get(self._cfg.get("default_mode", ""), 0)
        )
        dm_row.addWidget(self._combo_mode); dm_row.addStretch()
        root.addLayout(dm_row)

        # ── Version / Pro trial ───────────────────────────────
        ver_grp = QGroupBox("Version")
        ver_grp.setStyleSheet(priv.styleSheet())
        vl = QVBoxLayout(ver_grp)

        current_version = self._cfg.get("version", "free")
        self._is_pro_now = current_version == "pro"

        ver_lbl = _status(
            f"Current version: {'✓ Pro — all formats unlocked' if self._is_pro_now else 'Free — .vhd / .vhdx / WSL / Docker only'}",
            ok=self._is_pro_now
        )
        vl.addWidget(ver_lbl)

        if not self._is_pro_now:
            vl.addWidget(_body(
                "Pro unlocks: .vmdk (VMware), .vdi (VirtualBox), .qcow2 (QEMU/KVM)\n"
                "Enable trial mode below to test Pro features."
            ))
            self._chk_pro_trial = QCheckBox("🧪  Enable Pro trial (for testing — all formats unlocked)")
            self._chk_pro_trial.setChecked(False)
            self._chk_pro_trial.setStyleSheet("color:#E59F00;font-size:12px;font-weight:500;")
            vl.addWidget(self._chk_pro_trial)
        else:
            vl.addWidget(_body("Pro features active — .vmdk / .vdi / .qcow2 scan and optimize enabled."))
            self._chk_pro_trial = QCheckBox("Disable Pro (revert to Free)")
            self._chk_pro_trial.setChecked(False)
            vl.addWidget(self._chk_pro_trial)

        root.addWidget(ver_grp)

        # ── Buttons ───────────────────────────────────────────
        row = QHBoxLayout()
        row.addStretch()
        b_cancel = _btn("Cancel")
        b_cancel.clicked.connect(self.reject)
        b_save = _btn("Save & restart features", primary=True)
        b_save.clicked.connect(self._save)
        row.addWidget(b_cancel); row.addWidget(b_save)
        root.addLayout(row)

    def _save(self):
        from src.core.logger import OzoneLogger
        log = OzoneLogger.get()

        mode_map = {0: "", 1: "main", 2: "update"}
        self._cfg["auto_detect_envs"]   = self._chk_detect.isChecked()
        self._cfg["auto_shutdown_envs"] = self._chk_shutdown.isChecked()
        self._cfg["enable_hyperv"]      = self._chk_hyperv.isChecked()
        self._cfg["default_mode"]       = mode_map[self._combo_mode.currentIndex()]

        # Pro trial toggle
        trial_checked = self._chk_pro_trial.isChecked()
        old_version   = self._cfg.get("version", "free")

        if self._is_pro_now:
            # Currently Pro — revert if unchecked
            self._cfg["version"] = "free" if trial_checked else "pro"
        else:
            # Currently Free — enable Pro if checked
            self._cfg["version"] = "pro" if trial_checked else "free"

        new_version = self._cfg["version"]
        save_settings(self._cfg)

        # Apply Hyper-V if checked and in Main mode
        if self._chk_hyperv.isChecked():
            from src.security.admin import enable_hyperv, require_admin
            if require_admin():
                enable_hyperv()

        if new_version != old_version:
            log.ok(
                f"Version changed: {old_version.upper()} → {new_version.upper()}. "
                f"{'Pro formats (.vmdk/.vdi/.qcow2) now UNLOCKED.' if new_version == 'pro' else 'Reverted to Free.'}"
            )
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.information(
                self, "Version changed — restart required",
                f"Version set to: {new_version.upper()}\n\n"
                f"{'✓ Pro formats unlocked: .vmdk (VMware), .vdi (VirtualBox), .qcow2 (QEMU)' if new_version == 'pro' else 'Reverted to Free tier.'}\n\n"
                "Restart OzoneMaster to apply the change to the file browser and queue."
            )
        else:
            log.ok("Settings saved")

        self.accept()


# ═══════════════════════════════════════════════════════════════
# 4. Remaining dialogs (unchanged logic)
# ═══════════════════════════════════════════════════════════════

class OptimizeWarningDialog(QDialog):
    def __init__(self, disk_names: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Start optimization")
        self.setMinimumWidth(380)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20); root.setSpacing(12)
        root.addWidget(_h("⚡  Start optimization?"))
        names = "\n  • ".join(disk_names)
        root.addWidget(_body(
            f"Disks to optimize:\n  • {names}\n\n"
            "⚠  Once started this CANNOT be stopped.\n"
            "Interrupting may corrupt your virtual disk files.\n"
            "Do NOT close the application until complete."
        ))
        row = QHBoxLayout(); row.addStretch()
        bc = _btn("Cancel"); bc.clicked.connect(self.reject); row.addWidget(bc)
        bp = _btn("Proceed", danger=True); bp.clicked.connect(self.accept); row.addWidget(bp)
        root.addLayout(row)


class EnvShutdownDialog(QDialog):
    def __init__(self, envs: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Running environments detected")
        self.setMinimumWidth(380)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20); root.setSpacing(12)
        root.addWidget(_h("⚠  Active environments detected"))
        root.addWidget(_body(
            f"Running: {', '.join(envs)}\n\n"
            "Optimizing while these are active may corrupt their disk files.\n"
            "Save your work before proceeding."
        ))
        row = QHBoxLayout(); row.addStretch()
        bc = _btn("Cancel"); bc.clicked.connect(self.reject); row.addWidget(bc)
        bp = _btn("Shut down and continue", primary=True)
        bp.clicked.connect(self.accept); row.addWidget(bp)
        root.addLayout(row)


class ScheduleDialog(QDialog):
    """
    Schedule dialog with:
    - Frequency: daily / weekly / monthly / custom date+time
    - Specific date picker (QDateEdit) and time picker (QTimeEdit)
    - Auto-optimize toggle
    - Reminder toggle
    - Settings persisted to ~/.ozonemaster/settings.json
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Scheduled triggers")
        self.setMinimumWidth(420)
        from PySide6.QtWidgets import QDateEdit, QTimeEdit, QStackedWidget
        from PySide6.QtCore import QDate, QTime

        cfg = load_settings()
        sched = cfg.get("schedule", {})

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20); root.setSpacing(14)
        root.addWidget(_h("⏱  Scheduled triggers"))
        root.addWidget(_divider())

        # ── Frequency ──────────────────────────────────────────
        root.addWidget(_body("How often should OzoneMaster auto-scan?"))

        freq_row = QHBoxLayout()
        freq_lbl = QLabel("Frequency:")
        freq_lbl.setStyleSheet("font-size:12px;color:#c0c0bc;")
        self._freq = QComboBox()
        self._freq.addItems(["Disabled", "Daily", "Weekly", "Monthly", "Custom date"])
        saved_freq = sched.get("frequency", "Disabled")
        idx = {"Disabled":0,"Daily":1,"Weekly":2,"Monthly":3,"Custom date":4}.get(saved_freq, 0)
        self._freq.setCurrentIndex(idx)
        freq_row.addWidget(freq_lbl); freq_row.addWidget(self._freq); freq_row.addStretch()
        root.addLayout(freq_row)

        # ── Time ───────────────────────────────────────────────
        time_row = QHBoxLayout()
        time_lbl = QLabel("Run at time:")
        time_lbl.setStyleSheet("font-size:12px;color:#c0c0bc;")
        self._time_edit = QTimeEdit()
        self._time_edit.setDisplayFormat("HH:mm")
        saved_time = sched.get("time", "02:00")
        self._time_edit.setTime(QTime.fromString(saved_time, "HH:mm"))
        time_row.addWidget(time_lbl); time_row.addWidget(self._time_edit); time_row.addStretch()
        root.addLayout(time_row)

        # ── Custom date (shown only when "Custom date" selected) ──
        self._date_widget = QWidget()
        dl = QHBoxLayout(self._date_widget)
        dl.setContentsMargins(0,0,0,0)
        date_lbl = QLabel("Run on date:")
        date_lbl.setStyleSheet("font-size:12px;color:#c0c0bc;")
        self._date_edit = QDateEdit()
        self._date_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_edit.setCalendarPopup(True)
        self._date_edit.setMinimumDate(QDate.currentDate())
        saved_date = sched.get("custom_date", "")
        if saved_date:
            self._date_edit.setDate(QDate.fromString(saved_date, "dd/MM/yyyy"))
        else:
            self._date_edit.setDate(QDate.currentDate().addDays(7))
        dl.addWidget(date_lbl); dl.addWidget(self._date_edit); dl.addStretch()
        self._date_widget.setVisible(idx == 4)
        root.addWidget(self._date_widget)

        self._freq.currentIndexChanged.connect(
            lambda i: self._date_widget.setVisible(i == 4)
        )

        root.addWidget(_divider())

        # ── Options ────────────────────────────────────────────
        self._chk_auto = QCheckBox("Auto-optimize after scheduled scan")
        self._chk_auto.setChecked(sched.get("auto_optimize", False))
        self._chk_remind = QCheckBox("Show reminder notification before running")
        self._chk_remind.setChecked(sched.get("reminder", True))
        root.addWidget(self._chk_auto)
        root.addWidget(self._chk_remind)

        # ── Next run display ───────────────────────────────────
        self._next_lbl = QLabel("")
        self._next_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
        root.addWidget(self._next_lbl)
        self._update_next_run()
        self._freq.currentIndexChanged.connect(lambda _: self._update_next_run())
        self._date_edit.dateChanged.connect(lambda _: self._update_next_run())
        self._time_edit.timeChanged.connect(lambda _: self._update_next_run())

        row = QHBoxLayout(); row.addStretch()
        bc = _btn("Cancel"); bc.clicked.connect(self.reject); row.addWidget(bc)
        bs = _btn("Save", primary=True); bs.clicked.connect(self._save); row.addWidget(bs)
        root.addLayout(row)

    def _update_next_run(self):
        from PySide6.QtCore import QDate, QDateTime
        freq_txt = self._freq.currentText()
        if freq_txt == "Disabled":
            self._next_lbl.setText("Scheduling disabled")
            self._next_lbl.setStyleSheet("font-size:11px;color:#555;")
            return
        t = self._time_edit.time().toString("HH:mm")
        if freq_txt == "Custom date":
            d = self._date_edit.date().toString("dd/MM/yyyy")
            self._next_lbl.setText(f"Next run: {d} at {t}")
        elif freq_txt == "Daily":
            self._next_lbl.setText(f"Next run: tomorrow at {t}")
        elif freq_txt == "Weekly":
            d = QDate.currentDate().addDays(7).toString("dd/MM/yyyy")
            self._next_lbl.setText(f"Next run: {d} at {t}")
        elif freq_txt == "Monthly":
            d = QDate.currentDate().addMonths(1).toString("dd/MM/yyyy")
            self._next_lbl.setText(f"Next run: {d} at {t}")
        self._next_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")

    def _save(self):
        cfg = load_settings()
        cfg["schedule"] = {
            "frequency":   self._freq.currentText(),
            "time":        self._time_edit.time().toString("HH:mm"),
            "custom_date": self._date_edit.date().toString("dd/MM/yyyy"),
            "auto_optimize": self._chk_auto.isChecked(),
            "reminder":      self._chk_remind.isChecked(),
        }
        save_settings(cfg)
        from src.core.logger import OzoneLogger
        OzoneLogger.get().ok(
            f"Schedule saved: {cfg['schedule']['frequency']} at {cfg['schedule']['time']}"
        )
        self.accept()
