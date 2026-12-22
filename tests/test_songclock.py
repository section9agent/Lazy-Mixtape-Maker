"""Visuals hear the song: iBpm, iBeat, iSection... uniforms, and a mouse and keyboard played in time with the music
for visuals that need them."""
import numpy as np
import pytest

from lazy_mixtape_maker import songclock
from lazy_mixtape_maker.analysis import Section, SongAnalysis
from lazy_mixtape_maker.visuals import Shader


def song():
    return SongAnalysis(id="x", bpm=120.0, beat_period=0.5, grid_origin=0.0, duration=120.0, audio_start=0.0,
                        sections=[Section(0, 16, "intro", .2), Section(16, 48, "verse", .4),
                                  Section(48, 80, "chorus", .9), Section(80, 96, "break", .1),
                                  Section(96, 120, "outro", .3)],
                        bar_energy=[0.1] * 24 + [0.9] * 16 + [0.1] * 20, bar_energy_origin=0.0)


def test_the_clock_follows_the_song_in_the_mix():
    c = songclock.SongClock(song(), start=30.0, index=2)        # the song starts 30 s into the mix
    m = c.at(30.0 + 10.25)
    assert m["iBeat"] == pytest.approx(20.5) and m["iBar"] == pytest.approx(5.125)
    assert m["iBpm"] == 120.0 and m["iSongTime"] == pytest.approx(10.25) and m["iSongIndex"] == 2
    assert m["iSection"] == 0 and m["iSectionProgress"] == pytest.approx(10.25 / 16)
    ch = c.at(30.0 + 48.5)
    assert ch["iSection"] == 2 and ch["iDrop"] > 0.7 and ch["iEnergy"] > 0.9     # a drop into the chorus
    assert c.at(30.0 + 52.0)["iDrop"] == 0.0                                    # gone after four beats
    assert c.at(30.0 + 85.0)["iSection"] == 4 and c.at(30 + 110)["iSection"] == 5
    plain = songclock.SongClock.plain(140.0).at(3.0)
    assert plain["iBeat"] == pytest.approx(7.0) and plain["iBpm"] == 140.0


def test_mix_speed_changes_the_tempo_heard():
    from lazy_mixtape_maker.tempo import RateCurve
    c = songclock.SongClock(song(), 0.0, RateCurve([0.0, 200.0], [1.05, 1.05]))
    m = c.at(20.0)
    assert m["iBpm"] == pytest.approx(126.0) and m["iSongTime"] == pytest.approx(21.0, abs=0.01)


def test_only_the_uniforms_a_visual_uses_are_declared():
    code = "float iBpm = 1.0; void mainImage(out vec4 c, in vec2 p){ c = vec4(fract(iBeat), iBpm, float(iSection), 1); }"
    d = songclock.declarations(code)
    assert "uniform float iBeat;" in d and "uniform int iSection;" in d and "iBpm" not in d and "iDrop" not in d
    assert songclock.declarations("void mainImage(out vec4 c, in vec2 p){ c = vec4(1); }") == ""


def test_the_keyboard_and_mouse_are_played_in_time():
    c = songclock.SongClock(song())
    held = [songclock.auto_keys_down(c.at(t)) for t in np.arange(16.0, 48.0, 0.125)]
    assert all(songclock.KEY_UP in k and songclock.KEY_W in k for k in held)            # always going forward
    assert any(songclock.KEY_LEFT in k for k in held) and any(songclock.KEY_RIGHT in k for k in held)
    assert songclock.KEY_UP not in songclock.auto_keys_down(c.at(85.0))                 # coasting in the break
    assert songclock.KEY_SPACE in songclock.auto_keys_down(c.at(48.05))                 # on the drop
    tex = songclock.keyboard_texture(c.at(48.02), c.at(47.99))
    assert len(tex) == 768 and tex[songclock.KEY_SPACE] == 255 and tex[256 + songclock.KEY_SPACE] == 255
    again = songclock.keyboard_texture(c.at(48.1), c.at(48.1 - 1 / 30))
    assert again[songclock.KEY_SPACE] == 255 and again[256 + songclock.KEY_SPACE] == 0  # pressed once, then held
    path = [songclock.auto_mouse(c.at(t), 640, 360, False) for t in np.arange(16.0, 48.0, 0.5)]
    xs = [p[0] for p in path]
    assert max(xs) - min(xs) > 150 and all(0 <= p[0] <= 640 and 0 <= p[1] <= 360 for p in path)
    assert all(p[2] == 320 and p[3] == -180 for p in path)                             # the button held down


