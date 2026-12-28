"""Decoding and encoding. Everything goes through a local ffmpeg binary, so
mp3 / wav / flac / m4a all work the same way and nothing touches the network."""
from __future__ import annotations

import hashlib
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44100
PURE_AUDIO_EXTS = {".mp3", ".wav", ".flac", ".m4a"}
VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v"}
AUDIO_EXTS = PURE_AUDIO_EXTS | VIDEO_EXTS      # a video file is used for its sound and, in video exports, its picture


def is_video_file(path) -> bool:
    return Path(path).suffix.lower() in VIDEO_EXTS


class AudioError(RuntimeError):
    pass


_SIZES: dict = {}


def video_size(path) -> tuple[int, int] | None:
    """(width, height) a video is shown at: after its rotation (a phone's portrait video is often stored on its
    side, with a note to turn it). None if it can't be read."""
    import re
    key = str(path)
    if key in _SIZES:
        return _SIZES[key]
    try:
        err = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-i", key], capture_output=True, text=True, encoding="utf-8", errors="replace",
                             timeout=30, **_no_window()).stderr
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"Stream #\S+.*?Video:.*?(\d{2,5})x(\d{2,5})", err)
    if not m:
        _SIZES[key] = None
        return None
    w, h = int(m.group(1)), int(m.group(2))
    rot = re.search(r"rotat\w*\D{0,20}(-?\d+(?:\.\d+)?)", err[m.start():])
    if rot and abs(abs(float(rot.group(1))) % 180 - 90) < 1:
        w, h = h, w
    _SIZES[key] = (w, h)
    return w, h


def _find_binary(name: str) -> str:
    env = os.environ.get(f"LMM_{name.upper()}")
    if env and Path(env).exists():
        return env
    exe = name + (".exe" if os.name == "nt" else "")
    # Bundled next to the app (PyInstaller) takes priority over the system one.
    bases = []
    if getattr(sys, "_MEIPASS", None):
        bases.append(Path(sys._MEIPASS))
    bases.append(Path(sys.executable).parent)
    bases.append(Path(__file__).resolve().parent.parent)
    for base in bases:
        for sub in ("bin", "."):
            cand = base / sub / exe
            if cand.exists():
                return str(cand)
    if name == "ffmpeg":
        # The pip package "imageio-ffmpeg" ships a static ffmpeg for every platform.
        try:
            import imageio_ffmpeg

            cand = imageio_ffmpeg.get_ffmpeg_exe()
            if cand and Path(cand).exists():
                return cand
        except Exception:  # noqa: BLE001 - fall through to the system one
            pass
    found = shutil.which(name)
    if found:
        return found
    raise AudioError(
        f"{name} was not found. Install it, bundle it in a 'bin' folder next to the app, "
        f"or set LMM_{name.upper()} to its path."
    )


def ffmpeg() -> str:
    return _find_binary("ffmpeg")


def ffprobe() -> str:
    return _find_binary("ffprobe")


def list_audio_files(inputs, recursive: bool = True) -> list[Path]:
    """Expand files and folders into a sorted list of supported audio files."""
    out: list[Path] = []
    for item in inputs:
        p = Path(item)
        if p.is_dir():
            it = p.rglob("*") if recursive else p.glob("*")
            out.extend(f for f in it if f.is_file() and f.suffix.lower() in AUDIO_EXTS)
        elif p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            out.append(p)
    seen, uniq = set(), []
    for f in sorted(out, key=lambda x: str(x).lower()):
        r = f.resolve()
        if r not in seen:
            seen.add(r)
            uniq.append(f)
    return uniq


