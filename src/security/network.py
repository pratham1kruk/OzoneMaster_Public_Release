"""
security/network.py — Internet connectivity guard.

OzoneMaster is an offline-first app. Internet is only permitted in
Update mode. This module:
  - Checks real connectivity (socket-level, no shell)
  - Provides a guard decorator that blocks network calls in Main mode
  - Monitors connectivity changes and emits Qt signals
"""

from __future__ import annotations

import socket
import functools
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from src.security.admin import PrivilegeState, set_internet
from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Connectivity check  (no shell, no subprocess)
# ─────────────────────────────────────────────

_CHECK_HOST = "8.8.8.8"
_CHECK_PORT = 53
_TIMEOUT    = 3


def is_connected() -> bool:
    """Return True if the host can reach the internet."""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(_TIMEOUT)
        sock.connect((_CHECK_HOST, _CHECK_PORT))
        sock.close()
        return True
    except OSError:
        return False


# ─────────────────────────────────────────────
# Guard decorator
# ─────────────────────────────────────────────

def require_offline(fn: Callable) -> Callable:
    """
    Decorator: raise RuntimeError if internet is enabled when this
    function is called. Use on all optimization / privilege functions.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if PrivilegeState.is_internet_enabled():
            raise RuntimeError(
                f"{fn.__name__} is blocked while internet is active (Main mode only)."
            )
        return fn(*args, **kwargs)
    return wrapper


def require_online(fn: Callable) -> Callable:
    """
    Decorator: raise RuntimeError if internet is disabled when this
    function is called. Use on update / download functions.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not PrivilegeState.is_internet_enabled():
            raise RuntimeError(
                f"{fn.__name__} requires internet (switch to Update mode first)."
            )
        return fn(*args, **kwargs)
    return wrapper


# ─────────────────────────────────────────────
# Connectivity monitor (polls every 10s)
# ─────────────────────────────────────────────

class NetworkMonitorSignals(QObject):
    connectivity_changed = Signal(bool)   # True = now connected


class NetworkMonitor:
    """
    Polls internet connectivity every N seconds and emits a signal
    when status changes. Useful for the status bar indicator.
    """

    def __init__(self, interval_ms: int = 10_000):
        self.signals   = NetworkMonitorSignals()
        self._last     = is_connected()
        self._timer    = QTimer()
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._check)

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def _check(self):
        current = is_connected()
        if current != self._last:
            self._last = current
            log = OzoneLogger.get()
            if current:
                log.warn("Internet connectivity detected — admin privileges revoked")
                set_internet(True)
            else:
                log.info("Internet disconnected")
                set_internet(False)
            self.signals.connectivity_changed.emit(current)
