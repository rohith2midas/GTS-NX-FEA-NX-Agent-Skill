import gw, ctypes, time, sys
u = gw.u
m = gw.main()
print("active document:", gw.text(m, 200))
assert not gw.dialogs()
cb = [k for k in gw.kids(m) if gw.cls(k) == 'ComboBox' and u.GetDlgCtrlID(k) == 1544 and u.IsWindowVisible(k)]
assert len(cb) == 1
cb = cb[0]
n = u.SendMessageW(cb, 0x0146, 0, None)   # CB_GETCOUNT
items = []
for i in range(n):
    L = u.SendMessageW(cb, 0x0149, i, None)
    buf = ctypes.create_unicode_buffer(L + 2)
    u.SendMessageW(cb, 0x0148, i, ctypes.cast(buf, ctypes.c_void_p))
    items.append(buf.value)
print('length units:', items, 'current', gw.text(cb, 20))
want = sys.argv[1]
i = items.index(want)
u.SendMessageW(cb, 0x014E, i, None)        # CB_SETCURSEL
u.GetParent.restype = ctypes.c_void_p
par = u.GetParent(ctypes.c_void_p(cb))
u.SendMessageW(ctypes.c_void_p(par), 0x0111, (1 << 16) | 1544, ctypes.c_void_p(cb))   # CBN_SELCHANGE
time.sleep(1.0)
print('now', gw.text(cb, 20), 'dialogs', gw.dialogs())
