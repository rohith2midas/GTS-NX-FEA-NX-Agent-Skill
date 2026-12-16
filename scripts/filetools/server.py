import os
import sys
import json
import argparse
import uvicorn
from typing import List, Optional, Dict, Any
from starlette.requests import Request
from starlette.responses import JSONResponse, FileResponse
from starlette.middleware.cors import CORSMiddleware
from mcp.server.mcpserver import MCPServer, Image
from mcp.server.transport_security import TransportSecuritySettings

# Ensure local modules are importable
THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)

from midas_core import (
    SOLVER_EXE,
    REGISTERED_IMAGE_DIRS,
    register_model_dir,
    inspect_mec,
    modify_mec,
    start_solver,
    check_status,
    extract_results,
    inspect_nfxp,
    extract_element_results,
    render_2d_contour_plot,
    find_nodes_near,
    generate_2d_slope_mec,
    convert_mec_to_fpn,
    convert_mec_to_gts,
    evaluate_geogrid_cylinder_test_core,
    inspect_gts_project,
    compile_gts_to_mec,
    build_3d_gts_and_mec_model,
)

mcp = MCPServer(
    name="midas-gts-nx",
    title="Midas GTS NX Headless Solver & Model Manager",
    description="Inspect, edit, repair, solve (.mec -> MecSolver.exe), and extract binary results (.nfxp) for Midas GTS NX 3D geotechnical models without opening the GUI.",
    version="1.0.0",
)

EXP_STAGES = [
    (0, "Insitu", 0, 0.00),
    (1, "150", 150, 0.00),
    (2, "450(1)", 600, -0.72),
    (3, "475(1)", 1075, -1.63),
    (4, "465(1)", 1540, -2.76),
    (5, "460(1)", 2000, -4.25),
    (6, "Unloading -925(2)", 1075, -3.68),
    (7, "Unloading -925(1)", 150, -2.05),
    (8, "450", 600, -2.47),
    (9, "475", 1075, -3.06),
    (10, "465", 1540, -3.67),
    (11, "460", 2000, -4.30),
    (12, "250-1", 2250, -5.00),
    (13, "250-2", 2500, -5.80),
    (14, "250-3", 2750, -6.70),
    (15, "250-4", 3000, -7.70),
    (16, "unloading - 700", 2300, -7.10),
    (17, "Unloading-725", 1575, -6.40),
    (18, "Unloading-715", 860, -5.60),
    (19, "Unloading - 710", 150, -4.73),
    (20, "Unloading - 150", 0, -4.20),
]


@mcp.tool()
def list_workspace_models(directory: str = "", recursive: bool = True) -> Dict[str, Any]:
    """
    List all Midas GTS NX (.mec, .fpn, .gts, .nfxp, .out, .log) files in a project directory.
    If directory is omitted or empty, defaults to the user's Desktop folder and scans up to 3 levels deep.
    """
    if not directory or not directory.strip():
        directory = os.path.join(os.path.expanduser("~"), "Desktop")
    if not os.path.exists(directory):
        return {"error": f"Directory does not exist: {directory}"}

    files = []
    exts = (".mec", ".fpn", ".gts", ".nfxp", ".out", ".log")
    base_depth = directory.rstrip("\\/").count(os.sep)
    if recursive:
        for root, dirs, filenames in os.walk(directory):
            if root.count(os.sep) - base_depth > 3:
                dirs[:] = []
                continue
            for fn in sorted(filenames):
                if fn.lower().endswith(exts):
                    fp = os.path.join(root, fn)
                    register_model_dir(root)
                    try:
                        sz = round(os.path.getsize(fp) / (1024 * 1024), 2)
                    except OSError:
                        sz = 0.0
                    files.append({"name": fn, "path": fp, "folder": root, "size_mb": sz})
    else:
        for fn in sorted(os.listdir(directory)):
            if fn.lower().endswith(exts):
                fp = os.path.join(directory, fn)
                register_model_dir(directory)
                files.append({
                    "name": fn,
                    "path": fp,
                    "folder": directory,
                    "size_mb": round(os.path.getsize(fp) / (1024 * 1024), 2),
                })
    return {"directory": directory, "solver_exe_detected": SOLVER_EXE, "total_files": len(files), "files": files}


