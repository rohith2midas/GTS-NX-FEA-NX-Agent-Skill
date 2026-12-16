"""
3D Midas GTS NX (.gts v370 & .mec) Model Builder, Binary Inspector, and Direct .gts -> .mec Compiler.

Implements the verified canonical GTS NX 2026 conventions:
1. Materials (_MATL & .mec):
   - Linear Elastic (_ModelType = 0 -> MAT1)
   - Mohr-Coulomb (_ModelType = 3 -> MATEP2H, MOHR with explicit dilatancy psi)
   - Hardening Soil (_ModelType = 21 -> MATGN, HSOIL; populates BOTH _ModMohr_* and _HSSM_* in .gts)
   - User-Supplied Soil Material / UDSM (_ModelType = 34 -> MATSU, e.g. Tensar_TSSM_GTSNX.dll,
     _NMODEL = 0 for 1-based MATSU model #1, internal SI N & m units for F/L^2 parameters)
2. Properties (_PROP & .mec):
   - 3D | Solid (_TYPE = 300 -> PSOLID)
   - 2D | Plate (_TYPE = 200 -> PSHELL) & 2D | Plane Strain (_TYPE = 202 -> PPSTRN)
   - 1D | Beam (_TYPE = 104 -> PBAR + CBAR, supporting H-Section nStype=5, Solid Round nStype=1, Solid Rect nStype=2, 16-double tadSize)
   - 1D | Truss (_TYPE = 111 -> PROD + CROD, Solid Round nStype=1; NEVER legacy _TYPE = 100 Rod which fails in GTS NX 2026)
3. 1D Beam Local-Z Orientation (_ECRD vs Nastran CBAR Plane-1):
   - In .gts, _ECRD._VREFVEC is the beam's local Z (upright web) axis.
   - In .mec, Nastran CBAR (X1, X2, X3) is Plane 1 (local Y axis): v_mec = normalize(v_gts x elem_axis),
     and inversely v_gts = normalize(elem_axis x v_mec).
   - _ECRD is emitted ONLY for 1D Beam (_TYPE = 104), never for 1D Truss (_TYPE = 111).
4. Split Boundary Sets (_BSET / _GCONS / SPCADD):
   - BSet 1 ("Model_Boundary"): Ground box supports (MinX/MaxX Tx=0, MinY/MaxY Ty=0, MinZ Tx=Ty=Tz=0),
     excluding 1D superstructure nodes, activated in Stage 1.
   - BSet 2 ("3D_Structural_Supports"): Superstructure beam/truss restraints activated in Stage 2
     simultaneously with superstructure element activation (ELADD), preventing duplicate SPCs and bisections.
5. Construction Stages, Clear Displacement, & Output Control:
   - Clear Displacement (GEOPARM 'U' / _CLEARDISP) resets displacements at LOAD = 1.000 of that stage.
     Keep ClearDisp = ON on initialization/construction stages (Stages 1 & 2) and OFF on live-load stages
     preceding an unloading stage (Stages 3 & 4) so loaded deflection and permanent settlement (-Uz) are preserved.
   - Output Step = Last Step (_OCTRL_OCTRLTAB_RESULTSTP = 0 / NLPARM field 9 = NO) avoids multi-GB .nfxp files.
"""

import os
import math
import json
import uuid
import struct
from typing import Any, Dict, List, Optional, Tuple


# ==============================================================================
# BINARY .GTS (FileVersion 370) LOW-LEVEL HELPERS
# ==============================================================================
def gts_encode_str(text: str, fixed_bytes: Optional[int] = None) -> bytes:
    raw = str(text).encode("utf-16le")
    if fixed_bytes is None:
        return raw
    if len(raw) >= fixed_bytes:
        return raw[: fixed_bytes - 2] + b"\x00\x00"
    return raw + b"\x00" * (fixed_bytes - len(raw))


def gts_decode_str(buf: bytes) -> str:
    txt = buf.decode("utf-16le", errors="ignore")
    nul = txt.find("\x00")
    return txt[:nul] if nul >= 0 else txt


def gts_rgba(r: int, g: int, b: int) -> bytes:
    return struct.pack("<BBBB", int(r) & 255, int(g) & 255, int(b) & 255, 0)


def gts_pack_block(btype: str, cname: str, dtype: str, payload: bytes) -> bytes:
    uid = uuid.uuid4().bytes_le
    btype_bytes = gts_encode_str(btype, 512)
    desc_bytes = gts_encode_str(f'COMPONENT_NAME="{cname}";DATATYPE="{dtype}";')
    return (
        uid
        + btype_bytes
        + struct.pack("<I", len(desc_bytes))
        + desc_bytes
        + struct.pack("<I", len(payload))
        + payload
    )


def parse_gts_binary(gts_path: str) -> Tuple[bytes, List[Dict[str, Any]]]:
    """Parse any Midas GTS NX .gts binary file into (preamble_bytes, list of block dicts)."""
    if not os.path.exists(gts_path):
        raise FileNotFoundError(f"GTS file not found: {gts_path}")
    with open(gts_path, "rb") as f:
        raw = f.read()

    pat = "DATAPOOL_COMPONENT_".encode("utf-16le")
    idx = raw.find(pat)
    if idx < 16:
        raise ValueError(f"Invalid or unsupported .gts file header: {gts_path}")
    preamble = raw[: idx - 16]
    pos = idx - 16
    n_len = len(raw)
    blocks: List[Dict[str, Any]] = []

    while pos + 536 <= n_len:
        pos += 16  # GUID
        btype = gts_decode_str(raw[pos : pos + 512])
        pos += 512
        desc_len = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        desc = gts_decode_str(raw[pos : pos + desc_len])
        pos += desc_len
        pay_len = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        payload = raw[pos : pos + pay_len]
        pos += pay_len
        kv = {}
        for part in desc.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k.strip()] = v.strip().strip('"')
        blocks.append({
            "btype": btype,
            "dtype": kv.get("DATATYPE", ""),
            "cname": kv.get("COMPONENT_NAME", ""),
            "payload": payload,
        })
    return preamble, blocks


def _vec_cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _vec_norm(v: Tuple[float, float, float]) -> Tuple[float, float, float]:
    ln = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if ln < 1e-12:
        return (0.0, 0.0, 1.0)
    return (v[0] / ln, v[1] / ln, v[2] / ln)


def ecrd_gts_to_cbar_plane1(
    p1: Tuple[float, float, float],
    p2: Tuple[float, float, float],
    v_gts_local_z: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    """
    Convert .gts _ECRD._VREFVEC (local Z web axis) into Nastran .mec CBAR Plane-1 vector (local Y axis):
      local_x = normalize(p2 - p1)
      local_y = normalize(local_z x local_x)
    Example: rail along +Y (0,1,0) with _VREFVEC = (0,0,1) -> local_y = (0,0,1) x (0,1,0) = (-1,0,0).
    """
    ex = _vec_norm((p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]))
    lz = _vec_norm(v_gts_local_z)
    ly = _vec_cross(lz, ex)
    if math.sqrt(ly[0] ** 2 + ly[1] ** 2 + ly[2] ** 2) < 1e-9:
        fallback = (1.0, 0.0, 0.0) if abs(ex[0]) < 0.9 else (0.0, 1.0, 0.0)
        ly = _vec_cross(fallback, ex)
    return _vec_norm(ly)


def cbar_plane1_to_ecrd_gts(
    p1: Tuple[float, float, float],
    p2: Tuple[float, float, float],
    v_cbar_plane1: Tuple[float, float, float],
) -> Tuple[float, float, float]:
    """
    Convert Nastran .mec CBAR Plane-1 vector (local Y axis) into .gts _ECRD._VREFVEC (local Z web axis):
      local_x = normalize(p2 - p1)
      local_z = normalize(local_x x local_y)
    Example: rail along +Y (0,1,0) with CBAR Plane-1 (-1,0,0) -> local_z = (0,1,0) x (-1,0,0) = (0,0,1).
    """
    ex = _vec_norm((p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]))
    ly = _vec_norm(v_cbar_plane1)
    lz = _vec_cross(ex, ly)
    if math.sqrt(lz[0] ** 2 + lz[1] ** 2 + lz[2] ** 2) < 1e-9:
        fallback = (0.0, 0.0, 1.0) if abs(ex[2]) < 0.9 else (1.0, 0.0, 0.0)
        return fallback
    return _vec_norm(lz)


# ==============================================================================
# H-SECTION & SOLID ROUND GEOMETRIC PROPERTY CALCULATOR
# ==============================================================================
def compute_h_section_props(H: float, B1: float, tw: float, tf1: float, B2: float, tf2: float) -> Dict[str, Any]:
    """Compute exact area, centroid, Iy (strong vertical bending), Iz (weak lateral), Ix (torsion), Ay, Az, and 16-double tadSize."""
    a_top = B1 * tf1
    z_top = H - 0.5 * tf1
    a_bot = B2 * tf2
    z_bot = 0.5 * tf2
    hw = max(H - tf1 - tf2, 1e-6)
    a_web = hw * tw
    z_web = tf2 + 0.5 * hw

    area = a_top + a_bot + a_web
    zc = (a_top * z_top + a_bot * z_bot + a_web * z_web) / area

    iy = (
        (B1 * (tf1 ** 3)) / 12.0 + a_top * ((z_top - zc) ** 2)
        + (B2 * (tf2 ** 3)) / 12.0 + a_bot * ((z_bot - zc) ** 2)
        + (tw * (hw ** 3)) / 12.0 + a_web * ((z_web - zc) ** 2)
    )
    iz = ((tf1 * (B1 ** 3)) + (tf2 * (B2 ** 3)) + (hw * (tw ** 3))) / 12.0
    ix = ((B1 * (tf1 ** 3)) + (B2 * (tf2 ** 3)) + (hw * (tw ** 3))) / 3.0
    ay = 0.83333333333333 * (a_top + a_bot)
    az = H * tw
    yc_half = 0.5 * max(B1, B2)
    d_stress = max(zc, H - zc)

    tad16 = (
        float(H), float(B1), float(tw), float(tf1), float(B2), float(tf2), 0.0, 0.0,
        0.0, float(zc), 0.0, float(yc_half), 0.0, 0.0, 0.0, 0.0,
    )
    vy_cord = (0.5 * B1, -0.5 * B1, -0.5 * B2, 0.5 * B2)
    vz_cord = (H - zc, H - zc, -zc, -zc)
    return {
        "nStype": 5,
        "sect_name": "H-Section",
        "area": area,
        "iy": iy,
        "iz": iz,
        "ix": ix,
        "ay": ay,
        "az": az,
        "d_stress": d_stress,
        "tad16": tad16,
        "vy_cord": vy_cord,
        "vz_cord": vz_cord,
    }


def compute_solid_round_props(diameter: Optional[float] = None, area: Optional[float] = None) -> Dict[str, Any]:
    if diameter is None and area is not None:
        diameter = math.sqrt(4.0 * float(area) / math.pi)
    d = float(diameter or 0.035682482323055424)
    r = 0.5 * d
    a = float(area) if area is not None else (math.pi * r * r)
    i_bend = math.pi * (r ** 4) / 4.0
    j_tors = math.pi * (r ** 4) / 2.0
    tad16 = (d,) + (0.0,) * 15
    return {
        "diameter": d,
        "radius": r,
        "nStype": 1,
        "sect_name": "Solid Round",
        "area": a,
        "iy": i_bend,
        "iz": i_bend,
        "ix": j_tors,
        "ay": 0.9 * a,
        "az": 0.9 * a,
        "d_stress": r,
        "tad16": tad16,
        "vy_cord": (0.0, r, 0.0, -r),
        "vz_cord": (r, 0.0, -r, 0.0),
    }


