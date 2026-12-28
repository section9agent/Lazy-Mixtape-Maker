"""Finding music videos on YouTube (YouTube itself, yt-dlp and Deno are stood in for)."""
import hashlib
import io
import json
import os
import stat
import sys
import textwrap
import time
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")

from lazy_mixtape_maker import project, youtube as yt  # noqa: E402

FOUND = {"entries": [
    {"id": "aaaaaaaaaaa", "title": "Neon - Drive (Official Music Video)", "channel": "NeonVEVO", "duration": 201.0, "view_count": 1234567},
    {"id": "bbbbbbbbbbb", "title": "Neon live now", "live_status": "is_live"},
    {"id": "UCxxxxxxxxxxxxxxxxxxxxxx", "title": "Neon", "url": "https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx"},
    None,
    {"id": "aaaaaaaaaaa", "title": "the same again"},
    {"id": "ccccccccccc", "title": "Drive: a / cover?", "uploader": "Someone", "duration": None}]}


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    return tmp_path


@pytest.fixture()
def tools(data):
    """A yt-dlp of our own: it answers searches, and "downloads" what the test says."""
    if sys.platform == "win32":
        pytest.skip("the stand-in is a script")
    yt.tools_dir().mkdir(parents=True)
    f = yt.ytdlp()
    f.write_text(f"#!{sys.executable}\n" + textwrap.dedent('''
        import json, os, sys, time
        a = sys.argv[1:]
        here = os.path.dirname(os.path.abspath(__file__))
        open(os.path.join(here, "calls.txt"), "a").write(json.dumps(a) + "\\n")
        mode = open(os.path.join(here, "mode.txt")).read() if os.path.exists(os.path.join(here, "mode.txt")) else ""
        if mode == "broken":
            sys.stderr.write("WARNING: x\\nERROR: [youtube] aaaaaaaaaaa: Unable to extract something; please report this issue on ...\\n"); sys.exit(1)
        if "-J" in a:
            print(open(os.path.join(here, "found.json")).read()); sys.exit()
        if mode == "slow":
            os.fork() ; time.sleep(60)
        for p in (0, 50, 100, 3, 100):
            print("[progress] %5.1f%%" % p, flush=True)
        print("[merge]", flush=True)
        open(os.path.join(a[a.index("-P") + 1], "video.mp4"), "wb").write(b"film")
    '''), encoding="utf-8")
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    yt.deno().write_text("")
    (yt.tools_dir() / "found.json").write_text(json.dumps(FOUND))
    return yt.tools_dir()


def test_words_and_links():
    assert yt.words("Drive (Official Video)", "Neon - Topic") == "Neon Drive music video"
    assert yt.words("Drive", "") == "Drive music video"
    for link in ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=3", "https://youtu.be/dQw4w9WgXcQ?si=x", "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
                 "https://youtube.com/shorts/dQw4w9WgXcQ"):
        assert yt.video_id(link) == "dQw4w9WgXcQ"
    for other in ("Neon Drive", "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/@neon", "https://example.com/watch?v=dQw4w9WgXcQ"):
        assert yt.video_id(other) == ""


def test_search(tools):
    got = yt.search("Neon  Drive music video")
    assert [(v.id, v.channel, v.duration, v.views) for v in got] == [("aaaaaaaaaaa", "NeonVEVO", 201, 1234567), ("ccccccccccc", "Someone", 0, 0)]
    call = json.loads((tools / "calls.txt").read_text().splitlines()[-1])
    assert call[-1] == "ytsearch12:Neon Drive music video" and "--ignore-config" in call
    yt.search("https://youtu.be/dQw4w9WgXcQ?list=PLx")
    assert json.loads((tools / "calls.txt").read_text().splitlines()[-1])[-1] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    with pytest.raises(yt.YouTubeError):
        yt.search("https://example.com/a")


