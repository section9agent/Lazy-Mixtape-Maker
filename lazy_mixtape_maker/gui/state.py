"""Application state shared by every part of the window: the session, the visuals
library, the selection, and undo / redo of plan edits."""
from __future__ import annotations

import copy

import json
import zlib
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .. import plan as planmod
from .. import songinfo
from ..plan import MixPlan, MixSettings
from ..session import Session, load_session, relink, save_session
from ..video import VideoSettings, attach_to_session, restore_from_session
from ..visuals import ShaderLibrary


class AppState(QObject):
    changed = Signal()          # the plan (or video settings) changed
    selection = Signal()        # selected track / effect changed
    library_changed = Signal()  # songs added / session loaded
    title_changed = Signal()
    stems_wanted = Signal(list) # song ids the user asked to split into stems

    def __init__(self, shaders: ShaderLibrary | None = None):
        super().__init__()
        self.session = Session()
        self.shaders = shaders or ShaderLibrary()
        self.video = VideoSettings()
        self.file: Path | None = None
        self._mapped: set[str] = set()        # songs given a beat map in this session (their grids join undo)
        from .. import project
        project.new_working()               # a working folder for the new mix's stems (see project.py)
        self.dirty = False
        self.sel = -1
        self.sel_fx: str | None = None
        self._preview_path: str | None = None   # rendered preview of the current plan
        self._preview_key: str | None = None    # what the mix sounded like when it was rendered (audio_key)
        self.audio_rev = 0                        # changes whenever the mix would sound different
        self._revs: dict[str, int] = {}           # audio_key -> its rev (undo brings back the old rev, and its previews)
        self._mix_files: dict[int, str] = {}      # rev -> whole-mix preview made with that sound
        self._undo: list[bytes] = []
        self._redo: list[bytes] = []
        self._gesture = False
        self._sounds_different = False            # (a drag changed the sound: looked into when it's let go)
        self.gen = 0                              # goes up on every change: for caches of things worked out from it
        self._song_keys: dict = {}                # song id -> (what its analysis was, its fingerprint)
        self.changed.connect(self._bump)
        self.library_changed.connect(self._bump)

    def _bump(self):
        self.gen += 1

    # ---------------------------------------------------------------- shortcuts
    @property
    def preview_path(self) -> str | None:
        return self._preview_path

    @preview_path.setter
    def preview_path(self, v: str | None) -> None:
        """Setting None says "the mix may sound different now". It's checked: when nothing that's heard changed
        (a rename, a marker, a video setting, an edit that was put back...) the previews made already are kept, so
        pressing Play doesn't render them all over again."""
        key = self.audio_key()
        if v is None:
            if key == self._preview_key:
                return
            # (every short preview made with another sound is out of date; ones made with this sound are good again)
            self.audio_rev = self._revs.setdefault(key, max(self._revs.values(), default=self.audio_rev) + 1)
            v = self._mix_files.get(self.audio_rev)
            if v and not Path(v).exists():
                v = None
        else:
            if key not in self._revs:                  # (a sound changed without saying so: a rev of its own)
                self._revs[key] = max(self._revs.values(), default=self.audio_rev - 1) + 1
            self.audio_rev = self._revs[key]
            self._mix_files[self.audio_rev] = v
        self._preview_key = key
        self._preview_path = v

    def audio_key(self) -> str:
        """A fingerprint of everything the mix's sound depends on: the plan, each song's analysis and file, and
        which songs have stems. Two equal keys sound the same."""
        import hashlib

        from .. import stems
        songs = {}
        ids = sorted({t.song_id for t in self.plan.tracks})
        split = stems.listed(ids)
        for sid in ids:
            an = self.lib.get(sid)
            # (a song's analysis is long - every beat - so its fingerprint is kept while the analysis stays put)
            token = None if an is None else (id(an), an.beat_period, an.grid_origin, an.bpm, an.audio_start,
                                              an.audio_end, len(an.sections), repr(an.beatmap)[:200])
            got = self._song_keys.get(sid)
            if got is None or got[0] != token:
                a = an.to_dict() if an is not None else None
                if a:
                    for k in ("artist", "title"):
                        a.pop(k, None)
                got = (token, hashlib.sha1(json.dumps(a, sort_keys=True, default=str).encode()).hexdigest())
                self._song_keys[sid] = got
            songs[sid] = [got[1], str(self.paths.get(sid, "")), split[sid]]
        blob = json.dumps({"plan": self.plan.to_dict(), "songs": songs}, sort_keys=True, default=str)
        return hashlib.sha1(blob.encode()).hexdigest()

    @property
    def plan(self) -> MixPlan:
        return self.session.plan

    @property
    def lib(self):
        return self.session.library

    @property
    def paths(self):
        return self.session.paths

    def title(self) -> str:
        name = self.file.name if self.file else self.session.name
        return f"{name}{' *' if self.dirty else ''}"

    # ---------------------------------------------------------------- selection
    def select(self, index: int, fx: str | None = None):
        index = index if 0 <= index < len(self.plan.tracks) else -1
        if index != self.sel or fx != self.sel_fx:
            self.sel, self.sel_fx = index, fx
            self.selection.emit()

    def slots(self):
        """The mix's timeline (every song's place), worked out once per change."""
        got = getattr(self, "_slots", None)
        if got is None or got[0] != self.gen or got[1] is not self.plan:
            got = self._slots = (self.gen, self.plan, planmod.timeline(self.plan) if self.plan.tracks else [])
        return got[2]

    def slot_seconds(self, i: int) -> float:
        slots = self.slots()
        return slots[i].length / 44100.0 if 0 <= i < len(slots) else 0.0

    def selected_track(self):
        return self.plan.tracks[self.sel] if 0 <= self.sel < len(self.plan.tracks) else None

    # --------------------------------------------------------------- undo / redo
    def _snap(self) -> bytes:
        """Everything undo can bring back. (Packed: a big mix is ~200 KB each time, and sixty are kept.)"""
        now = {"plan": self.plan.to_dict(), "video": self.video.to_dict(),
               "info": {"songs": {i: [a.artist, a.title] for i, a in self.lib.items()},
                        "covers": songinfo.snapshot(self.session.extra)},
               "deep": sorted(self.session.extra.get("deep_orig", {})),
               "grids": {i: [a.bpm, a.beat_period, a.grid_origin, a.beatmap]
                         for i, a in self.lib.items() if a.beatmap or i in self._mapped}}
        return zlib.compress(json.dumps(now).encode(), 1)

    def _restore(self, snap: bytes):
        d = json.loads(zlib.decompress(snap))
        self.session.plan = MixPlan.from_dict(d["plan"])
        self.video = VideoSettings.from_dict(d["video"])
        from .. import project
        project.relink_clips(self.video)               # (it may have been saved since: its clips moved along)
        info = d.get("info")
        if info:
            for i, (artist, title) in info["songs"].items():
                if i in self.lib:
                    self.lib[i].artist, self.lib[i].title = artist, title
            songinfo.restore(self.session.extra, info["covers"])
        for i, (bpm, period, origin, bm) in d.get("grids", {}).items():   # beat maps made or undone
            if i in self.lib:
                a = self.lib[i]
                a.bpm, a.beat_period, a.grid_origin, a.beatmap = bpm, period, origin, bm
                from ..analysis import save_analysis
                try:
                    save_analysis(a)
                except OSError:
                    pass
        want = set(d.get("deep", []))                  # which songs use the deep analysis
        have = set(self.session.extra.get("deep_orig", {}))
        if want != have:
            from .. import deep
            for sid in (want ^ have) & set(self.lib):
                try:
                    deep.use(self.lib, self.session.extra, sid, sid in want)
                except Exception:  # noqa: BLE001 - its result went missing: keep the app's analysis
                    pass

    def _push(self, snap: bytes):
        self._undo.append(snap)
        del self._undo[:-60]
        self._redo.clear()

    def begin_gesture(self):
        """A drag: one undo step however many edits happen during it."""
        self._push(self._snap())
        self._gesture = True

    def end_gesture(self):
        self._gesture = False
        if self._undo and self._undo[-1] == self._snap():   # a click, not a drag
            self._undo.pop()
        if self._sounds_different:
            self._sounds_different = False
            self.preview_path = None

    def edit(self, fn, *, audio: bool = True, merge: bool = False):
        """Run fn(plan, library) as one undoable edit. merge: it belongs to the edit before it (a key held down)."""
        snap = self._snap()
        try:
            fn(self.plan, self.lib)
        except Exception:
            self._restore(snap)
            self.changed.emit()
            raise
        if not self._gesture and not merge:
            self._push(snap)
        self._mark(audio)

    def set_beatmap(self, sid: str, period: float | None, origin: float = 0.0, check=None):
        """Give a song the beat grid from the beat mapper (period None: back to its automatic grid), as one undoable
        step; it's kept with the song's analysis, so every mix uses it."""
        from .. import beatmap
        from .. import plan as planmod
        from ..analysis import save_analysis
        self._mapped.add(sid)                    # (before the edit, so undo knows the grid it had)
        an = self.lib[sid]

        def fn(plan, lib):
            if period is None:
                beatmap.reset(an)
            else:
                beatmap.apply(an, period, origin, check)
            planmod.recompute(plan, lib)
        self.edit(fn)
        try:
            save_analysis(an)
        except OSError:
            pass
        self.preview_path = None
        self.library_changed.emit()

    def edit_info(self, sid: str, artist: str | None = None, title: str | None = None, cover="keep"):
        """Change a song's artist / title / cover as one undoable step. cover: "keep", "file" (the audio file's
        own), "none", or a picture file."""
        if sid not in self.lib:
            return
        snap = self._snap()
        an = self.lib[sid]
        if artist is not None:
            an.artist = artist.strip()
        if title is not None:
            an.title = title.strip() or an.title
        if cover != "keep":
            songinfo.set_cover(self.session.extra, sid, None if cover == "file" else "" if cover == "none" else cover)
        if self._snap() == snap:
            return
        self._push(snap)
        self._mark(audio=False)

    def edit_video(self, fn):
        snap = self._snap()
        fn(self.video)
        self._push(snap)
        self._mark(audio=False)

    def _mark(self, audio: bool = True):
        self.dirty = True
        if audio and self._gesture:
            self._sounds_different = True          # (once, at the end of the drag)
        elif audio:
            self.preview_path = None
        self.changed.emit()
        self.title_changed.emit()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        if self._undo:
            self._redo.append(self._snap())
            self._restore(self._undo.pop())
            self.sel = min(self.sel, len(self.plan.tracks) - 1)
            self._mark()

    def redo(self):
        if self._redo:
            self._undo.append(self._snap())
            self._restore(self._redo.pop())
            self._mark()

    # ------------------------------------------------------------------ songs
    def add_songs(self, lib: dict, paths: dict, settings: MixSettings | None = None):
        """Songs that finished analysing. The first batch is mixed by the AI; later
        ones are appended to the end of the mix."""
        new_ids = [i for i in lib if i not in {t.song_id for t in self.plan.tracks}]
        self.session.library.update(lib)
        self.session.paths.update(paths)
        if not new_ids:
            self.library_changed.emit()
            return

        def fn(plan, library):
            if not plan.tracks:
                self.session.plan = planmod.plan_mix(library, new_ids, settings or plan.settings)
            else:
                for sid in new_ids:
                    planmod.add_track(plan, library, sid)

        self.edit(fn)
        self.library_changed.emit()

    def apply_settings(self, settings: MixSettings, rebuild: bool = False):
        """Change the project's mix settings. Without `rebuild` the mix is kept (order and hand edits stay) and only what
        is worked out from the settings (tempos, blends, key matching, AI effects) is refreshed."""
        if rebuild:
            self.generate(settings)
            return

        def fn(plan, library):
            plan.settings = settings
            planmod.recompute(plan, library)
        self.edit(fn)

    def generate(self, settings: MixSettings, ids: list[str] | None = None):
        """Rebuild the whole mix from the songs currently in it - or from `ids` (hand edits are discarded)."""
        ids = ids or [t.song_id for t in self.plan.tracks] or list(self.lib)
        novox = {t.song_id for t in self.plan.tracks if t.no_vocals}   # a choice about the song: it stays

        def fn(plan, library):
            locked = {t.uid for t in plan.tracks if t.locked}
            self.session.plan = planmod.plan_mix(library, ids, settings, keep=plan)
            for t in self.session.plan.tracks:
                t.no_vocals = t.no_vocals if t.uid in locked else t.song_id in novox
            from ..video import carry_choices
            carry_choices(self.video, plan, self.session.plan)   # (your visuals stay; the app's are picked again)

        self.edit(fn)
        self.sel, self.sel_fx = -1, None
        self.selection.emit()

    def all_song_ids(self) -> list[str]:
        """Every song added to this project that can still be found - including ones taken out of the mix."""
        from pathlib import Path
        return [sid for sid in self.lib if sid in self.paths and Path(self.paths[sid]).exists()]

    def new_mix(self) -> int:
        """A whole new mix from every song: a different order, different transitions and effects. Returns the seed."""
        import random
        settings = copy.deepcopy(self.plan.settings)
        if settings.order == "given":
            settings.order = "auto"
        seed = random.randint(1, 2 ** 31 - 1)
        settings.seed = settings.shuffle = seed
        self.generate(settings, self.all_song_ids())
        return seed

    # ---------------------------------------------------------------- sessions
    def new(self):
        from .. import project
        project.discard_working()           # (the mix being closed was saved or discarded already)
        project.new_working()
        self.session = Session()
        self.video = VideoSettings()
        self.file, self.dirty, self.sel, self.sel_fx = None, False, -1, None
        self._undo.clear(); self._redo.clear()
        self.preview_path = None
        self.library_changed.emit(); self.changed.emit(); self.title_changed.emit()

    def open(self, path, search_dirs=()):
        from .. import project
        s = load_session(path, search_dirs)
        project.discard_working()
        lmm, folder = project.folder_for(Path(path))
        if folder == Path(path).parent:
            project.set_current(folder)     # a project folder: its stems are beside it
        else:
            project.new_working(s.name)     # a session saved by an older version: it becomes a project folder
        self.session = s
        self.video = restore_from_session(s, self.shaders)
        project.relink_clips(self.video)
        self.file, self.dirty, self.sel, self.sel_fx = Path(path), False, -1, None
        self._undo.clear(); self._redo.clear()
        self.preview_path = None
        self.library_changed.emit(); self.changed.emit(); self.title_changed.emit()

    def save(self, path=None, songs: dict | None = None) -> Path:
        """Save the mix into its project folder (made beside `path` if needed - see project.folder_for), with
        its stems and (when the preference is on) copies of its songs in songs/. Returns the session file.

        songs: {song id: path} of copies already made (the window copies them first, with a progress bar)."""
        from .. import prefs, project
        path, folder = project.folder_for(Path(path or self.file))
        folder.mkdir(parents=True, exist_ok=True)
        if songs is None and prefs.copy_songs():
            songs = project.collect_songs(self.session.paths, folder)
        if songs:
            for sid, p in songs.items():           # the session now points at the project's own copies
                self.session.paths[sid] = p
                if sid in self.session.library:
                    self.session.library[sid].path = p
            self.preview_path = None
        songinfo.prune(self.session.extra)
        self.session.name = path.stem
        was = project.current()
        project.move_to(folder, song_ids=list(self.session.library), clips=list(self.video.clips.values()))   # its stems come along
        project.relink_clips(self.video, was)
        attach_to_session(self.session, self.video, self.shaders, self.plan)
        save_session(self.session, path)                                 # (written last: a whole project or none)
        self.file, self.dirty = path, False
        self.title_changed.emit()
        return path

    def has_unsaved_stems(self) -> bool:
        """True when this mix hasn't been saved but has stems split for it (worth asking before throwing away)."""
        from .. import project
        cur = project.current()
        if cur is None or not project.is_working(cur):
            return False
        root = project.stems_root(cur)
        return root.is_dir() and any((d / "stems.json").exists() for d in root.iterdir())

    def relink(self, folder) -> list[str]:
        missing = relink(self.session, None, [folder])
        self.preview_path = None
        self.library_changed.emit()
        self.changed.emit()
        return missing
