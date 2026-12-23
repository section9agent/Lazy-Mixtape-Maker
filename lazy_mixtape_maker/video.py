"""Video export: Shadertoy-style visuals blended like the music, with the cover art,
artist and title of the current song in the lower-left corner. Output is an .mp4
(H.264 + AAC) encoded by ffmpeg; frames are rendered headless with OpenGL."""
from __future__ import annotations

import math
import queue
import random
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from . import audio_io, gpu, prefs
from .analysis import SongAnalysis
from .audio_io import SR
from .plan import MixPlan, timeline
from .transitions import KIND as _KIND, GL_ID, GLSL as _TRANS_GLSL, TransitionParams, ease as _ease, resolve as _resolve_transition
from .visuals import BUILTIN, Shader, ShaderError, ShaderLibrary, VERTEX, compile_program, make_context, sampler_type

MODES = ("auto", "random", "per_song", "single")
MODE_LABELS = {
    "auto": "Let the app choose",
    "random": "Random visual for each song",
    "per_song": "I choose per song",
    "single": "One visual for the whole video",
}


class Cancelled(RuntimeError):
    pass


# ----------------------------------------------------------------------- settings
@dataclass
class VideoSettings:
    mode: str = "auto"
    single_shader: str = "builtin:plasma"
    assignments: dict[str, str] = field(default_factory=dict)   # track uid -> shader id you chose (per_song)
    auto_picks: dict[str, str] = field(default_factory=dict)    # track uid -> the app's pick, kept as it was when
                                                                # you switched to "I choose per song" (a new mix re-picks)
    clips: dict[str, str] = field(default_factory=dict)         # track uid -> the video clip last chosen for it (to switch back to)
    width: int = 1280
    height: int = 720
    fps: int = 30
    seed: int = field(default_factory=lambda: random.randrange(1, 1 << 30))   # reshuffles the random picks
    blend: float = 6.0               # visual cross-fade length (studio; mixes follow the audio blend)
    show_overlay: bool = True        # cover art + artist/title, lower left
    transition: dict = field(default_factory=lambda: TransitionParams().to_dict())    # default for every boundary
    transitions: dict[str, dict] = field(default_factory=dict)   # incoming track / marker uid -> its own settings
    use_video: bool = True           # video files in the mix / studio supply the picture instead of a visual
    visual_source: str = "all"       # what the app picks from: all | shadertoy | milkdrop | jaguar
    video_fit: str = "blur"          # video files that aren't the video's shape: "blur" (whole, over a blurred,
                                     # zoomed-in copy of itself) or "fill" (zoomed in to fill it, the edges cut off)
    fits: dict[str, str] = field(default_factory=dict)   # track uid -> its own choice of the above
    crf: int = 18                    # x264 quality (lower = better)
    preset: str = "medium"           # x264 speed preset

    def to_dict(self) -> dict:
        return asdict(self)

    def fit_for(self, uid: str | None) -> str:
        """How the video shown for track (or studio marker) `uid` fits the frame: "blur" or "fill"."""
        f = self.fits.get(uid) if uid else None
        return f if f in FITS else (self.video_fit if self.video_fit in FITS else "blur")

    @classmethod
    def from_dict(cls, d: dict | None) -> "VideoSettings":
        d = d or {}
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


def shows_own_video(vs: VideoSettings, uid: str, path) -> bool:
    """Is a song's own picture shown? Yes for every video file, unless you picked something else for that song
    ("@auto": a visual that the app picks) or turned it off for the whole mix ("@video": this one still does)."""
    if not path or not audio_io.is_video_file(path):
        return False
    own = vs.assignments.get(uid, "") if vs.mode == "per_song" else ""
    return own == "@video" or (not own and vs.use_video)


def load_from_session(session) -> VideoSettings:
    return VideoSettings.from_dict(session.extra.get("video"))


def attach_to_session(session, vs: VideoSettings, shaders: ShaderLibrary, plan: MixPlan | None = None) -> None:
    """Store the video settings plus the code of every user shader they use, so a
    shared session file brings its visuals along."""
    session.extra["video"] = vs.to_dict()
    used = {v for v in vs.assignments.values() if not str(v).startswith("@")} | {vs.single_shader}
    session.extra["shaders"] = shaders.export_used(used)


def restore_from_session(session, shaders: ShaderLibrary) -> VideoSettings:
    shaders.import_embedded(session.extra.get("shaders", {}))
    return load_from_session(session)


# ------------------------------------------------------------ choosing the visuals
def _song_energy(an: SongAnalysis, t) -> float:
    """0..1 'how intense is this song' from tempo and bar energy of the part that plays."""
    tempo = min(1.0, max(0.0, (an.bpm - 80.0) / 80.0))
    be = an.bar_energy
    if be:
        i0 = max(0, int((t.src_start - an.bar_energy_origin) / an.bar_length))
        i1 = max(i0 + 1, int((t.src_end - an.bar_energy_origin) / an.bar_length))
        seg = be[i0:i1] or be
        dens = float(np.mean(seg))
        top = max(be) or 1.0
        dens = min(1.0, dens / top)
    else:
        dens = 0.5
    return 0.45 * tempo + 0.55 * dens


_ENERGY_ORDER = {"calm": 0, "mid": 1, "high": 2}


