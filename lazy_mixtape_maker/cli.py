"""Command line front end: lmm mix | render | show | edit"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, audio_io, cue as cuemod, effects as fxmod, plan as planmod, project
from .engine import export_session, new_session
from .plan import MixSettings, recompute
from .session import Session, load_session, relink, save_session


QUALITY_HELP = "kbps (320, 256, 192…; v0 for an mp3) or bits (24, 16; 32 for a wav); alac makes an .m4a lossless (alac:16 in 16 bits)"


def _progress():
    last = [""]

    def cb(msg, frac):
        if sys.stderr is None:                              # (the packaged Windows app has no console)
            return
        line = f"\r[{int(frac * 100):3d}%] {msg}"[:100].ljust(100)
        if line != last[0]:
            sys.stderr.write(line)
            sys.stderr.flush()
            last[0] = line
    return cb


def _done():
    if sys.stderr is not None:
        sys.stderr.write("\r" + " " * 100 + "\r")


def _missing(s: Session) -> None:
    miss = s.missing()
    if miss:
        sys.exit("Cannot find: " + ", ".join(a.title for a in miss) + "\nUse --library <folder> to point at your copy of the songs.")


def _find_visual(shaders, name: str):
    match = [x for x in shaders.all() if name.lower() in (x.id.lower(), x.name.lower())]
    if not match:
        sys.exit("No visual called '%s'. Available: %s" % (name, ", ".join(x.name for x in shaders.all())))
    return match[0]


def _say_parts(size: float) -> None:
    """Before a video is rendered: say so if it's going to be more than one file."""
    from .video import parts_for
    n = parts_for(size) if size else 1
    if n > 1:
        print(f"This video will be about {size / 1e9:.1f} GB, so it'll be saved in about {n} parts of up to 4 GB, each beginning with a new song.")


def _videos(res: dict) -> str:
    files = res.get("videos") or [res["video"]]
    return files[0] if len(files) == 1 else f"in {len(files)} parts:\n  " + "\n  ".join(files) + "\n "


def _fmt(sec):
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def cmd_show(args):
    s = load_session(args.session, args.library or [])
    p = s.plan
    print(f"{s.name}  -  {p.master_bpm:.1f} BPM (median), mode={p.settings.mode}, tempo={p.settings.tempo_mode}, {len(p.tracks)} tracks")
    rows = cuemod.tracklist(p, s.library)
    for i, (t, r) in enumerate(zip(p.tracks, rows)):
        an = s.library[t.song_id]
        found = "" if t.song_id in s.paths else "  [FILE NOT FOUND]"
        pitch = f" pitch{t.pitch:+d}" if t.pitch else ""
        print(f"{i + 1:2d}. {_fmt(r['cue']):>6}  {an.artist + ' - ' if an.artist else ''}{an.title}"
              f"  [{an.camelot} {an.bpm:.0f}bpm -> plays {t.bpm:.1f}{pitch}{'' if t.matched else ' UNMATCHED'}]{found}")
        for e in t.effects:
            print(f"        fx {e.id} {e.type} @{e.anchor}{e.offset:+.1f}s for {e.duration:.1f}s{' (ai)' if e.auto else ''}")
        tr = p.transition_after(i)
        if tr:
            print(f"      -> {tr.type}, {tr.overlap_beats} beats"
                  f"{f' at {tr.tempo:.1f} BPM' if tr.tempo else ''}{'' if tr.matched else ' (tempos too far apart)'}{' (ai)' if tr.auto else ''}")


