"""High-level API used by the CLI now and the GUI later."""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import audio_io, cue as cuemod, formats
from .analysis import analyze_file
from .plan import MixSettings, plan_mix
from .render import save_mix
from .session import Session

LONG_FILE = 20 * 60                       # seconds: anything longer is analysed on its own (it needs the memory)


def _is_long(f: Path) -> bool:
    try:
        import mutagen
        return mutagen.File(str(f)).info.length > LONG_FILE
    except Exception:  # noqa: BLE001 - not a file mutagen knows: go by its size
        try:
            return f.stat().st_size > 200_000_000
        except OSError:
            return False


def analyze_library(files, progress=None, cache_dir=None, force=False, at_once: int | None = None):
    """Analyse songs, up to three at a time when the computer has processor cores to spare.
    Returns (library, paths, errors), in the order of the files."""
    files = [Path(f) for f in files]
    share, got, errors = [0.0] * len(files), {}, {}

    def one(i):
        f = files[i]

        def tick(stage, frac):
            share[i] = frac
            if progress:
                progress(f"analysing {f.name}: {stage}", sum(share) / len(files))
        try:
            got[i] = analyze_file(f, cache_dir=cache_dir, force=force, progress=tick)
        except Exception as e:  # keep going; report at the end
            errors[i] = str(e)
        share[i] = 1.0

    at_once = at_once or max(1, min(3, (os.cpu_count() or 2) // 2))
    if len(files) > 1 and at_once > 1:
        alone = [i for i, f in enumerate(files) if _is_long(f)]
        with ThreadPoolExecutor(at_once, thread_name_prefix="analyse") as pool:
            list(pool.map(one, sorted(set(range(len(files))) - set(alone))))
    else:
        alone = list(range(len(files)))
    for i in alone:
        one(i)
    lib = {got[i].id: got[i] for i in sorted(got)}
    paths = {got[i].id: str(files[i].resolve()) for i in sorted(got)}
    return lib, paths, {str(files[i]): errors[i] for i in sorted(errors)}


def new_session(files, settings: MixSettings | None = None, progress=None, name="Untitled mixtape") -> tuple[Session, dict]:
    lib, paths, errors = analyze_library(files, progress)
    if len(lib) < 2:
        raise ValueError("Need at least two analysable songs to make a mix")
    plan = plan_mix(lib, list(lib), settings or MixSettings())
    return Session(library=lib, plan=plan, paths=paths, name=name), errors


def export_session(session: Session, out_path, progress=None, write_cue: bool = True, audio=None, quality: str | None = None) -> dict:
    """Save the mix as audio, with its cue sheet. It's rendered straight into the file, however long it is, unless
    it has been rendered already (`audio`: an array, or an audio_io.Sound). quality: see audio_io.Writer."""
    out_path = Path(out_path)
    notes: list = []
    meta = {"title": session.name, "artist": "Lazy Mixtape Maker"}
    if audio is None:
        out_path, seconds = save_mix(session.plan, session.library, session.paths, out_path, progress=progress,
                                     notes=notes, metadata=meta, quality=quality)
    else:
        audio_io.write_audio(out_path, audio, metadata=meta, quality=quality)
        seconds = audio.shape[1] / audio_io.SR
    result = {"audio": str(out_path), "seconds": seconds, "notes": notes}
    if write_cue:
        cue_path = out_path.with_suffix(".cue")
        txt_path = out_path.with_suffix(".tracklist.txt")
        cuemod.write_cue(cue_path, session.plan, session.library, out_path.name, title=session.name)
        cuemod.write_tracklist_txt(txt_path, session.plan, session.library)
        result.update(cue=str(cue_path), tracklist=str(txt_path))
    session.export = {"format": out_path.suffix.lower().lstrip(".")}
    return result


def export_both(session: Session, audio_path, video_path, video_settings=None, shaders=None, progress=None,
                cancel=None, write_cue: bool = True, rates: dict | None = None, quality: str | None = None) -> dict:
    """Render the mix once, save it as audio (plus cue sheet) and use the same render for the video (rates: what
    video.estimate_video found)."""
    from .video import Cancelled, render_video, work_folder

    say = progress or (lambda msg, frac: None)
    fmt, q = formats.find(audio_path, quality)
    whole = fmt.key in ("wav", "flac") and q.bits > 16
    with work_folder(video_path) as tmp:
        if whole:                                       # (the file just saved is the video's soundtrack too)
            res = export_session(session, audio_path, lambda m, f: say(m, 0.36 * f), write_cue, quality=quality)
            sound = audio_io.Sound(res["audio"])
        else:                                              # an mp3, say: the video gets the mix itself, not a copy of a copy
            notes: list = []
            path, _ = save_mix(session.plan, session.library, session.paths, tmp / "mix.wav",
                               progress=lambda m, f: say(m, 0.34 * f), notes=notes)
            sound = audio_io.Sound(path)
            res = export_session(session, audio_path, write_cue=write_cue, audio=sound, quality=quality)
            res["notes"] = notes
        try:
            if cancel and cancel():
                raise Cancelled("Cancelled")
            say("saved the audio", 0.38)
            vid = render_video(session.plan, session.library, session.paths, video_path, video_settings, shaders,
                               audio=sound, progress=lambda m, f: say(m, 0.38 + 0.62 * f), cancel=cancel,
                               extra=session.extra, rates=rates)
        finally:
            sound.close()
    res.update(video=vid["video"], videos=vid["videos"], warnings=vid.get("warnings", []))
    return res


PREVIEW_SCOPES = (("transition", "1 transition (2 songs)"), ("four", "4 songs"), ("mix", "Whole mix"))


def preview_songs(plan, scope: str, at: float) -> tuple[int, int] | None:
    """Which songs a short preview covers: the transition nearest `at` (seconds into the mix) and its two songs,
    or four songs around it (three transitions). None means the whole mix."""
    from .plan import timeline

    n = len(plan.tracks)
    if scope not in ("transition", "four") or n < 2:
        return None
    slots = timeline(plan)
    mids = [(slots[i + 1].start + slots[i + 1].overlap_in / 2) / audio_io.SR for i in range(n - 1)]
    i = min(range(n - 1), key=lambda k: abs(mids[k] - at))
    if scope == "transition" or n <= 2:
        return i, i + 1
    first = max(0, min(i - 1, n - 4))
    return first, min(n - 1, first + 3)


def preview_window(plan, scope: str, at: float, lead: float = 10.0, tail: float = 10.0) -> tuple[float, float] | None:
    """The stretch of the mix (start, end seconds) a short preview plays: from `lead` seconds before the first
    blend of the songs preview_songs() picks to `tail` seconds after the last one. None means the whole mix."""
    from .plan import timeline

    got = preview_songs(plan, scope, at)
    if got is None:
        return None
    first, last = got
    slots = timeline(plan)
    sr = audio_io.SR
    t0 = slots[first + 1].start / sr - lead
    t1 = (slots[last].start + slots[last].overlap_in) / sr + tail
    if last - first == 1 and slots[last].overlap_in == 0:      # a hard cut: hear a little more either side
        t0, t1 = t0 - 4.0, t1 + 4.0
    return max(0.0, t0), min(slots[-1].end / sr, t1)


def transition_preview_plan(plan, index: int, before: float = 14.0, after: float = 14.0):
    """A small copy of the plan with just songs `index` and `index + 1`, trimmed to a
    few seconds either side of the blend, so a transition can be auditioned quickly."""
    from .plan import MixPlan

    p = MixPlan.from_dict(plan.to_dict())
    if not 0 <= index < len(p.tracks) - 1:
        raise IndexError("There is no transition after the last song")
    a, b = p.tracks[index], p.tracks[index + 1]
    tr = p.transition_after(index)
    from .plan import overlap_seconds

    ov = overlap_seconds(p, tr)
    a.src_start = max(a.src_start, a.src_end - (ov + before) * max(a.rate, a.rate_out or a.rate))
    b.src_end = min(b.src_end, b.src_start + (ov + after) * max(b.rate, b.rate_in or b.rate))
    a.auto_bounds = b.auto_bounds = False
    a.effects = [e for e in a.effects if e.anchor == "end"]
    b.effects = [e for e in b.effects if e.anchor == "start"]
    p.tracks, p.transitions = [a, b], [tr]
    return p
