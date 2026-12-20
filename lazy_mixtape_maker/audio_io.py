"""Decoding and encoding. Everything goes through a local ffmpeg binary, so
mp3 / wav / flac / m4a all work the same way and nothing touches the network."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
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
        err = subprocess.run([ffmpeg(), "-hide_banner", "-nostdin", "-i", key], capture_output=True, text=True,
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


def decode(path, sr: int = SR, channels: int = 2, start: float | None = None,
           duration: float | None = None, af: str | None = None) -> np.ndarray:
    """Decode to float32, shape (channels, samples). `start`/`duration` are in
    source seconds; `af` is an optional ffmpeg audio filter chain."""
    cmd = [ffmpeg(), "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.6f}"]
    if duration is not None:
        cmd += ["-t", f"{duration:.6f}"]
    cmd += ["-i", str(path), "-vn"]
    if af:
        cmd += ["-af", af]
    cmd += ["-f", "f32le", "-acodec", "pcm_f32le", "-ac", str(channels), "-ar", str(sr), "-"]
    proc = subprocess.run(cmd, capture_output=True)
    if proc.returncode != 0:
        raise AudioError(f"ffmpeg could not decode {path}: {proc.stderr.decode(errors='replace')[:400]}")
    data = np.frombuffer(proc.stdout, dtype=np.float32)
    data = data[: len(data) // channels * channels]
    return np.ascontiguousarray(data.reshape(-1, channels).T)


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
    return subprocess.run(cmd, capture_output=True).returncode == 0 and Path(out_path).exists()


WAV_LIMIT = 0xFFFFFFFF          # bytes a plain WAV file can hold


def _no_window() -> dict:
    return {"creationflags": 0x08000000} if sys.platform == "win32" else {}      # (no console window on Windows)


def write_audio(path, audio: np.ndarray, sr: int = SR, metadata: dict | None = None) -> None:
    """Write (2, n) float audio. wav = 24-bit, flac = 24-bit (max compression),
    mp3 = 320 kbps CBR."""
    path = Path(path)
    ext = path.suffix.lower()
    n = audio.shape[1]
    step = 30 * sr                        # written half a minute at a time: a long mix is never copied whole

    def blocks():
        for a in range(0, n, step):
            yield np.clip(np.asarray(audio[:, a:a + step], dtype=np.float32), -1.0, 1.0).T
    if ext in (".wav", ".flac"):
        if ext == ".wav":                 # a plain WAV can't be over 4 GB (about 6 3/4 hours at 24-bit): RF64 can
            fmt = "RF64" if n * audio.shape[0] * 3 + 1024 >= WAV_LIMIT else "WAV"
            f = sf.SoundFile(str(path), "w", sr, audio.shape[0], subtype="PCM_24", format=fmt)
        else:
            f = sf.SoundFile(str(path), "w", sr, audio.shape[0], subtype="PCM_24", format="FLAC",
                             compression_level=1.0)
        with f:
            for b in blocks():
                f.write(b)
    elif ext == ".mp3":
        cmd = [ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(audio.shape[0]),
               "-i", "-", "-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3"]
        for k, v in (metadata or {}).items():
            cmd += ["-metadata", f"{k}={v}"]
        cmd.append(str(path))
        import tempfile
        with tempfile.TemporaryFile() as err:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err,
                                    **_no_window())
            broken = False
            try:
                for b in blocks():
                    proc.stdin.write(np.ascontiguousarray(b).tobytes())
            except (BrokenPipeError, OSError):
                broken = True
            finally:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            code = proc.wait()
            if code != 0 or broken:
                err.seek(0)
                raise AudioError(f"mp3 encode failed: {err.read().decode(errors='replace')[:400]}")
    else:
        raise AudioError(f"Unsupported output format '{ext}'. Use .wav, .mp3 or .flac.")
