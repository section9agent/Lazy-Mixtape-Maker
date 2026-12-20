"""Live playback: the mix is rendered a few seconds at a time, just ahead of where it's playing, so Play starts
in about a second instead of after the whole preview is made. Every effect, transition and stem change is in it,
as in the exported mix (each piece is rendered exactly like that stretch of the export: render_mix's window).

Pieces are kept (ChunkCache), each under a fingerprint of everything that's heard in it: replaying a part you've
heard is instant, and after an edit only the pieces the edit touches are rendered again."""
from __future__ import annotations

import copy
import hashlib
import json
import threading
from collections import OrderedDict
from dataclasses import asdict

import numpy as np

from . import effects as fxmod
from .audio_io import SR
from .plan import timeline
from .render import effective_types, render_mix

CHUNK = 10.0            # seconds in a piece
AHEAD = 45.0            # how far ahead of the playback it keeps rendering
PAD = 0.1               # a little either side of each piece, so the limiter sees across the joins
XF = 2048               # samples: each piece runs on this much, and the next fades in over it. A song that's
                        # sped up or slowed down is stretched in small overlapping windows; two pieces rendered
                        # separately choose their windows a little differently, so they're joined like two
                        # windows are (a 46 ms crossfade) rather than butted together.


_FADE = np.sin(np.linspace(0.0, np.pi / 2, XF, dtype=np.float32)) ** 2    # (sin² + cos² = 1)


class ChunkCache:
    """Rendered pieces (int16, (n, 2)) by fingerprint, the oldest dropped past `limit` bytes."""

    def __init__(self, limit: int = 160 << 20):
        self.limit = limit
        self._d: OrderedDict[str, np.ndarray] = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            a = self._d.get(key)
            if a is not None:
                self._d.move_to_end(key)
            return a

    def put(self, key, a):
        with self._lock:
            if key in self._d:
                return
            self._d[key] = a
            self._bytes += a.nbytes
            while self._bytes > self.limit and len(self._d) > 1:
                _, old = self._d.popitem(last=False)
                self._bytes -= old.nbytes

    def clear(self):
        with self._lock:
            self._d.clear()
            self._bytes = 0

    def __len__(self):
        return len(self._d)


def _fingerprint(obj) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


