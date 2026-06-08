"""
src/ui/profile_dialog.py
──────────────────────────────────────────────────────────────
Profile dialog — shows local app account and linked web account.

Sections:
  1. Local app account (username, MFA status, RSA key)
     - Update username (requires current password + TOTP)
     - Update local password (requires current password + TOTP)
  2. Web account (email, tier, expiry, phone verified)
     - Read from cached pro_token.json / session.json
     - Link to ozonemaster.in/dashboard for web changes
  3. Registered device info (device ID, OS, registration status)
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QFormLayout, QProgressBar, QFrame, QGroupBox,
    QScrollArea, QWidget,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QDesktopServices
from PySide6.QtCore import QUrl


# ── Style helpers ─────────────────────────────────────────────

_BG     = "#1a1a1e"
_CARD   = "#1e1e26"
_BORDER = "#2e2e3e"
_TEXT   = "#e2e2e0"
_MUTED  = "#888884"
_ACCENT = "#1D9E75"
_BLUE   = "#7ab4f8"
_GOLD   = "#E59F00"
_DANGER = "#f07070"


def _h(text: str, size: int = 13) -> QLabel:
    l = QLabel(text)
    f = l.font()
    f.setPointSize(size)
    f.setWeight(QFont.Weight.Medium)
    l.setFont(f)
    l.setStyleSheet(f"color:{_TEXT};")
    return l


def _body(text: str) -> QLabel:
    l = QLabel(text)
    l.setWordWrap(True)
    l.setStyleSheet(f"color:{_MUTED};font-size:12px;")
    return l


def _val(text: str, color: str = _TEXT) -> QLabel:
    l = QLabel(text)
    l.setStyleSheet(f"color:{color};font-size:12px;font-weight:600;")
    l.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return l


def _divider() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet(f"color:{_BORDER};")
    return f


def _grp(title: str) -> QGroupBox:
    g = QGroupBox(title)
    g.setStyleSheet(
        f"QGroupBox{{color:{_MUTED};font-size:11px;"
        f"border:1px solid {_BORDER};border-radius:6px;"
        f"margin-top:6px;padding-top:12px;}}"
        f"QGroupBox::title{{subcontrol-origin:margin;"
        f"subcontrol-position:top left;padding:0 6px;}}"
    )
    return g


def _btn(text: str, primary: bool = False, danger: bool = False,
         small: bool = False) -> QPushButton:
    b = QPushButton(text)
    pad = "4px 10px" if small else "6px 16px"
    if primary:
        b.setStyleSheet(
            f"background:#1a3060;color:{_BLUE};border:1px solid #2a5090;"
            f"border-radius:5px;padding:{pad};font-size:12px;"
        )
    elif danger:
        b.setStyleSheet(
            f"background:#3a1010;color:{_DANGER};border:1px solid #6a2020;"
            f"border-radius:5px;padding:{pad};font-size:12px;"
        )
    else:
        b.setStyleSheet(
            f"background:#222230;color:#c8c8c4;border:1px solid {_BORDER};"
            f"border-radius:5px;padding:{pad};font-size:12px;"
        )
    return b


def _inp(placeholder: str = "", password: bool = False) -> QLineEdit:
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setMinimumHeight(34)
    e.setStyleSheet(
        f"background:#111114;color:{_TEXT};border:1px solid {_BORDER};"
        "border-radius:5px;padding:6px 10px;font-size:12px;"
    )
    if password:
        e.setEchoMode(QLineEdit.EchoMode.Password)
    return e


def _row_kv(label: str, value: str, value_color: str = _TEXT) -> QHBoxLayout:
    row = QHBoxLayout()
    lbl = QLabel(label)
    lbl.setStyleSheet(f"color:{_MUTED};font-size:11px;min-width:130px;")
    val = QLabel(value)
    val.setStyleSheet(f"color:{value_color};font-size:12px;font-weight:600;")
    val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    row.addWidget(lbl)
    row.addWidget(val, 1)
    return row


# ── Main dialog ───────────────────────────────────────────────

class ProfileDialog(QDialog):
    """
    Full profile view combining local app account and linked web account.
    Replaces the old UpdateProfileDialog.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Profile")
        self.setMinimumWidth(500)
        self.setMinimumHeight(580)
        self.setStyleSheet(f"QDialog{{background:{_BG};}}")
        self._err_lbl = QLabel("")
        self._err_lbl.setStyleSheet(f"font-size:11px;color:{_DANGER};")
        self._err_lbl.setWordWrap(True)
        self._build_ui()

    def _build_ui(self):
        from src.security.mfa import load_credentials, Session, keypair_exists
        from src.security.pro_auth import (
            get_cached_tier, get_cached_plan, token_expiry_info,
            token_email, is_pro, get_sub_expiry,
        )
        from src.security.device_auth import get_device_id, get_device_name, get_os, is_registered
        from src.security.pro_auth import token_email as _token_email_for_reg
        from src.security.runtime_config import website_url
        import platform

        creds          = load_credentials() or {}
        username       = creds.get("username", "—")
        has_keypair    = keypair_exists()
        authenticated  = Session.is_authenticated()

        tier           = get_cached_tier()
        plan           = get_cached_plan()
        valid, expiry  = token_expiry_info()   # 7-day offline token window
        sub_exp        = get_sub_expiry()       # actual subscription end date
        web_email      = token_email() or "Not linked"
        device_id      = get_device_id()
        device_name    = get_device_name()
        device_os      = get_os()
        # Check registration against current logged-in user
        _session = _load(_SESSION_FILE) if '_load' in dir() else None
        try:
            from src.security.pro_auth import _load as _pro_load, _SESSION_FILE as _SF
            _sess = _pro_load(_SF)
            _uid  = _sess.get("user_id", "") if _sess else ""
        except Exception:
            _uid = ""
        registered = is_registered(_uid if _uid else None)
        web_url        = website_url()

        # ── Outer layout with scroll ──────────────────────────
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Header
        header = QWidget()
        header.setStyleSheet(f"background:{_CARD};border-bottom:1px solid {_BORDER};")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(24, 16, 24, 16)
        title = QLabel("👤  Profile")
        title.setStyleSheet(f"font-size:16px;font-weight:700;color:{_TEXT};")
        h_lay.addWidget(title)
        h_lay.addStretch()
        outer.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setStyleSheet(f"QScrollArea{{border:none;background:{_BG};}}")

        content = QWidget()
        content.setStyleSheet(f"background:{_BG};")
        root = QVBoxLayout(content)
        root.setContentsMargins(24, 20, 24, 24)
        root.setSpacing(16)

        # ── Section 1: Local App Account ──────────────────────
        local_grp = _grp("Local App Account")
        ll = QVBoxLayout(local_grp)
        ll.setSpacing(8)

        ll.addLayout(_row_kv("Username", username))
        ll.addLayout(_row_kv("Session",
            f"✓ Authenticated as {username}" if authenticated else "✗ Not authenticated",
            _ACCENT if authenticated else _DANGER))
        ll.addLayout(_row_kv("Password hash", "PBKDF2-SHA256 (480,000 itr)", _MUTED))
        ll.addLayout(_row_kv("TOTP MFA", "✓ Active (RFC 6238)", _ACCENT))
        ll.addLayout(_row_kv("RSA-4096 key",
            "✓ Present" if has_keypair else "⚠ Not generated",
            _ACCENT if has_keypair else _GOLD))

        ll.addWidget(_divider())

        # Update username / password sub-form
        lbl_edit = QLabel("Update credentials  (current password + TOTP required)")
        lbl_edit.setStyleSheet(f"color:{_MUTED};font-size:11px;margin-top:4px;")
        ll.addWidget(lbl_edit)

        self._curr_pass = _inp("Current password", password=True)
        self._curr_totp = _inp("6-digit TOTP code")
        self._curr_totp.setMaxLength(6)
        self._curr_totp.textChanged.connect(
            lambda t: self._curr_totp.setText("".join(c for c in t if c.isdigit()))
            if any(not c.isdigit() for c in t) else None
        )
        self._new_user = _inp(f"New username (leave blank to keep: {username})")
        self._new_pass = _inp("New password (min 10 chars)", password=True)
        self._new_conf = _inp("Confirm new password", password=True)

        self._str_bar = QProgressBar()
        self._str_bar.setRange(0, 4); self._str_bar.setValue(0)
        self._str_bar.setFixedHeight(4); self._str_bar.setTextVisible(False)
        self._str_bar.setStyleSheet(
            "QProgressBar{background:#222;border:none;border-radius:2px;}"
            "QProgressBar::chunk{background:#1D9E75;border-radius:2px;}"
        )
        self._str_lbl = QLabel("")
        self._str_lbl.setStyleSheet("font-size:10px;color:#666;")
        self._new_pass.textChanged.connect(self._update_strength)

        for w in [self._curr_pass, self._curr_totp, self._new_user,
                  self._new_pass, self._new_conf, self._str_bar, self._str_lbl]:
            ll.addWidget(w)

        ll.addWidget(self._err_lbl)

        btn_row = QHBoxLayout(); btn_row.addStretch()
        save_btn = _btn("Save changes", primary=True)
        save_btn.clicked.connect(self._save_local)
        btn_row.addWidget(save_btn)
        ll.addLayout(btn_row)

        root.addWidget(local_grp)

        # ── Section 2: Web Account ────────────────────────────
        web_grp = _grp("Web Account (ozonemaster.in)")
        wl = QVBoxLayout(web_grp)
        wl.setSpacing(8)

        tier_color = _ACCENT if tier == "pro" else _MUTED
        plan_labels = {
            "monthly":   "● PRO  Monthly",
            "quarterly": "● PRO  Quarterly",
            "yearly":    "● PRO  Yearly",
        }
        tier_text = plan_labels.get(plan, "● PRO") if tier == "pro" else "● FREE"
        wl.addLayout(_row_kv("Email",       web_email))
        wl.addLayout(_row_kv("Plan",        tier_text, tier_color))

        from datetime import datetime, timezone as _tz

        # Show subscription expiry (actual plan end date)
        if sub_exp:
            sub_days = (sub_exp - datetime.now(_tz.utc)).days
            sub_col  = _ACCENT if sub_days > 7 else _GOLD if sub_days > 0 else _DANGER
            sub_str  = f"{sub_exp.strftime('%d %b %Y')} ({sub_days}d remaining)"
            wl.addLayout(_row_kv("Subscription ends", sub_str, sub_col))
        elif tier == "pro":
            wl.addLayout(_row_kv("Subscription ends", "Unknown — sync in Update mode", _MUTED))

        # Show offline token window (7-day cache)
        if valid and expiry:
            tok_days = (expiry - datetime.now(_tz.utc)).days
            tok_col  = _ACCENT if tok_days > 1 else _GOLD
            tok_str  = f"{expiry.strftime('%d %b %Y, %H:%M')} ({tok_days}d)"
            wl.addLayout(_row_kv("Offline token valid", tok_str, tok_col))
        else:
            wl.addLayout(_row_kv("Offline token", "Not cached — enter Update mode", _MUTED))

        wl.addWidget(_divider())

        web_note = _body(
            "To update email, password, or payment details, visit your web dashboard. "
            "Changes made there sync to the app on next Update mode entry."
        )
        wl.addWidget(web_note)

        btn_web_row = QHBoxLayout()
        btn_dash = _btn("Open web dashboard ↗", primary=True)
        btn_dash.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl(f"{web_url}/dashboard")
        ))
        btn_web_row.addStretch()
        btn_web_row.addWidget(btn_dash)
        wl.addLayout(btn_web_row)

        root.addWidget(web_grp)

        # ── Section 3: Registered Device ─────────────────────
        dev_grp = _grp("This Device")
        dl = QVBoxLayout(dev_grp)
        dl.setSpacing(8)

        dl.addLayout(_row_kv("Device ID",   device_id[:24] + "…"))
        dl.addLayout(_row_kv("Device name", device_name))
        dl.addLayout(_row_kv("OS",          device_os.capitalize()))
        dl.addLayout(_row_kv("Registered",
            "✓ Registered with backend" if registered else "⚠ Not yet registered",
            _ACCENT if registered else _GOLD))

        root.addWidget(dev_grp)

        root.addStretch()

        # ── Bottom close button ───────────────────────────────
        close_row = QHBoxLayout(); close_row.addStretch()
        close_btn = _btn("Close")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        root.addLayout(close_row)

        scroll.setWidget(content)
        outer.addWidget(scroll)

    # ── Local credential update ───────────────────────────────

    def _update_strength(self, pwd: str):
        score = 0
        if len(pwd) >= 8:  score += 1
        if len(pwd) >= 12: score += 1
        if any(c.isupper() for c in pwd): score += 1
        if any(c in "!@#$%^&*()-_=+[]{}|;:',.<>?/`~" for c in pwd): score += 1
        labels  = ["", "Weak", "Fair", "Strong", "Very strong"]
        colours = ["#888", "#dc3545", "#E59F00", "#1D9E75", "#1D9E75"]
        self._str_bar.setValue(score)
        self._str_bar.setStyleSheet(
            "QProgressBar{background:#222;border:none;border-radius:2px;}"
            f"QProgressBar::chunk{{background:{colours[score]};border-radius:2px;}}"
        )
        self._str_lbl.setText(labels[score] if pwd else "")
        self._str_lbl.setStyleSheet(f"font-size:10px;color:{colours[score]};")

    def _save_local(self):
        from src.security.mfa import (
            authenticate, load_credentials, _hash_password,
            _CRED_FILE, Session,
        )
        import json, os, stat

        curr_pass = self._curr_pass.text()
        curr_totp = self._curr_totp.text().strip()
        new_user  = self._new_user.text().strip()
        new_pass  = self._new_pass.text()
        new_conf  = self._new_conf.text()

        self._err_lbl.setText("")

        if not curr_pass or not curr_totp:
            self._err_lbl.setText("Current password and TOTP code are required.")
            return

        creds = load_credentials()
        if not creds:
            self._err_lbl.setText("No credentials on file.")
            return

        username = creds.get("username", "")
        ok, reason = authenticate(username, curr_pass, curr_totp)
        if not ok:
            self._err_lbl.setText(f"✗ Verification failed: {reason}")
            self._curr_totp.clear()
            return

        if not new_user and not new_pass:
            self._err_lbl.setText("Enter a new username or password to update.")
            return

        if new_pass:
            if len(new_pass) < 10:
                self._err_lbl.setText("New password must be at least 10 characters.")
                return
            if new_pass != new_conf:
                self._err_lbl.setText("New passwords do not match.")
                return

        if new_user:
            creds["username"] = new_user
        if new_pass:
            creds["password"] = _hash_password(new_pass)

        _CRED_FILE.write_text(json.dumps(creds, indent=2), encoding="utf-8")
        os.chmod(_CRED_FILE, stat.S_IRUSR | stat.S_IWUSR)

        from src.core.logger import OzoneLogger
        changes = []
        if new_user: changes.append(f"username → {new_user}")
        if new_pass: changes.append("password updated")
        OzoneLogger.get().ok(f"Profile updated: {', '.join(changes)}")

        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(
            self, "Profile updated",
            f"Changes saved: {', '.join(changes)}"
        )
        # Clear form
        for w in [self._curr_pass, self._curr_totp, self._new_user,
                  self._new_pass, self._new_conf]:
            w.clear()
        self.accept()


# ── Backwards-compatible alias so main_window.py import still works ──
UpdateProfileDialog = ProfileDialog
