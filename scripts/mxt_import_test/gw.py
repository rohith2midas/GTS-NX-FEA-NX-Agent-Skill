"""Helpers that act ONLY on the scratch GTS NX test instance (pid in imptest/pid.txt)."""
import ctypes, ctypes.wintypes as wt, re, sys, io, os, time

if hasattr(sys.stdout, 'buffer'):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
PID = int(open(os.path.join(HERE, 'imptest', 'pid.txt')).read().strip())
u = ctypes.windll.user32
k32 = ctypes.windll.kernel32
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
u.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, ctypes.c_void_p]
u.SendMessageW.restype = ctypes.c_ssize_t
u.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
u.SendMessageTimeoutW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_size_t)]
u.GetDlgCtrlID.argtypes = [wt.HWND]
k32.OpenProcess.restype = wt.HANDLE
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]

def pid_of(h):
    p = wt.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(p)); return p.value
def cls(h):
    b = ctypes.create_unicode_buffer(256); u.GetClassNameW(h, b, 256); return b.value
def text(h, maxlen=100000):
    res = ctypes.c_size_t()
    if not u.SendMessageTimeoutW(h, 0x000E, 0, None, 2, 2000, ctypes.byref(res)): return None
    n = min(res.value, maxlen)
    if n == 0: return ''
    buf = ctypes.create_unicode_buffer(n + 2)
    ok = u.SendMessageTimeoutW(h, 0x000D, n + 1, ctypes.cast(buf, ctypes.c_void_p), 2, 5000, ctypes.byref(res))
    return buf.value if ok else None
def tops(visible=True):
    out = []
    def cb(h, l):
        if pid_of(h) == PID and (not visible or u.IsWindowVisible(h)): out.append(h)
        return True
    u.EnumWindows(WNDENUMPROC(cb), 0); return out
def kids(h):
    out = []
    def cb(k, l):
        out.append(k); return True
    u.EnumChildWindows(h, WNDENUMPROC(cb), 0); return out
def main():
    for t in tops():
        if cls(t).startswith('Afx:') and (text(t) or '').startswith('GTS NX'): return t
def dialogs():
    return [t for t in tops() if cls(t) == '#32770']
def show():
    for t in tops():
        print('TOP %x class=%s title=%r' % (t, cls(t)[:30], text(t, 200)))
        if cls(t) == '#32770':
            for k in kids(t):
                tx = text(k, 300)
                print('     %x id=%d class=%s vis=%d %r' % (k, u.GetDlgCtrlID(k), cls(k)[:24], u.IsWindowVisible(k), tx))
def command(cmd_id):
    assert pid_of(main()) == PID
    u.PostMessageW(main(), 0x0111, cmd_id, 0)
def click(h):
    assert pid_of(h) == PID
    u.PostMessageW(h, 0x00F5, 0, 0)      # BM_CLICK
_hp = None
def _rd(addr, n):
    global _hp
    if _hp is None: _hp = k32.OpenProcess(0x0410, False, PID)
    buf = ctypes.create_string_buffer(n); got = ctypes.c_size_t()
    ok = k32.ReadProcessMemory(_hp, ctypes.c_void_p(addr), buf, n, ctypes.byref(got))
    return buf.raw[:got.value] if ok else b''
def _wstr(addr, n=4000):
    b = _rd(addr, n)
    m = re.match(rb'(?:..)*?\x00\x00', b, re.S)
    if not m: return None
    try: s = b[:m.end() - 2].decode('utf-16le')
    except Exception: return None
    return s if s and s.isprintable() else None
def output_lines():
    res = []
    for k in kids(main()):
        if cls(k) == 'ListBox':
            n = u.SendMessageW(k, 0x018B, 0, None)
            lines = []
            for i in range(n):
                p = u.SendMessageW(k, 0x0199, i, None) & 0xFFFFFFFFFFFFFFFF
                q = int.from_bytes(_rd(p, 8) or b'\0' * 8, 'little')
                lines.append(_wstr(q) or '<?>')
            res.append(lines)
    return res

if __name__ == '__main__':
    a = sys.argv[1] if len(sys.argv) > 1 else 'show'
    if a == 'show': show()
    elif a == 'cmd': command(int(sys.argv[2])); time.sleep(float(sys.argv[3]) if len(sys.argv) > 3 else 3); show()
    elif a == 'out':
        for i, L in enumerate(output_lines()):
            print('--- listbox', i, len(L), 'lines')
            for s in L[-int(sys.argv[2]) if len(sys.argv) > 2 else -40:]: print(s[:400])
