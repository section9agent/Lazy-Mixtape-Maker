"""Preset repositories: links and zips the user adds to the MilkDrop browser. (The internet is played by a dict.)"""
import io
import json
import os
import time
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
from lazy_mixtape_maker import milk_repos as mr, milkdrop  # noqa: E402
from lazy_mixtape_maker.visuals import ShaderLibrary  # noqa: E402

PRESET = "[preset00]\nfRating=3.0\nfDecay=0.98\nzoom=1.01\nrot=0.02\nwave_r=0.5\nper_frame_1=zoom=zoom+0.01*sin(time);\n"
PIC = PRESET + "comp_1=`shader_body { ret = tex2D(sampler_owl, uv).xyz; }\n"


def make_zip(files: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in files.items():
            z.writestr(n, d)
    return b.getvalue()


class _Answer(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self.headers, self.url = {"Content-Length": str(len(data))}, url

    def geturl(self):
        return self.url


@pytest.fixture
def web(tmp_path, monkeypatch):
    """{address: what's there}; "asked": the addresses that were opened."""
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    pages = {"asked": []}

    def fake(url, timeout=0):
        pages["asked"].append(url)
        if url not in pages:
            raise mr.Missing("There's nothing at that link.")
        d = pages[url]
        if isinstance(d, Exception):
            raise d
        return _Answer(d if isinstance(d, bytes) else d.encode(), url)
    monkeypatch.setattr(mr, "_open", fake)
    milkdrop._zip.cache_clear()
    yield pages
    milkdrop._zip.cache_clear()


def names(repo):
    return [r[0] for r in repo["files"]]


def github(web, files, base="https://api.github.com/repos/ann/looks", sha="c0ffee"):
    web[f"{base}/commits/HEAD"] = web[f"{base}/commits/main"] = json.dumps({"sha": sha})
    web[f"{base}/git/trees/{sha}?recursive=1"] = json.dumps({"tree": [{"path": p, "type": "blob", "sha": f"v-{i}"} for i, p in enumerate(files)]})
    for p, d in files.items():
        web[f"https://raw.githubusercontent.com/ann/looks/{sha}/{mr.quote(p)}"] = d


def test_a_github_project(web, tmp_path):
    github(web, {"README.md": "hi", "sets/Fractal/Ann - one & two #3.milk": PIC, "sets/Dancer/Bob.milk": PRESET, "sets/owl.png": b"\x89PNG", "x.milk2": "2"})
    r = mr.build(mr.look("github.com/ann/looks"))
    assert r["name"] == "looks" and names(r) == ["Dancer/Bob.milk", "Fractal/Ann - one & two #3.milk"] and r["other"] == {".milk2": 1}
    assert [x["id"] for x in mr.all_repos()] == [r["id"]]
    b = mr.browse(mr.all_repos()[0])
    assert list(b) == ["Dancer", "Fractal"]
    p = b["Fractal"][0]
    assert not p.here() and p.read_text() == PIC and p.here()
    n = len(web["asked"])
    assert p.read_text() and len(web["asked"]) == n                    # (kept)
    lib = ShaderLibrary()
    sh = lib.add_milk(p)
    assert sh.category == "Fractal" and list(lib.milk_files(sh)) == ["owl.png"]      # its picture came along
    # only a folder of it
    r2 = mr.build(mr.look("https://github.com/ann/looks/tree/main/sets/Dancer"))
    assert names(r2) == ["Bob.milk"] and r2["name"] == "Dancer" and list(mr.browse(r2)) == ["Presets"]
    # a repository goes, what was added stays
    mr.remove(r["id"])
    assert [x["id"] for x in mr.all_repos()] == [r2["id"]] and not mr.folder(r["id"]).exists()
    assert ShaderLibrary().get(sh.id).source == PIC


def test_github_when_it_wont_list(web):
    web["https://api.github.com/repos/ann/looks/commits/main"] = OSError("busy")
    web["https://codeload.github.com/ann/looks/zip/main"] = make_zip({"looks-1/a/in.milk": PRESET, "looks-1/b/out.milk": PRESET})
    r = mr.build(mr.look("https://github.com/ann/looks/tree/main/a"))
    assert names(r) == ["in.milk"]
    with pytest.raises(OSError, match="no public GitHub"):
        mr.look("https://github.com/ann/nope")


def test_a_folder_listing_and_a_page_with_zips(web):
    web["https://x.org/m/"] = ('<title>Index of /m</title><a href="?C=N">Name</a><a href="../">up</a><a href="/elsewhere/">no</a>'
                               '<a href="sub/">sub</a><a href="a%20b.milk">a</a><a href="mailto:me">me</a><a href="javascript:x()">j</a>')
    web["https://x.org/m/sub/"] = '<a href="../">up</a><a href="c d.milk">c</a><a href="sub/">same again</a>'
    web["https://x.org/m/a%20b.milk"] = web["https://x.org/m/sub/c%20d.milk"] = PRESET
    r = mr.build(mr.look("https://x.org/m/"))
    assert names(r) == ["a b.milk", "sub/c d.milk"] and "https://x.org/elsewhere/" not in web["asked"]
    assert all(p.read_text() == PRESET for ps in mr.browse(r).values() for p in ps)
    # zips: only the ones that were ticked are downloaded
    web["https://y.org/p"] = "<html><title> My  presets </title><a href='/z/one.zip'>1</a><a href='https://cdn.net/two.zip?dl=1'>2</a>"
    web["https://y.org/z/one.zip"] = make_zip({"A/1.milk": PRESET, "B/2.milk": PRESET})
    f = mr.look("https://y.org/p")
    assert [z[0] for z in f.zips] == ["z/one.zip", "two.zip"] and f.name == "My presets"
    r = mr.build(f, f.zips[:1])
    assert names(r) == ["A/1.milk", "B/2.milk"] and "https://cdn.net/two.zip?dl=1" not in web["asked"]
    # looked at again: the same zip, with one more in it
    web["https://y.org/z/one.zip"] = make_zip({"A/1.milk": PRESET, "B/2.milk": PRESET, "B/3.milk": PRESET})
    again = mr.update(r)
    assert again["id"] == r["id"] and len(names(again)) == 3 and "https://cdn.net/two.zip?dl=1" not in web["asked"]


def test_archive_org_and_gitlab(web):
    web["https://archive.org/metadata/packs"] = json.dumps({"metadata": {"title": "Old packs"}, "files": [
        {"name": "a.milk", "source": "original"}, {"name": "big.zip", "source": "original"}, {"name": "a_thumb.jpg", "source": "derivative"}]})
    f = mr.look("https://archive.org/details/packs")
    assert (f.name, len(f.files), f.zips, f.pics) == ("Old packs", 1, [["big.zip", "https://archive.org/download/packs/big.zip"]], [])
    f = mr.look("https://gitlab.com/g/sub/looks/-/tree/main")
    assert f.zips == [["looks.zip", "https://gitlab.com/g/sub/looks/-/archive/HEAD/looks-HEAD.zip"]]


def test_a_zip_from_a_stranger(web, tmp_path):
    inner = make_zip({"deep.milk": PRESET})
    z = tmp_path / "My presets.zip"
    z.write_bytes(make_zip({"p/../../../evil.milk": PRESET, "p\\win\\w.milk": PRESET, "/abs.milk": PRESET, "p/run.exe": b"MZ", "p/more.zip": inner,
                            "__MACOSX/p/._a.milk": b"x", "p/A.milk": PRESET, "p/a.MILK": PRESET, "p/huge.milk": b"x" * (mr.MAX_MILK + 1),
                            "p/owl.png": b"\x89PNG", "p/pic.milk": PIC, "p/three.milk3": "3"}))
    r = mr.build(mr.look(str(z)))
    home = mr.folder(r["id"])
    assert r["name"] == "My presets" and sorted(names(r)) == sorted(
        ["p/evil.milk", "p/win/w.milk", "abs.milk", "p/more/deep.milk", "p/A.milk", "p/pic.milk"])
    with zipfile.ZipFile(home / "pack.zip") as k:
        assert not any(n.endswith((".exe", ".zip")) or n.startswith("/") or ".." in n for n in k.namelist())
    assert sorted(p.name for p in home.iterdir()) == ["pack.zip", "repo.json"] and not list(tmp_path.rglob("evil*"))
    z.unlink()                                                         # (the zip itself isn't needed any more)
    p = next(p for ps in mr.browse(r).values() for p in ps if p.name == "pic.milk")
    assert p.here() and p.read_text() == PIC and p.pictures(PIC)["owl.png"].read_bytes() == b"\x89PNG"
    with pytest.raises(milkdrop.MilkError, match="no such file"):
        mr.update(r)
    assert len(mr.all_repos()) == 1                                    # still there after that


def test_what_cant_be_added_says_why(web, tmp_path):
    web["https://x.org/three"] = "<html><a href=a.milk2>a</a><a href=b.milk3>b</a>"
    web["https://x.org/rar"] = "<html><a href=a.rar>a</a>"
    web["https://x.org/r"] = b"Rar!\x1a\x07" + b"0" * 50
    web["https://x.org/none"] = "<html>Sign in"
    web["https://x.org/bad.zip"] = b"PK\x03\x04 nonsense"
    web["https://x.org/empty.zip"] = make_zip({"readme.txt": "hi"})
    for link, why in (("https://x.org/three", "MilkDrop 3"), ("https://x.org/rar", "RAR"), ("https://x.org/r", "RAR"), ("https://x.org/none", "No .milk"),
                      ("https://x.org/bad.zip", "damaged"), ("https://x.org/empty.zip", "No .milk"), ("https://x.org/404", "nothing at"),
                      ("", "first"), ("file:///etc/passwd", "web link"), (str(tmp_path / "gone.zip"), "no such file")):
        with pytest.raises((OSError, milkdrop.MilkError), match=why):
            mr.build(mr.look(link))
    assert mr.all_repos() == [] and not list((milkdrop._own() / "repos").glob("*"))


def test_cancelling_leaves_nothing(web):
    web["https://x.org/a.zip"] = make_zip({"a.milk": PRESET})
    f = mr.look("https://x.org/a.zip")
    with pytest.raises(milkdrop.MilkError, match="Cancelled"):
        mr.build(f, None, None, lambda: True)
    assert not list((milkdrop._own() / "repos").glob("*"))


def test_in_the_browser(web, monkeypatch, tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QMessageBox

    from lazy_mixtape_maker.gui import milk_browser as mb
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(milkdrop, "available", lambda: False)          # (no pictures here: only the lists and buttons)
    monkeypatch.delenv("LMM_MILKDROP_PACK", raising=False)
    github(web, {"Supernova/Ann - boom.milk": PRESET, "Hypnotic/Bob - slow.milk": PRESET + "// b\n", "new.milk3": "3"})
    web["https://y.org/p"] = "<a href=one.zip>1</a><a href=two.zip>2</a>"
    web["https://y.org/two.zip"] = make_zip({"Ann - boom.milk": PRESET + "// other\n"})
    lib = ShaderLibrary()
    b = mb.MilkBrowser(lib)
    b.show()

    def until(ok):
        for _ in range(300):
            app.processEvents()
            if ok():
                return True
            time.sleep(.02)
        return False
    assert b.repo() is None and b.b_drop.isHidden() and "Cream of the Crop" in b.head.text()
    big = b.model.rowCount()
    b.look_at("https://github.com/ann/looks")
    assert until(lambda: b.source.count() == 2 and b.task is None)
    assert b.repo()["name"] == "looks" and b.model.rowCount() == 2 and "MilkDrop 3" in b.status.text() and not b.b_drop.isHidden() and b.b_pack.isHidden()
    b.search.setText("boom")
    b.refill()
    b.items.setCurrentIndex(b.model.index(0))
    b.add_selected()
    assert until(lambda: b.added)
    assert (b.added[0].name, b.added[0].category, b.added[0].energy) == ("Ann - boom", "Supernova", "high")
    b.search.clear()
    # a page with two zips asks which
    asked = []

    def tick(d):
        asked.append(len(d.ticks))
        assert not d.b_ok.isEnabled()
        d.ticks[1].setChecked(True)
        assert d.b_ok.isEnabled()
        return True
    monkeypatch.setattr(mb.PickZips, "exec", tick)
    b.look_at("https://y.org/p")
    assert until(lambda: b.source.count() == 3 and b.task is None)
    assert asked == [2] and b.model.rowCount() == 1
    # presets with the same name in two places aren't mixed up
    a, c = (next(p for ps in mr.browse(r).values() for p in ps if "boom" in p.name) for r in mr.all_repos())
    assert a != c
    # nothing new; then something new
    b.source.setCurrentIndex(b.source.findText("looks", mb.Qt.MatchFlag.MatchStartsWith))
    b.check_repo()
    assert until(lambda: b.task is None and "Nothing new" in b.status.text())
    github(web, {"Supernova/Ann - boom.milk": PRESET, "Hypnotic/Bob - slow.milk": PRESET, "Hypnotic/Cy.milk": PRESET}, sha="beef")
    b.check_repo()
    assert until(lambda: b.task is None and "1 new" in b.status.text()) and b.model.rowCount() == 3
    # a link that's no good leaves everything as it was
    said = []
    monkeypatch.setattr(mb.QMessageBox, "warning", lambda *a: said.append(a[2]))
    b.look_at("https://y.org/nope")
    assert until(lambda: said) and "nothing at" in said[0] and b.source.count() == 3
    monkeypatch.setattr(mb.QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    b.drop_repo()
    assert b.source.count() == 2 and b.repo() is None and b.model.rowCount() == big and lib.get(b.added[0].id) is not None
    b.done(0)


def test_the_dialog(web):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from lazy_mixtape_maker.gui.milk_browser import AddRepository
    QApplication.instance() or QApplication([])
    d = AddRepository()
    assert not d.b_ok.isEnabled()
    d.link.setText(" https://x.org ")
    assert d.b_ok.isEnabled()
    d.close()
    assert Path(mr.folder("x")).parent.name == "repos"
