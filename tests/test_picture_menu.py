"""The menus with pictures (effects, song transitions, video transitions), and nudging songs with the arrow keys."""
import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("LMM_AUDIO_BACKEND", "null")
sys.path.insert(0, str(Path(__file__).parent))
pytest.importorskip("PySide6")
from test_timeline_markers import win  # noqa: E402,F401

from lazy_mixtape_maker import effects, plan as planmod, transitions as vtr  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _picture(what, kind, at=None):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter

    from lazy_mixtape_maker.gui import picture_menu as pm
    im = QImage(150, 56, QImage.Format.Format_RGB32)
    im.fill(0)
    p = QPainter(im)
    pm.draw(p, QRectF(0, 0, 150, 56), what, kind, at)
    p.end()
    return bytes(im.constBits())


def test_every_choice_has_words_and_its_own_picture(app):
    from lazy_mixtape_maker.gui import picture_menu as pm
    want = {"fx": list(effects.EFFECT_TYPES), "tr": list(planmod.TRANSITION_TYPES), "video": vtr.KEYS + list(vtr.RANDOM_CHOICES)}
    for what, keys in want.items():
        got = pm.choices(what)
        assert sorted(k for k, *_ in got) == sorted(keys)
        assert all(name and desc for _k, name, desc, _tag in got)
        assert len({name for _k, name, *_ in got}) == len(got)
        blank = len(set(_picture(what, got[0][0])))
        assert blank > 8                                       # something is drawn, not one flat colour
        pics = {k: _picture(what, k) for k, *_ in got}
        same = [k for k in pics if list(pics.values()).count(pics[k]) > 1]
        assert set(same) <= {"cut", "cut_fx"}, same           # (a cut looks like a cut)
    assert _picture("fx", "echo", 0.2) != _picture("fx", "echo", 0.7)
    assert _picture("video", "wipe", 0.3) != _picture("video", "wipe", 0.6)


def test_the_open_menu_moves_the_picture_under_the_pointer(app):
    from lazy_mixtape_maker.gui.picture_menu import WIDE, PictureMenu
    for what in ("fx", "tr", "video"):
        m = PictureMenu(what)
        m.resize(180, 30)
        m.show()
        for _ in range(10):                                    # (windows of earlier tests finish closing: that would
            app.processEvents()                                # take the menu with it)
            time.sleep(0.02)
        assert m.moving() == -1
        m.setCurrentIndex(2)
        m.showPopup()
        for _ in range(6):
            app.processEvents()
            time.sleep(0.02)
        assert m.moving() == 2 and m.view().width() >= WIDE - 20    # wide enough for the words, whatever the panel is
        a = m.view().grab().toImage()
        time.sleep(0.4)
        app.processEvents()
        assert m.view().grab().toImage() != a
        m.hidePopup()
        app.processEvents()
        assert m.moving() == -1
        m.close()


def _key(tl, k, mods=None, held=False):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    tl.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k, mods or Qt.KeyboardModifier.NoModifier, "", held))


def test_arrow_keys_nudge_the_selected_song(win):              # noqa: F811
    from PySide6.QtCore import Qt
    L, R, shift = Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.KeyboardModifier.ShiftModifier
    _app, w = win
    tl, st = w.timeline, w.state

    def beats():
        return st.plan.transition_after(0).overlap_beats
    st.edit(lambda p, lib: planmod.set_transition(p, lib, 0, "eq_swap", 16))
    st.select(1)
    x0 = tl._rects()[1][1].left()
    _key(tl, R)
    assert beats() == 15 and tl._rects()[1][1].left() > x0 and "15 beats" in tl._readout
    shown = tl.grab().toImage()
    tl._readout = ""
    assert tl.grab().toImage() != shown                       # the box with the new length is really drawn
    _key(tl, L, shift)
    assert beats() == 19 and tl._rects()[1][1].left() < x0
    tl._hush()
    assert tl._readout == ""
    # a key held down is one undo step
    steps = len(st._undo)
    _key(tl, R)
    for _ in range(5):
        _key(tl, R, held=True)
    assert beats() == 13 and len(st._undo) == steps + 1
    st.undo()
    assert beats() == 19
    # it stops at "no overlap", and a hard cut can be nudged back into a blend
    for _ in range(8):
        _key(tl, R, shift)
    assert beats() == 0
    n = len(st._undo)
    _key(tl, R)
    assert beats() == 0 and len(st._undo) == n and "later" in tl._readout
    st.edit(lambda p, lib: planmod.set_transition(p, lib, 0, "cut", 0))
    _key(tl, L, shift)
    assert beats() == 4 and st.plan.transition_after(0).type == "crossfade"
    # the first song stays where it is
    st.select(0)
    n = len(st._undo)
    _key(tl, R)
    assert len(st._undo) == n and "first song" in tl._readout
