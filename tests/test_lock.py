"""Locked songs: kept exactly as they are - place, settings, effects and the blends either side - when the mix is
made again or its settings change."""
import copy

import pytest

from lazy_mixtape_maker import plan as planmod
from lazy_mixtape_maker.analysis import Section, SongAnalysis
from lazy_mixtape_maker.plan import MixSettings


def library(n=7):
    lib = {}
    for i in range(n):
        bpm = 112.0 + 3.0 * i
        bp = 60.0 / bpm
        lib[f"s{i}"] = SongAnalysis(
            id=f"s{i}", title=f"Song {i}", bpm=bpm, beat_period=bp, grid_origin=0.0, duration=200.0,
            audio_start=0.0, audio_end=200.0, key_tonic=(i * 5) % 12, key_mode="minor" if i % 2 else "major",
            loudness_lufs=-12.0 - i, sections=[Section(0, 30, "intro", .3), Section(30, 170, "chorus", .9),
                                               Section(170, 200, "outro", .3)],
            bar_energy=[0.5] * 60)
    return lib


def snapshot(t):
    d = copy.deepcopy(t.__dict__)
    d["effects"] = [(e.type, e.anchor, e.offset, e.duration, e.id) for e in t.effects]
    return d


def test_locked_songs_stay_put_through_a_new_mix():
    lib = library()
    p = planmod.plan_mix(lib, list(lib), MixSettings(seed=1))
    i = 3
    t = p.tracks[i]
    planmod.add_effect(p, i, "phaser", "start", 4.0, 3.0)            # an effect by hand...
    planmod.set_transition(p, lib, i, "echo_out", 16)                 # ...and a blend chosen by hand
    planmod.set_track_bounds(p, lib, i, 12.0, 150.0)
    planmod.set_locked(p, lib, i, True)
    before = snapshot(p.tracks[i])
    into = p.transition_after(i - 1)
    for seed in (2, 3, 4, 5):
        new = planmod.plan_mix(lib, list(lib), MixSettings(seed=seed, shuffle=seed), keep=p)
        assert len(new.tracks) == len(p.tracks) and new.tracks[i].uid == t.uid
        assert snapshot(new.tracks[i]) == before                        # untouched: tempo, key, length, effects
        out = new.transition_after(i)
        assert (out.type, out.overlap_beats) == ("echo_out", 16)
        tin = new.transition_after(i - 1)
        assert (tin.type, tin.overlap_beats) == (into.type, into.overlap_beats)
        assert sorted(x.song_id for x in new.tracks) == sorted(lib)    # every song once
        # its neighbours blend at the locked song's tempo
        prev, nxt = new.tracks[i - 1], new.tracks[i + 1]
        edge_in = t.bpm / t.rate * (t.rate_in or t.rate)
        assert prev.rate_out and abs(prev.bpm / prev.rate * prev.rate_out / edge_in - 1) < 1e-6 or \
            abs(prev.bpm / prev.rate * prev.rate_out / edge_in - 2) < 1e-6 or \
            abs(prev.bpm / prev.rate * prev.rate_out / edge_in - 0.5) < 1e-6
        assert nxt.uid != t.uid


def test_new_settings_leave_locked_songs_alone():
    lib = library()
    p = planmod.plan_mix(lib, list(lib), MixSettings(seed=1))
    planmod.set_locked(p, lib, 0, True)
    planmod.set_locked(p, lib, 1, True)
    before = [snapshot(x) for x in p.tracks[:2]]
    between = p.transition_after(0)
    p.settings = MixSettings(seed=9, tempo_mode="locked", master_bpm=128.0, key_match=False, transition_style="cut")
    planmod.recompute(p, lib)
    assert [snapshot(x) for x in p.tracks[:2]] == before
    tr = p.transition_after(0)
    assert (tr.type, tr.overlap_beats) == (between.type, between.overlap_beats)
    assert all(x.type == "cut_fx" for x in p.transitions[2:])         # the rest follows the new settings
    assert p.tracks[3].bpm == pytest.approx(128.0, rel=0.13)
    planmod.set_locked(p, lib, 0, False)
    planmod.set_locked(p, lib, 1, False)
    planmod.recompute(p, lib)
    assert all(x.type == "cut_fx" for x in p.transitions)              # unlocked: back to the settings


def test_locked_flag_is_saved():
    lib = library(3)
    p = planmod.plan_mix(lib, list(lib), MixSettings())
    planmod.set_locked(p, lib, 1, True)
    q = planmod.MixPlan.from_dict(p.to_dict())
    assert [t.locked for t in q.tracks] == [False, True, False]
