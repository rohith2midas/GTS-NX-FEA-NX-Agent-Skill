"""The API bridge route as plain functions: relay control and reads / writes of the model in the ACTIVE tab of the
GTS NX window whose NX GeoTech page is open. Uses scripts/nx.py and scripts/relay.py of this skill."""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(SKILL, "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)
import nx  # noqa: E402

READABLE = ["PROJ", "GEOM", "GKEY", "MATL", "PROP", "NODE", "ELEM", "MSET", "LSET", "BSET", "GCONS", "GRVT", "GPRST",
            "STAG", "SSET", "GTMCAS", "GTACTR", "GTOCTR", "CHMT"]
OPS = {"LINES": 11, "ARC": 12, "INTERSECT": 13, "FACE_BY_EDGES": 14, "EXTRUDE": 15, "GEOM_DELETE": 16, "GEOM_QUERY": 17,
       "SIZE_CONTROL": 21, "GEN_1D": 22, "GEN_2D": 23, "CREATE_1D": 24, "MODIFY_PROPERTY": 25, "CHANGE_ORDER": 26,
       "INTERFACE": 31, "UNIT": 41, "REGEN": 51, "VIEWPOINT": 52}
_started = {"proc": None, "log": None}


def _raw(method, path, timeout=6):
    req = urllib.request.Request(nx.BASE + path, method=method)
    req.add_header("X-Bridge-Token", nx._get_token())
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def relay_state():
    try:
        s = _raw("GET", "/status")
        return {"relay_running": True, "page_connected": bool(s.get("connected")), "detail": {k: v for k, v in s.items() if k != "ok"}}
    except urllib.error.HTTPError as e:
        return {"relay_running": True, "page_connected": False, "detail": f"HTTP {e.code} (a relay with another token?)"}
    except Exception as e:
        return {"relay_running": False, "page_connected": False, "detail": type(e).__name__}


def start_relay():
    st = relay_state()
    if st["relay_running"]:
        return {**st, "started_now": False}
    log = os.path.join(tempfile.gettempdir(), "gtsnx_relay.log")
    fh = open(log, "a")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    _started["proc"] = subprocess.Popen([sys.executable, "-u", os.path.join(SCRIPTS, "relay.py")], stdout=fh, stderr=fh,
                                        stdin=subprocess.DEVNULL, cwd=SCRIPTS, creationflags=flags, close_fds=True)
    _started["log"] = log
    for _ in range(30):
        time.sleep(0.3)
        st = relay_state()
        if st["relay_running"]:
            break
    return {**st, "started_now": True, "relay_pid": _started["proc"].pid, "log": log,
            "note": "the page connects within a few seconds if Tools > NX GeoTech > 2D is open in a GTS NX window"}


def stop_relay():
    p = _started["proc"]
    if p is None or p.poll() is not None:
        return {"stopped": False, "note": "this server did not start the running relay (if any); it was left alone"}
    p.terminate()
    _started["proc"] = None
    return {"stopped": True}


def _short(v, max_list):
    if isinstance(v, list):
        if len(v) > max_list:
            return {"_list_length": len(v), "_first": [_short(x, max_list) for x in v[:max_list]]}
        return [_short(x, max_list) for x in v]
    if isinstance(v, dict):
        return {k: _short(x, max_list) for k, x in v.items()}
    return v


def identify():
    """What identifies the model the bridge is talking to right now."""
    out = {"units": nx.op(nx.UNIT, None)}
    proj = nx.db_get("PROJ").get("1", {})
    out["project"] = {k: proj.get(k) for k in ("MODEL_TYPE", "GRAVITY_DIR", "GRAVITY_ACC", "FILE_VERSION")}
    out["project"]["model"] = {0: "3D", 1: "2D"}.get(proj.get("MODEL_TYPE"), proj.get("MODEL_TYPE"))
    out["project"]["gravity_axis"] = {0: "Y", 1: "Z"}.get(proj.get("GRAVITY_DIR"), proj.get("GRAVITY_DIR"))
    counts = {}
    for c in ("MATL", "PROP", "NODE", "ELEM", "MSET", "LSET", "BSET", "STAG", "GTMCAS"):
        counts[c] = len(nx.db_get(c))
    out["row_counts"] = counts
    out["mesh_sets"] = [r.get("NAME") for r in nx.db_get("MSET").values()][:40]
    return out


def get(collection, keys=None, fields=None, limit=50, max_list=20, count_only=False):
    rows = nx.db_get(collection)
    if not isinstance(rows, dict):
        return {"collection": collection, "value": rows}
    total = len(rows)
    if count_only:
        return {"collection": collection, "count": total}
    sel = [str(k) for k in keys] if keys else list(rows)
    missing = [k for k in sel if k not in rows]
    sel = [k for k in sel if k in rows]
    shown = sel if keys else sel[:limit]
    out = {}
    for k in shown:
        r = rows[k]
        if fields and isinstance(r, dict):
            r = {f: r.get(f) for f in fields}
        out[k] = _short(r, max_list)
    return {"collection": collection, "count": total, "returned": len(out), "truncated": len(shown) < len(sel),
            "missing_keys": missing, "rows": out}


def _read_back(collection, keys, max_list=20):
    rows = nx.db_get(collection)
    return {k: (_short(rows[k], max_list) if k in rows else "NOT PRESENT AFTER THE WRITE") for k in keys}


def write(mode, collection, rows):
    if not isinstance(rows, dict) or not rows:
        raise ValueError("rows must be a non-empty object {key: row}")
    before = len(nx.db_get(collection))
    fn = nx.db_add if mode == "add" else nx.db_set
    answer = fn(collection, rows)
    keys = [str(k) for k in rows]
    after = nx.db_get(collection)
    shown = keys[:10]
    return {"collection": collection, "mode": mode, "answer": answer, "count_before": before, "count_after": len(after),
            "keys_present_after": sum(1 for k in keys if k in after), "keys_written": len(keys),
            "read_back": {k: (_short(after[k], 20) if k in after else "NOT PRESENT AFTER THE WRITE") for k in shown},
            "note": "GTS NX drops unknown fields silently: compare the read-back with what you sent"}


def delete(collection, keys):
    keys = [str(k) for k in keys]
    if not keys:
        raise ValueError("no keys given")
    before = nx.db_get(collection)
    present = [k for k in keys if k in before]
    for i in range(0, len(present), 1000):
        nx._http("DELETE", "/db/" + collection, json.dumps({"Assign": {k: {} for k in present[i:i + 1000]}}))
    after = nx.db_get(collection)
    left = [k for k in present if k in after]
    for k in left:
        try:
            nx._http("DELETE", f"/db/{collection}/{k}")
        except nx.BridgeError:
            pass
    after = nx.db_get(collection)
    return {"collection": collection, "count_before": len(before), "count_after": len(after),
            "deleted": len([k for k in present if k not in after]), "still_present": [k for k in present if k in after][:20],
            "not_found": [k for k in keys if k not in before][:20]}


def operation(op, argument=None, raw=False):
    number = OPS.get(str(op).upper(), None) if not str(op).isdigit() else int(op)
    if number is None:
        raise ValueError(f"unknown operation {op!r}; names: {sorted(OPS)}")
    return {"operation": number, "answer": nx.op(number, argument, raw=raw)}


def backup(path):
    path = os.path.abspath(path)
    if os.path.exists(path):
        raise ValueError(f"{path} exists; choose a new name")
    out, counts = {}, {}
    for c in READABLE:
        try:
            out[c] = nx.db_get(c)
            counts[c] = len(out[c]) if isinstance(out[c], dict) else 1
        except nx.BridgeError as e:
            out[c] = {"_error": str(e)}
            counts[c] = "error"
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh)
    return {"path": path, "bytes": os.path.getsize(path), "row_counts": counts}
