"""Side panels: track / transition / effects / visual inspector, cue sheet, visuals library."""
from __future__ import annotations

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QLabel, QListWidget, QListWidgetItem, QPushButton,
                               QFileDialog, QRadioButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget, QButtonGroup)

from .. import cue as cuemod, effects as fxmod, plan as planmod
from pathlib import Path

from ..audio_io import SR, is_video_file
from ..video import MODE_LABELS, MODES, resolve_assignments, shows_own_video
from .fit import FitTabs
from .lazy import VisualItem, WhenSeen, on_screen
from ..visuals import VISUAL_SOURCES, visual_label
from .state import AppState
from .workers import ThumbWorker

TRANSITION_LABELS = {
    "eq_swap": "Bass-swap blend (DJ style)",
    "crossfade": "Crossfade",
    "cut_fx": "Cut with an effect",
    "cut": "Hard cut",
    "filter_fade": "Filter fade - this song closes down to its bass as the next opens up from its treble",
    "echo_out": "Echo out - this song drops away, leaving its echoes ringing over the next",
    "drop_swap": "Drop swap - the next song builds quietly underneath, then takes over on the middle beat",
    "power_down": "Power down - this song slows to a stop like a switched-off turntable, the next starts",
    "stem_bass": "Stems: true bass swap",
    "stem_blend": "Stems: bass and singers swap (one singer at a time)",
    "stem_drums_first": "Stems: drums first - the next beat slides in under this song",
    "stem_drums_last": "Stems: drums last - this beat carries the next song in",
    "stem_instrumental": "Stems: instrumental bridge - both singers step out",
    "stem_breakdown": "Stems: breakdown and drop - beat and bass out, then the next song drops in",
    "stem_acapella_out": "Stems: a cappella out - this singer alone, then the next song",
    "stem_mashup": "Stems: mashup - this singer over the next song's music",
    "stem_vocal_in": "Stems: next singer arrives over this song's music",
    "stem_melody_swap": "Stems: melody swap - the next song's melody / synths take over first, then the beat",
    "stem_guitar_swap": "Stems: guitar swap - the guitars change over first (songs split into 6 stems)",
    "stem_layers": "Stems: layer by layer - drums, then bass, then the music, then the singer change over",
    "stem_call_response": "Stems: call and response - the two singers trade lines back and forth",
    "stem_double_drop": "Stems: double drop - both songs' beats play together in the middle, the basses swap",
    "stem_strip_build": "Stems: strip down, build up - this song strips away from the top, the next builds from the bass",
    "stem_beat_swap": "Stems: beat swap - the drums switch in an instant on the middle beat, the rest glides",
}


def fmt_time(sec: float) -> str:
    sec = max(0, int(round(sec)))
    return f"{sec // 60}:{sec % 60:02d}"


def fmt_hms(sec: float) -> str:
    """HH:MM:SS"""
    sec = max(0, int(round(sec)))
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def _spin(lo, hi, step, decimals=1, suffix=""):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setDecimals(decimals)
    if suffix:
        s.setSuffix(suffix)
    return s


class ThumbCache(QObject):
    """The visuals' pictures: made (or read from the disk) on a thread as they're asked for, the last KEEP kept."""
    updated = Signal(str)
    KEEP = 160

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pix: dict[str, QPixmap] = {}
        self._icons: dict[str, QIcon] = {}
        self._blank: QIcon | None = None
        self.pending: set[str] = set()
        self.worker = ThumbWorker(self)
        self.worker.ready.connect(self._ready)
        self.error = ""
        self.worker.unavailable.connect(self._unavailable)
        self.worker.start()

    def _unavailable(self, msg):
        self.error = msg

    def _ready(self, sid, img):
        self._icons.pop(sid, None)
        self.pix.pop(sid, None)
        self.pix[sid] = QPixmap.fromImage(img)
        while len(self.pix) > self.KEEP:
            old = next(iter(self.pix))
            del self.pix[old]
            self._icons.pop(old, None)
        self.pending.discard(sid)
        self.updated.emit(sid)

    def icon(self, shader) -> QIcon:
        """Its picture for a list: a dark stand-in until it's ready (`updated` says when)."""
        pm = self.get(shader)
        if pm is None:
            if self._blank is None:
                b = QPixmap(256, 144)
                b.fill(QColor("#14161c"))
                self._blank = QIcon(b)
            return self._blank
        got = self._icons.get(shader.id)
        if got is None:
            got = self._icons[shader.id] = QIcon(pm)
        return got

    def get(self, shader) -> QPixmap | None:
        pm = self.pix.pop(shader.id, None)
        if pm is not None:
            self.pix[shader.id] = pm                    # (the last used goes last: the others are dropped first)
            return pm
        if shader.id not in self.pending and not self.error:
            self.pending.add(shader.id)
            self.worker.request(shader)
        return None

    def forget(self, sid):
        self.pix.pop(sid, None)
        self._icons.pop(sid, None)

    def shutdown(self):
        self.worker.stop()
        self.worker.wait(3000)


# ====================================================================== inspector
class Inspector(FitTabs):
    def __init__(self, state: AppState, thumbs: ThumbCache, parent=None):
        super().__init__(parent)
        self.state = state
        self.track_tab = TrackTab(state)
        self.trans_tab = TransitionTab(state)
        self.fx_tab = EffectsTab(state)
        self.vis_tab = TrackVisualTab(state, thumbs)
        self.addTab(self.track_tab, "Song")
        self.addTab(self.trans_tab, "Transition")
        self.addTab(self.fx_tab, "Effects")
        self.addTab(self.vis_tab, "Visual")
        state.selection.connect(self._on_selection)

    def _on_selection(self):
        if self.state.sel_fx:
            self.setCurrentWidget(self.fx_tab)


class _Tab(WhenSeen, QWidget):
    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self._busy = False
        state.changed.connect(self.touch)
        state.selection.connect(self.touch)

    def idx(self) -> int:
        return self.state.sel

    def refresh(self):
        self._busy = True
        try:
            self._refresh()
        finally:
            self._busy = False

    def _refresh(self):
        pass


