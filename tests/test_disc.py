"""DVDs and Blu-rays: the image files, the menus, whole little discs, and videos that are saved in parts."""
import binascii
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
sys.path.insert(0, str(Path(__file__).parent))
import synth  # noqa: E402

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402

from lazy_mixtape_maker import audio_io, video  # noqa: E402
from lazy_mixtape_maker.cue import tracklist  # noqa: E402
from lazy_mixtape_maker.disc import author, bluray, dvd, menus  # noqa: E402
from lazy_mixtape_maker.disc.udf import SECTOR, DiscError, DiscImage  # noqa: E402
from lazy_mixtape_maker.engine import new_session  # noqa: E402
from lazy_mixtape_maker.plan import MixSettings  # noqa: E402
from lazy_mixtape_maker.studio import probe_duration  # noqa: E402

SEVENZIP = next((x for x in (shutil.which(n) for n in ("7z", "7zz", "7za")) if x), None) or next(
    (str(p) for p in (Path(r"C:\Program Files\7-Zip\7z.exe"),) if p.is_file()), None)


def sevenzip_version() -> tuple[int, int]:
    """7-Zip learned to read the file system of Blu-rays (UDF 2.50) in 22.01; Linux and Mac packages are often older."""
    out = subprocess.run([SEVENZIP], capture_output=True, text=True, errors="replace").stdout if SEVENZIP else ""
    m = re.search(r"7-Zip.*?(\d+)\.(\d\d)\b", out)
    return (int(m[1]), int(m[2])) if m else (0, 0)


SONGS = [("Neon Harbour", "The Test Tones"), ("Última Luz – Café Ö", "Señal Débil"), ("A Song With a Name That Goes On and On and On for Far Too Long (Extended Mix)", "Somebody and the Somethings"), ("", "")]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))


@pytest.fixture(scope="module")
def mix(tmp_path_factory):
    d = tmp_path_factory.mktemp("discsongs")
    for n, bpm, root in (("One", 120, 9), ("Two", 124, 4), ("Three", 122, 2)):
        synth.make_song(d / f"{n}.wav", bpm, root, True, structure=[("verse", 1), ("chorus", 3), ("outro", 1)], tags={"title": n, "artist": "Band"})
    s, errs = new_session(audio_io.list_audio_files([d]), MixSettings(seed=1, overlap_bars=1), name="Little mix")
    assert not errs
    return s


def need_gl():
    from lazy_mixtape_maker.visuals import make_context
    try:
        make_context().release()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"no OpenGL available: {e}")


PACE = []


def need_quick_gl():
    """For tests that draw thousands of pictures. GitHub's Macs have no graphics card and take a second or so for each: there,
    making a disc is left to the check of the finished app (and to the test whose pictures don't need drawing)."""
    need_gl()
    if not PACE:
        from lazy_mixtape_maker.video import AudioTexture, GLRenderer
        from lazy_mixtape_maker.visuals import BUILTIN
        r = GLRenderer(640, 360, AudioTexture(np.zeros((2, 44100), np.float32)), fps=30)
        for k in range(5):
            t = time.time()
            r.draw_shader(BUILTIN["builtin:plasma"], k / 30, k, 0)
            r.composite(0.0)
            PACE.append(time.time() - t)
        r.release()
    if sorted(PACE)[2] > .15:
        pytest.skip(f"drawing is very slow here ({sorted(PACE)[2]:.1f} s a picture)")


def iso_files(image: Path) -> dict[str, tuple[int, int]]:
    """What a player that only knows ISO 9660 finds: {path: (sector, size)}"""
    out = {}
    with open(image, "rb") as f:
        def read(sector, size):
            f.seek(sector * SECTOR)
            return f.read(size)
        pvd = read(16, SECTOR)
        assert pvd[:6] == b"\x01CD001"

        def walk(at, size, where):
            d = read(at, size)
            for s in range(0, size, SECTOR):
                k = s
                while k < s + SECTOR and d[k]:
                    r = d[k:k + d[k]]
                    k += d[k]
                    start, n = struct.unpack_from("<I", r, 2)[0], struct.unpack_from("<I", r, 10)[0]
                    name = r[33:33 + r[32]].decode("ascii", "replace").split(";")[0]
                    if name in ("\x00", "\x01"):
                        continue
                    if r[25] & 2:
                        walk(start, n, where + name + "/")
                    else:
                        out[where + name] = (start, n)
        walk(struct.unpack_from("<I", pvd, 158)[0], struct.unpack_from("<I", pvd, 166)[0], "")
    return out


