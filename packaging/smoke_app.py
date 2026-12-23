"""Check a packaged app: analyse two made-up songs, mix them, save the mix, and open the window.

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
    print("SMOKE TEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
