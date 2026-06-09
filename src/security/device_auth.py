"""
src/security/device_auth.py
──────────────────────────────────────────────────────────────
Device identity and registration for OzoneMaster.

Responsibilities:
  - Generate/persist a stable device_id (UUID stored in ~/.ozonemaster/device.json)
  - Load RSA-4096 private key for request signing
  - Sign HTTP request bodies (HMAC-SHA256 over body + timestamp)
  - Register device with backend (uploads public key + RSA signature of device_id)
  - Track registration state in ~/.ozonemaster/device_registered.json

Fix (2026-06-07):
  - register_device() now includes a "signature" field in the POST body.
    The backend requires a PSS-SHA256 signature of the device_id bytes
    to prove the caller owns the private key matching the uploaded public key.
    Previously the field was missing → HTTP 400 Bad Request.
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import platform
import stat
import time
import urllib.request
import urllib.error
import uuid
from pathlib import Path
from typing import Optional

from src.core.logger import OzoneLogger


# ── Paths ─────────────────────────────────────────────────────
_BASE_DIR     = Path.home() / ".ozonemaster"
_DEVICE_FILE  = _BASE_DIR / "device.json"
_REG_FILE     = _BASE_DIR / "device_registered.json"
_PRIVATE_KEY  = _BASE_DIR / "private.pem"
_PUBLIC_KEY   = _BASE_DIR / "public.pem"


# ── Device identity ───────────────────────────────────────────

def get_device_id() -> str:
    """
    Return a stable UUID for this device.
    Generated once and persisted in device.json.
    """
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    data = _load_json(_DEVICE_FILE)
    if data and data.get("device_id"):
        return data["device_id"]

    device_id = str(uuid.uuid4())
    _save_json(_DEVICE_FILE, {"device_id": device_id})
    return device_id


def get_device_name() -> str:
    return platform.node() or "Unknown"


def get_os() -> str:
    return platform.system().lower()   # "windows" or "linux"


# ── Key loading ───────────────────────────────────────────────

def _load_private_key():
    """Load RSA-4096 private key from ~/.ozonemaster/private.pem."""
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    if not _PRIVATE_KEY.exists():
        return None
    try:
        pem_data = _PRIVATE_KEY.read_bytes()
        return load_pem_private_key(pem_data, password=None)
    except Exception as e:
        OzoneLogger.get().warn(f"Could not load private key: {e}")
        return None


def _load_public_key_pem() -> str | None:
    if not _PUBLIC_KEY.exists():
        return None
    try:
        return _PUBLIC_KEY.read_text(encoding="utf-8")
    except Exception:
        return None


# ── Request signing ───────────────────────────────────────────

def sign_request(body_str: str) -> dict[str, str]:
    """
    Sign a JSON request body with the RSA private key (HMAC-SHA256 fallback).
    Returns extra headers to include in the request.

    Header format:
      X-Device-ID:        <device_id>
      X-Timestamp:        <unix timestamp>
      X-Signature:        <base64 RSA-PSS signature of "timestamp:sha256(body)">
    """
    device_id = get_device_id()
    timestamp = str(int(time.time()))
    body_hash = hashlib.sha256(body_str.encode()).hexdigest()
    message   = f"{timestamp}:{body_hash}".encode()

    privkey = _load_private_key()
    if privkey:
        try:
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import padding
            sig_bytes = privkey.sign(
                message,
                padding.PSS(
                    mgf=padding.MGF1(hashes.SHA256()),
                    salt_length=padding.PSS.MAX_LENGTH,
                ),
                hashes.SHA256(),
            )
            signature = base64.b64encode(sig_bytes).decode()
        except Exception as e:
            OzoneLogger.get().warn(f"RSA signing failed, using HMAC: {e}")
            signature = base64.b64encode(
                hmac.new(device_id.encode(), message, hashlib.sha256).digest()
            ).decode()
    else:
        # No key — HMAC over device_id as fallback
        signature = base64.b64encode(
            hmac.new(device_id.encode(), message, hashlib.sha256).digest()
        ).decode()

    return {
        "X-Device-ID": device_id,
        "X-Timestamp": timestamp,
        "X-Signature": signature,
    }


def _sign_device_id(device_id: str) -> str:
    """
    Sign just the device_id bytes with RSA-PSS-SHA256.
    Used in the registration body to prove key ownership.
    Returns base64-encoded signature, or "" on failure.
    """
    privkey = _load_private_key()
    if not privkey:
        OzoneLogger.get().warn("No private key — device_id signature will be empty")
        return ""
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        sig_bytes = privkey.sign(
            device_id.encode("utf-8"),
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.MAX_LENGTH,
            ),
            hashes.SHA256(),
        )
        return base64.b64encode(sig_bytes).decode("utf-8")
    except Exception as e:
        OzoneLogger.get().warn(f"device_id sign failed: {e}")
        return ""


# ── Registration ──────────────────────────────────────────────

def is_registered(user_id: str | None = None) -> bool:
    """
    Returns True only if device is registered AND the stored user_id
    matches the currently logged-in user.
    If user_id is None, just checks the file exists.
    """
    data = _load_json(_REG_FILE)
    if not data or not data.get("registered"):
        return False
    if user_id and data.get("user_id") != user_id:
        return False
    return True


def register_device(access_token: str, backend_url: str,
                    app_version: str = "") -> bool:
    """
    Register this device with the backend.
    Uploads the RSA public key and a signature of the device_id.

    POST /api/verify/device
    Body: {
        device_id:      str,
        device_name:    str,
        os:             str,
        os_version:     str,
        app_version:    str,
        rsa_public_key: str,   (PEM)
        signature:      str,   (base64 PSS-SHA256 of device_id — proves key ownership)
    }

    Returns True on success and marks device as registered.
    """
    log = OzoneLogger.get()

    device_id  = get_device_id()
    public_pem = _load_public_key_pem()
    if not public_pem:
        log.warn("No RSA public key found — skipping device registration")
        return False

    # Sign the device_id to prove we own the corresponding private key
    signature = _sign_device_id(device_id)

    body_dict = {
        "device_id":      device_id,
        "device_name":    get_device_name(),
        "os":             get_os(),
        "os_version":     platform.version()[:50],
        "app_version":    app_version,
        "rsa_public_key": public_pem,
        "signature":      signature,
    }
    body_str    = json.dumps(body_dict)
    sig_headers = sign_request(body_str)

    headers = {
        "Content-Type":  "application/json",
        "Authorization": f"Bearer {access_token}",
        "User-Agent":    "OzoneMaster/1",
        **sig_headers,
    }

    url = f"{backend_url.rstrip('/')}/api/verify?action=device"
    log.info(f"Registering device with backend…")

    try:
        req = urllib.request.Request(
            url,
            data=body_str.encode(),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            result = json.loads(r.read().decode())

        log.ok(f"Device registered: {result.get('message', 'OK')}")
        _save_json(_REG_FILE, {
            "registered": True,
            "device_id":  device_id,
            "user_id":    "",   # filled in by pro_auth after login
            "timestamp":  int(time.time()),
        })
        return True

    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode()).get("error", e.reason)
        except Exception:
            err = e.reason
        log.warn(f"Device registration HTTP {e.code}: {err}")
        return False
    except Exception as e:
        log.warn(f"Device registration error: {e}")
        return False


def update_registration_user(user_id: str):
    """Store the user_id in the registration file after successful login."""
    data = _load_json(_REG_FILE) or {}
    data["user_id"] = user_id
    _save_json(_REG_FILE, data)


# ── Helpers ───────────────────────────────────────────────────

def _load_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_json(path: Path, data: dict):
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
