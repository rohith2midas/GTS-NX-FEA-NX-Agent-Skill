"""Step 2 of the footing model: supports, load sets, construction stages and the analysis case."""
import json
import sys

import nx

SOIL_MSET, FOOTING_MSET = "Soil", "Footing"
BSET = "Ground Supports"
LSET_SELF = "Default Self-Weight"
LSET_PRESSURE = "Footing Pressure"
STAGE_SET = "Footing Construction"
CASE_NAME = "Footing CS"
STAGES = ["1 Initial", "2 Footing", "3 Loading"]
TOL = 1e-6

STAG_TMPL = {
    "TYPE": 0,
    "TIME_STEP": {"STEP": [], "TYPE": 0, "DURATION": 0, "TIME_TYPE": 0, "INIT_TIME_STEP_AUTO": True,
                  "INIT_TIME_STEP": 0, "MAX_PORE_PRESSURE_PER_STEP": 1, "RATIO_MAX_TIME_STEP_TO_INITIAL": 5,
                  "SAVE_STEP": 0, "VALUE_TYPE": 0},
    "ANALYSIS_CONTROL": False, "OUTPUT_CONTROL": False, "ACTR": "", "OCTR": "",
    "ACTIVE_BSET": [], "DEACTIVE_BSET": [], "ACTIVE_LSET": [], "DEACTIVE_LSET": [],
    "ACTIVE_CBLS": [], "DEACTIVE_CBLS": [], "ACTIVE_DSET": [], "DEACTIVE_DSET": [],
    "ACTIVE_TSET": [], "DEACTIVE_TSET": [], "ACTIVE_CTPR": [], "DEACTIVE_CTPR": [], "ACTIVE_SRM_BSET": [],
    "WL_DATA": {"INIT_COND": 0, "DEFINE_WL_GLOBAL": False, "WL_LEVEL": 0, "FUNC_TYPE": 0,
                "DEFINE_WL_MESH": False, "WL_MESH": []},
    "LDF": False,
    "LDF_ITEM": [{"AFTER_CUR_STAG": 0, "DIST_FACTOR": 0.4}, {"AFTER_CUR_STAG": 1, "DIST_FACTOR": 0.3},
                 {"AFTER_CUR_STAG": 2, "DIST_FACTOR": 0.3}],
    "CLEAR_DISP": False, "CLEAR_STRN": True, "SRM": False, "SAM": False, "aTIME_STEP": [],
    "TOTAL_TIME_DUR": 0, "TOTAL_TIME_STEP": 0, "OUTPUT_TIME": [], "INIT_TEMP": False, "INIT_TEMP_VAL": 0,
    "INIT_LSET": False, "SUB_STAG": False, "SUB_CASE_NAME": [], "STFT": [],
}
OUTPUT_TYPE = {k: True for k in (
    "bACTIVE_PART_RESULT", "bNODE_DISPLACEMENT", "bNODE_APPLIED_LOAD", "bNODE_REACTION_FORCE",
    "bELEMENT_FORCE", "bELEMENT_STRESS", "bELEMENT_STATUS", "bELEMENT_RESULT", "bNODE_SEEPAGE",
    "bNODE_TEMPERATURE", "bELEMENT_STRAIN", "bELEMENT_SEEPAGE", "bELEMENT_HEAT", "bMID_PLANE",
    "bELEMENT_CRACK")}


def next_key(rows):
    return max([0] + [int(k) for k in rows]) + 1


def names(rows):
    return {str(r.get("NAME", "")) for r in rows.values()}


for coll in ("STAG", "SSET", "GTMCAS", "GCONS"):
    if nx.db_get(coll):
        sys.exit(f"{coll} already has rows - stopping so nothing is duplicated.")
msets = names(nx.db_get("MSET"))
if SOIL_MSET not in msets or FOOTING_MSET not in msets:
    sys.exit("Soil or Footing mesh set is missing.")

# ---- supports on the soil box -------------------------------------------------
nodes = {int(k): v["POS"] for k, v in nx.db_get("NODE").items()}
lo = [min(p[i] for p in nodes.values()) for i in range(3)]
hi = [max(p[i] for p in nodes.values()) for i in range(3)]
on = lambda axis, value: sorted(k for k, p in nodes.items() if abs(p[axis] - value) < TOL)
if BSET not in names(nx.db_get("BSET")):
    nx.db_add(f"BSET/{next_key(nx.db_get('BSET'))}", {"NAME": BSET, "DESC": ""})
