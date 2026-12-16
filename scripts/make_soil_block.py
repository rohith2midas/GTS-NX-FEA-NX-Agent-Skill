"""Create a rectangular soil solid: WIDTH_X x WIDTH_Y in plan, DEPTH down from Z=0."""
import json
import sys

import nx

WIDTH_X, WIDTH_Y, DEPTH = 20.0, 20.0, 10.0
NAME = "Soil Layer"


def show(label, value, limit=400):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    print(f"{label}: {text[:limit]}", flush=True)


def hitems(geom):
    return {row.get("HITEM") for row in geom.values() if row.get("HITEM") is not None}


unit = nx.op(nx.UNIT, None)
show("unit", unit)
dist = None
if isinstance(unit, dict):
    dist = unit.get("DIST")
    if dist is None and isinstance(unit.get("Message"), str):
        try:
            dist = json.loads(unit["Message"]).get("DIST")
        except ValueError:
            pass
if str(dist).upper() != "M":
    sys.exit(f"Length unit is {dist!r}, not m - stopping before creating anything.")

geom0 = nx.db_get("GEOM")
if any(str(r.get("NAME", "")) == NAME for r in geom0.values()):
    sys.exit(f"A shape named {NAME!r} already exists - stopping.")
before = hitems(geom0)

# 1. Rectangle outline on the ground surface (Z = 0).
pts = [(0, 0), (WIDTH_X, 0), (WIDTH_X, WIDTH_Y), (0, WIDTH_Y)]
r = nx.op(nx.LINES, {
    "NAME": "SoilOutline", "NAME_PREFIX": "SoilOutline",
    "POINTS": [{"X": x, "Y": y, "Z": 0.0} for x, y in pts],
    "EDGES": [[0, 1], [1, 2], [2, 3], [3, 0]],
})
show("lines", r)
geom1 = nx.db_get("GEOM")
edges = sorted(hitems(geom1) - before)
show("new edge items", edges)
if not edges:
    sys.exit("No outline edges were created.")

# 2. Face from the outline.
r = nx.op(nx.FACE_BY_EDGES, {"EDGE_HITEM": edges, "TOLERANCE": 1e-5, "NAME": "SoilTopFace"})
show("face", r)
geom2 = nx.db_get("GEOM")
face = next((row for row in geom2.values() if str(row.get("NAME", "")) == "SoilTopFace"), None)
if not face:
    sys.exit("Face was not created (outline edges were left in the model).")
gkey = nx.db_get("GKEY")
sub = next((k for k, v in gkey.items() if v.get("BODY") == face["HITEM"] and v.get("ITEM_TYPE") == 3), None)
if sub is None:
    sys.exit("Could not find the face's sub-item to extrude.")

# 3. Extrude the face downward into a solid.
r = nx.op(nx.EXTRUDE, {
    "TARGET_HITEM": [int(sub)], "DIRECTION": {"X": 0, "Y": 0, "Z": -1},
    "LENGTH": DEPTH, "SOLID": True, "NAME": NAME,
})
show("extrude", r)

# 4. Remove the construction outline and face, leaving only the solid.
r = nx.op(nx.GEOM_DELETE, {"TARGET_HITEM": edges + [face["HITEM"]]})
show("cleanup", r)

geom3 = nx.db_get("GEOM")
solid = next((row for row in geom3.values() if str(row.get("NAME", "")) == NAME), None)
show("solid row", solid)
show("all shapes now", [{"NAME": v.get("NAME"), "TYPE": v.get("TYPE"), "HITEM": v.get("HITEM")} for v in geom3.values()])

try:
    nx.op(nx.REGEN, {}, raw=True)
    nx.op(nx.VIEWPOINT, {"idx": 5}, raw=True)
except nx.BridgeError as e:
    show("view refresh", str(e))

if solid:
    try:
        show("query", nx.op(nx.GEOM_QUERY, {"targets": [solid["HITEM"]], "include_faces": False}), 900)
    except nx.BridgeError as e:
        show("query", str(e))
print("DONE" if solid else "FAILED: solid not found", flush=True)
