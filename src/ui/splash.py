"""ui/splash.py — OzoneMaster in-window splash overlay.

No external SVG dependency — icon drawn entirely with QPainter.
Star field animates in the top half; login dialog sits in lower half.
"""

from PySide6.QtWidgets import QWidget
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
from PySide6.QtGui import (
    QPainter, QColor, QFont, QFontMetrics,
    QLinearGradient, QRadialGradient, QPen, QBrush,
    QPainterPath, QConicalGradient, QPixmap,
)
import math, random

APP_VERSION = "1.0.0"
_TICK_MS    = 16


class _Star:
    def __init__(self, W, H):
        self._W = W
        self._H = H
        self._randomise(initial=True)

    def _randomise(self, initial=False):
        W, H = self._W, self._H
        self.x   = random.uniform(0, W)
        self.y   = random.uniform(0, H * 0.50)
        self.r   = random.uniform(0.7, 2.2)
        spd      = random.uniform(0.06, 0.28)
        ang      = random.uniform(0, math.pi * 2)
        self.dx  = math.cos(ang) * spd
        self.dy  = math.sin(ang) * spd * 0.35
        self.phase      = random.uniform(0, math.pi * 2)
        self.phase_spd  = random.uniform(0.018, 0.055)
        self.base_alpha = random.randint(70, 190)
        self.colour     = random.choice([
            QColor(255, 255, 255),
            QColor(175, 215, 255),
            QColor(90,  215, 175),
            QColor(240, 195, 110),
        ])

    def tick(self, W, H):
        self._W, self._H = W, H
        self.x     += self.dx
        self.y     += self.dy
        self.phase += self.phase_spd
        if self.x < 0 or self.x > W or self.y < 0 or self.y > H * 0.52:
            self._randomise()


