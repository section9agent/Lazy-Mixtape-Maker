"""About window and the update system (no real network: GitHub is faked)."""
import io
import json
import os
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")

from lazy_mixtape_maker import updater  # noqa: E402


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("LMM_DATA_DIR", str(tmp_path / "data"))
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def release(tag="build-50", published="2026-11-10T10:00:00Z", draft=False, assets=None):
    names = assets if assets is not None else ["LazyMixtapeMaker-Windows.zip", "LazyMixtapeMaker-macOS.zip", "LazyMixtapeMaker-Linux.tar.gz"]
    return {"tag_name": tag, "name": f"Lazy Mixtape Maker {tag}", "body": "notes", "published_at": published, "draft": draft,
            "html_url": "https://github.com/x/y/releases/tag/" + tag,
            "assets": [{"name": n, "size": 3, "browser_download_url": "https://github.com/x/y/releases/download/%s/%s" % (tag, n)} for n in names]}


class Resp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def test_version_comparison():
    n = updater.is_newer
    assert n("build-41", "", "build-40", "") and not n("build-40", "", "build-40", "") and not n("build-39", "", "build-40", "")
    assert n("v1.2.0", "", "v1.1.9", "") and not n("v1.0.0", "", "v1.1.0", "")
    assert n("v1.0.0", "2026-11-10T10:00:00Z", "build-40", "2026-11-01T10:00:00Z")      # mixed: by date
    assert not n("v1.0.0", "2026-11-01T10:00:30Z", "build-40", "2026-11-01T10:00:00Z")   # its own release, minutes later
    assert not n("build-99", "2026-11-10T10:00:00Z", "dev", "")                          # source runs don't nag
    # renumbered versions: V5.4 was published before this 2.0.0 build was made, so it is not an update ...
    assert not n("V5.4", "2026-11-10T00:26:33Z", "v2.0.0", "2026-11-19T03:18:42Z")
    # ... but a higher number published after it is
    assert n("v2.0.1", "2026-11-25T10:00:00Z", "v2.0.0", "2026-11-19T03:18:42Z")
    assert n("v2.1.0", "", "v2.0.0", "")


def test_release_parsing_and_check(monkeypatch):
    up = updater.parse_release(release())
    assert up.tag == "build-50" and up.asset_name == updater.platform_asset_name() and up.asset_url.startswith("https://")
    assert updater.parse_release(release(draft=True)) is None
    assert updater.parse_release(release(assets=[])).asset_url == ""
    monkeypatch.setattr(updater, "current", lambda: ("build-40", "2026-11-01T10:00:00Z"))
    assert updater.check(lambda url: Resp(json.dumps(release("build-50")).encode())).tag == "build-50"
    assert updater.check(lambda url: Resp(json.dumps(release("build-40")).encode())) is None

    def offline(url):
        raise OSError("no network")
    with pytest.raises(updater.UpdateError):
        updater.check(offline)


def test_only_github_https_is_used():
    for bad in ("http://github.com/x", "https://evil.example.com/x", "https://github.com.evil.com/x"):
        with pytest.raises(updater.UpdateError):
            updater._check_url(bad)
    updater._check_url("https://github.com/x/y")
    updater._check_url("https://objects.githubusercontent.com/z")


def test_download_extract_and_helper(tmp_path, monkeypatch):
    # a fake release archive for this system
    if sys.platform == "win32" or sys.platform == "darwin":
        arc_bytes = io.BytesIO()
        with zipfile.ZipFile(arc_bytes, "w") as z:
            z.writestr("Lazy Mixtape Maker.app/Contents/x" if sys.platform == "darwin" else "LazyMixtapeMaker/LazyMixtapeMaker.exe", "new")
    else:
        arc_bytes = io.BytesIO()
        with tarfile.open(fileobj=arc_bytes, mode="w:gz") as t:
            data = b"#!/bin/sh\n"
            ti = tarfile.TarInfo("LazyMixtapeMaker/LazyMixtapeMaker"); ti.size = len(data); ti.mode = 0o755
            t.addfile(ti, io.BytesIO(data))
    payload = arc_bytes.getvalue()
    up = updater.parse_release(release())
    up.size = len(payload)
    seen = []

    def opener(url, timeout=0):
        return Resp(payload)
    f = updater.download(up, tmp_path / "dl", lambda d, t: seen.append(d), opener=opener)
    assert f.read_bytes() == payload and seen[-1] == len(payload)
    root = updater.extract(f, tmp_path / "ex")
    assert root.exists()
    script, cmd = updater.helper_script(root, tmp_path / "installed", 4242, tmp_path / "w")
    text = " ".join(cmd) if sys.platform == "win32" else script.read_text()
    assert "4242" in text and str(tmp_path / "installed") in text
    up.size = len(payload) + 5
    with pytest.raises(updater.UpdateError):
        updater.download(up, tmp_path / "dl2", opener=opener)