def test_download(tools, data):
    said = []
    v = yt.search("x")[1]
    f = yt.download(v, data / "clips", lambda s, p: said.append(p))
    assert f.name == "Drive a cover [ccccccccccc].mp4" and f.read_bytes() == b"film" and os.listdir(f.parent) == [f.name]
    assert said == sorted(said) and said[-1] == 1.0
    n = len((tools / "calls.txt").read_text().splitlines())
    assert yt.download(v, data / "clips") == f and len((tools / "calls.txt").read_text().splitlines()) == n      # (there already)


def test_stopping_a_download(tools, data):
    (tools / "mode.txt").write_text("slow")
    end, t0 = time.time() + 1.0, time.time()
    with pytest.raises(yt.Cancelled):
        yt.download(yt.Video("aaaaaaaaaaa", "A"), data / "clips", cancel=lambda: time.time() > end)
    assert time.time() - t0 < 20 and os.listdir(data / "clips") == []


def test_a_newer_ytdlp_is_tried_when_it_fails(tools, monkeypatch):
    (tools / "mode.txt").write_text("broken")
    asked = []
    monkeypatch.setattr(yt, "update_ytdlp", lambda cancel=None: asked.append(1) or (tools / "mode.txt").write_text("") is not None)
    assert len(yt.search("x")) == 2 and asked == [1]
    (tools / "mode.txt").write_text("broken")
    monkeypatch.setattr(yt, "update_ytdlp", lambda cancel=None: False)
    with pytest.raises(yt.YouTubeError, match="^Unable to extract something$"):
        yt.search("x")


def test_errors_in_plain_words():
    assert "couldn't be reached" in yt.plain("ERROR: Unable to download webpage: <urlopen error [Errno -2] getaddrinfo failed>")
    assert "robot" in yt.plain("ERROR: [youtube] x: Sign in to confirm you're not a bot. Use --cookies")
    assert "age-restricted" in yt.plain("ERROR: [youtube] aaaaaaaaaaa: Sign in to confirm your age.")
    assert yt.plain("ERROR: [youtube] aaaaaaaaaaa: Video unavailable") == "Video unavailable"


def test_tools_are_checked_before_they_are_used(data, monkeypatch):
    prog, zipped = b"a new yt-dlp", io.BytesIO()
    with zipfile.ZipFile(zipped, "w") as z:
        z.writestr("deno" + yt.EXE, "deno")
    files = {yt.YTDLP + yt.ytdlp_asset(): prog, yt.DENO + yt.deno_asset(): zipped.getvalue(),
             yt.YTDLP + "SHA2-256SUMS": f"{'0' * 64}  other\n{hashlib.sha256(prog).hexdigest()}  {yt.ytdlp_asset()}\n".encode(),
             yt.DENO + yt.deno_asset() + ".sha256sum": f"Hash : {hashlib.sha256(zipped.getvalue()).hexdigest().upper()}".encode()}

    class R(io.BytesIO):
        headers = {}
    monkeypatch.setattr(yt, "_open", lambda url, timeout=0: R(files[url]))
    yt.get_tools()
    assert yt.ready() and yt.ytdlp().read_bytes() == prog and yt.deno().read_text() == "deno" and not yt.update_ytdlp()
    assert sorted(os.listdir(yt.tools_dir())) == sorted(["yt-dlp" + yt.EXE, "deno" + yt.EXE])
    files[yt.YTDLP + yt.ytdlp_asset()] = b"something else"
    yt.ytdlp().unlink()
    with pytest.raises(yt.YouTubeError, match="damaged"):
        yt.get_tools()
    assert not yt.ytdlp().exists()


def _wait(app, until, seconds=20):
    end = time.time() + seconds
    while not until() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert until()


