# Route A in full: driving a running GTS NX through the API bridge

## Contents (line numbers of this file)

-    23  Connect
-    67  Working through the bridge
-    95  What the channel cannot do
-   113  Recipes (scripts/)
-   142  Results

# GTS NX bridge

GTS NX (v380 builds) ships an internal API behind its embedded NX GeoTech (SmartTools) pages: the WebView2 page posts `nx-api:` messages directly to GTS NX. This skill rides that channel:

```
you -- HTTP + token --> scripts/relay.py (127.0.0.1:10124) <-- long poll -- nx_bridge.js in the
                                                               NX GeoTech page -- nx-api: --> GTS NX
```

Read `references/api-notes.md` before writing any new record type or operation — it holds the record formats, type codes, the list of what the channel allows/refuses, and the binary `.gts` / `.nfxp` layouts.

## Connect

1. Confirm GTS NX is running and note its windows. Several instances may be open; the bridge only reaches the window whose NX GeoTech page is open.
   ```powershell
   Get-Process NXGTmain -ErrorAction SilentlyContinue | Select-Object Id, MainWindowTitle, Path
   ```
2. Start the relay in the background (stays up for the session). It writes a random token to `scripts/token.txt` on first run; `nx.py` reads it automatically. Do not commit or print `token.txt`.
   ```powershell
   python -u scripts\relay.py
   ```
3. Install the bridge into that install's `SmartTools` folder once per install. This copies `nx_bridge.js`, adds one `<script>` line to `composer.html`, and keeps the original as `composer.html.before-bridge`. Tell the user before modifying their install folder; `uninstall` reverts it.
   ```powershell
   python scripts\install_bridge.py install "<GTS NX install folder>"
   ```
4. Ask the user to open **Tools > NX GeoTech > 2D** in the GTS NX window holding the target model and leave it on its first page (the bridge stops if they click into a wizard). A small badge appears bottom-left: green `"Bridge: connected"`, grey `"relay offline"`, or no badge if a different page opened.
5. Check the link and identify which window/model you are talking to:
   ```powershell
   python -c "import sys; sys.path.insert(0,'scripts'); import nx; print(nx.op(nx.UNIT, None), nx.db_get('PROJ').get('1'))"
   $nx = Get-Process NXGTmain; Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'msedgewebview2.exe' -and $nx.Id -contains $_.ParentProcessId } | Select-Object ParentProcessId
   ```
   State which model is connected before writing anything.

Two important traps:
- **Two windows with the page open answer in turn.** If the NX GeoTech page is open in two GTS NX windows, both poll the relay and commands alternate silently between the two models. Before any write, read two collections repeatedly and require identical, self-consistent answers; if they alternate, close the page in the other window first.
- **A relay left over from another folder.** If port `10124` responds with `missing or wrong X-Bridge-Token`, another `relay.py` instance is already running with a different `token.txt`. Check with `Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'relay\.py' }`.

For GUI actions (save, save as, open, perform, screenshot, output pane), use `mcp_server/gui_tools.py` (`Win(pid)`), announcing actions to the user before triggering dialogs.

## Working through the bridge

`scripts/nx.py` is the Python client (`db_get`, `db_add`, `db_set`, `op`, `status`), plus operation constants and verified element type codes. For row deletion (not in `nx.py`), use `bridge_tools.delete(collection, keys)` from `mcp_server/bridge_tools.py`.

```python
import nx
nx.db_get("MATL")                                   # {key: row}
nx.db_add("NODE", {"1": {"POS": [0.0, 0.0, 0.0]}})  # add rows
nx.db_set("PROJ", {"1": row})                       # replace a row (send the full row back)
nx.op(nx.UNIT, None)                                # {"FORCE": "kN", "DIST": "m", ...}
```

Habits that prevent corrupted models:
- **Read before you write.** Check units (`nx.op(nx.UNIT, None)`), `PROJ` (`MODEL_TYPE` 0 = 3D, 1 = 2D; `GRAVITY_DIR` 0 = Y, 1 = Z), and row counts first.
- **Read back after every write.** GTS NX validates almost nothing: it accepts any element `TYPE` number, silently drops unknown field names, and still returns `GFNX command complete`.
- **Learn unknown formats from GTS NX itself.** Post a minimal row and read it back to see the full schema with defaults, then delete it; never guess type codes.
- **Back up before deleting.** Run `scripts/backup_model.py <out.json>` (or `bridge_tools.backup(path)`) before deleting meshes; there is no undo on this channel.

## What the channel cannot do

