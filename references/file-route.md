# Route B in full: writing `.mec` decks and `.gts` files directly

All 18 functions run from the command line with no MCP connection and no GTS NX window:
```powershell
python scripts\filetools\run_tool.py list
python scripts\filetools\run_tool.py help <tool>
python scripts\filetools\run_tool.py <tool> key=value ...
python scripts\filetools\run_tool.py <tool> --json args.json
```

More binary `.gts` table layouts are documented in `references/api-notes.md` Sections 9–15.

## The tools (18 Tools)
- `list_workspace_models(directory, recursive)`: List `.mec`, `.fpn`, `.gts`, `.nfxp`, `.out`, and `.log` files in a project directory.
- `create_3d_gts_model(output_gts_path, ...)`: Create a solver-ready 3D `.gts` (FileVersion 370) + companion `.mec` with 3D `CHEXA`/`CPENTA` stratigraphy, sloped embankments, discrete 3D blocks, `1D | Beam` (`_TYPE = 104`), `1D | Truss` (`_TYPE = 111`), `Elastic` / `Mohr-Coulomb` / `Hardening Soil` / `UDSM` (`MATSU`) materials, split boundary sets, and staged load-unload sequences.
- `inspect_gts_model(gts_path)`: Directly inspect any binary `.gts` project (`_MATL`, `_PROP`, `_ECRD`, `_BSET`, `_STAG` diagnostics).
- `export_gts_to_mec(gts_path, output_mec_path)`: Compile a native `.gts` v370 project into a Nastran `.mec` deck without opening GTS NX (note limits in Section 6 below).
- `create_2d_slope_model(output_mec_path, ...)`: Generate a 2D plane-strain slope stability `.mec` (`SOL 192` SRM) + `.gts` project + mesh preview PNG.
- `export_gts_file(mec_path, output_gts_path)`: Convert a 2D/3D `.mec` solver file into a native binary `.gts` project.
- `export_gts_neutral_file(mec_path, output_fpn_path)`: Convert a `.mec` solver file into a GTS NX Neutral File (`.fpn`).
- `inspect_mec_model(mec_path)`: Parse node/element counts, materials, properties, 9-field Nastran comma checks, and stage/convergence diagnostics.
- `modify_mec_model(...)`: Update soil, structural, geogrid, and interface parameters, plus `ClearDisp` stages, `Last Step` output control, and nonlinear tolerances (`eps_force`, `eps_work`).
- `find_nodes_by_coordinates(mec_path, x, y, z, max_count)`: Find nearest node IDs to any `(x, y, z)` coordinate.
- `run_mec_solver(mec_path, threads=16, wait=False)`: Run `MecSolver.exe` headlessly on a `.mec` or `.gts` file (auto-selects `-p 1` on 3D meshes to prevent frontal-solver deadlock).
- `check_solver_status(mec_path)`: Monitor live stage, increment (`INCR`), load factor (`LOAD`), and bisection progress from `.log` and `.out`.
- `inspect_nfxp_file(nfxp_path)`: Inspect `.nfxp` model type, saved steps/increments, SRM Factors of Safety, and result components.
- `extract_nfxp_results(nfxp_path, node_ids, result_type)`: Extract stage-by-stage nodal or element results.
- `extract_nfxp_element_results(nfxp_path, component, step, category, element_ids, element_type, pid)`: Extract element stresses/strains/forces with `element_type` and `pid` filtering.
- `generate_2d_contour_image(mec_path, nfxp_path, output_png_path, component, category, step)`: Render a 2D finite element contour plot.
- `evaluate_pile_load_test(nfxp_path)`: Compare simulated pile load test results against a 21-stage experimental curve.
- `evaluate_geogrid_cylinder_test(directory_or_mec_path, include_plot=True)`: Quantitative diagnosis & comparison plot for a 3D geogrid-reinforced sand cylinder test.