class OzoneSplashOverlay(QWidget):
    _N_STARS = 88

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setAutoFillBackground(False)
        self._resize_to_parent()
        self._t      = 0
        self._phase  = 0.0
        self._stars  = []
        self._on_done = None

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(_TICK_MS)
        self._tick_timer.timeout.connect(self._tick)

    def start(self, on_done=None):
        self._on_done = on_done
        self._resize_to_parent()
        W, H = self.width(), self.height()
        self._stars = [_Star(W, H) for _ in range(self._N_STARS)]
        self.raise_()
        self.show()
        self._tick_timer.start()

    def dismiss(self):
        self._tick_timer.stop()
        self.hide()

    def _resize_to_parent(self):
        if self.parent():
            self.setGeometry(self.parent().rect())

    def resizeEvent(self, e):
        self._resize_to_parent()

    def _tick(self):
        self._t    += 1
        self._phase = min(1.0, self._t * _TICK_MS / 3000.0)
        W, H = self.width(), self.height()
        for s in self._stars:
            s.tick(W, H)
        self.update()

    # ── painting ──────────────────────────────────────────────────

    def paintEvent(self, _event):
        W  = self.width()
        H  = self.height()
        t  = self._phase
        tk = self._t

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        # ── background ────────────────────────────────────────────
        bg = QRadialGradient(W * 0.5, H * 0.22, H * 0.65)
        bg.setColorAt(0.0, QColor("#0e0e18"))
        bg.setColorAt(1.0, QColor("#080810"))
        p.fillRect(0, 0, W, H, bg)

        # ── stars ─────────────────────────────────────────────────
        fade = min(1.0, t * 4)
        for s in self._stars:
            pulse = 0.5 + 0.5 * math.sin(s.phase)
            alpha = int(s.base_alpha * pulse * fade)
            col   = QColor(s.colour); col.setAlpha(alpha)
            if s.r > 1.4:
                gr = QRadialGradient(s.x, s.y, s.r * 5.5)
                gc = QColor(s.colour); gc.setAlpha(int(alpha * 0.28))
                gr.setColorAt(0.0, gc)
                gc2 = QColor(s.colour); gc2.setAlpha(0)
                gr.setColorAt(1.0, gc2)
                p.setBrush(QBrush(gr))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPointF(s.x, s.y), s.r * 5.5, s.r * 5.5)
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(s.x, s.y), s.r, s.r)

        # ── icon ──────────────────────────────────────────────────
        icon_size = int(min(W * 0.28, H * 0.28))
        icon_size = max(90, min(icon_size, 190))
        cx = W // 2
        cy = int(H * 0.02) + icon_size // 2
        icon_a = min(1.0, t * 2.5)

        p.setOpacity(icon_a)
        self._draw_icon(p, cx, cy, icon_size, tk)
        p.setOpacity(1.0)

        # ── app name ──────────────────────────────────────────────
        name_top = cy + icon_size // 2 + int(H * 0.018)
        name_a   = int(min(1.0, max(0.0, t * 3 - 0.3)) * 255)
        fs       = max(13, min(22, W // 52))

        p.setFont(QFont("Consolas", fs, QFont.Weight.Bold))
        p.setPen(QColor(226, 226, 224, name_a))
        fm = QFontMetrics(QFont("Consolas", fs, QFont.Weight.Bold))
        p.drawText(cx - fm.horizontalAdvance("OzoneMaster") // 2,
                   name_top + fm.ascent(), "OzoneMaster")

        vf = QFont("Consolas", max(8, fs - 11))
        p.setFont(vf)
        p.setPen(QColor(110, 110, 106, int(min(1.0, max(0.0, t*3-0.6))*160)))
        fmv = QFontMetrics(vf)
        vs  = f"v{APP_VERSION}"
        p.drawText(cx - fmv.horizontalAdvance(vs) // 2,
                   name_top + fm.height() + fmv.ascent() + 2, vs)

        tf = QFont("Consolas", max(7, fs - 13))
        p.setFont(tf)
        p.setPen(QColor(72, 72, 72, int(min(1.0, max(0.0, t*3-0.9))*130)))
        fmt = QFontMetrics(tf)
        ts  = "Optimization Zone Master  •  Cross-platform virtual disk optimizer"
        p.drawText(cx - fmt.horizontalAdvance(ts) // 2,
                   name_top + fm.height() + fmv.height() + fmt.ascent() + 4, ts)

        # ── separator ─────────────────────────────────────────────
        sep_y = int(H * 0.46)
        sp    = QPen(QColor(55, 55, 65, int(min(1.0, t*2)*28)))
        sp.setWidth(1)
        p.setPen(sp)
        p.drawLine(int(W * 0.08), sep_y, int(W * 0.92), sep_y)

        # ── progress bar ──────────────────────────────────────────
        bw  = int(W * 0.28);  bh = 3
        bx  = (W - bw) // 2; by = H - int(H * 0.05)
        br  = 1.5

        p.setBrush(QBrush(QColor(20, 20, 28))); p.setPen(Qt.PenStyle.NoPen)
        trk = QPainterPath()
        trk.addRoundedRect(QRectF(bx, by, bw, bh), br, br)
        p.drawPath(trk)

        fw = _ease(t) * bw
        if fw > br * 2:
            fg = QLinearGradient(bx, 0, bx + bw, 0)
            fg.setColorAt(0.0, QColor("#1D9E75"))
            fg.setColorAt(1.0, QColor("#3B8BD4"))
            p.setBrush(QBrush(fg))
            fil = QPainterPath()
            fil.addRoundedRect(QRectF(bx, by, fw, bh), br, br)
            p.drawPath(fil)

        msgs = [(0.0,"Initialising…"),(0.25,"Loading components…"),
                (0.5,"Checking environment…"),(0.75,"Applying security policy…"),(0.92,"Ready")]
        msg = msgs[0][1]
        for thr, txt in reversed(msgs):
            if t >= thr: msg = txt; break

        lf = QFont("Consolas", max(7, fs - 13))
        p.setFont(lf); p.setPen(QColor(62, 62, 65))
        flm = QFontMetrics(lf)
        p.drawText(cx - flm.horizontalAdvance(msg) // 2, by - 5, msg)

        p.end()

    # ── icon painter ──────────────────────────────────────────────

    def _draw_icon(self, p: QPainter, cx: int, cy: int, size: int, tk: int):
        s   = size / 300.0
        r   = lambda v: v * s
        t   = self._phase

        # animated values
        pulse       = 0.5 + 0.5 * math.sin(tk * 0.04)          # 0→1 slow pulse
        orbit1_ang  = -35  + tk * 0.6                            # orbit 1 rotates
        orbit2_ang  =  45  - tk * 0.9                            # orbit 2 counter
        outer_ring_rot = tk * 0.25                               # outer dashed ring rotates
        glow_r      = r(72 + 12 * pulse)                         # pulsing halo radius
        core_alpha  = int(200 + 55 * pulse)                      # pulsing core brightness

        # ── rounded rect bg ──
        bg_rect = QRectF(cx - size//2, cy - size//2, size, size)
        bg_path = QPainterPath()
        bg_path.addRoundedRect(bg_rect, r(60), r(60))
        p.setBrush(QBrush(QColor("#0d1a2e")))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(bg_path)

        # ── pulsing outer halo ──
        glow = QRadialGradient(cx, cy, glow_r)
        glow.setColorAt(0.0, QColor(144, 202, 249, int(60 + 40 * pulse)))
        glow.setColorAt(0.6, QColor(25,  118, 210, int(20 + 20 * pulse)))
        glow.setColorAt(1.0, QColor(21,  101, 192, 0))
        p.setBrush(QBrush(glow)); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), glow_r, glow_r)

        # ── rotating dashed outer ring ──
        dash_pen = QPen(QColor(25, 118, 210, int(45 + 35 * pulse)))
        dash_pen.setWidthF(r(1)); dash_pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(dash_pen); p.setBrush(Qt.BrushStyle.NoBrush)
        p.save(); p.translate(cx, cy); p.rotate(outer_ring_rot)
        p.drawEllipse(QPointF(0, 0), r(128), r(128))
        p.restore()

        # ── animated orbit ellipses ──
        def orbit(rx, ry, angle, col, w, alpha):
            pen = QPen(QColor(*col, alpha)); pen.setWidthF(r(w))
            p.setPen(pen); p.setBrush(Qt.BrushStyle.NoBrush)
            p.save(); p.translate(cx, cy); p.rotate(angle)
            p.drawEllipse(QPointF(0, 0), r(rx), r(ry))
            p.restore()

        orbit(110, 38, orbit1_ang, (25, 118, 210), 1.8, int(120 + 60*pulse))
        orbit(110, 38, orbit2_ang, (66, 165, 245), 1.2, int(80 + 50*pulse))
        orbit(100, 20, 0,          (21, 101, 192), 1.0, int(60 + 40*pulse))

        # ── inner circle ──
        p.setBrush(QBrush(QColor("#0d1e3a")))
        p.setPen(QPen(QColor(25, 118, 210, int(180 + 75*pulse)), r(2)))
        p.drawEllipse(QPointF(cx, cy), r(58), r(58))
        p.setPen(QPen(QColor(144, 202, 249, int(80 + 60*pulse)), r(1)))
        p.drawEllipse(QPointF(cx, cy), r(51), r(51))

        # ── star rays (subtle pulse) ──
        def poly(pts_300, col, alpha):
            path = QPainterPath()
            pts  = [(cx + (x-150)*s, cy + (y-150)*s) for x, y in pts_300]
            path.moveTo(pts[0][0], pts[0][1])
            for x, y in pts[1:]: path.lineTo(x, y)
            path.closeSubpath()
            p.setBrush(QBrush(QColor(*col, alpha)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawPath(path)

        ra = int(160 + 80 * pulse)
        da = int(140 + 70 * pulse)
        poly([(150,93),(154,143),(150,150),(146,143)],  (21,101,192), ra)
        poly([(150,207),(154,157),(150,150),(146,157)], (21,101,192), ra)
        poly([(93,150),(143,146),(150,150),(143,154)],  (21,101,192), ra)
        poly([(207,150),(157,146),(150,150),(157,154)], (21,101,192), ra)
        poly([(110,110),(144,142),(150,150),(142,144)], (66,165,245), da)
        poly([(190,110),(156,142),(150,150),(158,144)], (66,165,245), da)
        poly([(110,190),(144,158),(150,150),(142,156)], (66,165,245), da)
        poly([(190,190),(156,158),(150,150),(158,156)], (66,165,245), da)

        # ── pulsing core glow ──
        core = QRadialGradient(cx, cy, r(44))
        core.setColorAt(0.0,  QColor(255, 255, 255, core_alpha))
        core.setColorAt(0.35, QColor(187, 222, 251, int(220 + 35*pulse)))
        core.setColorAt(0.7,  QColor(25,  118, 210, int(100 + 60*pulse)))
        core.setColorAt(1.0,  QColor(13,  71,  161, 0))
        p.setBrush(QBrush(core)); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), r(44), r(44))

        # ── O3 backing ──
        p.setBrush(QBrush(QColor(10, 22, 40, 235)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), r(30), r(30))

        # ── O3 text centred ──
        font_o = QFont("Arial", max(8, int(r(34))), QFont.Weight.Bold)
        fmo    = QFontMetrics(font_o)
        font_3 = QFont("Arial", max(5, int(r(18))), QFont.Weight.Bold)
        fm3    = QFontMetrics(font_3)
        ow     = fmo.horizontalAdvance("O")
        total_w = ow + fm3.horizontalAdvance("3")
        ox      = cx - total_w // 2
        o_base  = cy + fmo.ascent() // 2 - fmo.descent() // 2
        p.setFont(font_o)
        p.setPen(QColor(144, 202, 249, int(200 + 55*pulse)))
        p.drawText(ox, o_base, "O")
        p.setFont(font_3)
        p.setPen(QColor(100, 181, 246, int(180 + 55*pulse)))
        p.drawText(ox + ow, o_base + int(r(8)), "3")

        # ── sparkle dots (twinkle) ──
        def dot(ox2, oy2, dr, col, base_a):
            twinkle = 0.4 + 0.6 * abs(math.sin(tk * 0.05 + ox2 * 0.1))
            p.setBrush(QBrush(QColor(*col, int(base_a * twinkle))))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx+(ox2-150)*s, cy+(oy2-150)*s), r(dr), r(dr))

        dot(124, 118, 2.5, (255,255,255), 220)
        dot(176, 118, 2.0, (255,255,255), 200)
        dot(178, 182, 2.0, (255,255,255), 200)

        # ── moon dots (gentle bob) ──
        bob = math.sin(tk * 0.03) * r(2)
        def moon(ox2, oy2, dr, col, alpha):
            p.setBrush(QBrush(QColor(*col, alpha)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx+(ox2-150)*s, cy+(oy2-150)*s + bob), r(dr), r(dr))

        moon(68,  99,  8, (25,118,210),   255)
        moon(73,  96,  6, (187,222,251),  255)
        moon(232, 201, 8, (25,118,210),   255)
        moon(237, 198, 6, (187,222,251),  255)

        # ── amber dots (counter-bob) ──
        def amber(ox2, oy2):
            p.setBrush(QBrush(QColor(240, 165, 0, int(200 + 55*pulse))))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx+(ox2-150)*s, cy+(oy2-150)*s - bob),
                          r(5), r(5))
        amber(220, 106)
        amber(80,  194)

        # ── THREE orbiting sparks on orbit1 ──
        for i, offset in enumerate([0, 120, 240]):
            angle  = math.radians(tk * 2.8 + offset)
            # orbit1 is tilted -35deg — project onto the ellipse
            ex     = r(110) * math.cos(angle)
            ey     = r(38)  * math.sin(angle)
            # rotate by orbit1_ang
            rad1   = math.radians(orbit1_ang)
            rx2    = ex * math.cos(rad1) - ey * math.sin(rad1)
            ry2    = ex * math.sin(rad1) + ey * math.cos(rad1)
            sa     = int((0.5 + 0.5*math.sin(tk*0.05 + i*2)) * 200 * min(1.0, t*3))
            cols   = [(144,202,249),(100,181,246),(66,165,245)]
            p.setBrush(QBrush(QColor(*cols[i], sa)))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx + rx2, cy + ry2), r(4.5), r(4.5))


def _ease(t: float) -> float:
    return 1 - (1 - t) ** 3