| Need | Why not | How to handle it |
|---|---|---|
| 3D auto-meshing of a solid | Only 1D and 2D mesh ops (`GEN_1D`, `GEN_2D`) are exposed | Write a structured hexa grid directly via `NODE` + `ELEM`, or mesh via Route B (Gmsh / `create_3d_gts_model`) |
| Pressure, nodal force, moment, body force, prescribed displacement, functions, beam `_ECRD` | `GPRES`, `GFORC`, `GMMNT`, `BODYFORCE`, `GDISP`, `FUNC`, `ECRD` are blocked | Create the load set (`LSET`) and stage switches (`STAG`) through the bridge, Save As, then patch the table into the saved `.gts` (Route A + B, `mcp_server/gts_patch.py`) |
| Save, open, perform, screenshot | Not on the `nx-api:` channel | Use `mcp_server/gui_tools.py` (`Win(pid).save_as`, `.open`, `.perform`, `.screenshot`, `.output_tail`) |

When building a new model file from scratch with nothing open in GTS NX, use **Route B** (`references/file-route.md`) directly.

## Recipes (scripts/)

| Script | Does |
|---|---|
| `nx.py` | Small Python client for the bridge relay (`db_get`, `db_add`, `db_set`, `op`, `status`) |
| `relay.py`, `nx_bridge.js`, `install_bridge.py` | Local HTTP relay (`127.0.0.1:10124`), WebView2 bridge JS, and `composer.html` installer |
| `make_soil_block.py` | Rectangle outline -> face -> extruded solid (`LINES`, `FACE_BY_EDGES`, `EXTRUDE`), cleanup, bbox check via `GEOM_QUERY` |
| `make_soil_material.py` | Mohr-Coulomb material and 3D solid property via the bridge |
| `remesh_structured.py <size>` | Replace the mesh on a box solid with a uniform 8-node hexahedral grid in a linked mesh set |
| `footing_1_soil_grid.py` | Gravity to `-Z`; graded hexa grid with extra grid lines so a footing lands cleanly on nodes |
| `footing_2_analysis.py` | Supports, load sets, three construction stages, analysis control, construction-stage analysis case |
| `check_mesh.py` | Counts, element types, extents, edge lengths, unused nodes |
| `backup_model.py <out.json>` | Dump every readable collection of the connected model to one JSON file |
| `clear_model.py` | Empty the connected model (keeps project settings, default mesh set, self-weight). Destructive: back up first |
| `gtstable.py` | Generic row-level read/edit/append/delete of any `.gts` binary table with byte-identical untouched blocks |
| `gts_dump_rows.py <file.gts> <record> [keys] [--all]` | Inspect non-empty columns of chosen rows of any `.gts` record table |
| `nfxp.py`, `nfxp_big.py`, `nfxp_mm.py` | Binary `.nfxp` result readers (`nfxp_big.py` memory-mapped for multi-GB and thermal-stress files) |
| `extract_results.py <file.nfxp>` | Extract displacements, soil stresses, shell forces to CSV + summary |
| `deck_cards.py` | Helper utilities for parsing `.mec` deck cards |
| `open_save_test.ps1 -Model <copy.gts> [-Save]` | Open a scratch copy in an isolated GTS NX process, check for dialogs, optionally save, close |
| `mxt_import_test/open_model.py`, `scratch_deck.py`, `run_own.sh`, `run_analysis.sh` | Isolated GTS NX process helpers (open visibly, export `.mec` deck, unattended solve) |
| `mxt_import_test/save_as.py`, `perform.py`, `close_open.py`, `setunit.py`, `cap.py`, `tv.py` | Legacy window-message helpers (prefer `mcp_server/gui_tools.py` for new Python scripts) |
| `filetools/run_tool.py` | CLI runner for all 18 Route B file tools (`list`, `help <tool>`, `<tool> key=value`) |

Shell elements on an existing solid mesh: draw the outline with `LINES` on the surface, then run `nx.GEN_2D` on the outline's edge keys with the shell property. When the solid mesh already has nodes at those positions, GTS NX reuses them so the shell shares nodes with the solid.

## Results

After solving, GTS NX writes beside the `.gts` file: `<model>_<case>.log` and `.out` (convergence & per-increment maxima), `.mec` (exact solver input deck), and `.nfxp` (binary results in SI: `N`, `m`).

- For small files: `scripts/nfxp.py` (`r = nfxp.Results(path); r.labels(0); tz = r.get(step, "T3 TRANSLATION", n_nodes)`).
- For large / multi-GB staged files: prefer `scripts/filetools/midas_nfxp.py` (`NfxpFile`, memory-mapped, stage-aware) or `scripts/nfxp_big.py`.
- Always validate any new read against independent checks: summed vertical reactions (`T3 SPC_FORCE`) = total weight + applied loads at end of every stage, and peak displacement matches the `.log` maximum.
- Note on `Clear Displacement`: a stage with `GEOPARM` `U` / `UE` stores its final increment as all zeros for displacement, while element strains remain cumulative since activation unless `UE` is set.
