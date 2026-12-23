"""Find info online (the Playlist Helper's lookup) and which picture a video song shows."""
import io
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from test_oct25 import _gui_window  # noqa: E402

from lazy_mixtape_maker import songlookup as L  # noqa: E402
from lazy_mixtape_maker.video import VideoSettings, build_mix_segments, shows_own_video  # noqa: E402

APPLE = "https://is1-ssl.mzstatic.com/image/thumb/Music/v4/aa/bb/cc/source/"
ITUNES = {"resultCount": 3, "results": [
    {"wrapperType": "track", "kind": "song", "artistName": "Neon Harbor", "collectionName": "Midnight Grid", "trackName": "Chrome Sunset",
     "releaseDate": "1986-06-01T07:00:00Z", "trackTimeMillis": 245000, "artworkUrl100": APPLE + "100x100bb.jpg"},
    {"wrapperType": "track", "kind": "song", "artistName": "Neon Harbor", "collectionName": "Chrome Sunset (Remixes)",
     "trackName": "Chrome Sunset (Extended Mix)", "trackTimeMillis": 402000, "artworkUrl100": APPLE + "100x100bb.jpg"},
    {"wrapperType": "audiobook", "kind": "book", "artistName": "Someone", "trackName": "Not a song"}]}
DEEZER = {"data": [
    {"title": "Chrome Sunset", "duration": 244, "artist": {"name": "Neon Harbor"},
     "album": {"title": "Midnight Grid", "cover_xl": "https://e-cdns-images.dzcdn.net/images/cover/abc/1000x1000.jpg"}},
    {"title": "Sunset Chrome", "duration": 190, "artist": {"name": "Cover Band"}, "album": {"title": "Tributes", "cover_xl": "https://evil.example.com/x.jpg"}}]}


def fetch(url):
    return ITUNES if "itunes" in url else DEEZER


def test_what_is_searched_for():
    assert L.query("Chrome Sunset (Official Music Video) [HD]", "Neon Harbor - Topic") == ("Chrome Sunset", "Neon Harbor")
    assert L.query("Neon Harbor - Chrome Sunset", "") == ("Chrome Sunset", "Neon Harbor")
    assert L.query("Neon Harbor - Chrome Sunset", "Neon Harbor") == ("Chrome Sunset", "Neon Harbor")
    assert L.itunes_url("a b&c").endswith("term=a%20b%26c") and L.deezer_url("a b").endswith("q=a%20b")


def test_the_best_match_is_first_and_pictures_only_come_from_the_catalogues():
    got = L.search("Chrome Sunset (Official Video)", "Neon Harbor", 246, fetch)
    assert (got[0].title, got[0].artist, got[0].album, got[0].year, got[0].duration) == ("Chrome Sunset", "Neon Harbor", "Midnight Grid", "1986", 245)
    assert got[0].cover == APPLE + "600x600bb.jpg"
    assert sum(m.title == "Chrome Sunset" for m in got) == 1 and not any(m.title == "Not a song" for m in got)
    other = next(m for m in got if m.artist == "Cover Band")
    assert other.cover == "" and other.score < got[0].score
    for bad in ("http://is1-ssl.mzstatic.com/x.jpg", "https://mzstatic.com.evil.example/x.jpg", "not a url", ""):
        assert not L.image_allowed(bad)
    with pytest.raises(L.LookupFailed):
        L.get_image("https://evil.example.com/x.jpg")
    assert L.score("Fête", "Señal", 0, L.Match("", "Fete", "Senal")) == 1.0 and L.score("夜", "", 0, L.Match("", "夜", "")) > .5


def test_one_catalogue_is_enough():
    def half(url):
        if "deezer" in url:
            raise OSError("offline")
        return ITUNES

    def none(url):
        raise OSError("offline")
    assert L.search("Chrome Sunset", "Neon Harbor", 0, half)[0].source == "Apple Music"
    assert L.search("Chrome Sunset", "", 0, lambda u: {"error": "quota"}) == []
    with pytest.raises(L.LookupFailed, match="couldn't be reached"):
        L.search("Chrome Sunset", "", 0, none)
    with pytest.raises(L.LookupFailed, match="title"):
        L.search("", "", 0, fetch)


def _until(app, ok, s=10):
    t = time.time()
    while not ok() and time.time() - t < s:
        app.processEvents()
        time.sleep(.01)
    assert ok()


