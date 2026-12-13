"""The Jaguar CD's Virtual Light Machine, run in the emulated Jaguar (skipped where the emulator isn't built)."""
import os
import struct

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lazy_mixtape_maker import jaguar  # noqa: E402
from lazy_mixtape_maker.visuals import ShaderLibrary, source_of, validate, visual_label, vlm_builtins  # noqa: E402

needs_jaguar = pytest.mark.skipif(not jaguar.available(), reason="the Jaguar emulator isn't built here")
SR = 44100


def _music(seconds=12.0):
    t = np.arange(int(seconds * SR)) / SR
    beat = np.exp(-np.mod(t, 0.5) * 9) * np.sin(2 * np.pi * 55 * t)
    return (0.8 * beat + 0.2 * np.sin(2 * np.pi * 330 * t) * (0.5 + 0.5 * np.sin(t * 3))).astype(np.float32)


def _clip(m):
    return lambda a, b: m[max(0, int(a * SR)):max(0, int(b * SR))]


def test_every_effect_is_a_visual(tmp_path):
    vis = vlm_builtins()
    assert len(vis) == 90 and "vlm:1-1" in vis and "vlm:10-9" in vis
    sh = vis["vlm:3-7"]
    assert sh.is_jaguar and sh.is_engine and not sh.is_milk and source_of(sh) == "jaguar"
    assert jaguar.parse(sh.source) == (3, 7) and validate(sh.source, None, "jaguar") is None
    assert validate("11:2", None, "jaguar") and validate("x", None, "jaguar")
    assert "Jaguar CD" in visual_label(sh) and "hidden" in vis["vlm:10-4"].name
    lib = ShaderLibrary(tmp_path / "shaders")
    assert lib.get("vlm:3-7") is sh
    assert (sum(1 for x in lib.all() if x.is_jaguar) == 90) == jaguar.available()


def test_the_boot_image_starts_at_our_stub():
    img = jaguar.boot_image()
    assert img[:2] == b"\x60\x1A" and img[0x1C:0x1F] == b"JAG"
    kind, load, length, run = struct.unpack(">HIII", img[0x20:0x2E])
    assert kind == 3 and load == run == jaguar.STUB and length == len(img) - 0x2E
    body = img[0x2E:]
    assert body[jaguar.LOAD - jaguar.STUB:][:8] == bytes.fromhex("33fc0005001af05e")   # free: move #5,skid
    assert body[jaguar.GOAG - jaguar.STUB:][:2] == bytes.fromhex("4279")              # goag: clr.w freerun


def test_every_effect_has_a_thumbnail():
    missing = [f"{b}-{e}" for b in range(1, 11) for e in range(1, 10) if not jaguar.thumb_path(b, e).is_file()]
    assert not missing


def test_the_picture_fills_the_screen():
    assert jaguar.crop_for(1920, 1080) == pytest.approx((0.0, 0.125, 1.0, 0.875))
    assert jaguar.crop_for(640, 480) == pytest.approx((0.0, 0.0, 1.0, 1.0))
    x0, _y0, x1, _y1 = jaguar.crop_for(1080, 1920)
    assert x0 > 0.25 and x1 < 0.75


@needs_jaguar
def test_the_vlm_reacts_to_the_music():
    music, quiet = _music(), np.zeros(12 * SR, np.float32)
    p = jaguar.VLMPlayer()
    try:
        loud = [p.show(2, 1, t, _clip(music)).astype(np.float32).mean() for t in (3.0, 4.0, 5.0)]
        p.key = None
        still = [p.show(2, 1, t, _clip(quiet)).astype(np.float32).mean() for t in (3.0, 4.0, 5.0)]
    finally:
        p.close()
    assert np.mean(loud) > 4 * max(np.mean(still), 0.5)


@needs_jaguar
def test_two_jaguars_run_side_by_side():
    """Each emulator is its own copy of the library, so two effects can run at once (a cross-fade)."""
    music = _music()
    a, b = jaguar.VLMPlayer(), jaguar.VLMPlayer()
    try:
        pa = a.show(1, 3, 3.0, _clip(music)).copy()
        pb = b.show(6, 3, 3.0, _clip(music)).copy()
        pa2 = a.show(1, 3, 3.0 + 1 / 60, _clip(music)).copy()
        assert a.jag.bank == 1 and b.jag.bank == 6
        assert np.abs(pa.astype(int) - pb.astype(int)).mean() > 5
        assert np.abs(pa.astype(int) - pa2.astype(int)).mean() < np.abs(pa.astype(int) - pb.astype(int)).mean()
    finally:
        a.close()
        b.close()


