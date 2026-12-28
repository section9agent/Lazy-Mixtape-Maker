"""The audio formats a mix can be saved in, and how good each may be."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

RATE = 44100


@dataclass(frozen=True)
class Quality:
    id: str
    label: str
    bytes_a_second: float            # about (a guide for the size of the file)
    bits: int = 0                    # of a sample, where nothing is thrown away
    ffmpeg: tuple = ()


@dataclass(frozen=True)
class Format:
    key: str
    name: str
    ext: str
    about: str
    qualities: tuple                 # the first one is what you get when you don't choose
    lossless: bool = False
    encoder: str = ""                # ffmpeg's; none: written by the app itself
    ffmpeg: tuple = ()

    def quality(self, id: str | None) -> Quality:
        return next((q for q in self.qualities if q.id == str(id or "").lower()), self.qualities[0])


def _pcm(bits, label, squeeze=1.0, *args):
    return Quality(str(bits), label, RATE * 2 * bits / 8 * squeeze, bits, args)


def _kbps(n, label=None, *args):
    return Quality(str(n), label or f"{n} kbps", n * 1000 / 8, 0, args or ("-b:a", f"{n}k"))


FORMATS = (
    Format("wav", "WAV", ".wav", "Works in every music program. Big files.",
           (_pcm(24, "24-bit"), _pcm(16, "16-bit, as on a CD"), _pcm(32, "32-bit float, for more editing")), True),
    Format("flac", "FLAC", ".flac", "The same sound as WAV in a smaller file.",
           (_pcm(24, "24-bit", .7), _pcm(16, "16-bit, as on a CD", .65)), True),
    Format("alac", "Apple Lossless", ".m4a", "Like FLAC, for iPhone and Apple Music.",
           (_pcm(24, "24-bit", .72, "-sample_fmt", "s32p"), _pcm(16, "16-bit, as on a CD", .67, "-sample_fmt", "s16p")), True, "alac",
           ("-movflags", "+faststart", "-f", "ipod")),
    Format("aiff", "AIFF", ".aiff", "Apple's WAV. For DJ gear and Mac music programs.",
           (_pcm(24, "24-bit", 1., "-c:a", "pcm_s24be"), _pcm(16, "16-bit, as on a CD", 1., "-c:a", "pcm_s16be")), True, "pcm_s24be",
           ("-write_id3v2", "1", "-f", "aiff")),
    Format("mp3", "MP3", ".mp3", "Plays on everything. The safe choice for sharing.",
           (_kbps(320, "320 kbps, best"), Quality("v0", "V0, about 245 kbps", 245000 / 8, 0, ("-q:a", "0")), _kbps(256), _kbps(192), _kbps(128, "128 kbps, smallest")),
           encoder="libmp3lame", ffmpeg=("-id3v2_version", "3", "-f", "mp3")),
    Format("m4a", "M4A (AAC)", ".m4a", "Sounds better than an MP3 of the same size.",
           (_kbps(256), _kbps(320, "320 kbps, best"), _kbps(192), _kbps(128, "128 kbps, smallest")),
           encoder="aac", ffmpeg=("-movflags", "+faststart", "-f", "ipod")),
    Format("ogg", "OGG Vorbis", ".ogg", "Free and open. Good for games and Linux.",
           tuple(_kbps(n, f"About {n} kbps" + end, "-q:a", str(q)) for n, q, end in ((256, 8, ""), (320, 9, ", best"), (192, 6, ""), (128, 4, ", smallest"))),
           encoder="libvorbis", ffmpeg=("-f", "ogg")),
    Format("opus", "Opus", ".opus", "The best sound for a very small file. Not for older players.",
           (_kbps(192), _kbps(256, "256 kbps, best"), _kbps(128), _kbps(96, "96 kbps, smallest")),
           encoder="libopus", ffmpeg=("-ar", "48000", "-f", "opus")),
)
BY_KEY = {f.key: f for f in FORMATS}
EXTS = tuple(dict.fromkeys(f.ext for f in FORMATS))


@lru_cache(None)
def _encoders() -> frozenset:
    from .audio_io import _no_window, ffmpeg
    try:
        out = subprocess.run([ffmpeg(), "-hide_banner", "-encoders"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             stdin=subprocess.DEVNULL, timeout=30, **_no_window()).stdout
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return frozenset()
    return frozenset(line.split()[1] for line in out.splitlines() if len(line.split()) > 1)


def available() -> list[Format]:
    """The ones that can be made here (which depends on the ffmpeg in use)."""
    return [f for f in FORMATS if not f.encoder or f.encoder in _encoders()]


def find(path, choice: str | None = None) -> tuple[Format, Quality]:
    """What to make of a file with this name. choice: "mp3:192", "alac:16", or only "192", "16" or "alac"; without one,
    the ending of the name decides, at the format's usual quality."""
    ext = Path(path).suffix.lower()
    ext = {".aif": ".aiff", ".oga": ".ogg"}.get(ext, ext)
    same = [f for f in FORMATS if f.ext == ext]
    if not same:
        raise ValueError(f"Unsupported output format '{ext}'. Use one of: {', '.join(EXTS)}")
    normal = next((f for f in same if not f.lossless), same[0])           # (an .m4a is AAC unless Apple Lossless is asked for)
    key, _, q = str(choice or "").lower().rpartition(":")
    if not key and q in BY_KEY:
        key, q = q, ""
    f = BY_KEY.get(key) if key else normal
    if f not in same:
        raise ValueError(f"'{choice}' doesn't go with a {ext} file.")
    if q and q not in (x.id for x in f.qualities):
        raise ValueError(f"{f.name} can't be '{q}'. Use one of: {', '.join(x.id for x in f.qualities)}")
    return f, f.quality(q)


def named(path, f: Format) -> Path:
    """The file's name with the format's ending ("Mix vol. 2" keeps its dot)."""
    p = Path(path)
    low = p.suffix.lower()
    if low == f.ext or (f.key, low) == ("aiff", ".aif"):
        return p
    return p.with_suffix(f.ext) if low in (*EXTS, ".aif", ".oga") else p.with_name(p.name + f.ext)