@mcp.tool()
def inspect_mec_model(mec_path: str) -> Dict[str, Any]:
    """
    Parse any 2D, axisymmetric, or 3D Midas GTS NX .mec file and return a structured summary including:
    - Total nodes and element counts by type (CTRIA6, CQUAD4, CTETRA, CPENTA, CHEXA, CITRIA3, etc.)
    - Coordinate bounds (x, y, z) of each property ID (PID/PIF)
    - Soil & rock constitutive parameters (2D/3D Mohr-Coulomb c/phi/psi, Hardening Soil E50/Eoed/Eur/c/phi/rf, Elastic E/nu/rho, K0)
    - Interface parameters (COULOMB: kn, kt, c, phi, psi)
    - Construction/loading/SRM stages (SUBCASE labels)
    - Mesh diagnostics (coincident unmerged soil layer nodes, MATGEO check) and existing .nfxp stage/FoS summary.
    """
    return inspect_mec(mec_path)


@mcp.tool()
def modify_mec_model(
    mec_path: str,
    output_path: str,
    soil_params_json: str = "{}",
    interface_params_json: str = "{}",
    geogrid_params_json: str = "{}",
    property_params_json: str = "{}",
    pile_E_Pa: Optional[float] = None,
    pile_k0: Optional[float] = None,
    merge_coincident_nodes: bool = False,
    distribute_pile_head_load: bool = False,
    ninc: Optional[int] = None,
    eps_force: Optional[float] = None,
    eps_work: Optional[float] = None,
    last_step_only: bool = False,
    clear_disp_stages_json: str = "",
    fast_output: bool = False,
) -> Dict[str, Any]:
    """
    Modify any 2D or 3D Midas GTS NX .mec file with new material/property/interface/geogrid parameters and stage/solver controls:
    - soil_params_json: JSON mapping material ID to SI parameters (Pa, deg, kg/m3):
      * Mohr-Coulomb / Elastic: '{"1": {"E": 10000000, "nu": 0.3, "c": 12000, "phi": 36.0, "psi": 6.0, "k0": 0.4122}}'
      * Hardening Soil (HSOIL): '{"5": {"E50": 35000000, "Eoed": 35000000, "Eur": 105000000, "c": 1000, "phi": 33.0, "k0": 0.46}}'
      * User-Supplied Soil (MATSU UDSM): '{"1": {"dll_path": "C:/.../Tensar_TSSM_GTSNX.dll", "udsm_params": [1e8, 0.2, 6.5, 10000, ...]}}'
    - property_params_json: JSON mapping 1D Beam (PBAR) or 1D Truss (PROD) property ID to section properties:
      * Example: '{"8": {"area": 0.00716566, "iy": 2.3198e-5, "iz": 3.9936e-6, "ix": 2.0218e-6}, "9": {"area": 0.001}}'
    - clear_disp_stages_json: Optional JSON list of 1-based stage IDs where Clear Displacement ('U') should be ON (e.g. '[1, 2]' so Stage 3 Live Load & Stage 4 Unload preserve permanent settlement).
    - last_step_only: Set True to switch NLPARM INTERMEDIATE to NO ('Last Step') so 3D .nfxp files remain compact (~80 MB instead of 3+ GB).
    - eps_force / eps_work: Optional nonlinear convergence tolerances (recommended 0.005 and 1e-4 for 3D elastoplastic/UDSM trackbed & footing models).
    """
    raw_soil = json.loads(soil_params_json) if soil_params_json else {}
    raw_if = json.loads(interface_params_json) if interface_params_json else {}
    raw_gg = json.loads(geogrid_params_json) if geogrid_params_json else {}
    raw_pr = json.loads(property_params_json) if property_params_json else {}
    clr_stages = [int(x) for x in json.loads(clear_disp_stages_json)] if clear_disp_stages_json.strip() else None
    soil_params = {int(k): v for k, v in raw_soil.items()}
    if_params = {int(k): v for k, v in raw_if.items()}
    gg_params = {int(k): v for k, v in raw_gg.items()}
    pr_params = {int(k): v for k, v in raw_pr.items()}

    return modify_mec(
        mec_path=mec_path,
        output_path=output_path,
        soil_params=soil_params,
        interface_params=if_params,
        geogrid_params=gg_params,
        property_params=pr_params,
        pile_E_Pa=pile_E_Pa,
        pile_k0=pile_k0,
        merge_coincident_nodes=merge_coincident_nodes,
        distribute_pile_head_load=distribute_pile_head_load,
        ninc=ninc,
        eps_force=eps_force,
        eps_work=eps_work,
        last_step_only=last_step_only,
        clear_disp_stages=clr_stages,
        fast_output=fast_output,
    )


