"""
src/security/pro_auth.py
──────────────────────────────────────────────────────────────
Pro tier cloud authentication for OzoneMaster.

Token files (all in ~/.ozonemaster/):
  pro_token.json  — offline license token (up to 7 days)
  session.json    — access_token + refresh_token

Token stores both:
  "tier": "pro" | "free"           ← used by is_pro() check
  "plan": "monthly"|"quarterly"|   ← used for display / expiry info
          "yearly"|"free"

Fix (2026-06-07):
  - tier always stored as "pro"/"free" so is_pro() works for all plans
  - plan stored separately for display (monthly/quarterly/yearly)
  - is_pro() checks tier not in ("free", "")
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
    update_registration_user,
)


# ── Paths ─────────────────────────────────────────────────────
_BASE_DIR   = Path.home() / ".ozonemaster"
_TOKEN_FILE = _BASE_DIR / "pro_token.json"
_SESSION_FILE = _BASE_DIR / "session.json"

TOKEN_TTL_DAYS              = 7
TOKEN_REFRESH_THRESHOLD_HRS = 24


# ── Helpers ───────────────────────────────────────────────────

def _backend_base() -> str:
    ep = verify_endpoint()
    for suffix in ["/api/verify/license", "/api/verify", "/api/auth/login", "/api"]:
        if ep.endswith(suffix):
            return ep[: -len(suffix)]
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


def _make_token_payload(is_pro: bool, plan: str, offline_token: str,
                        offline_exp: str, email: str,
                        sub_expiry: str = "") -> dict:
    """
    Build the token payload to save locally.
    tier is always "pro" or "free" — used by is_pro().
    plan is the actual plan name — used for display.
    sub_expiry is the subscription end date — used for display only.
    expires_at is the 7-day offline token window.
    """
    tier = "pro" if is_pro else "free"
    return {
        "token":      offline_token,
        "tier":       tier,
        "plan":       plan if plan else tier,
        "expires_at": offline_exp,
        "sub_expiry": sub_expiry,
        "email":      email,
    }


# ── HTTP helpers ──────────────────────────────────────────────

def _post(url: str, body: dict, access_token: str | None = None,
          sign: bool = False, timeout: int = 15) -> dict | None:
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
            url, data=body_str.encode(), headers=headers, method="POST"
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("error", e.reason)
        except Exception:
            msg = e.reason
        log.warn(f"API {url.split('/')[-1]} HTTP {e.code}: {msg}")
        return None
    except Exception as e:
        log.warn(f"API error ({url.split('/')[-1]}): {e}")
        return None


# ── Session ───────────────────────────────────────────────────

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
    log     = OzoneLogger.get()
    session = _load_session()
    if not session or not session.get("refresh_token"):
        return None

    log.info("Refreshing access token…")
    result = _post(_api("/api/auth/session"), {
        "refresh_token": session["refresh_token"],
        "device_id":     get_device_id(),
    })

    if result and result.get("access_token"):
        session["access_token"]      = result["access_token"]
        session["access_expires_at"] = result.get("access_expires_at", "")
        if result.get("refresh_token"):
            session["refresh_token"] = result["refresh_token"]

        is_pro_flag = result.get("is_pro", False)
        plan        = result.get("plan", "free")

        if result.get("offline_token"):
            _save(_TOKEN_FILE, _make_token_payload(
                is_pro    = is_pro_flag,
                plan      = plan,
                offline_token = result["offline_token"],
                offline_exp   = result.get("offline_expiry", ""),
                email     = session.get("email", ""),
            ))
        _save_session(session)
        log.ok("Access token refreshed")
        return result["access_token"]

    log.warn("Token refresh failed")
    return None


def _get_valid_access_token() -> str | None:
    session = _load_session()
    if not session:
        return None
    if _access_token_valid():
        return session.get("access_token")
    return _refresh_access_token()


# ── Login ─────────────────────────────────────────────────────

def login(email: str, password: str, app_version: str = "") -> tuple[bool, str, str]:
    """
    Authenticate with the backend.
    Returns (success, tier, message).
    tier is always "pro" or "free".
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
    is_pro_flag   = user.get("is_pro", False)
    plan          = user.get("plan", "free")   # "monthly"/"quarterly"/"yearly"/"free"
    email_addr    = user.get("email", email)

    # tier is always "pro" or "free" for is_pro() check
    tier = "pro" if is_pro_flag else "free"

    if not access_token:
        return False, "free", "No access token returned"

    _save_session({
        "access_token":      access_token,
        "refresh_token":     refresh_token,
        "access_expires_at": "",
        "email":             email_addr,
        "user_id":           user.get("id", ""),
    })

    if offline_token:
        _save(_TOKEN_FILE, _make_token_payload(
            is_pro        = is_pro_flag,
            plan          = plan,
            offline_token = offline_token,
            offline_exp   = offline_exp,
            email         = email_addr,
            sub_expiry    = user.get("expiry_date", "") or "",
        ))

    user_id = user.get("id", "")
    log.ok(f"Login successful — tier: {tier} ({plan})")

    # Re-register if not registered OR if registered under a different account
    if not is_registered(user_id):
        backend = _backend_base()
        ok = register_device(access_token, backend, app_version)
        if ok:
            update_registration_user(user_id)
    else:
        # Already registered for this user — just update the stored user_id
        update_registration_user(user_id)

    return True, tier, "Login successful"


