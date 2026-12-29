"""A mix on real cassettes: where the sides end, what's left out there, and the files that come out."""
import os
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from lazy_mixtape_maker import audio_io, tape
from lazy_mixtape_maker.analysis import Section, SongAnalysis
from lazy_mixtape_maker.plan import Effect, MixSettings, plan_mix, timeline

SR = audio_io.SR


def load(f):
    import soundfile
    return soundfile.read(f, dtype="float32", always_2d=True)[0].T


def songs(n, seconds=240.0):
    lib = {}
    for i in range(n):
        a = SongAnalysis(id=f"s{i}", title=f"Song {i}", artist="Someone", duration=seconds, bpm=120.0, beat_period=.5, grid_origin=.7,
                         audio_start=.2, audio_end=seconds - 1.0, bar_energy=[.5] * int(seconds / 2), sections=[Section(.7, seconds - 1.3, "chorus", .5)])
        lib[a.id] = a
    return lib


def mix(n, seconds=240.0, **kw):
    lib = songs(n, seconds)
    return plan_mix(lib, list(lib), MixSettings(order="given", **kw)), lib


def test_letters():
    assert [tape.letter(k) for k in (0, 1, 2, 3, 25, 26, 27)] == ["A", "B", "C", "D", "Z", "AA", "AB"]


@pytest.mark.parametrize("minutes,n", [(60, 5), (60, 20), (90, 12), (90, 40)])
def test_sides_hold_whole_songs_and_fit(minutes, n):
    plan, lib = mix(n)
    t = tape.split(plan, lib, minutes, "Mix")
    assert len(t.sides) == 2 * t.count and [s.letter for s in t.sides] == [tape.letter(i) for i in range(len(t.sides))]
    order = [x.song_id for s in t.sides if s.plan for x in s.plan.tracks]
    assert order == [x.song_id for x in plan.tracks]
    for s in t.sides:
        assert s.seconds <= minutes * 30 and not s.too_long
    used = [s for s in t.sides if s.plan]
    for a, b in zip(used, used[1:]):                               # as many as fit: the next song wouldn't have
        i = a.first
        more = tape.cut_out(plan, lib, i, b.first)
        assert timeline(more)[-1].end / SR > minutes * 30


def test_no_trace_of_the_blend_where_a_side_ends():
    plan, lib = mix(20)
    before = plan.to_dict()
    for x in plan.tracks:
        x.effects = [Effect("echo", "end", -4.0, 4.0, {}), Effect("riser", "start", 0.0, 2.0, {})]
        x.rate_in = x.rate_out = 1.05
    want = plan.to_dict()
    t = tape.split(plan, lib, 60, "Mix")
    a, b = t.sides[0].plan, t.sides[1].plan
    last, first = a.tracks[-1], b.tracks[0]
    an = lib[last.song_id]
    assert an.audio_end <= last.src_end <= an.duration and first.src_start <= lib[first.song_id].audio_start
    assert not last.rate_out and not first.rate_in
    assert [e.anchor for e in last.effects] == ["start"] and [e.anchor for e in first.effects] == ["end"]
    assert timeline(a)[-1].overlap_out == 0 and timeline(b)[0].overlap_in == 0
    assert len(a.transitions) == len(a.tracks) - 1 and [x.type for x in a.transitions] == [x.type for x in plan.transitions[:len(a.transitions)]]
    assert plan.to_dict() == want and before != want                 # the mix itself isn't touched
    assert a.tracks[0].src_start == plan.tracks[0].src_start          # nor are the mix's own start and end


def test_short_clips_stay_clips():
    plan, lib = mix(120, mode="clips", clip_seconds=30)
    t = tape.split(plan, lib, 60, "Mix")
    cut = t.sides[0].plan.tracks[-1]
    assert cut.src_end - cut.src_start < 60


def test_a_song_longer_than_a_side():
    plan, lib = mix(3, seconds=2400.0)
    t = tape.split(plan, lib, 60, "Mix")
    assert [len(s.songs) for s in t.sides] == [1, 1, 1, 0]
    assert t.sides[0].too_long and t.sides[0].seconds == 1800 and t.sides[3].time == "blank"
    assert not any(s.too_long for s in tape.split(plan, lib, 90, "Mix").sides)


