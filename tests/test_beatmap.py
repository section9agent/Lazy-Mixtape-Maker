"""The beat mapper: four lines on a bar's beats (and a check line on a later bar) give a song an exact grid."""
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

from lazy_mixtape_maker import beatmap  # noqa: E402
from lazy_mixtape_maker.analysis import SongAnalysis, analyze_file, sidecar_path  # noqa: E402
from lazy_mixtape_maker.beatmap import BeatMapError  # noqa: E402

SHORT = [("intro", 4), ("verse", 8), ("chorus", 8), ("outro", 4)]


# ------------------------------------------------------------------ the arithmetic
def test_four_beats_give_the_tempo_and_downbeat():
    period, origin = beatmap.fit([1.0, 1.5, 2.0, 2.5])
    assert 60 / period == pytest.approx(120.0) and origin == pytest.approx(1.0)
    # one line a little off: the fit through all four barely moves
    period, origin = beatmap.fit([1.0, 1.51, 2.0, 2.5])
    assert 60 / period == pytest.approx(120.0, abs=0.6)
    with pytest.raises(BeatMapError):
        beatmap.fit([1.0, 0.9, 2.0, 2.5])                   # out of order
    with pytest.raises(BeatMapError):
        beatmap.fit([1.0, 1.01, 1.02, 1.03])                # far too fast to be beats


def test_a_later_bar_pins_the_tempo_exactly():
    # 64 bars of 123.456 BPM: an error of a few ms at the check line is a tiny tempo error
    period = 60 / 123.456
    t = 2.0 + 64 * 4 * period
    assert 60 / beatmap.stretch(2.0, t + 0.004, 64) == pytest.approx(123.456, abs=0.005)
    with pytest.raises(BeatMapError):
        beatmap.stretch(2.0, 1.0, 4)


def test_applying_and_going_back():
    an = SongAnalysis(id="x", bpm=121.0, beat_period=60 / 121.0, grid_origin=0.3)
    beatmap.apply(an, 0.5, 1.25, check=(32, 65.25))
    assert an.bpm == pytest.approx(120.0) and an.grid_origin == 1.25 and beatmap.is_mapped(an)
    assert an.beatmap["marks"] == pytest.approx([1.25, 1.75, 2.25, 2.75]) and an.beatmap["check"] == [32, 65.25]
    beatmap.apply(an, 0.49, 1.2)                             # mapped again: the automatic grid is still the first
    assert an.beatmap["auto"]["bpm"] == 121.0 and "check" not in an.beatmap
    assert beatmap.reset(an) and an.bpm == 121.0 and an.grid_origin == 0.3 and not an.beatmap
    assert not beatmap.reset(an)
    d = SongAnalysis.from_dict(json.loads(json.dumps(SongAnalysis(id="y").to_dict())))
    assert d.beatmap == {}


def test_clicks_land_on_the_grid():
    sr = 8000
    y = np.zeros((2, sr * 4), np.float32)
    out = beatmap.with_clicks(y, sr, 0.5, 0.25, 0.0, 4.0)
    hits = np.flatnonzero(np.abs(out[0]) > 0.05)
    starts = hits[np.r_[True, np.diff(hits) > 50]] / sr
    assert starts[:4] == pytest.approx([0.25, 0.75, 1.25, 1.75], abs=0.002)


