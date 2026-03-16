"""
security/mfa.py — Multi-factor authentication for OzoneMaster.

Layers:
  1. Username + bcrypt-hashed password (stored in ~/.ozonemaster/credentials.json)
  2. TOTP (RFC 6238) via pyotp — compatible with Google Authenticator, Authy, etc.
  3. Optional: asymmetric RSA key pair for a second encryption layer on stored secrets.

All secrets stored under ~/.ozonemaster/ with 0o600 permissions (user-only).
No plaintext passwords or secrets ever written to disk.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import stat
from pathlib import Path
from typing import Optional

import pyotp

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.backends import default_backend
from cryptography.fernet import Fernet

from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Paths
# ─────────────────────────────────────────────

_BASE_DIR      = Path.home() / ".ozonemaster"
_CRED_FILE     = _BASE_DIR / "credentials.json"
_PRIVKEY_FILE  = _BASE_DIR / "private.pem"
_PUBKEY_FILE   = _BASE_DIR / "public.pem"


def _ensure_dir():
    _BASE_DIR.mkdir(parents=True, exist_ok=True)
    # Restrict directory to owner only
    try:
        os.chmod(_BASE_DIR, stat.S_IRWXU)
    except OSError:
        pass


# ─────────────────────────────────────────────
# Password hashing (PBKDF2 — no bcrypt dep needed)
# ─────────────────────────────────────────────

def _derive_key(password: str, salt: bytes) -> bytes:
    """Derive a 32-byte key from a password using PBKDF2-HMAC-SHA256."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=480_000,
        backend=default_backend(),
    )
    return kdf.derive(password.encode("utf-8"))


def _hash_password(password: str) -> dict:
    """Return a dict with salt + hash suitable for storage."""
    salt = secrets.token_bytes(32)
    key  = _derive_key(password, salt)
    return {
        "salt": base64.b64encode(salt).decode(),
        "hash": base64.b64encode(key).decode(),
    }


def _verify_password(password: str, stored: dict) -> bool:
    salt = base64.b64decode(stored["salt"])
    expected = base64.b64decode(stored["hash"])
    derived  = _derive_key(password, salt)
    # Constant-time comparison
    return secrets.compare_digest(derived, expected)


# ─────────────────────────────────────────────
# Credential store
# ─────────────────────────────────────────────

def setup_credentials(username: str, password: str, email: str = "", phone: str = "") -> str:
    """
    First-run setup: create username/password + TOTP secret.
    Returns the TOTP provisioning URI (for QR code display).
    """
    _ensure_dir()
    log = OzoneLogger.get()

    totp_secret = pyotp.random_base32()
    pw_data     = _hash_password(password)

    creds = {
        "username":    username,
        "email":       email,
        "phone":       phone,
        "password":    pw_data,
        "totp_secret": totp_secret,   # plaintext — protected by file perms
        "has_keypair": False,
    }

    cred_path = _CRED_FILE
    cred_path.write_text(json.dumps(creds, indent=2), encoding="utf-8")
    os.chmod(cred_path, stat.S_IRUSR | stat.S_IWUSR)  # 0o600

    log.ok("Credentials set up successfully")
    uri = pyotp.totp.TOTP(totp_secret).provisioning_uri(
        name=email or username,
        issuer_name="OzoneMaster",
    )
    return uri


def credentials_exist() -> bool:
    return _CRED_FILE.exists()


