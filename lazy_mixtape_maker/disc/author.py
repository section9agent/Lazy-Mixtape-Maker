"""Making a disc of the mix: its video with a chapter for every song, and menus, in one .iso.

    plan_disc(...)   how good the picture can be for a mix of this length on a disc of this size
    make_disc(...)   makes it

The video goes straight into the image as it's rendered, so nothing but the mix's sound is kept beside it."""
from __future__ import annotations

import math
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from .. import audio_io, songclock
from ..analysis import SongAnalysis
from ..audio_io import SR
from ..cue import tracklist
from ..plan import MixPlan, timeline
from ..video import (AudioTexture, Cancelled, FrameComposer, GLRenderer, TimeLeft, VideoSettings, VideoSource, _Encoder, build_mix_segments,
                     resolve_assignments, work_folder)
from ..visuals import BUILTIN, Shader, ShaderLibrary
from . import bluray, dvd, menus
from .udf import SECTOR, DiscError, DiscImage

GB = 1_000_000_000
KINDS = {"dvd": "DVD", "bluray": "Blu-ray"}
# what fits on a blank disc: (its name, bytes)
SIZES = {"dvd": {"4.7": ("4.7 GB", 2_295_104 * SECTOR), "8.5": ("8.5 GB (dual layer)", 4_171_712 * SECTOR)},
         "bluray": {"25": ("25 GB", 24_220_008_448), "50": ("50 GB (dual layer)", 48_440_016_896)}}
FULL = .97                                       # how full a disc is made at most
TVS = {"NTSC": "NTSC (the Americas, Japan)", "PAL": "PAL (Europe, Australia, most of Asia and Africa)"}
PICTURES = {"1080i60": "Full HD, 30 pictures a second", "1080p24": "Full HD, 24 pictures a second, like a film",
            "720p60": "HD, 60 pictures a second: the smoothest"}
FIRST_LAYER = 2_084_960                          # sectors that the first layer of a two-layer DVD can hold


@dataclass
class DiscSettings:
    kind: str = "dvd"
    size: str = "4.7"
    tv: str = "NTSC"
    picture: str = "1080i60"                     # (Blu-ray)
    menu: menus.Choice = field(default_factory=menus.Choice)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["menu"] = self.menu.to_dict()
        return d

    @classmethod
    def from_dict(cls, d: dict | None) -> "DiscSettings":
        d = dict(d or {})
        m = menus.Choice.from_dict(d.pop("menu", None))
        s = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__}, menu=m)
        if s.kind not in KINDS:
            s.kind = "dvd"
        if s.size not in SIZES[s.kind]:
            s.size = next(iter(SIZES[s.kind]))
        if s.tv not in TVS:
            s.tv = "NTSC"
        if s.picture not in PICTURES:
            s.picture = "1080i60"
        return s

    @property
    def capacity(self) -> int:
        return SIZES[self.kind][self.size][1]


def usual_tv() -> str:
    """The television system of the country this computer is set to."""
    try:
        from PySide6.QtCore import QLocale
        c = QLocale.system().name().split("_")[-1].upper()
    except Exception:  # noqa: BLE001
        return "NTSC"
    ntsc = "US CA MX JP KR TW PH CO VE PE EC BO CL CR CU DO GT HN NI PA PR SV BB BS BZ JM TT BM AW MM KH".split()
    return "NTSC" if c in ntsc or len(c) != 2 else "PAL"


# ------------------------------------------------------------------ how good it can be
@dataclass
class DiscPlan:
    settings: DiscSettings
    seconds: float
    songs: int
    rate: int = 0                                # the picture's bits per second, on average
    most: int = 0                                # ... and at most
    crf: float | None = None                     # (instead of an average: all the quality there is to be had)
    sound: str = "pcm"                           # pcm | ac3
    sound_rate: int = 0
    soft: tuple | None = None                    # made this small first, so that it doesn't fall into blocks
    menu_seconds: float = 20.0                   # how long a page of songs plays before it repeats (DVD)
    bytes: int = 0                               # about how big it'll be
    quality: str = "best"                        # best | good | fair | poor | long (it doesn't fit)

    @property
    def fits(self) -> bool:
        return self.quality != "long"


def film_rate(p: DiscPlan, room: float, seconds: float) -> None:
    """The picture's rate, for a film that may take this many bytes."""
    seconds = max(1.0, seconds)
    if p.settings.kind == "dvd":
        total = room * 8 / seconds * .985 - 40_000                # (2 KB packs, and the navigation in them)
        p.rate = int(max(300_000, min(p.most * .92, total - p.sound_rate)))
        return
    v = room * 8 / seconds * .955 - 330_000 - p.sound_rate        # (192 bytes for 184, and the clock and tables)
    if p.crf is not None:                                         # (never more than what fits)
        p.rate, p.most = 14_000_000, int(min(30_000_000, v))
    else:
        # The peaks are kept near the average, because then x264 holds the average all the way through. With more freedom
        # it only looks at the film as a whole: a long quiet mix with a busy last hour came out 30% too big.
        p.rate = int(max(800_000, v))
        p.most = int(min(30_000_000, p.rate * 1.4))


def plan_disc(s: DiscSettings, seconds: float, songs: int, pages: int = 0) -> DiscPlan:
    """pages: of the menu, if they've been laid out (long titles take more of them)."""
    p = DiscPlan(s, seconds, songs)
    room = s.capacity * FULL
    seconds = max(1.0, seconds)
    pages = pages or 1 + max(1, math.ceil(songs / (14 if songs > 45 else 9)))
    if s.kind == "dvd":
        p.menu_seconds = max(6.0, min(24.0, .04 * room * 8 / (pages * 5.5e6)))
        room -= pages * p.menu_seconds * 5.5e6 / 8 + 4e6
        total = room * 8 / seconds * .985 - 40_000                # (2 KB packs, and the navigation in them)
        if total >= 6_200_000:
            p.sound, p.sound_rate, p.most = "pcm", 1_536_000, 7_600_000
        else:
            p.sound = "ac3"
            p.sound_rate = next(r for least, r in ((3_600_000, 448_000), (2_600_000, 384_000), (1_900_000, 256_000), (0, 192_000)) if total >= least or not least)
            p.most = 8_000_000
        q = min(p.most * .92, total - p.sound_rate)
        film_rate(p, room, seconds)
        p.quality = "best" if q >= 5_500_000 else "good" if q >= 3_700_000 else "fair" if q >= 2_100_000 else "poor" if q >= 950_000 else "long"
        if q < 2_900_000:
            p.soft = (544, 480) if q >= 2_100_000 else (400, 360) if q >= 1_400_000 else (320, 240)
        p.bytes = int((p.rate + p.sound_rate + 40_000) * seconds / 8 * 1.015 + (s.capacity * FULL - room))
    else:
        room -= 90e6
        p.sound, p.sound_rate = "pcm", 2_304_000
        total = room * 8 / seconds * .955 - 330_000               # (192 bytes for 184, and the clock and tables)
        if total < 9_000_000:
            p.sound_rate = 1_536_000
        v = total - p.sound_rate
        p.crf = 17.0 if v >= 18_000_000 else None                 # room to spare: as good as it gets
        film_rate(p, room, seconds)
        p.quality = "best" if v >= 11_000_000 else "good" if v >= 5_000_000 else "fair" if v >= 3_000_000 else "poor" if v >= 1_700_000 else "long"
        p.bytes = int((p.rate + p.sound_rate + 330_000) * seconds / 8 / .955 + 90e6)
    return p


QUALITY = {"best": "Very good", "good": "Good", "fair": "Fair", "poor": "Soft", "long": "Too long"}