# ------------------------------------------------------------------ kept with the song
@pytest.fixture()
def song(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    p = tmp_path / "songs" / "A - mapped.wav"
    p.parent.mkdir()
    synth.make_song(p, 124.0, 0, True, structure=SHORT)
    return p


def test_a_beat_map_survives_analysing_again(song, tmp_path):
    cache = tmp_path / "cache"
    an = analyze_file(song, cache_dir=cache)
    auto_bpm = an.bpm
    beatmap.apply(an, 60 / 124.2, 0.37)
    from lazy_mixtape_maker.analysis import save_analysis
    save_analysis(an, cache)
    again = analyze_file(song, cache_dir=cache, force=True)       # e.g. "Analyse again"
    assert again.bpm == pytest.approx(124.2) and again.grid_origin == pytest.approx(0.37)
    assert again.beatmap["auto"]["bpm"] == pytest.approx(auto_bpm, abs=0.5)
    assert "beatmap" in json.loads(sidecar_path(song).read_text())


def test_deep_analysis_keeps_the_users_grid(monkeypatch):
    from lazy_mixtape_maker import deep
    an = SongAnalysis(id="s", bpm=120.0, beat_period=0.5, grid_origin=0.1)
    beatmap.apply(an, 0.5, 0.2)
    monkeypatch.setattr(deep, "cached", lambda sid: {"x": 1})
    monkeypatch.setattr(deep, "to_fields", lambda a, d: {"bpm": 99.0, "beat_period": 60 / 99, "grid_origin": 3.0,
                                                          "sections": []})
    deep.use({"s": an}, {}, "s", True)
    assert an.bpm == pytest.approx(120.0) and an.grid_origin == 0.2 and an.sections == []


# ------------------------------------------------------------------ the window
@pytest.fixture()
def win(song, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker import audio_io
    from lazy_mixtape_maker.engine import new_session
    from lazy_mixtape_maker.gui.main_window import MainWindow
    from lazy_mixtape_maker.plan import MixSettings
    other = song.parent / "B - other.wav"
    synth.make_song(other, 120.0, 7, False, structure=SHORT)
    s, _ = new_session(audio_io.list_audio_files([song.parent]), MixSettings(seed=1), name="BM")
    w = MainWindow()
    w.state.session = s
    w.state.changed.emit()
    yield app, w
    w.state.dirty = False
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Discard))
    w.close()


def _sid(w, name):
    return next(i for i, a in w.state.lib.items() if name in Path(a.path).name)


def test_mapping_a_song_in_the_window(win):
    from lazy_mixtape_maker.gui.beat_mapper import BeatMapperDialog
    app, w = win
    st = w.state
    sid = _sid(w, "mapped")
    an = st.lib[sid]
    dlg = BeatMapperDialog(st, sid, w)
    v = dlg.view
    assert len(v.marks) == 4 and v.marks[0] >= an.audio_start - 0.05          # starts on the app's own grid
    # place the four lines by hand: 125 BPM from 0.5 s
    v.snap_on = False
    for i, t in enumerate([0.5, 0.98, 1.46, 1.94]):
        v.move(("mark", i), t)
    assert "125.00 BPM" in dlg.readout.text()
    # a check line 16 bars later, a touch later still: the tempo is measured over the whole stretch
    dlg.toggle_check()
    dlg.bars.setValue(17)
    v.move(("check",), 0.5 + 16 * 4 * 0.48 + 0.064)
    period, origin = v.grid()
    assert 60 / period == pytest.approx(60 / (0.48 + 0.064 / 64), abs=1e-6) and origin == pytest.approx(0.5)
    assert v.marks[1] - v.marks[0] == pytest.approx(period)                   # 2-4 follow the measured tempo
    dlg.use()
    assert an.bpm == pytest.approx(60 / period) and an.grid_origin == pytest.approx(0.5)
    assert an.beatmap["check"][0] == 16
    assert json.loads(sidecar_path(an.path).read_text())["beatmap"]          # kept with the song
    st.select(next(i for i, t in enumerate(st.plan.tracks) if t.song_id == sid))
    w.inspector.track_tab.refresh()
    assert "beat-mapped by you" in w.inspector.track_tab.info.text()
    # undo brings back the app's grid; redo the map
    st.undo()
    assert not an.beatmap and an.bpm != pytest.approx(60 / period)
    st.redo()
    assert an.beatmap and an.bpm == pytest.approx(60 / period)
    # reopening shows the lines where they were left
    dlg2 = BeatMapperDialog(st, sid, w)
    assert dlg2.view.marks[0] == pytest.approx(0.5) and dlg2.view.check[0] == 16
    dlg2.back_to_auto()
    assert not an.beatmap


def test_the_lines_snap_onto_the_beats(win):
    from lazy_mixtape_maker.gui.beat_mapper import BeatMapperDialog
    app, w = win
    sid = _sid(w, "mapped")
    dlg = BeatMapperDialog(w.state, sid, w)
    dlg._find_attacks()
    v = dlg.view
    if v.attacks is None or not len(v.attacks):
        pytest.skip("no attacks found")
    near = float(v.attacks[len(v.attacks) // 2])
    assert beatmap.snap(near + 0.02, v.attacks) == pytest.approx(near)
    assert beatmap.snap(near + 0.5, v.attacks, within=0.06) in (near + 0.5, *v.attacks)
    dlg.reject()
