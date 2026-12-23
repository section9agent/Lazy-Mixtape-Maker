"""DVD-Video: chapters, menus and navigation around MPEG-2 video that ffmpeg has made.

ffmpeg's "dvd" format gives the right 2 KB packs with empty navigation packs in them, one at the start of every half
second or so of video (a VOBU). What's missing is everything a player finds its way with, and that's made here:

  Scan           goes along with the video as it streams past, noting where each VOBU, picture and chapter is
  nav_packs      fills in the navigation packs: how far to jump for fast forward, which buttons there are
  subpicture     the picture laid over a menu to show which button is chosen (four colours, one of them see-through)
  add_overlay    puts it into a menu's video
  video_ts_ifo, vts_ifo   the tables in the .IFO files: titles, chapters, menus, and the commands that link them

A disc has one title set. Its titles are stretches of one long video (a title can have 99 chapters at most, so a mix
of 227 songs becomes three, played one after another), and its menus are short videos that repeat."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np

from .udf import SECTOR, DiscError, blocks, pad

MAX_CHAPTERS = 99
PACK = 146.286                       # ticks (of 1/90000 s) a 2 KB pack takes at 10.08 Mbit/s
HALF_SECONDS = [*range(1, 16), 20, 60, 120, 240]     # how far ahead and back the fast forward tables point
FILE_SECTORS = 524272                # a .VOB file is at most 1 GB


@dataclass(frozen=True)
class TV:
    """A television system."""
    name: str
    height: int
    rate: tuple[int, int]            # frames per second
    frame: int                       # ticks a frame takes
    second: int                      # ticks a second on the disc's clocks takes (it counts frames: 30 are a second)
    gop: int                         # frames between full pictures
    least: int                       # ... and the fewest there can be (0.4 s)

    @property
    def fps(self) -> float:
        return self.rate[0] / self.rate[1]


NTSC = TV("NTSC", 480, (30000, 1001), 3003, 90090, 15, 12)
PAL = TV("PAL", 576, (25, 1), 3600, 90000, 12, 10)


def clock(ticks: int, tv: TV) -> bytes:
    """Hours, minutes, seconds and frames, as the disc writes them (one digit in half a byte)."""
    frames = int(ticks) // tv.frame
    per = round(tv.second / tv.frame)
    s, f = divmod(frames, per)
    bcd = lambda v: (v // 10 % 10) << 4 | v % 10  # noqa: E731
    return bytes([bcd(s // 3600), bcd(s // 60 % 60), bcd(s % 60), bcd(f) | (0xC0 if tv is NTSC else 0x40)])


# ------------------------------------------------------------------ packs and their clocks
def read_scr(p: np.ndarray) -> np.ndarray:
    """The clock in pack headers: p is (n, 2048) bytes. -> ticks"""
    b = p[:, 4:9].astype(np.int64)
    return ((b[:, 0] & 0x38) << 27 | (b[:, 0] & 3) << 28 | b[:, 1] << 20 | (b[:, 2] & 0xF8) << 12 | (b[:, 2] & 3) << 13
            | b[:, 3] << 5 | b[:, 4] >> 3)


def write_scr(p: np.ndarray, t: np.ndarray) -> None:
    t = np.asarray(t, np.int64)
    p[:, 4] = 0x44 | (t >> 27 & 0x38) | (t >> 28 & 3)
    p[:, 5] = t >> 20 & 0xFF
    p[:, 6] = (t >> 12 & 0xF8) | 4 | (t >> 13 & 3)
    p[:, 7] = t >> 5 & 0xFF
    p[:, 8] = (t << 3 & 0xF8) | 4
    p[:, 9] = 1


def _pts(b) -> int:
    return (int(b[0]) >> 1 & 7) << 30 | int(b[1]) << 22 | (int(b[2]) >> 1) << 15 | int(b[3]) << 7 | int(b[4]) >> 1


def _tidy_pcm(p: np.ndarray, which: np.ndarray, done: int, first: int | None) -> tuple[int, int | None]:
    """Uncompressed sound comes in frames of 1/600 s (320 bytes). ffmpeg writes the same frame count and position into
    every pack, whatever's in it: here they're what the pack really holds, and its time is that of its first frame."""
    head = 23 + p[which, 22].astype(np.int64)
    size = (p[which, 18].astype(np.int64) << 8 | p[which, 19]) + 20 - head - 7
    if first is None:
        first = _pts(p[which[0], 23:28])
    at = done + np.cumsum(size) - size
    k = -(-at // 320)                                             # the first frame that starts in each pack
    n = -(-(at + size) // 320) - k
    where = np.where(n > 0, k * 320 - at + 4, 0)
    p[which, head + 1] = n
    p[which, head + 2], p[which, head + 3] = where >> 8, where & 0xFF
    p[which, head + 4] = k % 20
    t = first + k * 150
    timed = (p[which, 21] & 0x80 > 0) & (n > 0)
    w, t = which[timed], t[timed]
    p[w, 23] = p[w, 23] & 0xF0 | (t >> 29 & 0xE) | 1
    p[w, 24], p[w, 25] = t >> 22 & 0xFF, (t >> 14 & 0xFE) | 1
    p[w, 26], p[w, 27] = t >> 7 & 0xFF, (t << 1 & 0xFE) | 1
    return int(done + size.sum()), first


def _pts_bytes(t: int, mark: int = 2) -> bytes:
    return bytes([mark << 4 | (t >> 29 & 0xE) | 1, t >> 22 & 0xFF, (t >> 14 & 0xFE) | 1, t >> 7 & 0xFF, (t << 1 & 0xFE) | 1])


def spaced(scr: np.ndarray, before: float | None) -> np.ndarray:
    """Clocks that leave each pack its time, after packs were put in between: later where they have to be, and as
    they were again as soon as there's a gap."""
    n = np.arange(len(scr)) * PACK
    first = -np.inf if before is None else before + PACK
    return np.ceil(np.maximum(np.maximum.accumulate(scr - n), first) + n - 1e-6).astype(np.int64)