# ── License verify ────────────────────────────────────────────

def verify_license(app_version: str = "") -> tuple[bool, str]:
    """
    Verify Pro license with backend.
    Returns (success, tier) — tier is "pro" or "free".
    """
    log    = OzoneLogger.get()
    cached = _load(_TOKEN_FILE)

    if cached and _is_valid_token(cached) and not _needs_refresh(cached):
        log.info(f"Offline token cached — tier: {cached['tier']} ({cached.get('plan', '')})")
        return True, cached["tier"]

    access_token = _get_valid_access_token()
    if not access_token:
        log.warn("No valid access token — cannot verify license")
        if cached and _is_valid_token(cached):
            log.warn("Using cached offline token")
            return True, cached.get("tier", "free")
        return False, "free"

    device_id = get_device_id()
    body      = {"device_id": device_id, "app_version": app_version}
    body_str  = json.dumps(body)

    headers: dict[str, str] = {
        "Content-Type":  "application/json",
        "Authorization": f"Bearer {access_token}",
        "User-Agent":    "OzoneMaster/1",
    }
    headers.update(sign_request(body_str))

    log.info("Verifying Pro license with server…")

    try:
        req = urllib.request.Request(
            _api("/api/verify?action=license"),
            data=body_str.encode(),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            result = json.loads(r.read().decode())

        is_pro_flag   = result.get("is_pro", False)
        plan          = result.get("plan", "free")
        offline_token = result.get("offline_token", "")
        offline_exp   = result.get("offline_expiry", "")
        final_tier    = "pro" if is_pro_flag else "free"

        if offline_token:
            session = _load_session()
            _save(_TOKEN_FILE, _make_token_payload(
                is_pro        = is_pro_flag,
                plan          = plan,
                offline_token = offline_token,
                offline_exp   = offline_exp,
                email         = session.get("email", "") if session else "",
                sub_expiry    = result.get("expiry_date", "") or "",
            ))

        log.ok(f"License verified — tier: {final_tier} ({plan})")
        return True, final_tier

    except urllib.error.HTTPError as e:
        log.warn(f"License verify HTTP {e.code}")
    except Exception as e:
        log.warn(f"License verify error: {e}")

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


def get_sub_expiry() -> datetime | None:
    """Return the actual subscription end date (not the 7-day token window)."""
    data = _load(_TOKEN_FILE)
    if not data:
        return None
    return _parse_expiry(data.get("sub_expiry", ""))


def get_cached_plan() -> str:
    """
    Return the actual plan name: 'monthly', 'quarterly', 'yearly', or 'free'.
    Use for display purposes. Use is_pro() for feature gating.
    """
    data = _load(_TOKEN_FILE)
    if data and _is_valid_token(data):
        return data.get("plan") or data.get("tier", "free")
    return "free"


def is_pro() -> bool:
    """True if user has any active paid subscription."""
    return get_cached_tier() not in ("free", "")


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
