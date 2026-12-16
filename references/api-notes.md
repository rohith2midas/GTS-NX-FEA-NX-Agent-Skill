# GTS NX in-app API notes

Everything here was observed on GTS NX v380 TEST 1106 (November 2026). Treat it as a record
of what worked on that build, not documentation: re-check with a read-back on other builds.

## Contents
1. Channel protocol
2. Collections the channel allows
3. Operations
4. Record formats
5. Type codes
6. Analysis setup records
7. Result files
8. Where the knowledge came from
9. Thermal records in the binary .gts file (file route)
10. Dynamic and damaged-plasticity records in the binary .gts file (file route)
11. Standalone SRM case (file route, 7 Dec 2026)
12. Records added on 8 Dec 2026 (user-supplied soil material, typed-in beam section, 3D beam orientation)
13. Beam with a section, truss, load sets (API) and the nodal force table (file) - 8 Dec 2026
14. 2D geogrid (1D) records and nonlinear control fields (file route, 14 Dec 2026)
15. Interface, embedded truss anchors, prestress, 2D project switch (API) and pressure / water level functions (file) - 15 Dec 2026

## 1. Channel protocol

SmartTools pages are plain files in `<install>\SmartTools`, loaded by the embedded WebView2
from `file://`. `composer.html` is the page behind Tools > NX GeoTech > 2D.

- Request: `chrome.webview.postMessage('nx-api:' + id + SEP + op + SEP + target + SEP + body)`
  with `SEP = '\x01'`. Use numeric ids; the bridge uses 900000001 and up so it never collides
  with the page's own sequence.
- Reply: a string message `'nx-api-res:' + id + SEP + text`.
- Database ops: `1` get, `2` add, `3` set, `4` delete. `target` is `COLLECTION` or
  `COLLECTION/key`; `body` is `{"Assign": {...}}` (keyed by row key for collection targets,
  the row itself for `COLLECTION/key`).
- Other ops: `target` empty, `body` is `{"Argument": {...}}` (a few take the object bare:
  REGEN `{}`, VIEWPOINT `{"idx": 5}` = zoom fit).
- Error texts seen: `Wrong request target` (collection not allowed on this channel),
  `Wrong DB path`, `Wrong Key`, `Unknown request` (no such op), `no_valid_targets`,
  `mesh_failed`. A successful op answers `GFNX command complete`.

The relay exposes this as `GET/POST/PUT/DELETE /db/<target>` and `POST /op/<number>`.

## 2. Collections the channel allows

Readable and writable: `PROJ`, `GEOM`, `GKEY`, `MATL`, `PROP`, `NODE`, `ELEM`, `MSET`, `LSET`,
`BSET`, `GCONS`, `GRVT`, `GPRST`, `STAG`, `SSET`, `GTMCAS`, `GTACTR`, `GTOCTR`, `CHMT`.

Blocked (`Wrong request target`): `GPRES`, `GFORC`, `GMMNT`, `GDISP`, `BODYFORCE`, `WPRES`,
`PRET`, `BEPL`, `BEPLN`, `GTSCAS`, `CORD`, `SCONS`, `SPRS`, `MPC`, `ESET`, `E2DTHICK`, `FUNC`,
`SPROP`, `ARLD`, `EBLD`, `LINTER`, `PSTR`, `SURF`, `GSDFN`, `MGCONF`, `GSET`, `DEFSIZE`, `UNIT`, `ECRD`.

`GEOM` rows: `{NAME, COLOR, HITEM, TYPE, GSET}` (TYPE 3 = solid, 1 = line body).
`GKEY` rows: `{BODY, ITEM_ITEM, ITEM_TYPE}` with ITEM_TYPE 2 = solid, 3 = face, 4 = edge,
5 = vertex; the row key is the sub-item key that operations take as a target.

## 3. Operations

| No. | Name | Argument |
|---|---|---|
| 11 | LINES | `{NAME, NAME_PREFIX, POINTS: [{X,Y,Z}], EDGES: [[i,j],...]}` |
| 12 | ARC | `{NAME, RADIUS, AXIS, REF_DIR, ORIGIN, START, END, REVERSE}` |
| 13 | INTERSECT | not used yet |
| 14 | FACE_BY_EDGES | `{EDGE_HITEM: [line body HITEMs], TOLERANCE: 1e-5, NAME}` |
| 15 | EXTRUDE | `{TARGET_HITEM: [face GKEY key], DIRECTION: {X,Y,Z}, LENGTH, SOLID: true, NAME}` |
| 16 | GEOM_DELETE | `{TARGET_HITEM: [HITEMs]}` |
| 17 | GEOM_QUERY | `{targets: [HITEM], include_faces: false}` -> bodies with bbox, vertices, edges |
| 21 | SIZE_CONTROL | `{name, targets: [edge keys], size}` |
| 22 | GEN_1D | `{targets, prop, mset_name, one_mset: 1, high_order, mid_proj: 1, size...}` |
| 23 | GEN_2D | `{targets: [edge GKEY keys], size, prop, mset_name, inner_domain: 1, high_order: 0, mid_proj: 1}` |
| 24 | CREATE_1D | `{nodes: [a, b], prop, mset_name}` |
| 25 | MODIFY_PROPERTY | `{elems, prop, dim}` |
| 26 | CHANGE_ORDER | `{elems, order}` (1D) |
| 31 | INTERFACE | `{ELEMENTS, PROPERTY, MESH_SET, KEEP_NODES, CREATE_OTHER_ELEM, OTHER_ELEM_TYPE, SPLIT_MSET, SPLIT_MSET_BY_OWNER}` (see section 15) |
| 41 | UNIT | `null` -> `{FORCE, DIST, HEAT, TIME}` |
| 51 | REGEN | `{}` (raw) |
| 52 | VIEWPOINT | `{idx: 5}` (raw) zoom fit |

No other numbers exist (18-20, 27-30, 32, 42, 53 answer `Unknown request`). GEN_2D on a
solid returns `mesh_failed`; there is no 3D mesher on the channel.

The solid-from-outline recipe: LINES -> diff `GEOM` HITEMs to find the new line bodies ->
FACE_BY_EDGES -> find the face row by NAME -> in `GKEY` find the row with `BODY == face.HITEM`
and `ITEM_TYPE == 3` -> EXTRUDE that key -> GEOM_DELETE the outline and face.

## 4. Record formats

Keys are integers as strings. Pick `max(existing) + 1` for new rows. References are written
as keys (numbers) and read back as names.

**Material, Mohr-Coulomb** (`MODELTYPE` 3; 0 = elastic, 21 = hardening soil):
```json
{"NAME": "Soil (MC)", "TYPE": 0, "MODELTYPE": 3, "STRUCTURE": false, "COLOR": 8894686,
 "DATA": {"ISO": {
   "GENERAL": {"PARAMETER": {"ELASTIC_MODULUS": 30000.0, "POISSON_RATIO": 0.3, "UNIT_WEIGHT_Y": 18.0}},
   "POROUS": {"UNIT_WEIGHT": 20.0},
   "NONLINEAR": {"MOHR": {"COHESION": 10.0, "FRICTIONAL_ANGLE": 30.0, "bDILATANCY_ANGLE": true,
                          "DILATANCY_ANGLE": 0.0, "N_YIELD_SURFACE": 1}}}}}
```
Note: `N_YIELD_SURFACE` `0` = pressure cut-off (GUI default), `1` = Rankine (see section 15).