class Udf:
    """Reads an image the way the UDF standard says to: anchor, volume, partitions (Blu-ray's metadata partition too), folders."""

    def __init__(self, image: Path, mirror: bool = False):
        self.f = open(image, "rb")
        anchor = self.tagged(self.sectors(256, SECTOR), 2, 256)
        size, at = struct.unpack_from("<II", anchor, 16)
        start, self.maps = {}, []
        for k in range(size // SECTOR):
            d = self.sectors(at + k, SECTOR)
            ident = struct.unpack_from("<H", d)[0]
            if ident in (0, 8):
                break
            self.tagged(d, ident, at + k)
            if ident == 5:
                start[struct.unpack_from("<H", d, 22)[0]] = struct.unpack_from("<I", d, 188)[0]
            elif ident == 6:
                volume = d
        k = 440
        for _ in range(struct.unpack_from("<I", volume, 268)[0]):
            if volume[k] == 1:
                self.maps.append([(start[struct.unpack_from("<H", volume, k + 4)[0]], 1 << 32)])
            else:
                assert volume[k + 5:k + 28] == b"*UDF Metadata Partition"
                self.maps.append([])
                entry = struct.unpack_from("<I", volume, k + (44 if mirror else 40))[0]
                self.maps[-1] = [(s, n // SECTOR) for s, n in self.entry(0, entry)[1]]
            k += volume[k + 1]
        _, block, part = struct.unpack_from("<IIH", volume, 248)
        root = self.tagged(self.sectors(self.where(part, block), SECTOR), 256, block)
        _, block, part = struct.unpack_from("<IIH", root, 400)
        self.files, self.folders = {}, []
        self.walk(part, block, "")

    def sectors(self, at: int, size: int) -> bytes:
        self.f.seek(at * SECTOR)
        return self.f.read(size)

    @staticmethod
    def tagged(d: bytes, ident: int, location: int) -> bytes:
        got, _version, check, _r, _serial, crc, n, at = struct.unpack_from("<HHBBHHHI", d)
        assert (got, at) == (ident, location) and (sum(d[:16]) - check) & 255 == check and binascii.crc_hqx(d[16:16 + n], 0) == crc
        return d

    def where(self, part: int, block: int) -> int:
        for s, n in self.maps[part]:
            if block < n:
                return s + block
            block -= n
        raise AssertionError("outside the partition")

    def entry(self, part: int, block: int) -> tuple[int, list[tuple[int, int]]]:
        """A file's size and the pieces it lies in: [(sector, bytes)]"""
        d = self.sectors(self.where(part, block), SECTOR)
        ident = struct.unpack_from("<H", d)[0]
        assert ident in (261, 266)
        self.tagged(d, ident, block)
        k = 168 if ident == 261 else 208
        extra, n = struct.unpack_from("<II", d, k)
        kind, k, out = struct.unpack_from("<H", d, 34)[0] & 7, k + 8 + extra, []
        assert kind in (0, 1)
        for a in range(k, k + n, 16 if kind else 8):
            size, b = struct.unpack_from("<II", d, a)
            if size:
                out.append((self.where(struct.unpack_from("<H", d, a + 8)[0] if kind else part, b), size & 0x3FFFFFFF))
        size = struct.unpack_from("<Q", d, 56)[0]
        assert size == sum(n for _, n in out)
        return size, out

    def walk(self, part: int, block: int, name: str):
        d = b"".join(self.sectors(s, n) for s, n in self.entry(part, block)[1])
        k = 0
        while k < len(d):
            flags, n = d[k + 18], d[k + 19]
            _, b, p = struct.unpack_from("<IIH", d, k + 20)
            at = k + 38 + struct.unpack_from("<H", d, k + 36)[0]
            self.tagged(d[k:], 257, struct.unpack_from("<I", d, k + 12)[0])
            if not flags & 8:
                text = d[at + 1:at + n].decode("latin-1" if d[at] == 8 else "utf-16-be")
                if flags & 2:
                    self.folders.append(name + text)
                    self.walk(p, b, name + text + "/")
                else:
                    self.files[name + text] = self.entry(p, b)[1]
            k = at + n + 3 & ~3

    def read(self, name: str) -> bytes:
        return b"".join(self.sectors(s, n) for s, n in self.files[name])


# ------------------------------------------------------------------ the image files
@pytest.mark.parametrize("kind", ["dvd", "bluray"])
def test_an_image_holds_its_files(tmp_path, kind):
    p = tmp_path / "x.iso"
    im = DiscImage(p, "Última Luz: the mix", kind)
    files = {"BDMV/index.bdmv": b"index" * 9, "BDMV/STREAM/00000.m2ts": os.urandom(70_000), "BDMV/STREAM/00001.m2ts": b"x" * SECTOR} if kind == "bluray" else {
        "VIDEO_TS/VIDEO_TS.IFO": b"i" * SECTOR, "VIDEO_TS/VTS_01_1.VOB": os.urandom(70_000), "VIDEO_TS/VTS_01_0.BUP": b"b" * 5000}
    im.folder("BDMV/JAR" if kind == "bluray" else "AUDIO_TS")
    for name, data in files.items():
        f = im.create(name, 32 if name.endswith("m2ts") else 1)
        f.write(data[:1000]); f.write(data[1000:])
        f.close()
    size = im.close()
    raw = p.read_bytes()
    assert size == len(raw) and size % SECTOR == 0
    assert raw[256 * SECTOR:256 * SECTOR + 2] == b"\x02\x00"                    # the anchor is where everyone looks for it
    assert (b"NSR02" if kind == "dvd" else b"NSR03") in raw[16 * SECTOR:40 * SECTOR]
    for mirror in (False, True) if kind == "bluray" else (False,):
        u = Udf(p, mirror)
        assert {k: u.read(k) for k in u.files} == files
        assert ("BDMV/JAR" if kind == "bluray" else "AUDIO_TS") in u.folders
    if kind == "dvd":
        found = iso_files(p)
        assert {k: raw[s * SECTOR:s * SECTOR + n] for k, (s, n) in found.items()} == files
    if sevenzip_version() >= ((22, 1) if kind == "bluray" else (9, 20)):
        for t in ("udf",) if kind == "bluray" else ("udf", "iso"):
            r = subprocess.run([SEVENZIP, "x", f"-t{t}", "-y", f"-o{tmp_path / t}", str(p)], capture_output=True, text=True)
            assert r.returncode == 0, r.stdout + r.stderr
            assert {k: (tmp_path / t / k).read_bytes() for k in files} == files


def test_an_unfinished_image_is_thrown_away(tmp_path):
    im = DiscImage(tmp_path / "x.iso", "x", "dvd")
    im.create("VIDEO_TS/A.VOB").write(b"123")
    im.discard()
    assert not (tmp_path / "x.iso").exists()


# ------------------------------------------------------------------ the menus
def test_every_style_is_whole():
    keys = [k for g in menus.GROUPS.values() for k in g]
    assert len(menus.STYLES) >= 50 and sorted(keys) == sorted(menus.STYLES) and len(set(keys)) == len(keys)
    assert {"own", "covers", "visuals"} <= set(menus.STYLES)
    names = [s.name for s in menus.STYLES.values()]
    assert len(set(names)) == len(names)
    folder = menus.assets()
    licences = (folder / "fonts" / "LICENSES.txt").read_text(encoding="utf-8")
    for k, s in menus.STYLES.items():
        assert (folder / "thumbs" / f"{k}.jpg").is_file(), k
        assert s.backdrop != "shader" or (folder / f"{s.shader or k}.glsl").is_file(), k
        for look in (s.title, s.item):
            assert (folder / "fonts" / f"{look.font}.ttf").is_file(), (k, look.font)
        assert not s.panel or hasattr(menus.Menu, "_" + s.panel), k
    for name, title, _, body, _, _ in menus.LETTERING.values():
        assert (folder / "fonts" / f"{title}.ttf").is_file() and (folder / "fonts" / f"{body}.ttf").is_file(), name
    for f in (folder / "fonts").glob("*.ttf"):
        assert f.name in licences, f.name


@pytest.mark.parametrize("count", [1, 2, 9, 10, 45, 46, 120, 227])
def test_every_song_can_be_reached(count):
    for st in menus.STYLES.values():
        pages = menus.lay_out(st, [("Song", "Artist")] * count)
        assert [i.kind for i in pages[0].items] == ["play", "songs"] and pages[0].items[1].to == 1
        assert [i.to for g in pages for i in g.items if i.kind == "song"] == list(range(count))
        for n, g in enumerate(pages):
            assert 0 < len(g.items) <= menus.MAX_ITEMS
            for it in g.items:
                x, y, w, h = it.box
                assert x >= 0 and y >= 0 and x + w <= menus.W and y + h <= menus.H, (st.key, it)
                assert all(0 <= k < len(g.items) for k in it.links)
                if it.kind in ("page", "songs"):
                    assert 0 <= it.to < len(pages) and it.to != n
            for a in g.items:                                                   # nothing lies over anything else
                for b in g.items:
                    if a is not b:
                        ax, ay, aw, ah = a.box; bx, by, bw, bh = b.box
                        assert ax + aw <= bx + 1 or bx + bw <= ax + 1 or ay + ah <= by + 1 or by + bh <= ay + 1, (st.key, a, b)
            seen, todo = {0}, [0]                                               # the arrow keys lead everywhere
            while todo:
                for k in g.items[todo.pop()].links:
                    if k not in seen:
                        seen.add(k); todo.append(k)
            assert seen == set(range(len(g.items))), (st.key, count, n)


def test_every_menu_can_be_drawn(app):
    w, h = 480, 270
    for key in menus.STYLES:
        m = menus.Menu(menus.Choice(style=key), SONGS, "A mix with rather a long name for so small a disc")
        a = menus.picture(m.static, w, h)
        assert a.shape == (h, w, 4) and a[..., 3].any(), key
        for page in range(len(m.pages)):
            for k in range(len(m.pages[page].items)):
                looks = [menus.picture(lambda p, s=s, k=k, page=page: m.item(p, page, k, s), w, h) for s in ("normal", "chosen", "pressed")]
                assert all(x[..., 3].any() for x in looks) or not SONGS[min(k, 3)][0], (key, page, k)
                assert (looks[0] != looks[1]).any(), (key, page, k)             # the chosen one looks different
            o = m.overlay(page, 720, 480)
            assert o.shape == (480, 720) and o.max() <= 3 and o.any(), key
            for k in range(len(m.pages[page].items)):                           # and so it does on a DVD
                x1, y1, x2, y2 = m.button_box(page, k)
                assert 0 <= x1 < x2 <= menus.W and 0 <= y1 < y2 <= menus.H
                assert o[int(y1 * 480 / menus.H):int(y2 * 480 / menus.H) + 1, int(x1 * 720 / menus.W):int(x2 * 720 / menus.W) + 1].any(), (key, page, k)
        colours, chosen, pressed = m.overlay_colours()
        assert len(colours) <= 16 and len(chosen) == len(pressed) == 4


LONG = [("Golden", "HUNTR/X"), ("불타오르네 (FIRE) Official Music Video", "BTS (방탄소년단)"), ("Uncomfortable/liminal spaces, but Dire Dire Docks (slowed + reverb) plays", ""),
        ("There Is Light In Us - Slowed Down Version (slowed down version) [Extended]", "Mathbonus feat. Somebody Else"),
        ("夜に駆ける" * 12, "宇多田ヒカル"), ("Supercalifragilistic" * 5, "X"), ("A title that never ends " * 60, "Someone")]


@pytest.mark.parametrize("count", [7, 63])
def test_long_titles_are_shown_in_full(app, count):
    songs = (LONG * 9)[:count]
    squash = lambda t: "".join(t.split())                                       # noqa: E731
    for key in menus.STYLES:
        m = menus.Menu(menus.Choice(style=key), songs, "Mix")
        seen = 0
        for page, g in enumerate(m.pages):
            assert len(g.items) <= menus.MAX_ITEMS
            for k, it in enumerate(g.items):
                if it.kind != "song":
                    continue
                seen += 1
                title, artist = songs[it.to]
                said = {w: squash("".join(t for line in it.lines for t, what, _ in line if what == w)) for w in ("main", "dim")}
                assert said == {"main": squash(title), "dim": squash(artist)}, (key, it.to)       # every letter is there
                parts, box, size, _ = m._parts(it)
                x, y, w, h = it.box
                assert box.right() <= x + w + 12 and box.top() >= y - 14 and box.bottom() <= y + h + 14, (key, it.to, box, it.box)
                words = parts[1:]                                               # (empty where the computer has no font for them)
                lines = sorted({round(p[2], 1) for p in words})
                assert len(lines) == len(it.lines)
                if len(lines) > 1:
                    left = [min(p[1] + p[0].boundingRect().left() for p in words if round(p[2], 1) == at) for at in lines]
                    assert min(left[1:]) > left[0] + 5, (key, it.to)                              # the lines below go in a little
                    bar = m._bar_of(it, box).boundingRect()
                    assert bar.top() < lines[0] < lines[-1] < bar.bottom() + size * .3, (key, it.to)    # one bar behind them all
        assert seen == count, key


@pytest.mark.skipif(sys.platform != "win32", reason="about Windows' own fonts")
def test_windows_draws_every_language_on_a_menu():
    """The way the app draws, which isn't the way of the other tests ("offscreen" has no other fonts)."""
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    code = ("from lazy_mixtape_maker.disc import menus\n"
            "for t in ('\\ubd88\\ud0c0', '\\u591c\\u306b', '\\u6708\\u4eae'):\n"
            "    path, w = menus._words(t, menus.STYLES['vhs'].item, 50)\n"
            "    assert w > 40 and path.boundingRect().width() > 40, (ascii(t), w)\n")
    r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=Path(__file__).parent.parent, timeout=120)
    assert r.returncode == 0, r.stderr


def test_a_song_that_is_too_long_puts_the_artist_above_the_title(app):
    m = menus.Menu(menus.Choice(style="ink"), [("Short", "Me"), ("A title that nearly fills the line", "An artist with quite a name"), ("A title that is longer than any line of this menu could ever be", "Somebody")], "Mix")
    lines = [it.lines for it in m.pages[1].items if it.kind == "song"]
    assert [[t for t, *_ in line] for line in lines[0]] == [["Me", "Short"]]
    assert [[t for t, *_ in line] for line in lines[1]] == [["An artist with quite a name"], ["A title that nearly fills the line"]]
    assert lines[2][0][0][0] == "Somebody" and len(lines[2][0]) == 2 and len(lines[2]) == 2      # (that didn't fit either: broken where the line is full)


def test_more_menu_pages_leave_less_for_the_film():
    s = author.DiscSettings(kind="dvd", size="4.7")
    few, many = author.plan_disc(s, 3 * 3600, 40), author.plan_disc(s, 3 * 3600, 40, 30)
    assert many.menu_seconds < few.menu_seconds and many.rate <= few.rate * 1.02


def test_the_backgrounds_move_and_come_round(app, data):
    need_quick_gl()
    from lazy_mixtape_maker.video import GLRenderer
    w, h = 160, 90
    r = GLRenderer(w, h)
    parts = lambda x: x.reshape(9, 10, 16, 10, 3).mean((1, 3))                  # noqa: E731 - (snow on a screen is never the same)
    try:
        for key, st in menus.STYLES.items():
            if st.backdrop != "shader":
                continue
            for songs in (12, 100):
                b = author.Backdrop(menus.Choice(style=key), (w, h), 30.0, 600, None, songs, renderer=r)
                a = [b.at(t, int(t * 30)).astype(np.float32) for t in (3.01, 8.51, 23.01)]
                assert not r.warnings, (key, r.warnings)
                assert np.abs(a[0] - a[1]).mean() > .02, f"{key} stands still"
                assert np.abs(parts(a[0]) - parts(a[2])).mean() < 4, f"{key} doesn't come back to where it began"
                assert a[0].std() > 4, f"{key} is empty"
    finally:
        r.release()


@pytest.mark.parametrize("count, style", [(12, "sunset"), (227, "vhs"), (700, "jukebox")])
def test_a_players_memory_is_enough_for_the_menu(app, count, style):
    songs = [(f"A song called number {k}, or something like that", "Somebody feat. Somebody Else") for k in range(count)]

    class Job:
        clock = type("Clock", (), {"check": lambda self: None})()
        s, name, warnings = author.DiscSettings(kind="bluray", menu=menus.Choice(style=style)), "Mix", []
    Job.songs = songs
    menu, pages, palette = author._Job.graphics(Job(), 1920, 1080, count)
    pictures = {id(x): x for p in pages for b in p.buttons for x in (b.normal, b.chosen, b.pressed) if x is not None}
    assert sum(x.size for x in pictures.values()) <= bluray.MAX_OBJECTS and len(palette) <= 255
    assert sorted(b.number for p in pages for b in p.buttons if b.number) == list(range(1, count + 1))
    for p in pages:
        for b in p.buttons:
            shapes = {x.shape for x in (b.normal, b.chosen, b.pressed) if x is not None}
            assert len(shapes) <= 1                                             # (players want the three the same size)
            assert b.normal is None or (b.x + b.normal.shape[1] <= 1920 and b.y + b.normal.shape[0] <= 1080)
    assert callable(bluray.graphics(pages, [palette], bluray.Format("1080i60")))
    print(count, menu.compact, len(menu.pages))
    assert bool(Job.warnings) == (menu.compact > 3) and (count > 12 or menu.compact == 0)
    assert count > 300 or menu.compact < 10                                     # (only a huge mix has its titles cut short)


def test_choices_survive_a_round_trip():
    s = author.DiscSettings(kind="bluray", size="50", tv="PAL", picture="1080p24", menu=menus.Choice(style="radio", title="Hi", music="none", accent="#123456"))
    assert author.DiscSettings.from_dict(s.to_dict()) == s
    odd = author.DiscSettings.from_dict({"kind": "dvd", "size": "50", "tv": "?", "menu": {"style": "gone", "letters": "gone", "new": 1}, "newer": 2})
    assert (odd.size, odd.tv, odd.menu.style, odd.menu.letters) == ("4.7", "NTSC", "sunset", "clean")


# ------------------------------------------------------------------ what fits
def test_what_fits_on_which_disc():
    def q(kind, size, hours, songs=60):
        return author.plan_disc(author.DiscSettings(kind=kind, size=size), hours * 3600, songs)
    for kind, sizes in author.SIZES.items():
        for size in sizes:
            last = None
            for hours in (.1, .5, 1, 2, 4, 7.5):
                p = q(kind, size, hours)
                order = list(author.QUALITY).index(p.quality)
                assert last is None or order >= last                            # longer never looks better
                last = order
                if p.fits:
                    assert p.bytes < author.DiscSettings(kind=kind, size=size).capacity
    assert q("dvd", "4.7", 1).quality in ("best", "good") and q("dvd", "4.7", 7.6, 227).quality in ("poor", "long")
    assert q("bluray", "50", 7.6, 227).quality in ("best", "good")
    assert author.usual_size("dvd", 1800, 9) == "4.7" and author.usual_size("bluray", 1800, 9) == "25"
    assert "DVD" in author.advice(q("dvd", "4.7", 2.4)) or "Blu-ray" in author.advice(q("dvd", "4.7", 4))
    assert author.advice(q("dvd", "4.7", .5)) == ""


def test_many_songs_become_several_titles():
    assert dvd.split_titles(99) == [99]
    assert sum(dvd.split_titles(227)) == 227 and max(dvd.split_titles(227)) <= 99


# ------------------------------------------------------------------ whole little discs
def settings(kind, **k):
    menu = menus.Choice(**{"style": "sunset", "music_song": 2, **k.pop("menu", {})})
    return author.DiscSettings(kind=kind, menu=menu, **k)


@pytest.fixture()
def short_menu(monkeypatch):
    monkeypatch.setattr(author, "menu_stretch", lambda *a, **k: (3.0, 2.5))      # (a menu that comes round soon: tests shouldn't take all day)


def small(mix):
    vs = video.VideoSettings(width=320, height=180, fps=30, preset="ultrafast", mode="single", single_shader="builtin:plasma")
    return dict(plan=mix.plan, lib=mix.library, paths=mix.paths, vs=vs)


@pytest.mark.parametrize("tv, style", [("NTSC", "departures"), ("PAL", "sunset")])
def test_a_dvd(app, data, mix, short_menu, tmp_path, monkeypatch, tv, style):
    need_quick_gl()
    said, taken = [], []

    class Watched(author._Brake):
        def softness(self, k):
            taken.append(self.used())
            return super().softness(k)
    monkeypatch.setattr(author, "_Brake", Watched)
    out = tmp_path / "Little mix.iso"
    res = author.make_disc(settings("dvd", tv=tv, menu={"style": style}), out_path=out, name="Little mix", progress=lambda m, f: said.append(f), **small(mix))
    assert Path(res["image"]) == out and res["bytes"] == out.stat().st_size and res["chapters"] == 3 and not res["warnings"]
    assert list(tmp_path.glob("*")) == [out] or {p.name for p in tmp_path.glob("*")} == {out.name, "data"}   # nothing left behind
    assert said == sorted(said) and said[-1] == 1.0
    files = iso_files(out)
    assert {"VIDEO_TS/VIDEO_TS.IFO", "VIDEO_TS/VTS_01_0.IFO", "VIDEO_TS/VTS_01_0.VOB", "VIDEO_TS/VTS_01_1.VOB", "VIDEO_TS/VTS_01_0.BUP"} <= set(files)
    raw = out.read_bytes()
    get = lambda n: raw[files[n][0] * SECTOR:files[n][0] * SECTOR + files[n][1]]        # noqa: E731
    vmg, vts, film, menu = get("VIDEO_TS/VIDEO_TS.IFO"), get("VIDEO_TS/VTS_01_0.IFO"), get("VIDEO_TS/VTS_01_1.VOB"), get("VIDEO_TS/VTS_01_0.VOB")
    assert vmg[:12] == b"DVDVIDEO-VMG" and vts[:12] == b"DVDVIDEO-VTS" and vts == get("VIDEO_TS/VTS_01_0.BUP")
    u32 = lambda b, at: struct.unpack_from(">I", b, at)[0]                              # noqa: E731
    assert taken == sorted(taken) and taken[0] == 0 and len(film) * .6 < taken[-1] <= len(film)      # (the brake watches the film's size)
    # one chapter for every song
    t = u32(vts, 0xC8) * SECTOR
    assert struct.unpack_from(">H", vts, t)[0] == 1
    assert (u32(vts, t + 4) + 1 - u32(vts, t + 8)) // 4 == 3
    # every group of pictures begins with a navigation pack that knows where it is, and the table of them is right
    for vob, table in ((film, 0xE4), (menu, 0xDC)):
        m = u32(vts, table) * SECTOR
        count = (u32(vts, m) + 1 - 4) // 4
        starts = [u32(vts, m + 4 + 4 * k) for k in range(count)]
        here = [k // SECTOR for k in range(0, len(vob), SECTOR) if vob[k + 14:k + 18] == b"\x00\x00\x01\xbb"]
        assert starts == here and count
        assert all(u32(vob, k * SECTOR + 0x2D) == k for k in here)
        assert len(vob) % SECTOR == 0 and all(vob[k:k + 4] == b"\x00\x00\x01\xba" for k in range(0, len(vob), SECTOR))
    # the chapters start where the cue sheet says
    adt = u32(vts, 0xE0) * SECTOR
    cells = [u32(vts, adt + 8 + 12 * k + 4) for k in range((u32(vts, adt + 4) + 1 - 8) // 12)]
    pts = [u32(film, c * SECTOR + 0x39) / 90000 for c in cells]
    want = [r["cue"] for r in tracklist(mix.plan, mix.library)]
    assert len(cells) == 3 and all(abs((a - pts[0]) - (b if k else 0)) < .22 for k, (a, b) in enumerate(zip(pts, want))), (pts, want)   # (a full picture can't come at any time)
    # and it plays: every picture is there, and nothing is broken
    (tmp_path / "f.vob").write_bytes(film)
    p = subprocess.run([audio_io.ffmpeg(), "-v", "error", "-err_detect", "explode", "-i", str(tmp_path / "f.vob"), "-map", "0:v", "-map", "0:a", "-f", "null", "-"], capture_output=True, text=True)
    assert p.returncode == 0 and not p.stderr.strip(), p.stderr[-800:]


@pytest.mark.parametrize("picture, style", [("720p60", "zine"), ("1080p24", "own")])
def test_a_bluray(app, data, mix, short_menu, tmp_path, picture, style):
    need_quick_gl()
    from PIL import Image
    Image.fromarray(np.random.default_rng(1).integers(0, 255, (300, 400, 3), np.uint8)).save(tmp_path / "me.png")
    out = tmp_path / "b.iso"
    res = author.make_disc(settings("bluray", size="25", picture=picture, menu={"style": style, "picture": str(tmp_path / "me.png")}), out_path=out, **small(mix))
    assert res["chapters"] == 3 and not res["warnings"]
    disc, d = Udf(out), tmp_path / "x" / "BDMV"
    for name in disc.files:
        (tmp_path / "x" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "x" / name).write_bytes(disc.read(name))
    for f in ("index.bdmv", "MovieObject.bdmv", "PLAYLIST/00000.mpls", "PLAYLIST/00001.mpls", "CLIPINF/00000.clpi", "CLIPINF/00001.clpi"):
        assert (d / f).read_bytes() == (d / "BACKUP" / f).read_bytes()
    mpls = (d / "PLAYLIST/00000.mpls").read_bytes()
    marks = struct.unpack_from(">I", mpls, 12)[0]
    assert mpls[:8] == b"MPLS0200" and struct.unpack_from(">H", mpls, marks + 4)[0] == 3
    for name in ("00000", "00001"):
        a = np.fromfile(d / f"STREAM/{name}.m2ts", np.uint8)
        assert len(a) % 6144 == 0
        a = a.reshape(-1, 192)
        assert (a[:, 4] == 0x47).all()
        t = (a[:, 0].astype(np.int64) & 63) << 24 | a[:, 1].astype(np.int64) << 16 | a[:, 2].astype(np.int64) << 8 | a[:, 3]
        step = np.diff(t) % (1 << 30)
        assert step.min() >= 1 and step.max() < 27_000_000                       # packets come one after another, without long gaps
        p = subprocess.run([audio_io.ffmpeg(), "-v", "error", "-err_detect", "explode", "-i", str(d / f"STREAM/{name}.m2ts"), "-map", "0:v", "-map", "0:a:0", "-f", "null", "-"], capture_output=True, text=True)
        bad = [x for x in p.stderr.splitlines() if x.strip() and "mp3" not in x and "Last message" not in x]     # (it takes the menu's buttons for an mp3)
        assert p.returncode == 0 and not bad, p.stderr[-800:]


@pytest.mark.parametrize("kind", ["dvd", "bluray"])
def test_a_whole_disc_from_ready_made_pictures(app, data, mix, short_menu, tmp_path, monkeypatch, kind):
    """The whole way to a disc, on computers that can't draw as well (GitHub's Windows ones have no OpenGL)."""
    class Ready:
        def __init__(self, w, h, audio, fps=30.0):
            self.w, self.h, self.fps, self.warnings = w, h, fps, []

        def release(self):
            pass

    def draw(self, r, t, k):
        a = np.full((r.h, r.w, 3), (40, 20, 60), np.uint8)
        x = k * 6 % (r.w - 60)
        a[r.h // 4:r.h // 2, x:x + 60] = (250, 200, 90)                         # (something that moves)
        return a.tobytes()
    monkeypatch.setattr(author, "GLRenderer", Ready)
    monkeypatch.setattr(author.FrameComposer, "draw", draw)
    folder = tmp_path / "My Mix's exports"
    folder.mkdir()
    out = folder / "Ready made & finished.iso"
    out.write_bytes(b"an earlier one")
    res = author.make_disc(settings(kind, size="4.7" if kind == "dvd" else "25", picture="720p60", menu={"style": "covers"}), out_path=out, name="Ready made", **small(mix))
    assert Path(res["image"]) == out and res["bytes"] == out.stat().st_size and res["chapters"] == 3 and not res["warnings"]
    assert [p.name for p in folder.iterdir()] == [out.name]                     # nothing left behind
    u = Udf(out)
    for name in [n for n in u.files if n.endswith((".VOB", ".m2ts"))]:
        f = tmp_path / "x.bin"
        f.write_bytes(u.read(name))
        p = subprocess.run([audio_io.ffmpeg(), "-v", "error", "-i", str(f), "-map", "0:v:0", "-f", "framemd5", "-"], capture_output=True, text=True)
        n = sum(not x.startswith("#") for x in p.stdout.splitlines())
        assert p.returncode == 0 and n > 60, (name, p.stderr[-500:])
        if name in ("VIDEO_TS/VTS_01_1.VOB", "BDMV/STREAM/00000.m2ts"):         # every picture of the film is there
            assert abs(n - res["seconds"] * (30 if kind == "dvd" else 60) / 1.001) <= 2, n


def test_a_long_dvd_has_several_files_and_two_layers(app, data, mix, short_menu, tmp_path, monkeypatch):
    need_quick_gl()
    monkeypatch.setattr(dvd, "FILE_SECTORS", 1500)                              # (in miniature)
    monkeypatch.setitem(author.SIZES["dvd"], "8.5", ("8.5 GB (dual layer)", 13_000 * SECTOR))
    whole = author.make_disc(settings("dvd", size="8.5"), out_path=tmp_path / "a.iso", **small(mix))
    files = iso_files(Path(whole["image"]))
    film = sorted((v for k, v in files.items() if k.startswith("VIDEO_TS/VTS_01_") and k.endswith(".VOB") and k[-5] != "0"))
    assert len(film) > 1 and all(n == 1500 * SECTOR for _, n in film[:-1])
    assert all(b[0] == a[0] + 1500 for a, b in zip(film, film[1:]))             # one after another, with nothing between them
    first, end = film[0][0], film[-1][0] + film[-1][1] // SECTOR
    monkeypatch.setattr(author, "FIRST_LAYER", int(end * .8))
    res = author.make_disc(settings("dvd", size="8.5"), out_path=tmp_path / "b.iso", **small(mix))
    raw, files = Path(res["image"]).read_bytes(), iso_files(Path(res["image"]))
    at = files["VIDEO_TS/VTS_01_0.IFO"][0] * SECTOR
    chains = at + struct.unpack_from(">I", raw, at + 0xCC)[0] * SECTOR
    chain = chains + struct.unpack_from(">I", raw, chains + 12)[0]
    cells = [raw[chain + struct.unpack_from(">H", raw, chain + 0xE8)[0] + 24 * k:][:24] for k in range(raw[chain + 3])]
    change = [first + struct.unpack_from(">I", c, 8)[0] for c in cells[1:] if not c[0] & 8]     # (the player stops there for a moment)
    assert len(change) == 1 and end / 2 - 20 <= change[0] <= author.FIRST_LAYER


def test_a_disc_can_be_stopped(app, data, mix, short_menu, tmp_path):
    need_quick_gl()
    seen = []
    with pytest.raises(video.Cancelled):
        author.make_disc(settings("dvd"), out_path=tmp_path / "x.iso", progress=lambda m, f: seen.append(m), cancel=lambda: any("Rendering the video" in m for m in seen), **small(mix))
    assert not list(tmp_path.glob("*.iso")) and not list(tmp_path.glob(".lmm*"))


def test_a_mix_that_does_not_fit(app, data, mix, tmp_path, monkeypatch):
    monkeypatch.setitem(author.SIZES["dvd"], "4.7", ("4.7 GB", 3_000_000))
    with pytest.raises(DiscError, match="too long"):
        author.make_disc(settings("dvd"), out_path=tmp_path / "x.iso", **small(mix))


# ------------------------------------------------------------------ videos in parts
def test_a_big_video_is_saved_in_parts(app, data, mix, tmp_path, monkeypatch):
    need_quick_gl()
    from lazy_mixtape_maker.visuals import ShaderLibrary
    vs = video.VideoSettings(width=480, height=270, fps=30, preset="ultrafast", mode="single", single_shader="builtin:plasma")
    shaders = ShaderLibrary()
    whole = video.render_video(mix.plan, mix.library, mix.paths, tmp_path / "Whole.mp4", vs, shaders)
    assert whole["videos"] == [str(tmp_path / "Whole.mp4")] == [whole["video"]]
    size = Path(whole["video"]).stat().st_size
    monkeypatch.setattr(video, "LIMIT", int(size * .8 + 1.6e6))
    monkeypatch.setattr(video, "worth_checking", lambda *a: True)
    about, rates = video.estimate_video(mix.plan, mix.library, mix.paths, vs, shaders)
    assert .4 * size < about < 2.5 * size
    res = video.render_video(mix.plan, mix.library, mix.paths, tmp_path / "Parts.mp4", vs, shaders, rates=rates)
    names = [Path(v).name for v in res["videos"]]
    assert names == [f"Parts - Part {k + 1}.mp4" for k in range(len(names))] and len(names) >= 2 and not (tmp_path / "Parts.mp4").exists()
    long = [probe_duration(v) for v in res["videos"]]
    assert abs(sum(long) - whole["seconds"]) < .3
    assert min(abs(long[0] - r["cue"]) for r in tracklist(mix.plan, mix.library)[1:]) < .15      # the second part begins with a song
    assert all(Path(v).stat().st_size < video.LIMIT for v in res["videos"])
    for k in (1, 2):                                                            # parts that a longer export left there
        (tmp_path / f"Parts - Part {len(names) + k}.mp4").write_bytes(b"old")
    again = video.render_video(mix.plan, mix.library, mix.paths, tmp_path / "Parts.mp4", vs, shaders, rates=rates)
    n = len(again["videos"])                                                    # (so small a file can be cut a song earlier or later)
    assert abs(n - len(names)) <= 1 and f"Parts - Part {n + 1}.mp4" in again["warnings"][-1]


def test_a_finished_file_is_never_lost(tmp_path, monkeypatch):
    """The file it should replace is open in a player: on Windows it can't be replaced then."""
    a, b = tmp_path / "x.part.iso", tmp_path / "x.iso"
    a.write_text("new"); b.write_text("old")
    real, tries = Path.replace, []

    def replace(self, target):
        tries.append(target)
        if Path(target) == b:
            raise PermissionError
        return real(self, target)
    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(audio_io.time, "sleep", lambda s: None)
    got = audio_io.put_in_place(a, b)
    assert got.name == "x (2).iso" and got.read_text() == "new" and b.read_text() == "old" and len(tries) == 5
    assert audio_io.writable(tmp_path / "y.mp4") == tmp_path / "y.mp4" and audio_io.writable(b) == b


def test_how_many_parts():
    assert video.parts_for(1e9) == 1 and video.parts_for(video.LIMIT * 1.05) == 2 and video.parts_for(video.LIMIT * 3.5) >= 4
    assert video.part_path("a/My Mix.mp4", 2) == Path("a/My Mix - Part 2.mp4")


def test_long_blurays_keep_their_peaks_near_the_average():
    """x264 only holds a film's average size all the way through if it can't go far above it: a long quiet mix with a busy
    end came out 30% too big for the disc."""
    seen = 0
    for hours in (1, 2, 3, 5, 7.5, 10, 15):
        for size in ("25", "50"):
            p = author.plan_disc(author.DiscSettings("bluray", size), hours * 3600, 200)
            if p.fits and p.crf is None:
                seen += 1
                assert p.rate <= p.most <= 1.41 * p.rate
            elif p.fits:                                                        # (as good as it gets: even its peaks fit)
                assert (p.most + p.sound_rate) * hours * 3600 / 8 < p.settings.capacity
    assert seen >= 5


@pytest.mark.parametrize("busy", [(0.0, 1.5), (0.8, 2.6), (0.97, 5.0)])
def test_the_brake_keeps_a_long_film_within_its_room(busy):
    """A stand-in for an encoder that doesn't hold its size: from some point on, every picture takes far too much."""
    since, much = busy
    n, room, late, used = 300_000, 4.2e9, 60, [0.0]                             # (what it has made shows two seconds later)
    b = author._Brake(room, n, (64, 64), lambda: used[max(0, len(used) - late)])
    for k in range(n):
        used.append(used[-1] + room / n * (much if k >= n * since else .99) / 3 ** b.softness(k))
    assert room * .97 < used[-1] < room * 1.005                                 # (the disc has 1% more than the brake is told)
    # ... and it leaves alone a film whose size only goes up and down a little, as x264's does (by a minute of its rate, say)
    at = [0]
    b = author._Brake(room, n, (64, 64), lambda: room * .98 * at[0] / n + room * 60 / 27000 * np.sin(at[0] / 9000))
    for at[0] in range(0, n, 50):
        assert b.softness(at[0]) == 0
    noise = np.random.default_rng(1).integers(0, 255, (64, 64, 3), np.uint8)
    b = author._Brake(1e6, 10, (64, 64), lambda: 2e7)
    soft = np.frombuffer(b(noise.tobytes(), 1), np.uint8).reshape(noise.shape)
    assert b.most >= 3 and soft.std() < noise.std() / 5 and abs(float(soft.mean()) - noise.mean()) < 3


def test_a_film_that_runs_ahead_gets_softer_instead_of_too_big(app, data, mix, short_menu, tmp_path, monkeypatch):
    """Every picture is noise, and the encoder keeps to one quality instead of a size: the disc is still made, and it fits."""
    need_gl()
    room = 70_000_000 // SECTOR * SECTOR
    monkeypatch.setitem(author.SIZES["bluray"], "25", (author.SIZES["bluray"]["25"][0], room))
    monkeypatch.setattr(author._Brake, "SLACK", 1e5)
    monkeypatch.setattr(author, "plan_disc", lambda s, seconds, songs, pages=0: author.DiscPlan(s, seconds, songs, sound_rate=1_536_000))

    def careless(p, room, seconds):
        p.crf, p.most = 17.0, 38_000_000
    monkeypatch.setattr(author, "film_rate", careless)
    noise = {}

    def draw(self, r, t, k):
        if not noise:
            rng = np.random.default_rng(3)
            noise.update({i: rng.integers(0, 255, r.w * r.h * 3, np.uint8).tobytes() for i in range(5)})
        return noise[k % 5]
    monkeypatch.setattr(author.FrameComposer, "draw", draw)
    res = author.make_disc(settings("bluray", size="25", picture="720p60", menu={"style": "covers"}), out_path=tmp_path / "x.iso", **small(mix))
    u = Udf(tmp_path / "x.iso")
    assert {"BDMV/index.bdmv", "BDMV/STREAM/00000.m2ts", "BDMV/STREAM/00001.m2ts", "BDMV/PLAYLIST/00000.mpls"} <= set(u.files)
    assert room * .5 < res["bytes"] <= room and "softer" in res["warnings"][-1]


# ------------------------------------------------------------------ the screens
def spin(app, s):
    t = time.time()
    while time.time() - t < s:
        app.processEvents()
        time.sleep(.01)


@pytest.fixture()
def window(app, data, mix, tmp_path, monkeypatch):
    from lazy_mixtape_maker.gui.main_window import MainWindow
    from lazy_mixtape_maker.session import save_session
    f = tmp_path / "Little mix.lmm"
    save_session(mix, f)
    w = MainWindow()
    w.show()
    w.state.open(f)
    spin(app, .2)
    yield w
    w.state.dirty = False
    w.close()
    spin(app, .2)


def test_choosing_what_to_make(app):
    from lazy_mixtape_maker.gui.disc_window import VideoKindDialog
    from PySide6.QtWidgets import QToolButton
    d = VideoKindDialog()
    d.show()
    assert {b.objectName() for b in d.findChildren(QToolButton)} == {"mp4", "dvd", "bluray"}
    d.findChild(QToolButton, "bluray").click()
    assert d.kind == "bluray" and d.result() == 1


def test_the_disc_screens(app, window, tmp_path):
    from lazy_mixtape_maker.gui.disc_window import DiscDialog
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    d = DiscDialog(window, "dvd")
    d.resize(1240, 760)
    d.show()
    spin(app, .3)
    assert d.pages.currentIndex() == 0 and len(d.preview.menu.songs) == 3
    for key in menus.STYLES:                                                    # every style can be picked and shown
        if key != "own":
            d.styles.select(key)
            assert d.c.style == key and d.preview.menu.style.key == key
    for g, keys in menus.GROUPS.items():
        d.jump.setCurrentIndex(d.jump.findText(g)); d._jump(0)
        assert d.styles.group_at_top() == g or g == list(menus.GROUPS)[-1]
    d.styles.select("radio")
    p = d.preview

    def press(key):
        p.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
    p.go(0, 0); press(Qt.Key.Key_Down); press(Qt.Key.Key_Return)                # "Song Select"
    assert p.page == 1 and p.on == 0
    press(Qt.Key.Key_Down); press(Qt.Key.Key_Return)
    assert "song 2: " in p._text
    d.title.setText("My title")
    assert p.menu.title == "My title"
    d._next()
    assert d.pages.currentIndex() == 1
    assert d.iso.text() == "Little mix" and d.size_.count() == 2 and d.size_.itemData(0) == "4.7"
    d.folder.setText(str(tmp_path)); d.iso.setText("Test disc")
    d.size_.setCurrentIndex(1)
    d._next()
    assert d.result() == 1 and d.out == tmp_path / "Test disc.iso" and d.s.size == "8.5"
    d.keep()
    again = DiscDialog(window, "dvd")                                           # what was chosen is remembered with the project
    assert again.c.style == "radio" and again.c.title == "My title" and again.s.size == "8.5"
    again.reject(); d.reject()
    spin(app, .2)


def test_a_disc_image_goes_into_the_projects_exports(app, window, tmp_path):
    from lazy_mixtape_maker import project
    from lazy_mixtape_maker.gui.disc_window import DiscDialog
    p = tmp_path / "Proj"
    p.mkdir()
    project.set_current(p)
    d = DiscDialog(window, "bluray")
    assert Path(d.folder.text()) == p / project.EXPORTS and (p / project.EXPORTS).is_dir()
    d.reject()
    spin(app, .1)


@pytest.mark.parametrize("size, agree, asked, goes", [(1e9, True, False, True), (3.8e9, True, True, True), (9.3e9, True, True, True), (9.3e9, False, True, False)])
def test_the_warning_before_a_big_video(app, monkeypatch, tmp_path, size, agree, asked, goes):
    from lazy_mixtape_maker.gui import tasks
    from PySide6.QtWidgets import QMessageBox, QWidget
    shown, went = [], []

    class Win(QWidget):
        def run_task(self, title, fn, done, fail=None):
            done(fn(lambda *a: None, lambda: False))

    def go(self):
        shown.append(self.text() + "\n" + self.informativeText())
        self._pick = [b for b in self.buttons() if (self.buttonRole(b) == QMessageBox.ButtonRole.AcceptRole) == agree][0]
    monkeypatch.setattr(QMessageBox, "exec", go)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: self._pick)
    w = Win()
    vs = video.VideoSettings(width=1920, height=1080, fps=60)
    tasks.size_first(w, tmp_path / "Mix.mp4", 4 * 3600, vs, lambda cb, cancel: (size, {0: 1.0}), went.append)
    assert bool(shown) == asked and went == ([{0: 1.0}] if goes else [])
    if size > 9e9:
        assert "9.3 GB" in shown[0] and "3 parts" in shown[0] and "Mix - Part 1.mp4" in shown[0]
    went.clear()
    tasks.size_first(w, tmp_path / "Mix.mp4", 60, vs, None, went.append)         # a short one isn't even looked at
    assert went == [None]