def padding_pack(scr: int) -> bytes:
    p = np.zeros((1, SECTOR), np.uint8)
    p[0, :4] = (0, 0, 1, 0xBA)
    write_scr(p, np.array([scr]))
    p[0, 10:14] = (0x01, 0x89, 0xC3, 0xF8)
    p[0, 14:20] = (0, 0, 1, 0xBE, (SECTOR - 20) >> 8, (SECTOR - 20) & 0xFF)
    p[0, 20:] = 0xFF
    return p.tobytes()


# ------------------------------------------------------------------ going along with the video
class Scan:
    """What's where in a VOB, noted while its packs go past in pieces of any size.

    feed(packs) -> the packs, ready to be written: marked as frames in fields (a DVD's video has to be), and, with
    `align_at`, with every chapter starting at a multiple of 16 sectors, where a two-layer disc can change layers."""

    def __init__(self, tv: TV, align_at: set[int] | None = None, base: int = 0, every: int = 0):
        """every: also start one at such a place at least this often (in frames), for when a song is very long."""
        self.tv, self.base = tv, base                             # base: the sector on the disc where the VOB starts
        self.align_at = align_at or set()                         # frames that start chapters
        self.every, self._since = every, 0
        self.aligned: list[int] = []                              # the frames that did
        self.count = 0                                            # packs so far
        self.frames = 0
        self.sector: list[int] = []                               # of each VOBU...
        self.start: list[int] = []                                # its first picture's time
        self.pictures: list[int] = []
        self.refs: list[tuple] = []                               # where its first three full or half pictures end
        self.heads: list[bytes] = []
        self.audio: list[np.ndarray] = []                         # (time, sector) of each audio pack
        self._pcm: tuple[int, int | None] = (0, None)              # bytes of uncompressed sound so far, and its start
        self._rest = b""
        self._open = np.empty((0, SECTOR), np.uint8)              # the VOBU that's still coming in
        self._scr: float | None = None

    def feed(self, data: bytes) -> bytes:
        data = self._rest + data
        n = len(data) // SECTOR * SECTOR
        self._rest = data[n:]
        p = np.frombuffer(data[:n], np.uint8).reshape(-1, SECTOR)
        p = np.concatenate([self._open, p]) if len(self._open) else p
        navs = np.flatnonzero(p[:, 17] == 0xBB)
        if len(p) and (len(navs) == 0 or navs[0] != 0):
            raise DiscError("The video doesn't start with a navigation pack.")
        out = [self._vobu(p[a:b]) for a, b in zip(navs, navs[1:])]
        self._open = p[navs[-1]:].copy() if len(navs) else p
        return b"".join(out)

    def finish(self) -> bytes:
        return self._vobu(self._open) if len(self._open) else b""

    def _vobu(self, p: np.ndarray) -> bytes:
        p, lead = p.copy(), b""
        if self.align_at and (self.frames in self.align_at or (self.every and self.frames - self._since >= self.every)):
            self._since = self.frames
            self.aligned.append(self.frames)
            for _ in range(-(self.base + self.count) % 16):
                self._scr = (self._scr or 0) + PACK
                lead += padding_pack(int(np.ceil(self._scr)))
                self.count += 1
        if self.align_at:                                         # (only then has anything been put in between)
            scr = spaced(read_scr(p), self._scr)
            write_scr(p, scr)
            self._scr = float(scr[-1])
        at = self.count
        ids = p[:, 17]
        v = np.flatnonzero(ids == 0xE0)
        if not len(v):
            raise DiscError("A piece of the video has no picture in it.")
        first = p[v[0]]
        if not first[21] & 0x80:
            raise DiscError("A piece of the video has no time in it.")
        start = _pts(first[23:28])
        # the video itself, out of its packs
        head, end = 23 + p[v, 22].astype(np.int64), 20 + (p[v, 18].astype(np.int64) << 8 | p[v, 19])
        k = np.arange(SECTOR)
        es = p[v][(k >= head[:, None]) & (k < end[:, None])].tobytes()
        edge = np.cumsum(end - head)                              # (where in it each pack's part ends)
        pics, i = [], es.find(b"\0\0\1\0")
        while i >= 0:
            pics.append((i, es[i + 5] >> 3 & 7))
            i = es.find(b"\0\0\1\0", i + 4)
        refs = []
        for j, (_, kind) in enumerate(pics):
            if kind in (1, 2) and len(refs) < 3:
                stop = pics[j + 1][0] if j + 1 < len(pics) else len(es)
                refs.append(int(v[np.searchsorted(edge, stop)] if stop < len(es) else v[-1]))
        i = es.find(b"\0\0\1\xb5", 0, 400)
        while i >= 0:
            if es[i + 4] >> 4 == 1:                               # frames, but in a stream of fields
                j = i + 5
                q = int(np.searchsorted(edge, j, side="right"))
                p[v[q], head[q] + j - (edge[q - 1] if q else 0)] &= 0xF7
                break
            i = es.find(b"\0\0\1\xb5", i + 4, 400)
        a = np.flatnonzero(ids == 0xBD)
        a = a[p[a, 23 + p[a, 22].astype(np.int64)] == 0xA0]
        if len(a):
            self._pcm = _tidy_pcm(p, a, *self._pcm)
        a = np.flatnonzero((ids == 0xBD) & (p[:, 21] & 0x80 > 0))
        if len(a):
            sub = p[a, 23 + p[a, 22].astype(np.int64)]
            a = a[(sub & 0xF8 == 0x80) | (sub & 0xF8 == 0xA0)]
            b = p[a, 23:28].astype(np.int64)
            t = (b[:, 0] >> 1 & 7) << 30 | b[:, 1] << 22 | (b[:, 2] >> 1) << 15 | b[:, 3] << 7 | b[:, 4] >> 1
            self.audio.append(np.stack([t, a + at], axis=1))
        self.sector.append(at)
        self.start.append(start)
        self.pictures.append(len(pics))
        self.refs.append(tuple(at + r for r in refs))
        self.heads.append(p[0, :0x26].tobytes())
        self.frames += len(pics)
        self.count += len(p)
        return lead + p.tobytes()


