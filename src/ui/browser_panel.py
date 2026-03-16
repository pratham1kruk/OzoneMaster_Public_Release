"""
ui/browser_panel.py — File browser panel.

Flow:
  Browse button  → opens file dialog → IMMEDIATELY adds to queue (no extra click needed)
  Tree click     → selects file, enables "Add to queue" button + shows path
  "Add to queue" → adds selected tree item to queue
  Double-click   → adds file to queue immediately
  Drop zone      → accepts drops from OS file manager → adds to queue

No useless intermediate state. Browse = instant add. Double-click = instant add.
Drop = instant add.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QTreeWidget, QTreeWidgetItem,
    QLabel, QPushButton, QFileDialog, QAbstractItemView,
)
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import (
    QDragEnterEvent, QDragMoveEvent, QDropEvent, QColor,
)

from src.utils.validator import (
    allowed_extension, extension_tier,
    PRO_EXTENSIONS, FREE_EXTENSIONS,
)

EXT_COLOURS = {
    ".vhd":   "#1D9E75",
    ".vhdx":  "#7c6bdc",
    ".vmdk":  "#E59F00",
    ".vdi":   "#28a745",
    ".qcow2": "#dc3545",
}


class BrowserPanel(QWidget):
    """
    Left panel: file tree + drop zone.
    Emits add_to_queue(path) when a disk should be added to the queue.
    """

    add_to_queue = Signal(str)

    def __init__(self, is_pro: bool = False, parent=None):
        super().__init__(parent)
        self._is_pro = is_pro
        self._selected_path: str | None = None
        # Accept drops at widget level too
        self.setAcceptDrops(True)
        self._build_ui()
        self._populate_home()

    # ── UI ─────────────────────────────────────────────────────

    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # Header
        hdr = QWidget()
        hdr.setStyleSheet("background:#111114;border-bottom:1px solid #2a2a30;")
        hl = QHBoxLayout(hdr); hl.setContentsMargins(10, 6, 10, 6)

        title = QLabel("File browser")
        title.setStyleSheet(
            "color:#666664;font-size:10px;font-weight:600;"
            "text-transform:uppercase;letter-spacing:0.06em;"
        )
        hl.addWidget(title)
        hl.addStretch()

        # "Browse & add" — opens dialog, adds instantly, no extra step
        self.btn_browse = QPushButton("Browse & add…")
        self.btn_browse.setToolTip(
            "Open file picker — selected disk is added to queue immediately"
        )
        self.btn_browse.setStyleSheet(
            "border:none;color:#7ab4f8;font-size:10px;"
            "background:transparent;padding:0;"
        )
        self.btn_browse.clicked.connect(self._browse_and_add)
        hl.addWidget(self.btn_browse)
        lay.addWidget(hdr)

        # Path bar
        self.path_bar = QLabel("  —")
        self.path_bar.setStyleSheet(
            "background:#0d0d10;color:#555;font-size:10px;"
            "padding:4px 10px;border-bottom:1px solid #1e1e24;"
            "font-family:monospace;"
        )
        lay.addWidget(self.path_bar)

        # Tree — DragOnly so files can be dragged OUT to the queue panel
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.tree.setDragEnabled(True)
        self.tree.setAcceptDrops(False)
        self.tree.itemClicked.connect(self._on_item_click)
        self.tree.itemDoubleClicked.connect(self._on_item_double_click)
        self.tree.itemExpanded.connect(self._on_expand)
        lay.addWidget(self.tree)

        # Drop zone — accepts drops from Windows Explorer / file manager
        self.drop_zone = _DropZone()
        self.drop_zone.file_dropped.connect(self._emit_add)
        lay.addWidget(self.drop_zone)

        # "Add to queue" button — only enabled when a valid file is selected in tree
        self.btn_add = QPushButton("＋  Add selected to queue")
        self.btn_add.setEnabled(False)
        self.btn_add.setToolTip(
            "Click a virtual disk file in the tree above, then press this button"
        )
        self.btn_add.setStyleSheet(
            "margin:6px 8px;padding:7px 12px;border-radius:5px;"
            "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            "font-size:12px;font-weight:500;"
        )
        self.btn_add.clicked.connect(self._add_selected)
        lay.addWidget(self.btn_add)

    # ── Tree population ─────────────────────────────────────────

    def _populate_home(self):
        """
        Windows: show all available drives (C:, D:, E: …) as top-level items.
        Linux:   show filesystem root (/) with home directory expanded first.
        """
        import sys
        self.tree.clear()

        if sys.platform == "win32":
            self._populate_windows_drives()
        else:
            self._populate_linux_root()

    def _populate_windows_drives(self):
        """Add every available Windows drive as a top-level tree item."""
        import string, os
        drives_found = []

        # Use ctypes to enumerate all valid drives
        try:
            import ctypes
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            for i, letter in enumerate(string.ascii_uppercase):
                if bitmask & (1 << i):
                    drives_found.append(f"{letter}:\\")
        except Exception:
            # Fallback: probe common drive letters
            for letter in string.ascii_uppercase:
                path = Path(f"{letter}:\\")
                if path.exists():
                    drives_found.append(str(path))

        for drive in drives_found:
            item = QTreeWidgetItem()
            item.setText(0, drive)
            item.setData(0, Qt.ItemDataRole.UserRole, drive)
            item.setIcon(0, self.style().standardIcon(
                self.style().StandardPixmap.SP_DriveHDIcon))
            item.addChild(QTreeWidgetItem(["…"]))
            self.tree.addTopLevelItem(item)

        # Auto-expand the home drive
        home_drive = str(Path.home().drive) + "\\"
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.text(0).upper() == home_drive.upper():
                it.setExpanded(True)
                break

        self.path_bar.setText(f"  Select a drive to browse")

    def _populate_linux_root(self):
        """Add home directory and filesystem root as top-level items."""
        home = Path.home()

        # Home directory first (most useful)
        home_item = QTreeWidgetItem()
        home_item.setText(0, f"🏠  {home.name}  (home)")
        home_item.setData(0, Qt.ItemDataRole.UserRole, str(home))
        home_item.setIcon(0, self.style().standardIcon(
            self.style().StandardPixmap.SP_DirHomeIcon))
        home_item.addChild(QTreeWidgetItem(["…"]))
        self.tree.addTopLevelItem(home_item)

        # Filesystem root
        root_item = QTreeWidgetItem()
        root_item.setText(0, "/  (filesystem root)")
        root_item.setData(0, Qt.ItemDataRole.UserRole, "/")
        root_item.setIcon(0, self.style().standardIcon(
            self.style().StandardPixmap.SP_DriveHDIcon))
        root_item.addChild(QTreeWidgetItem(["…"]))
        self.tree.addTopLevelItem(root_item)

        # Auto-expand home
        home_item.setExpanded(True)
        self.path_bar.setText(f"  {home}")

    def _load_dir(self, directory: Path, parent):
        try:
            entries = sorted(directory.iterdir(),
                             key=lambda p: (p.is_file(), p.name.lower()))
        except PermissionError:
            return

        for entry in entries:
            if entry.name.startswith("."):
                continue

            item = QTreeWidgetItem()
            item.setData(0, Qt.ItemDataRole.UserRole, str(entry))

            if entry.is_dir():
                item.setText(0, entry.name)
                item.setIcon(0, self.style().standardIcon(
                    self.style().StandardPixmap.SP_DirIcon))
                item.addChild(QTreeWidgetItem(["…"]))  # lazy-load placeholder
                if parent is None:
                    self.tree.addTopLevelItem(item)
                else:
                    parent.addChild(item)

            elif entry.is_file():
                ext = entry.suffix.lower()
                if not allowed_extension(entry, pro=self._is_pro):
                    continue
                tier   = extension_tier(ext)
                colour = EXT_COLOURS.get(ext, "#888884")
                label  = (
                    f"{entry.name}"
                    f"  [{ext.lstrip('.').upper()}"
                    f"{'  PRO' if tier == 'pro' else ''}]"
                )
                item.setText(0, label)
                item.setIcon(0, self.style().standardIcon(
                    self.style().StandardPixmap.SP_FileIcon))
                item.setForeground(0, QColor(colour))
                if parent is None:
                    self.tree.addTopLevelItem(item)
                else:
                    parent.addChild(item)

    def _on_expand(self, item: QTreeWidgetItem):
        path = Path(item.data(0, Qt.ItemDataRole.UserRole) or "")
        if not path.is_dir():
            return
        if item.childCount() == 1 and item.child(0).text(0) == "…":
            item.takeChildren()
            self._load_dir(path, parent=item)

    # ── Tree item events ────────────────────────────────────────

    def _on_item_click(self, item: QTreeWidgetItem, _col: int):
        path = item.data(0, Qt.ItemDataRole.UserRole) or ""
        p = Path(path)
        if p.is_file() and allowed_extension(p, pro=self._is_pro):
            self._selected_path = path
            self.btn_add.setEnabled(True)
            self.path_bar.setText(f"  {path}")
        else:
            self._selected_path = None
            self.btn_add.setEnabled(False)
            if p.is_dir():
                self.path_bar.setText(f"  {path}")

    def _on_item_double_click(self, item: QTreeWidgetItem, _col: int):
        """Double-click a file → add to queue immediately."""
        path = item.data(0, Qt.ItemDataRole.UserRole) or ""
        p = Path(path)
        if p.is_file() and allowed_extension(p, pro=self._is_pro):
            self._emit_add(path)

    # ── Add / browse actions ────────────────────────────────────

    def _add_selected(self):
        """Add the currently selected tree file to queue."""
        if self._selected_path:
            self._emit_add(self._selected_path)
            # Don't clear selection — user may want to add it again if removed

    def _browse_and_add(self):
        """
        Open OS file picker. The chosen file is added to the queue
        IMMEDIATELY — no additional 'Add' click needed.
        """
        exts     = PRO_EXTENSIONS if self._is_pro else FREE_EXTENSIONS
        ext_glob = " ".join(f"*{e}" for e in sorted(exts))
        path, _  = QFileDialog.getOpenFileName(
            self,
            "Select virtual disk",
            str(Path.home()),
            f"Virtual disks ({ext_glob});;All files (*.*)",
        )
        if not path:
            return  # dialog cancelled

        if allowed_extension(path, pro=self._is_pro):
            self._emit_add(path)
        else:
            from src.core.logger import OzoneLogger
            OzoneLogger.get().warn(
                f"Not supported: {Path(path).name}  "
                f"(free tier supports: {', '.join(sorted(FREE_EXTENSIONS))})"
            )

    def _emit_add(self, path: str):
        """Normalise path and emit add_to_queue signal."""
        norm = str(Path(path).resolve())
        self.add_to_queue.emit(norm)

    # ── Widget-level drag-drop (fallback for drops on panel body) ──

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e: QDragMoveEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e: QDropEvent):
        if e.mimeData().hasUrls():
            for url in e.mimeData().urls():
                if url.isLocalFile():
                    fpath = url.toLocalFile()
                    if allowed_extension(fpath, pro=self._is_pro):
                        self._emit_add(fpath)
                    else:
                        from src.core.logger import OzoneLogger
                        OzoneLogger.get().warn(
                            f"Dropped file not supported: {Path(fpath).name}"
                        )
            e.acceptProposedAction()


# ── Drop Zone ──────────────────────────────────────────────────

class _DropZone(QLabel):
    """
    Dedicated drop target at the bottom of the browser panel.
    Accepts drops from Windows Explorer / Linux file manager.
    """

    file_dropped = Signal(str)

    _IDLE  = (
        "color:#555;font-size:11px;border:1px dashed #2e2e3e;"
        "border-radius:5px;margin:6px 8px;background:transparent;"
    )
    _HOVER = (
        "color:#7ab4f8;font-size:11px;border:1px dashed #3B8BD4;"
        "border-radius:5px;margin:6px 8px;background:#0e1e36;"
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setText("⬇  Drop .vhd / .vhdx / .vmdk / .vdi / .qcow2 here")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(44)
        self.setAcceptDrops(True)
        self.setStyleSheet(self._IDLE)

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls() and any(
            u.isLocalFile() for u in e.mimeData().urls()
        ):
            e.acceptProposedAction()
            self.setStyleSheet(self._HOVER)
        else:
            e.ignore()

    def dragMoveEvent(self, e: QDragMoveEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragLeaveEvent(self, _e):
        self.setStyleSheet(self._IDLE)

    def dropEvent(self, e: QDropEvent):
        self.setStyleSheet(self._IDLE)
        if e.mimeData().hasUrls():
            for url in e.mimeData().urls():
                if url.isLocalFile():
                    self.file_dropped.emit(url.toLocalFile())
            e.acceptProposedAction()
