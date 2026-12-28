"""Project folders.

Every mix lives in a project folder that holds the files made for it (its song stems, and their deep analysis):

    My Mix/
        My Mix.lmm        the session
        stems/<song>/     each song's stems
        clips/            music videos downloaded from YouTube for its songs

A new mix that hasn't been saved yet gets a *working* folder in the app's data folder (projects/). When it's
saved, a project folder named after the mix is made where the user chose, the stems move into it, and the
working folder is deleted. "Save as" from a saved project copies the stems, so the original stays whole.

Stems split by earlier versions sat in one shared folder (data/stems); they're still found, and copied into a
project when it's saved."""
from __future__ import annotations

import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from .visuals import data_dir

STEMS = "stems"
CLIPS = "clips"
LOCK = threading.RLock()            # held while stems are moved, so a finishing split never lands mid-move
_current: Path | None = None


def working_root() -> Path:
    """Where the working folders of unsaved mixes live."""
    return data_dir() / "projects"


def legacy_stems() -> Path:
    """The shared stems folder of versions before 6.2."""
    return data_dir() / "stems"


def _slug(name: str) -> str:
    s = re.sub(r"[^\w\- ]+", "", name or "").strip()[:40].strip()
    return s or "mix"


def new_working(name: str = "Untitled mixtape") -> Path:
    """A fresh working folder for a mix that hasn't been saved yet (and makes it the current project)."""
    d = working_root() / f"{_slug(name)}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    (d / STEMS).mkdir(parents=True, exist_ok=True)
    set_current(d)
    return d


def current() -> Path | None:
    return _current


def set_current(folder) -> None:
    global _current
    with LOCK:
        _current = Path(folder) if folder else None


def is_working(folder) -> bool:
    """True for a working folder the app made (as opposed to a project the user saved)."""
    if folder is None:
        return False
    try:
        Path(folder).resolve().relative_to(working_root().resolve())
        return True
    except ValueError:
        return False


def stems_root(folder=None) -> Path:
    """The stems folder of a project (the current one by default; the old shared folder when there's none)."""
    f = Path(folder) if folder else _current
    return f / STEMS if f is not None else legacy_stems()


def folder_for(lmm: Path) -> tuple[Path, Path]:
    """Where saving to `lmm` really puts things: (session file, project folder).

    A file chosen inside a folder of the same name, or inside an existing project folder (one with stems/),
    stays put;
    otherwise a project folder named after it is made beside it: Music/My Mix.lmm -> Music/My Mix/My Mix.lmm"""
    lmm = Path(lmm)
    parent = lmm.parent
    if parent.name == lmm.stem or (parent / STEMS).is_dir():
        return lmm, parent
    folder = parent / lmm.stem
    return folder / lmm.name, folder