def usual_size(kind: str, seconds: float, songs: int, **k) -> str:
    """The smallest disc that the mix looks good on (or else the biggest there is)."""
    for size in SIZES[kind]:
        if plan_disc(DiscSettings(kind=kind, size=size, **k), seconds, songs).quality in ("best", "good"):
            return size
    return list(SIZES[kind])[-1]


def advice(p: DiscPlan) -> str:
    """What there is to say about how it'll look ("" when all's well)."""
    s = p.settings
    others = [SIZES[k][z][0].replace(" (dual layer)", "") + " " + KINDS[k] for k, z in (("dvd", "8.5"), ("bluray", "25"), ("bluray", "50"))
              if (k, z) != (s.kind, s.size) and SIZES[k][z][1] > s.capacity and plan_disc(DiscSettings(kind=k, size=z), p.seconds, p.songs).quality in ("best", "good")]
    better = f" It would look good on a {others[0]}." if others else ""
    if p.quality == "long":
        return "The mix is too long for this disc." + better
    if p.quality == "poor":
        return "This is a very long mix for this disc, so the picture will be soft, like a video tape." + better
    if p.quality == "fair":
        return "This is a long mix for this disc, so fine details will be a little soft." + better
    return ""


def fat32(folder) -> bool:
    """Is this folder on a drive that can't hold a file of 4 GB or more?"""
    try:
        folder = Path(folder).resolve()
        if sys.platform == "win32":
            import ctypes
            name = ctypes.create_unicode_buffer(64)
            ok = ctypes.windll.kernel32.GetVolumeInformationW(folder.anchor, None, 0, None, None, None, name, 64)
            return bool(ok) and name.value.upper() in ("FAT", "FAT32")
        if sys.platform == "darwin":
            out = subprocess.run(["mount"], capture_output=True, text=True, errors="replace", timeout=5).stdout
            rows = [(x.split(" on ", 1)[1].rsplit(" (", 1)) for x in out.splitlines() if " on " in x and " (" in x]
            rows = [(where, what.split(",")[0]) for where, what in rows]
        else:
            rows = [(x.split()[1].replace("\\040", " "), x.split()[2]) for x in Path("/proc/mounts").read_text().splitlines()]
        here = [r for r in rows if folder == Path(r[0]) or Path(r[0]) in folder.parents]
        return bool(here) and max(here, key=lambda r: len(r[0]))[1] in ("vfat", "msdos")
    except Exception:  # noqa: BLE001 - (it can't be told: then it's tried)
        return False


# ------------------------------------------------------------------ the menu's music
def song_for_menu(plan: MixPlan, lib: dict[str, SongAnalysis], wanted: int = 0) -> int:
    """Which song (from 0) plays in the menu: yours, or the one with the biggest chorus."""
    n = len(plan.tracks)
    if 1 <= wanted <= n:
        return wanted - 1

    def lift(k):
        secs = [s for s in lib[plan.tracks[k].song_id].sections or [] if s.label == "chorus"]
        return max((float(s.energy) for s in secs), default=0.0)
    return max(range(n), key=lambda k: (round(lift(k), 2), -k)) if n else 0


def menu_stretch(plan: MixPlan, lib: dict[str, SongAnalysis], k: int, longest: float = 34.0) -> tuple[float, float]:
    """-> (start, length) in the mix, in seconds: whole bars, from the start of the song's biggest chorus."""
    slot, t = timeline(plan)[k], plan.tracks[k]
    an = lib[t.song_id]
    lo, hi = (slot.start + slot.overlap_in) / SR, (slot.end - slot.overlap_out) / SR
    secs = sorted((s for s in an.sections or [] if s.label == "chorus"), key=lambda s: -float(s.energy))
    at = lo
    for s in secs:
        m = slot.mix_seconds(float(s.start))
        if lo <= m <= hi - 8:
            at = m
            break
    src = an.audio_start + 1.0
    bar = max(.8, slot.mix_seconds(src + an.bar_length) - slot.mix_seconds(src))
    best = min((8, 16, 4, 12, 2, 32), key=lambda n: (n * bar > longest, n * bar < 11, abs(n * bar - 22)))
    length = best * bar
    if at + length > hi:                                          # (whole bars earlier)
        at = max(0.0, at - math.ceil((at + length - hi) / bar) * bar)
    return at, length


def menu_music(c: menus.Choice, plan, lib, sound, frames_per_second: float, out: Path, longest: float = 34.0) -> tuple[np.ndarray, int]:
    """Makes the menu's sound, a loop with no seam. -> (the sound (2, n), how many frames of picture it lasts)"""
    if c.music == "none" or (c.music == "file" and not Path(c.music_file).is_file()):
        n = int(round(min(20.0, longest) * frames_per_second))
        x = np.zeros((2, int(round(n / frames_per_second * SR))), np.float32)
    else:
        if c.music == "file":
            x = audio_io.decode(c.music_file, SR, 2, duration=min(120.0, longest * 2.5))
            at, length = 0.0, min(longest, x.shape[1] / SR - .3)
            src = x
        else:
            k = song_for_menu(plan, lib, c.music_song)
            at, length = menu_stretch(plan, lib, k, longest)
            src = sound
        n = max(1, int(round(length * frames_per_second)))
        size, seam = int(round(n / frames_per_second * SR)), int(.045 * SR)
        a = int(round(at * SR))
        x = np.array(src[:, a:a + size + seam], np.float32)
        x = np.pad(x, ((0, 0), (0, max(0, size + seam - x.shape[1]))))
        w = np.sqrt(np.linspace(0, 1, seam, dtype=np.float32))    # what comes after the end fades into the start
        x[:, :seam] = x[:, :seam] * w + x[:, size:size + seam] * w[::-1]
        x = x[:, :size]
    audio_io.write_audio(out, x)
    return x, n


