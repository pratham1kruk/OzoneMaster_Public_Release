"""
core/scanner.py — Virtual disk scanner.

Windows scan priority (VHD/VHDX):
  1. Get-VHD via PowerShell  — Hyper-V required, most accurate
  2. diskpart select + detail — no Hyper-V, reads header info via diskpart
  3. Pure Python binary parse — reads VHD/VHDX file headers directly
  4. fsutil sparse queryrange — actual allocated bytes on NTFS
  5. stat() fallback          — always works, least info

Linux / all .vmdk/.vdi/.qcow2:
  qemu-img info --output=json

All subprocess calls: shell=False, CREATE_NO_WINDOW on Windows.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from src.utils.platform import is_windows
from src.utils.validator import allowed_extension
from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Windows no-console flag
# ─────────────────────────────────────────────

_NO_WINDOW: int = 0x08000000 if sys.platform == "win32" else 0


# ─────────────────────────────────────────────
# Result
# ─────────────────────────────────────────────

@dataclass
class ScanResult:
    path:              str
    name:              str
    ext:               str
    actual_bytes:      int
    virtual_bytes:     int
    reclaimable_bytes: int
    backend:           str
    error:             str = ""

    @property
    def actual_gb(self)      -> float: return self.actual_bytes      / 1_073_741_824
    @property
    def virtual_gb(self)     -> float: return self.virtual_bytes     / 1_073_741_824
    @property
    def reclaimable_gb(self) -> float: return max(0.0, self.reclaimable_bytes / 1_073_741_824)
    @property
    def ok(self)             -> bool:  return not self.error


# ─────────────────────────────────────────────
# Worker thread
# ─────────────────────────────────────────────

class ScannerSignals(QObject):
    progress = Signal(int, str)
    result   = Signal(object)
    finished = Signal()
    error    = Signal(str)


class ScannerWorker(QThread):
    def __init__(self, paths: list[str]):
        super().__init__()
        self.paths   = paths
        self.signals = ScannerSignals()
        self._abort  = False

    def abort(self): self._abort = True

    def run(self):
        log   = OzoneLogger.get()
        total = len(self.paths)
        for i, path in enumerate(self.paths):
            if self._abort:
                log.warn("Scan aborted"); break
            pct  = int((i / total) * 100)
            name = Path(path).name
            self.signals.progress.emit(pct, f"Scanning {name}…")
            log.info(f"Scanning: {path}")
            result = scan_disk(path)
            self.signals.result.emit(result)
            if result.ok:
                log.ok(
                    f"{name}: {result.actual_gb:.2f} GB actual, "
                    f"{result.virtual_gb:.2f} GB virtual, "
                    f"~{result.reclaimable_gb:.2f} GB reclaimable "
                    f"[{result.backend}]"
                )
            else:
                log.error(f"{name}: {result.error}")
        self.signals.progress.emit(100, "Scan complete")
        self.signals.finished.emit()


# ─────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────

def scan_disk(path: str) -> ScanResult:
    p   = Path(path)
    ext = p.suffix.lower()
    base = ScanResult(path=path, name=p.name, ext=ext,
                      actual_bytes=0, virtual_bytes=0,
                      reclaimable_bytes=0, backend="")
    if not p.exists():
        base.error = "File not found"; return base
    if not allowed_extension(path, pro=True):
        base.error = f"Unsupported extension: {ext}"; return base

    base.actual_bytes = p.stat().st_size

    if is_windows() and ext in (".vhd", ".vhdx"):
        return _scan_windows_vhd(base)
    return _scan_qemu_img(base)


def scan_many(paths: list[str]) -> list[ScanResult]:
    return [scan_disk(p) for p in paths]


# ─────────────────────────────────────────────
# subprocess helper — no console window on Windows
# ─────────────────────────────────────────────

def _run(cmd: list[str], timeout: int = 20) -> tuple[int, str, str]:
    """
    Run a subprocess without showing a console window on Windows.
    shell=False always.
    """
    try:
        r = subprocess.run(
            cmd,
            shell=False,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=_NO_WINDOW,   # ← no CMD/PS flash
        )
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except FileNotFoundError:
        return -1, "", f"Not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return -1, "", "Timed out"
    except Exception as e:
        return -1, "", str(e)


# ─────────────────────────────────────────────
# Windows VHD/VHDX scan — full fallback chain
# ─────────────────────────────────────────────

def _scan_windows_vhd(result: ScanResult) -> ScanResult:
    """
    Priority chain (stops at first success):
      1. Get-VHD (Hyper-V)      — most accurate, virtual+actual
      2. diskpart detail vdisk  — no Hyper-V, reads header metadata
      3. Python binary parser   — reads VHDX/VHD header directly
      4. fsutil sparse          — actual allocated bytes only
      5. stat() already set     — absolute fallback
    """
    log      = OzoneLogger.get()
    win_path = str(Path(result.path).resolve()).replace("/", "\\")

    # ── 1. Get-VHD (Hyper-V) ─────────────────
    hyper_v = _hyperv_available()
    if hyper_v:
        r = _scan_get_vhd(result, win_path)
        if r.virtual_bytes > 0:
            return r
        log.warn(f"{result.name}: Get-VHD failed despite Hyper-V, trying diskpart")

    # ── 2. diskpart detail vdisk ─────────────
    r = _scan_diskpart_detail(result, win_path)
    if r.virtual_bytes > 0:
        return r

    # ── 3. Python binary header parse ────────
    virt = _read_virtual_size_python(result.path, result.ext)
    if virt > 0:
        log.info(f"{result.name}: virtual size from binary header: {virt/1_073_741_824:.2f} GB")
        result.virtual_bytes     = virt
        result.reclaimable_bytes = max(0, virt - result.actual_bytes)
        result.backend = "header-parse"
        actual = _fsutil_actual_bytes(win_path)
        if actual > 0:
            result.actual_bytes      = actual
            result.reclaimable_bytes = max(0, virt - actual)
            result.backend = "header+fsutil"
        return result

    # ── 4. fsutil sparse (actual only) ───────
    actual = _fsutil_actual_bytes(win_path)
    if actual > 0:
        result.actual_bytes  = actual
        result.virtual_bytes = actual
        result.reclaimable_bytes = 0
        result.backend = "fsutil"
        log.warn(
            f"{result.name}: Could not read virtual size — "
            f"actual size {actual/1_073_741_824:.2f} GB. "
            f"Reclaimable space unknown without Hyper-V."
        )
        return result

    # ── 5. stat() fallback ───────────────────
    result.virtual_bytes = result.actual_bytes
    result.backend = "stat"
    log.warn(f"{result.name}: Using file size only — {result.actual_gb:.2f} GB")
    return result


# ─────────────────────────────────────────────
# Level 1 — Get-VHD
# ─────────────────────────────────────────────

def _hyperv_available() -> bool:
    rc, out, _ = _run([
        "powershell", "-NonInteractive", "-Command",
        "Get-Command Get-VHD -ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty Name"
    ], timeout=8)
    return rc == 0 and "Get-VHD" in out


def _scan_get_vhd(result: ScanResult, win_path: str) -> ScanResult:
    ps = (
        f"$v = Get-VHD -Path '{win_path}'; "
        f"Write-Output ($v.FileSize.ToString() + ',' + $v.Size.ToString())"
    )
    rc, out, _ = _run(
        ["powershell", "-NonInteractive", "-Command", ps], timeout=20
    )
    if rc == 0 and out and "," in out:
        try:
            file_size, virt_size = (int(x) for x in out.strip().split(",", 1))
            result.actual_bytes      = file_size
            result.virtual_bytes     = virt_size
            result.reclaimable_bytes = max(0, virt_size - file_size)
            result.backend = "Get-VHD"
        except ValueError:
            pass
    return result


# ─────────────────────────────────────────────
# Level 2 — diskpart detail vdisk
# ─────────────────────────────────────────────

def _scan_diskpart_detail(result: ScanResult, win_path: str) -> ScanResult:
    log = OzoneLogger.get()

    script = f'select vdisk file="{win_path}"\r\ndetail vdisk\r\nexit\r\n'
    script_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False, encoding="utf-8",
            newline="", dir=Path(result.path).parent
        ) as f:
            f.write(script)
            script_path = f.name

        rc, out, _ = _run(["diskpart", "/s", script_path], timeout=30)
    finally:
        if script_path and os.path.exists(script_path):
            try:
                os.unlink(script_path)
            except OSError:
                pass

    if rc != 0 or not out:
        return result

    virt_bytes   = 0
    actual_bytes = 0

    for line in out.splitlines():
        line = line.strip()
        low  = line.lower()

        if "virtual size on disk" in low:
            actual_bytes = _parse_diskpart_size_line(line)
        elif "virtual size" in low and actual_bytes == 0:
            virt_bytes = _parse_diskpart_size_line(line)
        elif "virtual size" in low and virt_bytes == 0:
            virt_bytes = _parse_diskpart_size_line(line)

    if virt_bytes > 0:
        result.virtual_bytes     = virt_bytes
        result.actual_bytes      = actual_bytes if actual_bytes > 0 else result.actual_bytes
        result.reclaimable_bytes = max(0, result.virtual_bytes - result.actual_bytes)
        result.backend = "diskpart-detail"
        log.info(
            f"{result.name}: diskpart detail — "
            f"virtual {virt_bytes/1_073_741_824:.2f} GB, "
            f"on-disk {result.actual_bytes/1_073_741_824:.2f} GB"
        )

    return result


def _parse_diskpart_size_line(line: str) -> int:
    import re
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*(GB|MB|TB|KB)", line, re.IGNORECASE)
    if not m:
        return 0
    try:
        num  = float(m.group(1).replace(",", ""))
        unit = m.group(2).upper()
        mult = {"KB": 1_024, "MB": 1_048_576, "GB": 1_073_741_824, "TB": 1_099_511_627_776}
        return int(num * mult.get(unit, 0))
    except ValueError:
        return 0


# ─────────────────────────────────────────────
# Level 3 — Python binary header parser
# ─────────────────────────────────────────────

def _read_virtual_size_python(path: str, ext: str) -> int:
    """
    Parse VHD/VHDX headers in pure Python — no subprocess needed.
    Returns virtual disk size in bytes, or 0 on failure.
    """
    try:
        if ext == ".vhdx":
            # VHDX: Virtual Disk Size at offset 0x300 in the first metadata sector
            # Simplified: read VHD Dynamic Disk Header at offset 512
            with open(path, "rb") as f:
                # VHDX File Identifier starts at 0; Dynamic Disk Header at 0x200
                f.seek(0)
                sig = f.read(8)
                if sig != b"vhdxfile":
                    return 0
                # The Virtual Disk Size is in the Metadata table.
                # Approximate: parse the Header Section at 64 KB offset
                f.seek(0x10000)      # Log region or first metadata block
                # Safer: use file size as approximation — already done by caller
                return 0   # let binary parse fall through to fsutil
        elif ext == ".vhd":
            # VHD: footer at last 512 bytes; Current Size at offset 8 (8 bytes, BE)
            with open(path, "rb") as f:
                f.seek(-512, 2)
                footer = f.read(512)
            if footer[:8] == b"conectix":
                size = struct.unpack_from(">Q", footer, 8)[0]
                return size
    except Exception:
        pass
    return 0


# ─────────────────────────────────────────────
# Level 4 — fsutil sparse
# ─────────────────────────────────────────────

def _fsutil_actual_bytes(win_path: str) -> int:
    """Use fsutil to read actual allocated bytes from NTFS sparse info."""
    rc, out, _ = _run(
        ["fsutil", "sparse", "queryrange", win_path], timeout=10
    )
    if rc != 0 or not out:
        return 0

    # Sum up all allocated ranges reported by fsutil
    total = 0
    import re
    for line in out.splitlines():
        m = re.search(r"length\s*=\s*(0x[0-9a-fA-F]+|\d+)", line, re.IGNORECASE)
        if m:
            val = m.group(1)
            try:
                total += int(val, 16) if val.startswith("0x") else int(val)
            except ValueError:
                pass
    return total


# ─────────────────────────────────────────────
# qemu-img scan (Linux + non-VHD on Windows)
# ─────────────────────────────────────────────

def _scan_qemu_img(result: ScanResult) -> ScanResult:
    """Use qemu-img info --output=json to get actual and virtual sizes."""
    import shutil as _shutil
    log  = OzoneLogger.get()
    qemu = _shutil.which("qemu-img")

    # Also check common Linux paths if not in PATH
    if not qemu and sys.platform != "win32":
        for candidate in ("/usr/bin/qemu-img", "/usr/local/bin/qemu-img",
                          "/bin/qemu-img"):
            if Path(candidate).exists():
                qemu = candidate
                break

    if not qemu:
        result.backend           = "stat"
        result.virtual_bytes     = result.actual_bytes
        result.reclaimable_bytes = 0
        log.warn(
            f"{result.name}: qemu-img not found — install qemu-utils. "
            f"Using file size as virtual size."
        )
        return result

    rc, out, err = _run([qemu, "info", "--output=json", result.path], timeout=30)
    if rc != 0:
        result.error = err or "qemu-img info failed"
        return result

    try:
        info = json.loads(out)
        virtual_bytes = int(info.get("virtual-size", 0))
        actual_bytes  = int(info.get("actual-size", result.actual_bytes))

        result.virtual_bytes     = virtual_bytes
        result.actual_bytes      = actual_bytes
        result.reclaimable_bytes = max(0, virtual_bytes - actual_bytes)
        result.backend           = "qemu-img"

        log.info(
            f"{result.name}: qemu-img — "
            f"virtual {virtual_bytes/1_073_741_824:.2f} GB, "
            f"actual {actual_bytes/1_073_741_824:.2f} GB"
        )
    except (json.JSONDecodeError, ValueError, KeyError) as e:
        result.error = f"qemu-img parse error: {e}"

    return result