@pytest.mark.parametrize("name", ["", "X", "Friday Night Drive", "Averyveryverylongsinglewordthatneverends" * 2, "夜のドライブ", "a / b: c? " * 14])
@pytest.mark.parametrize("n", [1, 12, 90])
def test_card_and_labels(name, n):
    sides = [tape.Side("A", object(), 0, [("A rather long title for a song (Remix)", "An artist")] * n, 1500.0), tape.Side("B", None)]
    t = tape.Tapes(name, 60, sides * 2)
    card, page, lab = tape.jcard(t, 1, marks=False), tape.jcard(t, 0), tape.label(t, 0)
    assert card.size == (tape.CARD_W, tape.CARD_H) and page.size == (tape.CARD_W + 2 * tape.MARGIN, tape.CARD_H + 2 * tape.MARGIN)
    a = np.asarray(lab)[..., 3]
    assert lab.size == tape.LABEL and a[300, 555] == 0
    assert a[0, 0] == a[0, -1] == a[-1, 0] == a[-1, -1] == 255                      # square corners


@pytest.fixture
def tiny(tmp_path, monkeypatch):
    """Four songs of 20 s on a "tape" with 32 s to a side."""
    lib, paths = songs(4, 20.0), {}
    for i, k in enumerate(lib):
        x = np.arange(20 * SR) / SR
        y = (.3 * np.sin(2 * np.pi * (220 + 110 * i) * x)).astype(np.float32)
        audio_io.write_audio(tmp_path / f"{k}.wav", np.stack([y, y]))
        paths[k] = str(tmp_path / f"{k}.wav")
    plan = plan_mix(lib, list(lib), MixSettings(order="given", overlap_bars=4))
    return plan, lib, paths


def test_files(tiny, tmp_path):
    from PIL import Image
    plan, lib, paths = tiny
    t = tape.split(plan, lib, 32 / 30, "Mix: vol. 1/2")
    assert t.count == 2 or t.count == 1
    said = []
    r = tape.save(t, lib, paths, tmp_path / "out", ".flac", None, lambda m, f: said.append(f))
    out = Path(r["folder"])
    used = [s for s in t.sides if s.plan]
    assert len(r["audio"]) == len(used) and len(r["cards"]) == t.count and len(r["labels"]) == 2 * t.count
    assert "Song 0" in (out / "Track list.txt").read_text(encoding="utf-8")
    for f, s in zip(r["audio"], used):
        got = load(f)
        assert got.shape[1] / SR == pytest.approx(s.seconds, abs=1.2)
        assert np.abs(got[:, int((s.seconds - 1.6) * SR):int((s.seconds - 1.4) * SR)]).max() > .1       # its last song isn't faded out
    assert Image.open(r["cards"][0]).info["dpi"][0] == pytest.approx(300, abs=1)
    assert said == sorted(said) and said[-1] <= 1.0
    again = tape.save(t, lib, paths, tmp_path / "out", None)
    assert again["folder"] != r["folder"] and not again["audio"]                    # never over an earlier one


def test_too_long_a_song_fades_out(tiny, tmp_path):
    plan, lib, paths = tiny
    t = tape.split(plan, lib, 24 / 60, "Mix")                                     # 12 s to a side
    assert t.sides[0].too_long
    got = load(tape.save(t, lib, paths, tmp_path / "o", ".wav")["audio"][0])
    assert got.shape[1] / SR == pytest.approx(12.0, abs=.05)
    assert np.abs(got[:, :3 * SR]).max() > .1 and np.abs(got[:, -int(.1 * SR):]).max() < .02


def test_stopping_leaves_nothing_behind(tiny, tmp_path):
    plan, lib, paths = tiny

    def stop(_m, f):
        if f > .3:
            raise RuntimeError("stopped")
    (tmp_path / "o").mkdir()
    with pytest.raises(RuntimeError):
        tape.save(tape.split(plan, lib, 32 / 30, "Mix"), lib, paths, tmp_path / "o", ".wav", None, stop)
    assert not list((tmp_path / "o").iterdir())


def test_dialog(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog
    app = QApplication.instance() or QApplication([])
    from lazy_mixtape_maker.gui import tape_dialog
    plan, lib = mix(20)
    kept = {}
    monkeypatch.setattr(tape_dialog.prefs, "get", kept.get)
    monkeypatch.setattr(tape_dialog.prefs, "set", kept.__setitem__)
    d = tape_dialog.TapeDialog(plan, lib, "My mix", tmp_path)
    assert d.tapes.minutes == 90
    d.group.button(60).setChecked(True)
    assert d.tapes.minutes == 60 and d.tapes.count > 1 and d.which.count() == d.tapes.count
    d.which.setCurrentIndex(1)
    d.name.setText("Another name")
    d.audio.setChecked(False)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    d.accept()
    assert d.result() and d.tapes.name == "Another name" and d.ext is None and kept["tape_minutes"] == 60
    app.processEvents()
