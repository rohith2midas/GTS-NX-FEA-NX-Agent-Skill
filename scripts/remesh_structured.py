"""Replace the mesh on a box-shaped solid with a structured grid of 8-node hexahedra.

Deletes every element and node in the model, then writes the new grid directly as
NODE / ELEM / MSET records. Only valid for an axis-aligned box.
"""
import json
import sys

import nx

SIZE = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
SOLID_NAME = "Soil Layer"
PROP_NAME = "Soil (MC)"
MSET_NAME = f"Soil Mesh {SIZE:g}m"
CHUNK = 1000


def chunks(seq, n=CHUNK):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def delete_all(collection, keys):
    for part in chunks(sorted(keys, key=int)):
        nx._http("DELETE", "/db/" + collection, json.dumps({"Assign": {str(k): {} for k in part}}))


geom = nx.db_get("GEOM")
gkey, solid = next(((k, r) for k, r in geom.items() if str(r.get("NAME", "")) == SOLID_NAME), (None, None))
if not solid:
    sys.exit(f"Solid {SOLID_NAME!r} not found.")
props = nx.db_get("PROP")
pk = next((int(k) for k, r in props.items() if str(r.get("NAME", "")) == PROP_NAME), None)
if pk is None:
    sys.exit(f"Property {PROP_NAME!r} not found.")

q = nx.op(nx.GEOM_QUERY, {"targets": [solid["HITEM"]], "include_faces": False})
if isinstance(q.get("Message"), str):
    q = json.loads(q["Message"])
body = q["bodies"][0]
lo, hi = body["bbox"]["min"], body["bbox"]["max"]
counts = []
for a, b in zip(lo, hi):
    n = (b - a) / SIZE
    if abs(n - round(n)) > 1e-6:
        sys.exit(f"Size {SIZE} does not divide the box side {b - a} evenly.")
    counts.append(int(round(n)))
nx_, ny_, nz_ = counts
print(f"box {lo} .. {hi} -> {nx_} x {ny_} x {nz_} elements of {SIZE:g} m", flush=True)

# 1. Remove the existing mesh.
old_elems, old_nodes = nx.db_get("ELEM"), nx.db_get("NODE")
print(f"deleting {len(old_elems)} elements and {len(old_nodes)} nodes", flush=True)
delete_all("ELEM", list(old_elems))
delete_all("NODE", list(old_nodes))
left_e, left_n = nx.db_get("ELEM"), nx.db_get("NODE")
print(f"after delete: {len(left_e)} elements, {len(left_n)} nodes", flush=True)
if left_e or left_n:
    sys.exit("Old mesh was not fully removed - stopping before writing anything.")

# 2. Nodes on a regular grid.
def nid(i, j, k):
    return 1 + i + (nx_ + 1) * (j + (ny_ + 1) * k)


node_rows = {}
for k in range(nz_ + 1):
    for j in range(ny_ + 1):
        for i in range(nx_ + 1):
            node_rows[str(nid(i, j, k))] = {"POS": [lo[0] + i * SIZE, lo[1] + j * SIZE, lo[2] + k * SIZE]}
for part in chunks(list(node_rows)):
    nx.db_add("NODE", {key: node_rows[key] for key in part})

# 3. Hexahedra: bottom face counter-clockwise seen from above, then the top face.
elem_rows = {}
eid = 0
for k in range(nz_):
    for j in range(ny_):
        for i in range(nx_):
            eid += 1
            elem_rows[str(eid)] = {"TYPE": nx.ELEM_HEXA8, "PROPERTY": pk, "NODE_KEY_ARRAY": [
                nid(i, j, k), nid(i + 1, j, k), nid(i + 1, j + 1, k), nid(i, j + 1, k),
                nid(i, j, k + 1), nid(i + 1, j, k + 1), nid(i + 1, j + 1, k + 1), nid(i, j + 1, k + 1)]}
for part in chunks(list(elem_rows)):
    nx.db_add("ELEM", {key: elem_rows[key] for key in part})

# 4. Put them in one mesh set linked to the solid; drop mesh sets left empty.
msets = nx.db_get("MSET")
for key, row in msets.items():
    if str(row.get("NAME", "")) != "Default Mesh Set":
        nx._http("DELETE", f"/db/MSET/{key}")
msets = nx.db_get("MSET")
mk = max([0] + [int(k) for k in msets]) + 1
nx.db_add(f"MSET/{mk}", {"NAME": MSET_NAME, "COLOR": 15902410, "PARENT_MSET_KEY": 0, "GEOM_KEY": int(gkey),
                         "NODE_KEY_ARRAY": [int(k) for k in node_rows],
                         "ELEM_KEY_ARRAY": [int(k) for k in elem_rows]})

try:
    nx.op(nx.REGEN, {}, raw=True)
    nx.op(nx.VIEWPOINT, {"idx": 5}, raw=True)
except nx.BridgeError as e:
    print("view refresh:", e)
print(f"wrote {len(node_rows)} nodes and {len(elem_rows)} elements into mesh set {mk} {MSET_NAME!r}", flush=True)
