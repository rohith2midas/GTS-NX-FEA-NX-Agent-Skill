"""Step 1 of the footing model: gravity along -Z and a soil grid with nodes under the footing.

The soil stays at 2 m, with two extra grid lines in X and in Y (at 9 m and 11 m) so a
2 x 2 m footing centred at (10, 10) lands exactly on soil nodes.
"""
import json
import sys

import nx

XS = [0, 2, 4, 6, 8, 9, 10, 11, 12, 14, 16, 18, 20]
YS = list(XS)
ZS = [-10, -8, -6, -4, -2, 0]
SOLID_NAME, SOIL_PROP, SOIL_MSET = "Soil Layer", "Soil (MC)", "Soil"
CHUNK = 1000


def chunks(seq, n=CHUNK):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def delete_all(collection, keys):
    for part in chunks(sorted(keys, key=int)):
        nx._http("DELETE", "/db/" + collection, json.dumps({"Assign": {str(k): {} for k in part}}))


def nid(i, j, k):
    return 1 + i + len(XS) * (j + len(YS) * k)


if __name__ == "__main__":
    # Gravity: the solid was built with depth along Z, so the project must use Z as vertical.
    proj = nx.db_get("PROJ")["1"]
    if proj.get("GRAVITY_DIR") != 1:
        proj["GRAVITY_DIR"] = 1
        nx.db_set("PROJ", {"1": proj})
    print("project GRAVITY_DIR now", nx.db_get("PROJ")["1"]["GRAVITY_DIR"], "(1 = Z)", flush=True)
    for key, row in nx.db_get("GRVT").items():
        if (row.get("GX"), row.get("GY"), row.get("GZ")) != (0.0, 0.0, -1.0):
            row.update({"GX": 0.0, "GY": 0.0, "GZ": -1.0})
            nx.db_set("GRVT", {key: row})
    print("gravity rows", json.dumps(nx.db_get("GRVT")), flush=True)

    geom = nx.db_get("GEOM")
    gkey = next((k for k, r in geom.items() if str(r.get("NAME", "")) == SOLID_NAME), None)
    props = nx.db_get("PROP")
    pk = next((int(k) for k, r in props.items() if str(r.get("NAME", "")) == SOIL_PROP), None)
    if gkey is None or pk is None:
        sys.exit("Soil solid or soil property not found.")

    old_e, old_n = nx.db_get("ELEM"), nx.db_get("NODE")
    print(f"deleting {len(old_e)} elements and {len(old_n)} nodes", flush=True)
    delete_all("ELEM", list(old_e))
    delete_all("NODE", list(old_n))
    if nx.db_get("ELEM") or nx.db_get("NODE"):
        sys.exit("Old mesh was not fully removed - stopping.")
    for key, row in nx.db_get("MSET").items():
        if str(row.get("NAME", "")) != "Default Mesh Set":
            nx._http("DELETE", f"/db/MSET/{key}")

    nodes = {}
    for k, z in enumerate(ZS):
        for j, y in enumerate(YS):
            for i, x in enumerate(XS):
                nodes[str(nid(i, j, k))] = {"POS": [float(x), float(y), float(z)]}
    for part in chunks(list(nodes)):
        nx.db_add("NODE", {key: nodes[key] for key in part})

    elems, eid = {}, 0
    for k in range(len(ZS) - 1):
        for j in range(len(YS) - 1):
            for i in range(len(XS) - 1):
                eid += 1
                elems[str(eid)] = {"TYPE": nx.ELEM_HEXA8, "PROPERTY": pk, "NODE_KEY_ARRAY": [
                    nid(i, j, k), nid(i + 1, j, k), nid(i + 1, j + 1, k), nid(i, j + 1, k),
                    nid(i, j, k + 1), nid(i + 1, j, k + 1), nid(i + 1, j + 1, k + 1), nid(i, j + 1, k + 1)]}
    for part in chunks(list(elems)):
        nx.db_add("ELEM", {key: elems[key] for key in part})

    mk = max([0] + [int(k) for k in nx.db_get("MSET")]) + 1
    nx.db_add(f"MSET/{mk}", {"NAME": SOIL_MSET, "COLOR": 15902410, "PARENT_MSET_KEY": 0, "GEOM_KEY": int(gkey),
                             "NODE_KEY_ARRAY": [int(k) for k in nodes], "ELEM_KEY_ARRAY": [int(k) for k in elems]})
    print(f"soil: {len(nodes)} nodes, {len(elems)} elements in mesh set {mk} {SOIL_MSET!r}", flush=True)
