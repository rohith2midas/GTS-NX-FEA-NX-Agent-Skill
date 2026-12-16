"""Open a .gts in its own GTS NX process and leave it open. Writes that process id to imptest/pid.txt."""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
f = os.path.abspath(sys.argv[1])
p = subprocess.Popen([r"C:\Program Files\midas\GTS NX\NXGTmain.exe", f],
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True)
with open(os.path.join(HERE, "imptest", "pid.txt"), "w") as fh:
    fh.write(str(p.pid))
time.sleep(8)
import gw  # noqa: E402  (reads the pid file)

t0, title = time.time(), None
while time.time() - t0 < 120:
    if p.poll() is not None:
        print("process exited", p.returncode)
        break
    m = gw.main()
    title = gw.text(m, 200) if m else None
    dl = [(gw.text(x, 100), [gw.text(k, 200) for k in gw.kids(x) if gw.cls(k) == "Static"]) for x in gw.dialogs()]
    if dl:
        print("DIALOG", dl)
        break
    if title and os.path.splitext(os.path.basename(f))[0] in title:
        break
    time.sleep(2)
print("pid", p.pid, "title:", title, "after %.0f s" % (time.time() - t0))
time.sleep(6)
print("dialogs:", [gw.text(x, 100) for x in gw.dialogs()])
for L in gw.output_lines():
    for x in L[-8:]:
        print("OUT", x[:200])
