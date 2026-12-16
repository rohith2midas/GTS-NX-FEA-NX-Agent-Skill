---
name: gts-nx
description: Build, modify, solve, and post-process MIDAS GTS NX (.gts) and MIDAS FEA NX (.fea) 2D and 3D finite element models using one unified workflow — combining direct .gts / .fea / .mec file generation and binary table patching, live GTS NX API & GTS NX / FEA NX window automation, headless MecSolver execution, and .nfxp result extraction. Use this whenever the user mentions GTS NX, midas GTS, FEA NX, midas FEA, FEAmain, the GTS NX API or APIServer, NX GeoTech / SmartTools, .gts / .fea / .mec / .nfxp / .fpn files, MecSolver, or asks to model, mesh, modify, check, convert, solve, or post-process a model in GTS NX or FEA NX.
---

# MIDAS GTS NX Unified Skill

This skill provides one unified workflow for MIDAS GTS NX — combining direct `.gts`/`.mec` file authoring, live open-window API & GUI automation, binary `.gts` patching, headless `MecSolver.exe` solving, and `.nfxp` post-processing.

## Session Start & Precedence Rules

1. **Always resolve the skill folder path (`$SKILL`):**
   ```powershell
   $SKILL = "$env:USERPROFILE\.claude\skills\gts-nx"   # or your installed skill folder
   ```
   Commands below assume you may be working inside a user project directory, **not** `$SKILL`.
2. **Precedence when docs conflict:** If anything in `references/bridge-route.md` or `references/file-route.md` disagrees with this `SKILL.md`, **`SKILL.md` wins**.
3. **Consult references for unknown schemas:** GTS NX silently accepts wrong type codes and silently drops unknown field names. Before writing a record type, deck card, or binary `.gts` table you have not written before, check `references/api-notes.md` and `references/file-route.md`.

## 1. Pick the Right Entry Point for the Task

| User request | Recommended entry point | Why |
|---|---|---|
| Build a model file from a description, drawing, or report (nothing open) | Direct `.gts` / `.mec` generation (`scripts/filetools/`, `gtstable.py`) | Writes everything including loads, interfaces, geogrids, seepage, and UDSM materials with no GUI needed |
| Read or edit the currently open model; "connect to GTS NX"; live API build | Live API bridge (`scripts/nx.py`, `mcp_server/bridge_tools.py`, `gui_tools.py`) | Operates directly on the active GTS NX document tab |
| Live API build needing records the channel refuses (nodal forces, pressure, beam roll angle, functions, springs, `_GDISP`) | Live API build -> Save As -> binary `.gts` patch (`mcp_server/gts_patch.py`) -> verify deck -> reopen | Combines live API creation with binary `.gts` tables cleanly (Section 4) |
| Inspect, re-mesh, rename, or add stages/cases to an existing GUI-built `.gts` | Table-level `.gts` edit on a copy (`scripts/gtstable.py`) | Preserves untouched binary blocks byte-for-byte; verify in a scratch instance |
| Solve, check convergence, or extract results only | `MecSolver.exe` (`run_tool.py run_mec_solver`) + `.nfxp` readers | Fast headless solving and validated result extraction (Section 5) |

If the user names an existing model as a pattern ("make it like that file"), inspect that model first and match how it defines loads, sections, and stages — via the live bridge if it is the active tab, otherwise from disk (`run_tool.py inspect_gts_model`, `scripts/gts_dump_rows.py`).

## 2. Live GTS NX API Bridge & Window Control (`references/bridge-route.md`, `references/api-notes.md`)

```
your Python -- HTTP + token --> scripts/relay.py (127.0.0.1:10124) <-- long poll -- nx_bridge.js in the
                                                                    NX GeoTech page -- nx-api: --> GTS NX
```

### Connect
1. List running GTS NX windows (the API bridge has been tested on **v380** builds):
   ```powershell
   Get-Process NXGTmain -ErrorAction SilentlyContinue | Select-Object Id, MainWindowTitle, Path
   ```
2. Start the local loopback relay in the background unless port `10124` already answers (generates `scripts/token.txt` on first run):
   ```powershell
   python -u "$SKILL\scripts\relay.py"
   ```
3. Once per GTS NX install, install the bridge script (copies `nx_bridge.js` and adds one `<script>` line to `composer.html`; tell the user first):
   ```powershell
   python "$SKILL\scripts\install_bridge.py" install "<GTS NX install folder>"
   ```
