"""Short previews: rendering just one transition, or four songs, and placing them on the mix's timeline."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

from lazy_mixtape_maker import audio_io  # noqa: E402
from lazy_mixtape_maker.audio_io import SR  # noqa: E402
from lazy_mixtape_maker.engine import new_session, preview_songs, preview_window  # noqa: E402
from lazy_mixtape_maker.plan import MixSettings, timeline  # noqa: E402
from lazy_mixtape_maker.render import render_mix  # noqa: E402

SHORT = [("intro", 4), ("verse", 8), ("chorus", 8), ("verse", 8), ("chorus", 8), ("outro", 4)]


@pytest.fixture(scope="module")
def session(tmp_path_factory):
    d = tmp_path_factory.mktemp("songs")
    for name, bpm, root, minor in (("one", 120, 9, True), ("two", 124, 0, True), ("three", 122, 7, False),
                                   ("four", 118, 2, True), ("five", 121, 4, True)):
        synth.make_song(d / f"Artist - {name}.wav", bpm, root, minor, structure=SHORT, fmt="wav",
                        tags={"title": name, "artist": "Artist"})
    s, errors = new_session(audio_io.list_audio_files([d]), MixSettings(seed=1, overlap_bars=4), name="Prev")
    assert not errors
    return s


def test_which_songs_a_preview_covers(session):
    plan = session.plan
    slots = timeline(plan)
    n = len(plan.tracks)
    assert preview_songs(plan, "mix", 30.0) is None
    for i in range(n - 1):
        mid = (slots[i + 1].start + slots[i + 1].overlap_in / 2) / SR
        assert preview_songs(plan, "transition", mid + 1.0) == (i, i + 1)
        first, last = preview_songs(plan, "four", mid)
        assert last - first == 3 and first <= i and i + 1 <= last          # four songs around that transition
    assert preview_songs(plan, "four", 0.0) == (0, 3)
    assert preview_songs(plan, "four", 1e6) == (n - 4, n - 1)


@pytest.mark.parametrize("scope", ["transition", "four"])
def test_window_sounds_exactly_like_that_part_of_the_mix(session, scope):
    plan, lib, paths = session.plan, session.library, session.paths
    slots = timeline(plan)
    at = (slots[2].start + slots[2].overlap_in / 2) / SR             # the transition from song 2 into song 3
    t0, t1 = preview_window(plan, scope, at)
    assert t0 < at < t1
    full = render_mix(plan, lib, paths)
    part = render_mix(plan, lib, paths, window=(t0, t1))
    assert part.shape == (2, int(t1 * SR) - int(t0 * SR))
    assert part.shape[1] < full.shape[1] * (0.6 if scope == "transition" else 0.95)   # much shorter than the mix
    ref = full[:, int(t0 * SR):int(t0 * SR) + part.shape[1]]
    for k in range(0, part.shape[1] - SR, SR):                      # every second of it, blend included
        a, b = part[:, k:k + SR].mean(axis=0), ref[:, k:k + SR].mean(axis=0)
        if np.std(b) > 1e-3:
            assert float(np.corrcoef(a, b)[0, 1]) > 0.97, (k / SR, scope)


def test_window_is_quicker_to_render(session):
    import time
    plan, lib, paths = session.plan, session.library, session.paths
    t = time.monotonic()
    render_mix(plan, lib, paths)
    whole = time.monotonic() - t
    t = time.monotonic()
    render_mix(plan, lib, paths, window=preview_window(plan, "transition", 60.0))
    assert time.monotonic() - t < whole * 0.6


def test_play_button_previews_just_a_transition(session, tmp_path, monkeypatch):
    import os
    import time
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker.gui.main_window import MainWindow
    from lazy_mixtape_maker.session import save_session
    save_session(session, tmp_path / "p.lmm")
    w = MainWindow()
    w.show()
    w.load_session(tmp_path / "p.lmm")

    def wait_for(cond, secs=120):
        end = time.monotonic() + secs
        while time.monotonic() < end and not cond():
            app.processEvents()
            time.sleep(0.03)
        return cond()

    slots = timeline(w.state.plan)
    at = (slots[3].start + slots[3].overlap_in / 2) / SR
    w.scope.setCurrentIndex(w.scope.findData("transition"))
    w._seek(at)
    t = time.monotonic()
    w.toggle_play()                                        # plays as it renders: no wait for the whole preview
    pv = w._pv
    assert pv["scope"] == "transition" and pv["t0"] < at < pv["t1"] and pv["t1"] - pv["t0"] < 60
    assert w._player.loaded, w._player.error
    src = w._player._src
    assert wait_for(lambda: src.ready and src._have, 30)
    assert time.monotonic() - t < 15
    assert w.state.preview_path is None                    # (nothing is written to a file)
    # the playhead follows along on the mix's own timeline
    w._player.seek(5.0)
    assert src.position() == pytest.approx(pv["t0"] + 5.0, abs=0.01)
    w._seek(pv["t0"] + 6.0)
    assert w.timeline.playhead == pytest.approx(pv["t0"] + 6.0)
    assert src.position() == pytest.approx(pv["t0"] + 6.0, abs=0.01)
    # pressing Play again (pause / play, back to back) keeps going with what's there
    for _ in range(4):
        w.toggle_play()
        w.toggle_play()
    assert w._player._src is src and w._pv is pv
    w._player.pause()
    w.state.preview_path = None                 # "it may sound different"... but nothing heard changed: kept
    assert w._pv_valid("transition")
    w.state.edit(lambda p, lib: setattr(p.tracks[0], "gain_db", p.tracks[0].gain_db + 3.0), audio=False)
    w.state.preview_path = None                 # now it does
    assert not w._pv_valid("transition")
    w.toggle_play()                             # a new one, straight away (only what the edit touched renders)
    assert w._player._src is not src and w._pv_valid("transition")
    w._player.pause()
    w.state.undo()
    w.state.preview_path = None
    # the whole mix: from the playhead, to the end
    w.scope.setCurrentIndex(w.scope.findData("mix"))
    w._player.pause()
    w._seek(30.0)
    w.toggle_play()
    assert w._pv["scope"] == "mix" and w._pv["t0"] == 0.0 and w._player._src.position() == pytest.approx(30.0)
    w._seek(2.0)                                 # anywhere in the mix
    assert w._player._src.position() == pytest.approx(2.0, abs=0.01)
    w.stop()
    assert w.timeline.playhead == 0.0
    w._player.pause()
    w.state.dirty = False
    w.close()


def test_jumping_around_never_drops_a_card_on_screen():
    """The song cards are kept least-recently-used: seeking back to a blend between two old songs used to drop the
    incoming song's card while fetching the outgoing one's, and the preview crashed on the released texture."""
    try:
        from lazy_mixtape_maker.video import GLRenderer
        r = GLRenderer(64, 36)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL: {e}")
    from PIL import Image
    try:
        mk = lambda: Image.new("RGBA", (8, 8), (255, 0, 0, 255))
        for i in range(8):                                    # songs 0..7 shown one after another
            r.card(f"s{i}", mk)
        a = r.card("s1", mk)                                  # back to the blend 0 -> 1: song 1 comes in ...
        b = r.card("s0", mk)                                  # ... and song 0 goes out
        r.composite(0.0, a, 1.0, b, 1.0)                      # both still alive
        assert r.cards.get("s1") is a
    finally:
        r.release()
