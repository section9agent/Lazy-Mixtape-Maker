"""The window that's up while a mix renders: the cassette (sound) and the video tape (video) wind along with the work over a
bar and the percentage. When it's done the cassette gets the mix's name on its label, and the video tape is rewound and slid
into a sleeve with the name on it.

The still pictures are assets/render/*.png (from artwork/render/*.svg, see tools/make_art.py); what moves is drawn here."""
from __future__ import annotations

import math
import sys
import time
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QDialog, QPushButton

CASSETTE, VHS, BOTH = "cassette", "vhs", "both"
W, STRIP, STAGE = 760, 204, 500                              # the window: its width, its height while working and at the end
SOUND = .38                                                  # of the work of "both", the sound is this much (engine.export_both)
NIGHT, CREAM, INK, TAPE = QColor("#141029"), QColor("#F6EFE2"), QColor("#1B1530"), QColor("#4A4478")
PINK, CORAL, CYAN = QColor("#FF2E88"), QColor("#FF8A5C"), QColor("#19C8D8")
VPACK, VRING = QColor("#2B2440"), QColor("#5B4F86")


def assets() -> Path:
    base = Path(sys._MEIPASS) if getattr(sys, "_MEIPASS", None) else Path(__file__).resolve().parent.parent
    return base / "assets"


@lru_cache(None)
def family(file: str) -> str:
    """The name of a font that comes with the app (writing it doesn't have is drawn with the computer's own fonts)."""
    n = QFontDatabase.addApplicationFont(str(assets() / file))
    got = QFontDatabase.applicationFontFamilies(n) if n >= 0 else []
    return got[0] if got else QFont().family()


def marker(px: float) -> QFont:
    f = QFont(family("menus/fonts/PermanentMarker-Regular.ttf")); f.setPixelSize(max(1, round(px))); return f


def heavy(px: float) -> QFont:
    f = QFont(family("render/Archivo-Black.ttf")); f.setPixelSize(max(1, round(px))); f.setWeight(QFont.Weight.Black); return f


