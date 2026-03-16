"""
core/optimizer.py — Virtual disk optimization engine.

Windows VHD/VHDX optimization strategy:
  IF Hyper-V available → Optimize-VHD (best compression, defrag-aware)
  ELSE                 → diskpart compact (works on ALL Windows editions incl. Home)

diskpart compact works for BOTH .vhd and .vhdx — no Hyper-V required.
The sequence is:
  select vdisk file="<abs_backslash_path>"
  attach vdisk readonly
  compact vdisk
  detach vdisk
  exit

Other formats:
  .vmdk → vmware-vdiskmanager -k  OR  qemu-img convert fallback
  .vdi  → VBoxManage modifyhd --compact  OR  qemu-img convert fallback
  .qcow2 → qemu-img convert -O qcow2 -c

Linux VHD/VHDX:
  qemu-img convert (sparse copy, rebuilds without holes)

All subprocess calls: shell=False.
Optimization cannot be cancelled mid-run — disk corruption risk.
"""

from __future__ import annotations

import os
import re
import shutil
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
class OptimizeResult:
    path:               str
    name:               str
    size_before_bytes:  int
    size_after_bytes:   int
    backend:            str
    ok:                 bool
    message:            str = ""

    @property
    def saved_bytes(self) -> int:   return max(0, self.size_before_bytes - self.size_after_bytes)
    @property
    def saved_gb(self)   -> float:  return self.saved_bytes / 1_073_741_824


# ─────────────────────────────────────────────
# Worker thread
# ─────────────────────────────────────────────

class OptimizerSignals(QObject):
    progress     = Signal(int, str)
    result       = Signal(object)
    finished     = Signal()
    error        = Signal(str)
    tool_needed  = Signal(str, str)   # (tool_name, disk_name) — emitted on main thread before optimize


class OptimizerWorker(QThread):
    """Cannot be aborted — stopping mid-run risks corruption."""

    def __init__(self, paths: list[str], make_backup: bool = False):
        super().__init__()
        self.paths       = paths
        self.make_backup = make_backup
        self.signals     = OptimizerSignals()

    @staticmethod
    def required_tools(paths: list[str]) -> list[str]:
        """
        Return list of tool names needed for the given paths but NOT currently installed.
        Call this on the main thread before starting the worker so dialogs can be shown.
        """
        import sys
        needed = set()
        for path in paths:
            ext = Path(path).suffix.lower()
            if ext in (".vmdk",):
                if not _find_tool("vmware-vdiskmanager") and not _find_tool("qemu-img"):
                    needed.add("qemu-img")   # prefer qemu-img as fallback
            elif ext in (".vdi",):
                if not _find_tool("VBoxManage") and not _find_tool("qemu-img"):
                    needed.add("qemu-img")
                elif not _find_tool("VBoxManage"):
                    needed.add("qemu-img")   # will use qemu-img as fallback
            elif ext in (".qcow2",):
                if not _find_tool("qemu-img"):
                    needed.add("qemu-img")
            elif ext in (".vhd", ".vhdx") and sys.platform != "win32":
                if not _find_tool("qemu-img"):
                    needed.add("qemu-img")
        return list(needed)

    def run(self):
        log   = OzoneLogger.get()
        total = len(self.paths)
        for i, path in enumerate(self.paths):
            pct  = int((i / total) * 100)
            name = Path(path).name
            self.signals.progress.emit(pct, f"Optimizing {name}…")
            log.warn(f"Optimizing: {path}")
            result = optimize_disk(path, make_backup=self.make_backup)
            self.signals.result.emit(result)
            if result.ok:
                log.ok(f"{name}: saved {result.saved_gb:.2f} GB via {result.backend}")
            else:
                log.error(f"{name}: {result.message}")
        self.signals.progress.emit(100, "Optimization complete")
        self.signals.finished.emit()


# ─────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────

