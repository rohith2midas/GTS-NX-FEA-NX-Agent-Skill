"""Local stdio MCP server for the MIDAS GTS NX & FEA NX unified skill (40 tools behind one connection).

    python gts_nx_mcp.py                    serve locally over stdio (what an MCP client starts)
    python gts_nx_mcp.py --list             print the tools and exit (no connection)

Tool groups
    guide, guide_search      the skill's own documentation: workflows, rules, record formats
    bridge_*                 read and write the active model in a running GTS NX via the local API bridge
    gui_*                    save, open, run and inspect a GTS NX window by process id (Windows messages)
    gts_add_nodal_forces     patch _GFORC nodal forces and upright beam roll angle into a saved .gts file
    fea_inspect_model, fea_run_solver  MIDAS FEA NX (.fea) inspection & headless FEA NX MecSolver execution
    the 18 file/solver tools write .mec / .gts directly, solve headless with MecSolver, read .nfxp results

The server lives inside the skill folder and reads SKILL.md and references/ when asked, so it is never out of
step with the skill. Nothing is written to stdout except the MCP stream.
"""
import contextlib
import functools
import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
for p in (HERE, os.path.join(SKILL, "scripts"), os.path.join(SKILL, "scripts", "filetools")):
    if p not in sys.path:
        sys.path.insert(0, p)

from mcp.server.mcpserver import MCPServer, Image  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

with contextlib.redirect_stdout(sys.stderr):
    import bridge_tools as B  # noqa: E402
    import fea_nx as F  # noqa: E402
    import gui_tools as G  # noqa: E402
    import gts_patch as P  # noqa: E402
    import server as FILETOOLS  # noqa: E402  (the midas-gts-nx tool functions; importing starts nothing)

INSTRUCTIONS = """Unified MIDAS GTS NX MCP server. Call guide("overview") before the first modelling step of a session for the full workflow and rules.

Live GTS NX API (bridge_* tools) reads and writes the model in the ACTIVE tab of a running GTS NX window.
It needs the local relay (bridge_start) and the page Tools > NX GeoTech > 2D open in that window. Call bridge_status first and
again before every batch of writes: it tells you which model and which units you are talking to. Values go in the
session's units. Read back what you write. The API refuses nodal forces, pressures, beam orientation, functions and 3D
meshing.

Direct file & solver tools (create_3d_gts_model, create_2d_slope_model, export_*, inspect_*, modify_mec_model, run_mec_solver,
extract_nfxp_*) write the solver deck (.mec) and project file (.gts) directly, solve headless and read results.
No GTS NX window is needed. File and deck values are always SI (N and m).

Combined workflow: build through the live API, gui_save_as, gts_add_nodal_forces for what the API refused, verify the deck from a
scratch copy, gui_open the finished file, gui_perform.

Rules of the person this was built for: loads are real load records in load sets that stages switch on and off, never a
stand-in; structural members are defined as a GUI user would define them; say what you are about to do in their window
and where a file will be saved before doing it; never overwrite or regenerate a file they have opened; report which
solver build a result came from; lead a report with whether it worked and list what is unverified.

Record formats, type codes and file table layouts are not documented anywhere else and GTS NX accepts wrong values
silently: use guide("api-notes") / guide_search before writing a record type or card you have not written before."""

mcp = MCPServer(
    name="gts-nx",
    title="MIDAS GTS NX - API bridge and direct file writing",
    description="Build, change, solve and post-process MIDAS GTS NX models: through the running program's API bridge, by writing .mec / .gts files directly, or both.",
    instructions=INSTRUCTIONS,
    version="1.0.0",
)


