"""ui/splash.py — OzoneMaster in-window splash overlay.

Painted as a child QWidget that covers the entire MainWindow.
It is NOT a separate OS window — it sits on top of the app's
own surface, so the login dialog (also a child of MainWindow)
always renders above it correctly.
"""

from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QFont, QFontMetrics,
    QLinearGradient, QRadialGradient, QPen, QBrush,
    QPainterPath, QConicalGradient,
)
import math

APP_VERSION = "1.0.0"
_TOTAL_MS   = 3000
_TICK_MS    = 16


class OzoneSplashOverlay(QWidget):
    """
    Full-window overlay painted as a child of MainWindow.

        self._splash = OzoneSplashOverlay(self)
        self._splash.start(on_done=self.run_startup_sequence)
    """

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setAutoFillBackground(False)
        self._resize_to_parent()

        self._t       = 0
        self._phase   = 0.0
        self._on_done = None

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(_TICK_MS)
        self._tick_timer.timeout.connect(self._tick)

        # _done_timer removed — splash is dismissed manually via dismiss()

    def start(self, on_done=None):
        self._on_done = on_done
        self._resize_to_parent()
        self.raise_()
        self.show()
        self._tick_timer.start()
        # No auto-dismiss timer — splash stays until dismiss() is called

    def _resize_to_parent(self):
        if self.parent():
            self.setGeometry(self.parent().rect())

    def resizeEvent(self, e):
        self._resize_to_parent()

    def _tick(self):
        self._t    += 1
        self._phase = min(1.0, (self._t * _TICK_MS) / _TOTAL_MS)
        self.update()

    def dismiss(self):
        """Call this when you want the splash to disappear."""
        self._tick_timer.stop()
        self.hide()

    def _finish(self):
        # kept for internal timer use if needed — not used in normal flow
        self.dismiss()
        if self._on_done:
            self._on_done()

    def paintEvent(self, _event):
        W = self.width()
        H = self.height()
        t    = self._phase
        tick = self._t

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        # background — full window dark cover
        bg = QRadialGradient(W * 0.5, H * 0.20, max(W, H) * 0.7)
        bg.setColorAt(0.0, QColor("#12121a"))
        bg.setColorAt(1.0, QColor("#0d0d10"))
        p.fillRect(0, 0, W, H, bg)

        # All content lives in top 38% of window so login dialog
        # (which centers in the window) never overlaps the branding.
        cx = W // 2
        cy = int(H * 0.15)          # ring centre — top quarter
        R  = min(W, H) // 9         # slightly smaller ring to fit top band

        # outer dotted rings
        arc_alpha = int(min(1.0, t * 3) * 220)

        p.save()
        p.translate(cx, cy)
        p.rotate(tick * 0.4)
        rp = QPen(QColor(30, 158, 117, arc_alpha))
        rp.setWidth(1)
        rp.setStyle(Qt.PenStyle.DotLine)
        p.setPen(rp)
        p.drawEllipse(QPointF(0, 0), R + 18, R + 18)
        p.restore()

        p.save()
        p.translate(cx, cy)
        p.rotate(-tick * 0.7)
        ip = QPen(QColor(59, 139, 212, arc_alpha // 2))
        ip.setWidth(1)
        p.setPen(ip)
        p.drawEllipse(QPointF(0, 0), R + 8, R + 8)
        p.restore()

        # main arc
        arc_sweep = int(min(1.0, t * 1.8) * 360 * 16)
        ap = QPen()
        ap.setWidth(3)
        ap.setCapStyle(Qt.PenCapStyle.RoundCap)
        cg = QConicalGradient(cx, cy, 90)
        cg.setColorAt(0.0, QColor("#1D9E75"))
        cg.setColorAt(0.5, QColor("#3B8BD4"))
        cg.setColorAt(1.0, QColor("#1D9E75"))
        ap.setBrush(QBrush(cg))
        p.setPen(ap)
        p.drawArc(QRectF(cx - R, cy - R, R * 2, R * 2), 90 * 16, -arc_sweep)

        # glyph bg
        ga = int(min(1.0, max(0.0, t * 4 - 0.5)) * 255)
        gb = QRadialGradient(cx, cy, R - 8)
        gb.setColorAt(0.0, QColor(29, 158, 117, ga // 3))
        gb.setColorAt(1.0, QColor(13, 13, 16, 0))
        p.setBrush(QBrush(gb))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), R - 4, R - 4)

        # Z lettermark
        fs = max(18, R // 2)
        lf = QFont("Courier New", fs, QFont.Weight.Bold)
        p.setFont(lf)
        p.setPen(QColor(226, 226, 224, ga))
        fm  = QFontMetrics(lf)
        lw  = fm.horizontalAdvance("Z")
        p.drawText(cx - lw // 2, cy + fm.ascent() // 2 - 2, "Z")

        # orbiting spark
        if t > 0.3:
            angle = math.radians(tick * 3.5)
            sx = cx + (R + 2) * math.cos(angle)
            sy = cy + (R + 2) * math.sin(angle)
            p.setBrush(QBrush(QColor(29, 158, 117, int((t - 0.3) / 0.7 * 200))))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(sx, sy), 4, 4)

        # app name — sits just below ring, still in top 38%
        name_y  = cy + R + int(H * 0.03)
        name_a  = int(min(1.0, max(0.0, t * 3 - 0.4)) * 255)
        name_fs = max(12, min(20, W // 56))

        nf  = QFont("Consolas", name_fs, QFont.Weight.Bold)
        p.setFont(nf)
        p.setPen(QColor(226, 226, 224, name_a))
        fm2 = QFontMetrics(nf)
        nw  = fm2.horizontalAdvance("OzoneMaster")
        p.drawText(cx - nw // 2, name_y, "OzoneMaster")

        # version
        ver_a = int(min(1.0, max(0.0, t * 3 - 0.7)) * 180)
        vf    = QFont("Consolas", max(8, name_fs - 12))
        p.setFont(vf)
        p.setPen(QColor(136, 136, 132, ver_a))
        fm3   = QFontMetrics(vf)
        vs    = f"v{APP_VERSION}"
        vw    = fm3.horizontalAdvance(vs)
        p.drawText(cx - vw // 2, name_y + fm3.height() + 2, vs)

        # tagline
        tag_a = int(min(1.0, max(0.0, t * 3 - 1.0)) * 140)
        tf    = QFont("Consolas", max(7, name_fs - 14))
        p.setFont(tf)
        p.setPen(QColor(90, 90, 90, tag_a))
        fm4   = QFontMetrics(tf)
        ts    = "Optimization Zone Master  •  Cross-platform virtual disk optimizer"
        tw    = fm4.horizontalAdvance(ts)
        p.drawText(cx - tw // 2, name_y + fm3.height() + 2 + fm4.height() + 4, ts)

        # subtle separator — marks boundary between branding and login area
        sep_y   = int(H * 0.42)
        sep_a   = int(min(1.0, t * 2) * 35)
        sep_pen = QPen(QColor(50, 50, 58, sep_a))
        sep_pen.setWidth(1)
        p.setPen(sep_pen)
        p.drawLine(int(W * 0.10), sep_y, int(W * 0.90), sep_y)

        # "waiting for login" hint text below separator
        if t >= 0.8:
            hint_a  = int(min(1.0, (t - 0.8) / 0.2) * 60)
            hf      = QFont("Consolas", max(7, name_fs - 13))
            p.setFont(hf)
            p.setPen(QColor(70, 70, 72, hint_a))
            fm_h    = QFontMetrics(hf)
            hs      = "Enter your credentials below to continue"
            hw      = fm_h.horizontalAdvance(hs)
            p.drawText(cx - hw // 2, sep_y + 16, hs)

        # progress bar
        bar_w = int(W * 0.30)
        bar_h = 3
        bar_x = (W - bar_w) // 2
        bar_y = H - int(H * 0.05)
        bar_r = bar_h / 2

        p.setBrush(QBrush(QColor(28, 28, 34)))
        p.setPen(Qt.PenStyle.NoPen)
        pt = QPainterPath()
        pt.addRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), bar_r, bar_r)
        p.drawPath(pt)

        fill_w = _ease_out_cubic(t) * bar_w
        if fill_w > bar_r * 2:
            fg = QLinearGradient(bar_x, 0, bar_x + bar_w, 0)
            fg.setColorAt(0.0, QColor("#1D9E75"))
            fg.setColorAt(1.0, QColor("#3B8BD4"))
            p.setBrush(QBrush(fg))
            pf = QPainterPath()
            pf.addRoundedRect(QRectF(bar_x, bar_y, fill_w, bar_h), bar_r, bar_r)
            p.drawPath(pf)

        msgs = [
            (0.00, "Initialising…"),
            (0.25, "Loading components…"),
            (0.50, "Checking environment…"),
            (0.75, "Applying security policy…"),
            (0.92, "Ready"),
        ]
        msg = msgs[0][1]
        for threshold, text in reversed(msgs):
            if t >= threshold:
                msg = text
                break

        lf2 = QFont("Consolas", max(7, name_fs - 14))
        p.setFont(lf2)
        p.setPen(QColor(72, 72, 74))
        fm5 = QFontMetrics(lf2)
        lw2 = fm5.horizontalAdvance(msg)
        p.drawText(cx - lw2 // 2, bar_y - 6, msg)

        # corner accents
        ca = int(min(1.0, t * 2) * 40)
        cp = QPen(QColor(29, 158, 117, ca))
        cp.setWidth(1)
        p.setPen(cp)
        L = 20
        m = 10
        p.drawLine(m,     m,     m + L, m)
        p.drawLine(m,     m,     m,     m + L)
        p.drawLine(W - m, m,     W-m-L, m)
        p.drawLine(W - m, m,     W - m, m + L)
        p.drawLine(m,     H - m, m + L, H - m)
        p.drawLine(m,     H - m, m,     H-m-L)
        p.drawLine(W - m, H - m, W-m-L, H - m)
        p.drawLine(W - m, H - m, W - m, H-m-L)

        p.end()


def _ease_out_cubic(t: float) -> float:
    return 1 - (1 - t) ** 3