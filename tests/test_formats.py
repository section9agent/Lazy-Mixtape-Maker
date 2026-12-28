"""Saving in other formats than WAV: what comes out, how the name is dealt with, and the window that asks."""
from pathlib import Path

import mutagen
import numpy as np
import pytest

from lazy_mixtape_maker import audio_io, formats

SR = audio_io.SR


def sound(seconds=3.0):
    t = np.arange(int(SR * seconds)) / SR
    return np.stack([.4 * np.sin(2 * np.pi * 440 * t), .4 * np.sin(2 * np.pi * 660 * t)]).astype(np.float32)


ALL = [(f.key, q.id) for f in formats.FORMATS for q in f.qualities]


def test_every_format_can_be_made_here():
    assert [f.key for f in formats.available()] == [f.key for f in formats.FORMATS]


@pytest.mark.parametrize("key,q", ALL)
def test_each_format_and_quality(tmp_path, key, q):
    f = formats.BY_KEY[key]
    quality = f.quality(q)
    x = sound()
    out = tmp_path / ("Mix 夜 vol. 2" + f.ext)
    audio_io.write_audio(out, x, metadata={"title": "Night 夜", "artist": "Lazy Mixtape Maker"}, quality=f"{key}:{q}")
    back = audio_io.decode(out)
    assert abs(back.shape[1] - x.shape[1]) < 3000                        # (a little silence at the ends of an mp3)
    n = min(back.shape[1], x.shape[1])
    a, b = back[0, :n], x[0, :n]
    if f.lossless:
        assert np.abs(a - b).max() < (3 / 32768 if quality.bits == 16 else 2 / 2 ** 23)
    else:
        spec = np.abs(np.fft.rfft(a[:SR]))
        assert abs(int(spec.argmax()) - 440) <= 1 and a.std() == pytest.approx(b.std(), rel=.05)
    info = mutagen.File(str(out)).info
    if key not in ("ogg", "opus"):
        assert info.sample_rate == SR
    if quality.bits and key != "opus":
        assert info.bits_per_sample == quality.bits
    if f.lossless and key == "alac":
        assert info.codec == "alac"
    if key in ("mp3", "m4a", "alac"):
        assert "Night 夜" in str(mutagen.File(str(out)).tags)


def test_the_size_that_is_promised_is_about_right(tmp_path):
    rng = np.random.default_rng(1)
    noise = np.cumsum(rng.normal(0, .02, (2, SR * 8)), axis=1)
    noise = (noise - noise.mean(1, keepdims=True)) * .1 + rng.normal(0, .05, noise.shape)
    for key, q in (("wav", "24"), ("aiff", "16"), ("mp3", "192"), ("m4a", "256")):
        f = formats.BY_KEY[key]
        out = tmp_path / f"x{f.ext}"
        audio_io.write_audio(out, noise.astype(np.float32), quality=f"{key}:{q}")
        assert out.stat().st_size == pytest.approx(f.quality(q).bytes_a_second * 8, rel=.2), key


def test_what_a_name_and_a_choice_mean():
    f = lambda *a: tuple(x if isinstance(x, str) else x for x in (formats.find(*a)[0].key, formats.find(*a)[1].id))  # noqa: E731
    assert f("a.wav") == ("wav", "24") and f("a.mp3") == ("mp3", "320") and f("a.FLAC") == ("flac", "24")
    assert f("a.m4a") == ("m4a", "256") and f("a.m4a", "alac") == ("alac", "24") and f("a.m4a", "alac:16") == ("alac", "16")
    assert f("a.mp3", "192") == ("mp3", "192") and f("a.aif") == ("aiff", "24") and f("a.mp3", "V0") == ("mp3", "v0")
    for bad in (("a.xyz",), ("a.mp3", "999"), ("a.wav", "mp3:320"), ("a",)):
        with pytest.raises(ValueError):
            formats.find(*bad)


def test_the_name_gets_the_right_ending():
    mp3, aiff = formats.BY_KEY["mp3"], formats.BY_KEY["aiff"]
    for typed, want in (("Mix.mp3", "Mix.mp3"), ("Mix", "Mix.mp3"), ("Mix vol. 2", "Mix vol. 2.mp3"), ("Mix.wav", "Mix.mp3"), ("Mix.MP3", "Mix.MP3")):
        assert formats.named(Path("d") / typed, mp3) == Path("d") / want
    assert formats.named("a.aif", aiff) == Path("a.aif")


def test_an_aiff_that_would_be_too_long_says_so(tmp_path):
    with pytest.raises(audio_io.AudioError, match="too long for an AIFF"):
        audio_io.Writer(tmp_path / "x.aiff", frames=8 * 3600 * SR)


@pytest.fixture()
def app(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("LMM_DATA", str(tmp_path / "data"))
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_the_window_remembers_and_names_the_file(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from lazy_mixtape_maker import prefs
    from lazy_mixtape_maker.gui import format_dialog as fd
    kept = {}
    monkeypatch.setattr(prefs, "get", lambda k: kept.get(k))
    monkeypatch.setattr(prefs, "set", lambda k, v: kept.__setitem__(k, v))
    d = fd.FormatDialog("Export", 3600)
    assert d.format.key == "wav" and d.quality().id == "24" and "952 MB" in d.size.text() or "1.0 GB" in d.size.text()
    d.radio["mp3"].setChecked(True)
    assert d.quality().id == "320" and d.size.text() == "About 144 MB"
    d.combo.setCurrentIndex(d.combo.findData("192"))
    assert d.size.text() == "About 86 MB"
    d.radio["flac"].setChecked(True); d.radio["mp3"].setChecked(True)
    assert d.quality().id == "192"
    d.accept()
    d = fd.FormatDialog("Export", 60)
    assert d.format.key == "mp3" and d.quality().id == "192"
    assert set(fd.FormatDialog("Export", 60, ("wav", "mp3")).radio) == {"wav", "mp3"}

    asked = []
    monkeypatch.setattr(fd.FormatDialog, "exec", lambda self: self.accept() or 1)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (asked.append(a[2:]), (str(tmp_path / "Party 1.5"), ""))[1])
    assert fd.ask_audio_file(None, "Export", tmp_path, "Mix") == (tmp_path / "Party 1.5.mp3", "mp3:192")
    assert asked[0] == (str(tmp_path / "Mix.mp3"), "MP3 (*.mp3)")
    (tmp_path / "Party 1.5.mp3").write_bytes(b"x")
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.No)
    assert fd.ask_audio_file(None, "Export", tmp_path, "Mix") is None
