"""List the presets of the "Cream of the Crop" pack, for the MilkDrop browser:  python tools/make_milk_index.py <a checkout of the pack>

    git clone https://github.com/projectM-visualizer/presets-cream-of-the-crop

Writes lazy_mixtape_maker/assets/milkdrop/index.json.gz. The app downloads presets from exactly the commit that was listed."""
import gzip
import json
import subprocess
import sys
from pathlib import Path

root = Path(sys.argv[1])
commit = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
files = sorted((p.relative_to(root).as_posix() for p in root.rglob("*.milk") if not p.relative_to(root).parts[0].startswith("! ")), key=str.lower)
doc = {"repo": "projectM-visualizer/presets-cream-of-the-crop", "commit": commit, "files": files}
out = Path(__file__).resolve().parent.parent / "lazy_mixtape_maker" / "assets" / "milkdrop" / "index.json.gz"
out.write_bytes(gzip.compress(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
print(len(files), "presets,", out.stat().st_size, "bytes")
