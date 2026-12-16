"""MIDAS FEA NX extension helper: status, .fea project inspection, and headless MecSolver execution.

CLI usage:
    python fea_nx.py status
    python fea_nx.py inspect <path/to/model.fea>
    python fea_nx.py solve   <path/to/model.mec> [--threads 1] [--no-wait]
"""
import argparse
import json
import os
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
for p in (os.path.join(HERE, "filetools"), os.path.join(SKILL, "mcp_server")):
    if p not in sys.path:
        sys.path.insert(0, p)

DEFAULT_FEA_DIR = r"C:\Program Files\MIDAS\FEA NX"
FEA_EXE = os.environ.get("FEANX_EXE", os.path.join(DEFAULT_FEA_DIR, "FEAmain.exe"))
FEA_SOLVER_EXE = os.environ.get("FEANX_SOLVER_EXE", os.path.join(DEFAULT_FEA_DIR, "64bit Solver", "MecSolver.exe"))

ANALYSIS_TYPE_NAMES = {
    101: "Linear Static (SOL 101)",
    103: "Eigenvalue (SOL 103)",
    106: "Nonlinear Static (SOL 106)",
    163: "Steady Seepage (SOL 163)",
    169: "Transient Seepage (SOL 169)",
    192: "SRM Slope Stability (SOL 192)",
    207: "Response Spectrum (SOL 207)",
    300: "Construction Stage (SOL 300)",
    305: "Modal Linear Time History (SOL 305)",
    307: "Direct Linear Time History (SOL 307)",
    308: "Direct Nonlinear Time History (SOL 308)",
}


def _find_solver() -> str:
    if os.path.exists(FEA_SOLVER_EXE):
        return FEA_SOLVER_EXE
    fallback = r"C:\Program Files\MIDAS\GTS NX\64bit Solver\MecSolver.exe"
    if os.path.exists(fallback):
        return fallback
    return FEA_SOLVER_EXE


def status() -> dict:
    """Report MIDAS FEA NX installation, solver path, and running FEAmain.exe windows."""
    import gui_tools

    solver = _find_solver()
    return {
        "fea_exe": FEA_EXE,
        "fea_exe_found": os.path.exists(FEA_EXE),
        "solver_exe": solver,
        "solver_found": os.path.exists(solver),
        "running_fea_windows": gui_tools.processes("fea-nx"),
        "running_solvers": gui_tools.solvers(),
    }


def inspect_fea(fea_path: str) -> dict:
    """Inspect a MIDAS FEA NX binary .fea project file (FileVersion 370)."""
    import midas_3d_gts as m3d

    fea_path = os.path.abspath(fea_path)
    if not os.path.exists(fea_path):
        raise FileNotFoundError(f"FEA NX file not found: {fea_path}")

    pre, blocks = m3d.parse_gts_binary(fea_path)
    tables = list(dict.fromkeys(b["dtype"] for b in blocks))

    # Extract _PROJ FileVersion & _GTMCAS analysis cases
    proj_ver = None
    mcas_names, mcas_types, mcas_stags = [], [], []
    for b in blocks:
        if b["dtype"] == "_PROJ" and b["cname"] == "_FileVersion" and len(b["payload"]) == 4:
            proj_ver = struct.unpack("<I", b["payload"])[0]
        elif b["dtype"] == "_GTMCAS" and b["btype"] == "DATAPOOL_COMPONENT_DATA":
            if b["cname"] == "_NAME":
                for off in range(0, len(b["payload"]), 128):
                    mcas_names.append(b["payload"][off:off + 128].decode("utf-16le", errors="ignore").split("\x00")[0])
            elif b["cname"] == "_TYPE":
                mcas_types = list(struct.unpack(f"<{len(b['payload']) // 4}I", b["payload"]))
            elif b["cname"] == "_STAGSET":
                mcas_stags = list(struct.unpack(f"<{len(b['payload']) // 4}I", b["payload"]))

    cases = []
    for i, nm in enumerate(mcas_names):
        tc = mcas_types[i] if i < len(mcas_types) else None
        ss = mcas_stags[i] if i < len(mcas_stags) else 0
        cases.append({
            "index": i + 1,
            "name": nm,
            "type_code": tc,
            "analysis_type": ANALYSIS_TYPE_NAMES.get(tc, f"Code {tc}"),
            "stage_set": ss,
        })

    base = m3d.inspect_gts_project(fea_path)
    base["product"] = "MIDAS FEA NX (.fea)"
    base["file_size_bytes"] = os.path.getsize(fea_path)
    base["preamble_bytes"] = len(pre)
    base["file_version"] = proj_ver
    base["tables_count"] = len(tables)
    base["tables"] = tables
    base["analysis_cases"] = cases
    return base


