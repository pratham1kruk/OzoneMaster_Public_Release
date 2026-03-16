"""
core/env_detector.py — Detect and safely shut down virtual environments
before optimization begins.

Supported environments:
  - WSL (Windows Subsystem for Linux)
  - Docker Desktop / Docker daemon
  - VMware Workstation / Fusion
  - VirtualBox
  - Hyper-V (Windows only)

Design rules:
  - shell=False on every subprocess call (no string commands)
  - Emits Qt signals so the UI can react without blocking
  - All detection is read-only; shutdown requires explicit user confirmation
"""

from __future__ import annotations

import subprocess
import sys
import os
from dataclasses import dataclass, field
from enum import Enum, auto

from PySide6.QtCore import QObject, Signal, QThread

from src.utils.platform import is_windows, is_linux
from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Data model
# ─────────────────────────────────────────────

class EnvKind(Enum):
    WSL      = "WSL"
    DOCKER   = "Docker"
    VMWARE   = "VMware"
    VBOX     = "VirtualBox"
    HYPERV   = "Hyper-V"
    UNKNOWN  = "Unknown"


@dataclass
class DetectedEnv:
    kind: EnvKind
    running: bool
    details: str = ""           # e.g. container names, distro names
    can_shutdown: bool = True   # False if we don't have a shutdown command


# ─────────────────────────────────────────────
# Worker thread — runs detection off the UI thread
# ─────────────────────────────────────────────

class DetectorSignals(QObject):
    finished   = Signal(list)   # list[DetectedEnv]
    error      = Signal(str)


class EnvDetectorWorker(QThread):
    def __init__(self):
        super().__init__()
        self.signals = DetectorSignals()
        self._log = OzoneLogger.get()

    def run(self):
        try:
            results = detect_all()
            self.signals.finished.emit(results)
        except Exception as e:
            self.signals.error.emit(str(e))


# ─────────────────────────────────────────────
# Detection helpers  (shell=False enforced)
# ─────────────────────────────────────────────