@needs_jaguar
def test_drawn_through_the_renderer_and_carried_across_slots():
    try:
        from lazy_mixtape_maker.video import AudioTexture, GLRenderer
        r = GLRenderer(160, 90, AudioTexture(np.stack([_music(), _music()]), SR), fps=30)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL: {e}")
    try:
        sh = vlm_builtins()["vlm:2-5"]
        for k in range(45):
            r.draw_shader(sh, 1.0 + k / 30, k, 0, audio_t=4.0 + k / 30)
        img = np.frombuffer(r.composite(0.0), np.uint8)
        assert img.mean() > 5 and not r.warnings
        p = r.vlm.players[0]
        r.draw_shader(sh, 1.0 + 45 / 30, 45, 1, audio_t=4.0 + 45 / 30)           # the same effect, now in slot 1
        assert len(r.vlm.players) == 1 and r.vlm.players[0] is p                   # carried on, not restarted
        r.draw_shader(vlm_builtins()["vlm:5-5"], 0.0, 45, 0, audio_t=4.0 + 45 / 30)   # a new one comes in
        assert len(r.vlm.players) == 2
    finally:
        r.release()


def test_the_app_can_pick_only_vlm_effects(tmp_path):
    from lazy_mixtape_maker.video import VideoSettings, pick_visuals
    lib = ShaderLibrary(tmp_path / "shaders")
    vs = VideoSettings()
    vs.mode, vs.visual_source = "random", "jaguar"
    ids = pick_visuals([f"s{i}" for i in range(8)], [None] * 8, vs, lib)
    if jaguar.available():
        assert all(i.startswith("vlm:") for i in ids)
    else:
        assert ids and not any(i.startswith("vlm:") for i in ids)


def test_the_thumbnail_comes_from_the_picture_made_in_advance(monkeypatch):
    try:
        from lazy_mixtape_maker.video import GLRenderer, preview_frame
        r = GLRenderer(256, 144)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL: {e}")
    try:
        monkeypatch.setattr(jaguar, "Jaguar", lambda: (_ for _ in ()).throw(AssertionError("no emulator needed")))
        fr = preview_frame(vlm_builtins()["vlm:1-3"], 4.0, renderer=r)
        assert fr.shape == (144, 256, 3) and fr.mean() > 3
    finally:
        r.release()


@needs_jaguar
def test_the_shader_library_shows_them(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    try:
        from lazy_mixtape_maker.video import GLRenderer
        GLRenderer(16, 16).release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL: {e}")
    import time
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker.gui.panels import ThumbCache
    from lazy_mixtape_maker.gui.shader_manager import ShaderManager
    lib = ShaderLibrary()
    thumbs = ThumbCache()
    for e in range(1, 10):                                          # (ahead of the slow MilkDrop ones in the queue)
        thumbs.get(lib.get(f"vlm:2-{e}"))
    m = ShaderManager(lib, thumbs)
    try:
        m.show()
        m.kind.setCurrentIndex(m.kind.findData("jaguar"))
        assert m.list.count() == 90
        assert "Jaguar CD VLM" in m.list.item(0).text() and "reacts to music" in m.list.item(0).text()
        m.list.setCurrentRow(13)                                    # Bank 2, Effect 5
        assert m.current().id == "vlm:2-5"
        assert not m.b_code.isEnabled() and not m.b_export.isEnabled() and not m.b_remix.isEnabled()
        assert m.b_use.isEnabled()
        end = time.time() + 20                                      # thumbnails come from the pictures made in advance
        while time.time() < end and not all(thumbs.pix.get(f"vlm:2-{e}") for e in range(1, 10)):
            app.processEvents()
            time.sleep(0.02)
        assert all(thumbs.pix.get(f"vlm:2-{e}") for e in range(1, 10))
    finally:
        m.shutdown()
        thumbs.shutdown()
        m.close()


@needs_jaguar
def test_bank_9_is_played_on_the_joypad():
    """Bank 9 only draws when someone plays it (B held, stick moved): the app does that, on the beat."""
    music = _music()
    p = jaguar.VLMPlayer()
    try:
        played = np.mean([p.show(9, 5, t, _clip(music)).astype(np.float32).mean() for t in (3.0, 4.0, 5.0)])
        presses = p.jag.pad
        p.key = None
        p._play = lambda x: 0                                     # nobody at the joypad
        idle = np.mean([p.show(9, 5, t, _clip(music)).astype(np.float32).mean() for t in (3.0, 4.0, 5.0)])
    finally:
        p.close()
    assert presses & jaguar.PAD_B
    assert played > 4 * max(idle, 0.5)
