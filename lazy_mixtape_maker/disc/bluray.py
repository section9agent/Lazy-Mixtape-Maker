"""Blu-ray (the "BDMV" kind that every player knows): playlists, chapters and menus around H.264 video from ffmpeg.

  Mux             ffmpeg's packets, put in the order and at the times a Blu-ray player reads them, with a clock,
                  the tables between them and, for the menu, its graphics. Notes where playing can start.
  graphics        the menu's pages: buttons as pictures of up to 255 colours, and the commands behind them
  clip_info, playlist, index, movie_objects      the files that say what's on the disc

The menu is one clip that plays over and over, with all its pages laid over it, so going from page to page is instant.
Two numbers are remembered in the player: the chapter to play next (register 0) and the menu page (register 1)."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

import numpy as np

from .udf import DiscError

PMT, SIT, PCR, VIDEO, AUDIO, GRAPHICS = 0x100, 0x1F, 0x1001, 0x1011, 0x1100, 0x1400
PACKET = 192
UNIT = 32                            # packets that belong together (6144 bytes)
TICKS = 27_000_000                   # the clock's ticks per second
STEP = 846                           # the least there can be between two packets (48 Mbit/s)
BUFFER = 30_000_000                  # bits of video that a player holds
VIDEO_STEP = 967                     # between two packets of video (42 Mbit/s)
SOUND_EARLY = TICKS // 10            # sound arrives this long before it's heard
MAX_CHAPTERS = 999
MAX_OBJECTS = 15_500_000             # bytes of pictures a player can hold for a menu (16 MB, and a little less)

# (width, height, frames per second as a fraction, how it's shown) -> the codes for size and rate
FORMATS = {
    "1080i60": (1920, 1080, (30000, 1001), 4, 4), "1080p24": (1920, 1080, (24000, 1001), 6, 1),
    "720p60": (1280, 720, (60000, 1001), 5, 7), "1080i50": (1920, 1080, (25, 1), 4, 3), "720p50": (1280, 720, (50, 1), 5, 6),
}


@dataclass(frozen=True)
class Format:
    name: str

    @property
    def size(self) -> tuple[int, int]:
        return FORMATS[self.name][:2]

    @property
    def rate(self) -> tuple[int, int]:
        return FORMATS[self.name][2]

    @property
    def fps(self) -> float:
        return self.rate[0] / self.rate[1]

    @property
    def codes(self) -> tuple[int, int]:
        return FORMATS[self.name][3:]

    @property
    def interlaced(self) -> bool:
        """Stored as fields, though every frame is a whole picture (30 or 25 whole frames a second aren't allowed)."""
        return "i" in self.name


@dataclass(frozen=True)
class Sound:
    """Uncompressed stereo sound."""
    bits: int = 16


# ------------------------------------------------------------------ transport packets
def _crc_table() -> list[int]:
    t = []
    for n in range(256):
        c = n << 24
        for _ in range(8):
            c = (c << 1 ^ 0x04C11DB7) & 0xFFFFFFFF if c & 0x80000000 else c << 1
        t.append(c)
    return t


_CRC = _crc_table()


def _crc(b: bytes) -> bytes:
    c = 0xFFFFFFFF
    for x in b:
        c = (c << 8 & 0xFFFFFFFF) ^ _CRC[c >> 24 ^ x]
    return struct.pack(">I", c)


def _section(pid: int, table: int, body: bytes, private: bool = False) -> bytes:
    """A table in a packet of its own (without the arrival time in front)."""
    n = len(body) + 4
    s = bytes([table]) + struct.pack(">H", (0xF000 if private else 0xB000) | n) + body
    p = struct.pack(">BHB", 0x47, 0x4000 | pid, 0x10) + b"\0" + s + _crc(s)
    assert len(p) <= 188
    return p.ljust(188, b"\xff")


def _tables(fmt: Format, sound: Sound, graphics: bool) -> list[bytes]:
    f, r = fmt.codes
    hdmv = b"\x05\x08HDMV\xff"
    streams = [(0x1B, VIDEO, hdmv + bytes([0x1B, f << 4 | r, 0x3F])),
               (0x80, AUDIO, hdmv + bytes([0x80, 0x31, (sound.bits - 12) << 4 | 0x3F]))]
    if graphics:
        streams.append((0x91, GRAPHICS, b""))
    pat = _section(0, 0x00, struct.pack(">HBBBHHHH", 1, 0xC1, 0, 0, 0, 0xE000 | SIT, 1, 0xE000 | PMT))
    info = b"\x05\x04HDMV\x88\x04\x0f\xff\xfc\xfc"
    pmt = struct.pack(">HBBBHH", 1, 0xC1, 0, 0, 0xE000 | PCR, 0xF000 | len(info)) + info
    for kind, pid, about in streams:
        pmt += struct.pack(">BHH", kind, 0xE000 | pid, 0xF000 | len(about)) + about
    sit = struct.pack(">HBBBH", 0xFFFF, 0xC1, 0, 0, 0xF00A) + b"\x63\x08\xc1\xd4\xc0\xff\xff\xff\xff\xff" + b"\0\1\x80\0"
    return [pat, _section(PMT, 0x02, pmt), _section(SIT, 0x7F, sit, private=True)]


def _stamp(t: int, mark: int) -> bytes:
    return bytes([mark << 4 | (t >> 29 & 0xE) | 1, t >> 22 & 0xFF, (t >> 14 & 0xFE) | 1, t >> 7 & 0xFF, (t << 1 & 0xFE) | 1])


def _packets(pid: int, pes: bytes, count: int) -> np.ndarray:
    """A piece of a stream, cut into packets (with room for the arrival time in front)."""
    n = -(-len(pes) // 184)
    out = np.full((n, PACKET), 0xFF, np.uint8)
    out[:, 4] = 0x47
    out[:, 5], out[:, 6] = pid >> 8, pid & 0xFF
    out[0, 5] |= 0x40
    out[:, 7] = 0x10 | (np.arange(count, count + n) & 15)
    full = len(pes) // 184
    d = np.frombuffer(pes, np.uint8)
    out[:full, 8:] = d[:full * 184].reshape(-1, 184)
    left = len(pes) - full * 184
    if left:                                                      # the last one is filled up in front
        gap = 184 - left
        out[-1, 7] |= 0x20
        out[-1, 8] = gap - 1
        if gap > 1:
            out[-1, 9] = 0
        out[-1, PACKET - left:] = d[full * 184:]
    return out


# ------------------------------------------------------------------ putting the streams together
def _pid(p: np.ndarray) -> np.ndarray:
    return (p[:, 5].astype(np.int64) & 0x1F) << 8 | p[:, 6]


def _times(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(shown, decoded) at, in 1/90000 s, from packets that each start a piece of a stream."""
    af = np.where(p[:, 7] & 0x20 > 0, 1 + p[:, 8].astype(np.int64), 0)
    row = np.arange(len(p))
    at = 8 + af + 9
    b = p[row[:, None], at[:, None] + np.arange(10)].astype(np.int64)

    def value(b):
        return (b[:, 0] >> 1 & 7) << 30 | b[:, 1] << 22 | (b[:, 2] >> 1) << 15 | b[:, 3] << 7 | b[:, 4] >> 1
    pts = value(b)
    both = p[row, at - 2] & 0x40 > 0
    return pts, np.where(both, value(b[:, 5:]), pts)


@dataclass
class _Pending:
    """Packets of one stream that are waiting for their time."""
    packets: np.ndarray = field(default_factory=lambda: np.empty((0, PACKET), np.uint8))
    time: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))
    entry: np.ndarray = field(default_factory=lambda: np.empty(0, np.int64))     # shown at, where playing can start; else -1

    def add(self, packets, time, entry=None):
        self.packets = np.concatenate([self.packets, packets])
        self.time = np.concatenate([self.time, time])
        self.entry = np.concatenate([self.entry, np.full(len(time), -1, np.int64) if entry is None else entry])


class Mux:
    """feed(ffmpeg's packets) -> packets as they go on the disc.

    Each picture is sent so that it's there when it's needed and never sooner than a player has room for it (which the
    encoder made sure of: vbv-bufsize BUFFER). Sound comes a tenth of a second early."""

    def __init__(self, fmt: Format, sound: Sound, graphics=None):
        self.fmt, self.sound = fmt, sound
        self.graphics = graphics                                  # a function: (from when, first picture) -> (packets, times)
        self.tables = _tables(fmt, sound, graphics is not None)
        self.lead = round(BUFFER / (184 * 8) * VIDEO_STEP)        # how long before it's needed a picture may be sent
        self.count = 0                                            # packets so far
        self.entries: list[tuple[int, int, int]] = []             # (shown at, packet, packets until the picture's all there)
        self.first: int | None = None                             # the first picture's time
        self.last = 0                                             # the end of the last one
        self.pictures = 0
        self._rest = b""
        self._video = np.empty((0, PACKET), np.uint8)             # the picture, and the sound, that are still coming in
        self._audio = np.empty((0, PACKET), np.uint8)
        self._wait = _Pending()
        self._seen = 0                                            # video packets that were given a time
        self._level = -(1 << 62)
        self._clock = -(1 << 62)                                  # when the last packet went out
        self._due = 0                                             # when the clock, and the tables, are to be sent next
        self._due_tables = 0
        self._cc = 0
        self._open: tuple[int, int] | None = None                 # a starting point whose picture hasn't all gone out
        self._until = [0, 0]                                      # nothing that's still to come goes out before this

    def feed(self, data: bytes) -> bytes:
        data = self._rest + data if self._rest else data
        n = len(data) // PACKET * PACKET
        self._rest = data[n:]
        p = np.frombuffer(data, np.uint8, n).reshape(-1, PACKET)
        if len(p) and not (p[:, 4] == 0x47).all():
            raise DiscError("ffmpeg's video isn't in the packets it should be in.")
        pid = _pid(p)
        self._pictures(p[pid == VIDEO])
        self._sounds(p[pid == AUDIO])
        if self.first is None or min(self._until) <= 0:
            return b""
        return self._send(min(self._until))

    def finish(self) -> bytes:
        self._pictures(None)
        self._sounds(None)
        if self.first is None:
            raise DiscError("There's no picture in the video.")
        out = self._send(1 << 62)
        gap = -self.count % UNIT
        if gap:                                                   # (empty packets, to make the last unit full)
            fill = np.full((gap, PACKET), 0xFF, np.uint8)
            fill[:, 4:8] = (0x47, 0x1F, 0xFF, 0x10)
            t = self._clock + STEP * np.arange(1, gap + 1)
            _arrive(fill, t)
            self._clock = int(t[-1])
            self.count += gap
            out += fill.tobytes()
        self._close_entry()
        return out

    def _whole(self, held: np.ndarray, new: np.ndarray | None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """-> (packets of whole pieces, where each starts, what's left)"""
        p = held if new is None else np.concatenate([held, new])
        start = np.flatnonzero(p[:, 5] & 0x40)
        cut = len(p) if new is None else int(start[-1]) if len(start) else 0
        return p[:cut], start[start < cut], p[cut:]

    def _pictures(self, new) -> None:
        p, start, self._video = self._whole(self._video, new)
        if not len(start):
            return
        p = p.copy()
        k = np.flatnonzero((p[:, 7] & 0x20 > 0) & (p[:, 8] > 0))
        k = k[p[k, 9] & 0x10 > 0]                                 # the clock goes in packets of its own
        p[k, 9] &= 0xEF
        p[k, 10:16] = 0xFF
        shown, needed = _times(p[start])
        whole = np.flatnonzero((p[start, 7] & 0x20 > 0) & (p[start, 8] > 0) & (p[start, 9] & 0x40 > 0))
        size = np.diff(np.append(start, len(p)))
        if self.first is None:
            self.first = int(shown[0])
            if needed[0] * 300 - self.lead < STEP * 8:
                raise DiscError("ffmpeg started the video's clock too early.")
        level = np.maximum.accumulate(np.maximum(needed * 300 - self.lead - (self._seen + start) * VIDEO_STEP, self._level))
        self._level = int(level[-1])
        t = np.repeat(level, size) + (self._seen + np.arange(len(p))) * VIDEO_STEP
        entry = np.full(len(p), -1, np.int64)
        entry[start] = -2                                         # (-2: another picture starts)
        entry[start[whole]] = shown[whole]
        self._wait.add(p, t, entry)
        self._seen += len(p)
        self.pictures += len(start)
        self.last = max(self.last, int(shown.max()) + round(90000 / self.fmt.fps))
        self._until[0] = int(needed[-1]) * 300 - self.lead
        if new is None:
            self._until[0] = 1 << 62

    def _sounds(self, new) -> None:
        p, start, self._audio = self._whole(self._audio, new)
        if len(start):
            shown, _ = _times(p[start])
            size = np.diff(np.append(start, len(p)))
            gap = np.minimum(20000, 120000 // size)               # (a piece is 5 ms of sound, 135,000 ticks)
            t = np.repeat(shown * 300 - SOUND_EARLY, size) + (np.arange(len(p)) - np.repeat(start, size)) * np.repeat(gap, size)
            self._wait.add(p, t)
            self._until[1] = int(shown[-1]) * 300 - SOUND_EARLY
        if new is None:
            self._until[1] = 1 << 62

    def _send(self, until: int) -> bytes:
        w = self._wait
        if self._due == 0:                                        # the very start: the tables, then the clock
            self._due_tables = int(w.time.min()) - 5 * STEP
            self._due = self._due_tables + 3 * STEP
            if self.graphics is not None:
                packets, t = self.graphics(self._due + 2 * STEP, self.first)
                w.add(packets, t)
        ready = w.time < until
        t, p, entry = w.time[ready], w.packets[ready], w.entry[ready]
        self._wait = _Pending(w.packets[~ready], w.time[~ready], w.entry[~ready])
        if not len(t):
            return b""
        end = min(until, int(t.max()) + 1)
        extra, when = [], []
        while self._due_tables < end:
            for k, table in enumerate(self.tables):
                b = bytearray(b"\0\0\0\0" + table)
                b[7] |= self._cc & 15
                extra.append(bytes(b))
                when.append(self._due_tables + k * STEP)
            self._cc += 1
            self._due_tables += TICKS * 9 // 100
        clocks = np.arange(self._due, end, TICKS // 25)
        self._due += len(clocks) * (TICKS // 25)
        c = np.full((len(clocks), PACKET), 0xFF, np.uint8)
        c[:, 4:10] = (0x47, PCR >> 8, PCR & 0xFF, 0x20, 183, 0x10)
        e = np.frombuffer(b"".join(extra), np.uint8).reshape(-1, PACKET)
        times = np.concatenate([np.array(when, np.int64), clocks, t])
        order = np.argsort(times, kind="stable")
        i = np.arange(len(times)) * STEP
        times = np.maximum(np.maximum.accumulate(times[order] - i), self._clock + STEP) + i
        out = np.concatenate([e, c, p])[order]
        entry = np.concatenate([np.full(len(e) + len(c), -1, np.int64), entry])[order]
        self._clock = int(times[-1])
        _arrive(out, times)
        k = np.flatnonzero((out[:, 5] == PCR >> 8) & (out[:, 6] == PCR & 0xFF))
        base, ext = times[k] // 300, times[k] % 300
        out[k, 10], out[k, 11], out[k, 12], out[k, 13] = base >> 25 & 0xFF, base >> 17 & 0xFF, base >> 9 & 0xFF, base >> 1 & 0xFF
        out[k, 14], out[k, 15] = (base & 1) << 7 | 0x7E | ext >> 8, ext & 0xFF
        for k in np.flatnonzero(entry != -1).tolist():
            self._close_entry(self.count + k)
            if entry[k] >= 0:
                self._open = (int(entry[k]), self.count + k)
        self.count += len(out)
        return out.tobytes()

    def _close_entry(self, at: int | None = None) -> None:
        if self._open is not None:
            self.entries.append((*self._open, (self.count if at is None else at) - self._open[1]))
            self._open = None


def _arrive(p: np.ndarray, t: np.ndarray) -> None:
    t = t & 0x3FFFFFFF
    p[:, 0], p[:, 1], p[:, 2], p[:, 3] = t >> 24, t >> 16 & 0xFF, t >> 8 & 0xFF, t & 0xFF


# ------------------------------------------------------------------ the menu's graphics
@dataclass
class Button:
    """A button: pictures (h, w) of palette numbers (0: see-through), and what it does."""
    ident: int
    x: int
    y: int
    normal: np.ndarray | None
    chosen: np.ndarray | None = None               # (None: as it is normally)
    pressed: np.ndarray | None = None
    commands: list[bytes] = field(default_factory=list)
    up: int | None = None
    down: int | None = None
    left: int | None = None
    right: int | None = None
    number: int | None = None                      # chosen with the number keys
    at_once: bool = False                          # pressed as soon as it's chosen


@dataclass
class Page:
    ident: int
    buttons: list[Button]
    palette: int = 0
    first: int = 0                                 # the button that's chosen to begin with


def run_lengths(img: np.ndarray) -> bytes:
    """A picture's lines, with runs of the same colour made short."""
    out = bytearray()
    for row in img:
        cut = np.flatnonzero(np.diff(row)) + 1
        starts = np.concatenate([[0], cut])
        for c, n in zip(row[starts].tolist(), np.diff(np.append(starts, len(row))).tolist()):
            while n:
                q = min(n, 0x3FFF)
                if c == 0:
                    out += bytes([0, q]) if q < 64 else bytes([0, 0x40 | q >> 8, q & 0xFF])
                elif q < 4:
                    out += bytes([c]) * q
                else:
                    out += bytes([0, 0x80 | q, c]) if q < 64 else bytes([0, 0xC0 | q >> 8, q & 0xFF, c])
                n -= q
        out += b"\0\0"
    return bytes(out)


def _segments(kind: int, body: bytes) -> bytes:
    return struct.pack(">BH", kind, len(body)) + body


def graphics(pages: list[Page], palettes: list[np.ndarray], fmt: Format):
    """The menu's graphics stream. palettes: (n, 4) of Y, Cr, Cb and how solid (0-255), for the numbers from 0.
    -> a function for Mux."""
    pictures: dict[int, tuple[int, np.ndarray]] = {}

    def ref(img) -> int:
        if img is None:
            return 0xFFFF
        if id(img) not in pictures:
            pictures[id(img)] = (len(pictures), img)
        return pictures[id(img)][0]
    body = b"\0" + bytes(10) + bytes(3) + bytes([len(pages)])
    for p in pages:
        body += (bytes([p.ident, 0]) + bytes(8) + bytes(4) + b"\0" + struct.pack(">HHBB", p.first, 0xFFFF, p.palette, len(p.buttons)))
        for b in p.buttons:
            me = b.ident
            n, c = ref(b.normal), ref(b.normal if b.chosen is None else b.chosen)
            a = ref(b.pressed) if b.pressed is not None else c
            to = [me if x is None else x for x in (b.up, b.down, b.left, b.right)]
            body += struct.pack(">HB", me, 1) + struct.pack(">HHBHH", me, 0xFFFF if b.number is None else b.number, 0x80 if b.at_once else 0, b.x, b.y)
            body += struct.pack(">4H", *to) + struct.pack(">HHB", n, n, 0) + struct.pack(">BHHB", 0xFF, c, c, 0)
            body += struct.pack(">BHHH", 0xFF, a, a, len(b.commands)) + b"".join(b.commands)
    size = sum(img.size for _, img in pictures.values())
    if size > MAX_OBJECTS or len(pictures) > 4000:
        raise DiscError(f"The menu's pictures take {size / 1e6:.1f} MB, more than a player can hold.")
    w, h = fmt.size
    about = struct.pack(">HHBHB", w, h, fmt.codes[1] << 4, 0, 0x80)
    data = struct.pack(">I", len(body))[1:] + body
    segments = []                                                 # (kind, bytes, seconds it takes to unpack)
    for at in range(0, len(data), 65000):
        piece = data[at:at + 65000]
        segments.append(("page", _segments(0x18, about + bytes([(0x80 if at == 0 else 0) | (0x40 if at + 65000 >= len(data) else 0)]) + piece), 0))
    for k, p in enumerate(palettes):
        segments.append(("palette", _segments(0x14, bytes([k, 0]) + b"".join(bytes([j, *e]) for j, e in enumerate(p.tolist()))), 0))
    for ident, img in sorted(pictures.values(), key=lambda x: x[0]):
        rows = struct.pack(">HH", img.shape[1], img.shape[0]) + run_lengths(img)
        data = struct.pack(">I", len(rows))[1:] + rows
        for at in range(0, len(data), 65500):
            last = at + 65500 >= len(data)
            segments.append(("object", _segments(0x15, struct.pack(">HBB", ident, 0, (0x80 if at == 0 else 0) | (0x40 if last else 0))
                                                 + data[at:at + 65500]), img.size / 16e6 if last else 0))
    segments.append(("end", _segments(0x80, b""), 0))

    def schedule(start: int, shown: int) -> tuple[np.ndarray, np.ndarray]:
        """When each piece arrives and is unpacked: the buttons appear when all of it is there. (Nothing is timed before
        the first picture, or a player takes it for something left over from before. Until then it waits, 1 MB at most.)"""
        step = round(188 * 8 / 9e6 * TICKS)                       # 9 Mbit/s
        t, done, plan = start, shown + 3000, []
        for kind, seg, takes in segments:
            n = -(-(len(seg) + 19) // 184)
            t += n * step
            begin = max(done, t // 300 + 900)
            done = begin + int(np.ceil(takes * 90000))
            plan.append((kind, seg, begin, done, n))
        ready = done + 6000
        packets, times, count, t = [], [], 0, start
        for kind, seg, begin, done, n in plan:
            pts, dts = (ready, begin) if kind == "page" else (done, begin) if kind == "object" else (done, None)
            head = _stamp(pts, 3) + _stamp(dts, 1) if dts is not None and dts != pts else _stamp(pts, 2)
            pes = b"\0\0\1\xbd" + struct.pack(">H", 3 + len(head) + len(seg)) + bytes([0x84, 0xC0 if len(head) > 5 else 0x80, len(head)]) + head + seg
            k = _packets(GRAPHICS, pes, count)
            packets.append(k)
            times.append(t + np.arange(len(k)) * step)
            count += len(k)
            t += n * step
        return np.concatenate(packets), np.concatenate(times).astype(np.int64)
    return schedule


# ------------------------------------------------------------------ commands
def _command(n_operands: int, group: int, sub: int, imm1: bool = False, imm2: bool = False, branch: int = 0, compare: int = 0, set_: int = 0,
             a: int = 0, b: int = 0) -> bytes:
    return struct.pack(">BBBBII", n_operands << 5 | group << 3 | sub, imm1 << 7 | imm2 << 6 | branch, compare, set_, a, b)


def remember(register: int, value: int) -> bytes:
    return _command(2, 2, 0, imm2=True, set_=1, a=register, b=value)


def copy(register: int, other: int) -> bytes:
    return _command(2, 2, 0, set_=1, a=register, b=other)


def if_equal(register: int, value: int) -> bytes:
    """Do the next command only if it is."""
    return _command(2, 1, 0, imm2=True, compare=2, a=register, b=value)


def to_title(n: int) -> bytes:
    return _command(1, 0, 1, imm1=True, branch=1, a=n)


def to_page(page: int, button: int | None = None) -> bytes:
    return _command(2, 2, 1, imm1=True, imm2=True, set_=3, a=0 if button is None else 0x80000000 | button, b=0x80000000 | page)


def play(playlist: int) -> bytes:
    return _command(1, 0, 2, imm1=True, a=playlist)


def play_from(playlist: int, register: int) -> bytes:
    """Play from the chapter that's noted in the register."""
    return _command(2, 0, 2, imm1=True, branch=2, a=playlist, b=register)


def go_to(command: int) -> bytes:
    return _command(1, 0, 0, imm1=True, branch=1, a=command)


CHAPTER, PAGE = 0, 1                 # the registers


def movie_objects(movie: int, menu: int | None) -> bytes:
    """What the disc does when it's put in, for the menu key, and to play the mix."""
    start = [remember(CHAPTER, 0), remember(PAGE, 1), to_title(0 if menu is not None else 1)]
    top = [remember(PAGE, 1), play(menu), go_to(1)] if menu is not None else [to_title(1)]
    mix = [copy(2, CHAPTER), remember(CHAPTER, 0), play_from(movie, 2), to_title(0) if menu is not None else _command(0, 0, 0, branch=2)]
    body = b""
    for flags, commands in ((0x8000, start), (0x8000, top), (0x8000, mix)):
        body += struct.pack(">HH", flags, len(commands)) + b"".join(commands)
    body = bytes(4) + struct.pack(">H", 3) + body
    return b"MOBJ0200" + bytes(32) + struct.pack(">I", len(body)) + body


def index(menu: bool) -> bytes:
    what = lambda kind, n: struct.pack(">I", 0x40000000) + struct.pack(">HHI", kind << 14, n, 0)  # noqa: E731
    body = what(1, 0) + (what(1, 1) if menu else what(1, 0xFFFF)) + struct.pack(">H", 1) + what(0, 2)
    app = struct.pack(">I", 34) + bytes(34)
    return b"INDX0200" + struct.pack(">II", 78, 0) + bytes(24) + app + struct.pack(">I", len(body)) + body


# ------------------------------------------------------------------ clips and playlists
def _coding(kind: int, fmt: Format, sound: Sound) -> bytes:
    f, r = fmt.codes
    isrc = b"0" * 12
    if kind == 0x1B:
        b = bytes([kind, f << 4 | r, 0x30, 0, 0]) + isrc
    elif kind == 0x80:
        b = bytes([kind, 0x31]) + b"eng" + isrc
    else:
        b = bytes([kind]) + b"eng" + b"\0" + isrc
    b += bytes(4)
    return bytes([len(b)]) + b


def clip_info(m: Mux) -> bytes:
    """What's in a clip, and where playing can start in it."""
    graphics_ = m.graphics is not None
    info = (bytes(2) + bytes([1, 1]) + bytes(4) + struct.pack(">II", 6_000_000, m.count) + bytes(128)
            + struct.pack(">H", 30) + b"\x80HDMV" + bytes(25))
    info = struct.pack(">I", len(info)) + info
    seq = bytes([0, 1]) + struct.pack(">IBB", 0, 1, 0) + struct.pack(">HIII", PCR, 0, m.first // 2, m.last // 2)
    seq = struct.pack(">I", len(seq)) + seq
    kinds = [(VIDEO, 0x1B), (AUDIO, 0x80)] + ([(GRAPHICS, 0x91)] if graphics_ else [])
    prog = bytes([0, 1]) + struct.pack(">IHBB", 0, PMT, len(kinds), 0)
    for pid, kind in kinds:
        prog += struct.pack(">H", pid) + _coding(kind, m.fmt, m.sound)
    prog = struct.pack(">I", len(prog)) + prog
    fine, coarse, before = b"", [], None
    for k, (pts, at, size) in enumerate(m.entries):
        key = (pts >> 19, at >> 17)
        if key != before:
            coarse.append((k, pts >> 19, at))
            before = key
        size *= PACKET
        code = 1 + sum(size >= x for x in (131072, 262144, 393216, 589824, 917504, 1310720))
        fine += struct.pack(">I", code << 28 | (pts >> 9 & 0x7FF) << 17 | at & 0x1FFFF)
    table = struct.pack(">I", 4 + 8 * len(coarse)) + b"".join(struct.pack(">II", k << 14 | c, at) for k, c, at in coarse) + fine
    # one stream: its number, 10 spare bits, 4 for the kind, 16 and 18 for the counts, and where its table is
    bits = VIDEO << 48 | 1 << 34 | len(coarse) << 18 | len(m.entries)
    cpi = struct.pack(">H", 1) + bytes([0, 1]) + bits.to_bytes(8, "big") + struct.pack(">I", 14) + table
    cpi = struct.pack(">I", len(cpi)) + cpi
    out, at = b"", []
    for part in (info, seq, prog, cpi, bytes(4)):
        at.append(40 + len(out))
        out += part + bytes(-len(part) % 4)
    return b"HDMV0200" + struct.pack(">5I", at[1], at[2], at[3], at[4], 0) + bytes(12) + out


def playlist(clip: int, m: Mux, chapters: list[int], repeat: int = 1) -> bytes:
    """chapters: the frames they start at."""
    fmt = m.fmt
    f, r = fmt.codes
    start, end = m.first // 2, m.last // 2

    def stream(pid, about):
        about += bytes(max(0, 5 - len(about)))
        return bytes([9, 1]) + struct.pack(">H", pid) + bytes(6) + bytes([len(about)]) + about
    menu = m.graphics is not None
    streams = (stream(VIDEO, bytes([0x1B, f << 4 | r])) + stream(AUDIO, bytes([0x80, 0x31]) + b"eng")
               + (stream(GRAPHICS, b"\x91eng") if menu else b""))
    stn = bytes(2) + bytes([1, 1, 0, 1 if menu else 0, 0, 0, 0, 0]) + bytes(4) + streams
    items = b""
    for k in range(repeat):
        item = (f"{clip:05d}M2TS".encode() + bytes([0, 1 if k == 0 else 5]) + b"\0" + struct.pack(">II", start, end) + bytes(8) + bytes(4)
                + struct.pack(">H", len(stn)) + stn)
        items += struct.pack(">H", len(item)) + item
    app = b"\0\1" + bytes(2) + bytes(8) + b"\x40\0"
    app = struct.pack(">I", len(app)) + app
    lst = bytes(2) + struct.pack(">HH", repeat, 0) + items
    lst = struct.pack(">I", len(lst)) + lst
    lst += bytes(len(lst) % 2)
    marks = struct.pack(">H", len(chapters))
    for n in chapters:
        t = m.first + n * 90000 * fmt.rate[1] / fmt.rate[0]
        # (never before the picture it's for: a player looks back from the mark to where it can start)
        marks += struct.pack(">BBHIHI", 0, 1, 0, start if n == 0 else int(np.ceil(t / 2 - 1e-6)), 0xFFFF, 0)
    marks = struct.pack(">I", len(marks)) + marks
    a = 40 + len(app)
    return b"MPLS0200" + struct.pack(">III", a, a + len(lst), 0) + bytes(20) + app + lst + marks


def about_disc(name: str, pictures: list[tuple[str, int, int]] = ()) -> bytes:
    """The disc's name, for players that show it."""
    from xml.sax.saxutils import escape, quoteattr
    thumbs = "".join(f"<di:thumbnail href={quoteattr(n)} size=\"{w}x{h}\"/>" for n, w, h in pictures)
    return ('<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n'
            '<disclib xmlns="urn:BDA:bdmv;disclib" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
            '<di:discinfo xmlns:di="urn:BDA:bdmv;discinfo">\n'
            f"<di:title><di:name>{escape(name)}</di:name></di:title>\n<di:description>{thumbs}</di:description>\n<di:language>eng</di:language>\n"
            "</di:discinfo>\n</disclib>\n").encode("utf-8")
