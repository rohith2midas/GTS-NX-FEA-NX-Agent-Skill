# Row-level access to the column tables of a GTS NX .gts file.
#
# A record type (e.g. _STAG) is a run of blocks, one per column. A column is either fixed width
# (payload = rows x width) or variable (a SIZE block with one int per row, then a DATA block with
# the concatenated entries). Untouched blocks are written back as raw bytes (GUID and header kept);
# changed blocks get a new payload length; new record types get new blocks.
import struct, uuid

DATA, SIZE = "DATAPOOL_COMPONENT_DATA", "DATAPOOL_COMPONENT_SIZE"


def enc(text, n=None):
    raw = str(text).encode("utf-16le")
    if n is None:
        return raw
    return (raw[: n - 2] + b"\x00\x00") if len(raw) >= n else raw + b"\x00" * (n - len(raw))


class GtsFile:
    def __init__(self, path):
        self.raw = open(path, "rb").read()
        raw = self.raw
        pos = raw.find("DATAPOOL_COMPONENT_".encode("utf-16le")) - 16
        self.pre = pos
        self.blocks = []
        n = len(raw)
        while pos + 536 <= n:
            start = pos
            bt = raw[pos + 16:pos + 528].decode("utf-16le", "ignore").split(chr(0))[0]
            pos += 528
            dl = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
            desc = raw[pos:pos + dl].decode("utf-16le", "ignore")
            pos += dl
            lenpos = pos
            pl = struct.unpack_from("<I", raw, pos)[0]
            pos += 4
            kv = dict(p.split("=", 1) for p in desc.split(";") if "=" in p)
            self.blocks.append(dict(start=start, lenpos=lenpos, off=pos, len=pl, end=pos + pl, bt=bt,
                                    dt=kv["DATATYPE"].strip(chr(34)), cn=kv["COMPONENT_NAME"].strip(chr(34)), new=None))
            pos += pl
        assert pos == n, "trailing bytes"

    def payload(self, b):
        return self.raw[b["off"]:b["off"] + b["len"]] if b["new"] is None else b["new"]

    def dtypes(self):
        out = []
        for b in self.blocks:
            if b["dt"] not in out:
                out.append(b["dt"])
        return out

    def table(self, dt):
        return Table(self, dt)

    def insert_record_after(self, after_dt, dt, columns):
        """columns: list of (btype 'DATA'/'SIZE', cname, payload) in file order."""
        idx = max(i for i, b in enumerate(self.blocks) if b["dt"] == after_dt) + 1
        new = [dict(start=None, lenpos=None, off=None, len=None, end=None, bt=DATA if k == "DATA" else SIZE,
                    dt=dt, cn=cn, new=p, fresh=True) for k, cn, p in columns]
        self.blocks[idx:idx] = new

    def write(self, path):
        out = [self.raw[:self.pre]]
        for b in self.blocks:
            if b.get("fresh"):
                desc = enc('COMPONENT_NAME="%s";DATATYPE="%s";' % (b["cn"], b["dt"]))
                out.append(uuid.uuid4().bytes_le + enc(b["bt"], 512) + struct.pack("<I", len(desc)) + desc
                           + struct.pack("<I", len(b["new"])) + b["new"])
            elif b["new"] is not None:
                out.append(self.raw[b["start"]:b["lenpos"]] + struct.pack("<I", len(b["new"])) + b["new"])
            else:
                out.append(self.raw[b["start"]:b["end"]])
        data = b"".join(out)
        with open(path, "wb") as fh:
            fh.write(data)
        return len(data)


