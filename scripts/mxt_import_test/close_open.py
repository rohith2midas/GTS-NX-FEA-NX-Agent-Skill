import sys, time, os, ctypes
import gw
close_title, path = sys.argv[1], sys.argv[2]
u = gw.u
u.GetParent.restype = ctypes.c_void_p
m = gw.main(); title = gw.text(m, 200); print('main window:', title)
assert not gw.dialogs(), 'a dialog is already open'
if close_title != '-':
    assert title.endswith('[' + close_title + ']'), 'active document is not the one to close'
    gw.command(57602)
    time.sleep(2.5)
    ds = gw.dialogs()
    if ds:
        print('dialog after Close:')
        gw.show(); sys.exit(1)
    print('after close:', gw.text(gw.main(), 200))
gw.command(57601)
dlg = None
for _ in range(100):
    time.sleep(0.1)
    ds = [d for d in gw.dialogs() if (gw.text(d, 100) or '') == 'Open']
    if ds: dlg = ds[0]; break
if not dlg:
    gw.show(); sys.exit('no Open dialog')
time.sleep(1.0)
edits = [k for k in gw.kids(dlg) if gw.cls(k) == 'Edit' and u.IsWindowVisible(k)]
for k in edits:
    p = u.GetParent(ctypes.c_void_p(k))
    print('  edit %x id=%d parent=%s text=%r' % (k, u.GetDlgCtrlID(k), gw.cls(p), gw.text(k, 200)))
cands = [k for k in edits if u.GetDlgCtrlID(k) == 1148 or gw.cls(u.GetParent(ctypes.c_void_p(k))) in ('ComboBox', 'ComboBoxEx32')]
assert len(cands) == 1, 'file-name field not identified: %d' % len(cands)
ed = cands[0]
buf = ctypes.create_unicode_buffer(path)
u.SendMessageW(ed, 0x000C, 0, ctypes.cast(buf, ctypes.c_void_p))
par = u.GetParent(ctypes.c_void_p(ed))
u.SendMessageW(ctypes.c_void_p(par), 0x0111, (0x0300 << 16) | (u.GetDlgCtrlID(ed) & 0xFFFF), ctypes.c_void_p(ed))
time.sleep(0.4)
assert gw.text(ed, 400) == path, gw.text(ed, 400)
btn = [k for k in gw.kids(dlg) if gw.cls(k) == 'Button' and u.GetDlgCtrlID(k) == 1]
print('button:', [gw.text(b, 50) for b in btn])
gw.click(btn[0])
stem = os.path.splitext(os.path.basename(path))[0]
for _ in range(150):
    time.sleep(0.4)
    if gw.dialogs() and not [d for d in gw.dialogs() if (gw.text(d, 100) or '') == 'Open']: break
    if (gw.text(gw.main(), 200) or '').endswith('[' + stem + ']'): break
time.sleep(3)
gw.show()