def _run(cmd: list[str], timeout: int = 5) -> tuple[int, str, str]:
    """Run a command safely (shell=False). Returns (returncode, stdout, stderr)."""
    try:
        result = subprocess.run(
            cmd,
            shell=False,           # NEVER True
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.returncode, result.stdout.strip(), result.stderr.strip()
    except FileNotFoundError:
        return -1, "", "command not found"
    except subprocess.TimeoutExpired:
        return -1, "", "timed out"
    except Exception as e:
        return -1, "", str(e)


def _process_running(name: str) -> bool:
    """Check if a process name is currently running."""
    import psutil
    name_lower = name.lower()
    for proc in psutil.process_iter(["name"]):
        try:
            if name_lower in (proc.info["name"] or "").lower():
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return False


# ── WSL ──────────────────────────────────────────

def detect_wsl() -> DetectedEnv:
    """Detect running WSL distros (Windows only)."""
    if not is_windows():
        return DetectedEnv(EnvKind.WSL, running=False, details="N/A on Linux")

    rc, out, _ = _run(["wsl", "--list", "--running", "--quiet"])
    if rc != 0 or not out:
        return DetectedEnv(EnvKind.WSL, running=False)

    distros = [d for d in out.splitlines() if d.strip()]
    return DetectedEnv(
        kind=EnvKind.WSL,
        running=bool(distros),
        details=", ".join(distros) if distros else "",
    )


def shutdown_wsl() -> tuple[bool, str]:
    """Shut down all WSL instances."""
    if not is_windows():
        return False, "WSL shutdown only applicable on Windows"
    rc, out, err = _run(["wsl", "--shutdown"], timeout=30)
    if rc == 0:
        return True, "WSL shutdown successfully"
    return False, err or "WSL shutdown failed"


# ── Docker ───────────────────────────────────────

def detect_docker() -> DetectedEnv:
    """Detect running Docker containers."""
    rc, out, err = _run(["docker", "ps", "--format", "{{.Names}}"])
    if rc != 0:
        # docker not installed or daemon not running
        return DetectedEnv(EnvKind.DOCKER, running=False,
                           details="Docker not available" if "not found" in err else "")

    containers = [c for c in out.splitlines() if c.strip()]
    return DetectedEnv(
        kind=EnvKind.DOCKER,
        running=bool(containers),
        details=", ".join(containers[:5]) + ("…" if len(containers) > 5 else ""),
    )


def shutdown_docker() -> tuple[bool, str]:
    """Stop all running Docker containers, then stop the Docker daemon if on Linux."""
    log = OzoneLogger.get()

    # Stop all running containers
    rc, container_ids, _ = _run(["docker", "ps", "-q"])
    if rc == 0 and container_ids:
        ids = container_ids.split()
        _run(["docker", "stop"] + ids, timeout=60)
        log.info(f"Stopped {len(ids)} Docker container(s)")

    if is_linux():
        # Stop the Docker service (requires sudo — handled by admin.py)
        rc2, _, err = _run(["systemctl", "stop", "docker"], timeout=15)
        if rc2 != 0:
            return False, f"Docker daemon stop failed: {err}"

    return True, "Docker shut down successfully"


# ── VMware ───────────────────────────────────────

_VMWARE_PROCS_WIN = ["vmware.exe", "vmrun.exe", "vmnat.exe", "vmnetdhcp.exe"]
_VMWARE_PROCS_LIN = ["vmware", "vmrun"]

def detect_vmware() -> DetectedEnv:
    procs = _VMWARE_PROCS_WIN if is_windows() else _VMWARE_PROCS_LIN
    running = any(_process_running(p) for p in procs)

    # Try vmrun to list VMs
    rc, out, _ = _run(["vmrun", "list"])
    details = ""
    if rc == 0 and out:
        lines = [l for l in out.splitlines() if l.strip() and "Total" not in l]
        details = ", ".join(lines[:3])

    return DetectedEnv(EnvKind.VMWARE, running=running, details=details)


def shutdown_vmware() -> tuple[bool, str]:
    """Attempt graceful stop of all running VMware VMs."""
    rc, out, _ = _run(["vmrun", "list"])
    if rc != 0:
        return True, "VMware not detected or no VMs running"

    stopped = 0
    for line in out.splitlines():
        path = line.strip()
        if path and path.endswith((".vmx",)):
            _run(["vmrun", "stop", path, "soft"], timeout=30)
            stopped += 1

    return True, f"Requested graceful stop for {stopped} VMware VM(s)"


# ── VirtualBox ───────────────────────────────────

def detect_vbox() -> DetectedEnv:
    rc, out, _ = _run(["VBoxManage", "list", "runningvms"])
    if rc != 0:
        return DetectedEnv(EnvKind.VBOX, running=False,
                           details="VirtualBox not installed")

    vms = [l.split('"')[1] for l in out.splitlines() if '"' in l]
    return DetectedEnv(
        kind=EnvKind.VBOX,
        running=bool(vms),
        details=", ".join(vms[:5]),
    )


def shutdown_vbox() -> tuple[bool, str]:
    """Save state of all running VirtualBox VMs."""
    rc, out, _ = _run(["VBoxManage", "list", "runningvms"])
    if rc != 0 or not out:
        return True, "No running VirtualBox VMs"

    uuids = []
    for line in out.splitlines():
        parts = line.split("{")
        if len(parts) == 2:
            uuids.append("{" + parts[1].rstrip("}") + "}")

    for uid in uuids:
        _run(["VBoxManage", "controlvm", uid, "savestate"], timeout=30)

    return True, f"Saved state for {len(uuids)} VirtualBox VM(s)"


# ── Hyper-V (Windows only) ───────────────────────

def detect_hyperv() -> DetectedEnv:
    if not is_windows():
        return DetectedEnv(EnvKind.HYPERV, running=False, details="N/A on Linux")

    # Check if Hyper-V feature is enabled
    rc, out, _ = _run([
        "powershell", "-NonInteractive", "-Command",
        "(Get-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V).State"
    ], timeout=15)

    enabled = "Enabled" in out

    # List running VMs if Hyper-V is on
    details = ""
    if enabled:
        rc2, vms_out, _ = _run([
            "powershell", "-NonInteractive", "-Command",
            "Get-VM | Where-Object {$_.State -eq 'Running'} | Select-Object -ExpandProperty Name"
        ], timeout=10)
        if rc2 == 0 and vms_out:
            vms = [v for v in vms_out.splitlines() if v.strip()]
            details = ", ".join(vms[:5])

    return DetectedEnv(
        kind=EnvKind.HYPERV,
        running=enabled,
        details=details,
        can_shutdown=True,
    )


def enable_hyperv() -> tuple[bool, str]:
    """Enable Hyper-V feature — required for Windows disk optimization."""
    if not is_windows():
        return False, "Hyper-V is Windows-only"
    rc, _, err = _run([
        "powershell", "-NonInteractive", "-Command",
        "Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All -NoRestart"
    ], timeout=60)
    if rc == 0:
        return True, "Hyper-V enabled (reboot may be required)"
    return False, err or "Hyper-V enable failed"


def shutdown_hyperv_vms() -> tuple[bool, str]:
    """Save-state all running Hyper-V VMs."""
    if not is_windows():
        return False, "Hyper-V is Windows-only"
    rc, _, err = _run([
        "powershell", "-NonInteractive", "-Command",
        "Get-VM | Where-Object {$_.State -eq 'Running'} | Save-VM"
    ], timeout=60)
    if rc == 0:
        return True, "All Hyper-V VMs saved"
    return False, err or "Hyper-V VM save failed"


# ─────────────────────────────────────────────
# Main public API
# ─────────────────────────────────────────────

def detect_all() -> list[DetectedEnv]:
    """Run all environment detectors. Returns a list of DetectedEnv."""
    log = OzoneLogger.get()
    log.info("Detecting virtual environments…")

    detectors = [detect_wsl, detect_docker, detect_vmware, detect_vbox, detect_hyperv]
    results = []
    for fn in detectors:
        try:
            env = fn()
            results.append(env)
            state = "running" if env.running else "not running"
            log.info(f"  {env.kind.value}: {state}"
                     + (f" ({env.details})" if env.details else ""))
        except Exception as e:
            log.warn(f"  Detection error in {fn.__name__}: {e}")

    return results


def running_environments(envs: list[DetectedEnv]) -> list[DetectedEnv]:
    """Filter to only environments that are currently active."""
    return [e for e in envs if e.running and e.kind != EnvKind.HYPERV]


def shutdown_environment(env: DetectedEnv) -> tuple[bool, str]:
    """Dispatch to the correct shutdown function for a given environment."""
    dispatch = {
        EnvKind.WSL:    shutdown_wsl,
        EnvKind.DOCKER: shutdown_docker,
        EnvKind.VMWARE: shutdown_vmware,
        EnvKind.VBOX:   shutdown_vbox,
        EnvKind.HYPERV: shutdown_hyperv_vms,
    }
    fn = dispatch.get(env.kind)
    if fn is None:
        return False, f"No shutdown handler for {env.kind.value}"
    return fn()


def shutdown_all_running(envs: list[DetectedEnv]) -> dict[str, tuple[bool, str]]:
    """Shut down every running environment. Returns a result map."""
    log = OzoneLogger.get()
    results = {}
    for env in running_environments(envs):
        log.warn(f"Shutting down {env.kind.value}…")
        ok, msg = shutdown_environment(env)
        results[env.kind.value] = (ok, msg)
        if ok:
            log.ok(f"{env.kind.value}: {msg}")
        else:
            log.error(f"{env.kind.value}: {msg}")
    return results
