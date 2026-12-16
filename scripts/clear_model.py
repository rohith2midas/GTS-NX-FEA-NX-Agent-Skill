"""Remove everything from the connected GTS NX model except project settings, the default
mesh set, the "Default Self-Weight" load set and its gravity row. Run backup_model.py first."""
import json, os, sys
sys.path.insert(0, os.path.expanduser(r"~\.claude\skills\gts-nx\scripts"))
import nx

def wipe(coll, keep=lambda k, r: False):
    rows = nx.db_get(coll)
    keys = [k for k, r in rows.items() if not keep(k, r)]
    for i in range(0, len(keys), 1000):
        part = keys[i:i + 1000]
        try:
            nx._http("DELETE", "/db/" + coll, json.dumps({"Assign": {k: {} for k in part}}))
        except nx.BridgeError as e:
            print(coll, "bulk delete failed:", e)
    left = [k for k, r in nx.db_get(coll).items() if not keep(k, r)]
    for k in left:                      # fall back to one row at a time
        try:
            nx._http("DELETE", f"/db/{coll}/{k}")
        except nx.BridgeError as e:
            print(coll, k, "delete failed:", e)
    after = nx.db_get(coll)
    print(f"{coll}: {len(rows)} -> {len(after)}", [r.get("NAME") for r in after.values()][:6], flush=True)

wipe("GTMCAS"); wipe("SSET"); wipe("STAG"); wipe("GTACTR")
wipe("GCONS"); wipe("BSET")
wipe("LSET", keep=lambda k, r: r.get("NAME") == "Default Self-Weight")
wipe("MSET", keep=lambda k, r: r.get("NAME") == "Default Mesh Set")
wipe("ELEM"); wipe("NODE"); wipe("PROP"); wipe("MATL")
geo = [r["HITEM"] for r in nx.db_get("GEOM").values() if r.get("HITEM") is not None]
if geo:
    print("geom delete:", nx.op(nx.GEOM_DELETE, {"TARGET_HITEM": geo}))
print("GEOM left:", [(k, r.get("NAME")) for k, r in nx.db_get("GEOM").items()])
try:
    nx.op(nx.REGEN, {}, raw=True)
except nx.BridgeError as e:
    print("regen:", e)
print({c: len(nx.db_get(c)) for c in ("GEOM", "GKEY", "MATL", "PROP", "NODE", "ELEM", "MSET", "LSET", "BSET",
                                      "GCONS", "GRVT", "STAG", "SSET", "GTMCAS", "GTACTR", "GTOCTR")})
