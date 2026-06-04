"""
security/admin.py — Privilege management with real OS-level enforcement.

REALITY of OS privilege dropping:
  Windows: Once a process is elevated (admin token), you CANNOT drop it
           mid-process. The only real revocation is relaunching as a
           non-elevated process. We handle this by:
             - Tracking a logical "admin allowed" flag per mode
             - Blocking all privileged API calls when flag is off
             - Warning the user clearly

  Linux:   A process running as root CAN drop to a real user via
           os.setresuid() / os.setresgid(). We do this for real.

Session model:
  - MAIN mode   -> admin_allowed=True,  internet_allowed=False
  - UPDATE mode -> admin_allowed=False, internet_allowed=True
                   (Linux: root actually dropped via setresuid)
                   (Windows: all privileged calls software-blocked)

All subprocess calls use shell=False + CREATE_NO_WINDOW on Windows.
"""

from __future__ import annotations

import os
import sys
import subprocess
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from src.utils.platform import is_windows, is_linux
from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Windows no-console flag (0 on Linux — no-op)
# ─────────────────────────────────────────────

_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0


# ─────────────────────────────────────────────
# Session privilege state
# ─────────────────────────────────────────────

class PrivilegeState:
    _admin_allowed:    bool = False
    _internet_allowed: bool = True
    _mode: str = "none"

    @classmethod
    def apply_main_mode(cls):
        cls._admin_allowed    = True
        cls._internet_allowed = False
        cls._mode = "main"
        OzoneLogger.get().ok("Main mode — admin allowed, internet blocked")

    @classmethod
    def apply_update_mode(cls):
        cls._admin_allowed    = False
        cls._internet_allowed = True
        cls._mode = "update"
        log = OzoneLogger.get()
        log.warn("Update mode — admin REVOKED, internet allowed")
        if is_linux():
            _drop_root_linux()
        else:
            log.warn(
                "Windows: OS token cannot be dropped mid-process. "
                "Privileged calls are software-blocked. Restart app to fully drop elevation."
            )

    @classmethod
    def revoke_all(cls):
        cls._admin_allowed    = False
        cls._internet_allowed = False
        cls._mode = "none"

    @classmethod
    def admin_allowed(cls) -> bool:
        return cls._admin_allowed

    @classmethod
    def internet_allowed(cls) -> bool:
        return cls._internet_allowed

    @classmethod
    def mode(cls) -> str:
        return cls._mode


# ─────────────────────────────────────────────
# OS-level detection
# ─────────────────────────────────────────────

def is_elevated() -> bool:
    if is_windows():
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return os.geteuid() == 0


def require_admin() -> bool:
    """True only if OS is elevated AND current mode permits admin."""
    return is_elevated() and PrivilegeState.admin_allowed()


# ─────────────────────────────────────────────
# Linux: real privilege drop
# ─────────────────────────────────────────────

def _drop_root_linux():
    log = OzoneLogger.get()
    if not is_linux() or os.geteuid() != 0:
        return
    sudo_uid = os.environ.get("SUDO_UID")
    sudo_gid = os.environ.get("SUDO_GID")
    if not sudo_uid or not sudo_gid:
        log.warn("SUDO_UID/SUDO_GID not set — run with 'sudo python3 main.py' to enable real drop")
        return
    try:
        uid, gid = int(sudo_uid), int(sudo_gid)
        os.setresgid(gid, gid, gid)
        os.setresuid(uid, uid, uid)
        log.ok(f"Root dropped -> UID {uid} / GID {gid}")
    except (PermissionError, OSError) as e:
        log.error(f"Privilege drop failed: {e}")


# ─────────────────────────────────────────────
# Relaunch helpers
# ─────────────────────────────────────────────

def relaunch_as_admin_windows():
    import ctypes
    script = str(Path(sys.argv[0]).resolve())
    args   = " ".join(f'"{a}"' for a in sys.argv[1:])
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, f'"{script}" {args}', None, 1
    )
    sys.exit(0)


def relaunch_as_sudo_linux():
    args = ["sudo", sys.executable] + sys.argv
    os.execvp("sudo", args)


# ─────────────────────────────────────────────
# Hyper-V management
# ─────────────────────────────────────────────

def hyperv_status() -> tuple[bool, str]:
    if not is_windows():
        return False, "N/A"
    rc, out, _ = _run([
        "powershell", "-NonInteractive", "-Command",
        "(Get-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V).State"
    ], timeout=20)
    state = out.strip() if rc == 0 else "Unknown"
    return state == "Enabled", state


def enable_hyperv() -> tuple[bool, str]:
    if not is_windows():
        return False, "Hyper-V is Windows-only"
    if not require_admin():
        return False, "Admin not active — switch to Main mode first"
    rc, _, err = _run([
        "powershell", "-NonInteractive", "-Command",
        "Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All -NoRestart"
    ], timeout=120)
    if rc == 0:
        OzoneLogger.get().ok("Hyper-V enabled")
        return True, "Hyper-V enabled (reboot may be required)"
    return False, err or "Hyper-V enable failed"


# ─────────────────────────────────────────────
# subprocess helper — no console window on Windows
# ─────────────────────────────────────────────

def _run(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    """
    Run a subprocess without showing a console window on Windows.
    shell=False always. CREATE_NO_WINDOW is 0 on Linux (no-op).
    """
    try:
        r = subprocess.run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_NO_WINDOW,   # ← no PowerShell window flash
        )
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except FileNotFoundError:
        return -1, "", f"Not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return -1, "", "Timed out"
    except Exception as e:
        return -1, "", str(e)


# ─────────────────────────────────────────────
# Qt signals
# ─────────────────────────────────────────────

class PrivilegeSignals(QObject):
    mode_changed     = Signal(str)
    admin_changed    = Signal(bool)
    internet_changed = Signal(bool)


_signals: PrivilegeSignals | None = None


def get_signals() -> PrivilegeSignals:
    global _signals
    if _signals is None:
        _signals = PrivilegeSignals()
    return _signals


def apply_mode(mode: str):
    """Single entry point — call this when mode dialog confirms."""
    if mode == "main":
        PrivilegeState.apply_main_mode()
    else:
        PrivilegeState.apply_update_mode()
    sig = get_signals()
    sig.mode_changed.emit(mode)
    sig.admin_changed.emit(PrivilegeState.admin_allowed())
    sig.internet_changed.emit(PrivilegeState.internet_allowed())


def set_admin(enabled: bool):
    PrivilegeState._admin_allowed = enabled
    get_signals().admin_changed.emit(enabled)


def set_internet(enabled: bool):
    PrivilegeState._internet_allowed = enabled
    get_signals().internet_changed.emit(enabled)
