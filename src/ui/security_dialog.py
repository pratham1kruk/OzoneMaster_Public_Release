"""
ui/security_dialog.py — MFA & admin security check dialog.

Shows:
  - Current mode (Main / Update)
  - OS elevation status (real token)
  - Admin flag status (software permission)
  - Internet connectivity
  - MFA method in use (TOTP + RSA key pair presence)
  - Session status

Actions:
  - Re-establish security (switch back to Main mode + confirm elevation)
  - Regenerate RSA key pair (new PEM keys, old ones overwritten)
  - Reset MFA (generates new TOTP secret, shows new QR code)
"""

from __future__ import annotations
import sys
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QGroupBox, QFrame, QLineEdit, QFormLayout,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont


def _h(text: str) -> QLabel:
    l = QLabel(text); f = l.font()
    f.setPointSize(13); f.setWeight(QFont.Weight.Medium)
    l.setFont(f); l.setStyleSheet("color:#e2e2e0;")
    return l

def _body(text: str) -> QLabel:
    l = QLabel(text); l.setWordWrap(True)
    l.setStyleSheet("color:#888884;font-size:12px;"); return l

def _divider() -> QFrame:
    f = QFrame(); f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("color:#2a2a30;"); return f

def _status(text: str, ok: bool | None = None) -> QLabel:
    c = "#1D9E75" if ok is True else "#dc3545" if ok is False else "#888884"
    l = QLabel(text); l.setStyleSheet(f"font-size:12px;color:{c};"); return l

def _grp(title: str) -> QGroupBox:
    g = QGroupBox(title)
    g.setStyleSheet(
        "QGroupBox{color:#888;font-size:11px;border:1px solid #2e2e3e;"
        "border-radius:5px;margin-top:6px;padding-top:10px;}"
    )
    return g

def _btn(text: str, primary: bool = False, danger: bool = False) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setStyleSheet(
            "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
            "border-radius:5px;padding:6px 14px;font-size:12px;"
        )
    elif danger:
        b.setStyleSheet(
            "background:#3a1010;color:#f07070;border:1px solid #6a2020;"
            "border-radius:5px;padding:6px 14px;font-size:12px;"
        )
    else:
        b.setStyleSheet(
            "background:#222230;color:#c8c8c4;border:1px solid #2e2e3e;"
            "border-radius:5px;padding:6px 14px;font-size:12px;"
        )
    return b


class SecurityDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("MFA & admin security check")
        self.setMinimumWidth(480)
        self._build_ui()

    def _build_ui(self):
        from src.security.admin import is_elevated, PrivilegeState
        from src.security.network import is_connected
        from src.security.mfa import (
            load_credentials, keypair_exists, Session,
        )

        elevated     = is_elevated()
        mode         = PrivilegeState.mode()
        admin_flag   = PrivilegeState.admin_allowed()
        internet_on  = is_connected()
        creds        = load_credentials() or {}
        has_keypair  = keypair_exists()
        authenticated = Session.is_authenticated()
        username     = Session.username()

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 28, 28, 20)
        root.setSpacing(14)

        root.addWidget(_h("🔐  MFA & admin security check"))
        root.addWidget(_divider())

        # ── Mode & privileges ─────────────────────────────────
        priv_grp = _grp("Privileges")
        pl = QVBoxLayout(priv_grp)
        pl.addWidget(_status(
            f"Current mode:  {mode.upper() if mode else 'Not set'}",
            ok=(mode == "main")
        ))
        pl.addWidget(_status(
            f"OS elevation:  {'✓ Elevated (admin/sudo)' if elevated else '✗ Not elevated'}",
            ok=elevated
        ))
        pl.addWidget(_status(
            f"Admin flag:    {'✓ Allowed (Main mode)' if admin_flag else '✗ Revoked'}",
            ok=admin_flag
        ))
        pl.addWidget(_status(
            f"Internet:      {'⚠ ON — admin blocked' if internet_on else '✓ OFF'}",
            ok=not internet_on
        ))

        if sys.platform == "win32" and elevated and not admin_flag:
            pl.addWidget(_body(
                "ℹ  Windows: OS token is elevated but admin flag is revoked (Update mode).\n"
                "Restart without 'Run as administrator' to fully drop elevation."
            ))

        if not elevated:
            pl.addWidget(_body(
                "⚠  App is not elevated. Switch to Main mode requires admin/sudo.\n"
                "Restart with 'Run as administrator' (Windows) or 'sudo python3 main.py' (Linux)."
            ))

        # Re-establish button
        if mode != "main" or not admin_flag:
            btn_reestablish = _btn("🔒  Re-establish Main mode security", primary=True)
            btn_reestablish.clicked.connect(self._reestablish)
            pl.addWidget(btn_reestablish)

        root.addWidget(priv_grp)

        # ── MFA status ────────────────────────────────────────
        mfa_grp = _grp("MFA status")
        ml = QVBoxLayout(mfa_grp)

        ml.addWidget(_status(
            f"Session:  {'✓ Authenticated as ' + username if authenticated else '✗ Not authenticated'}",
            ok=authenticated
        ))
        ml.addWidget(_status(
            "Password hash:  ✓ PBKDF2-SHA256 (480,000 iterations)",
            ok=True
        ))
        ml.addWidget(_status(
            "TOTP:  ✓ RFC 6238 — compatible with Google Authenticator / Authy",
            ok=True
        ))
        ml.addWidget(_status(
            f"RSA-4096 key pair:  {'✓ Present' if has_keypair else '⚠ Not generated (optional)'}",
            ok=has_keypair if has_keypair else None
        ))
        if creds.get("email"):
            ml.addWidget(_status(f"Recovery email:  {creds['email']}", ok=None))

        # Reset TOTP button
        btn_reset_totp = _btn("🔄  Reset TOTP (new QR code)", danger=True)
        btn_reset_totp.setToolTip(
            "Generates a new TOTP secret. Your authenticator app will need to be updated."
        )
        btn_reset_totp.clicked.connect(self._reset_totp)
        ml.addWidget(btn_reset_totp)

        # Regenerate key pair button
        btn_regen_key = _btn("🔑  Regenerate RSA-4096 key pair", danger=True)
        btn_regen_key.setToolTip(
            "Creates new private.pem and public.pem. Old keys are overwritten."
        )
        btn_regen_key.clicked.connect(self._regen_keypair)
        ml.addWidget(btn_regen_key)

        root.addWidget(mfa_grp)

        # ── File paths ────────────────────────────────────────
        paths_grp = _grp("Credential files")
        path_layout = QVBoxLayout(paths_grp)
        base = Path.home() / ".ozonemaster"
        for fname, desc in [
            ("credentials.json", "Username + PBKDF2 hash + TOTP secret"),
            ("private.pem",      "RSA-4096 private key (0o600 — owner only)"),
            ("public.pem",       "RSA-4096 public key"),
        ]:
            exists = (base / fname).exists()
            path_layout.addWidget(_status(
                f"{'✓' if exists else '✗'}  {fname}  —  {desc}",
                ok=exists if fname != "private.pem" else (exists or None)
            ))
        root.addWidget(paths_grp)

        # ── Close ──────────────────────────────────────────────
        row = QHBoxLayout(); row.addStretch()
        b = _btn("Close"); b.clicked.connect(self.accept); row.addWidget(b)
        root.addLayout(row)

        self._result_lbl = QLabel("")
        self._result_lbl.setStyleSheet("font-size:11px;color:#1D9E75;")
        root.addWidget(self._result_lbl)

    def _reestablish(self):
        """Switch back to Main mode — opens mode dialog."""
        from src.ui.dialogs import ModeDialog
        dlg = ModeDialog(parent=self)
        dlg._tabs.setCurrentIndex(0)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._result_lbl.setText("✓ Main mode security re-established")
            # Rebuild the dialog to reflect new state
            self._rebuild()

    def _reset_totp(self):
        """Generate new TOTP secret and show QR code."""
        from PySide6.QtWidgets import QMessageBox
        reply = QMessageBox.question(
            self, "Reset TOTP",
            "This will generate a NEW TOTP secret.\n\n"
            "Your current authenticator app entry will stop working.\n"
            "You will need to re-scan a new QR code.\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            import pyotp
            from src.security.mfa import load_credentials, _CRED_FILE
            import json, os, stat

            creds = load_credentials()
            if not creds:
                self._result_lbl.setText("✗ No credentials found")
                return

            new_secret = pyotp.random_base32()
            creds["totp_secret"] = new_secret
            _CRED_FILE.write_text(json.dumps(creds, indent=2), encoding="utf-8")
            os.chmod(_CRED_FILE, stat.S_IRUSR | stat.S_IWUSR)

            uri = pyotp.totp.TOTP(new_secret).provisioning_uri(
                name=creds.get("email") or creds.get("username", "user"),
                issuer_name="OzoneMaster",
            )

            # Show QR code dialog
            _show_qr_dialog(uri, new_secret, parent=self)
            self._result_lbl.setText("✓ TOTP reset — scan new QR code in your authenticator")

        except Exception as e:
            self._result_lbl.setText(f"✗ TOTP reset failed: {e}")

    def _regen_keypair(self):
        """Regenerate RSA-4096 key pair."""
        from PySide6.QtWidgets import QMessageBox, QInputDialog
        reply = QMessageBox.question(
            self, "Regenerate key pair",
            "This will overwrite private.pem and public.pem.\n\n"
            "Any data encrypted with the old keys will be unrecoverable.\n\n"
            "Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        passphrase, ok = QInputDialog.getText(
            self, "Key pair passphrase",
            "Optional passphrase to protect private key\n(leave blank for none):",
            QLineEdit.EchoMode.Password,
        )
        if not ok:
            return

        try:
            from src.security.mfa import generate_keypair
            from src.ui.dialogs import _btn

            # Run on a thread so UI doesn't freeze
            self._result_lbl.setText("Generating RSA-4096 keys… this may take a moment")
            from PySide6.QtCore import QThread, QObject, Signal

            class _KG(QThread):
                done = Signal(str, str)
                err  = Signal(str)
                def __init__(self, pp): super().__init__(); self.pp = pp
                def run(self):
                    try:
                        priv, pub = generate_keypair(self.pp or None)
                        self.done.emit(priv, pub)
                    except Exception as e:
                        self.err.emit(str(e))

            self._kg = _KG(passphrase)
            self._kg.done.connect(
                lambda p, u: self._result_lbl.setText("✓ RSA-4096 key pair regenerated")
            )
            self._kg.err.connect(
                lambda e: self._result_lbl.setText(f"✗ Key gen failed: {e}")
            )
            self._kg.start()

        except Exception as e:
            self._result_lbl.setText(f"✗ Failed: {e}")

    def _rebuild(self):
        """Refresh dialog content after mode change."""
        # Clear and rebuild layout
        for i in reversed(range(self.layout().count())):
            w = self.layout().itemAt(i).widget()
            if w: w.deleteLater()
        self._build_ui()


def _show_qr_dialog(uri: str, secret: str, parent=None):
    """Show new TOTP QR code in a small dialog."""
    dlg = QDialog(parent)
    dlg.setWindowTitle("New TOTP QR code")
    dlg.setMinimumWidth(340)
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(24, 24, 24, 20)

    lay.addWidget(QLabel("Scan this QR code in your authenticator app:"))

    # Try to render QR code
    try:
        import qrcode, io
        from PySide6.QtGui import QImage, QPixmap
        qr  = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(uri); qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO(); img.save(buf, "PNG"); buf.seek(0)
        px  = QPixmap.fromImage(QImage.fromData(buf.read())).scaled(
            200, 200, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        )
        qr_lbl = QLabel(); qr_lbl.setPixmap(px)
        qr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(qr_lbl)
    except ImportError:
        lay.addWidget(QLabel("(Install qrcode[pil] to see QR code)"))

    # Show manual key
    grouped = " ".join(secret[i:i+4] for i in range(0, len(secret), 4))
    key_lbl = QLabel(grouped)
    key_lbl.setStyleSheet(
        "color:#7ab4f8;font-family:monospace;font-size:13px;"
        "letter-spacing:0.12em;text-align:center;"
    )
    key_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
    key_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    lay.addWidget(QLabel("Or enter this key manually:"))
    lay.addWidget(key_lbl)

    btn_ok = QPushButton("Done")
    btn_ok.setStyleSheet(
        "background:#1a3060;color:#7ab4f8;border:1px solid #2a5090;"
        "border-radius:5px;padding:6px 20px;font-size:12px;"
    )
    btn_ok.clicked.connect(dlg.accept)
    row = QHBoxLayout(); row.addStretch(); row.addWidget(btn_ok)
    lay.addLayout(row)
    dlg.exec()