def tool(structured=None):
    """Register a function as a tool. Stray prints go to stderr (stdout is the MCP stream), and every failure
    reaches the caller with its own message instead of the library's generic one."""
    def deco(fn):
        @functools.wraps(fn)
        def run(*a, **kw):
            with contextlib.redirect_stdout(sys.stderr):
                try:
                    return fn(*a, **kw)
                except ToolError:
                    raise
                except B.nx.BridgeError as e:
                    msg, hint = str(e), ""
                    if "not connected" in msg:
                        hint = (" | The NX GeoTech page is not connected: in the GTS NX window open Tools > NX GeoTech > 2D and "
                                "leave it on its first page (bridge_status shows the state).")
                    elif "Wrong request target" in msg:
                        hint = " | This collection is refused by the API channel (guide('api-notes'), section 2)."
                    raise ToolError(msg + hint) from None
                except Exception as e:  # noqa: BLE001
                    msg = f"{type(e).__name__}: {e}"
                    if "10061" in msg or "refused" in msg.lower():
                        msg = "the relay is not running: call bridge_start"
                    raise ToolError(msg[:1500]) from None
        return mcp.tool(structured_output=structured)(run)
    return deco


# ---------------------------------------------------------------------------------------------- knowledge
TOPICS = {"overview": "SKILL.md", "bridge": os.path.join("references", "bridge-route.md"),
          "api-notes": os.path.join("references", "api-notes.md"), "file-route": os.path.join("references", "file-route.md"),
          "fea-nx": os.path.join("references", "fea-nx.md")}


def _lines(topic):
    with open(os.path.join(SKILL, TOPICS[topic]), encoding="utf-8") as fh:
        return fh.read().split("\n")


@tool()
def guide(topic: str = "overview", start_line: int = 0, max_lines: int = 220) -> Dict[str, Any]:
    """Read the skill's own documentation. Call guide("overview") first in a session.

    topic:
      "overview"    workflow guide, essentials, combined patch recipe, solving, engineering rules
      "bridge"      live API bridge guide, window helpers, and script recipes. Without start_line it returns the
                    contents list with line numbers; pass start_line to read a part
      "api-notes"   record formats, type codes, allowed / refused collections, .gts table layouts. Without start_line
                    it returns the section list with line numbers
      "file-route"  the 18 file/solver tools and the rules for .mec / .gts writing
      "fea-nx"      MIDAS FEA NX extension: .fea compatibility, FEAmain.exe automation, FEA NX MecSolver
      "scripts"     the table of ready-made scripts in the skill's scripts folder
    start_line is 1-based; max_lines limits the answer (the reply says where to continue)."""
    if topic == "scripts":
        L = _lines("bridge")
        a = next(i for i, l in enumerate(L) if l.startswith("## Recipes"))
        b = next((i for i in range(a + 1, len(L)) if L[i].startswith("## ")), len(L))
        return {"topic": topic, "folder": os.path.join(SKILL, "scripts"), "text": "\n".join(L[a:b])}
    if topic not in TOPICS:
        raise ValueError(f"topic must be one of {sorted(TOPICS) + ['scripts']}")
    L = _lines(topic)
    if start_line <= 0 and topic == "bridge":
        end = next(i for i, l in enumerate(L) if l.startswith("## Connect"))
        return {"topic": topic, "total_lines": len(L), "text": "\n".join(L[:end]),
                "next": "call guide('bridge', start_line=<n>) with a line number from the contents"}
    if start_line <= 0 and topic == "api-notes":
        first_h = next((i for i, l in enumerate(L) if l.startswith("## ")), len(L))
        heads = [f"{i + 1:>5}  {l}" for i, l in enumerate(L) if l.startswith("## ") and l.strip() != "## Contents"]
        return {"topic": topic, "total_lines": len(L), "text": "\n".join(L[:first_h] + ["Sections (line, title):"] + heads),
                "next": "call guide('api-notes', start_line=<n>)"}
    if start_line <= 0 and topic == "overview":
        txt = "\n".join(L)
        txt = txt.split("\n---\n", 1)[1] if txt.startswith("---") else txt
        return {"topic": topic, "skill_folder": SKILL, "text": txt.strip("\n")}
    a = max(start_line, 1) - 1
    b = min(a + max(max_lines, 1), len(L))
    return {"topic": topic, "from_line": a + 1, "to_line": b, "total_lines": len(L), "text": "\n".join(L[a:b]),
            "next": None if b >= len(L) else f"guide('{topic}', start_line={b + 1})"}