# ==============================================================================
# PARSE & INSPECT NATIVE .GTS BINARY MODEL
# ==============================================================================
def _parse_gts_structured(gts_path: str) -> Dict[str, Any]:
    """Decode all engineering entities from a .gts v370 binary file into structured Python dicts."""
    _, blocks = parse_gts_binary(gts_path)
    data_map: Dict[Tuple[str, str], bytes] = {}
    size_map: Dict[Tuple[str, str], Tuple[int, ...]] = {}
    for b in blocks:
        key = (b["dtype"], b["cname"])
        if b["btype"] == "DATAPOOL_COMPONENT_DATA":
            data_map[key] = b["payload"]
        elif b["btype"] == "DATAPOOL_COMPONENT_SIZE":
            cnt = len(b["payload"]) // 4
            size_map[key] = struct.unpack(f"<{cnt}I", b["payload"]) if cnt > 0 else ()

    def get_ints(dt: str, cn: str) -> Tuple[int, ...]:
        pay = data_map.get((dt, cn), b"")
        return struct.unpack(f"<{len(pay)//4}i", pay) if len(pay) >= 4 else ()

    def get_dbls(dt: str, cn: str) -> Tuple[float, ...]:
        pay = data_map.get((dt, cn), b"")
        return struct.unpack(f"<{len(pay)//8}d", pay) if len(pay) >= 8 else ()

    def get_strs(dt: str, cn: str, stride: int) -> List[str]:
        pay = data_map.get((dt, cn), b"")
        return [gts_decode_str(pay[i * stride : (i + 1) * stride]) for i in range(len(pay) // stride)]

    # Project
    model_type_arr = get_ints("_PROJ", "_MODELTYPE")
    model_type = model_type_arr[0] if model_type_arr else 0
    grav_dir_arr = get_ints("_PROJ", "_GRAVITY")
    grav_dir = grav_dir_arr[0] if grav_dir_arr else 1

    # Nodes
    n_keys = get_ints("_NODE", "_KEY")
    n_pos = get_dbls("_NODE", "_POSITION")
    nodes: Dict[int, Tuple[float, float, float]] = {}
    for idx, nid in enumerate(n_keys):
        nodes[nid] = (n_pos[3 * idx], n_pos[3 * idx + 1], n_pos[3 * idx + 2])

    # Elements
    e_keys = get_ints("_ELEM", "_KEY")
    e_types = get_ints("_ELEM", "_TYPE")
    e_props = get_ints("_ELEM", "_PROPERTY")
    e_nsizes = size_map.get(("_ELEM", "_NODE_IDS"), ())
    e_nflat = get_ints("_ELEM", "_NODE_IDS")
    elements: List[Dict[str, Any]] = []
    cur = 0
    for idx, eid in enumerate(e_keys):
        cnt = e_nsizes[idx] if idx < len(e_nsizes) else 0
        nids = list(e_nflat[cur : cur + cnt])
        cur += cnt
        elements.append({"eid": eid, "etype": e_types[idx], "pid": e_props[idx], "nids": nids})

    # ECRD (1D Beam local-Z orientation)
    ecrd_keys = get_ints("_ECRD", "_KEY")
    ecrd_vref = get_dbls("_ECRD", "_VREFVEC")
    ecrd_map: Dict[int, Tuple[float, float, float]] = {}
    for idx, eid in enumerate(ecrd_keys):
        if 3 * idx + 2 < len(ecrd_vref):
            ecrd_map[eid] = (ecrd_vref[3 * idx], ecrd_vref[3 * idx + 1], ecrd_vref[3 * idx + 2])

    # Materials
    m_keys = get_ints("_MATL", "_Key")
    n_mat = len(m_keys)
    m_names = get_strs("_MATL", "_Name", 128)
    m_mtypes = get_ints("_MATL", "_ModelType")
    m_E = get_dbls("_MATL", "_Data_Iso_General_PARAMETER_ElasticModulus")
    m_nu = get_dbls("_MATL", "_Data_Iso_General_PARAMETER_PoissonRatio")
    m_gam = get_dbls("_MATL", "_Data_Iso_General_PARAMETER_UnitWeightY")
    m_gams = get_dbls("_MATL", "_Data_Iso_Porous_UnitWeightS")
    m_e0 = get_dbls("_MATL", "_Data_Iso_Porous_InitVoid")
    m_k0 = get_dbls("_MATL", "_Data_Iso_General_PARAMETER_InitStress_KoInitStress")
    m_mc_c = get_dbls("_MATL", "_Data_Iso_NonLinear_Mohr_Cohesion")
    m_mc_phi = get_dbls("_MATL", "_Data_Iso_NonLinear_Mohr_FrictionalAngle")
    m_mc_psi = get_dbls("_MATL", "_Data_Iso_NonLinear_Mohr_DDilatancyAngle")
    m_mc_bpsi = get_ints("_MATL", "_Data_Iso_NonLinear_Mohr_BDilatancyAngle")

    # HSSM (Hardening Soil in GTS NX 2026)
    hs_e50 = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_E50ref") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_E50ref")
    hs_eoed = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_Eoedref") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_Eoedref")
    hs_eur = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_Eurref") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_Eurref")
    hs_pref = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_RefPressure") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_RefPressure")
    hs_m = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_PowerStress") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_PowerStress")
    hs_c = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_Chesion") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_Chesion")
    hs_phi = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_FrictionAngle") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_FrictionAngle")
    hs_psi = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_DilatancyAngle") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_DilatancyAngle")
    hs_knc = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_KNC") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_KNC")
    hs_rf = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_FailureRatio") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_FailureRatio")
    hs_ocr = get_dbls("_MATL", "_Data_Iso_NonLinear_HSSM_dOCR") or get_dbls("_MATL", "_Data_Iso_NonLinear_ModMohr_OCR")

    # UDSM (UserSupSoil)
    udsm_files = get_strs("_MATL", "_Data_Iso_NonLinear_UserSupSoil_FILE", 520)
    udsm_nmod = get_ints("_MATL", "_Data_Iso_NonLinear_UserSupSoil_NMODEL")
    udsm_p_sizes = size_map.get(("_MATL", "_Data_Iso_NonLinear_UserSupSoil_taPARAM"), ())
    udsm_m_sizes = size_map.get(("_MATL", "_Data_Iso_NonLinear_UserSupSoil_taMODEL"), ())
    udsm_m_names = get_strs("_MATL", "_Data_Iso_NonLinear_UserSupSoil_taMODEL", 128)
    udsm_p_data_raw = data_map.get(("_MATL", "_Data_Iso_NonLinear_UserSupSoil_taPARAM_DATA"), b"")
    udsm_p_name_raw = data_map.get(("_MATL", "_Data_Iso_NonLinear_UserSupSoil_taPARAM_NAME"), b"")

    total_udsm_p = sum(udsm_p_sizes)
    all_udsm_vals: List[float] = []
    all_udsm_names: List[str] = []
    if total_udsm_p > 0 and len(udsm_p_data_raw) >= total_udsm_p * 8:
        all_udsm_vals = list(struct.unpack_from(f"<{total_udsm_p}d", udsm_p_data_raw, 0))
    if total_udsm_p > 0 and len(udsm_p_name_raw) >= total_udsm_p * 128:
        all_udsm_names = [gts_decode_str(udsm_p_name_raw[k * 128 : (k + 1) * 128]) for k in range(total_udsm_p)]

    materials: List[Dict[str, Any]] = []
    p_cur = 0
    m_cur = 0
    for i in range(n_mat):
        mt = m_mtypes[i] if i < len(m_mtypes) else 0
        np_i = udsm_p_sizes[i] if i < len(udsm_p_sizes) else 0
        nm_i = udsm_m_sizes[i] if i < len(udsm_m_sizes) else 0
        u_vals = all_udsm_vals[p_cur : p_cur + np_i]
        u_names = all_udsm_names[p_cur : p_cur + np_i]
        u_models = udsm_m_names[m_cur : m_cur + nm_i]
        p_cur += np_i
        m_cur += nm_i

        m_entry: Dict[str, Any] = {
            "id": m_keys[i],
            "name": m_names[i] if i < len(m_names) else f"Material_{m_keys[i]}",
            "model_type": mt,
            "E_Pa": m_E[i] if i < len(m_E) else 30e6,
            "nu": m_nu[i] if i < len(m_nu) else 0.3,
            "gamma_N_m3": m_gam[i] if i < len(m_gam) else 19000.0,
            "gamma_sat_N_m3": m_gams[i] if i < len(m_gams) else 20000.0,
            "e0": m_e0[i] if i < len(m_e0) else 0.5,
            "k0": m_k0[i] if i < len(m_k0) else 0.5,
        }
        if mt == 3:
            bpsi = m_mc_bpsi[i] if i < len(m_mc_bpsi) else 0
            phi_v = m_mc_phi[i] if i < len(m_mc_phi) else 30.0
            m_entry.update({
                "model_label": "Mohr-Coulomb",
                "c_Pa": m_mc_c[i] if i < len(m_mc_c) else 0.0,
                "phi_deg": phi_v,
                "psi_deg": (m_mc_psi[i] if i < len(m_mc_psi) else 0.0) if bpsi else phi_v,
                "b_dilatancy": bpsi,
            })
        elif mt == 21:
            m_entry.update({
                "model_label": "Hardening Soil",
                "E50_Pa": hs_e50[i] if i < len(hs_e50) else 10e6,
                "Eoed_Pa": hs_eoed[i] if i < len(hs_eoed) else 6e6,
                "Eur_Pa": hs_eur[i] if i < len(hs_eur) else 30e6,
                "pref_Pa": hs_pref[i] if i < len(hs_pref) else 100e3,
                "m_power": hs_m[i] if i < len(hs_m) else 0.5,
                "c_Pa": hs_c[i] if i < len(hs_c) else 1000.0,
                "phi_deg": hs_phi[i] if i < len(hs_phi) else 26.0,
                "psi_deg": hs_psi[i] if i < len(hs_psi) else 0.0,
                "knc": hs_knc[i] if i < len(hs_knc) else m_entry["k0"],
                "rf": hs_rf[i] if i < len(hs_rf) else 0.9,
                "ocr": hs_ocr[i] if i < len(hs_ocr) else 1.0,
            })
        elif mt == 34:
            nmod_idx = udsm_nmod[i] if i < len(udsm_nmod) else 0
            m_entry.update({
                "model_label": "User Supplied Soil (UDSM)",
                "dll_path": udsm_files[i] if i < len(udsm_files) else "",
                "udsm_model_index_0based": nmod_idx,
                "udsm_model_name": u_models[nmod_idx] if 0 <= nmod_idx < len(u_models) else (u_models[0] if u_models else ""),
                "udsm_param_names": u_names,
                "udsm_params": u_vals,
            })
        else:
            m_entry["model_label"] = "Linear Elastic" if mt == 0 else f"ModelType_{mt}"
        materials.append(m_entry)

    # Properties
    p_keys = get_ints("_PROP", "_KEY")
    n_prop = len(p_keys)
    p_names = get_strs("_PROP", "_Name", 128)
    p_types = get_ints("_PROP", "_TYPE")
    p_s_mat = get_ints("_PROP", "_Data_t3DProp_t3DPropSolid_itrMatl")
    p_b_mat = get_ints("_PROP", "_Data_t1DProp_t1DPropBeam_itrMatl")
    p_t_mat = get_ints("_PROP", "_Data_t1DProp_t1DPropTruss_itrMatl")
    p_pl_mat = get_ints("_PROP", "_Data_t2DProp_t2DPlate_itrMatl")
    p_ps_mat = get_ints("_PROP", "_Data_t2DProp_t2DPlstrn_itrMatl")
    p_pl_thk = get_dbls("_PROP", "_Data_t2DProp_t2DPlate_tThickness_THICKNESS1")

    p_b_area = get_dbls("_PROP", "_Data_t1DProp_t1DPropBeam_dArea")
    p_b_ix = get_dbls("_PROP", "_Data_t1DProp_t1DPropBeam_dIx")
    p_b_iy = get_dbls("_PROP", "_Data_t1DProp_t1DPropBeam_dIy")
    p_b_iz = get_dbls("_PROP", "_Data_t1DProp_t1DPropBeam_dIz")
    p_b_sname = get_strs("_PROP", "_Data_t1DProp_t1DPropBeam_tPropSect_Name", 128)
    p_t_area = get_dbls("_PROP", "_Data_t1DProp_t1DPropTruss_t1DTrussTypeLE_dArea")
    p_t_const = get_dbls("_PROP", "_Data_t1DProp_t1DPropTruss_t1DTrussTypeLE_dConstant")
    p_t_sname = get_strs("_PROP", "_Data_t1DProp_t1DPropTruss_tPropSect_Name", 128)

    properties: List[Dict[str, Any]] = []
    for i in range(n_prop):
        pt = p_types[i] if i < len(p_types) else 300
        if pt == 300:
            mid = p_s_mat[i] if i < len(p_s_mat) else 1
            plabel = "3D | Solid"
        elif pt == 104:
            mid = p_b_mat[i] if i < len(p_b_mat) else 1
            plabel = "1D | Beam"
        elif pt == 111:
            mid = p_t_mat[i] if i < len(p_t_mat) else 1
            plabel = "1D | Truss"
        elif pt == 100:
            mid = p_t_mat[i] if i < len(p_t_mat) else 1
            plabel = "1D | Rod (LEGACY UNSUPPORTED IN GTS NX 2026 - USE 111 TRUSS!)"
        elif pt == 200:
            mid = p_pl_mat[i] if i < len(p_pl_mat) else 1
            plabel = "2D | Plate"
        elif pt == 202:
            mid = p_ps_mat[i] if i < len(p_ps_mat) else 1
            plabel = "2D | Plane Strain"
        else:
            mid = (p_s_mat[i] if i < len(p_s_mat) else 1) or 1
            plabel = f"Type_{pt}"

        pe: Dict[str, Any] = {
            "id": p_keys[i],
            "name": p_names[i] if i < len(p_names) else f"Prop_{p_keys[i]}",
            "type_code": pt,
            "type_label": plabel,
            "mid": mid,
        }
        if pt == 104:
            pe.update({
                "sect_name": p_b_sname[i] if i < len(p_b_sname) else "",
                "area": p_b_area[i] if i < len(p_b_area) else 0.0,
                "ix": p_b_ix[i] if i < len(p_b_ix) else 0.0,
                "iy": p_b_iy[i] if i < len(p_b_iy) else 0.0,
                "iz": p_b_iz[i] if i < len(p_b_iz) else 0.0,
            })
        elif pt in (111, 100):
            pe.update({
                "sect_name": p_t_sname[i] if i < len(p_t_sname) else "Solid Round",
                "area": p_t_area[i] if i < len(p_t_area) else 1e-3,
                "j_const": p_t_const[i] if i < len(p_t_const) else 0.0,
            })
        elif pt == 200:
            pe["thickness"] = p_pl_thk[i] if i < len(p_pl_thk) else 1.0
        properties.append(pe)

    # Mesh Sets
    ms_keys = get_ints("_MSET", "_KEY")
    ms_names = get_strs("_MSET", "_NAME", 128)
    ms_esizes = size_map.get(("_MSET", "_ELEM_IDS"), ())
    ms_eflat = get_ints("_MSET", "_ELEM_IDS")
    msets: List[Dict[str, Any]] = []
    cur = 0
    for i, mk in enumerate(ms_keys):
        cnt = ms_esizes[i] if i < len(ms_esizes) else 0
        eids = list(ms_eflat[cur : cur + cnt])
        cur += cnt
        msets.append({"id": mk, "name": ms_names[i] if i < len(ms_names) else f"MeshSet_{mk}", "eids": eids})

    # Boundary Sets & Nodal Constraints
    bs_keys = get_ints("_BSET", "_KEY")
    bs_names = get_strs("_BSET", "_NAME", 128)
    bsets = [{"id": bs_keys[i], "name": bs_names[i] if i < len(bs_names) else f"BSet_{bs_keys[i]}"} for i in range(len(bs_keys))]

    gc_keys = get_ints("_GCONS", "_KEY")
    gc_names = get_strs("_GCONS", "_NAME", 128)
    gc_bset = get_ints("_GCONS", "_BSET")
    gc_dof_raw = data_map.get(("_GCONS", "_DOF"), b"")
    gc_nsizes = size_map.get(("_GCONS", "_NODE"), ())
    gc_nflat = get_ints("_GCONS", "_NODE")
    gcons: List[Dict[str, Any]] = []
    cur = 0
    for i, gk in enumerate(gc_keys):
        cnt = gc_nsizes[i] if i < len(gc_nsizes) else 0
        nids = list(gc_nflat[cur : cur + cnt])
        cur += cnt
        dofs = list(gc_dof_raw[i * 8 : (i + 1) * 8]) if len(gc_dof_raw) >= (i + 1) * 8 else [0] * 8
        dof_str = "".join(str(d + 1) for d in range(6) if dofs[d])
        gcons.append({
            "id": gk,
            "name": gc_names[i] if i < len(gc_names) else f"BC_{gk}",
            "bset_id": gc_bset[i] if i < len(gc_bset) else 1,
            "dof_flags": dofs[:6],
            "dof_str": dof_str,
            "nids": nids,
        })

    # Load Sets, Gravity, & Nodal Forces
    ls_keys = get_ints("_LSET", "_KEY")
    ls_names = get_strs("_LSET", "_NAME", 128)
    lsets = [{"id": ls_keys[i], "name": ls_names[i] if i < len(ls_names) else f"LSet_{ls_keys[i]}"} for i in range(len(ls_keys))]

    gr_keys = get_ints("_GRVT", "_KEY")
    gr_lset = get_ints("_GRVT", "_LOADSET")
    gr_gx = get_dbls("_GRVT", "_GX")
    gr_gy = get_dbls("_GRVT", "_GY")
    gr_gz = get_dbls("_GRVT", "_GZ")
    gravs = [
        {
            "id": gr_keys[i],
            "lset_id": gr_lset[i] if i < len(gr_lset) else 1,
            "dir": (
                gr_gx[i] if i < len(gr_gx) else 0.0,
                gr_gy[i] if i < len(gr_gy) else 0.0,
                gr_gz[i] if i < len(gr_gz) else -1.0,
            ),
        }
        for i in range(len(gr_keys))
    ]

    gf_keys = get_ints("_GFORC", "_KEY")
    gf_names = get_strs("_GFORC", "_NAME", 128)
    gf_lset = get_ints("_GFORC", "_LOADSET")
    gf_fx = get_dbls("_GFORC", "_FX")
    gf_fy = get_dbls("_GFORC", "_FY")
    gf_fz = get_dbls("_GFORC", "_FZ")
    gf_nsizes = size_map.get(("_GFORC", "_TARGETNODE"), ())
    gf_nflat = get_ints("_GFORC", "_TARGETNODE")
    gforcs: List[Dict[str, Any]] = []
    cur = 0
    for i, fk in enumerate(gf_keys):
        cnt = gf_nsizes[i] if i < len(gf_nsizes) else 0
        nids = list(gf_nflat[cur : cur + cnt])
        cur += cnt
        gforcs.append({
            "id": fk,
            "name": gf_names[i] if i < len(gf_names) else f"Force_{fk}",
            "lset_id": gf_lset[i] if i < len(gf_lset) else 1,
            "fx_N": gf_fx[i] if i < len(gf_fx) else 0.0,
            "fy_N": gf_fy[i] if i < len(gf_fy) else 0.0,
            "fz_N": gf_fz[i] if i < len(gf_fz) else 0.0,
            "nids": nids,
        })

    # Stages & Stage Controls
    st_keys = get_ints("_STAG", "_KEY")
    st_names = get_strs("_STAG", "_NAME", 128)
    st_cd = get_ints("_STAG", "_CLEARDISP")
    st_cs = get_ints("_STAG", "_CLEARSTRN")
    st_srm = get_ints("_STAG", "_SRM")

    def unpack_ragged(dt: str, cn: str) -> List[List[int]]:
        szs = size_map.get((dt, cn), ())
        flt = get_ints(dt, cn)
        out_r: List[List[int]] = []
        c = 0
        for s in szs:
            out_r.append(list(flt[c : c + s]))
            c += s
        return out_r

    st_amesh = unpack_ragged("_STAG", "_AMESH")
    st_dmesh = unpack_ragged("_STAG", "_DMESH")
    st_abset = unpack_ragged("_STAG", "_ABSET")
    st_dbset = unpack_ragged("_STAG", "_DBSET")
    st_alset = unpack_ragged("_STAG", "_ALSET")
    st_dlset = unpack_ragged("_STAG", "_DLSET")

    actr_ko = get_ints("_SGTACTR", "_ACTR_NEW_ACTRGENERALTAB_NEW_bAppKoCond") or get_ints("_SGTACTR", "_ACTR_ACTRGENERALTAB_bAppKoCond")
    actr_ls = get_ints("_SGTACTR", "_ACTR_NEW_ACTRNONLINEARTAB_iLoadStep") or get_ints("_SGTACTR", "_ACTR_ACTRNONLINEARTAB_iLoadStep")
    actr_ni = get_ints("_SGTACTR", "_ACTR_NEW_ACTRNONLINEARTAB_ACTRNUMINC") or get_ints("_SGTACTR", "_ACTR_ACTRNONLINEARTAB_ACTRNUMINC")
    actr_ni_auto = get_ints("_SGTACTR", "_ACTR_NEW_ACTRNONLINEARTAB_ACTRNUMINCT") or get_ints("_SGTACTR", "_ACTR_ACTRNONLINEARTAB_ACTRNUMINCT")
    actr_ep = get_dbls("_SGTACTR", "_ACTR_NEW_ACTRNONLINEARTAB_ACTRLOADD") or get_dbls("_SGTACTR", "_ACTR_ACTRNONLINEARTAB_ACTRLOADD")
    actr_ew = get_dbls("_SGTACTR", "_ACTR_NEW_ACTRNONLINEARTAB_ACTRWORKD") or get_dbls("_SGTACTR", "_ACTR_ACTRNONLINEARTAB_ACTRWORKD")
    octr_stp = get_ints("_SGTOCTR", "_OCTRL_OCTRLTAB_RESULTSTP")

    stages: List[Dict[str, Any]] = []
    for i, sk in enumerate(st_keys):
        ls_mode = actr_ls[i] if i < len(actr_ls) else 0
        ninc_v = (actr_ni[i] if i < len(actr_ni) else 10) if ls_mode == 1 else (actr_ni_auto[i] if i < len(actr_ni_auto) else 25)
        stages.append({
            "id": sk,
            "name": st_names[i] if i < len(st_names) else f"Stage_{sk}",
            "clear_disp": bool(st_cd[i]) if i < len(st_cd) else False,
            "clear_strain": bool(st_cs[i]) if i < len(st_cs) else False,
            "srm": bool(st_srm[i]) if i < len(st_srm) else False,
            "k0_cond": bool(actr_ko[i]) if i < len(actr_ko) else (i == 0),
            "load_step_mode": "user_defined" if ls_mode == 1 else "auto",
            "ninc": max(int(ninc_v), 1),
            "eps_force": actr_ep[i] if i < len(actr_ep) else 0.005,
            "eps_work": actr_ew[i] if i < len(actr_ew) else 1e-4,
            "result_step": "all_steps" if (i < len(octr_stp) and octr_stp[i] == 1) else "last_step",
            "amesh": st_amesh[i] if i < len(st_amesh) else [],
            "dmesh": st_dmesh[i] if i < len(st_dmesh) else [],
            "abset": st_abset[i] if i < len(st_abset) else [],
            "dbset": st_dbset[i] if i < len(st_dbset) else [],
            "alset": st_alset[i] if i < len(st_alset) else [],
            "dlset": st_dlset[i] if i < len(st_dlset) else [],
        })

    return {
        "gts_path": gts_path,
        "model_type": "3D" if model_type == 0 else f"2D/Axisym (code={model_type})",
        "gravity_code": grav_dir,
        "nodes": nodes,
        "elements": elements,
        "ecrd_map": ecrd_map,
        "materials": materials,
        "properties": properties,
        "msets": msets,
        "bsets": bsets,
        "gcons": gcons,
        "lsets": lsets,
        "gravs": gravs,
        "gforcs": gforcs,
        "stages": stages,
    }


