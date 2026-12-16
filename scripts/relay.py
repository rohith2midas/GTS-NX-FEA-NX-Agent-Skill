"""Local relay between an outside client and GTS NX's in-app API channel.

GTS NX exposes its model API to the SmartTools pages through the embedded
browser's message channel only. `nx_bridge.js`, loaded by a SmartTools page,
long-polls this relay for commands, forwards each one over that channel and
posts the answer back.

Page side (no token, CORS open, loopback only):
    GET  /bridge/poll      -> 200 {id, op, target, body, timeout_ms} | 204
    POST /bridge/result    <- {id, text} | {id, error}

Client side (needs the X-Bridge-Token header; token is in token.txt):
    GET    /status
    GET    /db/<target>            op 1  read
    POST   /db/<target>            op 2  add     body: {"Assign": {...}}
    PUT    /db/<target>            op 3  modify  body: {"Assign": {...}}
    DELETE /db/<target>            op 4  delete  body optional
    POST   /op/<number>            geometry / mesh / view operations
                                   body: {"Argument": ...}
    POST   /call                   {"op": n, "target": "", "body": "", "timeout": s}
"""
import itertools
import json
import os
import queue
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

HOST = "127.0.0.1"
PORT = int(os.environ.get("GTSNX_BRIDGE_PORT", "10124"))
HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(HERE, "token.txt")

POLL_SECONDS = 10       # how long one page poll is held open
CONNECTED_WITHIN = 4    # page counts as connected if it polled this recently
DEFAULT_TIMEOUT = 120   # seconds to wait for GTS NX to answer one command

DB_METHOD_OP = {"GET": 1, "POST": 2, "PUT": 3, "DELETE": 4}

pending = queue.Queue()
waiters = {}
lock = threading.Lock()
call_lock = threading.Lock()   # GTS NX handles one API call at a time
ids = itertools.count(900000001)
page = {"last_poll": 0.0, "page": "", "polls": 0, "calls": 0}


def load_token():
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "r", encoding="utf-8") as f:
            tok = f.read().strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(24)
    with open(TOKEN_FILE, "w", encoding="utf-8") as f:
        f.write(tok)
    return tok


TOKEN = load_token()


def connected():
    return (time.time() - page["last_poll"]) <= CONNECTED_WITHIN


def run_command(op, target, body, timeout):
    """Queue one command for the page and wait for GTS NX's answer."""
    if not connected():
        return 503, {"ok": False, "error": "bridge page is not connected"}
    with call_lock:
        cid = str(next(ids))
        ev = threading.Event()
        with lock:
            waiters[cid] = {"ev": ev, "res": None}
        pending.put({"id": cid, "op": op, "target": target or "",
                     "body": body or "", "timeout_ms": int(timeout * 1000)})
        answered = ev.wait(timeout + 5)
        with lock:
            w = waiters.pop(cid, None)
    page["calls"] += 1
    if not answered or not w or w["res"] is None:
        return 504, {"ok": False, "error": "no answer from GTS NX in time"}
    res = w["res"]
    if "error" in res:
        return 502, {"ok": False, "error": str(res["error"])}
    text = res.get("text", "")
    try:
        return 200, {"ok": True, "data": json.loads(text)}
    except (ValueError, TypeError):
        return 200, {"ok": True, "text": text}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    # ---- plumbing -------------------------------------------------------
    def _send(self, code, obj=None, cors=False):
        data = b"" if obj is None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
        if data:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n).decode("utf-8") if n else ""

    def _authorized(self):
        return secrets.compare_digest(self.headers.get("X-Bridge-Token") or "", TOKEN)

    # ---- page side ------------------------------------------------------
    def _poll(self, query):
        page["page"] = (query.get("page") or [""])[0]
        page["polls"] += 1
        deadline = time.time() + POLL_SECONDS
        while time.time() < deadline:
            page["last_poll"] = time.time()
            try:
                cmd = pending.get(timeout=1.0)
            except queue.Empty:
                continue
            with lock:
                alive = cmd["id"] in waiters
            if alive:   # skip commands whose caller already gave up
                page["last_poll"] = time.time()
                return self._send(200, cmd, cors=True)
        page["last_poll"] = time.time()
        self._send(204, cors=True)

    def _result(self):
        try:
            res = json.loads(self._body())
            cid = str(res.get("id"))
        except (ValueError, AttributeError):
            return self._send(400, {"ok": False}, cors=True)
        with lock:
            w = waiters.get(cid)
            if w:
                w["res"] = res
                w["ev"].set()
        self._send(200, {"ok": True}, cors=True)

    # ---- routing --------------------------------------------------------
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _route(self, method):
        parts = urlsplit(self.path)
        path = parts.path
        if path == "/bridge/poll" and method == "GET":
            return self._poll(parse_qs(parts.query))
        if path == "/bridge/result" and method == "POST":
            return self._result()

        if not self._authorized():
            self._body()
            return self._send(401, {"ok": False, "error": "missing or wrong X-Bridge-Token"})

        if path == "/status" and method == "GET":
            return self._send(200, {"ok": True, "connected": connected(),
                                    "page": page["page"], "polls": page["polls"],
                                    "calls": page["calls"]})
        if path.startswith("/db/") and method in DB_METHOD_OP:
            target = unquote(path[4:]) + ("?" + parts.query if parts.query else "")
            code, out = run_command(DB_METHOD_OP[method], target, self._body(), DEFAULT_TIMEOUT)
            return self._send(code, out)
        if path.startswith("/op/") and method == "POST":
            try:
                op = int(path[4:])
            except ValueError:
                return self._send(400, {"ok": False, "error": "op must be a number"})
            code, out = run_command(op, "", self._body(), DEFAULT_TIMEOUT)
            return self._send(code, out)
        if path == "/call" and method == "POST":
            try:
                req = json.loads(self._body() or "{}")
                op = int(req["op"])
            except (ValueError, KeyError, TypeError):
                return self._send(400, {"ok": False, "error": "need JSON with a numeric op"})
            body = req.get("body", "")
            if not isinstance(body, str):
                body = json.dumps(body, ensure_ascii=False)
            code, out = run_command(op, req.get("target", ""), body,
                                    float(req.get("timeout", DEFAULT_TIMEOUT)))
            return self._send(code, out)
        self._body()
        self._send(404, {"ok": False, "error": "unknown route"})

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_DELETE(self):
        self._route("DELETE")


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    print(f"GTS NX bridge relay listening on http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