def test_the_window(tools, data, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from lazy_mixtape_maker.gui.youtube_dialog import YouTubeDialog, length, views
    app = QApplication.instance() or QApplication([])
    assert length(3725) == "1:02:05" and length(61) == "1:01" and views(1234567) == "1.2M views" and views(1) == "1 view" and views(1000) == "1K views"
    monkeypatch.setattr(yt, "get_thumb", lambda url: b"no picture")
    d = YouTubeDialog("Drive", "Neon", 200.0, lambda: data / "clips")
    assert d.words.text() == "Neon Drive music video"
    _wait(app, lambda: d.list.count() == 2)
    assert "NeonVEVO  ·  3:21  ·  1.2M views  ·  same length as the song" in d.list.item(0).text() and "same length" not in d.list.item(1).text()
    d._use()
    _wait(app, lambda: d.file is not None)
    assert d.result() == d.DialogCode.Accepted and d.file.parent == data / "clips" and d.file.is_file()
    (tools / "mode.txt").write_text("broken")
    monkeypatch.setattr(yt, "update_ytdlp", lambda cancel=None: False)
    d = YouTubeDialog("Drive", "Neon", 200.0, lambda: data / "clips")
    _wait(app, lambda: "didn't work" in d.note.text())
    assert d.b_find.isEnabled() and not d.b_use.isEnabled()
    d.reject()


def test_the_window_without_the_tools(data, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from lazy_mixtape_maker.gui.youtube_dialog import YouTubeDialog
    app = QApplication.instance() or QApplication([])
    d = YouTubeDialog("Drive", "Neon", 0, lambda: data / "clips")
    assert "yt-dlp and Deno" in d.note.text() and not d.b_get.isHidden() and d.b_use.isHidden()
    monkeypatch.setattr(yt, "get_tools", lambda say, cancel: (_ for _ in ()).throw(yt.YouTubeError("no internet")))
    d.b_get.click()
    _wait(app, lambda: d.note.text() == "no internet")
    d.reject()


# ------------------------------------------------------------------ videos in the project
def _state(tmp_path):
    from PySide6.QtWidgets import QApplication
    from lazy_mixtape_maker.gui.state import AppState
    from lazy_mixtape_maker.visuals import ShaderLibrary
    QApplication.instance() or QApplication([])
    return AppState(ShaderLibrary(tmp_path / "shaders"))


def _use(st, uid, f):
    def fn(v):
        v.mode = "per_song"
        v.assignments[uid] = "@clip:" + str(f)
        v.clips[uid] = str(f)
    st.edit_video(fn)


def test_downloaded_videos_stay_with_the_mix(data):
    st = _state(data)
    f = project.clips_dir() / "Drive [aaaaaaaaaaa].mp4"
    f.write_bytes(b"film")
    own = data / "my own.mp4"
    own.write_bytes(b"mine")
    _use(st, "one", f)
    _use(st, "two", own)
    st.save(data / "Music" / "Night.lmm")
    first = data / "Music" / "Night" / "clips" / f.name
    assert first.is_file() and not f.exists() and st.video.clips == {"one": str(first), "two": str(own)}
    assert st.video.assignments["one"] == "@clip:" + str(first)
    st.undo()                                               # (from before it was saved: it still finds the video)
    assert st.video.assignments == {"one": "@clip:" + str(first)}
    st.redo()
    spare = first.with_name("Unused [bbbbbbbbbbb].mp4")
    spare.write_bytes(b"x")
    st.save(data / "Music" / "Second.lmm")                  # save as: a copy of the ones in use, and the first stays whole
    second = data / "Music" / "Second" / "clips" / f.name
    assert second.is_file() and first.is_file() and os.listdir(second.parent) == [f.name] and st.video.clips["one"] == str(second)
    (data / "Music" / "Second").rename(data / "Moved")      # the folder is moved (or goes to another computer)
    st2 = _state(data)
    st2.open(data / "Moved" / "Second.lmm")
    # (the session's name isn't the folder's any more, but it's a project folder by its stems folder)
    assert st2.video.clips["one"] == str(data / "Moved" / "clips" / f.name)
    project.set_current(None)