## 1. Materials (`_MATL` in `.gts` & Bulk Cards in `.mec`)
- **Internal `.gts` Units:** Binary `.gts` (`FileVersion 370`) ALWAYS stores internal SI units (`N`, `m`, `s`, `Pa = N/m^2`, `N/m^3`), regardless of the GUI display unit.
- **Linear Elastic (`_ModelType = 0` / `MAT1`):** Structural steel, concrete, elastic plates/clips (`rho = gamma / 9.80665` in `.mec`).
- **Mohr-Coulomb (`_ModelType = 3` / `MATEP2H, MOHR`):** Always set explicit dilatancy angle `psi` (`_Data_Iso_NonLinear_Mohr_BDilatancyAngle = 1` in `.gts` and continuation line 1 field 6 in `MATEP2H`). Leaving dilatancy blank defaults to associative flow (`psi = phi`). Note: `_Mohr_BTensileStrength` + `_DTensileStrength` alone may not cut off principal tension — verify in results before claiming tension cut-off.
- **K0 explicitly typed in:** Set `_Data_Iso_General_PARAMETER_InitStress_KoMethod = 1` (`0` computes `1 - sin(phi)` from friction angle) together with `KoInitStress`.
- **Hardening Soil (`_ModelType = 21` / `MATGN, HSOIL`):** In `.gts`, populate **both** `_Data_Iso_NonLinear_HSSM_*` and `_Data_Iso_NonLinear_ModMohr_*` families so GTS NX does not fall back to template defaults (`10 / 6 / 30 MPa, phi = 26°`).
- **Duncan-Chang (`_ModelType = 6`):** Block `_Data_Iso_NonLinear_Hyperbolic_*` (`Cohesion`, `FrictionalAngle`, `InitLoadModulus` `K`, `Exponent_n`, `FailureRatio`, `UserKur`+`Kur`, `UserKb`+`Kb`, `Exponent_m`, `MinTangentModulus`, `MinConfStress`, `AtmPressure` in Pa). Nonlinear elastic only (no MC yield surface).
- **User-Supplied Soil Material / UDSM (`_ModelType = 34` / `MATSU`):**
  - Populate `_Data_Iso_NonLinear_UserSup_File` and `_Data_Iso_NonLinear_UserSupSoil_FILE` (`520`-byte UTF-16LE DLL path).
  - Set `_Data_Iso_NonLinear_UserSupSoil_NMODEL = 0` (0-based index into `taMODEL` so GTS NX exports 1-based model index `1` on `MATSU`).
  - Pass stress/modulus parameters (`F/L^2`) in **Pa (`N/m^2`)**.
- **2D Geogrid (`_Type = 1`, `_ModelType = 3`, `_Structure = 1`):** Orthotropic fields `_Data_tOrtho_Parameter1_2DGeogrid_Parameter_ElasticModulus1/2`, `ShearModulus1`, `PoissonRatio1/2`, `_TENSILE` (0 = no tensile limit, 1 = active) + `_TENSILE1/2`, `_Data_tOrtho_Parameter2_2DGeogrid_UnitWeightY`. Deck: `MATGN2, mid, GEOGRID` + `MAT8` + `MAT5`. Axial stiffness `EA = E * thickness`.

## 2. Properties (`_PROP` in `.gts` & `PSOLID` / `PBAR` / `PROD` / `PSHELL` in `.mec`)
- **3D Continuum (`3D | Solid`):** `_TYPE = 300` -> `PSOLID`. Elements: `CHEXA` (`_ELEM._TYPE = 14`, 8 nodes: bottom 4 CCW then top 4), `CPENTA` (`12`, 6-node wedge: bottom 3 CCW then top 3), `CTETRA` (`8`).
- **2D Plate in 3D (`2D | Plate`):** `_TYPE = 200` -> `PSHELL, pid, mid, t, mid, , mid, , `. Elements: `CQUAD4` (`6`), `CTRIA3` (`4`).
- **2D Geogrid in 3D (`_TYPE = 209`):** `PSHELL` with membrane-only flags (line 2 field 5 = `1`, line 3 field 2 = `NO`). In 2D plane strain, geogrid is a 1D element (`_ELEM._TYPE = 2`, `_PROP._TYPE = 109` -> `CROD`/`PROD`).
- **3D Plane Interface (`_TYPE = 414`):** `_ELEM._TYPE = 50`, 8 nodes = 4 soil-side nodes (normal pointing out of soil toward structure) then 4 coincident structure nodes; `_Data_tOtherProp_tOtherInterface_nType = 1`, `_isLine = 0`, `_itrMatl`, `_dThickness = 1`.
- **1D Structural Beams (`1D | Beam`):** `_TYPE = 104` -> `PBAR` + `CBAR`.
  - Section `tadSize` arrays must have `DATAPOOL_COMPONENT_SIZE = 16` (`128` bytes per record).
  - `PBAR` fields 4, 5, 6 = `(Iz_gts, Iy_gts, Ix_gts)`.
  - **`_ECRD` vs `CBAR` Orientation:** In `.gts`, `_ECRD._VREFVEC` defines local Z (upright web), with `_BETAANGLE = 0`. In `.mec`, Nastran `CBAR` `(X1, X2, X3)` defines local Y = `z_local x x_elem`. Never copy `CBAR`'s vector directly into `.gts` `_VREFVEC` or the section rotates 90°.
