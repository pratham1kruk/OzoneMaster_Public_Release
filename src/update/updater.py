"""
src/update/updater.py
──────────────────────────────────────────────────────────────
Auto-updater — only runs when app is in Update mode.

Checks latest GitHub release against current APP_VERSION.
Downloads the platform-correct asset, verifies SHA-256,
extracts into install_dir() (read from runtime_config).

User data at ~/.ozonemaster/ is NEVER inside install_dir
and is therefore automatically untouched.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QThread, Signal

from src.core.logger import OzoneLogger
from src.security.runtime_config import install_dir, update_channel, github_release_url


# ── GitHub API ───────────────────────────────────────────────

def _api_url() -> str:
    base = github_release_url()
    # Convert releases/latest page URL → API URL
    # e.g. github.com/user/repo/releases/latest
    #    → api.github.com/repos/user/repo/releases/latest
    m = re.search(r"github\.com/([^/]+/[^/]+)", base)
    if m:
        return f"https://api.github.com/repos/{m.group(1)}/releases/latest"
    return "https://api.github.com/repos/pratham1kruk/OzoneMaster_Public_Release/releases/latest"


def _asset_name(tag: str) -> str:
    platform = "windows" if sys.platform == "win32" else "linux"
    return f"OzoneMaster-{tag}-{platform}.zip"


# ── Version helpers ──────────────────────────────────────────

def _parse(tag: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", tag))


def current_version() -> str:
    try:
        from src.version import APP_VERSION
        return APP_VERSION
    except ImportError:
        return "0.0.0"


def _is_newer(remote: str, local: str) -> bool:
    try:
        return _parse(remote) > _parse(local)
    except Exception:
        return False


# ── Network ──────────────────────────────────────────────────

def _get_json(url: str, timeout: int = 10) -> dict:
    req = urllib.request.Request(
        url, headers={"User-Agent": "OzoneMaster-Updater/1"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _download(url: str, dest: Path,
               progress_cb=None, timeout: int = 120):
    req = urllib.request.Request(
        url, headers={"User-Agent": "OzoneMaster-Updater/1"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        total = int(r.headers.get("Content-Length", 0))
        done  = 0
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if progress_cb:
                    progress_cb(done, total)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(65536), b""):
            h.update(block)
    return h.hexdigest()


# ── Release info ─────────────────────────────────────────────

class ReleaseInfo:
    def __init__(self, tag: str, notes: str,
                 asset_url: str, asset_name: str,
                 checksum: Optional[str] = None):
        self.tag        = tag
        self.notes      = notes
        self.asset_url  = asset_url
        self.asset_name = asset_name
        self.checksum   = checksum


def fetch_latest_release() -> Optional[ReleaseInfo]:
    log = OzoneLogger.get()
    try:
        data       = _get_json(_api_url())
        tag        = data["tag_name"]
        notes      = data.get("body", "")
        asset_name = _asset_name(tag)
        asset_url  = None

        for asset in data.get("assets", []):
            if asset["name"] == asset_name:
                asset_url = asset["browser_download_url"]
                break

        if not asset_url:
            log.warn(f"Updater: no asset '{asset_name}' in release {tag}")
            return None

        # Parse SHA-256 from release notes table row
        # release.yml writes: `OzoneMaster-v1.0.0-windows.zip` | `<sha>`
        checksum = None
        for line in notes.splitlines():
            if asset_name in line:
                parts = [p.strip().strip("`") for p in line.split("|")]
                for p in parts:
                    if len(p) == 64 and all(c in "0123456789abcdefABCDEF" for c in p):
                        checksum = p.lower()
                        break

        return ReleaseInfo(tag, notes, asset_url, asset_name, checksum)

    except urllib.error.HTTPError as e:
        if e.code == 404:
            # No releases published yet — silent, not an error
            log.info("Update check: no releases published yet")
        else:
            log.warn(f"Update check failed: HTTP {e.code}")
        return None
    except Exception as e:
        log.warn(f"Update check failed: {e}")
        return None


# ── Apply update ─────────────────────────────────────────────

def apply_update(zip_path: Path) -> tuple[bool, str]:
    """
    Extract update zip into install_dir() from runtime_config.
    ~/.ozonemaster/ is never inside install_dir → automatically safe.
    """
    log      = OzoneLogger.get()
    dest_dir = install_dir()

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = zf.namelist()
            prefix  = ""
            if members and "/" in members[0]:
                prefix = members[0].split("/")[0] + "/"

            for member in members:
                rel = member[len(prefix):] if prefix and member.startswith(prefix) else member
                if not rel:
                    continue
                dest = dest_dir / rel
                # Safety: never write outside install_dir
                try:
                    dest.resolve().relative_to(dest_dir.resolve())
                except ValueError:
                    log.warn(f"Skipping unsafe path: {rel}")
                    continue
                if member.endswith("/"):
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out)

        return True, "Update applied. Please restart OzoneMaster."
    except Exception as e:
        log.error(f"Update apply failed: {e}")
        return False, str(e)


# ── Qt worker ────────────────────────────────────────────────

class UpdateSignals(QObject):
    checking          = Signal()
    update_found      = Signal(str, str)   # (tag, notes)
    no_update         = Signal()
    download_progress = Signal(int, int)   # (bytes_done, total)
    applying          = Signal()
    finished          = Signal(bool, str)  # (success, message)


class UpdateWorker(QThread):
    """
    Full update cycle in a background thread.
    Emits update_found then waits for confirm() or abort().
    """

    def __init__(self):
        super().__init__()
        self.signals     = UpdateSignals()
        self._confirmed  = False
        self._aborted    = False
        self._evt        = __import__("threading").Event()

    def confirm(self):
        self._confirmed = True
        self._evt.set()

    def abort(self):
        self._aborted = True
        self._evt.set()

    def run(self):
        log = OzoneLogger.get()

        self.signals.checking.emit()
        release = fetch_latest_release()

        if not release or not _is_newer(release.tag, current_version()):
            self.signals.no_update.emit()
            return

        self.signals.update_found.emit(release.tag, release.notes)
        self._evt.wait()

        if self._aborted or not self._confirmed:
            self.signals.finished.emit(False, "Update skipped")
            return

        # Download
        try:
            tmp   = Path(tempfile.mkdtemp(prefix="ozone_upd_"))
            zpath = tmp / release.asset_name
            log.info(f"Downloading {release.asset_name}…")
            _download(release.asset_url, zpath,
                      progress_cb=lambda d, t: self.signals.download_progress.emit(d, t))
        except Exception as e:
            self.signals.finished.emit(False, f"Download failed: {e}")
            return

        # Checksum
        if release.checksum:
            if _sha256(zpath).lower() != release.checksum:
                self.signals.finished.emit(False, "Checksum mismatch — update aborted")
                return
            log.ok("Checksum verified")

        # Apply
        self.signals.applying.emit()
        ok, msg = apply_update(zpath)

        try:
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception:
            pass

        self.signals.finished.emit(ok, msg)