"""Beat mapper (like ACID's Beatmapper): line up four markers - Downbeat, 2, 3, 4 - with the first four beats of a
bar, and optionally a check line on a later bar's downbeat, to give the song an exact tempo and beat grid."""
from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from .. import audio_io, beatmap
from ..beatmap import LABELS, BeatMapError
from .panels import fmt_time

VIEW_SR = 22050                     # what the waveform and the snapping work from
TAB_H = 22
MARK_COLORS = ("#ff71ce", "#4cc9f0", "#4cc9f0", "#4cc9f0")
CHECK_COLOR = "#ffb454"


class _Envelope:
    """Min/max of the mono signal per block, for drawing a waveform at any zoom quickly."""

    def __init__(self, y: np.ndarray, sr: int, block: int = 64):
        n = len(y) // block
        b = y[: n * block].reshape(n, block)
        self.lo, self.hi, self.sr, self.block = b.min(axis=1), b.max(axis=1), sr, block
        self.duration = len(y) / sr

    def columns(self, t0: float, t1: float, width: int):
        """(lo, hi) per pixel column for t0..t1."""
        rate = self.sr / self.block
        a = np.clip((t0 + (t1 - t0) * np.arange(width + 1) / width) * rate, 0, len(self.lo)).astype(int)
        lo = np.zeros(width, np.float32)
        hi = np.zeros(width, np.float32)
        for x in range(width):
            i, j = a[x], max(a[x] + 1, a[x + 1])
            if i < len(self.lo):
                lo[x], hi[x] = self.lo[i:j].min(), self.hi[i:j].max()
        return lo, hi