@tool()
def guide_search(query: str, max_hits: int = 30) -> Dict[str, Any]:
    """Find a word, record name, deck card or file table (e.g. "GFORC", "CBAR", "tension cut-off", "FLTBL") in the
    skill's documentation. Returns topic, line number and the line; read around a hit with guide(topic, start_line)."""
    q = query.lower()
    hits = []
    for topic in TOPICS:
        for i, l in enumerate(_lines(topic)):
            if q in l.lower():
                hits.append({"topic": topic, "line": i + 1, "text": l.strip()[:260]})
    return {"query": query, "hits_total": len(hits), "hits": hits[:max_hits]}


# ---------------------------------------------------------------------------------------------- live API bridge
@tool()
def bridge_status() -> Dict[str, Any]:
    """Where the API bridge stands: is the relay running, is the NX GeoTech page connected, which GTS NX windows exist,
    and - if connected - which model the bridge is talking to (units, 2D/3D, gravity axis, row counts, mesh set names).
    The bridge always answers for the ACTIVE document tab of the window whose page is open. Call this before every
    batch of writes; if the counts or units are not what you expect, stop."""
    st = B.relay_state()
    st["gts_nx_windows"] = G.processes()
    if st["page_connected"]:
        try:
            st["model"] = B.identify()
        except Exception as e:  # noqa: BLE001
            st["model"] = {"error": str(e)[:300]}
    else:
        st["to_connect"] = ("call bridge_start, then in the GTS NX window that has the model open Tools > NX GeoTech > 2D and leave "
                            "it on its first page (once per install: bridge_install). The bridge has only been used with the v380 test builds.")
    return st


@tool()
def bridge_start() -> Dict[str, Any]:
    """Start the relay (127.0.0.1:10124) in the background if it is not already running. Changes nothing in GTS NX."""
    return B.start_relay()


@tool()
def bridge_stop() -> Dict[str, Any]:
    """Stop the relay, but only if this server started it."""
    return B.stop_relay()


@tool()
def bridge_install(action: str = "status", install_folder: str = "") -> Dict[str, Any]:
    """Install, remove or check the bridge script in a GTS NX install's SmartTools folder (action: "status",
    "install", "uninstall"). Install adds one <script> line to composer.html and keeps the original beside it as
    composer.html.before-bridge. Without install_folder the folder of the running NXGTmain.exe is used. Tell the user
    before installing: it changes a file in their GTS NX install folder."""
    if action not in ("status", "install", "uninstall"):
        raise ValueError("action must be status, install or uninstall")
    cmd = [sys.executable, os.path.join(SKILL, "scripts", "install_bridge.py"), action] + ([install_folder] if install_folder else [])
    r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return {"action": action, "exit_code": r.returncode, "output": (r.stdout + r.stderr).strip()[-3000:]}


@tool()
def bridge_get(collection: str, keys: Optional[List[str]] = None, fields: Optional[List[str]] = None, limit: int = 50,
               max_list: int = 20, count_only: bool = False) -> Dict[str, Any]:
    """Read rows of one collection of the open model: PROJ, GEOM, GKEY, MATL, PROP, NODE, ELEM, MSET, LSET, BSET,
    GCONS, GRVT, GPRST, STAG, SSET, GTMCAS, GTACTR, GTOCTR, CHMT. Loads (GFORC, GPRES...) cannot be read.
    keys picks rows; fields keeps only those top-level fields; without keys the first `limit` rows are returned.
    Lists longer than max_list are shortened to their length and first items (raise max_list to see all).
    References come back as names (a property's MATERIAL, a stage's ACTIVE_MESH)."""
    return B.get(collection, keys, fields, limit, max_list, count_only)