@dataclass
class Vobs:
    """The VOBUs of one or more VOBs that follow each other in a file set, ready for the tables."""
    tv: TV
    sector: np.ndarray
    last: np.ndarray
    start: np.ndarray                # ticks
    end: np.ndarray
    vob: np.ndarray                  # numbered from 1
    cell: np.ndarray
    refs: list
    heads: list
    audio: np.ndarray                # (time, sector), in order, of each VOB after another
    audio_vob: np.ndarray
    overlay: np.ndarray | None = None      # for menus: the sector of the VOBU that holds the overlay, per VOB
    total: int = 0

    def cells(self) -> list[tuple[int, int]]:
        """(first, last) VOBU of each cell, in order."""
        key = self.vob * 1000 + self.cell
        cut = np.flatnonzero(np.diff(key)) + 1
        return list(zip([0, *cut.tolist()], [*(cut - 1).tolist(), len(key) - 1]))


def vobs(tv: TV, parts: list[tuple[Scan, list[tuple[int, int, int]]]]) -> Vobs:
    """Scans, one after another, each with its cells: [(first frame, VOB number, cell number)]."""
    cols = {k: [] for k in ("sector", "last", "start", "end", "vob", "cell")}
    refs, heads, audio, audio_vob, at = [], [], [], [], 0
    for scan, cells in parts:
        n = len(scan.sector)
        first = np.cumsum([0, *scan.pictures[:-1]])
        starts = [c[0] for c in cells]
        which = np.searchsorted(starts, first, side="right") - 1
        bad = [c[0] for c in cells if c[0] not in set(first.tolist())]
        if bad:
            raise DiscError(f"A chapter doesn't start with a full picture (frame {bad[0]}).")
        sec = np.array(scan.sector, np.int64)
        cols["sector"].append(sec + at)
        cols["last"].append(np.append(sec[1:], scan.count) - 1 + at)
        s = np.array(scan.start, np.int64)
        cols["start"].append(s)
        cols["end"].append(s + np.array(scan.pictures) * tv.frame)
        cols["vob"].append(np.array([cells[k][1] for k in which]))
        cols["cell"].append(np.array([cells[k][2] for k in which]))
        refs += [tuple(r + at for r in x) for x in scan.refs]
        heads += scan.heads
        a = np.concatenate(scan.audio) if scan.audio else np.empty((0, 2), np.int64)
        audio.append(a + [0, at])
        audio_vob.append(np.full(len(a), len(audio)))
        at += scan.count
        assert n
    c = {k: np.concatenate(v).astype(np.int64) for k, v in cols.items()}
    # (the padding before an aligned chapter belongs to the VOBU before it: it isn't between two)
    return Vobs(tv, refs=refs, heads=heads, audio=np.concatenate(audio), audio_vob=np.concatenate(audio_vob), total=at, **c)


# ------------------------------------------------------------------ navigation packs
@dataclass
class Button:
    box: tuple[int, int, int, int]                 # x1, y1, x2, y2 (the last ones still inside), in the picture's pixels
    command: bytes
    up: int = 0
    down: int = 0
    left: int = 0
    right: int = 0


@dataclass
class Menu:
    """One menu page on a DVD: its buttons (for the picture as it is, and for a letterboxed one)."""
    buttons: list[Button]
    chosen: tuple[list, list]                      # for the overlay's 0..3, (colour of the 16, how solid 0-15): chosen, pressed
    first: int = 1                                 # the button that's chosen to begin with
    up: int = 0                                    # the page that the "return" key goes to


