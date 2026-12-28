"""Check the Windows installer: install over the settings of an older version, start the app, install once more over that,
and uninstall. The settings and visuals have to survive all of it.

    python packaging/smoke_installer.py <the Setup.exe>"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import winreg
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lazy_mixtape_maker import __version__, filetypes as ft  # noqa: E402

APP = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Lazy Mixtape Maker"
DATA = Path(os.environ["APPDATA"]) / "LazyMixtapeMaker"
EXE = APP / "LazyMixtapeMaker.exe"
MENU = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Lazy Mixtape Maker.lnk"
ok = True


def check(what, good, more=""):
    global ok
    ok = ok and bool(good)
    print("OK  " if good else "BAD ", what, more, flush=True)


def wait(what, seconds=60):
    end = time.time() + seconds
    while not what() and time.time() < end:
        time.sleep(0.3)
    return what()


def tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def opens(work: Path) -> tuple:
    """Start the installed app the way the Start menu does; the visuals it has, or "" when it doesn't open."""
    mark = work / "started.txt"
    mark.unlink(missing_ok=True)
    p = subprocess.Popen([str(EXE)], cwd=str(APP), env=dict(os.environ, LMM_SAY_STARTED=str(mark), LMM_NO_UPDATE_CHECK="1", LMM_AUDIO_BACKEND="null"))
    wait(mark.exists, 120)
    got = mark.read_text(encoding="utf-8") if mark.exists() else ""
    time.sleep(4)
    return got, p


def main(setup: str) -> int:
    work = Path(tempfile.mkdtemp(prefix="lmm_smoke_installer_"))
    # what an older, unzipped version left behind: settings, a shader of your own, one with its own folder, window settings
    shutil.rmtree(DATA, ignore_errors=True)
    from lazy_mixtape_maker.visuals import ShaderLibrary
    code = "void mainImage(out vec4 O, in vec2 F){ O = vec4(F / iResolution.xy, .5, 1.); }"
    ShaderLibrary().add("My own", code, check=False)
    (DATA / "shaders" / "Weather").mkdir(parents=True, exist_ok=True)
    (DATA / "shaders" / "Weather" / "rain.png").write_bytes(b"rain")
    (DATA / "preferences.json").write_text(json.dumps({"six_stems": True, "copy_songs": False, "skip_version": "V5.4"}), encoding="utf-8")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, r"Software\LazyMixtapeMaker\Lazy Mixtape Maker") as k:
        winreg.SetValueEx(k, "last_dir", 0, winreg.REG_SZ, "D:/Music")
    before = {n: b for n, b in tree(DATA).items() if n != "preferences.json"}

    def kept(when):
        now, p = tree(DATA), json.loads((DATA / "preferences.json").read_text(encoding="utf-8"))
        check(f"settings and visuals are there {when}", all(now.get(n) == b for n, b in before.items()) and p["six_stems"] is True
              and p["copy_songs"] is False and ft._get(r"Software\LazyMixtapeMaker\Lazy Mixtape Maker", "last_dir") == "D:/Music")

    def install(*more):
        t0 = time.time()
        r = subprocess.run([setup, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={work / 'log.txt'}", *more], timeout=1500)
        print(f"     setup took {time.time() - t0:.0f} s, exit code {r.returncode}")
        if r.returncode:
            print((work / "log.txt").read_text(encoding="utf-8", errors="replace")[-3000:])
        return r.returncode == 0
    check("it installs", install("/TASKS=desktopicon") and EXE.is_file(), f"{sum(1 for _ in APP.rglob('*'))} files")
    check("Start menu", MENU.is_file())
    check("desktop shortcut", any((Path(d) / "Lazy Mixtape Maker.lnk").is_file() for d in (Path.home() / "Desktop", ft._get(
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders", "Desktop") or ".")))
    check("files open with it", str(EXE).lower() in ft._get(rf"{ft.CLASSES}\LazyMixtapeMaker.lmm\shell\open\command").lower())
    check("in the list of apps", ft._get(ft.INSTALLED, "DisplayVersion") == __version__, ft._get(ft.INSTALLED, "DisplayName"))
    kept("after installing")
    got, p = opens(work)
    check("it opens", "Untitled" in got, got)
    kept("while it's open")
    p.kill(); p.wait()
    seen = subprocess.run([sys.executable, "-c", "from lazy_mixtape_maker.visuals import ShaderLibrary as L; print([s.name for s in L().all() if not s.builtin])"],
                          capture_output=True, text=True, cwd=str(Path(__file__).resolve().parent.parent)).stdout.strip()
    check("your own visual is in the library", "My own" in seen, seen)
    # an older version was there: what it had and the new one doesn't goes, your own files in the folder stay
    (APP / "_internal" / "left over.dll").write_text("x")
    (APP / "my mix.lmm").write_text("mine")
    ft._set(ft.INSTALLED, "DisplayVersion", "1.0")
    got, p = opens(work)
    check("an updated copy shows its version", wait(lambda: ft._get(ft.INSTALLED, "DisplayVersion") == __version__, 20))
    p.kill(); p.wait(); time.sleep(1)
    check("it installs over an older one", install() and EXE.is_file() and not (APP / "_internal" / "left over.dll").exists()
          and (APP / "my mix.lmm").is_file())
    kept("after installing again")
    (APP / "_internal" / "from an update.dll").write_text("x")
    (APP / "my mix.lmm").unlink()
    un = next(APP.glob("unins*.exe"))
    subprocess.run([str(un), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=900)
    check("it uninstalls completely", wait(lambda: not APP.exists(), 120), [str(x) for x in list(APP.rglob("*"))[:5]] if APP.exists() else "")
    check("no shortcuts or file types left", not MENU.exists() and not ft._get(rf"{ft.CLASSES}\.lmm") and not ft._get(ft.INSTALLED, "DisplayVersion"))
    kept("after uninstalling")
    print("INSTALLER TEST", "PASSED" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