def test_unsafe_archives_are_refused(tmp_path):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as zz:
        zz.writestr("../evil.txt", "x")
    with pytest.raises(updater.UpdateError):
        updater.extract(z, tmp_path / "o")
    t = tmp_path / "bad.tar.gz"
    with tarfile.open(t, "w:gz") as tt:
        ti = tarfile.TarInfo("../evil"); ti.size = 1
        tt.addfile(ti, io.BytesIO(b"x"))
    with pytest.raises(updater.UpdateError):
        updater.extract(t, tmp_path / "o2")


def test_off_switch(app, monkeypatch):
    monkeypatch.delenv("LMM_NO_UPDATE_CHECK", raising=False)
    monkeypatch.setattr(updater, "current", lambda: ("build-40", ""))
    assert updater.enabled() and updater.due()
    updater.set_enabled(False)
    assert not updater.enabled() and not updater.due()
    updater.set_enabled(True)
    updater.mark_checked()
    assert not updater.due()                      # just checked
    updater.skip("build-50")
    assert updater.skipped("build-50") and not updater.skipped("build-51")


def test_about_window_and_menu(app, tmp_path, monkeypatch):
    from lazy_mixtape_maker.gui import about
    from lazy_mixtape_maker.gui.main_window import MainWindow
    d = about.AboutDialog(None, None, lambda: None)
    html = d.credits.toPlainText()
    for name in ("librosa", "Qt / PySide6", "ModernGL", "FFmpeg", "Shadertoy", "Mutagen"):
        assert name in html
    assert "Claude" in about.AUTHORS and "Emmanuel Hoachlander" in about.AUTHORS
    from PySide6.QtWidgets import QLabel
    assert d.findChild(QLabel, "motto").text() == "YOU CAN'T REPLACE A REAL DJ"       # under the credits
    assert "section9agent%40hotmail.com" in about.DONATE_URL and about.DONATE_URL.startswith("https://www.paypal.com/donate")
    assert d.auto.isChecked()
    d.auto.setChecked(False)
    assert not updater.enabled()
    w = MainWindow()
    titles = [a.text() for a in w.menuBar().actions()]
    assert "&Help" in titles
    help_menu = next(a for a in w.menuBar().actions() if a.text() == "&Help").menu()
    assert [a.text() for a in help_menu.actions() if a.text()] == ["Check for updates…", "Check for updates automatically", "About Lazy Mixtape Maker…"]
    assert not w.a_auto_update.isChecked()       # follows the saved choice
    w.a_auto_update.trigger()                     # ticking it in the menu saves the choice
    assert updater.enabled()
    w.a_auto_update.trigger()
    assert not updater.enabled()
    w.state.dirty = False
    w.close()


def test_update_keeps_the_kind_of_download(monkeypatch):
    from lazy_mixtape_maker import _buildinfo
    assert "-Stems" in updater.platform_asset_name("stems") and "-Stems" not in updater.platform_asset_name("")
    monkeypatch.setattr(_buildinfo, "VARIANT", "stems", raising=False)
    up = updater.parse_release(release(assets=[updater.platform_asset_name(""), updater.platform_asset_name("stems")]))
    assert up.asset_name == updater.platform_asset_name("stems")
    monkeypatch.setattr(_buildinfo, "VARIANT", "", raising=False)
    up = updater.parse_release(release(assets=[updater.platform_asset_name(""), updater.platform_asset_name("stems")]))
    assert up.asset_name == updater.platform_asset_name("")


def test_version_is_the_same_everywhere():
    import re
    from lazy_mixtape_maker import __version__
    root = Path(__file__).resolve().parent.parent
    assert re.search(r'^version = "([^"]+)"', (root / "pyproject.toml").read_text(), re.M).group(1) == __version__
    nums = [int(x) for x in __version__.split(".")]
    assert updater.parse_tag("v" + __version__) == ("v", tuple((nums + [0, 0])[:3]))
    assert updater.is_newer("v" + __version__, "", "V5.4", "")             # 6.0 follows the published 5.4


