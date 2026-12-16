"""Small client for the GTS NX bridge relay (relay.py must be running)."""
import json
import os
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:" + os.environ.get("GTSNX_BRIDGE_PORT", "10124")
_HERE = os.path.dirname(os.path.abspath(__file__))
def _get_token():
    p = os.path.join(_HERE, "token.txt")
    return open(p, encoding="utf-8").read().strip() if os.path.exists(p) else ""

# Operation numbers used by GTS NX's in-app API channel.
LINES, ARC, INTERSECT, FACE_BY_EDGES, EXTRUDE, GEOM_DELETE, GEOM_QUERY = 11, 12, 13, 14, 15, 16, 17
SIZE_CONTROL, GEN_1D, GEN_2D, CREATE_1D, MODIFY_PROPERTY, CHANGE_ORDER = 21, 22, 23, 24, 25, 26
INTERFACE, UNIT, REGEN, VIEWPOINT = 31, 41, 51, 52

# ELEM "TYPE" codes, read from a mesh GTS NX generated itself (Auto-Mesh 3D).
# GTS NX does not validate TYPE on write, so only use codes listed here.
# Hexa node order: four bottom-face nodes counter-clockwise seen from above, then the four above them.
ELEM_TETRA4, ELEM_PYRAMID5, ELEM_WEDGE6, ELEM_HEXA8 = 8, 10, 12, 14


class BridgeError(RuntimeError):
    pass


def _http(method, path, body=None, timeout=180):
    data = None if body is None else body.encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("X-Bridge-Token", _get_token())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise BridgeError(f"{method} {path}: HTTP {e.code} {e.read().decode('utf-8', 'replace')}")
    if not out.get("ok"):
        raise BridgeError(f"{method} {path}: {out}")
    return out["data"] if "data" in out else out.get("text", "")


def status():
    return _http("GET", "/status")


def db_get(collection):
    """Return the rows of one collection as {key: row}."""
    out = _http("GET", "/db/" + collection)
    if isinstance(out, dict) and "error" in out:
        raise BridgeError(f"GET {collection}: {out['error']}")
    return out.get(collection, {}) if isinstance(out, dict) else out


def db_add(collection, rows):
    return _http("POST", "/db/" + collection, json.dumps({"Assign": rows}))


def db_set(collection, rows):
    return _http("PUT", "/db/" + collection, json.dumps({"Assign": rows}))


def op(number, argument=None, raw=False):
    """Run one operation. Returns GTS NX's answer, JSON-decoded when possible."""
    body = argument if raw else {"Argument": argument}
    out = _http("POST", f"/op/{number}", json.dumps(body))
    if isinstance(out, str):
        try:
            out = json.loads(out)
        except ValueError:
            return out
    if isinstance(out, dict) and "error" in out:
        raise BridgeError(f"op {number}: {out['error']}")
    return out
