"""The window that shows a render: the tapes, the last act, stopping and failing."""
import threading
import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox  # noqa: E402

from lazy_mixtape_maker.gui import render_window as rw  # noqa: E402
from lazy_mixtape_maker.gui.tasks import TaskMixin  # noqa: E402


@pytest.fixture()
def app():
    return QApplication.instance() or QApplication([])


class Win(TaskMixin, QMainWindow):
    pass


def until(app, ok, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        if ok():
            return True
        time.sleep(.01)
    return False


def windows(w):
    return [d for d in w.findChildren(rw.RenderWindow) if d.isVisible()]


@pytest.mark.parametrize("tape", [rw.CASSETTE, rw.VHS, rw.BOTH])
@pytest.mark.parametrize("name", ["Friday Night Drive", "", "금요일 밤 夜のドライブ", "x" * 200, "one two three four five six seven eight nine ten eleven twelve thirteen"])
def test_every_moment_can_be_drawn(app, tape, name):
    d = rw.RenderWindow("Rendering…", tape, name)
    d.clock.stop()
    for f in (0, .2, .38, .7, 1):
        d.progress("rendering 1/3", f)
        d.shown = dict(zip("cv", d.work()))
        assert not d.grab().isNull()
    d.setFixedSize(rw.W, rw.STAGE)
    for i in range(0, 70, 3):
        d.show_from = time.monotonic() - i / 10
        assert not d.grab().isNull()
    d.done_with()


def test_the_pictures_are_there():
    for n in ("cassette", "cassette-scale", "cassette-hub", "pen", "vhs", "vhs-label", "vhs-cutouts", "vhs-spool", "sleeve", "sleeve-back"):
        assert (rw.assets() / "render" / f"{n}.png").is_file()
    assert (rw.assets() / "logo.png").is_file()


def test_the_name_fits_on_the_sleeve(app):
    assert rw.lines_for("Mix") == ["Mix"]
    assert " ".join(rw.lines_for("Friday Night Drive")) == "Friday Night Drive"
    assert 1 <= len(rw.lines_for("a very long name for a mixtape that goes on and on")) <= 3


def test_the_bar_never_runs_back_and_both_shares_the_work(app):
    d = rw.RenderWindow("Rendering…", rw.BOTH, "Mix")
    d.progress("mastering", .19)
    assert d.work() == pytest.approx((.5, 0)) and "19%" in d.windowTitle() and d.text == "Mastering"
    d.progress("x", .1)
    assert d.value == .19
    d.progress("x", 5)
    assert d.work() == (1, 1)
    d.done_with()


def test_a_render_ends_with_its_last_act_or_a_skip(app):
    w = Win(); w.show()
    got = []
    w.run_task("Exporting audio…", lambda cb, cancel: cb("rendering 1/1", .5) or "saved", got.append, tape=rw.CASSETTE, name="My mix")
    assert until(app, lambda: windows(w) and windows(w)[0].show_from is not None)
    d = windows(w)[0]
    assert not got and w.task is not None and d.button.text() == "Skip"
    assert until(app, lambda: d.height() == rw.STAGE)
    d.button.click()
    assert got == ["saved"] and w.task is None and not windows(w)
    t = time.time()
    w.run_task("Exporting audio…", lambda cb, cancel: "again", got.append, tape=rw.CASSETTE, name="My mix")
    assert until(app, lambda: len(got) == 2) and time.time() - t > 3 and not windows(w)
    w.close()


def test_stopping_and_failing(app, monkeypatch):
    w = Win(); w.show()
    said, got = [], []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[2]))
    going = threading.Event()

    def job(cb, cancel):
        going.set()
        while True:
            cb("rendering 1/9", .1)
            time.sleep(.01)
    for stop in ("button", "close", "esc"):
        going.clear()
        w.run_task("Rendering video…", job, got.append, tape=rw.VHS, name="Mix")
        assert until(app, lambda: going.is_set() and windows(w))
        d = windows(w)[0]
        {"button": d.button.click, "close": d.close, "esc": d.reject}[stop]()
        assert until(app, lambda: w.task is None) and not windows(w) and not got and not said

    def broken(cb, cancel):
        raise RuntimeError("the disk is full")
    w.run_task("Rendering video…", broken, got.append, tape=rw.VHS, name="Mix")
    assert until(app, lambda: said) and said == ["the disk is full"] and w.task is None and not windows(w) and not got
    w.close()
