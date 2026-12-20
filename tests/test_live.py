"""Live playback: the mix rendered a piece at a time just ahead of where it plays, so Play starts at once; it
sounds like the exported mix, replays from memory, and after an edit only the touched pieces render again."""
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

from lazy_mixtape_maker import audio_io, live, plan as planmod  # noqa: E402
from lazy_mixtape_maker.audio_io import SR  # noqa: E402
from lazy_mixtape_maker.engine import new_session  # noqa: E402
from lazy_mixtape_maker.plan import MixSettings, timeline  # noqa: E402
from lazy_mixtape_maker.render import render_mix  # noqa: E402

SHORT = [("intro", 4), ("verse", 8), ("chorus", 8), ("verse", 8), ("outro", 4)]


@pytest.fixture(scope="module")
def session(tmp_path_factory):
    d = tmp_path_factory.mktemp("songs")
    for name, bpm, root, minor in (("one", 120, 9, True), ("two", 124, 0, True), ("three", 122, 7, False),
                                   ("four", 118, 2, True)):
        synth.make_song(d / f"Artist - {name}.wav", bpm, root, minor, structure=SHORT, fmt="wav",
                        tags={"title": name, "artist": "Artist"})
    s, errors = new_session(audio_io.list_audio_files([d]), MixSettings(seed=2, overlap_bars=4), name="Live")
    assert not errors
    return s


def drain(src, block=2048, timeout=120.0):
    out, t = [], time.monotonic()
    while time.monotonic() - t < timeout:
        a = src.read(block)
        if a is None:
            time.sleep(0.01)
            continue
        out.append(a)
        if src.at_end and len(a) < block:
            break
    src.close()
    return np.concatenate(out).T.astype(np.float32) / 32767.0


def test_it_sounds_like_the_export(session):
    plan, lib, paths = session.plan, session.library, session.paths
    full = render_mix(plan, lib, paths)
    snap = live.Snapshot(plan, lib, paths)
    cache = live.ChunkCache()
    start = 3.3
    got = drain(live.LiveSource(snap, cache, start))
    ref = full[:, int(start * SR):]
    n = min(ref.shape[1], got.shape[1])
    assert n > ref.shape[1] - SR                                  # all of it, to the end
    # Every second, blends and effects included, has the same sound (spectrum) at the same level. (Not the very
    # same samples: a song that's sped up is stretched in little windows, and a piece rendered on its own picks
    # them a little differently - you can't hear it, the old short previews did the same.)
    for k in range(0, n - SR, SR):
        a, b = got[:, k:k + SR], ref[:, k:k + SR]
        if np.std(b) > 1e-3:
            assert float(np.corrcoef(spectrum(a), spectrum(b))[0, 1]) > 0.9, k / SR
            assert abs(20 * np.log10(np.sqrt((a ** 2).mean()) / np.sqrt((b ** 2).mean()))) < 1.0, k / SR
    # and no clicks where the pieces join
    for j in range(1, int(n / SR / live.CHUNK) + 1):
        at = int(j * live.CHUNK * SR) - int(start * SR)
        if 0 < at < n - 10:
            jump = np.abs(np.diff(got[:, at - 200:at + 200], axis=1)).max()
            usual = np.abs(np.diff(ref[:, at - 2000:at + 2000], axis=1)).max()
            assert jump <= usual * 1.5 + 1e-3, j


def spectrum(x):
    m = x.mean(axis=0)
    f = np.abs(np.fft.rfft(m * np.hanning(len(m))))
    return np.log10(np.add.reduceat(f, np.unique(np.geomspace(1, len(f) - 1, 60).astype(int))) + 1e-6)


def test_it_starts_quickly_and_replays_from_memory(session):
    plan, lib, paths = session.plan, session.library, session.paths
    snap = live.Snapshot(plan, lib, paths)
    cache = live.ChunkCache()
    at = timeline(plan)[1].start / SR + 1.0                      # in a blend
    t = time.monotonic()
    src = live.LiveSource(snap, cache, at)
    while src.read(1024) is None:
        time.sleep(0.005)
    first = time.monotonic() - t
    t = time.monotonic()
    full = render_mix(plan, lib, paths)                           # (the old way: everything, before a sound)
    whole = time.monotonic() - t
    assert first < whole * 0.5, (first, whole)
    time.sleep(1.0)
    src.close()
    assert len(cache) >= 1
    t = time.monotonic()
    again = live.LiveSource(live.Snapshot(plan, lib, paths), cache, at)
    while again.read(1024) is None:
        time.sleep(0.002)
    assert time.monotonic() - t < 0.3                             # heard before, nothing changed: no rendering
    again.close()
    del full


def test_an_edit_renders_only_what_it_touches(session):
    plan, lib, paths = session.plan, session.library, session.paths
    snap = live.Snapshot(plan, lib, paths)
    p2 = planmod.MixPlan.from_dict(plan.to_dict())
    last = len(p2.tracks) - 1
    p2.tracks[last].gain_db += 4.0                                # louder last song
    snap2 = live.Snapshot(p2, lib, paths)
    first_of_last = int(timeline(p2)[last].start / SR // live.CHUNK)
    k_end = int(snap.total // live.CHUNK)
    same = [k for k in range(k_end + 1) if snap.key(k) == snap2.key(k)]
    assert 0 in same and 1 in same                                # the start of the mix is still good
    assert all(k < first_of_last for k in same)                   # everything with that song in it is redone


def test_seek_and_a_short_window(session):
    plan, lib, paths = session.plan, session.library, session.paths
    snap = live.Snapshot(plan, lib, paths)
    src = live.LiveSource(snap, live.ChunkCache(), 12.0, 20.0, lo=10.0)
    assert src.t0 == 10.0 and abs(src.position() - 12.0) < 1e-6
    got = drain(src)
    assert abs(got.shape[1] - 8.0 * SR) < 2                       # stops at the end of the window
    src = live.LiveSource(snap, live.ChunkCache(), 12.0, 20.0, lo=10.0)
    src.seek(5.0)                                                 # (kept inside the window)
    assert abs(src.position() - 10.0) < 1e-6
    src.close()
