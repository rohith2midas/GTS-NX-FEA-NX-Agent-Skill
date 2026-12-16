"""Write nodal force records (and, optionally, an upright roll angle for chosen beams) into a saved .gts file.
This is the file step that completes a model built through the API bridge, which refuses both record types.
The source bytes are copied; the `_GFORC` table is inserted between `_GCONS` and `_GRVT`; `_ECRD._BETAANGLE`
values are replaced in place. Layout read from a GTS NX-written file (see references/api-notes.md section 13)."""
import os
import struct
import uuid

D, S = "DATAPOOL_COMPONENT_DATA", "DATAPOOL_COMPONENT_SIZE"
TO_N = {"N": 1.0, "kN": 1000.0, "MN": 1.0e6, "tonf": 9806.65, "kgf": 9.80665}


def _enc(text, size=None):
    raw = text.encode("utf-16le")
    return raw if size is None else raw[:size - 2] + b"\x00" * (size - len(raw[:size - 2]))


def _dec(buf):
    return buf.decode("utf-16le", errors="ignore").split("\x00")[0]


def parse(raw):
    first = raw.find("DATAPOOL_COMPONENT_".encode("utf-16le")) - 16
    if first < 0:
        raise ValueError("not a .gts file")
    pos, out = first, []
    while pos + 536 <= len(raw):
        start = pos
        btype = _dec(raw[pos + 16:pos + 528])
        n = struct.unpack_from("<I", raw, pos + 528)[0]
        kv = dict(part.split("=", 1) for part in _dec(raw[pos + 532:pos + 532 + n] + b"\x00\x00").split(";") if "=" in part)
        pos += 532 + n
        m = struct.unpack_from("<I", raw, pos)[0]
        out.append((start, pos + 4, m, btype, kv["DATATYPE"].strip('"'), kv["COMPONENT_NAME"].strip('"')))
        pos += 4 + m
    if pos != len(raw):
        raise ValueError("trailing bytes after the last block - file layout not understood")
    return out


def _block(btype, cname, dtype, payload):
    desc = _enc(f'COMPONENT_NAME="{cname}";DATATYPE="{dtype}";')
    return uuid.uuid4().bytes_le + _enc(btype, 512) + struct.pack("<I", len(desc)) + desc + struct.pack("<I", len(payload)) + payload


def _force_table(rows):
    n, g = len(rows), "_GFORC"
    ints = lambda v: struct.pack(f"<{len(v)}i", *v)
    dbls = lambda v: struct.pack(f"<{len(v)}d", *v)
    cols = [(D, "_KEY", ints(list(range(1, n + 1)))),
            (D, "_NAME", b"".join(_enc(r["name"], 128) for r in rows)),
            (D, "_NAMENEW", b"".join(_enc(r["name"], 256) for r in rows)),
            (D, "_METHOD", bytes(4 * n)), (D, "_TYPE", ints([3] * n)), (D, "_CONDITION", bytes(4 * n)),
            (D, "_REFTYPE", ints([3] * n)), (D, "_REFTARGET", bytes(4 * n)), (D, "_GFUNC", bytes(4 * n)),
            (D, "_FX", dbls([r["fx"] for r in rows])), (D, "_FY", dbls([r["fy"] for r in rows])), (D, "_FZ", dbls([r["fz"] for r in rows])),
            (D, "_LOADSET", ints([r["lset"] for r in rows])), (D, "_COORDINATE", ints([1] * n)),
            (D, "_VECTORX", bytes(8 * n)), (D, "_VECTORY", bytes(8 * n)), (D, "_VECTORZ", bytes(8 * n)),
            (S, "_TARGET", bytes(4 * n)), (D, "_TARGET", b""),
            (S, "_TARGETNODE", ints([len(r["nodes"]) for r in rows])),
            (D, "_TARGETNODE", ints([k for r in rows for k in r["nodes"]]))]
    return b"".join(_block(bt, cn, g, pay) for bt, cn, pay in cols)