@tool()
def bridge_add(collection: str, rows: Dict[str, Any]) -> Dict[str, Any]:
    """Add rows {key: row} to a collection of the open model (keys are integers as text; use max existing + 1).
    Values in session units. References are written as keys. Formats: guide("api-notes"). The answer includes a
    read-back of up to 10 of the rows - compare it with what you sent, GTS NX drops unknown fields silently and accepts
    any type number. For thousands of nodes or elements send chunks of about 1000 rows."""
    return B.write("add", collection, rows)


@tool()
def bridge_set(collection: str, rows: Dict[str, Any]) -> Dict[str, Any]:
    """Replace existing rows {key: full row} of a collection of the open model. Send the whole row back (read it with
    bridge_get and max_list large enough, change it, send it). The answer includes a read-back."""
    return B.write("set", collection, rows)


@tool()
def bridge_delete(collection: str, keys: List[str]) -> Dict[str, Any]:
    """Delete rows from a collection of the open model. There is no undo on this channel: call bridge_backup first
    and delete in the order cases, stage sets, stages, constraints, mesh sets, elements, nodes, properties, materials."""
    return B.delete(collection, keys)


@tool()
def bridge_op(operation: str, argument: Optional[Dict[str, Any]] = None, raw: bool = False) -> Dict[str, Any]:
    """Run a geometry / mesh / view operation in the open model. operation is a name or its number: LINES 11, ARC 12,
    FACE_BY_EDGES 14, EXTRUDE 15, GEOM_DELETE 16, GEOM_QUERY 17, SIZE_CONTROL 21, GEN_1D 22, GEN_2D 23, CREATE_1D 24
    ({"nodes": [a, b], "prop": id, "mset_name": name}), MODIFY_PROPERTY 25, CHANGE_ORDER 26, INTERFACE 31, UNIT 41
    (argument null), REGEN 51 and VIEWPOINT 52 (raw=true, argument {} and {"idx": 5}). Arguments: guide("api-notes")
    section 3. CREATE_1D beams in a 3D model get a roll angle of 90 degrees (see gts_add_nodal_forces)."""
    return B.operation(operation, argument, raw)


@tool()
def bridge_backup(output_json_path: str) -> Dict[str, Any]:
    """Write every readable collection of the open model to one JSON file (new file name). Do this before deleting."""
    return B.backup(output_json_path)


# ---------------------------------------------------------------------------------------------- GTS NX windows
@tool()
def gui_windows() -> Dict[str, Any]:
    """List running GTS NX processes (pid, window title = active model, program path), any dialog open in each, and
    running MecSolver processes with their command lines. Use the pid with the other gui_* tools. Never act on a
    window while a dialog is open in it, and never stop a solver you did not start."""
    rows = G.processes()
    for r in rows:
        try:
            r["dialogs_open"] = G.Win(r["pid"]).describe_dialogs()
        except Exception as e:  # noqa: BLE001
            r["dialogs_open"] = f"not readable: {e}"
    return {"gts_nx": rows, "solvers": G.solvers()}


@tool(structured=False)
def gui_screenshot(pid: int, output_png_path: str = "") -> List[Any]:
    """Picture of a GTS NX window (model view, works tree, output pane) without moving the pointer or taking focus.
    Use it to confirm what the user sees instead of asking them."""
    path, w, h = G.Win(pid).screenshot(output_png_path)
    return [json.dumps({"png_path": path, "width": w, "height": h}), Image(path=path)]


@tool()
def gui_output(pid: int, lines: int = 30) -> Dict[str, Any]:
    """Last lines of the Output pane of a GTS NX window: its own errors ("[Error] ..."), solver progress and the
    end-of-run summary (wall clock time, total warnings). Read-only."""
    w = G.Win(pid)
    return {"title": w.title(), "lines": w.output_tail(lines)}


@tool()
def gui_save(pid: int) -> Dict[str, Any]:
    """File > Save in that GTS NX window (active tab). For a model that has never been saved a dialog opens instead;
    it is left open and reported - use gui_save_as for those."""
    return G.Win(pid).save()