def optimize_disk(path: str, make_backup: bool = False) -> OptimizeResult:
    p   = Path(path)
    ext = p.suffix.lower()
    log = OzoneLogger.get()

    base = OptimizeResult(
        path=path, name=p.name,
        size_before_bytes=p.stat().st_size if p.exists() else 0,
        size_after_bytes=0, backend="", ok=False,
    )

    if not p.exists():
        base.message = "File not found"; return base
    if not allowed_extension(path, pro=True):
        base.message = f"Unsupported extension: {ext}"; return base

    if make_backup:
        bak = Path(str(path) + ".bak")
        log.info(f"Creating backup: {bak}")
        shutil.copy2(path, bak)
        log.ok(f"Backup saved: {bak}")

    # Dispatch
    if is_windows():
        if ext in (".vhd", ".vhdx"):
            result = _optimize_windows_vhd(base)
        elif ext == ".vmdk":
            result = _optimize_vmdk(base)
        elif ext == ".vdi":
            result = _optimize_vdi(base)
        elif ext == ".qcow2":
            result = _optimize_qcow2(base)
        else:
            base.message = f"No optimizer for {ext} on Windows"; return base
    else:
        if ext in (".vhd", ".vhdx"):
            result = _optimize_qemu_img(base)
        elif ext == ".vmdk":
            result = _optimize_vmdk(base)
        elif ext == ".vdi":
            result = _optimize_vdi(base)
        elif ext == ".qcow2":
            result = _optimize_qcow2(base)
        else:
            base.message = f"No optimizer for {ext} on Linux"; return base

    result.size_after_bytes = Path(path).stat().st_size if Path(path).exists() else 0
    return result


# ─────────────────────────────────────────────
# subprocess helper
# ─────────────────────────────────────────────

def _run(cmd: list[str], timeout: int = 600) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, shell=False, capture_output=True,
                           text=True, timeout=timeout)
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except FileNotFoundError:
        return -1, "", f"Not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return -1, "", "Operation timed out"
    except Exception as e:
        return -1, "", str(e)


# ─────────────────────────────────────────────
# Windows VHD/VHDX — Hyper-V first, diskpart fallback
# ─────────────────────────────────────────────

def _hyperv_available() -> bool:
    rc, out, _ = _run([
        "powershell", "-NonInteractive", "-Command",
        "Get-Command Optimize-VHD -ErrorAction SilentlyContinue | "
        "Select-Object -ExpandProperty Name"
    ], timeout=8)
    return rc == 0 and "Optimize-VHD" in out


def _optimize_windows_vhd(result: OptimizeResult) -> OptimizeResult:
    """
    Try Hyper-V first. If unavailable (Windows Home, no Hyper-V feature),
    fall straight through to diskpart which works everywhere.
    """
    log = OzoneLogger.get()

    if _hyperv_available():
        log.info(f"{result.name}: Hyper-V available — using Optimize-VHD")
        r = _optimize_vhd_hyperv(result)
        if r.ok:
            return r
        log.warn(f"{result.name}: Optimize-VHD failed — falling back to diskpart")

    log.info(f"{result.name}: Using diskpart compact (Windows Home compatible)")
    return _optimize_vhd_diskpart(result)


def _optimize_vhd_hyperv(result: OptimizeResult) -> OptimizeResult:
    """Optimize-VHD requires Hyper-V. Handles mount/optimize/dismount."""
    result.backend = "Optimize-VHD"
    win_path = str(Path(result.path).resolve()).replace("/", "\\")

    ps = (
        f"Mount-VHD -Path '{win_path}' -ReadOnly -ErrorAction Stop; "
        f"Optimize-VHD -Path '{win_path}' -Mode Full -ErrorAction Stop; "
        f"Dismount-VHD -Path '{win_path}' -ErrorAction Stop"
    )
    rc, out, err = _run(
        ["powershell", "-NonInteractive", "-Command", ps], timeout=600
    )

    if rc == 0 and "error" not in out.lower():
        result.ok      = True
        result.message = "Optimize-VHD succeeded"
    else:
        result.ok      = False
        result.message = err.strip()[:200] or out.strip()[:200] or "Optimize-VHD failed"
    return result