class TrackTab(_Tab):
    def __init__(self, state):
        super().__init__(state)
        lay = QVBoxLayout(self)
        self.title = QLabel("Select a song in the list or timeline")
        self.title.setWordWrap(True)
        f = self.title.font(); f.setBold(True); f.setPointSize(f.pointSize() + 2); self.title.setFont(f)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.title)
        self.b_edit_info = QPushButton("Edit song info (cover, artist, title)…")
        self.b_edit_info.clicked.connect(lambda: self.window().edit_song_info() if hasattr(self.window(), "edit_song_info") else None)
        lay.addWidget(self.b_edit_info)
        lay.addWidget(self.info)
        self.b_beats = QPushButton("Beat mapper…")
        self.b_beats.setToolTip("Line up four markers with a bar's beats to give this song an exact tempo and beat "
                                "grid (like ACID's Beatmapper)")
        self.b_beats.clicked.connect(lambda: self.window().beat_mapper() if hasattr(self.window(), "beat_mapper") else None)
        lay.addWidget(self.b_beats)
        self.lock = QCheckBox("Lock this song (keep it as it is in a new mix)")
        self.lock.setToolTip("A locked song stays where it is - with its length, tempo, key, effects and the blends "
                             "either side - when you press New mix, Generate mix, or change the mix settings. "
                             "You can still change it by hand. (Ctrl+L)")
        self.lock.toggled.connect(self._lock)
        lay.addWidget(self.lock)
        self.novox = QCheckBox("Remove vocals")
        self.novox.setToolTip("Play this whole song without its singer (an instrumental), blends included. "
                              "It's a setting of the song, separate from the effects.\n"
                              "It uses the song's stems: if it hasn't been split into stems yet, it's split first.")
        self.novox.toggled.connect(self._novox)
        self.novox_note = QLabel()
        self.novox_note.setWordWrap(True)
        self.novox_note.setStyleSheet("color:#8b93a1")
        self.b_novox_split = QPushButton("Split this song into stems…")
        self.b_novox_split.clicked.connect(self._novox_split)
        lay.addWidget(self.novox)
        lay.addWidget(self.novox_note)
        lay.addWidget(self.b_novox_split)
        box = QGroupBox("Which part of the song plays")
        form = QFormLayout(box)
        self.start = _spin(0, 99999, 0.5, 2, " s")
        self.end = _spin(0, 99999, 0.5, 2, " s")
        form.addRow("Starts at", self.start)
        form.addRow("Ends at", self.end)
        self.sections = QListWidget()
        self.sections.setMaximumHeight(130)
        form.addRow(self.sections)
        row = QHBoxLayout()
        self.b_start, self.b_end = QPushButton("Start here"), QPushButton("End here")
        row.addWidget(self.b_start); row.addWidget(self.b_end)
        form.addRow(row)
        self.b_auto = QPushButton("Back to the AI's choice")
        form.addRow(self.b_auto)
        lay.addWidget(box)
        lay.addStretch(1)
        self.start.editingFinished.connect(self._set_bounds)
        self.end.editingFinished.connect(self._set_bounds)
        self.b_start.clicked.connect(lambda: self._section_bound("start"))
        self.b_end.clicked.connect(lambda: self._section_bound("end"))
        self.b_auto.clicked.connect(self._auto)
        self._refresh()

    def _refresh(self):
        i = self.idx()
        t = self.state.selected_track()
        for w in (self.start, self.end, self.sections, self.b_start, self.b_end, self.b_auto, self.b_edit_info,
                  self.b_beats, self.novox):
            w.setEnabled(t is not None)
        self.sections.clear()
        self._novox_state(t)
        if t is None:
            self.title.setText("Select a song in the list or timeline")
            self.info.setText("")
            return
        an = self.state.lib[t.song_id]
        self.title.setText(f"{i + 1}. {an.title}" + (f"\n{an.artist}" if an.artist else ""))
        tr_next = self.state.plan.transition_after(i)
        tr_prev = self.state.plan.transition_after(i - 1) if i > 0 else None
        shift = f", shifted {t.pitch:+d} semitone{'s' if abs(t.pitch) != 1 else ''} to fit the previous song" if t.pitch else ""
        parts = []
        if tr_prev is not None and tr_prev.matched and tr_prev.tempo > 0:
            parts.append(f"comes in at {tr_prev.tempo:.1f}")
        if tr_next is not None and tr_next.matched and tr_next.tempo > 0:
            parts.append(f"leaves at {tr_next.tempo:.1f}")
        blend = ("; " + ", ".join(parts) + " BPM to match its neighbours") if parts else ""
        stretch = ""
        if tr_next is not None and not tr_next.matched:
            stretch = " <span style='color:#e0a030'>(too far from the next song's tempo to beat-match; cut with an effect)</span>"
        self.info.setText(
            f"Tempo <b>{an.bpm:.{2 if an.beatmap else 1}f} BPM</b>"
            + (" <span style='color:#ff71ce'>(beat-mapped by you)</span>" if an.beatmap else "")
            + f" → plays at <b>{(t.bpm or an.bpm):.1f}</b>{blend}{stretch}<br>"
            f"Key <b>{an.key_name}</b> ({an.camelot}){shift}<br>"
            f"Length {fmt_time(an.duration)}, plays {fmt_time(self.state.slot_seconds(self.idx()))}"
            + ("" if t.auto_bounds else " <i>(trimmed by you)</i>"))
        self.start.setRange(0, an.duration); self.end.setRange(0, an.duration)
        self.start.setValue(t.src_start); self.end.setValue(t.src_end)
        for s in an.sections:
            QListWidgetItem(f"{fmt_time(s.start)}  {s.label}  ({fmt_time(s.end - s.start)})", self.sections)
        self.b_auto.setEnabled(not t.auto_bounds)

    def _lock(self, on):
        if self._busy or self.idx() < 0:
            return
        i = self.idx()
        self.state.edit(lambda p, lib: planmod.set_locked(p, lib, i, on))

    def _novox_state(self, t):
        from .. import stems
        self.lock.blockSignals(True)
        self.lock.setChecked(bool(t is not None and t.locked))
        self.lock.blockSignals(False)
        self.novox.blockSignals(True)
        self.novox.setChecked(bool(t is not None and t.no_vocals))
        self.novox.blockSignals(False)
        waiting = bool(t is not None and t.no_vocals and not stems.cached(t.song_id))
        self.novox_note.setVisible(waiting)
        self.b_novox_split.setVisible(waiting and stems.available())
        if waiting:
            self.novox_note.setText("The vocals stay in until this song is split into stems." if stems.available() else
                                    "Removing vocals needs the stem engine, which comes with the Stems download "
                                    "of Lazy Mixtape Maker. Until then the song plays with its vocals.")

    def _novox(self, on):
        if self._busy or self.idx() < 0:
            return
        from .. import stems
        i, t = self.idx(), self.state.selected_track()
        self.state.edit(lambda p, lib: planmod.set_no_vocals(p, lib, i, on))
        if on and t is not None and not stems.cached(t.song_id) and stems.available():
            self.state.stems_wanted.emit([t.song_id])     # asks first, then splits it

    def _novox_split(self):
        t = self.state.selected_track()
        if t is not None:
            self.state.stems_wanted.emit([t.song_id])

    def _set_bounds(self):
        if self._busy or self.idx() < 0:
            return
        i, a, b = self.idx(), self.start.value(), self.end.value()
        try:
            self.state.edit(lambda p, lib: planmod.set_track_bounds(p, lib, i, a, b))
        except ValueError as e:
            self.window().statusBar().showMessage(str(e), 5000)
            self.refresh()

    def _section_bound(self, which):
        r = self.sections.currentRow()
        t = self.state.selected_track()
        if r < 0 or t is None:
            return
        sec = self.state.lib[t.song_id].sections[r]
        i = self.idx()
        try:
            if which == "start":
                self.state.edit(lambda p, lib: planmod.set_track_bounds(p, lib, i, src_start=sec.start))
            else:
                self.state.edit(lambda p, lib: planmod.set_track_bounds(p, lib, i, src_end=sec.end))
        except ValueError as e:
            self.window().statusBar().showMessage(str(e), 5000)

    def _auto(self):
        i = self.idx()

        def fn(p, lib):
            p.tracks[i].auto_bounds = True
            planmod.recompute(p, lib)
        self.state.edit(fn)


