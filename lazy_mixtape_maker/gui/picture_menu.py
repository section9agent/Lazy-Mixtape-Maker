"""Drop-down menus with a small picture and a line of plain words for every choice: effects, transitions between
songs and video transitions. The picture of the choice under the pointer moves.

The pictures are the real thing: effects are sound that went through them, transitions between songs are drawn from
the renderer's own fade curves, and video transitions are their own frames (see tools/make_previews.py)."""
from __future__ import annotations

import json
import time
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPalette, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QStyle, QStyledItemDelegate

from .. import effects as fxmod, transitions as vtr
from ..filetypes import assets

FRAMES, FRAME_W, FRAME_H = 16, 200, 112                       # (video.jpg: a row per transition)
PIC_W, PIC_H, WIDE = 150, 56, 440                             # a picture, and the open menu's least width
SECONDS = {"fx": 8 * 60 / 124, "tr": 4.0, "video": 1.8}       # one round of a moving picture
DESC, TAG = Qt.ItemDataRole.UserRole + 1, Qt.ItemDataRole.UserRole + 2

THIS, NEXT = QColor("#4C8DFF"), QColor("#FF2E88")             # the song that leaves, the song that comes in

EFFECT_TEXT = {
    "echo": "Repeating echoes that fade away.",
    "delay": "Echoes that bounce left and right.",
    "reverb": "Makes it sound like a big room.",
    "filter": "Closes the sound down until only the bass is left (or the other way round).",
    "flange": "A swirling sound, like a jet passing over.",
    "backspin": "Rewinds like a record being pulled back, then stops.",
    "cut": "Chops the sound in time, like a DJ on the crossfader.",
    "stutter": "Repeats a slice, faster and faster.",
    "tape_stop": "Slows to a stop, like a turntable switched off.",
    "bitcrush": "Crunchy, like an old sampler.",
    "phaser": "Soft, sweeping swirls.",
    "reverse": "Plays that part backwards.",
    "telephone": "Like a small radio speaker.",
    "autopan": "Swings between left and right on the beat.",
    "noise_riser": "A whoosh that builds into the next part.",
}
SONG_TEXT = {
    "eq_swap": ("Bass-swap blend", "The basses trade places in the middle, like a DJ would."),
    "crossfade": ("Crossfade", "One song fades out as the other fades in."),
    "cut_fx": ("Cut with an effect", "A straight cut, with an effect to cover it."),
    "cut": ("Hard cut", "No blend. The next song just starts."),
    "filter_fade": ("Filter fade", "This song closes down to its bass as the next opens up."),
    "echo_out": ("Echo out", "This song drops away and its echoes ring on."),
    "drop_swap": ("Drop swap", "The next song builds quietly, then takes over on the beat."),
    "power_down": ("Power down", "This song slows to a stop, then the next one starts."),
    "stem_bass": ("True bass swap", "Only the bass lines trade places."),
    "stem_blend": ("Bass and singers swap", "Only one singer at a time."),
    "stem_drums_first": ("Drums first", "The next beat slides in under this song."),
    "stem_drums_last": ("Drums last", "This beat carries the next song in."),
    "stem_instrumental": ("Instrumental bridge", "Both singers step out for a while."),
    "stem_breakdown": ("Breakdown and drop", "The beat drops out, then the next song drops in."),
    "stem_acapella_out": ("A cappella out", "This singer alone, then the next song."),
    "stem_mashup": ("Mashup", "This singer over the next song's music."),
    "stem_vocal_in": ("Next singer first", "The next singer over this song's music."),
    "stem_melody_swap": ("Melody swap", "The melodies change over first, then the beat."),
    "stem_guitar_swap": ("Guitar swap", "The guitars change over first. Needs songs split into 6 stems."),
    "stem_layers": ("Layer by layer", "Drums, then bass, then the music, then the singer."),
    "stem_call_response": ("Call and response", "The two singers trade lines, back and forth."),
    "stem_double_drop": ("Double drop", "Both beats at once in the middle."),
    "stem_strip_build": ("Strip down, build up", "This song strips away, the next builds from the bass."),
    "stem_beat_swap": ("Beat swap", "The drums switch in an instant, the rest glides."),
}
VIDEO_TEXT = {
    "crossfade": "One picture melts into the other.",
    "dip_black": "Fades to black, then up again.",
    "dip_white": "Fades to white, then up again.",
    "wipe": "The new picture sweeps across.",
    "push": "The new picture pushes the old one out.",
    "iris": "Opens from the middle in a circle.",
    "clock": "Sweeps around like a clock hand.",
    "zoom": "Flies through into the next picture.",
    "dissolve": "Breaks up in cloudy patches.",
    "pixelate": "Turns to blocks and back.",
    "blinds": "Opens like window blinds.",
    "swirl": "Twists one picture into the other.",
    "beat_zoom": "Jumps closer on every beat.",
    "beat_flash": "Flashes on every beat.",
    "beat_shake": "Shakes and splits its colours on the beat.",
    "glitch": "Tears into strips on the beat.",
    "bass_ripple": "Ripples like water with the bass.",
    "strobe": "Flicks between the two in time.",
    "beat_mosaic": "Bursts into blocks on the beat.",
    "kick_spin": "Spins with every kick.",
    "random": "A different one at every change, never the same twice in a row.",
    "random_standard": "A different classic one at every change.",
    "random_rhythm": "A different ♪ one at every change.",
}
_RANDOM = {"random": ("wipe", "swirl", "glitch", "clock"), "random_standard": ("wipe", "clock", "dissolve", "blinds"),
           "random_rhythm": ("glitch", "kick_spin", "beat_shake", "beat_mosaic")}


