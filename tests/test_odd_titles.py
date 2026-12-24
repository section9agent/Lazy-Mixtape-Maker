"""Songs and videos whose titles have letters that Windows' own text encoding doesn't know."""
import os
import subprocess
import sys
import warnings

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from lazy_mixtape_maker import audio_io, studio  # noqa: E402

TITLE = "dreaming of you, but you\u2019re in a cathedral \u201d \u611b \u00cd \U0001f319"


@pytest.fixture()
def like_windows(monkeypatch):
    """What another program says is read as Western text there; what can't be read that way comes back as None."""
    real = subprocess.run

    def run(*a, **k):
        if k.get("text") and not k.get("encoding"):
            k.pop("text")
            r = real(*a, **k)
            for name in ("stdout", "stderr"):
                raw = getattr(r, name)
                try:
                    setattr(r, name, raw if raw is None else raw.decode("cp1252"))
                except UnicodeDecodeError:
                    setattr(r, name, None)
            return r
        return real(*a, **k)
    monkeypatch.setattr(subprocess, "run", run)


def test_a_video_with_an_odd_title_can_be_measured(tmp_path, like_windows):
    f = tmp_path / f"{TITLE}.mp4"
    subprocess.run([audio_io.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=96x160:d=2:r=10", "-f", "lavfi", "-i", "sine=d=2",
                    "-metadata", f"title={TITLE}", "-metadata", f"artist={TITLE}", str(f)], check=True)
    assert audio_io.video_size(f) == (96, 160)
    assert studio.probe_duration(f) == pytest.approx(2, abs=.2)
    from lazy_mixtape_maker.video import VideoSource, fit_filter
    assert "boxblur" in fit_filter(f, 160, 90, 30)                       # (it's upright: shown over a blurred copy)
    v = VideoSource(f, 160, 90, loop=True)
    assert v.frame_at(3.0) is not None and v.duration < 3
    v.close()


def test_a_file_that_is_no_video(tmp_path, like_windows):
    f = tmp_path / "x.mp4"
    f.write_bytes(b"nothing \x81\x9d")
    assert audio_io.video_size(f) is None and studio.probe_duration(f) == 0.0


KOREAN, JAPANESE, CHINESE = "불타오르네", "桜流し ヒカル", "月亮代表我的心"


def test_every_letter_gets_a_font_that_has_it():
    from PIL import Image, ImageDraw
    from lazy_mixtape_maker import lettering as L
    some = L.Lettering(30, bold=True)
    found = {k: next((b for b, _, i in v if L._open(b, 30, i)), None) for k, v in (("Korean", L._KOREAN), ("Japanese", L._JAPANESE), ("Chinese", L._CHINESE))}
    warnings.warn(f"fonts on this computer: {found}")                  # (shown at the end of the tests)
    for text, fonts in ((KOREAN, L._KOREAN), (JAPANESE, L._JAPANESE), (CHINESE, L._CHINESE)):
        if not any(L._open(b, 30, i) for b, _, i in fonts):            # (a bare test computer without such a font)
            continue
        for font, t in some._runs(f"abc {text} (MV)"):
            assert all(c.isspace() or L._has(font, c) for c in t), t
        assert some.width(text) > 60
    assert [t for _, t in some._runs("plain text")] == ["plain text"]
    apart = "\u1112\u1161\u11ab"                                       # macOS' spelling of 한
    assert some._runs(apart)[0][1] == "\ud55c"
    short = some.fit(KOREAN * 9, 200)
    assert short.endswith("…") and some.width(short) <= 200
    im = Image.new("L", (400, 60))
    some.draw(ImageDraw.Draw(im), (5, 5), f"A {KOREAN} \U0001f319 {JAPANESE}", 255)
    assert im.getbbox()


@pytest.mark.parametrize("text", [KOREAN, JAPANESE, CHINESE, "\U0001f319", "\u200d", TITLE])
def test_a_name_card_in_any_language(text):
    from lazy_mixtape_maker.video import make_card
    for artist, title in ((text, text), ("", text), (text, "")):
        c = make_card(artist, title, None, 720, 500)
        assert c.size[0] <= 502 and c.size[1] > 90
