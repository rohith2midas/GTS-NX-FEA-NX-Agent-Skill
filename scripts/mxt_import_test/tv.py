"""Read and drive a SysTreeView32 of the GTS NX instance whose pid is in imptest/pid.txt (works tree, results tree).

  python tv.py list <hwnd hex>                 print every item (depth, text)
  python tv.py dbl  <hwnd hex> <text> [nth]    expand the parents of the item whose text contains <text>, double-click it
"""
import ctypes
import ctypes.wintypes as wt
import struct
import sys
import time

import gw

u, k32 = gw.u, gw.k32
k32.VirtualAllocEx.restype = ctypes.c_void_p
k32.VirtualAllocEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]
k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.VirtualFreeEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wt.DWORD]
HP = k32.OpenProcess(0x0438, False, gw.PID)             # VM_OPERATION | VM_READ | VM_WRITE | QUERY_INFORMATION
MEM = k32.VirtualAllocEx(HP, None, 4096, 0x3000, 0x04)
TVM_GETNEXTITEM, TVM_GETITEMW, TVM_EXPAND, TVM_ENSUREVISIBLE, TVM_GETITEMRECT, TVM_SELECTITEM = 0x110A, 0x113E, 0x1102, 0x1114, 0x1104, 0x110B


def _write(off, data):
    n = ctypes.c_size_t()
    assert k32.WriteProcessMemory(HP, MEM + off, data, len(data), ctypes.byref(n))


def _read(off, size):
    buf = ctypes.create_string_buffer(size)
    n = ctypes.c_size_t()
    assert k32.ReadProcessMemory(HP, MEM + off, buf, size, ctypes.byref(n))
    return buf.raw


def send(h, msg, w, l):
    return u.SendMessageW(h, msg, w, ctypes.c_void_p(l)) & 0xFFFFFFFFFFFFFFFF


def text(h, item):
    # TVITEMW (64-bit): mask, pad, hItem, state, stateMask, pszText, cchTextMax, iImage, iSelectedImage, cChildren, lParam
    _write(0, struct.pack("<IIQIIQiiiiq", 0x0011, 0, item, 0, 0, MEM + 512, 400, 0, 0, 0, 0))
    _write(512, bytes(820))
    send(h, TVM_GETITEMW, 0, MEM)
    ptr = struct.unpack_from("<Q", _read(0, 56), 24)[0]            # the control may hand back its own string pointer
    buf = ctypes.create_string_buffer(800)
    n = ctypes.c_size_t()
    k32.ReadProcessMemory(HP, ptr, buf, 800, ctypes.byref(n))
    return buf.raw[:n.value - n.value % 2].decode("utf-16le", "replace").split("\0")[0]


def walk(h):
    out = []

    def rec(item, depth):
        while item:
            out.append((item, depth, text(h, item)))
            rec(send(h, TVM_GETNEXTITEM, 4, item), depth + 1)      # TVGN_CHILD
            item = send(h, TVM_GETNEXTITEM, 1, item)               # TVGN_NEXT
    rec(send(h, TVM_GETNEXTITEM, 0, 0), 0)                         # TVGN_ROOT
    return out


def parent(h, item):
    return send(h, TVM_GETNEXTITEM, 3, item)


def rect(h, item):
    _write(0, struct.pack("<Q", item) + bytes(8))
    if not send(h, TVM_GETITEMRECT, 1, MEM):
        return None
    return struct.unpack("<iiii", _read(0, 16))


def dblclick(h, item):
    assert gw.pid_of(h) == gw.PID
    chain, p = [], parent(h, item)
    while p:
        chain.append(p)
        p = parent(h, p)
    for p in reversed(chain):
        send(h, TVM_EXPAND, 2, p)                                  # TVE_EXPAND
    send(h, TVM_ENSUREVISIBLE, 0, item)
    time.sleep(0.3)
    r = rect(h, item)
    lp = ((r[1] + r[3]) // 2 << 16) | ((r[0] + 8) & 0xFFFF)
    for msg in (0x0201, 0x0202, 0x0203, 0x0202):                  # down, up, double-click, up
        u.PostMessageW(h, msg, 1 if msg in (0x0201, 0x0203) else 0, lp)
        time.sleep(0.05)
    return r


if __name__ == "__main__":
    h = int(sys.argv[2], 16)
    items = walk(h)
    if sys.argv[1] == "list":
        for it, d, t in items:
            print("  " * d + t)
    else:
        hits = [it for it, d, t in items if sys.argv[3].lower() in t.lower()]
        it = hits[int(sys.argv[4]) if len(sys.argv) > 4 else 0]
        print("double-click", repr(text(h, it)), dblclick(h, it))
    k32.VirtualFreeEx(HP, MEM, 0, 0x8000)