def inspect_gts_project(gts_path: str) -> Dict[str, Any]:
    """Return a clean, diagnostic-rich summary of any binary .gts v370 project file."""
    parsed = _parse_gts_structured(gts_path)
    warnings: List[str] = []

    # Check properties for legacy _TYPE = 100 Rod
    for p in parsed["properties"]:
        if p["type_code"] == 100:
            warnings.append(
                f"Property {p['id']} ({p['name']}): Uses legacy _TYPE=100 (Rod), which triggers '[Error] Failed to generate Property Data' in GTS NX 2026! Change to _TYPE=111 (1D | Truss)."
            )

    # Check Hardening Soil materials for template defaults, K0nc >= 1, Eoed > 1.5*E50, and GUI >31-char names
    for m in parsed["materials"]:
        if len(m["name"]) > 31:
            warnings.append(
                f"Material {m['id']} ({m['name']}): Name length ({len(m['name'])} chars) exceeds GTS NX GUI 31-character limit ('The length of name is too long')."
            )
        if m["model_type"] == 21:
            if abs(m["E50_Pa"] - 10e6) < 1.0 and abs(m["Eoed_Pa"] - 6e6) < 1.0 and abs(m["Eur_Pa"] - 30e6) < 1.0:
                warnings.append(
                    f"Material {m['id']} ({m['name']}): Hardening Soil has GTS NX template defaults (E50=10 MPa, Eoed=6 MPa, Eur=30 MPa, phi=26 deg). Populate _Data_Iso_NonLinear_HSSM_* fields in .gts!"
                )
            if m.get("knc", 0.5) >= 0.995:
                warnings.append(
                    f"Material {m['id']} ({m['name']}): Hardening Soil has K0nc={m.get('knc')} >= 1.0, which creates a singular cap aspect ratio (1 - K0nc = 0) and causes 'NUMERICAL INSTABILITY DETECTED DURING ELEMENT COMPUTATIONS' (ERROR [2103])! Set K0nc = 1 - sin(phi)."
                )
            if m.get("Eoed_Pa", 0.0) > 1.5 * m.get("E50_Pa", 1.0):
                warnings.append(
                    f"Material {m['id']} ({m['name']}): Hardening Soil has Eoed ({m['Eoed_Pa']/1e6:.2f} MPa) > 1.5 * E50 ({m['E50_Pa']/1e6:.2f} MPa), which triggers 'ERROR [1054]: PARAMETER OF HS/HSS, EOEDREF MAY BE TOO LARGE'. Keep Eoed <= 1.25 * E50 (use POP/OCR to suppress cap yielding)."
                )
        elif m["model_type"] == 34 and m.get("dll_path") and not os.path.exists(m["dll_path"]):
            warnings.append(
                f"Material {m['id']} ({m['name']}): UDSM DLL file not found at '{m['dll_path']}'."
            )

    # Check Stage ClearDisp before unloading & All Steps output bloat
    stages = parsed["stages"]
    for idx in range(len(stages) - 1):
        if stages[idx]["alset"] and stages[idx + 1]["dlset"] and stages[idx]["clear_disp"]:
            warnings.append(
                f"Stage {stages[idx]['id']} ({stages[idx]['name']}): Clear Displacement is ON immediately before unloading Stage {stages[idx+1]['id']} ({stages[idx+1]['name']}). In GTS NX, ClearDisp resets Uz=0 at LOAD=1.000 of Stage {stages[idx]['id']}, turning unloading permanent settlement into upward rebound (+Uz)!"
            )
    if len(parsed["elements"]) > 3000 and any(s["result_step"] == "all_steps" and s["ninc"] >= 20 for s in stages):
        warnings.append(
            "Output Control: 'Result Step = All Steps' is active with >=20 increments on a 3D mesh, which can generate multi-GB .nfxp files. Prefer 'Last Step' (RESULTSTP = 0)."
        )

    from collections import Counter
    etype_names = {2: "LINE_2", 3: "LINE_3", 4: "TRIA3", 5: "TRIA6", 6: "QUAD4", 7: "QUAD8", 8: "TETRA4", 9: "TETRA10", 12: "PRISM6", 13: "PRISM15", 14: "HEXA8", 15: "HEXA20"}
    ecnts = Counter(etype_names.get(e["etype"], f"CODE_{e['etype']}") for e in parsed["elements"])

    return {
        "gts_path": gts_path,
        "file_size_mb": round(os.path.getsize(gts_path) / (1024 * 1024), 2),
        "model_type": parsed["model_type"],
        "nodes_count": len(parsed["nodes"]),
        "elements_count": len(parsed["elements"]),
        "element_counts_by_type": dict(ecnts),
        "beam_ecrd_orientations_count": len(parsed["ecrd_map"]),
        "materials": parsed["materials"],
        "properties": parsed["properties"],
        "mesh_sets": [{"id": m["id"], "name": m["name"], "elements_count": len(m["eids"])} for m in parsed["msets"]],
        "boundary_sets": parsed["bsets"],
        "boundary_constraints": [
            {"id": g["id"], "name": g["name"], "bset_id": g["bset_id"], "dof": g["dof_str"], "nodes_count": len(g["nids"])}
            for g in parsed["gcons"]
        ],
        "load_sets": parsed["lsets"],
        "gravity_loads": parsed["gravs"],
        "nodal_force_groups": [
            {"id": f["id"], "name": f["name"], "lset_id": f["lset_id"], "fx_N": f["fx_N"], "fy_N": f["fy_N"], "fz_N": f["fz_N"], "nodes_count": len(f["nids"])}
            for f in parsed["gforcs"]
        ],
        "construction_stages": stages,
        "diagnostics_warnings": warnings,
    }


def _nas_flt(v: float) -> str:
    """Format a float for Nastran/Midas .mec free-field cards, ALWAYS including a decimal point '.'
    so Nastran never mistakes a float (like CBAR X1 = -1.0) for an integer node ID (G0 = -1)!"""
    fv = float(v)
    if fv == 0.0:
        return "0."
    s = f"{fv:.8g}"
    if "." not in s:
        if "e" in s:
            s = s.replace("e", ".e", 1)
        elif "E" in s:
            s = s.replace("E", ".E", 1)
        else:
            s = s + "."
    return s