def _merge_move(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if target.exists():
            continue                     # already there (the destination's copy wins)
        shutil.move(str(item), str(target))


def _merge_copy(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if target.exists() or item.name.endswith(".part"):
            continue
        if item.is_dir():
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)


def clips_dir() -> Path:
    """The current project's folder for downloaded music videos (an unsaved mix's are in its working folder)."""
    d = (_current or new_working()) / CLIPS
    d.mkdir(parents=True, exist_ok=True)
    return d


def _take_clips(old: Path, new: Path, used) -> None:
    """Bring the downloaded videos along to `new`: all of an unsaved mix's, otherwise a copy of the ones in use."""
    src, moving = old / CLIPS, is_working(old)
    if not src.is_dir():
        return
    for f in src.iterdir():
        if not f.is_file() or f.name.startswith(".") or not (moving or f.name in used):
            continue
        target = new / CLIPS / f.name
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if moving:
            try:
                f.replace(target)
                continue
            except OSError:                    # another drive, or a preview is playing it (Windows): copied instead
                pass
        part = target.with_name(target.name + ".part")
        shutil.copy2(f, part)
        part.replace(target)


def find_clip(path: str, was=None, folder=None) -> str:
    """Where a video clip is now. One that isn't there any more (the project was moved, renamed or first saved since) is
    looked for by name in the current project's clips folder. was: the project that this one was just saved from; its
    clips are taken from here too."""
    folder = folder or _current
    try:
        if path and folder is not None and (not Path(path).is_file() or was and Path(path).parent == Path(was) / CLIPS):
            here = Path(folder) / CLIPS / re.split(r"[\\/]", path)[-1]
            if here.is_file():
                return str(here)
    except OSError:
        pass
    return path


def relink_clips(video, was=None, folder=None) -> None:
    """Point the songs' clips (VideoSettings) at where their files are now. folder: the project (the current one)."""
    find = lambda p: find_clip(p, was, folder)  # noqa: E731
    for uid, p in list(video.clips.items()):
        video.clips[uid] = find(p)
    for d in (video.assignments, video.auto_picks):
        for uid, s in list(d.items()):
            if str(s).startswith("@clip:"):
                d[uid] = "@clip:" + find(s[6:])


def move_to(new_folder, song_ids=None, clips=()) -> Path:
    """Make `new_folder` the current project, taking the stems along.

    From a working folder they're moved and the working folder is deleted; from a saved project they're copied
    (that project keeps its own). Stems in the old shared folder for `song_ids` are copied in too.
    clips: the video clips in use (their paths); downloaded ones come along the same way."""
    new_folder = Path(new_folder)
    with LOCK:
        old = _current
        (new_folder / STEMS).mkdir(parents=True, exist_ok=True)
        if old is not None and old.resolve() != new_folder.resolve() and (old / STEMS).is_dir():
            if is_working(old):
                _merge_move(old / STEMS, new_folder / STEMS)
            else:
                _merge_copy(old / STEMS, new_folder / STEMS)
        if old is not None and old.resolve() != new_folder.resolve():
            _take_clips(old, new_folder, {Path(c).name for c in clips if Path(c).parent.resolve() == (old / CLIPS).resolve()})
        if song_ids:
            adopt_legacy(song_ids, new_folder)
        if old is not None and old.resolve() != new_folder.resolve() and is_working(old):
            shutil.rmtree(old, ignore_errors=True)
        set_current(new_folder)
    return new_folder


def adopt_legacy(song_ids, folder) -> int:
    """Copy stems from the old shared folder into a project. Returns how many songs were copied."""
    from . import stems
    n = 0
    dst = Path(folder) / STEMS
    old = stems._scan(legacy_stems()) if legacy_stems().is_dir() else {}
    have = stems._scan(dst) if dst.is_dir() else {}
    for sid in song_ids:
        src = old.get(sid)
        if src is not None and sid not in have:
            target = stems._free_name(dst, stems._labels.get(sid) or src.name, sid)
            shutil.rmtree(target, ignore_errors=True)
            shutil.copytree(src, target, ignore=shutil.ignore_patterns("*.part"))
            n += 1
    if n:
        stems._forget_index()
    return n


def discard_working() -> None:
    """Forget the current mix's working folder (its mix was closed without saving)."""
    with LOCK:
        if _current is not None and is_working(_current):
            shutil.rmtree(_current, ignore_errors=True)
        set_current(None)


def clean_old_working(keep=None, days: float = 14.0) -> int:
    """Delete working folders left behind (by a crash, say) that haven't been touched for `days` days."""
    root = working_root()
    if not root.is_dir():
        return 0
    keep = Path(keep).resolve() if keep else None
    cutoff = time.time() - days * 86400
    n = 0
    for d in root.iterdir():
        if not d.is_dir() or (keep and d.resolve() == keep):
            continue
        try:
            newest = max([d.stat().st_mtime] + [f.stat().st_mtime for f in d.rglob("*")])
        except OSError:
            continue
        if newest < cutoff:
            shutil.rmtree(d, ignore_errors=True)
            n += 1
    return n


def size(folder=None) -> int:
    root = stems_root(folder)
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file()) if root.exists() else 0