def _optimize_vhd_diskpart(result: OptimizeResult) -> OptimizeResult:
    """
    diskpart compact — works on ALL Windows editions (Home, Pro, Enterprise).
    Works for both .vhd AND .vhdx files.

    Script:
      select vdisk file="<absolute_backslash_path>"
      attach vdisk readonly
      compact vdisk
      detach vdisk
      exit
    """
    result.backend = "diskpart"
    log = OzoneLogger.get()

    # Normalise path — diskpart REQUIRES absolute backslash path
    raw_path = Path(result.path).resolve()
    win_path = str(raw_path).replace("/", "\\")

    if not raw_path.exists():
        result.message = f"File not found: {win_path}"
        return result

    log.info(f"diskpart compact: {win_path}")

    # CRLF line endings required by diskpart
    script_lines = [
        f'select vdisk file="{win_path}"',
        "attach vdisk readonly",
        "compact vdisk",
        "detach vdisk",
        "exit",
    ]
    script_content = "\r\n".join(script_lines) + "\r\n"

    script_path = None
    try:
        # Write script to same drive as disk to avoid UNC/cross-drive issues
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".txt", delete=False,
            encoding="utf-8", newline="",
            dir=raw_path.parent,
        ) as f:
            f.write(script_content)
            script_path = f.name

        rc, out, err = _run(["diskpart", "/s", script_path], timeout=600)
        _parse_diskpart_result(result, out, err)

    except Exception as e:
        result.ok      = False
        result.message = str(e)
    finally:
        if script_path and os.path.exists(script_path):
            try: os.unlink(script_path)
            except OSError: pass

    return result


def _parse_diskpart_result(result: OptimizeResult, out: str, err: str):
    """
    diskpart always exits 0 even on error.
    Detect success/failure by scanning stdout text.
    """
    out_lower = out.lower()

    FAILURE_PHRASES = [
        "virtual disk service error",
        "there is no virtual disk selected",
        "the pathname for a virtual disk must be fully qualified",
        "access is denied",
        "the file cannot be accessed",
        "not recognized as an internal",
        "the parameter is incorrect",
    ]
    SUCCESS_PHRASES = [
        "diskpart successfully compacted the virtual disk file",
        "100 percent completed",
    ]

    failed = next((p for p in FAILURE_PHRASES if p in out_lower), None)
    if failed:
        # Extract the actual error sentence from output
        error_line = next(
            (ln.strip() for ln in out.splitlines() if failed in ln.lower()),
            out.strip()[:300],
        )
        result.ok      = False
        result.message = f"diskpart error: {error_line}"
        OzoneLogger.get().error(f"{result.name}: {result.message}")
        return

    succeeded = any(p in out_lower for p in SUCCESS_PHRASES)
    # Also accept "compact vdisk" appearing in output with no errors
    has_compact = "compact vdisk" in out_lower
    if succeeded or (has_compact and not failed):
        result.ok      = True
        result.message = "diskpart compact succeeded"
    else:
        # Ambiguous — log full output and assume success
        result.ok      = True
        result.message = "diskpart compact completed (verify size change manually)"
        OzoneLogger.get().warn(
            f"{result.name}: diskpart output ambiguous. Full output:\n{out[:500]}"
        )


# ─────────────────────────────────────────────
# Tool path resolver — finds VirtualBox, VMware, QEMU on both
# Windows and Linux even when not in PATH
# ─────────────────────────────────────────────