class BeatView(QWidget):
    """The zoomed-in waveform with the four beat lines (tabs on top) and the optional check line."""
    changed = Signal()

    def __init__(self, env: _Envelope, parent=None):
        super().__init__(parent)
        self.env = env
        self.t0, self.span = 0.0, 6.0
        self.marks = [0.0, 0.5, 1.0, 1.5]
        self.check: list | None = None          # [bars after the downbeat, time]
        self.attacks: np.ndarray | None = None
        self.snap_on = True
        self._drag = None
        self._hover = None
        self.setMinimumHeight(220)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    # --------------------------------------------------------- grid
    def grid(self) -> tuple[float, float]:
        """(seconds per beat, downbeat) as the lines say now."""
        if self.check:
            return beatmap.stretch(self.marks[0], self.check[1], self.check[0]), self.marks[0]
        return beatmap.fit(self.marks)

    def _x(self, t: float) -> float:
        return (t - self.t0) / self.span * self.width()

    def _t(self, x: float) -> float:
        return self.t0 + x / max(1, self.width()) * self.span

    def show_time(self, t: float, where: float = 0.25):
        self.t0 = max(0.0, min(t - self.span * where, max(0.0, self.env.duration - self.span)))
        self.update()

    # --------------------------------------------------------- drawing
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#101018"))
        top, mid = TAB_H + 4, (TAB_H + 4 + h) / 2
        amp = (h - top - 6) / 2
        lo, hi = self.env.columns(self.t0, self.t0 + self.span, w)
        g = 0.95 / max(0.05, float(max(hi.max(initial=0.0), -lo.min(initial=0.0))))   # (quiet parts show clearly)
        lo, hi = lo * g, hi * g
        p.setPen(QPen(QColor("#7a88a3"), 1))
        for x in range(w):
            p.drawLine(QPointF(x + 0.5, mid - hi[x] * amp), QPointF(x + 0.5, mid - lo[x] * amp))
        try:
            period, origin = self.grid()
        except BeatMapError:
            period, origin = None, self.marks[0]
        # the whole grid, faintly: does it stay on the beat?
        if period:
            k = int(np.floor((self.t0 - origin) / period))
            f = QFont(self.font().family(), 8)
            p.setFont(f)
            while True:
                t = origin + k * period
                if t > self.t0 + self.span:
                    break
                x = self._x(t)
                bar = k % 4 == 0
                p.setPen(QPen(QColor(255, 255, 255, 70 if bar else 32), 1))
                p.drawLine(QPointF(x, top), QPointF(x, h))
                if bar and self.span < 40:
                    p.setPen(QColor(255, 255, 255, 110))
                    p.drawText(QPointF(x + 3, h - 4), f"bar {k // 4 + 1}")
                k += 1
        # the four lines with their tabs
        for i, t in enumerate(self.marks):
            locked = bool(self.check) and i > 0
            self._draw_mark(p, t, LABELS[i], QColor(MARK_COLORS[i]), ("mark", i), dim=locked)
        if self.check:
            self._draw_mark(p, self.check[1], f"Bar {self.check[0] + 1}", QColor(CHECK_COLOR), ("check",))

    def _draw_mark(self, p, t, label, col, key, dim=False):
        x = self._x(t)
        if x < -60 or x > self.width() + 60:
            return
        hot = self._hover == key or (self._drag or {}).get("key") == key
        c = QColor(col)
        c.setAlpha(110 if dim else 255)
        p.setPen(QPen(c, 3 if hot else 2))
        p.drawLine(QPointF(x, TAB_H), QPointF(x, self.height()))
        f = QFont(self.font().family(), 9)
        f.setBold(True)
        p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(label) + 14
        r = QRectF(x - 1, 1, tw, TAB_H - 2)
        path = QPainterPath()
        path.addRoundedRect(r, 4, 4)
        p.fillPath(path, c.lighter(115) if hot else c)
        p.setPen(QColor("#101015"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, label)

    # --------------------------------------------------------- mouse
    def _hit(self, pos):
        cands = [(("check",), self.check[1])] if self.check else []
        cands += [(("mark", i), t) for i, t in enumerate(self.marks) if not (self.check and i > 0)]
        best = None
        for key, t in cands:
            x = self._x(t)
            label = f"Bar {self.check[0] + 1}" if key == ("check",) else LABELS[key[1]]
            tab = QRectF(x - 1, 0, len(label) * 9 + 16, TAB_H)
            if tab.contains(pos) or abs(pos.x() - x) <= 6:
                d = abs(pos.x() - x)
                if best is None or d < best[1]:
                    best = (key, d)
        return best[0] if best else None

    def mousePressEvent(self, ev):
        key = self._hit(ev.position())
        if key:
            self._drag = {"key": key}
        else:
            self._drag = {"key": ("pan",), "x0": ev.position().x(), "t00": self.t0}
        self.setCursor(Qt.CursorShape.ClosedHandCursor if key is None else Qt.CursorShape.SizeHorCursor)

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self._drag is None:
            key = self._hit(pos)
            if key != self._hover:
                self._hover = key
                self.update()
            self.setCursor(Qt.CursorShape.SizeHorCursor if key else Qt.CursorShape.OpenHandCursor)
            return
        key = self._drag["key"]
        if key == ("pan",):
            self.t0 = max(0.0, min(self._drag["t00"] - (pos.x() - self._drag["x0"]) / self.width() * self.span,
                                   max(0.0, self.env.duration - self.span)))
            self.update()
            return
        t = max(0.0, min(self.env.duration, self._t(pos.x())))
        if self.snap_on and not (ev.modifiers() & Qt.KeyboardModifier.AltModifier):
            t = beatmap.snap(t, self.attacks)
        self.move(key, t)

    def move(self, key, t: float):
        """Put a line at t (keeping the four in order), and update the rest."""
        if key == ("check",):
            self.check[1] = max(t, self.marks[0] + 0.25)
            try:                                             # lines 2-4 follow the tempo it measures
                self.marks = beatmap.marks_from(beatmap.stretch(self.marks[0], self.check[1], self.check[0]),
                                                self.marks[0])
            except BeatMapError:
                pass
        else:
            i = key[1]
            lo = self.marks[i - 1] + 0.05 if i > 0 else 0.0
            hi = self.marks[i + 1] - 0.05 if i < 3 else self.env.duration
            if i == 0 and not self.check:                   # the downbeat drags the other three along
                d = t - self.marks[0]
                if self.marks[3] + d <= self.env.duration:
                    self.marks = [m + d for m in self.marks]
            else:
                self.marks[i] = min(max(t, lo), hi)
            if self.check:
                if i == 0:
                    self.marks[0] = min(t, self.check[1] - 0.25)
                try:                                         # with a check line, 2-4 follow from the tempo
                    period = beatmap.stretch(self.marks[0], self.check[1], self.check[0])
                    self.marks = beatmap.marks_from(period, self.marks[0])
                except BeatMapError:
                    pass
        self.update()
        self.changed.emit()

    def mouseReleaseEvent(self, ev):
        self._drag = None
        self.unsetCursor()
        self.update()

    def wheelEvent(self, ev):
        """Wheel: zoom around the pointer. Shift + wheel: scroll."""
        d = ev.angleDelta().y() or ev.angleDelta().x()
        if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.t0 = max(0.0, min(self.t0 - d / 120 * self.span * 0.15, max(0.0, self.env.duration - self.span)))
        else:
            at = self._t(ev.position().x())
            frac = ev.position().x() / max(1, self.width())
            self.span = float(np.clip(self.span * (0.8 if d > 0 else 1.25), 0.5, min(120.0, self.env.duration)))
            self.t0 = max(0.0, min(at - frac * self.span, max(0.0, self.env.duration - self.span)))
        self.update()
        ev.accept()

    def leaveEvent(self, ev):
        self._hover = None
        self.update()


class Overview(QWidget):
    """The whole song, with the part shown above marked; click to go there."""
    jump = Signal(float)

    def __init__(self, env: _Envelope, view: BeatView, parent=None):
        super().__init__(parent)
        self.env, self.view = env, view
        self.setFixedHeight(46)

    def paintEvent(self, ev):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor("#0b0b10"))
        lo, hi = self.env.columns(0.0, self.env.duration, w)
        p.setPen(QPen(QColor("#3f4757"), 1))
        for x in range(w):
            p.drawLine(QPointF(x + 0.5, h / 2 - hi[x] * h / 2.2), QPointF(x + 0.5, h / 2 - lo[x] * h / 2.2))
        d = self.env.duration or 1.0
        v = self.view
        p.fillRect(QRectF(v.t0 / d * w, 0, max(2.0, v.span / d * w), h), QColor(255, 113, 206, 45))
        for t, c in [(v.marks[0], MARK_COLORS[0])] + ([(v.check[1], CHECK_COLOR)] if v.check else []):
            p.setPen(QPen(QColor(c), 2))
            p.drawLine(QPointF(t / d * w, 0), QPointF(t / d * w, h))

    def mousePressEvent(self, ev):
        self.jump.emit(ev.position().x() / max(1, self.width()) * self.env.duration)