class TransitionTab(_Tab):
    def __init__(self, state):
        super().__init__(state)
        lay = QVBoxLayout(self)
        self.head = QLabel("Select a song that has another one after it")
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        box = QGroupBox("How the next song comes in")
        form = QFormLayout(box)
        self.type = QComboBox()
        for k, v in TRANSITION_LABELS.items():
            self.type.addItem(v, k)
        self.beats = QSpinBox()
        self.beats.setRange(0, 128)
        self.beats.setSuffix(" beats")
        self.beats.setSingleStep(4)
        self.len_label = QLabel()
        self.auto_btn = QPushButton("Back to the AI's choice")
        self.fx = QCheckBox("Effects at this transition")
        self.fx.setToolTip("Untick to turn off every effect around this transition (the AI's and yours). "
                           "They are only muted, so ticking it again brings them back.")
        form.addRow("Style", self.type)
        form.addRow("Blend length", self.beats)
        form.addRow("", self.len_label)
        form.addRow(self.fx)
        form.addRow(self.auto_btn)
        lay.addWidget(box)
        self.stems_note = QLabel()
        self.stems_note.setWordWrap(True)
        self.stems_note.setStyleSheet("color:#8b93a1")
        self.stems_btn = QPushButton("Split these two songs into stems…")
        self.stems_btn.clicked.connect(self._split)
        lay.addWidget(self.stems_note)
        lay.addWidget(self.stems_btn)
        hint = QLabel("Tip: you can also drag a song left or right in the timeline to change how long it "
                      "overlaps the one before it.")
        hint.setWordWrap(True); hint.setStyleSheet("color:#8b93a1")
        lay.addWidget(hint)
        lay.addStretch(1)
        self.type.currentIndexChanged.connect(self._apply)
        self.beats.editingFinished.connect(self._apply)
        self.auto_btn.clicked.connect(self._auto)
        self.fx.toggled.connect(self._fx)
        self._refresh()

    def _fx(self, on):
        if self._busy or self._tr() is None:
            return
        i = self.idx()
        self.state.edit(lambda p, lib: planmod.set_transition_fx(p, lib, i, on))

    def _pair(self):
        i = self.idx()
        return [self.state.plan.tracks[k].song_id for k in (i, i + 1)]

    def _unsplit(self):
        from .. import stems
        return [sid for sid in dict.fromkeys(self._pair()) if not stems.cached(sid)]

    def _split(self):
        if self._tr() is not None:
            self.state.stems_wanted.emit(self._unsplit())

    def _stems_state(self, tr):
        """Show whether a stem transition can actually be played with stems right now."""
        stem = tr is not None and tr.type in planmod.STEM_TYPES
        self.stems_note.setVisible(stem)
        todo = self._unsplit() if stem else []
        self.stems_btn.setVisible(bool(todo))
        if stem:
            self.stems_note.setText("These two songs have been split into stems." if not todo else
                                    "This style needs both songs split into stems. Until they are, it plays as a "
                                    "normal bass-swap blend.")

    def _tr(self):
        i = self.idx()
        return self.state.plan.transition_after(i) if i >= 0 else None

    def _refresh(self):
        tr = self._tr()
        for w in (self.type, self.beats, self.auto_btn, self.fx):
            w.setEnabled(tr is not None)
        self._stems_state(tr)
        if tr is None:
            self.head.setText("Select a song that has another one after it")
            self.len_label.setText("")
            return
        i = self.idx()
        a, b = (self.state.lib[self.state.plan.tracks[k].song_id].title for k in (i, i + 1))
        self.head.setText(f"<b>{a}</b> → <b>{b}</b>")
        self.type.setCurrentIndex(self.type.findData(tr.type))
        self.beats.setValue(tr.overlap_beats)
        self.fx.setChecked(tr.fx)
        secs = planmod.overlap_seconds(self.state.plan, tr)
        self.len_label.setText(f"{tr.overlap_beats / 4:g} bars ≈ {secs:.1f} s" + ("" if tr.auto else "  (set by you)"))
        self.auto_btn.setEnabled(not tr.auto)

    def _apply(self):
        if self._busy or self._tr() is None:
            return
        i, ty, bt = self.idx(), self.type.currentData(), self.beats.value()
        if ty in ("cut", "cut_fx"):
            bt = 0
        elif bt == 0:
            bt = 8
        self.state.edit(lambda p, lib: planmod.set_transition(p, lib, i, ty, bt))

    def _auto(self):
        tr = self._tr()
        if tr is None:
            return

        def fn(p, lib):
            tr.auto = True
            planmod.recompute(p, lib)
        self.state.edit(fn)