# ------------------------------------------------------------------ everything in one place
SONGS, EXPORTS, MASHUPS = "songs", "exports", "mashups"
SIDECAR = ".lmmanalysis"            # a song's saved analysis, kept beside it (Song.mp3.lmmanalysis)


def saved_folder() -> Path | None:
    """The current project's folder once it's been saved (None while the mix is unsaved)."""
    cur = _current
    return cur if cur is not None and not is_working(cur) else None


def default_dir(kind: str) -> Path | None:
    """Where files of `kind` (exports, mashups...) go by default: that folder in the saved project, made if
    needed; None for an unsaved mix (the caller falls back to wherever the user last saved)."""
    f = saved_folder()
    if f is None:
        return None
    d = f / kind
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return d


def _same_file(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        from .audio_io import file_id
        return file_id(a) == file_id(b)
    except OSError:
        return False


def songs_to_copy(paths: dict, folder) -> list[tuple[str, Path]]:
    """(song id, file) for the songs that aren't in the project's songs folder yet."""
    dst = (Path(folder) / SONGS).resolve()
    out = []
    for sid, p in paths.items():
        p = Path(p)
        if not p.is_file():
            continue
        try:
            p.resolve().relative_to(dst)
            continue                      # already there
        except ValueError:
            out.append((sid, p))
    return out


class Cancelled(Exception):
    pass


def collect_songs(paths: dict, folder, progress=None, cancel=None) -> dict[str, str]:
    """Copy the songs (with their saved analysis) into the project's songs folder.

    Returns {song id: path of its copy} for every song now in the project (including ones already there).
    A song with the same name as a different file already there gets " (2)" etc. added.
    progress(fraction 0..1, file name); cancel() -> True stops it (raising Cancelled; copies made so far stay)."""
    dst = Path(folder) / SONGS
    todo = songs_to_copy(paths, folder)
    out = {sid: str(p) for sid, p in paths.items() if Path(p).is_file()}
    if not todo:
        return out
    dst.mkdir(parents=True, exist_ok=True)
    total = sum(p.stat().st_size for _, p in todo) or 1
    done = 0
    for sid, src in todo:
        if cancel and cancel():
            raise Cancelled()
        if progress:
            progress(done / total, src.name)
        target = dst / src.name
        n = 2
        while target.exists() and not _same_file(src, target):
            target = dst / f"{src.stem} ({n}){src.suffix}"
            n += 1
        if not target.exists():
            part = target.with_name(target.name + ".part")
            shutil.copy2(src, part)
            part.replace(target)
        side = src.with_name(src.name + SIDECAR)
        if side.is_file() and not target.with_name(target.name + SIDECAR).exists():
            try:
                shutil.copy2(side, target.with_name(target.name + SIDECAR))
            except OSError:
                pass
        out[sid] = str(target)
        done += src.stat().st_size
    if progress:
        progress(1.0, "")
    return out


# ------------------------------------------------------------------ the old shared cache
def legacy_size() -> int:
    """Bytes used by stems that versions before 6.2 kept in one shared folder (and unfinished splits)."""
    n = 0
    for root in (legacy_stems(), data_dir() / "stems-work"):
        if root.is_dir():
            n += sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
    return n


def clear_legacy() -> int:
    """Delete the old shared stems folder (and leftovers of unfinished splits). Returns the bytes freed.
    Projects keep their own copies; older sessions that relied on it will split those songs again if needed."""
    freed = legacy_size()
    with LOCK:
        shutil.rmtree(legacy_stems(), ignore_errors=True)
        work = data_dir() / "stems-work"
        if work.is_dir():
            for d in work.iterdir():          # (not a split that's running right now)
                if d.name.endswith(".part") and time.time() - d.stat().st_mtime > 3600:
                    shutil.rmtree(d, ignore_errors=True)
    return freed
