"""
ui/setup_wizard.py — First-run setup wizard.

Steps:
  1. Welcome
  2. Create username + password (with strength meter)
  3. Contact info (email, phone — for support/recovery)
  4. TOTP setup — shows QR code + manual key, asks for verification code
  5. Asymmetric key pair — optional RSA-4096 generation
  6. Done

Shown automatically when credentials do not exist on first launch.
Never shown again once setup is complete.
"""

from __future__ import annotations

import io
from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QCheckBox, QProgressBar, QWidget, QStackedWidget,
    QFormLayout, QFrame,
)
from PySide6.QtCore import Qt, QThread, Signal, QObject
from PySide6.QtGui import QPixmap, QImage, QFont, QColor

from src.security.mfa import setup_credentials, generate_keypair, authenticate
from src.core.logger import OzoneLogger


# ─────────────────────────────────────────────
# Optional: qrcode library for QR rendering
# ─────────────────────────────────────────────

def _make_qr_pixmap(uri: str, size: int = 200) -> QPixmap | None:
    """Render the TOTP provisioning URI as a QR code pixmap."""
    try:
        import qrcode                           # pip install qrcode[pil]
        from PIL import Image as PilImage       # comes with qrcode[pil]

        qr = qrcode.QRCode(box_size=6, border=2)
        qr.add_data(uri)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")

        # PIL Image → PNG bytes → QPixmap
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        qimage = QImage.fromData(buf.read())
        if qimage.isNull():
            return None
        return QPixmap.fromImage(qimage).scaled(
            size, size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    except ImportError:
        return None
    except Exception:
        return None


# ─────────────────────────────────────────────
# Keypair generation worker
# ─────────────────────────────────────────────

class KeygenSignals(QObject):
    finished = Signal(str, str)   # private_pem, public_pem
    error    = Signal(str)


class KeygenWorker(QThread):
    def __init__(self, passphrase: str | None = None):
        super().__init__()
        self.passphrase = passphrase
        self.signals = KeygenSignals()

    def run(self):
        try:
            priv, pub = generate_keypair(self.passphrase or None)
            self.signals.finished.emit(priv, pub)
        except Exception as e:
            self.signals.error.emit(str(e))


# ─────────────────────────────────────────────
# Shared style helpers
# ─────────────────────────────────────────────

def _h1(text: str) -> QLabel:
    lbl = QLabel(text)
    f = lbl.font()
    if f.pointSize() > 0:
        f.setPointSize(16)
    else:
        f.setPixelSize(20)
    f.setWeight(QFont.Weight.Medium)
    lbl.setFont(f)
    lbl.setStyleSheet("color: #e2e2e0;")
    return lbl


def _body(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet("color: #888884; font-size: 12px; line-height: 1.6;")
    return lbl


def _field(placeholder: str, echo: QLineEdit.EchoMode = QLineEdit.EchoMode.Normal) -> QLineEdit:
    f = QLineEdit()
    f.setPlaceholderText(placeholder)
    f.setEchoMode(echo)
    f.setMinimumHeight(34)
    return f


def _btn(text: str, primary: bool = False) -> QPushButton:
    b = QPushButton(text)
    if primary:
        b.setStyleSheet(
            "background: #1a3060; color: #7ab4f8; border: 1px solid #2a5090;"
            "border-radius: 5px; padding: 7px 20px; font-size: 13px;"
        )
    else:
        b.setStyleSheet(
            "background: #222230; color: #c8c8c4; border: 1px solid #2e2e3e;"
            "border-radius: 5px; padding: 7px 20px; font-size: 13px;"
        )
    return b


def _divider() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setStyleSheet("color: #2a2a30;")
    return line


# ─────────────────────────────────────────────
# Individual step pages
# ─────────────────────────────────────────────

class WelcomePage(QWidget):
    def __init__(self):
        super().__init__()
        l = QVBoxLayout(self)
        l.setSpacing(16)
        l.setContentsMargins(0, 0, 0, 0)

        logo = QLabel("🛡 OzoneMaster")
        logo.setStyleSheet("font-size: 28px; color: #1D9E75; font-weight: 600;")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)

        l.addStretch()
        l.addWidget(logo)
        l.addSpacing(8)
        l.addWidget(_h1("Welcome to OzoneMaster"))
        l.addWidget(_body(
            "This wizard will help you set up your account, multi-factor authentication, "
            "and an optional encryption key pair.\n\n"
            "All credentials are stored locally on your machine — nothing is sent to any server."
        ))
        l.addStretch()


class CredentialsPage(QWidget):
    def __init__(self):
        super().__init__()
        l = QVBoxLayout(self)
        l.setSpacing(12)
        l.setContentsMargins(0, 0, 0, 0)

        l.addWidget(_h1("Create your account"))
        l.addWidget(_body("Your username and password protect access to OzoneMaster."))
        l.addWidget(_divider())

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)

        self.username = _field("e.g. pratham")
        self.password = _field("At least 10 characters", QLineEdit.EchoMode.Password)
        self.confirm  = _field("Repeat password",         QLineEdit.EchoMode.Password)

        form.addRow("Username", self.username)
        form.addRow("Password", self.password)
        form.addRow("Confirm",  self.confirm)
        l.addLayout(form)

        # Password strength bar
        self.strength_bar = QProgressBar()
        self.strength_bar.setRange(0, 4)
        self.strength_bar.setValue(0)
        self.strength_bar.setFixedHeight(5)
        self.strength_bar.setTextVisible(False)
        self.strength_bar.setStyleSheet(
            "QProgressBar { background:#222228; border:none; border-radius:2px; }"
            "QProgressBar::chunk { background:#1D9E75; border-radius:2px; }"
        )
        self.strength_label = QLabel("Enter a password")
        self.strength_label.setStyleSheet("color:#666; font-size:10px;")
        l.addWidget(self.strength_bar)
        l.addWidget(self.strength_label)

        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color: #dc3545; font-size: 11px;")
        l.addWidget(self.error_label)
        l.addStretch()

        self.password.textChanged.connect(self._update_strength)

    def _update_strength(self, pwd: str):
        score = 0
        if len(pwd) >= 8:  score += 1
        if len(pwd) >= 12: score += 1
        if any(c.isupper() for c in pwd): score += 1
        if any(c in "!@#$%^&*()-_=+[]{}|;:',.<>?/`~" for c in pwd): score += 1

        labels = ["Too short", "Weak", "Fair", "Strong", "Very strong"]
        colours = ["#dc3545", "#E59F00", "#E59F00", "#1D9E75", "#1D9E75"]
        self.strength_bar.setValue(score)
        self.strength_bar.setStyleSheet(
            "QProgressBar { background:#222228; border:none; border-radius:2px; }"
            f"QProgressBar::chunk {{ background:{colours[score]}; border-radius:2px; }}"
        )
        self.strength_label.setText(labels[score])
        self.strength_label.setStyleSheet(f"color:{colours[score]}; font-size:10px;")

    def validate(self) -> tuple[bool, str]:
        u = self.username.text().strip()
        p = self.password.text()
        c = self.confirm.text()
        if not u:
            return False, "Username cannot be empty."
        if len(p) < 10:
            return False, "Password must be at least 10 characters."
        if p != c:
            return False, "Passwords do not match."
        return True, ""


