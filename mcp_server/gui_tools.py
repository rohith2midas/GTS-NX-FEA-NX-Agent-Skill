"""Window-message automation of one MIDAS GTS NX (NXGTmain.exe) or MIDAS FEA NX (FEAmain.exe) process, chosen by PID.
Nothing here moves the pointer or takes keyboard focus: commands are posted to the main window and dialogs are filled
through their own controls. Every function refuses a pid that is not a running NXGTmain.exe or FEAmain.exe process and
refuses to act while a dialog is open."""
import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import tempfile
import time

u = ctypes.windll.user32
g = ctypes.windll.gdi32
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
u.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, ctypes.c_void_p]
u.SendMessageW.restype = ctypes.c_ssize_t
u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
u.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
u.GetDlgCtrlID.argtypes = [wt.HWND]
u.GetParent.argtypes = [wt.HWND]
u.GetParent.restype = wt.HWND
u.IsWindowVisible.argtypes = [wt.HWND]
u.GetWindowDC.restype = wt.HDC
u.GetWindowDC.argtypes = [wt.HWND]
u.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
g.CreateCompatibleDC.restype = wt.HDC
g.CreateCompatibleDC.argtypes = [wt.HDC]
g.CreateCompatibleBitmap.restype = wt.HBITMAP
g.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
g.SelectObject.restype = wt.HGDIOBJ
g.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
g.DeleteObject.argtypes = [wt.HGDIOBJ]
g.DeleteDC.argtypes = [wt.HDC]

ID_FILE_OPEN, ID_FILE_SAVE, ID_FILE_SAVE_AS, ID_PERFORM = 57601, 57603, 57604, 32851
WM_COMMAND, WM_SETTEXT, BM_CLICK, EN_CHANGE = 0x0111, 0x000C, 0x00F5, 0x0300


class GuiError(RuntimeError):
    pass


def _ps(cmd):
    return subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True).stdout


def processes(product="all"):
    """[{pid, title, exe, product}] for running NXGTmain.exe (gts-nx) and/or FEAmain.exe (fea-nx)."""
    targets = []
    if product in ("all", "gts-nx", "gts"):
        targets.append(("NXGTmain", "gts-nx"))
    if product in ("all", "fea-nx", "fea"):
        targets.append(("FEAmain", "fea-nx"))
    rows = []
    for proc_name, prod_tag in targets:
        out = _ps(f"Get-Process {proc_name} -ErrorAction SilentlyContinue | ForEach-Object {{ \"$($_.Id)`t$($_.MainWindowTitle)`t$($_.Path)\" }}")
        for line in out.splitlines():
            p = line.split("\t")
            if len(p) == 3 and p[0].strip().isdigit():
                rows.append({"pid": int(p[0]), "title": p[1], "exe": p[2], "product": prod_tag})
    return rows


def solvers(match=""):
    out = _ps("Get-CimInstance Win32_Process -Filter \"Name='MecSolver.exe'\" | ForEach-Object { \"$($_.ProcessId)`t$($_.CommandLine)\" }")
    rows = []
    for line in out.splitlines():
        p = line.split("\t", 1)
        if len(p) == 2 and p[0].strip().isdigit() and match.lower() in p[1].lower():
            rows.append({"pid": int(p[0]), "command_line": p[1]})
    return rows


