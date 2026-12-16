import ctypes, ctypes.wintypes as wt, sys
import gw
from PIL import Image
u = ctypes.windll.user32; g = ctypes.windll.gdi32
u.GetWindowDC.restype = wt.HDC; u.GetWindowDC.argtypes = [wt.HWND]
g.CreateCompatibleDC.restype = wt.HDC; g.CreateCompatibleDC.argtypes = [wt.HDC]
g.CreateCompatibleBitmap.restype = wt.HBITMAP; g.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
g.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]; g.SelectObject.restype = wt.HGDIOBJ
u.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]
g.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
g.DeleteObject.argtypes = [wt.HGDIOBJ]; g.DeleteDC.argtypes = [wt.HDC]; u.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
class BIH(ctypes.Structure):
    _fields_ = [('biSize', wt.DWORD), ('biWidth', wt.LONG), ('biHeight', wt.LONG), ('biPlanes', wt.WORD), ('biBitCount', wt.WORD),
                ('biCompression', wt.DWORD), ('biSizeImage', wt.DWORD), ('a', wt.LONG), ('b', wt.LONG), ('c', wt.DWORD), ('d', wt.DWORD)]
def cap(h, out):
    assert gw.pid_of(h) == gw.PID
    r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r)); w, hh = r.right - r.left, r.bottom - r.top
    dc = u.GetWindowDC(h); mdc = g.CreateCompatibleDC(dc); bmp = g.CreateCompatibleBitmap(dc, w, hh)
    g.SelectObject(mdc, bmp); u.PrintWindow(h, mdc, FLAG)
    bi = BIH(); bi.biSize = ctypes.sizeof(BIH); bi.biWidth = w; bi.biHeight = -hh; bi.biPlanes = 1; bi.biBitCount = 32
    buf = ctypes.create_string_buffer(w * hh * 4)
    g.GetDIBits(mdc, bmp, 0, hh, buf, ctypes.byref(bi), 0)
    Image.frombuffer('RGBA', (w, hh), buf, 'raw', 'BGRA', 0, 1).convert('RGB').save(out)
    g.DeleteObject(bmp); g.DeleteDC(mdc); u.ReleaseDC(h, dc); print(out, w, hh)
FLAG = 2
if __name__ == "__main__":
    if len(sys.argv) > 3: FLAG = int(sys.argv[3])
    title, out = sys.argv[1], sys.argv[2]
    if title == 'MAIN': cap(gw.main(), out)
    else:
        for t in gw.tops():
            if (gw.text(t, 200) or '') == title: cap(t, out); break
        else: print('no window', title)
