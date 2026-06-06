"""
src/security/runtime_config.py
──────────────────────────────────────────────────────────────
Reads runtime configuration written by the installer.

Windows : HKLM\\Software\\OzoneMaster\\  (registry)
Linux   : /etc/ozonemaster/config        (key=value file)

Keys written by installer:
  VerifyEndpoint     Vercel /api/verify/license URL
  WebsiteUrl         https://ozonemaster.in
  GitHubReleaseUrl   GitHub releases page
  InstallDir         where app is installed (updater uses this)
  UpdateChannel      "stable" | "beta"
  Version            installed version string

Dev/CI overrides via env vars:
  OZONE_VERIFY_URL=https://ozonemaster-backend.vercel.app/api/verify/license
  OZONE_WEBSITE_URL=https://ozonemaster.in
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


_DEFAULTS: dict[str, str] = {
    "VerifyEndpoint":   "https://ozonemaster-backend.vercel.app/api/verify/license",
    "WebsiteUrl":       "https://ozonemaster.in",
    "GitHubReleaseUrl": "https://github.com/pratham1kruk/OzoneMaster_Public_Release/releases/latest",
    "InstallDir":       str(Path(__file__).parent.parent.parent),
    "UpdateChannel":    "stable",
    "Version":          "0.0.0",
}

# Fix 2: key names match GitHub secret names (OZONE_VERIFY_URL not OZONE_VERIFY_ENDPOINT)
_ENV_MAP: dict[str, str] = {
    "OZONE_VERIFY_URL":      "VerifyEndpoint",
    "OZONE_WEBSITE_URL":     "WebsiteUrl",
    "OZONE_GITHUB_URL":      "GitHubReleaseUrl",
    "OZONE_INSTALL_DIR":     "InstallDir",
    "OZONE_UPDATE_CHANNEL":  "UpdateChannel",
}

_cache: dict | None = None


def _read_windows() -> dict:
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"Software\OzoneMaster",
            0,
            winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
        )
        out: dict = {}
        i = 0
        while True:
            try:
                name, data, _ = winreg.EnumValue(key, i)
                out[name] = data
                i += 1
            except OSError:
                break
        winreg.CloseKey(key)
        return out
    except Exception:
        return {}


def _read_linux() -> dict:
    path = Path("/etc/ozonemaster/config")
    if not path.exists():
        return {}
    out: dict = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip()
    except Exception:
        pass
    return out


def _load() -> dict:
    global _cache
    if _cache is not None:
        return _cache
    installed = _read_windows() if sys.platform == "win32" else _read_linux()
    merged = {**_DEFAULTS, **installed}
    for env_key, cfg_key in _ENV_MAP.items():
        val = os.environ.get(env_key)
        if val:
            merged[cfg_key] = val
    _cache = merged
    return _cache


def get(key: str, fallback: str = "") -> str:
    return _load().get(key, fallback)


def verify_endpoint() -> str:
    return get("VerifyEndpoint", _DEFAULTS["VerifyEndpoint"])


def website_url() -> str:
    return get("WebsiteUrl", _DEFAULTS["WebsiteUrl"])


def github_release_url() -> str:
    return get("GitHubReleaseUrl", _DEFAULTS["GitHubReleaseUrl"])


def install_dir() -> Path:
    return Path(get("InstallDir", _DEFAULTS["InstallDir"]))


def update_channel() -> str:
    return get("UpdateChannel", "stable")


def reload():
    """Force re-read (call after in-place update is applied)."""
    global _cache
    _cache = None