class Win:
    def __init__(self, pid):
        self.pid = int(pid)
        procs = {p["pid"]: p for p in processes("all")}
        if self.pid not in procs:
            raise GuiError(f"process {self.pid} is not a running NXGTmain.exe or FEAmain.exe")
        self.product = procs[self.pid]["product"]

    # ---- window helpers
    def _pid_of(self, h):
        p = wt.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        return p.value

    @staticmethod
    def cls(h):
        b = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, b, 256)
        return b.value

    @staticmethod
    def text(h, maxlen=2000):
        res = ctypes.c_size_t()
        if not u.SendMessageTimeoutW(h, 0x000E, 0, None, 2, 2000, ctypes.byref(res)):
            return None
        n = min(res.value, maxlen)
        if n == 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 2)
        ok = u.SendMessageTimeoutW(h, 0x000D, n + 1, ctypes.cast(buf, ctypes.c_void_p), 2, 5000, ctypes.byref(res))
        return buf.value if ok else None

    def tops(self):
        out = []

        def cb(h, l):
            if self._pid_of(h) == self.pid and u.IsWindowVisible(h):
                out.append(h)
            return True
        u.EnumWindows(WNDENUMPROC(cb), 0)
        return out

    @staticmethod
    def kids(h):
        out = []

        def cb(k, l):
            out.append(k)
            return True
        u.EnumChildWindows(h, WNDENUMPROC(cb), 0)
        return out

    def main(self):
        for t in self.tops():
            if self.cls(t).startswith("Afx:") and (self.text(t) or "").startswith("GTS NX"):
                return t
        raise GuiError("main GTS NX window not found (still starting, or minimised to nothing?)")

    def title(self):
        return self.text(self.main(), 300)

    def dialogs(self):
        return [t for t in self.tops() if self.cls(t) == "#32770"]

    def describe_dialogs(self):
        out = []
        for d in self.dialogs():
            out.append({"title": self.text(d, 200),
                        "controls": [{"class": self.cls(k), "id": u.GetDlgCtrlID(k), "text": self.text(k, 200)}
                                     for k in self.kids(d) if u.IsWindowVisible(k) and self.text(k, 200)][:30]})
        return out

    def _no_dialog(self):
        if self.dialogs():
            raise GuiError(f"a dialog is open in this GTS NX window, nothing was sent: {self.describe_dialogs()}")

    def _command(self, cmd_id):
        u.PostMessageW(self.main(), WM_COMMAND, cmd_id, 0)

    def _wait_dialog(self, title_prefix, seconds=12):
        t0 = time.time()
        while time.time() - t0 < seconds:
            for d in self.dialogs():
                if (self.text(d, 100) or "").startswith(title_prefix):
                    return d
            time.sleep(0.1)
        raise GuiError(f"no '{title_prefix}' dialog appeared; dialogs now: {self.describe_dialogs()}")

    def _fill_file_dialog(self, dlg, path):
        """Type a full path into a common file dialog and press its default button (id 1)."""
        time.sleep(1.0)                                   # the dialog ignores text set before it has finished loading
        edits = [k for k in self.kids(dlg) if self.cls(k) == "Edit" and u.IsWindowVisible(k)
                 and self.cls(u.GetParent(k)) in ("ComboBox", "ComboBoxEx32")]
        if len(edits) != 1:
            raise GuiError(f"file-name field not identified ({len(edits)} candidates); the dialog was left open")
        ed = edits[0]
        buf = ctypes.create_unicode_buffer(path)
        u.SendMessageW(ed, WM_SETTEXT, 0, ctypes.cast(buf, ctypes.c_void_p))
        u.SendMessageW(u.GetParent(ed), WM_COMMAND, (EN_CHANGE << 16) | (u.GetDlgCtrlID(ed) & 0xFFFF), ctypes.c_void_p(ed))
        time.sleep(0.4)
        if self.text(ed, 600) != path:
            raise GuiError("the file-name field did not take the path; the dialog was left open")
        btn = [k for k in self.kids(dlg) if self.cls(k) == "Button" and u.GetDlgCtrlID(k) == 1]
        if not btn:
            raise GuiError("default button not found; the dialog was left open")
        u.PostMessageW(btn[0], BM_CLICK, 0, 0)

    # ---- the Output pane (an owner-data list box: item texts are read from the process's memory, read-only)
    def output_tail(self, lines=30):
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wt.HANDLE
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        k32.CloseHandle.argtypes = [wt.HANDLE]
        hp = k32.OpenProcess(0x0410, False, self.pid)
        if not hp:
            raise GuiError("cannot read that process")

        def rd(addr, n):
            buf, got = ctypes.create_string_buffer(n), ctypes.c_size_t()
            return buf.raw[:got.value] if k32.ReadProcessMemory(hp, ctypes.c_void_p(addr), buf, n, ctypes.byref(got)) else b""

        def wstr(addr):
            b = rd(addr, 2400)
            end = next((i for i in range(0, len(b) - 1, 2) if b[i:i + 2] == b"\x00\x00"), None)
            if end is None:
                return None
            try:
                t = b[:end].decode("utf-16le")
            except UnicodeDecodeError:
                return None
            return t if t.isprintable() else None
        best = []
        try:
            for k in self.kids(self.main()):
                if self.cls(k) != "ListBox":
                    continue
                n = u.SendMessageW(k, 0x018B, 0, None)                       # LB_GETCOUNT
                got = []
                for i in range(max(0, n - lines), n):
                    item = u.SendMessageW(k, 0x0199, i, None) & 0xFFFFFFFFFFFFFFFF   # LB_GETITEMDATA -> pointer to a text pointer
                    q = int.from_bytes(rd(item, 8) or b"\0" * 8, "little")
                    got.append(wstr(q) or "")
                if sum(1 for t in got if t) > sum(1 for t in best if t):
                    best = got
        finally:
            k32.CloseHandle(hp)
        return [t for t in best if t]

    # ---- actions
    def screenshot(self, out_png=""):
        from PIL import Image as PILImage

        class BIH(ctypes.Structure):
            _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                        ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD), ("a", wt.LONG),
                        ("b", wt.LONG), ("c", wt.DWORD), ("d", wt.DWORD)]
        h = self.main()
        r = wt.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        w, hh = r.right - r.left, r.bottom - r.top
        if w <= 0 or hh <= 0:
            raise GuiError("window has no size (minimised?)")
        dc = u.GetWindowDC(h)
        mdc = g.CreateCompatibleDC(dc)
        bmp = g.CreateCompatibleBitmap(dc, w, hh)
        g.SelectObject(mdc, bmp)
        u.PrintWindow(h, mdc, 2)
        bi = BIH()
        bi.biSize, bi.biWidth, bi.biHeight, bi.biPlanes, bi.biBitCount = ctypes.sizeof(BIH), w, -hh, 1, 32
        buf = ctypes.create_string_buffer(w * hh * 4)
        g.GetDIBits(mdc, bmp, 0, hh, buf, ctypes.byref(bi), 0)
        g.DeleteObject(bmp)
        g.DeleteDC(mdc)
        u.ReleaseDC(h, dc)
        out_png = out_png or os.path.join(tempfile.gettempdir(), f"gtsnx_window_{self.pid}_{int(time.time())}.png")
        PILImage.frombuffer("RGBA", (w, hh), buf, "raw", "BGRA", 0, 1).convert("RGB").save(out_png)
        return out_png, w, hh

    def save(self, wait=20):
        self._no_dialog()
        before = self.title()
        self._command(ID_FILE_SAVE)
        time.sleep(2.0)
        if self.dialogs():                               # an unsaved (untitled) model answers Save with Save As
            return {"saved": False, "note": "a dialog opened instead of a plain save (model never saved before?); it was left open",
                    "dialogs": self.describe_dialogs()}
        return {"saved": True, "title": before}

    def save_as(self, path, wait=90):
        path = os.path.abspath(path)
        if os.path.exists(path):
            raise GuiError(f"{path} already exists; this tool does not overwrite")
        if not os.path.isdir(os.path.dirname(path)):
            raise GuiError(f"folder does not exist: {os.path.dirname(path)}")
        self._no_dialog()
        self._command(ID_FILE_SAVE_AS)
        dlg = self._wait_dialog("Save As")
        self._fill_file_dialog(dlg, path)
        t0 = time.time()
        while time.time() - t0 < wait:
            if os.path.exists(path) and not [d for d in self.dialogs() if (self.text(d, 100) or "").startswith("Save As")]:
                break
            time.sleep(0.2)
        time.sleep(1.5)
        ok = os.path.exists(path)
        return {"saved": ok, "path": path, "size_bytes": os.path.getsize(path) if ok else 0, "title": self.title(),
                "dialogs": self.describe_dialogs()}

    def open(self, path, wait=120):
        path = os.path.abspath(path)
        if not os.path.exists(path):
            raise GuiError(f"no such file: {path}")
        self._no_dialog()
        self._command(ID_FILE_OPEN)
        dlg = self._wait_dialog("Open")
        self._fill_file_dialog(dlg, path)
        stem = os.path.splitext(os.path.basename(path))[0]
        t0, opened, stuck_since = time.time(), False, None
        while time.time() - t0 < wait:
            ds = self.dialogs()
            if not ds and stem in (self.title() or ""):
                opened = True
                break
            if [d for d in ds if (self.text(d, 100) or "") not in ("Open", "")]:     # a message box that stays is an answer
                stuck_since = stuck_since or time.time()
                if time.time() - stuck_since > 8:
                    break
            else:
                stuck_since = None
            time.sleep(0.4)
        return {"opened": opened, "title": self.title(), "dialogs": self.describe_dialogs(),
                "note": "the model keeps loading for some seconds after the title changes: wait until two reads a few seconds apart agree"}

    def perform(self):
        """Analysis > Perform, then OK in the 'GTS NX Solver' dialog. Returns as soon as the run has been started."""
        self._no_dialog()
        title = self.title() or ""
        self._command(ID_PERFORM)
        t0, dlg = time.time(), None
        while time.time() - t0 < 30 and dlg is None:
            ds = self.dialogs()
            dlg = ds[0] if ds else None
            time.sleep(0.2)
        if dlg is None:
            raise GuiError("no dialog appeared after Analysis > Perform")
        time.sleep(1.0)
        if not (self.text(dlg, 100) or "").startswith("GTS NX Solver"):
            return {"started": False, "note": "an unexpected dialog appeared and was left open", "dialogs": self.describe_dialogs()}
        before = self.output_tail(400)
        ok = [k for k in self.kids(dlg) if self.cls(k) == "Button" and u.GetDlgCtrlID(k) == 1]
        u.PostMessageW(ok[0], BM_CLICK, 0, 0)
        stem = title[title.find("[") + 1:title.rfind("]")] if "[" in title else ""
        stem = stem.split(":")[0]
        t0, found, new = time.time(), [], []
        while time.time() - t0 < 25:
            time.sleep(1.0)
            found = solvers(stem) if stem else solvers()
            out = self.output_tail(400)
            new = out[len(before):] if out[:len(before)] == before else out[-12:]
            if found or any("[Error]" in t or "TOTAL WARNINGS" in t or "ANALYSIS COMPLETED" in t for t in new):
                break
        errors = [t for t in new if "[Error]" in t]
        finished = any("TOTAL WARNINGS" in t or "ANALYSIS COMPLETED" in t for t in new)
        started = bool(found) or finished
        note = ("the solver is running; results appear beside the saved model as <model>_<case>.log / .mec / .nfxp" if found else
                "the run started and has already finished" if finished else
                "GTS NX did not start a run - see output_pane for its own messages" if errors else
                "no solver process was seen within 25 s and the output pane shows no error; look with gui_screenshot")
        return {"started": started, "model": stem, "solver_processes": found, "output_pane": new[-12:], "note": note}
