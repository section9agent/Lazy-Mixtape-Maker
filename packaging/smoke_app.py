"""Check a packaged app: analyse two made-up songs, mix them, save the mix, open the window, and make a DVD.

    python packaging/smoke_app.py <path to the packaged LazyMixtapeMaker program>

The tests run from the source; this makes sure that nothing the app loads along the way was left out of the package."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent.parent / "tests")]
import synth  # noqa: E402

BODY = [("intro", 4), ("verse", 8), ("chorus", 8), ("outro", 4)]


def disc(app: str, work: Path, env: dict) -> bool:
    """A DVD of a very short mix, with the program's own ffmpeg, menu pictures and lettering. (Where there's no OpenGL, as on
    GitHub's Windows computers, nothing can be drawn: there it's only checked that everything it needs is in the package.)"""
    small, iso = work / "small.lmm", work / "disc.iso"
    package = Path(app).resolve().parent.parent
    ffmpeg = [p for p in package.rglob("ffmpeg*") if p.is_file() and p.stat().st_size > 5e6]
    there = {kind: len({p.name for p in package.rglob(f"menus/{kind}")}) for kind in ("*.glsl", "fonts/*.ttf", "fonts/LICENSES.txt", "thumbs/*.jpg")}
    print("menu files:", there)
    window = len({p.name for p in package.rglob("assets/render/*") if p.suffix in (".png", ".ttf")}) + len({p.name for p in package.rglob("assets/logo.png")})
    print("render window files:", window)
    if window != 12:
        return False
    if not ffmpeg or min(there.values()) < 1 or there["thumbs/*.jpg"] < 50 or there["fonts/*.ttf"] < 50:
        print("disc: something was left out of the package; ffmpeg:", ffmpeg)
        return False
    can = subprocess.run([str(ffmpeg[0]), "-hide_banner", "-encoders"], capture_output=True, text=True).stdout.split()
    need = ["mpeg2video", "ac3", "pcm_dvd", "pcm_bluray", "libx264", "libx264rgb", "aac", "alac", "libmp3lame", "libvorbis", "libopus", "pcm_s16be", "pcm_s24be"]
    print("ffmpeg:", ffmpeg[0].name, "missing:", [n for n in need if n not in can])
    if any(n not in can for n in need):
        return False
    try:
        from lazy_mixtape_maker.visuals import make_context
        make_context().release()
    except Exception as e:  # noqa: BLE001
        print("disc: no OpenGL here, so it can't be tried:", str(e)[:200])
        return True
    # Short, because GitHub's Macs draw without a graphics card too, and take many times longer than a real one.
    songs = [work / "Short - one.wav", work / "Short - two.wav"]
    for f, bpm, root in zip(songs, (120, 124), (9, 4)):
        synth.make_song(f, bpm, root, True, structure=[("verse", 1), ("chorus", 3), ("outro", 1)], fmt="wav", tags={"title": f.stem[8:], "artist": "Short"})
    r = subprocess.run([app, "mix", *map(str, songs), "-o", str(work / "short.wav"), "--session", str(small), "--overlap-bars", "1"],
                       env=env, timeout=600, capture_output=True, text=True)
    if r.returncode or not small.exists():
        print("disc: the short mix failed:", (r.stdout or "")[-1000:], (r.stderr or "")[-2000:])
        return False
    s = json.loads(small.read_text(encoding="utf-8"))
    s.setdefault("extra", {})["video"] = {"width": 320, "height": 180, "fps": 30, "mode": "single", "single_shader": "builtin:plasma"}
    small.write_text(json.dumps(s), encoding="utf-8")
    t0 = time.time()
    menu = "covers" if sys.platform == "darwin" else "ink"        # (the covers are painted, which is quick anywhere)
    r = subprocess.run([app, "disc", str(small), "-o", str(iso), "--menu", menu, "--tv", "pal"], env=env, timeout=3000, capture_output=True, text=True)
    size = iso.stat().st_size if iso.exists() else 0
    said = (r.stdout or "") + (r.stderr or "")
    print("disc: exit code", r.returncode, f"after {time.time() - t0:.0f} s, {size / 1e6:.0f} MB", said[-1500:])
    return r.returncode == 0 and size > 1e7 and b"VIDEO_TS" in iso.open("rb").read(1 << 20)


def main(app: str) -> int:
    work = Path(tempfile.mkdtemp(prefix="lmm_smoke_"))
    songs = [work / "Smoke - one.wav", work / "Smoke - two.mp3"]
    synth.make_song(songs[0], 120, 9, True, structure=BODY, fmt="wav", tags={"title": "one", "artist": "Smoke"})
    synth.make_song(songs[1], 125, 2, True, structure=BODY, fmt="mp3", tags={"title": "two", "artist": "Smoke"})
    env = dict(os.environ, LMM_DATA_DIR=str(work / "data"), LMM_STRICT="1", LMM_NO_UPDATE_CHECK="1",
               QT_QPA_PLATFORM="offscreen", LMM_AUDIO_BACKEND="null")
    for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        env[k] = "http://127.0.0.1:9"                                 # (everything has to work offline)
    out, session, ok = work / "mix.flac", work / "mix.lmm", True
    t0 = time.time()
    r = subprocess.run([app, "mix", *map(str, songs), "-o", str(out), "--session", str(session), "--overlap-bars", "4",
                        "--transition-style", "eq_swap"], env=env, timeout=900, capture_output=True, text=True)
    print("mix: exit code", r.returncode, f"after {time.time() - t0:.0f} s")
    print((r.stdout or "")[-1500:], (r.stderr or "")[-3000:])
    if r.returncode or not out.exists() or not session.exists():
        ok = False
    else:
        y, sr = sf.read(str(out))
        bpm = sorted(round(a["bpm"]) for a in json.loads(session.read_text(encoding="utf-8"))["songs"])
        print(f"the mix: {len(y) / sr:.1f} s, level {np.sqrt(np.mean(y ** 2)):.3f}; tempos {bpm}")
        ok = bpm == [120, 125] and 70 < len(y) / sr < 110 and np.sqrt(np.mean(y ** 2)) > 0.03
    if ok:
        mark, t0 = work / "started.txt", time.time()
        p = subprocess.Popen([app, str(session)], env=dict(env, LMM_SAY_STARTED=str(mark)), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT)
        while not mark.exists() and p.poll() is None and time.time() - t0 < 120:
            time.sleep(0.5)
        time.sleep(1)
        ok = mark.exists() and p.poll() is None
        print("window:", repr(mark.read_text(encoding="utf-8")) if mark.exists() else f"didn't open (exit code {p.poll()})",
              f"after {time.time() - t0:.0f} s")
        p.kill()
        said = p.communicate()[0].decode(errors="replace")
        if not ok or "Traceback" in said:
            ok = False
            print(said[-3000:])
    if ok:
        package = Path(app).resolve().parent.parent
        parts = {n: len({p.name for p in package.rglob(f"milkdrop/{n}")}) for n in ("index.json.gz", "earlier.zip", "textures.zip", "featured/*/*.milk")}
        from lazy_mixtape_maker import milkdrop
        found = [p for ps in milkdrop.browse().values() for p in ps]
        ok = len(found) > 9000 and list(parts.values()) == [1, 1, 1, 20]
        print("MilkDrop:", parts, len(found), "to download", "" if ok else "- something was left out")
        try:
            print("one downloaded:", milkdrop.looks_like_preset(found[4321].read_text(errors="replace")))
        except OSError as e:
            print("one couldn't be downloaded:", e)               # (GitHub's fault, or this computer's: not the package's)
    if ok:
        ok = disc(app, work, env)
    print("SMOKE TEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