4. Ask the user to open **Tools > NX GeoTech > 2D** in the GTS NX window holding the target model and leave it on its first page.
5. Verify the connection, active model, and units:
   ```powershell
   python -c "import os, sys; sys.path.insert(0, os.path.join(os.environ['SKILL'], 'scripts')); import nx; print(nx.op(nx.UNIT, None), nx.db_get('PROJ').get('1',{}).get('MODEL_TYPE'), 'MSET:', len(nx.db_get('MSET')), 'NODE:', len(nx.db_get('NODE')))"
   ```

### Python Bridge API
```python
import os, sys
SKILL = os.path.expanduser(r"~\.claude\skills\gts-nx")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
sys.path.insert(0, os.path.join(SKILL, "mcp_server"))
import nx, bridge_tools, gui_tools

nx.db_get("MATL")                             # {key: row}
nx.db_add("NODE", {"1": {"POS": [0, 0, 0]}})  # add rows
nx.db_set("PROJ", {"1": row})                 # replace full row
nx.op(nx.UNIT, None)                          # {"FORCE": "kN", "DIST": "m", ...}
bridge_tools.delete("ELEM", ["1", "2"])       # nx.py has no db_delete; back up first (no undo)
```

### Mandatory Live-Bridge Rules
- **Active tab & multi-window trap:** The bridge answers for the **active document tab**. If two GTS NX windows have the NX GeoTech page open, commands alternate between them silently. Before every batch of writes, verify units and identifying counts (`MSET`, `NODE`, `ELEM`) across repeated reads; never write if counts alternate.
- **Units:** Live API writes use **session units** (opening another file can change them). `.gts` files and `.mec` decks are always **SI (`N`, `m`, `Pa`)**.
- **Read back every write:** Unknown fields are dropped silently and invalid element `TYPE` numbers are accepted without error.
- **Refused by the channel** (full list in `references/api-notes.md` Section 2): `GFORC`, `GPRES`, `GMMNT`, `BODYFORCE`, `GDISP`, `ECRD`, `FUNC`, `SPRS`, `CORD`, `ESET`, and 3D auto-meshing (`GEN_2D` works for 2D; for 3D solids write a structured hexa grid yourself). Add refused records via the binary file patch step (Section 4) — never substitute weight stubs for loads.

### Window Automation (Save, Open, Perform, Screenshot, Output Pane)
Use `mcp_server/gui_tools.py` — it targets a specific `NXGTmain.exe` PID directly, uses Windows messages (no mouse/keyboard), requires no `imptest/pid.txt`, and works on both untitled and named models:
```python
win = gui_tools.Win(pid)
win.screenshot(r"C:\path\view.png")
win.output_tail(30)
win.save_as(r"C:\path\new_model.gts")   # refuses to overwrite; tell the user where it saves first
win.open(r"C:\path\new_model.gts")      # wait until two bridge reads a few seconds apart agree
win.perform()
```
Use `scripts/mxt_import_test/` for helpers `gui_tools.py` does not wrap: `open_model.py` (launch a fresh GTS NX window showing a `.gts` file), `scratch_deck.py` (export a `.mec` deck in an isolated scratch GTS NX process and stop the solver; set `GTSNX_EXE` if not in default Program Files), `run_own.sh` (unattended deck/solve runs), `setunit.py` (status-bar length unit), and `close_open.py` (close a named tab then open another).

## 3. Direct `.gts` and `.mec` File Authoring (`references/file-route.md`)

All 18 file and solver tools run directly from the CLI with no MCP server and no GTS NX window:
```powershell
python "$SKILL\scripts\filetools\run_tool.py" list
python "$SKILL\scripts\filetools\run_tool.py" help create_3d_gts_model
python "$SKILL\scripts\filetools\run_tool.py" create_3d_gts_model --json args.json
python "$SKILL\scripts\filetools\run_tool.py" inspect_gts_model gts_path=C:\path\model.gts
python "$SKILL\scripts\filetools\run_tool.py" export_gts_to_mec gts_path=C:\path\model.gts
python "$SKILL\scripts\filetools\run_tool.py" export_gts_file mec_path=C:\path\model.mec output_gts_path=C:\path\model.gts
python "$SKILL\scripts\filetools\run_tool.py" run_mec_solver mec_path=C:\path\model.mec wait=true
```

- **Built-in generators:** `create_3d_gts_model` handles layered hexa ground, sloped embankments, 3D blocks, beams, trusses, surcharges, point loads, and load/unload stages; `create_2d_slope_model` handles 2D SRM slopes.
- **Custom geometries / physics:** Clone `scripts/filetools/template_base.gts` block by block (`midas_3d_gts.parse_gts_binary`, `gts_pack_block`), or edit an existing/benchmark `.gts` table-by-table with `scripts/gtstable.py`.