def file_id(path) -> str:
    """Content fingerprint that survives renames and moves, so a session shared
    with a friend can find the same songs in a different folder."""
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.sha1()
    h.update(str(size).encode())
    with open(p, "rb") as f:
        h.update(f.read(131072))
        if size > 262144:
            f.seek(size // 2)
            h.update(f.read(65536))
            f.seek(max(0, size - 131072))
            h.update(f.read(131072))
    return h.hexdigest()[:20]


def _decode_cmd(path, sr: int, channels: int, start: float | None, duration: float | None, af: str | None) -> list:
    cmd = [ffmpeg(), "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.6f}"]
    if duration is not None:
        cmd += ["-t", f"{duration:.6f}"]
    cmd += ["-i", str(path), "-vn"]
    if af:
        cmd += ["-af", af]
    return cmd + ["-f", "f32le", "-acodec", "pcm_f32le", "-ac", str(channels), "-ar", str(sr), "-"]


class Stream:
    """A file decoded as it's needed: float32, a few seconds ahead of the reading, so that only that much of it is
    ever in memory (and the decoding goes on while what was read is being worked on)."""

    BLOCK = 1 << 16                # frames decoded at a time
    AHEAD = 8                      # blocks kept ready (12 seconds; 4 MB of stereo)

    def __init__(self, path, sr: int = SR, channels: int = 2, start: float | None = None,
                 duration: float | None = None, af: str | None = None):
        self.path, self.channels = path, channels
        self._err = tempfile.TemporaryFile()
        self._proc = subprocess.Popen(_decode_cmd(path, sr, channels, start, duration, af), stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=self._err, **_no_window())
        self._q: queue.Queue = queue.Queue(self.AHEAD)
        self._now: np.ndarray | None = None        # what's left of the block being read
        self._ended = self._closed = False
        self._thread = threading.Thread(target=self._fill, name="decode", daemon=True)
        self._thread.start()

    def _fill(self):
        size = self.BLOCK * self.channels * 4
        block: np.ndarray | None = None
        while not self._closed:
            try:
                raw = self._proc.stdout.read(size)
                m = len(raw) // (4 * self.channels)
                block = np.frombuffer(raw, np.float32, m * self.channels).reshape(m, self.channels).T if m else None
            except (OSError, ValueError, MemoryError):
                block = None
            while not self._closed:
                try:
                    self._q.put(block, timeout=0.2)              # (None: that was all of it)
                    break
                except queue.Full:
                    continue
            if block is None:
                return

    def _next(self) -> bool:
        """Make sure there's something in self._now. False at the end of the file."""
        while not self._ended and (self._now is None or not self._now.shape[1]):
            self._now = self._q.get()
            if self._now is None:
                self._ended = True
                if self._proc.wait() != 0:
                    raise AudioError(f"ffmpeg could not decode {self.path}: {self._said()}")
        return not self._ended

    def _said(self) -> str:
        self._err.seek(0)
        return self._err.read().decode(errors="replace")[:400]

    def read_into(self, out: np.ndarray) -> int:
        """Fill `out` (channels, n) with what comes next. Returns how much there was (less than n: the end)."""
        have, n = 0, out.shape[1]
        while have < n and self._next():
            take = min(n - have, self._now.shape[1])
            out[:, have:have + take] = self._now[:, :take]
            self._now = self._now[:, take:]
            have += take
        return have

    def skip(self, n: int) -> None:
        while n > 0 and self._next():
            take = min(n, self._now.shape[1])
            self._now = self._now[:, take:]
            n -= take

    def close(self) -> None:
        self._closed = True
        try:
            self._proc.kill()
        except OSError:
            pass
        while True:                                # (the thread may be waiting to hand something over)
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        self._thread.join(2)
        for f in (self._proc.stdout, self._err):
            try:
                f.close()
            except (OSError, ValueError):
                pass
        self._proc.wait()


def decode(path, sr: int = SR, channels: int = 2, start: float | None = None,
           duration: float | None = None, af: str | None = None) -> np.ndarray:
    """Decode to float32, shape (channels, samples). `start`/`duration` are in
    source seconds; `af` is an optional ffmpeg audio filter chain."""
    room = int((duration if duration is not None else 240.0) * sr) + sr
    out = np.empty((channels, room), np.float32)       # (read straight into its place: no second copy of the song)
    n = 0
    s = Stream(path, sr, channels, start, duration, af)
    try:
        while True:
            got = s.read_into(out[:, n:])
            n += got
            if n < out.shape[1]:
                break
            more = np.empty((channels, out.shape[1] * 3 // 2), np.float32)
            more[:, :n] = out
            out = more
    finally:
        s.close()
    if out.shape[1] > n + 2 * sr:                      # (much shorter than there was room for: give the rest back)
        return out[:, :n].copy()
    return out[:, :n]


def to_wav(path, out_path, sr: int = SR, channels: int = 2) -> Path:
    """Decode to a 16-bit WAV file, for looking at with Sound."""
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-i", str(path), "-vn", "-ac", str(channels), "-ar", str(sr),
           "-c:a", "pcm_s16le", "-rf64", "auto", "-f", "wav", str(out_path)]
    proc = subprocess.run(cmd, capture_output=True, **_no_window())
    if proc.returncode != 0:
        raise AudioError(f"ffmpeg could not decode {path}: {proc.stderr.decode(errors='replace')[:400]}")
    return Path(out_path)


def read_tags(path) -> dict:
    """Title / artist / album, falling back to the file name."""
    p = Path(path)
    tags = {"title": p.stem, "artist": "", "album": ""}
    try:
        import mutagen

        mf = mutagen.File(str(p), easy=True)
        if mf is not None and mf.tags:
            for key in ("title", "artist", "album"):
                val = mf.tags.get(key)
                if val:
                    tags[key] = str(val[0]).strip() or tags[key]
    except Exception:
        pass
    if not tags["artist"] and " - " in tags["title"] and tags["title"] == p.stem:
        artist, _, title = tags["title"].partition(" - ")
        tags["artist"], tags["title"] = artist.strip(), title.strip()
    return tags


def extract_cover(path, out_path) -> bool:
    """Pull embedded cover art to a jpg/png (used later by the video exporter)."""
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-y"]
    if is_video_file(path):
        cmd += ["-ss", "1"]                       # a frame from just inside the video (the very first is often black)
    cmd += ["-i", str(path), "-an", "-frames:v", "1", str(out_path)]
    return subprocess.run(cmd, capture_output=True, **_no_window()).returncode == 0 and Path(out_path).exists()


WAV_LIMIT = 0xFFFFFFFF          # bytes a plain WAV file can hold


def put_in_place(part, out_path) -> Path:
    """Give a finished file its name. -> the name it got. (Should the file that had that name be in use, by a player say,
    the new one goes beside it as "name (2)" rather than being lost.)"""
    first = out_path = Path(out_path)
    for k in range(1, 21):
        for wait in (0, .2, .6, 1.2) if k == 1 else (0,):      # (a virus scanner lets go after a moment)
            time.sleep(wait)
            try:
                Path(part).replace(out_path)
                return out_path
            except PermissionError:
                if k == 20:
                    raise
        out_path = first.with_name(f"{first.stem} ({k + 1}){first.suffix}")
    raise AssertionError


def writable(path) -> Path:
    """This file, or, if there's one already and it's in use, one beside it: "name (2)"."""
    first = path = Path(path)
    for k in range(2, 21):
        if not path.exists():
            return path
        try:
            with open(path, "r+b"):
                return path
        except OSError:
            path = first.with_name(f"{first.stem} ({k}){first.suffix}")
    return first


def _no_window(gentle: bool = False) -> dict:
    """For starting another program: no console window on Windows. gentle: it lets everything else go first (long
    jobs that would keep every core busy)."""
    return {"creationflags": 0x08000000 | (0x4000 if gentle else 0)} if sys.platform == "win32" else {}


def go_gently(pid: int) -> None:
    """The same as _no_window(gentle=True) on Linux and macOS, once the program has been started."""
    if hasattr(os, "setpriority"):
        try:
            os.setpriority(os.PRIO_PROCESS, pid, 5)
        except OSError:
            pass


class Writer:
    """An audio file written a stretch at a time, in any of the formats in formats.py. `quality`: which one, as formats.find
    takes it (without it: 24-bit, or 320 kbps for an mp3). `frames`: about how long it will be at most (a WAV over 4 GB has to be
    an RF64, and that's settled at the start)."""

    def __init__(self, path, sr: int = SR, channels: int = 2, frames: int = 0, metadata: dict | None = None, quality: str | None = None):
        from . import formats
        self.path, self.sr, self.channels = Path(path), sr, channels
        self.frames = 0                   # written so far
        self._file = self._proc = self._err = None
        try:
            self.format, q = formats.find(path, quality)
        except ValueError as e:
            raise AudioError(str(e)) from None
        self._coarse = np.random.default_rng(0) if q.bits == 16 else None      # rounded to 16 bits: see write()
        size = frames * channels * q.bits // 8 + 4096
        if self.format.key == "wav":      # a plain WAV can't be over 4 GB (about 6 3/4 hours at 24-bit): RF64 can
            self._file = sf.SoundFile(str(self.path), "w", sr, channels, subtype="FLOAT" if q.bits == 32 else f"PCM_{q.bits}",
                                      format="RF64" if size >= WAV_LIMIT else "WAV")
        elif self.format.key == "flac":
            self._file = sf.SoundFile(str(self.path), "w", sr, channels, subtype=f"PCM_{q.bits}", format="FLAC", compression_level=1.0)
        else:
            if self.format.key == "aiff" and size >= WAV_LIMIT:
                raise AudioError("This mix is too long for an AIFF file, which can't be over 4 GB. Choose WAV or FLAC instead.")
            cmd = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(channels),
                   "-i", "-", "-c:a", self.format.encoder, *q.ffmpeg, *self.format.ffmpeg]
            for k, v in (metadata or {}).items():
                cmd += ["-metadata", f"{k}={v}"]
            self._err = tempfile.TemporaryFile()
            self._proc = subprocess.Popen(cmd + [str(self.path)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                          stderr=self._err, **_no_window())

    def write(self, audio: np.ndarray) -> None:
        """(channels, n) float samples, following on from the last."""
        b = np.ascontiguousarray(np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0).T)
        if self._coarse is not None:      # a little noise before rounding keeps quiet parts and fades smooth
            r = self._coarse
            b = np.clip(np.rint(b * 32768 + r.random(b.shape, np.float32) - r.random(b.shape, np.float32)), -32768, 32767)
            b = b.astype(np.int16) if self._proc is None else np.ascontiguousarray(b / 32768, dtype=np.float32)
        if self._proc is not None:
            try:
                self._proc.stdin.write(b)
            except (BrokenPipeError, OSError):
                raise AudioError(f"{self.format.name} encode failed: {self._said()}") from None
        else:
            self._file.write(b)
        self.frames += len(b)

    def _said(self) -> str:
        self._proc.wait()
        self._err.seek(0)
        return self._err.read().decode(errors="replace")[:400]

    def close(self) -> None:
        """Finish the file."""
        if self._file is not None:
            self._file.close()
            self._file = None
        if self._proc is not None:
            proc, self._proc = self._proc, None
            try:
                proc.stdin.close()
            except OSError:
                pass
            code = proc.wait()
            self._err.seek(0)
            said = self._err.read().decode(errors="replace")[:400]
            self._err.close()
            if code != 0:
                raise AudioError(f"{self.format.name} encode failed: {said}")

    def discard(self) -> None:
        """It isn't wanted after all (cancelled, or something went wrong): stop, and delete what there is of it."""
        if self._proc is not None:
            self._proc.kill()
            self._proc.wait()
            self._proc = None
            self._err.close()
        if self._file is not None:
            self._file.close()
            self._file = None
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


class Sound:
    """An audio file looked at like an array (channels, n): sound[:, a:b] reads just that stretch, so a mix of any
    length can be saved in another format, or listened to by the visuals, without loading it."""

    AHEAD, BACK = 1 << 17, 1 << 14         # read this much at a time, from a little before what was asked for

    def __init__(self, path):
        self.path = Path(path)
        self._f = sf.SoundFile(str(path))
        self.shape = (self._f.channels, self._f.frames)
        self.sr = self._f.samplerate
        self._at, self._x = 0, np.zeros((self._f.channels, 0), np.float32)
        self._lock = threading.Lock()

    def __getitem__(self, idx) -> np.ndarray:
        s = idx[1]
        a = max(0, s.start or 0)
        b = self.shape[1] if s.stop is None else min(self.shape[1], s.stop)
        if b <= a:
            return np.zeros((self.shape[0], 0), np.float32)
        with self._lock:
            if a < self._at or b > self._at + self._x.shape[1]:
                self._at = max(0, a - self.BACK)
                self._f.seek(self._at)
                self._x = self._f.read(max(b - self._at, self.AHEAD), dtype="float32", always_2d=True).T
            return self._x[:, a - self._at:b - self._at]

    def close(self) -> None:
        self._f.close()


def write_audio(path, audio, sr: int = SR, metadata: dict | None = None, quality: str | None = None) -> None:
    """Write (2, n) float audio (an array or a Sound). quality: see Writer."""
    n = audio.shape[1]
    step = 30 * sr                        # written half a minute at a time: a long mix is never copied whole
    w = Writer(path, sr, audio.shape[0], n, metadata, quality)
    try:
        for a in range(0, n, step):
            w.write(audio[:, a:a + step])
        w.close()
    except BaseException:
        w.discard()
        raise