class BeatMapperDialog(QDialog):
    """The beat mapper for one song of the mix."""

    def __init__(self, state, sid: str, parent=None):
        super().__init__(parent)
        self.state, self.sid = state, sid
        an = state.lib[sid]
        self.an = an
        self.setWindowTitle(f"Beat mapper — {an.title or Path(an.path).name}")
        self.resize(1000, 520)
        path = state.paths.get(sid) or an.path
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            self.audio = audio_io.decode(path, sr=audio_io.SR, channels=2)
        finally:
            self.unsetCursor()
        mono = self.audio.mean(axis=0)
        step = max(1, audio_io.SR // VIEW_SR)
        mono_v = mono[::step].astype(np.float32)
        peak = float(np.max(np.abs(mono_v))) or 1.0
        self.env = _Envelope(mono_v / peak, audio_io.SR // step)
        self.player = None
        self._tmp = Path(tempfile.mkdtemp(prefix="lmm-beatmap-"))

        lay = QVBoxLayout(self)
        help_ = QLabel("Drag the four lines onto the first four beats of a bar: <b>Downbeat</b> on the bar's first beat, "
                       "then 2, 3 and 4. For an exact tempo, add a <b>check line</b> on a later bar's downbeat. "
                       "Wheel: zoom · Shift+wheel or drag the background: scroll · Alt while dragging: don't snap")
        help_.setWordWrap(True)
        lay.addWidget(help_)
        self.view = BeatView(self.env)
        self.over = Overview(self.env, self.view)
        lay.addWidget(self.over)
        lay.addWidget(self.view, 1)

        info = QHBoxLayout()
        self.readout = QLabel()
        f = self.readout.font()
        f.setPointSize(f.pointSize() + 2)
        f.setBold(True)
        self.readout.setFont(f)
        info.addWidget(self.readout, 1)
        self.snap = QCheckBox("Snap to beats in the music")
        self.snap.setChecked(True)
        info.addWidget(self.snap)
        lay.addLayout(info)

        row = QHBoxLayout()
        self.b_play = QPushButton("▶ Play with clicks")
        self.b_play.setToolTip("Plays what's shown (from a little before it) with a click on every beat of the grid, "
                               "a higher one on each downbeat.")
        self.b_check = QPushButton("Add a check line")
        self.b_check.setToolTip("A line on the downbeat of a later bar: line it up with the music there and the tempo "
                                "is measured over the whole stretch, which is much more exact.")
        self.bars = QSpinBox()
        self.bars.setRange(1, 999)
        self.bars.setPrefix("bar ")
        self.bars.setToolTip("Which bar the check line is on, counting the Downbeat's bar as bar 1")
        self.b_view_check = QPushButton("Show it")
        self.b_view_db = QPushButton("Show the downbeat")
        for b in (self.b_play, self.b_check, self.bars, self.b_view_check, self.b_view_db):
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)

        bottom = QHBoxLayout()
        self.b_auto = QPushButton("Back to automatic")
        self.b_auto.setToolTip("Forget this song's beat map and use the tempo the app found.")
        self.b_cancel = QPushButton("Cancel")
        self.b_ok = QPushButton("Use this beat map")
        self.b_ok.setDefault(True)
        bottom.addWidget(self.b_auto)
        bottom.addStretch(1)
        bottom.addWidget(self.b_cancel)
        bottom.addWidget(self.b_ok)
        lay.addLayout(bottom)

        self._start_positions()
        self.view.changed.connect(self._update)
        self.over.jump.connect(lambda t: self.view.show_time(t, 0.5))
        self.snap.toggled.connect(lambda on: setattr(self.view, "snap_on", bool(on)))
        self.b_play.clicked.connect(self.play)
        self.b_check.clicked.connect(self.toggle_check)
        self.bars.valueChanged.connect(self._bars_changed)
        self.b_view_check.clicked.connect(lambda: self.view.show_time(self.view.check[1], 0.5) if self.view.check else None)
        self.b_view_db.clicked.connect(lambda: self.view.show_time(self.view.marks[0]))
        self.b_auto.clicked.connect(self.back_to_auto)
        self.b_cancel.clicked.connect(self.reject)
        self.b_ok.clicked.connect(self.use)
        self.b_auto.setEnabled(beatmap.is_mapped(an))
        self._tick = QTimer(self, interval=60, timeout=self._follow)
        QTimer.singleShot(0, self._find_attacks)
        self._update()

    # --------------------------------------------------------- set up
    def _start_positions(self):
        an = self.an
        bm = an.beatmap or {}
        if bm.get("marks"):
            self.view.marks = list(bm["marks"])
            if bm.get("check"):
                self.view.check = [int(bm["check"][0]), float(bm["check"][1])]
        else:
            # the app's own grid: the first downbeat where the music has started
            bar = 4 * an.beat_period
            k = int(np.ceil((an.audio_start + 0.05 - an.grid_origin) / bar))
            db = an.grid_origin + k * bar
            self.view.marks = beatmap.marks_from(an.beat_period, db)
        self.view.span = max(4.0, min(10.0, 6 * (self.view.marks[3] - self.view.marks[0]) / 3 * 1.6))
        self.view.show_time(self.view.marks[0], 0.2)

    def _find_attacks(self):
        try:
            self.view.attacks = beatmap.onsets(self.audio.mean(axis=0)[::2], audio_io.SR // 2)
        except Exception:  # noqa: BLE001  (snapping is a nicety)
            self.view.attacks = None
            self.snap.setEnabled(False)

    # --------------------------------------------------------- the readout
    def _update(self):
        v = self.view
        try:
            period, origin = v.grid()
            how = f"over {v.check[0]} bars" if v.check else "from the four beats"
            self.readout.setText(f"{60.0 / period:.2f} BPM  ·  downbeat at {fmt_time(origin)}"
                                 f".{int((origin % 1) * 1000):03d}  <span style='font-weight:normal;color:#8b93a1'>"
                                 f"(tempo measured {how}; the app found {self.an.beatmap.get('auto', {}).get('bpm', self.an.bpm):.2f})</span>")
            self.b_ok.setEnabled(True)
        except BeatMapError as e:
            self.readout.setText(f"<span style='color:#ff6b6b'>{e}</span>")
            self.b_ok.setEnabled(False)
        self.b_check.setText("Remove the check line" if v.check else "Add a check line")
        for w in (self.bars, self.b_view_check):
            w.setEnabled(bool(v.check))
        if v.check:
            self.bars.blockSignals(True)
            self.bars.setValue(v.check[0] + 1)
            self.bars.blockSignals(False)
        self.over.update()

    # --------------------------------------------------------- check line
    def toggle_check(self):
        v = self.view
        if v.check:
            v.check = None
        else:
            try:
                period, origin = beatmap.fit(v.marks)
            except BeatMapError as e:
                QMessageBox.information(self, "Beat mapper", str(e))
                return
            bars = max(4, int((min(self.env.duration - 2.0, origin + 90.0) - origin) / (4 * period)))
            v.check = [bars, origin + bars * 4 * period]
            v.show_time(v.check[1], 0.5)
        v.update()
        self._update()

    def _bars_changed(self, n):
        v = self.view
        if not v.check:
            return
        period = beatmap.stretch(v.marks[0], v.check[1], v.check[0])
        v.check = [n - 1, v.marks[0] + (n - 1) * 4 * period] if n > 1 else v.check
        v.show_time(v.check[1], 0.5)
        self._update()

    # --------------------------------------------------------- listening
    def play(self):
        from .player import AudioPlayer
        if self.player is not None and self.player.playing():
            self.player.pause()
            self.b_play.setText("▶ Play with clicks")
            self._tick.stop()
            return
        try:
            period, origin = self.view.grid()
        except BeatMapError as e:
            QMessageBox.information(self, "Beat mapper", str(e))
            return
        t0 = max(0.0, self.view.t0 - 1.0)
        t1 = min(self.env.duration, t0 + max(12.0, self.view.span + 2.0))
        y = beatmap.with_clicks(self.audio, audio_io.SR, period, origin, t0, t1)
        f = self._tmp / f"clicks-{int(t0 * 1000)}.wav"
        sf.write(str(f), y.T, audio_io.SR, subtype="PCM_16")
        if self.player is None:
            self.player = AudioPlayer()
        self._play_t0 = t0
        if self.player.load(str(f)) and self.player.play():
            self.b_play.setText("❚❚ Stop")
            self._tick.start()

    def _follow(self):
        if self.player is None or not self.player.playing():
            self._tick.stop()
            self.b_play.setText("▶ Play with clicks")

    # --------------------------------------------------------- done
    def use(self):
        try:
            period, origin = self.view.grid()
        except BeatMapError as e:
            QMessageBox.information(self, "Beat mapper", str(e))
            return
        check = (self.view.check[0], self.view.check[1]) if self.view.check else None
        self.state.set_beatmap(self.sid, period, origin, check)
        self.accept()

    def back_to_auto(self):
        self.state.set_beatmap(self.sid, None)
        self.accept()

    def done(self, r):
        if self.player is not None:
            self.player.close()
            self.player = None
        import shutil
        shutil.rmtree(self._tmp, ignore_errors=True)
        super().done(r)
