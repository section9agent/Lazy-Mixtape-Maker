"""The Lazy Mixtape Maker window."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QProgressDialog, QPushButton, QScrollArea, QSplitter,
                               QTabWidget, QToolBar, QToolButton, QVBoxLayout, QWidget)

from .. import __version__, audio_io, cue as cuemod, dsp, filetypes, plan as planmod, prefs, updater
from ..audio_io import SR
from .. import songinfo
from ..playlist import expand_inputs
from ..engine import PREVIEW_SCOPES, analyze_library, export_both, export_session, preview_window
from ..render import MissingSongsError
from ..video import estimate_video, render_video
from ..visuals import ShaderLibrary, make_context
from . import theme
from .player import AudioPlayer
from .transition_editor import TransitionsPanel
from .dialogs import AddVisualDialog, GenerateDialog
from .song_info import SongInfoDialog
from .shader_manager import ShaderManager
from .fit import FitTabs
from .panels import CuePanel, Inspector, ThumbCache, VisualsPanel, fmt_hms, fmt_time
from .state import AppState
from .timeline import TimelineWidget, track_color
from .tasks import BOTH, CASSETTE, VHS, TaskMixin, saved_files, size_first
from .about import AboutDialog
from .update_ui import UpdateMixin
from .workers import Worker

ORG, APP = "LazyMixtapeMaker", "Lazy Mixtape Maker"
SESSION_FILTER = "Lazy Mixtape session (*.lmm)"
AUDIO_FILTER = "Music, video and playlists (*.mp3 *.wav *.flac *.m4a *.mp4 *.mkv *.mov *.webm *.avi *.m4v *.m3u *.m3u8 *.pls *.xspf)"
PLAYLIST_FILTER = "Playlists (*.m3u *.m3u8 *.pls *.xspf)"


class TrackList(QListWidget):
    from PySide6.QtCore import Signal
    moved = Signal(int, int)
    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(QListWidget.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setIconSize(QSize(12, 12))
        self.setSpacing(1)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.source() is self:
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls() or e.source() is self:
            e.acceptProposedAction()

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            self.files_dropped.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
            e.acceptProposedAction()
        elif e.source() is self:
            src = self.currentRow()
            item = self.itemAt(e.position().toPoint())
            dst = self.row(item) if item else self.count() - 1
            e.setDropAction(Qt.DropAction.IgnoreAction)
            e.accept()
            QTimer.singleShot(0, lambda: self.moved.emit(src, dst))


class MainWindow(UpdateMixin, TaskMixin, QMainWindow):
    def __init__(self, shaders: ShaderLibrary | None = None):
        super().__init__()
        self.settings = QSettings(ORG, APP)
        self.state = AppState(shaders)
        from .. import project
        project.clean_old_working(keep=project.current())   # working folders a crash left behind, 2+ weeks old
        self.thumbs = ThumbCache(self)
        self.task: Worker | None = None
        self.progress: QProgressDialog | None = None
        self.tmp = Path(tempfile.mkdtemp(prefix="lmm_preview_"))
        from ..live import ChunkCache
        self.live_cache = ChunkCache()     # mix pieces already rendered for playback (by what's heard in them)
        self._snap = None                  # (audio rev, live.Snapshot)
        self._row_icons: dict = {}         # the coloured squares in the song list
        self._play_shown = None            # what the Play button looks like now
        self._player = None
        self._pv = None                    # what's playing: {"scope", "t0", "t1", "rev"}
        self.setAcceptDrops(True)
        self.resize(1360, 860)
        self._build_ui()
        self._build_actions()
        self._init_player()
        self.init_updates()
        self.state.stems_wanted.connect(self.split_stems)
        s = self.state
        s.changed.connect(self._on_changed)
        s.selection.connect(self._on_selection)
        s.library_changed.connect(self._on_changed)
        s.library_changed.connect(self._name_stems)
        from ..levels import Warmer
        self.levels = Warmer()                         # (measures the songs' loudness ahead of time)
        s.library_changed.connect(lambda: self.levels.want([(t.song_id, s.paths.get(t.song_id, "")) for t in s.plan.tracks]))
        s.title_changed.connect(self._update_title)
        self._on_changed()
        self._update_title()

    # ------------------------------------------------------------------- layout
    def _build_ui(self):
        s = self.state
        # left: the songs in the mix
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(8, 8, 4, 4)
        ll.addWidget(QLabel("<b>Songs in the mix</b>"))
        self.list = TrackList()
        ll.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_up, self.b_down, self.b_remove = QPushButton(), QPushButton(), QPushButton("Remove")
        self.b_info = QPushButton("Song info…")
        self.b_info.setToolTip("Change this song's cover art, artist and title")
        self.b_up.setToolTip("Move up"); self.b_down.setToolTip("Move down")
        self.b_up.setFixedSize(52, 38); self.b_down.setFixedSize(52, 38)
        for b in (self.b_up, self.b_down):
            b.setIconSize(QSize(30, 30))
            b.setStyleSheet("padding: 0")
        self.b_up.setIcon(theme.arrow_icon(True)); self.b_down.setIcon(theme.arrow_icon(False))
        row.addWidget(self.b_up); row.addWidget(self.b_down); row.addStretch(1); row.addWidget(self.b_info); row.addWidget(self.b_remove)
        ll.addLayout(row)
        hint = QLabel("Drag songs to reorder. Drop music files here to add them.")
        hint.setStyleSheet("color:#8b93a1"); hint.setWordWrap(True)
        ll.addWidget(hint)
        # right: inspector
        self.inspector = Inspector(s, self.thumbs)
        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(left); top.addWidget(self.inspector)
        top.setSizes([480, 620])
        # bottom: timeline / cue sheet / visuals
        self.timeline = TimelineWidget(s)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.timeline)
        self.scroll.setWidgetResizable(False)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        tl = QWidget()
        tv = QVBoxLayout(tl)
        tv.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.setContentsMargins(8, 4, 8, 0)
        self.time_label = QLabel("0:00")
        bar.addWidget(self.time_label)
        bar.addSpacing(16)
        bar.addWidget(QLabel("Preview"))
        self.scope = QComboBox()
        for k, v in PREVIEW_SCOPES:
            self.scope.addItem(v, k)
        self.scope.setToolTip("What Play renders and plays.\n"
                              "1 transition: the blend nearest the playhead, with a few seconds either side (quickest).\n"
                              "4 songs: the four songs around the playhead's nearest blend.\n"
                              "Whole mix: everything, from the playhead.")
        self.scope.setCurrentIndex(max(0, self.scope.findData(self.settings.value("preview_scope", "mix"))))
        self.scope.currentIndexChanged.connect(self._scope_changed)
        bar.addWidget(self.scope)
        bar.addStretch(1)
        for txt, tip, fn in (("−", "Zoom out", lambda: self.timeline.set_zoom(self.timeline.pps / 1.3)),
                             ("+", "Zoom in", lambda: self.timeline.set_zoom(self.timeline.pps * 1.3)),
                             ("Fit", "Fit the whole mix", lambda: self.timeline.fit_to(self.scroll.viewport().width()))):
            b = QPushButton(txt); b.setToolTip(tip); b.setFixedSize(56, 34); b.setStyleSheet("font-size: 18px; padding: 0"); b.clicked.connect(fn); bar.addWidget(b)
        tv.addLayout(bar)
        tv.addWidget(self.scroll, 1)
        self.cue = CuePanel(s)
        self.visuals = VisualsPanel(s, self.thumbs)
        self.bottom = FitTabs()          # pages scroll rather than squash on small screens (Steam Deck)
        self.bottom.addTab(tl, "Timeline", wrap=False)
        self.bottom.addTab(self.cue, "Cue sheet")
        self.bottom.addTab(self.visuals, "Visuals")
        self.transitions = TransitionsPanel(s)
        self.bottom.addTab(self.transitions, "Video transitions")
        self.library = ShaderManager(s.shaders, self.thumbs, "Use for the whole video")
        self.bottom.addTab(self.library, "Shader library")
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(top); split.addWidget(self.bottom)
        split.setSizes([440, 360])
        self.setCentralWidget(split)
        self.info = QLabel()
        self.statusBar().addPermanentWidget(self.info)
        # wiring
        self.list.currentRowChanged.connect(lambda r: s.select(r) if r >= 0 else None)
        self.list.moved.connect(self._reorder)
        self.list.itemDoubleClicked.connect(lambda it: self.edit_song_info(self.list.row(it)))
        self.b_info.clicked.connect(lambda: self.edit_song_info())
        self.list.files_dropped.connect(lambda ps: self.add_files(ps, ask_options=any(Path(p).is_dir() for p in ps)))
        self.b_up.clicked.connect(lambda: self._nudge(-1))
        self.b_down.clicked.connect(lambda: self._nudge(1))
        self.b_remove.clicked.connect(self.remove_selected)
        self.timeline.seek.connect(self._seek)
        self.timeline.transition_clicked.connect(self._edit_transition)
        self.cue.export_clicked.connect(self.export_cue)
        self.visuals.add_clicked.connect(self.add_visual)
        self.visuals.add_milk_clicked.connect(self.add_milk)
        self.library.changed.connect(lambda: (s.library_changed.emit(), s.changed.emit()))
        self.library.use_clicked.connect(self._use_for_all)

    def _build_actions(self):
        def act(text, slot, shortcut=None, tip=None, glyph=None):
            a = QAction(text, self)
            if glyph:
                a.setIcon(theme.glyph_icon(glyph))
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if tip:
                a.setToolTip(tip)
            return a

        self.a_new = act("New", self.new_session, "Ctrl+N")
        self.a_open = act("Open session…", self.open_session, "Ctrl+O")
        self.a_save = act("Save session", self.save_session, "Ctrl+S")
        self.a_save_as = act("Save session as…", lambda: self.save_session(True), "Ctrl+Shift+S")
        self.a_add = act("Add songs", self.add_songs_dialog, "Ctrl+I", "Add songs to the mix", "＋")
        self.a_add_playlist = act("Add playlist", self.add_playlist_dialog, None, "Add a playlist (.m3u, .m3u8, .pls, .xspf): its songs are mixed in the playlist's order", "☰")
        self.a_add_folder = act("Add folder", self.add_folder_dialog, "Ctrl+Shift+I", "Add every song in a folder", "▤")
        self.a_locate = act("Find missing songs…", self.locate_songs)
        self.a_gen = act("Generate mix", self.generate, "Ctrl+G", "Let the AI build (or rebuild) the mix", "✦")
        self.a_newmix = act("New mix", self.new_mix, "Ctrl+Shift+N",
                            "Let the AI make a whole new mix from every song you've added: a different order, "
                            "different transitions and effects each time", "⟳")
        self.a_settings = act("Project settings…", self.project_settings, "Ctrl+Shift+G",
                              "The same options as when you add a folder: style, blends, tempo, keys, effects…")
        self.a_refresh = act("Refresh AI suggestions", self.refresh_ai, None, "Re-pick everything you haven't changed by hand")
        self.a_beats = act("Beat mapper…", self.beat_mapper, "Ctrl+B",
                           "Give the selected song an exact tempo and beat grid by lining up four markers with its beats")
        self.a_avoid = act("Never use…", self.open_avoid, None,
                           "Transitions and effects the app should never use when it makes a mix")
        self.a_deep = act("Deep analysis (All-In-One)…", self.open_deep, None,
                          "Compare the app's analysis of each song with All-In-One's (tempo, downbeats, song parts) "
                          "and choose which the mix uses")
        self.a_stems = act("Split songs into stems…", lambda: self.split_stems(), None,
                           "Optional add-on: split every song in the mix into drums, bass, vocals and other, "
                           "for the stem transitions")
        self.a_play = act("Play", self.toggle_play, "Space", None, "▶")
        self.a_stop = act("Stop", self.stop, None, None, "■")
        self.a_audio = act("Export audio", self.export_audio, "Ctrl+E", "Save the mix as WAV, MP3 or FLAC", "♪")
        self.a_both = act("Export mix + video", self.export_both_files, "Ctrl+Alt+E",
                          "Save the audio and the video in one go (the mix is only rendered once)", "⧉")
        self.a_video = act("Export video", self.export_video, "Ctrl+Shift+E", "Save the mix as a video file, or make a DVD or Blu-ray of it", "▣")
        self.a_tape = act("Make a real mixtape", self.make_tape, "Ctrl+Shift+T",
                          "Split the mix over the sides of 60 or 90-minute cassettes, with a J-card and labels to print", "cassette")
        self.a_tape.setIconText("Real tape")
        self.a_cue = act("Save cue sheet…", self.export_cue)
        self.a_undo = act("Undo", self.state.undo, "Ctrl+Z")
        self.a_redo = act("Redo", self.state.redo, "Ctrl+Shift+Z")
        self.a_del = act("Remove selected song", self.remove_selected, "Delete")
        self.a_vpreview = act("Preview video", self.open_video_preview, "Ctrl+Shift+P",
                              "Watch the visuals in real time, in sync with the timeline", "◐")
        self.a_studio = act("Visualization Studio", self.open_studio, "Ctrl+Shift+V", "Make a video for a mixtape you already have", "◉")
        self.a_mashup = act("Mashup Studio", self.open_mashup_studio, "Ctrl+Shift+M",
                            "Split two songs into stems and mash them up - by hand or by the AI", "♫")
        self.a_overlay = act("Show cover art, artist and title on videos", self.toggle_overlay)
        self.a_overlay.setCheckable(True)
        self.a_overlay.setChecked(prefs.overlay_enabled())
        self.a_overlay.setToolTip("On by default. Turn off to leave the card out of every video (mix videos and the studio).")
        self.a_lock = act("Lock song (keep it as it is in a new mix)", self.toggle_lock, "Ctrl+L",
                          "A locked song stays where it is, with its length, tempo, key, effects and the blends either "
                          "side, when you make a new mix or change the mix settings")
        self.a_info = act("Edit song info…", self.edit_song_info, "Ctrl+Shift+E", "Change the selected song's cover art, artist and title")
        self.a_quit = act("Quit", self.close, "Ctrl+Q")
        self.a_about = act("About Lazy Mixtape Maker…", self.about)
        self.a_copy_songs = act("Copy songs into the project folder",
                                lambda on: prefs.set("copy_songs", bool(on)))
        self.a_copy_songs.setCheckable(True)
        self.a_copy_songs.setChecked(prefs.copy_songs())
        self.a_copy_songs.setToolTip("On by default: saving a mix copies its songs into the project's songs folder, "
                                     "so the project has everything it needs.")
        self.a_auto_input = act("Play the mouse and keys for visuals that need them",
                                lambda on: prefs.set("auto_input", bool(on)))
        self.a_auto_input.setCheckable(True)
        self.a_auto_input.setChecked(bool(prefs.get("auto_input")))
        self.a_auto_input.setToolTip("On by default: a visual made to be steered with the mouse or keyboard (a game, a "
                                     "camera you drag) gets them moved for it, in time with the music. Off: they "
                                     "stay still, as on Shadertoy before you touch anything.")
        self.a_six = act("Split into 6 stems (guitar and piano apart)", lambda on: prefs.set("six_stems", bool(on)))
        self.a_six.setCheckable(True)
        self.a_six.setChecked(bool(prefs.get("six_stems")))
        self.a_six.setToolTip("Off: songs split into 4 stems (drums, bass, vocals, everything else). On: 6, with the "
                              "guitar and the piano on stems of their own, for the guitar swap. Songs already split into 4 "
                              "are kept as they are: Split into stems asks before doing them again in 6.")
        self.a_clear_old = act("Clear the old stem cache…", self.clear_old_stems)
        self.a_clear_old.setToolTip("Delete the stems earlier versions kept in one shared folder.")
        self.a_update = act("Check for updates…", lambda: self.check_updates(True))
        self.a_auto_update = act("Check for updates automatically", lambda on: updater.set_enabled(bool(on)))
        self.a_auto_update.setCheckable(True)
        self.a_auto_update.setChecked(updater.enabled())
        self.a_file_icons = act("App icons on its files and project folders", self._set_file_icons)
        self.a_file_icons.setCheckable(True)
        self.a_file_icons.setChecked(filetypes.enabled())
        self.a_file_icons.setToolTip("Mixes, mashups and the app's other files show its icons and open with it, and project folders get a "
                                     "folder icon. (Folders that have it already keep it.)")
        m = self.menuBar()
        f = m.addMenu("&File")
        for a in (self.a_new, self.a_open, self.a_save, self.a_save_as, None, self.a_add, self.a_add_folder, self.a_add_playlist, self.a_locate,
                  None, self.a_audio, self.a_tape, self.a_video, self.a_both, self.a_cue, None, self.a_quit):
            f.addAction(a) if a else f.addSeparator()
        e = m.addMenu("&Edit")
        for a in (self.a_undo, self.a_redo, None, self.a_info, self.a_lock, self.a_del):
            e.addAction(a) if a else e.addSeparator()
        mx = m.addMenu("&Mix")
        for a in (self.a_gen, self.a_newmix, self.a_settings, self.a_avoid, self.a_refresh, self.a_beats, self.a_stems,
                  self.a_deep, None,
                  self.a_play, self.a_stop):
            mx.addAction(a) if a else mx.addSeparator()
        tm = m.addMenu("&Tools")
        tm.addAction(self.a_vpreview)
        tm.addAction(self.a_studio)
        tm.addAction(self.a_mashup)
        sm = m.addMenu("&Settings")
        sm.addAction(self.a_overlay)
        sm.addAction(self.a_copy_songs)
        sm.addAction(self.a_six)
        sm.addAction(self.a_auto_input)
        sm.addAction(self.a_file_icons)
        sm.addSeparator()
        sm.addAction(self.a_clear_old)
        hm = m.addMenu("&Help")
        for a in (self.a_update, self.a_auto_update, None, self.a_about):
            hm.addAction(a) if a else hm.addSeparator()
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        tb.setIconSize(QSize(34, 34))
        self.addToolBar(tb)
        for a in (self.a_add, self.a_add_folder, self.a_add_playlist, None, self.a_gen, self.a_newmix, None, self.a_play, self.a_stop, None,
                  self.a_audio, self.a_tape, self.a_video, self.a_both, None, self.a_vpreview, self.a_studio, self.a_mashup):
            tb.addAction(a) if a else tb.addSeparator()

    # ------------------------------------------------------------------- playback
    def _init_player(self):
        self._player = AudioPlayer()
        self._tick = QTimer(self)
        self._tick.setInterval(33)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()
        self._was_playing = False

    def _playing(self) -> bool:
        return bool(self._player and self._player.playing)

    def _on_tick(self):
        p = self._player
        playing = p.playing
        src = p._src
        if src is not None and self._pv:
            if src.error:
                err, src.error = src.error, ""
                p.pause()
                self._update_actions()
                QMessageBox.warning(self, APP, f"Couldn't play the mix:\n{err}")
                return
            if src.notes and not self._pv.get("noted"):
                self._pv["noted"] = True
                notes = src.notes
                self.statusBar().showMessage(notes[0] if len(notes) == 1 else
                                             f"{len(notes)} things need songs split into stems first (Mix > Split "
                                             "songs into stems): until then they play as normal.", 12000)
        if self._pv and (playing or p.ended):
            t = self._pv_offset() + p.position()
            self.timeline.set_playhead(t)
            self.time_label.setText(fmt_time(t) + ("  (rendering…)" if p.waiting else ""))
            if playing:
                self.scroll.ensureVisible(int(t * self.timeline.pps + 20), 10, 120, 0)
        if p.ended:
            p.ended = False
            if self._pv:
                t = self._pv_offset() if self._pv["scope"] != "mix" else 0.0   # back to where it starts
                if self._player.loaded:
                    self._player.seek(t - self._pv_offset())
                self.timeline.set_playhead(t)
                self.time_label.setText(fmt_time(t))
        if playing != self._was_playing:
            self._was_playing = playing
            self._update_actions()

    def _seek(self, t: float):
        self.timeline.set_playhead(t)
        self.time_label.setText(fmt_time(t))
        if not (self._player.loaded and self._pv):
            return
        pv = self._pv
        if pv["t0"] <= t <= pv["t1"] and self._pv_valid(pv["scope"]):
            self._player.seek(t - pv["t0"])
        elif pv["scope"] != "mix" or not self._pv_valid("mix"):   # elsewhere, or the mix changed: start afresh
            was = self._playing()
            self._player.pause()
            self._pv = None
            self._update_actions()
            if was:
                self.toggle_play()

    def _pv_offset(self) -> float:
        return self._pv["t0"] if self._pv else 0.0

    def _pv_valid(self, scope: str) -> bool:
        pv = self._pv
        return bool(pv and pv["scope"] == scope and pv["rev"] == self.state.audio_rev and self._player.loaded)

    def _scope_changed(self, _):
        self.settings.setValue("preview_scope", self.scope.currentData())
        if self._pv and self._pv["scope"] != self.scope.currentData():
            was = self._playing()
            self._player.pause()
            self._pv = None
            self._update_actions()
            if was:
                self.toggle_play()

    def _name_stems(self):
        """Stems folders are named after their songs ("Title - key - tempo"): tell the stems store the songs."""
        from .. import stems
        try:
            stems.describe(self.state.lib)
        except Exception:  # noqa: BLE001 - only naming; never in the way
            pass

    def open_avoid(self):
        from .avoid_dialog import AvoidDialog
        AvoidDialog(self).exec()

    def live_snapshot(self):
        """The mix as it sounds now, for live playback (made again only after a change you'd hear)."""
        from ..live import Snapshot
        st = self.state
        if self._snap is None or self._snap[0] != st.audio_rev:
            self._snap = (st.audio_rev, Snapshot(st.plan, st.lib, st.paths))
        return self._snap[1]

    def _play_live(self, scope: str, lo: float, hi: float, start: float):
        from ..live import LiveSource
        snap = self.live_snapshot()
        src = LiveSource(snap, self.live_cache, start, hi, lo=lo)
        self._pv = {"scope": scope, "t0": lo, "t1": hi, "rev": self.state.audio_rev}
        try:
            ok = self._player.load_live(src) and self._player.play()
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP, f"Couldn't play the mix:\n{e}")
            return
        if not ok:
            QMessageBox.information(self, APP, "This computer has no audio output available for playback.\n\n"
                                               f"{self._player.error}\n\nExporting still works.")
        self._update_actions()

    def _ask_split(self, new, four, done_n, mins) -> list:
        """Which songs to split, when some were split into 4 stems and 6 are wanted (they're asked about)."""
        box = QMessageBox(self)
        box.setWindowTitle(APP)
        box.setIcon(QMessageBox.Icon.Question)
        lines = []
        if done_n:
            lines.append(f"{done_n} song{'s are' if done_n != 1 else ' is'} already split (found in the stems folder) "
                         "and will be used as they are.")
        if new:
            lines.append(f"{len(new)} song{'s' if len(new) != 1 else ''} not split yet{mins(new)}.")
        if four:
            lines.append(f"{len(four)} of the split songs have 4 stems. \"Split into 6 stems\" is on: splitting them "
                         f"again gives them guitar and piano stems for the guitar swap{mins(four)}. They work fine "
                         "as they are for everything else.")
        box.setText("\n\n".join(lines) + "\n\nWithout a graphics card splitting takes roughly as long as the songs "
                    "play, and it only has to be done once per song.")
        b_new = box.addButton(f"Split the {len(new)} new song{'s' if len(new) != 1 else ''}",
                              QMessageBox.ButtonRole.AcceptRole) if new else None
        b_all = box.addButton((f"Split them and redo the {len(four)} in 6 stems" if new else
                               f"Redo the {len(four)} in 6 stems"), QMessageBox.ButtonRole.ActionRole) if four else None
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(b_new or b_all)
        box.exec()
        if b_new is not None and box.clickedButton() is b_new:
            return new
        if b_all is not None and box.clickedButton() is b_all:
            return new + four
        return []

    def split_stems(self, song_ids=None):
        """Split songs into stems with the optional engine (all songs of the mix when none are named)."""
        from .. import stems
        st = self.state
        ids = list(dict.fromkeys(song_ids if song_ids is not None else [t.song_id for t in st.plan.tracks]))
        # songs already split are never split again unasked: the stems folder is checked first. With 6 stems on,
        # songs split into 4 still work for everything but the guitar swap (it uses the melody swap instead), so
        # splitting them again is offered, not done by itself.
        have = {s: stems.cached(s) for s in ids if s in st.paths}
        new = [s for s, got in have.items() if not got]
        four = [s for s, got in have.items() if got and stems.six_stems() and "guitar" not in got]
        if not ids:
            return
        if not new and not four:
            self.statusBar().showMessage("These songs have already been split into stems.", 5000)
            return
        if not stems.available():
            QMessageBox.information(self, APP, stems.INSTALL_HINT)
            return

        def mins(sids):
            secs = sum(float(getattr(st.lib[s], "duration", 0) or 0) for s in sids)
            return f" (about {max(1, round(secs / 60))} min)" if secs else ""
        done_n = len(have) - len(new)
        if not four:                                   # (just new songs: a plain yes / no)
            already = (f"\n\n{done_n} song{'s are' if done_n != 1 else ' is'} already split (found in the stems "
                       "folder) and will be used as they are." if done_n else "")
            if QMessageBox.question(self, APP, f"Split {len(new)} song{'s' if len(new) != 1 else ''} into stems?"
                                    + already + "\n\nWithout a graphics card this takes roughly as long as the "
                                    f"songs play{mins(new)}, and it only has to be done once per song."
                                    ) != QMessageBox.StandardButton.Yes:
                return
            todo = new
        else:
            todo = self._ask_split(new, four, done_n, mins)
            if not todo:
                return
        lib, paths = st.lib, st.paths

        def job(cb, cancel):
            n = 0
            for i, sid in enumerate(todo):
                name = lib[sid].title or Path(paths[sid]).name
                cb(f"Splitting {name} ({i + 1}/{len(todo)})…", i / len(todo))
                try:
                    stems.split(paths[sid], sid, cancel=cancel, force=bool(stems.cached(sid)),
                                progress=lambda f, i=i, name=name: cb(f"Splitting {name} ({i + 1}/{len(todo)})…", (i + f) / len(todo)))
                    stems.lag(sid, paths[sid])
                except stems.StemsError as e:
                    if str(e) == "Cancelled":
                        break
                    raise
                n += 1
            return n

        def done(n):
            st.preview_path = None                 # the mix sounds different now: render it afresh
            st.changed.emit()
            self.statusBar().showMessage(f"{n} of {len(todo)} songs split into stems.", 8000)

        self.run_task("Splitting into stems…", job, done)

    def toggle_play(self):
        """Play: the mix is rendered as it plays, a few seconds ahead, so it starts in about a second."""
        if not self.state.plan.tracks:
            return
        if self._playing():
            self._player.pause()
            self._update_actions()
            return
        if self._missing_check():
            return
        scope = self.scope.currentData() or "mix"
        at = self.timeline.playhead
        if len(self.state.plan.tracks) < 2:
            scope = "mix"
        if self._pv_valid(scope) and self._pv["t0"] <= at <= self._pv["t1"]:
            self._player.seek(at - self._pv["t0"])           # what's loaded already covers the playhead
            self._player.play()
            self._update_actions()
            return
        if scope == "mix":
            self._play_live("mix", 0.0, self.live_snapshot().total, at)
            return
        t0, t1 = preview_window(self.state.plan, scope, at)
        self.timeline.set_playhead(t0)
        self.time_label.setText(fmt_time(t0))
        self._play_live(scope, t0, t1, t0)

    def stop(self):
        self._player.pause()
        t = self._pv["t0"] if self._pv and self._pv["scope"] != "mix" else 0.0
        if self._player.loaded:
            self._player.seek(t - self._pv_offset())
        self.timeline.set_playhead(t)
        self.time_label.setText(fmt_time(t))

    # ------------------------------------------------------------------ tasks
    def run_task(self, title, fn, on_done, tape=None, name=""):
        def on_fail(msg):
            if "Cannot find these songs" in msg:
                self._missing_check(force=True)
                return True
            return False
        TaskMixin.run_task(self, title, fn, on_done, on_fail, tape, name)

    # --------------------------------------------------------------- songs
    def add_songs_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add songs", str(self.settings.value("last_dir", "")), AUDIO_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self.add_files(files)

    def add_folder_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "Add a folder of songs", str(self.settings.value("last_dir", "")))
        if d:
            self.settings.setValue("last_dir", d)
            self.add_files([d], ask_options=True)

    def add_playlist_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Add a playlist", str(self.settings.value("last_dir", "")), PLAYLIST_FILTER)
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self.add_files(files)

    def add_files(self, paths, ask_options: bool = False):
        files, playlist, missing = expand_inputs(paths)
        if not files:
            self.statusBar().showMessage("No mp3, wav, flac or m4a files found.", 5000)
            if missing:
                QMessageBox.warning(self, APP, "The playlist's songs weren't found on this computer:\n\n" +
                                    "\n".join(missing[:15]))
            return
        if missing:
            QMessageBox.warning(self, APP, f"{len(missing)} song(s) in the playlist weren't found and are skipped:\n\n" +
                                "\n".join(missing[:15]))
        chosen = None
        if (ask_options or playlist) and not self.state.plan.tracks:   # a folder or playlist starts the mix: ask how first
            dlg = GenerateDialog(self.state.plan.settings, False, self, playlist=playlist)
            if not dlg.exec():
                return
            chosen = dlg.result_settings()

        def done(res):
            lib, found, errors = res
            self.state.add_songs(lib, found, chosen)
            if self.state.plan.tracks and self.state.sel < 0:
                self.state.select(0)
            if errors:
                QMessageBox.warning(self, APP, "These files couldn't be analysed and were skipped:\n\n" +
                                    "\n".join(f"{Path(k).name}: {v}" for k, v in errors.items()))

        self.run_task(f"Analysing {len(files)} song{'s' if len(files) != 1 else ''}…",
                      lambda cb, cancel: analyze_library(files, progress=cb), done)

    def toggle_lock(self):
        st = self.state
        i = st.sel
        if i < 0 or i >= len(st.plan.tracks):
            self.statusBar().showMessage("Select a song to lock first.", 5000)
            return
        on = not st.plan.tracks[i].locked
        st.edit(lambda p, lib: planmod.set_locked(p, lib, i, on))
        self.statusBar().showMessage(("Locked: it stays as it is when the mix is made again." if on else
                                      "Unlocked: a new mix can change it again."), 6000)

    def edit_song_info(self, index=None):
        """Cover art, artist and title of a song. It starts with what the song has now; Reset goes back to the file's tags."""
        i = self.state.sel if not isinstance(index, int) else index
        if not 0 <= i < len(self.state.plan.tracks):
            return
        st = self.state
        sid = st.plan.tracks[i].song_id
        an = st.lib[sid]
        path = st.paths.get(sid)
        tags = songinfo.file_info(path) if path and Path(path).exists() else {"artist": an.artist, "title": an.title}
        fc = songinfo.file_cover(path, self.tmp / f"filecover_{sid[:12]}.jpg") if path and Path(path).exists() else None
        cur = songinfo.current_cover(st.session.extra, sid, path, self.tmp)
        dlg = SongInfoDialog(an.artist, an.title, cur, tags["artist"], tags["title"], fc, self,
                             f"Song {i + 1}: {Path(path).name if path else an.title}",
                             str(self.settings.value("last_dir", "")), duration=an.duration, tmp=self.tmp)
        if dlg.exec():
            v = dlg.values()
            st.edit_info(sid, v["artist"], v["title"], v["cover"])

    def project_settings(self):
        """The Generate-mix options on their own: change them without starting the mix over (unless you tick the box)."""
        st = self.state
        dlg = GenerateDialog(st.plan.settings, False, self, playlist=False, project=True)
        if dlg.exec():
            st.apply_settings(dlg.result_settings(), dlg.rebuild.isChecked())
            if dlg.rebuild.isChecked():
                self.statusBar().showMessage("Mix rebuilt with the new settings", 4000)
            else:
                self.statusBar().showMessage("Settings applied; your edits and song order were kept", 4000)

    def remove_selected(self):
        i = self.state.sel
        if i < 0:
            return
        self.state.edit(lambda p, lib: planmod.remove_track(p, lib, i))
        self.state.select(min(i, len(self.state.plan.tracks) - 1))

    def _reorder(self, src, dst):
        if src < 0 or dst < 0 or src == dst:
            return
        self.state.edit(lambda p, lib: planmod.move_track(p, lib, src, dst))
        self.state.select(dst)

    def _nudge(self, d):
        i = self.state.sel
        j = i + d
        if i < 0 or not 0 <= j < len(self.state.plan.tracks):
            return
        self.state.edit(lambda p, lib: planmod.move_track(p, lib, i, j))
        self.state.select(j)

    def _missing_check(self, force=False) -> bool:
        """True if songs are missing (after offering to look for them)."""
        miss = self.state.session.missing()
        if not miss and not force:
            return False
        d = QFileDialog.getExistingDirectory(
            self, f"{len(miss) or 'Some'} song(s) can't be found - choose the folder that has them",
            str(self.settings.value("last_dir", "")))
        if d:
            self.settings.setValue("last_dir", d)
            self.state.relink(d)
        return bool(self.state.session.missing())

    def locate_songs(self):
        if not self.state.session.missing():
            QMessageBox.information(self, APP, "All songs in this mix were found.")
            return
        if not self._missing_check(force=True):
            QMessageBox.information(self, APP, "Found them all.")
        else:
            names = ", ".join(a.title for a in self.state.session.missing())
            QMessageBox.warning(self, APP, "Still missing: " + names)

    # ---------------------------------------------------------------- the mix
    def _has_hand_edits(self) -> bool:
        """Changes by hand that a new mix would replace (locked songs and their blends keep theirs)."""
        p = self.state.plan
        locked = {t.uid for t in p.tracks if t.locked}
        return any((not t.auto_bounds) or any(not e.auto for e in t.effects) for t in p.tracks if not t.locked) or \
            any(not tr.auto for tr in p.transitions if tr.from_uid not in locked and tr.to_uid not in locked)

    def generate(self):
        if not self.state.plan.tracks:
            QMessageBox.information(self, APP, "Add some songs first (Add songs… or drag them onto the window).")
            return
        dlg = GenerateDialog(self.state.plan.settings, self._has_hand_edits(), self)
        if dlg.exec():
            self.state.generate(dlg.result_settings())
            self.state.select(0)

    def open_deep(self):
        from .deep_dialog import DeepDialog
        if not self.state.plan.tracks:
            QMessageBox.information(self, APP, "Add some songs first (Add songs… or drag them onto the window).")
            return
        dlg = DeepDialog(self)
        dlg.exec()
        try:
            self.state.changed.disconnect(dlg.refresh)
        except (RuntimeError, TypeError):
            pass

    def new_mix(self):
        st = self.state
        ids = st.all_song_ids()
        if len(ids) < 2:
            QMessageBox.information(self, APP, "Add some songs first (Add songs… or drag them onto the window).")
            return
        if st.plan.tracks and (self._has_hand_edits() or len(ids) != len(st.plan.tracks)):
            extra = len(ids) - len(st.plan.tracks)
            msg = "Make a whole new mix from all your songs?"
            if extra > 0:
                msg += f"\n\nThe {extra} song{'s' if extra != 1 else ''} you took out of the mix will be back in it."
            if self._has_hand_edits():
                msg += "\n\nYour changes by hand will be replaced (Undo brings the old mix back)."
            n_locked = sum(t.locked for t in st.plan.tracks)
            if n_locked:
                msg += f"\n\nThe {n_locked} locked song{'s stay' if n_locked != 1 else ' stays'} just as {'they are' if n_locked != 1 else 'it is'}."
            if QMessageBox.question(self, APP, msg) != QMessageBox.StandardButton.Yes:
                return
        st.new_mix()
        st.select(0)
        self.statusBar().showMessage(f"A new mix of {len(st.plan.tracks)} songs. Press New mix again for another.", 8000)

    def refresh_ai(self):
        self.state.edit(lambda p, lib: planmod.recompute(p, lib))

    # --------------------------------------------------------------- exporting
    def _ask_save(self, title, filters, default_name):
        from .. import project
        here = project.default_dir(project.EXPORTS)          # a saved project renders into its exports folder
        d = str(here) if here else str(self.settings.value("last_export_dir", ""))
        path, chosen = QFileDialog.getSaveFileName(self, title, str(Path(d) / default_name), filters)
        if not path:
            return None
        if here is None:
            self.settings.setValue("last_export_dir", str(Path(path).parent))
        return Path(path), chosen

    def _ask_audio(self, title):
        """The format, then the file, of an audio export. -> (file, quality) or None."""
        from .. import project
        from .format_dialog import ask_audio_file
        here = project.default_dir(project.EXPORTS)          # a saved project renders into its exports folder
        r = ask_audio_file(self, title, here or str(self.settings.value("last_export_dir", "")), self._mix_name(), self._mix_seconds())
        if r and here is None:
            self.settings.setValue("last_export_dir", str(r[0].parent))
        return r

    def _mix_name(self) -> str:
        return (self.state.file.stem if self.state.file else self.state.session.name).replace("/", "-")

    def export_audio(self):
        if not self.state.plan.tracks or self._missing_check():
            return
        r = self._ask_audio("Export the mix")
        if not r:
            return
        path, quality = r
        session = self.state.session
        session.name = self._mix_name()

        def done(res):
            msg = f"Saved {res['audio']}\nLength {fmt_time(res['seconds'])}"
            if "cue" in res:
                msg += f"\n\nCue sheet: {res['cue']}\nTrack list: {res['tracklist']}"
            QMessageBox.information(self, APP, msg)

        self.run_task("Exporting audio…", lambda cb, cancel: export_session(session, path, cb, quality=quality), done,
                      tape=CASSETTE, name=session.name)

    def make_tape(self):
        """The mix on real cassettes: the audio of each side, and what to print."""
        from .. import project, tape
        from .tape_dialog import TapeDialog
        st = self.state
        if not st.plan.tracks or self._missing_check():
            return
        here = project.default_dir(project.EXPORTS)
        d = TapeDialog(st.plan, st.lib, self._mix_name(), here or str(self.settings.value("last_export_dir", "")), self)
        if not d.exec():
            return
        if here is None:
            self.settings.setValue("last_export_dir", str(d.folder))
        t, folder, ext, quality, paths = d.tapes, d.folder, d.ext, d.quality, dict(st.paths)
        lib = dict(st.lib)

        def done(res):
            box = QMessageBox(QMessageBox.Icon.Information, APP, f"Your mixtape is ready:\n{res['folder']}", QMessageBox.StandardButton.Close, self)
            box.setInformativeText(("Record each side's file onto its side of the tape. " if res["audio"] else "") + "Print the card and the labels at 100%"
                                   " (actual size). Cut at the black marks, fold at the dashed ones.")
            b = box.addButton("Open the folder", QMessageBox.ButtonRole.AcceptRole)
            box.exec()
            if box.clickedButton() is b:
                QDesktopServices.openUrl(QUrl.fromLocalFile(res["folder"]))
        self.run_task("Making the mixtape…", lambda cb, cancel: tape.save(t, lib, paths, folder, ext, quality, cb), done, tape=CASSETTE, name=t.name)

    def export_cue(self):
        if not self.state.plan.tracks:
            return
        r = self._ask_save("Save cue sheet", "Cue sheet (*.cue)", self._mix_name() + ".cue")
        if not r:
            return
        path = r[0].with_suffix(".cue")
        audio_name = path.with_suffix(".wav").name
        cuemod.write_cue(path, self.state.plan, self.state.lib, audio_name, title=self._mix_name())
        cuemod.write_tracklist_txt(path.with_suffix(".tracklist.txt"), self.state.plan, self.state.lib)
        self.statusBar().showMessage(f"Saved {path}  (it points at “{audio_name}” - rename the audio to match)", 8000)

    def _can_draw(self) -> bool:
        try:
            make_context().release()
            return True
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP, "Video export needs OpenGL 3.3, which isn't available here.\n\n" + str(e))
            return False

    def export_video(self):
        """Ask what to make of the mix (a video file, a DVD or a Blu-ray), and make it."""
        from .disc_window import VideoKindDialog
        if not self.state.plan.tracks or self._missing_check() or not self._can_draw():
            return
        d = VideoKindDialog(self)
        if d.exec() and d.kind:
            self.export_mp4() if d.kind == "mp4" else self.export_disc(d.kind)

    def export_mp4(self):
        r = self._ask_save("Export the video", "MP4 video (*.mp4)", self._mix_name() + ".mp4")
        if not r:
            return
        path = r[0].with_suffix(".mp4")
        st = self.state

        def go(rates):
            def job(cb, cancel):
                return render_video(st.plan, st.lib, st.paths, path, st.video, st.shaders, progress=cb, cancel=cancel,
                                    extra=st.session.extra, rates=rates)

            def done(res):
                msg = f"Saved {saved_files(res)}\nLength {fmt_time(res['seconds'])}"
                if res["warnings"]:
                    msg += "\n\nNote:\n" + "\n".join(res["warnings"])
                QMessageBox.information(self, APP, msg)
            self.run_task("Rendering video…", job, done, tape=VHS, name=self._mix_name())
        self._size_first(path, go)

    def _size_first(self, path, go):
        """Work out how big the mix's video will be; if that's more than one file may hold, say so. Then go(rates)."""
        st = self.state
        size_first(self, path, self._mix_seconds(), st.video, lambda cb, cancel: estimate_video(
            st.plan, st.lib, st.paths, st.video, st.shaders, progress=cb, cancel=cancel, extra=st.session.extra), go)

    def _mix_seconds(self) -> float:
        slots = self.state.slots()
        return slots[-1].end / SR if slots else 0.0

    def export_disc(self, kind: str):
        """Make a DVD or Blu-ray image: its menu and where it goes are chosen first."""
        from ..disc import author
        from .disc_window import DiscDialog
        d = DiscDialog(self, kind)
        ok = d.exec()
        if not ok or d.out is None:
            return
        d.keep()
        out, settings, st = d.out, author.DiscSettings.from_dict(d.s.to_dict()), self.state
        name = out.stem

        def job(cb, cancel):
            return author.make_disc(settings, st.plan, st.lib, st.paths, out, name, st.video, st.shaders, progress=cb, cancel=cancel,
                                    extra=st.session.extra)

        def done(res):
            what = author.KINDS[kind]
            msg = (f"Your {what} is ready:\n{res['image']}\n\n{res['bytes'] / author.GB:.2f} GB, {fmt_time(res['seconds'])}, "
                   f"{res['chapters']} chapter{'s' if res['chapters'] != 1 else ''}\n\n"
                   f"To put it on a disc, use “Burn disc image” (or “Write image”) in your burning program, not a data disc. "
                   "To try it first, open the .iso in a player such as VLC.")
            if res["warnings"]:
                msg += "\n\nNote:\n" + "\n".join(res["warnings"])
            box = QMessageBox(QMessageBox.Icon.Information, APP, msg, QMessageBox.StandardButton.Ok, self)
            b = box.addButton("Show in folder", QMessageBox.ButtonRole.ActionRole)
            box.exec()
            if box.clickedButton() is b:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(out.parent)))
        self.run_task(f"Making the {author.KINDS[kind]}…", job, done, tape=VHS, name=name)

    def open_video_preview(self):
        from .video_preview import VideoPreviewWindow
        w = getattr(self, "_vpreview", None)
        if w is None:
            w = self._vpreview = VideoPreviewWindow(self)
        w.show(); w.raise_(); w.activateWindow()

    def export_both_files(self):
        if not self.state.plan.tracks or self._missing_check() or not self._can_draw():
            return
        r = self._ask_audio("Export the mix and the video")
        if not r:
            return
        apath, quality = r                                   # (the video goes beside it, with the same name)
        vpath = apath.with_suffix(".mp4")
        st = self.state
        st.session.name = self._mix_name()

        def go(rates):
            def job(cb, cancel):
                return export_both(st.session, apath, vpath, st.video, st.shaders, progress=cb, cancel=cancel, rates=rates, quality=quality)

            def done(res):
                msg = (f"Saved {res['audio']}\nSaved {saved_files(res)}\nLength {fmt_time(res['seconds'])}")
                if "cue" in res:
                    msg += f"\n\nCue sheet: {res['cue']}\nTrack list: {res['tracklist']}"
                if res["warnings"]:
                    msg += "\n\nNote:\n" + "\n".join(res["warnings"])
                QMessageBox.information(self, APP, msg)
            self.run_task("Rendering the mix and the video…", job, done, tape=BOTH, name=st.session.name)
        self._size_first(vpath, go)

    def _use_for_all(self, sid):
        self.state.edit_video(lambda v: (setattr(v, "single_shader", sid), setattr(v, "mode", "single")))
        self.statusBar().showMessage("The whole video will use this visual.", 4000)

    def open_studio(self, path=None):
        from .studio_window import StudioWindow
        w = getattr(self, "_studio", None)
        if w is None or not w.isVisible():
            w = self._studio = StudioWindow(self.state.shaders, self.thumbs)
            w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            w.show()
        w.raise_(); w.activateWindow()
        if path:
            w.open_audio(path)

    def open_mashup_studio(self):
        from .mashup_studio import MashupStudio
        w = getattr(self, "_mashup", None)
        if w is None or not w.isVisible():
            st = self.state
            ids = [t.song_id for t in st.plan.tracks]
            i = st.sel if 0 <= st.sel < len(ids) else 0
            pick = ids[i:i + 2] if len(ids) > i + 1 else ids[:2]
            w = self._mashup = MashupStudio(st.lib, st.paths, main=self, songs=pick)
            w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
            w.show()
        w.raise_(); w.activateWindow()

    def toggle_overlay(self, on: bool):
        prefs.set("show_overlay", bool(on))
        self.statusBar().showMessage("Cover art, artist and title " + ("will appear on videos." if on else "are switched off for every video."), 5000)

    def add_visual(self):
        dlg = AddVisualDialog(self.state.shaders, self)
        if dlg.exec() and dlg.added:
            self.state.library_changed.emit()
            self.bottom.setCurrentWidget(self.visuals)
            if dlg.added.warnings:
                QMessageBox.information(self, APP, "Added, with a note:\n\n" + "\n".join(dlg.added.warnings))

    def _edit_transition(self, after: int):
        """A transition badge was clicked: show that blend in the inspector."""
        self.state.select(after)
        self.inspector.setCurrentWidget(self.inspector.trans_tab)

    def beat_mapper(self):
        """Open the beat mapper on the selected song."""
        t = self.state.selected_track()
        if t is None:
            QMessageBox.information(self, APP, "Select a song first (in the list or on the timeline).")
            return
        from .beat_mapper import BeatMapperDialog
        try:
            dlg = BeatMapperDialog(self.state, t.song_id, self)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP, f"Couldn't open the song for beat mapping:\n{e}")
            return
        dlg.exec()

    def add_milk(self):
        from .milk_browser import MilkBrowser
        dlg = MilkBrowser(self.state.shaders, self)
        dlg.exec()
        if dlg.added:
            self.state.library_changed.emit()
            self.bottom.setCurrentWidget(self.visuals)

    # ----------------------------------------------------------------- sessions
    def _maybe_save(self) -> bool:
        if not self.state.has_unsaved_stems() and (not self.state.dirty or not self.state.plan.tracks):
            return True
        msg = "Save changes to this mix first?"
        if self.state.has_unsaved_stems():
            msg += "\n\nIts stems are only kept if you save it (they go into its project folder)."
        b = QMessageBox.question(self, APP, msg,
                                 QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard |
                                 QMessageBox.StandardButton.Cancel)
        if b == QMessageBox.StandardButton.Cancel:
            return False
        if b == QMessageBox.StandardButton.Save:
            return self.save_session()
        return True

    def new_session(self):
        if self._maybe_save():
            self.stop()
            self.state.new()

    def open_session(self):
        if not self._maybe_save():
            return
        p, _ = QFileDialog.getOpenFileName(self, "Open a session", str(self.settings.value("last_session_dir", "")),
                                           SESSION_FILTER)
        if p:
            self.load_session(p)

    def load_session(self, path):
        try:
            self.stop()
            self.state.open(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP, f"Couldn't open that session:\n{e}")
            return
        from .. import project
        here = Path(path).parent
        self.settings.setValue("last_session_dir", str(here.parent if project.current() == here else here))
        self._dress_project()
        if self.state.session.missing():
            QMessageBox.information(self, APP, "Some of this session's songs weren't found next to the file. "
                                               "Choose the folder that has your copy of them.")
            self._missing_check(force=True)
        if self.state.plan.tracks:
            self.state.select(0)
            QTimer.singleShot(0, lambda: self.timeline.fit_to(self.scroll.viewport().width()))

    def save_session(self, save_as: bool = False) -> bool:
        path = self.state.file
        if save_as is True or path is None:
            d = str(self.settings.value("last_session_dir", ""))
            p, _ = QFileDialog.getSaveFileName(self, "Save session", str(Path(d) / (self._mix_name() + ".lmm")), SESSION_FILTER)
            if not p:
                return False
            path = Path(p).with_suffix(".lmm")
            self.settings.setValue("last_session_dir", str(path.parent))
        from .. import prefs, project
        songs = None
        if prefs.copy_songs():                               # copies of the songs go into the project's songs folder
            _lmm, folder = project.folder_for(path)
            if project.songs_to_copy(self.state.session.paths, folder):
                songs = self._copy_songs(folder)
                if songs is None:
                    return False                             # cancelled: nothing else changed
        try:
            self.setCursor(Qt.CursorShape.WaitCursor)        # (moving stems into the project folder can take a moment)
            path = self.state.save(path, songs=songs)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP, f"Couldn't save:\n{e}")
            return False
        finally:
            self.unsetCursor()
        self.settings.setValue("last_session_dir", str(path.parent.parent))
        self.statusBar().showMessage(f"Saved in the project folder {path.parent}", 6000)
        self._dress_project()
        return True

    def _copy_songs(self, folder) -> dict | None:
        """Copy the mix's songs into the project folder with a progress bar. None if cancelled or it failed."""
        import threading
        import time as _time
        from PySide6.QtWidgets import QApplication, QProgressDialog
        from .. import project
        dlg = QProgressDialog("Copying the songs into the project folder…", "Cancel", 0, 1000, self)
        dlg.setWindowTitle(APP)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setMinimumDuration(300)
        state = {"f": 0.0, "name": "", "out": None, "err": None}
        stop = threading.Event()

        def run():
            try:
                state["out"] = project.collect_songs(dict(self.state.session.paths), folder,
                                                     progress=lambda f, n: state.update(f=f, name=n),
                                                     cancel=stop.is_set)
            except project.Cancelled:
                pass
            except Exception as e:  # noqa: BLE001
                state["err"] = e
        t = threading.Thread(target=run, daemon=True)
        t.start()
        while t.is_alive():
            if dlg.wasCanceled():
                stop.set()
            dlg.setValue(int(state["f"] * 1000))
            if state["name"]:
                dlg.setLabelText(f"Copying the songs into the project folder…\n{state['name']}")
            QApplication.processEvents()
            _time.sleep(0.03)
        dlg.close()
        if state["err"] is not None:
            QMessageBox.warning(self, APP, f"Couldn't copy the songs into the project folder:\n{state['err']}")
            return None
        return state["out"]

    def clear_old_stems(self):
        from .. import project
        n = project.legacy_size()
        if n == 0:
            QMessageBox.information(self, APP, "There are no stems left in the old shared folder.")
            return
        msg = (f"Earlier versions kept every song's stems in one shared folder. It's using {n / 1e9:.1f} GB."
               if n >= 1e8 else f"Earlier versions kept every song's stems in one shared folder. It's using {n / 1e6:.0f} MB.")
        msg += ("\n\nDelete it? Saved projects keep their own copies of their stems. Older sessions that haven't been "
                "saved since will split their songs again when they need stems.")
        if QMessageBox.question(self, APP, msg) != QMessageBox.StandardButton.Yes:
            return
        freed = project.clear_legacy()
        self.statusBar().showMessage(f"Freed {freed / 1e6:.0f} MB.", 6000)

    # -------------------------------------------------------------- refreshing
    def _on_changed(self):
        st = self.state
        self.list.blockSignals(True)
        slots = st.slots()
        rows = []
        for i, t in enumerate(st.plan.tracks):
            an = st.lib[t.song_id]
            start = slots[i].start / SR
            rows.append(f"{i + 1}.  {an.title}\n      {an.artist + '  ·  ' if an.artist else ''}"
                        f"{an.camelot}  ·  {an.bpm:.0f} BPM  ·  at {fmt_time(start)}"
                        + ("  ·  no vocals" if t.no_vocals else "")
                        + ("  ·  🔒 locked" if t.locked else "")
                        + ("" if t.song_id in st.paths else "   — FILE NOT FOUND"))
        while self.list.count() > len(rows):               # (only what changed: a big mix has hundreds of rows)
            self.list.takeItem(self.list.count() - 1)
        for i, text in enumerate(rows):
            it = self.list.item(i)
            if it is None:
                it = QListWidgetItem(self._row_icon(i), text)
                it.setData(Qt.ItemDataRole.UserRole, i)
                self.list.addItem(it)
                continue
            if it.data(Qt.ItemDataRole.UserRole) != i:     # (dragging moved it: its colour goes by its place)
                it.setIcon(self._row_icon(i))
                it.setData(Qt.ItemDataRole.UserRole, i)
            if it.text() != text:
                it.setText(text)
        if 0 <= st.sel < self.list.count():
            if self.list.currentRow() != st.sel:
                self.list.setCurrentRow(st.sel)
        else:
            self.list.setCurrentRow(-1)
        self.list.blockSignals(False)
        total = slots[-1].end / SR if slots else 0
        bpms = [t.bpm for t in st.plan.tracks if t.bpm]
        tempo = (f"{min(bpms):.0f}–{max(bpms):.0f} BPM" if bpms and max(bpms) - min(bpms) > 1
                 else f"{st.plan.master_bpm:.0f} BPM")
        n = len(st.plan.tracks)
        self.info.setText(f"{n} song{'s' if n != 1 else ''}  ·  mix length {fmt_hms(total)}  ·  {tempo}   ")
        self._update_actions()

    def _row_icon(self, i: int) -> QIcon:
        got = self._row_icons.get(i)
        if got is None:
            pm = QPixmap(12, 12)
            pm.fill(track_color(i, False))
            got = self._row_icons[i] = QIcon(pm)
        return got

    def _on_selection(self):
        self.list.blockSignals(True)
        if 0 <= self.state.sel < self.list.count():
            self.list.setCurrentRow(self.state.sel)
        self.list.blockSignals(False)
        self._update_actions()

    def _update_actions(self):
        st = self.state
        has = bool(st.plan.tracks)
        for a in (self.a_gen, self.a_play, self.a_audio, self.a_tape, self.a_video, self.a_both, self.a_vpreview, self.a_cue, self.a_save_as, self.a_refresh):
            a.setEnabled(has)
        self.a_stop.setEnabled(has)
        self.a_undo.setEnabled(st.can_undo())
        self.a_redo.setEnabled(st.can_redo())
        self.a_del.setEnabled(st.sel >= 0)
        self.b_remove.setEnabled(st.sel >= 0)
        self.b_up.setEnabled(st.sel > 0)
        self.b_down.setEnabled(0 <= st.sel < len(st.plan.tracks) - 1)
        self.a_locate.setEnabled(has)
        pl = self._playing()
        if pl != self._play_shown:                         # (drawing the icon takes longer than all the rest)
            self._play_shown = pl
            self.a_play.setText("Pause" if pl else "Play")
            self.a_play.setIcon(theme.glyph_icon("❚❚" if pl else "▶"))

    def _update_title(self):
        self.setWindowTitle(f"{self.state.title()} — {APP}")

    def about(self):
        icon = Path(__file__).resolve().parent.parent / "assets" / "icon_256.png"
        if getattr(sys, "_MEIPASS", None):
            icon = Path(sys._MEIPASS) / "assets" / "icon_256.png"
        dlg = AboutDialog(self, icon, lambda: self.check_updates(True))
        dlg.exec()
        self.a_auto_update.setChecked(updater.enabled())
    # ------------------------------------------------------------------ events
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        self.open_files(paths)

    def open_files(self, paths):
        """Open files in the way that fits them: the app's own kinds each in their place, anything else as songs."""
        own = {e: [p for p in paths if str(p).lower().endswith(e)] for e in filetypes.EXTS}
        if own[".lmv"]:
            self.open_studio()
            if self._studio._maybe_save():
                self._studio.open_project(own[".lmv"][0])
        elif own[".lmm"]:
            p = Path(own[".lmm"][0])
            here = self.state.file
            if here is not None and here.exists() and p.exists() and here.samefile(p):
                self.statusBar().showMessage("That mix is open already.", 5000)
            elif self._maybe_save():
                self.load_session(str(p))
        elif own[".lmmash"]:
            self.open_mashup_studio()
            self._mashup.open_mashup(own[".lmmash"][0])
        elif own[".lmmshaders"]:
            self.bottom.setCurrentWidget(self.library)
            self.library.restore(own[".lmmshaders"][0])
        else:
            songs = [str(p)[:-len(".lmmanalysis")] if str(p).lower().endswith(".lmmanalysis") else str(p) for p in paths]
            gone = [s for s, p in zip(songs, paths) if s != str(p) and not Path(s).is_file()]
            if gone:
                QMessageBox.information(self, APP, "This file holds what the app worked out about a song (its tempo, beats and key), so "
                                                   f"that it doesn't have to do it again. The song isn't beside it any more:\n\n{Path(gone[0]).name}")
            songs = list(dict.fromkeys(s for s in songs if s not in gone))
            if songs:
                self.add_files(songs, ask_options=any(Path(p).is_dir() for p in songs))

    def open_from_outside(self, paths):
        """Files that were double-clicked while the app is open."""
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show(); self.raise_(); self.activateWindow()
        self.open_files([p for p in paths if Path(p).exists()])

    def _set_file_icons(self, on: bool):
        filetypes.set_enabled(bool(on))
        if on:
            self._dress_project()

    def _dress_project(self):
        """The project folder gets its icon (once; not while the window waits)."""
        from .. import project
        f, mix = project.saved_folder(), self.state.file

        def run():
            if f is not None:
                filetypes.dress_folder(f)
            if mix is not None:
                filetypes.dress_mix(mix)
        threading.Thread(target=run, name="folder icon", daemon=True).start()

    # Some Linux desktops (SteamOS / KDE) leave widgets half-drawn or piled up after a maximize or full-screen
    # change. Laying everything out again once the window has settled puts them back where they belong.
    def _relayout(self):
        c = self.centralWidget()
        if c is not None and c.layout() is not None:
            c.layout().invalidate()
            c.layout().activate()
        for sp in self.findChildren(QSplitter):
            sp.refresh()
        self.updateGeometry()
        self.update()
        self.repaint()

    def _schedule_relayout(self):
        t = getattr(self, "_relayout_timer", None)
        if t is None:
            t = self._relayout_timer = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._relayout)
        t.start(150)

    def changeEvent(self, ev):
        super().changeEvent(ev)
        if ev.type() == QEvent.Type.WindowStateChange:
            self._schedule_relayout()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._schedule_relayout()

    def closeEvent(self, ev):
        if self.task is not None:
            self.task.cancel()
            self.task.wait(5000)
        if not self._maybe_save():
            ev.ignore()
            return
        st_win = getattr(self, "_studio", None)
        if st_win is not None and st_win.isVisible() and not st_win.close():
            ev.ignore()
            return
        self._tick.stop()
        vp = getattr(self, "_vpreview", None)
        if vp is not None:
            vp.close()
            vp._shutdown()
        self.levels.stop()
        self.library.shutdown()
        self.inspector.vis_tab.shutdown()
        self._player.close()
        self.thumbs.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)
        from .. import project
        project.discard_working()          # an unsaved mix's working folder (its stems were offered for saving)
        ev.accept()


