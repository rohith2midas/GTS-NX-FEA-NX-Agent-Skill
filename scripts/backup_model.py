"""Dump every readable collection of the connected GTS NX model to one JSON file."""
import json, os, sys
sys.path.insert(0, os.path.expanduser(r"~\.claude\skills\gts-nx\scripts"))
import nx
COLLS = ["PROJ", "GEOM", "GKEY", "MATL", "PROP", "NODE", "ELEM", "MSET", "LSET", "BSET", "GCONS", "GRVT",
         "GPRST", "STAG", "SSET", "GTMCAS", "GTACTR", "GTOCTR", "CHMT"]
out = {}
for c in COLLS:
    try:
        out[c] = nx.db_get(c)
    except nx.BridgeError as e:
        out[c] = {"_error": str(e)}
    print(c, len(out[c]) if isinstance(out[c], dict) else out[c], flush=True)
geo = [r["HITEM"] for r in out["GEOM"].values() if r.get("HITEM") is not None]
try:
    out["_GEOM_QUERY"] = nx.op(nx.GEOM_QUERY, {"targets": geo, "include_faces": False})
except nx.BridgeError as e:
    out["_GEOM_QUERY"] = {"_error": str(e)}
with open(sys.argv[1], "w", encoding="utf-8") as f:
    json.dump(out, f)
print("wrote", sys.argv[1], os.path.getsize(sys.argv[1]), "bytes")