Every material row read back carries all `NONLINEAR` blocks with defaults (TRESCA ... HSSM ...),
whatever its `MODELTYPE`; only the block matching `MODELTYPE` is used. Read on 29 Nov 2026:
- `MODELTYPE` 21 = Hardening Soil small strain, block `HSSM`:
  `{E50REF, EOEDREF, EURREF, REF_PRESSURE, POWER_STRESS, KNC, CHESION (sic), DILATANCY_ANGLE,
  FRICTION_ANGLE, bTENSILE, dTENSILE, FAILURE_RATIO, OCR, bSSPARAM, G0REF, TSS, POP, bCAPPARAM,
  CAPPARAMALPHA, CAPPARAMBETA}`. `bSSPARAM` switches the small-strain part (G0REF, TSS = gamma0.7);
  with it false the model is plain Hardening Soil. Writing confirmed 29 Nov 2026: seven HSSM
  materials posted with only the fields above (plus GENERAL and POROUS) read back exactly;
  KNC = 1.0 was accepted on write (whether the solver accepts it is unconfirmed).
- `MODELTYPE` 11 = Modified Mohr-Coulomb, block `MODMOHR` (E50REF, EOEDREF, EURREF, KNC, CAP...).
- `MODELTYPE` 20 is Hardin-Drnevich (block `HARDIN`), not Hardening Soil. Full enum is in
  `wg_api_framework.dll` (`ISO_MODELTYPE_*`: 0 ELST, 3 MOHR, 8 MCAM, 11 MDMH, 12 USER, 21 HSSM,
  34 USER_SOIL ...). No Tensar TSS model in this build.
- K0 sits in `GENERAL.PARAMETER.INIT_STRESS` (`KO_METHOD` 0 auto / 1 manual, `KO_INIT_STRESS`);
  drainage in `POROUS.DRAINED` (0 drained, 1-3 undrained types).

Structural elastic material: same without `NONLINEAR`, `MODELTYPE` 0, `STRUCTURE` true.
The read-back row carries `INIT_STRESS` with `KO_METHOD` 1 (manual) and `KO_INIT_STRESS` 1.0:
new materials default to K0 = 1. Set it deliberately if the initial stress state matters.

**Property, 3D solid** (`PROPERTY_TYPE` 300):
`{"PROPERTY_TYPE": 300, "NAME": ..., "COLOR": ..., "DATA": {"PROPERTY_3D": {"SOLID": {"MATL": <matl key>}}}}`

**Property, shell/plate** (`PROPERTY_TYPE` 200) - the material field is `MATL` (`BEND_MATL` is
silently ignored):
`{"PROPERTY_TYPE": 200, "NAME": ..., "DATA": {"PROPERTY_2D": {"PLATE": {"MATL": <key>, "THICKNESS": {"UNIFORM": true, "THICKNESS": [t, t, t, t]}}}}}`

**Property, plane strain** (`PROPERTY_TYPE` 202):
`{"DATA": {"PROPERTY_2D": {"PLSTRN": {"MATL": k, "THICKNESS": 1.0, "bTHICKNESS": true, "MATL_CSYS": {"CSYS_TYPE": 0, "CSYS_NAME": "Element CSys", "ANGLE": 0}}}}}`

**Property, beam** (`PROPERTY_TYPE` 104; payload from `sandbox_engine.js`, written and read back 8 Dec 2026):
`{"PROPERTY_TYPE": 104, "NAME", "COLOR", "UNDEFINED": false, "DATA": {"PROPERTY_1D": {"PROP_BEAM": {"MATERIAL": <matl key>, "bSECTION": true, "PROPSECT": {"SECTION_TYPE": 0, "OFFSET": 5, "SIZE": [H, B, 0 x 14], "NAME": "Rect", "USE_SDB": false, "SDB_NAME": "", "SDB_SUBSHAPE": "", "SDB_SECTION": "", "HC": 0, "BC": 0, "MATL_ELAST": 0, "MATL_DENSITY": 0, "MATL_POISSON_S": 0, "MATL_POISSON_C": 0, "MATL_STIFF_FACTOR": 1}}}}}`
GTS NX computes the section itself: the read-back row has `AREA` = H B, `IY` = B H^3 / 12 (the in-plane bending
inertia of a 2D model, so H = wall thickness and B = 1 for a wall per metre run), `IZ`, `IX`, `AY`, `AZ`. A member
smeared per metre (area A, inertia I) is the rectangle H = sqrt(12 I / A), B = A / H. Truss 111 and embedded truss
107 payloads are in the same file (`strutTrussPropPayload`, `rockboltPropPayload`); not tried.

