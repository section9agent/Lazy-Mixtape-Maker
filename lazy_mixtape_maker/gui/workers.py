"""Run long jobs (analysis, rendering, exporting) off the UI thread."""
from __future__ import annotations

import queue
import threading
import traceback

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from ..video import Cancelled


class Worker(QThread):
    progress = Signal(str, float)
    finished_ok = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def is_cancelled(self) -> bool:
        return self._cancel

    def _cb(self, msg, frac):
        if self._cancel:
            raise Cancelled("Cancelled")
        self.progress.emit(str(msg), float(frac))

    def run(self):
        try:
            res = self.fn(self._cb, self.is_cancelled)
            if self._cancel:
                self.cancelled.emit()
            else:
                self.finished_ok.emit(res)
        except Cancelled:
            self.cancelled.emit()
        except Exception as e:  # noqa: BLE001 - shown to the user
            if self._cancel:                                # (stopped half way: not something that went wrong)
                return self.cancelled.emit()
            self.failed.emit(f"{e}\n\n{traceback.format_exc(limit=3)}" if not str(e) else str(e))


class ThumbWorker(QThread):
    """Makes the small pictures of the visuals on a thread of its own, so the window never waits for a heavy one.
    They're kept on the disk (see thumbs.py): OpenGL is only started when one has to be drawn, and let go again
    after a while. The one asked for last is made first: it's the one being looked at."""
    ready = Signal(str, QImage)
    missed = Signal(str)                            # this one couldn't be drawn
    unavailable = Signal(str)
    REST = 15.0                                     # seconds without work before the graphics memory is given back

    def __init__(self, parent=None):
        super().__init__(parent)
        self.q: queue.LifoQueue = queue.LifoQueue()
        self._stop = False
        self._r = None

    def request(self, shader):
        self.q.put(shader)

    def stop(self):
        self._stop = True
        self.q.put(None)

    def _picture(self, sh):
        from .. import thumbs
        from ..video import GLRenderer, preview_frame, ready_made
        got = ready_made(sh, *thumbs.SIZE)
        if got is None:
            got = thumbs.load(sh)
        if got is None:
            if self._r is None:
                self._r = GLRenderer(*thumbs.SIZE)
            before = len(self._r.warnings)
            got = preview_frame(sh, thumbs.AT, renderer=self._r)
            self._r.forget_unused(0)
            for at in (1.0, 0.5) if sh.is_milk else ():
                if got.std() >= 12:
                    break                           # (some presets are all white or black by then: an earlier moment says more)
                other = preview_frame(sh, at, renderer=self._r)
                self._r.forget_unused(0)
                got = max(got, other, key=lambda x: x.std())
            if len(self._r.warnings) == before:     # (not when it had to be replaced by a stand-in)
                thumbs.save(sh, got)
        return got

    def _let_go(self):
        if self._r is not None:
            self._r.release()
            self._r = None

    def run(self):
        from .. import thumbs
        from ..visuals import ShaderError
        thumbs.tidy()
        try:
            while not self._stop:
                try:
                    sh = self.q.get(timeout=self.REST if self._r is not None else None)
                except queue.Empty:
                    self._let_go()
                    continue
                if sh is None:
                    break
                try:
                    fr = self._picture(sh)
                    img = QImage(fr.data, fr.shape[1], fr.shape[0], fr.shape[1] * 3, QImage.Format.Format_RGB888).copy()
                    self.ready.emit(sh.id, img)
                except Exception as e:  # noqa: BLE001
                    if self._r is None and isinstance(e, (ShaderError, ImportError)):
                        self.unavailable.emit(str(e))        # (no OpenGL here: nothing more can be drawn)
                        return
                    self.missed.emit(sh.id)
        finally:
            self._let_go()


import weakref

LIVE_FRAME_WORKERS: "weakref.WeakSet" = weakref.WeakSet()      # so a test (or shutdown) can stop any that are left


class FrameWorker(QThread):
    """Live preview: owns an OpenGL renderer on its own thread and draws only the *latest*
    requested picture, so a heavy shader slows the preview down instead of freezing the window.

    A heavy one also leaves the graphics card alone a third of the time, so the rest of the screen stays smooth;
    and after a minute with nothing to draw, its graphics memory is given back (it's made again when needed).

    submit(fn, tag): fn(renderer) -> RGB bytes, bottom row first (as GLRenderer.composite returns)."""
    frame = Signal(QImage, object)
    unavailable = Signal(str)
    failed = Signal(str, object)

    def __init__(self, width: int = 480, height: int = 270, parent=None):
        super().__init__(parent)
        self.size = (width, height)
        self._job = None
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = False
        LIVE_FRAME_WORKERS.add(self)

    def submit(self, fn, tag=None):
        with self._lock:
            self._job = (fn, tag)
        self._wake.set()

    def stop(self):
        self._stop = True
        self._wake.set()

    REST = 60.0

    def run(self):
        import time

        import numpy as np
        w, h = self.size
        r = None
        try:
            from ..video import GLRenderer
            r = GLRenderer(*self.size)
            while not self._stop:
                if not self._wake.wait(self.REST if r is not None else None):
                    r.release()
                    r = None
                    continue
                self._wake.clear()
                if self._stop:
                    break
                with self._lock:
                    job, self._job = self._job, None
                if job is None:
                    continue
                if r is None:
                    r = GLRenderer(*self.size)
                fn, tag = job
                t = time.perf_counter()
                try:
                    raw = fn(r)
                    # a job may return several pictures at once as [(tag, rgb bytes), ...] (e.g. original and remix)
                    items = raw if isinstance(raw, list) else [(tag, raw)]
                    for tg, rgb in items:
                        arr = np.ascontiguousarray(np.frombuffer(rgb, np.uint8).reshape(h, w, 3)[::-1])
                        img = QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
                        self.frame.emit(img, tg)
                except Exception as e:  # noqa: BLE001
                    self.failed.emit(str(e), tag)
                took = time.perf_counter() - t
                if took > 0.02 and not self._stop:
                    time.sleep(min(0.2, took / 2))
        except Exception as e:  # noqa: BLE001
            self.unavailable.emit(str(e))
        finally:
            if r is not None:
                r.release()