def pick_visuals(keys: list[str], energies: list[float | None], vs: VideoSettings,
                 shaders: ShaderLibrary) -> list[str]:
    """One shader id per item (song / marker) according to vs.mode.

    'random' and 'auto' draw from the *whole* pool: a pick is not allowed to be any of the last few,
    and the more often a visual has already been used the less likely it is, so every visual gets a
    turn before any repeats. 'auto' additionally leans towards visuals whose energy suits the song
    (a gentle weight, not a filter, so it never collapses to two favourites)."""
    pool = [s for s in shaders.all() if not s.warnings or s.builtin] or list(BUILTIN.values())
    src = getattr(vs, "visual_source", "all")
    if src in ("shadertoy", "milkdrop", "jaguar"):
        from .visuals import source_of
        pool = [s for s in pool if source_of(s) == src] or pool   # none of that kind: use them all
    ids = [s.id for s in pool]
    n = len(keys)
    if not n:
        return []
    single = vs.single_shader if shaders.get(vs.single_shader) else ids[0]
    if vs.mode == "single":
        return [single] * n
    rng = random.Random(f"{vs.seed}:visuals")
    uses = {i: 0 for i in ids}
    recent: list[str] = []
    memory = min(max(1, len(ids) // 2), 5) if len(ids) > 1 else 0
    energy_of = {s.id: _ENERGY_ORDER.get(s.energy, 1) for s in pool}
    out: list[str] = []
    for key, e in zip(keys, energies):
        fixed = (vs.assignments.get(key) or getattr(vs, "auto_picks", {}).get(key, "")) if vs.mode == "per_song" else ""
        if fixed and (shaders.get(fixed) or str(fixed).startswith("@clip:")):
            pick = fixed
        else:
            ok = [i for i in ids if i not in recent[-memory:]] if memory else list(ids)
            weights = []
            for i in ok:
                w = 1.0 / (1.0 + uses[i]) ** 1.5
                if vs.mode != "random" and e is not None:
                    want = 0 if e < 0.42 else 1 if e < 0.62 else 2
                    w *= (3.0, 1.6, 0.6)[abs(energy_of[i] - want)]
                weights.append(w)
            pick = rng.choices(ok, weights=weights)[0]
        uses[pick] = uses.get(pick, 0) + 1
        recent.append(pick)
        out.append(pick)
    return out


def carry_choices(vs: VideoSettings, old_plan: MixPlan, new_plan: MixPlan) -> None:
    """After a new mix: the visuals, clips, video shapes and video transitions you chose for songs move to the
    same songs in the new mix (a song twice keeps its choices in order). What the app picked is picked again."""
    by_song: dict[str, list[str]] = {}
    for t in old_plan.tracks:
        by_song.setdefault(t.song_id, []).append(t.uid)
    old_uids = {t.uid for t in old_plan.tracks}
    new_of: dict[str, str] = {}
    for t in new_plan.tracks:                      # a locked song keeps its own place (and uid)
        if t.uid in old_uids:
            new_of[t.uid] = t.uid
            by_song.get(t.song_id, []).remove(t.uid) if t.uid in by_song.get(t.song_id, []) else None
    for t in new_plan.tracks:
        if t.uid not in old_uids and by_song.get(t.song_id):
            new_of[by_song[t.song_id].pop(0)] = t.uid
    for name in ("assignments", "clips", "fits", "transitions"):
        d = getattr(vs, name)
        setattr(vs, name, {new_of[k]: v for k, v in d.items() if k in new_of})
    vs.auto_picks = {}


def resolve_assignments(plan: MixPlan, lib: dict[str, SongAnalysis], vs: VideoSettings,
                        shaders: ShaderLibrary) -> list[str]:
    """One shader id per track, according to the chosen mode."""
    keys = [t.uid for t in plan.tracks]
    energies = [_song_energy(lib[t.song_id], t) for t in plan.tracks]
    return pick_visuals(keys, energies, vs, shaders)


# ------------------------------------------------------------------ cover-art card
_FONT_BOLD = ["segoeuib.ttf", "arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf",
              "NotoSans-Bold.ttf", "Helvetica.ttc"]
_FONT_REG = ["segoeui.ttf", "arial.ttf", "Arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf",
             "NotoSans-Regular.ttf", "Helvetica.ttc"]


def _font(names, size):
    from PIL import ImageFont

    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except Exception:  # noqa: BLE001
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # very old Pillow
        return ImageFont.load_default()


def _ellipsize(draw, text, font, max_w):
    if draw.textlength(text, font=font) <= max_w:
        return text
    while len(text) > 1 and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text.rstrip() + "…"


def _placeholder_cover(seed_text: str, size: int):
    from PIL import Image, ImageDraw

    rnd = random.Random(seed_text)
    c1 = tuple(rnd.randint(40, 200) for _ in range(3))
    c2 = tuple(rnd.randint(40, 200) for _ in range(3))
    img = Image.new("RGB", (size, size))
    px = img.load()
    for y in range(size):
        for x in range(size):
            k = (x + y) / (2 * size)
            px[x, y] = tuple(int(a + (b - a) * k) for a, b in zip(c1, c2))
    d = ImageDraw.Draw(img)
    f = _font(_FONT_BOLD, int(size * 0.5))
    ch = (seed_text.strip()[:1] or "♪").upper()
    w = d.textlength(ch, font=f)
    d.text(((size - w) / 2, size * 0.16), ch, font=f, fill=(255, 255, 255))
    return img


def make_card(artist: str, title: str, cover_path: str | None, frame_h: int, max_w: int):
    """Rounded dark card: cover art on the left, artist and title on the right (RGBA)."""
    from PIL import Image, ImageDraw

    s = frame_h / 720.0
    pad, cover = int(14 * s), int(92 * s)
    f_title, f_artist = _font(_FONT_BOLD, int(27 * s)), _font(_FONT_REG, int(20 * s))
    probe = ImageDraw.Draw(Image.new("RGB", (4, 4)))
    text_w_max = max(int(160 * s), max_w - cover - 3 * pad)
    title = _ellipsize(probe, title or "Unknown title", f_title, text_w_max)
    artist = _ellipsize(probe, artist, f_artist, text_w_max) if artist else ""
    tw = max(probe.textlength(title, font=f_title), probe.textlength(artist, font=f_artist) if artist else 0)
    w, h = int(cover + 3 * pad + tw), cover + 2 * pad
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(14 * s), fill=(8, 8, 14, 175))
    art = None
    if cover_path:
        try:
            art = Image.open(cover_path).convert("RGB")
            m = min(art.size)
            art = art.crop(((art.width - m) // 2, (art.height - m) // 2, (art.width + m) // 2, (art.height + m) // 2))
        except Exception:  # noqa: BLE001
            art = None
    if art is None:
        art = _placeholder_cover(title or artist, 256)
    art = art.resize((cover, cover), Image.LANCZOS)
    mask = Image.new("L", (cover, cover), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, cover - 1, cover - 1), radius=int(8 * s), fill=255)
    card.paste(art, (pad, pad), mask)
    tx = pad + cover + pad
    if artist:
        d.text((tx, pad + int(10 * s)), title, font=f_title, fill=(255, 255, 255, 255))
        d.text((tx, pad + int(10 * s) + int(38 * s)), artist, font=f_artist, fill=(215, 215, 225, 255))
    else:
        d.text((tx, pad + cover / 2 - int(17 * s)), title, font=f_title, fill=(255, 255, 255, 255))
    return card


# -------------------------------------------------------------------- audio -> texture
class _Mono:
    """The mix in mono, worked out a slice at a time as it's asked for (a long mix, from the disk, is never
    loaded whole)."""

    def __init__(self, mix: np.ndarray):
        self.mix = mix

    def __len__(self):
        return self.mix.shape[1]

    def __getitem__(self, s):
        return np.asarray(self.mix[:, s], dtype=np.float32).mean(axis=0)


class AudioTexture:
    """Shadertoy's music input: a 512x2 texture, row 0 = spectrum, row 1 = waveform."""

    def __init__(self, mix: np.ndarray | None, sr: int = SR):
        self.sr = sr
        self.N = 1024 if sr <= 24000 else 2048        # 512 bins spanning 0 .. ~11 kHz either way
        self.mono = None if mix is None else _Mono(mix)
        self.win = np.hanning(self.N).astype(np.float32)
        self.prev = np.zeros(512, dtype=np.float32)

    def at(self, t: float) -> np.ndarray:
        out = np.zeros((2, 512), dtype=np.float32)
        if self.mono is None:  # silent / preview: a gentle moving fake so reactive shaders aren't dead
            x = np.linspace(0, 1, 512)
            out[0] = np.clip((0.55 + 0.35 * np.sin(t * 3.1 + x * 9)) * np.exp(-x * 6), 0, 1)
            out[1] = 0.5 + 0.3 * np.sin(x * 40 + t * 12) * 0.5
            return out
        end = int(t * self.sr)
        seg = self.mono[max(0, end - self.N):end]
        if len(seg) < self.N:
            seg = np.pad(seg, (self.N - len(seg), 0))
        spec = np.abs(np.fft.rfft(seg * self.win))[:512] / self.N
        db = 20.0 * np.log10(spec + 1e-9)
        cur = np.clip((db + 100.0) / 70.0, 0.0, 1.0).astype(np.float32)   # WebAudio-style -100..-30 dB
        self.prev = 0.7 * self.prev + 0.3 * cur
        out[0] = self.prev
        out[1] = np.clip(seg[-512:] * 0.5 + 0.5, 0.0, 1.0)
        return out


def _level(mono: np.ndarray, sr: int, N: int, win: np.ndarray, t: float) -> float:
    """Bass level 0..1 of the N samples ending at t (stateless, so scrubbing works)."""
    end = int(t * sr)
    if end <= 0:
        return 0.0
    seg = mono[max(0, end - N):end]
    if len(seg) < N:
        seg = np.pad(seg, (N - len(seg), 0))
    spec = np.abs(np.fft.rfft(seg * win)) / N
    top = max(3, int(160.0 / (sr / N)))               # up to ~160 Hz
    db = 20.0 * np.log10(float(np.sqrt(np.mean(spec[1:top] ** 2))) + 1e-9)
    return float(np.clip((db + 78.0) / 36.0, 0.0, 1.0))


def audio_features(a: "AudioTexture", t: float) -> tuple[float, float]:
    """(bass, pulse) for the rhythm transitions: how loud the low end is, and how sharply it just rose (a kick)."""
    if a.mono is None:                                # no audio yet: a gentle 2 Hz fake so the effects can be seen
        ph = (t * 2.0) % 1.0
        return 0.5 + 0.3 * math.sin(t * 6.0), max(0.0, 1.0 - ph * 4.0)
    now = _level(a.mono, a.sr, a.N, a.win, t)
    before = 0.5 * (_level(a.mono, a.sr, a.N, a.win, t - 0.11) + _level(a.mono, a.sr, a.N, a.win, t - 0.24))
    return now, float(np.clip((now - before) * 4.0, 0.0, 1.0))


# ------------------------------------------------------------------------ video files as pictures
KIND_RHYTHM = {k for k, v in _KIND.items() if v == "rhythm"}


FITS = {"blur": "Blurred background (shows the whole video)", "fill": "Fill the frame (cuts the edges off)"}


def fit_filter(path, w: int, h: int, fps: int, fit: str = "blur") -> str:
    """ffmpeg filter that fits a video to w x h. A video the frame's shape just fills it. Any other shape (portrait,
    square, 4:3, ultra-wide...) is, with fit "blur", shown whole in the middle over a zoomed-in, blurred copy of
    itself that fills the rest of the frame, as phones and TV news show them; with fit "fill", zoomed in until it
    fills the frame, the edges that don't fit cut off."""
    size = audio_io.video_size(path) if fit != "fill" else None
    if size is None or abs(math.log((size[0] / max(1, size[1])) / (w / max(1, h)))) < 0.03:
        return f"fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    bw, bh = max(2, w // 4 // 2 * 2), max(2, h // 4 // 2 * 2)       # (the blur is done small: quick, and softer)
    r = max(2, min(bw, bh) // 10)
    return (f"fps={fps},split[a][b];"
            f"[a]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur={r}:3,"
            f"scale={w}:{h},eq=brightness=-0.08:saturation=0.85[bg];"
            f"[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2")


class VideoSource:
    """Plays a video file as frames of a given size (cover-fit, so it fills the picture), sequentially through
    one ffmpeg process. Asking for an earlier time, or a much later one, restarts it there."""

    FPS = 30

    def __init__(self, path, w: int, h: int, loop: bool = False, fit: str = "blur"):
        self.path, self.w, self.h, self.loop, self.fit = str(path), int(w), int(h), loop, fit
        self.proc = None
        self.starts = 0            # how many times decoding (re)started - a loop plays on without restarting
        self.t_cur = -1.0          # source time of self.frame
        self.frame: bytes | None = None
        self.eof = False
        self.used = -1             # the renderer's tick when it was last shown
        self._dur: float | None = None

    @property
    def duration(self) -> float:
        if self._dur is None:
            from .studio import probe_duration
            self._dur = probe_duration(self.path) or 1e9
        return self._dur

    def _looping(self) -> bool:
        return self.loop and 0 < self.duration < 1e8

    def _start(self, at: float):
        """Decode from `at`. A loop is decoded round and round by ffmpeg itself (no gap or hitch at the loop point);
        its times then keep counting up past the clip's length, and `at` may be any time, even negative."""
        self.close()
        self.starts += 1
        looping = self._looping()
        ss = (at % self.duration) if looping else max(0.0, at)
        cmd = [audio_io.ffmpeg(), "-v", "error", "-nostdin"] + (["-stream_loop", "-1"] if looping else []) + [
               "-ss", f"{ss:.3f}", "-i", self.path, "-an",
               "-vf", fit_filter(self.path, self.w, self.h, self.FPS, self.fit), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=self.w * self.h * 3,
                                     **audio_io._no_window())
        self.t_cur, self.eof = (at if looping else max(0.0, at)) - 1.0 / self.FPS, False
        self._advance(1)

    def _advance(self, n: int) -> None:
        size = self.w * self.h * 3
        for _ in range(max(0, n)):
            buf = self.proc.stdout.read(size) if self.proc else b""
            if len(buf) < size:
                self.eof = True
                return
            self.frame = buf
            self.t_cur += 1.0 / self.FPS

    def frame_at(self, s: float) -> bytes | None:
        """RGB bytes, top row first, of the picture at source time s."""
        if not self._looping():
            s = max(0.0, s)
        back = self.proc is None or s < self.t_cur - 0.5 / self.FPS
        far = self.proc is not None and s > self.t_cur + 2.0
        if back or far:
            self._start(s)
        elif not self.eof:
            self._advance(int(round((s - self.t_cur) * self.FPS)))
        return self.frame

    def near(self, s: float) -> bool:
        """Would showing source time s just play on from here (without starting again)?"""
        return self.proc is not None and self.t_cur - 0.5 / self.FPS <= s <= self.t_cur + 0.5

    def close(self):
        if self.proc is not None:
            try:
                self.proc.kill()
                self.proc.stdout.close()
                self.proc.wait(2)                      # (so it doesn't linger as a finished process)
            except Exception:  # noqa: BLE001
                pass
            self.proc = None


# ------------------------------------------------------------------------ GL drawing
_COMPOSITE_FS = """#version 330 core
uniform sampler2D cardA; uniform sampler2D cardB;
uniform float alphaA; uniform float alphaB; uniform float fade;
uniform vec4 rectA; uniform vec4 rectB;
out vec4 o;
""" + _TRANS_GLSL + """
vec3 overlayCard(vec3 col, sampler2D tex, vec4 rect, float a, vec2 uv){
    if (a <= 0.0) return col;
    vec2 q = (uv - rect.xy) / (rect.zw - rect.xy);
    if (q.x < 0.0 || q.y < 0.0 || q.x > 1.0 || q.y > 1.0) return col;
    vec4 c = textureLod(tex, q, 0.0);
    return mix(col, c.rgb, c.a * a);
}
void main(){
    vec2 uv = gl_FragCoord.xy / res;
    vec3 col = (tP >= 0.9999) ? B(uv) : transitionColor(uv);
    col = overlayCard(col, cardA, rectA, alphaA, uv);
    col = overlayCard(col, cardB, rectB, alphaB, uv);
    o = vec4(clamp(col, 0.0, 1.0) * fade, 1.0);
}
"""


def _set(prog, name, value):
    if name in prog:
        try:
            prog[name].value = value
        except Exception:  # noqa: BLE001
            pass


def _decode_clip(path, seconds: float = 12.0, fps: int = 12, size=(320, 180)):
    """Decode (the first seconds of) a video clip into small RGB frames, bottom row first, to loop as a texture."""
    import subprocess

    import imageio_ffmpeg

    w, h = size
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-i", str(path), "-t", str(seconds), "-an",
           "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    raw = subprocess.run(cmd, capture_output=True, timeout=120, **audio_io._no_window()).stdout
    n = len(raw) // (w * h * 3)
    if n < 1:
        raise ValueError("no video frames could be read")
    arr = np.frombuffer(raw[: n * w * h * 3], dtype=np.uint8).reshape(n, h, w, 3)
    return [np.ascontiguousarray(a[::-1]) for a in arr], fps, (w, h)


VOLUME_SIZE = 64          # a Volume pass's 3D texture: 64 x 64 x 64
CUBE_SIZE = 256           # each face of a Cube pass's cubemap


class _ShaderInstance:
    """One shader ready to draw: every pass compiled, buffer textures allocated.
    Buffers keep their contents between frames (feedback effects) and are cleared
    whenever the shader's clock jumps back, i.e. when its song starts again.

    As on Shadertoy: Buffer A-D are full-frame float textures; a Volume pass fills a 3D texture (drawn a slice at
    a time); a Cube pass fills a cubemap (a face at a time). Each input is read with the filter and wrap it was
    set to on Shadertoy (nearest / linear / mipmap, clamp / repeat)."""

    def __init__(self, r: "GLRenderer", shader: Shader):
        self.r, self.shader = r, shader
        raw = shader.passes or [{"name": "Image", "type": "image", "code": shader.source, "inputs": None}]
        common = next((p["code"] for p in raw if p.get("type") == "common"), "")
        self.passes = []
        for p in raw:
            if p.get("type") == "common":
                continue
            kind = p.get("type", "image")
            prog = compile_program(r.ctx, p["code"], buffer=kind == "buffer", common=common,
                                   inputs=p.get("inputs"), kind=kind)
            vao = r.ctx.vertex_array(prog, [(r.vbo, "2f", "p")])
            for i in range(4):
                _set(prog, f"iChannel{i}", i)
            res = {"volume": (float(VOLUME_SIZE),) * 3, "cubemap": (float(CUBE_SIZE), float(CUBE_SIZE), 1.0)}
            _set(prog, "iResolution", res.get(kind, (float(r.w), float(r.h), 1.0)))
            _set(prog, "iSampleRate", float(SR))
            _set(prog, "iFrameRate", float(r.fps))
            self.passes.append({"name": p.get("name", "Image"), "type": kind, "prog": prog, "vao": vao,
                                "inputs": p.get("inputs"), "samplers": p.get("samplers") or {}})
        mip = {k for p in self.passes for ch, k in (p["inputs"] or {}).items()
               if (p["samplers"].get(ch) or {}).get("filter") == "mipmap"}
        self.buf: dict[str, dict] = {}
        for p in self.passes:
            letter = p["name"][-1].upper()
            if p["type"] == "buffer":
                texs = []
                for _ in range(2):
                    tex = r.ctx.texture((r.w, r.h), 4, dtype="f4")
                    tex.filter = (r.mgl.LINEAR, r.mgl.LINEAR)
                    tex.repeat_x = tex.repeat_y = False
                    texs.append((tex, r.ctx.framebuffer(color_attachments=[tex])))
                self.buf[f"buffer:{letter}"] = {"t": texs, "cur": 0, "mip": f"buffer:{letter}" in mip}
            elif p["type"] == "volume":
                n = VOLUME_SIZE
                tgt = r.ctx.texture((n, n * n), 4, dtype="f4")
                vols = []
                for _ in range(2):
                    v = r.ctx.texture3d((n, n, n), 4, dtype="f4")
                    v.filter = (r.mgl.LINEAR, r.mgl.LINEAR)
                    vols.append((v, None))
                self.buf[f"volume:{letter}"] = {"t": vols, "cur": 0, "target": tgt,
                                                "fbo": r.ctx.framebuffer(color_attachments=[tgt]),
                                                "pbo": r.ctx.buffer(reserve=n * n * n * 16)}
            elif p["type"] == "cubemap":
                n = CUBE_SIZE
                tgt = r.ctx.texture((n, n * 6), 4, dtype="f4")
                cubes = []
                for _ in range(2):
                    c = r.ctx.texture_cube((n, n), 4, dtype="f4")
                    c.filter = (r.mgl.LINEAR, r.mgl.LINEAR)
                    cubes.append((c, None))
                self.buf[f"cube:{letter}"] = {"t": cubes, "cur": 0, "target": tgt,
                                              "fbo": r.ctx.framebuffer(color_attachments=[tgt]),
                                              "pbo": [r.ctx.buffer(reserve=n * n * 16) for _ in range(6)]}
        from . import songclock
        progs = [p["prog"] for p in self.passes]
        self.uses_mouse = any("iMouse" in pr for pr in progs)
        self.uses_keys = any(k == "keyboard" for p in self.passes for k in (p["inputs"] or {}).values())
        self.uses_song = any(n in pr for pr in progs for n in songclock.UNIFORMS)
        self.bytes = sum(2 * r.w * r.h * 16 if k.startswith("buffer") else 4 * VOLUME_SIZE ** 3 * 16
                         if k.startswith("volume") else 4 * 6 * CUBE_SIZE ** 2 * 16 for k in self.buf)
        self.music: dict | None = None               # what the music is doing for this frame (see draw)
        self.mouse = (0.0, 0.0, 0.0, 0.0)
        self.frame = 0
        self.last_t = -1.0
        self.reset()                                 # (new textures can hold anything until they're cleared)

    def release(self):
        """Give the graphics memory back (this visual isn't on screen any more)."""
        for p in self.passes:
            p["vao"].release()
            p["prog"].release()
        for b in self.buf.values():
            for tex, fbo in b["t"]:
                if fbo is not None:
                    fbo.release()
                tex.release()
            for x in (b.get("fbo"), b.get("target"), *(b["pbo"] if isinstance(b.get("pbo"), list) else [b.get("pbo")])):
                if x is not None:
                    x.release()
        self.passes, self.buf = [], {}

    def reset(self):
        self.frame = 0
        for b in self.buf.values():
            for tex, fbo in b["t"]:
                if fbo is not None:
                    fbo.use()
                    fbo.clear(0.0, 0.0, 0.0, 0.0)
                elif len(tex.size) > 2:              # a volume
                    tex.write(bytes(tex.size[0] * tex.size[1] * tex.size[2] * 16))
                else:                                # a cubemap
                    for f in range(6):
                        tex.write(f, bytes(tex.size[0] * tex.size[1] * 16))
            b["cur"] = 0

    def _bind(self, p, t=0.0):
        r = self.r
        inputs = p["inputs"]
        sizes = []
        for ch in range(4):
            kind = None if inputs is None else inputs.get(str(ch))
            if inputs is None:
                kind = "audio" if ch == 0 else "noise"
            smp = (p["samplers"].get(str(ch)) or {}) if inputs is not None else {}
            want = sampler_type(kind)
            tex = None
            if kind and kind.split(":")[0] in ("buffer", "volume", "cube"):
                b = self.buf.get(kind)
                tex = b["t"][b["cur"]][0] if b else None
            elif kind == "audio":
                tex = r.audio_tex
            elif kind == "keyboard":
                tex = r.key_tex
            elif kind and kind.startswith(("texture:", "video:")):
                tex = r.media(kind, t, flip=smp.get("vflip", True))
            elif kind and kind.startswith("volnoise:"):
                tex = r.volume_noise(kind[9:])
            elif kind and kind.startswith("cubetex:"):
                tex = r.cube_texture(kind[8:])
            if tex is None:                          # (a stand-in of the right kind)
                tex = {"sampler3D": r.volume_noise("rgba"), "samplerCube": r.cube_texture("")}.get(
                    want, r.noise_tex if kind else r.blank)
            filt, wrap = smp.get("filter") or "", smp.get("wrap") or ""
            if kind and kind.startswith(("texture:", "video:")):
                filt, wrap = filt or "mipmap", wrap or "repeat"
            sampler = r.sampler(filt or "linear", wrap or ("repeat" if tex in (r.noise_tex,) else "clamp"),
                                mip_ok=getattr(tex, "_lmm_mips", False))
            sampler.texture = tex
            sampler.use(ch)
            sz = tex.size
            sizes.append((float(sz[0]), float(sz[1]), float(sz[2]) if len(sz) > 2 else 1.0))
        return sizes

    def _uniforms(self, p, t):
        prog = p["prog"]
        _set(prog, "iTime", float(t))
        _set(prog, "iTimeDelta", 1.0 / max(1, self.r.fps))
        _set(prog, "iFrame", int(self.frame))
        _set(prog, "iMouse", self.mouse)
        if self.music is not None and self.uses_song:
            for name, v in self.music.items():
                _set(prog, name, v if isinstance(v, (int, tuple)) else float(v))
        _set(prog, "iDate", (2026.0, 1.0, 1.0, float(t)))
        _set(prog, "iChannelTime", [float(t)] * 4)
        sizes = self._bind(p, t)
        if "iChannelResolution" in prog:
            try:
                prog["iChannelResolution"].value = sizes
            except Exception:  # noqa: BLE001
                pass

    def _music(self, t: float, clock, clock_t):
        """Work out the music for this frame, and the played-for-you mouse and keyboard if the visual wants them."""
        from . import songclock
        if not (self.uses_song or self.uses_mouse or self.uses_keys):
            return
        clock = clock or songclock.SongClock.plain(self.r.bpm)
        ct = t if clock_t is None else clock_t
        m = self.music = clock.at(ct)
        auto = self.r.auto_input
        if self.uses_mouse:
            self.mouse = songclock.auto_mouse(m, self.r.w, self.r.h, self.frame == 0) if auto else (0.0, 0.0, 0.0, 0.0)
        if self.uses_keys:
            data = (songclock.keyboard_texture(m, clock.at(ct - 1.0 / max(1, self.r.fps)) if self.frame else None)
                    if auto else bytes(256 * 3))
            self.r.key_tex.write(data)

    def draw(self, t: float, slot: int, clock=None, clock_t: float | None = None):
        r = self.r
        if t < self.last_t - 1e-6:
            self.reset()
        self.last_t = t
        self._music(t, clock, clock_t)
        try:
            for p in self.passes:
                if p["type"] == "buffer":
                    b = self.buf[f"buffer:{p['name'][-1].upper()}"]
                    w_idx = 1 - b["cur"]
                    tex, fbo = b["t"][w_idx]
                    fbo.use()
                    r.ctx.viewport = (0, 0, r.w, r.h)
                    self._uniforms(p, t)
                    r.gpu.quad(p["vao"])
                    r.gpu.step()
                    if b["mip"]:
                        tex.build_mipmaps()
                        tex._lmm_mips = True
                    b["cur"] = w_idx
                elif p["type"] == "volume":
                    self._draw_volume(p, t)
                elif p["type"] == "cubemap":
                    self._draw_cube(p, t)
            img = next(p for p in reversed(self.passes) if p["type"] == "image")
            tex, fbo = r.scene[slot]
            fbo.use()
            r.ctx.viewport = (0, 0, r.w, r.h)
            self._uniforms(img, t)
            r.gpu.quad(img["vao"])
        finally:
            r.ctx.clear_samplers(0, 4)              # (the samplers would otherwise apply to the next drawing too)
        self.frame += 1

    def _draw_volume(self, p, t):
        r, n = self.r, VOLUME_SIZE
        b = self.buf[f"volume:{p['name'][-1].upper()}"]
        b["fbo"].use()
        self._uniforms(p, t)
        for z in range(n):                           # one slice at a time, stacked in the tall target
            r.ctx.viewport = (0, z * n, n, n)
            _set(p["prog"], "_lmm_vz", float(z))
            _set(p["prog"], "_lmm_vy", float(z * n))
            r.gpu.quad(p["vao"])
        r.gpu.step()
        w_idx = 1 - b["cur"]
        b["fbo"].read_into(b["pbo"], components=4, dtype="f4")
        b["t"][w_idx][0].write(b["pbo"])
        b["cur"] = w_idx

    def _draw_cube(self, p, t):
        r, n = self.r, CUBE_SIZE
        b = self.buf[f"cube:{p['name'][-1].upper()}"]
        b["fbo"].use()
        self._uniforms(p, t)
        for f in range(6):
            r.ctx.viewport = (0, f * n, n, n)
            _set(p["prog"], "_lmm_face", f)
            _set(p["prog"], "_lmm_fy", float(f * n))
            r.gpu.quad(p["vao"])
        r.gpu.step()
        w_idx = 1 - b["cur"]
        cube = b["t"][w_idx][0]
        for f in range(6):
            b["fbo"].read_into(b["pbo"][f], viewport=(0, f * n, n, n), components=4, dtype="f4")
            cube.write(f, b["pbo"][f])
        b["cur"] = w_idx


class GLRenderer:
    def __init__(self, width: int, height: int, audio: AudioTexture | None = None, fps: int = 30):
        import moderngl

        self.fps = fps
        self.bpm = 120.0                         # a steady beat for visuals drawn without a song (thumbnails)
        self.auto_input = bool(prefs.get("auto_input"))
        self.mgl = moderngl
        self.w, self.h = int(width), int(height)
        self.ctx = make_context()
        self.gpu = gpu.of(self.ctx)
        self.audio = audio or AudioTexture(None)
        self.vbo = self.ctx.buffer(np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype="f4").tobytes())
        self.scene = []
        for _ in range(2):
            tex = self.ctx.texture((self.w, self.h), 4)
            tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
            self.scene.append((tex, self.ctx.framebuffer(color_attachments=[tex])))
        self.out = self.ctx.simple_framebuffer((self.w, self.h), components=3)
        self.audio_tex = self.ctx.texture((512, 2), 1, dtype="f4")
        self.audio_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.audio_tex.repeat_x = self.audio_tex.repeat_y = False
        rng = np.random.default_rng(1234)
        noise = rng.integers(0, 256, (256, 256, 4), dtype=np.uint8)
        self.noise_tex = self.ctx.texture((256, 256), 4, noise.tobytes())
        self.noise_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        self.noise_tex.repeat_x = self.noise_tex.repeat_y = True
        self.comp = self.ctx.program(vertex_shader=VERTEX, fragment_shader=_COMPOSITE_FS)
        self.comp_vao = self.ctx.vertex_array(self.comp, [(self.vbo, "2f", "p")])
        self.blank = self.ctx.texture((1, 1), 4, bytes(4))
        self.key_tex = self.ctx.texture((256, 3), 1, bytes(256 * 3))
        self.key_tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        self._samplers: dict = {}
        self._vnoise: dict = {}
        self._cubes: dict = {}
        self.tick = 0                          # goes up with every finished picture
        self.programs: dict[str, _ShaderInstance] = {}      # visuals ready to draw, the last used at the end
        self._keys: dict[str, tuple] = {}
        self._media: dict = {}
        self.videos: dict[tuple, VideoSource] = {}
        self._rgba: np.ndarray | None = None   # a video frame on its way to the graphics card
        self.cards: dict[str, tuple] = {}
        self.last_t = -1.0
        self.warnings: list[str] = []
        self.milk = None                       # MilkRenderer, made the first time a MilkDrop preset is drawn
        self.vlm = None                        # jaguar.VLMRenderer, made the first time a Jaguar CD VLM effect is

    # -- shaders
    KEEP_BYTES = 192 << 20                     # graphics memory for the feedback buffers of visuals not on screen
    KEEP = 16

    def _key(self, shader: Shader) -> str:
        """A name for a visual's exact code (worked out again only when the code is another)."""
        got = self._keys.get(shader.id)
        if got is None or got[0] is not shader.source or got[1] is not shader.passes:
            if len(self._keys) > 400:
                self._keys.clear()
            got = self._keys[shader.id] = (shader.source, shader.passes,
                                           f"{shader.id}:{hash((shader.source, repr(shader.passes)))}")
        return got[2]

    def forget_unused(self, keep: int | None = None) -> None:
        """Give back the graphics memory of the visuals used longest ago (never the two that can be on screen)."""
        keep = self.KEEP if keep is None else keep
        while len(self.programs) > keep or (len(self.programs) > 2 and
                                            sum(i.bytes for i in self.programs.values()) > self.KEEP_BYTES):
            self.programs.pop(next(iter(self.programs))).release()

    def instance(self, shader: Shader):
        key = self._key(shader)
        got = self.programs.pop(key, None)
        if got is not None:
            self.programs[key] = got           # (the last used goes last)
        else:
            try:
                got = _ShaderInstance(self, shader)
            except ShaderError as e:
                msg = str(e).strip().splitlines()
                self.warnings.append(f"'{shader.name}' failed to compile and was replaced: {msg[-1] if msg else ''}")
                got = _ShaderInstance(self, BUILTIN["builtin:plasma"])
            self.programs[key] = got
            self.forget_unused()
        return got

    def draw_shader(self, shader: Shader, t: float, frame: int, slot: int, audio_t: float | None = None,
                    clock=None):
        """clock: the songclock.SongClock of the song this is shown over (read at audio_t, the mix time)."""
        if shader.is_jaguar:
            from .jaguar import JaguarError, VLMRenderer
            try:
                if self.vlm is None:
                    self.vlm = VLMRenderer(self)
                self.vlm.draw(shader, max(t, 0.0), slot, frame, audio_t)
                return
            except JaguarError as e:
                msg = f"'{shader.name}' was replaced by a built-in visual: {str(e)[:200]}"
                if msg not in self.warnings:
                    self.warnings.append(msg)
                shader = BUILTIN["builtin:plasma"]
        if shader.is_milk:
            from .milkdrop import MilkError, MilkRenderer
            try:
                if self.milk is None:
                    self.milk = MilkRenderer(self)
                self.milk.draw(shader, max(t, 0.0), slot, audio_t)
                return
            except MilkError as e:
                msg = f"MilkDrop preset '{shader.name}' was replaced by a built-in visual: {str(e)[:200]}"
                if msg not in self.warnings:
                    self.warnings.append(msg)
                shader = BUILTIN["builtin:plasma"]
        inst = self.instance(shader)
        inst.draw(max(t, 0.0), slot, clock, audio_t if clock is not None else None)

    def update_audio(self, t: float):
        if t != self.last_t:
            self.audio_tex.write(self.audio.at(t).tobytes())
            self.last_t = t

    def draw_video(self, path: str, src_time: float, slot: int, loop: bool = False, fit: str = "blur") -> bool:
        """Put the video frame at `src_time` into scene `slot` (False if the file can't be read). fit: how a video
        of another shape fills the frame (see fit_filter)."""
        key = (path, loop, slot, fit)            # (one per side of a cross-fade: the same clip on two songs)
        vs = self.videos.pop(key, None)
        if vs is None:                           # the other side's, if it just plays on (a cross-fade began or ended)
            other = (path, loop, 1 - slot, fit)
            o = self.videos.get(other)
            if o is not None and o.used != self.tick and o.near(src_time):
                vs = self.videos.pop(other)
        if vs is None:
            vs = VideoSource(path, self.w, self.h, loop, fit)
        self.videos[key] = vs
        vs.used = self.tick
        while len(self.videos) > self.KEEP_VIDEOS:       # (each has an ffmpeg of its own running)
            self.videos.pop(next(iter(self.videos))).close()
        fr = vs.frame_at(src_time)
        if fr is None:
            note = f"Couldn't read the video {Path(path).name}; a visual is shown instead."
            if note not in self.warnings:                # (once: it's asked for on every frame)
                self.warnings.append(note)
            return False
        if self._rgba is None:
            self._rgba = np.full((self.h, self.w, 4), 255, np.uint8)
        self._rgba[..., :3] = np.frombuffer(fr, np.uint8).reshape(self.h, self.w, 3)[::-1]
        self.scene[slot][0].write(self._rgba)
        return True

    KEEP_VIDEOS = 3

    # -- textures and video clips a shader uses
    def sampler(self, filt: str, wrap: str, mip_ok: bool = False):
        """A sampler object (how a texture is read), as Shadertoy's input settings say."""
        key = (filt, wrap, mip_ok)
        s = self._samplers.get(key)
        if s is None:
            m = self.mgl
            f = {"nearest": (m.NEAREST, m.NEAREST),
                 "mipmap": (m.LINEAR_MIPMAP_LINEAR, m.LINEAR) if mip_ok else (m.LINEAR, m.LINEAR)}.get(
                filt, (m.LINEAR, m.LINEAR))
            rep = wrap == "repeat"
            s = self._samplers[key] = self.ctx.sampler(repeat_x=rep, repeat_y=rep, repeat_z=rep, filter=f)
        return s

    def volume_noise(self, which: str = "rgba"):
        """Shadertoy's 3D noise textures (32 x 32 x 32 random values; grey = one channel)."""
        tex = self._vnoise.get(which)
        if tex is None:
            rng = np.random.default_rng(3 if which == "grey" else 4)
            c = 1 if which == "grey" else 4
            data = rng.integers(0, 256, (32, 32, 32, c), dtype=np.uint8)
            tex = self._vnoise[which] = self.ctx.texture3d((32, 32, 32), c, data.tobytes())
            tex.build_mipmaps()
            tex._lmm_mips = True
        return tex

    def cube_texture(self, name: str):
        """A cubemap texture: its six face pictures (name, name_1 ... name_5, as Shadertoy names them) if
        they're in the library, else a plain sky so the shader still has something to reflect."""
        tex = self._cubes.get(name)
        if tex is not None:
            return tex
        from PIL import Image

        from .visuals import media_path
        faces = None
        if name:
            stem, dot, ext = name.rpartition(".")
            paths = [media_path(name)] + [media_path(f"{stem}_{i}.{ext}") for i in range(1, 6)]
            if all(paths):
                imgs = [Image.open(q).convert("RGBA") for q in paths]
                size = min(min(i.size) for i in imgs + [Image.new("RGBA", (1024, 1024))])
                faces = [i.resize((size, size)).tobytes() for i in imgs]
        if faces is None:
            size = 64
            u = (np.arange(size) + 0.5) / size * 2 - 1
            sc, tc = np.meshgrid(u, u)
            one = np.ones_like(sc)
            dirs = [(one, -tc, -sc), (-one, -tc, sc), (sc, one, tc), (sc, -one, -tc), (sc, -tc, one), (-sc, -tc, -one)]
            faces = []
            for x, y, z in dirs:
                y = y / np.sqrt(x * x + y * y + z * z)
                sky = np.clip(np.stack([0.55 + 0.25 * y, 0.65 + 0.25 * y, 0.8 + 0.2 * y], -1), 0, 1)
                ground = np.stack([0.25 + 0 * y, 0.22 + 0 * y, 0.2 + 0 * y], -1)
                col = np.where((y < 0)[..., None], ground, sky)
                rgba = np.concatenate([col, np.ones_like(col[..., :1])], -1)
                faces.append((rgba * 255).astype(np.uint8).tobytes())
        tex = self.ctx.texture_cube((size, size), 4)
        for f, data in enumerate(faces):
            tex.write(f, data)
        tex.build_mipmaps()
        tex._lmm_mips = True
        self._cubes[name] = tex
        return tex

    def media(self, kind: str, t: float, flip: bool = True):
        """GL texture for a "texture:<file>" / "video:<file>" input (None if the file is missing). flip: as
        Shadertoy's "vflip" (on by default: the picture's top row at the top)."""
        key = kind if flip else kind + "|noflip"
        got = self._media.get(key)
        if got is None:
            self._forget_media()
            got = self._load_media(kind, flip)
            self._media[key] = got
        if got is False:
            return None
        got["used"] = self.tick
        if got["frames"] is not None:
            frames = got["frames"]
            i = int(max(t, 0.0) * got["fps"]) % len(frames)
            if i != got["cur"]:
                got["tex"].write(frames[i].tobytes())
                got["cur"] = i
        return got["tex"]

    def _forget_media(self, limit: int = 96 << 20) -> None:
        """Before loading another texture or clip: drop ones that aren't on screen when there's a lot loaded."""
        def size(g):
            f = g["frames"]
            return len(f) * f[0].nbytes if f else g["tex"].size[0] * g["tex"].size[1] * 4
        have = {k: g for k, g in self._media.items() if g}
        total = sum(size(g) for g in have.values())
        for k, g in sorted(have.items(), key=lambda x: x[1].get("used", 0)):
            if total <= limit or g.get("used", 0) >= self.tick - 1:
                break
            total -= size(g)
            g["tex"].release()
            del self._media[k]

    def _load_media(self, kind: str, flip: bool = True):
        from .visuals import kind_media, media_path
        kind_, name = kind_media(kind)
        path = media_path(name)
        if path is None:
            self.warnings.append(f"A {kind_} the shader uses is missing: {name}")
            return False
        try:
            if kind_ == "texture":
                from PIL import Image
                img = Image.open(path).convert("RGBA")
                img.thumbnail((1024, 1024))
                if flip:
                    img = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
                tex = self.ctx.texture(img.size, 4, img.tobytes())
                tex.build_mipmaps()
                tex._lmm_mips = True
                tex.filter = (self.mgl.LINEAR_MIPMAP_LINEAR, self.mgl.LINEAR)
                tex.repeat_x = tex.repeat_y = True
                return {"tex": tex, "frames": None, "fps": 0, "cur": -1}
            frames, fps, (w, h) = _decode_clip(path)
            tex = self.ctx.texture((w, h), 3, frames[0].tobytes())
            tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
            tex.repeat_x = tex.repeat_y = True
            return {"tex": tex, "frames": frames, "fps": fps, "cur": 0}
        except Exception as e:  # noqa: BLE001
            self.warnings.append(f"Couldn't load {name}: {e}")
            return False

    # -- cards
    def card(self, key: str, make) -> tuple:
        got = self.cards.pop(key, None)
        if got is not None:
            self.cards[key] = got        # most recently used goes last, so the cards on screen are never the ones dropped
        else:
            from PIL import Image
            img = make().transpose(Image.Transpose.FLIP_TOP_BOTTOM)  # GL textures start at the bottom row
            tex = self.ctx.texture(img.size, 4, img.tobytes())
            tex.filter = (self.mgl.LINEAR, self.mgl.LINEAR)
            m = int(36 * self.h / 720)
            rect = (m / self.w, m / self.h, (m + img.width) / self.w, (m + img.height) / self.h)
            got = (tex, rect)
            if len(self.cards) > 6:  # keep a few, drop the one used longest ago
                old = next(iter(self.cards))
                self.cards.pop(old)[0].release()
            self.cards[key] = got
        return got

    def composite(self, mix_ab: float, card_a=None, alpha_a: float = 0.0, card_b=None, alpha_b: float = 0.0,
                  fade: float = 1.0, trans: dict | None = None) -> bytes:
        self.out.use()
        self.ctx.viewport = (0, 0, self.w, self.h)
        self.scene[0][0].use(0)
        self.scene[1][0].use(1)
        ta, ra = card_a if card_a else (self.blank, (0, 0, 1, 1))
        tb, rb = card_b if card_b else (self.blank, (0, 0, 1, 1))
        ta.use(2)
        tb.use(3)
        for i, n in enumerate(("texIn", "texOut", "cardA", "cardB")):
            _set(self.comp, n, i)
        tr = {"type": 0, "p": 1.0 - float(mix_ab), "angle": 0.0, "soft": 0.3, "inten": 1.0, "sens": 1.0,
              "bass": 0.0, "pulse": 0.0, "time": 0.0, "bpm": 0.0}
        tr.update(trans or {})
        _set(self.comp, "tType", int(tr["type"]))
        _set(self.comp, "tP", float(tr["p"]))
        _set(self.comp, "tAngle", float(tr["angle"]))
        _set(self.comp, "tSoft", float(tr["soft"]))
        _set(self.comp, "tInt", float(tr["inten"]))
        _set(self.comp, "tSens", float(tr["sens"]))
        _set(self.comp, "tBass", float(tr["bass"]))
        _set(self.comp, "tPulse", float(tr["pulse"]))
        _set(self.comp, "tTime", float(tr["time"]))
        _set(self.comp, "tBpm", float(tr["bpm"]))
        _set(self.comp, "alphaA", float(alpha_a if card_a else 0.0))
        _set(self.comp, "alphaB", float(alpha_b if card_b else 0.0))
        _set(self.comp, "fade", float(fade))
        _set(self.comp, "rectA", tuple(float(x) for x in ra))
        _set(self.comp, "rectB", tuple(float(x) for x in rb))
        _set(self.comp, "res", (float(self.w), float(self.h)))
        self.gpu.quad(self.comp_vao)
        self.gpu.finish()                      # (the window and the sound carry on while the card finishes)
        self.tick += 1
        return self.out.read(components=3)

    def reset_state(self):
        """Start every visual afresh (feedback buffers cleared, MilkDrop presets restarted, a black picture), as
        when a preview is opened again - nothing from what was drawn before shows through."""
        for inst in self.programs.values():
            try:
                inst.reset()
            except Exception:  # noqa: BLE001
                pass
        if self.milk is not None:
            try:
                self.milk.release()
            except Exception:  # noqa: BLE001
                pass
            self.milk = None
        if self.vlm is not None:
            try:
                self.vlm.release()
            except Exception:  # noqa: BLE001
                pass
            self.vlm = None
        for _tex, fbo in self.scene:
            fbo.use()
            fbo.clear(0.0, 0.0, 0.0, 1.0)
        self.out.use()
        self.out.clear(0.0, 0.0, 0.0)
        self.last_t = -1.0

    def release(self):
        if self.milk is not None:
            try:
                self.milk.release()
            except Exception:  # noqa: BLE001
                pass
            self.milk = None
        if self.vlm is not None:
            try:
                self.vlm.release()
            except Exception:  # noqa: BLE001
                pass
            self.vlm = None
        for v in self.videos.values():
            v.close()
        try:
            self.ctx.release()
        except Exception:  # noqa: BLE001
            pass


def ready_made(shader: Shader, w: int, h: int) -> np.ndarray | None:
    """The picture of a visual that has one made in advance (the VLM's effects: each takes seconds of Jaguar time)."""
    if not shader.is_jaguar:
        return None
    from PIL import Image

    from . import jaguar
    try:
        b, e = jaguar.parse(shader.source)
        im = Image.open(jaguar.thumb_path(b, e)).convert("RGB")
    except (OSError, jaguar.JaguarError):
        return None
    x0, y0, x1, y1 = jaguar.crop_for(w, h)
    im = im.crop((int(x0 * im.width), int(y0 * im.height), int(x1 * im.width), int(y1 * im.height)))
    return np.asarray(im.resize((w, h), Image.Resampling.BILINEAR)).copy()


def preview_frame(shader: Shader, t: float = 4.0, size=(256, 144), renderer: GLRenderer | None = None) -> np.ndarray:
    """A single RGB frame (h, w, 3) of one shader, for the visuals picker."""
    own = renderer is None
    r = renderer or GLRenderer(*size)
    try:
        got = ready_made(shader, r.w, r.h)
        if got is not None:
            return got
        if shader.is_engine:    # (it warms itself up)
            r.draw_shader(shader, t, int(t * 30), 0)
        elif shader.passes:   # feedback buffers need a run-up of frames
            n = min(60, max(1, int(t * 15)))
            for k in range(n):
                tk = t * k / max(1, n - 1)
                r.update_audio(tk)
                r.draw_shader(shader, tk, k, 0)
                r.gpu.finish()
        else:
            r.update_audio(t)
            r.draw_shader(shader, t, int(t * 30), 0)
        raw = r.composite(0.0)
        return np.flipud(np.frombuffer(raw, np.uint8).reshape(r.h, r.w, 3)).copy()
    finally:
        if own:
            r.release()


# ------------------------------------------------------------------- the schedule
def _smooth(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


def frame_schedule(plan: MixPlan, total_seconds: float, sr: int = SR):
    """Per-boundary visual fade windows: [(fade_start, fade_end), ...] for tracks 1..n-1,
    aligned with the audio transitions (a short fade for hard cuts)."""
    slots = timeline(plan, sr)
    starts = [s.start / sr for s in slots]
    wins = []
    for s in slots[1:]:
        ov = s.overlap_in / sr
        t0 = s.start / sr
        wins.append((t0, t0 + ov) if ov >= 1.0 else (t0 - 0.4, t0 + 0.4))
    return starts, wins


def _state_at(t: float, starts, wins, raw: bool = False):
    """-> (outgoing_track, incoming_track, u) with u in 0..1; no blend when outgoing is None."""
    idx = 0
    for i, (fs, fe) in enumerate(wins, start=1):
        if t >= fs:
            idx = i
        else:
            break
    if idx >= 1:
        fs, fe = wins[idx - 1]
        if t < fe:
            lin = (t - fs) / max(1e-6, fe - fs)
            return idx - 1, idx, (lin if raw else _smooth(lin))
    return None, idx, 1.0


# ------------------------------------------------------------------------ the render
class SongCover:
    """The cover picture inside a song's file, taken out the first time it's drawn (a mix can have hundreds)."""

    def __init__(self, path, out):
        self.path, self.out = str(path), str(out)
        self._got: str | None | bool = False

    def __str__(self):
        return f"in:{self.path}"

    def file(self) -> str | None:
        if self._got is False:
            try:
                self._got = self.out if audio_io.extract_cover(self.path, self.out) else None
            except Exception:  # noqa: BLE001
                self._got = None
        return self._got


@dataclass
class Segment:
    """One stretch of the video: a song (or a marker in the studio) with its visual and card."""
    uid: str
    start: float                 # seconds on the timeline
    shader: str = "builtin:plasma"
    artist: str = ""
    title: str = ""
    cover: "str | SongCover | None" = None
    video: str | None = None     # a video file supplies the picture instead of the visual
    vstart: float = 0.0          # video time at `start` (when vcurve is not given)
    vcurve: object = None        # tempo curve of the song (mixes): video time = vcurve.src_time(t - start)
    vspeed: float = 1.0          # playback speed of the video (studio clips)
    vloop: bool = False          # loop a clip that is shorter than its segment
    vfit: str = "blur"           # how a video of another shape fits the frame (see fit_filter)
    trans: dict | None = None    # this segment's own transition settings (into it); None = the default
    clock: object = None         # songclock.SongClock: what its song is doing, for the visuals (None: a steady beat)

    def key(self) -> str:
        return f"v:{self.uid}" if self.video else self.shader

    def video_time(self, t: float) -> float:
        if self.vcurve is not None:
            return float(self.vcurve.src_time(max(0.0, t - self.start)))
        return self.vstart + (t - self.start) * self.vspeed


def _colours(h: int) -> tuple[str, list[str]]:
    """(filter, options) that turn RGB into the kind of colour players expect at this height, and say so in the file:
    HD video uses other weights for red, green and blue than SD, and what isn't labelled is taken for HD's."""
    m, tag = ("bt709", "bt709") if h >= 720 else ("bt601", "smpte170m")
    return (f"scale=out_color_matrix={m}:out_range=tv",
            ["-color_range", "tv", "-colorspace", tag, "-color_primaries", tag, "-color_trc", tag])


def _picture_cmd(w, h, fps, vs) -> tuple[list[str], list[str]]:
    """ffmpeg's options for reading the frames we draw, and for encoding them."""
    conv, tags = _colours(h)
    return (["-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-"],
            ["-vf", f"vflip,{conv}", "-c:v", "libx264", "-preset", vs.preset, "-crf", str(vs.crf), "-pix_fmt", "yuv420p", *tags])


def _encode_cmd(w, h, fps, audio_path, out_path, vs, start: float = 0.0):
    """start: where in the sound this file begins (a video that's split into parts)."""
    frames, picture = _picture_cmd(w, h, fps, vs)
    return [audio_io.ffmpeg(), "-v", "error", "-nostdin", "-y", *frames, *(["-ss", f"{start:.6f}"] if start else []),
            "-i", str(audio_path), "-map", "0:v", "-map", "1:a", *picture,
            "-c:a", "aac", "-b:a", "320k", "-shortest", "-movflags", "+faststart",
            "-nostats", "-stats_period", "0.5", "-progress", "-", str(out_path)]


# ------------------------------------------------------------------ files of 4 GB at most
LIMIT = 4_000_000_000              # bytes in one video file: a bigger video is saved in parts


def part_path(out_path, n: int) -> Path:
    out_path = Path(out_path)
    return out_path.with_name(f"{out_path.stem} - Part {n}{out_path.suffix}")


class _Film:
    """The video file being written - or files: when the song that's about to start wouldn't fit in the file any more,
    a new part begins with it. (Should a single song be too much for one file, it's cut where the file is full.)"""

    def __init__(self, cmd, out_path: Path, fps: float, n_frames: int, cuts=(), rates=None, limit: int | None = None):
        """cmd(file, start) -> ffmpeg's command. cuts: the frames where songs start. rates: bytes a second expected for
        the stretch that begins at each cut, as {frame: rate} (see estimate_size)."""
        self.cmd, self.out, self.fps, self.n, self.limit = cmd, Path(out_path), fps, n_frames, limit or LIMIT
        self.cuts = sorted({int(c) for c in cuts if 0 < c < n_frames})
        self._places = frozenset(self.cuts)
        self.rates = dict(rates or {})
        self.files: list[Path] = []
        self.k = self.begun = 0
        self.enc: _Encoder | None = None
        self._open(0)

    def _open(self, k: int) -> None:
        f = audio_io.writable(self.out if not self.files else part_path(self.out, len(self.files) + 1))
        if len(self.files) == 1:                               # there'll be more than one after all
            self.files[0] = audio_io.put_in_place(self.files[0], part_path(self.out, 1))
        self.files.append(f)
        self.begun, self._bytes, self._done, self._text = k, 0, 0, b""
        self.enc = _Encoder(self.cmd(f, k / self.fps), self._heard)

    def _heard(self, data: bytes) -> None:
        """ffmpeg's report of how far it is."""
        *lines, self._text = (self._text + data).split(b"\n")
        for x in lines:
            name, _, v = x.partition(b"=")
            if name == b"total_size" and v.strip().isdigit():
                self._bytes = int(v)
            elif name == b"frame" and v.strip().isdigit():
                self._done = int(v)

    def _size(self) -> float:
        """About how big the file would be if it ended here (ffmpeg is always a few seconds behind, and the index that
        comes with the last frame isn't there yet)."""
        k = self.k - self.begun
        return self._bytes + max(0, k - self._done) * (self._bytes / max(1, self._done)) + 26 * k + 1e6

    def _would_fit(self, k: int) -> bool:
        """Is there room for what starts at frame k, up to the next place to cut?"""
        end = next((c for c in self.cuts if c > k), self.n)
        have = self._size()
        rate = have / max(1, k - self.begun) * self.fps
        if k in self.rates:                                    # (as expected, put right by how it has gone so far)
            before = [c for c in (0, *self.cuts) if self.begun <= c < k]
            hoped = sum(self.rates.get(c, 0) * (next((d for d in self.cuts if d > c), self.n) - c) / self.fps for c in before)
            rate = max(self.rates[k] * (min(3.0, max(.4, have / hoped)) if hoped > 0 else 1.0), .5 * rate)
        return have + rate * (end - k) / self.fps * 1.12 < self.limit * .985

    def write(self, frame: bytes) -> None:
        k = self.k
        if k > self.begun and ((k in self._places and not self._would_fit(k)) or self._size() > self.limit * .975):
            self.enc.finish()
            self._open(k)
        self.enc.write(frame)
        self.k += 1

    def finish(self) -> None:
        self.enc.finish()

    def left_over(self) -> list[Path]:
        """Parts of an earlier, longer export of the same name, which don't belong to this one."""
        n = len(self.files) + 1 if len(self.files) > 1 else 1
        out = []
        while part_path(self.out, n).exists():
            out.append(part_path(self.out, n))
            n += 1
        return out

    def kill(self) -> None:
        self.enc.kill()
        for f in self.files:
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass


class FrameComposer:
    """Draws the picture for any moment of a video made of segments (shared by the exporter and the
    live previews): the visual or video of each segment, the transitions between them and the card."""

    def __init__(self, segments: list[Segment], wins: list, seconds: float, vs: VideoSettings,
                 shaders: ShaderLibrary, bpm: float = 0.0):
        self.segments, self.seconds, self.vs, self.bpm = segments, seconds, vs, float(bpm or 0.0)
        self.starts = [sg.start for sg in segments]
        self.clocks = [sg.clock for sg in segments]
        self.shader_of = [shaders.get(sg.shader) or BUILTIN["builtin:plasma"] for sg in segments]
        self.single = vs.mode == "single"
        self.overlay = bool(vs.show_overlay) and prefs.overlay_enabled()     # per-video AND the app-wide switch
        default = TransitionParams.from_dict(vs.transition)
        self.tp: list[TransitionParams | None] = [None]
        self.wins = []
        for i, (fs, fe) in enumerate(wins, start=1):
            own = segments[i].trans if i < len(segments) else None
            p = _resolve_transition(TransitionParams.from_dict(own) if own else default, vs.seed, i)
            self.tp.append(p)
            if p.duration > 0:                       # the user's own length, centred on the automatic window
                mid = 0.5 * (fs + fe)
                fs, fe = mid - p.duration / 2, mid + p.duration / 2
            self.wins.append((fs, fe))

    def _scene(self, r: "GLRenderer", i: int, t: float, k: int, slot: int):
        sg = self.segments[i]
        if sg.video and r.draw_video(sg.video, sg.video_time(t), slot, sg.vloop, sg.vfit):
            return
        r.draw_shader(self.shader_of[i], t if self.single else t - self.starts[i], k, slot, audio_t=t,
                      clock=self.clock_at(i, t))

    def clock_at(self, i: int, t: float):
        """The music under segment i at mix time t (in "one visual" mode: whichever song is playing then)."""
        from . import songclock
        if self.single and self.clocks:
            j = 0
            for n, c in enumerate(self.clocks):
                if c is not None and c.start <= t:
                    j = n
            return self.clocks[j]
        c = self.clocks[i] if i < len(self.clocks) else None
        return c or songclock.SongClock.plain(self.bpm or 120.0, self.starts[i] if i < len(self.starts) else 0.0, i)

    def draw(self, r: "GLRenderer", t: float, k: int) -> bytes:
        segs = self.segments
        h = r.h
        r.update_audio(t)
        out_i, in_i, u = _state_at(t, self.starts, self.wins, raw=True)
        us = _smooth(u)
        self._scene(r, in_i, t, k, 0)
        trans = None
        mixab = 0.0
        if out_i is not None and segs[out_i].key() != segs[in_i].key():
            self._scene(r, out_i, t, k, 1)
            p = self.tp[in_i]
            bass = pulse = 0.0
            if p.type in KIND_RHYTHM:
                bass, pulse = audio_features(r.audio, t)
            trans = {"type": GL_ID[p.type], "p": _ease(u, p.ease), "angle": math.radians(p.angle), "soft": p.softness,
                     "inten": p.intensity, "sens": p.sensitivity, "bass": bass, "pulse": pulse, "time": t, "bpm": self.bpm}
        fade = min(1.0, t / 1.0) * min(1.0, max(0.0, (self.seconds - t) / 1.5))
        ca = cb = None
        aa = ab = 0.0
        if self.overlay:
            def card_for(i):
                sg = segs[i]
                return r.card(f"{sg.uid}|{sg.artist}|{sg.title}|{sg.cover}", lambda: make_card(
                    sg.artist, sg.title, sg.cover.file() if isinstance(sg.cover, SongCover) else sg.cover, h,
                    int(r.w * 0.55)))

            ca = card_for(in_i)
            aa = min(1.0, t / 1.5)
            if out_i is not None:
                # one after the other, so the two cards never overprint: old fades out, then new fades in
                aa = _smooth(2.0 * us - 1.0)
                cb = card_for(out_i)
                ab = _smooth(1.0 - 2.0 * us)
        return r.composite(mixab, ca, aa, cb, ab, fade, trans)


class _Encoder:
    """ffmpeg making the video: frames are handed over on a thread of their own, so the next one is being drawn while
    the last one is being taken (a couple can wait in between)."""

    def __init__(self, cmd, sink=None):
        """sink: a function that takes what ffmpeg writes to "-" (called on a thread of its own)."""
        self._err = tempfile.TemporaryFile()
        self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE if sink else subprocess.DEVNULL,
                                      stderr=self._err, **audio_io._no_window(gentle=True))
        audio_io.go_gently(self._proc.pid)
        self._q: queue.Queue = queue.Queue(3)
        self._broken = False
        self._trouble: BaseException | None = None
        self._reader = None
        if sink:
            self._reader = threading.Thread(target=self._drain, args=(sink,), name="encoded", daemon=True)
            self._reader.start()
        self._thread = threading.Thread(target=self._feed, name="encode", daemon=True)
        self._thread.start()

    def _drain(self, sink):
        while chunk := self._proc.stdout.read1(1 << 20):          # (what there is by now, not a full megabyte)
            if self._trouble is None:
                try:
                    sink(chunk)
                except BaseException as e:  # noqa: BLE001 - handed on by write() and finish()
                    self._trouble, self._broken = e, True

    def _feed(self):
        while (frame := self._q.get()) is not None:
            if not self._broken:
                try:
                    self._proc.stdin.write(frame)
                except (OSError, ValueError):
                    self._broken = True

    def write(self, frame: bytes) -> None:
        if self._trouble is not None:
            raise self._trouble
        if self._broken:
            said = self._said()
            if self._proc.returncode != 0:
                raise audio_io.AudioError("ffmpeg stopped unexpectedly: " + said)
            return                                  # (it's done: the sound ended a frame or so before the picture)
        self._q.put(frame)

    def _said(self) -> str:
        self._proc.wait()
        self._err.seek(0)
        return self._err.read().decode(errors="replace")[:500]

    def finish(self) -> None:
        self._q.put(None)
        self._thread.join()
        try:
            self._proc.stdin.close()
        except OSError:
            pass
        if self._reader is not None:
            self._reader.join()
        if self._trouble is not None:
            self._proc.kill()
            raise self._trouble
        said = self._said()
        self._err.close()
        if self._proc.returncode != 0:
            raise audio_io.AudioError("ffmpeg could not encode the video: " + said)

    def kill(self) -> None:
        self._proc.kill()
        self._broken = True
        if self._thread.is_alive():
            self._q.put(None)
            self._thread.join(5)


def _long(s: float) -> str:
    m = int(round(s / 60))
    return "a minute" if m <= 1 else f"{m} minutes" if m < 60 else f"{m // 60} h {m % 60:02d} min"


class TimeLeft:
    """Works out how much longer a long job takes: left(done, total) -> "" at first, then " - about 12 minutes left"."""

    def __init__(self):
        self._t0, self._k0 = None, 0

    def left(self, k: int, n: int) -> str:
        now = time.monotonic()
        if self._t0 is None:
            self._t0, self._k0 = now, k
        if now - self._t0 < 8 or k <= self._k0:
            return ""
        return f" - about {_long((now - self._t0) / (k - self._k0) * (n - k))} left"


def estimate_size(segments: list[Segment], wins: list, seconds: float, vs: VideoSettings, shaders: ShaderLibrary, bpm: float = 0.0,
                  cuts: list[float] | None = None, texture_audio=None, texture_sr: int = SR, progress=None, cancel=None, budget: float = 30.0) -> tuple[float, dict]:
    """About how many bytes the video will take, from a second and a half of up to fourteen places in it, encoded as
    the video will be. -> (bytes, {frame where a song starts: bytes a second from there})"""
    say = progress or (lambda msg, frac: None)
    w, h = (int(vs.width) // 2 * 2), (int(vs.height) // 2 * 2)
    fps, n_seg = vs.fps, len(segments)
    ends = [sg.start for sg in segments[1:]] + [seconds]
    kinds: dict[str, list[int]] = {}
    for i, sg in enumerate(segments):
        kinds.setdefault(sg.key(), []).append(i)
    if len(kinds) <= 14:
        some = max(1, min(5, round(14 / len(kinds))))
        picks = sorted({v[int(i)] for v in kinds.values() for i in np.linspace(0, len(v) - 1, min(some, len(v))).round()})
    else:
        picks = sorted({int(i) for i in np.linspace(0, n_seg - 1, 14).round()})
    if len(kinds) == 1 and n_seg < 6:                            # (one picture for a few songs: look at more of it)
        spots = [(i, segments[i].start + (ends[i] - segments[i].start) * f) for i in picks for f in (.35, .7)]
    else:
        spots = [(i, segments[i].start + (ends[i] - segments[i].start) * .55) for i in picks]
    spots = spots[:14]
    each = max(24, int(1.6 * fps))
    comp = FrameComposer(segments, wins, seconds, vs, shaders, bpm)
    r = GLRenderer(w, h, AudioTexture(texture_audio, texture_sr), fps=fps)
    frames, picture = _picture_cmd(w, h, fps, vs)
    lines: list[bytes] = []
    keys = ",".join(f"{max(0.0, j * each - .4) / fps:.6f}" for j in range(len(spots)))
    enc = None
    done = 0
    t0 = time.monotonic()
    try:
        enc = _Encoder([audio_io.ffmpeg(), "-v", "error", "-nostdin", *frames, *picture, "-force_key_frames", keys, "-f", "framecrc", "-"], lines.append)
        for j, (i, t) in enumerate(spots):
            if cancel and cancel():
                raise Cancelled("Cancelled")
            if j > 2 and time.monotonic() - t0 > budget:
                break
            say(f"looking at {j + 1} of {len(spots)}", j / len(spots))
            sh = comp.shader_of[i]
            if sh.passes or sh.is_engine:                        # (these build their picture up over time)
                for q in range(18):
                    comp.draw(r, max(0.0, t - (18 - q) / fps), q)
            for q in range(each):
                enc.write(comp.draw(r, min(seconds, t + q / fps), int(t * fps) + q))
            done += 1
        enc.finish()
    except BaseException:
        if enc is not None:
            enc.kill()
        raise
    finally:
        r.release()
    first, rest = [0.0] * len(spots), [[] for _ in spots]
    for x in b"".join(lines).decode(errors="replace").splitlines():
        if x.startswith("#") or x.count(",") < 5:
            continue
        a = [v.strip() for v in x.split(",")]
        j = int(a[2]) // each
        if 0 <= j < len(spots):
            if int(a[2]) % each == 0:
                first[j] = float(a[4])
            else:
                rest[j].append(float(a[4]))
    rate = {}
    for j in range(done):
        if rest[j]:
            rate.setdefault(spots[j][0], []).append(float(np.mean(rest[j])) * fps + first[j] * fps / 200)
    if not rate:
        return 0.0, {}
    known = {i: float(np.mean(v)) for i, v in rate.items()}
    by_kind = {segments[i].key(): float(np.mean([known[q] for q in known if segments[q].key() == segments[i].key()])) for i in known}
    whole = float(np.mean(list(known.values())))
    of = [by_kind.get(sg.key(), whole) + 41_500 for sg in segments]    # (and the sound)
    total = sum(v * (b - sg.start) for v, sg, b in zip(of, segments, ends))
    starts = [sg.start for sg in segments]
    out = {}
    for c in [0.0, *(cuts if cuts is not None else starts[1:])]:
        out[int(round(c * fps))] = of[max(0, int(np.searchsorted(starts, c + 1e-6, side="right")) - 1)]
    return total, out


def worth_checking(seconds: float, vs: VideoSettings) -> bool:
    """Could a video of this length come near the limit at all? (A short one can't, however busy its picture is.)"""
    return seconds * vs.width * vs.height * vs.fps * 2.2 / 8 > LIMIT


def parts_for(size: float) -> int:
    """How many files a video of about this size takes (parts end where songs do, so they aren't quite full)."""
    return 1 if size < LIMIT * .93 else max(2, math.ceil(size / (LIMIT * .90)))


def render_segments(segments: list[Segment], wins: list, seconds: float, out_path, vs: VideoSettings,
                    shaders: ShaderLibrary, audio_path, texture_audio: np.ndarray | None = None,
                    texture_sr: int = SR, progress=None, cancel=None, bpm: float = 0.0, cuts: list[float] | None = None,
                    rates: dict | None = None) -> dict:
    """The shared video renderer used by mixes and by the visualization studio.

    wins[i-1] = (fade_start, fade_end) of the visual cross-fade into segments[i].
    audio_path is muxed as the soundtrack; texture_audio only feeds music-reactive shaders.
    A video of more than 4 GB is saved in parts, each beginning at one of `cuts` (seconds; else where a segment starts).
    rates: what estimate_size found."""
    out_path = Path(out_path)
    w, h = (int(vs.width) // 2 * 2), (int(vs.height) // 2 * 2)
    say = progress or (lambda msg, frac: None)
    if not segments:
        raise audio_io.AudioError("There is nothing to put in the video.")

    def check():
        if cancel and cancel():
            raise Cancelled("Cancelled")

    n_frames = int(math.ceil(seconds * vs.fps))
    comp = FrameComposer(segments, wins, seconds, vs, shaders, bpm)
    r = GLRenderer(w, h, AudioTexture(texture_audio, texture_sr), fps=vs.fps)
    film, clock = None, TimeLeft()
    places = [int(round(c * vs.fps)) for c in (cuts if cuts is not None else [sg.start for sg in segments[1:]])]
    try:
        film = _Film(lambda f, start: _encode_cmd(w, h, vs.fps, audio_path, f, vs, start), out_path, vs.fps, n_frames, places, rates)
        for k in range(n_frames):
            if k % 8 == 0:
                check()
                say(f"rendering video {k}/{n_frames}{clock.left(k, n_frames)}", k / max(1, n_frames))
            film.write(comp.draw(r, k / vs.fps, k))
        film.finish()
    except BaseException:
        if film is not None:
            film.kill()
        raise
    finally:
        warnings = list(r.warnings)
        r.release()
    old = film.left_over()
    if old:
        warnings.append(f"{old[0].name}" + (f" to {old[-1].name} are" if len(old) > 1 else " is") + " from an earlier export and not part of this one.")
    say("done", 1.0)
    return {"video": str(film.files[0]), "videos": [str(f) for f in film.files], "seconds": seconds, "frames": n_frames, "warnings": warnings,
            "visuals": [(Path(sg.video).name if sg.video else s.name) for s, sg in zip(comp.shader_of, segments)]}


def work_folder(out_path):
    """A temporary folder for a video's soundtrack: where the video is going (a mix of several hours takes several
    GB, and there has to be room there anyway), else the usual place. What a crash left there earlier is cleared."""
    parent = Path(out_path).resolve().parent
    try:
        for old in [*parent.glob(".lmm-work-*"), *parent.glob(".lmm-render-*.tmp")]:
            if time.time() - old.stat().st_mtime > 86400:
                shutil.rmtree(old) if old.is_dir() else old.unlink()
    except OSError:
        pass
    try:
        t = tempfile.TemporaryDirectory(prefix=".lmm-work-", dir=parent, ignore_cleanup_errors=True)
    except OSError:
        t = tempfile.TemporaryDirectory(prefix="lmm-work-", ignore_cleanup_errors=True)
    return _AsPath(t)


class _AsPath:
    def __init__(self, t):
        self.t = t

    def __enter__(self) -> Path:
        return Path(self.t.__enter__())

    def __exit__(self, *exc):
        return self.t.__exit__(*exc)


def render_video(plan: MixPlan, lib: dict[str, SongAnalysis], paths: dict[str, str], out_path,
                 vs: VideoSettings | None = None, shaders: ShaderLibrary | None = None,
                 audio=None, progress=None, cancel=None, extra: dict | None = None, rates: dict | None = None) -> dict:
    """Render the whole mix to an mp4 (`extra` = the session's extra, which holds the covers you chose). `audio` is
    the already rendered mix, as an array or a saved file (audio_io.Sound); else it is rendered here. More than 4 GB of
    video is saved in parts, which begin at the cue sheet's marks (rates: what estimate_video found)."""
    from .render import save_mix

    vs = vs or VideoSettings()
    shaders = shaders or ShaderLibrary()
    say = progress or (lambda msg, frac: None)
    with work_folder(out_path) as tmp:
        if not isinstance(audio, audio_io.Sound):          # ffmpeg needs the soundtrack as a file
            wav = tmp / "mix.wav"
            if audio is None:
                save_mix(plan, lib, paths, wav, progress=lambda m, f: say(m, 0.3 * f))
            else:
                audio_io.write_audio(wav, audio)
            sound = audio_io.Sound(wav)
        else:
            sound = audio
        try:
            if cancel and cancel():
                raise Cancelled("Cancelled")
            seconds = sound.shape[1] / SR
            from . import songinfo
            covers = songinfo.overrides(extra, tmp) if extra else None
            segs, wins = build_mix_segments(plan, lib, paths, vs, shaders, tmp, seconds, covers)
            from .cue import tracklist
            return render_segments(segs, wins, seconds, out_path, vs, shaders, sound.path, sound, SR,
                                   progress=lambda m, f: say(m, 0.3 + 0.7 * f), cancel=cancel, bpm=plan.master_bpm,
                                   cuts=[row["cue"] for row in tracklist(plan, lib)[1:]], rates=rates)
        finally:
            if sound is not audio:
                sound.close()


def estimate_video(plan: MixPlan, lib: dict[str, SongAnalysis], paths: dict[str, str], vs: VideoSettings, shaders: ShaderLibrary,
                   progress=None, cancel=None, extra: dict | None = None) -> tuple[float, dict]:
    """About how big the mix's video will be (see estimate_size). -> (0, {}) for one that can't come near the limit."""
    from .cue import tracklist
    slots = timeline(plan)
    seconds = slots[-1].end / SR if slots else 0.0
    if not worth_checking(seconds, vs):
        return 0.0, {}
    with tempfile.TemporaryDirectory(prefix="lmm-size-", ignore_cleanup_errors=True) as tmp:
        from . import songinfo
        covers = songinfo.overrides(extra, tmp) if extra else None
        segs, wins = build_mix_segments(plan, lib, paths, vs, shaders, tmp, seconds, covers)
        return estimate_size(segs, wins, seconds, vs, shaders, plan.master_bpm, [row["cue"] for row in tracklist(plan, lib)[1:]],
                             progress=progress, cancel=cancel)


def build_mix_segments(plan: MixPlan, lib: dict, paths: dict, vs: VideoSettings, shaders: ShaderLibrary,
                       tmp_dir, seconds: float, covers: dict | None = None):
    """-> (segments, fade windows) for a mix: each song's visual (or its own video, when the file is one)."""
    starts, wins = frame_schedule(plan, seconds)
    slots = timeline(plan)
    chosen = resolve_assignments(plan, lib, vs, shaders)
    covers = covers if covers is not None else {}
    segs = []
    for t, sid, st, slot in zip(plan.tracks, chosen, starts, slots):
        path = paths.get(t.song_id)
        if t.song_id not in covers:
            covers[t.song_id] = SongCover(path, Path(tmp_dir) / f"cover_{t.song_id}.jpg") if path else None
        an = lib[t.song_id]
        seg = Segment(t.uid, st, sid, an.artist, an.title, covers[t.song_id], trans=vs.transitions.get(t.uid))
        from . import songclock
        seg.clock = songclock.SongClock(an, slot.start / SR, slot.curve, len(segs), plan.master_bpm)
        seg.vfit = vs.fit_for(t.uid)
        if isinstance(sid, str) and sid.startswith("@clip:"):
            # a clip follows the song's speed (and its place in the song), so a music video stays in sync with it
            seg.video, seg.vloop, seg.vcurve = sid[6:], True, slot.curve
        elif shows_own_video(vs, t.uid, path):
            seg.video, seg.vcurve = path, slot.curve          # the song's own video follows its tempo changes
        segs.append(seg)
    return segs, wins