def cmd_mix(args):
    _check_format(args)
    from .playlist import expand_inputs
    files, from_playlist, missing = expand_inputs(args.inputs)
    for m in missing:
        print(f"Playlist entry not found, skipped: {m}", file=sys.stderr)
    if from_playlist:
        args.keep_order = True            # a playlist is mixed in its own order
    if len(files) < 2:
        sys.exit("Need at least two supported audio files (mp3, wav, flac, m4a).")
    settings = MixSettings(
        mode=args.mode, clip_seconds=args.clip_seconds, overlap_bars=args.overlap_bars,
        master_bpm=args.bpm, order="given" if args.keep_order else "auto", seed=args.seed,
        use_effects=not args.no_effects, key_match=not args.no_key_match, tempo_mode=args.tempo_mode,
        transition_style=args.transition_style, leveling=args.leveling, level_lufs=args.lufs,
    )
    cb = _progress()
    session, errors = new_session(files, settings, cb, name=args.name or Path(args.output).stem)
    for f, e in errors.items():
        print(f"\nSkipped {f}: {e}", file=sys.stderr)
    if args.session:
        save_session(session, args.session)
    res = export_session(session, args.output, cb, quality=args.quality)
    _done()
    print(f"Mix written: {res['audio']}  ({_fmt(res['seconds'])})")
    if "cue" in res:
        print(f"Cue sheet:   {res['cue']}")
    if args.session:
        print(f"Session:     {args.session}")


def _check_format(args):
    from . import formats
    try:
        formats.find(args.output, args.quality)
    except ValueError as e:
        sys.exit(str(e))


def cmd_render(args):
    _check_format(args)
    s = load_session(args.session, args.library or [])
    miss = s.missing()
    if miss:
        sys.exit("Cannot find: " + ", ".join(a.title for a in miss) + "\nUse --library <folder> to point at your copy of the songs.")
    cb = _progress()
    res = export_session(s, args.output, cb, quality=args.quality)
    _done()
    print(f"Mix written: {res['audio']}  ({_fmt(res['seconds'])})")
    for note in res.get("notes", []):
        print("Note:", note)


def cmd_tape(args):
    from . import formats, tape
    s = load_session(args.session, args.library or [])
    ext = None
    if args.format.lower() != "none":
        _missing(s)
        ext = "." + args.format.lower().lstrip(".")
        formats.find("x" + ext, args.quality)
    t = tape.split(s.plan, s.library, args.minutes, args.name or s.name)
    res = tape.save(t, s.library, s.paths, args.output, ext, args.quality, _progress())
    _done()
    for side in t.sides:
        print(f"Side {side.letter}: {side.time}, {len(side.songs)} songs" + ("  (longer than the side: faded out at the end)" if side.too_long else ""))
    print("Mixtape written:", res["folder"])
    for note in res["notes"]:
        print("Note:", note)


def cmd_video(args):
    from .video import estimate_video, render_video, restore_from_session, worth_checking
    from .visuals import ShaderLibrary

    s = load_session(args.session, args.library or [])
    _missing(s)
    shaders = ShaderLibrary()
    vs = restore_from_session(s, shaders)
    project.relink_clips(vs, folder=Path(args.session).resolve().parent)
    for path in args.add_shader or []:
        sh = shaders.add_from_file(path)
        print(f"Added visual: {sh.name}")
        if args.mode is None:
            vs.mode, vs.single_shader = "single", sh.id
    if args.mode:
        vs.mode = args.mode
    if args.visual:
        vs.single_shader, vs.mode = _find_visual(shaders, args.visual).id, "single"
    vs.width, vs.height, vs.fps = args.width, args.height, args.fps
    if args.seed is not None:
        vs.seed = args.seed
    if args.no_overlay:
        vs.show_overlay = False
    cb, rates = _progress(), None
    if worth_checking(cuemod.tracklist(s.plan, s.library)[-1]["end"], vs):
        size, rates = estimate_video(s.plan, s.library, s.paths, vs, shaders, progress=cb, extra=s.extra)
        _done()
        _say_parts(size)
    res = render_video(s.plan, s.library, s.paths, args.output, vs, shaders, progress=cb, extra=s.extra, rates=rates)
    _done()
    print(f"Video written: {_videos(res)}  ({_fmt(res['seconds'])}, visuals: {', '.join(res['visuals'])})")
    for w in res["warnings"]:
        print("Note:", w)