@mcp.tool()
def run_mec_solver(
    mec_path: str,
    threads: int = 16,
    wait: bool = False,
) -> Dict[str, Any]:
    """
    Execute Midas GTS NX 64-bit solver (MecSolver.exe) directly on a .mec file without opening the GUI.
    Uses flags: --product=49 -iMec2009 --runbyopt=on -p <threads>.
    Set wait=False (default) for 3D multi-stage analyses so it runs in the background without HTTP timeout;
    then poll progress with check_solver_status(mec_path).
    """
    return start_solver(mec_path=mec_path, threads=threads, wait=wait)


@mcp.tool()
def check_solver_status(mec_path: str) -> Dict[str, Any]:
    """Check the live stage progress and completion status of a running or finished MecSolver.exe analysis."""
    return check_status(mec_path)


def _to_mcp_image(png_path: str) -> Image:
    """Compress PNG into a crisp ~55KB JPEG for MCP SSE transport so up to 6 stage images stay well below the 1 MB SSE limit."""
    import io
    from PIL import Image as PILImage
    im = PILImage.open(png_path).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=70, optimize=True)
    return Image(data=buf.getvalue(), format="jpeg")


@mcp.tool(structured_output=False)
def extract_nfxp_results(
    nfxp_path: str,
    node_ids: List[int] = [83591, 83181],
    result_type: str = "T3 TRANSLATION",
) -> Any:
    """
    Extract stage-by-stage nodal OR element results (e.g. 'T3 TRANSLATION', 'TOTAL TRANSLATION', 'MAX SHEAR', 'E-MAX SHEAR', 'STRAIN:MAX SHEAR')
    from any 2D/3D binary .nfxp file.
    When called with an element strain/stress result_type (like 'MAX SHEAR' or 'E-MAX SHEAR') on a 2D model,
    it also automatically generates and attaches the 2D contour PNG images for all SRM stages!
    """
    res = extract_results(nfxp_path=nfxp_path, node_ids=node_ids, result_type=result_type)
    imgs = res.get("generated_contour_images", [])
    if imgs:
        out_blocks: List[Any] = [json.dumps(res, indent=2)]
        for img_info in imgs:
            if img_info.get("stage_index") == "all_srm_stages":
                continue
            p = img_info.get("local_png_path")
            if p and os.path.exists(p):
                out_blocks.append(_to_mcp_image(p))
        return out_blocks
    return res


@mcp.tool()
def inspect_nfxp_file(nfxp_path: str) -> Dict[str, Any]:
    """
    Inspect ANY Midas GTS NX .nfxp binary result file (2D, axisymmetric, or 3D; static, staged, seepage, or SRM).
    Returns model dimensionality, all saved stages/increments, SRM Factor of Safety (if any),
    and the list of all available nodal and element result component names.
    """
    return inspect_nfxp(nfxp_path)


