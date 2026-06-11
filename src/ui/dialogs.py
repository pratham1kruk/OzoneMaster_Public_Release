"""ui/dialogs.py — All application dialogs.

Fixes applied (2026-05-30):
  • MFADialog: closing the dialog (X button, Alt+F4, Escape) during the
    loading/splash phase now exits the process cleanly instead of blocking
    forever.  A small "Exit app" button is shown so the user always has a
    visible escape hatch.
  • ModeDialog: _exit_app() already called sys.exit(0); that is preserved
    and the recursive-loop guard in _prompt_mode (main_window.py) is matched
    here by returning a clear sentinel when the dialog is dismissed.
  • All subprocess calls keep CREATE_NO_WINDOW on Windows (0 on Linux).
  • No Windows-only path separators — all paths use pathlib.Path.
  • Linux / WSL compatible throughout.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont


# ─────────────────────────────────────────────
# subprocess flag — suppresses CMD/PS windows on Windows; 0 on Linux (no-op)
# ─────────────────────────────────────────────

_NO_WINDOW: int = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


# ─────────────────────────────────────────────
# UI helpers (shared across all dialogs)
# ─────────────────────────────────────────────

def _h(text: str, size: int = 14) -> QLabel:
    lbl = QLabel(text)
    f = lbl.font()
    if f.pointSize() > 0:
        f.setPointSize(size)
    else:
        f.setPixelSize(size + 4)
    f.setWeight(QFont.Weight.Medium)
    lbl.setFont(f)
    lbl.setStyleSheet("color: #e2e2e0;")
    return lbl


def _body(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color: #888884; font-size: 12px; line-height:1.6;")
    return lbl


def _divider() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("color: #2a2a30;")
    return f


def _btn(text: str, primary: bool = False, danger: bool = False, small: bool = False) -> QPushButton:
    b = QPushButton(text)
    padding = "4px 12px" if small else "7px 20px"
    if primary:
        b.setStyleSheet(
            f"background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            f"border-radius:5px;padding:{padding};font-size:12px;"
        )
    elif danger:
        b.setStyleSheet(
            f"background:#3a1010;color:#f07070;border:1px solid #6a2020;"
            f"border-radius:5px;padding:{padding};font-size:12px;"
        )
    else:
        b.setStyleSheet(
            f"background:#222230;color:#c8c8c4;border:1px solid #2e2e3e;"
            f"border-radius:5px;padding:{padding};font-size:12px;"
        )
    return b


def _inp(placeholder: str = "", password: bool = False) -> QLineEdit:
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setMinimumHeight(34)
    if password:
        e.setEchoMode(QLineEdit.EchoMode.Password)
    return e


def _status(text: str, ok: bool | None = None) -> QLabel:
    lbl = QLabel(text)
    colour = "#1D9E75" if ok is True else "#dc3545" if ok is False else "#888884"
    lbl.setStyleSheet(f"font-size:11px;color:{colour};")
    return lbl


# ═══════════════════════════════════════════════════════════════
# 1. MFA LOGIN DIALOG
#
# Design intent
# ─────────────
# • Must be shown before the main window is usable.
# • Valid credentials → accept() → startup continues.
# • User closes dialog (X / Alt+F4 / Escape / "Exit app" button)
#   → the entire process exits cleanly.
#
# Bug that was fixed
# ──────────────────
# The previous version had:
#   def reject(self): pass          ← silently swallowed every close attempt
#   def closeEvent(self, e): e.ignore()
#
# This made it impossible to quit the app during the loading screen —
# the window wouldn't close and the process kept running.
#
# Fix
# ───
# • reject() / closeEvent() now call _quit_app(), which stops any timers,
#   calls QApplication.quit(), and then os._exit(0) as a hard fallback so
#   the process cannot linger.
# • An "Exit app" button is shown so the user always has a *visible*
#   escape hatch (not just a hidden keyboard shortcut).
# • The frameless flag is removed: title-bar decorations restore the
#   standard OS close button, which users expect to work.
# ═══════════════════════════════════════════════════════════════

class MFADialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OzoneMaster — Login")
        self.setMinimumWidth(380)
        # NOTE: FramelessWindowHint removed — restores the OS close button
        # so users can see and use it.  The splash overlay still looks fine
        # because the dialog appears centred over it.
        self.setWindowFlags(Qt.WindowType.Dialog)

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 32, 32, 24)
        root.setSpacing(14)

        root.addWidget(_h("🔒  Login to OzoneMaster", 15))
        root.addWidget(_body(
            "Enter your credentials to continue.  "
            "Close this window or click 'Exit app' to quit."
        ))
        root.addWidget(_divider())

        form = QFormLayout()
        form.setSpacing(10)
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

        # Button row: Exit on the left, Login on the right
        row = QHBoxLayout()
        self._exit_btn = _btn("Exit app")
        self._exit_btn.setToolTip("Quit OzoneMaster without logging in")
        self._exit_btn.clicked.connect(self._quit_app)
        row.addWidget(self._exit_btn)
        row.addStretch()

        self._login_btn = _btn("Login", primary=True)
        self._login_btn.clicked.connect(self._attempt)
        self._pass.returnPressed.connect(self._attempt)
        self._totp.returnPressed.connect(self._attempt)
        row.addWidget(self._login_btn)
        root.addLayout(row)

        # Pre-fill username from stored credentials
        try:
            from src.security.mfa import load_credentials
            c = load_credentials()
            if c and c.get("username"):
                self._user.setText(c["username"])
                self._pass.setFocus()
        except Exception:
            pass

    # ── helpers ──────────────────────────────────────────────

    def _strip_non_digits(self, t: str):
        clean = "".join(c for c in t if c.isdigit())
        if clean != t:
            self._totp.setText(clean)

    def _attempt(self):
        from src.security.mfa import authenticate, Session
        u = self._user.text().strip()
        p = self._pass.text()
        t = self._totp.text().strip()
        if not u or not p or not t:
            self._err.setText("All three fields are required.")
            return
        self._login_btn.setEnabled(False)
        self._login_btn.setText("Verifying…")
        self._err.setText("")
        ok, reason = authenticate(u, p, t)
        if ok:
            Session.login(u)
            self.accept()
        else:
            self._err.setText(f"✗  {reason}")
            self._totp.clear()
            self._totp.setFocus()
            self._login_btn.setEnabled(True)
            self._login_btn.setText("Login")

    def _quit_app(self):
        """
        Exit the entire process.

        Called from:
          • "Exit app" button
          • reject()  (Escape key)
          • closeEvent()  (window X button / Alt+F4 / Wayland compositor close)

        Steps:
          1. Accept the dialog so exec() returns (unblocks the call stack).
          2. QApplication.quit() — schedules a clean event-loop exit.
          3. os._exit(0) — hard exit in case the event loop is not running yet
             (e.g. during first-run wizard before app.exec() was called).
        """
        import os as _os
        # Mark as rejected so run_login() correctly returns False
        self.done(QDialog.DialogCode.Rejected)
        app = QApplication.instance()
        if app:
            app.quit()
        _os._exit(0)

    # ── Qt overrides ─────────────────────────────────────────

    def reject(self):
        """Escape key or programmatic reject → exit the app."""
        self._quit_app()

    def closeEvent(self, event):
        """
        Window X button, Alt+F4, or compositor close signal.
        We accept the event so the OS does not think the window is stuck,
        then immediately exit the process.
        """
        event.accept()
        self._quit_app()

    # ── class method ─────────────────────────────────────────

    @classmethod
    def run_login(cls, parent=None) -> bool:
        """
        Show the login dialog if the session is not already authenticated.

        Returns True  → login succeeded (or credentials not set up yet).
        Returns False → should never happen now because _quit_app() exits
                        the process; kept for API compatibility.
        """
        from src.security.mfa import Session, credentials_exist
        if Session.is_authenticated():
            return True
        if not credentials_exist():
            return True   # first-run wizard handles setup
        dlg = cls(parent)
        return dlg.exec() == QDialog.DialogCode.Accepted


# ═══════════════════════════════════════════════════════════════
# 2. MODE DIALOG
#
# Shown AFTER login, BEFORE the main window is usable.
# Actively disables / enables internet via OS commands.
# Actively revokes / grants the admin flag.
# "Continue" stays locked until the OS state matches the chosen mode.
# No default — the user must consciously pick.
#
# Close / Escape → _exit_app() → sys.exit(0) (same behaviour as before,
# now consistent with MFADialog's _quit_app).
# ═══════════════════════════════════════════════════════════════

class ModeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OzoneMaster — Select mode")
        self.setMinimumWidth(440)
        # Keep frameless for the mode dialog — it has an explicit "Exit app"
        # button so the user is not left without an escape route.
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)

        self._mode = ""   # empty = not yet chosen

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 32, 32, 24)
        root.setSpacing(14)

        root.addWidget(_h("Select operating mode", 15))
        root.addWidget(_body(
            "Choose a mode before using the app.  "
            "You must actively confirm each condition — nothing is assumed."
        ))
        root.addWidget(_divider())

        tabs = QTabWidget()
        tabs.setStyleSheet(
            "QTabBar::tab{padding:7px 22px;font-size:12px;}"
            "QTabBar::tab:selected{color:#7ab4f8;border-bottom:2px solid #7ab4f8;}"
        )

        # ── Main mode tab ─────────────────────────────────────
        main_w = QWidget()
        ml = QVBoxLayout(main_w)
        ml.setSpacing(12)
        ml.addWidget(_body(
            "Main mode: internet OFF, admin/sudo active.\n"
            "Required for scanning and optimizing virtual disks."
        ))

        ir = QHBoxLayout()
        ir.setSpacing(10)
        self._btn_off = QPushButton("Disable internet now")
        self._btn_off.setFixedWidth(180)
        self._btn_off.setStyleSheet(
            "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            "border-radius:5px;padding:6px 12px;font-size:12px;"
        )
        self._btn_off.clicked.connect(self._do_disable_inet)
        self._inet_lbl = QLabel("● Checking…")
        self._inet_lbl.setStyleSheet("font-size:11px;color:#888;")
        ir.addWidget(self._btn_off)
        ir.addWidget(self._inet_lbl)
        ir.addStretch()
        ml.addLayout(ir)

        ar = QHBoxLayout()
        ar.setSpacing(10)
        al = QLabel("Admin / sudo status:")
        al.setStyleSheet("font-size:12px;color:#c0c0bc;")
        self._admin_lbl = QLabel("● Checking…")
        self._admin_lbl.setStyleSheet("font-size:11px;color:#888;")
        ar.addWidget(al)
        ar.addStretch()
        ar.addWidget(self._admin_lbl)
        ml.addLayout(ar)

        self._main_hint = QLabel("")
        self._main_hint.setWordWrap(True)
        self._main_hint.setStyleSheet("font-size:11px;color:#E59F00;")
        ml.addWidget(self._main_hint)
        ml.addStretch()
        tabs.addTab(main_w, "Main mode")

        # ── Update mode tab ───────────────────────────────────
        upd_w = QWidget()
        ul = QVBoxLayout(upd_w)
        ul.setSpacing(12)
        ul.addWidget(_body(
            "Update mode: internet ON, admin revoked.\n"
            "Only for checking / downloading updates.  "
            "Scan and optimize are blocked."
        ))

        er = QHBoxLayout()
        er.setSpacing(10)
        self._btn_on = QPushButton("Enable internet")
        self._btn_on.setFixedWidth(160)
        self._btn_on.setStyleSheet(
            "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            "border-radius:5px;padding:8px 14px;font-size:12px;font-weight:500;"
        )
        self._btn_on.clicked.connect(self._do_enable_inet)
        self._upd_lbl = QLabel("● Checking…")
        self._upd_lbl.setStyleSheet("font-size:11px;color:#888;")
        er.addWidget(self._btn_on)
        er.addWidget(self._upd_lbl)
        er.addStretch()
        ul.addLayout(er)

        self._upd_hint = QLabel(
            "If internet is already on, 'Confirm mode' will activate below.\n"
            "If it was disabled by Main mode, click 'Enable internet' first."
        )
        self._upd_hint.setWordWrap(True)
        self._upd_hint.setStyleSheet("font-size:11px;color:#555;")
        ul.addWidget(self._upd_hint)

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

        self._exit_btn = _btn("Exit app")
        self._exit_btn.setToolTip("Close OzoneMaster without selecting a mode")
        self._exit_btn.clicked.connect(self._exit_app)

        foot = QHBoxLayout()
        foot.addWidget(self._exit_btn)
        foot.addStretch()
        foot.addWidget(self._cont)
        root.addLayout(foot)

        # Poll every 1.5 s so the status labels stay current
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

        if elevated:
            self._admin_lbl.setText("✓ Elevated (admin/sudo)")
            self._admin_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
        else:
            self._admin_lbl.setText("✗ Not elevated — restart as admin/sudo")
            self._admin_lbl.setStyleSheet("font-size:11px;color:#dc3545;")

        if elevated and sys.platform == "win32":
            self._revoke_lbl.setText(
                "ℹ Windows: Admin token will be software-blocked (OS limitation — "
                "restart without 'Run as administrator' to fully drop elevation)."
            )
        elif elevated:
            self._revoke_lbl.setText(
                "✓ Linux: Root will be fully dropped (setresuid) when you confirm."
            )
        else:
            self._revoke_lbl.setText("No elevation to revoke.")

        if tab == 0:
            hints = []
            if connected:
                hints.append("Turn off internet using the button above.")
            if not elevated:
                hints.append("Restart with admin/sudo privileges.")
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
        self._btn_on.setText("Enable internet")
        self._refresh()

    def _confirm(self):
        from src.security.admin import apply_mode
        mode = "main" if self._tabs.currentIndex() == 0 else "update"
        apply_mode(mode)
        self._mode = mode
        self._timer.stop()
        self.accept()

    def selected_mode(self) -> str:
        return self._mode

    def _exit_app(self):
        """User chose to exit rather than pick a mode."""
        self._timer.stop()
        self._mode = ""
        self.done(QDialog.DialogCode.Rejected)
        sys.exit(0)

    # Cannot be silently dismissed — either confirm a mode or exit
    def reject(self):
        self._exit_app()

    def closeEvent(self, event):
        self._timer.stop()
        super().closeEvent(event)


# ─────────────────────────────────────────────
# OS internet helpers
# ─────────────────────────────────────────────

def _run_cmd(cmd: list[str], timeout: int = 15) -> tuple[int, str]:
    """Run a subprocess silently. Returns (returncode, stderr)."""
    try:
        r = subprocess.run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        return r.returncode, r.stderr.strip()
    except Exception as exc:
        return -1, str(exc)


def _disable_internet_os() -> tuple[bool, str]:
    """Disable all non-loopback network adapters."""
    if sys.platform == "win32":
        rc, err = _run_cmd([
            "powershell", "-NonInteractive", "-Command",
            "Get-NetAdapter | Where-Object {$_.Status -eq 'Up' -and "
            "$_.Name -notmatch 'Loopback'} | Disable-NetAdapter -Confirm:$false",
        ])
        return rc == 0, err
    else:
        # Linux / WSL: bring down non-loopback, non-virtual interfaces
        try:
            res = subprocess.run(
                ["ip", "-o", "link", "show", "up"],
                shell=False, capture_output=True, text=True, timeout=5
            )
            for line in res.stdout.splitlines():
                name = line.split(":")[1].strip().split("@")[0]
                if name not in ("lo",) and not name.startswith(
                    ("veth", "docker", "br-", "virbr", "tun", "tap")
                ):
                    subprocess.run(
                        ["ip", "link", "set", name, "down"],
                        shell=False, capture_output=True, timeout=5,
                    )
            return True, ""
        except Exception as exc:
            return False, str(exc)


def _enable_internet_os() -> tuple[bool, str]:
    """Re-enable all non-loopback network adapters."""
    if sys.platform == "win32":
        rc, err = _run_cmd([
            "powershell", "-NonInteractive", "-Command",
            "Get-NetAdapter | Where-Object {$_.Status -eq 'Disabled'} | "
            "Enable-NetAdapter -Confirm:$false",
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
                    if name not in ("lo",) and not name.startswith(
                        ("veth", "docker", "br-", "virbr", "tun", "tap")
                    ):
                        subprocess.run(
                            ["ip", "link", "set", name, "up"],
                            shell=False, capture_output=True, timeout=5,
                        )
            return True, ""
        except Exception as exc:
            return False, str(exc)


# ═══════════════════════════════════════════════════════════════
# 3. SETTINGS DIALOG
#    Persists to ~/.ozonemaster/settings.json
#    Uses Path() everywhere — no Windows-only separators.
# ═══════════════════════════════════════════════════════════════

SETTINGS_PATH = Path.home() / ".ozonemaster" / "settings.json"


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {
            "auto_detect_envs":  True,
            "auto_shutdown_envs": False,
            "enable_hyperv":     False,
            "default_mode":      "",   # empty = always ask
            "version":           "free",
        }


def save_settings(s: dict):
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(s, indent=2), encoding="utf-8")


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

        from src.security.admin import is_elevated, PrivilegeState
        elevated   = is_elevated()
        mode       = PrivilegeState.mode()
        admin_active = PrivilegeState.admin_allowed()

        pl.addWidget(_status(
            f"OS elevation: {'✓ Elevated (admin/sudo)' if elevated else '✗ Not elevated'}",
            ok=elevated,
        ))
        pl.addWidget(_status(
            f"Mode: {mode if mode != 'none' else 'not set'}",
            ok=(mode == "main"),
        ))
        pl.addWidget(_status(
            f"Admin flag: {'✓ Allowed' if admin_active else '✗ Revoked'}",
            ok=admin_active,
        ))

        if sys.platform == "win32" and elevated and not admin_active:
            pl.addWidget(_body(
                "ℹ Windows: OS token is elevated but mode has revoked the admin flag.  "
                "Restart without 'Run as administrator' to fully drop elevation."
            ))

        root.addWidget(priv)

        # ── Environment group ─────────────────────────────────
        env = QGroupBox("Virtual environments")
        env.setStyleSheet(priv.styleSheet())
        el = QVBoxLayout(env)
        self._chk_detect = QCheckBox(
            "Auto-detect WSL / Docker / VMware / VirtualBox"
        )
        self._chk_detect.setChecked(self._cfg.get("auto_detect_envs", True))
        self._chk_shutdown = QCheckBox(
            "Auto-shutdown detected environments before scan"
        )
        self._chk_shutdown.setChecked(self._cfg.get("auto_shutdown_envs", False))
        self._chk_hyperv = QCheckBox(
            "Enable Hyper-V (Windows — requires reboot)"
        )
        self._chk_hyperv.setChecked(self._cfg.get("enable_hyperv", False))
        # Hyper-V only relevant on Windows
        self._chk_hyperv.setVisible(sys.platform == "win32")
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
        dm_row.addWidget(self._combo_mode)
        dm_row.addStretch()
        root.addLayout(dm_row)

        # ── Version / Pro ─────────────────────────────────────
        ver_grp = QGroupBox("Version")
        ver_grp.setStyleSheet(priv.styleSheet())
        vl = QVBoxLayout(ver_grp)

        current_version = self._cfg.get("version", "free")
        self._is_pro_now = current_version == "pro"

        vl.addWidget(_status(
            f"Current version: "
            f"{'✓ Pro — all formats unlocked' if self._is_pro_now else 'Free — .vhd / .vhdx / WSL / Docker only'}",
            ok=self._is_pro_now,
        ))

        if not self._is_pro_now:
            vl.addWidget(_body(
                "Pro unlocks: .vmdk (VMware), .vdi (VirtualBox), .qcow2 (QEMU/KVM)\n"
                "Enable trial mode below to test Pro features."
            ))
            self._chk_pro_trial = QCheckBox(
                "🧪  Enable Pro trial (for testing — all formats unlocked)"
            )
            self._chk_pro_trial.setChecked(False)
            self._chk_pro_trial.setStyleSheet(
                "color:#E59F00;font-size:12px;font-weight:500;"
            )
            vl.addWidget(self._chk_pro_trial)
        else:
            vl.addWidget(_body(
                "Pro features active — .vmdk / .vdi / .qcow2 scan and optimize enabled."
            ))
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
        row.addWidget(b_cancel)
        row.addWidget(b_save)
        root.addLayout(row)

    def _save(self):
        from src.core.logger import OzoneLogger
        log = OzoneLogger.get()

        mode_map = {0: "", 1: "main", 2: "update"}
        self._cfg["auto_detect_envs"]   = self._chk_detect.isChecked()
        self._cfg["auto_shutdown_envs"] = self._chk_shutdown.isChecked()
        self._cfg["enable_hyperv"]      = (
            self._chk_hyperv.isChecked() if sys.platform == "win32" else False
        )
        self._cfg["default_mode"] = mode_map[self._combo_mode.currentIndex()]

        trial_checked = self._chk_pro_trial.isChecked()
        old_version   = self._cfg.get("version", "free")

        if self._is_pro_now:
            self._cfg["version"] = "free" if trial_checked else "pro"
        else:
            self._cfg["version"] = "pro" if trial_checked else "free"

        new_version = self._cfg["version"]
        save_settings(self._cfg)

        # Apply Hyper-V only on Windows in Main mode
        if sys.platform == "win32" and self._chk_hyperv.isChecked():
            from src.security.admin import enable_hyperv, require_admin
            if require_admin():
                enable_hyperv()

        if new_version != old_version:
            log.ok(
                f"Version changed: {old_version.upper()} → {new_version.upper()}.  "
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
# 4. REMAINING DIALOGS (unchanged logic, Linux-compatible)
# ═══════════════════════════════════════════════════════════════

class OptimizeWarningDialog(QDialog):
    def __init__(self, disk_names: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Start optimization")
        self.setMinimumWidth(380)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20)
        root.setSpacing(12)
        root.addWidget(_h("⚡  Start optimization?"))
        names = "\n  • ".join(disk_names)
        root.addWidget(_body(
            f"Disks to optimize:\n  • {names}\n\n"
            "⚠  Once started this CANNOT be stopped.\n"
            "Interrupting may corrupt your virtual disk files.\n"
            "Do NOT close the application until complete."
        ))
        row = QHBoxLayout()
        row.addStretch()
        bc = _btn("Cancel")
        bc.clicked.connect(self.reject)
        row.addWidget(bc)
        bp = _btn("Proceed", danger=True)
        bp.clicked.connect(self.accept)
        row.addWidget(bp)
        root.addLayout(row)


class EnvShutdownDialog(QDialog):
    def __init__(self, envs: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Running environments detected")
        self.setMinimumWidth(380)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20)
        root.setSpacing(12)
        root.addWidget(_h("⚠  Active environments detected"))
        root.addWidget(_body(
            f"Running: {', '.join(envs)}\n\n"
            "Optimizing while these are active may corrupt their disk files.\n"
            "Save your work before proceeding."
        ))
        row = QHBoxLayout()
        row.addStretch()
        bc = _btn("Cancel")
        bc.clicked.connect(self.reject)
        row.addWidget(bc)
        bp = _btn("Shut down and continue", primary=True)
        bp.clicked.connect(self.accept)
        row.addWidget(bp)
        root.addLayout(row)


class ScheduleDialog(QDialog):
    """
    Auto scan/optimize schedule dialog.
    Separate from ReminderDialog — this controls actual automated execution.

    Saved to settings.json under "schedule":
      {
        "frequency":     "Daily" | "Weekly" | "Monthly" | "Custom date" | "Disabled",
        "time":          "02:00",
        "timezone":      "IST" | "UTC",
        "custom_date":   "dd/MM/yyyy",
        "auto_scan":     true,
        "auto_optimize": false,
        "warn_minutes":  5,
        "disk_paths":    [...],
        "next_run_at":   "2026-06-12T20:30:00+00:00",  ← always UTC ISO
        "last_run_at":   "...",
        "last_run_ok":   true,
      }
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Auto scan / optimize")
        self.setMinimumWidth(500)
        self.setStyleSheet("QDialog{background:#1a1a1e;}")

        from PySide6.QtWidgets import (
            QDateEdit, QTimeEdit, QSpinBox, QListWidget,
            QFileDialog, QAbstractItemView, QRadioButton, QButtonGroup,
        )
        from PySide6.QtCore import QDate, QTime
        from datetime import timedelta

        cfg   = load_settings()
        sched = cfg.get("schedule", {})

        _IST_OFFSET = timedelta(hours=5, minutes=30)

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20)
        root.setSpacing(14)
        root.addWidget(_h("⚙  Auto scan / optimize"))
        root.addWidget(_body(
            "Configure automated disk scans and optimization. "
            "The app will switch to Main mode, run the selected tasks, "
            "then return to Update mode automatically."
        ))
        root.addWidget(_divider())

        # ── Frequency ─────────────────────────────────────────
        freq_row = QHBoxLayout()
        fl = QLabel("Frequency:")
        fl.setStyleSheet("font-size:12px;color:#c0c0bc;min-width:120px;")
        self._freq = QComboBox()
        self._freq.addItems(["Disabled", "Daily", "Weekly", "Monthly", "Custom date"])
        saved_freq = sched.get("frequency", "Disabled")
        self._freq.setCurrentText(saved_freq)
        freq_row.addWidget(fl)
        freq_row.addWidget(self._freq)
        freq_row.addStretch()
        root.addLayout(freq_row)

        # ── Time ──────────────────────────────────────────────
        time_row = QHBoxLayout()
        tl = QLabel("Run at:")
        tl.setStyleSheet("font-size:12px;color:#c0c0bc;min-width:120px;")
        self._time_edit = QTimeEdit()
        self._time_edit.setDisplayFormat("HH:mm")
        saved_time = sched.get("time", "02:00")
        self._time_edit.setTime(QTime.fromString(saved_time, "HH:mm"))
        time_row.addWidget(tl)
        time_row.addWidget(self._time_edit)
        time_row.addStretch()
        root.addLayout(time_row)

        # ── Timezone ──────────────────────────────────────────
        tz_row = QHBoxLayout()
        tzl = QLabel("Timezone:")
        tzl.setStyleSheet("font-size:12px;color:#c0c0bc;min-width:120px;")
        self._tz_ist = QRadioButton("IST (India +05:30)")
        self._tz_utc = QRadioButton("UTC")
        self._tz_ist.setStyleSheet("font-size:12px;color:#c0c0bc;")
        self._tz_utc.setStyleSheet("font-size:12px;color:#c0c0bc;")
        _tz_bg = QButtonGroup(self)
        _tz_bg.addButton(self._tz_ist)
        _tz_bg.addButton(self._tz_utc)
        if sched.get("timezone", "IST") == "IST":
            self._tz_ist.setChecked(True)
        else:
            self._tz_utc.setChecked(True)
        tz_row.addWidget(tzl)
        tz_row.addWidget(self._tz_ist)
        tz_row.addWidget(self._tz_utc)
        tz_row.addStretch()
        root.addLayout(tz_row)

        # ── Custom date ───────────────────────────────────────
        self._date_widget = QWidget()
        dl = QHBoxLayout(self._date_widget)
        dl.setContentsMargins(0, 0, 0, 0)
        date_lbl = QLabel("Run on date:")
        date_lbl.setStyleSheet("font-size:12px;color:#c0c0bc;min-width:120px;")
        self._date_edit = QDateEdit()
        self._date_edit.setDisplayFormat("dd/MM/yyyy")
        self._date_edit.setCalendarPopup(True)
        self._date_edit.setMinimumDate(QDate.currentDate())
        saved_date = sched.get("custom_date", "")
        if saved_date:
            self._date_edit.setDate(QDate.fromString(saved_date, "dd/MM/yyyy"))
        else:
            self._date_edit.setDate(QDate.currentDate().addDays(7))
        dl.addWidget(date_lbl)
        dl.addWidget(self._date_edit)
        dl.addStretch()
        idx = self._freq.findText(saved_freq)
        self._date_widget.setVisible(saved_freq == "Custom date")
        root.addWidget(self._date_widget)
        self._freq.currentIndexChanged.connect(
            lambda _: self._date_widget.setVisible(self._freq.currentText() == "Custom date")
        )

        root.addWidget(_divider())

        # ── Disk paths ────────────────────────────────────────
        root.addWidget(_body("Disks to scan/optimize:"))
        from PySide6.QtWidgets import QListWidget, QAbstractItemView
        self._disk_list = QListWidget()
        self._disk_list.setFixedHeight(90)
        self._disk_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._disk_list.setStyleSheet(
            "QListWidget{background:#111114;border:1px solid #2e2e3e;"
            "border-radius:4px;font-size:11px;color:#c0c0bc;}"
        )
        for p in sched.get("disk_paths", []):
            self._disk_list.addItem(p)
        root.addWidget(self._disk_list)

        disk_btn_row = QHBoxLayout()
        btn_add = _btn("+ Add disk", small=True)
        btn_add.clicked.connect(self._add_disk)
        btn_rem = _btn("− Remove selected", small=True)
        btn_rem.clicked.connect(self._remove_disk)
        disk_btn_row.addWidget(btn_add)
        disk_btn_row.addWidget(btn_rem)
        disk_btn_row.addStretch()
        root.addLayout(disk_btn_row)

        root.addWidget(_divider())

        # ── Task options ──────────────────────────────────────
        self._chk_scan = QCheckBox("Auto-scan disks")
        self._chk_scan.setChecked(sched.get("auto_scan", True))
        self._chk_optimize = QCheckBox("Auto-optimize after scan")
        self._chk_optimize.setChecked(sched.get("auto_optimize", False))
        self._chk_remind = QCheckBox("Show warning notification before running")
        self._chk_remind.setChecked(sched.get("reminder", True))
        root.addWidget(self._chk_scan)
        root.addWidget(self._chk_optimize)
        root.addWidget(self._chk_remind)

        # ── Warning timer ─────────────────────────────────────
        warn_row = QHBoxLayout()
        wl = QLabel("Warn me:")
        wl.setStyleSheet("font-size:12px;color:#c0c0bc;min-width:120px;")
        from PySide6.QtWidgets import QSpinBox
        self._warn_spin = QSpinBox()
        self._warn_spin.setRange(1, 60)
        self._warn_spin.setValue(sched.get("warn_minutes", 5))
        self._warn_spin.setSuffix(" minutes before")
        warn_row.addWidget(wl)
        warn_row.addWidget(self._warn_spin)
        warn_row.addStretch()
        root.addLayout(warn_row)

        # ── Background running ────────────────────────────────
        root.addWidget(_divider())
        self._chk_bg = QCheckBox("Run in background (required for auto-execution)")
        self._chk_bg.setChecked(cfg.get("background_running", False))
        self._chk_bg.setStyleSheet("font-size:12px;color:#7ab4f8;")
        root.addWidget(self._chk_bg)

        # ── Next run preview ──────────────────────────────────
        self._next_lbl = QLabel("")
        self._next_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
        root.addWidget(self._next_lbl)
        self._update_preview()
        self._freq.currentIndexChanged.connect(lambda _: self._update_preview())
        self._time_edit.timeChanged.connect(lambda _: self._update_preview())
        self._tz_ist.toggled.connect(lambda _: self._update_preview())

        # ── Buttons ───────────────────────────────────────────
        btn_row = QHBoxLayout()
        btn_cancel_sched = _btn("Cancel schedule", danger=True)
        btn_cancel_sched.clicked.connect(self._cancel_schedule)
        btn_close = _btn("Cancel")
        btn_close.clicked.connect(self.reject)
        btn_save = _btn("Save", primary=True)
        btn_save.clicked.connect(self._save)
        btn_row.addWidget(btn_cancel_sched)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        btn_row.addWidget(btn_save)
        root.addLayout(btn_row)

    def _tz(self) -> str:
        return "IST" if self._tz_ist.isChecked() else "UTC"

    def _update_preview(self):
        freq = self._freq.currentText()
        if freq == "Disabled":
            self._next_lbl.setText("Auto-execution disabled")
            self._next_lbl.setStyleSheet("font-size:11px;color:#555;")
            return
        t  = self._time_edit.time().toString("HH:mm")
        tz = self._tz()
        if freq == "Custom date":
            d = self._date_edit.date().toString("dd/MM/yyyy")
            self._next_lbl.setText(f"Next run: {d} at {t} {tz}")
        else:
            self._next_lbl.setText(f"Next run: {freq} at {t} {tz}")
        self._next_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")

    def _add_disk(self):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(
            self, "Select virtual disk", "",
            "Virtual Disks (*.vhd *.vhdx *.vmdk *.vdi *.qcow2);;All files (*)"
        )
        if path:
            self._disk_list.addItem(path)

    def _remove_disk(self):
        for item in self._disk_list.selectedItems():
            self._disk_list.takeItem(self._disk_list.row(item))

    def _cancel_schedule(self):
        """Disable the schedule entirely."""
        from PySide6.QtWidgets import QMessageBox
        reply = QMessageBox.question(
            self, "Cancel schedule",
            "Cancel the auto scan/optimize schedule?\n\nThis will disable all scheduled runs.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            cfg = load_settings()
            cfg["schedule"] = {"frequency": "Disabled"}
            save_settings(cfg)
            from src.core.logger import OzoneLogger
            OzoneLogger.get().info("Schedule cancelled")
            self.accept()

    def _to_utc_iso(self, time_str: str, tz: str) -> str | None:
        """Convert HH:MM in given tz to UTC ISO for next occurrence."""
        from datetime import datetime, timezone, timedelta
        try:
            h, m = map(int, time_str.split(":"))
            now  = datetime.now(timezone.utc).replace(second=0, microsecond=0)
            local = now.replace(hour=h, minute=m)
            if tz == "IST":
                local = local - timedelta(hours=5, minutes=30)
            if local <= now:
                local += timedelta(days=1)
            return local.isoformat()
        except Exception:
            return None

    def _save(self):
        from src.core.logger import OzoneLogger
        cfg  = load_settings()
        t    = self._time_edit.time().toString("HH:mm")
        tz   = self._tz()
        freq = self._freq.currentText()

        disk_paths = [
            self._disk_list.item(i).text()
            for i in range(self._disk_list.count())
        ]

        # Compute next_run_at in UTC
        next_run_utc = None
        if freq != "Disabled":
            if freq == "Custom date":
                from src.core.scheduler import _compute_next_run
                sched_tmp = {
                    "frequency":   freq,
                    "time":        t,
                    "custom_date": self._date_edit.date().toString("dd/MM/yyyy"),
                }
                from src.core.scheduler import _compute_next_run
                dt = _compute_next_run(sched_tmp)
                if dt:
                    next_run_utc = dt.isoformat()
            else:
                next_run_utc = self._to_utc_iso(t, tz)

        cfg["schedule"] = {
            "frequency":     freq,
            "time":          t,
            "timezone":      tz,
            "custom_date":   self._date_edit.date().toString("dd/MM/yyyy"),
            "auto_scan":     self._chk_scan.isChecked(),
            "auto_optimize": self._chk_optimize.isChecked(),
            "reminder":      self._chk_remind.isChecked(),
            "warn_minutes":  self._warn_spin.value(),
            "disk_paths":    disk_paths,
            "next_run_at":   next_run_utc,
            "last_run_at":   cfg.get("schedule", {}).get("last_run_at"),
            "last_run_ok":   cfg.get("schedule", {}).get("last_run_ok"),
        }
        cfg["background_running"] = self._chk_bg.isChecked()
        save_settings(cfg)

        OzoneLogger.get().ok(f"Schedule saved: {freq} at {t} {tz}")
        self.accept()