"""Live video preview: a window that shows the mix's visuals in real time, following the main timeline.

It draws with the very same code as the video exporter (FrameComposer), so what you see here -
the visuals, their blends, the cover/artist/title card - is what the exported video will show.
It is driven by the timeline's playhead: press Play and it plays, drag the timeline and it scrubs."""
from __future__ import annotations


from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import songinfo
from ..plan import SR, timeline as build_timeline
from ..video import AudioTexture, FrameComposer, build_mix_segments
from .panels import fmt_time
from .workers import FrameWorker

TEXTURE_SR = 11025


class _LiveMix:
    """The mix as far as live playback has rendered it, looked at like an array (2, n) for AudioTexture."""

    def __init__(self, snap, cache):
        self.snap, self.cache = snap, cache
        self.shape = (2, int(snap.total * SR))

    def __getitem__(self, idx):
        s = idx[1]
        return self.snap.audio(self.cache, max(0, s.start or 0), min(self.shape[1], s.stop))


class VideoPreviewWindow(QWidget):
    def __init__(self, main):
        super().__init__(None, Qt.WindowType.Window)
        self.main = main
        self.setWindowTitle("Video preview")
        self.resize(720, 470)
        self._comp: FrameComposer | None = None
        self._audio = AudioTexture(None)
        self._audio_path = None                    # the live.Snapshot it hears
        self._last = None
        self._dirty = True
        self._covers: dict[str, str | None] = {}
        self._over: set = set()

        lay = QVBoxLayout(self)
        self.screen = QLabel("Starting…")
        self.screen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen.setMinimumSize(320, 180)
        self.screen.setStyleSheet("background:#0b0b10;border-radius:6px;color:#8b93a1")
        lay.addWidget(self.screen, 1)
        row = QHBoxLayout()
        self.b_play = QPushButton("▶ Play")
        self.b_play.setFixedHeight(34)
        self.b_play.clicked.connect(main.toggle_play)
        self.time = QLabel("0:00")
        self.note = QLabel()
        self.note.setStyleSheet("color:#8b93a1")
        self.note.setWordWrap(True)
        self.overlay = QCheckBox("Cover, artist and title")
        self.overlay.setChecked(bool(main.state.video.show_overlay))
        self.overlay.toggled.connect(lambda on: main.state.edit_video(lambda v: setattr(v, "show_overlay", bool(on))))
        row.addWidget(self.b_play); row.addWidget(self.time); row.addWidget(self.note, 1); row.addWidget(self.overlay)
        lay.addLayout(row)

        self.worker = None
        self._fresh = True                        # the next frame starts the visuals afresh
        self._start_worker()
        main.state.changed.connect(self._invalidate)
        main.state.library_changed.connect(self._invalidate)
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _start_worker(self):
        if self.worker is not None and self.worker.isRunning():
            return
        self.worker = FrameWorker(480, 270, self)
        self.worker.frame.connect(self._frame)
        self.worker.unavailable.connect(lambda m: self.screen.setText("The live preview needs OpenGL 3.3.\n" + m[:240]))
        self.worker.failed.connect(lambda m, _t: self.note.setText("Couldn't draw a frame: " + m[-120:]))
        self.worker.start()

    # -------------------------------------------------------------- state
    def _invalidate(self):
        self._comp = None
        self._dirty = True
        self.overlay.blockSignals(True)
        self.overlay.setChecked(bool(self.main.state.video.show_overlay))
        self.overlay.blockSignals(False)

    def _duration(self) -> float:
        slots = self.main.state.slots()
        return slots[-1].end / SR if slots else 0.0

    def _composer(self) -> FrameComposer | None:
        st = self.main.state
        if not st.plan.tracks:
            return None
        if self._comp is None:
            seconds = self._duration()
            over = songinfo.overrides(st.session.extra, self.main.tmp)
            for k in self._over:                       # a cover that was changed back is looked up afresh
                if k not in over:
                    self._covers.pop(k, None)
            self._over = set(over)
            self._covers.update(over)
            segs, wins = build_mix_segments(st.plan, st.lib, st.paths, st.video, st.shaders, self.main.tmp, seconds,
                                            self._covers)
            self._comp = FrameComposer(segs, wins, seconds, st.video, st.shaders, st.plan.master_bpm)
        return self._comp

    def _sync_audio(self):
        """The music-reactive visuals hear the mix as Play renders it (the pieces rendered so far)."""
        snap = self.main._snap[1] if self.main._snap and self.main._snap[0] == self.main.state.audio_rev else None
        if snap is not self._audio_path:
            self._audio_path = snap
            self._audio = AudioTexture(None if snap is None else _LiveMix(snap, self.main.live_cache), SR)
            self._dirty = True

    # --------------------------------------------------------------- loop
    def _tick(self):
        if not self.isVisible():
            return
        m = self.main
        self._sync_audio()
        playing = m._playing()
        self.b_play.setText("❚❚ Pause" if playing else "▶ Play")
        t = m.timeline.playhead
        self.time.setText(f"{fmt_time(t)} / {fmt_time(self._duration())}")
        reactive = self._audio_path is not None and self._audio.mono is not None
        self.note.setText("" if reactive else "Press Play: the visuals react to your music as it plays.")
        if not (playing or self._dirty or t != self._last):
            return
        comp = self._composer()
        if comp is None:
            self.screen.setText("Add songs to see the visuals")
            return
        self._last, self._dirty = t, False
        audio, k = self._audio, int(t * 30)
        fresh, self._fresh = self._fresh, False

        def job(r):
            if fresh:                              # reopened: nothing carried over from the last preview
                r.reset_state()
            if r.audio is not audio:
                r.audio, r.last_t = audio, -1.0
            return comp.draw(r, t, k)
        self.worker.submit(job)

    def _frame(self, img, _tag):
        pm = QPixmap.fromImage(img)
        self.screen.setPixmap(pm.scaled(self.screen.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._dirty = True

    def showEvent(self, e):
        """Opened (again): start drawing from the current moment, with nothing left from the last time."""
        super().showEvent(e)
        self._start_worker()
        self._comp = None
        self._last = None
        self._fresh = True
        self._dirty = True
        self.screen.setText("Starting…")
        if not self.timer.isActive():
            self.timer.start()

    def closeEvent(self, e):
        """Closing just pauses it (the main window keeps this window and shows it again)."""
        self.timer.stop()
        super().closeEvent(e)

    def _shutdown(self):
        """For good: when the app closes."""
        self.timer.stop()
        if self.worker is not None:
            self.worker.stop()
            self.worker.wait(3000)