### Known Tool Limits
- **`create_3d_gts_model` defaults:** Solves headless from its `.mec`, **but GTS NX GUI refuses to run it** (*"There is no time step data at analysis control"*).
- **`export_gts_to_mec`** (internally `compile_gts_to_mec`): Does **not** support 2D/3D geogrids (prop 109/209), seepage records, prescribed displacements (`_GDISP`), or per-stage `iLoadStep=0` increments. For those models, write the `.mec` cards directly or let GTS NX export its `.mec` deck via `scratch_deck.py` / `run_own.sh <copy.gts> deck`.
- **`inspect_gts_model`:** Misreads per-stage `iLoadStep=0` increments as `1`.

### Canonical Modelling Rules (Details in `references/file-route.md`)
- `.gts` stores SI (`N`, `m`, `Pa`) regardless of GUI display units; `.mec` floats **must** include a decimal point (`.`), and multi-line bulk headers **must** have exactly 9 fields (8 commas).
- Hardening Soil (`_ModelType = 21`) must populate **both** `_HSSM_*` and `_ModMohr_*` field families; Mohr-Coulomb (`_ModelType = 3`) must set explicit dilatancy (`_BDilatancyAngle = 1`).
- 1D Beam = `_TYPE = 104` with `_ECRD._VREFVEC` along upright local Z and `_BETAANGLE = 0` (in `.mec`, `CBAR` takes `z_local x x_elem`); 1D Truss = `_TYPE = 111` (never legacy `100`, and no `_ECRD`).
- Put structural-member supports in their own `_BSET`, activated in the same stage as those members.
- Load/unload staging: `ClearDisp = ON` up to the stage *before* live loading (zeros at `LOAD = 1.0` of that stage), `OFF` in the load and unload stages.
- Set `Result Step = Last Step` on 3D models (`_ACTRNONLINEARTAB_ACTRNLOUTREQ = 1` in `.gts`, `NLPARM` field 9 = `NO` in `.mec`) unless intermediate curve points are required; use tolerances `0.005` / `1e-4` for UDSM live-load stages.
- Always finish with `inspect_gts_model` (check `diagnostics_warnings`). **Never** overwrite or regenerate a file the user has open or is solving — write to a new filename.

## 4. Live API Build + Binary `.gts` Patch Workflow

Use this sequence when building live through the API and adding records the API channel refuses:

1. **API build:** Create everything the channel accepts, including empty **load sets (`LSET`)** and the **stages (`STAG`)** that activate/deactivate them.
2. **Save As:** Save to a new `.gts` file via `gui_tools.Win(pid).save_as(path)` (tell the user the path first).
3. **Binary patch:** Write refused tables into a new copy without disturbing other bytes:
   - Nodal forces (`_GFORC`) and upright 3D beam roll angle (`_ECRD._BETAANGLE = 0`, fixing `CREATE_1D`'s `90°`):
     ```python
     import os, sys
     sys.path.insert(0, os.path.join(os.path.expanduser(r"~\.claude\skills\gts-nx"), "mcp_server"))
     import gts_patch
     gts_patch.add_nodal_forces(src_gts, out_gts, forces, force_unit="kN", upright_beam_elements=beam_ids)
     ```
   - Edge pressures (`_GPRES`), prescribed displacements (`_GDISP`), or water-level functions (`_FUNC`): see binary layouts in `references/api-notes.md` Sections 13 & 15 and `references/file-route.md`.
4. **Verify deck in a scratch instance:** Run `scratch_deck.py` (or `run_own.sh <copy.gts> deck`) on a **copy** in the same GTS NX build, stop its solver once `.mec` appears, and inspect the deck (`FORCE`, `PLOAD*`, `SPCD`, `LOAD`, `PBAR`/`CBAR`, `PROD`/`CROD`, `FLTBL`).
5. **Reopen and run:** Close the old tab (`close_open.py`) or open the finished file (`gui_tools.Win(pid).open(out_gts)`), wait until two bridge reads a few seconds apart agree, verify, then `win.perform()`.

The reverse also works seamlessly: generate a `.gts` directly on disk, open it in GTS NX, and inspect or adjust it live through the API bridge.

## 5. Solve and Read Results

### Headless Solving & Threading
```powershell
& "C:\Program Files\MIDAS\GTS NX\64bit Solver\MecSolver.exe" model.mec -s auto -iMec2009W64 -p4 --product 67 --cur_ver=2001 --build_num=1 --lock_ver=256
```
Or run `python "$SKILL\scripts\filetools\run_tool.py" run_mec_solver mec_path=C:\path\model.mec wait=true`.

- **Threading rule:** Avoid `-p 16` (causes 3D frontal-solver deadlocks). Use **`-p 1`** for parallel batch solves or whenever solver stability is untested (`run_mec_solver` auto-selects `-p 1` on 3D). Use **`-p 4`** (up to `-p 8` on large verified decks) for single 3D runs where memory permits.
- **Never touch the user's solver:** Check running `MecSolver.exe` processes (`gui_tools.solvers()` or `tasklist`) and only stop PIDs you started.
- **Solver build difference:** Different GTS NX builds' `MecSolver.exe` binaries can differ slightly on nonlinear plasticity decks. **Always report which solver build produced your numbers.**
- **Convergence trap:** A run with `PARAM, RUNAFTERERROR, YES` keeps going after `WARNING [4024] FAILED TO CONVERGE`, and runs with hundreds of bisections still exit `0`. Count real bisections with `BISECTING` (not `BISECT`, which matches stage summary headers) and read the `.log` to the end.

### Reading & Validating `.nfxp` Results
- CLI tools: `run_tool.py inspect_nfxp_file`, `extract_nfxp_results`, `extract_nfxp_element_results`.
- Python readers: `scripts/filetools/midas_nfxp.py` (`NfxpFile`, memory-mapped, best for multi-GB staged files), `scripts/nfxp_big.py` (multi-GB / thermal-stress), `scripts/nfxp.py` (small files), and `scripts/extract_results.py`. Values are always SI (`N`, `m`).
- **Validate every new read before reporting:**
  1. Summed vertical reaction (`T3 SPC_FORCE`) = total weight + applied loads at end of every stage.
  2. Peak displacement matches the `.log` maximum.
  3. Read the `.mec` deck GTS NX actually wrote to confirm what was solved.

## 6. Standing Engineering & Reporting Rules

- **Real records only — no stand-ins.** Loads must be real load records in load sets switched by stages; structural members must use real beam/truss properties and sections as a GUI user would define them.
- **Announce GUI actions first.** Always state what you are about to do in an open GTS NX window and where files will be saved *before* triggering dialogs.
- **Sanity-check printed section properties** against `I <= A (h/2)^2`.
- **Report clearly:** Lead with whether it worked; label assumed values as assumptions; flag any discrepancy from what was requested; state which solver build was used; list anything unverified or unsaved.

## 7. Local MCP Server

- `mcp_server/gts_nx_mcp.py` serves this entire skill locally over stdio as **40 MCP tools** (`guide`, `guide_search`, `bridge_*`, `gui_*`, `gts_add_nodal_forces`, `fea_inspect_model`, `fea_run_solver`, plus the 18 direct file/solver tools) for clients without native skills. It reads `SKILL.md` and `references/` live.
- See `mcp_server/README.md` for the full tool table and client registration commands. Only modify a client's MCP config when the user explicitly asks and names the client.
- `scripts/filetools/server.py --transport stdio` runs the standalone 18-tool file/solver MCP server.

## 8. MIDAS FEA NX Extension (`references/fea-nx.md`, `scripts/fea_nx.py`)

MIDAS FEA NX uses the **exact same `DATAPOOL_COMPONENT_*` (FileVersion 370) binary database, Nastran `.mec` cards, `MecSolver.exe` flags, and `.nfxp` result format** as GTS NX (verified with zero column differences in `_MATL`, `_PROP`, `_STAG`, `_GTMCAS`, `_STRMODEL`).

- **CLI & Python helper:** `python "$SKILL\scripts\fea_nx.py" status | inspect <model.fea> | solve <model.mec> [--threads 1]` (or MCP tools `fea_inspect_model` and `fea_run_solver`).
- **Shared tools that work directly on `.fea` / `.mec` / `.nfxp`:** `scripts/gtstable.py`, `scripts/gts_dump_rows.py`, `inspect_gts_model`, `inspect_mec_model`, `modify_mec_model`, `inspect_nfxp_file`, `extract_nfxp_results`, `midas_nfxp.NfxpFile`, `scripts/nfxp.py`, and `scripts/nfxp_big.py`.
- **Window automation:** `mcp_server/gui_tools.py` (`processes("fea-nx")` and `Win(pid)`) supports both `NXGTmain.exe` (GTS NX) and `FEAmain.exe` (FEA NX).
- **Differences from GTS NX:** FEA NX has **no `SmartTools` folder** (so the WebView2 `relay.py` API bridge does not apply); `export_gts_to_mec` does not emit non-staged `SOL 101` subcases or `_GPRES` (`PLOAD4`) cards (write `.mec` directly or export from `FEAmain.exe`); solver defaults to `C:\Program Files\MIDAS\FEA NX\64bit Solver\MecSolver.exe` (override via `FEANX_SOLVER_EXE`).