def letterbox(box, tv: TV):
    """Where something lands when a wide picture is shown on a 4:3 screen, with bars above and below."""
    x1, y1, x2, y2 = box
    bar = tv.height // 8
    return x1, bar + y1 * 3 // 4, x2, bar + y2 * 3 // 4


def _highlight(m: Menu, start: int, wide: bool, tv: TV) -> bytes:
    """What the player needs for the buttons: where they are, their colours, neighbours and commands."""
    n = len(m.buttons)
    groups = 2 if wide else 1
    if n > 36 // groups:
        raise DiscError("too many buttons on a menu page")
    out = bytearray(struct.pack(">HIII", 1, start, 0xFFFFFFFF, 0xFFFFFFFF) + (b"\x21\x20" if wide else b"\x10\x00")
                    + bytes([0, n, n, 0, 0, 0]))
    colours = b""
    for (c0, a0), (c1, a1), (c2, a2), (c3, a3) in m.chosen:
        colours += bytes([c3 << 4 | c2, c1 << 4 | c0, a3 << 4 | a2, a1 << 4 | a0])
    out += colours * 3
    items = bytearray(36 * 18)
    for g in range(groups):
        for k, b in enumerate(m.buttons):
            x1, y1, x2, y2 = letterbox(b.box, tv) if g else b.box
            y1, y2 = y1 // 2 * 2, y2 // 2 * 2 + 1  # (whole pairs of lines)
            d = bytes([0x40 | x1 >> 4, (x1 & 15) << 4 | x2 >> 8, x2 & 0xFF, y1 >> 4, (y1 & 15) << 4 | y2 >> 8, y2 & 0xFF,
                       b.up or k + 1, b.down or k + 1, b.left or k + 1, b.right or k + 1]) + b.command
            at = (g * (36 // groups) + k) * 18
            items[at:at + 18] = d
    return bytes(out + items)


def nav_packs(v: Vobs, menus: list[Menu] | None = None, wide: bool = False, step=None):
    """-> (sector, 2048 bytes) for every navigation pack, filled in."""
    n, tv = len(v.sector), v.tv
    key = v.vob * 1000 + v.cell
    first_in_cell = np.empty(n, np.int64)
    for a, b in v.cells():
        first_in_cell[a:b + 1] = a
    order = np.arange(n)

    def offsets(target, skipping, none):
        """The distance to other VOBUs, as the tables write it (never into another cell)."""
        ok = (target >= 0) & (target < n)
        ok &= key[np.clip(target, 0, n - 1)] == key
        far = np.abs(v.sector[np.clip(target, 0, n - 1)] - v.sector) | 0x80000000
        return np.where(ok, far, none) | np.where(skipping, 0x40000000, 0)

    def find(t):
        """The VOBU shown at time t[i], in VOBU i's own cell (or the one before or after it: a jump to nowhere)."""
        out = np.empty(n, np.int64)
        for a, b in v.cells():
            k = a + np.searchsorted(v.start[a:b + 1], t[a:b + 1], side="right") - 1
            out[a:b + 1] = np.where(t[a:b + 1] >= v.end[b], b + 1, k)
        return out
    ahead, back = np.empty((n, 19), np.int64), np.empty((n, 19), np.int64)
    pa = pb = order
    for j, h in enumerate(HALF_SECONDS):
        fa, fb = find(v.start + h * 45000), find(v.start - h * 45000)
        ahead[:, 18 - j] = offsets(fa, (j >= 15) & (fa > pa + 1), 0x3FFFFFFF)
        back[:, j] = offsets(fb, (j >= 15) & (fb < pb - 1), 0x3FFFFFFF)
        pa, pb = fa, fb
    next_v, prev_v = offsets(order + 1, False, 0xBFFFFFFF), offsets(order - 1, False, 0xBFFFFFFF)
    next_u, prev_u = offsets(order + 1, False, 0x3FFFFFFF), offsets(order - 1, False, 0x3FFFFFFF)
    vob_first = {int(k): int(np.flatnonzero(v.vob == k)[0]) for k in np.unique(v.vob)}
    vob_last = {int(k): int(np.flatnonzero(v.vob == k)[-1]) for k in np.unique(v.vob)}
    # the sound that goes with each VOBU's first picture
    sound = np.full(n, 0x3FFF, np.int64)
    if len(v.audio):
        big = 1 << 40                              # (times start over in each scan: keep them apart)
        t_all = v.audio[:, 0] + v.audio_vob * big
        part = np.ones(n, np.int64)
        part[1:] += np.cumsum(np.diff(v.start) < 0)
        i = np.searchsorted(t_all, v.start + part * big, side="right") - 1
        lowest = np.searchsorted(v.audio_vob, part, side="left")
        i = np.clip(np.maximum(i, lowest), 0, len(t_all) - 1)
        ok = (v.audio_vob[i] == part) & (v.audio[i, 0] <= v.end)
        d = v.audio[i, 1] - v.sector
        d = np.where(np.abs(d) > 0x1FFF, 0, d)
        sound = np.where(ok, np.where(d < 0, -d | 0x8000, d), 0x3FFF)
    for i in range(n):
        if step and i % 500 == 0:
            step(i, n)
        s, vob = int(v.sector[i]), int(v.vob[i])
        since = clock(v.start[i] - v.start[first_in_cell[i]], tv)
        b = bytearray(SECTOR)
        b[:0x26] = v.heads[i]
        b[0x26:0x2D] = b"\0\0\1\xbf\x03\xd4\0"
        struct.pack_into(">I", b, 0x2D, s)
        struct.pack_into(">II", b, 0x39, int(v.start[i]), int(v.end[i]))
        b[0x45:0x49] = since
        if menus:
            m = menus[vob - 1]
            hl = _highlight(m, int(v.start[vob_first[vob]]), wide, tv)
            b[0x8D:0x8D + len(hl)] = hl
        b[0x400:0x407] = b"\0\0\1\xbf\x03\xfa\x01"
        h = np.frombuffer(v.heads[i], np.uint8)[None]
        refs = [r - s for r in v.refs[i]]
        refs = (refs + refs[-1:] * 3)[:3] if refs else [0, 0, 0]
        struct.pack_into(">III", b, 0x407, int(read_scr(h)[0]) & 0xFFFFFFFF, s, int(v.last[i] - s))
        struct.pack_into(">III", b, 0x413, *refs)
        struct.pack_into(">H", b, 0x41F, vob)
        b[0x422] = int(v.cell[i])
        b[0x423:0x427] = since
        struct.pack_into(">II", b, 0x433, int(v.start[vob_first[vob]]), int(v.end[vob_last[vob]]))
        struct.pack_into(">I19I", b, 0x4F1, int(next_v[i]), *ahead[i].tolist())
        struct.pack_into(">II", b, 0x541, int(next_u[i]), int(prev_u[i]))
        struct.pack_into(">19II", b, 0x549, *back[i].tolist(), int(prev_v[i]))
        struct.pack_into(">H", b, 0x599, int(sound[i]))
        if menus:                                  # the overlay is in the menu's first VOBU
            d = s - int(v.sector[vob_first[vob]])
            for k in range(2 if wide else 1):
                struct.pack_into(">I", b, 0x5A9 + 4 * k, (d | 0x80000000) if d else 0x7FFFFFFF)
        yield s, bytes(b)


# ------------------------------------------------------------------ the picture laid over a menu
def subpicture(levels: np.ndarray, colours=(0, 0, 0, 0), alphas=(0, 0, 0, 0)) -> bytes:
    """A DVD overlay from a picture of 0..3 (h, w): run-length coded, the odd lines after the even ones. Nothing shows
    until a button is chosen: then the player draws the part in the button's box in the button's colours."""
    h, w = levels.shape
    fields = []
    for f in (0, 1):
        nib = []                                                  # (half bytes)
        for row in levels[f::2]:
            cut = np.flatnonzero(np.diff(row)) + 1
            starts = np.concatenate([[0], cut])
            runs = np.diff(np.append(starts, w))
            for k, (c, r) in enumerate(zip(row[starts].tolist(), runs.tolist())):
                if k == len(runs) - 1 and r >= 64:                # the rest of the line
                    nib += (0, 0, 0, c)
                    continue
                while r:
                    q = min(r, 255)
                    x = q << 2 | c
                    if q < 4:
                        nib.append(x)
                    elif q < 16:
                        nib += (x >> 4, x & 15)
                    elif q < 64:
                        nib += (0, x >> 4, x & 15)
                    else:
                        nib += (0, x >> 8, x >> 4 & 15, x & 15)
                    r -= q
            if len(nib) % 2:
                nib.append(0)
        a = np.array(nib, np.uint8).reshape(-1, 2)
        fields.append((a[:, 0] << 4 | a[:, 1]).tobytes())
    size = 4 + len(fields[0]) + len(fields[1])
    c, al = colours, alphas
    commands = (struct.pack(">HH", 0, size) + b"\x03" + bytes([c[3] << 4 | c[2], c[1] << 4 | c[0]])
                + b"\x04" + bytes([al[3] << 4 | al[2], al[1] << 4 | al[0]])
                + b"\x05" + bytes([0, (w - 1) >> 8, (w - 1) & 0xFF, 0, (h - 1) >> 8, (h - 1) & 0xFF])
                + b"\x06" + struct.pack(">HH", 4, 4 + len(fields[0])) + b"\x00\xff")
    total = size + len(commands)
    commands += b"\xff" * (total % 2)
    total += total % 2
    if total > 53220:
        raise DiscError("a menu's overlay is too detailed")
    return struct.pack(">HH", total, size) + fields[0] + fields[1] + commands


def add_overlay(vob: bytes, spus: list[bytes]) -> bytes:
    """A menu's video with its overlays (one for wide screens, one for letterboxed ones) put in after the first
    navigation pack. Everything after them is moved along on the disc's clock where it has to be."""
    p = np.frombuffer(vob, np.uint8).reshape(-1, SECTOR)
    video = p[np.flatnonzero(p[:, 17] == 0xE0)[0]]
    start = _pts(video[23:28])
    packs = []
    for k, spu in enumerate(spus):
        at = 0
        while at < len(spu):
            head = 0 if at else 5                                 # (the first piece says when it's shown)
            room = SECTOR - 14 - 9 - head - 1
            piece = spu[at:at + room]
            left = room - len(piece)
            stuffing = left if left < 6 else 0                    # (a gap too small for a padding packet)
            body = (_pts_bytes(start) if head else b"") + b"\xff" * stuffing
            pes = bytes([0x81, 0x80 if head else 0, len(body)]) + body + bytes([0x20 | k]) + piece
            b = b"\0\0\1\xba" + bytes(6) + b"\x01\x89\xc3\xf8" + b"\0\0\1\xbd" + struct.pack(">H", len(pes)) + pes
            if len(b) < SECTOR:
                fill = SECTOR - len(b) - 6
                b += b"\0\0\1\xbe" + struct.pack(">H", fill) + b"\xff" * fill
            packs.append(np.frombuffer(b, np.uint8))
            at += len(piece)
    q = np.concatenate([p[:1], np.stack(packs), p[1:]]).copy()
    scr = read_scr(p)
    write_scr(q, spaced(np.concatenate([scr[:1], np.full(len(packs), scr[0]), scr[1:]]), None))
    return q.tobytes()


# ------------------------------------------------------------------ commands
def set_and_page(value: int, page: int) -> bytes:
    """Note which button to choose there (register 0), and go to another menu page."""
    return bytes([0x71, 0x04, 0, 0]) + struct.pack(">HH", value << 10, page)


def play_title(title: int) -> bytes:
    return bytes([0x30, 0x03, 0, 0, 0, title, 0, 0])


def play_chapter(title: int, chapter: int) -> bytes:
    return bytes([0x30, 0x05]) + struct.pack(">HBB", chapter, 0, title) + bytes(2)


SHOW_CHOSEN = bytes([0x46, 0, 0, 0, 0, 0, 0, 0])                  # choose the button noted in register 0
AGAIN = bytes([0x20, 0x07, 0, 0, 0, 0, 0, 0x01])                  # play cell 1 again, the button as it is
MAIN_MENU = bytes([0x30, 0x06, 0, 0x01, 0x01, 0x83, 0, 0])        # from outside: the title set's root menu
BACK_TO_MENU = bytes([0x30, 0x08, 0, 0x01, 0, 0x83, 0, 0])        # from a title


def note(value: int) -> bytes:
    return bytes([0x71, 0, 0, 0]) + struct.pack(">HH", value << 10, 0)


# ------------------------------------------------------------------ tables
def _pgc(v: Vobs | None, programs: list[list[int]], tv: TV, pre=(), post=(), overlay: bytes | None = None, palette=None,
         prev: int = 0, next_: int = 0, up: int = 0, pause: set | None = None) -> bytes:
    """A program chain: programs (chapters), each made of cells (of v.cells()), to play one after another, and what to
    do before and after."""
    h = bytearray(236)
    cells = [c for p in programs for c in p]
    n = len(cells)
    where = v.cells() if v is not None else []
    span = [(where[c][0], where[c][1]) for c in cells]
    h[2], h[3] = len(programs), n
    if n:
        h[4:8] = clock(sum(int(v.end[b] - v.start[a]) for a, b in span), tv)
        struct.pack_into(">H", h, 12, 0x8000)                     # one sound track
        if overlay is not None:
            h[28:32] = overlay
    struct.pack_into(">HHH", h, 156, next_, prev, up)
    for k, c in enumerate(palette or [(16, 128, 128)] * 16):
        h[164 + 4 * k:168 + 4 * k] = bytes([0, *c])
    commands = b"".join(pre) + b"".join(post)
    table = struct.pack(">HHHH", len(pre), len(post), 0, 7 + len(commands)) + commands
    out = bytes(h) + table
    at = {228: 236}
    if n:
        at[230] = len(out)
        firsts = np.cumsum([1] + [len(p) for p in programs[:-1]]).tolist()       # the first cell of each program
        out += bytes(firsts) + bytes(len(firsts) % 2)
        at[232] = len(out)
        for k, (a, b) in enumerate(span):
            on = k > 0 and where[cells[k - 1]][1] + 1 == a and v.vob[a] == v.vob[a - 1] and not (pause and cells[k] in pause)
            out += (bytes([0x08 if on else 0x02 if k == 0 else 0x00, 0, 0, 0]) + clock(int(v.end[b] - v.start[a]), tv)
                    + struct.pack(">IIII", int(v.sector[a]), 0, int(v.sector[b]), int(v.last[b])))
        at[234] = len(out)
        out += b"".join(struct.pack(">HBB", int(v.vob[a]), 0, int(v.cell[a])) for a, _ in span)
    out = bytearray(out)
    for k, o in at.items():
        struct.pack_into(">H", out, k, o)
    return bytes(out)


def _pgci(chains: list[tuple[int, bytes]]) -> bytes:
    """A list of program chains, each with what it's for."""
    at, heads, body = 8 + 8 * len(chains), b"", b""
    for kind, c in chains:
        c += bytes(-len(c) % 4)
        heads += struct.pack(">II", kind << 24, at + len(body))
        body += c
    return struct.pack(">HHI", len(chains), 0, at + len(body) - 1) + heads + body


def _menus(chains, exists: int) -> bytes:
    """The menus of one language (the only one)."""
    inner = _pgci(chains)
    return struct.pack(">HHI", 1, 0, 16 + len(inner) - 1) + b"en" + bytes([0, exists]) + struct.pack(">I", 16) + inner


def _cell_addresses(v: Vobs | None) -> bytes:
    out = b""
    cells = v.cells() if v is not None else []
    for a, b in cells:
        out += struct.pack(">HBBII", int(v.vob[a]), int(v.cell[a]), 0, int(v.sector[a]), int(v.last[b]))
    vobs_ = len(set(v.vob.tolist())) if v is not None else 0
    return struct.pack(">HHI", vobs_, 0, 8 + len(out) - 1) + out


def _vobu_addresses(v: Vobs | None) -> bytes:
    s = v.sector if v is not None else np.empty(0, np.int64)
    return struct.pack(">I", 4 + 4 * len(s) - 1) + s.astype(">u4").tobytes()


def _time_map(v: Vobs, titles: list[list[list[int]]]) -> bytes:
    """For each title, where each second (or few) is."""
    maps, where = [], v.cells()
    for programs in titles:
        a, b = where[programs[0][0]][0], where[programs[-1][-1]][1]
        length = int(v.end[b] - v.start[a])
        secs = (length - 1) // v.tv.second
        unit = max(1, -(-secs // 2040))
        n = secs // unit
        t = v.start[a] + np.arange(1, n + 2) * unit * v.tv.second
        i = a + np.clip(np.searchsorted(v.start[a:b + 1], t, side="right") - 1, 0, b - a)
        key = v.vob[i] * 1000 + v.cell[i]
        e = v.sector[i[:-1]] | np.where(key[:-1] != key[1:], 0x80000000, 0)
        if n and t[-1] >= v.end[b]:
            e[-1] |= 0x80000000
        maps.append(struct.pack(">BBH", unit, 0, n) + e.astype(">u4").tobytes())
    at, heads = 8 + 4 * len(maps), b""
    for m in maps:
        heads += struct.pack(">I", at)
        at += len(m)
    return struct.pack(">HHI", len(maps), 0, at - 1) + heads + b"".join(maps)


@dataclass
class Sound:
    pcm: bool = False                              # else AC-3


def _streams(tv: TV, wide: bool, sound: Sound | None, overlays: int, width: int = 720, language: bool = False) -> bytes:
    """What the video and sound are like, for the tables (256 bytes)."""
    b = bytearray(256)
    res = {720: 0, 704: 1, 352: 2}[width]
    struct.pack_into(">H", b, 0, 0x4000 | (0x0E00 if wide else 0x0300) | (0x1000 if tv is PAL else 0) | res << 3)
    if sound is not None:
        b[3] = 1
        b[4:6] = bytes([0x80, 0x01] if sound.pcm else [0x00, 0xC1])
    b[0x55] = overlays
    return bytes(b)


@dataclass
class TitleSet:
    """Everything in the title set's tables."""
    tv: TV
    wide: bool
    movie: Vobs
    titles: list[list[list[int]]]                  # titles, made of chapters, made of cells (into movie.cells())
    sound: Sound
    width: int = 720
    menu_video: Vobs | None = None
    menu_sound: Sound = field(default_factory=Sound)
    menus: list[Menu] = field(default_factory=list)
    palette: list = field(default_factory=list)    # 16 x (Y, Cr, Cb), for the menus' overlays
    ifo_sectors: int = 0                           # the room there is for the .IFO (0: as much as it needs)
    pause: set = field(default_factory=set)        # cells where a two-layer disc may stop for a moment


def vts_ifo(s: TitleSet) -> bytes:
    n = len(s.titles)
    ptt, body = 8 + 4 * n, b""
    heads = b""
    for k, programs in enumerate(s.titles):
        heads += struct.pack(">I", ptt + len(body))
        body += b"".join(struct.pack(">HH", k + 1, c + 1) for c in range(len(programs)))
    chapters = struct.pack(">HHI", n, 0, ptt + len(body) - 1) + heads + body
    chains = []
    for k, programs in enumerate(s.titles):
        after = [play_title(k + 2)] if k + 1 < n else [note(1), BACK_TO_MENU] if s.menus else [bytes([0x30, 0x01]) + bytes(6)]
        chains.append((0x80 | k + 1, _pgc(s.movie, programs, s.tv, post=after, pause=s.pause)))
    parts = [(0xC8, chapters), (0xCC, _pgci(chains))]
    if s.menus:
        pages = []
        show = bytes([0x80, 0, 1, 0]) if s.wide else bytes([0x80, 0, 0, 0])
        for k, m in enumerate(s.menus):
            kind = 0x83 if k == 0 else 0x87 if k == 1 else 0
            songs = len(s.menus) - 1
            pages.append((kind, _pgc(s.menu_video, [[k]], s.tv, pre=[SHOW_CHOSEN], post=[AGAIN], overlay=show, palette=s.palette,
                                     prev=k if k > 1 else 0, next_=k + 2 if 0 < k < songs else 0, up=m.up)))
        parts.append((0xD0, _menus(pages, 0x08 | (0x80 if len(s.menus) > 1 else 0))))
    parts.append((0xD4, _time_map(s.movie, s.titles)))
    if s.menus:
        parts += [(0xD8, _cell_addresses(s.menu_video)), (0xDC, _vobu_addresses(s.menu_video))]
    parts += [(0xE0, _cell_addresses(s.movie)), (0xE4, _vobu_addresses(s.movie))]
    m = bytearray(SECTOR)
    m[:12] = b"DVDVIDEO-VTS"
    m[33] = 0x11
    struct.pack_into(">I", m, 128, SECTOR - 1)
    out = b""
    for at, p in parts:
        struct.pack_into(">I", m, at, 1 + len(out) // SECTOR)
        out += pad(p)
    size = max(1 + len(out) // SECTOR, s.ifo_sectors)
    if s.ifo_sectors and size > s.ifo_sectors:
        raise DiscError("The disc's tables came out bigger than the room kept for them.")
    menu_len = s.menu_video.total if s.menus else 0
    struct.pack_into(">I", m, 28, size - 1)
    if s.menus:
        struct.pack_into(">I", m, 0xC0, size)
        m[0x100:0x200] = _streams(s.tv, s.wide, s.menu_sound, 1)
    struct.pack_into(">I", m, 0xC4, size + menu_len)
    m[0x200:0x300] = _streams(s.tv, s.wide, s.sound, 0, s.width)
    struct.pack_into(">I", m, 12, 2 * size + menu_len + s.movie.total - 1)
    return pad(bytes(m) + out, size * SECTOR)


def video_ts_ifo(s: TitleSet, sectors: int, vts_start: int) -> bytes:
    """The disc's own table: which titles there are, and what happens when it's put in."""
    m = bytearray(SECTOR)
    m[:12] = b"DVDVIDEO-VMG"
    m[0x21], m[0x27], m[0x29], m[0x2A] = 0x11, 1, 1, 1
    struct.pack_into(">H", m, 0x3E, 1)
    m[0x40:0x60] = b"LAZY MIXTAPE MAKER".ljust(32, b"\0")
    m[0x86] = 4
    titles = b"".join(struct.pack(">BBHHBBI", 0x3C, 1, len(c), 0, 1, k + 1, vts_start) for k, c in enumerate(s.titles))
    parts = [(0xC4, struct.pack(">HHI", len(s.titles), 0, 8 + len(titles) - 1) + titles)]
    # the "top menu" key goes to the title set's menu, by way of a chain without a picture
    if s.menus:
        parts.append((0xC8, _menus([(0x82, _pgc(None, [], s.tv, pre=[note(1), MAIN_MENU]))], 0x80)))
    vts = vts_ifo(s)
    copy = struct.pack(">I", 0x307) + vts[0x22:0x26] + vts[0x100:0x400]
    parts.append((0xD0, struct.pack(">HHII", 1, 0, 12 + len(copy) - 1, 12) + copy))
    if s.menus:
        parts += [(0xD8, _cell_addresses(None)), (0xDC, _vobu_addresses(None))]
    # what happens first
    m[0x407] = 0xC0 if s.tv is NTSC else 0x40
    struct.pack_into(">H", m, 0x400 + 228, 236)
    first = [note(1), MAIN_MENU] if s.menus else [bytes([0x30, 0x02, 0, 0, 0, 1, 0, 0])]
    table = struct.pack(">HHHH", len(first), 0, 0, 7 + 8 * len(first)) + b"".join(first)
    m[0x400 + 236:0x400 + 236 + len(table)] = table
    struct.pack_into(">I", m, 0x80, 0x400 + 236 + len(table) - 1)
    out = b""
    for at, p in parts:
        struct.pack_into(">I", m, at, 1 + len(out) // SECTOR)
        out += pad(p)
    size = 1 + len(out) // SECTOR
    if size > sectors:
        raise DiscError("The disc's first table is bigger than the room kept for it.")
    struct.pack_into(">I", m, 0x1C, sectors - 1)
    struct.pack_into(">I", m, 0x0C, 2 * sectors - 1)
    return pad(bytes(m) + out, sectors * SECTOR)


def ifo_room(frames: int, songs: int, titles: int, pages: int, menu_vobus: int, tv: TV) -> int:
    """How many sectors the title set's .IFO will take, at most (it comes before the video, so room is kept)."""
    vobus = frames // tv.least + songs + 2
    secs = int(frames / tv.fps) + 1
    size = [8 + 4 * titles + 4 * songs,                           # chapters
            8 + titles * (8 + 236 + 40 + 2) + songs * 30,         # titles
            24 + pages * (8 + 236 + 40 + 30),                     # menus
            8 + titles * (8 + 4 * min(2048, secs + 1)),           # where each second is
            8 + 12 * pages, 4 + 4 * menu_vobus, 8 + 12 * songs, 4 + 4 * vobus]
    return max(16, 1 + sum(blocks(x) for x in size) + 1)


def split_titles(songs: int) -> list[int]:
    """How many chapters each title gets: 99 at most, and about the same in each."""
    n = -(-songs // MAX_CHAPTERS)
    return [songs * (k + 1) // n - songs * k // n for k in range(n)]


def chapter_frames(times: list[float], total: float, tv: TV) -> list[int]:
    """The frame each chapter starts at: as near its time as it can be, when a full picture can only come 12 to 15
    frames (10 to 12 in PAL) after the last (at most a fifth of a second off)."""
    out, end = [0], int(round(total * tv.fps))
    for t in times[1:]:
        want = int(round(t * tv.fps))
        d = max(want - out[-1], tv.gop)
        r = d % tv.gop
        if 0 < r < tv.least:
            d += -r if r <= tv.least - r and d - r >= tv.gop else tv.least - r
        f = out[-1] + d
        if f > end - tv.gop:
            break
        out.append(f)
    return out
