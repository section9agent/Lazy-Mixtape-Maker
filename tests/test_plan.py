

def test_never_used_transitions_and_effects(tmp_path, monkeypatch):
    """Mix > Never use: the AI picks something else (here: no backspins, no crossfades at all)."""
    import random as _r
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    from lazy_mixtape_maker import plan as planmod, prefs
    prefs.set_avoid({"fx:backspin", "fx:echo", "tr:crossfade", "tr:cut"})
    seen_fx, seen_tr = set(), set()
    for seed in range(30):
        p = planmod.MixPlan(settings=planmod.MixSettings(seed=seed, transition_style="cut" if seed % 3 == 0 else "auto"))
        for i in range(2):
            p.tracks.append(planmod.TrackPlan(song_id=f"s{i}", src_start=0.0, src_end=120.0, bpm=120.0))
        tr = planmod.Transition(p.tracks[0].uid, p.tracks[1].uid, "cut_fx", 0)
        rng = _r.Random(seed)
        planmod._auto_effects(p.tracks[0], p.tracks[1], tr, p, rng)
        seen_fx |= {e.type for t in p.tracks for e in t.effects}
        p.settings.avoid = ["tr:eq_swap"]                           # (a mix's own list adds to the app's)
        assert planmod.avoided(p) >= {"tr:eq_swap", "tr:crossfade", "fx:backspin"}
    assert seen_fx and not seen_fx & {"backspin", "echo"}
    prefs.set_avoid(set())
    assert planmod.avoided() == set()


def test_generated_mix_skips_ruled_out_transitions(tmp_path, monkeypatch):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).parent))
    import synth
    from lazy_mixtape_maker import audio_io, prefs
    from lazy_mixtape_maker.engine import new_session
    from lazy_mixtape_maker.plan import MixSettings
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    d = tmp_path / "s"
    d.mkdir()
    for i, (bpm, root) in enumerate(((120, 9), (122, 0), (121, 7), (119, 2))):
        synth.make_song(d / f"A - s{i}.wav", bpm, root, True, structure=[("intro", 8), ("verse", 8), ("outro", 8)])
    s, _ = new_session(audio_io.list_audio_files([d]), MixSettings(seed=4))
    assert any(t.type == "eq_swap" for t in s.plan.transitions)
    prefs.set_avoid({"tr:eq_swap"})
    s2, _ = new_session(audio_io.list_audio_files([d]), MixSettings(seed=4))
    kinds = {t.type for t in s2.plan.transitions}
    from lazy_mixtape_maker.plan import STEM_TYPES
    assert "eq_swap" not in kinds and kinds and not kinds & set(STEM_TYPES)     # (something else instead)
    prefs.set_avoid(set())
