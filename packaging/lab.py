import subprocess, time, os
from pathlib import Path
from PIL import ImageGrab
from pywinauto import Application, Desktop
Path("shots").mkdir(); n = [0]
p = subprocess.Popen([str(Path("artifacts-to-upload/Setup.exe").resolve())])
w = Desktop(backend="win32").window(title_re="Setup - .*", class_name="TWizardForm"); w.wait("visible", 60)
def shot():
    time.sleep(1.2); r = w.rectangle(); n[0] += 1; ImageGrab.grab((r.left, r.top, r.right, r.bottom)).save(f"shots/{n[0]}.png"); print("page", n[0], [c.window_text() for c in w.descendants(class_name="TNewButton") if c.is_visible()], flush=True)
def press(*names):
    for c in w.descendants(class_name="TNewButton"):
        if c.is_visible() and c.is_enabled() and c.window_text().replace("&", "") in names: c.click(); return True
shot(); press("Next"); shot(); press("Next"); shot(); press("Next"); shot(); t = time.time(); press("Install"); shot()
while time.time() - t < 900:
    if any(c.is_visible() and c.window_text().replace("&", "") == "Finish" for c in w.descendants(class_name="TNewButton")): break
    time.sleep(.5)
print("installed in", round(time.time() - t, 1), "s", flush=True); shot(); p.kill()