def run(argv):
    sys.setswitchinterval(0.002)       # (the window gets its turn sooner while something is being rendered)
    app = QApplication(argv)
    app.setApplicationName(APP)
    app.setOrganizationName(ORG)
    theme.apply_dark(app)
    icon = Path(__file__).resolve().parent.parent / "assets" / "icon.png"
    if getattr(sys, "_MEIPASS", None):
        icon = Path(sys._MEIPASS) / "assets" / "icon.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    files = [a for a in argv[1:] if Path(a).exists()]
    from .open_files import FileInbox, hand_over
    if files and hand_over(files):                 # the app is open already, and took them
        return 0
    w = MainWindow()
    w.show()
    w.inbox = FileInbox(w)
    QTimer.singleShot(3000, lambda: threading.Thread(target=lambda: (filetypes.register(), filetypes.note_version()), name="file types",
                                                     daemon=True).start())
    if sys.platform == "win32":                    # (the installer asks you to close the app while this is there: setup.iss)
        import ctypes
        w.mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "LazyMixtapeMaker.Running")
    QTimer.singleShot(600, lambda: threading.Thread(target=dsp.warm, name="LoadFilters", daemon=True).start())
    if os.environ.get("LMM_SAY_STARTED"):          # (packaging/smoke_app.py waits for this)
        QTimer.singleShot(4000, lambda: Path(os.environ["LMM_SAY_STARTED"]).write_text(w.windowTitle(), encoding="utf-8"))
    if files:
        w.open_files(files)
    return app.exec()