# --------------------------------------------------------------------------------------------- the pictures
@lru_cache(maxsize=1)
def _effects() -> dict:
    try:
        return json.loads((assets() / "previews" / "effects.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def _sheet() -> QPixmap:
    return QPixmap(str(assets() / "previews" / "video.jpg"))


@lru_cache(maxsize=64)
def lanes(kind: str) -> list:
    """[(this song's level, the next song's)] from top to bottom: singer, music, drums, bass (stem transitions), or
    treble and bass."""
    from .. import render
    u = np.linspace(0.0, 1.0, 81)
    if kind in render.STEM_KINDS:
        out, inn = render._stem_gains_at(kind, u)
        names = ("vocals", "guitar" if kind == "stem_guitar_swap" else "other", "drums", "bass")
        return [(out[s], inn[s]) for s in names]
    if kind in ("cut", "cut_fx"):
        z = (u < 0.5).astype(float)
        return [(z, 1 - z)] * 2
    lo, hi, lo2, hi2 = render._gains_at(kind, u)
    if kind == "power_down":                                  # (the tape stop comes on top of the fade curves)
        lo = hi = render._down(u, 0.3, 0.7)
    elif kind == "filter_fade":                               # (and so do the filters: the treble goes first, comes last)
        hi, hi2 = render._down(u, 0.0, 0.6), render._up(u, 0.0, 0.6)
        lo, lo2 = render._down(u, 0.4, 1.0), render._up(u, 0.4, 1.0)
    return [(hi, hi2), (lo, lo2)]


def _draw_effect(p: QPainter, r: QRectF, kind: str, at: float | None):
    p.fillRect(r.adjusted(r.width() / 4, 0, -r.width() / 4, 0), QColor(76, 99, 224, 60))    # where the effect works
    pic = _effects().get(kind) or []
    if not pic:
        return
    n, mid, half = max(1, int(r.width())), r.center().y(), r.height() / 2 * 0.96
    a = np.asarray(pic, float) / 99.0
    edges = np.linspace(0, len(a), n + 1).astype(int)
    for i in range(n):
        s = a[edges[i]:max(edges[i] + 1, edges[i + 1])]
        left, right, lo, hi = s[:, 0].max(), s[:, 1].max(), s[:, 2].mean(), s[:, 3].mean()
        c = np.array([255, 138, 92]) * (1 - lo) + np.array([255, 46, 136]) * lo
        c = c * (1 - hi) + np.array([25, 200, 216]) * hi
        col = QColor(*(int(v) for v in c))
        if at is not None and i / n > at:
            col.setAlpha(100)
        p.fillRect(QRectF(r.x() + i, mid - left * half, 1, (left + right) * half + 0.5), col)


def _draw_lanes(p: QPainter, r: QRectF, kind: str):
    rows = lanes(kind)
    h, lead = r.height() / len(rows), 0.16 * r.width()        # (a bit of each song alone at the ends)
    for k, (out, inn) in enumerate(rows):
        mid = r.y() + h * (k + 0.5)
        for gains, sign, col in ((out, -1, THIS), (inn, 1, NEXT)):
            x = np.linspace(r.x() + lead, r.right() - lead, len(gains))
            pts = [QPointF(r.x(), mid), QPointF(r.x(), mid + sign * gains[0] * h * 0.43)]
            pts += [QPointF(a, mid + sign * g * h * 0.43) for a, g in zip(x, gains)]
            pts += [QPointF(r.right(), mid + sign * gains[-1] * h * 0.43), QPointF(r.right(), mid)]
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawPolygon(QPolygonF(pts))


def _draw_video(p: QPainter, r: QRectF, kind: str, at: float | None):
    sheet = _sheet()
    if sheet.isNull():
        return
    if kind in _RANDOM:
        if at is None:                                        # a bit of four of them
            w, h = r.width() / 2, r.height() / 2
            for i, k in enumerate(_RANDOM[kind]):
                _draw_video(p, QRectF(r.x() + i % 2 * w, r.y() + i // 2 * h, w, h), k, None)
            return
        kind, at = _RANDOM[kind][int(at * 4) % 4], at * 4 % 1
    if at is None:
        f = 5 if kind in ("dip_black", "dip_white", "beat_flash") else 8
    else:
        f = int(np.clip((at - 0.12) / 0.76, 0, 1) * (FRAMES - 1) + 0.5)
    p.drawPixmap(r, sheet, QRectF(f * FRAME_W, vtr.KEYS.index(kind) * FRAME_H, FRAME_W, FRAME_H))


def draw(p: QPainter, r: QRectF, what: str, kind: str, at: float | None = None):
    """The picture of one choice. what: "fx", "tr" (between songs) or "video"; at: how far a moving one is (0..1)."""
    p.save()
    p.setClipRect(r)
    p.fillRect(r, QColor("#0f1117"))
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if what == "fx":
        _draw_effect(p, r, kind, at)
    elif what == "tr":
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        _draw_lanes(p, r, kind)
    else:
        _draw_video(p, r, kind, at)
    if at is not None and what != "video":
        p.fillRect(QRectF(r.x() + at * r.width() - 1, r.y(), 2, r.height()), QColor("#ffffff"))
    p.restore()


# ------------------------------------------------------------------------------------------------- the menu
class _Rows(QStyledItemDelegate):
    def __init__(self, menu: "PictureMenu"):
        super().__init__(menu)
        self.menu = menu
        self._still: dict = {}                                # kind -> its picture, drawn once

    def sizeHint(self, opt, index):                           # noqa: N802
        fm = QFontMetrics(opt.font)
        return QSize(WIDE, max(PIC_H + 10, fm.lineSpacing() * 3 + 12))

    def _picture(self, p: QPainter, r: QRect, kind: str):
        dpr = p.device().devicePixelRatioF()
        key = (kind, dpr)
        pm = self._still.get(key)
        if pm is None:
            pm = QPixmap(r.size() * dpr)
            pm.setDevicePixelRatio(dpr)
            q = QPainter(pm)
            draw(q, QRectF(0, 0, r.width(), r.height()), self.menu.what, kind)
            q.end()
            self._still[key] = pm
        p.drawPixmap(r.topLeft(), pm)

    def paint(self, p, opt, index):
        p.save()
        on = bool(opt.state & (QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver))
        p.fillRect(opt.rect, QColor("#3a3f55") if on else opt.palette.color(QPalette.ColorRole.Base))
        kind, r = index.data(Qt.ItemDataRole.UserRole), opt.rect
        w = round(PIC_H * FRAME_W / FRAME_H) if self.menu.what == "video" else PIC_W
        pic = QRect(r.x() + 8, r.y() + (r.height() - PIC_H) // 2, w, PIC_H)
        if index.row() == self.menu.moving():
            draw(p, QRectF(pic), self.menu.what, kind, self.menu.moment())
        else:
            self._picture(p, pic, kind)
        text = r.adjusted(w + 20, 0, -10, 0)
        bold = QFont(opt.font)
        bold.setBold(True)
        fm, bm = QFontMetrics(opt.font), QFontMetrics(bold)
        desc, tag = index.data(DESC) or "", index.data(TAG) or ""
        wrap = Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        dh = min(2 * fm.lineSpacing(), fm.boundingRect(QRect(0, 0, text.width(), 999), int(wrap), desc).height())
        y = r.y() + (r.height() - bm.lineSpacing() - dh) // 2
        name = index.data(Qt.ItemDataRole.DisplayRole)
        p.setFont(bold)
        p.setPen(QColor("#f2f4f8"))
        p.drawText(QRect(text.x(), y, text.width(), bm.lineSpacing()), Qt.AlignmentFlag.AlignLeft, name)
        if tag:
            x = text.x() + bm.horizontalAdvance(name) + 10
            box = QRect(x, y + 1, fm.horizontalAdvance(tag) + 10, bm.lineSpacing() - 2)
            if box.right() <= text.right():
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(QColor("#6d7690"))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(box, 4, 4)
                p.setFont(opt.font)
                p.setPen(QColor("#b9c1d4"))
                p.drawText(box, Qt.AlignmentFlag.AlignCenter, tag)
        p.setFont(opt.font)
        p.setPen(QColor("#dfe3ec") if on else QColor("#a5acba"))
        p.drawText(QRect(text.x(), y + bm.lineSpacing(), text.width(), dh), int(wrap), desc)
        p.restore()


class PictureMenu(QComboBox):
    """A drop-down whose list shows pictures. Used like any other: findData, currentData, currentIndexChanged."""

    def __init__(self, what: str, parent=None):
        super().__init__(parent)
        self.what = what
        self._since = 0.0
        self._row = -1
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")          # a scrolling list on every system
        self.setMaxVisibleItems(8)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(14)
        v = self.view()
        v.setItemDelegate(_Rows(self))
        v.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        v.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.setMinimumWidth(WIDE)
        v.installEventFilter(self)
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._step)
        for kind, name, desc, tag in choices(what):
            self.addItem(name, kind)
            i = self.count() - 1
            self.setItemData(i, desc, DESC)
            self.setItemData(i, tag, TAG)
            self.setItemData(i, desc + (f" ({tag})" if tag else ""), Qt.ItemDataRole.AccessibleDescriptionRole)

    def moving(self) -> int:
        """The row whose picture moves (-1: the menu is closed)."""
        return self.view().currentIndex().row() if self._timer.isActive() else -1

    def moment(self) -> float:
        return (time.monotonic() - self._since) / SECONDS[self.what] % 1.0

    def _step(self):
        v = self.view()
        now = v.currentIndex()
        if now.row() != self._row:                            # another one: from its start, and the last one stands still
            self._row, self._since = now.row(), time.monotonic()
            v.viewport().update()
        else:
            v.viewport().update(v.visualRect(now))

    def eventFilter(self, obj, ev):                           # noqa: N802
        if obj is self.view():
            if ev.type() == QEvent.Type.Show:
                self._row, self._since = -1, time.monotonic()
                self._timer.start()
            elif ev.type() == QEvent.Type.Hide:
                self._timer.stop()
        return super().eventFilter(obj, ev)


def choices(what: str) -> list:
    """[(key, name, one line about it, tag)] of a menu, in its order."""
    if what == "fx":
        return [(k, v["label"], EFFECT_TEXT.get(k, ""), "") for k, v in fxmod.EFFECT_TYPES.items()]
    if what == "tr":
        return [(k, name, desc, "needs stems" if k.startswith("stem_") else "") for k, (name, desc) in SONG_TEXT.items()]
    return ([(k, ("♪ " if kind == "rhythm" else "") + label, VIDEO_TEXT.get(k, ""), "") for k, label, kind, _ in vtr.TRANSITIONS]
            + [(k, "🎲 " + label, VIDEO_TEXT.get(k, ""), "") for k, label in vtr.RANDOM_CHOICES.items()])
