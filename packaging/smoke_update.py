"""Check that the packaged app can replace an installed copy of itself (Windows and Linux), the way the update does it.

    python packaging/smoke_update.py <path to the packaged LazyMixtapeMaker program>

A changed copy is started as "the old version", the update's last step is set off, and the old app is closed. The
copy has to end up the same as the package and be running again, and no black console window may open on the way."""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lazy_mixtape_maker import updater  # noqa: E402

WIN = sys.platform == "win32"


def windows() -> dict:
    if not WIN:
        return {}
    import ctypes
    import ctypes.wintypes as w
    u, out = ctypes.windll.user32, {}

    @ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)
    def each(h, _):
        if u.IsWindowVisible(h):
            t, c, p = ctypes.create_unicode_buffer(200), ctypes.create_unicode_buffer(200), w.DWORD()
            u.GetWindowTextW(h, t, 200)
            u.GetClassNameW(h, c, 200)
            u.GetWindowThreadProcessId(h, ctypes.byref(p))
            out[h] = (p.value, c.value, t.value)
        return True
    u.EnumWindows(each, 0)
    return out


def running(exe: Path) -> list:
    out = []
    for p in psutil.process_iter(["exe"]):
        if p.info["exe"] and os.path.normcase(p.info["exe"]) == os.path.normcase(str(exe)):
            out.append(p)
    return out


def files(root: Path) -> dict:
    return {str(p.relative_to(root)): p.stat().st_size for p in root.rglob("*") if p.is_file()}


def main(app: str) -> int:
    package = Path(app).resolve().parent
    work = Path(tempfile.mkdtemp(prefix="lmm_smoke_update_")).resolve()
    new, old = work / "unpacked" / "new" / package.name, work / "installed" / package.name
    shutil.copytree(package, new, symlinks=True)
    shutil.copytree(package, old, symlinks=True)
    exe = old / Path(app).name
    changed = old / "_internal" / "assets" / "icon.png"
    want = changed.read_bytes()
    changed.write_bytes(b"old")
    (old / "my mix.lmm").write_text("mine", encoding="utf-8")
    if WIN:
        (old / "_internal" / "only in the old one.txt").write_text("x", encoding="utf-8")
    mark = work / "started.txt"
    os.environ.update(LMM_SAY_STARTED=str(mark), LMM_DATA_DIR=str(work / "data"), LMM_NO_UPDATE_CHECK="1", LMM_AUDIO_BACKEND="null")
    if not WIN:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    p = subprocess.Popen([str(exe)], cwd=str(old))
    t0 = time.time()
    while not mark.exists() and time.time() - t0 < 120:
        time.sleep(0.5)
    print("old version open:", mark.exists(), f"after {time.time() - t0:.0f} s")
    if not mark.exists():
        return 1
    mark.unlink()
    before = set(windows())
    _, cmd = updater.helper_script(new, old, p.pid, work / "unpacked")
    updater.launch_helper(cmd)
    time.sleep(3)
    early = changed.read_bytes() == b"old"                       # (nothing may happen while the app is open)
    if WIN:
        import ctypes
        for h, (pid, _, _) in windows().items():
            if pid == p.pid:
                ctypes.windll.user32.PostMessageW(h, 0x10, 0, 0)            # what the close button sends
    else:
        p.send_signal(signal.SIGTERM)
    t0, seen = time.time(), {}
    while time.time() - t0 < 600 and not mark.exists():
        p.poll()
        seen.update({h: w for h, w in windows().items() if h not in before})
        time.sleep(0.1)
    print("windows on the way:", list(seen.values()))
    print("new version open:", mark.exists(), f"after {time.time() - t0:.0f} s")
    time.sleep(3)
    a, b = files(old), files(new)
    extra, missing = sorted(set(a) - set(b)), sorted(set(b) - set(a))
    black = [w for w in seen.values() if "Console" in w[1] or "CASCADIA" in w[1]]
    print("left over:", extra[:10], "missing:", missing[:10], "console windows:", black, "waited for the app:", early)
    good = (mark.exists() and early and extra == ["my mix.lmm"] and not missing and changed.read_bytes() == want
            and not black and bool(running(exe)))
    for q in running(exe):
        q.kill()
    print("UPDATE TEST", "PASSED" if good else "FAILED")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