class Table:
    """Rows of one record type, as {cname: bytes} per row. Commit writes it back into the file."""

    def __init__(self, f, dt):
        self.f, self.dt = f, dt
        self.blocks = [b for b in f.blocks if b["dt"] == dt]
        keyb = [b for b in self.blocks if b["bt"] == DATA and b["cn"] in ("_KEY", "_Key")][0]
        self.keycol = keyb["cn"]
        self.n = keyb["len"] // 4
        self.cols = []          # (cname, kind, width)
        self.rows = [dict() for _ in range(self.n)]
        self.problems = []
        self.governor = {}      # data column -> SIZE block name
        cur = None              # SIZE block governing the columns that follow it
        for b in self.blocks:
            cn = b["cn"]
            if b["bt"] == SIZE:
                cur = cn
                cnt = struct.unpack("<%di" % self.n, f.payload(b))
                for i, c in enumerate(cnt):
                    self.rows[i]["#" + cn] = c
                continue
            if cur is not None and (cn == cur or cn.startswith(cur + "_")):
                self.governor[cn] = cur
            else:
                cur = None
        for b in self.blocks:
            if b["bt"] == SIZE:
                continue
            cn, p = b["cn"], f.payload(b)
            if cn in self.governor:
                cnt = [r["#" + self.governor[cn]] for r in self.rows]
                tot = sum(cnt)
                if tot == 0:
                    if len(p):
                        self.problems.append((cn, "sizes all zero but %d data bytes" % len(p)))
                    w = 0
                else:
                    if len(p) % tot:
                        self.problems.append((cn, "data %d not divisible by %d entries" % (len(p), tot)))
                        w = 0
                    else:
                        w = len(p) // tot
                self.cols.append((cn, "var", w))
                o = 0
                for i, c in enumerate(cnt):
                    self.rows[i][cn] = p[o:o + c * w]
                    o += c * w
            else:
                if self.n == 0 or len(p) % self.n:
                    self.problems.append((cn, "fixed %d not divisible by %d rows" % (len(p), self.n)))
                    w = 0
                else:
                    w = len(p) // self.n
                self.cols.append((cn, "fix", w))
                for i in range(self.n):
                    self.rows[i][cn] = p[i * w:(i + 1) * w]
        self.width = {cn: w for cn, k, w in self.cols}
        self.kind = {cn: k for cn, k, w in self.cols}

    def keys(self):
        return [struct.unpack("<i", r[self.keycol])[0] for r in self.rows]

    def row(self, key):
        return self.rows[self.keys().index(key)]

    def delete(self, keys):
        ks = set(keys)
        self.rows = [r for r in self.rows if struct.unpack("<i", r[self.keycol])[0] not in ks]

    def append(self, row):
        self.check(row)
        self.rows.append(row)

    def check(self, row):
        want = set(self.width) | set(k for k in self.rows[0] if k.startswith("#")) if self.rows else set(row)
        assert set(row) == want, (set(row) ^ want)
        for cn, w in self.width.items():
            if self.kind[cn] == "fix":
                assert len(row[cn]) == w, (cn, len(row[cn]), w)
            else:
                c = row["#" + self.governor[cn]]
                assert len(row[cn]) == c * w, (cn, len(row[cn]), c, w)

    def set_var(self, row, cn, payload, width=None):
        """Set a variable column and its count; all columns sharing the SIZE block must agree."""
        w = width or self.width[cn]
        assert w and len(payload) % w == 0, (cn, len(payload), w)
        row[cn] = payload
        row["#" + self.governor[cn]] = len(payload) // w

    def commit(self):
        assert not self.problems, self.problems
        for r in self.rows:
            self.check(r)
        for b in self.blocks:
            cn = b["cn"]
            if b["bt"] == SIZE:
                b["new"] = struct.pack("<%di" % len(self.rows), *[r["#" + cn] for r in self.rows])
            else:
                b["new"] = b"".join(r[cn] for r in self.rows)


# small helpers for single values
def i32(v): return struct.pack("<i", int(v))
def f64(v): return struct.pack("<d", float(v))
def ints(vs): return struct.pack("<%di" % len(vs), *[int(v) for v in vs])
def rd_i(b): return struct.unpack("<%di" % (len(b) // 4), b)
def rd_d(b): return struct.unpack("<%dd" % (len(b) // 8), b)
