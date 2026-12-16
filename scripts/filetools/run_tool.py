"""Run one of the 18 file-route tools (the functions of the midas-gts-nx MCP server) from the command line.
No MCP connection and no GTS NX window is needed.

    python run_tool.py list                         the tools, one line each
    python run_tool.py help <tool>                  parameters with defaults, and the tool's own description
    python run_tool.py <tool> key=value ...         run it; values are read as JSON when they parse (numbers, true,
                                                    lists), otherwise as text
    python run_tool.py <tool> --json args.json      run it with the arguments in a JSON file (best for the *_json
                                                    parameters of create_3d_gts_model)
    python run_tool.py <tool> ... --out result.json also write the result to a file

The result is printed as JSON. Images that a tool returns are reported by their file path.
"""
import inspect
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SKIP = {"install_claude_desktop_config", "run_claude_web_launcher", "create_combined_http_app"}


def load():
    import server                                   # defines the tools; importing it starts nothing
    tools = {n: f for n, f in vars(server).items()
             if inspect.isfunction(f) and f.__module__ == "server" and not n.startswith("_")
             and n not in SKIP and not inspect.iscoroutinefunction(f)}
    return server, tools


def plain(o):
    if isinstance(o, dict):
        return {str(k): plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [plain(v) for v in o]
    if isinstance(o, (str, int, float, bool)) or o is None:
        return o
    for attr in ("path", "text"):
        if getattr(o, attr, None):
            return {type(o).__name__: str(getattr(o, attr))}
    try:
        return float(o)                             # numpy numbers
    except Exception:
        return repr(o)[:300]


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    server, tools = load()
    if argv[0] == "list":
        for n, f in tools.items():
            first = (f.__doc__ or "").strip().splitlines()[0] if f.__doc__ else ""
            print(f"{n:<34}{first[:150]}")
        print(f"\nsolver: {server.SOLVER_EXE} ({'found' if os.path.exists(server.SOLVER_EXE) else 'NOT FOUND'})")
        return 0
    if argv[0] == "help":
        f = tools[argv[1]]
        print(argv[1])
        for p in inspect.signature(f).parameters.values():
            d = "" if p.default is inspect.Parameter.empty else f" = {p.default!r}"
            print(f"  {p.name}{d[:200]}")
        print((f.__doc__ or "").rstrip())
        return 0
    name, rest = argv[0], argv[1:]
    if name not in tools:
        print(f"no tool '{name}'; run: python run_tool.py list")
        return 2
    kwargs, out = {}, None
    i = 0
    while i < len(rest):
        a = rest[i]
        if a == "--json":
            with open(rest[i + 1], encoding="utf-8") as fh:
                kwargs.update(json.load(fh))
            i += 2
        elif a == "--out":
            out = rest[i + 1]
            i += 2
        else:
            k, v = a.split("=", 1)
            try:
                kwargs[k] = json.loads(v)
            except ValueError:
                kwargs[k] = v
            i += 1
    params = inspect.signature(tools[name]).parameters
    unknown = [k for k in kwargs if k not in params]
    if unknown:
        print(f"unknown argument(s) {unknown}; run: python run_tool.py help {name}")
        return 2
    for k, v in list(kwargs.items()):               # *_json parameters take JSON text: accept real lists / objects too
        if k.endswith("_json") and not isinstance(v, str):
            kwargs[k] = json.dumps(v)
    res = plain(tools[name](**kwargs))
    text = json.dumps(res, indent=1, ensure_ascii=False)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text)
    print(text if len(text) < 60000 else text[:60000] + f"\n... ({len(text):,} characters; use --out to keep all of it)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
