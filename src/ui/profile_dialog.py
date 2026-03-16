"""
ui/profile_dialog.py — Update profile (username, password) dialog.

Validates:
  - Current password must match before any change is allowed
  - New password minimum 10 chars
  - Username cannot be empty
  - TOTP code required to confirm identity before saving

Changes are written to ~/.ozonemaster/credentials.json with same
PBKDF2-SHA256 hashing as initial setup.
"""

from __future__ import annotations
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QFormLayout, QProgressBar, QFrame,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont


def _h(text: str) -> QLabel:
    l = QLabel(text); f = l.font()
    f.setPointSize(13); f.setWeight(QFont.Weight.Medium)
    l.setFont(f); l.setStyleSheet("color:#e2e2e0;"); return l

def _body(text: str) -> QLabel:
    l = QLabel(text); l.setWordWrap(True)
    l.setStyleSheet("color:#888884;font-size:12px;"); return l

def _divider() -> QFrame:
    f = QFrame(); f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("color:#2a2a30;"); return f

def _inp(placeholder: str = "", password: bool = False) -> QLineEdit:
    e = QLineEdit(); e.setPlaceholderText(placeholder)
    e.setMinimumHeight(34)
    if password: e.setEchoMode(QLineEdit.EchoMode.Password)
    return e

def _btn(text: str, primary: bool = False, danger: bool = False) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setStyleSheet(
            "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            "border-radius:5px;padding:7px 20px;font-size:12px;"
        )
    elif danger:
        b.setStyleSheet(
            "background:#3a1010;color:#f07070;border:1px solid #6a2020;"
            "border-radius:5px;padding:7px 20px;font-size:12px;"
        )
    else:
        b.setStyleSheet(
            "background:#222230;color:#c8c8c4;border:1px solid #2e2e3e;"
            "border-radius:5px;padding:7px 20px;font-size:12px;"
        )
    return b


class UpdateProfileDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Update profile")
        self.setMinimumWidth(400)
        self._build_ui()

    def _build_ui(self):
        from src.security.mfa import load_credentials, Session

        creds    = load_credentials() or {}
        username = creds.get("username", "")

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20)
        root.setSpacing(12)

        root.addWidget(_h("👤  Update profile"))
        root.addWidget(_body(
            "Enter your current password and TOTP code to verify your identity "
            "before making any changes."
        ))
        root.addWidget(_divider())

        form = QFormLayout(); form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        # Current credentials verification
        self._curr_pass = _inp("Current password", password=True)
        self._curr_totp = _inp("6-digit TOTP code")
        self._curr_totp.setMaxLength(6)
        self._curr_totp.textChanged.connect(
            lambda t: self._curr_totp.setText("".join(c for c in t if c.isdigit()))
            if any(not c.isdigit() for c in t) else None
        )
        form.addRow("Current password", self._curr_pass)
        form.addRow("MFA code", self._curr_totp)
        root.addLayout(form)

        root.addWidget(_divider())
        root.addWidget(_body("New values (leave blank to keep unchanged):"))

        form2 = QFormLayout(); form2.setSpacing(10)
        form2.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self._new_user = _inp(f"New username  (current: {username})")
        self._new_pass = _inp("New password (min 10 chars)", password=True)
        self._new_conf = _inp("Confirm new password", password=True)
        form2.addRow("New username", self._new_user)
        form2.addRow("New password", self._new_pass)
        form2.addRow("Confirm", self._new_conf)
        root.addLayout(form2)

        # Password strength bar
        self._str_bar = QProgressBar()
        self._str_bar.setRange(0, 4); self._str_bar.setValue(0)
        self._str_bar.setFixedHeight(4); self._str_bar.setTextVisible(False)
        self._str_bar.setStyleSheet(
            "QProgressBar{background:#222;border:none;border-radius:2px;}"
            "QProgressBar::chunk{background:#1D9E75;border-radius:2px;}"
        )
        self._str_lbl = QLabel("")
        self._str_lbl.setStyleSheet("font-size:10px;color:#666;")
        root.addWidget(self._str_bar)
        root.addWidget(self._str_lbl)
        self._new_pass.textChanged.connect(self._update_strength)

        self._err_lbl = QLabel("")
        self._err_lbl.setStyleSheet("font-size:11px;color:#dc3545;")
        self._err_lbl.setWordWrap(True)
        root.addWidget(self._err_lbl)

        row = QHBoxLayout(); row.addStretch()
        bc = _btn("Cancel"); bc.clicked.connect(self.reject); row.addWidget(bc)
        bs = _btn("Save changes", primary=True)
        bs.clicked.connect(self._save)
        row.addWidget(bs)
        root.addLayout(row)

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

    def _save(self):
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

        # Must provide current password + TOTP
        if not curr_pass or not curr_totp:
            self._err_lbl.setText("Current password and TOTP code are required.")
            return

        # Verify current credentials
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

        # Nothing to change?
        if not new_user and not new_pass:
            self._err_lbl.setText("Enter a new username or password to update.")
            return

        # Validate new password
        if new_pass:
            if len(new_pass) < 10:
                self._err_lbl.setText("New password must be at least 10 characters.")
                return
            if new_pass != new_conf:
                self._err_lbl.setText("New passwords do not match.")
                return

        # Apply changes
        if new_user:
            creds["username"] = new_user

        if new_pass:
            creds["password"] = _hash_password(new_pass)

        # Save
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
            f"Profile updated successfully.\n"
            f"Changes: {', '.join(changes)}"
        )
        self.accept()