def add_nodal_forces(source_gts, output_gts, forces, force_unit="kN", upright_beam_elements=None, overwrite=False):
    """forces: [{"name", "load_set" (name or key in the file), "nodes": [node keys], "fx", "fy", "fz"}] - one record is
    one force vector applied to each listed node. Returns a summary read back from the written file."""
    if force_unit not in TO_N:
        raise ValueError(f"force_unit must be one of {sorted(TO_N)}")
    source_gts, output_gts = os.path.abspath(source_gts), os.path.abspath(output_gts)
    if source_gts == output_gts:
        raise ValueError("write to a new file; the source is never modified")
    if os.path.exists(output_gts) and not overwrite:
        raise ValueError(f"{output_gts} exists (pass overwrite=true)")
    if not forces:
        raise ValueError("no force records given")
    raw = bytearray(open(source_gts, "rb").read())
    blocks = parse(raw)
    by = {(b[4], b[5], b[3]): b for b in blocks}
    if any(b[4] == "_GFORC" for b in blocks):
        raise ValueError("the file already has a nodal force table; this tool only adds one to a file without forces")
    pay = lambda key: bytes(raw[by[key][1]:by[key][1] + by[key][2]])
    lk = struct.unpack(f"<{by[('_LSET', '_KEY', D)][2] // 4}i", pay(("_LSET", "_KEY", D)))
    ln = pay(("_LSET", "_NAME", D))
    lsets = {_dec(ln[i * 128:(i + 1) * 128]): k for i, k in enumerate(lk)}
    node_keys = set(struct.unpack(f"<{by[('_NODE', '_KEY', D)][2] // 4}i", pay(("_NODE", "_KEY", D))))
    f = TO_N[force_unit]
    rows = []
    for i, r in enumerate(forces):
        ls = r.get("load_set")
        key = lsets.get(ls) if isinstance(ls, str) and not ls.isdigit() else int(ls)
        if key is None or key not in lsets.values():
            raise ValueError(f"record {i + 1}: load set {ls!r} is not in the file; it has {lsets}")
        nodes = [int(k) for k in r["nodes"]]
        missing = [k for k in nodes if k not in node_keys]
        if not nodes or missing:
            raise ValueError(f"record {i + 1}: {'no nodes' if not nodes else f'nodes not in the file: {missing[:10]}'}")
        rows.append({"name": str(r.get("name") or f"Force_{i + 1}")[:60], "lset": key, "nodes": nodes,
                     "fx": float(r.get("fx", 0.0)) * f, "fy": float(r.get("fy", 0.0)) * f, "fz": float(r.get("fz", 0.0)) * f})

    turned = 0
    if upright_beam_elements:
        want = {int(k) for k in upright_beam_elements}
        ek = struct.unpack(f"<{by[('_ECRD', '_KEY', D)][2] // 4}i", pay(("_ECRD", "_KEY", D)))
        if not want <= set(ek):
            raise ValueError(f"elements without an orientation row: {sorted(want - set(ek))[:10]}")
        start, plen = by[("_ECRD", "_BETAANGLE", D)][1], by[("_ECRD", "_BETAANGLE", D)][2]
        beta = list(struct.unpack(f"<{plen // 8}d", raw[start:start + plen]))
        for i, k in enumerate(ek):
            if k in want and beta[i] != 0.0:
                beta[i], turned = 0.0, turned + 1
        raw[start:start + plen] = struct.pack(f"<{len(beta)}d", *beta)

    order = [b[0] for b in blocks]
    at = next(b[0] for b in blocks if b[4] == "_GRVT")
    if blocks[order.index(at) - 1][4] != "_GCONS":
        raise ValueError("unexpected table order (the gravity table does not follow the constraint table)")
    out = bytes(raw[:at]) + _force_table(rows) + bytes(raw[at:])
    with open(output_gts, "wb") as fh:
        fh.write(out)

    nb = parse(out)
    same = [(b[3], b[4], b[5], b[2]) for b in nb if b[4] != "_GFORC"] == [(b[3], b[4], b[5], b[2]) for b in blocks]
    name_of = {k: n for n, k in lsets.items()}
    tot = {}
    for r in rows:
        t = tot.setdefault(name_of[r["lset"]], {"records": 0, "nodes": 0, "sum_fx_N": 0.0, "sum_fy_N": 0.0, "sum_fz_N": 0.0})
        t["records"] += 1
        t["nodes"] += len(r["nodes"])
        for c in "xyz":
            t[f"sum_f{c}_N"] += r[f"f{c}"] * len(r["nodes"])
    return {"output_gts": output_gts, "bytes": len(out), "bytes_added": len(out) - len(raw), "other_tables_unchanged": same,
            "force_records": len(rows), "force_unit_given": force_unit, "stored_unit": "N", "by_load_set": tot,
            "beams_set_upright": turned,
            "next": "open a COPY in a scratch GTS NX instance and read the deck it writes (FORCE and LOAD cards) before using the file"}