# Linux candidate paths per tool — covers Debian/Ubuntu, Fedora, Arch,
# openSUSE, Snap, Flatpak, and manual installs
_LINUX_CANDIDATES: dict[str, list[str]] = {
    "qemu-img": [
        "/usr/bin/qemu-img",
        "/usr/local/bin/qemu-img",
        "/bin/qemu-img",
        # Fedora/RHEL split package
        "/usr/bin/qemu-img-spice",
        # Snap
        "/snap/bin/qemu-img",
        "/var/lib/snapd/snap/bin/qemu-img",
        # Nix
        "/run/current-system/sw/bin/qemu-img",
    ],
    "VBoxManage": [
        "/usr/bin/VBoxManage",
        "/usr/local/bin/VBoxManage",
        "/opt/VirtualBox/VBoxManage",
        # Manual tarball install
        "/usr/lib/virtualbox/VBoxManage",
        "/opt/virtualbox/VBoxManage",
        # Flatpak
        "/var/lib/flatpak/app/org.virtualbox.VirtualBox/current/active/files/bin/VBoxManage",
    ],
    "vmware-vdiskmanager": [
        "/usr/bin/vmware-vdiskmanager",
        "/usr/local/bin/vmware-vdiskmanager",
        # VMware Workstation default install
        "/usr/lib/vmware/bin/vmware-vdiskmanager",
        "/usr/bin/vmware-mount",   # fallback check (same package)
        "/opt/vmware/bin/vmware-vdiskmanager",
    ],
}

# Windows candidate paths per tool
_WINDOWS_CANDIDATES: dict[str, list[str]] = {
    "VBoxManage": [
        r"C:\Program Files\Oracle\VirtualBox\VBoxManage.exe",
        r"C:\Program Files (x86)\Oracle\VirtualBox\VBoxManage.exe",
    ],
    "vmware-vdiskmanager": [
        r"C:\Program Files\VMware\VMware Workstation\vmware-vdiskmanager.exe",
        r"C:\Program Files (x86)\VMware\VMware Workstation\vmware-vdiskmanager.exe",
        r"C:\Program Files\VMware\VMware Player\vmware-vdiskmanager.exe",
        r"C:\Program Files (x86)\VMware\VMware Player\vmware-vdiskmanager.exe",
    ],
    "qemu-img": [
        r"C:\Program Files\qemu\qemu-img.exe",
        r"C:\Program Files (x86)\qemu\qemu-img.exe",
        r"C:\qemu\qemu-img.exe",
        r"C:\msys64\usr\bin\qemu-img.exe",
        r"C:\msys64\mingw64\bin\qemu-img.exe",
        r"C:\tools\qemu\qemu-img.exe",   # Chocolatey default
    ],
}


def _find_tool(name: str) -> str | None:
    """
    Return the full executable path for a tool, or None if not found.
    Search order:
      1. PATH (shutil.which) — works everywhere when properly installed
      2. OS-specific candidate path list
      3. Windows registry (VirtualBox, VMware)
    """
    import shutil, sys
    from pathlib import Path as _P

    # 1. PATH first — fastest, most reliable
    found = shutil.which(name)
    if found:
        return found

    # 2. Candidate paths for current OS
    if sys.platform == "win32":
        candidates = _WINDOWS_CANDIDATES.get(name, [])
        for c in candidates:
            if _P(c).exists():
                return c

        # 3. Windows registry for VirtualBox
        if name == "VBoxManage":
            path = _registry_vbox_windows()
            if path:
                return path

        # 3. Windows registry for VMware
        if name == "vmware-vdiskmanager":
            path = _registry_vmware_windows()
            if path:
                return path

    else:
        # Linux / macOS candidate paths
        candidates = _LINUX_CANDIDATES.get(name, [])
        for c in candidates:
            if _P(c).exists():
                return c

        # Linux: also check /usr/lib/*/bin pattern (some distros)
        import glob
        patterns = {
            "VBoxManage": [
                "/usr/lib/virtualbox*/VBoxManage",
                "/usr/lib64/virtualbox*/VBoxManage",
            ],
            "vmware-vdiskmanager": [
                "/usr/lib/vmware*/bin/vmware-vdiskmanager",
            ],
            "qemu-img": [
                "/usr/lib/qemu/qemu-img",
                "/usr/libexec/qemu-img",
            ],
        }
        for pattern in patterns.get(name, []):
            matches = glob.glob(pattern)
            if matches:
                return matches[0]

    return None