# ------------------------------------------------------------------ the menu's moving background
class Backdrop:
    """What moves behind the menu: frame(k) for k in 0..frames is one round of a loop (the last second melts into the
    first, for pictures that don't come back to where they began by themselves)."""

    def __init__(self, c: menus.Choice, size: tuple[int, int], fps: float, frames: int, music: np.ndarray | None, songs: int,
                 shader: Shader | None = None, clock=None, covers: list[str] | None = None, renderer: GLRenderer | None = None):
        self.c, self.size, self.fps, self.frames = c, size, fps, frames
        self.st = menus.STYLES[c.style]
        self.seconds = frames / fps
        self.clock, self.video, self.picture = clock, None, None
        self.wall: CoverWall | None = None
        self.shader = shader
        kind = self.st.backdrop
        self.melt = 0 if kind in ("shader", "covers") else min(frames // 3, int(round(fps * .8)))
        self._r = renderer
        self._own_renderer = False
        self._music = music
        if kind == "shader":
            folder = menus.assets()
            code = (folder / "common.glsl").read_text(encoding="utf-8") + (folder / f"{self.st.shader or self.st.key}.glsl").read_text(encoding="utf-8")
            self.shader = Shader(id="menu:" + self.st.key, name=self.st.name, source=f"#define LOOP {self.seconds:.5f}\n#define WIDE {int(songs > 45)}\n" + code)
        elif kind == "covers":
            self.wall = CoverWall(covers or [], size, self.seconds)
        elif kind == "own":
            if c.picture and audio_io.is_video_file(c.picture):
                self.video = VideoSource(c.picture, *size, loop=True, fit="fill")
            else:
                self.picture = OwnPicture(c.picture, size, self.seconds)
                self.melt = 0
        if kind in ("shader", "visual"):
            if self._r is None:
                self._r = GLRenderer(*size, AudioTexture(music), fps=fps)
                self._own_renderer = True
            else:
                self._r.audio, self._r.last_t = AudioTexture(music), -1.0

    def at(self, t: float, k: int) -> np.ndarray:
        """The picture (h, w, 3) at a time, top row first."""
        if self.wall is not None:
            return self.wall.at(t)
        if self.picture is not None:
            return self.picture.at(t)
        w, h = self.size
        if self.video is not None:
            f = self.video.frame_at(t)
            return np.zeros((h, w, 3), np.uint8) if f is None else np.frombuffer(f, np.uint8).reshape(h, w, 3)
        r = self._r
        m = self.seconds if self.seconds > 0 else 1.0
        r.update_audio(t % m)
        r.draw_shader(self.shader, t, k, 0, audio_t=(self.clock.start if self.clock is not None else 0.0) + t, clock=self.clock)
        return np.frombuffer(r.composite(0.0), np.uint8).reshape(h, w, 3)[::-1]

    def loop(self, check=lambda: None):
        """Every frame of one round."""
        n, f = self.frames, self.melt
        before = []
        for k in range(f):
            check()
            before.append(self.at(k / self.fps, k).copy())
        for k in range(n):
            check()
            x = self.at((k + f) / self.fps, k + f)
            j = k - (n - f)
            if j >= 0:
                a = (j + 1) / (f + 1)
                x = (x * np.float32(1 - a) + before[j] * np.float32(a) + .5).astype(np.uint8)
                before[j] = None
            yield x

    def close(self) -> None:
        if self.video is not None:
            self.video.close()
        if self._own_renderer:
            self._r.release()


class OwnPicture:
    """Your own picture, filling the screen, coming a little closer and going back."""

    def __init__(self, path: str, size: tuple[int, int], seconds: float):
        from PySide6.QtGui import QImage, QImageReader
        self.size, self.seconds = size, max(.1, seconds)
        r = QImageReader(path)
        r.setAutoTransform(True)
        r.setAllocationLimit(0)
        self.img = r.read().convertToFormat(QImage.Format.Format_RGB32) if path else QImage()
        self._last = None

    def at(self, t: float) -> np.ndarray:
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
        w, h = self.size
        m = QImage(w, h, QImage.Format.Format_RGB32)
        p = QPainter(m)
        if self.img.isNull():                                     # (none yet: something quiet)
            g = QLinearGradient(0, 0, w, h)
            g.setColorAt(0, QColor("#3a2350")); g.setColorAt(.6, QColor("#1b2a4a")); g.setColorAt(1, QColor("#0d1624"))
            p.fillRect(0, 0, w, h, g)
        else:
            iw, ih = self.img.width(), self.img.height()
            zoom = 1 + .045 * (.5 - .5 * math.cos(2 * math.pi * t / self.seconds))
            shape = 16 / 9                                        # (a DVD's pixels aren't square)
            cw = min(iw, ih * shape) / zoom
            ch = cw / shape
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            src = self._near(cw, w)
            k = src.width() / iw
            p.drawImage(QRectF(0, 0, w, h), src, QRectF((iw - cw) / 2 * k, (ih - ch) / 2 * k, cw * k, ch * k))
        p.end()
        return _rgb(m)

    def _near(self, cw: float, w: int):
        """The picture at about the size it's needed (a photo of 24 megapixels would sparkle when shrunk in one go)."""
        from PySide6.QtCore import Qt
        if self._last is None:
            k = min(1.0, w * 1.25 / cw)
            self._last = self.img if k > .8 else self.img.scaledToWidth(max(1, round(self.img.width() * k)), Qt.TransformationMode.SmoothTransformation)
        return self._last


class CoverWall:
    """A slanted wall of the songs' covers, its columns gliding up and down."""

    def __init__(self, covers: list[str], size: tuple[int, int], seconds: float):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
        self.size, self.seconds = size, max(.1, seconds)
        self.tiles = []
        side = 320
        for path in covers[:48]:
            im = QImage(str(path))
            if im.isNull():
                continue
            s = min(im.width(), im.height())
            im = im.copy((im.width() - s) // 2, (im.height() - s) // 2, s, s)
            self.tiles.append(im.scaled(side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
                              .convertToFormat(QImage.Format.Format_RGB32))
        k = 0
        while len(self.tiles) < 12:                               # plain sleeves, where there aren't enough covers
            m = QImage(side, side, QImage.Format.Format_RGB32)
            p = QPainter(m)
            g = QLinearGradient(0, 0, side, side)
            hue = (k * 47) % 360
            g.setColorAt(0, QColor.fromHsv(hue, 150, 170)); g.setColorAt(1, QColor.fromHsv((hue + 50) % 360, 180, 70))
            p.fillRect(0, 0, side, side, g)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 34))
            p.drawEllipse(60, 60, 200, 200)
            p.setBrush(QColor(0, 0, 0, 90))
            p.drawEllipse(135, 135, 50, 50)
            p.end()
            self.tiles.insert((k * 5) % (len(self.tiles) + 1), m)
            k += 1

    def at(self, t: float) -> np.ndarray:
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient
        w, h = self.size
        m = QImage(w, h, QImage.Format.Format_RGB32)
        m.fill(QColor("#08090d"))
        p = QPainter(m)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(w / menus.W, h / menus.H)
        p.translate(menus.W * .5, menus.H * .5)
        p.rotate(-14)
        n, step = len(self.tiles), 306
        for c in range(-4, 5):                                    # (each column shows two covers in turn, and moves on by two)
            glide = (2 if c % 2 else -2) * (t / self.seconds % 1.0) * step
            for r in range(-4, 6):
                im = self.tiles[((c + 4) * 2 + r % 2) % n]
                y = (r - .5) * step + glide
                p.drawImage(QRectF(c * step - 145, y - 145, 290, 290), im)
        p.resetTransform()
        g = QRadialGradient(QPointF(w * .72, h * .45), w * .75)
        g.setColorAt(0, QColor(6, 7, 12, 70)); g.setColorAt(1, QColor(6, 7, 12, 225))
        p.fillRect(0, 0, w, h, g)
        p.end()
        return _rgb(m)


def _rgb(m) -> np.ndarray:
    from PySide6.QtGui import QImage
    m = m.convertToFormat(QImage.Format.Format_RGB888)
    return np.frombuffer(m.constBits(), np.uint8).reshape(m.height(), m.bytesPerLine())[:, :m.width() * 3].reshape(m.height(), m.width(), 3).copy()


# ------------------------------------------------------------------ ffmpeg
QUIET = ["-v", "error", "-nostdin", "-y"]


def _frames_in(size, rate) -> list[str]:
    return ["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}", "-r", f"{rate[0]}/{rate[1]}", "-i", "-"]


def _keys(frames: list[int], rate) -> str:
    """Where full pictures have to be (a little early: ffmpeg takes the first frame at or after a time)."""
    return ",".join(f"{max(0.0, f - .4) * rate[1] / rate[0]:.6f}" for f in frames)


def _dvd_video(tv: dvd.TV, rate: int, most: int, keys: list[int]) -> list[str]:
    return ["-aspect", "16:9", "-c:v", "mpeg2video", "-pix_fmt", "yuv420p", "-g", str(tv.gop), "-bf", "2", "-flags", "+cgop",
            "-mpv_flags", "+strict_gop", "-sc_threshold", "1000000000", "-b:v", str(rate), "-maxrate", str(most), "-bufsize", "1835008",
            "-dc", "10", "-mbd", "rd", "-trellis", "1", "-cmp", "satd", "-subcmp", "satd", "-non_linear_quant", "1", "-qmax", "28", "-intra_vlc", "1",
            "-color_primaries", "smpte170m" if tv is dvd.NTSC else "bt470bg", "-color_trc", "smpte170m" if tv is dvd.NTSC else "gamma28",
            "-colorspace", "smpte170m" if tv is dvd.NTSC else "bt470bg", "-force_key_frames", _keys(keys, tv.rate)]


def _dvd_sound(kind: str, rate: int) -> list[str]:
    return ["-ar", "48000", "-ac", "2", *(["-c:a", "pcm_dvd", "-sample_fmt", "s16"] if kind == "pcm" else ["-c:a", "ac3", "-b:a", str(rate)])]


DVD_OUT = ["-f", "dvd", "-muxrate", "10080000", "-packetsize", "2048", "-"]


def _bd_video(fmt: bluray.Format, p: DiscPlan, preset: str, keys: list[int], calm: bool = False) -> list[str]:
    x = (f"bluray-compat=1:slices=4:keyint={math.ceil(fmt.fps)}:min-keyint=1:open-gop=0:nal-hrd=vbr:aud=1:force-cfr=1:"
         "colorprim=bt709:transfer=bt709:colormatrix=bt709")
    if fmt.interlaced:
        x += ":tff=1:fake-interlaced=1"
    if calm:
        rate = ["-crf", "17", "-maxrate", "20M"]
    elif p.crf is not None:
        rate = ["-crf", f"{p.crf:g}", "-maxrate", str(p.most)]
    else:
        rate = ["-b:v", str(p.rate), "-maxrate", str(p.most)]
    return ["-c:v", "libx264", "-preset", preset, "-profile:v", "high", "-level", "4.1", "-pix_fmt", "yuv420p", *rate, "-bufsize", str(bluray.BUFFER),
            "-x264-params", x, "-force_key_frames", _keys(keys, fmt.rate)]


def _bd_sound(bits: int) -> list[str]:
    return ["-ar", "48000", "-ac", "2", "-c:a", "pcm_bluray", "-sample_fmt", "s32" if bits == 24 else "s16"]


BD_OUT = ["-f", "mpegts", "-mpegts_m2ts_mode", "1", "-"]


# ------------------------------------------------------------------ making it
class _Clock:
    """Says how far along it is, and about how long it'll take."""

    def __init__(self, say, cancel):
        self._say, self._cancel, self._time = say, cancel, TimeLeft()

    def check(self) -> None:
        if self._cancel and self._cancel():
            raise Cancelled("Cancelled")

    def say(self, msg: str, f: float) -> None:
        self._say(msg, f)

    def frames(self, msg: str, k: int, n: int, f0: float, f1: float) -> None:
        self._say(f"{msg} {100 * k // max(1, n)}%{self._time.left(k, n)}", f0 + (f1 - f0) * k / max(1, n))


class _Brake:
    """Keeps a film within its room. The encoder aims for the right size by itself, but should it ever run ahead of it, the
    pictures are made softer until it's back: a soft passage is better than a disc that turns out too small, hours later."""
    AHEAD = .02                                                   # how much of the room it may be ahead by at first: there's time to make up for it
    SLACK = 4e6                                                   # (it always is a little ahead or behind)

    def __init__(self, room: float, frames: int, size: tuple[int, int], used):
        self.room, self.frames, self.size, self.used, self.most = room, max(1, frames), size, used, 0.0

    def softness(self, k: int) -> float:
        """How soft picture k should be: 0 (as it is) to 5 (hardly more than patches of colour)"""
        ahead = self.used() - self.room * (self.AHEAD + (1 - self.AHEAD) * k / self.frames)
        late = self.room * .0015 + self.SLACK
        return min(5.0, max(0.0, (ahead - late) / (late / 4)))

    def __call__(self, picture: bytes, k: int) -> bytes:
        soft = self.softness(k)
        if soft < .1:
            return picture
        from PIL import Image
        self.most = max(self.most, soft)
        w, h = self.size
        a = Image.frombuffer("RGB", self.size, picture, "raw", "RGB", 0, 1)
        a = a.resize((max(8, round(w / 2 ** soft)), max(8, round(h / 2 ** soft))), Image.Resampling.BOX)
        return a.resize(self.size, Image.Resampling.BILINEAR).tobytes()


class _Files:
    """A DVD's film, spread over files of 1 GB."""

    def __init__(self, im: DiscImage):
        self.im, self.n, self.f, self.start = im, 0, None, im.next
        self._next()

    def _next(self) -> None:
        if self.f is not None:
            self.f.close()
        self.n += 1
        if self.n > 9:
            raise DiscError("The film is too big for a DVD.")
        self.f = self.im.create(f"VIDEO_TS/VTS_01_{self.n}.VOB")

    def write(self, data: bytes) -> None:
        room = dvd.FILE_SECTORS * SECTOR
        while data:
            left = room - self.f.node.size
            if left <= 0:
                self._next()
                left = room
            self.f.write(data[:left])
            data = data[left:]


def make_disc(s: DiscSettings, plan: MixPlan, lib: dict[str, SongAnalysis], paths: dict[str, str], out_path, name: str = "",
              vs: VideoSettings | None = None, shaders: ShaderLibrary | None = None, audio=None, progress=None, cancel=None, extra: dict | None = None) -> dict:
    """Make the .iso. -> {"image", "bytes", "seconds", "chapters", "warnings", "quality"}"""
    from ..render import save_mix
    vs, shaders = vs or VideoSettings(), shaders or ShaderLibrary()
    out_path = Path(out_path)
    clock = _Clock(progress or (lambda m, f: None), cancel)
    menus.load_fonts()
    rows = tracklist(plan, lib)
    if not rows:
        raise DiscError("There are no songs to put on a disc.")
    about = rows[-1]["end"]
    p = plan_disc(s, about, len(rows), len(menus.Menu(s.menu, [(r["title"] or "?", r["artist"] or "") for r in rows], name).pages))
    if not p.fits:
        raise DiscError(f"The mix is too long for a {KINDS[s.kind]} of {SIZES[s.kind][s.size][0]}.")
    if p.bytes >= 2 ** 32 and fat32(out_path.parent):
        raise DiscError("That drive is formatted as FAT32, which can't hold files of 4 GB or more. Choose a folder on another drive.")
    wav = 0 if isinstance(audio, audio_io.Sound) else about * SR * 6
    free = shutil.disk_usage(out_path.parent).free
    if free < p.bytes + wav + 5e8:
        raise DiscError(f"There isn't enough room on that drive: the disc image takes about {(p.bytes + wav) / GB:.1f} GB while it's being made, "
                        f"and {free / GB:.1f} GB is free.")
    with work_folder(out_path) as tmp:
        sound = audio
        if not isinstance(sound, audio_io.Sound):
            file = tmp / "mix.wav"
            if audio is None:
                save_mix(plan, lib, paths, file, progress=lambda m, f: (clock.check(), clock.say(m, .2 * f)))
            else:
                audio_io.write_audio(file, audio)
            sound = audio_io.Sound(file)
        part = out_path.with_name(out_path.stem + ".part.iso")
        im = DiscImage(part, name or out_path.stem, s.kind)
        try:
            job = _Job(s, p, plan, lib, paths, vs, shaders, sound, tmp, name or out_path.stem, clock, extra, rows)
            done = job.dvd(im) if s.kind == "dvd" else job.bluray(im)
            clock.say("Finishing the disc image…", .995)
            size = im.close()
            if size > s.capacity:
                raise DiscError(f"The disc came out bigger than expected ({size / GB:.2f} GB) and doesn't fit. Choose a bigger disc.")
            out_path = audio_io.put_in_place(part, out_path)
        except BaseException:
            im.discard()
            raise
        finally:
            if sound is not audio:
                sound.close()
    clock.say("done", 1.0)
    return {"image": str(out_path), "bytes": size, "quality": p.quality, **done}


class _Job:
    def __init__(self, s, p, plan, lib, paths, vs, shaders, sound, tmp, name, clock, extra, rows):
        self.s, self.p, self.plan, self.lib, self.paths, self.vs, self.shaders = s, p, plan, lib, paths, vs, shaders
        self.sound, self.tmp, self.name, self.clock, self.rows = sound, tmp, name, clock, rows
        self.seconds = sound.shape[1] / SR
        from .. import songinfo
        self.covers = songinfo.overrides(extra, tmp) if extra else {}
        self.segments, self.wins = build_mix_segments(plan, lib, paths, vs, shaders, tmp, self.seconds, self.covers)
        self.songs = [(r["title"] or "?", r["artist"] or "") for r in rows]
        self.times = [0.0] + [r["cue"] for r in rows[1:]]
        self.warnings: list[str] = []

    # -- the film
    def film(self, cmd: list[str], sink, rate, size, f0: float, room: float, used) -> int:
        """Draw the mix's video and hand it to ffmpeg, whose result goes to sink. room: the bytes it may take, used(): what it
        has taken. -> frames"""
        fps = rate[0] / rate[1]
        n = max(1, int(math.ceil(self.seconds * fps - .02)))
        comp = FrameComposer(self.segments, self.wins, self.seconds, self.vs, self.shaders, self.plan.master_bpm)
        r = GLRenderer(*size, AudioTexture(self.sound, SR), fps=fps)
        brake = _Brake(room, n, size, used)
        enc = None
        try:
            enc = _Encoder(cmd, sink)
            for k in range(n):
                if k % 8 == 0:
                    self.clock.check()
                    self.clock.frames("Rendering the video", k, n, f0, .985)
                enc.write(brake(comp.draw(r, k / fps, k), k))
            enc.finish()
        except BaseException:
            if enc is not None:
                enc.kill()
            raise
        finally:
            self.warnings += [w for w in r.warnings if w not in self.warnings]
            r.release()
        if brake.most:
            self.warnings.append("The visuals are so busy that parts of the video were made softer, so that it all fits on the disc.")
        return n

    def render_size(self, w: int, h: int) -> tuple[int, int]:
        """The size the visuals are drawn at: as in the video settings, but never bigger than the disc needs."""
        k = min(1.0, h / max(1, self.vs.height))
        ww, hh = int(self.vs.height * k * 16 / 9) // 2 * 2, int(self.vs.height * k) // 2 * 2
        return (ww, hh) if hh >= 360 else (640, 360)

    # -- the menu
    def backdrop(self, size, fps, frames, music) -> Backdrop:
        c, st = self.s.menu, menus.STYLES[self.s.menu.style]
        shader = clock = covers = None
        if st.backdrop == "visual":
            k = song_for_menu(self.plan, self.lib, c.music_song)
            shader = self.shaders.get(c.visual) if c.visual else None
            if shader is None:
                sid = resolve_assignments(self.plan, self.lib, self.vs, self.shaders)[k]
                shader = self.shaders.get(sid) if not str(sid).startswith("@clip:") else None
            shader = shader or BUILTIN["builtin:plasma"]
            seg = self.segments[k]
            clock = songclock.SongClock(self.lib[self.plan.tracks[k].song_id], 0.0, None, k, self.plan.master_bpm) if seg.clock is None else _Moved(seg.clock, self.menu_at)
        elif st.backdrop == "covers":
            covers = []
            for sg in self.segments:
                f = sg.cover.file() if hasattr(sg.cover, "file") else sg.cover
                if f and f not in covers:
                    covers.append(f)
        return Backdrop(c, size, fps, frames, music, len(self.songs), shader, clock, covers)

    def music(self, fps: float, longest: float = 34.0):
        k = song_for_menu(self.plan, self.lib, self.s.menu.music_song)
        self.menu_at = menu_stretch(self.plan, self.lib, k, longest)[0] if self.s.menu.music == "song" else 0.0
        out = self.tmp / f"menu{int(longest * 10)}.wav"
        x, n = menu_music(self.s.menu, self.plan, self.lib, self.sound, fps, out, longest)
        return x, n, out

    @staticmethod
    def save_png(path: Path, a: np.ndarray) -> Path:
        from PIL import Image
        Image.fromarray(a, "RGBA").save(path, compress_level=1)
        return path

    # -- DVD
    def dvd(self, im: DiscImage) -> dict:
        s, p, clock = self.s, self.p, self.clock
        tv = dvd.NTSC if s.tv == "NTSC" else dvd.PAL
        w, h, fps = 720, tv.height, tv.fps
        menu = menus.Menu(s.menu, self.songs, self.name)
        chapters = dvd.chapter_frames(self.times, self.seconds, tv)
        songs = len(chapters)                                     # (one that would start in the last half second has none)
        counts = dvd.split_titles(songs)
        where = [(t + 1, c + 1) for t, n in enumerate(counts) for c in range(n)]
        im.folder("AUDIO_TS")
        vmg_n = 16
        vmg, vmg2 = im.reserve("VIDEO_TS/VIDEO_TS.IFO", vmg_n * SECTOR), im.reserve("VIDEO_TS/VIDEO_TS.BUP", vmg_n * SECTOR)
        n_frames = int(math.ceil(self.seconds * fps)) + 2
        room = dvd.ifo_room(n_frames, songs, len(counts), len(menu.pages), len(menu.pages) * 90, tv)
        ifo = im.reserve("VIDEO_TS/VTS_01_0.IFO", room * SECTOR)

        # the menu: its background once, then each page over it
        clock.say("Drawing the menu…", .2)
        x, n, wav = self.music(fps)
        bg = self.tmp / "menu.mkv"
        back = self.backdrop((1280, 720), fps, n, x)
        self.background(back, bg, n, (w, h), tv)
        short = wav, n
        if p.menu_seconds < n / fps - 1 and len(menu.pages) > 2:  # (many pages: they repeat sooner)
            _, k, wav2 = self.music(fps, p.menu_seconds)
            short = wav2, min(n, k)
        f = im.create("VIDEO_TS/VTS_01_0.VOB")
        menu_at, scans, dvd_menus = f.sector, [], []
        colours, chosen, pressed = menu.overlay_colours()
        for k, page in enumerate(menu.pages):
            clock.check()
            clock.say(f"Making menu page {k + 1} of {len(menu.pages)}…", .22 + .03 * k / len(menu.pages))

            def draw(q, k=k, page=page):
                menu.static(q)
                menu.heading(q, k)
                for j in range(len(page.items)):
                    menu.item(q, k, j)
            png = self.save_png(self.tmp / "page.png", menus.picture(draw, w, h))
            music, frames = (wav, n) if k == 0 else short
            cmd = [audio_io.ffmpeg(), *QUIET, "-i", str(bg), "-i", str(png), "-i", str(music), "-filter_complex",
                   "[0:v]format=gbrp[a];[a][1:v]overlay=format=gbrp,scale=out_color_matrix=bt601:out_range=tv,setsar=1[v]", "-map", "[v]", "-map", "2:a", "-frames:v", str(frames),
                   "-t", f"{frames / fps:.6f}", *_dvd_video(tv, 5_200_000, 7_500_000, [0]), *_dvd_sound("ac3", 256_000), *DVD_OUT]
            vob = _run(cmd)
            vob = dvd.add_overlay(vob, [dvd.subpicture(menu.overlay(k, w, h)), dvd.subpicture(menu.overlay(k, w, h, squeeze=True))])
            scan = dvd.Scan(tv)
            f.write(scan.feed(vob) + scan.finish())
            scans.append((scan, [(0, k + 1, 1)]))
            dvd_menus.append(self.dvd_page(menu, k, where, tv, (chosen, pressed)))
        f.close()
        menu_video = dvd.vobs(tv, scans)
        bg.unlink(missing_ok=True)

        # the film: it gets all the room that the menu (and the second copy of the tables) leaves
        limit, here = s.capacity, (im.next + room) * SECTOR
        film_rate(p, limit * FULL - here, self.seconds)
        size = self.render_size(1280, 720)
        clean = "scale=out_color_matrix=bt601:out_range=tv"
        scale = f"scale={w}:{h}:flags=lanczos:out_color_matrix=bt601:out_range=tv"
        if p.soft:
            scale = f"scale={p.soft[0]}:{p.soft[1] * h // 480 // 2 * 2}:flags=area,scale={w}:{h}:flags=bicubic:out_color_matrix=bt601:out_range=tv"
        cmd = [audio_io.ffmpeg(), *QUIET, *_frames_in(size, tv.rate), "-i", str(self.sound.path), "-map", "0:v", "-map", "1:a",
               "-vf", f"vflip,{scale},setsar=1" if size != (w, h) else f"vflip,{clean},setsar=1", *_dvd_video(tv, p.rate, p.most, chapters),
               *_dvd_sound(p.sound, p.sound_rate), *DVD_OUT]
        files = _Files(im)
        two = s.size == "8.5"
        scan = dvd.Scan(tv, set(chapters[1:]) or {-1}, files.start, every=round(45 * fps) if two else 0)

        def sink(data):
            files.write(scan.feed(data))
            if im.next * SECTOR + files.f.node.size > limit:
                raise DiscError("The film got bigger than the disc. Choose a bigger disc.")
        self.film(cmd, sink, tv.rate, size, .25, limit * .99 - here, lambda: (im.next - files.start) * SECTOR + files.f.node.size)
        files.write(scan.finish())
        files.f.close()
        film_at = files.start
        clock.say("Writing chapters and navigation…", .985)

        # where a two-layer disc changes layers: at a song's start if there's one in the right place, else at an extra cell
        starts = [(fr, k) for k, fr in enumerate(chapters)]
        extra = None
        if two:
            first = np.cumsum([0, *scan.pictures[:-1]]).tolist()
            at = dict(zip(first, scan.sector))
            half = (film_at + scan.count + room) / 2
            spots = [(fr, film_at + at[fr]) for fr in scan.aligned if fr in at and half <= film_at + at[fr] <= FIRST_LAYER]
            if film_at + scan.count > FIRST_LAYER and spots:
                mine = [x for x in spots if x[0] in set(chapters)]
                extra = (mine or spots)[0][0]
        cells, programs, change = [], [], set()
        for fr, _ in starts:
            programs.append([len(cells)])
            if fr == extra:
                change.add(len(cells))
            cells.append(fr)
            after = next((g for g in chapters if g > fr), 1 << 60)
            if extra is not None and fr < extra < after:
                programs[-1].append(len(cells))
                change.add(len(cells))
                cells.append(extra)
        film = dvd.vobs(tv, [(scan, [(fr, 1 + k // 250, 1 + k % 250) for k, fr in enumerate(cells)])])
        titles, k = [], 0
        for c in counts:
            titles.append(programs[k:k + c])
            k += c
        bup = im.reserve("VIDEO_TS/VTS_01_0.BUP", room * SECTOR)
        palette = [_ycc(c, False) for c in colours]
        ts = dvd.TitleSet(tv, True, film, titles, dvd.Sound(p.sound == "pcm"), menu_video=menu_video, menus=dvd_menus,
                          palette=palette + [(16, 128, 128)] * (16 - len(palette)), ifo_sectors=room, pause=change)
        table, first_table = dvd.vts_ifo(ts), dvd.video_ts_ifo(ts, vmg_n, 2 * vmg_n)
        for node, data in ((vmg, first_table), (vmg2, first_table), (ifo, table), (bup, table)):
            im.put(node.start, data)
        for sector, b in dvd.nav_packs(menu_video, dvd_menus, True):
            im.put(menu_at + sector, b)
        for sector, b in dvd.nav_packs(film, step=lambda i, n: clock.check()):
            im.put(film_at + sector, b)
        return {"seconds": self.seconds, "chapters": songs, "warnings": self.warnings}

    def background(self, back: Backdrop, out: Path, n: int, size, tv) -> None:
        """The menu's background as a (nearly) lossless video that each page is laid over."""
        cmd = [audio_io.ffmpeg(), *QUIET, *_frames_in(back.size, tv.rate), "-vf", f"scale={size[0]}:{size[1]}:flags=lanczos,format=rgb24",
               "-c:v", "libx264rgb", "-pix_fmt", "rgb24", "-preset", "ultrafast", "-qp", "4", "-g", "30", str(out)]
        enc = _Encoder(cmd)
        try:
            for k, x in enumerate(back.loop(self.clock.check)):
                if k % 10 == 0:
                    self.clock.say(f"Drawing the menu… {100 * k // n}%", .2 + .02 * k / n)
                enc.write(x.tobytes())
            enc.finish()
        except BaseException:
            enc.kill()
            raise
        finally:
            back.close()

    def dvd_page(self, menu: menus.Menu, k: int, where, tv, colours) -> dvd.Menu:
        w, h = 720, tv.height
        out = []
        for j, it in enumerate(menu.pages[k].items):
            x1, y1, x2, y2 = menu.button_box(k, j)
            box = (int(x1 * w / menus.W), int(y1 * h / menus.H), min(w - 1, int(x2 * w / menus.W)), min(h - 1, int(y2 * h / menus.H)))
            if it.kind == "play":
                cmd = dvd.play_title(1)
            elif it.kind == "songs":
                cmd = dvd.set_and_page(1, 2)
            elif it.kind == "song":
                cmd = dvd.play_chapter(*where[min(it.to, len(where) - 1)])
            else:
                cmd = dvd.set_and_page(2 if it.to == 0 else 1, it.to + 1)
            up, down, left, right = (x + 1 for x in it.links)
            out.append(dvd.Button(box, cmd, up, down, left, right))
        return dvd.Menu(out, colours, up=0 if k == 0 else 1)

    # -- Blu-ray
    def bluray(self, im: DiscImage) -> dict:
        s, p, clock = self.s, self.p, self.clock
        fmt = bluray.Format(s.picture)
        (w, h), fps = fmt.size, fmt.fps
        for d in ("BDMV/AUXDATA", "BDMV/BDJO", "BDMV/JAR", "BDMV/META/DL", "BDMV/BACKUP/BDJO", "BDMV/BACKUP/JAR", "CERTIFICATE/BACKUP"):
            im.folder(d)
        bits = 24 if p.sound_rate > 2_000_000 else 16
        chapters, seen = [], -1
        for t in self.times:
            f = max(seen + 1, int(round(t * fps)))
            if f >= int(self.seconds * fps) - 1 and chapters:
                break
            chapters.append(f)
            seen = f
        chapters = chapters[:bluray.MAX_CHAPTERS]

        # the menu
        clock.say("Drawing the menu…", .2)
        menu, pages, palette = self.graphics(w, h, len(chapters))
        x, n, wav = self.music(fps)
        png = self.save_png(self.tmp / "static.png", menus.picture(menu.static, w, h))
        back = self.backdrop((w, h), fps, n, x)
        clip = bluray.Mux(fmt, bluray.Sound(bits), bluray.graphics(pages, [palette], fmt))
        cmd = [audio_io.ffmpeg(), *QUIET, *_frames_in((w, h), fmt.rate), "-i", str(png), "-i", str(wav), "-filter_complex",
               "[0:v]format=gbrp[a];[a][1:v]overlay=format=gbrp,scale=out_color_matrix=bt709:out_range=tv,setsar=1[v]", "-map", "[v]", "-map", "2:a",
               *_bd_video(fmt, p, self.vs.preset, [0], calm=True), *_bd_sound(bits), *BD_OUT]
        f = im.create("BDMV/STREAM/00001.m2ts", 32)
        enc = _Encoder(cmd, lambda b: f.write(clip.feed(b)))
        try:
            for k, x in enumerate(back.loop(clock.check)):
                if k % 10 == 0:
                    clock.say(f"Making the menu… {100 * k // n}%", .2 + .05 * k / n)
                enc.write(x.tobytes())
            enc.finish()
        except BaseException:
            enc.kill()
            raise
        finally:
            back.close()
        f.write(clip.finish())
        f.close()

        # the film: it gets all the room that the menu leaves (but for the tables, which come last)
        here = im.next * SECTOR + 25e6
        film_rate(p, s.capacity * FULL - here, self.seconds)
        size = self.render_size(w, h)
        scale = "" if size == (w, h) else f"scale={w}:{h}:flags=bicubic,"
        cmd = [audio_io.ffmpeg(), *QUIET, *_frames_in(size, fmt.rate), "-i", str(self.sound.path), "-map", "0:v", "-map", "1:a",
               "-vf", f"vflip,{scale}scale=out_color_matrix=bt709:out_range=tv,setsar=1", *_bd_video(fmt, p, self.vs.preset, chapters), *_bd_sound(bits), *BD_OUT]
        film = bluray.Mux(fmt, bluray.Sound(bits))
        g = im.create("BDMV/STREAM/00000.m2ts", 32)

        def sink(data):
            g.write(film.feed(data))
            if im.next * SECTOR + g.node.size > s.capacity:
                raise DiscError("The film got bigger than the disc. Choose a bigger disc.")
        self.film(cmd, sink, fmt.rate, size, .25, s.capacity * .99 - here, lambda: g.node.size)
        g.write(film.finish())
        g.close()
        clock.say("Writing chapters and navigation…", .985)
        files = {"index.bdmv": bluray.index(True), "MovieObject.bdmv": bluray.movie_objects(0, 1),
                 "PLAYLIST/00000.mpls": bluray.playlist(0, film, chapters), "PLAYLIST/00001.mpls": bluray.playlist(1, clip, [0]),
                 "CLIPINF/00000.clpi": bluray.clip_info(film), "CLIPINF/00001.clpi": bluray.clip_info(clip)}
        for where in ("BDMV/", "BDMV/BACKUP/"):
            for file, data in files.items():
                im.add(where + file, data)
        thumbs = []
        for size_, tag in (((640, 360), "lg"), ((416, 240), "sm")):
            try:
                im.add(f"BDMV/META/DL/bdmt_{tag}.jpg", self.cover_picture(menu, size_))
                thumbs.append((f"bdmt_{tag}.jpg", *size_))
            except Exception:  # noqa: BLE001 - (only a small picture for the player's own screen)
                pass
        im.add("BDMV/META/DL/bdmt_eng.xml", bluray.about_disc(self.name, thumbs))
        return {"seconds": self.seconds, "chapters": len(chapters), "warnings": self.warnings}

    def cover_picture(self, menu: menus.Menu, size) -> bytes:
        import io

        from PIL import Image
        base = Image.new("RGB", size, "#101218")
        a = Image.fromarray(menus.picture(menu.static, *size), "RGBA")
        base.paste(a, (0, 0), a)
        b = io.BytesIO()
        base.save(b, "JPEG", quality=88)
        return b.getvalue()

    def graphics(self, w: int, h: int, chapters: int):
        """The menu's pages as pictures: as rich as a player can hold. -> (menu, pages, palette)"""
        most = bluray.MAX_OBJECTS * .97
        for compact, pressed in ((0, True), *((k, False) for k in range(menus.COMPACT + 1))):
            menu = menus.Menu(self.s.menu, self.songs, self.name, compact)
            if compact < menus.COMPACT and _about(menu, w, h) * (3 if pressed else 2) > most * 1.12:
                continue                                          # (no need to draw them all to see that)
            made = _button_pictures(menu, w, h, self.clock.check, pressed)
            if sum(a.shape[0] * a.shape[1] for a in {id(x[0]): x[0] for states in made.values() for x in states}.values()) <= most:
                break
        if compact > 9:
            self.warnings.append("With this many songs, long titles are cut short in the menu and the artists are left out: that's all a Blu-ray player can hold.")
        elif compact > 3 and self.s.menu.artists and any(a for _, a in self.songs):
            self.warnings.append("With this many songs, the menu shows their titles without the artists: that's all a Blu-ray player can hold.")
        palette, numbers = _quantise(made)
        songs = len(menu.pages) - 1
        back_to = [c for k in range(1, len(menu.pages) + 1) for c in (bluray.if_equal(bluray.PAGE, k), bluray.to_page(k))]
        pages = [bluray.Page(0, [bluray.Button(0, 0, 0, None, commands=back_to, at_once=True)])]
        for k, page in enumerate(menu.pages):
            out = []
            for j, it in enumerate(page.items):
                if it.kind == "play":
                    cmd = [bluray.remember(bluray.CHAPTER, 0), bluray.to_title(1)]
                elif it.kind == "songs":
                    cmd = [bluray.remember(bluray.PAGE, 2), bluray.to_page(2)]
                elif it.kind == "song":
                    cmd = [bluray.remember(bluray.CHAPTER, min(it.to, chapters - 1)), bluray.to_title(1)]
                else:
                    cmd = [bluray.remember(bluray.PAGE, it.to + 1), bluray.to_page(it.to + 1, 2 if it.to == 0 else None)]
                (n, x, y), (c, _, _), (a, _, _) = numbers[k, j]
                up, down, left, right = (q + 1 for q in it.links)
                out.append(bluray.Button(j + 1, x, y, n, c, a, cmd, up, down, left, right, it.to + 1 if it.kind == "song" else None))
            if (k, -1) in numbers:                                # "2 / 5": a button that nothing leads to
                (n, x, y), *_ = numbers[k, -1]
                out.append(bluray.Button(len(page.items) + 1, x, y, n))
            pages.append(bluray.Page(k + 1, out, first=1))
        assert songs >= 1
        return menu, pages, palette


class _Moved:
    """A song's clock, for a loop taken from the middle of the mix: its own time 0 is `at` in the mix."""

    def __init__(self, clock, at: float):
        self._clock, self._at, self.start = clock, at, 0.0

    def at(self, t: float) -> dict:
        return self._clock.at(self._at + t)


def _run(cmd: list[str]) -> bytes:
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, **audio_io._no_window())
    if r.returncode or not r.stdout:
        raise audio_io.AudioError("ffmpeg could not make the menu: " + r.stderr.decode(errors="replace")[-400:])
    return r.stdout


def _ycc(c, hd: bool) -> tuple[int, int, int]:
    """Red, green and blue as a disc's palette has them: Y, Cr, Cb."""
    kr, kb = (.2126, .0722) if hd else (.299, .114)
    r, g, b = (v / 255 for v in c[:3])
    y = kr * r + (1 - kr - kb) * g + kb * b
    return round(16 + 219 * y), round(128 + 224 * (r - y) / (2 - 2 * kr)), round(128 + 224 * (b - y) / (2 - 2 * kb))


def _button_pictures(menu: menus.Menu, w: int, h: int, check=lambda: None, pressed: bool = True) -> dict:
    """{(page, item): [(picture (h, w, 4), x, y) as it is, chosen, pressed]}: all three the same size and in the same place.
    pressed: False if a pressed one is to look like a chosen one (which takes a third less). What's the same on several pages
    ("Main Menu") is the same picture."""
    out, known = {}, {}
    sx, sy = w / menus.W, h / menus.H
    for k, page in enumerate(menu.pages):
        check()
        for j in range(len(page.items) + (1 if page.label else 0)):
            label = j == len(page.items)
            if label:
                x1, y1, x2, y2 = menu.area[0], menu.area[1] - 90, menu.area[0] + menu.area[2] + 40, menu.area[1] + 32
            else:
                x1, y1, x2, y2 = menu.button_box(k, j)
            a, b, c, d = int(x1 * sx) // 2 * 2, int(math.ceil(y1 * sy)), min(w, int(math.ceil(x2 * sx / 2)) * 2 + 2), min(h, int(y2 * sy))
            shots = []
            for state in ("normal",) if label else ("normal", "chosen", "pressed") if pressed else ("normal", "chosen"):
                def draw(q, state=state):
                    menu.heading(q, k) if label else menu.item(q, k, j, state)
                shots.append(_part(draw, w, h, (a, b, c, d)))
            solid = np.max([s[..., 3] for s in shots], axis=0) >= 6
            ys, xs = np.flatnonzero(solid.any(1)), np.flatnonzero(solid.any(0))
            if not len(ys):
                ys, xs = np.array([0, 8]), np.array([0, 8])
            y0, y9, x0, x9 = ys[0], max(ys[-1] + 1, ys[0] + 8), xs[0], max(xs[-1] + 1, xs[0] + 8)
            shots = [s[y0:y9, x0:x9] for s in shots]
            if label or page.items[j].kind != "song":
                shots = [known.setdefault((s.shape, s.tobytes()), s) for s in shots]
            got = [(s, a + int(x0), b + int(y0)) for s in shots]
            out[k, -1 if label else j] = got if label or pressed else got + got[1:]
    return out


def _about(menu: menus.Menu, w: int, h: int) -> float:
    """About how big the pictures of all the songs are, in one of their states (from thirty of them)."""
    some = [(k, j) for k, page in enumerate(menu.pages) for j, it in enumerate(page.items) if it.kind == "song"]
    if len(some) < 40:
        return 0.0
    picks = [some[int(i)] for i in np.linspace(0, len(some) - 1, 30)]
    size = 0
    for k, j in picks:
        x1, y1, x2, y2 = menu.button_box(k, j)
        a = _part(lambda q, k=k, j=j: menu.item(q, k, j, "chosen"), w, h, (int(x1 * w / menus.W), int(y1 * h / menus.H), min(w, int(x2 * w / menus.W) + 2), min(h, int(y2 * h / menus.H))))
        s = a[..., 3] >= 6
        ys, xs = np.flatnonzero(s.any(1)), np.flatnonzero(s.any(0))
        size += (ys[-1] + 1 - ys[0]) * (xs[-1] + 1 - xs[0]) if len(ys) else 64
    return size / len(picks) * len(some)


def _part(draw, w: int, h: int, box) -> np.ndarray:
    """Part of what menus.picture would give."""
    from PySide6.QtGui import QImage, QPainter
    a, b, c, d = box
    m = QImage(c - a, max(1, d - b), QImage.Format.Format_ARGB32_Premultiplied)
    m.fill(0)
    p = QPainter(m)
    p.translate(-a, -b)
    p.scale(w / menus.W, h / menus.H)
    draw(p)
    p.end()
    m = m.convertToFormat(QImage.Format.Format_RGBA8888)
    return np.frombuffer(m.constBits(), np.uint8).reshape(m.height(), m.bytesPerLine())[:, :m.width() * 4].reshape(m.height(), m.width(), 4).copy()


def _quantise(made: dict, colours: int = 250) -> tuple[np.ndarray, dict]:
    """All the pictures with one palette of up to 250 colours (0: see-through). -> (palette for the disc, the pictures as numbers)"""
    def packed(a):
        a = a.astype(np.uint32)
        al = a[..., 3]
        q = (a[..., 0] >> 2) << 18 | (a[..., 1] >> 2) << 12 | (a[..., 2] >> 2) << 6 | al >> 2
        return np.where(al < 6, 0, q | 1 << 31)
    count: dict[int, int] = {}
    todo = {id(p[0]): packed(p[0]) for states in made.values() for p in states}
    for q in list(todo.values())[::max(1, len(todo) // 400)]:
        for v, n in zip(*np.unique(q, return_counts=True)):
            count[int(v)] = count.get(int(v), 0) + int(n)
    count.pop(0, None)
    keys = np.array(list(count) or [1 << 31], np.uint32)
    weight = np.array(list(count.values()) or [1], np.float32) ** .5

    def spread(k):                                                # as they weigh on the eye: colour matters as much as it's solid
        c = np.stack([k >> 18 & 63, k >> 12 & 63, k >> 6 & 63, k & 63], axis=-1).astype(np.float32) * 4 + 2
        al = c[:, 3:] / 255
        return np.concatenate([c[:, :3] * al, c[:, 3:] * 1.2], axis=1), c
    pts, raw = spread(keys)
    if len(keys) > 12000:
        top = np.argsort(-weight)[:12000]
        pts, raw, weight = pts[top], raw[top], weight[top]
    n = min(colours, len(pts))
    order = np.argsort(-weight)
    cent = [pts[order[0]]]                                        # to start with: each time what's worst off
    far = ((pts - cent[0]) ** 2).sum(1)
    for _ in range(n - 1):
        k = int(np.argmax(far * weight))
        cent.append(pts[k])
        far = np.minimum(far, ((pts - pts[k]) ** 2).sum(1))
    cent = np.array(cent, np.float32)

    def nearest(x):
        out = np.empty(len(x), np.int32)
        for a in range(0, len(x), 4096):
            y = x[a:a + 4096]
            out[a:a + 4096] = np.argmin((cent ** 2).sum(1)[None] - 2 * y @ cent.T, axis=1)
        return out
    for _ in range(8):
        who = nearest(pts)
        s = np.zeros_like(cent)
        np.add.at(s, who, pts * weight[:, None])
        m = np.bincount(who, weight, len(cent))
        cent = np.where(m[:, None] > 0, s / np.maximum(m, 1e-9)[:, None], cent).astype(np.float32)
    al = np.clip(cent[:, 3] / 1.2, 1, 255)
    rgb = np.clip(cent[:, :3] / (al[:, None] / 255), 0, 255)
    al = np.where(al >= 250, 255, al)
    palette = np.zeros((len(cent) + 1, 4), np.int32)
    palette[0] = (16, 128, 128, 0)
    for k in range(len(cent)):
        palette[k + 1] = [*(int(v) for v in _ycc(rgb[k], True)), int(round(al[k]))]
    table: dict[int, int] = {0: 0}
    done: dict[int, np.ndarray] = {}
    for key, q in todo.items():
        u, back = np.unique(q, return_inverse=True)
        new = [int(v) for v in u if int(v) not in table]
        if new:
            for v, c in zip(new, nearest(spread(np.array(new, np.uint32))[0]).tolist()):
                table[v] = c + 1
        done[key] = np.array([table[int(v)] for v in u], np.uint8)[back].reshape(q.shape)
    return palette, {key: [(done[id(s)], x, y) for s, x, y in states] for key, states in made.items()}
