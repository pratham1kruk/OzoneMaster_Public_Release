"""
core/history.py — Persistent optimization history using SQLite.

Schema:
  sessions   — one row per app launch
  scans      — one row per disk scanned
  operations — one row per optimization run (linked to a scan)

All reads/writes are synchronous but fast (local SQLite).
Provides a QAbstractTableModel so the history dialog can use a QTableView directly.
"""

from __future__ import annotations

import sqlite3
import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex

from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Database path
# ─────────────────────────────────────────────

DB_PATH = Path.home() / ".ozonemaster" / "history.db"


# ─────────────────────────────────────────────
# Schema & connection
# ─────────────────────────────────────────────

_CREATE_SESSIONS = """
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT    NOT NULL,
    platform   TEXT,
    version    TEXT
);
"""

_CREATE_SCANS = """
CREATE TABLE IF NOT EXISTS scans (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id     INTEGER REFERENCES sessions(id),
    scanned_at     TEXT    NOT NULL,
    disk_path      TEXT    NOT NULL,
    disk_name      TEXT    NOT NULL,
    disk_ext       TEXT,
    actual_gb      REAL,
    virtual_gb     REAL,
    reclaimable_gb REAL,
    backend        TEXT,
    error          TEXT
);
"""

_CREATE_OPERATIONS = """
CREATE TABLE IF NOT EXISTS operations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id        INTEGER REFERENCES scans(id),
    session_id     INTEGER REFERENCES sessions(id),
    operated_at    TEXT    NOT NULL,
    disk_path      TEXT    NOT NULL,
    disk_name      TEXT    NOT NULL,
    size_before_gb REAL,
    size_after_gb  REAL,
    saved_gb       REAL,
    backend        TEXT,
    ok             INTEGER,
    message        TEXT
);
"""


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db():
    """Create tables if they don't exist."""
    with _connect() as conn:
        conn.execute(_CREATE_SESSIONS)
        conn.execute(_CREATE_SCANS)
        conn.execute(_CREATE_OPERATIONS)
    OzoneLogger.get().info("History database ready")


# ─────────────────────────────────────────────
# Session tracking
# ─────────────────────────────────────────────

_current_session_id: int | None = None


def start_session(platform: str = "", version: str = "") -> int:
    """Record a new app session and return its ID."""
    global _current_session_id
    now = _now()
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO sessions (started_at, platform, version) VALUES (?,?,?)",
            (now, platform, version),
        )
        _current_session_id = cur.lastrowid
    return _current_session_id


def current_session_id() -> int | None:
    return _current_session_id


# ─────────────────────────────────────────────
# Scan history
# ─────────────────────────────────────────────

def record_scan(
    disk_path: str,
    disk_name: str,
    disk_ext: str,
    actual_gb: float,
    virtual_gb: float,
    reclaimable_gb: float,
    backend: str,
    error: str = "",
) -> int:
    """Insert a scan record and return its ID."""
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO scans
               (session_id, scanned_at, disk_path, disk_name, disk_ext,
                actual_gb, virtual_gb, reclaimable_gb, backend, error)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                _current_session_id, _now(),
                disk_path, disk_name, disk_ext,
                round(actual_gb, 3), round(virtual_gb, 3), round(reclaimable_gb, 3),
                backend, error,
            ),
        )
        return cur.lastrowid


def record_scan_from_result(result) -> int:
    """Convenience wrapper that accepts a ScanResult dataclass."""
    return record_scan(
        disk_path=result.path,
        disk_name=result.name,
        disk_ext=result.ext,
        actual_gb=result.actual_gb,
        virtual_gb=result.virtual_gb,
        reclaimable_gb=result.reclaimable_gb,
        backend=result.backend,
        error=result.error,
    )


# ─────────────────────────────────────────────
# Optimization history
# ─────────────────────────────────────────────

