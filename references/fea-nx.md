# MIDAS FEA NX Extension

MIDAS FEA NX shares the same underlying MIDAS NX platform (`_FXABULKDATAFILE_` FileVersion 370 binary database, Nastran-style `.mec` solver decks, `MecSolver.exe`, and `.nfxp` binary result files) as MIDAS GTS NX. Every finding below was verified directly against real FEA NX models (`11_Cantilever_Solid Block` linear static `SOL 101` and `07 3D Abutment Foundation Pile` staged nonlinear `SOL 300`) and `C:\Program Files\MIDAS\FEA NX\64bit Solver\MecSolver.exe`.

## 1. What Works Directly Across Both GTS NX and FEA NX

| Component | Compatibility | Notes |
|---|---|---|
| **`.fea` binary files** | **Identical binary layout** | Same `DATAPOOL_COMPONENT_*` block structure (`_FXABULKDATAFILE_`, `_FileVersion = 370`). Zero column differences in `_MATL`, `_PROP`, `_STAG`, `_GTMCAS`, `_STRMODEL`. `parse_gts_binary`, `scripts/gtstable.py`, `scripts/gts_dump_rows.py`, and `inspect_gts_model` all read `.fea` files cleanly. |
| **`.mec` solver decks** | **Identical Nastran syntax** | Exact 9-field (8-comma) rules and explicit decimal-point floats. `inspect_mec_model` and `modify_mec_model` work directly. Header says `$$ midas FEA NX Data File` and `PARAM, UNITS, M-N-J-SEC`. |
| **`MecSolver.exe` headless solver** | **Identical CLI flags** | `C:\Program Files\MIDAS\FEA NX\64bit Solver\MecSolver.exe` accepts `-s auto -iMec2009W64 -p<n> --product 67 --cur_ver=2001 --build_num=1 --lock_ver=256`. Verified on 3D `SOL 101` cantilever deck (`rc = 0`, 0 warnings). |
| **`.nfxp` binary results** | **Identical result layout** | `inspect_nfxp_file`, `extract_nfxp_results`, `extract_nfxp_element_results`, `midas_nfxp.NfxpFile`, `scripts/nfxp.py`, and `scripts/nfxp_big.py` all work directly (verified `T3 TRANSLATION` matches `.log` `MAXIMUM TRANSLATION` to 5 significant figures). |
| **Window automation (`gui_tools.py`)** | **Supported (`FEAmain.exe`)** | `gui_tools.processes()` and `gui_tools.Win(pid)` support both `NXGTmain.exe` (GTS NX) and `FEAmain.exe` (FEA NX). |

## 2. Verified Differences vs. GTS NX

1. **No WebView2 live API bridge:** `C:\Program Files\MIDAS\FEA NX` has no `SmartTools/composer.html` folder, so `relay.py` / `nx_bridge.js` / `bridge_*` tools do **not** apply to FEA NX. Use direct `.fea`/`.mec` authoring, `scripts/gtstable.py`, `scripts/fea_nx.py`, `mcp_server/gui_tools.py`, and `MecSolver.exe`.
2. **Executable & solver paths:**
   - Main GUI: `C:\Program Files\MIDAS\FEA NX\FEAmain.exe` (override with `FEANX_EXE`)
   - 64-bit solver: `C:\Program Files\MIDAS\FEA NX\64bit Solver\MecSolver.exe` (override with `FEANX_SOLVER_EXE`)
3. **Non-staged `SOL 101` and `_GPRES` caveat in `export_gts_to_mec`:**
   - `export_gts_to_mec` (`compile_gts_to_mec`) is designed for staged (`_STAG`) geotechnical models and does **not** emit non-staged `SOL 101` linear static subcases or `_GPRES` (`PLOAD4`) pressure cards.
   - For non-staged FEA NX models (linear static `SOL 101`, eigenvalue `SOL 103`, nonlinear static `SOL 106`, time history `SOL 307/308`) or models with `_GPRES`, either write the `.mec` deck directly or let `FEAmain.exe` export its `.mec` deck.
4. **Creating new `.fea` files:** Prefer cloning a clean `.fea` base file (or editing an existing `.fea` copy with `scripts/gtstable.py`) so FEA NX's native preamble and default tables stay intact.

## 3. CLI & Python Usage (`scripts/fea_nx.py`)

```powershell
python "$SKILL\scripts\fea_nx.py" status
python "$SKILL\scripts\fea_nx.py" inspect "C:\path\to\model.fea"
python "$SKILL\scripts\fea_nx.py" solve "C:\path\to\model.mec" --threads 1
```

In Python:
```python
import os, sys
SKILL = os.path.expanduser(r"~\.claude\skills\gts-nx")
sys.path.insert(0, os.path.join(SKILL, "scripts"))
sys.path.insert(0, os.path.join(SKILL, "mcp_server"))
import fea_nx, gtstable, gui_tools

print(fea_nx.status())
rep = fea_nx.inspect_fea(r"C:\path\to\model.fea")
res = fea_nx.run_fea_solver(r"C:\path\to\model.mec", threads=1, wait=True)

# Window automation on running FEAmain.exe
fea_wins = gui_tools.processes("fea-nx")
if fea_wins:
    win = gui_tools.Win(fea_wins[0]["pid"])
    win.screenshot(r"C:\path\feanx_view.png")
    print(win.output_tail(30))
```

## 4. Linear Static `SOL 101` `.mec` Deck Reference (Verified from FEA NX)

```nastran
$$      midas FEA NX Data File
SET 1 = 1 THRU 2976
SOL 101
TITLE = Linear

SUBCASE 1
  LABEL = Linear Static
  LOAD = 2
  SPC = 6
  GEOPARM = 1
  DISPLACEMENT(PLOT, TRP) = ALL
  OLOAD(PLOT) = ALL
  SPCFORCES(PLOT) = ALL
  FORCE(PLOT, CORNER) = ALL
  STRESS(PLOT, CORNER) = ALL
  NLOUTPUT(PLOT, CORNER) = ALL

BEGIN BULK
PARAM, UNITS, M-N-J-SEC
PARAM, AUTOSPC, ALL
...
ENDDATA
```