def cmd_disc(args):
    """Make a DVD or Blu-ray image of a saved session."""
    from .disc import author, menus
    if args.list_menus:
        for g, keys in menus.GROUPS.items():
            print(f"\n{g}")
            for k in keys:
                print(f"  {k:12} {menus.STYLES[k].name}: {menus.STYLES[k].about}")
        return
    if not args.session or not args.output:
        sys.exit("Say which session, and where to save the image with -o (or use --list-menus to see the menu styles).")
    from .video import restore_from_session
    from .visuals import ShaderLibrary
    s = load_session(args.session, args.library or [])
    _missing(s)
    shaders = ShaderLibrary()
    vs = restore_from_session(s, shaders)
    project.relink_clips(vs, folder=Path(args.session).resolve().parent)
    out = Path(args.output)
    out = out if out.suffix.lower() == ".iso" else out.with_name(out.name + ".iso")
    rows = cuemod.tracklist(s.plan, s.library)
    d = author.DiscSettings.from_dict({**(s.extra.get("disc") or {}), "kind": args.kind})
    if args.size:
        if args.size not in author.SIZES[args.kind]:
            sys.exit(f"A {author.KINDS[args.kind]} is one of these sizes: " + ", ".join(author.SIZES[args.kind]))
        d.size = args.size
    else:
        d.size = author.usual_size(args.kind, rows[-1]["end"] if rows else 0.0, len(rows))
    d.tv = args.tv.upper() if args.tv else d.tv if s.extra.get("disc") else author.usual_tv()
    d.picture = args.picture or d.picture
    c = d.menu
    for name, v in (("style", args.menu), ("title", args.title), ("letters", args.letters), ("accent", args.colour)):
        if v is not None:
            setattr(c, name, v)
    if args.background:
        c.style, c.picture = "own", str(Path(args.background).resolve())
    if args.visual:
        c.visual = _find_visual(shaders, args.visual).id
    if args.no_artists:
        c.artists = False
    if args.music == "none":
        c.music = "none"
    elif args.music and args.music.isdigit():
        c.music, c.music_song = "song", int(args.music)
    elif args.music:
        c.music, c.music_file = "file", str(Path(args.music).resolve())
    res = author.make_disc(d, s.plan, s.library, s.paths, out, out.stem, vs, shaders, progress=_progress(), extra=s.extra)
    _done()
    print(f"{author.KINDS[args.kind]} image written: {res['image']}  ({res['bytes'] / author.GB:.2f} GB, {_fmt(res['seconds'])}, {res['chapters']} chapters)")
    for w in res["warnings"]:
        print("Note:", w)


def cmd_studio(args):
    """Make a video for an audio file you already have (a mixtape made elsewhere)."""
    from . import studio
    from .visuals import ShaderLibrary
    shaders = ShaderLibrary()
    if args.project:
        p = studio.load_project(args.project, shaders, args.library or [])
        if not Path(p.audio).is_file():
            sys.exit("Cannot find the project's audio file. Use --library <folder> to point at it.")
    else:
        if not args.audio:
            sys.exit("Give an audio file or --project.")
        p = studio.new_project(args.audio)
    if args.cue:
        p.set_markers(studio.import_cue_file(args.cue))
        print(f"{len(p.markers)} song markers from {Path(args.cue).name}")
    for path in args.add_shader or []:
        sh = shaders.add_from_file(path)
        print(f"Added visual: {sh.name}")
        if args.mode is None and not args.visual:
            args.visual = sh.name
    vs = p.video
    if args.mode:
        vs.mode = args.mode
    if args.visual:
        vs.single_shader, vs.mode = _find_visual(shaders, args.visual).id, "single"
    if args.width: vs.width = args.width
    if args.height: vs.height = args.height
    if args.fps: vs.fps = args.fps
    if args.blend is not None: vs.blend = args.blend
    if args.seed is not None: vs.seed = args.seed
    if args.no_overlay: vs.show_overlay = False
    if args.save_project:
        studio.save_project(p, args.save_project, shaders)
        print(f"Project saved: {args.save_project}")
    if not args.output:
        return
    cb = _progress()
    size, rates = studio.estimate_studio(p, shaders, cb)
    _done()
    _say_parts(size)
    res = studio.render_studio(p, args.output, shaders, progress=cb, rates=rates or None)
    _done()
    print(f"Video written: {_videos(res)}  ({_fmt(res['seconds'])}, visuals: {', '.join(res['visuals'])})")
    for w in res["warnings"]:
        print("Note:", w)


