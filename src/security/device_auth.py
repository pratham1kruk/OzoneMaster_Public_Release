"""
src/security/device_auth.py
──────────────────────────────────────────────────────────────
Device identity and RSA request signing.

Responsibilities:
  - Generate and persist a unique device UUID on first launch
  - Sign every API request with the device RSA private key
  - Register device + RSA public key with the backend on first login
  - Verify registration hasn't been done already (avoid re-registering)

Device ID:
  Stored in ~/.ozonemaster/credentials.json under "device_id".
  Generated once, never changes. UUID4 format.

RSA signing (matches api/lib/rsa.ts on the backend):
  Signed message = device_id + ":" + timestamp_ms + ":" + sha256(body)
  Algorithm: RSA-PSS with SHA-256
  Headers added to every signed request:
    X-Device-ID  : <device_uuid>
    X-Timestamp  : <unix ms>
    X-Signature  : <base64 RSA-PSS signature>
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import stat
import time
import uuid
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional

from src.core.logger import OzoneLogger


# ── Paths ─────────────────────────────────────────────────────
_BASE_DIR     = Path.home() / ".ozonemaster"
_CRED_FILE    = _BASE_DIR / "credentials.json"
_PRIVKEY_FILE = _BASE_DIR / "private.pem"
_PUBKEY_FILE  = _BASE_DIR / "public.pem"
_REG_FILE     = _BASE_DIR / "device_registered.json"


# ── Device ID ─────────────────────────────────────────────────

def get_device_id() -> str:
    """
    Return this device's persistent UUID.
    Creates one on first call and stores it in credentials.json.
    """
    # Try to load from credentials.json
    creds = _load_creds()
    if creds and creds.get("device_id"):
        return creds["device_id"]

    # Generate new UUID
    device_id = str(uuid.uuid4())
    if creds is None:
        creds = {}
    creds["device_id"] = device_id
    _save_creds(creds)
    OzoneLogger.get().info(f"Device ID generated: {device_id}")
    return device_id


def get_device_name() -> str:
    """Return a human-readable device name: hostname + OS."""
    try:
        hostname = platform.node() or "Unknown"
        os_name  = platform.system()
        return f"{hostname} ({os_name})"
    except Exception:
        return "Unknown Device"


def get_os() -> str:
    return "windows" if os.name == "nt" else "linux"


# ── RSA request signing ───────────────────────────────────────

def _load_private_key():
    """Load RSA private key from disk. Returns None if not generated yet."""
    if not _PRIVKEY_FILE.exists():
        return None
    try:
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        from cryptography.hazmat.backends import default_backend
        pem = _PRIVKEY_FILE.read_bytes()
        return load_pem_private_key(pem, password=None, backend=default_backend())
    except Exception as e:
        OzoneLogger.get().warn(f"Failed to load private key: {e}")
        return None


def _load_public_pem() -> str | None:
    """Return PEM public key as string, or None."""
    if not _PUBKEY_FILE.exists():
        return None
    try:
        return _PUBKEY_FILE.read_text(encoding="utf-8")
    except Exception:
        return None


def sign_request(body: str) -> dict[str, str]:
    """
    Sign a request body with the device RSA private key.

    Returns extra headers to add to the request:
      {
        "X-Device-ID":  "<device_uuid>",
        "X-Timestamp":  "<unix ms>",
        "X-Signature":  "<base64 RSA-PSS SHA256 signature>",
      }

    Returns empty dict if no private key exists yet
    (device hasn't completed setup with keypair).
    """
    privkey = _load_private_key()
    if privkey is None:
        return {}

    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        device_id  = get_device_id()
        timestamp  = str(int(time.time() * 1000))
        body_hash  = hashlib.sha256(body.encode("utf-8")).hexdigest()
        message    = f"{device_id}:{timestamp}:{body_hash}".encode("utf-8")

        signature  = privkey.sign(
            message,
            padding.PSS(
                mgf=padding.MGF1(hashes.SHA256()),
                salt_length=padding.PSS.MAX_LENGTH,
            ),
            hashes.SHA256(),
        )

        return {
            "X-Device-ID": device_id,
            "X-Timestamp": timestamp,
            "X-Signature": base64.b64encode(signature).decode("utf-8"),
        }
    except Exception as e:
        OzoneLogger.get().warn(f"Request signing failed: {e}")
        return {}


# ── Device registration ───────────────────────────────────────

def is_registered() -> bool:
    """True if this device has been registered with the backend."""
    if not _REG_FILE.exists():
        return False
    try:
        data = json.loads(_REG_FILE.read_text(encoding="utf-8"))
        return data.get("registered", False)
    except Exception:
        return False


def mark_registered(device_id: str):
    """Mark this device as registered."""
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    data = {"registered": True, "device_id": device_id, "registered_at": time.time()}
    _REG_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(_REG_FILE, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def register_device(access_token: str, backend_url: str,
                    app_version: str = "") -> bool:
    """
    Register this device with the backend.
    Uploads the RSA public key so the server can verify future signed requests.

    Called once after first successful login, or if registration file is missing.
    Returns True on success.
    """
    log = OzoneLogger.get()

    public_pem = _load_public_pem()
    if not public_pem:
        log.warn("Device registration skipped — no RSA key pair generated yet")
        return False

    device_id   = get_device_id()
    device_name = get_device_name()
    os_name     = get_os()
    body_dict   = {
        "device_id":      device_id,
        "device_name":    device_name,
        "os":             os_name,
        "os_version":     platform.version()[:50],
        "app_version":    app_version,
        "rsa_public_key": public_pem,
    }

    # Sign the request
    body_str = json.dumps(body_dict)
    sig_headers = sign_request(body_str)

    headers = {
        "Content-Type":  "application/json",
        "Authorization": f"Bearer {access_token}",
        "User-Agent":    "OzoneMaster/1",
        **sig_headers,
    }

    try:
        url = f"{backend_url.rstrip('/')}/api/verify/device"
        req = urllib.request.Request(
            url, data=body_str.encode(),
            headers=headers, method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            resp = json.loads(r.read().decode())
            if resp.get("trusted"):
                mark_registered(device_id)
                log.ok(f"Device registered: {device_id[:8]}…")
                return True
            log.warn(f"Device registration response: {resp}")
            return False

    except urllib.error.HTTPError as e:
        log.warn(f"Device registration HTTP {e.code}: {e.reason}")
        # 409 = already registered, that's fine
        if e.code == 409:
            mark_registered(device_id)
            return True
        return False
    except Exception as e:
        log.warn(f"Device registration error: {e}")
        return False


# ── Credential helpers ────────────────────────────────────────

def _load_creds() -> dict | None:
    if not _CRED_FILE.exists():
        return None
    try:
        return json.loads(_CRED_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_creds(data: dict):
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    _CRED_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(_CRED_FILE, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass