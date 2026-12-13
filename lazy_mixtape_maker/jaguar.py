"""The Jaguar CD's Virtual Light Machine (Jeff Minter, 1995), running for real in an emulated Atari Jaguar.

The VLM is the light synthesiser built into the Jaguar CD's audio CD player: 9 banks of 9 effects (plus a
hidden 10th bank the player only used behind its start-up screen), each built from up to six layers drawn
by the Jaguar's graphics chip and driven by an FFT of the music run on its DSP.  Nothing here imitates it:
the original program (assets/jaguar/VLM.ABS) runs inside Virtual Jaguar (libretro core, GPL-3, built by
build.yml with packaging/jaguar/virtualjaguar-lmm.patch), and the mix is fed into the Jaguar's I2S audio
input, where the CD drive's sound would arrive.

How it's started is what the Jaguar CD player does (see mwenge/vlm, src/cdfront/cdfront.s):
  1. run the VLM's free-running splash (`free`), which hands control back with the graphics chip still busy;
  2. set `freerun` to 2 (stops the graphics chip), wait a frame and jump to `goag`, its audio-reactive start;
  3. once the VLM has loaded Ian's DSP code, set the DSP's volume and apply the player's own patch for
     running without a CD drive (otherwise the DSP reads the drive's (absent) subcode as "muted").
A small 68000 stub below the VLM does 1-2; the host does the rest, then keeps a save state of the result.
Effects are switched the VLM's own way: bank -> `imatrix`, effect -> `skid`, `action` -> `gm`.

A visual is a Shader with kind="jaguar" whose source is "<bank>:<effect>" (ids "vlm:<bank>-<effect>").
"""
from __future__ import annotations

import ctypes
import itertools
import os
import shutil
import struct
import sys
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

BANKS = 10                     # 1-9, and the hidden 10th
EFFECTS = 9
RATE = 44100                   # the Jaguar CD's audio

# -- where things are in the VLM (vlm.equ / vlm-syms in mwenge/vlm; checked against VLM.ABS)
LOAD = 0x192000                # VLM.ABS is a raw image that loads here
FREE, GOAG = 0x192000, 0x19207A
FREERUN, SKID, IMATRIX = 0x198CAC, 0x1AF05E, 0x1AF068
ACTION, GM, STACK, FRAMES = 0x1AE524, 0x196814, 0x1AEFA8, 0x1AE4D2
VLM_MODE = 0x1AE02A             # .w 1: the joypad plays the effect (the CD player's OPTION switches it on)
NO_KSEL = 0x194F66 + 8          # .b bit 7 set: the VLM's on-screen edit mode is off (as the CD player sets it)
STUB = 0x191F00                # our boot stub, in free RAM just below the VLM
GO = 0x191FF0                  # .w the stub waits for the host to set this
# -- Ian's DSP code
DSP_VOLUME = 0xF1BE04          # .l 0..$7FFF (the CD player's volume knob)
DSP_MUTE_TEST = 0xF1BC58       # "btst #30,r30 / jr eq": skip the sample when the drive's subcode says "mute"
DSP_MUTE_ORIG, DSP_MUTE_PATCHED = 0x37DED4A2, 0x37DED4A0   # ... made "jr t" (cdfront.s: "this ugly patch")


# libretro joypad bits (the core maps libretro B to the Jaguar's B)
PAD_B, PAD_UP, PAD_DOWN, PAD_LEFT, PAD_RIGHT = 1 << 0, 1 << 4, 1 << 5, 1 << 6, 1 << 7


class JaguarError(RuntimeError):
    pass


# ------------------------------------------------------------------------ where things are
def _bundle() -> Path | None:
    b = getattr(sys, "_MEIPASS", None)
    return Path(b) if b else None


def _repo() -> Path:
    return Path(__file__).resolve().parent.parent


def assets_dir() -> Path:
    here = Path(__file__).resolve().parent / "assets" / "jaguar"
    if not here.is_dir() and _bundle() and (_bundle() / "assets" / "jaguar").is_dir():
        return _bundle() / "assets" / "jaguar"
    return here


LIB_NAME = {"win32": "virtualjaguar_libretro.dll", "darwin": "virtualjaguar_libretro.dylib"}.get(
    sys.platform, "virtualjaguar_libretro.so")


def _lib_candidates():
    env = os.environ.get("LMM_JAGUAR_LIB", "")
    if env:
        yield Path(env)
    if _bundle():
        yield _bundle() / "jaguar" / LIB_NAME
    yield _repo() / "packaging" / "jaguar" / LIB_NAME


@lru_cache(maxsize=1)
def library_path() -> Path | None:
    for c in _lib_candidates():
        if c.is_file():
            return c
    return None


def vlm_image() -> bytes:
    return (assets_dir() / "VLM.ABS").read_bytes()


_why = ""


def available() -> bool:
    """True when this install can run the VLM (the emulator and the VLM itself are both here)."""
    global _why
    if library_path() is None:
        _why = "the Jaguar emulator (virtualjaguar_libretro) isn't in this install (set LMM_JAGUAR_LIB to it)"
        return False
    if not (assets_dir() / "VLM.ABS").is_file():
        _why = "VLM.ABS is missing from assets/jaguar"
        return False
    return True


def why_unavailable() -> str:
    available()
    return _why


def parse(source: str) -> tuple[int, int]:
    """'3:7' -> (3, 7); bank 1-10, effect 1-9."""
    try:
        b, e = (int(x) for x in str(source).strip().split(":"))
    except ValueError:
        raise JaguarError(f"not a VLM effect: {source!r}") from None
    if not (1 <= b <= BANKS and 1 <= e <= EFFECTS):
        raise JaguarError(f"no such VLM effect: bank {b}, effect {e}")
    return b, e


def effect_name(bank: int, effect: int) -> str:
    return f"VLM Bank {bank} · Effect {effect}" + (" (hidden)" if bank == 10 else "")


def thumb_path(bank: int, effect: int) -> Path:
    return assets_dir() / "thumbs" / f"{bank}-{effect}.png"


def boot_image() -> bytes:
    """VLM.ABS plus our 68000 boot stub, as a "Jaguar Server" file (load address and start address given)."""
    cont = STUB + 16
    stub = bytes.fromhex("23fc" + f"{cont:08x}" + f"{STACK:08x}"  # move.l #cont,stack  (free returns through it)
                         + "4ef9" + f"{FREE:08x}")                 # jmp free           (the start-up splash)
    stub += bytes.fromhex("4a79" + f"{GO:08x}" + "67f8"           # cont: tst.w go / beq cont
                          + "33fc0002" + f"{FREERUN:08x}"          # move.w #2,freerun  (stop the splash)
                          + "3239" + f"{FRAMES:08x}"               # move.w frames,d1
                          + "b279" + f"{FRAMES:08x}" + "67f8"      # wait for the next frame
                          + "4ff900200000"                         # lea $200000,sp
                          + "4ef9" + f"{GOAG:08x}")                # jmp goag           (audio-reactive VLM)
    img = stub + bytes(LOAD - STUB - len(stub)) + vlm_image()
    head = bytearray(0x2E)
    head[0:2] = b"\x60\x1A"
    head[0x1C:0x1F] = b"JAG"
    struct.pack_into(">HIII", head, 0x20, 3, STUB, len(img), STUB)
    return bytes(head) + img


# ------------------------------------------------------------------------ libretro, through ctypes
class _GameInfo(ctypes.Structure):
    _fields_ = [("path", ctypes.c_char_p), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t),
                ("meta", ctypes.c_char_p)]


class _Geometry(ctypes.Structure):
    _fields_ = [("base_width", ctypes.c_uint), ("base_height", ctypes.c_uint), ("max_width", ctypes.c_uint),
                ("max_height", ctypes.c_uint), ("aspect_ratio", ctypes.c_float)]


class _Timing(ctypes.Structure):
    _fields_ = [("fps", ctypes.c_double), ("sample_rate", ctypes.c_double)]


class _AVInfo(ctypes.Structure):
    _fields_ = [("geometry", _Geometry), ("timing", _Timing)]


ENV_CB = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)
VIDEO_CB = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
SAMPLE_CB = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
BATCH_CB = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t)
POLL_CB = ctypes.CFUNCTYPE(None)
STATE_CB = ctypes.CFUNCTYPE(ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)

_copies = itertools.count()
_tmp_lock = threading.Lock()
_tmp_dir: Path | None = None


def _tidy_old_copies():
    """Copies left by an earlier run that didn't get to clean up after itself (older than a day)."""
    import time
    try:
        for d in Path(tempfile.gettempdir()).glob("lmm-jaguar-*"):
            if d.is_dir() and time.time() - d.stat().st_mtime > 86400:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


def _cleanup():
    if _tmp_dir is not None:
        shutil.rmtree(_tmp_dir, ignore_errors=True)       # (Windows keeps loaded ones; tidied up next time)


def _private_copy(src: Path) -> Path:
    """A libretro core keeps all its state in globals, so every emulator gets its own copy of the library file
    (loaded separately, each copy is a separate Jaguar)."""
    global _tmp_dir
    with _tmp_lock:
        if _tmp_dir is None:
            import atexit
            _tidy_old_copies()
            _tmp_dir = Path(tempfile.mkdtemp(prefix="lmm-jaguar-"))
            atexit.register(_cleanup)
        dst = _tmp_dir / f"vj{next(_copies)}_{src.name}"
    shutil.copy2(src, dst)
    return dst


class Jaguar:
    """One emulated Jaguar running the VLM in its audio-reactive mode."""

    def __init__(self):
        src = library_path()
        if src is None:
            raise JaguarError("The Jaguar CD VLM isn't available: " + why_unavailable())
        self.path = _private_copy(src)
        try:
            if sys.platform == "win32":
                os.add_dll_directory(str(self.path.parent))
                os.add_dll_directory(str(src.parent))
            self.lib = ctypes.CDLL(str(self.path))
        except OSError as e:
            raise JaguarError(f"couldn't load the Jaguar emulator: {e}") from e
        L = self.lib
        for n, res, args in (
                ("retro_set_environment", None, [ENV_CB]), ("retro_set_video_refresh", None, [VIDEO_CB]),
                ("retro_set_audio_sample", None, [SAMPLE_CB]), ("retro_set_audio_sample_batch", None, [BATCH_CB]),
                ("retro_set_input_poll", None, [POLL_CB]), ("retro_set_input_state", None, [STATE_CB]),
                ("retro_init", None, []), ("retro_deinit", None, []), ("retro_run", None, []),
                ("retro_load_game", ctypes.c_bool, [ctypes.POINTER(_GameInfo)]), ("retro_unload_game", None, []),
                ("retro_get_system_av_info", None, [ctypes.POINTER(_AVInfo)]),
                ("retro_get_memory_data", ctypes.c_void_p, [ctypes.c_uint]),
                ("retro_get_memory_size", ctypes.c_size_t, [ctypes.c_uint]),
                ("retro_serialize_size", ctypes.c_size_t, []),
                ("retro_serialize", ctypes.c_bool, [ctypes.c_void_p, ctypes.c_size_t]),
                ("retro_unserialize", ctypes.c_bool, [ctypes.c_void_p, ctypes.c_size_t]),
                ("lmm_feed_enable", None, [ctypes.c_int]),
                ("lmm_feed_audio", None, [ctypes.c_void_p, ctypes.c_int]),
                ("lmm_feed_pending", ctypes.c_int, []),
                ("lmm_dsp_read", ctypes.c_uint32, [ctypes.c_uint32]),
                ("lmm_dsp_write", None, [ctypes.c_uint32, ctypes.c_uint32])):
            try:
                f = getattr(L, n)
            except AttributeError as e:
                raise JaguarError(f"this Jaguar emulator wasn't built for Lazy Mixtape Maker ({n} is missing)") from e
            f.restype, f.argtypes = res, args
        self._sysdir = ctypes.c_char_p(str(self.path.parent).encode())
        self.frame = np.zeros((240, 352, 4), np.uint8)
        self.pad = 0                                     # libretro joypad bits held down (see PAD_*)
        self.frames_run = 0
        # keep references: the core calls these for as long as it lives
        self._cbs = (ENV_CB(self._env), VIDEO_CB(self._video), SAMPLE_CB(lambda l, r: None),
                     BATCH_CB(lambda d, n: n), POLL_CB(lambda: None), STATE_CB(self._input))
        for setter, cb in zip(("retro_set_environment", "retro_set_video_refresh", "retro_set_audio_sample",
                               "retro_set_audio_sample_batch", "retro_set_input_poll", "retro_set_input_state"),
                              self._cbs):
            getattr(L, setter)(cb)
        L.retro_init()
        self._game = boot_image()
        self._gbuf = ctypes.create_string_buffer(self._game, len(self._game))
        info = _GameInfo(b"vlm.abs", ctypes.cast(self._gbuf, ctypes.c_void_p), len(self._game), None)
        if not L.retro_load_game(ctypes.byref(info)):
            raise JaguarError("the Jaguar emulator couldn't load the VLM")
        av = _AVInfo()
        L.retro_get_system_av_info(ctypes.byref(av))
        self.fps = float(av.timing.fps) or 60.0
        ram = L.retro_get_memory_data(2)
        size = L.retro_get_memory_size(2)
        if not ram or size < 0x200000:
            raise JaguarError("the Jaguar emulator gave no access to its memory")
        self.ram = np.ctypeslib.as_array((ctypes.c_uint8 * size).from_address(ram))
        self._boot()
        n = L.retro_serialize_size()
        self._state = ctypes.create_string_buffer(n)
        if not n or not L.retro_serialize(self._state, n):
            raise JaguarError("the Jaguar emulator couldn't save its state")
        self.bank = self.effect = 0

    # -- libretro callbacks
    def _env(self, cmd, data):
        if cmd == 10:                                    # SET_PIXEL_FORMAT
            self._fmt = ctypes.cast(data, ctypes.POINTER(ctypes.c_int))[0]
            return True
        if cmd in (9, 31):                               # GET_SYSTEM_DIRECTORY / GET_SAVE_DIRECTORY
            ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = self._sysdir.value
            return True
        if cmd == 3:                                     # GET_CAN_DUPE
            ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = True
            return True
        return False

    def _input(self, port, device, index, button):
        if port != 0 or device != 1:                     # (player 1's joypad only)
            return 0
        if button == 256:                                # RETRO_DEVICE_ID_JOYPAD_MASK: all of them at once
            return self.pad
        return (self.pad >> button) & 1

    def _video(self, data, w, h, pitch):
        if not data:                                     # the same picture again
            return
        if getattr(self, "_fmt", 1) != 1:
            return                                       # (only XRGB8888 is asked for and used)
        raw = np.ctypeslib.as_array((ctypes.c_uint8 * (pitch * h)).from_address(data)).reshape(h, pitch)
        img = raw[:, :w * 4].reshape(h, w, 4)
        if self.frame.shape[:2] != (h, w):
            self.frame = np.zeros((h, w, 4), np.uint8)
        self.frame[...] = img

    # -- memory
    def poke16(self, a: int, v: int):
        self.ram[a:a + 2] = (v >> 8) & 0xFF, v & 0xFF

    def poke32(self, a: int, v: int):
        self.ram[a:a + 4] = (v >> 24) & 0xFF, (v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF

    def peek16(self, a: int) -> int:
        return (int(self.ram[a]) << 8) | int(self.ram[a + 1])

    # -- running
    def _boot(self):
        L = self.lib
        L.lmm_feed_enable(0)
        for _ in range(60):                              # the start-up splash
            L.retro_run()
        self.ram[NO_KSEL] |= 0x80                        # no edit menus, whatever the joypad does
        self.poke16(GO, 1)
        for _ in range(600):                             # until the VLM has loaded Ian's DSP code
            L.retro_run()
            if L.lmm_dsp_read(DSP_MUTE_TEST) == DSP_MUTE_ORIG:
                break
        else:
            raise JaguarError("the VLM didn't start its music mode")
        L.lmm_dsp_write(DSP_VOLUME, 0x7FFF)
        L.lmm_dsp_write(DSP_MUTE_TEST, DSP_MUTE_PATCHED)
        L.lmm_feed_enable(1)
        self.poke16(VLM_MODE, 1)
        for _ in range(20):
            L.retro_run()
        if self.peek16(FREERUN) != 0:
            raise JaguarError("the VLM didn't start its music mode")

    def reset(self):
        """Back to just after the start (the save state taken then)."""
        if not self.lib.retro_unserialize(self._state, len(self._state)):
            raise JaguarError("the Jaguar emulator couldn't load its state")
        self.lib.lmm_feed_enable(1)
        self.bank = self.effect = 0

    def select(self, bank: int, effect: int):
        """Switch effect the VLM's own way (it builds the new effect over the next frames)."""
        self.poke16(IMATRIX, bank - 1)
        self.poke16(SKID, effect)
        self.poke32(ACTION, GM)
        self.bank, self.effect = bank, effect

    def run(self, samples: np.ndarray):
        """One Jaguar frame, hearing these samples (float mono or (n, 2), -1..1, at 44.1 kHz)."""
        s = np.asarray(samples, dtype=np.float32)
        if s.ndim == 1:
            s = np.repeat(s[:, None], 2, axis=1)
        pcm = np.ascontiguousarray(np.clip(s * 32767.0, -32768, 32767).astype(np.int16))
        if len(pcm):
            self.lib.lmm_feed_audio(pcm.ctypes.data, len(pcm))
        self.lib.retro_run()
        self.frames_run += 1

    def picture(self) -> np.ndarray:
        """The current picture, (h, w, 3) RGB."""
        return self.frame[..., 2::-1]

    def close(self):
        try:
            self.lib.retro_unload_game()
            self.lib.retro_deinit()
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------------ a free Jaguar for whoever needs one
_spare: list[Jaguar] = []
_spare_lock = threading.Lock()


def borrow() -> Jaguar:
    """A booted Jaguar (booting one takes a moment, so they're handed back and reused)."""
    with _spare_lock:
        if _spare:
            j = _spare.pop()
            j.reset()
            return j
    return Jaguar()


def give_back(j: Jaguar):
    with _spare_lock:
        if len(_spare) < 4:
            _spare.append(j)
            return
    j.close()


# ------------------------------------------------------------------------ one effect, following a clock
class VLMPlayer:
    """A Jaguar showing one VLM effect at the mix's moment t.

    It only goes forwards: each Jaguar frame (1/60 s) hears the music of its own 1/60 s. When the visual
    changes or the clock jumps back (or far ahead) it starts again from the save state and runs
    WARMUP seconds of music up to t, so the effect has built itself up as it would have."""

    WARMUP = 2.0
    # The VLM was tuned for mid-90s CDs played at full volume; the app levels songs to -16 LUFS, 5-6 dB quieter,
    # which visibly dims many effects. So the Jaguar hears the mix this much hotter (softly limited).
    INPUT_GAIN = 2.0
    # Bank 9's effects are played on the joypad ("hold down the B button to initiate a geometric effect and use
    # the joypad to manipulate that effect" - the Jaguar CD manual). The app plays them: B held, and the stick
    # nudged to a new direction on each beat it hears.
    _DIRS = (PAD_UP, PAD_UP | PAD_RIGHT, PAD_RIGHT, PAD_DOWN | PAD_RIGHT, PAD_DOWN, PAD_DOWN | PAD_LEFT, PAD_LEFT,
             PAD_UP | PAD_LEFT)

    def __init__(self):
        self.jag = borrow()
        self.key = None
        self.t = None
        self.drawn_in = None        # the output frame it last drew (one picture per frame)
        self.last_use = 0
        self._perf = (0.0, -99, 0, 0)   # bank 9's player: (average level, frame of the last beat, direction, frame)

    def show(self, bank: int, effect: int, t: float, music) -> np.ndarray:
        """`music(t0, t1)` -> the samples between two moments (44.1 kHz mono float)."""
        j = self.jag
        step = 1.0 / j.fps
        key = (bank, effect)
        # (a jump forward of up to WARMUP is caught up by running on: it costs no more than starting again, and a
        #  slow preview that falls behind then still moves on instead of warming up over and over)
        if key != self.key or self.t is None or t < self.t - step or t > self.t + self.WARMUP:
            j.reset()
            j.select(bank, effect)
            self.key = key
            self.t = t - self.WARMUP
            self._perf = (0.0, -99, 0, 0)
        while self.t + step <= t + 1e-6:
            x = np.tanh(np.asarray(music(self.t, self.t + step), dtype=np.float32) * self.INPUT_GAIN)
            j.pad = self._play(x) if bank == 9 else 0
            j.run(x)
            self.t += step
        return j.picture()

    def _play(self, x: np.ndarray) -> int:
        avg, last, d, k = self._perf
        lvl = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
        if lvl > 1.4 * avg and lvl > 0.02 and k - last >= 8:      # a beat: move the stick on
            last, d = k, (d + 3) % len(self._DIRS)
        self._perf = (0.95 * avg + 0.05 * lvl, last, d, k + 1)
        return PAD_B | (self._DIRS[d] if k - last < 10 else 0)

    def close(self):
        if self.jag is not None:
            give_back(self.jag)
            self.jag = None


# ------------------------------------------------------------------------ drawing into the app's scenes
_BLIT_FS = """#version 330 core
uniform sampler2D img;
uniform vec4 crop;          // x0, y0, x1, y1 of the Jaguar picture to show (0..1, top row first)
in vec2 v;
out vec4 col;
void main(){
    vec2 uv = mix(crop.xy, crop.zw, vec2(v.x, 1.0 - v.y));
    col = vec4(texture(img, uv).rgb, 1.0);
}
"""
_BLIT_VS = """#version 330 core
in vec2 p;
out vec2 v;
void main(){ v = p * 0.5 + 0.5; gl_Position = vec4(p, 0.0, 1.0); }
"""


def crop_for(w: int, h: int) -> tuple[float, float, float, float]:
    """The part of the (4:3) Jaguar picture that fills a w x h screen."""
    want, have = w / max(1, h), 4.0 / 3.0
    if want >= have:                                    # wider screen: show the middle band
        f = have / want
        return 0.0, (1 - f) / 2, 1.0, 1 - (1 - f) / 2
    f = want / have
    return (1 - f) / 2, 0.0, 1 - (1 - f) / 2, 1.0


class VLMRenderer:
    """Draws VLM effects into a GLRenderer's scene textures.

    A player is kept per effect that's showing and handed on as long as its clock carries on, so an effect
    carries on unbroken when it moves from one scene slot to the other (as the outgoing visual of a blend)."""

    MAX_LIVE = 2

    def __init__(self, r):
        if not available():
            raise JaguarError("The Jaguar CD VLM isn't available: " + why_unavailable())
        self.r = r
        self.players: list[VLMPlayer] = []
        self.clock = 0
        self.tex = None
        self.prog = r.ctx.program(vertex_shader=_BLIT_VS, fragment_shader=_BLIT_FS)
        self.vao = r.ctx.vertex_array(self.prog, [(r.vbo, "2f", "p")])

    def _player(self, key, t: float, frame: int) -> VLMPlayer:
        free = [p for p in self.players if p.drawn_in != frame]
        for p in free:                                  # the one already showing this, if it can carry on
            if p.key == key and p.t is not None and p.t - 0.05 <= t <= p.t + p.WARMUP:
                return p
        if len(self.players) < self.MAX_LIVE or not free:
            p = VLMPlayer()
            self.players.append(p)
            return p
        return min(free, key=lambda q: q.last_use)      # the one left alone longest starts the new effect

    def draw(self, sh, t: float, slot: int, frame: int, audio_t: float | None = None) -> None:
        from .milkdrop import music_at
        r = self.r
        bank, effect = parse(sh.source)
        at = t if audio_t is None else audio_t
        audio = r.audio if audio_t is not None else None
        off = at - t
        p = self._player((bank, effect), t, frame)
        self.clock += 1
        p.drawn_in, p.last_use = frame, self.clock
        pic = p.show(bank, effect, max(t, 0.0), lambda a, b: music_at(audio, a + off, b + off))
        h, w = pic.shape[:2]
        if self.tex is None or self.tex.size != (w, h):
            if self.tex is not None:
                self.tex.release()
            self.tex = r.ctx.texture((w, h), 3, dtype="f1")
            self.tex.filter = (r.mgl.LINEAR, r.mgl.LINEAR)
            self.tex.repeat_x = self.tex.repeat_y = False
        self.tex.write(np.ascontiguousarray(pic).tobytes())
        fbo = r.scene[slot][1]
        fbo.use()
        r.ctx.viewport = (0, 0, r.w, r.h)
        self.tex.use(0)
        self.prog["img"].value = 0
        self.prog["crop"].value = crop_for(r.w, r.h)
        self.vao.render(r.mgl.TRIANGLE_STRIP)

    def release(self) -> None:
        for p in self.players:
            p.close()
        self.players.clear()
        if self.tex is not None:
            self.tex.release()
            self.tex = None
