"""
ui/queue_panel.py — Optimization queue panel.

Column logic:
  Used on disk  = actual bytes the .vhd/.vhdx occupies right now
  Reclaimable   = used - minimum-needed (space that can be compacted away)
  Virtual size  = logged only, shown in tooltip / log — NOT a main column

Queue actions:
  + Remove selected  — removes checked rows from queue
  + Clear done       — removes completed rows

Fixes applied
─────────────
FIX 1 — Checkbox hit-area (Bug: bare QCheckBox in 30 px cell was unreliable to click)
         QCheckBox is now wrapped in a centred QWidget container so the full cell
         area registers clicks.

FIX 2 — Checkbox lost after update_entry (Bug: _refresh_row was called with the bare
         QCheckBox stored in COL_CHK; the surrounding custom widgets covering the row
         absorbed mouse events and made the checkbox unreachable after the first
         refresh).  Fixed by (a) the wrapper from FIX 1 and (b) _refresh_row now
         explicitly skips COL_CHK so it never accidentally overwrites it.

FIX 3 — Index drift on multi-row removal (Bug: removing rows in forward order shifted
         indices mid-loop so wrong rows were deleted/skipped).
         remove_selected() and clear_done() now delete rows in reverse index order.
"""

from dataclasses import dataclass, field
from pathlib import Path
from enum import Enum, auto

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QLabel, QProgressBar, QPlainTextEdit, QAbstractItemView,
    QCheckBox, QPushButton,
)
from PySide6.QtCore import Qt, QDateTime
from PySide6.QtGui import QColor

from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Status
# ─────────────────────────────────────────────

class DiskStatus(Enum):
    READY      = auto()
    SCANNING   = auto()
    OPTIMIZING = auto()
    DONE       = auto()
    ERROR      = auto()

STATUS_STYLE = {
    DiskStatus.READY:      ("Ready",      "#888884", "#1e1e28"),
    DiskStatus.SCANNING:   ("Scanning…",  "#7ab4f8", "#0e1e36"),
    DiskStatus.OPTIMIZING: ("Optimizing", "#f4a070", "#301808"),
    DiskStatus.DONE:       ("Done ✓",     "#1D9E75", "#0a2018"),
    DiskStatus.ERROR:      ("Error",      "#f07070", "#2a0a0a"),
}


# ─────────────────────────────────────────────
# Data model
# ─────────────────────────────────────────────

@dataclass
class DiskEntry:
    path:           str
    name:           str        = field(init=False)
    ext:            str        = field(init=False)
    used_gb:        float      = 0.0
    virtual_gb:     float      = 0.0
    reclaimable_gb: float      = 0.0
    status:         DiskStatus = DiskStatus.READY

    def __post_init__(self):
        p = Path(self.path)
        self.name = p.name
        self.ext  = p.suffix.lower()


# ─────────────────────────────────────────────
# Column indices
# ─────────────────────────────────────────────

COL_CHK     = 0
COL_NAME    = 1
COL_TYPE    = 2
COL_USED    = 3
COL_RECLAIM = 4
COL_STATUS  = 5
NUM_COLS    = 6

HEADERS = ["", "Name / Path", "Type", "Used on disk", "Reclaimable", "Status"]


# ─────────────────────────────────────────────
# Panel widget
# ─────────────────────────────────────────────

class QueuePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._entries: list[DiskEntry] = []
        self._log = OzoneLogger.get()
        self._log.signals.entry.connect(self._on_log_entry)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Header ──
        header = QWidget()
        header.setStyleSheet("background:#111114;border-bottom:1px solid #2a2a30;")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(10, 5, 10, 5)

        lbl = QLabel("Optimization queue")
        lbl.setStyleSheet(
            "color:#666664;font-size:10px;font-weight:600;"
            "text-transform:uppercase;letter-spacing:0.06em;"
        )
        hl.addWidget(lbl)
        hl.addStretch()

        self.btn_remove = QPushButton("✕  Remove selected")
        self.btn_remove.setStyleSheet(
            "border:none;color:#f07070;font-size:10px;background:transparent;"
        )
        self.btn_remove.clicked.connect(self.remove_selected)
        hl.addWidget(self.btn_remove)

        sep = QLabel("  |  ")
        sep.setStyleSheet("color:#2a2a30;font-size:10px;")
        hl.addWidget(sep)

        self.btn_clear = QPushButton("Clear done")
        self.btn_clear.setStyleSheet(
            "border:none;color:#7ab4f8;font-size:10px;background:transparent;"
        )
        self.btn_clear.clicked.connect(self.clear_done)
        hl.addWidget(self.btn_clear)
        layout.addWidget(header)

        # ── Table ──
        self.table = QTableWidget(0, NUM_COLS)
        self.table.setHorizontalHeaderLabels(HEADERS)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(COL_CHK,     QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(COL_NAME,    QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(COL_TYPE,    QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(COL_USED,    QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(COL_RECLAIM, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(COL_STATUS,  QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(COL_CHK,     40)
        hh.setMinimumSectionSize(80)
        self.table.setColumnWidth(COL_USED,    90)
        self.table.setColumnWidth(COL_RECLAIM, 120)
        self.table.setColumnWidth(COL_STATUS,  100)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(False)
        self.table.setShowGrid(False)
        layout.addWidget(self.table)

        # ── Recover placeholder ──
        recover = QLabel("⎋  Recover disk — v2.0")
        recover.setStyleSheet(
            "color:#444;font-size:10px;border-top:1px solid #1e1e24;"
            "padding:5px 10px;"
        )
        layout.addWidget(recover)

        # ── Progress ──
        prog_wrap = QWidget()
        prog_wrap.setStyleSheet("background:#111114;border-top:1px solid #2a2a30;")
        pl = QVBoxLayout(prog_wrap)
        pl.setContentsMargins(10, 7, 10, 7)
        pl.setSpacing(4)

        row = QHBoxLayout()
        self.progress_label = QLabel("Idle")
        self.progress_label.setStyleSheet("color:#666664;font-size:11px;")
        self.progress_pct = QLabel("0%")
        self.progress_pct.setStyleSheet("color:#888;font-size:11px;")
        row.addWidget(self.progress_label)
        row.addStretch()
        row.addWidget(self.progress_pct)
        pl.addLayout(row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedHeight(5)
        self.progress_bar.setTextVisible(False)
        pl.addWidget(self.progress_bar)
        layout.addWidget(prog_wrap)

        # ── Log ──
        self.log_area = QPlainTextEdit()
        self.log_area.setReadOnly(True)
        self.log_area.setFixedHeight(72)
        self.log_area.setStyleSheet(
            "background:#0d0d10;color:#555;border:none;"
            "border-top:1px solid #1e1e24;font-size:10px;font-family:monospace;"
        )
        layout.addWidget(self.log_area)

    # ── Public API ────────────────────────────────────────────

    def add_disk(self, path: str) -> bool:
        """Add disk to queue. Returns False if already present."""
        path = str(Path(path).resolve())
        if any(e.path == path for e in self._entries):
            self._log.warn(f"Already in queue: {Path(path).name}")
            return False
        entry = DiskEntry(path=path)
        try:
            entry.used_gb = Path(path).stat().st_size / 1_073_741_824
        except OSError:
            pass
        self._entries.append(entry)
        self._insert_row(entry)
        self._log.info(
            f"Added to queue: {entry.name}  "
            f"({entry.used_gb:.2f} GB on disk)"
        )
        return True

    def update_entry(self, path: str, **kwargs):
        """Update fields and redraw row (checkbox is preserved)."""
        norm = str(Path(path).resolve())
        for i, entry in enumerate(self._entries):
            if entry.path == norm:
                for k, v in kwargs.items():
                    setattr(entry, k, v)
                self._refresh_row(i, entry)
                return

    def set_progress(self, value: int, label: str = ""):
        self.progress_bar.setValue(value)
        self.progress_pct.setText(f"{value}%")
        if label:
            self.progress_label.setText(label)

    def selected_paths(self) -> list[str]:
        """Return paths of checked rows."""
        result = []
        for i, entry in enumerate(self._entries):
            chk = self._get_checkbox(i)
            if chk and chk.isChecked():
                result.append(entry.path)
        return result

    def remove_selected(self):
        """Remove only checked rows (unchecked rows are untouched)."""
        # Collect indices to remove (forward order first so we can warn correctly)
        to_remove_idx = []
        for i, entry in enumerate(self._entries):
            chk = self._get_checkbox(i)
            if chk and chk.isChecked():
                if entry.status in (DiskStatus.SCANNING, DiskStatus.OPTIMIZING):
                    self._log.warn(
                        f"Cannot remove {entry.name} — currently {entry.status.name.lower()}"
                    )
                    continue
                to_remove_idx.append(i)

        if not to_remove_idx:
            self._log.warn("Remove selected: no disks checked")
            return

        # FIX 3: delete in reverse order so indices stay valid
        for i in reversed(to_remove_idx):
            name = self._entries[i].name
            self.table.removeRow(i)
            self._entries.pop(i)
            self._log.info(f"Removed from queue: {name}")

    def clear_done(self):
        """Remove completed rows."""
        # FIX 3: collect indices then delete in reverse order
        done_idx = [i for i, e in enumerate(self._entries) if e.status == DiskStatus.DONE]
        for i in reversed(done_idx):
            self.table.removeRow(i)
            self._entries.pop(i)

    # ── Internal helpers ──────────────────────────────────────

    def _get_checkbox(self, row: int) -> QCheckBox | None:
        """
        FIX 1 & 2: The checkbox lives inside a wrapper QWidget (set in _insert_row).
        Retrieve it safely regardless of whether the cell holds a wrapper or a bare checkbox.
        """
        container = self.table.cellWidget(row, COL_CHK)
        if container is None:
            return None
        if isinstance(container, QCheckBox):
            return container
        # Expected path: wrapper QWidget containing the QCheckBox
        chk = container.findChild(QCheckBox)
        return chk

    # ── Row rendering ─────────────────────────────────────────

    def _insert_row(self, entry: DiskEntry):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setRowHeight(row, 46)

        # FIX 1: wrap QCheckBox in a centred container so the full cell area is
        # clickable and mouse events are not swallowed by neighbouring widgets.
        # setFixedSize matches column width (40) × row height (46) so Qt never clips it.
        chk_container = QWidget()
        chk_container.setFixedSize(40, 46)
        chk_layout = QHBoxLayout(chk_container)
        chk_layout.setContentsMargins(0, 0, 0, 0)
        chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chk = QCheckBox()
        chk.setChecked(False)
        chk_layout.addWidget(chk)
        self.table.setCellWidget(row, COL_CHK, chk_container)

        # FIX 2: _refresh_row must NOT touch COL_CHK — see _refresh_row below.
        self._refresh_row(row, entry)

    def _refresh_row(self, row: int, entry: DiskEntry):
        """
        Redraws all columns except COL_CHK (FIX 2).
        Leaving COL_CHK untouched means the checkbox widget and its checked state
        survive repeated calls to update_entry().
        """
        from src.utils.validator import extension_tier

        # ── Name / path cell ──
        name_w = QWidget()
        nl = QVBoxLayout(name_w)
        nl.setContentsMargins(8, 3, 8, 3)
        nl.setSpacing(1)
        n = QLabel(entry.name)
        n.setStyleSheet("color:#d0d0cc;font-size:12px;font-weight:500;")
        p = QLabel(str(Path(entry.path).parent))
        p.setStyleSheet("color:#444;font-size:10px;font-family:monospace;")
        p.setToolTip(entry.path)
        nl.addWidget(n); nl.addWidget(p)
        self.table.setCellWidget(row, COL_NAME, name_w)

        # ── Type badge ──
        ext    = entry.ext
        tier   = extension_tier(ext)
        colour = EXT_COLOURS_QUEUE.get(ext, "#888884")
        badge  = f"{ext.lstrip('.').upper()}{'  PRO' if tier == 'pro' else ''}"
        t = QLabel(badge)
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t.setWordWrap(False)
        t.setMinimumWidth(80)
        t.setStyleSheet(
            f"color:{colour};font-size:10px;font-weight:600;"
            "padding:2px 6px;background:transparent;"
        )
        self.table.setCellWidget(row, COL_TYPE, t)

        # ── Used on disk ──
        used_txt  = f"{entry.used_gb:.2f} GB" if entry.used_gb > 0 else "—"
        used_item = QTableWidgetItem(used_txt)
        used_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)
        used_item.setForeground(QColor("#c0c0bc"))
        if entry.virtual_gb > 0:
            used_item.setToolTip(
                f"Virtual (max) size: {entry.virtual_gb:.2f} GB\n"
                f"Used on disk: {entry.used_gb:.2f} GB\n"
                f"Reclaimable: {entry.reclaimable_gb:.2f} GB"
            )
        self.table.setItem(row, COL_USED, used_item)

        # ── Reclaimable ──
        reclaim_w = QWidget()
        rl = QVBoxLayout(reclaim_w)
        rl.setContentsMargins(8, 5, 8, 5)
        rl.setSpacing(2)

        if entry.reclaimable_gb > 0 and entry.used_gb > 0:
            pct = min(100, int((entry.reclaimable_gb / entry.used_gb) * 100))
            bar = QProgressBar()
            bar.setRange(0, 100); bar.setValue(pct)
            bar.setFixedHeight(4); bar.setTextVisible(False)
            bar.setStyleSheet(
                "QProgressBar{background:#2e2e3e;border-radius:2px;border:none;}"
                "QProgressBar::chunk{background:#1D9E75;border-radius:2px;}"
            )
            rl.addWidget(bar)
            note = QLabel(f"~{entry.reclaimable_gb:.2f} GB ({pct}%)")
            note.setStyleSheet("color:#1D9E75;font-size:10px;")
            rl.addWidget(note)
        elif entry.status in (DiskStatus.READY, DiskStatus.SCANNING):
            lbl = QLabel("Run scan →")
            lbl.setStyleSheet("color:#444;font-size:10px;")
            rl.addWidget(lbl)
        else:
            rl.addWidget(QLabel("—"))

        self.table.setCellWidget(row, COL_RECLAIM, reclaim_w)

        # ── Status pill ──
        label, fg, bg = STATUS_STYLE[entry.status]
        s = QLabel(f"● {label}")
        s.setAlignment(Qt.AlignmentFlag.AlignCenter)
        s.setStyleSheet(
            f"color:{fg};background:{bg};border-radius:10px;"
            "font-size:10px;font-weight:600;padding:3px 8px;margin:8px 5px;"
        )
        self.table.setCellWidget(row, COL_STATUS, s)

    # ── Log ──────────────────────────────────────────────────

    def _on_log_entry(self, level: str, msg: str):
        ts = QDateTime.currentDateTime().toString("hh:mm:ss")
        c  = {"ok":"#1D9E75","warn":"#E59F00","error":"#dc3545","info":"#7ab4f8"}.get(level,"#888")
        self.log_area.appendHtml(f'<span style="color:{c}">[{ts}] {msg}</span>')
        self.log_area.verticalScrollBar().setValue(
            self.log_area.verticalScrollBar().maximum()
        )


EXT_COLOURS_QUEUE = {
    ".vhd":   "#1D9E75",
    ".vhdx":  "#6b52c8",
    ".vmdk":  "#E59F00",
    ".vdi":   "#28a745",
    ".qcow2": "#dc3545",
}