@lru_cache(None)
def _sizes(name: str) -> tuple[QPixmap, ...]:
    """A picture at full size, a half, a quarter…: drawn small from the full one, it would flicker."""
    out = [QPixmap(str(assets() / "render" / f"{name}.png"))]
    while out[-1].width() > 60:
        out.append(out[-1].scaled(out[-1].size() / 2, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
    return tuple(out)


# ------------------------------------------------------------------ timing
def part(t, a, b):
    return max(0.0, min(1.0, (t - a) / (b - a)))


def ease(x):
    return 4 * x ** 3 if x < .5 else 1 - (-2 * x + 2) ** 3 / 2


def bounce(x):
    return 0.0 if x <= 0 else 1.0 if x >= 1 else 1 + 2.4 * (x - 1) ** 3 + 1.4 * (x - 1) ** 2


def mix(a, b, x):
    return a + (b - a) * x


def lines_for(name: str, most: int = 3) -> list[str]:
    """The mix's name in up to three lines, as big as it will go on the sleeve."""
    words = name.split() or [name]

    def ways(ws, n):
        if n == 1:
            return [[" ".join(ws)]]
        return [[" ".join(ws[:i]), *rest] for i in range(1, len(ws) - n + 2) for rest in ways(ws[i:], n - 1)]
    if len(words) > 12:
        words = words[:12] + ["…"]
    all_ = [w for n in range(1, min(most, len(words)) + 1) for w in ways(words, n)]
    f = QFontMetricsF(heavy(100))
    return max(all_, key=lambda ls: min(212 / max(1, *(f.horizontalAdvance(x) for x in ls)), 104 / len(ls) / 92))


GLEAMS = ((-.47, -.33, 1.5), (-.40, .30, 1.2), (.42, -.36, 1.3), (.47, .08, 1.1), (-.485, .02, 1.), (.38, .33, 1.3), (-.16, -.42, .9), (.2, -.43, 1.))


class RenderWindow(QDialog):
    canceled = Signal()
    finished_show = Signal()

    def __init__(self, title: str, tape: str, name: str, parent=None):
        super().__init__(parent)
        self.tape, self.name = tape, (name or "").strip() or "Untitled mix"
        self.text, self.value = title.rstrip("…. "), 0.0
        self.title = self.text
        self.turn = {"c": 0.0, "v": 0.0}                     # how far the reels have turned, in degrees
        self.shown = {"c": 0.0, "v": 0.0}                    # how much of each tape is wound across (follows the work gently)
        self.show_from: float | None = None                  # when the last act began
        self.over = self.stopping = False
        self._last = time.monotonic()
        self.setWindowTitle(title)
        self.setFixedSize(W, STRIP)
        self.button = QPushButton("Cancel", self)
        self.button.setAutoDefault(False)
        self.button.resize(self.button.sizeHint().expandedTo(QSize(104, 34)))
        self.button.clicked.connect(self._pressed)
        self._place()
        self.clock = QTimer(self)
        self.clock.setTimerType(Qt.TimerType.PreciseTimer)
        self.clock.timeout.connect(self._tick)
        self.clock.start(33)
        self.setAccessibleName(title)

    # -------------------------------------------------------------- what the work says
    def progress(self, text: str, f: float) -> None:
        text = str(text).strip()
        self.text = text[:1].upper() + text[1:]
        self.value = max(self.value, max(0.0, min(1.0, float(f))))
        self.setWindowTitle(f"{round(self.value * 100)}% - {self.title}")
        self.setAccessibleDescription(f"{round(self.value * 100)}%. {self.text}")

    def play_end(self) -> None:
        """The work is done: the last act. finished_show comes when it's over (or skipped)."""
        self.value, self.show_from = 1.0, time.monotonic()
        self.setWindowTitle(f"Done - {self.title}")
        self.button.setText("Skip")
        self.button.setEnabled(True)
        self._from_y = self.y()
        self._room = self.screen().availableGeometry() if self.screen() else None

    def length(self) -> float:
        return 4.3 if self.tape == CASSETTE else 6.4

    def _pressed(self):
        if self.show_from is not None:
            self._end()
        elif not self.stopping:
            self.stopping = True
            self.text = "Stopping"
            self.button.setEnabled(False)
            self.canceled.emit()

    def _end(self):
        if not self.over:
            self.over = True
            self.clock.stop()
            self.finished_show.emit()

    def reject(self):                                        # Esc
        self._pressed()

    def closeEvent(self, e):
        if self.over or self.property("may_close"):
            return e.accept()                                # (QDialog's own would ask reject(), which is Cancel here)
        e.ignore()
        self._pressed()

    def done_with(self):
        """Take the window away (the work ended, failed or was stopped)."""
        self.clock.stop()
        self.setProperty("may_close", True)
        self.close()
        self.deleteLater()

    # -------------------------------------------------------------- moving
    def work(self) -> tuple[float, float]:
        """How far the sound and the video are."""
        if self.tape == BOTH:
            return part(self.value, 0, SOUND), part(self.value, SOUND, 1)
        return self.value, self.value

    def _tick(self):
        now = time.monotonic()
        dt, self._last = min(.2, now - self._last), now
        c, v = self.work()
        for k, want, on in (("c", c, c < 1), ("v", v, v < 1 and (self.tape != BOTH or c >= 1))):
            self.shown[k] += (want - self.shown[k]) * min(1.0, dt * 5)
            if on and not self.stopping:
                self.turn[k] += dt * 200
        if self.show_from is not None:
            t = now - self.show_from
            h = round(mix(STRIP, STAGE, ease(part(t, 0, .55))))
            if h != self.height():
                y = round(self._from_y - (h - STRIP) / 2)
                if self._room is not None:
                    y = max(self._room.top() + 30, min(y, self._room.bottom() - h))
                self.setFixedSize(W, h)
                self.move(self.x(), y)
                self._place()
            if t >= self.length():
                return self._end()
        self.update()

    def _place(self):
        self.button.move(W - 34 - self.button.width(), self.height() - 14 - self.button.height())

    # -------------------------------------------------------------- drawing
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        self.draw(p, None if self.show_from is None else time.monotonic() - self.show_from)
        p.end()

    def draw(self, p: QPainter, t: float | None):
        """t: None while working, else the seconds since the last act began."""
        H = self.height()
        p.fillRect(0, 0, W, H, NIGHT)
        p.setPen(QPen(QColor(246, 239, 226, 16), 1.2))
        for y in range(20, H + 340, 20):
            p.drawLine(QPointF(0, y), QPointF(W, y - 330))
        go = 0.0 if t is None else ease(part(t, .05, .65))
        if go > 0:
            p.setPen(Qt.PenStyle.NoPen)
            p.setOpacity(go * .9)
            for i, c in enumerate((PINK, CORAL, CYAN, CREAM)):
                q = QPainterPath(QPointF(0, H * .74 + i * 21)); q.lineTo(W, H * .74 + i * 21 - 330); q.lineTo(W, H * .74 + i * 21 - 314)
                q.lineTo(0, H * .74 + i * 21 + 16); q.closeSubpath(); p.fillPath(q, c)
            p.setOpacity(1)
        c, v = self.tape != VHS, self.tape != CASSETTE
        if v:
            self._video(p, t, go, 176 + 69 if c else 34 + 69)
        if c:
            self._cassette(p, t, go)
        if go < 1:
            p.setOpacity(1 - go)
            self._strip(p)
            p.setOpacity(1)
        if t is not None:
            self._gleams(p, t)
            if go > .5:
                p.setOpacity(go * 2 - 1)
                f = heavy(17); p.setFont(f); p.setPen(CREAM)
                over = t > self.length() - 1.6
                p.drawText(QRectF(34, H - 50, W - 220, 34), Qt.AlignmentFlag.AlignVCenter,
                           QFontMetricsF(f).elidedText(self._line(t, over), Qt.TextElideMode.ElideRight, W - 220))
                p.setOpacity(1)

    def _line(self, t, over):
        if over:
            return f"Done. Sweet dreams, {self.name}."
        if self.tape == CASSETTE:
            return "Writing the label…"
        return "Be kind, rewinding…" if t < 2.5 else "Putting it in its sleeve…"

    def _strip(self, p):
        """The bar, the percentage and what's being done."""
        p.setPen(CREAM)
        p.setFont(heavy(46))
        p.drawText(QRectF(W - 234, 24, 200, 76), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{round(self.value * 100)}%")
        x, y, w = 34, 116, W - 68
        p.setPen(Qt.PenStyle.NoPen)
        full = w * self.value
        for i, c in enumerate((PINK, CORAL, CYAN)):          # three lines of tape, as in the logo
            r = QRectF(x, y + i * 7, w, 5)
            p.setBrush(QColor(246, 239, 226, 34)); p.drawRoundedRect(r, 2.5, 2.5)
            if full > 1:
                r.setWidth(max(5.0, full)); p.setBrush(c); p.drawRoundedRect(r, 2.5, 2.5)
        f = QFont(self.font()); f.setPixelSize(15); p.setFont(f); p.setPen(QColor(246, 239, 226, 215))
        room = W - 68 - self.button.width() - 20
        p.drawText(QRectF(x, self.button.y(), room, self.button.height()), Qt.AlignmentFlag.AlignVCenter,
                   QFontMetricsF(f).elidedText(self.text, Qt.TextElideMode.ElideRight, room))

    @staticmethod
    def _pic(p, name, box: QRectF):
        s = abs(p.worldTransform().determinant()) ** .5 * p.device().devicePixelRatioF()
        want = box.width() * s
        pics = _sizes(name)
        pm = next((x for x in reversed(pics) if x.width() >= want * .99), pics[0])
        p.drawPixmap(box, pm, QRectF(pm.rect()))

    def _spin(self, p, name, x, y, half, deg):
        p.save(); p.translate(x, y); p.rotate(deg)
        self._pic(p, name, QRectF(-half, -half, 2 * half, 2 * half))
        p.restore()

    # ---- the cassette: 400 x 254 in its own drawing
    def _cassette(self, p, t, go):
        both = self.tape == BOTH
        x, y, k, tilt = 34 + 60, 24 + 38, .30, 0.0
        written = 0.0
        if t is not None:
            hop = part(t, 2.55, 3.05)
            x, y, k = mix(x, 200 if both else W / 2, go), mix(y, 222, go), mix(k, .78 if both else 1.12, go)
            y -= math.sin(hop * math.pi) * 18
            tilt = -5 * go * both + math.sin(hop * math.tau) * 3
            written = part(t, 1.05, 2.2)
        p.save(); p.translate(x, y); p.rotate(tilt); p.scale(k, k); p.translate(-200, -127)
        box = QRectF(-2, -2, 404, 258)
        self._pic(p, "cassette", box)
        done = 1.0 if t is not None else self.shown["c"]
        p.save()
        pane = QPainterPath(); pane.addRoundedRect(QRectF(158, 99, 84, 56), 7, 7); p.setClipPath(pane)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(TAPE)
        for cx, r in ((122, math.sqrt(mix(56 ** 2, 28 ** 2, done))), (278, math.sqrt(mix(28 ** 2, 56 ** 2, done)))):
            p.drawEllipse(QPointF(cx, 127), r, r)
        p.restore()
        self._pic(p, "cassette-scale", box)
        for cx in (122, 278):
            self._spin(p, "cassette-hub", cx, 127, 26, -self.turn["c"])
        if t is not None and t > .6:
            f = marker(34); w = QFontMetricsF(f).horizontalAdvance(self.name)
            if w > 280:
                f = marker(max(13, 34 * 280 / w)); w = QFontMetricsF(f).horizontalAdvance(self.name)
            squeeze = min(1.0, 284 / max(1.0, w))
            wide = w * squeeze
            p.save(); p.setClipRect(QRectF(60, 14, 6 + (wide + 8) * written, 74))
            p.translate(66, 70); p.scale(squeeze, 1); p.setFont(f); p.setPen(INK); p.drawText(QPointF(0, 0), self.name)
            p.restore()
            if t < 2.7:                                      # the pen
                come, leave, busy = 1 - (1 - part(t, .65, 1.05)) ** 3, ease(part(t, 2.2, 2.7)), 0 < written < 1
                p.save()
                p.translate(mix(430, 66 + wide * written, come) + 260 * leave, 64 - 190 * (1 - come) - 220 * leave + (math.sin(t * 38) * 9 if busy else 0))
                p.rotate(28 + (math.sin(t * 38) * 3 if busy else 0))
                self._pic(p, "pen", QRectF(-16, -130, 32, 132))
                p.restore()
        p.restore()

    # ---- the video tape: 400 x 220, and its sleeve: 236 x 416
    def _video(self, p, t, go, x):
        both = self.tape == BOTH
        y, k, turn, deg = 24 + 38, .345, self.turn["v"], 0.0
        done, sleeve, inside = self.shown["v"], None, False
        if t is not None:
            back = part(t, .6, 2.5); back = back * back * (3 - 2 * back)
            done, turn = 1 - back, turn - back * 2600
            big, S, side, wait, end = (.80, .84, 456, 657, 566) if both else (1.1, .92, 290, 540, W / 2)
            r, slide, last = ease(part(t, 2.55, 3.3)), ease(part(t, 3.75, 4.45)), ease(part(t, 4.65, 5.2))
            shake = math.sin(t * 70) * 1.3 if 0 < back < 1 else 0
            at = mix(side, end, last) - math.sin(part(t, 4.42, 4.66) * math.pi) * 9
            hop = 222 - math.sin(part(t, 4.75, 5.3) * math.pi) * 14
            lean = math.sin(part(t, 4.75, 5.4) * math.tau) * 3 + 4 * both * last
            inside = slide >= 1
            big_x = 560 if both else W / 2
            x = at if inside else mix(mix(mix(x, big_x, go), wait, r), side, slide) + shake
            y = hop if inside else mix(y, 222, go)
            k, deg = mix(mix(k, big, go), S, r), 90 * r + (lean if inside else 0)
            if t > 2.8:
                sleeve = (at, mix(-260, hop, bounce(part(t, 2.95, 3.65))), lean, S)

        def case(name):
            if sleeve:
                sx, sy, a, s = sleeve
                p.save(); p.translate(sx, sy); p.rotate(a); p.scale(s, s); p.translate(-118, -208)
                self._pic(p, name, QRectF(-2, -2, 240, 420))
                if name == "sleeve":
                    self._sleeve_name(p)
                p.restore()
        case("sleeve-back")
        p.save(); p.translate(x, y); p.rotate(deg); p.scale(k, k); p.translate(-200, -110)
        box = QRectF(-2, -2, 404, 224)
        self._pic(p, "vhs", box)
        for flip, cx, rad in ((False, 110, math.sqrt(mix(80 ** 2, 48 ** 2, done))), (True, 290, math.sqrt(mix(48 ** 2, 80 ** 2, done)))):
            pane = _pane()
            if flip:
                pane = QTransform(-1, 0, 0, 1, 400, 0).map(pane)
            p.save(); p.setClipPath(pane)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(VPACK); p.drawEllipse(QPointF(cx, 120), rad, rad)
            p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(VRING, 1.6)); p.drawEllipse(QPointF(cx, 120), rad - 7, rad - 7)
            p.save()                                         # the openings of the clear spool: dark where tape is behind them
            disc = QPainterPath(); disc.addEllipse(QPointF(cx, 120), rad, rad); p.setClipPath(disc, Qt.ClipOperation.IntersectClip)
            self._spin(p, "vhs-cutouts", cx, 120, 80, turn)
            p.restore()
            self._spin(p, "vhs-spool", cx, 120, 80, turn)
            p.restore()
        self._pic(p, "vhs-label", box)
        p.restore()
        case("sleeve")

    def _sleeve_name(self, p):
        ls = self._lines = getattr(self, "_lines", None) or lines_for(self.name)
        m = QFontMetricsF(heavy(100))
        px = min(100 * 212 / max(1, *(m.horizontalAdvance(x) for x in ls)), 104 / len(ls) / .92, 62)
        f = heavy(100); p.setPen(QColor("#FFF3DC"))
        for i, line in enumerate(ls):
            p.save(); p.translate(12, 67 + px * .36 + (i - (len(ls) - 1) / 2) * px * .92); p.scale(px / 100, px / 100)
            p.setFont(f); p.drawText(QPointF(0, 0), line); p.restore()

    def _gleams(self, p, t):
        at = 2.6 if self.tape == CASSETTE else 4.75
        for i, (gx, gy, s) in enumerate(GLEAMS):
            z = bounce(part(t, at + i * .035, at + .5 + i * .035))
            if z <= 0:
                continue
            p.save(); p.translate(W / 2 + W * gx * z, 222 + 440 * gy * z)
            p.rotate((1 - z) * 200 + math.sin(t * 1.3 + i) * 8); p.scale(s * z * .8, s * z * .8)
            q = QPainterPath(QPointF(0, -26))
            for a, b in ((4.5, -4.5), (26, 0), (4.5, 4.5), (0, 26), (-4.5, 4.5), (-26, 0), (-4.5, -4.5)):
                q.lineTo(a, b)
            q.closeSubpath(); p.fillPath(q, (QColor("#FFFFFF"), CYAN, CREAM)[i % 3])
            p.restore()


@lru_cache(None)
def _pane() -> QPainterPath:
    q = QPainterPath(QPointF(44, 66)); q.lineTo(112, 66); q.lineTo(112, 174); q.lineTo(44, 174)
    q.quadTo(12, 174, 12, 120); q.quadTo(12, 66, 44, 66); q.closeSubpath()
    return q