@tool()
def gui_save_as(pid: int, path: str) -> Dict[str, Any]:
    """File > Save As for the active tab of that window, to a full path that does not exist yet (.gts). Tell the user
    where the file is going before calling: the dialog appears briefly on their screen. Checks afterwards that the
    file exists; the tab then carries the new name."""
    return G.Win(pid).save_as(path)


@tool()
def gui_open(pid: int, path: str) -> Dict[str, Any]:
    """File > Open a .gts file as a new tab in that window. The model keeps loading for some seconds after the title
    changes: wait until two bridge reads a few seconds apart agree before verifying or writing."""
    return G.Win(pid).open(path)


@tool()
def gui_perform(pid: int) -> Dict[str, Any]:
    """Analysis > Perform for the active tab of that window and OK in the solver dialog. The model must be saved.
    Returns within about half a minute: "started" is true only if a solver process for that model was seen or the
    run already finished; otherwise GTS NX's own messages from the output pane are returned (for example a model whose
    analysis control has no step data is refused). Results are written beside the model as <model>_<case>.log / .mec /
    .nfxp and load into the window when the run ends. Follow progress with gui_output or check_solver_status."""
    return G.Win(pid).perform()


# ---------------------------------------------------------------------------------------------- the file step
@tool()
def gts_add_nodal_forces(source_gts: str, output_gts: str, forces: List[Dict[str, Any]], force_unit: str = "kN",
                         upright_beam_elements: Optional[List[int]] = None, overwrite: bool = False) -> Dict[str, Any]:
    """Write nodal force records into a saved .gts file that has none - the step that completes a model built through
    the API bridge, which refuses force records. The source file is not changed; output_gts is a new file.

    forces: [{"name": "Wheels", "load_set": "Wheel_Loads", "nodes": [19742, 19745], "fx": 0, "fy": 0, "fz": -101}, ...]
      One record applies its force vector to EACH listed node. load_set is the name (or key) of a load set that already
      exists in the file - create load sets and put them in the stages through the API before saving.
    force_unit: unit of fx / fy / fz as given (kN, N, MN, tonf, kgf); the file stores N.
    upright_beam_elements: element ids of beams whose roll angle should be set to 0. Beams made by the API operation
      CREATE_1D in a 3D model carry 90 degrees, which lays a real section on its side.
    Afterwards open a COPY in a scratch GTS NX instance and read the deck it writes before trusting the file."""
    return P.add_nodal_forces(source_gts, output_gts, forces, force_unit, upright_beam_elements, overwrite)


# ---------------------------------------------------------------------------------------------- MIDAS FEA NX extension
@tool()
def fea_inspect_model(fea_path: str) -> Dict[str, Any]:
    """Inspect any MIDAS FEA NX native binary project file (.fea, FileVersion 370) without opening FEAmain.exe.
    Returns node/element counts, materials, properties, analysis cases (e.g. SOL 101 Linear Static, SOL 300 Stages),
    binary table list, and diagnostics."""
    return F.inspect_fea(fea_path)


@tool()
def fea_run_solver(mec_path: str, threads: int = 1, wait: bool = True) -> Dict[str, Any]:
    """Run MIDAS FEA NX 64-bit MecSolver.exe headlessly on a .mec solver deck (auto-selects -p 1 if >= 16 threads
    on 3D meshes to prevent frontal-solver deadlocks). Returns elapsed time, .nfxp size, bisection count, and log tail."""
    return F.run_fea_solver(mec_path, threads=threads, wait=wait)


# ---------------------------------------------------------------------------------------------- direct file & solver tools
NO_STRUCTURED = {"extract_nfxp_results", "create_2d_slope_model", "generate_2d_contour_image", "evaluate_geogrid_cylinder_test"}
FILE_TOOLS = ["list_workspace_models", "create_3d_gts_model", "create_2d_slope_model", "inspect_gts_model", "export_gts_to_mec",
              "export_gts_file", "export_gts_neutral_file", "inspect_mec_model", "modify_mec_model", "find_nodes_by_coordinates",
              "run_mec_solver", "check_solver_status", "inspect_nfxp_file", "extract_nfxp_results", "extract_nfxp_element_results",
              "generate_2d_contour_image", "evaluate_pile_load_test", "evaluate_geogrid_cylinder_test"]
