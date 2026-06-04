"""
src/security/pro_auth.py
──────────────────────────────────────────────────────────────
Pro tier cloud authentication for OzoneMaster.

Token files (all in ~/.ozonemaster/):
  pro_token.json     — offline license token (up to 7 days)
  session.json       — access_token + refresh_token (24h / long-lived)

Full login flow (called from ProLoginDialog in update_dialog.py):
  1. POST /api/auth/login  → access_token + offline_token + user info
  2. If device not registered: POST /api/verify/device  → upload RSA pubkey
  3. Store offline_token locally

License verify flow (called every Update mode entry):
  1. Check cached offline_token — if valid and not near expiry → done
  2. If access_token valid: POST /api/verify/license (RSA-signed) → new offline_token
  3. If access_token expired: refresh via /api/auth/refresh
  4. Fall back to cached offline_token if server unreachable

Backend URL comes from runtime_config (registry / /etc file) — never hardcoded.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import json
import os
import stat
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from src.core.logger import OzoneLogger
from src.security.runtime_config import verify_endpoint, website_url
from src.security.device_auth import (
    get_device_id, get_device_name, get_os,
    sign_request, register_device, is_registered,
)


# ── Paths ─────────────────────────────────────────────────────
_BASE_DIR      = Path.home() / ".ozonemaster"
_TOKEN_FILE    = _BASE_DIR / "pro_token.json"
_SESSION_FILE  = _BASE_DIR / "session.json"

TOKEN_TTL_DAYS              = 7
TOKEN_REFRESH_THRESHOLD_HRS = 24


# ── Helpers ───────────────────────────────────────────────────

def _backend_base() -> str:
    """
    Derive the backend base URL from the VerifyEndpoint config value.
    e.g. https://ozonemaster-backend.vercel.app/api/verify/license
      →  https://ozonemaster-backend.vercel.app
    """
    ep = verify_endpoint()
    # Strip known path suffixes
    for suffix in ["/api/verify/license", "/api/verify", "/api/auth/login", "/api"]:
        if ep.endswith(suffix):
            return ep[: -len(suffix)]
    # If none match, strip everything after the third slash
    parts = ep.split("/")
    return "/".join(parts[:3]) if len(parts) >= 3 else ep


def _api(path: str) -> str:
    return f"{_backend_base()}{path}"


def _save(path: Path, data: dict):
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def _load(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _parse_expiry(iso: str) -> datetime | None:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except Exception:
        return None


def _is_valid_token(data: dict) -> bool:
    exp = _parse_expiry(data.get("expires_at", ""))
    return exp is not None and exp > datetime.now(timezone.utc)


def _needs_refresh(data: dict) -> bool:
    exp = _parse_expiry(data.get("expires_at", ""))
    if exp is None:
        return True
    return exp < datetime.now(timezone.utc) + timedelta(hours=TOKEN_REFRESH_THRESHOLD_HRS)


# ── HTTP helpers ──────────────────────────────────────────────

def _post(url: str, body: dict,
           access_token: str | None = None,
           sign: bool = False,
           timeout: int = 15) -> dict | None:
    """POST JSON to url. Returns parsed response or None on error."""
    log      = OzoneLogger.get()
    body_str = json.dumps(body)

    headers: dict[str, str] = {
        "Content-Type": "application/json",
        "User-Agent":   "OzoneMaster/1",
    }
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"
    if sign:
        headers.update(sign_request(body_str))

    try:
        req = urllib.request.Request(
            url, data=body_str.encode(),
            headers=headers, method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            err_body = json.loads(e.read().decode())
            msg = err_body.get("error", e.reason)
        except Exception:
            msg = e.reason
        log.warn(f"API {url.split('/')[-1]} HTTP {e.code}: {msg}")
        return None
    except Exception as e:
        log.warn(f"API error ({url.split('/')[-1]}): {e}")
        return None


def _get(url: str, access_token: str, timeout: int = 15) -> dict | None:
    log = OzoneLogger.get()
    headers = {
        "Authorization": f"Bearer {access_token}",
        "User-Agent":    "OzoneMaster/1",
    }
    try:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        log.warn(f"GET {url.split('/')[-1]} error: {e}")
        return None


# ── Session (access_token + refresh_token) ────────────────────

def _save_session(data: dict):
    _save(_SESSION_FILE, data)


def _load_session() -> dict | None:
    return _load(_SESSION_FILE)


def _access_token_valid() -> bool:
    session = _load_session()
    if not session:
        return False
    return _is_valid_token({"expires_at": session.get("access_expires_at", "")})


def _refresh_access_token() -> str | None:
    """
    Use refresh_token to get a new access_token.
    Returns new access_token or None if refresh failed.
    """
    log     = OzoneLogger.get()
    session = _load_session()
    if not session or not session.get("refresh_token"):
        return None

    log.info("Refreshing access token…")
    result = _post(_api("/api/auth/refresh"), {
        "refresh_token": session["refresh_token"],
        "device_id":     get_device_id(),
    })

    if result and result.get("access_token"):
        session["access_token"]      = result["access_token"]
        session["access_expires_at"] = result.get("access_expires_at", "")
        if result.get("refresh_token"):
            session["refresh_token"] = result["refresh_token"]
        # Update offline token if returned
        if result.get("offline_token"):
            _save(_TOKEN_FILE, {
                "token":      result["offline_token"],
                "tier":       result.get("plan", "free"),
                "expires_at": result.get("offline_expiry", ""),
                "email":      session.get("email", ""),
            })
        _save_session(session)
        log.ok("Access token refreshed")
        return result["access_token"]

    log.warn("Token refresh failed")
    return None


def _get_valid_access_token() -> str | None:
    """Return a valid access token, refreshing if needed."""
    session = _load_session()
    if not session:
        return None
    if _access_token_valid():
        return session.get("access_token")
    return _refresh_access_token()


# ── Login ─────────────────────────────────────────────────────

def login(email: str, password: str, app_version: str = "") -> tuple[bool, str, str]:
    """
    Authenticate with the backend using email + password.

    Returns (success, tier, message).

    On success:
      - Saves session (access_token, refresh_token) to session.json
      - Saves offline_token to pro_token.json
      - Registers device if not already registered
    """
    log = OzoneLogger.get()
    log.info("Logging in to OzoneMaster backend…")

    result = _post(_api("/api/auth/login"), {
        "email":       email.strip().lower(),
        "password":    password,
        "device_id":   get_device_id(),
        "device_name": get_device_name(),
        "os":          get_os(),
        "app_version": app_version,
    })

    if not result:
        return False, "free", "Login failed — check email and password"

    if "error" in result:
        return False, "free", result["error"]

    access_token  = result.get("access_token", "")
    refresh_token = result.get("refresh_token", "")
    offline_token = result.get("offline_token", "")
    offline_exp   = result.get("offline_expiry", "")
    user          = result.get("user", {})
    tier          = user.get("plan", "free")
    is_pro        = user.get("is_pro", False)
    email_addr    = user.get("email", email)

    if not access_token:
        return False, "free", "No access token returned"

    # Save session
    _save_session({
        "access_token":      access_token,
        "refresh_token":     refresh_token,
        "access_expires_at": "",   # set when refresh gives us expiry
        "email":             email_addr,
        "user_id":           user.get("id", ""),
    })

    # Save offline token
    if offline_token:
        _save(_TOKEN_FILE, {
            "token":      offline_token,
            "tier":       tier if is_pro else "free",
            "expires_at": offline_exp,
            "email":      email_addr,
        })

    log.ok(f"Login successful — tier: {tier}")

    # Register device if needed
    if not is_registered():
        backend = _backend_base()
        register_device(access_token, backend, app_version)

    return True, tier if is_pro else "free", "Login successful"


# ── License verify ────────────────────────────────────────────

def verify_license(app_version: str = "") -> tuple[bool, str]:
    """
    Verify Pro license with the backend (requires internet).
    Called every time the app enters Update mode.

    Returns (success, tier).

    Logic:
      1. If offline token valid and not near expiry → skip (no network)
      2. Get valid access token (refresh if needed)
      3. POST /api/verify/license (RSA-signed)
      4. Update offline token
      5. If network fails → fall back to cached offline token
    """
    log    = OzoneLogger.get()
    cached = _load(_TOKEN_FILE)

    # Still valid and not near expiry — no network call needed
    if cached and _is_valid_token(cached) and not _needs_refresh(cached):
        log.info(f"Offline token cached — tier: {cached['tier']}")
        return True, cached["tier"]

    # Get valid access token
    access_token = _get_valid_access_token()
    if not access_token:
        log.warn("No valid access token — cannot verify license")
        if cached and _is_valid_token(cached):
            log.warn("Using cached offline token")
            return True, cached.get("tier", "free")
        return False, "free"

    device_id  = get_device_id()
    body       = {"device_id": device_id, "app_version": app_version}
    body_str   = json.dumps(body)

    headers: dict[str, str] = {
        "Content-Type":  "application/json",
        "Authorization": f"Bearer {access_token}",
        "User-Agent":    "OzoneMaster/1",
    }
    headers.update(sign_request(body_str))

    log.info("Verifying Pro license with server…")

    try:
        req = urllib.request.Request(
            _api("/api/verify/license"),
            data=body_str.encode(),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            result = json.loads(r.read().decode())

        tier          = result.get("plan", "free")
        is_pro        = result.get("is_pro", False)
        offline_token = result.get("offline_token", "")
        offline_exp   = result.get("offline_expiry", "")

        if offline_token:
            session = _load_session()
            _save(_TOKEN_FILE, {
                "token":      offline_token,
                "tier":       tier if is_pro else "free",
                "expires_at": offline_exp,
                "email":      session.get("email", "") if session else "",
            })

        final_tier = tier if is_pro else "free"
        log.ok(f"License verified — tier: {final_tier}")
        return True, final_tier

    except urllib.error.HTTPError as e:
        log.warn(f"License verify HTTP {e.code}")
    except Exception as e:
        log.warn(f"License verify error: {e}")

    # Fall back to cached
    if cached and _is_valid_token(cached):
        log.warn("Server unreachable — using cached offline token")
        return True, cached.get("tier", "free")

    return False, "free"


# ── Public read API ───────────────────────────────────────────

def get_cached_tier() -> str:
    """Return 'pro' or 'free' from cached offline token."""
    data = _load(_TOKEN_FILE)
    if data and _is_valid_token(data):
        return data.get("tier", "free")
    return "free"


def is_pro() -> bool:
    return get_cached_tier() == "pro"


def token_expiry_info() -> tuple[bool, Optional[datetime]]:
    data = _load(_TOKEN_FILE)
    if not data:
        return False, None
    exp   = _parse_expiry(data.get("expires_at", ""))
    valid = exp is not None and exp > datetime.now(timezone.utc)
    return valid, exp


def token_email() -> str | None:
    data = _load(_TOKEN_FILE)
    return data.get("email") if data else None


def is_logged_in() -> bool:
    """True if we have any session (access or offline token)."""
    session = _load_session()
    if session and session.get("access_token"):
        return True
    cached = _load(_TOKEN_FILE)
    return bool(cached and _is_valid_token(cached))


def clear_token():
    """Remove all stored tokens (logout)."""
    try:
        _TOKEN_FILE.unlink(missing_ok=True)
    except Exception:
        pass
    try:
        _SESSION_FILE.unlink(missing_ok=True)
    except Exception:
        pass
    OzoneLogger.get().info("Pro tokens cleared")