def record_operation(
    disk_path: str,
    disk_name: str,
    size_before_gb: float,
    size_after_gb: float,
    saved_gb: float,
    backend: str,
    ok: bool,
    message: str = "",
    scan_id: int | None = None,
) -> int:
    """Insert an optimization record and return its ID."""
    with _connect() as conn:
        cur = conn.execute(
            """INSERT INTO operations
               (scan_id, session_id, operated_at, disk_path, disk_name,
                size_before_gb, size_after_gb, saved_gb, backend, ok, message)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                scan_id, _current_session_id, _now(),
                disk_path, disk_name,
                round(size_before_gb, 3), round(size_after_gb, 3), round(saved_gb, 3),
                backend, int(ok), message,
            ),
        )
        return cur.lastrowid


def record_operation_from_result(result, scan_id: int | None = None) -> int:
    """Convenience wrapper that accepts an OptimizeResult dataclass."""
    return record_operation(
        disk_path=result.path,
        disk_name=result.name,
        size_before_gb=result.size_before_bytes / 1_073_741_824,
        size_after_gb=result.size_after_bytes / 1_073_741_824,
        saved_gb=result.saved_gb,
        backend=result.backend,
        ok=result.ok,
        message=result.message,
        scan_id=scan_id,
    )


# ─────────────────────────────────────────────
# Queries
# ─────────────────────────────────────────────

def fetch_operations(limit: int = 200) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM operations ORDER BY operated_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def fetch_scans(limit: int = 200) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM scans ORDER BY scanned_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def total_saved_gb() -> float:
    with _connect() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(saved_gb), 0) as total FROM operations WHERE ok=1"
        ).fetchone()
    return round(row["total"], 2)


def total_operations() -> int:
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) as n FROM operations WHERE ok=1").fetchone()
    return row["n"]


def clear_history():
    with _connect() as conn:
        conn.execute("DELETE FROM operations")
        conn.execute("DELETE FROM scans")
        conn.execute("DELETE FROM sessions")
    OzoneLogger.get().warn("History cleared")


# ─────────────────────────────────────────────
# Qt model — HistoryTableModel
# ─────────────────────────────────────────────

_OP_COLUMNS = [
    ("operated_at",    "Date / Time"),
    ("disk_name",      "Disk"),
    ("size_before_gb", "Before (GB)"),
    ("size_after_gb",  "After (GB)"),
    ("saved_gb",       "Saved (GB)"),
    ("backend",        "Method"),
    ("ok",             "Result"),
    ("message",        "Note"),
]


class HistoryTableModel(QAbstractTableModel):
    """
    Read-only Qt model backed by the operations table.
    Use with a QTableView in the history dialog.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: list[dict] = []
        self.refresh()

    def refresh(self):
        self.beginResetModel()
        self._rows = fetch_operations()
        self.endResetModel()

    # ── QAbstractTableModel interface ─────────

    def rowCount(self, parent=QModelIndex()) -> int:
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return len(_OP_COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role=Qt.ItemDataRole.DisplayRole) -> Any:
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return _OP_COLUMNS[section][1]
        return None

    def data(self, index: QModelIndex, role=Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid():
            return None

        row  = self._rows[index.row()]
        key  = _OP_COLUMNS[index.column()][0]
        val  = row.get(key)

        if role == Qt.ItemDataRole.DisplayRole:
            if key == "ok":
                return "✓ OK" if val else "✗ Failed"
            if key in ("size_before_gb", "size_after_gb", "saved_gb") and val is not None:
                return f"{val:.2f}"
            if key == "operated_at" and val:
                # Trim microseconds for display
                return str(val)[:19]
            return str(val) if val is not None else "—"

        if role == Qt.ItemDataRole.ForegroundRole:
            if key == "ok":
                from PySide6.QtGui import QColor
                return QColor("#1D9E75") if val else QColor("#dc3545")
            if key == "saved_gb" and val and float(val) > 0:
                from PySide6.QtGui import QColor
                return QColor("#1D9E75")

        if role == Qt.ItemDataRole.TextAlignmentRole:
            if key in ("size_before_gb", "size_after_gb", "saved_gb"):
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            return Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter

        return None


# ─────────────────────────────────────────────
# History dialog
# ─────────────────────────────────────────────

def _now() -> str:
    return datetime.datetime.now().isoformat(sep=" ", timespec="seconds")


class HistoryDialog:
    """
    Lazy import — only import QDialog subclass when needed.
    Call HistoryDialog.show(parent) to open the history window.
    """

    @staticmethod
    def show(parent=None):
        from PySide6.QtWidgets import (
            QDialog, QVBoxLayout, QHBoxLayout, QTableView,
            QPushButton, QLabel, QHeaderView, QAbstractItemView,
        )

        dlg = QDialog(parent)
        dlg.setWindowTitle("Optimization history")
        dlg.setMinimumSize(820, 480)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)

        # Summary row
        total_gb  = total_saved_gb()
        total_ops = total_operations()
        summary = QLabel(
            f"Total optimizations: {total_ops}   ·   Total space reclaimed: {total_gb:.2f} GB"
        )
        summary.setStyleSheet("color: #1D9E75; font-size: 12px;")
        layout.addWidget(summary)

        # Table
        model = HistoryTableModel()
        table = QTableView()
        table.setModel(model)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(True)
        layout.addWidget(table)

        # Buttons
        btn_row = QHBoxLayout()
        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(lambda: (model.refresh(), summary.setText(
            f"Total optimizations: {total_operations()}   ·   "
            f"Total space reclaimed: {total_saved_gb():.2f} GB"
        )))
        btn_clear = QPushButton("Clear history")
        btn_clear.setStyleSheet("color: #dc3545;")
        btn_clear.clicked.connect(lambda: (clear_history(), model.refresh()))
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(dlg.accept)

        btn_row.addWidget(btn_refresh)
        btn_row.addWidget(btn_clear)
        btn_row.addStretch()
        btn_row.addWidget(btn_close)
        layout.addLayout(btn_row)

        dlg.exec()
