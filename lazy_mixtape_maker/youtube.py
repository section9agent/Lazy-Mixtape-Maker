"""Music videos from YouTube as songs' visuals ("Find a video on YouTube" on the Visual tab).

yt-dlp does the talking to YouTube, as a separate program, the same way as in the Playlist Helper (its main/ytdlp.js).
It and Deno (a small JavaScript engine that yt-dlp needs for YouTube) are not part of the app: YouTube changes often, and
an old yt-dlp stops working. They're fetched from their own GitHub releases, checked against the checksums published there,
and kept in the app's data folder (tools/). When something fails, a newer yt-dlp is looked for and it's tried once more."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import audio_io
from .visuals import data_dir

WIN = sys.platform == "win32"
EXE = ".exe" if WIN else ""
AGENT = "LazyMixtapeMaker"
YTDLP = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
DENO = "https://github.com/denoland/deno/releases/latest/download/"
THUMB_HOSTS = ("ytimg.com", "ggpht.com")
FORMAT = ("bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b")
_ID = re.compile(r"[\w-]{11}")


class YouTubeError(RuntimeError):
    pass


class Cancelled(Exception):
    pass


@dataclass
class Video:
    id: str
    title: str
    channel: str = ""
    duration: int = 0
    views: int = 0
    thumb: str = ""

    @property
    def url(self) -> str:
        return "https://www.youtube.com/watch?v=" + self.id


# ------------------------------------------------------------------ the programs
def tools_dir() -> Path:
    return data_dir() / "tools"


def _arm() -> bool:
    return platform.machine().lower() in ("arm64", "aarch64")


def ytdlp_asset() -> str:
    if WIN:
        return "yt-dlp.exe"
    if sys.platform == "darwin":
        return "yt-dlp_macos"
    return "yt-dlp_linux_aarch64" if _arm() else "yt-dlp_linux"


def deno_asset() -> str:
    cpu = "aarch64" if _arm() and not WIN else "x86_64"
    return f"deno-{cpu}-" + ("pc-windows-msvc" if WIN else "apple-darwin" if sys.platform == "darwin" else "unknown-linux-gnu") + ".zip"


def ytdlp() -> Path:
    return tools_dir() / ("yt-dlp" + EXE)


def deno() -> Path:
    return tools_dir() / ("deno" + EXE)


def ready() -> bool:
    return ytdlp().is_file() and deno().is_file()


def _open(url: str, timeout: float = 30.0):
    if urlparse(url).scheme != "https":
        raise YouTubeError(f"Refusing to use {url}")
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=timeout)


def _text(url: str) -> str:
    with _open(url) as r:
        return r.read(1 << 20).decode("utf-8", "replace")


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def _published_ytdlp_sha() -> str:
    want = ytdlp_asset()
    for line in _text(YTDLP + "SHA2-256SUMS").splitlines():
        p = line.split()
        if len(p) == 2 and p[1].lstrip("*") == want:
            return p[0].lower()
    raise YouTubeError("yt-dlp's checksum wasn't found, so it wasn't downloaded")


def _fetch(url: str, sha: str, dest: Path, progress=None, cancel=None) -> Path:
    """Download to a file beside dest, and hand it over only if it's what was published."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.{uuid.uuid4().hex[:8]}.part")
    try:
        with _open(url) as r, open(part, "wb") as f:
            total, done = int(r.headers.get("Content-Length") or 0), 0
            while b := r.read(1 << 18):
                if cancel and cancel():
                    raise Cancelled()
                f.write(b)
                done += len(b)
                if progress and total:
                    progress(done / total)
        if _sha(part) != sha:
            raise YouTubeError(f"The download of {dest.name} was damaged on the way. Please try again.")
        return part
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def _put(part: Path, dest: Path) -> None:
    part.chmod(0o755)
    for _ in range(20):                               # (virus scanners hold on to new programs for a moment)
        try:
            os.replace(part, dest)
            return
        except OSError:
            time.sleep(0.25)
    part.unlink(missing_ok=True)
    raise YouTubeError(f"Couldn't put {dest.name} in {dest.parent}. A virus scanner may be holding it back.")