- **1D Truss / Tie-Rods (`1D | Truss`):** Always use `_TYPE = 111` (`PROD` + `CROD`), **never** legacy `_TYPE = 100` (`Rod`), and emit **no** `_ECRD` records for truss elements.

## 3. Model Boundary Conditions & Prescribed Displacements
- **Split Boundary Sets:** Keep ground box supports (`BSet 1`, Stage 1) separate from staged structural supports (`BSet 2`, activated with the superstructure) to avoid duplicate-SPC warnings and Newton-Raphson bisections.
- **Prescribed Displacements (`_GDISP`):** Sits after `_GCONS` / `_GFORC` and before `_GPRES` / `_GRVT` (with `_INFO` row type `1002`). Columns: `_KEY`, `_NAME` (128 B), `_METHOD` (0), `_TYPE` (4), `_REFTYPE` (3), `_REFTARGET` (0), `_GFUNC` (0), `_DOF` (8 flag bytes `Tx Ty Tz Rx Ry Rz 0 0`), `_T1.._T3`, `_R1.._R3` (doubles, m/rad), `_LOADSET`, `_CONDITION` (0), S/D `_TARGET` (empty), S/D `_TARGETNODE`.
  - In `.mec`: emit `SPCD, <lset>, <node>, <dof>, <val>` **paired with** `SPC1, <own_spc_set>, <dof>, <node>`, and include `<own_spc_set>` in `SPCADD` **only** in the stage(s) where that load set is active. Keep gravity and prescribed displacements in separate load sets.

## 4. Construction Stages, `Clear Displacement`, and Per-Stage Controls
- **Clear Displacement timing:** `ClearDisp = ON` (`GEOPARM` `U` or `UE`) zeros displacements **at `LOAD = 1.000` of that stage**. Keep `ClearDisp = ON` on initialization/construction stages up to the stage *before* live loading, and **`OFF`** during loading and unloading stages.
- **Per-stage increments & output control:**
  - While `_STAG._ISANALCTRL = 0`, GTS NX uses the case-level `_GTACTR._ACTRNONLINEARTAB_*` settings (`ACTRNUMINC`, `ACTRNLOUTREQ`: `1` = Last step only / `NO`, `0` = Every increment / `YES`).
  - For **independent increments and store flags per stage**, set `_STAG._ISANALCTRL = 1`, `_SGTACTR` `iLoadStep = 0`, and populate `_SGTACTR._ACTR_NEW_ACTRNONLINEARTAB_ACTRNUMINC` and `ACTRNLOUTREQ` per stage (`1` = Last / `NO`, `0` = Every one / `YES`).

## 5. Headless Solver (`.mec`) Formatting & Threading Rules
- **Strict 9-Field (8-Comma) Rule:** Every multi-line `.mec` bulk card (`CHEXA`, `GRAV`, `MATSU`, `GEOPARM`, `NLPARM`, `PSHELL`, `MATEP2H`, `MAT8`, etc.) must have **exactly 8 commas (9 fields)** per line.
- **Explicit Decimal Points:** Every floating-point value in `.mec` (`GRID`, `CBAR`, `MAT*`, `FORCE`, `SPCD`, `GRAV`) **must** contain a decimal point (e.g. `-1.`, `0.`, `1.e+08`).
- **Threading:** Avoid `-p 16` on 3D meshes (frontal-solver deadlock). `run_mec_solver` auto-selects `-p 1` on 3D; `-p 1` is safest for parallel batches, while `-p 4` to `-p 8` speeds up single large 3D runs.
- **Convergence checks:** `PARAM, RUNAFTERERROR, YES` keeps solving after `WARNING [4024] FAILED TO CONVERGE`, and heavily bisected runs still exit `0`. Count real bisections with `BISECTING` (not `BISECT`) and check `.log` to the end.

## 6. Known Limitations of `export_gts_to_mec` & `inspect_gts_model`
- `export_gts_to_mec` (`compile_gts_to_mec`) does **not** currently emit 2D/3D geogrid cards (`_TYPE = 109 / 209`, `MATGN2 GEOGRID`, `MAT8`), unsaturated seepage tables (`_USPF`, `_SFFL`), prescribed displacements (`_GDISP` -> `SPCD` + paired `SPC1`), or per-stage `iLoadStep = 0` `NLPARM` counts. For models using those features, either write the `.mec` deck directly from your generator or let GTS NX export its own `.mec` via `scripts/mxt_import_test/scratch_deck.py` / `run_own.sh <copy.gts> deck`.
- `inspect_gts_model` misreads per-stage `iLoadStep = 0` increments as `1`.
- A model built by `create_3d_gts_model` with all default arguments solves headlessly from its `.mec`, but GTS NX GUI may refuse it (*"There is no time step data at analysis control"*).
