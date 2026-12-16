import time, gw
u = gw.u
assert not gw.dialogs(), 'a dialog is already open'
print('main window:', gw.text(gw.main(), 200))
gw.command(32851)
dlg = None
for _ in range(150):
    time.sleep(0.2)
    ds = [d for d in gw.dialogs()]
    if ds: dlg = ds[0]; break
assert dlg, 'no dialog after Perform'
time.sleep(1.0)
print('dialog:', gw.text(dlg, 100))
for k in gw.kids(dlg):
    t = gw.text(k, 200)
    if t: print('   id=%d %s %r' % (u.GetDlgCtrlID(k), gw.cls(k)[:20], t))
assert (gw.text(dlg, 100) or '').startswith('GTS NX Solver'), 'unexpected dialog'
ok = [k for k in gw.kids(dlg) if gw.cls(k) == 'Button' and u.GetDlgCtrlID(k) == 1]
gw.click(ok[0])
time.sleep(8)
gw.show()
