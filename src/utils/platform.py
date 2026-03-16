"""utils/platform.py — OS and environment detection helpers."""

import sys
import os
import platform


def is_windows() -> bool:
    return sys.platform == "win32"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def os_name() -> str:
    return platform.system()


def is_wsl() -> bool:
    """Detect if running inside WSL itself (not just detecting WSL from Windows)."""
    if not is_linux():
        return False
    try:
        with open("/proc/version", "r") as f:
            return "microsoft" in f.read().lower()
    except OSError:
        return False


def is_admin() -> bool:
    """Return True if the current process has admin/root privileges."""
    if is_windows():
        import ctypes
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    else:
        return os.geteuid() == 0