# ==============================================================================
# DIRECT .GTS -> .MEC HEADLESS COMPILER
# ==============================================================================
def compile_gts_to_mec(gts_path: str, output_mec_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Compile any native Midas GTS NX binary project (.gts v370) directly into a solver-ready
    Nastran/Midas .mec deck without opening the GTS NX GUI.
    Strictly enforces 9-field Nastran trailing commas on multi-line cards (CHEXA, CPENTA, GRAV, MATSU).
    """
    parsed = _parse_gts_structured(gts_path)
    if not output_mec_path or not output_mec_path.strip():
        output_mec_path = os.path.splitext(gts_path)[0] + ".mec"

    nodes = parsed["nodes"]
    elements = parsed["elements"]
    ecrd_map = parsed["ecrd_map"]
    materials = parsed["materials"]
    properties = {p["id"]: p for p in parsed["properties"]}
    msets = parsed["msets"]
    bsets = parsed["bsets"]
    gcons = parsed["gcons"]
    lsets = parsed["lsets"]
    gravs = parsed["gravs"]
    gforcs = parsed["gforcs"]
    stages = parsed["stages"]

    g_acc = 9.80665
    lines: List[str] = ["$$-------------------------------------------------------$$\n", "$$      midas GTS NX Data File\n", "$$-------------------------------------------------------$$\n\n"]

    # 1. Mesh Sets (SET cards MUST appear at top of .mec before SUBCASEs!)
    all_mset_ids = [ms["id"] for ms in msets if ms["eids"]]
    for ms in msets:
        if not ms["eids"]:
            continue
        lines.append(f"$$ Mesh Set [ID:{ms['id']}] <{ms['name']}>\n")
        eids_sorted = sorted(ms["eids"])
        tokens: List[str] = []
        k = 0
        while k < len(eids_sorted):
            start_e = eids_sorted[k]
            end_e = start_e
            while k + 1 < len(eids_sorted) and eids_sorted[k + 1] == end_e + 1:
                k += 1
                end_e = eids_sorted[k]
            if end_e - start_e >= 2:
                tokens.append(f"{start_e} THRU {end_e}")
            elif end_e > start_e:
                tokens.extend([str(start_e), str(end_e)])
            else:
                tokens.append(str(start_e))
            k += 1
        lines.append(f"SET {ms['id']} = " + ", ".join(tokens) + "\n")
    lines.append("\n")

    # EXTFILE declarations for any UDSM (MATSU) DLLs
    dll_to_extid: Dict[str, int] = {}
    for m in materials:
        if m["model_type"] == 34 and m.get("dll_path"):
            dp = m["dll_path"]
            if dp not in dll_to_extid:
                dll_to_extid[dp] = len(dll_to_extid) + 1
                lines.append(f"EXTFILE {dll_to_extid[dp]} = {dp}\n")

    lines.append(f"\nTITLE = {os.path.splitext(os.path.basename(gts_path))[0]}\n\n")

    # Track cumulative active BSETs and LSETs across stages
    active_bsets: List[int] = []
    active_lsets: List[int] = []
    stage_spcadd_ids: List[Tuple[int, List[int]]] = []
    stage_loadadd_ids: List[Tuple[int, List[int]]] = []
    base_spc_sid = max([b["id"] for b in bsets] + [10]) + 10
    base_load_sid = max([l["id"] for l in lsets] + [10]) + 10

    for idx_s, st in enumerate(stages):
        sc_id = idx_s + 1
        for b_id in st["abset"]:
            if b_id not in active_bsets:
                active_bsets.append(b_id)
        for b_id in st["dbset"]:
            if b_id in active_bsets:
                active_bsets.remove(b_id)

        for l_id in st["alset"]:
            if l_id not in active_lsets:
                active_lsets.append(l_id)
        for l_id in st["dlset"]:
            if l_id in active_lsets:
                active_lsets.remove(l_id)

        spc_combo_id = base_spc_sid + sc_id
        load_combo_id = base_load_sid + sc_id
        stage_spcadd_ids.append((spc_combo_id, list(active_bsets)))
        stage_loadadd_ids.append((load_combo_id, list(active_lsets)))

        lines.append(f"SUBCASE {sc_id}\n")
        lines.append("  SOL 106\n")
        lines.append(f"  LABEL = {st['name']}\n")
        if active_lsets:
            lines.append(f"  LOAD = {load_combo_id}\n")
        if active_bsets:
            lines.append(f"  SPC = {spc_combo_id}\n")
        lines.append(f"  NLPARM = {sc_id}\n")
        lines.append(f"  STGCONF = {sc_id}\n")
        lines.append(f"  GEOPARM = {sc_id}\n")
        if sc_id > 1:
            lines.append(f"  USE(STAGE) = {sc_id - 1}\n")
        lines.append("  DISPLACEMENT(PLOT, TRP) = ALL\n")
        lines.append("  SPCFORCES(PLOT) = ALL\n")
        lines.append("  FORCE(PLOT, CORNER) = ALL\n")
        lines.append("  STRESS(PLOT, CORNER) = ALL\n")
        lines.append("  STRAIN(PLOT, CORNER) = ALL\n")
        lines.append("  NLOUTPUT(PLOT, CORNER) = ALL\n")

    lines.append("\nBEGIN BULK\n")
    lines.append("PARAM, AUTOSPC, YES\n")
    lines.append("PARAM, K6ROT, 100.\n")
    lines.append("PARAM, MAXRATIO, 1e+08\n")
    lines.append("PARAM, UNITS, M, N\n\n")

    # 2. Stage Configurations (ELADD, ELDEACT for inactive Stage-1 sets, ELDEL, STGCONF — exact 8 commas per line!)
    def _emit_paired_id_card(card_nm: str, cid: int, id_list: List[int]) -> None:
        # First line has 3 pairs: CARD, cid, , m1, , m2, , m3,  (8 commas!)
        first = id_list[:3]
        f_fields = [card_nm.ljust(7), str(cid)]
        for x in first:
            f_fields.extend(["", str(x)])
        while len(f_fields) < 9:
            f_fields.append("")
        lines.append(", ".join(f_fields) + "\n")
        idx_c = 3
        while idx_c < len(id_list):
            sub = id_list[idx_c : idx_c + 4]
            c_fields = ["       "]
            for j_s, x in enumerate(sub):
                if j_s == 0:
                    c_fields.append(str(x))
                else:
                    c_fields.extend(["", str(x)])
            while len(c_fields) < 9:
                c_fields.append("")
            lines.append(", ".join(c_fields) + "\n")
            idx_c += 4

    stage1_active = set(stages[0]["amesh"]) if stages else set(all_mset_ids)
    stage1_inactive = [m_id for m_id in all_mset_ids if m_id not in stage1_active]

    for idx_s, st in enumerate(stages):
        sc_id = idx_s + 1
        ea_id = str(sc_id) if st["amesh"] else ""
        ed_id = str(sc_id) if st["dmesh"] else ""
        deact_id = "1" if (idx_s == 0 and stage1_inactive) else ""
        if st["amesh"]:
            _emit_paired_id_card("ELADD", sc_id, st["amesh"])
        if idx_s == 0 and stage1_inactive:
            # ELDEACT lists inactive mesh sets directly in fields 3..8
            inact_f = ["ELDEACT", "1", ""] + [str(x) for x in stage1_inactive[:6]]
            while len(inact_f) < 9:
                inact_f.append("")
            lines.append(", ".join(inact_f) + "\n")
            for k_in in range(6, len(stage1_inactive), 8):
                cf = ["       "] + [str(x) for x in stage1_inactive[k_in : k_in + 8]]
                while len(cf) < 9:
                    cf.append("")
                lines.append(", ".join(cf) + "\n")
        if st["dmesh"]:
            _emit_paired_id_card("ELDEL", sc_id, st["dmesh"])
        lines.append(f"STGCONF, {sc_id}, {ea_id}, {ed_id}, , {deact_id}, , , \n")
        lines.append("       , , , , , , , , \n")

    # 3. NLPARM & GEOPARM per stage (exact GTS NX 2026 9-field layout!)
    for idx_s, st in enumerate(stages):
        sc_id = idx_s + 1
        inter_flag = "YES" if st["result_step"] == "all_steps" else "NO"
        ep = st["eps_force"]
        ew = st["eps_work"]
        lines.append(f"NLPARM , {sc_id}, {st['ninc']}, , ITER, 1, , PW, {inter_flag}\n")
        lines.append(f"       , , {ep:.6g}, {ew:.6g}, , , -4, 0.01, 0.5\n")
        lines.append("       , , , , , , , , \n")

        clr_flag = ""
        if st["clear_disp"] and st["clear_strain"]:
            clr_flag = "UE"
        elif st["clear_disp"]:
            clr_flag = "U"
        elif st["clear_strain"]:
            clr_flag = "E"
        ko_yes = "YES" if st["k0_cond"] else "NO"
        spc_c_id = stage_spcadd_ids[idx_s][0] if stage_spcadd_ids[idx_s][1] else ""
        lines.append(f"GEOPARM, {sc_id}, Z, {g_acc}, , 1000., , , \n")
        lines.append(f"       , , {clr_flag}, YES, , , , , \n")
        lines.append(f"       , 0., {ko_yes}, NO, {spc_c_id}, , , , NO\n")
        lines.append("       , 0.6, 4181.3, 2.22, 334000., 293.15, , , \n")
        lines.append("       , 1., 1., , , , , , \n")

    lines.append("CORD2R , 1, , 0., 0., 0., 0., 0., 1.\n")
    lines.append("       , 1., 0., 0., , , , , \n")

    # 4. Materials (MAT1, MATEP2H, MATGN HSOIL, MATSU, MATGEO — exact 8 commas per line!)
    for m in materials:
        mid = m["id"]
        mt = m["model_type"]
        rho_dry = m["gamma_N_m3"] / g_acc
        rho_sat = m["gamma_sat_N_m3"] / g_acc
        e_mod = m.get("Eur_Pa", m["E_Pa"]) if mt == 21 else m["E_Pa"]
        nu_v = m["nu"]
        k0_v = m["k0"]

        lines.append(f"$$ Name of Material [ID:{mid}] <{m['name']}>\n")
        lines.append(f"$$ Type of Material <{m['model_label']}>\n")
        lines.append(f"MAT1   , {mid}, {_nas_flt(e_mod)}, , {_nas_flt(nu_v)}, {_nas_flt(rho_dry)}, 1.e-06, , \n")
        lines.append("       , , , , , , , 0., 0.\n")

        if mt == 3:
            c_v = m["c_Pa"]
            phi_v = m["phi_deg"]
            psi_v = m["psi_deg"]
            lines.append(f"MATEP2H, {mid}, MOHR, ISOTROP, , , , , \n")
            lines.append(f"       , PERFECT, {_nas_flt(phi_v)}, PERFECT, {_nas_flt(c_v)}, PERFECT, {_nas_flt(psi_v)}, ,\n")
            lines.append("       , 0, , , , 0., 0., ,\n")
        elif mt == 21:
            lines.append(f"MATGN  , {mid}, HSOIL, , , , , , \n")
            lines.append(
                f"       , {_nas_flt(m['E50_Pa'])}, {_nas_flt(m['Eoed_Pa'])}, {_nas_flt(m['Eur_Pa'])}, {_nas_flt(m['pref_Pa'])}, "
                f"{_nas_flt(m['m_power'])}, {_nas_flt(m['pref_Pa'])}, {_nas_flt(m['knc'])}, {_nas_flt(m['ocr'])}\n"
            )
            lines.append(
                f"       , {_nas_flt(m['c_Pa'])}, {_nas_flt(m['phi_deg'])}, {_nas_flt(m['psi_deg'])}, 0., , {_nas_flt(m['rf'])}, 0., 0.\n"
            )
            lines.append("       , 0, 0., 0., 0., 0., 0, , \n")
        elif mt == 34:
            ext_id = dll_to_extid.get(m.get("dll_path", ""), 1)
            u_pars = m.get("udsm_params", [])
            lines.append(f"MATSU  , {mid}, {ext_id}, , , , , , \n")
            lines.append("       , 1, , , , , , , \n")
            for k_u in range(0, len(u_pars), 8):
                chunk_u = u_pars[k_u : k_u + 8]
                f_u = ["       "] + [_nas_flt(v) for v in chunk_u]
                while len(f_u) < 9:
                    f_u.append("")
                lines.append(", ".join(f_u) + "\n")

        lines.append(f"MATGEO , {mid}, , {_nas_flt(rho_sat)}, {_nas_flt(m['e0'])}, , YES, , \n")
        lines.append("       , , , , , , , , \n")
        lines.append(f"       , , {_nas_flt(k0_v)}, {_nas_flt(k0_v)}, {_nas_flt(k0_v)}, , , , \n")
        lines.append("       , NO, , , , , , 0., 0.\n")

    # 5. Properties (PSOLID, PBAR with I1=Iz & I2=Iy, PROD, PSHELL)
    for pid, p in sorted(properties.items()):
        pt = p["type_code"]
        mid = p["mid"]
        lines.append(f"$$ Name of Property [ID:{pid}] <{p['name']}>\n")
        if pt == 300:
            lines.append(f"PSOLID , {pid}, {mid}, 1, , , , , \n")
        elif pt == 104:
            lines.append(f"PBAR   , {pid}, {mid}, {_nas_flt(p['area'])}, {_nas_flt(p['iz'])}, {_nas_flt(p['iy'])}, {_nas_flt(p['ix'])}, , \n")
            lines.append("       , , , , , , , , \n")
            lines.append("       , , , , , , , , \n")
        elif pt in (111, 100):
            lines.append(f"PROD   , {pid}, {mid}, {_nas_flt(p['area'])}, {_nas_flt(p.get('j_const', 0.0))}, 0., 0., , 0.\n")
            lines.append("       , , , , , , , , \n")
        elif pt == 200:
            lines.append(f"PSHELL , {pid}, {mid}, {_nas_flt(p.get('thickness', 1.0))}, {mid}, , {mid}, , \n")
        elif pt == 202:
            lines.append(f"PSHELL , {pid}, {mid}, 1.0, , , , , \n")

    # 6. Nodes (GRID — 8 commas per line, floats ALWAYS with decimal point!)
    for nid, (x, y, z) in sorted(nodes.items()):
        lines.append(f"GRID   , {nid}, , {_nas_flt(x)}, {_nas_flt(y)}, {_nas_flt(z)}, 0, , \n")

    # 7. Elements (exact 8 commas = 9 fields per line!)
    for el in elements:
        eid = el["eid"]
        et = el["etype"]
        pid = el["pid"]
        nids = el["nids"]
        p_info = properties.get(pid, {"type_code": 300})
        pt_code = p_info["type_code"]

        if et == 14 and len(nids) == 8:
            lines.append(f"CHEXA  , {eid}, {pid}, {nids[0]}, {nids[1]}, {nids[2]}, {nids[3]}, {nids[4]}, {nids[5]}\n")
            lines.append(f"       , {nids[6]}, {nids[7]}, , , , , , \n")
        elif et == 12 and len(nids) == 6:
            lines.append(f"CPENTA , {eid}, {pid}, {nids[0]}, {nids[1]}, {nids[2]}, {nids[3]}, {nids[4]}, {nids[5]}\n")
        elif et == 8 and len(nids) == 4:
            lines.append(f"CTETRA , {eid}, {pid}, {nids[0]}, {nids[1]}, {nids[2]}, {nids[3]}, , \n")
        elif et == 2 and len(nids) == 2:
            if pt_code == 104:
                p1 = nodes.get(nids[0], (0.0, 0.0, 0.0))
                p2 = nodes.get(nids[1], (0.0, 1.0, 0.0))
                v_gts = ecrd_map.get(eid, (0.0, 0.0, 1.0))
                vx, vy, vz = ecrd_gts_to_cbar_plane1(p1, p2, v_gts)
                lines.append(f"CBAR   , {eid}, {pid}, {nids[0]}, {nids[1]}, {_nas_flt(vx)}, {_nas_flt(vy)}, {_nas_flt(vz)}, \n")
                lines.append("       , , , , , , , , \n")
                lines.append("       , , , , , , , , NO\n")
            else:
                lines.append(f"CROD   , {eid}, {pid}, {nids[0]}, {nids[1]}, , , , \n")
                lines.append("       , , , , , , , , \n")
        elif et == 6 and len(nids) == 4:
            mcid = "1" if pt_code == 202 else ""  # plane-strain elements need MCID = 1
            lines.append(f"CQUAD4 , {eid}, {pid}, {nids[0]}, {nids[1]}, {nids[2]}, {nids[3]}, {mcid}, \n")
        elif et == 4 and len(nids) == 3:
            lines.append(f"CTRIA3 , {eid}, {pid}, {nids[0]}, {nids[1]}, {nids[2]}, 1, , \n")

    # 8. Boundary Conditions (SPC1 + SPCADD — 8 commas per line)
    for gc in gcons:
        if not gc["nids"] or not gc["dof_str"]:
            continue
        bset_id = gc["bset_id"]
        for nid_s in sorted(gc["nids"]):
            lines.append(f"SPC1   , {bset_id}, {gc['dof_str']}, {nid_s}, , , , , \n")

    for spc_combo_id, b_list in stage_spcadd_ids:
        if b_list:
            sf = ["SPCADD ", str(spc_combo_id)] + [str(x) for x in b_list[:7]]
            while len(sf) < 9:
                sf.append("")
            lines.append(", ".join(sf) + "\n")
            # More than 7 active boundary sets: carry the rest on continuation lines (8 per line)
            for k_b in range(7, len(b_list), 8):
                cf = ["       "] + [str(x) for x in b_list[k_b : k_b + 8]]
                while len(cf) < 9:
                    cf.append("")
                lines.append(", ".join(cf) + "\n")

    # 9. Loads (GRAV, FORCE, LOAD combinations — 8 commas per line)
    for gr in gravs:
        dx, dy, dz = gr["dir"]
        lines.append(f"GRAV   , {gr['lset_id']}, 0, 1., {_nas_flt(dx * g_acc)}, {_nas_flt(dy * g_acc)}, {_nas_flt(dz * g_acc)}, , \n")
        lines.append("       , , , , , , , , YES\n")

    for gf in gforcs:
        for nid in gf["nids"]:
            lines.append(
                f"FORCE  , {gf['lset_id']}, {nid}, 0, 1.0, {_nas_flt(gf['fx_N'])}, {_nas_flt(gf['fy_N'])}, {_nas_flt(gf['fz_N'])}, \n"
            )

    for load_combo_id, l_list in stage_loadadd_ids:
        if l_list:
            lf = ["LOAD   ", str(load_combo_id), "1."]
            for lid in l_list[:3]:
                lf.extend(["1.", str(lid)])
            while len(lf) < 9:
                lf.append("")
            lines.append(", ".join(lf) + "\n")
            for k_l in range(3, len(l_list), 4):
                cf = ["       "]
                for lid in l_list[k_l : k_l + 4]:
                    cf.extend(["1.", str(lid)])
                while len(cf) < 9:
                    cf.append("")
                lines.append(", ".join(cf) + "\n")

    lines.append("ENDDATA\n")

    os.makedirs(os.path.dirname(os.path.abspath(output_mec_path)), exist_ok=True)
    with open(output_mec_path, "w", encoding="utf-8") as f:
        f.writelines(lines)

    return {
        "status": "success",
        "source_gts_path": gts_path,
        "output_mec_path": output_mec_path,
        "lines_written": len(lines),
        "nodes_count": len(nodes),
        "elements_count": len(elements),
        "stages_count": len(stages),
    }


# ==============================================================================
# PARAMETRIC 3D GTS NX MODEL BUILDER (.GTS v370 + .MEC)
# ==============================================================================
def build_3d_gts_and_mec_model(
    output_gts_path: str,
    title: str = "3D_Geotechnical_Model",
    x_coords: Optional[List[float]] = None,
    y_coords: Optional[List[float]] = None,
    z_base: float = -10.0,
    soil_layers: Optional[List[Dict[str, Any]]] = None,
    sloped_embankment: Optional[Dict[str, Any]] = None,
    blocks_3d: Optional[List[Dict[str, Any]]] = None,
    beams_1d: Optional[List[Dict[str, Any]]] = None,
    trusses_1d: Optional[List[Dict[str, Any]]] = None,
    materials_spec: Optional[List[Dict[str, Any]]] = None,
    surcharges: Optional[List[Dict[str, Any]]] = None,
    point_loads: Optional[List[Dict[str, Any]]] = None,
    stages_spec: Optional[List[Dict[str, Any]]] = None,
    template_gts_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Generate BOTH a native 3D Midas GTS NX project (.gts v370) AND a companion solver-ready .mec deck
    using the canonical GTS NX 2026 conventions (split Model_Boundary & Structural_Supports, 1D Beam H-Section
    with upright local-Z _ECRD, 1D Truss _TYPE=111 Solid Round, Hardening Soil _HSSM_*, UDSM MATSU,
    ClearDisp=[ON, ON, OFF, OFF], and Last Step output control).
    """
    if not output_gts_path.lower().endswith(".gts"):
        output_gts_path = os.path.splitext(output_gts_path)[0] + ".gts"
    output_mec_path = os.path.splitext(output_gts_path)[0] + ".mec"

    if not template_gts_path:
        template_gts_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "template_base.gts")
    preamble, tpl_blocks = parse_gts_binary(template_gts_path)

    X = sorted(set(float(v) for v in (x_coords or [0.0, 1.0, 2.0, 4.0, 7.0, 10.0])))
    Y = sorted(set(float(v) for v in (y_coords or [0.0, 2.0, 4.0, 6.0, 8.0, 10.0])))
    nx, ny = len(X), len(Y)

    # Default materials if not provided
    mats_in = materials_spec or [
        {"id": 1, "name": "1_Foundation_Sand_HS", "model": "hardening_soil", "E50": 35e6, "Eoed": 35e6, "Eur": 105e6, "nu": 0.25, "gamma": 20e3, "c": 1e3, "phi": 33.0, "psi": 3.0, "k0": 0.46},
        {"id": 2, "name": "2_Subgrade_MC", "model": "mohr_coulomb", "E": 15e6, "nu": 0.30, "gamma": 18.5e3, "c": 5e3, "phi": 26.0, "psi": 0.0, "k0": 0.56},
    ]
    layers_in = soil_layers or [
        {"name": "1_Foundation_Sand", "mat_id": 1, "z_tops": [-5.0, 0.0]},
        {"name": "2_Subgrade", "mat_id": 2, "z_tops": [1.5, 3.0]},
    ]

    # Build Z grid & continuum soil layers
    z_levels = [float(z_base)]
    iz_props: List[Tuple[str, int, int]] = []  # (name, mat_id, prop_id)
    props_list: List[Dict[str, Any]] = []
    palette = [
        (245, 158, 11), (16, 185, 129), (56, 189, 248), (180, 130, 90),
        (148, 163, 184), (167, 139, 250), (226, 232, 240), (239, 68, 68), (251, 191, 36),
    ]

    for lyr in layers_in:
        pid = len(props_list) + 1
        pname = lyr.get("name", f"Layer_{pid}")
        mid = int(lyr.get("mat_id", 1))
        props_list.append({"id": pid, "name": pname, "type": 300, "mat": mid, "color": palette[(pid - 1) % len(palette)], "is_super": False})
        for zt in lyr["z_tops"]:
            z_levels.append(float(zt))
            iz_props.append((pname, mid, pid))

    node_map: Dict[Tuple[int, int, int], int] = {}
    nodes: List[Tuple[int, float, float, float]] = []

    def get_node(ix: int, iy: int, iz: int) -> int:
        k = (ix, iy, iz)
        nid = node_map.get(k)
        if nid is None:
            nid = len(nodes) + 1
            node_map[k] = nid
            nodes.append((nid, X[ix], Y[iy], z_levels[iz]))
        return nid

    elements: List[Tuple[int, int, int, List[int]]] = []  # (eid, gts_etype, pid, nids)

    # Full-width continuum layers
    n_soil_iz = len(iz_props)
    for iz in range(n_soil_iz):
        _, _, pid = iz_props[iz]
        for iy in range(ny - 1):
            for ix in range(nx - 1):
                nids = [
                    get_node(ix, iy, iz), get_node(ix + 1, iy, iz),
                    get_node(ix + 1, iy + 1, iz), get_node(ix, iy + 1, iz),
                    get_node(ix, iy, iz + 1), get_node(ix + 1, iy, iz + 1),
                    get_node(ix + 1, iy + 1, iz + 1), get_node(ix, iy + 1, iz + 1),
                ]
                elements.append((len(elements) + 1, 14, pid, nids))

    # Optional sloped embankment / ballast layer (HEXA core + 6-node PRISM sloped shoulder)
    if sloped_embankment:
        emb_pid = len(props_list) + 1
        emb_name = sloped_embankment.get("name", f"{emb_pid}_Sloped_Embankment")
        emb_mid = int(sloped_embankment.get("mat_id", 1))
        props_list.append({
            "id": emb_pid,
            "name": emb_name,
            "type": 300,
            "mat": emb_mid,
            "color": palette[(emb_pid - 1) % len(palette)],
            "is_super": bool(sloped_embankment.get("is_superstructure", False)),
        })
        iz_b = len(z_levels) - 1
        z_levels.append(float(sloped_embankment["z_top"]))
        x_crest = float(sloped_embankment["x_crest"])
        ix_crest = min(range(nx), key=lambda j: abs(X[j] - x_crest))
        for iy in range(ny - 1):
            for ix in range(ix_crest):
                nids = [
                    get_node(ix, iy, iz_b), get_node(ix + 1, iy, iz_b),
                    get_node(ix + 1, iy + 1, iz_b), get_node(ix, iy + 1, iz_b),
                    get_node(ix, iy, iz_b + 1), get_node(ix + 1, iy, iz_b + 1),
                    get_node(ix + 1, iy + 1, iz_b + 1), get_node(ix, iy + 1, iz_b + 1),
                ]
                elements.append((len(elements) + 1, 14, emb_pid, nids))
            if ix_crest < nx - 1:
                p_nids = [
                    get_node(ix_crest, iy, iz_b), get_node(ix_crest, iy, iz_b + 1), get_node(ix_crest + 1, iy, iz_b),
                    get_node(ix_crest, iy + 1, iz_b), get_node(ix_crest, iy + 1, iz_b + 1), get_node(ix_crest + 1, iy + 1, iz_b),
                ]
                elements.append((len(elements) + 1, 12, emb_pid, p_nids))

    # Optional discrete 3D blocks (e.g. sleepers, footings, caps)
    for blk in (blocks_3d or []):
        b_pid = len(props_list) + 1
        b_name = blk.get("name", f"{b_pid}_Structural_Blocks")
        b_mid = int(blk.get("mat_id", 1))
        props_list.append({
            "id": b_pid,
            "name": b_name,
            "type": 300,
            "mat": b_mid,
            "color": palette[(b_pid - 1) % len(palette)],
            "is_super": bool(blk.get("is_superstructure", True)),
        })
        iz_blk = len(z_levels) - 1
        z_levels.append(float(blk["z_top"]))
        x_min_b = float(blk.get("x_min", X[0]))
        x_max_b = float(blk.get("x_max", X[-1]))
        y_ranges = blk.get("y_ranges", [[Y[0], Y[-1]]])
        for iy in range(ny - 1):
            ym = 0.5 * (Y[iy] + Y[iy + 1])
            if any(yr[0] - 1e-5 <= ym <= yr[1] + 1e-5 for yr in y_ranges):
                for ix in range(nx - 1):
                    xm = 0.5 * (X[ix] + X[ix + 1])
                    if x_min_b - 1e-5 <= xm <= x_max_b + 1e-5:
                        nids = [
                            get_node(ix, iy, iz_blk), get_node(ix + 1, iy, iz_blk),
                            get_node(ix + 1, iy + 1, iz_blk), get_node(ix, iy + 1, iz_blk),
                            get_node(ix, iy, iz_blk + 1), get_node(ix + 1, iy, iz_blk + 1),
                            get_node(ix + 1, iy + 1, iz_blk + 1), get_node(ix, iy + 1, iz_blk + 1),
                        ]
                        elements.append((len(elements) + 1, 14, b_pid, nids))

    # Optional 1D Beams (_TYPE = 104, e.g. CEN56 Rail along Y)
    super_1d_nodes: set = set()
    beam_end_nodes: List[int] = []
    beam_int_nodes: List[int] = []
    beam_line_map: Dict[str, List[int]] = {}
    ecrd_records: List[Tuple[int, Tuple[float, float, float]]] = []

    for bm in (beams_1d or []):
        bm_pid = len(props_list) + 1
        bm_name = bm.get("name", f"{bm_pid}_Beam_1D")
        bm_mid = int(bm.get("mat_id", 1))
        sec_kind = bm.get("section_type", "H-Section")
        if sec_kind.lower().startswith("h"):
            sec_data = compute_h_section_props(
                float(bm.get("H", 0.1588)),
                float(bm.get("B1", 0.0701)),
                float(bm.get("tw", 0.0166)),
                float(bm.get("tf1", 0.0500)),
                float(bm.get("B2", 0.1185)),
                float(bm.get("tf2", 0.0182)),
            )
        else:
            sec_data = compute_solid_round_props(diameter=bm.get("diameter"), area=bm.get("area"))

        props_list.append({
            "id": bm_pid,
            "name": bm_name,
            "type": 104,
            "mat": bm_mid,
            "color": (239, 68, 68),
            "is_super": True,
            "sect": sec_data,
        })
        bx = float(bm.get("x", X[0]))
        bz = float(bm.get("z", z_levels[-1] + 0.15))
        vref_z = tuple(float(c) for c in bm.get("vref_local_z", [0.0, 0.0, 1.0]))
        b_nids: List[int] = []
        for iy in range(ny):
            nid = len(nodes) + 1
            nodes.append((nid, bx, Y[iy], bz))
            b_nids.append(nid)
            super_1d_nodes.add(nid)
        beam_line_map[bm_name] = b_nids
        beam_end_nodes.extend([b_nids[0], b_nids[-1]])
        beam_int_nodes.extend(b_nids[1:-1])
        for iy in range(ny - 1):
            eid = len(elements) + 1
            elements.append((eid, 2, bm_pid, [b_nids[iy], b_nids[iy + 1]]))
            ecrd_records.append((eid, vref_z))  # type: ignore

    # Optional 1D Trusses (_TYPE = 111, e.g. Fastener Clips connecting top block nodes to 1D beam nodes)
    truss_base_nodes: List[int] = []
    for tr in (trusses_1d or []):
        tr_pid = len(props_list) + 1
        tr_name = tr.get("name", f"{tr_pid}_Truss_1D")
        tr_mid = int(tr.get("mat_id", 1))
        sec_tr = compute_solid_round_props(diameter=tr.get("diameter"), area=tr.get("area", 1.0e-3))
        props_list.append({
            "id": tr_pid,
            "name": tr_name,
            "type": 111,
            "mat": tr_mid,
            "color": (251, 191, 36),
            "is_super": True,
            "sect": sec_tr,
        })
        tx = float(tr.get("x", X[0]))
        ix_t = min(range(nx), key=lambda j: abs(X[j] - tx))
        iz_top = len(z_levels) - 1
        target_beam = beam_line_map.get(tr.get("beam_name", ""), next(iter(beam_line_map.values()), []))
        if len(target_beam) == ny:
            for iy in range(ny):
                if (ix_t, iy, iz_top) in node_map:
                    n_bot = node_map[(ix_t, iy, iz_top)]
                    n_top = target_beam[iy]
                    elements.append((len(elements) + 1, 2, tr_pid, [n_bot, n_top]))
                    truss_base_nodes.append(n_bot)

    # Split Boundary Conditions: BSet 1 (Model_Boundary on ground box, excluding 1D beam nodes) + BSet 2 (Structural_Supports)
    bc_minx, bc_maxx, bc_miny, bc_maxy, bc_minz = [], [], [], [], []
    for nid, x, y, z in nodes:
        if nid in super_1d_nodes:
            continue
        if abs(z - z_levels[0]) < 1e-4:
            bc_minz.append(nid)
        if abs(x - X[0]) < 1e-4:
            bc_minx.append(nid)
        if abs(x - X[-1]) < 1e-4:
            bc_maxx.append(nid)
        if abs(y - Y[0]) < 1e-4:
            bc_miny.append(nid)
        if abs(y - Y[-1]) < 1e-4:
            bc_maxy.append(nid)

    bcs: List[Tuple[int, str, bytes, int, List[int]]] = [
        (1, "Constraint_MinX", bytes([1, 0, 0, 0, 0, 0, 0, 0]), 1, bc_minx),
        (2, "Constraint_MaxX", bytes([1, 0, 0, 0, 0, 0, 0, 0]), 1, bc_maxx),
        (3, "Constraint_MinY", bytes([0, 1, 0, 0, 0, 0, 0, 0]), 1, bc_miny),
        (4, "Constraint_MaxY", bytes([0, 1, 0, 0, 0, 0, 0, 0]), 1, bc_maxy),
        (5, "Constraint_MinZ", bytes([1, 1, 1, 0, 0, 0, 0, 0]), 1, bc_minz),
    ]
    has_bset2 = False
    if beam_end_nodes:
        has_bset2 = True
        bcs.append((len(bcs) + 1, "Beam_Ends_Restraint", bytes([1, 1, 0, 1, 1, 1, 0, 0]), 2, sorted(set(beam_end_nodes))))
    if beam_int_nodes:
        has_bset2 = True
        bcs.append((len(bcs) + 1, "Beam_Lateral_Torsion_Restraint", bytes([1, 0, 0, 0, 1, 1, 0, 0]), 2, sorted(set(beam_int_nodes))))
    if truss_base_nodes:
        has_bset2 = True
        bcs.append((len(bcs) + 1, "Truss_Base_Rot_Restraint", bytes([0, 0, 0, 1, 1, 1, 0, 0]), 2, sorted(set(truss_base_nodes))))

    # Load Sets & Nodal Forces
    lsets_out: List[Tuple[int, str, str]] = [(1, "1_Self_Weight", "Gravity Self-Weight (Gz = -1)")]
    forces_out: List[Tuple[int, str, float, float, float, int, List[int]]] = []

    if surcharges:
        lsets_out.append((2, "2_Surface_Surcharge", "Surface Surcharge Load"))
        for sc in surcharges:
            q_kpa = float(sc.get("pressure_kPa", 10.0))
            z_target = float(sc.get("z", z_levels[-1]))
            iz_s = min(range(len(z_levels)), key=lambda j: abs(z_levels[j] - z_target))
            x0_s, x1_s = float(sc.get("x_min", X[0])), float(sc.get("x_max", X[-1]))
            y0_s, y1_s = float(sc.get("y_min", Y[0])), float(sc.get("y_max", Y[-1]))
            n_area: Dict[int, float] = {}
            for iy in range(ny - 1):
                ym = 0.5 * (Y[iy] + Y[iy + 1])
                if not (y0_s - 1e-5 <= ym <= y1_s + 1e-5):
                    continue
                dy = Y[iy + 1] - Y[iy]
                for ix in range(nx - 1):
                    xm = 0.5 * (X[ix] + X[ix + 1])
                    if not (x0_s - 1e-5 <= xm <= x1_s + 1e-5):
                        continue
                    corners = [
                        node_map.get((ix, iy, iz_s)), node_map.get((ix + 1, iy, iz_s)),
                        node_map.get((ix + 1, iy + 1, iz_s)), node_map.get((ix, iy + 1, iz_s)),
                    ]
                    if all(c is not None for c in corners):
                        ca = (X[ix + 1] - X[ix]) * dy * 0.25
                        for cnid in corners:
                            n_area[cnid] = n_area.get(cnid, 0.0) + ca  # type: ignore
            buckets: Dict[float, List[int]] = {}
            for cnid, ar in n_area.items():
                fz_kN = round(-q_kpa * ar, 3)
                if abs(fz_kN) > 1e-4:
                    buckets.setdefault(fz_kN, []).append(cnid)
            for fz_kN, nlist in sorted(buckets.items()):
                fid = len(forces_out) + 1
                forces_out.append((fid, f"Surcharge_{fid}", 0.0, 0.0, fz_kN * 1000.0, 2, sorted(nlist)))

    live_lset_id = len(lsets_out) + 1
    if point_loads:
        lsets_out.append((live_lset_id, f"{live_lset_id}_Live_Point_Loads", "Concentrated Live / Wheel Loads"))
        for pl in point_loads:
            fz_N = float(pl.get("fz_N", float(pl.get("fz_kN", -100.0)) * 1000.0))
            fx_N = float(pl.get("fx_N", 0.0))
            fy_N = float(pl.get("fy_N", 0.0))
            pts = pl.get("coordinates", [[X[0], 0.5 * (Y[0] + Y[-1]), z_levels[-1]]])
            target_nids: List[int] = []
            for tx, ty, tz in pts:
                best_nid = min(nodes, key=lambda r: (r[1] - tx) ** 2 + (r[2] - ty) ** 2 + (r[3] - tz) ** 2)[0]
                target_nids.append(best_nid)
            fid = len(forces_out) + 1
            forces_out.append((fid, pl.get("name", f"PointLoad_{fid}"), fx_N, fy_N, fz_N, live_lset_id, target_nids))

    # Canonical Construction Stages
    soil_msets = [p["id"] for p in props_list if not p.get("is_super")]
    super_msets = [p["id"] for p in props_list if p.get("is_super")]
    if stages_spec:
        stages_use = stages_spec
    else:
        stages_use = [
            {
                "id": 1,
                "name": "1_Ground_&_Foundation_Equilibrium",
                "clear_disp": 1,
                "clear_strn": 1,
                "k0": 1,
                "ninc": 1,
                "amesh": soil_msets,
                "dmesh": [],
                "abset": [1],
                "alset": [1],
                "dlset": [],
            }
        ]
        if super_msets or surcharges:
            stages_use.append({
                "id": len(stages_use) + 1,
                "name": "2_Activate_Superstructure_&_Surcharge",
                "clear_disp": 1,
                "clear_strn": 0,
                "k0": 0,
                "ninc": 5,
                "amesh": super_msets,
                "dmesh": [],
                "abset": [2] if has_bset2 else [],
                "alset": [2] if surcharges else [],
                "dlset": [],
            })
        if point_loads:
            stages_use.append({
                "id": len(stages_use) + 1,
                "name": f"{len(stages_use)+1}_Apply_Live_Loads",
                "clear_disp": 0,  # Keep 0 so loaded deflection is preserved at LOAD=1.000!
                "clear_strn": 0,
                "k0": 0,
                "ninc": 10,
                "amesh": [],
                "dmesh": [],
                "abset": [],
                "alset": [live_lset_id],
                "dlset": [],
            })
            stages_use.append({
                "id": len(stages_use) + 1,
                "name": f"{len(stages_use)+1}_Unload_Permanent_Settlement",
                "clear_disp": 0,
                "clear_strn": 0,
                "k0": 0,
                "ninc": 5,
                "amesh": [],
                "dmesh": [],
                "abset": [],
                "alset": [],
                "dlset": [live_lset_id],
            })

    # Group template blocks by DATATYPE in appearance order
    dt_order: List[str] = []
    dt_groups: Dict[str, List[Dict[str, Any]]] = {}
    for b in tpl_blocks:
        dt = b["dtype"]
        if dt not in dt_groups:
            dt_order.append(dt)
            dt_groups[dt] = []
        dt_groups[dt].append(b)

    # Normalize materials
    norm_mats: List[Dict[str, Any]] = []
    udsm_mats: List[Dict[str, Any]] = []
    for idx_m, m in enumerate(mats_in):
        m_kind = str(m.get("model", "elastic")).lower()
        if "udsm" in m_kind or "user" in m_kind or m.get("model_type") == 34:
            mt_code = 34
        elif "hard" in m_kind or "hsoil" in m_kind or "hssm" in m_kind or m.get("model_type") == 21:
            mt_code = 21
        elif "mohr" in m_kind or m_kind == "mc" or m.get("model_type") == 3:
            mt_code = 3
        else:
            mt_code = 0
        nm = {
            "id": int(m.get("id", idx_m + 1)),
            "name": m.get("name", f"Material_{idx_m + 1}"),
            "model_type": mt_code,
            "color": palette[idx_m % len(palette)],
            "E": float(m.get("E", m.get("Eur", 30e6))),
            "E50": float(m.get("E50", m.get("E", 30e6))),
            "Eoed": float(m.get("Eoed", m.get("E50", m.get("E", 30e6)))),
            "Eur": float(m.get("Eur", 3.0 * float(m.get("E50", m.get("E", 30e6))))),
            "nu": float(m.get("nu", 0.25)),
            "gamma": float(m.get("gamma", 19e3)),
            "gamma_sat": float(m.get("gamma_sat", float(m.get("gamma", 19e3)) + 1e3)),
            "k0": float(m.get("k0", 0.5)),
            "c": float(m.get("c", 1e3)),
            "phi": float(m.get("phi", 30.0)),
            "psi": float(m.get("psi", 0.0)),
            "m_power": float(m.get("m_power", 0.5)),
            "rf": float(m.get("rf", 0.9)),
            "dll_path": str(m.get("dll_path", "")),
            "udsm_model_name": str(m.get("udsm_model_name", "TENSAR_TSSM")),
            "udsm_params": [float(x) for x in m.get("udsm_params", [])],
            "udsm_param_names": [str(x) for x in m.get("udsm_param_names", [f"P{k+1}" for k in range(len(m.get("udsm_params", [])))])],
        }
        norm_mats.append(nm)
        if mt_code == 34:
            udsm_mats.append(nm)

    num_mat = len(norm_mats)
    num_prop = len(props_list)
    num_stag = len(stages_use)

    out_chunks: List[bytes] = [preamble]
    skip_dts = {"_GEOM", "_GKEY", "_CONTACT", "_GELEMDATA", "_GELEMHEAD", "_GPRES", "_GPRST", "_STFT", "_CURVE", "_FUNC", "_ECRD"}

    for dt in dt_order:
        if dt in skip_dts:
            continue
        t_list = dt_groups[dt]

        if dt == "_PROJ":
            for b in t_list:
                if b["btype"] == "CADDATA_PARASOLID":
                    out_chunks.append(gts_pack_block(b["btype"], b["cname"], dt, b""))
                    continue
                pay = b["payload"]
                cn = b["cname"]
                if cn == "_MODELTYPE":
                    pay = struct.pack("<I", 0)
                elif cn == "_GRAVITY":
                    pay = struct.pack("<I", 1)
                elif cn == "_Title":
                    pay = gts_encode_str(title, len(pay) or 128)
                out_chunks.append(gts_pack_block(b["btype"], cn, dt, pay))

        elif dt == "_MATL":
            n_orig = len(data_cb_len := next(b["payload"] for b in t_list if b["cname"] == "_Key")) // 4
            for b in t_list:
                bt, cn, data = b["btype"], b["cname"], b["payload"]
                if bt == "DATAPOOL_COMPONENT_SIZE":
                    if cn in ("_Data_Iso_NonLinear_UserSupSoil_taMODEL", "_Data_Iso_NonLinear_UserSupSoil_taNParam"):
                        pay = struct.pack(f"<{num_mat}I", *[1 if m["model_type"] == 34 else 0 for m in norm_mats])
                    elif cn == "_Data_Iso_NonLinear_UserSupSoil_taPARAM":
                        pay = struct.pack(f"<{num_mat}I", *[len(m["udsm_params"]) if m["model_type"] == 34 else 0 for m in norm_mats])
                    else:
                        c0 = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
                        pay = struct.pack(f"<{num_mat}I", *([c0] * num_mat))
                    out_chunks.append(gts_pack_block(bt, cn, dt, pay))
                    continue

                if cn == "_Data_Iso_NonLinear_UserSupSoil_taMODEL":
                    pay = b"".join(gts_encode_str(m["udsm_model_name"], 128) for m in udsm_mats)
                elif cn == "_Data_Iso_NonLinear_UserSupSoil_taNParam":
                    pay = struct.pack(f"<{len(udsm_mats)}I", *[len(m["udsm_params"]) for m in udsm_mats]) if udsm_mats else b""
                elif cn == "_Data_Iso_NonLinear_UserSupSoil_taPARAM_NAME":
                    all_nm = [pn for m in udsm_mats for pn in m["udsm_param_names"]]
                    buf = bytearray(len(all_nm) * 268)
                    for idx_p, pn in enumerate(all_nm):
                        buf[idx_p * 128 : (idx_p + 1) * 128] = gts_encode_str(pn, 128)
                    pay = bytes(buf)
                elif cn == "_Data_Iso_NonLinear_UserSupSoil_taPARAM_DATA":
                    all_pv = [pv for m in udsm_mats for pv in m["udsm_params"]]
                    buf = bytearray(len(all_pv) * 268)
                    for idx_p, pv in enumerate(all_pv):
                        struct.pack_into("<d", buf, idx_p * 8, float(pv))
                    pay = bytes(buf)
                elif cn in ("_Data_Iso_NonLinear_UserSupSoil_taPARAM_UNIT", "_Data_Iso_NonLinear_UserSupSoil_taPARAM_strUNIT"):
                    tot_p = sum(len(m["udsm_params"]) for m in udsm_mats)
                    pay = bytes(tot_p * 268)
                elif len(data) == 0:
                    pay = b""
                else:
                    rec_sz = len(data) // n_orig
                    rec0 = data[:rec_sz]
                    buf = bytearray(rec_sz * num_mat)
                    for i, m in enumerate(norm_mats):
                        off = i * rec_sz
                        buf[off : off + rec_sz] = rec0
                        E = m["Eur"] if m["model_type"] == 21 else m["E"]
                        nu = m["nu"]
                        G = E / (2.0 * (1.0 + nu))
                        Eoed_el = E * (1.0 - nu) / ((1.0 + nu) * (1.0 - 2.0 * nu))
                        if cn == "_Key":
                            struct.pack_into("<I", buf, off, m["id"])
                        elif cn == "_Name":
                            buf[off : off + 128] = gts_encode_str(m["name"], 128)
                        elif cn == "_ModelType":
                            struct.pack_into("<I", buf, off, m["model_type"])
                        elif cn == "_Color":
                            buf[off : off + 4] = gts_rgba(*m["color"])
                        elif cn == "_Data_Iso_General_PARAMETER_ElasticModulus":
                            struct.pack_into("<d", buf, off, E)
                        elif cn == "_Data_Iso_General_PARAMETER_PoissonRatio":
                            struct.pack_into("<d", buf, off, nu)
                        elif cn == "_Data_Iso_General_PARAMETER_ShearModulus":
                            struct.pack_into("<d", buf, off, G)
                        elif cn == "_Data_Iso_General_PARAMETER_OedometerModulus":
                            struct.pack_into("<d", buf, off, Eoed_el)
                        elif cn == "_Data_Iso_General_PARAMETER_UnitWeightY":
                            struct.pack_into("<d", buf, off, m["gamma"])
                        elif cn == "_Data_Iso_Porous_UnitWeightS":
                            struct.pack_into("<d", buf, off, m["gamma_sat"])
                        elif cn in ("_Data_Iso_General_PARAMETER_InitStress_KoInitStress", "_Data_Iso_General_PARAMETER_InitStress_KoInitStress2"):
                            struct.pack_into("<d", buf, off, m["k0"])
                        elif cn in ("_Data_Iso_General_PARAMETER_dCohesion", "_Data_Iso_NonLinear_Mohr_Cohesion"):
                            struct.pack_into("<d", buf, off, m["c"])
                        elif cn in ("_Data_Iso_General_PARAMETER_dFrictionalAngle", "_Data_Iso_NonLinear_Mohr_FrictionalAngle"):
                            struct.pack_into("<d", buf, off, m["phi"])
                        elif cn == "_Data_Iso_NonLinear_Mohr_BDilatancyAngle":
                            struct.pack_into("<I", buf, off, 1)
                        elif cn == "_Data_Iso_NonLinear_Mohr_BTensileStrength":
                            struct.pack_into("<I", buf, off, 0)
                        elif cn in ("_Data_Iso_General_PARAMETER_dDilatancyAngle", "_Data_Iso_NonLinear_Mohr_DDilatancyAngle"):
                            struct.pack_into("<d", buf, off, m["psi"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_E50ref", "_Data_Iso_NonLinear_HSSM_E50ref"):
                            struct.pack_into("<d", buf, off, m["E50"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_Eoedref", "_Data_Iso_NonLinear_HSSM_Eoedref"):
                            struct.pack_into("<d", buf, off, m["Eoed"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_Eurref", "_Data_Iso_NonLinear_HSSM_Eurref"):
                            struct.pack_into("<d", buf, off, m["Eur"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_RefPressure", "_Data_Iso_NonLinear_HSSM_RefPressure"):
                            struct.pack_into("<d", buf, off, 100000.0)
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_PowerStress", "_Data_Iso_NonLinear_HSSM_PowerStress"):
                            struct.pack_into("<d", buf, off, m["m_power"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_Chesion", "_Data_Iso_NonLinear_HSSM_Chesion"):
                            struct.pack_into("<d", buf, off, m["c"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_FrictionAngle", "_Data_Iso_NonLinear_ModMohr_FrictionShear", "_Data_Iso_NonLinear_HSSM_FrictionAngle"):
                            struct.pack_into("<d", buf, off, m["phi"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_DilatancyAngle", "_Data_Iso_NonLinear_HSSM_DilatancyAngle"):
                            struct.pack_into("<d", buf, off, m["psi"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_KNC", "_Data_Iso_NonLinear_HSSM_KNC"):
                            struct.pack_into("<d", buf, off, m["k0"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_FailureRatio", "_Data_Iso_NonLinear_HSSM_FailureRatio"):
                            struct.pack_into("<d", buf, off, m["rf"])
                        elif cn in ("_Data_Iso_NonLinear_ModMohr_dPop", "_Data_Iso_NonLinear_HSSM_POP"):
                            struct.pack_into("<d", buf, off, 0.0)
                        elif cn in ("_Data_Iso_NonLinear_UserSup_File", "_Data_Iso_NonLinear_UserSupSoil_FILE"):
                            buf[off : off + 520] = gts_encode_str(m["dll_path"], 520) if m["model_type"] == 34 else (b"\x00" * 520)
                        elif cn == "_Data_Iso_NonLinear_UserSupSoil_NMODEL":
                            struct.pack_into("<I", buf, off, 0)
                    pay = bytes(buf)
                out_chunks.append(gts_pack_block(bt, cn, dt, pay))

        elif dt == "_PROP":
            n_orig_p = len(next(b["payload"] for b in t_list if b["cname"] == "_KEY")) // 4
            tad16_cnames = {
                "_Data_t1DProp_t1DPropBeam_tPropSect_tadSize",
                "_Data_t1DProp_t1DPropBeam_tPropSect_j_tadSize",
                "_Data_t1DProp_t1DPropTruss_tPropSect_tadSize",
            }
            i_pb = 0
            while i_pb < len(t_list):
                b = t_list[i_pb]
                bt, cn, data = b["btype"], b["cname"], b["payload"]
                if bt == "DATAPOOL_COMPONENT_SIZE":
                    if cn in tad16_cnames:
                        out_chunks.append(gts_pack_block(bt, cn, dt, struct.pack(f"<{num_prop}I", *([16] * num_prop))))
                        # Next block is the DATA block for tadSize
                        data_b = t_list[i_pb + 1]
                        buf = bytearray(128 * num_prop)
                        for idx_p, p in enumerate(props_list):
                            if (cn.startswith("_Data_t1DProp_t1DPropBeam") and p["type"] == 104) or (
                                cn.startswith("_Data_t1DProp_t1DPropTruss") and p["type"] == 111
                            ):
                                struct.pack_into("<16d", buf, idx_p * 128, *p["sect"]["tad16"])
                        out_chunks.append(gts_pack_block(data_b["btype"], data_b["cname"], dt, bytes(buf)))
                        i_pb += 2
                        continue
                    else:
                        cnts = struct.unpack(f"<{n_orig_p}I", data)
                        c0 = cnts[0]
                        out_chunks.append(gts_pack_block(bt, cn, dt, struct.pack(f"<{num_prop}I", *([c0] * num_prop))))
                        data_b = t_list[i_pb + 1]
                        tot = sum(cnts)
                        if tot == 0 or len(data_b["payload"]) == 0:
                            out_chunks.append(gts_pack_block(data_b["btype"], data_b["cname"], dt, b""))
                        else:
                            eb = len(data_b["payload"]) // tot
                            r0 = data_b["payload"][: c0 * eb]
                            out_chunks.append(gts_pack_block(data_b["btype"], data_b["cname"], dt, r0 * num_prop))
                        i_pb += 2
                        continue

                if len(data) == 0:
                    out_chunks.append(gts_pack_block(bt, cn, dt, b""))
                    i_pb += 1
                    continue

                rec_sz = len(data) // n_orig_p
                rec0 = data[:rec_sz]
                buf = bytearray(rec_sz * num_prop)
                for idx_p, p in enumerate(props_list):
                    off = idx_p * rec_sz
                    buf[off : off + rec_sz] = rec0
                    pt = p["type"]
                    sc = p.get("sect", {})
                    if cn == "_KEY":
                        struct.pack_into("<I", buf, off, p["id"])
                    elif cn == "_TYPE":
                        struct.pack_into("<I", buf, off, pt)
                    elif cn == "_Color":
                        struct.pack_into("<BBBB", buf, off, p["color"][0], p["color"][1], p["color"][2], 0)
                    elif cn == "_Name":
                        buf[off : off + 128] = gts_encode_str(p["name"], 128)
                    elif cn == "_Data_t3DProp_t3DPropSolid_itrMatl":
                        struct.pack_into("<I", buf, off, p["mat"] if pt == 300 else 0)
                    elif cn == "_Data_t3DProp_t3DPropSolid_itrMatCsys":
                        struct.pack_into("<I", buf, off, 1 if pt == 300 else 0)
                    elif cn == "_Data_t1DProp_t1DPropBeam_itrMatl":
                        struct.pack_into("<I", buf, off, p["mat"] if pt == 104 else 0)
                    elif cn == "_Data_t1DProp_t1DPropBeam_bSection":
                        struct.pack_into("<I", buf, off, 1 if pt == 104 else 0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_tPropSect_nStype", "_Data_t1DProp_t1DPropBeam_tPropSect_j_nStype"):
                        struct.pack_into("<I", buf, off, sc.get("nStype", 0) if pt == 104 else 0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_tPropSect_Name", "_Data_t1DProp_t1DPropBeam_tPropSect_j_Name"):
                        buf[off : off + 128] = gts_encode_str(sc.get("sect_name", "") if pt == 104 else "", 128)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_dArea", "_Data_t1DProp_t1DPropBeam_dArea_j"):
                        struct.pack_into("<d", buf, off, sc.get("area", 0.0) if pt == 104 else 0.0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_dIy", "_Data_t1DProp_t1DPropBeam_dIy_j"):
                        struct.pack_into("<d", buf, off, sc.get("iy", 0.0) if pt == 104 else 0.0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_dIz", "_Data_t1DProp_t1DPropBeam_dIz_j"):
                        struct.pack_into("<d", buf, off, sc.get("iz", 0.0) if pt == 104 else 0.0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_dIx", "_Data_t1DProp_t1DPropBeam_dIx_j"):
                        struct.pack_into("<d", buf, off, sc.get("ix", 0.0) if pt == 104 else 0.0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_dAy", "_Data_t1DProp_t1DPropBeam_dAy_j"):
                        struct.pack_into("<d", buf, off, sc.get("ay", 0.0) if pt == 104 else 0.0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_dAz", "_Data_t1DProp_t1DPropBeam_dAz_j"):
                        struct.pack_into("<d", buf, off, sc.get("az", 0.0) if pt == 104 else 0.0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_dStress", "_Data_t1DProp_t1DPropBeam_dStress_j"):
                        struct.pack_into("<d", buf, off, sc.get("d_stress", 0.0) if pt == 104 else 0.0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_tStressRecover_bAcrossSectI", "_Data_t1DProp_t1DPropBeam_tStressRecover_bAcrossSectJ"):
                        struct.pack_into("<I", buf, off, 1 if pt == 104 else 0)
                    elif cn in ("_Data_t1DProp_t1DPropBeam_tStressRecover_vYCordI", "_Data_t1DProp_t1DPropBeam_tStressRecover_vYCordJ"):
                        struct.pack_into("<4d", buf, off, *(sc.get("vy_cord", (0.0, 0.0, 0.0, 0.0)) if pt == 104 else (0.0, 0.0, 0.0, 0.0)))
                    elif cn in ("_Data_t1DProp_t1DPropBeam_tStressRecover_vZCordI", "_Data_t1DProp_t1DPropBeam_tStressRecover_vZCordJ"):
                        struct.pack_into("<4d", buf, off, *(sc.get("vz_cord", (0.0, 0.0, 0.0, 0.0)) if pt == 104 else (0.0, 0.0, 0.0, 0.0)))
                    elif cn == "_Data_t1DProp_t1DPropTruss_itrMatl":
                        struct.pack_into("<I", buf, off, p["mat"])
                    elif cn == "_Data_t1DProp_t1DPropTruss_bSection":
                        struct.pack_into("<I", buf, off, 1 if pt == 111 else 0)
                    elif cn == "_Data_t1DProp_t1DPropTruss_tPropSect_nStype":
                        struct.pack_into("<I", buf, off, 1 if pt == 111 else 0)
                    elif cn == "_Data_t1DProp_t1DPropTruss_tPropSect_Name":
                        buf[off : off + 128] = gts_encode_str("Solid Round" if pt == 111 else "", 128)
                    elif cn == "_Data_t1DProp_t1DPropTruss_t1DTrussTypeLE_dArea":
                        struct.pack_into("<d", buf, off, sc.get("area", 1e-3) if pt == 111 else 1e-3)
                    elif cn == "_Data_t1DProp_t1DPropTruss_t1DTrussTypeLE_dConstant":
                        struct.pack_into("<d", buf, off, sc.get("ix", 0.0) if pt == 111 else 0.0)
                    elif cn == "_Data_t1DProp_t1DPropTruss_t1DTrussTypeLE_dStress":
                        struct.pack_into("<d", buf, off, sc.get("d_stress", 0.0) if pt == 111 else 0.0)
                out_chunks.append(gts_pack_block(bt, cn, dt, bytes(buf)))
                i_pb += 1

        elif dt == "_GSET":
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_GSET", struct.pack("<I", 1)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NAME", "_GSET", gts_encode_str("Geometry Set-1", 128)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_DESC", "_GSET", b"\x00" * 256))

        elif dt == "_NODE":
            ncnt = len(nodes)
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_NODE", struct.pack(f"<{ncnt}I", *[r[0] for r in nodes])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_POSITION", "_NODE", struct.pack(f"<{3*ncnt}d", *[c for r in nodes for c in r[1:]])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_FLAGS", "_NODE", bytes(4 * ncnt)))

        elif dt == "_ELEM":
            ecnt = len(elements)
            en_flat = [nid for el in elements for nid in el[3]]
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_ELEM", struct.pack(f"<{ecnt}I", *[el[0] for el in elements])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_TYPE", "_ELEM", struct.pack(f"<{ecnt}I", *[el[1] for el in elements])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_PROPERTY", "_ELEM", struct.pack(f"<{ecnt}I", *[el[2] for el in elements])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_FLAGS", "_ELEM", bytes(4 * ecnt)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_OVERLAP", "_ELEM", bytes(4 * ecnt)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_SIZE", "_NODE_IDS", "_ELEM", struct.pack(f"<{ecnt}I", *[len(el[3]) for el in elements])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NODE_IDS", "_ELEM", struct.pack(f"<{len(en_flat)}I", *en_flat)))

        elif dt == "_MSET":
            ms_map = {p["id"]: [] for p in props_list}
            for eid, _, pid, _ in elements:
                ms_map[pid].append(eid)
            me_flat = [eid for p in props_list for eid in ms_map[p["id"]]]
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_MSET", struct.pack(f"<{num_prop}I", *[p["id"] for p in props_list])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NAME", "_MSET", b"".join(gts_encode_str(p["name"], 128) for p in props_list)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_COLOR", "_MSET", b"".join(gts_rgba(*p["color"]) for p in props_list)))
            for zcn in ("_GEOMITR", "_CONNECT", "_CONNECTNSIZE", "_PARENTMSETK"):
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", zcn, "_MSET", bytes(4 * num_prop)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_SIZE", "_NODE_IDS", "_MSET", bytes(4 * num_prop)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NODE_IDS", "_MSET", b""))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_SIZE", "_ELEM_IDS", "_MSET", struct.pack(f"<{num_prop}I", *[len(ms_map[p["id"]]) for p in props_list])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_ELEM_IDS", "_MSET", struct.pack(f"<{len(me_flat)}I", *me_flat)))

            if ecrd_records:
                nbm = len(ecrd_records)
                vflat = [c for _, vr in ecrd_records for c in vr]
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_ECRD", struct.pack(f"<{nbm}I", *[r[0] for r in ecrd_records])))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_IELEMTYPE", "_ECRD", bytes(4 * nbm)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_ITYPE", "_ECRD", struct.pack(f"<{nbm}I", *([2] * nbm))))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_ITRRNODE", "_ECRD", bytes(4 * nbm)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_VREFVEC", "_ECRD", struct.pack(f"<{3*nbm}d", *vflat)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_BETAANGLE", "_ECRD", bytes(8 * nbm)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_ITRCORD", "_ECRD", bytes(4 * nbm)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_VECINTERX", "_ECRD", bytes(24 * nbm)))

        elif dt == "_BSET":
            bs_list = [(1, "Model_Boundary", "Ground Box Auto-Supports")]
            if has_bset2:
                bs_list.append((2, "3D_Structural_Supports", "Superstructure Beam & Truss Restraints"))
            nbs = len(bs_list)
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_BSET", struct.pack(f"<{nbs}I", *[x[0] for x in bs_list])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NAME", "_BSET", b"".join(gts_encode_str(x[1], 128) for x in bs_list)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_DESC", "_BSET", b"".join(gts_encode_str(x[2], 256) for x in bs_list)))

        elif dt == "_GCONS":
            nb = len(bcs)
            bc_flat = [nid for x in bcs for nid in x[4]]
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_GCONS", struct.pack(f"<{nb}I", *[x[0] for x in bcs])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NAME", "_GCONS", b"".join(gts_encode_str(x[1], 128) for x in bcs)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_METHOD", "_GCONS", struct.pack(f"<{nb}I", *([3] * nb))))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_TYPE", "_GCONS", struct.pack(f"<{nb}I", *([3] * nb))))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_CONDITION", "_GCONS", struct.pack(f"<{nb}I", *([1] * nb))))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_DOF", "_GCONS", b"".join(x[2] for x in bcs)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_REFTYPE", "_GCONS", struct.pack(f"<{nb}I", *([2] * nb))))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_REFTARGET", "_GCONS", bytes(4 * nb)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_SUB", "_GCONS", struct.pack(f"<{nb}I", *([1] * nb))))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_BSET", "_GCONS", struct.pack(f"<{nb}I", *[x[3] for x in bcs])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_CORD", "_GCONS", bytes(4 * nb)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_SIZE", "_TARGET", "_GCONS", bytes(4 * nb)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_TARGET", "_GCONS", b""))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_SIZE", "_NODE", "_GCONS", struct.pack(f"<{nb}I", *[len(x[4]) for x in bcs])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NODE", "_GCONS", struct.pack(f"<{len(bc_flat)}I", *bc_flat)))

            if forces_out:
                nf = len(forces_out)
                fn_flat = [nid for x in forces_out for nid in x[6]]
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_GFORC", struct.pack(f"<{nf}I", *[x[0] for x in forces_out])))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NAME", "_GFORC", b"".join(gts_encode_str(x[1], 128) for x in forces_out)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NAMENEW", "_GFORC", b"".join(gts_encode_str(x[1], 256) for x in forces_out)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_METHOD", "_GFORC", bytes(4 * nf)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_TYPE", "_GFORC", struct.pack(f"<{nf}I", *([3] * nf))))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_CONDITION", "_GFORC", bytes(4 * nf)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_REFTYPE", "_GFORC", struct.pack(f"<{nf}I", *([3] * nf))))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_REFTARGET", "_GFORC", bytes(4 * nf)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_GFUNC", "_GFORC", bytes(4 * nf)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_FX", "_GFORC", struct.pack(f"<{nf}d", *[x[2] for x in forces_out])))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_FY", "_GFORC", struct.pack(f"<{nf}d", *[x[3] for x in forces_out])))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_FZ", "_GFORC", struct.pack(f"<{nf}d", *[x[4] for x in forces_out])))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_LOADSET", "_GFORC", struct.pack(f"<{nf}I", *[x[5] for x in forces_out])))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_COORDINATE", "_GFORC", struct.pack(f"<{nf}I", *([1] * nf))))
                for vcn in ("_VECTORX", "_VECTORY", "_VECTORZ"):
                    out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", vcn, "_GFORC", bytes(8 * nf)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_SIZE", "_TARGET", "_GFORC", bytes(4 * nf)))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_TARGET", "_GFORC", b""))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_SIZE", "_TARGETNODE", "_GFORC", struct.pack(f"<{nf}I", *[len(x[6]) for x in forces_out])))
                out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_TARGETNODE", "_GFORC", struct.pack(f"<{len(fn_flat)}I", *fn_flat)))

        elif dt == "_LSET":
            nl = len(lsets_out)
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_LSET", struct.pack(f"<{nl}I", *[x[0] for x in lsets_out])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_NAME", "_LSET", b"".join(gts_encode_str(x[1], 128) for x in lsets_out)))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_DESC", "_LSET", b"".join(gts_encode_str(x[2], 256) for x in lsets_out)))

        elif dt == "_GRVT":
            for b in t_list:
                pay = b["payload"]
                cn = b["cname"]
                if cn == "_GX":
                    pay = struct.pack("<d", 0.0)
                elif cn == "_GY":
                    pay = struct.pack("<d", 0.0)
                elif cn == "_GZ":
                    pay = struct.pack("<d", -1.0)
                elif cn == "_LOADSET":
                    pay = struct.pack("<I", 1)
                out_chunks.append(gts_pack_block(b["btype"], cn, dt, pay))

        elif dt in ("_SGTACTR", "_SGTOCTR"):
            n_orig_s = len(next(b["payload"] for b in t_list if b["cname"] == "_KEY")) // 4
            for b in t_list:
                bt, cn, data = b["btype"], b["cname"], b["payload"]
                if bt == "DATAPOOL_COMPONENT_SIZE":
                    c0 = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
                    out_chunks.append(gts_pack_block(bt, cn, dt, struct.pack(f"<{num_stag}I", *([c0] * num_stag))))
                    continue
                if len(data) == 0:
                    out_chunks.append(gts_pack_block(bt, cn, dt, b""))
                    continue
                rec_sz = len(data) // n_orig_s
                rec0 = data[:rec_sz]
                buf = bytearray(rec_sz * num_stag)
                for s_idx, st in enumerate(stages_use):
                    off = s_idx * rec_sz
                    buf[off : off + rec_sz] = rec0
                    if cn in ("_KEY", "_ACTR_KEY", "_ACTR_NEW_KEY", "_OCTRL_KEY"):
                        struct.pack_into("<I", buf, off, s_idx + 1)
                    elif dt == "_SGTACTR":
                        if "bAppKoCond" in cn or "bIncludeInsitu" in cn or "bInitStress" in cn:
                            struct.pack_into("<I", buf, off, int(st.get("k0", 1 if s_idx == 0 else 0)))
                        elif cn.endswith("iLoadStep"):
                            struct.pack_into("<I", buf, off, 1)
                        elif cn.endswith("ACTRNUMINC"):
                            struct.pack_into("<I", buf, off, int(st.get("ninc", 5)))
                        elif cn.endswith("ACTRLOADD"):
                            struct.pack_into("<d", buf, off, float(st.get("eps_force", 0.005)))
                        elif cn.endswith("ACTRWORKD"):
                            struct.pack_into("<d", buf, off, float(st.get("eps_work", 1.0e-4)))
                    elif dt == "_SGTOCTR":
                        if cn == "_OCTRL_OCTRLTAB_RESULTSTP":
                            struct.pack_into("<I", buf, off, 0)
                out_chunks.append(gts_pack_block(bt, cn, dt, bytes(buf)))

        elif dt == "_GTACTR":
            for b in t_list:
                bt, cn, pay = b["btype"], b["cname"], b["payload"]
                if bt == "DATAPOOL_COMPONENT_DATA":
                    if "ISUNDRAINED" in cn:
                        pay = struct.pack("<I", 0)  # Preserve GEOPARM EstimateInitStress = YES
                    elif cn.endswith("iLoadStep"):
                        pay = struct.pack("<I", 0)  # Auto load-stepping
                    elif cn.endswith("ACTRNUMINC"):
                        pay = struct.pack("<I", 50) # 50 max increments for smooth GUI convergence
                    elif cn.endswith("ACTRNLOUTREQ"):
                        pay = struct.pack("<I", 0)  # Final converged stage output only
                    elif "WLDATA" in cn and "WLLEVEL" in cn:
                        pay = struct.pack("<d", 0.0)
                    elif "WLDATA" in cn and len(pay) == 4:
                        pay = struct.pack("<I", 0)
                out_chunks.append(gts_pack_block(bt, cn, dt, pay))

        elif dt == "_STAG":
            n_orig_st = len(next(b["payload"] for b in t_list if b["cname"] == "_KEY")) // 4
            for b in t_list:
                bt, cn, data = b["btype"], b["cname"], b["payload"]
                if bt == "DATAPOOL_COMPONENT_SIZE":
                    rmap = {
                        "_AMESH": [len(s.get("amesh", [])) for s in stages_use],
                        "_DMESH": [len(s.get("dmesh", [])) for s in stages_use],
                        "_ABSET": [len(s.get("abset", [])) for s in stages_use],
                        "_DBSET": [len(s.get("dbset", [])) for s in stages_use],
                        "_ALSET": [len(s.get("alset", [])) for s in stages_use],
                        "_DLSET": [len(s.get("dlset", [])) for s in stages_use],
                        "_ASTRSUBCASENAME": [0] * num_stag,
                        "_TAITRSTFT": [0] * num_stag,
                    }
                    if cn in rmap:
                        pay = struct.pack(f"<{num_stag}I", *rmap[cn])
                    else:
                        c0 = struct.unpack_from("<I", data, 0)[0] if len(data) >= 4 else 0
                        pay = struct.pack(f"<{num_stag}I", *([c0] * num_stag))
                    out_chunks.append(gts_pack_block(bt, cn, dt, pay))
                else:
                    dmap = {
                        "_AMESH": [x for s in stages_use for x in s.get("amesh", [])],
                        "_DMESH": [x for s in stages_use for x in s.get("dmesh", [])],
                        "_ABSET": [x for s in stages_use for x in s.get("abset", [])],
                        "_DBSET": [x for s in stages_use for x in s.get("dbset", [])],
                        "_ALSET": [x for s in stages_use for x in s.get("alset", [])],
                        "_DLSET": [x for s in stages_use for x in s.get("dlset", [])],
                        "_ASTRSUBCASENAME": [],
                        "_TAITRSTFT": [],
                    }
                    if cn in dmap:
                        arr = dmap[cn]
                        pay = struct.pack(f"<{len(arr)}I", *arr) if arr else b""
                    elif len(data) == 0:
                        pay = b""
                    else:
                        rec_sz = len(data) // n_orig_st
                        rec0 = data[:rec_sz]
                        buf = bytearray(rec_sz * num_stag)
                        for s_idx, st in enumerate(stages_use):
                            off = s_idx * rec_sz
                            buf[off : off + rec_sz] = rec0
                            if cn in ("_KEY", "_ANALCTRL", "_OUTCTRL"):
                                struct.pack_into("<I", buf, off, s_idx + 1)
                            elif cn == "_NAME":
                                buf[off : off + 128] = gts_encode_str(st["name"], 128)
                            elif cn == "_NAMENEW":
                                buf[off : off + 256] = gts_encode_str(st["name"], 256)
                            elif cn == "_CLEARDISP":
                                struct.pack_into("<I", buf, off, int(st.get("clear_disp", 0)))
                            elif cn == "_CLEARSTRN":
                                struct.pack_into("<I", buf, off, int(st.get("clear_strn", 0)))
                            elif cn == "_ISANALCTRL":
                                struct.pack_into("<I", buf, off, 1)
                            elif cn == "_SRM":
                                struct.pack_into("<I", buf, off, int(st.get("srm", 0)))
                            elif cn == "_SUBSTAG":
                                struct.pack_into("<I", buf, off, 0)
                            elif cn in ("_WLDATA_InitCond", "_WLDATA_DEFINEWLGLOVAL", "_WLDATA_FUNCTYPE", "_WLDATA_FUNC", "_WLDATA_DEFINEWLMESH"):
                                struct.pack_into("<I", buf, off, 0)
                            elif cn == "_WLDATA_WLLEVEL":
                                struct.pack_into("<d", buf, off, 0.0)
                            elif cn in ("_WLDATA_NEW_InitCond", "_WLDATA_NEW_DEFINEWLGLOVAL"):
                                struct.pack_into("<I", buf, off, int(st.get("wl_on", 0)))
                            elif cn in ("_WLDATA_NEW_FUNCTYPE", "_WLDATA_NEW_FUNC", "_WLDATA_NEW_DEFINEWLMESH"):
                                struct.pack_into("<I", buf, off, 0)
                            elif cn == "_WLDATA_NEW_WLLEVEL":
                                struct.pack_into("<d", buf, off, float(st.get("wl_val", 0.0)))
                        pay = bytes(buf)
                    out_chunks.append(gts_pack_block(bt, cn, dt, pay))

        elif dt == "_SSET":
            for b in t_list:
                pay = b["payload"]
                if b["btype"] == "DATAPOOL_COMPONENT_SIZE" and b["cname"] == "_ITRSTAG":
                    pay = struct.pack("<I", num_stag)
                elif b["btype"] == "DATAPOOL_COMPONENT_DATA":
                    if b["cname"] == "_NAME":
                        pay = gts_encode_str("3D_Construction_Stage_Set", 128)
                    elif b["cname"] == "_ITRSTAG":
                        pay = struct.pack(f"<{num_stag}I", *range(1, num_stag + 1))
                out_chunks.append(gts_pack_block(b["btype"], b["cname"], dt, pay))

        elif dt == "_GTOCTR":
            for b in t_list:
                pay = struct.pack("<I", 0) if (b["btype"] == "DATAPOOL_COMPONENT_DATA" and b["cname"] == "_OCTRLTAB_RESULTSTP") else b["payload"]
                out_chunks.append(gts_pack_block(b["btype"], b["cname"], dt, pay))

        elif dt == "_GTMCAS":
            for b in t_list:
                pay = b["payload"]
                if b["btype"] == "DATAPOOL_COMPONENT_DATA":
                    if b["cname"] == "_NAME":
                        pay = gts_encode_str("3D Construction Stage", 128)
                    elif b["cname"] == "_NAMENEW":
                        pay = gts_encode_str("3D Construction Stage", 256)
                out_chunks.append(gts_pack_block(b["btype"], b["cname"], dt, pay))

        elif dt == "_INFO":
            info_rows: List[Tuple[int, int, int, int, int]] = []
            for p in props_list:
                info_rows.append((p["id"], 5, 1, 1, 1))
            info_rows.extend([(1, 2, 0, 1, 0), (2, 2, 0, 1, 0)])
            for p in props_list:
                info_rows.append((p["id"], 8, 0, 1, 0))
            for gc in bcs:
                info_rows.append((gc[0], 1000, 1, 1, 0))
            for gf in forces_out:
                info_rows.append((gf[0], 1001, 0, 1, 0))
            info_rows.append((1, 1004, 0, 1, 0))
            info_rows.append((1, 1005, 0, 1, 0))
            if has_bset2:
                info_rows.append((2, 1005, 0, 1, 0))
            for sid in range(1, num_stag + 1):
                info_rows.append((sid, 1009, 1, 1, 0))
            info_rows.append((1, 1012, 1, 1, 0))
            ni = len(info_rows)
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_KEY", "_INFO", struct.pack(f"<{ni}I", *range(1, ni + 1))))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_TARGET", "_INFO", struct.pack(f"<{ni}I", *[r[0] for r in info_rows])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_TYPE", "_INFO", struct.pack(f"<{ni}I", *[r[1] for r in info_rows])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_SHOW", "_INFO", struct.pack(f"<{ni}I", *[r[2] for r in info_rows])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_MESHSHOW", "_INFO", struct.pack(f"<{ni}I", *[r[3] for r in info_rows])))
            out_chunks.append(gts_pack_block("DATAPOOL_COMPONENT_DATA", "_MODE", "_INFO", struct.pack(f"<{ni}I", *[r[4] for r in info_rows])))

        else:
            for b in t_list:
                out_chunks.append(gts_pack_block(b["btype"], b["cname"], dt, b["payload"]))

    os.makedirs(os.path.dirname(os.path.abspath(output_gts_path)), exist_ok=True)
    with open(output_gts_path, "wb") as f:
        for ch in out_chunks:
            f.write(ch)

    # Also compile the matching .mec solver deck immediately!
    mec_res = compile_gts_to_mec(output_gts_path, output_mec_path)

    return {
        "status": "success",
        "output_gts_path": output_gts_path,
        "output_mec_path": output_mec_path,
        "gts_size_bytes": os.path.getsize(output_gts_path),
        "mec_lines_written": mec_res["lines_written"],
        "nodes_count": len(nodes),
        "elements_count": len(elements),
        "materials_count": num_mat,
        "properties_count": num_prop,
        "boundary_sets": ["1: Model_Boundary (Stage 1)"] + (["2: 3D_Structural_Supports (Stage 2)"] if has_bset2 else []),
        "stages": [{"id": s["id"], "name": s["name"], "clear_disp": bool(s.get("clear_disp", 0))} for s in stages_use],
    }
