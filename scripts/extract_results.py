"""Extract footing-model results from the solver's .nfxp file into CSV files and a summary.

    python extract_results.py "<model>_<case>.nfxp" [output folder]

Node and element coordinates come from the open model through the bridge; result values
come from the results file. Output units: mm, kN, kN/m2, kN.m/m.

Written for the soil-block + shell-footing example: STAGES assumes three stages of ten
increments each, and the summary assumes a footing over x, y = 9..11 m. Adapt both for
other models; the reading pattern (nfxp.Results.get by label and count) stays the same.
"""
import csv
import os
import sys

import numpy as np

import nfxp
import nx

if len(sys.argv) < 2:
    sys.exit(__doc__)
RESULT_FILE = sys.argv[1]
OUT_DIR = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.getcwd(), "results")
STAGES = [("1 Initial", 9), ("2 Footing", 19), ("3 Loading", 29)]   # last increment of each stage

res = nfxp.Results(RESULT_FILE)
nodes = {int(k): v["POS"] for k, v in nx.db_get("NODE").items()}
elems = {int(k): v for k, v in nx.db_get("ELEM").items()}
node_ids = sorted(nodes)
solid_ids = sorted(k for k, e in elems.items() if e["TYPE"] == nx.ELEM_HEXA8)
shell_ids = sorted(k for k, e in elems.items() if e["TYPE"] == 6)
xyz = np.array([nodes[n] for n in node_ids])
cen = np.array([np.mean([nodes[n] for n in elems[e]["NODE_KEY_ARRAY"]], axis=0) for e in solid_ids])
nn, ns = len(node_ids), len(solid_ids)
os.makedirs(OUT_DIR, exist_ok=True)

# ---- nodal displacements --------------------------------------------------------
disp = {name: np.column_stack([res.get(i, f"T{c} TRANSLATION", nn) for c in (1, 2, 3)]) * 1000.0 for name, i in STAGES}
with open(os.path.join(OUT_DIR, "nodal_displacements_mm.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["node", "x_m", "y_m", "z_m"] + [f"{s} {c}_mm" for s, _ in STAGES for c in ("Tx", "Ty", "Tz")])
    for r, n in enumerate(node_ids):
        w.writerow([n, *xyz[r]] + [round(float(v), 5) for s, _ in STAGES for v in disp[s][r]])

# ---- soil element stresses ------------------------------------------------------
COMP = ["TOTAL NORMAL-XX", "TOTAL NORMAL-YY", "TOTAL NORMAL-ZZ", "VON MISES"]
stress = {name: {c: res.get(i, c, ns) / 1000.0 for c in COMP} for name, i in STAGES}
plastic = {}
for name, i in STAGES:
    try:
        plastic[name] = res.get(i, "PLASTIC STATUS", ns)
    except KeyError:
        plastic[name] = None
with open(os.path.join(OUT_DIR, "soil_element_stresses_kPa.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["element", "xc_m", "yc_m", "zc_m"] + [f"{s} {c}" for s, _ in STAGES for c in ("Sxx", "Syy", "Szz", "vonMises")])
    for r, e in enumerate(solid_ids):
        w.writerow([e, *np.round(cen[r], 3)] + [round(float(stress[s][c][r]), 3) for s, _ in STAGES for c in COMP])

# ---- footing shell forces -------------------------------------------------------
SHELL = ["BENDING MOMENT-XX", "BENDING MOMENT-YY", "BENDING MOMENT-XY", "MEMBRANE FORCE-XX", "MEMBRANE FORCE-YY",
         "TRANSVERSE SHEAR FORCE-XZ", "TRANSVERSE SHEAR FORCE-YZ"]
shell = {}
for name, i in STAGES[1:]:
    shell[name] = {c: res.get(i, c, len(shell_ids)) / 1000.0 for c in SHELL}
with open(os.path.join(OUT_DIR, "footing_shell_forces.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["element"] + [f"{s} {c}" for s in shell for c in SHELL])
    for r, e in enumerate(shell_ids):
        w.writerow([e] + [round(float(shell[s][c][r]), 4) for s in shell for c in SHELL])

# ---- summary --------------------------------------------------------------------
top = np.isclose(xyz[:, 2], xyz[:, 2].max())
foot_nodes = sorted({n for e in shell_ids for n in elems[e]["NODE_KEY_ARRAY"]})
foot_rows = [node_ids.index(n) for n in foot_nodes]
under = [r for r in range(ns) if 9 < cen[r, 0] < 11 and 9 < cen[r, 1] < 11]
print(f"result file: {RESULT_FILE}")
print(f"nodes {nn}, soil elements {ns}, footing elements {len(shell_ids)}, increments {len(res.increments)}")
for name, i in STAGES:
    d = disp[name]
    r = int(np.argmin(d[:, 2]))
    react = res.get(i, "T3 SPC_FORCE", nn).sum() / 1000.0
    applied = res.get(i, "T3 APPLIED_FORCE", nn).sum() / 1000.0
    print(f"\n== {name} (end of stage) ==")
    print(f"  max settlement {d[r, 2]:.4f} mm at node {node_ids[r]} {tuple(xyz[r])}; max heave {d[:, 2].max():.4f} mm")
    print(f"  max horizontal movement {np.abs(d[:, :2]).max():.4f} mm")
    print(f"  footing nodes Tz (mm): centre {d[foot_rows, 2].min():.4f}, range {d[foot_rows, 2].min():.4f} .. {d[foot_rows, 2].max():.4f}")
    print(f"  sum vertical applied force {applied:.2f} kN, sum vertical reaction {react:.2f} kN")
    s = stress[name]
    print(f"  soil Szz (kPa): min {s['TOTAL NORMAL-ZZ'].min():.2f}, max {s['TOTAL NORMAL-ZZ'].max():.2f}; von Mises max {s['VON MISES'].max():.2f}")
    col = sorted(under, key=lambda r_: -cen[r_, 2])
    by_depth = {}
    for r_ in col:
        by_depth.setdefault(round(float(cen[r_, 2]), 2), []).append(s["TOTAL NORMAL-ZZ"][r_])
    print("  Szz under footing by depth (kPa): " + ", ".join(f"z={z:g}: {np.mean(v):.2f}" for z, v in by_depth.items()))
    if plastic[name] is not None:
        print(f"  plastic status: {int((plastic[name] != 0).sum())} of {ns} soil elements non-zero")
    if name in shell:
        sh = shell[name]
        print(f"  footing bending moment Mxx {sh['BENDING MOMENT-XX'].min():.3f} .. {sh['BENDING MOMENT-XX'].max():.3f} kN.m/m, "
              f"Myy {sh['BENDING MOMENT-YY'].min():.3f} .. {sh['BENDING MOMENT-YY'].max():.3f} kN.m/m")
line = [r for r in range(nn) if top[r] and np.isclose(xyz[r, 1], 10.0)]
print("\nsurface settlement along y = 10 m (mm), x: " + ", ".join(f"{xyz[r, 0]:g}" for r in line))
for name, _ in STAGES[1:]:
    print(f"  {name}: " + ", ".join(f"{disp[name][r, 2]:.3f}" for r in line))
print(f"\nCSV files written to {os.path.abspath(OUT_DIR)}")
