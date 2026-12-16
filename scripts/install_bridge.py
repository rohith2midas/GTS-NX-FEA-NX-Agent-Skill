"""Install or remove the bridge script in a GTS NX install's SmartTools folder.

    python install_bridge.py install   ["<GTS NX install folder>"]
    python install_bridge.py uninstall ["<GTS NX install folder>"]
    python install_bridge.py status    ["<GTS NX install folder>"]

Install copies nx_bridge.js next to composer.html (the NX GeoTech start page) and adds one
<script> line to composer.html. The original page is kept as composer.html.before-bridge and
the edit is byte-exact (the page has mixed line endings, so do not edit it with a text tool).
Without a folder argument the install folder is taken from the running NXGTmain.exe.
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TAG = b'<script src="nx_bridge.js"></script>'
ANCHOR = re.compile(rb'<script src="nx_host\.js"></script>(\r?\n)')


def running_installs():
    cmd = ["powershell", "-NoProfile", "-Command",
           "Get-Process NXGTmain -ErrorAction SilentlyContinue | ForEach-Object { $_.Path }"]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    return sorted({str(Path(line.strip()).parent) for line in out.splitlines() if line.strip()})


def smarttools_dir(arg):
    if arg:
        root = Path(arg)
    else:
        found = running_installs()
        if len(found) != 1:
            sys.exit("Pass the GTS NX install folder: found %d running installs %s" % (len(found), found))
        root = Path(found[0])
    st = root if root.name.lower() == "smarttools" else root / "SmartTools"
    if not (st / "composer.html").exists():
        sys.exit(f"No composer.html in {st} - this build may not have the SmartTools pages.")
    return st


def status(st):
    page = (st / "composer.html").read_bytes()
    print("SmartTools folder :", st)
    print("bridge script     :", "present" if (st / "nx_bridge.js").exists() else "missing")
    print("page loads bridge :", "yes" if TAG in page else "no")
    print("backup of page    :", "present" if (st / "composer.html.before-bridge").exists() else "missing")


def install(st):
    page_path, backup = st / "composer.html", st / "composer.html.before-bridge"
    shutil.copyfile(HERE / "nx_bridge.js", st / "nx_bridge.js")
    page = page_path.read_bytes()
    if TAG not in page:
        m = ANCHOR.search(page)
        if not m:
            sys.exit("Could not find the nx_host.js script line in composer.html - not modified.")
        if not backup.exists():
            shutil.copyfile(page_path, backup)
        page_path.write_bytes(page[:m.end()] + TAG + m.group(1) + page[m.end():])
    status(st)
    print("Reopen Tools > NX GeoTech > 2D in GTS NX so the page reloads.")


def uninstall(st):
    page_path, backup = st / "composer.html", st / "composer.html.before-bridge"
    if backup.exists():
        shutil.copyfile(backup, page_path)
        backup.unlink()
    else:
        page = page_path.read_bytes()
        page_path.write_bytes(re.sub(re.escape(TAG) + rb"\r?\n", b"", page))
    js = st / "nx_bridge.js"
    if js.exists():
        js.unlink()
    status(st)


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    folder = smarttools_dir(sys.argv[2] if len(sys.argv) > 2 else None)
    {"install": install, "uninstall": uninstall, "status": status}.get(action, status)(folder)