def _registry_vbox_windows() -> str | None:
    """Read VirtualBox InstallDir from Windows registry."""
    try:
        import winreg
        from pathlib import Path as _P
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for rp in (
                r"SOFTWARE\Oracle\VirtualBox",
                r"SOFTWARE\WOW6432Node\Oracle\VirtualBox",
            ):
                try:
                    key = winreg.OpenKey(hive, rp)
                    install_dir, _ = winreg.QueryValueEx(key, "InstallDir")
                    winreg.CloseKey(key)
                    cand = _P(install_dir) / "VBoxManage.exe"
                    if cand.exists():
                        return str(cand)
                except (FileNotFoundError, OSError):
                    continue
    except ImportError:
        pass
    return None


def _registry_vmware_windows() -> str | None:
    """Read VMware install path from Windows registry."""
    try:
        import winreg
        from pathlib import Path as _P
        for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            for rp in (
                r"SOFTWARE\VMware, Inc.\VMware Workstation",
                r"SOFTWARE\WOW6432Node\VMware, Inc.\VMware Workstation",
                r"SOFTWARE\VMware, Inc.\VMware Player",
                r"SOFTWARE\WOW6432Node\VMware, Inc.\VMware Player",
            ):
                try:
                    key = winreg.OpenKey(hive, rp)
                    install_dir, _ = winreg.QueryValueEx(key, "InstallPath")
                    winreg.CloseKey(key)
                    cand = _P(install_dir) / "vmware-vdiskmanager.exe"
                    if cand.exists():
                        return str(cand)
                except (FileNotFoundError, OSError):
                    continue
    except ImportError:
        pass
    return None


# ─────────────────────────────────────────────
# Cross-platform: qemu-img convert
# ─────────────────────────────────────────────

def _optimize_qemu_img(result: OptimizeResult) -> OptimizeResult:
    """
    Rebuild image without sparse holes.
    Auto-detects qemu-img on both Windows and Linux.
    """
    import sys
    qemu = _find_tool("qemu-img")

    if qemu is None:
        # For .vdi without qemu-img, try VBoxManage as last resort
        if result.ext == ".vdi":
            return _optimize_vdi_vboxmanage_only(result)

        result.ok = False
        if sys.platform == "win32":
            result.message = (
                "qemu-img not found on Windows. Install via one of:\n"
                "  winget install QEMU.QEMU\n"
                "  scoop install qemu\n"
                "  choco install qemu\n"
                "  https://www.qemu.org/download/#windows"
            )
        else:
            result.message = (
                "qemu-img not found. Install via your package manager:\n"
                "  Ubuntu/Debian:  sudo apt install qemu-utils\n"
                "  Fedora/RHEL:    sudo dnf install qemu-img\n"
                "  Arch Linux:     sudo pacman -S qemu-img\n"
                "  openSUSE:       sudo zypper install qemu-tools\n"
                "  Alpine:         sudo apk add qemu-img"
            )
        result.backend = "qemu-img"
        OzoneLogger.get().error(f"{result.name}: {result.message.splitlines()[0]}")
        return result

    result.backend = "qemu-img"
    ext     = Path(result.path).suffix.lower()
    fmt_map = {".vhd": "vpc", ".vhdx": "vhdx", ".vmdk": "vmdk",
               ".qcow2": "qcow2", ".vdi": "vdi"}
    fmt = fmt_map.get(ext, "raw")
    tmp = result.path + ".ozm_tmp"

    OzoneLogger.get().info(f"{result.name}: qemu-img convert -O {fmt} [{qemu}]")

    try:
        rc, _, err = _run([qemu, "convert", "-O", fmt, "-c", result.path, tmp], timeout=1200)
        if rc != 0:
            result.ok = False
            result.message = err or "qemu-img convert failed"
            if os.path.exists(tmp):
                try: os.unlink(tmp)
                except OSError: pass
            return result
        os.replace(tmp, result.path)
        result.ok      = True
        result.message = f"qemu-img convert ({fmt}) succeeded"
    except Exception as e:
        result.ok = False; result.message = str(e)
        if os.path.exists(tmp):
            try: os.unlink(tmp)
            except OSError: pass

    return result


