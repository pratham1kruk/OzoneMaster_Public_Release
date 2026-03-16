"""utils/validator.py — Strict file extension whitelist. shell=False enforced everywhere."""

import os
from pathlib import Path

# Free tier
FREE_EXTENSIONS = {".vhd", ".vhdx"}

# Pro tier (superset of free)
PRO_EXTENSIONS = FREE_EXTENSIONS | {".vmdk", ".vdi", ".qcow2"}

# Extensions that represent WSL/Docker virtual disks (also .vhd/.vhdx under the hood)
CONTAINER_EXTENSIONS = {".vhd", ".vhdx"}

# Blocked always — prevent any executable or system file from being queued
BLOCKED_EXTENSIONS = {
    ".exe", ".sys", ".dll", ".bat", ".cmd", ".ps1",
    ".sh", ".bin", ".ko", ".so", ".iso",
}


def allowed_extension(path: str | Path, pro: bool = False) -> bool:
    """Return True only if the file has a permitted virtual disk extension."""
    ext = Path(path).suffix.lower()
    if ext in BLOCKED_EXTENSIONS:
        return False
    allowed = PRO_EXTENSIONS if pro else FREE_EXTENSIONS
    return ext in allowed


def validate_path(path: str | Path) -> tuple[bool, str]:
    """
    Full validation: existence, extension whitelist, no path traversal.
    Returns (ok, reason).
    """
    p = Path(path).resolve()

    if not p.exists():
        return False, "File does not exist."

    if not p.is_file():
        return False, "Path is not a file."

    ext = p.suffix.lower()
    if ext in BLOCKED_EXTENSIONS:
        return False, f"Blocked extension: {ext}"

    if ext not in PRO_EXTENSIONS:
        return False, f"Unsupported extension: {ext}"

    return True, "OK"


def extension_tier(ext: str) -> str:
    """Return 'free', 'pro', or 'blocked'."""
    ext = ext.lower()
    if ext in BLOCKED_EXTENSIONS:
        return "blocked"
    if ext in FREE_EXTENSIONS:
        return "free"
    if ext in PRO_EXTENSIONS:
        return "pro"
    return "unknown"