class Snapshot:
    """The mix as it is right now (later edits don't change it), with what each piece of it depends on."""

    def __init__(self, plan, lib, paths):
        from . import stems as stemmod
        self.plan = copy.deepcopy(plan)
        self.lib = dict(lib)
        self.paths = dict(paths)
        self.slots = timeline(self.plan, SR)
        self.tail = int(fxmod.TAIL_SECONDS * SR)
        self.total = (self.slots[-1].end + self.tail) / SR if self.slots else 0.0
        self.kinds = effective_types(self.plan)
        ids = {t.song_id for t in self.plan.tracks}
        self._song = {}
        for sid in ids:
            an = self.lib.get(sid)
            st = stemmod.cached(sid)
            self._song[sid] = [_fingerprint(an.to_dict()) if an is not None else None, self.paths.get(sid, ""),
                               sorted(st) if st else None]
        self._settings = {k: v for k, v in asdict(self.plan).items() if k not in ("tracks", "transitions")}
        self._keys: dict[int, str] = {}

    def key(self, k: int) -> str:
        """Fingerprint of piece k (CHUNK seconds from k * CHUNK): every song heard in it, as rendered."""
        if k not in self._keys:
            self._keys[k] = self._key(k)
        return self._keys[k]

    def audio(self, cache: ChunkCache, a: int, b: int) -> np.ndarray:
        """Samples a..b of the mix (float (2, n)) from the pieces rendered so far (silence where there are none):
        for the video preview's music-reactive visuals."""
        out = np.zeros((2, max(0, b - a)), np.float32)
        csz = int(CHUNK * SR)
        for k in range(max(0, a) // csz, max(0, b - 1) // csz + 1):
            piece = cache.get(self.key(k))
            if piece is None:
                continue
            lo, hi = max(a, k * csz), min(b, k * csz + len(piece) - XF)
            if hi > lo:
                out[:, lo - a:hi - a] = piece[lo - k * csz:hi - k * csz].T / 32767.0
        return out

    def _key(self, k: int) -> str:
        a, b = int((k * CHUNK - PAD) * SR), int(((k + 1) * CHUNK + PAD) * SR)
        parts = []
        for i, (t, sl) in enumerate(zip(self.plan.tracks, self.slots)):
            if not (sl.start < b + SR and sl.end + self.tail > a - SR):
                continue
            tr = [None if x is None else [asdict(x), self.kinds.get(id(x))] for x in (sl.trans_in, sl.trans_out)]
            c = sl.curve
            parts.append([i, asdict(t), sl.start, sl.length, sl.overlap_in, sl.overlap_out, tr,
                          None if c is None else [c.s.tolist(), c.r.tolist()], self._song[t.song_id]])
        return _fingerprint([k, CHUNK, PAD, self._settings, parts])

    def render(self, k: int, notes: list | None = None) -> np.ndarray:
        """Piece k, as int16 (n + XF, 2): its CHUNK seconds, then XF samples more for the join to the next."""
        s0, s1 = int(round(k * CHUNK * SR)), int(round(min((k + 1) * CHUNK, self.total) * SR))
        if s1 <= s0:
            return np.zeros((XF, 2), np.int16)
        p0 = max(0, s0 - int(PAD * SR))
        p1 = min(int(self.total * SR), s1 + int(PAD * SR))
        y = render_mix(self.plan, self.lib, self.paths, notes=notes, window=((p0 + 0.5) / SR, (p1 + 0.5) / SR))
        want = s1 - s0 + XF
        y = y[:, s0 - p0: s0 - p0 + want]
        if y.shape[1] < want:
            y = np.pad(y, ((0, 0), (0, want - y.shape[1])))
        return (np.clip(y.T, -1.0, 1.0) * 32767.0).astype(np.int16)


class LiveSource:
    """What the player reads: the mix from `start` to `end` seconds, rendered on a thread just ahead of the
    reading. read() returns None while the next piece isn't ready yet (the player waits, silent). It can be
    moved (seek) anywhere from `lo` (default: start) to `end`; positions are counted from `lo` (t0)."""

    def __init__(self, snap: Snapshot, cache: ChunkCache, start: float, end: float | None = None,
                 lo: float | None = None, on_notes=None):
        self.snap = snap
        self.cache = cache
        self.t0 = max(0.0, float(start if lo is None else min(lo, start)))
        self.end = min(snap.total, end if end is not None else snap.total)
        self.pos = int(max(self.t0, float(start)) * SR)  # next sample to read (in the mix)
        self.stop_at = int(self.end * SR)
        self.notes: list = []
        self.on_notes = on_notes
        self.error = ""
        self._have: dict[int, np.ndarray] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._closed = False
        self._first = int(self.pos // int(CHUNK * SR))
        self._thread = threading.Thread(target=self._run, name="LivePlayback", daemon=True)
        self._thread.start()

    # --------------------------------------------------------------- renderer
    def _next_needed(self):
        k = int(self.pos // int(CHUNK * SR))
        last = int(max(0.0, self.end - 1e-6) // CHUNK)
        horizon = int((self.pos / SR + AHEAD) // CHUNK)
        for j in range(k, min(last, horizon) + 1):
            if j not in self._have:
                return j
        return None

    def _run(self):
        while not self._closed:
            with self._lock:
                k = self._next_needed()
            if k is None:
                self._wake.wait(0.25)
                self._wake.clear()
                continue
            key = self.snap.key(k)
            a = self.cache.get(key)
            if a is None:
                notes: list = []
                try:
                    a = self.snap.render(k, notes)
                except Exception as e:  # noqa: BLE001
                    self.error = str(e) or type(e).__name__
                    self._closed = True
                    return
                self.cache.put(key, a)
                if notes and k == self._first:
                    self.notes = notes
                    if self.on_notes:
                        self.on_notes(notes)
            with self._lock:
                self._have[k] = a
                csz = int(CHUNK * SR)
                for j in [j for j in self._have if (j + 1) * csz < self.pos - SR]:   # (heard already)
                    del self._have[j]

    # ------------------------------------------------------------------- reader
    @property
    def ready(self) -> bool:
        k = int(self.pos // int(CHUNK * SR))
        return k in self._have or self.at_end

    @property
    def at_end(self) -> bool:
        return self.pos >= self.stop_at

    def read(self, n: int):
        """Up to n frames (int16 (m, 2)); None = the next part isn't rendered yet (wait); fewer than n frames
        and at_end = that's the end."""
        out = []
        need = n
        with self._lock:
            while need > 0 and self.pos < self.stop_at:
                csz = int(CHUNK * SR)
                k = self.pos // csz
                a = self._have.get(k)
                if a is None:
                    break
                off = self.pos - k * csz
                take = min(need, len(a) - XF - off, self.stop_at - self.pos)
                if take <= 0:                         # (the very last piece is short)
                    self.pos = self.stop_at
                    break
                if off < XF and (prev := self._have.get(k - 1)) is not None:
                    take = min(take, XF - off)        # the join: fade from the piece before into this one
                    w = _FADE[off:off + take, None]
                    tail = prev[csz + off: csz + off + take].astype(np.float32)
                    out.append(np.clip(tail * (1.0 - w) + a[off:off + take] * w, -32768, 32767).astype(np.int16))
                else:
                    out.append(a[off:off + take])
                self.pos += take
                need -= take
        self._wake.set()
        if not out:
            return np.zeros((0, 2), np.int16) if self.at_end else None
        return np.concatenate(out) if len(out) > 1 else out[0]

    def seek(self, t: float):
        with self._lock:
            self.pos = int(min(max(t, self.t0), self.end) * SR)
        self._wake.set()

    def position(self) -> float:
        return self.pos / SR

    def close(self):
        self._closed = True
        self._wake.set()
