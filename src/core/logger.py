"""core/logger.py — Thread-safe session logger. Emits Qt signals for live log panel."""

import logging
import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal


LOG_DIR = Path.home() / ".ozonemaster" / "logs"


class LogSignals(QObject):
    entry = Signal(str, str)  # (level, message)  level: info|ok|warn|error


class OzoneLogger:
    """
    Singleton logger. Call OzoneLogger.get() to obtain the instance.
    Writes to file and emits Qt signals for the UI log panel.
    """

    _instance: "OzoneLogger | None" = None

    def __init__(self):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        log_file = LOG_DIR / f"session_{stamp}.log"

        self.signals = LogSignals()
        self._file_logger = logging.getLogger("OzoneMaster")
        self._file_logger.setLevel(logging.DEBUG)
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        self._file_logger.addHandler(fh)

    @classmethod
    def get(cls) -> "OzoneLogger":
        if cls._instance is None:
            cls._instance = OzoneLogger()
        return cls._instance

    def _emit(self, level: str, msg: str):
        self._file_logger.log(
            {"info": logging.INFO, "ok": logging.INFO,
             "warn": logging.WARNING, "error": logging.ERROR}.get(level, logging.INFO),
            msg,
        )
        self.signals.entry.emit(level, msg)

    def info(self, msg: str):  self._emit("info", msg)
    def ok(self, msg: str):    self._emit("ok", msg)
    def warn(self, msg: str):  self._emit("warn", msg)
    def error(self, msg: str): self._emit("error", msg)