@mcp.tool()
def extract_nfxp_element_results(
    nfxp_path: str,
    component: str = "TOTAL NORMAL-ZZ",
    step: int = -1,
    category: Optional[str] = None,
    element_ids: Optional[List[int]] = None,
    element_type: Optional[str] = None,
    pid: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Extract element results (stresses, strains, axial forces, bending moments, pore pressures) from ANY .nfxp file
    at a given step index (default -1 = final step), returning min/max/mean across the mesh and values at specific element_ids.
    Optionally pass category='STRAIN' or category='STRESS' when a component name (like 'MAX SHEAR') exists in both categories,
    and filter by element_type (e.g. 'CBAR', 'CTRIAR', 'CQUAD4') or property ID pid (e.g. pid=1, pid=2).
    """
    return extract_element_results(
        nfxp_path=nfxp_path,
        component=component,
        step=step,
        category=category,
        element_ids=element_ids,
        element_type=element_type,
        pid=pid,
    )


@mcp.tool(structured_output=False)
def create_2d_slope_model(
    output_mec_path: str,
    slope_height: float = 10.0,
    slope_angle_deg: float = 45.0,
    slope_run: Optional[float] = None,
    toe_length: float = 15.0,
    crest_length: float = 20.0,
    foundation_depth: float = 10.0,
    surface_profile_json: str = "",
    base_elevation: Optional[float] = None,
    separate_foundation_layer: bool = True,
    slope_E_Pa: float = 25000000.0,
    slope_nu: float = 0.30,
    slope_c_Pa: float = 15000.0,
    slope_phi_deg: float = 25.0,
    slope_psi_deg: float = 0.0,
    slope_unit_weight_kN_m3: float = 20.0,
    foundation_E_Pa: float = 50000000.0,
    foundation_nu: float = 0.30,
    foundation_c_Pa: float = 20000.0,
    foundation_phi_deg: float = 30.0,
    foundation_psi_deg: float = 0.0,
    foundation_unit_weight_kN_m3: float = 20.0,
    layers_json: str = "",
    excavation_stages_json: str = "",
    water_profile_json: str = "",
    water_table_json: str = "",
    water_table_stage: Optional[int] = None,
    water_stage: Optional[int] = None,
    water_level_at_surface: bool = False,
    surcharge_pressure_kPa: float = 0.0,
    surcharge_x_min: Optional[float] = None,
    surcharge_x_max: Optional[float] = None,
    mesh_size: float = 1.0,
    element_type: str = "mixed",
) -> Any:
    """
    Create a complete, solver-ready 2D plane-strain slope stability .mec file AND companion native Midas GTS NX project file (.gts)
    (with mesh, boundary conditions, gravity load, optional crest surcharge pressure, Mohr-Coulomb materials, and Construction Stage + SRM analysis setup) from either:
    1. Parametric slope dimensions: slope_height (H), slope_angle_deg (or slope_run), toe_length, crest_length, foundation_depth; OR
    2. Custom (x, y) surface profile points via surface_profile_json (e.g. '[[0, 10], [15, 10], [30, 20], [50, 20]]').
    Supports:
    - Single-layer, horizontal multi-layer, OR inclined polyline multi-layer soil stratigraphy via layers_json (each layer in layers_json can specify 'top_profile': [[x, y], ...], 'bottom_profile': [[x, y], ...], 'profile': [[x, y], ...], or scalar 'top_elevation' / 'bottom_elevation', plus 'E_Pa'/'E_kPa'/'E_MPa', 'nu', 'c_Pa'/'c_kPa', 'phi_deg'/'phi', 'psi_deg', 'unit_weight_kN_m3'/'gamma', 'sat_unit_weight_kN_m3'/'gamma_sat', 'k0').
    - Multi-stage excavation deactivation + per-stage SRM via excavation_stages_json (e.g. '[{"name": "exca 1", "cut_profile": [[x, y], ...]}, {"name": "exca 2", "cut_profile": [[x, y], ...], "water_level_at_surface": true}]').
    - Hydrostatic water table / full saturation pore pressure via water_profile_json (e.g. '[[x, y], ...]') or water_level_at_surface=True.
    - Top surcharge pressure (surcharge_pressure_kPa over [surcharge_x_min, surcharge_x_max]).
    The companion .gts file opens directly in the Midas GTS NX GUI via File -> Open (*.gts).
    Also renders and returns a 2D finite element mesh & boundary condition preview image!
    """
    import importlib
    import midas_core as _mc
    importlib.reload(_mc)
    res = _mc.generate_2d_slope_mec(
        output_mec_path=output_mec_path,
        slope_height=slope_height,
        slope_angle_deg=slope_angle_deg,
        slope_run=slope_run,
        toe_length=toe_length,
        crest_length=crest_length,
        foundation_depth=foundation_depth,
        surface_profile_json=surface_profile_json,
        base_elevation=base_elevation,
        separate_foundation_layer=separate_foundation_layer,
        slope_E_Pa=slope_E_Pa,
        slope_nu=slope_nu,
        slope_c_Pa=slope_c_Pa,
        slope_phi_deg=slope_phi_deg,
        slope_psi_deg=slope_psi_deg,
        slope_unit_weight_kN_m3=slope_unit_weight_kN_m3,
        foundation_E_Pa=foundation_E_Pa,
        foundation_nu=foundation_nu,
        foundation_c_Pa=foundation_c_Pa,
        foundation_phi_deg=foundation_phi_deg,
        foundation_psi_deg=foundation_psi_deg,
        foundation_unit_weight_kN_m3=foundation_unit_weight_kN_m3,
        layers_json=layers_json,
        excavation_stages_json=excavation_stages_json,
        water_profile_json=water_profile_json,
        water_table_json=water_table_json,
        water_table_stage=water_table_stage,
        water_stage=water_stage,
        water_level_at_surface=water_level_at_surface,
        surcharge_pressure_kPa=surcharge_pressure_kPa,
        surcharge_x_min=surcharge_x_min,
        surcharge_x_max=surcharge_x_max,
        mesh_size=mesh_size,
        element_type=element_type,
        render_mesh_preview=True,
    )
    preview_png = res.get("preview_png_path")
    if preview_png and os.path.exists(preview_png):
        return [json.dumps(res, indent=2), _to_mcp_image(preview_png)]
    return res


@mcp.tool(structured_output=False)
def generate_2d_contour_image(
    mec_path: str,
    nfxp_path: str,
    output_png_path: str,
    component: str = "MAX SHEAR",
    category: Optional[str] = "STRAIN",
    step: int = -1,
) -> Any:
    """
    Generate a high-resolution 2D finite element contour image (.png) from any 2D/axisymmetric .mec and .nfxp pair
    (for example Plane Strain E-MAX SHEAR strain contours during SRM slope stability stages) and return the image directly.
    """
    res = render_2d_contour_plot(
        mec_path=mec_path,
        nfxp_path=nfxp_path,
        output_png_path=output_png_path,
        component=component,
        category=category,
        step=step,
    )
    if os.path.exists(output_png_path):
        return [json.dumps(res, indent=2), _to_mcp_image(output_png_path)]
    return res


@mcp.tool()
def create_3d_gts_model(
    output_gts_path: str,
    title: str = "3D_Geotechnical_Model",
    x_coords_json: str = "[0.0, 1.0, 2.0, 4.0, 7.0, 10.0]",
    y_coords_json: str = "[0.0, 2.0, 4.0, 6.0, 8.0, 10.0]",
    z_base: float = -10.0,
    materials_json: str = "",
    soil_layers_json: str = "",
    sloped_embankment_json: str = "",
    blocks_3d_json: str = "",
    beams_1d_json: str = "",
    trusses_1d_json: str = "",
    surcharges_json: str = "",
    point_loads_json: str = "",
    stages_json: str = "",
) -> Dict[str, Any]:
    """
    Create a complete, solver-ready 3D Midas GTS NX binary project (.gts v370) AND companion Nastran solver deck (.mec)
    following the canonical GTS NX 2026 modeling conventions:
    - Materials (materials_json): Supports 'elastic' (MAT1), 'mohr_coulomb' (MATEP2H, explicit psi),
      'hardening_soil' (MATGN HSOIL + _Data_Iso_NonLinear_HSSM_*), and 'udsm' (MATSU User-Supplied Soil DLL, e.g. Tensar_TSSM_GTSNX.dll).
    - Properties & 3D Mesh:
      * 3D Solid layers (soil_layers_json) + optional sloped embankment/ballast wedge shoulder (sloped_embankment_json) + discrete 3D blocks like sleepers/footings (blocks_3d_json).
      * 1D Beams (beams_1d_json -> _TYPE = 104, PBAR + CBAR) with H-Section / Solid Round geometry and upright local-Z _ECRD=(0,0,1) -> CBAR Plane-1 (-1,0,0).
      * 1D Trusses (trusses_1d_json -> _TYPE = 111, PROD + CROD, Solid Round; avoids legacy _TYPE = 100 Rod error).
    - Split Boundary Sets:
      * BSet 1 ('Model_Boundary'): Auto ground box supports (MinX/MaxX Tx=0, MinY/MaxY Ty=0, MinZ Tx=Ty=Tz=0, excluding 1D superstructure nodes) activated in Stage 1.
      * BSet 2 ('3D_Structural_Supports'): Beam/truss restraints activated in Stage 2 simultaneously with superstructure elements.
    - Construction Stages: K0 initial stress in Stage 1, ClearDisp=ON on construction stages (Stages 1 & 2) and OFF on live-load/unloading stages (Stages 3 & 4), and Last Step output control (RESULTSTP=0).
    """
    return build_3d_gts_and_mec_model(
        output_gts_path=output_gts_path,
        title=title,
        x_coords=json.loads(x_coords_json) if x_coords_json.strip() else None,
        y_coords=json.loads(y_coords_json) if y_coords_json.strip() else None,
        z_base=z_base,
        soil_layers=json.loads(soil_layers_json) if soil_layers_json.strip() else None,
        sloped_embankment=json.loads(sloped_embankment_json) if sloped_embankment_json.strip() else None,
        blocks_3d=json.loads(blocks_3d_json) if blocks_3d_json.strip() else None,
        beams_1d=json.loads(beams_1d_json) if beams_1d_json.strip() else None,
        trusses_1d=json.loads(trusses_1d_json) if trusses_1d_json.strip() else None,
        materials_spec=json.loads(materials_json) if materials_json.strip() else None,
        surcharges=json.loads(surcharges_json) if surcharges_json.strip() else None,
        point_loads=json.loads(point_loads_json) if point_loads_json.strip() else None,
        stages_spec=json.loads(stages_json) if stages_json.strip() else None,
    )


@mcp.tool()
def inspect_gts_model(gts_path: str) -> Dict[str, Any]:
    """
    Directly inspect any native binary Midas GTS NX project file (.gts, FileVersion 370) without needing a .mec file.
    Returns nodes/elements counts, materials (including Hardening Soil _HSSM_* template-default checks & UDSM DLL parameters),
    properties (including 1D Beam H-Section & 1D Truss _TYPE=111 vs legacy _TYPE=100 Rod error check),
    1D _ECRD orientations, split Boundary Sets, Load Sets, Construction Stages (ClearDisp & ResultStep checks), and warnings.
    """
    return inspect_gts_project(gts_path)


@mcp.tool()
def export_gts_to_mec(gts_path: str, output_mec_path: str = "") -> Dict[str, Any]:
    """
    Compile any native binary Midas GTS NX project file (.gts v370) directly into a solver-ready Nastran .mec file
    without opening the GTS NX GUI, preserving MATSU UDSM DLLs, Hardening Soil (MATGN HSOIL), Mohr-Coulomb (MATEP2H),
    1D Beam (PBAR + CBAR with local-Z to Plane-1 transformation), 1D Truss (_TYPE=111 -> PROD + CROD),
    staged SPCADD boundary sets, staged LOAD combinations (including unloading), and strict 9-field trailing commas.
    """
    return compile_gts_to_mec(
        gts_path=gts_path,
        output_mec_path=output_mec_path if output_mec_path.strip() else None,
    )


@mcp.tool()
def export_gts_file(
    mec_path: str,
    output_gts_path: str = "",
) -> Dict[str, Any]:
    """
    Convert any Midas GTS NX solver file (.mec) into a native binary Midas GTS NX project file (.gts)
    that opens directly in the Midas GTS NX GUI via File -> Open (*.gts).
    Exports all Nodes, 1D/2D/3D Elements, Materials (Mohr-Coulomb / Elastic), Properties (Plane Strain / Solid),
    Mesh Sets, Boundary Conditions, Static Loads (Gravity + Surcharge Nodal Forces), Construction Stages (with SRM),
    and Analysis Case.
    """
    import importlib
    import midas_core as _mc
    importlib.reload(_mc)
    return _mc.convert_mec_to_gts(
        mec_path=mec_path,
        output_gts_path=output_gts_path if output_gts_path.strip() else None,
    )


@mcp.tool()
def export_gts_neutral_file(
    mec_path: str,
    output_fpn_path: str = "",
) -> Dict[str, Any]:
    """
    Convert any Midas GTS NX solver file (.mec) into a complete Midas GTS NX Neutral File (.fpn, VER 2.0.0)
    that opens directly in the Midas GTS NX GUI via File -> Import -> GTS NX Neutral File (*.fpn).
    Exports all Nodes, 2D/3D Elements, Materials (Mohr-Coulomb / Elastic), Properties (Plane Strain / Solid),
    Mesh Sets, Boundary Conditions, and Static Loads (Gravity + Surcharge Nodal Forces).
    """
    return convert_mec_to_fpn(
        mec_path=mec_path,
        output_fpn_path=output_fpn_path if output_fpn_path.strip() else None,
    )


@mcp.tool()
def find_nodes_by_coordinates(
    mec_path: str,
    x: float = 0.0,
    y: float = 0.0,
    z: float = 0.0,
    max_count: int = 10,
) -> List[Dict[str, Any]]:
    """
    Find the closest node IDs to any (x, y, z) coordinate in ANY .mec file so you can query displacements at any point in a model.
    """
    return find_nodes_near(mec_path=mec_path, x=x, y=y, z=z, max_count=max_count)


@mcp.tool()
def evaluate_pile_load_test(nfxp_path: str) -> Dict[str, Any]:
    """
    Compare a simulated .nfxp pile load test against the 21-stage experimental load-displacement curve.
    Returns both a structured list and a formatted Markdown comparison table.
    """
    res = extract_results(nfxp_path=nfxp_path, node_ids=[83591, 83335, 83181], result_type="T3 TRANSLATION")
    stages = res["stages"]
    rows = []
    md_lines = [
        "| Stage | Label | Load (kN) | Exp (mm) | Pile Head Center (mm) | Pile Head Rim (mm) | Pile Tip (mm) | Diff (mm) |",
        "|---:|:---|---:|---:|---:|---:|---:|---:|",
    ]
    for idx, st in enumerate(stages):
        if idx >= len(EXP_STAGES):
            break
        _, label, load_kn, exp_mm = EXP_STAGES[idx]
        u_center = st["values_mm"]["83591"]
        u_rim = st["values_mm"]["83335"]
        u_tip = st["values_mm"]["83181"]
        diff = round(u_center - exp_mm, 2)
        rows.append({
            "stage": idx + 1,
            "label": label,
            "load_kN": load_kn,
            "exp_mm": exp_mm,
            "center_mm": u_center,
            "rim_mm": u_rim,
            "tip_mm": u_tip,
            "diff_mm": diff,
        })
        md_lines.append(
            f"| {idx+1} | `{label}` | {load_kn} | {exp_mm:.2f} | **{u_center:.2f}** | {u_rim:.2f} | {u_tip:.2f} | {diff:+.2f} |"
        )

    return {
        "nfxp_path": nfxp_path,
        "stages_evaluated": len(rows),
        "markdown_table": "\n".join(md_lines),
        "comparison": rows,
    }


@mcp.tool(structured_output=False)
def evaluate_geogrid_cylinder_test(
    directory_or_mec_path: str = "",
    include_plot: bool = True,
) -> Any:
    """
    Return the complete engineering diagnosis, calibration derivation, 3D radial bulging & interface slip methodology,
    5-model quantitative comparison table (2G Bonded, 3G Bonded, 2G + Unscaled Interface, 2G + Scaled Interface, 3G + Scaled Interface),
    and 3-panel comparison plot for the 3D Geogrid-Reinforced Sand Cylinder test (BRASOV / Geotechnical Camp 2018).
    """
    res = evaluate_geogrid_cylinder_test_core(directory_or_mec_path=directory_or_mec_path)
    p = res.get("comparison_plot_png_path")
    if include_plot and p and os.path.exists(p):
        return [json.dumps(res, indent=2), _to_mcp_image(p)]
    return res


@mcp.custom_route("/images/{filename}", methods=["GET"])
async def serve_contour_image(request: Request):
    filename = os.path.basename(request.path_params["filename"])
    search_dirs = list(REGISTERED_IMAGE_DIRS) + [
        os.path.join(os.path.expanduser("~"), "Desktop"),
    ]
    for d in search_dirs:
        candidate = os.path.join(d, filename)
        if os.path.exists(candidate):
            return FileResponse(candidate, media_type="image/png")
    return JSONResponse({"error": f"Image not found: {filename}"}, status_code=404)


def install_claude_desktop_config() -> None:
    """Register MidasGTS_MCP in %APPDATA%\\Claude\\claude_desktop_config.json for 1-click Claude Desktop setup."""
    appdata = os.environ.get("APPDATA", os.path.join(os.path.expanduser("~"), "AppData", "Roaming"))
    claude_dir = os.path.join(appdata, "Claude")
    os.makedirs(claude_dir, exist_ok=True)
    cfg_path = os.path.join(claude_dir, "claude_desktop_config.json")

    data: Dict[str, Any] = {}
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}

    if getattr(sys, "frozen", False):
        cmd = sys.executable
        args = ["--transport", "stdio"]
    else:
        cmd = sys.executable
        args = [os.path.abspath(__file__), "--transport", "stdio"]

    data.setdefault("mcpServers", {})["midas-gts-nx"] = {
        "command": cmd,
        "args": args,
    }
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)

    print("=" * 72)
    print("  Midas GTS NX MCP Server — Claude Desktop Configured Successfully!")
    print("=" * 72)
    print(f"  Config file updated : {cfg_path}")
    print(f"  Executable registered: {cmd} {' '.join(args)}")
    print(f"  Detected MecSolver  : {SOLVER_EXE}")
    print("\n  Next step: Restart the Claude Desktop app, and Midas GTS NX tools")
    print("  will be automatically available in every conversation!")
    print("=" * 72)


def run_claude_web_launcher(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Start the HTTP MCP server AND bundled cloudflared tunnel in a single client-friendly console window."""
    import re
    import threading
    import subprocess

    exe_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else THIS_DIR
    cloudflared_exe = os.path.join(exe_dir, "cloudflared.exe")
    if not os.path.exists(cloudflared_exe):
        cloudflared_exe = os.path.join(THIS_DIR, "cloudflared.exe")

    print("=" * 74)
    print("  Midas GTS NX MCP Server — Claude Web UI (claude.ai) Launcher")
    print("=" * 74)
    print(f"  Detected MecSolver.exe : {SOLVER_EXE} ({'FOUND' if os.path.exists(SOLVER_EXE) else 'NOT FOUND - .mec/.nfxp reading still works!'})")
    print(f"  Starting local server  : http://{host}:{port}/mcp")

    app = create_combined_http_app()
    server_thread = threading.Thread(
        target=lambda: uvicorn.run(app, host=host, port=port, log_level="warning"),
        daemon=True,
    )
    server_thread.start()

    if not os.path.exists(cloudflared_exe):
        print(f"\n  [!] cloudflared.exe not found at {cloudflared_exe}.")
        print(f"  Running local HTTP MCP server only at http://{host}:{port}/mcp")
        server_thread.join()
        return

    print("  Starting Cloudflare HTTPS Tunnel (please wait 3-5 seconds)...")
    proc = subprocess.Popen(
        [cloudflared_exe, "tunnel", "--url", f"http://127.0.0.1:{port}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    tunnel_url = None
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            m = re.search(r"(https://[a-zA-Z0-9-]+\.trycloudflare\.com)", line)
            if m and not tunnel_url:
                tunnel_url = m.group(1)
                os.environ["PUBLIC_TUNNEL_URL"] = tunnel_url
                mcp_url = f"{tunnel_url}/mcp"
                try:
                    subprocess.run(["clip"], input=mcp_url, text=True, check=False)
                    clip_msg = "(Automatically COPIED to your clipboard!)"
                except Exception:
                    clip_msg = ""

                print("\n" + "=" * 74)
                print("  READY! YOUR CLAUDE WEB UI CONNECTOR URL IS:")
                print(f"\n      {mcp_url}")
                print(f"\n  {clip_msg}")
                print("-" * 74)
                print("  How to connect in Claude Web UI (https://claude.ai):")
                print("    1. Click your Profile Icon (bottom-left) -> Settings -> Connectors")
                print("    2. Click 'Add custom connector'")
                print("    3. Name: Midas GTS NX")
                print(f"    4. URL : {mcp_url}")
                print("  Keep this window open while using Claude Web UI. Press Ctrl+C to stop.")
                print("=" * 74 + "\n")
    except KeyboardInterrupt:
        print("\nStopping Midas GTS NX MCP Server...")
    finally:
        proc.terminate()


@mcp.custom_route("/", methods=["GET"])
async def root_status(request: Request):
    return JSONResponse({
        "service": "Midas GTS NX MCP Server",
        "status": "online",
        "endpoints": {
            "streamable_http": "/mcp",
            "sse": "/sse",
            "images": "/images/{filename}",
        },
        "tools": [
            "list_workspace_models",
            "create_2d_slope_model",
            "create_3d_gts_model",
            "inspect_gts_model",
            "export_gts_to_mec",
            "export_gts_file",
            "export_gts_neutral_file",
            "inspect_mec_model",
            "modify_mec_model",
            "run_mec_solver",
            "check_solver_status",
            "extract_nfxp_results",
            "inspect_nfxp_file",
            "extract_nfxp_element_results",
            "generate_2d_contour_image",
            "find_nodes_by_coordinates",
            "evaluate_pile_load_test",
            "evaluate_geogrid_cylinder_test",
        ],
    })


def create_combined_http_app():
    """Create a Starlette ASGI app supporting BOTH Streamable HTTP (/mcp) and SSE (/sse, /messages/) with tunnel-friendly security."""
    security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        transport_security=security,
        host="0.0.0.0",
    )
    sse_subapp = mcp.sse_app(
        sse_path="/sse",
        message_path="/messages/",
        transport_security=security,
        host="0.0.0.0",
    )
    for route in sse_subapp.routes:
        if getattr(route, "path", None) in ("/sse", "/messages", "/messages/"):
            app.routes.insert(0, route)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["mcp-session-id"],
    )
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Midas GTS NX MCP Server")
    parser.add_argument("--transport", choices=["stdio", "http", "sse"], default=None)
    parser.add_argument("--claude-web", action="store_true", help="Start HTTP server + Cloudflare HTTPS tunnel for claude.ai")
    parser.add_argument("--install-claude-desktop", action="store_true", help="Register this server in Claude Desktop config")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.install_claude_desktop:
        install_claude_desktop_config()
    elif args.claude_web or (args.transport is None and getattr(sys, "frozen", False)):
        run_claude_web_launcher(host="127.0.0.1", port=args.port)
    elif args.transport == "stdio":
        mcp.run(transport="stdio")
    elif args.transport == "sse":
        security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
        app = mcp.sse_app(sse_path="/sse", message_path="/messages/", transport_security=security, host="0.0.0.0")
        uvicorn.run(app, host=args.host, port=args.port)
    else:
        app = create_combined_http_app()
        uvicorn.run(app, host=args.host, port=args.port)
