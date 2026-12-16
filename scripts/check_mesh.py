"""Summarise the mesh in the open model: counts, element types, extent, edge lengths."""
import collections
import itertools
import json
import math

import nx

nodes = nx.db_get("NODE")
elems = nx.db_get("ELEM")
msets = nx.db_get("MSET")
print("nodes", len(nodes), "| elements", len(elems), flush=True)
if not elems:
    raise SystemExit("No elements in the model.")

pos = {int(k): v["POS"] for k, v in nodes.items() if v.get("POS")}
lo = [min(p[i] for p in pos.values()) for i in range(3)]
hi = [max(p[i] for p in pos.values()) for i in range(3)]
print("node extent  min", [round(v, 4) for v in lo], " max", [round(v, 4) for v in hi])

by = collections.Counter((e.get("TYPE"), len(e.get("NODE_KEY_ARRAY", [])), str(e.get("PROPERTY"))) for e in elems.values())
for (typ, nn, prop), n in by.most_common():
    print(f"  TYPE {typ}  nodes/elem {nn}  property {prop!r}: {n} elements")

print("mesh sets:")
for k, s in msets.items():
    print(f"  {k}: {s.get('NAME')!r}  elements {len(s.get('ELEM_KEY_ARRAY', []))}  nodes {len(s.get('NODE_KEY_ARRAY', []))}")

sample = next(iter(elems.items()))
print("sample element", sample[0], json.dumps(sample[1]))
print("  its node coordinates", [pos.get(int(n)) for n in sample[1]["NODE_KEY_ARRAY"]])

# Edge lengths: for each element, distances between node pairs that differ along one axis only
# are exact edges for an axis-aligned grid; otherwise fall back to nearest-neighbour distance.
lengths = []
axis_aligned = 0
for e in elems.values():
    pts = [pos[int(n)] for n in e["NODE_KEY_ARRAY"] if int(n) in pos]
    corner = pts[:8] if len(pts) >= 8 else pts
    d = sorted(math.dist(a, b) for a, b in itertools.combinations(corner, 2))
    if not d:
        continue
    n_edges = {4: 6, 5: 8, 6: 9, 8: 12}.get(len(corner), len(corner))
    lengths.extend(d[:n_edges])
    if len(corner) == 8:
        xs = {round(p[0], 6) for p in corner}; ys = {round(p[1], 6) for p in corner}; zs = {round(p[2], 6) for p in corner}
        if len(xs) == 2 and len(ys) == 2 and len(zs) == 2:
            axis_aligned += 1
lengths.sort()
n = len(lengths)
print(f"edge length  min {lengths[0]:.4f}  median {lengths[n // 2]:.4f}  mean {sum(lengths) / n:.4f}  max {lengths[-1]:.4f}")
print("axis-aligned 8-node bricks:", axis_aligned, "of", len(elems))

used = {int(nk) for e in elems.values() for nk in e["NODE_KEY_ARRAY"]}
print("nodes not used by any element:", len(set(pos) - used))