class ContactPage(QWidget):
    def __init__(self):
        super().__init__()
        l = QVBoxLayout(self)
        l.setSpacing(12)
        l.setContentsMargins(0, 0, 0, 0)

        l.addWidget(_h1("Contact info"))
        l.addWidget(_body(
            "Used only for support and recovery. Optional — you can skip this step."
        ))
        l.addWidget(_divider())

        form = QFormLayout()
        form.setSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.email = _field("you@example.com")
        self.phone = _field("+91 9XXXXXXXXX (optional)")
        form.addRow("Email", self.email)
        form.addRow("Phone", self.phone)
        l.addLayout(form)
        l.addStretch()


class TOTPPage(QWidget):
    def __init__(self):
        super().__init__()
        self._uri = ""
        l = QVBoxLayout(self)
        l.setSpacing(12)
        l.setContentsMargins(0, 0, 0, 0)

        l.addWidget(_h1("Set up authenticator"))
        l.addWidget(_body(
            "Scan the QR code with Google Authenticator, Authy, or any TOTP app. "
            "Then enter the 6-digit code to verify."
        ))
        l.addWidget(_divider())

        # QR code placeholder
        self.qr_label = QLabel("QR code will appear here")
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setFixedSize(200, 200)
        self.qr_label.setStyleSheet(
            "background: #fff; color: #333; font-size: 11px; border-radius: 6px;"
        )

        # Manual key display
        self.manual_key = QLabel("")
        self.manual_key.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.manual_key.setStyleSheet(
            "color: #7ab4f8; font-family: monospace; font-size: 13px; letter-spacing: 0.1em;"
        )
        self.manual_key.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        qr_row = QHBoxLayout()
        qr_row.addStretch()
        qr_col = QVBoxLayout()
        qr_col.addWidget(self.qr_label)
        qr_col.addSpacing(6)
        qr_col.addWidget(_body("Or enter this key manually:"))
        qr_col.addWidget(self.manual_key)
        qr_row.addLayout(qr_col)
        qr_row.addStretch()
        l.addLayout(qr_row)

        # Verification
        verify_row = QHBoxLayout()
        self.code_input = _field("6-digit code")
        self.code_input.setMaxLength(6)
        self.code_input.setFixedWidth(140)
        self.btn_verify = _btn("Verify", primary=True)
        verify_row.addWidget(QLabel("Enter code:"))
        verify_row.addWidget(self.code_input)
        verify_row.addWidget(self.btn_verify)
        verify_row.addStretch()
        l.addLayout(verify_row)

        self.verify_label = QLabel("")
        self.verify_label.setStyleSheet("font-size: 11px;")
        l.addWidget(self.verify_label)
        l.addStretch()

    def set_uri(self, uri: str, secret: str):
        self._uri = uri
        if not secret:
            return

        # Show the raw secret grouped in 4s for manual entry
        grouped = " ".join(secret[i:i+4] for i in range(0, len(secret), 4))
        self.manual_key.setText(grouped)

        px = _make_qr_pixmap(uri, size=200)
        if px:
            self.qr_label.setPixmap(px)
            self.qr_label.setText("")
            self.qr_label.setStyleSheet(
                "background: #fff; border-radius: 6px;"
            )
        else:
            self.qr_label.setPixmap(QPixmap())
            self.qr_label.setText(
                "Install qrcode to show QR:\n\n"
                "pip install qrcode[pil]\n\n"
                "Use the manual key below ↓"
            )
            self.qr_label.setStyleSheet(
                "background: #1a1a22; color: #E59F00; font-size: 11px;"
                "border: 1px dashed #444; border-radius: 6px; padding: 12px;"
            )

    def set_verified(self, ok: bool):
        if ok:
            self.verify_label.setText("✓ Code verified successfully")
            self.verify_label.setStyleSheet("color: #1D9E75; font-size: 11px;")
            self.btn_verify.setEnabled(False)
            self.code_input.setEnabled(False)
        else:
            self.verify_label.setText("✗ Invalid code — try again")
            self.verify_label.setStyleSheet("color: #dc3545; font-size: 11px;")


