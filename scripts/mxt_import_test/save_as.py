import sys, time, os, ctypes
import gw
path = sys.argv[1]
assert not os.path.exists(path), 'target exists'
u = gw.u
m = gw.main(); print('main window:', gw.text(m, 200))
assert not gw.dialogs(), 'a dialog is already open'
gw.command(57604)
dlg = None
for _ in range(100):
    time.sleep(0.1)
    ds = [d for d in gw.dialogs() if (gw.text(d, 100) or '').startswith('Save As')]
    if ds: dlg = ds[0]; break
assert dlg, 'no Save As dialog'
time.sleep(0.8)
def parent_cls(h):
    u.GetParent.restype = ctypes.c_void_p
    p = u.GetParent(ctypes.c_void_p(h)); return gw.cls(p) if p else ''
edits = [k for k in gw.kids(dlg) if gw.cls(k) == 'Edit']
for k in edits:
    print('  edit %x id=%d vis=%d parent=%s text=%r' % (k, u.GetDlgCtrlID(k), u.IsWindowVisible(k), parent_cls(k), gw.text(k, 200)))
cands = [k for k in edits if u.IsWindowVisible(k) and (gw.text(k, 200) or '').upper().startswith('NXGT')]
assert len(cands) == 1, 'file-name field not identified: %d' % len(cands)
ed = cands[0]
buf = ctypes.create_unicode_buffer(path)
u.SendMessageW(ed, 0x000C, 0, ctypes.cast(buf, ctypes.c_void_p))
# tell the dialog the text changed (EN_CHANGE to the edit's parent), as typing would
u.GetParent.restype = ctypes.c_void_p
par = u.GetParent(ctypes.c_void_p(ed))
u.SendMessageW(ctypes.c_void_p(par), 0x0111, (0x0300 << 16) | (u.GetDlgCtrlID(ed) & 0xFFFF), ctypes.c_void_p(ed))
time.sleep(0.3)
print('typed:', gw.text(ed, 400))
assert gw.text(ed, 400) == path
btn = [k for k in gw.kids(dlg) if gw.cls(k) == 'Button' and u.GetDlgCtrlID(k) == 1]
print('button:', [gw.text(b, 50) for b in btn])
gw.click(btn[0])
for _ in range(300):
    time.sleep(0.2)
    if os.path.exists(path) and not [d for d in gw.dialogs() if (gw.text(d, 100) or '').startswith('Save As')]: break
time.sleep(2)
print('exists:', os.path.exists(path), os.path.getsize(path) if os.path.exists(path) else 0)
gw.show()