class EffectsTab(_Tab):
    def __init__(self, state):
        super().__init__(state)
        lay = QVBoxLayout(self)
        self.head = QLabel("Select a song to add effects to it")
        lay.addWidget(self.head)
        self.list = QListWidget()
        self.list.setMaximumHeight(120)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        self.kind = QComboBox()
        for k, v in fxmod.EFFECT_TYPES.items():
            self.kind.addItem(v["label"], k)
        self.add_start = QPushButton("Add at start")
        self.add_end = QPushButton("Add at end")
        row.addWidget(self.kind, 1); row.addWidget(self.add_start); row.addWidget(self.add_end)
        lay.addLayout(row)
        self.box = QGroupBox("Selected effect")
        self.form = QFormLayout(self.box)
        self.anchor = QComboBox()
        self.anchor.addItem("Relative to the start of the song", "start")
        self.anchor.addItem("Relative to the end of the song", "end")
        self.offset = _spin(-600, 600, 0.25, 2, " s")
        self.duration = _spin(0.1, 120, 0.25, 2, " s")
        self.form.addRow("Timing", self.anchor)
        self.form.addRow("Offset", self.offset)
        self.form.addRow("Length", self.duration)
        self.param_widgets: dict[str, QWidget] = {}
        self.param_form = QFormLayout()
        self.form.addRow(self.param_form)
        self.remove = QPushButton("Remove effect")
        self.form.addRow(self.remove)
        lay.addWidget(self.box)
        lay.addStretch(1)
        self.list.currentRowChanged.connect(self._pick)
        self.add_start.clicked.connect(lambda: self._add("start"))
        self.add_end.clicked.connect(lambda: self._add("end"))
        self.anchor.currentIndexChanged.connect(self._timing_changed)
        self.offset.editingFinished.connect(self._timing_changed)
        self.duration.editingFinished.connect(self._timing_changed)
        self.remove.clicked.connect(self._remove)
        self._built_for = None
        self._refresh()

    def _cur(self):
        t = self.state.selected_track()
        if t is None or not self.state.sel_fx:
            return None
        return next((e for e in t.effects if e.id == self.state.sel_fx), None)

    def _refresh(self):
        t = self.state.selected_track()
        for w in (self.kind, self.add_start, self.add_end):
            w.setEnabled(t is not None)
        self.list.blockSignals(True)
        self.list.clear()
        if t is None:
            self.head.setText("Select a song to add effects to it")
            self.list.blockSignals(False)
            self.box.setVisible(False)
            return
        an = self.state.lib[t.song_id]
        self.head.setText(f"Effects on <b>{an.title}</b>")
        cur_row = -1
        for r, e in enumerate(t.effects):
            where = "start" if e.anchor == "start" else "end"
            QListWidgetItem(f"{fxmod.EFFECT_TYPES[e.type]['label']} — {where} {e.offset:+.1f}s, {e.duration:.1f}s"
                            + ("  (AI)" if e.auto else ""), self.list)
            if e.id == self.state.sel_fx:
                cur_row = r
        self.list.setCurrentRow(cur_row)
        self.list.blockSignals(False)
        e = self._cur()
        self.box.setVisible(e is not None)
        if e is None:
            return
        self.anchor.setCurrentIndex(self.anchor.findData(e.anchor))
        self.offset.setValue(e.offset)
        self.duration.setValue(e.duration)
        self._build_params(e)

    def _build_params(self, e):
        key = (e.id, e.type)
        params = fxmod.default_params(e.type)
        params.update(e.params)
        if self._built_for != key:
            while self.param_form.rowCount():
                self.param_form.removeRow(0)
            self.param_widgets = {}
            for name, default in fxmod.EFFECT_TYPES[e.type]["defaults"].items():
                if isinstance(default, str):
                    w = QComboBox()
                    w.addItems(fxmod.CHOICES.get(e.type, {}).get(name, [default]))
                    w.currentTextChanged.connect(lambda _v, n=name: self._param_changed(n))
                else:
                    w = _spin(0, 30000, 0.05 if default < 10 else 50.0, 2 if default < 10 else 0)
                    w.editingFinished.connect(lambda n=name: self._param_changed(n))
                self.param_widgets[name] = w
                self.param_form.addRow(name.replace("_", " "), w)
            self._built_for = key
        for name, w in self.param_widgets.items():
            if isinstance(w, QComboBox):
                w.blockSignals(True); w.setCurrentText(str(params[name])); w.blockSignals(False)
            else:
                w.setValue(float(params[name]))

    def _pick(self, row):
        if self._busy:
            return
        t = self.state.selected_track()
        if t is not None and 0 <= row < len(t.effects):
            self.state.select(self.state.sel, t.effects[row].id)

    def _add(self, anchor):
        i = self.idx()
        kind = self.kind.currentData()
        beat = 60.0 / (self.state.selected_track().bpm or self.state.plan.master_bpm)
        dur = {"backspin": 1.6, "tape_stop": 2 * beat, "cut": 4 * beat, "stutter": 2 * beat, "reverse": 2 * beat,
               "noise_riser": 8 * beat}.get(kind, 8 * beat)
        holder = {}

        def fn(p, lib):
            holder["e"] = planmod.add_effect(p, i, kind, anchor, None, dur, fxmod.default_params(kind))
        self.state.edit(fn)
        self._built_for = None
        self.state.select(i, holder["e"].id)

    def _timing_changed(self):
        e = self._cur()
        if self._busy or e is None:
            return
        i = self.idx()
        ch = dict(anchor=self.anchor.currentData(), offset=self.offset.value(), duration=self.duration.value())
        self.state.edit(lambda p, lib: planmod.update_effect(p, i, e.id, **ch))

    def _param_changed(self, name):
        e = self._cur()
        if self._busy or e is None:
            return
        w = self.param_widgets[name]
        val = w.currentText() if isinstance(w, QComboBox) else w.value()
        i = self.idx()
        self.state.edit(lambda p, lib: planmod.update_effect(p, i, e.id, params={name: val}))

    def _remove(self):
        e = self._cur()
        if e is None:
            return
        i = self.idx()
        self.state.edit(lambda p, lib: planmod.remove_effect(p, i, e.id))
        self.state.select(i, None)