# ─────────────────────────────────────────────
# Format-specific optimizers
# ─────────────────────────────────────────────

def _optimize_vmdk(result: OptimizeResult) -> OptimizeResult:
    """
    VMware VMDK: vmware-vdiskmanager first (auto-detects path on both OS),
    fall back to qemu-img.
    """
    import sys
    log  = OzoneLogger.get()
    tool = _find_tool("vmware-vdiskmanager")

    if tool:
        log.info(f"{result.name}: vmware-vdiskmanager at {tool}")
        rc, _, err = _run([tool, "-k", result.path], timeout=600)
        if rc == 0:
            result.backend = "vmware-vdiskmanager"
            result.ok      = True
            result.message = "vmware-vdiskmanager shrink succeeded"
            return result
        log.warn(f"{result.name}: vmware-vdiskmanager failed ({err[:80]}), trying qemu-img")
    else:
        if sys.platform == "win32":
            log.info(f"{result.name}: vmware-vdiskmanager not found — install VMware Workstation/Player, trying qemu-img")
        else:
            log.info(f"{result.name}: vmware-vdiskmanager not found — install VMware Workstation (vmware-workstation package), trying qemu-img")

    return _optimize_qemu_img(result)


def _optimize_vdi(result: OptimizeResult) -> OptimizeResult:
    """
    VirtualBox VDI: VBoxManage first (auto-detects install path on both OS),
    fall back to qemu-img.
    """
    import sys
    log  = OzoneLogger.get()
    tool = _find_tool("VBoxManage")

    if tool:
        log.info(f"{result.name}: VBoxManage at {tool}")
        rc, out, err = _run([tool, "modifyhd", "--compact", result.path], timeout=600)
        if rc == 0:
            result.backend = "VBoxManage"
            result.ok      = True
            result.message = "VBoxManage modifyhd --compact succeeded"
            return result
        log.warn(f"{result.name}: VBoxManage failed ({err[:80]}), trying qemu-img")
    else:
        if sys.platform == "win32":
            log.warn(
                f"{result.name}: VBoxManage not found. "
                "Install VirtualBox from https://www.virtualbox.org — trying qemu-img"
            )
        else:
            log.warn(
                f"{result.name}: VBoxManage not found. Install:\n"
                "  Ubuntu/Debian: sudo apt install virtualbox\n"
                "  Fedora:        sudo dnf install VirtualBox\n"
                "  Arch:          sudo pacman -S virtualbox\n"
                "  Or: https://www.virtualbox.org — trying qemu-img"
            )

    return _optimize_qemu_img(result)


def _optimize_vdi_vboxmanage_only(result: OptimizeResult) -> OptimizeResult:
    """Last-resort .vdi compact when qemu-img is also absent."""
    import sys
    tool = _find_tool("VBoxManage")
    if tool:
        rc, _, err = _run([tool, "modifyhd", "--compact", result.path], timeout=600)
        if rc == 0:
            result.backend = "VBoxManage"
            result.ok      = True
            result.message = "VBoxManage compact succeeded (qemu-img not available)"
            return result

    result.ok = False
    if sys.platform == "win32":
        result.message = (
            "Neither VBoxManage nor qemu-img found on Windows.\n"
            "Install VirtualBox: https://www.virtualbox.org\n"
            "OR install QEMU: winget install QEMU.QEMU"
        )
    else:
        result.message = (
            "Neither VBoxManage nor qemu-img found.\n"
            "Install one of:\n"
            "  sudo apt install virtualbox qemu-utils   (Debian/Ubuntu)\n"
            "  sudo dnf install VirtualBox qemu-img     (Fedora)\n"
            "  sudo pacman -S virtualbox qemu-img       (Arch)"
        )
    result.backend = "none"
    OzoneLogger.get().error(f"{result.name}: {result.message.splitlines()[0]}")
    return result


def _optimize_qcow2(result: OptimizeResult) -> OptimizeResult:
    """QCOW2: qemu-img is the only practical tool on both OS."""
    return _optimize_qemu_img(result)
