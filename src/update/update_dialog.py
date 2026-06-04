"""
src/update/update_dialog.py
──────────────────────────────────────────────────────────────
Two dialogs shown when entering Update mode:

  ProLoginDialog  — verify Pro subscription via Vercel
  UpdateDialog    — download + apply a new GitHub release

Both match the OzoneMaster dark theme (ozone.qss colours).

Public helpers called from main_window._on_entered_update_mode:
  run_pro_check(parent)    → returns tier str
  run_update_check(parent) → starts background worker
──────────────────────────────────────────────────────────────
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from typing import Optional

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QProgressBar,
    QPlainTextEdit, QLineEdit, QFrame,
)
from PySide6.QtCore import Qt, QThread, Signal, QObject

from src.update.updater import UpdateWorker, current_version


# ── Theme (mirrors ozone.qss) ────────────────────────────────
_BG      = "#1a1a1e"
_CARD    = "#1e1e26"
_INPUT   = "#111114"
_BORDER  = "#2e2e3e"
_TEXT    = "#e2e2e0"
_MUTED   = "#888884"
_ACCENT  = "#1D9E75"
_BLUE    = "#7ab4f8"
_BTN_BG  = "#1a3060"
_BTN_BOR = "#2a5090"
_GOLD    = "#E59F00"
_DANGER  = "#f07070"

_BASE = (
    f"QDialog{{background:{_BG};border:1px solid {_BORDER};}}"
    f"QLabel{{color:{_MUTED};font-size:12px;}}"
    f"QLineEdit{{background:{_INPUT};color:{_TEXT};"
    f"border:1px solid {_BORDER};border-radius:5px;"
    f"padding:6px 10px;font-size:12px;}}"
    f"QLineEdit:focus{{border-color:{_BLUE};}}"
)


# ── Reusable widget helpers ───────────────────────────────────

def _lbl(text: str, color: str = _MUTED,
          size: int = 12, bold: bool = False) -> QLabel:
    w = QLabel(text)
    w.setWordWrap(True)
    w.setStyleSheet(
        f"color:{color};font-size:{size}px;"
        f"font-weight:{'600' if bold else '400'};"
    )
    return w


def _divider() -> QFrame:
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background:{_BORDER};")
    return f


def _btn_primary(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setStyleSheet(
        f"QPushButton{{background:{_BTN_BG};color:{_BLUE};"
        f"border:1px solid {_BTN_BOR};border-radius:5px;"
        f"padding:7px 20px;font-size:12px;}}"
        f"QPushButton:hover{{background:#1e3870;}}"
        f"QPushButton:disabled{{color:#444;border-color:#333;"
        f"background:#181828;}}"
    )
    return b


def _btn_ghost(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setStyleSheet(
        f"QPushButton{{background:#222230;color:#c8c8c4;"
        f"border:1px solid {_BORDER};border-radius:5px;"
        f"padding:7px 20px;font-size:12px;}}"
        f"QPushButton:hover{{background:#2a2a3a;}}"
    )
    return b


def _input(placeholder: str,
            echo=QLineEdit.EchoMode.Normal) -> QLineEdit:
    w = QLineEdit()
    w.setPlaceholderText(placeholder)
    w.setEchoMode(echo)
    w.setMinimumHeight(34)
    return w


# ════════════════════════════════════════════════════════════
# UPDATE DIALOG
# ════════════════════════════════════════════════════════════

class UpdateDialog(QDialog):
    """Shown when a newer GitHub release is available."""

    def __init__(self, tag: str, notes: str,
                 worker: UpdateWorker, parent=None):
        super().__init__(parent)
        self._worker = worker
        self.setWindowTitle("Update available")
        self.setMinimumWidth(460)
        self.setModal(True)
        self.setStyleSheet(_BASE)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        # Header
        hdr = QHBoxLayout()
        icon = QLabel("🛡"); icon.setStyleSheet("font-size:22px;")
        hdr.addWidget(icon)
        hdr.addSpacing(8)
        hdr.addWidget(_lbl(f"OzoneMaster {tag} is available",
                           color=_TEXT, size=15, bold=True))
        hdr.addStretch()
        lay.addLayout(hdr)

        lay.addWidget(
            _lbl(f"You are running version {current_version()}",
                 color=_MUTED, size=11)
        )

        # Release notes
        if notes.strip():
            box = QPlainTextEdit(notes.strip())
            box.setReadOnly(True)
            box.setFixedHeight(110)
            box.setStyleSheet(
                f"background:{_INPUT};color:#888884;"
                f"font-family:monospace;font-size:10px;"
                f"border:1px solid {_BORDER};"
                f"border-radius:4px;padding:6px;"
            )
            lay.addWidget(box)

        # Progress bar
        self._prog = QProgressBar()
        self._prog.setRange(0, 100)
        self._prog.setFixedHeight(5)
        self._prog.setTextVisible(False)
        self._prog.setVisible(False)
        self._prog.setStyleSheet(
            f"QProgressBar{{background:{_BORDER};"
            f"border-radius:2px;border:none;}}"
            f"QProgressBar::chunk{{background:{_ACCENT};"
            f"border-radius:2px;}}"
        )
        lay.addWidget(self._prog)

        self._status = _lbl("Download and install this update?",
                             color=_MUTED, size=11)
        lay.addWidget(self._status)

        # Buttons
        row = QHBoxLayout(); row.addStretch()
        self._later = _btn_ghost("Later")
        self._later.clicked.connect(self._on_later)
        row.addWidget(self._later)
        self._update = _btn_primary("✓  Update now")
        self._update.clicked.connect(self._on_update)
        row.addWidget(self._update)
        lay.addLayout(row)

        worker.signals.download_progress.connect(self._on_progress)
        worker.signals.applying.connect(self._on_applying)
        worker.signals.finished.connect(self._on_finished)

    def _on_later(self):
        self._worker.abort()
        self.reject()

    def _on_update(self):
        self._update.setEnabled(False)
        self._update.setText("Downloading…")
        self._later.setEnabled(False)
        self._prog.setVisible(True)
        self._set_status("Downloading — please wait…", _BLUE)
        self._worker.confirm()

    def _on_progress(self, done: int, total: int):
        if total > 0:
            self._prog.setValue(int(done / total * 100))
            self._set_status(
                f"Downloading… "
                f"{done/1_048_576:.1f} / {total/1_048_576:.1f} MB",
                _BLUE,
            )
        else:
            self._prog.setRange(0, 0)

    def _on_applying(self):
        self._prog.setRange(0, 0)
        self._set_status("Applying update…", _BLUE)

    def _on_finished(self, success: bool, msg: str):
        self._prog.setVisible(False)
        self._prog.setRange(0, 100)
        self._set_status(
            f"{'✓' if success else '✗'} {msg}",
            _ACCENT if success else _DANGER,
        )
        self._later.setText("Close")
        self._later.setEnabled(True)

    def _set_status(self, text: str, color: str):
        self._status.setText(text)
        self._status.setStyleSheet(f"color:{color};font-size:11px;")


# ════════════════════════════════════════════════════════════
# PRO LOGIN DIALOG
# ════════════════════════════════════════════════════════════

class _VerifySignals(QObject):
    done = Signal(bool, str)   # (success, tier)


class _VerifyWorker(QThread):
    def __init__(self, email: str, password: str):
        super().__init__()
        self.email    = email
        self.password = password
        self.signals  = _VerifySignals()

    def run(self):
        from src.security.pro_auth import login, verify_license
        from src.version import APP_VERSION
        # First try login to get fresh tokens
        ok, tier, msg = login(
            email=self.email,
            password=self.password,
            app_version=APP_VERSION,
        )
        if not ok:
            # Login failed — try verifying with existing session
            ok2, tier2 = verify_license(app_version=APP_VERSION)
            self.signals.done.emit(ok2, tier2)
            return
        self.signals.done.emit(ok, tier)


class ProLoginDialog(QDialog):
    """
    Shown when entering Update mode and the Pro token is
    missing, expired, or within 24 h of expiry.

    Shows current tier + expiry info at the top.
    User can skip (stay Free) or enter credentials to verify.
    """

    def __init__(self, parent=None, expired: bool = False):
        super().__init__(parent)
        self.setWindowTitle("OzoneMaster — Pro Account")
        self.setMinimumWidth(410)
        self.setModal(True)
        self.setStyleSheet(_BASE)

        self.result_tier = "free"
        self._worker: _VerifyWorker | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(14)

        # Header
        hdr = QHBoxLayout()
        icon = QLabel("⭐"); icon.setStyleSheet("font-size:20px;")
        hdr.addWidget(icon); hdr.addSpacing(8)
        hdr.addWidget(
            _lbl("Pro Account Verification", color=_TEXT, size=14, bold=True)
        )
        hdr.addStretch()
        lay.addLayout(hdr)

        # Current status card
        from src.security.pro_auth import (
            get_cached_tier, token_expiry_info, token_email,
        )
        tier       = get_cached_tier()
        valid, exp = token_expiry_info()

        card = QFrame()
        card.setStyleSheet(
            f"background:{_CARD};border:1px solid {_BORDER};"
            f"border-radius:6px;"
        )
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(14, 12, 14, 12)
        card_lay.setSpacing(6)

        tier_color = _ACCENT if tier == "pro" else _MUTED
        tier_text  = "● PRO" if tier == "pro" else "● FREE"
        card_lay.addWidget(_lbl(f"Current tier: {tier_text}",
                                color=tier_color, size=12, bold=True))

        if valid and exp:
            days = (exp - datetime.now(timezone.utc)).days
            col  = _ACCENT if days > 1 else _GOLD
            card_lay.addWidget(
                _lbl(f"Verified until {exp.strftime('%d %b %Y')} ({days}d remaining)",
                     color=col, size=11)
            )
        elif expired:
            card_lay.addWidget(
                _lbl("⚠ Verification expired — sign in to renew",
                     color=_GOLD, size=11)
            )
        else:
            card_lay.addWidget(
                _lbl("No active Pro token — sign in below to verify",
                     color=_MUTED, size=11)
            )

        cached_email = token_email()
        if cached_email:
            card_lay.addWidget(
                _lbl(f"Account: {cached_email}", color=_MUTED, size=11)
            )
        lay.addWidget(card)

        lay.addWidget(_divider())
        lay.addWidget(
            _lbl("Sign in with your OzoneMaster account:",
                 color=_TEXT, size=12)
        )

        # Form
        self._email = _input("Email address")
        if cached_email:
            self._email.setText(cached_email)
        lay.addWidget(self._email)

        self._pass = _input("Password", QLineEdit.EchoMode.Password)
        self._pass.returnPressed.connect(self._on_verify)
        lay.addWidget(self._pass)

        self._err = _lbl("", color=_DANGER, size=11)
        lay.addWidget(self._err)

        lay.addWidget(_divider())

        # Buttons
        row = QHBoxLayout(); row.addStretch()
        self._skip = _btn_ghost("Skip (stay Free)")
        self._skip.clicked.connect(self._on_skip)
        row.addWidget(self._skip)
        self._verify = _btn_primary("✓  Verify Pro")
        self._verify.clicked.connect(self._on_verify)
        row.addWidget(self._verify)
        lay.addLayout(row)

        # Upgrade link
        from src.security.runtime_config import website_url
        link_row = QHBoxLayout(); link_row.addStretch()
        lnk = QLabel(
            f'<a href="{website_url()}/pricing" '
            f'style="color:{_BLUE};font-size:11px;'
            f'text-decoration:none;">↗ No account? Upgrade to Pro</a>'
        )
        lnk.setOpenExternalLinks(True)
        link_row.addWidget(lnk)
        lay.addLayout(link_row)

    def _on_skip(self):
        self.result_tier = "free"
        self.accept()

    def _on_verify(self):
        email = self._email.text().strip()
        pwd   = self._pass.text()
        if not email or not pwd:
            self._err.setText("Email and password are required.")
            return

        self._verify.setEnabled(False)
        self._verify.setText("Verifying…")
        self._skip.setEnabled(False)
        self._err.setText("")

        self._worker = _VerifyWorker(email, pwd)
        self._worker.signals.done.connect(self._on_done)
        self._worker.start()

    def _on_done(self, success: bool, tier: str):
        if success:
            self.result_tier = tier
            self.accept()
        else:
            self._err.setText("✗ Verification failed — check email and password")
            self._verify.setEnabled(True)
            self._verify.setText("✓  Verify Pro")
            self._skip.setEnabled(True)


# ════════════════════════════════════════════════════════════
# Public helpers — called from main_window
# ════════════════════════════════════════════════════════════

_update_worker: UpdateWorker | None = None   # keep alive


def run_update_check(parent=None):
    """
    Start background update check.
    Shows UpdateDialog if a newer release is found on GitHub.
    Completely silent if no update or network unreachable.
    Call when entering Update mode.
    """
    global _update_worker
    _update_worker = UpdateWorker()

    def _found(tag: str, notes: str):
        dlg = UpdateDialog(tag, notes, _update_worker, parent=parent)
        dlg.exec()

    _update_worker.signals.update_found.connect(_found)
    _update_worker.start()


def _needs_refresh_check(exp) -> bool:
    """True if expiry is within 24 hours."""
    if exp is None:
        return True
    from datetime import datetime, timezone, timedelta
    return exp < datetime.now(timezone.utc) + timedelta(hours=24)


def run_pro_check(parent=None) -> str:
    """
    Check cached Pro token. Show ProLoginDialog only if:
      - no token exists, OR
      - token expired, OR
      - token expires within 24 h
    Returns final tier ('free' or 'pro').
    Call when entering Update mode.
    """
    from src.security.pro_auth import (
        get_cached_tier, token_expiry_info, is_logged_in,
        verify_license,
    )
    from src.version import APP_VERSION
    valid, exp = token_expiry_info()

    # If we have a valid session, try a silent license verify first
    if is_logged_in() and (not valid or _needs_refresh_check(exp)):
        ok, tier = verify_license(app_version=APP_VERSION)
        if ok:
            return tier

    # Token still fine — no dialog needed
    if valid and not _needs_refresh_check(exp):
        return get_cached_tier()

    # Need credentials — show dialog
    from src.security.pro_auth import _load as _load_token
    cached  = _load_token()
    expired = not valid and cached is not None
    dlg = ProLoginDialog(parent=parent, expired=expired)
    dlg.exec()
    return dlg.result_tier