def cmd_config(args):
    from . import prefs
    if args.overlay:
        prefs.set("show_overlay", args.overlay == "on")
    print("Cover art / artist / title on videos:", "on" if prefs.overlay_enabled() else "off")


def cmd_edit(args):
    s = load_session(args.session, args.library or [])
    p, lib = s.plan, s.library
    a = args
    if a.edit_cmd == "move":
        planmod.move_track(p, lib, a.src - 1, a.dst - 1)
    elif a.edit_cmd == "remove":
        planmod.remove_track(p, lib, a.track - 1)
    elif a.edit_cmd == "add":
        from .engine import analyze_library
        files = audio_io.list_audio_files([a.file])
        l2, paths, errs = analyze_library(files)
        if errs:
            sys.exit(str(errs))
        for sid, an in l2.items():
            lib[sid] = an
            s.paths[sid] = paths[sid]
            planmod.add_track(p, lib, sid, None if a.position is None else a.position - 1)
    elif a.edit_cmd == "transition":
        planmod.set_transition(p, lib, a.after - 1, a.type, a.beats)
    elif a.edit_cmd == "bounds":
        planmod.set_track_bounds(p, lib, a.track - 1, a.start, a.end)
    elif a.edit_cmd == "fx-add":
        params = dict(kv.split("=", 1) for kv in (a.param or []))
        params = {k: (float(v) if v.replace(".", "", 1).replace("-", "", 1).isdigit() else v) for k, v in params.items()}
        e = planmod.add_effect(p, a.track - 1, a.type, a.anchor, a.offset, a.duration, params)
        print(f"Added effect {e.id}")
    elif a.edit_cmd == "fx-update":
        ch = {}
        if a.offset is not None:
            ch["offset"] = a.offset
        if a.duration is not None:
            ch["duration"] = a.duration
        planmod.update_effect(p, a.track - 1, a.effect_id, **ch)
    elif a.edit_cmd == "fx-remove":
        planmod.remove_effect(p, a.track - 1, a.effect_id)
    elif a.edit_cmd == "replan":
        recompute(p, lib)
    save_session(s, a.session)
    print("Session updated.")


def cmd_stems(args):
    """Split songs into stems with the optional stem engine (kept in a per-song cache)."""
    import time

    from . import stems
    if args.python:
        try:
            stems.set_engine_python(args.python)
        except stems.StemsError as e:
            sys.exit(f"Error: {e}")
        print(f"Stem engine: {args.python}")
    if not args.files:
        py = stems.engine_python()
        print(f"Stem engine: {py}" if py else stems.INSTALL_HINT)
        print(f"Cache: {stems.cache_root()}  ({stems.cache_size() / 1e6:.0f} MB)")
        return
    for f in audio_io.list_audio_files(args.files):
        t0 = time.time()
        last = [-1]

        def prog(x):
            pct = int(x * 100)
            if pct != last[0]:
                last[0] = pct
                print(f"\r  {Path(f).name}: {pct}%", end="", flush=True)
        try:
            got = stems.split(f, progress=prog, force=args.force, shifts=2 if args.best else stems.SHIFTS)
        except (stems.StemsUnavailable, stems.StemsError) as e:
            sys.exit(f"\nError: {e}")
        took = time.time() - t0
        print(f"\r  {Path(f).name}: {', '.join(got)}" + (f"  ({took:.0f} s)" if took > 1 else "  (already split)"))
        if args.out:
            import shutil
            d = Path(args.out) / Path(f).stem
            d.mkdir(parents=True, exist_ok=True)
            for name, p in got.items():
                shutil.copyfile(p, d / f"{name}.flac")
            print(f"    copied to {d}")