def test_the_song_info_window_looks_a_song_up(tmp_path, monkeypatch):
    app, w, _d = _gui_window(tmp_path, monkeypatch, n=2)
    from PIL import Image
    from lazy_mixtape_maker.gui import main_window as mw
    b = io.BytesIO()
    Image.new("RGB", (600, 600), (200, 30, 90)).save(b, "JPEG")
    monkeypatch.setattr(L, "get_json", fetch)
    monkeypatch.setattr(L, "get_image", lambda url: b.getvalue())

    class Mine(mw.SongInfoDialog):
        def exec(self):
            self.show()
            before = self.values()
            self.artist.setText("Neon Harbor"); self.title.setText("Chrome Sunset")
            self.b_find.click()
            _until(app, lambda: self.found.count() > 0)
            assert self.values()["cover"] == before["cover"] == "keep"            # nothing changes until you pick one
            _until(app, lambda: not self.found.item(0).icon().pixmap(48, 48).toImage().pixelColor(5, 5).red() < 100)
            if os.environ.get("LMM_SHOTS"):
                self.grab().save(os.path.join(os.environ["LMM_SHOTS"], "info.png"))
            self.title.setText("something else")
            self.b_use.click()
            _until(app, lambda: self.action != "keep")
            return True
    monkeypatch.setattr(mw, "SongInfoDialog", Mine)
    st = w.state
    st.select(1)
    sid = st.plan.tracks[1].song_id
    old = st.lib[sid].title
    w.edit_song_info()
    assert (st.lib[sid].artist, st.lib[sid].title) == ("Neon Harbor", "Chrome Sunset")
    from lazy_mixtape_maker import songinfo
    assert Image.open(songinfo.overrides(st.session.extra, w.tmp)[sid]).getpixel((9, 9))[0] > 150
    st.undo()
    assert st.lib[sid].title == old
    st.dirty = False
    w.close()


def test_which_songs_show_their_own_video():
    v = VideoSettings()
    assert shows_own_video(v, "a", "x.mp4") and shows_own_video(v, "a", "X.MKV") and not shows_own_video(v, "a", "x.flac") and not shows_own_video(v, "a", None)
    for mode in ("auto", "random", "single"):                                      # whatever the visuals of the others
        assert shows_own_video(VideoSettings(mode=mode, assignments={"a": "builtin:plasma"}), "a", "x.mp4")
    v = VideoSettings(mode="per_song", assignments={"a": "builtin:plasma", "b": "@auto", "c": "@video"})
    assert [shows_own_video(v, k, "x.mp4") for k in "abcd"] == [False, False, True, True]
    v.use_video = False
    assert [shows_own_video(v, k, "x.mp4") for k in "abcd"] == [False, False, True, False]


def test_choosing_a_video_songs_picture(tmp_path, monkeypatch):
    app, w, _d = _gui_window(tmp_path, monkeypatch, n=3)
    from lazy_mixtape_maker.gui import panels
    st = w.state
    tab = w.findChild(panels.TrackVisualTab)
    panel = w.findChild(panels.VisualsPanel)
    monkeypatch.setattr(tab, "_still", lambda target: None)
    monkeypatch.setattr("lazy_mixtape_maker.audio_io.extract_cover", lambda *a: False)
    ids = [t.uid for t in st.plan.tracks]
    mp4 = str(tmp_path / "clip.mp4")
    open(mp4, "wb").close()
    st.paths[st.plan.tracks[1].song_id] = mp4
    st.select(1)
    tab.refresh(); panel.refresh()

    def shown():
        segs, _ = build_mix_segments(st.plan, st.lib, st.paths, st.video, st.shaders, tmp_path, 100.0)
        return [s.video for s in segs]
    pick = lambda key: tab._assign(key)                                            # noqa: E731
    assert tab.combo.itemData(0) == "@video" and tab.combo.currentData() == "@video" and shown() == [None, mp4, None]
    pick("@video")
    assert st.video.mode != "per_song"                                             # (it was so already: nothing to change)
    pick("@auto"); tab.refresh(); panel.refresh()
    assert shown() == [None, None, None] and tab.combo.currentData() == "@auto" and "now:" in tab.combo.currentText()
    assert panel.b_own.isVisibleTo(panel)
    from lazy_mixtape_maker.video import carry_choices
    carry_choices(st.video, st.plan, st.plan)
    assert st.video.assignments == {ids[1]: "@auto"}
    pick("@video"); tab.refresh()
    assert shown()[1] == mp4 and tab.combo.currentData() == "@video"
    pick("builtin:plasma"); panel.refresh()
    assert shown()[1] is None
    panel.b_own.click(); panel.refresh()                                           # all of them at once, and undo
    assert shown()[1] == mp4 and not panel.b_own.isVisibleTo(panel)
    st.undo()
    assert shown()[1] is None
    st.redo()
    panel.refresh()
    panel.use_video.setChecked(False); tab.refresh()                               # off for the mix, on for this song
    assert shown()[1] is None and tab.combo.currentData() == "@auto"
    pick("@video"); tab.refresh()
    assert shown()[1] == mp4 and not st.video.use_video and tab.combo.currentData() == "@video"
    if os.environ.get("LMM_SHOTS"):
        w.resize(1500, 900)
        panel.resize(1000, 620); panel.setParent(None); panel.show(); app.processEvents()
        panel.grab().save(os.path.join(os.environ["LMM_SHOTS"], "visuals.png"))
        tab.setParent(None); tab.resize(420, 560); tab.show(); app.processEvents(); tab.grab().save(os.path.join(os.environ["LMM_SHOTS"], "tab.png"))
    st.dirty = False
    w.close()