class KeypairPage(QWidget):
    def __init__(self):
        super().__init__()
        l = QVBoxLayout(self)
        l.setSpacing(12)
        l.setContentsMargins(0, 0, 0, 0)

        l.addWidget(_h1("Encryption key pair"))
        l.addWidget(_body(
            "An RSA-4096 key pair adds a second layer of encryption to stored secrets. "
            "This is optional but strongly recommended.\n\n"
            "The private key never leaves your machine."
        ))
        l.addWidget(_divider())

        self.chk_generate = QCheckBox("Generate RSA-4096 key pair (recommended)")
        self.chk_generate.setChecked(True)
        l.addWidget(self.chk_generate)

        passphrase_lbl = QLabel("Passphrase to protect private key (optional):")
        passphrase_lbl.setStyleSheet("color:#888; font-size:12px; margin-top:8px;")
        self.passphrase = _field("Leave blank for no passphrase", QLineEdit.EchoMode.Password)
        l.addWidget(passphrase_lbl)
        l.addWidget(self.passphrase)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("font-size: 11px; color: #666;")
        l.addWidget(self.status_label)

        self.spinner = QProgressBar()
        self.spinner.setRange(0, 0)   # indeterminate
        self.spinner.setFixedHeight(5)
        self.spinner.setTextVisible(False)
        self.spinner.setVisible(False)
        self.spinner.setStyleSheet(
            "QProgressBar { background:#222228; border:none; border-radius:2px; }"
            "QProgressBar::chunk { background:#3B8BD4; border-radius:2px; }"
        )
        l.addWidget(self.spinner)
        l.addStretch()

    def set_generating(self, busy: bool):
        self.spinner.setVisible(busy)
        self.chk_generate.setEnabled(not busy)
        self.passphrase.setEnabled(not busy)
        if busy:
            self.status_label.setText("Generating RSA-4096 key pair… this may take a moment")
            self.status_label.setStyleSheet("color:#7ab4f8; font-size:11px;")

    def set_done(self, ok: bool, msg: str = ""):
        self.spinner.setVisible(False)
        if ok:
            self.status_label.setText("✓ Key pair generated and saved to ~/.ozonemaster/")
            self.status_label.setStyleSheet("color:#1D9E75; font-size:11px;")
        else:
            self.status_label.setText(f"✗ {msg}")
            self.status_label.setStyleSheet("color:#dc3545; font-size:11px;")