def _tree(root: Path) -> dict:
    return {str(p.relative_to(root)).replace(os.sep, "/"): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


def _versions(tmp_path):
    from lazy_mixtape_maker.finish_update import EXE
    new, target = tmp_path / "new", tmp_path / "installed"
    for root, word in ((new, "new"), (target, "old")):
        (root / "_internal" / "sub").mkdir(parents=True)
        (root / EXE).write_text(word)
        (root / "_internal" / "a.txt").write_text(word)
        (root / "_internal" / "sub" / "b.txt").write_text(word)
    (target / "_internal" / "gone.txt").write_text("only in the old version")
    (target / "my mix.lmm").write_text("mine")
    return new, target


def test_update_swaps_everything_and_keeps_own_files(tmp_path):
    from lazy_mixtape_maker.finish_update import swap
    new, target = _versions(tmp_path)
    seen = []
    swap(new, target, lambda i, n: seen.append((i, n)))
    assert _tree(target) == {**_tree(new), "my mix.lmm": "mine"} and seen[-1] == (3, 3)


def test_update_that_fails_leaves_the_old_version(tmp_path, monkeypatch):
    from lazy_mixtape_maker import finish_update as fu
    new, target = _versions(tmp_path)
    before = _tree(target)
    real = os.rename

    def stuck(a, b):
        if str(b).endswith("_internal" + fu.OLD):
            raise PermissionError("in use")
        real(a, b)
    for name in ("first", "second"):
        # (whichever of the two is moved first, the other one has to be put back)
        monkeypatch.setattr(os, "rename", stuck if name == "first" else
                            lambda a, b: (_ for _ in ()).throw(PermissionError("in use")) if str(b).endswith(fu.EXE + fu.OLD) else real(a, b))
        with pytest.raises(OSError):
            fu.swap(new, target, patience=0)
        assert _tree(target) == before
    monkeypatch.setattr(os, "rename", real)
    with pytest.raises(fu.Cancelled):
        fu.swap(new, target, cancel=lambda: True)
    assert _tree(target) == before
    # one that was cut off between the two renames is put right by the next
    real(target / "_internal", target / ("_internal" + fu.OLD))
    fu.swap(new, target)
    assert _tree(target) == {**_tree(new), "my mix.lmm": "mine"}


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows locks files that are in use")
def test_update_with_a_file_in_use(tmp_path):
    from lazy_mixtape_maker.finish_update import swap
    new, target = _versions(tmp_path)
    before = _tree(target)
    with open(target / "_internal" / "a.txt"):
        with pytest.raises(OSError):
            swap(new, target, patience=0.5)
    assert _tree(target) == before


def test_waiting_for_the_app_to_close():
    import subprocess
    from lazy_mixtape_maker.finish_update import wait_gone
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    assert not wait_gone(p.pid, 0.3)
    p.kill()
    p.wait()
    assert wait_gone(p.pid, 5)


def test_old_update_folders_are_cleared(tmp_path, monkeypatch):
    import tempfile
    from lazy_mixtape_maker import finish_update as fu
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    done, busy, old, other = (tmp_path / n for n in ("lmm_update_a", "lmm_update_b", "lmm_update_c", "something"))
    for d in (done, busy, old, other):
        (d / "new").mkdir(parents=True)
    (done / fu.DONE).write_text("")
    os.utime(old, (1e9, 1e9))
    os.utime(other, (1e9, 1e9))
    fu.clean_up()
    assert [d.exists() for d in (done, busy, old, other)] == [False, True, False, True]


def test_install_from_the_window(app, tmp_path, monkeypatch):
    """Download, unpack, hand over to the last step, close - with the progress window open until the end."""
    import time

    from PySide6.QtWidgets import QWidget

    from lazy_mixtape_maker.gui import update_ui
    exe = "LazyMixtapeMaker.exe" if sys.platform == "win32" else "LazyMixtapeMaker"
    arc = tmp_path / "LazyMixtapeMaker.zip"
    with zipfile.ZipFile(arc, "w") as z:
        z.writestr("LazyMixtapeMaker/" + exe, "new")
        for i in range(50):
            z.writestr(f"LazyMixtapeMaker/_internal/{i}.txt", "x")
    ran, said, closed = [], [], []
    monkeypatch.setattr(updater, "download", lambda up, work, progress, cancel: (progress(5, 5), arc)[1])
    monkeypatch.setattr(updater, "install_target", lambda: tmp_path / "installed")
    monkeypatch.setattr(updater, "launch_helper", ran.append)
    monkeypatch.setattr(update_ui.shutil, "which", lambda n: None, raising=False)

    class Win(update_ui.UpdateMixin, QWidget):
        state = type("S", (), {"dirty": True})()

        def _maybe_save(self):
            return True

        def _show_unpacking(self, dlg, d, t):
            super()._show_unpacking(dlg, d, t)
            said.append((dlg.labelText(), dlg.isVisible()))

        def closeEvent(self, ev):
            closed.append(True)
    w = Win()
    w.show()
    w.install_update(updater.parse_release(release()))
    end = time.time() + 20
    while not closed and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    w._upd_install.wait(5000)
    assert closed and len(ran) == 1 and said and all(s == ("Unpacking the update…", True) for s in said)
    assert str(tmp_path / "installed") in " ".join(ran[0]) or Path(ran[0][-1]).exists()
