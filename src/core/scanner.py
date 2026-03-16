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

All subprocess calls: shell=False.
"""

from __future__ import annotations

import json
import os
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from src.utils.platform import is_windows
from src.utils.validator import allowed_extension
from src.core.logger import OzoneLogger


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
# subprocess helper
# ─────────────────────────────────────────────

def _run(cmd: list[str], timeout: int = 20) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, shell=False, capture_output=True,
                           text=True, timeout=timeout)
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
        # Still try fsutil for actual size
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
        result.virtual_bytes = actual   # can't determine virtual without header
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
    """Check if Hyper-V PowerShell module is available."""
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
# Level 2 — diskpart detail vdisk (no Hyper-V needed)
# ─────────────────────────────────────────────

def _scan_diskpart_detail(result: ScanResult, win_path: str) -> ScanResult:
    """
    diskpart 'detail vdisk' outputs:
        Virtual size:  X GB
        Virtual size on disk:  Y GB
    We parse both lines to get virtual and actual sizes.
    No Hyper-V required — works on Windows Home.
    """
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
            try: os.unlink(script_path)
            except OSError: pass

    if rc != 0 or not out:
        return result

    # Parse output — diskpart reports in MB with decimals
    # "Virtual size:  256 GB"  or  "Virtual size:  102400 MB"
    # "Virtual size on disk:  12 GB"
    virt_bytes   = 0
    actual_bytes = 0

    for line in out.splitlines():
        line = line.strip()
        low  = line.lower()

        # Skip "Virtual size on disk" first, then "Virtual size"
        if "virtual size on disk" in low:
            actual_bytes = _parse_diskpart_size_line(line)
        elif "virtual size" in low and actual_bytes == 0:
            # only overwrite if we haven't got actual yet (avoid double-match)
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
    """
    Parse lines like:
      'Virtual size:  256 GB'
      'Virtual size on disk:  12 GB'
      'Virtual size:  102400 MB'
    Returns bytes.
    """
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
    """Try both VHD and VHDX parsers. Returns 0 on failure."""
    if ext == ".vhd":
        return _parse_vhd_footer(path)
    elif ext == ".vhdx":
        return _parse_vhdx_metadata(path)
    return 0


def _parse_vhd_footer(path: str) -> int:
    """
    VHD footer = last 512 bytes.
    Magic 'conectix' at offset 0.
    Current Size at offset 8 (8 bytes, big-endian).
    """
    try:
        with open(path, "rb") as f:
            # VHD can also have a copy of the footer at the start (fixed VHDs)
            for seek_pos in (-512, 0):
                try:
                    f.seek(seek_pos, 2 if seek_pos < 0 else 0)
                    footer = f.read(512)
                    if len(footer) >= 16 and footer[:8] == b"conectix":
                        return struct.unpack_from(">Q", footer, 8)[0]
                except OSError:
                    continue
    except Exception:
        pass
    return 0


def _parse_vhdx_metadata(path: str) -> int:
    """
    VHDX structure:
      0x000000  File Identifier (512 B)  magic = 'vhdxfile'
      0x010000  Header Section (1 MB)
      0x100000  Log Region / Metadata Region (located via Region Table)

    Region Table is at offset 0x30000.
    We find the Metadata region, then scan its entries for VirtualDiskSize GUID.

    VHDX Virtual Disk Size GUID: {CAA16737-FA36-4D43-B3B6-33F0AA44E76B}
    Stored little-endian on disk as: 37 67 A1 CA 36 FA 43 4D B3 B6 33 F0 AA 44 E7 6B
    """
    VDISK_SIZE_GUID = bytes([
        0x37, 0x67, 0xA1, 0xCA, 0x36, 0xFA, 0x43, 0x4D,
        0xB3, 0xB6, 0x33, 0xF0, 0xAA, 0x44, 0xE7, 0x6B,
    ])
    METADATA_REGION_GUID = bytes([
        0x06, 0xA2, 0x7C, 0x8B, 0x90, 0x47, 0x49, 0x9A,
        0xB8, 0xFE, 0x57, 0x5F, 0x05, 0x0F, 0x88, 0x6E,
    ])

    try:
        with open(path, "rb") as f:
            # 1. Verify file identifier
            sig = f.read(8)
            if sig != b"vhdxfile":
                return 0

            file_size = Path(path).stat().st_size

            # 2. Find Region Table — try standard offset 0x30000
            #    Some tools place it at 0x40000, scan both
            metadata_file_offset = 0
            for rt_offset in (0x30000, 0x40000):
                if rt_offset + 65536 > file_size:
                    continue
                f.seek(rt_offset)
                sig4 = f.read(4)
                if sig4 != b"regi":
                    continue

                f.seek(rt_offset + 8)
                entry_count = struct.unpack("<I", f.read(4))[0]
                if entry_count > 2048:
                    continue   # sanity check

                f.seek(rt_offset + 16)   # skip to first entry
                for _ in range(min(entry_count, 64)):
                    guid     = f.read(16)
                    off      = struct.unpack("<Q", f.read(8))[0]
                    _length  = struct.unpack("<I", f.read(4))[0]
                    _req     = struct.unpack("<I", f.read(4))[0]
                    if guid == METADATA_REGION_GUID:
                        metadata_file_offset = off
                        break
                if metadata_file_offset:
                    break

            if not metadata_file_offset:
                return 0

            # 3. Read Metadata Table
            f.seek(metadata_file_offset)
            meta_sig = f.read(8)
            if meta_sig != b"metadata":
                return 0

            f.seek(metadata_file_offset + 10)
            entry_count = struct.unpack("<H", f.read(2))[0]
            if entry_count > 2048:
                return 0

            # 4. Scan entries for VirtualDiskSize
            for i in range(min(entry_count, 128)):
                f.seek(metadata_file_offset + 16 + i * 16)
                item_guid   = f.read(16)
                item_offset = struct.unpack("<I", f.read(4))[0]
                _item_len   = struct.unpack("<I", f.read(4))[0]
                _flags      = f.read(4)

                if item_guid == VDISK_SIZE_GUID:
                    # item_offset is relative to start of metadata table
                    abs_offset = metadata_file_offset + item_offset
                    f.seek(abs_offset)
                    raw = f.read(8)
                    if len(raw) == 8:
                        return struct.unpack("<Q", raw)[0]

    except Exception:
        pass
    return 0


# ─────────────────────────────────────────────
# Level 4 — fsutil sparse (actual bytes)
# ─────────────────────────────────────────────

def _fsutil_actual_bytes(win_path: str) -> int:
    """Return actual allocated bytes from NTFS sparse map, or 0 on failure."""
    rc, out, _ = _run(
        ["fsutil", "sparse", "queryrange", win_path], timeout=10
    )
    if rc != 0 or not out:
        return 0
    total = 0
    for line in out.splitlines():
        if "Length:" in line:
            try:
                hex_str = line.split("Length:")[-1].strip().split()[0]
                total += int(hex_str, 16)
            except (ValueError, IndexError):
                pass
    return total


# ─────────────────────────────────────────────
# qemu-img (Linux + all non-VHD formats)
# ─────────────────────────────────────────────

def _find_qemu_img() -> str | None:
    """Find qemu-img on both Windows and Linux. Mirrors optimizer._find_tool('qemu-img')."""
    import shutil, sys, glob
    from pathlib import Path as _P

    found = shutil.which("qemu-img")
    if found:
        return found

    if sys.platform == "win32":
        candidates = [
            r"C:\Program Files\qemu\qemu-img.exe",
            r"C:\Program Files (x86)\qemu\qemu-img.exe",
            r"C:\qemu\qemu-img.exe",
            r"C:\msys64\usr\bin\qemu-img.exe",
            r"C:\msys64\mingw64\bin\qemu-img.exe",
            r"C:\tools\qemu\qemu-img.exe",
        ]
    else:
        candidates = [
            "/usr/bin/qemu-img",
            "/usr/local/bin/qemu-img",
            "/bin/qemu-img",
            "/snap/bin/qemu-img",
            "/var/lib/snapd/snap/bin/qemu-img",
            "/run/current-system/sw/bin/qemu-img",
        ]
        # Also try glob patterns for version-specific installs
        for pattern in ("/usr/bin/qemu-img*", "/usr/libexec/qemu-img"):
            matches = glob.glob(pattern)
            if matches:
                return matches[0]

    for c in candidates:
        if _P(c).exists():
            return c
    return None


def _scan_qemu_img(result: ScanResult) -> ScanResult:
    """Use qemu-img info --output=json. Auto-detects path on Windows and Linux."""
    import sys

    qemu = _find_qemu_img()

    if qemu is None:
        if sys.platform == "win32":
            result.error = (
                "qemu-img not found. Install via:\n"
                "  winget install QEMU.QEMU\n"
                "  scoop install qemu\n"
                "  https://www.qemu.org/download/#windows"
            )
        else:
            result.error = (
                "qemu-img not found. Install via:\n"
                "  Ubuntu/Debian: sudo apt install qemu-utils\n"
                "  Fedora/RHEL:   sudo dnf install qemu-img\n"
                "  Arch Linux:    sudo pacman -S qemu-img\n"
                "  openSUSE:      sudo zypper install qemu-tools\n"
                "  Alpine:        sudo apk add qemu-img"
            )
        result.backend = "qemu-img"
        OzoneLogger.get().error(f"{result.name}: {result.error.splitlines()[0]}")
        return result

    rc, out, err = _run([qemu, "info", "--output=json", result.path], timeout=30)

    if rc != 0:
        result.error   = err or "qemu-img failed"
        result.backend = "qemu-img"
        return result

    try:
        import json as _json
        data = _json.loads(out)
        result.virtual_bytes     = int(data.get("virtual-size", 0))
        result.actual_bytes      = int(data.get("actual-size", result.actual_bytes))
        result.reclaimable_bytes = max(0, result.virtual_bytes - result.actual_bytes)
        result.backend = "qemu-img"
    except Exception as e:
        result.error = f"qemu-img parse error: {e}"

    return result


# ─────────────────────────────────────────────
# WSL / Docker disk discovery helpers
# ─────────────────────────────────────────────

def find_wsl_disks() -> list[str]:
    if not is_windows(): return []
    local_app = os.environ.get("LOCALAPPDATA", "")
    packages  = Path(local_app) / "Packages"
    if not packages.exists(): return []
    return [str(p) for p in packages.rglob("ext4.vhd*")]


def find_docker_disk() -> list[str]:
    if not is_windows(): return []
    local_app = os.environ.get("LOCALAPPDATA", "")
    for sub in (
        Path(local_app) / "Docker" / "wsl" / "data",
        Path(local_app) / "Docker" / "wsl" / "main",
    ):
        for name in ("ext4.vhd", "ext4.vhdx"):
            p = sub / name
            if p.exists(): return [str(p)]
    return []