supports = [
    ("Bottom fixed", on(2, lo[2]), [1, 1, 1, 0, 0, 0, 0, 0]),
    ("Sides X roller", sorted(set(on(0, lo[0]) + on(0, hi[0]))), [1, 0, 0, 0, 0, 0, 0, 0]),
    ("Sides Y roller", sorted(set(on(1, lo[1]) + on(1, hi[1]))), [0, 1, 0, 0, 0, 0, 0, 0]),
]
for name, nds, adof in supports:
    key = next_key(nx.db_get("GCONS"))
    nx.db_add(f"GCONS/{key}", {"NAME": name, "METHOD": 3, "TYPE": 3, "CONDITION": 0, "TARGET_GKEY": [],
                               "REF_TYPE": 0, "REF_GKEY": 0, "DOF_CONS": {"aDOF": adof}, "SUB": 1,
                               "BSET": BSET, "CORD": "", "NODE": nds})
    print(f"support {name!r}: {len(nds)} nodes", flush=True)

# ---- load sets ------------------------------------------------------------------
if LSET_SELF not in names(nx.db_get("LSET")):
    sys.exit(f"Load set {LSET_SELF!r} is missing.")
if LSET_PRESSURE not in names(nx.db_get("LSET")):
    nx.db_add(f"LSET/{next_key(nx.db_get('LSET'))}", {"NAME": LSET_PRESSURE, "DESC": "20 kN/m2 on the footing"})

# ---- construction stages --------------------------------------------------------
plan = [
    (STAGES[0], {"ACTIVE_MESH": [SOIL_MSET], "DEACTIVE_MESH": [], "ACTIVE_BSET": [BSET],
                 "ACTIVE_LSET": [LSET_SELF], "CLEAR_DISP": True}),
    (STAGES[1], {"ACTIVE_MESH": [FOOTING_MSET], "DEACTIVE_MESH": []}),
    (STAGES[2], {"ACTIVE_MESH": [], "DEACTIVE_MESH": [], "ACTIVE_LSET": [LSET_PRESSURE]}),
]
for name, extra in plan:
    key = next_key(nx.db_get("STAG"))
    nx.db_add(f"STAG/{key}", {**STAG_TMPL, "NAME": name, **extra})
nx.db_add(f"SSET/{next_key(nx.db_get('SSET'))}", {"NAME": STAGE_SET, "TYPE": 0, "STAG": STAGES})

# ---- analysis control, output control, analysis case ---------------------------
actr = nx.db_get("GTACTR")
akey = min(map(int, actr)) if actr else 1
general = {**((actr.get(str(akey)) or {}).get("GENERAL_TAB") or {}),
           "bINIT_STAG": True, "INIT_STAG": STAGES[0], "APPLY_KO_CONDITION": True, "CLEAR_STRAIN": True}
if actr:
    nx.db_set("GTACTR", {str(akey): {**actr[str(akey)], "GENERAL_TAB": general}})
else:
    nx.db_add(f"GTACTR/{akey}", {"GENERAL_TAB": general})
octr = nx.db_get("GTOCTR")
okey = min(map(int, octr)) if octr else 1
out = {**((octr.get(str(okey)) or {}).get("OUTPUT_TYPE") or {}), **OUTPUT_TYPE}
if octr:
    nx.db_set("GTOCTR", {str(okey): {**octr[str(okey)], "OUTPUT_TYPE": out}})
else:
    nx.db_add(f"GTOCTR/{okey}", {"OUTPUT_TYPE": out})
nx.db_add(f"GTMCAS/{next_key(nx.db_get('GTMCAS'))}", {
    "NAME": CASE_NAME, "DESC": "", "ANALYSIS_TYPE": 300, "MESH_SET": [], "ANALYSIS_CONTROL": akey,
    "OUTPUT_CONTROL": okey, "STAGE_SET": STAGE_SET, "BOUNDARY_CONDITION": [], "STATIC_LOAD": [],
    "COMBINED_LOADSET": [], "DYNAMIC_LOAD": [], "FREQUENCY_LOAD": [], "THERMAL_LOAD": [],
    "SRM_BOUNDARY_CONDITION": [], "INSITU_BOUNDARY_CONDITION": [], "EACH_LOAD": False, "SORT_TYPE": 0,
    "FATIGUE": False})

# ---- read everything back -------------------------------------------------------
print("BSET", sorted(names(nx.db_get("BSET"))))
for k, r in nx.db_get("GCONS").items():
    print("GCONS", k, r.get("NAME"), "nodes", len(r.get("NODE", [])), "dof", (r.get("DOF_CONS") or {}).get("aDOF"), "bset", r.get("BSET"))
print("LSET", sorted(names(nx.db_get("LSET"))))
for k, r in nx.db_get("STAG").items():
    print("STAG", k, r.get("NAME"), "| +mesh", r.get("ACTIVE_MESH"), "| +bset", r.get("ACTIVE_BSET"),
          "| +lset", r.get("ACTIVE_LSET"), "| clear disp", r.get("CLEAR_DISP"))
print("SSET", json.dumps(nx.db_get("SSET")))
a = nx.db_get("GTACTR")
print("GTACTR general", json.dumps({k: (v.get("GENERAL_TAB") or {}) for k, v in a.items()})[:700])
print("GTMCAS", json.dumps(nx.db_get("GTMCAS"))[:900])