def cmd_deep(args):
    """Deep analysis with All-In-One: split (if needed) and analyse songs, and show both analyses side by side."""
    from . import deep, stems
    from .engine import analyze_library
    files = audio_io.list_audio_files(args.files)
    lib, paths, errors = analyze_library(files)
    for e in errors:
        print("Couldn't read:", e)
    if not deep.available():
        sys.exit("Error: deep analysis needs the \"with stems\" download of the app.")
    for sid, an in lib.items():
        name = Path(paths[sid]).name
        try:
            if not stems.cached(sid):
                print(f"  {name}: splitting into stems…", flush=True)
                stems.split(paths[sid], sid)
            res = deep.run(paths[sid], sid, force=args.force)
        except (stems.StemsError, deep.DeepError) as e:
            sys.exit(f"Error: {name}: {e}")
        f = deep.to_fields(an, res)
        print(f"{name}\n  the app:    {deep.summary(an)}\n  All-In-One: {deep.summary(an, f['sections'], f['bpm'], f['grid_origin'])}")
        if args.json:
            print(json.dumps(res))


def build_parser():
    ap = argparse.ArgumentParser(prog="lmm", description="Lazy Mixtape Maker - offline auto-DJ")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    m = sub.add_parser("mix", help="analyse songs and generate a mix")
    m.add_argument("inputs", nargs="+", help="audio files, folders and/or playlists (.m3u .m3u8 .pls .xspf; a playlist is mixed in its own order)")
    m.add_argument("-o", "--output", required=True, help="output file: .wav, .flac, .aiff, .mp3, .m4a, .ogg or .opus")
    m.add_argument("--quality", help=QUALITY_HELP)
    m.add_argument("--session", help="also save an editable session file (.lmm)")
    m.add_argument("--name", help="mix title")
    m.add_argument("--mode", choices=["full", "clips"], default="full",
                   help="full = use whole songs (default); clips = short rave.dj-style highlights")
    m.add_argument("--clip-seconds", type=float, default=30.0)
    m.add_argument("--overlap-bars", type=int, default=32, help="longest blend in bars (whole outro/intro is used up to this)")
    m.add_argument("--bpm", type=float, help="force one fixed tempo for the whole mix")
    m.add_argument("--tempo-mode", choices=["drift", "locked"], default="drift",
                   help="drift = tempo glides from song to song (default); locked = one tempo throughout")
    m.add_argument("--keep-order", action="store_true", help="don't reorder songs")
    m.add_argument("--no-effects", action="store_true")
    m.add_argument("--no-key-match", action="store_true")
    m.add_argument("--transition-style", choices=["auto", "eq_swap", "crossfade", "cut", "stem_blend"], default="auto")
    m.add_argument("--leveling", choices=["off", "gentle", "medium", "strong"], default="medium",
                   help="even out the quiet and loud stretches inside songs (every song is at the same loudness anyway)")
    m.add_argument("--lufs", type=float, default=-14.0, help="how loud every song is (default -14)")
    m.add_argument("--seed", type=int, default=0)
    m.set_defaults(fn=cmd_mix)

    r = sub.add_parser("render", help="render a saved session to audio")
    r.add_argument("session")
    r.add_argument("-o", "--output", required=True, help="output file: .wav, .flac, .aiff, .mp3, .m4a, .ogg or .opus")
    r.add_argument("--quality", help=QUALITY_HELP)
    r.add_argument("--library", action="append", help="folder containing your copy of the songs (repeatable)")
    r.set_defaults(fn=cmd_render)

    tp = sub.add_parser("tape", help="split a saved session over the sides of real cassettes, with a J-card and labels to print")
    tp.add_argument("session")
    tp.add_argument("-o", "--output", required=True, help="folder to make the mixtape's folder in")
    tp.add_argument("--minutes", type=int, choices=[60, 90], default=90, help="length of the tape, both sides together (default 90)")
    tp.add_argument("--format", default="wav", help="wav (default), flac, aiff, mp3, m4a, ogg or opus; none: only the card and labels")
    tp.add_argument("--quality", help=QUALITY_HELP)
    tp.add_argument("--name", help="the name on the card (default: the session's)")
    tp.add_argument("--library", action="append")
    tp.set_defaults(fn=cmd_tape)

    v = sub.add_parser("video", help="render an mp4 with Shadertoy-style visuals for a saved session")
    v.add_argument("session")
    v.add_argument("-o", "--output", required=True, help="output .mp4")
    v.add_argument("--library", action="append")
    v.add_argument("--mode", choices=["auto", "random", "per_song", "single"],
                   help="auto = app chooses, random = new random visual each song, single = one visual throughout")
    v.add_argument("--visual", help="name of a visual (built-in or imported) to use for the whole video")
    v.add_argument("--add-shader", action="append", help="import a Shadertoy .glsl/.json file first (kept for later)")
    v.add_argument("--width", type=int, default=1280); v.add_argument("--height", type=int, default=720)
    v.add_argument("--fps", type=int, default=30); v.add_argument("--seed", type=int)
    v.add_argument("--no-overlay", action="store_true", help="leave out the cover / artist / title card")
    v.set_defaults(fn=cmd_video)

    d = sub.add_parser("disc", help="make a DVD or Blu-ray image (.iso) of a saved session, with a menu and a chapter for every song")
    d.add_argument("session", nargs="?")
    d.add_argument("-o", "--output", help="output .iso")
    d.add_argument("--kind", choices=["dvd", "bluray"], default="dvd")
    d.add_argument("--size", help="4.7 or 8.5 (GB) for a DVD, 25 or 50 for a Blu-ray (default: the smallest the mix looks good on)")
    d.add_argument("--tv", choices=["ntsc", "pal"], help="the TV system (default: your country's)")
    d.add_argument("--picture", choices=["1080i60", "1080p24", "720p60"], help="Blu-ray only")
    d.add_argument("--menu", metavar="STYLE", help="the menu's style: see --list-menus")
    d.add_argument("--list-menus", action="store_true", help="print the menu styles and stop")
    d.add_argument("--title", help="the title in the menu (default: the name of the image)")
    d.add_argument("--background", help="your own picture or video behind the menu")
    d.add_argument("--letters", help="the lettering on your own background, or on --menu covers / visuals")
    d.add_argument("--colour", "--color", metavar="#RRGGBB", help="the colour of the chosen song, for the same")
    d.add_argument("--visual", help="the visual behind --menu visuals")
    d.add_argument("--music", help="the menu's music: a song's number in the mix, a music file, or none (default: the app picks)")
    d.add_argument("--no-artists", action="store_true", help="only the titles in the list of songs")
    d.add_argument("--library", action="append")
    d.set_defaults(fn=cmd_disc)

    st = sub.add_parser("studio", help="make a video for an existing mixtape audio file (+ optional cue sheet)")
    st.add_argument("audio", nargs="?", help="mp3 / wav / flac / m4a")
    st.add_argument("-o", "--output", help="output .mp4")
    st.add_argument("--cue", help=".cue sheet or text track list: marks where the songs change")
    st.add_argument("--project", help="open a saved .lmv project instead of an audio file")
    st.add_argument("--save-project", help="save the project (.lmv) so it can be edited in the app")
    st.add_argument("--library", action="append", help="folder to look for the project's audio in")
    st.add_argument("--mode", choices=["auto", "random", "per_song", "single"])
    st.add_argument("--visual", help="one visual (by name) for the whole video")
    st.add_argument("--add-shader", action="append")
    st.add_argument("--blend", type=float, help="visual cross-fade length in seconds (default 6)")
    st.add_argument("--width", type=int); st.add_argument("--height", type=int)
    st.add_argument("--fps", type=int); st.add_argument("--seed", type=int)
    st.add_argument("--no-overlay", action="store_true", help="leave out the cover / artist / title card")
    st.set_defaults(fn=cmd_studio)

    cf = sub.add_parser("config", help="app-wide options")
    cf.add_argument("--overlay", choices=["on", "off"], help="cover art / artist / title on every video (default on)")
    cf.set_defaults(fn=cmd_config)

    sh = sub.add_parser("show", help="print a session's tracklist, transitions and effects")
    sh.add_argument("session")
    sh.add_argument("--library", action="append")
    sh.set_defaults(fn=cmd_show)

    e = sub.add_parser("edit", help="change a saved session")
    e.add_argument("session")
    e.add_argument("--library", action="append")
    es = e.add_subparsers(dest="edit_cmd", required=True)
    x = es.add_parser("move"); x.add_argument("src", type=int); x.add_argument("dst", type=int)
    x = es.add_parser("remove"); x.add_argument("track", type=int)
    x = es.add_parser("add"); x.add_argument("file"); x.add_argument("--position", type=int)
    x = es.add_parser("transition", help="timing/type of the blend after a track")
    x.add_argument("after", type=int); x.add_argument("--type", choices=list(planmod.TRANSITION_TYPES))
    x.add_argument("--beats", type=int, help="blend length in beats")
    x = es.add_parser("bounds", help="where a song starts/ends playing (source seconds)")
    x.add_argument("track", type=int); x.add_argument("--start", type=float); x.add_argument("--end", type=float)
    x = es.add_parser("fx-add")
    x.add_argument("track", type=int); x.add_argument("type", choices=list(fxmod.EFFECT_TYPES))
    x.add_argument("--anchor", choices=["start", "end"], default="end")
    x.add_argument("--offset", type=float); x.add_argument("--duration", type=float, default=2.0)
    x.add_argument("--param", action="append", help="key=value, e.g. feedback=0.6")
    x = es.add_parser("fx-update")
    x.add_argument("track", type=int); x.add_argument("effect_id")
    x.add_argument("--offset", type=float); x.add_argument("--duration", type=float)
    x = es.add_parser("fx-remove"); x.add_argument("track", type=int); x.add_argument("effect_id")
    es.add_parser("replan", help="let the AI redo everything you haven't edited by hand")
    e.set_defaults(fn=cmd_edit)
    sm = sub.add_parser("stems", help="(optional add-on) split songs into drums / bass / vocals / other")
    sm.add_argument("files", nargs="*", help="songs or folders; none = show whether the stem engine is set up")
    sm.add_argument("--python", help="the Python that has audio-separator installed (remembered)")
    sm.add_argument("--out", help="also copy the stems into this folder")
    sm.add_argument("--force", action="store_true", help="split again even if already done")
    sm.add_argument("--best", action="store_true", help="slightly cleaner stems, twice as slow")
    sm.set_defaults(fn=cmd_stems)
    dp = sub.add_parser("deep", help="(with stems) analyse songs with All-In-One and compare with the app's analysis")
    dp.add_argument("files", nargs="+", help="songs or folders")
    dp.add_argument("--force", action="store_true", help="analyse again even if already done")
    dp.add_argument("--json", action="store_true", help="also print the raw result")
    dp.set_defaults(fn=cmd_deep)
    return ap


def main(argv=None):
    for st in (sys.stdout, sys.stderr):                 # song names and tags can hold any character
        try:
            st.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except Exception as ex:                             # noqa: BLE001 - (what can be explained in a line is)
        if not isinstance(ex, (audio_io.AudioError, ValueError, KeyError, IndexError, OSError)) and type(ex).__name__ not in ("DiscError", "ShaderError"):
            raise
        _done()
        sys.exit(f"Error: {ex}")


if __name__ == "__main__":
    main()