for _name in FILE_TOOLS:
    tool(structured=False if _name in NO_STRUCTURED else None)(getattr(FILETOOLS, _name))


def tool_names():
    import asyncio
    return [(t.name, (t.description or "").strip().splitlines()[0][:110]) for t in asyncio.run(mcp.list_tools())]


class AccessLog:
    """Write one JSON line per HTTP request to a file: when, method, path (secret masked), who asked (user agent),
    which MCP method or tool, and what was answered. No request or response bodies are kept."""

    def __init__(self, app, log_path, secret=""):
        self.app, self.log_path, self.secret = app, log_path, secret

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        import re
        import time
        hdr = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope.get("headers", [])}
        path = scope.get("path", "")
        rec = {"time": time.strftime("%H:%M:%S"), "method": scope.get("method"),
               "path": path.replace(self.secret, "<secret>") if self.secret else path,
               "user_agent": hdr.get("user-agent", "")[:120], "accept": hdr.get("accept", "")[:80],
               "protocol_header": hdr.get("mcp-protocol-version"), "has_session": "mcp-session-id" in hdr,
               "has_authorization": "authorization" in hdr, "origin": hdr.get("origin")}
        peek, t0 = bytearray(), time.time()

        async def rcv():
            m = await receive()
            if m["type"] == "http.request" and len(peek) < 6000:
                peek.extend(m.get("body", b"")[:6000])
            return m

        async def snd(m):
            if m["type"] == "http.response.start":
                rec["status"] = m["status"]
                rec["content_type"] = next((v.decode("latin1") for k, v in m.get("headers", []) if k.lower() == b"content-type"), "")
            elif m["type"] == "http.response.body":
                rec["bytes"] = rec.get("bytes", 0) + len(m.get("body", b""))
            await send(m)
        try:
            await self.app(scope, rcv, snd)
        except Exception as e:  # noqa: BLE001
            rec["exception"] = f"{type(e).__name__}: {e}"[:200]
            raise
        finally:
            text = bytes(peek).decode("utf-8", "replace")
            m = re.search(r'"method"\s*:\s*"([^"]+)"', text)
            rec["rpc"] = m.group(1) if m else None
            if rec["rpc"] == "tools/call":
                n = re.search(r'"name"\s*:\s*"([^"]+)"', text)
                rec["tool"] = n.group(1) if n else None
            if rec["rpc"] == "initialize":
                v = re.search(r'"protocolVersion"\s*:\s*"([^"]+)"', text)
                c = re.search(r'"clientInfo"\s*:\s*\{[^}]*"name"\s*:\s*"([^"]+)"', text)
                rec["asked_protocol"], rec["client"] = (v.group(1) if v else None), (c.group(1) if c else None)
            rec["seconds"] = round(time.time() - t0, 2)
            try:
                with open(self.log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec) + "\n")
            except OSError:
                pass


def http_app(path="/mcp", stateless=True, access_log="", secret=""):
    """The server as a web app (streamable HTTP) at one path; every other path answers 404. For use behind a tunnel:
    the Host header is then the tunnel's, so the library's host check is off and the path carries the secret.
    stateless=True answers every request on its own with plain JSON (no session to keep, no event stream), which is
    what a hosted client reaching in through a tunnel copes with best."""
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.middleware.cors import CORSMiddleware
    app = mcp.streamable_http_app(streamable_http_path=path, host="127.0.0.1", json_response=stateless, stateless_http=stateless,
                                  transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["mcp-session-id"])
    return AccessLog(app, access_log, secret) if access_log else app


if __name__ == "__main__":
    if "--list" in sys.argv:
        names = tool_names()
        for n, d in names:
            print(f"{n:<32}{d}")
        print(f"\n{len(names)} tools; skill folder {SKILL}")
    else:
        mcp.run(transport="stdio")