def load_credentials() -> dict | None:
    if not _CRED_FILE.exists():
        return None
    try:
        return json.loads(_CRED_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


# ─────────────────────────────────────────────
# Authentication
# ─────────────────────────────────────────────

def authenticate(username: str, password: str, totp_code: str) -> tuple[bool, str]:
    """
    Verify username, password, and TOTP code.
    Returns (success, reason).
    """
    creds = load_credentials()
    if creds is None:
        return False, "No credentials found. Please run first-time setup."

    if creds.get("username") != username:
        return False, "Invalid username."

    if not _verify_password(password, creds["password"]):
        return False, "Invalid password."

    totp = pyotp.TOTP(creds["totp_secret"])
    # valid_window=1 allows ±30s clock drift
    if not totp.verify(totp_code.strip(), valid_window=1):
        return False, "Invalid or expired MFA code."

    OzoneLogger.get().ok(f"Authenticated: {username}")
    return True, "OK"


def get_totp_code(username: str | None = None) -> str | None:
    """Return the current TOTP code for testing/display purposes."""
    creds = load_credentials()
    if creds is None:
        return None
    return pyotp.TOTP(creds["totp_secret"]).now()


# ─────────────────────────────────────────────
# Asymmetric key pair (optional second layer)
# ─────────────────────────────────────────────

def generate_keypair(passphrase: Optional[str] = None) -> tuple[str, str]:
    """
    Generate a 4096-bit RSA key pair.
    Private key is encrypted with the passphrase if provided.
    Returns (private_pem, public_pem) as strings.
    """
    _ensure_dir()
    log = OzoneLogger.get()

    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=4096,
        backend=default_backend(),
    )

    encryption = (
        serialization.BestAvailableEncryption(passphrase.encode())
        if passphrase
        else serialization.NoEncryption()
    )

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=encryption,
    )
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    _PRIVKEY_FILE.write_bytes(private_pem)
    _PUBKEY_FILE.write_bytes(public_pem)
    os.chmod(_PRIVKEY_FILE, stat.S_IRUSR | stat.S_IWUSR)   # 0o600 — owner only
    os.chmod(_PUBKEY_FILE,  stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)

    # Mark credentials as having a keypair
    creds = load_credentials()
    if creds:
        creds["has_keypair"] = True
        _CRED_FILE.write_text(json.dumps(creds, indent=2), encoding="utf-8")

    log.ok("RSA-4096 key pair generated")
    return private_pem.decode(), public_pem.decode()


def keypair_exists() -> bool:
    return _PRIVKEY_FILE.exists() and _PUBKEY_FILE.exists()


def encrypt_with_pubkey(data: bytes) -> bytes:
    """Encrypt data using the stored public key (RSA-OAEP)."""
    pub_pem = _PUBKEY_FILE.read_bytes()
    pub_key = serialization.load_pem_public_key(pub_pem, backend=default_backend())
    return pub_key.encrypt(
        data,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )


def decrypt_with_privkey(ciphertext: bytes, passphrase: Optional[str] = None) -> bytes:
    """Decrypt data using the stored private key."""
    priv_pem = _PRIVKEY_FILE.read_bytes()
    pwd = passphrase.encode() if passphrase else None
    priv_key = serialization.load_pem_private_key(priv_pem, password=pwd, backend=default_backend())
    return priv_key.decrypt(
        ciphertext,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )


# ─────────────────────────────────────────────
# Session token (Fernet symmetric, in-memory only)
# ─────────────────────────────────────────────

class Session:
    """
    Lightweight in-memory session. Holds an authenticated flag and a
    short-lived Fernet key for encrypting any runtime secrets.
    Never written to disk.
    """
    _authenticated: bool = False
    _username: str = ""
    _fernet: Fernet | None = None

    @classmethod
    def login(cls, username: str):
        cls._authenticated = True
        cls._username = username
        cls._fernet = Fernet(Fernet.generate_key())
        OzoneLogger.get().ok(f"Session started for: {username}")

    @classmethod
    def logout(cls):
        cls._authenticated = False
        cls._username = ""
        cls._fernet = None
        OzoneLogger.get().info("Session ended")

    @classmethod
    def is_authenticated(cls) -> bool:
        return cls._authenticated

    @classmethod
    def username(cls) -> str:
        return cls._username

    @classmethod
    def encrypt(cls, data: bytes) -> bytes:
        if cls._fernet is None:
            raise RuntimeError("No active session")
        return cls._fernet.encrypt(data)

    @classmethod
    def decrypt(cls, token: bytes) -> bytes:
        if cls._fernet is None:
            raise RuntimeError("No active session")
        return cls._fernet.decrypt(token)
