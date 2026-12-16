"""Open a .gts in its own v380 GTS NX process, start Analysis > Perform, stop the solver once the deck is written,
close that GTS NX process. Touches only the process it starts and the solver whose command line names the file."""
import os, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
EXE = os.environ.get("GTSNX_EXE", r"C:\Program Files\MIDAS\GTS NX\NXGTmain.exe")
f = os.path.abspath(sys.argv[1]); stem = os.path.splitext(os.path.basename(f))[0]
p = subprocess.Popen([EXE, f], creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True, cwd=os.path.dirname(EXE))
os.makedirs(os.path.join(HERE, "imptest"), exist_ok=True)
open(os.path.join(HERE, "imptest", "pid.txt"), "w").write(str(p.pid))
time.sleep(10)
import gw
assert gw.PID == p.pid
def ps(cmd):
    return subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True).stdout.strip()
ok = False
try:
    t0, title = time.time(), None
    while time.time() - t0 < 180:
        if p.poll() is not None:
            print("process exited", p.returncode); break
        m = gw.main(); title = gw.text(m, 200) if m else None
        dl = [(gw.text(x, 100), [gw.text(k, 200) for k in gw.kids(x) if gw.cls(k) == "Static"]) for x in gw.dialogs()]
        if dl:
            print("DIALOG on open:", dl); break
        if title and stem in title:
            ok = True; break
        time.sleep(2)
    print("pid", p.pid, "title:", title, "after %.0f s" % (time.time() - t0))
    if ok:
        time.sleep(8)
        for L in gw.output_lines():
            for x in L[-6:]: print("OUT", x[:160])
        gw.command(32851)
        dlg = None
        for _ in range(150):
            time.sleep(0.2)
            ds = gw.dialogs()
            if ds: dlg = ds[0]; break
        print("dialog after Perform:", gw.text(dlg, 100) if dlg else None)
        if dlg and (gw.text(dlg, 100) or "").startswith("GTS NX Solver"):
            btn = [k for k in gw.kids(dlg) if gw.cls(k) == "Button" and gw.u.GetDlgCtrlID(k) == 1]
            gw.click(btn[0])
            spid = ""
            for _ in range(90):
                time.sleep(2)
                spid = ps("Get-CimInstance Win32_Process -Filter \"Name='MecSolver.exe'\" | Where-Object { $_.CommandLine -like '*%s*' } | Select-Object -First 1 -ExpandProperty ProcessId" % stem)
                if spid: break
            print("own solver pid:", spid)
            if spid:
                print(ps("(Get-CimInstance Win32_Process -Filter \"ProcessId=%s\").CommandLine" % spid))
                time.sleep(3)
                subprocess.run(["taskkill", "/PID", spid, "/F"], capture_output=True)
                print("stopped own solver (deck is written)")
        elif dlg:
            for k in gw.kids(dlg):
                t = gw.text(k, 300)
                if t: print("   ", gw.cls(k)[:16], repr(t))
finally:
    time.sleep(3)
    subprocess.run(["taskkill", "/PID", str(p.pid), "/F"], capture_output=True)
    print("closed own GTS NX instance", p.pid)