SONG_SHADER = """void mainImage(out vec4 c, in vec2 p){
    c = vec4(fract(iBeat), float(iSection) / 5.0, iMouse.x / iResolution.x, 1.0); }"""
KEY_SHADER = """void mainImage(out vec4 c, in vec2 p){
    c = vec4(texelFetch(iChannel0, ivec2(38, 0), 0).x, texelFetch(iChannel0, ivec2(32, 0), 0).x, 0.0, 1.0); }"""


def _px(r):
    return np.frombuffer(r.scene[0][0].read(), np.uint8).reshape(18, 32, 4)[9, 16, :3] / 255.0


def test_visuals_see_the_music_mouse_and_keys():
    from lazy_mixtape_maker.visuals import make_context
    try:
        make_context().release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL available: {e}")
    from lazy_mixtape_maker.video import GLRenderer
    c = songclock.SongClock(song(), start=5.0)
    r = GLRenderer(32, 18)
    try:
        r.auto_input = True
        sh = Shader("s", "s", SONG_SHADER)
        r.draw_shader(sh, 1.0, 0, 0, audio_t=5.0 + 50.25, clock=c)   # half a beat in, chorus
        px = _px(r)
        assert not r.warnings and px[0] == pytest.approx(0.5, abs=0.02) and px[1] == pytest.approx(0.4, abs=0.02)
        assert 0.05 < px[2] < 0.95
        keys = Shader("k", "k", KEY_SHADER, passes=[{"name": "Image", "type": "image", "code": KEY_SHADER,
                                                     "inputs": {"0": "keyboard"}}])
        r.draw_shader(keys, 1.0, 0, 0, audio_t=5.0 + 48.05, clock=c)
        assert tuple(_px(r)[:2]) == (1.0, 1.0)                        # forward held, space on the drop
        r.draw_shader(keys, 1.1, 1, 0, audio_t=5.0 + 85.0, clock=c)
        assert _px(r)[0] == 0.0                                        # the break: let go
        r.auto_input = False
        r.draw_shader(keys, 1.2, 2, 0, audio_t=5.0 + 48.05, clock=c)
        assert tuple(_px(r)[:2]) == (0.0, 0.0)                        # switched off: nothing pressed
    finally:
        r.release()


def test_visuals_can_see_the_drops_and_the_beat_grid_ahead():
    """iSongBpm, iFirstBeat and iDropTimes stay the same all through a song, whatever the mix speed."""
    from lazy_mixtape_maker.tempo import RateCurve
    an = song()
    an.grid_origin = 0.5
    c = songclock.SongClock(an, 0.0, RateCurve([0.0, 200.0], [1.0, 1.1]))
    a, b = c.at(5.0), c.at(90.0)
    for k in ("iSongBpm", "iFirstBeat", "iDropTimes"):
        assert a[k] == b[k]
    assert a["iSongBpm"] == 120.0 and a["iFirstBeat"] == 0.5 and a["iDropTimes"] == (48.0,) + (-1.0,) * 7
    for m in (a, b):                                              # the same beats as iBeat counts
        assert (m["iSongTime"] - m["iFirstBeat"]) * m["iSongBpm"] / 60 == pytest.approx(m["iBeat"])
    d = songclock.declarations("#ifdef LAZY_MIXTAPE_MAKER\nfloat f(int i){ return iDropTimes[i]; }\n#endif")
    assert "#define LAZY_MIXTAPE_MAKER 1" in d and "uniform float iDropTimes[8];" in d
    from lazy_mixtape_maker.visuals import make_context
    try:
        make_context().release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL available: {e}")
    from lazy_mixtape_maker.video import GLRenderer
    r = GLRenderer(32, 18)
    try:
        code = """#ifdef LAZY_MIXTAPE_MAKER
        void mainImage(out vec4 c, in vec2 p){ float x = 0.0; for(int i=0;i<8;i++) x += iDropTimes[i];
            c = vec4(x / 100.0, iSongBpm / 240.0, iFirstBeat, 1.0); }
        #endif"""
        r.draw_shader(Shader("d", "d", code), 1.0, 0, 0, audio_t=5.0, clock=c)
        assert _px(r) == pytest.approx([0.41, 0.5, 0.5], abs=0.01) and not r.warnings
    finally:
        r.release()