def get_tools(progress=None, cancel=None) -> None:
    """Fetch what's missing. progress(text, 0..1)"""
    say = progress or (lambda *_: None)
    try:
        if not ytdlp().is_file():
            _put(_fetch(YTDLP + ytdlp_asset(), _published_ytdlp_sha(), ytdlp(), lambda f: say("Getting yt-dlp…", f * .3), cancel), ytdlp())
        if not deno().is_file():
            m = re.search(r"\b[0-9a-fA-F]{64}\b", _text(DENO + deno_asset() + ".sha256sum"))
            if not m:
                raise YouTubeError("Deno's checksum wasn't found, so it wasn't downloaded")
            z = _fetch(DENO + deno_asset(), m[0].lower(), deno(), lambda f: say("Getting Deno…", .3 + f * .65), cancel)
            say("Unpacking…", .97)
            try:
                out = deno().with_name(deno().name + ".new")
                with zipfile.ZipFile(z) as zz, zz.open("deno" + EXE) as src, open(out, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                _put(out, deno())
            finally:
                z.unlink(missing_ok=True)
        say("Ready", 1.0)
    except (OSError, zipfile.BadZipFile, KeyError) as e:
        raise YouTubeError(f"Couldn't get the YouTube tools from GitHub: {e}") from None


def update_ytdlp(cancel=None) -> bool:
    """Replace yt-dlp by the newest one. False when it already is (or that can't be found out)."""
    try:
        sha = _published_ytdlp_sha()
        if ytdlp().is_file() and _sha(ytdlp()) == sha:
            return False
        _put(_fetch(YTDLP + ytdlp_asset(), sha, ytdlp(), cancel=cancel), ytdlp())
        return True
    except (OSError, YouTubeError):
        return False


# ------------------------------------------------------------------ running it
def outside_env(*first_on_path) -> dict:
    """The environment for a program that isn't part of the app: without the packaged app's own library folders."""
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    if getattr(sys, "frozen", False):
        for k in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
            was = env.pop(k + "_ORIG", None)
            if was:
                env[k] = was
            else:
                env.pop(k, None)
        for k in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
            env.pop(k, None)
    env["PATH"] = os.pathsep.join([*map(str, first_on_path), env.get("PATH", "")])
    return env


def _stop(p: subprocess.Popen) -> None:
    """yt-dlp's program is a starter with the real one as its child: both have to go."""
    try:
        if WIN:
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15, **audio_io._no_window())
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        p.kill()
    except OSError:
        pass


def _run(args: list[str], on_line=None, cancel=None) -> str:
    if not ready():
        raise YouTubeError("The YouTube tools aren't there yet.")
    cmd = [str(ytdlp()), "--ignore-config", "--no-warnings", "--encoding", "utf-8", "--js-runtimes", f"deno:{deno()}",
           "--socket-timeout", "20", *args]
    kw = audio_io._no_window() if WIN else {"start_new_session": True}
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=outside_env(tools_dir()), cwd=str(tools_dir()), **kw)
    except OSError as e:
        raise YouTubeError(f"yt-dlp couldn't be started: {e}") from None
    out, err = [], []

    def read(stream, into, tell):
        for raw in iter(stream.readline, b""):
            s = raw.decode("utf-8", "replace")
            into.append(s)
            if tell:
                tell(s.strip())
    threads = [threading.Thread(target=read, args=(p.stdout, out, on_line), daemon=True),
               threading.Thread(target=read, args=(p.stderr, err, None), daemon=True)]
    for t in threads:
        t.start()
    while p.poll() is None:
        if cancel and cancel():
            _stop(p)
            p.wait(20)
            raise Cancelled()
        time.sleep(0.05)
    for t in threads:
        t.join(10)
    if p.returncode:
        raise YouTubeError(plain("".join(err)) or f"yt-dlp stopped (code {p.returncode})")
    return "".join(out)


def plain(text: str) -> str:
    """yt-dlp's errors are long: the part that a person can use."""
    lines = [s for s in text.splitlines() if "ERROR" in s]
    m = re.sub(r"^.*?ERROR:\s*", "", lines[-1]) if lines else ""
    if re.search(r"proxy|unable to connect|getaddrinfo|name resolution|timed out|network is unreachable|failed to resolve", m, re.I):
        return "YouTube couldn't be reached. Check your internet connection."
    if re.search(r"not a bot", m, re.I):
        return "YouTube wants proof that you're not a robot, and won't answer the app right now. Try again later."
    if re.search(r"confirm your age|age.restricted", m, re.I):
        return "That video is age-restricted, so it can't be downloaded without an account."
    m = re.sub(r"\s*;?\s*please report this issue.*$", "", m, flags=re.I | re.S)
    m = re.sub(r"\s*\(caused by.*$", "", m, flags=re.S)
    m = re.sub(r"^\[[\w:]+\]\s*([\w-]{11}:\s*)?", "", m).strip()
    return m[:220]


def _with_newer(fn, cancel=None):
    """Run fn; if it fails and there's a newer yt-dlp, once more with that."""
    try:
        return fn()
    except YouTubeError as e:
        if "couldn't be reached" in str(e) or not update_ytdlp(cancel):
            raise
        return fn()


# ------------------------------------------------------------------ searching
def words(title: str, artist: str) -> str:
    """What's searched for: artist, song, "music video"."""
    from .songlookup import query
    t, a = query(title, artist)
    return " ".join(x for x in (a, t, "music video") if x)