def _is_3d_mec(mec_path: str) -> bool:
    with open(mec_path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith(("CHEXA", "CPENTA", "CTETRA", "CPYRAM", "CITRIA3")):
                return True
    return False


def run_fea_solver(mec_path: str, threads: int = 1, wait: bool = True, timeout: int = 3600) -> dict:
    """Run MIDAS FEA NX 64-bit MecSolver.exe headlessly on a .mec deck."""
    mec_path = os.path.abspath(mec_path)
    if not os.path.exists(mec_path):
        raise FileNotFoundError(f"Solver deck not found: {mec_path}")
    if not mec_path.lower().endswith(".mec"):
        raise ValueError("mec_path must point to a .mec solver deck")

    solver = _find_solver()
    if not os.path.exists(solver):
        raise FileNotFoundError(f"FEA NX MecSolver.exe not found at {solver}")

    eff_threads = int(threads)
    if eff_threads >= 16 and _is_3d_mec(mec_path):
        eff_threads = 1  # prevent 3D multi-threaded frontal-solver deadlock

    work_dir = os.path.dirname(mec_path)
    stem = os.path.splitext(mec_path)[0]
    cmd = [
        solver,
        mec_path,
        "-s", "auto",
        "-iMec2009W64",
        f"-p{eff_threads}",
        "--product", "67",
        "--cur_ver=2001",
        "--build_num=1",
        "--lock_ver=256",
    ]

    t0 = time.time()
    if not wait:
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        proc = subprocess.Popen(cmd, cwd=work_dir, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                stdin=subprocess.DEVNULL, creationflags=flags, close_fds=True)
        return {
            "status": "started",
            "pid": proc.pid,
            "solver_exe": solver,
            "threads": eff_threads,
            "mec_path": mec_path,
            "expected_nfxp": stem + ".nfxp",
        }

    res = subprocess.run(cmd, cwd=work_dir, capture_output=True, text=True, timeout=timeout)
    dt = round(time.time() - t0, 3)
    log_path = stem + ".log"
    nfxp_path = stem + ".nfxp"
    log_tail, bisect_count, errors = [], 0, []
    if os.path.exists(log_path):
        lines = open(log_path, encoding="utf-8", errors="ignore").read().splitlines()
        log_tail = lines[-20:]
        bisect_count = sum(1 for l in lines if "BISECTING" in l.upper())
        errors = [l.strip() for l in lines if "ERROR [" in l.upper() or "FAILED TO CONVERGE" in l.upper()][:10]

    return {
        "status": "completed" if res.returncode == 0 and not errors else "finished_with_issues",
        "return_code": res.returncode,
        "elapsed_sec": dt,
        "solver_exe": solver,
        "threads": eff_threads,
        "mec_path": mec_path,
        "nfxp_path": nfxp_path if os.path.exists(nfxp_path) else None,
        "nfxp_size_bytes": os.path.getsize(nfxp_path) if os.path.exists(nfxp_path) else 0,
        "bisections": bisect_count,
        "errors_or_warnings": errors,
        "log_tail": log_tail,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="MIDAS FEA NX helper CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Check FEA NX install, solver, and running windows")
    p_ins = sub.add_parser("inspect", help="Inspect a .fea binary project file")
    p_ins.add_argument("fea_path")
    p_slv = sub.add_parser("solve", help="Run FEA NX MecSolver.exe headlessly on a .mec deck")
    p_slv.add_argument("mec_path")
    p_slv.add_argument("--threads", type=int, default=1)
    p_slv.add_argument("--no-wait", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "status":
        out = status()
    elif args.cmd == "inspect":
        out = inspect_fea(args.fea_path)
    else:
        out = run_fea_solver(args.mec_path, threads=args.threads, wait=not args.no_wait)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