def _video_still(path: str, w: int, h: int, t: float = 1.0, fit: str = "blur"):
    """A frame of a video (fitted like the exported video, portrait ones over their blurred copy), read with
    ffmpeg: no OpenGL needed. None if it can't be read."""
    import subprocess
    from PySide6.QtGui import QImage
    from .. import audio_io
    from ..video import fit_filter
    for at in (t, 0.0):
        try:
            out = subprocess.run([audio_io.ffmpeg(), "-v", "error", "-ss", f"{at:.3f}", "-i", str(path),
                                  "-frames:v", "1", "-filter_complex", fit_filter(path, w, h, 30, fit),
                                  "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                                 capture_output=True, timeout=30, **audio_io._no_window()).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        if len(out) >= w * h * 3:
            return QImage(out[:w * h * 3], w, h, w * 3, QImage.Format.Format_RGB888).copy()
    return None


class TrackVisualTab(_Tab):
    _still_ready = Signal(object, object)                 # (image, target)

    def __init__(self, state, thumbs: ThumbCache):
        super().__init__(state)
        self.thumbs = thumbs
        lay = QVBoxLayout(self)
        self.head = QLabel("Select a song to choose its visual")
        self.head.setWordWrap(True)
        lay.addWidget(self.head)
        self.combo = QComboBox()
        lay.addWidget(self.combo)
        clip = QHBoxLayout()
        self.b_clip = QPushButton("Use a video clip…")
        self.b_clip.setToolTip("Show a video file (looped) instead of a visual while this song plays")
        self.b_youtube = QPushButton("Find a video on YouTube…")
        self.b_youtube.setToolTip("Search YouTube for this song's music video, and download the one you pick into the project's clips folder")
        clip.addWidget(self.b_clip); clip.addWidget(self.b_youtube); clip.addStretch(1)
        lay.addLayout(clip)
        from .fit import video_fit_combo
        fitrow = QHBoxLayout()
        self.fit_label = QLabel("Video shape:")
        self.fit = video_fit_combo(per_song=True)
        fitrow.addWidget(self.fit_label); fitrow.addWidget(self.fit, 1)
        lay.addLayout(fitrow)
        self.fit.activated.connect(self._choose_fit)
        self.timing = QWidget()                       # (only for a clip: a song's own video is always in time)
        tl = QVBoxLayout(self.timing)
        tl.setContentsMargins(0, 0, 0, 0)
        r1, r2 = QHBoxLayout(), QHBoxLayout()
        self.offset = _spin(-1800, 1800, 0.05, 3, " s")
        self.offset.setKeyboardTracking(False)
        self.offset.setToolTip("When the clip starts, compared with the song. Minus: it starts earlier, which skips an intro "
                               "that the song doesn't have. Plus: it starts later.")
        r1.addWidget(QLabel("Video offset:")); r1.addWidget(self.offset, 1)
        self.nudges = []
        for ds, label in ((-1.0, "−1 s"), (-0.1, "−0.1"), (0.1, "+0.1"), (1.0, "+1 s")):
            b = QPushButton(label)
            b.setToolTip(f"Start the clip {abs(ds):g} s {'earlier' if ds < 0 else 'later'}")
            b.setStyleSheet("padding-left:6px;padding-right:6px")
            b.clicked.connect(lambda _=False, ds=ds: self._set_offset(self.offset.value() + ds))
            r1.addWidget(b)
            self.nudges.append(b)
        self.b_sound = QPushButton("Line up by sound")
        self.b_sound.setToolTip("Compare the clip's sound with the song and set the offset where they match")
        self.b_all = QPushButton("Line up all clips")
        self.b_all.setToolTip("Do this for every clip in the mix that has no offset yet")
        self.b_zero = QPushButton("Reset")
        self.b_zero.setToolTip("Start the clip together with the song")
        for b in (self.b_sound, self.b_all, self.b_zero):
            r2.addWidget(b)
        r2.addStretch(1)
        self.where = QLabel()
        self.where.setWordWrap(True); self.where.setStyleSheet("color:#8b93a1")
        tl.addLayout(r1); tl.addLayout(r2); tl.addWidget(self.where)
        lay.addWidget(self.timing)
        self._sound_notes: dict[tuple, str] = {}      # (track uid, clip) -> what the last comparison said
        self.offset.valueChanged.connect(self._set_offset)
        self.b_sound.clicked.connect(lambda: self._line_up([self._clip_of(self.idx())]))
        self.b_all.clicked.connect(self._line_up_all)
        self.b_zero.clicked.connect(lambda: self._set_offset(0.0))
        from .fit import FitImage
        self.pic = FitImage(QSize(320, 180))          # (as big as there's room for, up to 480 x 270)
        self.pic.setMaximumSize(QSize(480, 270))
        self.pic.setStyleSheet("background:#111;border-radius:6px")
        lay.addWidget(self.pic)
        live = QHBoxLayout()
        self.b_live = QPushButton("▶ Live preview")
        self.b_live.setCheckable(True)
        self.b_live.setToolTip("See this song's visual (or video clip) moving, on its own: no transitions, small size")
        live.addWidget(self.b_live)
        live.addStretch(1)
        lay.addLayout(live)
        self._shown = None                            # the visual whose picture is (or will be) in the frame
        self._worker = None                           # draws the live preview / a clip's still, on its own thread
        self._live_t0 = 0.0
        self._live_k = 0
        self._still_for = None
        self._still_ready.connect(self._got_still)
        from PySide6.QtCore import QTimer
        self._timer = QTimer(self)
        self._timer.setInterval(66)
        self._timer.timeout.connect(self._live_tick)
        self.b_live.toggled.connect(self._live_toggled)
        self.note = QLabel()
        self.note.setWordWrap(True); self.note.setStyleSheet("color:#8b93a1")
        lay.addWidget(self.note)
        lay.addStretch(1)
        self.combo.currentIndexChanged.connect(self._choose)
        self.b_clip.clicked.connect(self._choose_clip)
        self.b_youtube.clicked.connect(self._find_on_youtube)
        thumbs.updated.connect(self._thumb)
        state.library_changed.connect(self.touch)
        self._listed = None                           # what the list of visuals was made from
        self._refresh()

    def _thumb(self, sid):
        if sid == self._shown and self.seen():        # (only the one this tab is waiting for)
            self.refresh()

    def _resolved(self):
        st = self.state
        key = (st.gen, len(st.shaders.all()), id(st.plan))
        if getattr(self, "_res", None) is None or self._res[0] != key:
            self._res = (key, resolve_assignments(st.plan, st.lib, st.video, st.shaders))
        return self._res[1]

    def _refresh(self):
        t = self.state.selected_track()
        self._shown = None
        for w in (self.combo, self.b_clip, self.b_youtube):
            w.setEnabled(t is not None)
        if t is None:
            self.timing.hide()
        path = self.state.paths.get(t.song_id) if t is not None else None
        remembered = self.state.video.clips.get(t.uid) if t is not None else None
        cur = self._resolved()[self.idx()] if t is not None and self.idx() < len(self._resolved()) else ""
        if str(cur).startswith("@clip:"):
            remembered = cur[6:]
        pick = self.state.shaders.get(cur) if cur else None
        is_video_song = bool(path and is_video_file(path))
        own_video = t is not None and shows_own_video(self.state.video, t.uid, path)
        mine = self.state.video.assignments.get(t.uid, "") if t is not None and self.state.video.mode == "per_song" else ""
        items = [("✦ Let the app choose" + (" a visual" if is_video_song else "")
                  + (f" (now: {pick.name})" if pick is not None and not own_video and mine in ("", "@auto") else ""), "@auto")]
        if is_video_song:
            items.insert(0, ("▶ This song's own video", "@video"))
        if remembered:
            items.append(("▶ Video clip: " + Path(remembered).name, "@clip:" + remembered))
        rest = [(visual_label(sh), sh.id) for sh in self.state.shaders.all()]
        self.combo.blockSignals(True)
        if self._listed != rest:                       # (hundreds of visuals: only when they've changed)
            self.combo.clear()
            for label, sid in rest:
                self.combo.addItem(label, sid)
            self._listed, self._firsts = rest, 0
        for _ in range(self._firsts):                  # the few entries above them are about this song
            self.combo.removeItem(0)
        for i, (label, key) in enumerate(items):
            self.combo.insertItem(i, label, key)
        self._firsts = len(items)
        self.combo.setCurrentIndex(0)
        self.combo.blockSignals(False)
        if t is None:
            self.head.setText("Select a song to choose its visual")
            self.pic.clear()
            return
        res = self._resolved()
        sid = res[self.idx()] if self.idx() < len(res) else ""
        self.timing.setVisible(str(sid).startswith("@clip:"))
        if self.timing.isVisibleTo(self):
            off = float(self.state.video.offsets.get(t.uid, 0.0))
            self.offset.blockSignals(True); self.offset.setValue(off); self.offset.blockSignals(False)
            self.b_zero.setEnabled(off != 0)
            words = (f"The clip starts {abs(off):.2f} s {'before' if off < 0 else 'after'} the song." if off else
                     "The clip starts together with the song.")
            self.where.setText(words + " " + self._sound_notes.get((t.uid, sid[6:]), ""))
        self.head.setText(f"Visual while <b>{self.state.lib[t.song_id].title}</b> plays")
        self.combo.blockSignals(True)
        self.combo.setCurrentIndex(max(0, self.combo.findData("@video" if own_video else sid if mine not in ("", "@auto") else "@auto")))
        self.combo.blockSignals(False)
        sh = self.state.shaders.get(sid)
        is_vid = str(sid).startswith("@clip:") or own_video
        self.fit_label.setVisible(is_vid)
        self.fit.setVisible(is_vid)
        if is_vid:
            own = self.state.video.fits.get(t.uid)
            self.fit.setItemText(0, "Same as the whole video ("
                                 + ("blurred background" if self.state.video.fit_for(None) == "blur" else "fill the frame") + ")")
            self.fit.setCurrentIndex(max(0, self.fit.findData(own)) if own else 0)
        if str(sid).startswith("@clip:"):
            self.head.setText(self.head.text() + f"<br>Video clip: <b>{Path(sid[6:]).name}</b>")
            self._still(("clip", sid[6:]))
        elif own_video:
            self.head.setText(self.head.text() + "<br>This song is a video file, so its own video is shown. "
                              "Pick a visual in the list to use that instead; pick “▶ This song's own video” to switch back.")
            self._still(("video", path))
        elif sh and self.b_live.isChecked():
            pass                                       # (the live preview is showing it)
        elif sh:
            self._shown = sh.id
            pm = self.thumbs.get(sh)
            if pm:
                self.pic.setPixmap(pm)
            else:
                self.pic.setText("…")
        mode = self.state.video.mode
        self.note.setText("" if mode == "per_song" else
                          f"Video mode is “{MODE_LABELS[mode]}”. Picking a visual here switches to “I choose per song” "
                          "and keeps everyone else's visual as it is now.")

    # ------------------------------------------------------------------ previews
    def _target(self):
        """What this song shows: ("shader", Shader) / ("clip", file) / ("video", file), or None."""
        t = self.state.selected_track()
        if t is None:
            return None
        res = self._resolved()
        i = self.idx()
        sid = res[i] if i < len(res) else ""
        path = self.state.paths.get(t.song_id)
        v = self.state.video
        if str(sid).startswith("@clip:"):
            return ("clip", sid[6:])
        if shows_own_video(v, t.uid, path):
            return ("video", path)
        sh = self.state.shaders.get(sid)
        return ("shader", sh) if sh else None

    def _ensure_worker(self):
        if self._worker is None:
            from .workers import FrameWorker
            self._worker = FrameWorker(320, 180, self)
            self._worker.frame.connect(self._frame)
            self._worker.unavailable.connect(lambda m: self.pic.setText("Previews need OpenGL 3.3"))
            self._worker.failed.connect(lambda m, _t: self.pic.setText("Couldn't draw it:\n" + m[-200:]))
            self._worker.start()
        return self._worker

    def _fit_now(self) -> str:
        t = self.state.selected_track()
        return self.state.video.fit_for(t.uid if t is not None else None)

    def _clock(self):
        """The selected song's music, from its start (so the preview's visual follows its beat and sections)."""
        from ..songclock import SongClock
        tr = self.state.selected_track()
        an = self.state.lib.get(tr.song_id) if tr is not None else None
        return SongClock(an, 0.0, None, self.idx()) if an is not None else None

    @staticmethod
    def _job(target, t, k, clock=None, fit="blur"):
        kind, what = target

        def job(r):
            if kind == "shader":
                from ..video import AudioTexture
                if not isinstance(r.audio, AudioTexture) or r.audio.mono is not None:
                    r.audio = AudioTexture(None)       # (a gentle stand-in beat for music-reactive visuals)
                r.last_t = -1.0
                r.update_audio(t)
                r.draw_shader(what, t, k, 0, audio_t=t, clock=clock)
            elif not r.draw_video(what, t, 0, loop=True, fit=fit):
                raise RuntimeError(f"Couldn't read the video {Path(what).name}")
            return r.composite(0.0)
        return job

    def _still(self, target):
        """A clip's (or the song's own video's) picture, a second in."""
        if self.b_live.isChecked():
            return
        if self._still_for == target and self.pic.pixmap() is not None:
            return
        self._still_for = target
        self.pic.setText("…")
        if target[0] in ("clip", "video"):                 # (read straight from the file: works without OpenGL)
            import threading
            path = str(target[1])
            fit = self._fit_now()
            def read():
                img = _video_still(path, 320, 180, fit=fit)
                try:
                    self._still_ready.emit(img, target)
                except RuntimeError:                       # (the window closed meanwhile)
                    pass
            threading.Thread(target=read, daemon=True).start()
            return
        self._ensure_worker().submit(self._job(target, 1.0, 0, self._clock()), ("still", target))

    def _got_still(self, img, target):
        if img is None:
            if target == self._still_for and not self.b_live.isChecked():
                self.pic.setText(f"Couldn't read the video {Path(str(target[1])).name}")
            return
        self._frame(img, ("still", target))

    def _frame(self, img, tag):
        from PySide6.QtGui import QPixmap
        if tag == "live" and not self.b_live.isChecked():
            return
        if isinstance(tag, tuple) and tag[0] == "still" and (self.b_live.isChecked() or tag[1] != self._still_for):
            return
        self.pic.setPixmap(QPixmap.fromImage(img))

    def _live_toggled(self, on):
        import time
        self.b_live.setText("❚❚ Stop preview" if on else "▶ Live preview")
        if on:
            self._live_t0 = time.monotonic()
            self._ensure_worker()
            self._timer.start()
        else:
            self._timer.stop()
            self._still_for = None
            self._refresh()

    def _live_tick(self):
        import time
        target = self._target()
        if target is None or not on_screen(self):
            return
        self._live_k += 1
        c = self._clip_of(self.idx()) if target[0] == "clip" else None        # (a clip: from where the song begins)
        begin = c[2] - self.state.video.offsets.get(c[0], 0.0) if c else 0.0
        self._worker.submit(self._job(target, begin + time.monotonic() - self._live_t0, self._live_k, self._clock(),
                                      self._fit_now()),
                            "live")

    def hideEvent(self, e):
        if self.b_live.isChecked():
            self.b_live.setChecked(False)
        super().hideEvent(e)

    def shutdown(self):
        self._timer.stop()
        if self._worker is not None:
            self._worker.stop()
            self._worker.wait(3000)
            self._worker = None

    def _choose_fit(self, _):
        t = self.state.selected_track()
        if t is None:
            return
        f, uid = self.fit.currentData(), t.uid

        def fn(v):
            if f:
                v.fits[uid] = f
            else:
                v.fits.pop(uid, None)
        self.state.edit_video(fn)
        self._still_for = None                         # (shows the new shape)
        self.refresh()

    def _choose_clip(self):
        if self.idx() < 0:
            return
        p, _ = QFileDialog.getOpenFileName(self, "Video clip for this song", "",
                                           "Video clips (*.mp4 *.mkv *.mov *.webm *.avi *.m4v)")
        if p:
            self._assign("@clip:" + p)
            self._line_up([self._clip_of(self.idx())], quiet=True)

    def _find_on_youtube(self):
        t = self.state.selected_track()
        if t is None:
            return
        from .. import project
        from .youtube_dialog import YouTubeDialog
        an = self.state.lib[t.song_id]
        dlg = YouTubeDialog(an.title, an.artist, an.duration, project.clips_dir, self.window())
        if not dlg.exec() or dlg.file is None or self.state.selected_track() is not t:
            return
        self._assign("@clip:" + str(dlg.file))
        self._line_up([self._clip_of(self.idx())])

    # ------------------------------------------------------------------ a clip's timing
    def _clip_of(self, i):
        """(track uid, song file, from, to, clip file) if song i shows a clip, else None."""
        res, tracks = self._resolved(), self.state.plan.tracks
        if not (0 <= i < len(tracks) and i < len(res) and str(res[i]).startswith("@clip:")):
            return None
        t = tracks[i]
        path = self.state.paths.get(t.song_id)
        return (t.uid, path, t.src_start, t.src_end, res[i][6:]) if path else None

    def _set_offset(self, s):
        t = self.state.selected_track()
        c = self._clip_of(self.idx())
        s = round(max(-1800.0, min(1800.0, float(s))), 3)
        if self._busy or c is None or abs(s - self.state.video.offsets.get(t.uid, 0.0)) < 1e-6:
            return
        self._sound_notes.pop((c[0], c[4]), None)
        self.state.edit_video(lambda v: v.offsets.__setitem__(t.uid, s))

    def _line_up_all(self):
        todo = [c for i in range(len(self.state.plan.tracks)) if (c := self._clip_of(i)) and c[0] not in self.state.video.offsets]
        if not todo:
            self.where.setText("Every clip has an offset already. Use “Line up by sound” to do this one again.")
            return
        self._line_up(todo)

    def _line_up(self, todo, quiet=False):
        """Set the offsets of these clips by comparing their sound with their songs'. quiet: a clip you just picked, which
        is often no video of the song, so no match is no news."""
        todo = [c for c in todo if c]
        win = self.window()
        if not todo or not hasattr(win, "run_task"):
            return
        single = len(todo) == 1

        def job(cb, cancel):
            from .. import videosync
            from ..video import Cancelled
            out = []
            for k, (uid, song, a, b, clip) in enumerate(todo):
                if cancel():
                    raise Cancelled("Cancelled")
                name = "" if single else f"{k + 1} of {len(todo)}: {Path(clip).name}\n"
                try:
                    r = videosync.song_offset(song, a, b, clip, lambda m, f, k=k, name=name: cb(name + m, (k + f) / len(todo)))
                except Exception:  # noqa: BLE001 - one unreadable file doesn't stop the others
                    r = videosync.SyncResult(0.0, 0.0, "", False)
                out.append((uid, clip, r))
            return out

        def done(res):
            now = {c[0]: c[4] for i in range(len(self.state.plan.tracks)) if (c := self._clip_of(i))}
            good = {}
            for uid, clip, r in res:
                if now.get(uid) != clip:                       # (changed meanwhile)
                    continue
                if r.found and r.confidence >= 0.3:
                    good[uid] = r.offset
                    self._sound_notes[(uid, clip)] = "Lined up by sound."
                elif not quiet:
                    self._sound_notes[(uid, clip)] = ("Its sound doesn't match the song, so the offset wasn't changed. Set it by hand, "
                                                      "with Preview video open.")
            if good:
                self.state.edit_video(lambda v: v.offsets.update(good))
            else:
                self.refresh()
            if not single:
                left = len(res) - len(good)
                win.statusBar().showMessage(f"Lined up {len(good)} of {len(res)} clips by sound."
                                            + (f" {left} didn't match the song; set those by hand." if left else ""), 12000)

        win.run_task("Lining the clip up with the song…" if single else "Lining the clips up with their songs…", job, done)

    def _choose(self, _):
        if self._busy or self.idx() < 0:
            return
        self._assign(self.combo.currentData())

    def _assign(self, sid):
        t = self.state.selected_track()
        path = self.state.paths.get(t.song_id) if t is not None else None
        video_song, own_now = bool(path and is_video_file(path)), t is not None and shows_own_video(self.state.video, t.uid, path)
        if sid is None or (sid == "@auto" and self.state.video.mode != "per_song" and not own_now) or (sid == "@video" and own_now):
            return                                      # (it's like that already)
        res = self._resolved()
        i = self.idx()
        uids = [t.uid for t in self.state.plan.tracks]
        vids = {t.uid for t in self.state.plan.tracks
                if self.state.paths.get(t.song_id) and is_video_file(self.state.paths[t.song_id])}

        def fn(v):
            if v.mode != "per_song":
                # everyone else keeps the visual the app gave them (still the app's pick: a new mix re-picks it);
                # video songs keep showing their own video unless you pick something for them
                v.auto_picks = {u: s for u, s in zip(uids, res) if u not in vids}
                v.mode = "per_song"
            if sid == "@auto" and video_song and v.use_video:
                v.assignments[uids[i]] = "@auto"        # a video song shows its own video unless it's told otherwise
            elif sid == "@auto" or (sid == "@video" and v.use_video):       # back to what it does by itself
                v.assignments.pop(uids[i], None)
            elif sid == "@video":                         # (turned off for the mix, but not for this song)
                v.assignments[uids[i]] = "@video"
            else:
                v.assignments[uids[i]] = sid
                if str(sid).startswith("@clip:"):
                    if v.clips.get(uids[i]) != sid[6:]:
                        v.offsets.pop(uids[i], None)      # (another clip: its own timing)
                    v.clips[uids[i]] = sid[6:]
        self.state.edit_video(fn)


# =================================================================== cue sheet
class CuePanel(WhenSeen, QWidget):
    export_clicked = Signal()

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Track breaks in the finished mix (written next to your export as a .cue and a text list)"))
        top.addStretch(1)
        self.btn = QPushButton("Save cue sheet…")
        self.copy = QPushButton("Copy track list")
        top.addWidget(self.copy); top.addWidget(self.btn)
        lay.addLayout(top)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Time", "Artist", "Title", "BPM", "Key", "Comes in with"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h.setStretchLastSection(True)
        for c, w in enumerate((70, 180, 280, 60, 60)):
            self.table.setColumnWidth(c, w)
        lay.addWidget(self.table)
        self.btn.clicked.connect(self.export_clicked)
        self.copy.clicked.connect(self._copy)
        self.table.cellClicked.connect(lambda r, c: state.select(r))
        state.changed.connect(self.touch)
        state.selection.connect(self._sel)
        self.refresh()

    def refresh(self):
        rows = cuemod.tracklist(self.state.plan, self.state.lib) if self.state.plan.tracks else []
        self._stale = False
        self.table.setRowCount(len(rows))
        for r, d in enumerate(rows):
            vals = [fmt_time(d["cue"]), d["artist"], d["title"], f"{d['bpm']:g}", d["key"],
                    TRANSITION_LABELS.get(d["transition_in"], "start of the mix" if r == 0 else "")]
            for c, v in enumerate(vals):
                it = self.table.item(r, c)
                if it is None:
                    self.table.setItem(r, c, QTableWidgetItem(v))
                elif it.text() != v:
                    it.setText(v)
        self._sel()

    def _sel(self):
        if 0 <= self.state.sel < self.table.rowCount():
            self.table.selectRow(self.state.sel)
            self.table.scrollTo(self.table.model().index(self.state.sel, 0))

    def showEvent(self, e):                                    # noqa: N802
        super().showEvent(e)
        QTimer.singleShot(0, self._sel)                        # (once the table knows how big it is)

    def _copy(self):
        from PySide6.QtWidgets import QApplication

        if self._stale:
            self.refresh()
        lines = []
        for r in range(self.table.rowCount()):
            who = self.table.item(r, 1).text()
            lines.append(f"{self.table.item(r, 0).text()}  {who + ' - ' if who else ''}{self.table.item(r, 2).text()}")
        QApplication.clipboard().setText("\n".join(lines))


# ================================================================ visuals library
class VisualsPanel(WhenSeen, QWidget):
    add_clicked = Signal()
    add_milk_clicked = Signal()

    def __init__(self, state: AppState, thumbs: ThumbCache):
        super().__init__()
        self.state, self.thumbs = state, thumbs
        self._busy = False
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        row = QHBoxLayout()
        head = QLabel("<b>Visuals</b>")
        head.setToolTip("Saved on this computer, ready to use offline.")
        row.addWidget(head)
        row.addStretch(1)
        row.addStretch(1)
        self.b_add = QPushButton("Add from Shadertoy…")
        self.b_milk = QPushButton("Add MilkDrop…")
        self.b_milk.setToolTip("Browse the MilkDrop preset pack, or import .milk files.")
        self.b_remove = QPushButton("Remove")
        row.addWidget(self.b_add); row.addWidget(self.b_milk); row.addWidget(self.b_remove)
        left.addLayout(row)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(160, 90))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSpacing(8)
        self.list.setWordWrap(True)
        self.list.setGridSize(QSize(180, 128))
        left.addWidget(self.list, 1)
        lay.addLayout(left, 3)

        box = QGroupBox("Video")
        form = QVBoxLayout(box)
        self.group = QButtonGroup(self)
        self.radios = {}
        for m in MODES:
            rb = QRadioButton(MODE_LABELS[m])
            self.group.addButton(rb)
            self.radios[m] = rb
            form.addWidget(rb)
        self.single = QComboBox()
        one = QLabel("The one visual (for “One visual for the whole video”):")
        one.setWordWrap(True)
        form.addWidget(one)
        form.addWidget(self.single)
        self.reroll = QPushButton("Pick different random visuals")
        form.addWidget(self.reroll)
        srow = QHBoxLayout()
        srow.addWidget(QLabel("The app picks from:"))
        self.source = QComboBox()
        for k, v in VISUAL_SOURCES:
            self.source.addItem(v, k)
        self.source.setToolTip("Which visuals “Let the app choose” and “Random” use. You can still give any song any visual.")
        srow.addWidget(self.source, 1)
        form.addLayout(srow)
        f2 = QFormLayout()
        self.res = QComboBox()
        for label, wh in (("1280 × 720 (HD)", (1280, 720)), ("1920 × 1080 (Full HD)", (1920, 1080)),
                          ("854 × 480", (854, 480)), ("1080 × 1080 (square)", (1080, 1080))):
            self.res.addItem(label, f"{wh[0]}x{wh[1]}")
        self.fps = QComboBox()
        for v in (24, 30, 60):
            self.fps.addItem(f"{v} fps", v)
        self.overlay = QCheckBox("Show cover art, artist and title (lower left)")
        from .fit import video_fit_combo
        self.vfit = video_fit_combo()
        f2.addRow("Size", self.res)
        f2.addRow("Frame rate", self.fps)
        f2.addRow("Videos of another shape", self.vfit)
        self.use_video = QCheckBox("Video songs show their own video")
        self.use_video.setToolTip("Songs that are video files (a music video, say) show their own picture, in time with the "
                                  "music, instead of a visual. You can still pick something else for a song in its Visual tab.")
        self.b_own = QPushButton("Own video for every video song")
        self.b_own.setToolTip("Some video songs have a visual or a clip picked for them: show their own videos again")
        form.addWidget(self.use_video)
        form.addWidget(self.b_own)
        form.addLayout(f2)
        form.addWidget(self.overlay)
        form.addStretch(1)
        lay.addWidget(box, 2)

        self.b_add.clicked.connect(self.add_clicked)
        self.b_milk.clicked.connect(self.add_milk_clicked)
        self.source.currentIndexChanged.connect(
            lambda _: None if self._busy else self.state.edit_video(lambda v: setattr(v, "visual_source", self.source.currentData())))
        self.b_remove.clicked.connect(self._remove)
        self.group.buttonToggled.connect(self._mode)
        self.single.currentIndexChanged.connect(self._single)
        self.reroll.clicked.connect(lambda: state.edit_video(lambda v: setattr(v, "seed", v.seed + 1)))
        self.res.currentIndexChanged.connect(self._size)
        self.fps.currentIndexChanged.connect(self._fps)
        self.use_video.toggled.connect(lambda c: None if self._busy else state.edit_video(lambda v: setattr(v, "use_video", c)))
        self.b_own.clicked.connect(self._all_own)
        self.overlay.toggled.connect(lambda c: None if self._busy else state.edit_video(lambda v: setattr(v, "show_overlay", c)))
        self.vfit.activated.connect(lambda _: None if self._busy else state.edit_video(
            lambda v: setattr(v, "video_fit", self.vfit.currentData())))
        thumbs.updated.connect(self._thumb)
        state.changed.connect(self.touch)
        state.library_changed.connect(self._library_changed)
        self._old_list = False                         # the library changed while this was out of sight
        self.rebuild()

    def _library_changed(self):
        if self.seen():
            self.rebuild()
        else:
            self._old_list = self._stale = True

    def rebuild(self):
        self._busy, self._old_list = True, False
        self.list.clear()
        self.single.clear()
        self._items = {}
        for sh in self.state.shaders.all():
            it = self._items[sh.id] = VisualItem(sh, self.thumbs, visual_label(sh) + (" ⚠" if sh.warnings else ""),
                                                 QSize(172, 120))
            self.list.addItem(it)
            tip = [f"{sh.name}" + (f" by {sh.author}" if sh.author else "")]
            tip += sh.warnings
            if sh.url:
                tip.append(sh.url)
            it.setToolTip("\n".join(tip))
            self.single.addItem(visual_label(sh), sh.id)
        self._busy = False
        self.refresh()

    def _thumb(self, sid):
        it = self._items.get(sid)
        if it is not None and self.isVisible():
            self.list.update(self.list.indexFromItem(it))

    def refresh(self):
        if self._old_list:
            return self.rebuild()
        self._stale = False
        v = self.state.video
        self._busy = True
        self.radios[v.mode].setChecked(True)
        self.single.setCurrentIndex(max(0, self.single.findData(v.single_shader)))
        self.single.setEnabled(v.mode == "single")
        self.reroll.setEnabled(v.mode == "random")
        self.source.setCurrentIndex(max(0, self.source.findData(getattr(v, "visual_source", "all"))))
        self.source.setEnabled(v.mode in ("auto", "random"))
        self.res.setCurrentIndex(max(0, self.res.findData(f"{v.width}x{v.height}")))
        self.fps.setCurrentIndex(max(0, self.fps.findData(v.fps)))
        self.overlay.setChecked(v.show_overlay)
        self.use_video.setChecked(v.use_video)
        self.b_own.setVisible(bool(self._others()))
        self.vfit.setCurrentIndex(max(0, self.vfit.findData(v.video_fit)))
        self._busy = False

    def _others(self) -> list[str]:
        """The video songs that show something else than their own video."""
        st = self.state
        return [t.uid for t in st.plan.tracks if (p := st.paths.get(t.song_id)) and is_video_file(p) and not shows_own_video(st.video, t.uid, p)]

    def _all_own(self):
        uids = set(self._others())

        def fn(v):
            v.use_video = True
            v.assignments = {k: x for k, x in v.assignments.items() if k not in uids}
        self.state.edit_video(fn)
        self.window().statusBar().showMessage(f"{len(uids)} video song{'s show their own videos' if len(uids) != 1 else ' shows its own video'} now (Undo puts it back)", 6000)

    def _mode(self, btn, checked):
        if self._busy or not checked:
            return
        m = next(k for k, r in self.radios.items() if r is btn)
        self.state.edit_video(lambda v: setattr(v, "mode", m))

    def _single(self, _):
        if self._busy:
            return
        sid = self.single.currentData()
        if sid:
            self.state.edit_video(lambda v: setattr(v, "single_shader", sid))

    def _size(self, _):
        if self._busy:
            return
        w, h = (int(n) for n in self.res.currentData().split("x"))
        self.state.edit_video(lambda v: (setattr(v, "width", w), setattr(v, "height", h)))

    def _fps(self, _):
        if self._busy:
            return
        self.state.edit_video(lambda v: setattr(v, "fps", self.fps.currentData()))

    def _remove(self):
        it = self.list.currentItem()
        if not it:
            return
        sid = it.data(Qt.ItemDataRole.UserRole)
        try:
            self.state.shaders.remove(sid)
        except ValueError as e:
            self.window().statusBar().showMessage(str(e), 5000)
            return
        self.thumbs.forget(sid)

        def fn(v):
            v.assignments = {k: x for k, x in v.assignments.items() if x != sid}
            if v.single_shader == sid:
                v.single_shader = "builtin:plasma"
        self.state.edit_video(fn)
        self.rebuild()