def video_id(text: str) -> str:
    """The video of a pasted YouTube link ("" when it isn't one)."""
    try:
        u = urlparse(text.strip())
        host = (u.hostname or "").lower()
    except ValueError:
        return ""
    if u.scheme not in ("http", "https"):
        return ""
    got = ""
    if host == "youtu.be":
        got = u.path.strip("/").split("/")[0]
    elif host == "youtube.com" or host.endswith(".youtube.com"):
        parts = u.path.strip("/").split("/")
        got = parts[1] if len(parts) > 1 and parts[0] in ("shorts", "embed", "live") else (parse_qs(u.query).get("v") or [""])[0]
    return got if _ID.fullmatch(got) else ""


def videos(doc: dict) -> list[Video]:
    """The videos in a yt-dlp -J answer (no channels, playlists or broadcasts that are still going)."""
    out, seen = [], set()
    for e in doc["entries"] if isinstance(doc.get("entries"), list) else [doc]:
        if not isinstance(e, dict) or not _ID.fullmatch(str(e.get("id") or "")) or e["id"] in seen or not e.get("title"):
            continue
        if e.get("live_status") in ("is_live", "is_upcoming") or "/channel/" in str(e.get("url") or ""):
            continue
        seen.add(e["id"])
        out.append(Video(e["id"], str(e["title"]), str(e.get("channel") or e.get("uploader") or ""), int(e.get("duration") or 0),
                         int(e.get("view_count") or 0), f"https://i.ytimg.com/vi/{e['id']}/mqdefault.jpg"))
    return out


def search(text: str, limit: int = 12, cancel=None) -> list[Video]:
    """The videos YouTube finds for these words, or the one that a pasted link is for."""
    text = " ".join(text.split())
    if not text:
        return []
    vid = video_id(text)
    if not vid and re.match(r"https?://", text, re.I):
        raise YouTubeError("That link isn't a YouTube video. Paste one like https://www.youtube.com/watch?v=…, or type what to look for.")
    what = ["--no-playlist", "-J", Video(vid, "").url] if vid else ["--flat-playlist", "-J", f"ytsearch{limit}:{text}"]

    def ask():
        try:
            doc = json.loads(_run(what, cancel=cancel))
        except ValueError:
            raise YouTubeError("YouTube's answer couldn't be read.") from None
        return videos(doc if isinstance(doc, dict) else {})
    return _with_newer(ask, cancel)


def get_thumb(url: str) -> bytes:
    host = (urlparse(url).hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in THUMB_HOSTS):
        raise YouTubeError("not a YouTube picture")
    with _open(url, 15) as r:
        return r.read(4 << 20)


# ------------------------------------------------------------------ downloading
def file_name(v: Video) -> str:
    """A name that every system takes. It ends in "[video id].mp4", like the Playlist Helper's."""
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", v.title)
    s = re.sub(r"\s+", " ", s).strip(" .")
    while len(s.encode("utf-8")) > 150:
        s = s[:-1]
    return f"{s.strip(' .') or 'YouTube video'} [{v.id}].mp4"


def already(folder: Path, vid: str) -> Path | None:
    try:
        return next((f for f in Path(folder).iterdir() if f.name.endswith(f"[{vid}].mp4") and f.stat().st_size > 0), None)
    except OSError:
        return None


def download(v: Video, folder, progress=None, cancel=None) -> Path:
    """Get a video (up to 1080p, with its sound: that's what it's lined up with the song by) into `folder`.
    progress(text, 0..1). A video that's there already isn't downloaded again."""
    folder = Path(folder)
    have = already(folder, v.id)
    if have:
        return have
    say = progress or (lambda *_: None)
    work = folder / f".{v.id}.{uuid.uuid4().hex[:6]}.part"
    st = {"n": 0, "last": 0.0}

    def line(s):
        m = re.match(r"\[progress\]\s*([\d.]+)%", s)
        if m:
            f = min(1.0, float(m[1]) / 100)
            if f < st["last"] - .5:                   # (the picture first, then the sound)
                st["n"] += 1
            st["last"] = f
            say("Downloading the video…" if st["n"] == 0 else "Downloading its sound…", f * .85 if st["n"] == 0 else .85 + f * .1)
        elif s.startswith("[merge]"):
            say("Putting picture and sound together…", .96)

    def get():
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, exist_ok=True)
        _run(["--no-playlist", "--newline", "--progress", "--quiet", "-f", FORMAT, "--merge-output-format", "mp4", "--remux-video", "mp4",
              "--ffmpeg-location", audio_io.ffmpeg(), "-P", str(work), "-o", "video.%(ext)s",
              "--progress-template", "download:[progress] %(progress._percent_str)s",
              "--progress-template", "postprocess:[merge]", v.url], line, cancel)
        got = work / "video.mp4"
        if not got.is_file() or not got.stat().st_size:
            raise YouTubeError("YouTube sent no video.")
        return got
    try:
        got = _with_newer(get, cancel)
        dest = folder / file_name(v)
        os.replace(got, dest)
        say("Done", 1.0)
        return dest
    except OSError as e:
        raise YouTubeError(f"Couldn't save the video in {folder}: {e}") from None
    finally:
        shutil.rmtree(work, ignore_errors=True)