class DonePage(QWidget):
    def __init__(self):
        super().__init__()
        l = QVBoxLayout(self)
        l.setSpacing(16)
        l.setContentsMargins(0, 0, 0, 0)
        l.addStretch()

        icon = QLabel("✓")
        icon.setStyleSheet("font-size: 48px; color: #1D9E75;")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        l.addWidget(icon)

        l.addWidget(_h1("Setup complete"))
        l.addWidget(_body(
            "OzoneMaster is ready to use.\n\n"
            "Each time you launch the app you'll be asked for your username, "
            "password, and MFA code.\n\n"
            "Tip: keep your TOTP app installed — you'll need it every session."
        ))
        l.addStretch()


# ─────────────────────────────────────────────
# Wizard shell
# ─────────────────────────────────────────────

STEPS = ["Welcome", "Account", "Contact", "Authenticator", "Key pair", "Done"]


class SetupWizard(QDialog):
    """
    Multi-step first-run setup dialog.
    Call SetupWizard.run_if_needed(parent) to show it only when required.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OzoneMaster — First-time setup")
        self.setMinimumSize(520, 480)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)

        self._step = 0
        self._totp_uri = ""
        self._totp_secret = ""
        self._totp_verified = False
        self._log = OzoneLogger.get()

        self._build_ui()

    # ── UI ────────────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Header ──
        header = QWidget()
        header.setFixedHeight(56)
        header.setStyleSheet("background: #111114; border-bottom: 1px solid #2a2a30;")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(24, 0, 24, 0)

        self.step_label = QLabel("Step 1 of 6 — Welcome")
        self.step_label.setStyleSheet("color: #888; font-size: 11px;")
        hl.addWidget(self.step_label)
        hl.addStretch()

        # Step dots
        self.dots_layout = QHBoxLayout()
        self.dots_layout.setSpacing(6)
        self._dots: list[QLabel] = []
        for i in range(len(STEPS)):
            dot = QLabel("●")
            dot.setStyleSheet("font-size: 10px; color: #2e2e3e;")
            self._dots.append(dot)
            self.dots_layout.addWidget(dot)
        hl.addLayout(self.dots_layout)
        root.addWidget(header)

        # ── Pages ──
        self.pages = QStackedWidget()
        self.pages.setContentsMargins(24, 20, 24, 8)

        self.page_welcome     = WelcomePage()
        self.page_credentials = CredentialsPage()
        self.page_contact     = ContactPage()
        self.page_totp        = TOTPPage()
        self.page_keypair     = KeypairPage()
        self.page_done        = DonePage()

        for page in (self.page_welcome, self.page_credentials, self.page_contact,
                     self.page_totp, self.page_keypair, self.page_done):
            container = QWidget()
            cl = QVBoxLayout(container)
            cl.setContentsMargins(24, 20, 24, 8)
            cl.addWidget(page)
            self.pages.addWidget(container)

        root.addWidget(self.pages)

        # ── Footer ──
        footer = QWidget()
        footer.setStyleSheet("background: #111114; border-top: 1px solid #2a2a30;")
        fl = QHBoxLayout(footer)
        fl.setContentsMargins(24, 12, 24, 12)

        self.btn_back = _btn("← Back")
        self.btn_back.setEnabled(False)
        self.btn_back.clicked.connect(self._go_back)

        self.btn_next = _btn("Next →", primary=True)
        self.btn_next.clicked.connect(self._go_next)

        self.btn_skip = _btn("Skip")
        self.btn_skip.clicked.connect(self._skip)
        self.btn_skip.setVisible(False)

        fl.addWidget(self.btn_back)
        fl.addStretch()
        fl.addWidget(self.btn_skip)
        fl.addWidget(self.btn_next)
        root.addWidget(footer)

        # Wire TOTP verify button
        self.page_totp.btn_verify.clicked.connect(self._verify_totp)

        self._update_ui()

    def _update_ui(self):
        n = len(STEPS)
        self.step_label.setText(f"Step {self._step + 1} of {n} — {STEPS[self._step]}")
        self.pages.setCurrentIndex(self._step)
        self.btn_back.setEnabled(self._step > 0)
        self.btn_next.setText("Finish" if self._step == n - 1 else "Next →")

        # Skip button only on Contact and Keypair pages
        self.btn_skip.setVisible(self._step in (2, 4))

        # Update dots
        for i, dot in enumerate(self._dots):
            if i < self._step:
                dot.setStyleSheet("font-size: 10px; color: #1D9E75;")
            elif i == self._step:
                dot.setStyleSheet("font-size: 10px; color: #7ab4f8;")
            else:
                dot.setStyleSheet("font-size: 10px; color: #2e2e3e;")

    # ── Navigation ────────────────────────────────────────────

    def _go_next(self):
        step = self._step

        # Validate credentials page
        if step == 1:
            ok, msg = self.page_credentials.validate()
            if not ok:
                self.page_credentials.error_label.setText(msg)
                return
            self.page_credentials.error_label.setText("")

            # Create credentials + get TOTP URI
            email  = ""   # filled in next step; we'll finalize on step 3
            uri = setup_credentials(
                username=self.page_credentials.username.text().strip(),
                password=self.page_credentials.password.text(),
                email=email,
            )
            self._totp_uri = uri
            # Extract secret from URI for manual display
            import urllib.parse
            params = urllib.parse.parse_qs(urllib.parse.urlparse(uri).query)
            self._totp_secret = params.get("secret", [""])[0]

        # Leaving Contact page (step 2) → arriving at TOTP page (step 3)
        if step == 2:
            # Persist contact info if entered
            email = self.page_contact.email.text().strip()
            phone = self.page_contact.phone.text().strip()
            if email or phone:
                from src.security.mfa import load_credentials, _CRED_FILE
                import json
                creds = load_credentials()
                if creds:
                    creds["email"] = email
                    creds["phone"] = phone
                    _CRED_FILE.write_text(json.dumps(creds, indent=2), encoding="utf-8")

            # Prime the TOTP page NOW — it will be the next page shown
            self.page_totp.set_uri(self._totp_uri, self._totp_secret)

        # Must verify TOTP before advancing past step 3
        if step == 3 and not self._totp_verified:
            self.page_totp.verify_label.setText("Please verify your MFA code first")
            self.page_totp.verify_label.setStyleSheet("color:#E59F00; font-size:11px;")
            return

        # Keypair generation at step 4
        if step == 4 and self.page_keypair.chk_generate.isChecked():
            self._generate_keypair()
            return  # _generate_keypair will advance on completion

        # Done
        if step == len(STEPS) - 1:
            self.accept()
            return

        self._step += 1
        self._update_ui()

    def _go_back(self):
        if self._step > 0:
            self._step -= 1
            self._update_ui()
            # Re-prime TOTP page if navigating back to it
            if self._step == 3 and self._totp_uri:
                self.page_totp.set_uri(self._totp_uri, self._totp_secret)

    def _skip(self):
        self._step += 1
        self._update_ui()

    # ── TOTP verification ─────────────────────────────────────

    def _verify_totp(self):
        import pyotp
        from src.security.mfa import load_credentials
        creds = load_credentials()
        if creds is None:
            return
        totp  = pyotp.TOTP(creds["totp_secret"])
        code  = self.page_totp.code_input.text().strip()
        valid = totp.verify(code, valid_window=1)
        self._totp_verified = valid
        self.page_totp.set_verified(valid)
        if valid:
            self._log.ok("TOTP verified during setup")

    # ── Key pair generation ───────────────────────────────────

    def _generate_keypair(self):
        self.page_keypair.set_generating(True)
        self.btn_next.setEnabled(False)
        passphrase = self.page_keypair.passphrase.text() or None

        self._keygen_worker = KeygenWorker(passphrase=passphrase)
        self._keygen_worker.signals.finished.connect(self._on_keygen_done)
        self._keygen_worker.signals.error.connect(self._on_keygen_error)
        self._keygen_worker.start()

    def _on_keygen_done(self, _priv, _pub):
        self.page_keypair.set_generating(False)
        self.page_keypair.set_done(True)
        self.btn_next.setEnabled(True)
        self._log.ok("RSA-4096 key pair generated")
        self._step += 1
        self._update_ui()

    def _on_keygen_error(self, err: str):
        self.page_keypair.set_generating(False)
        self.page_keypair.set_done(False, err)
        self.btn_next.setEnabled(True)
        self._log.error(f"Key pair generation failed: {err}")
        self._step += 1
        self._update_ui()

    # ── Class-level helper ────────────────────────────────────

    @classmethod
    def run_if_needed(cls, parent=None) -> bool:
        """
        Show the wizard if credentials don't exist yet.
        Returns True if setup completed, False if already set up or cancelled.
        """
        from src.security.mfa import credentials_exist
        if credentials_exist():
            return False
        wizard = cls(parent)
        return wizard.exec() == QDialog.DialogCode.Accepted