**1D elements:** `nx.op(nx.CREATE_1D, {"nodes": [a, b], "prop": <prop key>, "mset_name": "<name>"})` answers
`{"elem": <new key>}`, creates the mesh set on first use and appends to it afterwards (Output pane: "1 nodes and 1
elements has been appended mesh set[...]"). The element reads back as `TYPE` 2 with the nodes in the order given.
71 beams took a few seconds. Beam orientation is not readable on the channel.

**Material initial stress and drainage** (written and read back 8 Dec 2026): `GENERAL.PARAMETER.INIT_STRESS`
`{"KO_METHOD": 1, "KO_INIT_STRESS": k0}` and `POROUS` `{"UNIT_WEIGHT": sat, "DRAINED": 0}` are accepted on add.
The read-back `SHEAR_MODULUS` / `OEDOMETER_MODULUS` stay at template values whatever E is (not shown to matter).
A structural material posted without `POROUS` gets `POROUS.UNIT_WEIGHT` 21000 - set it.
Default on add for Mohr-Coulomb (and MOHRB, MODMOHR, SOFTSOIL, HSSM): `bTENSILE_STRENGTH` True with strength 0,
i.e. a tension cut-off at zero in the solver deck (`MATEP2H` line 3 `2, 0.`). The file-route writer leaves it off.
Set `DATA.ISO.NONLINEAR.MOHR.bTENSILE_STRENGTH` on purpose (solved 8 Dec 2026: a few % on a propped wall).

**Plane-strain quads written directly:** `ELEM` rows `TYPE` 6 with a 202 property, nodes counter-clockwise in XY,
plus one `MSET` row per property (no `GEOM_KEY` needed) displayed correctly in a 2D model (1,421 quads, 8 Dec 2026).

Property type numbers: 1D 100-117 (104 beam, 107 embedded truss, 111 truss), 2D 200 plate,
201 membrane, 202 plane strain, 203 axisymmetric, 3D 300 solid.

**Node:** `{"POS": [x, y, z]}`.

**Element:** `{"TYPE": <code>, "NODE_KEY_ARRAY": [...], "PROPERTY": <prop key>}`. The property
field is `PROPERTY` (`PROP` is ignored). An element is not in any mesh set until an `MSET`
row lists it.

**Mesh set:** `{"NAME", "COLOR", "PARENT_MSET_KEY": 0, "NODE_KEY_ARRAY": [...], "ELEM_KEY_ARRAY": [...], "GEOM_KEY": <GEOM row key>}`.
`GEOM_KEY` links the set to a solid the way GTS NX's own mesher does. Nodes shared between
two meshes are listed in both sets (GTS NX does this itself). Deleting an `MSET` row does not
delete its elements or nodes. Bulk delete: `DELETE /db/ELEM` with `{"Assign": {"<key>": {}, ...}}`.

## 5. Type codes

Element `TYPE`, read from meshes GTS NX generated itself:

| Code | Element | Node order |
|---|---|---|
| 6 | 4-node quad (shell/plane) | counter-clockwise seen from the normal side |
| 8 | 4-node tetrahedron | |
| 10 | 5-node pyramid | |
| 12 | 6-node wedge | |
| 14 | 8-node hexahedron | bottom face counter-clockwise seen from above, then the four above |

Confirmed 1 Dec 2026 from the shipped benchmark files (`<install>\Manual\Benchmarks&Verifications\MODEL`,
element type against node count): 4 = 3-node triangle, 5 = 6-node triangle, 7 = 8-node quad,
13 = 15-node wedge, 15 = 20-node hexahedron. Type 4 is used there with plate property 200
(`Linearstatic15.gts`, `Dynamics02`). 54 = rigid link (one property row of type 411 per link).
A file written with type-4 plates on property 200 opened and re-saved in GTS NX 2026 unchanged.

`PROJ`: `MODEL_TYPE` 0 = 3D, 1 = 2D, 2 = axisymmetric; `GRAVITY_DIR` 0 = Y, 1 = Z.
`GTMCAS.ANALYSIS_TYPE`: 300 = construction stage (others: 101 linear static, 106 nonlinear
static, 163 steady seepage, 177 consolidation).

## 6. Analysis setup records

**Boundary set:** `BSET` `{"NAME", "DESC": ""}`.

**Constraint:** `GCONS`
`{"NAME", "METHOD": 3, "TYPE": 3, "CONDITION": 0, "TARGET_GKEY": [], "REF_TYPE": 0, "REF_GKEY": 0, "DOF_CONS": {"aDOF": [Tx, Ty, Tz, Rx, Ry, Rz, 0, 0]}, "SUB": 1, "BSET": "<name>", "CORD": "", "NODE": [node keys]}`
Typical 3D soil box: bottom `[1,1,1,...]`, X faces `[1,0,0,...]`, Y faces `[0,1,0,...]`.

**Load set:** `LSET` `{"NAME", "DESC"}`. **Gravity:** `GRVT`
`{"NAME", "METHOD": 0, "TYPE": 2, "REF_GKEY": 0, "GX": 0, "GY": 0, "GZ": -1.0, "LSET": "<name>", "CORD": "", "GENERAL_FUNC": "", "DEFORMATION": false}`.
New models already contain load set "Default Self-Weight" with a "Gravity" row; check its
direction against `GRAVITY_DIR` and the geometry.

**Stage:** `STAG` - start from the template in `scripts/footing_2_analysis.py` (`STAG_TMPL`)
and set `NAME`, `ACTIVE_MESH`/`DEACTIVE_MESH` (mesh set names), `ACTIVE_BSET`, `ACTIVE_LSET`,
`CLEAR_DISP`. **Stage set:** `SSET` `{"NAME", "TYPE": 0, "STAG": [stage names in order]}`.

Stage water level: `WL_DATA` `{"INIT_COND": 1, "DEFINE_WL_GLOBAL": true, "WL_LEVEL": <z>, ...}`
is accepted and read back (effect on pore pressure in the solver unconfirmed - check the
`.log`/results after a run). A posted `STAG` row reads back with `ACTR` / `OCTR` set to its own stage number (per-stage control rows GTS NX
makes itself). One analysis case per stage set needs its own `GTACTR` row,
because `INIT_STAG` names that set's first stage; stage names must differ between sets.
A `GTACTR` row posted with only `GENERAL_TAB` comes back with all eight tabs filled with
defaults; the default `NONLINEAR_TAB.NUM_INC` is 1, so set it (10 was used) for nonlinear soil.

Deleting: bulk `DELETE /db/<COLL>` with `{"Assign": {key: {}}}` worked for GTMCAS, SSET, STAG,
GTACTR, GCONS, BSET, LSET, MSET, ELEM, NODE, PROP and MATL (`scripts/clear_model.py`).

Size and timing (29 Nov 2026): 33,264 nodes and 30,080 hexahedra were written in chunks of
1,000 rows without trouble. Reading NODE or ELEM at that size makes the page miss polls for a
few seconds, and the next call can fail with HTTP 503 `bridge page is not connected`; wait
5 s and retry before assuming the link is gone.

Solids that are prisms along X: draw the outline with LINES in the Y-Z plane (X = 0, any
polygon, not only rectangles), FACE_BY_EDGES, then EXTRUDE with DIRECTION `{X: 1}`.
`db_set` on a `GEOM` row with a new `COLOR` is accepted (display effect unconfirmed).

**Analysis control:** `GTACTR/1` `{"GENERAL_TAB": {..., "bINIT_STAG": true, "INIT_STAG": "<first stage>", "APPLY_KO_CONDITION": true, "CLEAR_STRAIN": true}}`.
**Output control:** `GTOCTR/1` `{"OUTPUT_TYPE": {flags}}`. Both tables start empty in a new model.

**Analysis case:** `GTMCAS`
`{"NAME", "DESC": "", "ANALYSIS_TYPE": 300, "MESH_SET": [], "ANALYSIS_CONTROL": <GTACTR key>, "OUTPUT_CONTROL": <GTOCTR key>, "STAGE_SET": "<name>", "BOUNDARY_CONDITION": [], "STATIC_LOAD": [], "COMBINED_LOADSET": [], "DYNAMIC_LOAD": [], "FREQUENCY_LOAD": [], "THERMAL_LOAD": [], "SRM_BOUNDARY_CONDITION": [], "INSITU_BOUNDARY_CONDITION": [], "EACH_LOAD": false, "SORT_TYPE": 0, "FATIGUE": false}`

If a named set a stage refers to is deleted in the GUI, the reference is dropped silently:
re-read `STAG` after the user has edited loads.

## 7. Result files

Written beside the saved `.gts` as `<model>_<case>.*` when the user runs the analysis.

- `.log`: per stage and increment - convergence, `MAXIMUM TRANSLATION` (with node), maximum
  stress per element family. Solver units are N and m.
- `.out`: Newton statistics and the completion message.
- `.mec`: solver input deck (Nastran-like). Useful lines: `PLOAD4 , <set>, <elem>, p1..p4`
  (pressure in N/m2), `GRAV`, `SPC1`, `PSHELL`, `PSOLID`, material comment blocks, and the
  `SUBCASE` blocks naming each stage.
- `.nfxp`: binary results. Per load increment, a run of blocks, each = 72-byte header +
  80-byte label field (ASCII, space padded, one trailing zero byte) + little-endian float32
  values, one per node or element. The first block of every increment is
  `TOTAL TRANSLATION`. Identify a block by label and value count (node count vs solid element
  count vs shell element count), because the same label repeats for stress and strain sets.

Labels seen. Nodal: `T1/T2/T3 TRANSLATION`, `R1/R2/R3 ROTATION`, `T1/T2/T3 APPLIED_FORCE`,
`T1/T2/T3 SPC_FORCE` (reactions). Solids, first set (stress): `TOTAL NORMAL-XX/YY/ZZ`,
`EFFECTIVE NORMAL-..`, `SHEAR-XY/YZ/ZX`, `PORE STRESS`, `PRINCIPAL-A/B/C`, `VON MISES`,
`MAX SHEAR`, `MEAN EFFFECTIVE`, `MEAN TOTAL`, `SAFETY FACTOR`; second set (strain):
`NORMAL-XX..`, `VOLUMETRIC`, `DEVIATORIC`; then `PLASTIC STATUS`, `EFFECTIVE PLASTIC`.
`ND1-`..`ND8-` prefixed blocks are corner-node values. Shells: `MEMBRANE FORCE-XX/YY/XY`,
`BENDING MOMENT-XX/YY/XY`, `TRANSVERSE SHEAR FORCE-XZ/YZ`, and stresses with
`BOTTOM/MIDDLE/TOP` suffixes. Compression is negative.

A stage with "clear displacement" shows zero displacement at its last increment while
stresses remain.

Read on 30 Nov 2026 from a stress-only construction-stage run (monopile model, deck from
`compile_gts_to_mec`, solver run headless):
- Block order inside one stored step: nodal blocks; plate blocks (forces, then stresses, each followed by
  `ND1-`..`ND4-` corner copies); solid stress set for wedges then for hexahedra, each `TOTAL NORMAL-XX/YY/ZZ`,
  `EFFECTIVE NORMAL-..`, `SHEAR-XY/YZ/ZX`, `PORE STRESS`.. followed by `NDi- TOTAL NORMAL-XX` .. corner
  blocks; then the strain set with bare `NORMAL-XX`, `SHEAR-XY` and `NDi- NORMAL-XX`. So a bare
  `NORMAL-XX` is a strain here, while a thermal-stress file labels its stresses bare. Pick `TOTAL `/`EFFECTIVE `
  first and fall back to the first bare block.
- `NDi-` blocks are corner values in element node order (hexa 1-4 lower face, 5-8 upper; wedge 1-3, 4-6).
  Nodal forces integrated from them (trilinear shape functions, 2x2x2 Gauss; wedge 3x2) balanced the applied
  load on a pile + plug free body to about 2 % in force and 0.3 % in moment, which confirms order and sign.
- 15 Dec 2026 (3D multi-material solid model, production 2026 v1.2): the solid sets are also split by material kind. A
  linear elastic `_Structure` 1 solid material and Mohr-Coulomb soils in one stage case gave four sets per step:
  elastic wedges, elastic hexahedra (bare `NORMAL-XX`.., and there the first bare block IS the stress: 708 kPa
  in a wall, not a strain), soil wedges, soil hexahedra (`TOTAL NORMAL-XX`..), each in element ID order. Pick
  blocks by the count of that shape and kind. Whether the split follows `_Structure` or the material model
  was not isolated. See `references/file-route.md`.
- Every stage was stored twice (two identical `TOTAL TRANSLATION` groups): drop a step whose `T1 TRANSLATION`
  equals the previous one. Whether a GUI run does the same is unconfirmed.
- Nodal blocks of the K0 stage held 2,714 values against 2,723 nodes: only nodes of active elements, in ID order.
  The gap after `T1 TRANSLATION` equals the node count exactly, so it identifies the stage's active-node count.
- `-2 x sum(T1 SPC_FORCE)` reproduced the applied lateral load of a half model exactly (600, 1500, 3000 kN ..).
  No `APPLIED_FORCE` blocks in this deck's output (the GUI-written energy pile deck had them).

## 8. Where the knowledge came from

- `<install>\SmartTools\sandbox_engine.js` - GTS NX's own 2D tool; search it for
  `postAssign('<COLLECTION>` to see real payloads (interfaces, 1D members, anchors,
  prestress, stage plans).
- `<install>\wg_api_framework.dll` - contains field descriptions as plain text, e.g.
  `grep -a -o -E "[ -~]{0,300}GRAVITY DIR[ -~]{0,200}"`. Enum meanings are often spelled out.
- `<install>\Language\English\*.ini` (UTF-16) - menu and message strings.
- The main program modules are packed, so string searches on them find nothing.

## 9. Thermal records in the binary .gts file (file route)

Read on 29 Nov 2026 from GTS NX's own heat-transfer models (v360 and v370) and the solver deck
of one of them (`PARAM, UNITS, M-N-J-SEC`). Blocks are `dtype / cname`; S = size block, D = data.

- Storage units: conductivity W/(m.K), specific heat J/(kg.K) (the deck's `MAT4` pairs it with
  density = unit weight / g), convection coefficient W/(m2.K), time in seconds, temperature as
  typed (degC). Display units do not change the stored values.
- Enumerations (from `wg_api_framework.dll`): `_SSET._TYPE` 0 stress, 1 seepage, 2 stress-seepage-
  slope, 3 consolidation, 4 fully coupled, 5 stress-dynamic, 6 thermal stress, 7 heat transfer,
  8 fully coupled stress-seepage-heat, 9 seepage-thermal. `_STAG._TYPE` 0 stress, 1 steady
  seepage, 2 transient seepage, 3 consolidation, 4 fully coupled, 5 nonlinear time history,
  6 steady heat, 7 transient heat, 8 fully coupled stress-seepage-heat, 9/10 stress + seepage.
  Material model types: 4 Drucker-Prager, 8 Modified Cam-Clay (full list in section 4).
- Block order in a real file: `... _BSET _LSET _TSET (_GHFLX) _CONV _PRET _GTCTPP _GCONS ...`;
  `_TIMC` (time functions) comes right after `_PROJ`.
- `_MATL`: `_Data_Iso_Thermal_dConductivity`, `_Data_Iso_Thermal_dSpecificHeat`,
  `_Data_Iso_General_PARAMETER_ThermalCoeff` (linear expansion), `_Data_Iso_Porous_K0/K1/K2`
  (m/s), `_Data_Iso_Porous_InitVoid`, `_Data_Iso_General_PARAMETER_InitStress_KoMethod`
  (1 = manual). Cam-Clay: `_Data_Iso_NonLinear_ModCamClay_SlopeConsolLine` (lambda),
  `_SlopeConsolOver` (kappa), `_SlopeCriticalLine` (M), `_UserPc` + `_Pc`, `_OverConsolRatio`.
  Drucker-Prager: `_Data_Iso_NonLinear_Drucker_Cohesion`, `_FrictionalAngle`, `_bDilatancyAngle`.
- `_PROJ._INITTEMP` (double): project initial temperature.
- `_TSET`: `_KEY`, `_NAME` (128), `_DESC` (256).
- `_PRET`: `_KEY _NAME _TYPE(0) _GFUNC _TFUNC(_TIMC key or 0) _VALUE(d) _TSET _TIMETYPE`,
  S/D `_TARGET` (empty), S/D `_TARGETNODE` (node ids).
- `_CONV`: `_KEY _NAME _GFUNC _TFUNC _AFUNC _TEMP(d, ambient) _TIMETYPE_AMBT _GFUNC_CONV
  _TFUNC_CONV _COEFFICIENT(d) _TIMETYPE_CONV _VALUE_TYPE _TSET _TYPE _SUB`, S/D `_TARGET`,
  S `_ELEMSIDE`, D `_ELEMSIDE_ELEMITR`, D `_ELEMSIDE_INDEX`. `_TYPE` 2 with `_SUB` 1 = 3D element
  faces; `_TYPE` 1 with `_SUB` 0 = 2D element edges. `_ELEMITR` holds 6 bytes per side and
  `_INDEX` 12: all element ids (uint32) first, zero padding after; same for the indices.
- Face index: tetra 0 = (1,2,3), 1 = (1,2,4), 2 = (2,3,4), 3 = (3,1,4); hexa 2 = (1,2,6,5),
  3 = (2,3,7,6), 4 = (3,4,8,7), 5 = (4,1,5,8) (confirmed), 0 = (1,2,3,4) and 1 = (5,6,7,8) (inferred);
  wedge 2 = (1,2,5,4), 3 = (2,3,6,5), 4 = (3,1,4,6) (confirmed), 0 and 1 the triangles (inferred).
- `_TIMC`: `_KEY _NAME _DESC _IBLTYPE`, S/D `_VALUE` = (time [s], value) double pairs.
- `_STAG` for heat stages: `_TYPE`, `_TIMESTEP_DUR` (s), `_TIMESTEP_VTYP` 1 for transient,
  S/D `_TIMESTEP_STEP` = 28-byte records `<dddI` (0.0, time from stage start, 1/n, save flag 1),
  S/D `_ATSET` / `_DTSET` (thermal set keys). The usual pattern: a steady stage activates an
  "initial temperature" set (prescribed T on every node), the first transient stage deactivates it.
  `_SGTACTR` rows of heat stages are the same defaults as stress stages.
- Time-dependent thermal boundaries (7 Dec 2026, written by the file route and solved in GTS NX 2026 v1.2):
  `_TIMC._DESC` is 128 bytes per row (not 256); S `_VALUE` counts (time, value) pairs. A function is used as a
  multiplier: `_CONV._TEMP` 1.0 with `_TFUNC` = function key gives ambient = function value. `_TIMETYPE` /
  `_TIMETYPE_AMBT`: 0 = GLOBAL, 1 = LOCAL; with 1 the function's time axis starts at the stage that activates the
  set (confirmed from results). Deck: `TABLED1` + `TSPCD, sid, node, 7, value` / continuation `<function id>, LOCAL`
  (constant: `1.0, GLOBAL`); convection = `CONVM` + one `SPOINT` (ambient point) + `TCONVEC` per face, faces as
  `CHBDYP ... LINE` (2D) or `CHBDYG ... AREA4` (3D). `TSTPNL2` step times count from the start of each stage.
  `_PRET._TFUNC` with a function was not tried.
- 2D convection sides (`_TYPE` 1, `_SUB` 0): `_ELEMSIDE_INDEX` k = edge between element nodes k and k+1
  (0-based; read from the ground-freezing tutorial for triangles and quads, and used on quads here).
- Hexa face index 0 = nodes 1-4 and 1 = nodes 5-8 are now confirmed (convection on top and bottom faces of a
  cylinder mesh came out in the deck as `CHBDYG` faces on z = 0 and z = H).
- `_STAG._TIMESTEP_STEP` fourth field is the per-step save flag (deck `time, YES`); only 1 was written.
- `_INFO` type codes: 1082 prescribed temperature, 1084 convection.
- Element type codes with odd numbers (5, 7, 9, 11, 13, 15) are the second-order versions of
  4, 6, 8, 10, 12, 14 (seen in the benchmark files).

## 10. Dynamic and damaged-plasticity records in the binary .gts file (file route)

Read on 30 Nov 2026 from the benchmark files in `<install>\Manual\Benchmarks&Verification\MODEL\
Chapter4_Dynamics` and `Chapter7_HysteresisModel` (old file versions) and confirmed by a save round trip in
GTS NX 2026 v1.2 (see SKILL.md). S = size block, D = data.

- `_CCDM` (Concrete Damaged Plasticity functions; no example file, layout from `NXGT_db.dll` strings, round
  trip identical): `_KEY`, `_NAME` (128), `_FTYPE`, S/D `_VALUE` = (x, y) double pairs. `_FTYPE` assumed
  0 compression hardening, 1 compression damage, 2 tension softening, 3 tension damage (unconfirmed).
  Material fields: `_Data_Iso_NonLinear_Ccdm_DilationAngle`, `_Eccentricity`, `_FbFcRatio`, `_Kc`,
  `_ViscoParam`, `_TensionRecovery`, `_CompRecovery` (doubles), `_CompHCFunc`, `_CompDCFunc`, `_TensSCFunc`,
  `_TensDCFunc`, `_FuncType`, `_CsckCompFunc`, `_CsckTensFunc` (ints, function keys). Template defaults:
  dilation 30, eccentricity 0.1, fb/fc 1.16, Kc 0.67, tension recovery 0, compression recovery 1.
  Other model types: 26 concrete smeared crack (`_CSCK` functions), 28 masonry (`TMsry` fields).
- `_TIME` (time history load function): `_KEY _NAME(128) _FUNCTYPE _TIMEFORCINGTYPE _SCALETYPE _SACLEFACTOR(d)
  _MAXIMUMVAL(d) _GRAVITY(d, 9.80665) _DESC(128) _FUNCA _FUNCC _FUNCf _FUNCD _FUNCP (d) _IBLTYPE`, S/D `_VALUE`
  = (time, value) double pairs. `_TIMEFORCINGTYPE` 0 in every ground-acceleration example (El Centro in g),
  6 for force / displacement multipliers, 4 seen once. `_IBLTYPE` is added by GTS NX 2026 on save.
- `_DSET` (dynamic load set): `_KEY`, `_NAME` (128), `_DESC` (256).
- `_GACC` (ground acceleration): `_KEY _NAME`, then per axis `_CHKX _XFunc _XScaleFactor(d) _XArrivalTime(d)`
  (same for Y, Z; function = `_TIME` key), `_CHKDirectAcc` (2026), `_DSET`.
- `_TVSL` (time varying static load): `_KEY _NAME _DSET`, S/D `_TVSLDATA` 32 bytes per item
  (load set, 0, function, 0 as ints, then scale and arrival time as doubles). Written 14 Dec 2026 (cooling tower
  writer copy, `TVSLS`); needs an `_INFO` row of type 1067; deck `TLOAD1, dset, load id, , , table, GLOBAL, arrival`.
  `_GACC` `_XArrivalTime` etc. appear as the third field of the `TSPCA` continuation line.
  `_CCDM._FTYPE` order confirmed from the deck the same day (`MATGN2 ... CDP`, see SKILL.md).
- `_GTMCAS` without stages: `_TYPE` 103 / 106 / 308 / 307 / 305 ..., `_STAGSET` 0, S/D `_MESHSET` (mesh set keys
  per case), and per set family S count + `_ITERATOR` / `_TYPE` / `_FACTOR`: `_VBCSET` type 22 (boundary sets),
  `_VSTSET` 23 (static load sets), `_VDLSET` 24 (dynamic load sets). Padded blocks: `_TYPE` and `_FACTOR` are
  20 bytes per item (2026 v1.2; 28 in some older files), `_ITERATOR` 10 bytes per item rounded down to a
  multiple of 4; ids (ints), type codes (ints) or factors (doubles) first, zeros after.
- `_GTACTR` per case. Eigenvalue: `_ACTRGENERALTAB_NEW_ACTRNUMMODEB` 1, `_ACTRGENERALTAB_NEW_ACTRNUMMODED`
  (number of modes), `..._ACTRSTRUMSEQ`. Time history: `_ACTRTIMESTEPTAB_ACTRTOTALDUR` (d),
  `_ACTRTIMESTEPTAB_ACTRTOTALSTEPS`, S `_ACTRTIMESTEPTAB_ACTRTATIMESTEP` with D `..._NAME` (128), `_DURATION`
  (d), `_INCREMENT` (d, the time step), `_INTERMEDIATE` (output every N steps), each block 148 bytes per row.
  Rayleigh damping: `_ACTRDYNAMICTAB_tSplc_nDampingType` 1 (mass and stiffness proportional; 0 = modal),
  `tSplc_PropDamping_bMassProp` / `bStiffProp` 1, `nCoefDefine` 1 (from modal damping; 0 = direct), `nFreqPeriod`
  1 (periods; 0 frequencies), `dPeriodOne/Two`, `dFreqOne/Two`, `dDampingOne/Two`, `dRm` (alpha), `dRk` (beta).
  Checked against the train tutorial: alpha = 2 z w1 w2 / (w1 + w2), beta = 2 z / (w1 + w2).
  Newmark defaults in the template: gamma 0.5, beta 0.25, HHT alpha on at -0.05.
- `_GTOCTR`: the `_OCTRLTAB_VITR*` S/D lists hold the mesh set keys each result type is written for.
- `_INFO` type codes seen: 9 geometry, 5 mesh set, 2 coordinate system, 8 property, 1000 constraint,
  1002 prescribed displacement, 1004 gravity, 1012 analysis case, 1067 time varying static load.
  `_TIME`, `_DSET`, `_GACC` and `_CCDM` have no `_INFO` row.
- `ANALYSIS_TYPE_*` (from `wg_api_framework.dll`): 101 linear static, 103 eigenvalue, 106 nonlinear static,
  192 SRM, 207 response spectrum, 300 construction stage, 301 2D equivalent linear, 305 modal linear time
  history, 307 direct linear time history, 308 direct nonlinear time history.

## 11. Standalone SRM case (file route, 7 Dec 2026)

- `_GTMCAS._TYPE` 192, `_STAGSET` 0, `_MESHSET` list, `_VBCSET` (type 22) and `_VSTSET` (type 23) padded lists;
  no `_STAG` / `_SSET` / `_SGTACTR` / `_SGTOCTR` records. Opened, re-saved on run and solved by GTS NX 2026 v1.2 (deck `SOL 192`).
- `_GTACTR._ACTRSRM_*`: `INITSAFE`, `INCSATE`, `RESOLSATE` (doubles), `MAXTRIAL`, `MAXITER`, `BDISP/DDISP`,
  `BLOAD/DLOAD`, `BWORK/DWORK` (convergence switches and tolerances), `USEARC`, `LINESEARCH`, `METHOD`.
  They reach the deck as `SRMPARM` and `NLPARM` (max iterations = line 1 field 6, load tolerance line 2 field 3).
- GUI trees (`SysTreeView32`, id 373) return empty item text; `TVM_GETITEMW` hands back its own string pointer.

## 12. Records added on 8 Dec 2026 (user-supplied soil material, typed-in beam section, 3D beam orientation)

**Material, user-supplied soil model** (`MODELTYPE` 34; an add without the block answers `Wrong Key`):
```json
{"NAME": "Ballast_TriAx_TSS", "TYPE": 0, "MODELTYPE": 34, "STRUCTURE": false, "COLOR": 5949560,
 "DATA": {"ISO": {"GENERAL": {"PARAMETER": {"ELASTIC_MODULUS": 100000.0, "POISSON_RATIO": 0.2, "SHEAR_MODULUS": 41666.67,
                                           "UNIT_WEIGHT_Y": 20.0, "INIT_STRESS": {"KO_METHOD": 1, "KO_INIT_STRESS": 0.5}}},
                  "POROUS": {"UNIT_WEIGHT": 20.0, "DRAINED": 0},
                  "NONLINEAR": {"USERSUPSOIL": {"FILE_PATH": "<full path of the DLL>", "MODEL_NAME": ["TENSAR_TSSM"], "CUR_MODEL": 0,
                                                "EACH_MODEL_PARAM_NUM": [16],
                                                "PARAMETER": [{"NAME": "E", "DATA": 100000.0, "UNIT": 17, "UNIT_STRING": "kN/m^2"},
                                                              {"NAME": "NU", "DATA": 0.2, "UNIT": 0, "UNIT_STRING": ""}]}}}}}
```
`UNIT` 17 = stress (value typed in session units, written to the deck in N/m2), 1 = length, 0 = none. Parameter names and
units as in the file-route writer (`TSSM_PARAM_NAMES`, `NGI_ADP_PARAM_NAMES`). Deck: `EXTFILE n = <dll>` per distinct DLL and
`MATSU, <mat>, <n>` + the values. The older block `USERSUP` (`MODELTYPE` 12) has `FILE_PATH`, `NUM_PARAMETER`, `NUM_INTER_STATE`,
`NUM_INT_INDICAT`, `UNSYM_STIFFNESS` (not tried).

**Hardening Soil through the API**: `MODELTYPE` 21 with `HSSM` and `bSSPARAM` false, `bTENSILE` false, `POP` 0 gave a
`MATGN, id, HSOIL` card identical to the file-route one (solved). `MOHR.bTENSILE_STRENGTH` false gives `MATEP2H` line 3 `0, ,`.

**`GENERAL.PARAMETER.SHEAR_MODULUS`** must be posted (E / (2 (1 + nu))): the template value 19230769.2 stays otherwise and is
written to `MAT1` field 4 when `POISSON_RATIO` is 0.

**Property, beam with typed-in section values**:
`{"PROPERTY_TYPE": 104, "NAME", "COLOR", "UNDEFINED": false, "DATA": {"PROPERTY_1D": {"PROP_BEAM": {"MATERIAL": k, "bSECTION": false, "AREA": A, "IX": J, "IY": Iy, "IZ": Iz, "AY": 0.0, "AZ": 0.0, "AREA_J": A, "IX_J": J, "IY_J": Iy, "IZ_J": Iz, "AY_J": 0.0, "AZ_J": 0.0}}}}`
reads back with those values. Deck: `PBAR, id, mat, A, Iz, Iy, J`.
`CREATE_1D` orientation in a 3D model: horizontal beam `CBAR ... 0., 0., 1.` (local y = global Z, so bending in the vertical
plane uses Iz and `BENDING MOMENT-Z` / `SHEAR FORCE-Y` hold the vertical-plane results), vertical beam `1., 0., 0.`.

**Property, 3D solid** reads back with `"MATL_CSYS": "Element CSys"` and goes to the deck as `PSOLID, id, mat, -1` (file route: 1).

**Analysis control** `GTACTR` tabs: `GENERAL_TAB`, `NONLINEAR_TAB`, `SEEPAGE_TAB`, `DYNAMIC_TAB`, `TIMESTEP_TAB`, `SRM_TAB`, `AGE_TAB`,
`TIME_DEPENDENT_TAB`. `NONLINEAR_TAB`: `NUM_INC`, `INTER_OUT_REQ`, `bDISP/dDISP`, `bLOAD/dLOAD`, `bWORK/dWORK`,
`ADV_NONLINEAR` (`MAX_ITER_PER_INC` 50, `MAX_BISECT` 5, `MAX_LINE_SEARCH` 4 ...). `GENERAL_TAB` also has `AUTO_WATER_PRESSURE`,
`CUT_OFF`, `bUNDRAINED`, `bSATURATION_EFF`, `bMAX_NPORE_PRE` and its own `WL_DATA`.
`WL_DATA.INIT_COND`: 0 = steady-state analysis (time 0), 1 = define initial water level.

Still blocked on this channel (8 Dec 2026): `GFORC`, `GPRES`, `GMMNT`, `BODYFORCE`, `GDISP`, `SPRS`, `ESET`, `FUNC`, `CORD`, `ECRD`.
`wg_api_framework.dll` describes arguments for `DOC.SAVEAS`, `DOC.RUNCMD`, `DOC.UNDO` and others; none is reachable through the
page channel (only operations 11-52 answer).

Result file of this 3D run (GUI solve, `PW, NO`): one stored step per stage; nodal blocks = nodes of active elements in ID
order; beam blocks hold the active beams in element-ID order (55 in the sleeper stage, 58 with the load stubs).

## 13. Beam with a section, truss, load sets (API) and the nodal force table (file) - 8 Dec 2026

**Beam property with a section** (GTS NX computes `AREA`, `IX`, `IY`, `IZ`, `AY`, `AZ` and the stress points):
```json
{"PROPERTY_TYPE": 104, "NAME": "Rail_CEN56", "COLOR": 13124808, "UNDEFINED": false,
 "DATA": {"PROPERTY_1D": {"PROP_BEAM": {"MATERIAL": 7, "bSECTION": true, "PROPSECT": {
   "SECTION_TYPE": 5, "NAME": "H-Section", "OFFSET": 5,
   "SIZE": [0.1588, 0.0701, 0.0166, 0.05, 0.1185, 0.0182, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
   "USE_SDB": false, "SDB_NAME": "", "SDB_SUBSHAPE": "", "SDB_SECTION": "", "HC": 0, "BC": 0,
   "MATL_ELAST": 0, "MATL_DENSITY": 0, "MATL_POISSON_S": 0, "MATL_POISSON_C": 0, "MATL_STIFF_FACTOR": 1}}}}}
```
H-Section `SIZE` = [H, B1 top flange width, tw, tf1, B2 bottom flange width, tf2] in session length units; entries 9 and 11
come back filled (centroid height and a shear value). `SECTION_TYPE` 0 = solid rectangle [H, B], 1 = solid round [D].

**Truss property** (`PROPERTY_TYPE` 111; the row also holds `BEHAVIOR_TENS_HOOK`, `BEHAVIOR_COMP_GAP`, `BEHAVIOR_NONL`, left at defaults):
```json
{"PROPERTY_TYPE": 111, "NAME": "Fasteners_Truss_EA_10e3kN", "COLOR": 2631720, "UNDEFINED": false,
 "DATA": {"PROPERTY_1D": {"PROP_TRUSS": {"MATERIAL": 8, "TYPE": 0, "bSECTION": true, "bHINGE_PROP": false,
   "BEHAVIOR_ELASTIC": {"AREA": 0.001, "SPACING": 1.0, "bSPACING": false, "LOCAL_AXIS": 1, "CONSTANT": 1.5915e-07},
   "PROP_SECT": {"SECTION_TYPE": 1, "NAME": "Solid Round", "OFFSET": 5, "SIZE": [0.0356825, 0, ...]}}}}}
```
`CONSTANT` is the torsional constant (pi d^4 / 32). Elements are made with `CREATE_1D` like beams (`ELEM` `TYPE` 2); the deck has
`PROD, id, mat, A, J` and `CROD`.

**Load set and stage**: `LSET/<key>` `{"NAME", "DESC"}`; `STAG` rows take `ACTIVE_LSET` / `DEACTIVE_LSET` as lists of names. The
deck writes one `LOAD, <n>, 1., 1., <set>, 1., <set> ...` per stage with every load set active in that stage.

**Nodal force table in the .gts file** (`_GFORC`, between `_GCONS` and `_GRVT`; absent in a file without forces; n rows; read
from a GUI-saved GTS NX file, written by `mcp_server/gts_patch.py`, accepted by v380 TEST 1106 - arrows drawn, `FORCE` cards
in the deck). All `DATAPOOL_COMPONENT_DATA` unless marked SIZE:

| Component | Bytes per row | Value |
|---|---|---|
| `_KEY` | 4 | 1..n |
| `_NAME` / `_NAMENEW` | 128 / 256 | UTF-16LE, zero padded |
| `_METHOD`, `_CONDITION`, `_REFTARGET`, `_GFUNC` | 4 each | 0 |
| `_TYPE`, `_REFTYPE` | 4 each | 3 (target = nodes) |
| `_FX`, `_FY`, `_FZ` | 8 each | force per node, N |
| `_LOADSET` | 4 | `LSET` key |
| `_COORDINATE` | 4 | 1 (global rectangular, `_CORD` key 1) |
| `_VECTORX/Y/Z` | 8 each | 0 |
| `_TARGET` SIZE, then DATA | 4, then empty | 0 |
| `_TARGETNODE` SIZE, then DATA | 4, then 4 per node | node count, node keys |

**Beam orientation table** `_ECRD`: `_KEY` (element), `_IELEMTYPE` 0, `_ITYPE` 2, `_ITRRNODE` 0, `_VREFVEC` 3 doubles,
`_BETAANGLE` 1 double (degrees), `_ITRCORD` 0, `_VECINTERX` 3 doubles. `CREATE_1D` in 3D: (0, 0, 1) and 90; GUI / file route: (0, 0, 1)
and 0. Changing `_BETAANGLE` in place (same payload size) is enough; the deck `CBAR` vector follows.

A `.gts` is: preamble (about 150 kB in a GTS NX-saved file, thumbnail included), then blocks = 16-byte GUID, 512-byte UTF-16 block
type, 4-byte length + `COMPONENT_NAME="..";DATATYPE="..";`, 4-byte length + payload, to the end of the file with nothing after.
Inserting whole blocks and replacing a payload by one of the same size leaves everything else byte-identical.

## 14. 2D geogrid (1D) records and nonlinear control fields (file route, 14 Dec 2026)

Read from a GUI-made 2D geogrid tutorial file and confirmed by GTS NX 2026 v1.2 opening, saving and solving files written with them.

- Geogrid in a 2D model: `_ELEM._TYPE` 2 on two nodes, `_PROP._TYPE` 109 with `_Data_t1DProp_t1DPropGeogrid_itrMatl` and
  `_Data_t1DProp_t1DPropGeogrid_dThickness` (m; deck `PROD, pid, mid, area` with area = thickness x 1 m, elements `CROD`).
  The tutorial has one `_ECRD` row per geogrid element with `_ITYPE` 1 and reference vector (0, 0, 1) (beams have 2).
- Geogrid material: `_Type` 1, `_ModelType` 3, `_Structure` 1; `_Data_tOrtho_Parameter1_2DGeogrid_Parameter_ElasticModulus1/2`,
  `..._ShearModulus1`, `_Data_tOrtho_Parameter1_2DGeogrid_TENSILE` (flag) + `_TENSILE1/_TENSILE2` (Pa),
  `_Data_tOrtho_Parameter2_2DGeogrid_UnitWeightY`. All 4/8-byte fields (writer `raw`). Deck: `MATGN2, mid, GEOGRID` with the
  two tensile strengths on its continuation, `MAT8, mid, E1, E2, , G12`, `MAT5`. Only EA = E1 x thickness matters in 2D.
  The same material type serves the 2D geogrid of a 3D model (property 209).
- Case-level nonlinear control, `_GTACTR._ACTRNONLINEARTAB_*` (each checked in the deck GTS NX wrote):
  - `ACTRNUMINC` -> `NLPARM` field 3. Stage-level `_SGTACTR ... ACTRNUMINC` is ignored while `_STAG._ISANALCTRL` is 0.
  - `ACTRNLOUTREQ` 0 = every increment stored (`NLPARM ... PW, YES`), 1 = last increment only (`NO`). The writers'
    old value 0 is why every file-route model stored all increments.
  - `ACTRDISPB` / `ACTRLOADB` / `ACTRWORKB` (flags) with `ACTRDISPD` / `ACTRLOADD` / `ACTRWORKD` -> criteria letters `U`, `P`, `W`
    in field 8 and the tolerances in line 2 fields 2, 3, 4.
  - `ACTRBARCLENGTH` 1 -> a `NLPCI, id, MRIKS, 0.25, 4., 0., , 12, 20` card per stage (arc-length).
  - `ACTRADVPARAM_NLADVDEFAULT` 0 switches the advanced values on: `NLADVMAXITER` -> `NLPARM` field 6;
    `NLADVISTIFUP` 0 full Newton (`ITER, 1`), 1 initial stiffness (`ITER, maxiter + 1`), 2 modified Newton (`ITER, maxiter`),
    3 quasi-Newton (`ITER, maxiter` and line 2 field 6 = maxiter).
- Result file of a 2D model with beams and geogrids: `AXIAL FORCE` occurs once with the geogrid count and once with the
  beam count (element-ID order each); in-plane beam results are `SHEAR FORCE-Z` and `BENDING MOMENT-Y`.

## 15. Interface, embedded truss anchors, prestress, 2D project switch (API) and pressure / water level functions (file) - 15 Dec 2026

2D "Anchored Sheet Pile Wall" tutorial built into an empty v380 TEST 1106 document and solved (5 stages, 0 warnings; first
excavation 51.42 mm against 51.49 mm in the tutorial PDF, lower anchor 68.3 kN against 68.1 kN). Verified on the standard 2D Anchored Sheet Pile Wall tutorial model.

**A new document is 3D**: `db_set("PROJ", {"1": {**row, "MODEL_TYPE": 1, "GRAVITY_DIR": 0, "GRAVITY_ACC": 9.80665}})` on the empty
model makes it 2D with gravity along Y (new v380 documents carry 9.806; the deck's water density follows it). Rename load set 1
with `db_set("LSET", {"1": {..., "NAME": ...}})` and set `GRVT/1` to `GY -1, GZ 0, LSET <new name>`; both read back.

**Operation 31 INTERFACE** (the GUI's Interface > Line > From Truss/Beam):
`{"ELEMENTS": [beam element keys], "PROPERTY": <408 property key>, "MESH_SET": "<name>", "KEEP_NODES": [node keys that stay merged],
"CREATE_OTHER_ELEM": true, "OTHER_ELEM_TYPE": 0, "SPLIT_MSET": false, "SPLIT_MSET_BY_OWNER": false}` answers `GFNX command complete`.
For 10 wall beams on an interior grid line it made 20 line-interface elements (`ELEM.TYPE` 46, nodes [soil a, soil b, wall a, wall b]),
mesh set `<name>`, plus mesh set "Rigid Link Mesh" with one rigid link per split node pair (`TYPE` 43, new property "Rigid Link" type
412; deck `RBE2 ... 126` in 2D). The beams keep their nodes; the soil gets two new nodes per wall node (left and right); the node in
`KEEP_NODES` (wall toe) stays shared. One property only: give other soil layers theirs afterwards with `db_set("ELEM", {key: {...,
"PROPERTY": k}})`. Supports written as node lists must be written after this step.

**Interface material** (`TYPE` 3, `MODELTYPE` 0) and **property 408**:
`{"NAME", "TYPE": 3, "MODELTYPE": 0, "STRUCTURE": false, "DATA": {"INTF": {"GENERAL": {"INTERFACE": blk, "IRichEditOleCallback": blk},
"SEEPAGE": {"USE_CONDUCTION": false, "CONDUCTION": 0}}}}` with `blk = {"STRUCT_PARAM": {"NORMAL_MODULUS", "SHEAR_MODULUS"},
"NONLINEAR": 0 (Coulomb), "COHESION", "FRICTION_ANGLE", "bDILATANCY_ANGLE": true, "DILATANCY_ANGLE", "TENSILE_STRENGTH": true,
"STRENGTH": 0, "MODE_MODEL": 0, "GEO_INTF": false}`; property
`{"PROPERTY_TYPE": 408, "DATA": {"PROPERTY_OTHER": {"oINTERFACE": {"TYPE": 0, "MATERIAL": k, "THICKNESS": 1.0, "PARAM": 0}}}}`.
`GEO_INTF` true (what GTS NX's own 2D tool posts) adds a `MATIFGE` card; with it the second excavation of this model stalled at 97 %
(5 bisections used up), without it the stage converged with 3. The GUI wizard's values for R = 0.7 were reproduced with
Kt = R^2 G / tv, Kn = 2 Kt (1 - 0.45) / (1 - 0.9), tv = 0.07, c = R c, tan(phi) = R tan(phi).

**Embedded truss property 107** (`PROP_EMBED_TRUSS`, payload of `rockboltPropPayload` in `sandbox_engine.js`) with a Solid Round
section works; elements with `CREATE_1D` (`ELEM.TYPE` 2), nodes anywhere inside the soil, deck `CREROD` with the mother elements found
by GTS NX. Post `BEHAVIOR_ELASTIC.CONSTANT` (pi d^4 / 32) and `STRESS` (d / 2) yourself: they are not computed from the section.

**Prestress** `GPRST`: `{"NAME", "ELEM_TYPE": 0, "TYPE": 0, "GKEY_KEY_ARRAY": [], "ELEM_KEY_ARRAY": [free-length element],
"MSET_KEY_ARRAY": [], "LSET": "<load set>", "CORD": "", "CHECK_TYPE": true, "PRE_TYPE": 0, "COMP": [force, 0 x 7], "POST_TENS_TYPE": 0,
"FIRST_JACKING": 0, "BEGIN_STRESS": 0, "END_STRESS": 0, "BEGIN_FORCE": 0, "END_FORCE": 0}`. `CHECK_TYPE` is the GUI's "Pretension
Type": true -> deck `PRETENS, <set>, force, , ADD`, the load set is in that stage's `LOAD` card only, the member holds exactly the
force in the stage that activates it and is free afterwards (20.0 and 50.0 kN read back from the results); false -> `INITSTS ... LINE`
repeated in every later stage, force not held (the lower anchor ended at 129 kN instead of 79). The tutorial's own 2020 file stores 0
although its dialog shows the box ticked; the PDF's results match true.

**Mohr-Coulomb tension side**: `MOHR.N_YIELD_SURFACE` 0 = pressure cut-off (GUI default, deck `MATEP2H` line 3 `1, 0.`), 1 = Rankine
(`2, 0.`). The example in section 4 posts 1. **Stage** `CLEAR_STRN` true is the GUI default (deck `GEOPARM` line 2 `UE` and `YES`);
**analysis control** default `GENERAL_TAB.bUNDRAINED` is true on the API (GUI: false), `bMAX_NPORE_PRE` true.

**File step for what the channel refuses** (layouts read from the tutorial's finished file, accepted by v380: opened without a
message, drawn, in the deck, solved):
- `_FUNC` between `_CORD` and `_MATL`: `_KEY`, `_NAME` (128), `_TYPE` 0, `_INDEPVAR` 0 (X), `_REFCORD` 0, `_NUMVAR` 1, `_INDEPVAR2` 0,
  `_EXTRAPOLATION` 1, `_EXTRA_Y` 1, `_EXTRA_Z` 1, `_NXINDEP` 0, `_NXDEP` 0, SIZE `_VALUE` (pairs per row), DATA `_VALUE` (x, value
  doubles), SIZE / empty DATA for `_VALUEY`, `_VALUEZ`, `_VALUE2`. Deck: `TABLED1` + `FLTBL, <stage>, Y, <table>, , X, 1.`.
- Stage global water level by function: `_STAG._WLDATA_NEW_InitCond` 1, `_WLDATA_NEW_DEFINEWLGLOVAL` 1, `_WLDATA_NEW_WLLEVEL` 1.0
  (the factor), `_WLDATA_NEW_FUNCTYPE` 6, `_WLDATA_NEW_FUNC` = function key. Reads back through the API as `"FUNC_TYPE": 6,
  "FUNC": "<name>"`; writing those two fields through the API was not tried (no function can be made there).
- `_GPRES` between `_GCONS` and `_GRVT`, pressure on 2D element edges: `_KEY`, `_NAME` (128), `_METHOD` 0, `_REFTYPE` 2, `_REFTARGET` 0,
  `_DIRECTION` 0 (normal), `_GFUNC` 0, `_CORD` 0, `_VALUE` (d, N/m2, positive pushes into the element), `_LOADSET`, `_SUB` 0, `_TYPE` 1,
  `_VECTORX/Y/Z` (d) 0, `_P2`, `_P3`, `_P4` (d) = value, `_UNIFORMDIST` 1, `_DEFORMATION` 1, `_AXISDIRTYPE` 0, `_ANGLEFROMNORMAL` (d) 0,
  SIZE `_TARGET` 0 + empty DATA, SIZE `_ELEMSIDE` n, `_ELEMSIDE_ELEMITR` 6 bytes per side (element ids first), `_ELEMSIDE_INDEX` 12
  bytes per side (edge k = element nodes k and k+1, 0-based). Deck `PLOADE1`; the summed vertical reaction rose by exactly q x length.
- `_INFO` rows (key renumbered 1..n, columns `_TARGET _TYPE _SHOW _MESHSHOW _MODE`): type 15 = function, 1005 = pressure,
  1016 = prestress; rows are grouped by type in ascending order.
