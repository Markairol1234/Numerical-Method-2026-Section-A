"""SANDAGON Rev. 5.2 - Howrah Bridge Model & 3D Frame Analysis.

Imports the supplied conceptual CSV/DXF model (495 nodes, 1,192 members),
provides explicit material/section/member/support assignment, editable load
cases and combinations, linear-elastic first-order 3D frame/truss analysis,
3D visualization, Excel/CSV exports and automatic TXT/PDF calculation reports.

UNITS: SI throughout (m, N, Pa, kg). UI displays forces in kN where useful.
CODE BASIS: NSCP requested by user. Code-edition/bridge-clause applicability
is configurable/documented; this program does NOT silently apply building
load combinations to a bridge. User-defined combinations are supported.

IMPORTANT: Supplied geometry is conceptual interpolation, not as-built.
No actual bridge sections/materials/restraints/releases were provided. The
starter assignment file therefore leaves these UNASSIGNED. Static analysis
is intentionally blocked until all required data and loads are explicitly
entered. Outputs from any provisional assumptions are NOT an assessment,
capacity rating, safety determination, or certification of Howrah Bridge.

Run on Windows:
    py -3 SANDAGON_HOWRAH_REV5.py
    py -3 SANDAGON_HOWRAH_REV5.py --validate-model
    py -3 SANDAGON_HOWRAH_REV5.py --self-test

Dependencies: numpy, scipy, matplotlib, openpyxl. tkinter is included with
most standard Windows Python distributions. ezdxf is optional for DXF check.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import warnings
import io
import zipfile
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve, eigsh, MatrixRankWarning

try:
    import openpyxl
except ImportError:
    openpyxl = None

APP_TITLE = "HOWRAH R04 - Week 3 loads and visualization"
DOFS = ("UX", "UY", "UZ", "RX", "RY", "RZ")
END_FORCE_NAMES = ("N_i", "Vy_i", "Vz_i", "T_i", "My_i", "Mz_i",
                   "N_j", "Vy_j", "Vz_j", "T_j", "My_j", "Mz_j")
ROOT = Path(__file__).resolve().parent
# Preferred location when the complete package is extracted normally.
DATA_DIR = ROOT / "Howrah_Bridge_Model"
ASSIGNMENT_FILE = DATA_DIR / "rev5_assignments.json"
GRAVITY = 9.80665

# These starter values are synthetic tutorial inputs. They are deliberately
# named DEMO_* and are never described as Howrah Bridge as-built properties.
# Their purpose is to let a new user explore the UI and solver immediately.
DEMO_MATERIAL = {
    "DEMO_STEEL": {
        "E_MPa": 200000.0, "G_MPa": 76923.0, "density_kg_m3": 7850.0,
        "Fy_MPa": 250.0, "Fu_MPa": 400.0, "alpha_per_C": 1.2e-5,
        "status": "HYPOTHETICAL DEMO DEFAULT — NOT VERIFIED FOR HOWRAH BRIDGE",
        "source_note": "Generic tutorial placeholder only. Replace with verified project material data.",
    }
}

# A, Iy, Iz, J in mm2 / mm4. Synthetic differentiated profiles are used so
# every supplied member group has editable starter values. They are not
# derived from photographs, the DXF, or any bridge drawing.
DEMO_SECTION_PROFILES = {
    "BOTTOM_TRANSVERSE": (45000.0, 12.0e9, 6.0e9, 3.0e9),
    "DECK_CHORD":       (60000.0, 15.0e9, 7.0e9, 4.0e9),
    "DECK_HANGER":      (18000.0, 2.0e9, 2.0e9, 1.0e9),
    "DECK_PLAN_BRACE":  (22000.0, 3.0e9, 2.0e9, 1.0e9),
    "DECK_WEB":         (28000.0, 5.0e9, 3.0e9, 1.5e9),
    "FLOOR_BEAM":       (50000.0, 18.0e9, 7.0e9, 4.0e9),
    "LOWER_CHORD":      (100000.0, 45.0e9, 22.0e9, 10.0e9),
    "MAIN_DIAGONAL":    (65000.0, 20.0e9, 10.0e9, 5.0e9),
    "PIER":             (220000.0, 220.0e9, 180.0e9, 80.0e9),
    "SECONDARY_POST":   (35000.0, 8.0e9, 5.0e9, 2.5e9),
    "TOP_LATERAL":      (20000.0, 3.0e9, 2.0e9, 1.0e9),
    "TOP_TRANSVERSE":   (45000.0, 12.0e9, 6.0e9, 3.0e9),
    "UPPER_CHORD":      (90000.0, 40.0e9, 20.0e9, 9.0e9),
    "WEB_TIE":          (30000.0, 6.0e9, 4.0e9, 2.0e9),
}

# The automatic demo uses a rigid-jointed FRAME idealization for every group
# so a new user can explore static and modal calculations without the model's
# unverified releases creating an immediate mechanism. Users can change groups
# to TRUSS in the assignment UI after studying the model. This is not a claim
# that the actual bridge's members or connections behave as rigid frames.
DEMO_TRUSS_GROUPS: set[str] = set()


def _is_model_data_dir(folder: Path) -> bool:
    """Return True when folder contains the three mandatory model CSV files."""
    return folder.is_dir() and all(
        (folder / name).is_file()
        for name in ("nodes.csv", "members.csv", "supports.csv")
    )


def discover_model_data_dir(explicit: str | Path | None = None) -> Path:
    """Find the bridge data folder without assuming a particular extraction path.

    Supported layouts include:
      1. <script folder>/Howrah_Bridge_Model/*.csv (normal package layout)
      2. <script folder>/*.csv (data files beside the script)
      3. <script folder>/SANDAGON_HOWRAH_REV5/Howrah_Bridge_Model/*.csv
      4. A nearby extracted package folder under the script/current folder.

    Use --data-dir to select a different folder explicitly.
    """
    if explicit is not None:
        chosen = Path(explicit).expanduser().resolve()
        if _is_model_data_dir(chosen):
            return chosen
        required = ("nodes.csv", "members.csv", "supports.csv")
        missing = [name for name in required if not (chosen / name).is_file()]
        raise FileNotFoundError(
            f"The selected model folder does not contain all required files: {chosen}\n"
            f"Missing: {', '.join(missing)}\n"
            "Select the folder that directly contains nodes.csv, members.csv, and supports.csv."
        )

    script_dir = ROOT
    cwd = Path.cwd().resolve()
    bases = []
    for base in (script_dir, cwd, script_dir.parent, cwd.parent):
        base = base.resolve()
        if base not in bases:
            bases.append(base)

    # Most likely locations first.
    candidates = []
    for base in bases:
        candidates.extend([
            base / "Howrah_Bridge_Model",
            base,
            base / "SANDAGON_HOWRAH_REV5" / "Howrah_Bridge_Model",
            base / "SANDAGON_HOWRAH_REV5",
            base / "SANDAGON_HOWRAH_REV5_Package" / "SANDAGON_HOWRAH_REV5" / "Howrah_Bridge_Model",
        ])

    checked = set()
    for candidate in candidates:
        candidate = candidate.resolve()
        if candidate not in checked:
            checked.add(candidate)
            if _is_model_data_dir(candidate):
                return candidate

    # Handle an extra enclosing folder created by some ZIP extraction tools.
    # Search only a couple of levels near the script/current directory.
    for base in bases[:2]:
        for pattern in ("*/Howrah_Bridge_Model", "*/*/Howrah_Bridge_Model", "*", "*/*"):
            try:
                matches = sorted(base.glob(pattern))
            except OSError:
                matches = []
            for candidate in matches:
                candidate = candidate.resolve()
                if candidate in checked:
                    continue
                checked.add(candidate)
                if _is_model_data_dir(candidate):
                    return candidate

    searched = "\n".join(f"  - {p}" for p in candidates[:12])
    raise FileNotFoundError(
        "Could not locate the Howrah Bridge model data. The application needs a folder "
        "containing nodes.csv, members.csv, and supports.csv.\n\n"
        f"Script location: {script_dir}\n"
        f"Current working folder: {cwd}\n"
        "Locations checked include:\n"
        f"{searched}\n\n"
        "Fix: extract the COMPLETE SANDAGON_HOWRAH_REV5_Package.zip, keeping the "
        "Howrah_Bridge_Model folder beside SANDAGON_HOWRAH_REV5.py. Alternatively run:\n"
        '  py -3 SANDAGON_HOWRAH_REV5.py --data-dir "C:\\path\\to\\Howrah_Bridge_Model"\n'
        "The --data-dir value must point directly to the folder containing the three CSV files."
    )


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"Required model file not found: {path}")
    with path.open("r", newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load_model(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    """Load the exact CSV node/member/support geometry without filling gaps."""
    node_rows = read_csv(data_dir / "nodes.csv")
    member_rows = read_csv(data_dir / "members.csv")
    support_rows = read_csv(data_dir / "supports.csv")
    nodes: dict[int, tuple[float, float, float]] = {}
    node_status: dict[int, str] = {}
    for r in node_rows:
        nid = int(r["node_id"])
        xyz = (float(r["x_m"]), float(r["y_m"]), float(r["z_m"]))
        if not all(math.isfinite(v) for v in xyz):
            raise ValueError(f"Node {nid} has a non-finite coordinate.")
        if nid in nodes:
            raise ValueError(f"Duplicate node ID {nid}.")
        nodes[nid] = xyz
        node_status[nid] = r.get("geometry_status", "UNSPECIFIED")
    members = []
    ids = set()
    for r in member_rows:
        mid = int(r["member_id"])
        if mid in ids:
            raise ValueError(f"Duplicate member ID {mid}.")
        ids.add(mid)
        ni, nj = int(r["start_node"]), int(r["end_node"])
        if ni not in nodes or nj not in nodes:
            raise ValueError(f"Member {mid} references undefined node {ni} or {nj}.")
        length = float(np.linalg.norm(np.asarray(nodes[nj]) - np.asarray(nodes[ni])))
        members.append({
            "id": mid, "i": ni, "j": nj, "group": r.get("group", "UNCLASSIFIED"),
            "section_id": r.get("section_id", "UNASSIGNED"),
            "material_id": r.get("material_id", "UNASSIGNED"), "length": length,
        })
    supports = []
    for r in support_rows:
        nid = int(r["node_id"])
        if nid not in nodes:
            raise ValueError(f"Support location references undefined node {nid}.")
        supports.append({"node_id": nid, "restraint": r.get("restraint", "TBD"),
                         "status": r.get("status", "UNSPECIFIED")})
    meta_path = data_dir / "model_metadata.json"
    metadata = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    return {"nodes": nodes, "node_status": node_status, "members": members,
            "supports": supports, "metadata": metadata, "data_dir": data_dir}


def validate_geometry(model: dict[str, Any]) -> dict[str, Any]:
    nodes, members = model["nodes"], model["members"]
    adjacency = {n: set() for n in nodes}
    zero_length, duplicate_pairs = [], []
    pairs = set()
    for m in members:
        if m["length"] <= 1e-9:
            zero_length.append(m["id"])
        pair = tuple(sorted((m["i"], m["j"])))
        if pair in pairs:
            duplicate_pairs.append((m["id"], pair))
        pairs.add(pair)
        adjacency[m["i"]].add(m["j"])
        adjacency[m["j"]].add(m["i"])
    isolated = [n for n, adj in adjacency.items() if not adj]
    unseen, components = set(nodes), []
    while unseen:
        start = unseen.pop()
        comp, q = {start}, deque([start])
        while q:
            cur = q.popleft()
            for nxt in adjacency[cur] & unseen:
                unseen.remove(nxt); comp.add(nxt); q.append(nxt)
        components.append(comp)
    xyz = np.asarray(list(nodes.values()), dtype=float)
    mins, maxs = xyz.min(axis=0), xyz.max(axis=0)
    return {
        "node_count": len(nodes), "member_count": len(members),
        "group_counts": dict(sorted(Counter(m["group"] for m in members).items())),
        "component_count": len(components), "component_sizes": sorted(map(len, components), reverse=True),
        "isolated_nodes": isolated, "zero_length_members": zero_length,
        "duplicate_member_pairs": duplicate_pairs,
        "bounds_m": [mins.tolist(), maxs.tolist()],
        "conceptual_nodes": sum(s == "CONCEPTUAL_INTERPOLATION" for s in model["node_status"].values()),
        "support_locations": len(model["supports"]),
        "supports_unassigned": sum(s["restraint"] in ("", "TBD", "UNASSIGNED") for s in model["supports"]),
        "all_sections_unassigned": all(m["section_id"] in ("", "UNASSIGNED") for m in members),
        "all_materials_unassigned": all(m["material_id"] in ("", "UNASSIGNED") for m in members),
        "analysis_ready": False,
        "warning": "Connectivity/geometric validation only; not a stiffness, mechanism, load, or stability check.",
    }


def audit_dxf_layers(path: Path) -> dict[str, Any]:
    """Read LINE layer counts from the supplied DXF when ezdxf is available.

    The CSV node/member incidence remains the analytical source of truth because
    raw DXF LINE entities do not carry the CSV node IDs needed for FEM assembly.
    """
    if not path.exists():
        return {"available": False, "reason": "DXF file not found."}
    try:
        import ezdxf
        doc = ezdxf.readfile(path)
        msp = doc.modelspace()
        counts = Counter(str(ent.dxf.layer) for ent in msp.query("LINE"))
        return {"available": True, "line_entities": sum(counts.values()),
                "line_entities_by_layer": dict(sorted(counts.items())),
                "visual_only_lines": counts.get("VISUAL_ONLY", 0),
                "analytical_warning": "DXF is used for visual/layer audit only; CSV node/member IDs define FEM connectivity."}
    except ImportError:
        return {"available": False, "reason": "Optional dependency ezdxf is not installed."}
    except Exception as exc:
        return {"available": False, "reason": f"DXF read failed: {exc}"}


def starter_assignments(model: dict[str, Any]) -> dict[str, Any]:
    groups = sorted({m["group"] for m in model["members"]})
    return {
        "schema_version": 2,
        "project": "Howrah Bridge - conceptual model",
        "code_basis": "NSCP - edition and bridge-specific clause basis to be confirmed by the responsible engineer",
        "unit_system": "SI (m, N, Pa, kg)",
        "materials": {}, "sections": {},
        "group_assignments": {g: {"material_id": "UNASSIGNED", "section_id": "UNASSIGNED",
                                  "element_type": "UNASSIGNED", "beta_deg": 0.0,
                                  "release_i": "000000", "release_j": "000000"} for g in groups},
        "member_overrides": {}, "support_springs": {},
        "support_restraints": {str(s["node_id"]): None for s in model["supports"]},
        "load_cases": [], "combinations": [],
        "notes": [
            "All supplied node geometry is conceptual interpolation, not as-built.",
            "No section or material schedule was provided; do not infer actual bridge properties.",
            "All eight restraint locations are TBD; no restraints have been assumed.",
            "NSCP basis is user-requested; exact edition/bridge provisions and applicability require confirmation.",
            "No NSCP bridge load combinations are pre-generated until load categories and governing clauses are verified.",
        ],
    }


def _floorbeam_load_geometry(model: dict[str, Any]):
    """Index transverse FLOOR_BEAM segments by their longitudinal station."""
    stations: dict[float, list[dict[str, Any]]] = defaultdict(list)
    for member in model["members"]:
        if member["group"] != "FLOOR_BEAM":
            continue
        p1 = np.asarray(model["nodes"][member["i"]], dtype=float)
        p2 = np.asarray(model["nodes"][member["j"]], dtype=float)
        if abs(p2[0] - p1[0]) > 1e-5 or abs(p2[2] - p1[2]) > 1e-5:
            continue
        x = round(float((p1[0] + p2[0]) / 2.0), 6)
        stations[x].append(member)
    station_x = sorted(stations)
    if len(station_x) < 2:
        raise ValueError("The model does not contain enough transverse FLOOR_BEAM stations to build bridge traffic-load demonstrations.")
    return stations, station_x


def _station_interpolation_weights(station_x: list[float], x: float) -> list[tuple[float, float]]:
    """Linear interpolation of an axle action between neighboring floorbeam stations."""
    if x < station_x[0] - 1e-7 or x > station_x[-1] + 1e-7:
        raise ValueError(f"Requested vehicle position x={x:.3f} m lies outside the floorbeam model.")
    for sx in station_x:
        if abs(sx - x) <= 1e-7:
            return [(sx, 1.0)]
    for xa, xb in zip(station_x[:-1], station_x[1:]):
        if xa < x < xb:
            t = (x - xa) / (xb - xa)
            return [(xa, 1.0 - t), (xb, t)]
    raise ValueError(f"Could not interpolate floorbeam stations at x={x:.3f} m.")


def _floorbeam_point_load(model, stations, station_x, x, y, total_downward_N):
    """Place a vertical wheel-line action on a transverse floorbeam segment.

    The wheel action is shared between adjacent longitudinal floorbeam stations
    by linear interpolation, then applied as a point load on the appropriate
    left/right half of the floorbeam. This is an explicit grillage idealization.
    """
    out = []
    for sx, longitudinal_weight in _station_interpolation_weights(station_x, x):
        if longitudinal_weight <= 1e-12:
            continue
        found = False
        for member in stations[sx]:
            p1 = np.asarray(model["nodes"][member["i"]], dtype=float)
            p2 = np.asarray(model["nodes"][member["j"]], dtype=float)
            ymin, ymax = sorted((float(p1[1]), float(p2[1])))
            if ymin - 1e-8 <= y <= ymax + 1e-8 and abs(p2[1] - p1[1]) > 1e-8:
                ratio = (y - p1[1]) / (p2[1] - p1[1])
                if -1e-8 <= ratio <= 1.0 + 1e-8:
                    out.append({
                        "member_id": int(member["id"]),
                        "distance_m": float(np.clip(ratio, 0.0, 1.0) * member["length"]),
                        "px_N": 0.0, "py_N": 0.0,
                        "pz_N": -0.5 * total_downward_N * longitudinal_weight,
                        "system": "global",
                    })
                    found = True
                    break
        if not found:
            raise ValueError(f"No FLOOR_BEAM member at station x={sx:.3f} m spans wheel line y={y:.3f} m.")
    return out


def _main_span_bounds(model):
    """Return conceptual main-span bounds inferred from the model envelope.

    457.2 m main span and 99.0 m anchor-arm offsets are historical reference
    dimensions used only to position the demonstration load cases. The imported
    node geometry is conceptual and is not surveyed/as-built geometry.
    """
    xs = [p[0] for p in model["nodes"].values()]
    x_min, x_max = min(xs), max(xs)
    model_length = x_max - x_min
    reference_main_span = 457.2
    if model_length <= reference_main_span:
        return x_min, x_max, model_length
    anchor_offset = (model_length - reference_main_span) / 2.0
    return x_min + anchor_offset, x_max - anchor_offset, reference_main_span


def _make_lane_point_loads(model, stations, station_x, x_start, x_end,
                           lane_udl_N_per_m, concentrated_N):
    """Convert one longitudinal lane UDL plus one point load to floorbeam loads."""
    point_loads = []
    wheel_lines = (-0.90, 0.90)  # 1.80 m wheel-line spacing; demo assumption.
    for idx, sx in enumerate(station_x):
        cell_left = sx if idx == 0 else 0.5 * (station_x[idx - 1] + sx)
        cell_right = sx if idx == len(station_x) - 1 else 0.5 * (sx + station_x[idx + 1])
        tributary = max(0.0, min(cell_right, x_end) - max(cell_left, x_start))
        if tributary <= 1e-9:
            continue
        station_resultant = lane_udl_N_per_m * tributary
        for y in wheel_lines:
            point_loads.extend(_floorbeam_point_load(
                model, stations, station_x, sx, y, station_resultant
            ))
    if concentrated_N:
        x_mid = 0.5 * (x_start + x_end)
        for y in wheel_lines:
            point_loads.extend(_floorbeam_point_load(
                model, stations, station_x, x_mid, y, concentrated_N
            ))
    return point_loads


def _scale_point_loads(loads, factor):
    scaled = []
    for load in loads:
        item = dict(load)
        for key in ("px_N", "py_N", "pz_N"):
            item[key] = float(item.get(key, 0.0)) * factor
        scaled.append(item)
    return scaled


def _build_nscp_reference_demo_loads(model):
    """Build traceable legacy-bridge-code teaching loads for the conceptual model.

    Reference basis: NSCP Volume II—Bridges, 2nd Ed. (1997), with AASHTO
    Standard Specifications for Highway Bridges, 16th Ed. (1996), as cited by
    published bridge general notes. This is not a claim that these are the
    current or legally applicable criteria for Howrah Bridge.
    """
    stations, station_x = _floorbeam_load_geometry(model)
    x_start, x_end, main_span_L = _main_span_bounds(model)
    x_mid = 0.5 * (x_start + x_end)
    wheel_spacing = 1.80
    wheel_lines = (-wheel_spacing / 2.0, wheel_spacing / 2.0)

    # Approximate NSCP Vol II / AASHTO MS18 (HS20) standard truck.
    # Axles: 36, 144, 144 kN. The rear spacing is selected at the minimum
    # 4.27 m in the permitted 4.27–9.15 m range; this is not a moving-load search.
    axle_loads_N = (36_000.0, 144_000.0, 144_000.0)
    axle_spacing_m = (4.27, 4.27)
    axle_x = (x_mid - sum(axle_spacing_m), x_mid - axle_spacing_m[1], x_mid)
    truck_points = []
    for xa, axle_load in zip(axle_x, axle_loads_N):
        for y in wheel_lines:
            truck_points.extend(_floorbeam_point_load(
                model, stations, station_x, xa, y, axle_load
            ))

    # Legacy NSCP Vol II Article 3.8.2 impact expression in SI units:
    # I = 15.24/(L+38.1), capped at 0.30. The assumed L is the approximate
    # 457.2 m main span. The actual loaded length depends on the member/effect.
    impact_factor = min(0.30, 15.24 / (main_span_L + 38.1))
    truck_impact_points = _scale_point_loads(truck_points, impact_factor)

    # NSCP Vol II MS18 lane load: 9.4 kN/m plus the distinct concentrated
    # load for moment (80 kN) or shear (116 kN). The alternatives are separate;
    # truck and lane loading are never added together in one combination.
    lane_udl = 9_400.0
    lane_moment_points = _make_lane_point_loads(
        model, stations, station_x, x_start, x_end, lane_udl, 80_000.0
    )
    lane_shear_points = _make_lane_point_loads(
        model, stations, station_x, x_start, x_end, lane_udl, 116_000.0
    )
    lane_moment_impact = _scale_point_loads(lane_moment_points, impact_factor)
    lane_shear_impact = _scale_point_loads(lane_shear_points, impact_factor)

    # Wearing surface reference value 1.10 kN/m2, applied over the full
    # 25.0 m modeled deck width through the floorbeam tributary lengths.
    # Full-width coverage is a demo assumption; actual surfacing extent is unknown.
    deck_width = max(p[1] for p in model["nodes"].values()) - min(p[1] for p in model["nodes"].values())
    floorbeam_uniform = []
    wearing_kpa = 1_100.0
    for idx, sx in enumerate(station_x):
        cell_left = sx if idx == 0 else 0.5 * (station_x[idx - 1] + sx)
        cell_right = sx if idx == len(station_x) - 1 else 0.5 * (sx + station_x[idx + 1])
        tributary = max(0.0, cell_right - cell_left)
        if tributary <= 1e-9:
            continue
        line_load = wearing_kpa * tributary  # N/m along transverse floorbeam
        for member in stations[sx]:
            floorbeam_uniform.append({
                "member_id": int(member["id"]),
                "wx_N_m": 0.0, "wy_N_m": 0.0, "wz_N_m": -line_load,
                "system": "global",
            })

    # Braking: 5% of the lane loading without impact, applied +X. The
    # equivalent horizontal action is placed on the center deck chord and
    # includes the code reference 1.80 m load height as an MY couple.
    # A single centered lane is assumed; multiple-lane distribution is omitted.
    center_nodes = {}
    for member in model["members"]:
        if member["group"] != "DECK_CHORD":
            continue
        for nid in (member["i"], member["j"]):
            x, y, z = model["nodes"][nid]
            if abs(y) <= 1e-6 and abs(z - 27.0) <= 1e-5:
                center_nodes[nid] = float(x)
    center_line = sorted(((x, nid) for nid, x in center_nodes.items()))
    brake_nodal = []
    if len(center_line) >= 2:
        # Tributary length of each centerline chord node, clipped to main span.
        for idx, (x, nid) in enumerate(center_line):
            left = x if idx == 0 else 0.5 * (center_line[idx - 1][0] + x)
            right = x if idx == len(center_line) - 1 else 0.5 * (x + center_line[idx + 1][0])
            tributary = max(0.0, min(right, x_end) - max(left, x_start))
            fx = 0.05 * lane_udl * tributary
            if fx > 0:
                brake_nodal.append({"node_id": nid, "fx_N": fx, "fy_N": 0.0, "fz_N": 0.0,
                                    "mx_Nm": 0.0, "my_Nm": 1.80 * fx, "mz_Nm": 0.0})
        # 5% of the lane's 80 kN moment concentrated load, distributed to
        # neighboring centerline nodes by linear interpolation.
        p_brake = 0.05 * 80_000.0
        for (xa, na), (xb, nb) in zip(center_line[:-1], center_line[1:]):
            if xa <= x_mid <= xb:
                t = (x_mid - xa) / (xb - xa)
                for nid, weight in ((na, 1.0 - t), (nb, t)):
                    fx = p_brake * weight
                    brake_nodal.append({"node_id": nid, "fx_N": fx, "fy_N": 0.0, "fz_N": 0.0,
                                        "mx_Nm": 0.0, "my_Nm": 1.80 * fx, "mz_Nm": 0.0})
                break

    sf_case_id = 10
    eq_case_id = 11
    wind_case_id = 12
    sidewalk_case_id = 13
    temp_case_id = 14
    cases = [
        {"id": 1, "name": "DEAD — structural self-weight", "category": "DEAD",
         "self_weight_factor": 1.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": [],
         "status": "DEMO: density 7,850 kg/m3; section areas remain synthetic placeholders."},
        {"id": 2, "name": "DEAD — wearing surface 1.10 kN/m2", "category": "DEAD",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": floorbeam_uniform,
         "point_member_loads": [],
         "status": "REFERENCE VALUE from published bridge design notes citing NSCP Vol II 1997; applied over full 25 m model width as a demo assumption."},
        {"id": 3, "name": "LIVE — MS18/HS20 stationary truck", "category": "LIVE",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": truck_points,
         "status": "NSCP Vol II 1997 / AASHTO 16th Ed reference truck: 36/144/144 kN axles; one centered lane; fixed illustrative position; not a moving-load envelope."},
        {"id": 4, "name": f"IMPACT — MS18 truck increment ({impact_factor*100:.2f}%)", "category": "IMPACT",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": truck_impact_points,
         "status": f"I=15.24/(L+38.1), capped at 0.30; L={main_span_L:.1f} m assumed. Effect-specific loaded length may differ."},
        {"id": 5, "name": "LIVE — MS18 lane, moment case (9.4 kN/m + 80 kN)", "category": "LIVE",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": lane_moment_points,
         "status": "Legacy MS18 lane alternative: 9.4 kN/m plus 80 kN moment concentration; one lane; simplified single placement."},
        {"id": 6, "name": f"IMPACT — MS18 lane moment increment ({impact_factor*100:.2f}%)", "category": "IMPACT",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": lane_moment_impact,
         "status": "Impact increment for the separate lane-moment case; uses the assumed 457.2 m main-span length."},
        {"id": 7, "name": "LIVE — MS18 lane, shear case (9.4 kN/m + 116 kN)", "category": "LIVE",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": lane_shear_points,
         "status": "Legacy MS18 lane alternative: 9.4 kN/m plus 116 kN shear concentration; one lane; simplified single placement."},
        {"id": 8, "name": f"IMPACT — MS18 lane shear increment ({impact_factor*100:.2f}%)", "category": "IMPACT",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": lane_shear_impact,
         "status": "Impact increment for the separate lane-shear case; uses the assumed 457.2 m main-span length."},
        {"id": 9, "name": "LONGITUDINAL — 5% MS18 lane braking (no impact)", "category": "LONGITUDINAL",
         "self_weight_factor": 0.0, "nodal_loads": brake_nodal, "uniform_member_loads": [], "point_member_loads": [],
         "status": "NSCP Vol II Art. 3.9 reference: 5% of lane load + moment concentration, without impact; one lane, +X, 1.80 m load-height couple."},
        {"id": sf_case_id, "name": "STREAM FLOW — unassigned (SF=0 demo placeholder)", "category": "HYDRAULIC",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": [],
         "assumed_zero": True,
         "status": "UNASSIGNED: no river velocity, water level, debris or hydraulic load basis. Zero only for partial demo combinations; add verified hydraulic actions here when available."},
        {"id": eq_case_id, "name": "EARTHQUAKE — unassigned", "category": "SEISMIC",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": [],
         "enabled": False, "status": "DISABLED: site seismic hazard, ground conditions and support/link behavior are not established."},
        {"id": wind_case_id, "name": "WIND — unassigned", "category": "WIND",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": [],
         "enabled": False, "status": "DISABLED: design wind speed, exposure, gust, aerodynamic coefficients and wind directions are not established."},
        {"id": sidewalk_case_id, "name": "SIDEWALK LIVE LOAD — unassigned", "category": "PEDESTRIAN",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": [],
         "enabled": False, "status": "DISABLED: sidewalk width and long-span pedestrian-load reduction have not been established for this model."},
        {"id": temp_case_id, "name": "TEMPERATURE — unassigned", "category": "TEMPERATURE",
         "self_weight_factor": 0.0, "nodal_loads": [], "uniform_member_loads": [], "point_member_loads": [],
         "enabled": False, "status": "DISABLED: site temperature range, installation temperature and deck gradient are unknown."},
    ]

    D, DW, LT, IT, LLM, ILM, LLS, ILS, BR = range(1, 10)
    SF, EQ = sf_case_id, eq_case_id
    gI = 1.3
    live_I = 1.3 * 1.67
    live_IB = 1.3 * 1.0
    combinations = [
        {"id": 1, "name": "NSCP Vol II 1997 Group I — MS18 truck (SF=0 partial demo)",
         "factors": {str(D): gI, str(DW): gI, str(LT): live_I, str(IT): live_I, str(SF): gI},
         "enabled": True, "complete": False,
         "basis": "1.3[1.0D + 1.67(L+I) + 1.0SF]; SF is explicitly assumed zero in this partial demo."},
        {"id": 2, "name": "NSCP Vol II 1997 Group IB — MS18 truck (SF=0 partial demo)",
         "factors": {str(D): gI, str(DW): gI, str(LT): live_IB, str(IT): live_IB, str(SF): gI},
         "enabled": True, "complete": False,
         "basis": "1.3[1.0D + 1.0(L+I) + 1.0SF]; SF is explicitly assumed zero in this partial demo."},
        {"id": 3, "name": "NSCP Vol II 1997 Group I — MS18 lane moment (SF=0 partial demo)",
         "factors": {str(D): gI, str(DW): gI, str(LLM): live_I, str(ILM): live_I, str(SF): gI},
         "enabled": True, "complete": False,
         "basis": "1.3[1.0D + 1.67(L+I) + 1.0SF]; lane moment alternative, single point-load placement; SF=0 demo."},
        {"id": 4, "name": "NSCP Vol II 1997 Group IB — MS18 lane moment (SF=0 partial demo)",
         "factors": {str(D): gI, str(DW): gI, str(LLM): live_IB, str(ILM): live_IB, str(SF): gI},
         "enabled": True, "complete": False,
         "basis": "1.3[1.0D + 1.0(L+I) + 1.0SF]; lane moment alternative; SF=0 demo."},
        {"id": 5, "name": "NSCP Vol II 1997 Group I — MS18 lane shear (SF=0 partial demo)",
         "factors": {str(D): gI, str(DW): gI, str(LLS): live_I, str(ILS): live_I, str(SF): gI},
         "enabled": True, "complete": False,
         "basis": "1.3[1.0D + 1.67(L+I) + 1.0SF]; lane shear alternative, single point-load placement; SF=0 demo."},
        {"id": 6, "name": "NSCP Vol II 1997 Group IB — MS18 lane shear (SF=0 partial demo)",
         "factors": {str(D): gI, str(DW): gI, str(LLS): live_IB, str(ILS): live_IB, str(SF): gI},
         "enabled": True, "complete": False,
         "basis": "1.3[1.0D + 1.0(L+I) + 1.0SF]; lane shear alternative; SF=0 demo."},
        {"id": 7, "name": "NSCP Vol II 1997 Group VII — EQ + SF template (DISABLED)",
         "factors": {str(D): gI, str(DW): gI, str(SF): gI, str(EQ): gI},
         "enabled": False, "complete": False,
         "disabled_reason": "Group VII is not runnable: earthquake and stream-flow actions are unassigned. Establish site-specific seismic and hydraulic criteria before using this combination.",
         "basis": "1.3[1.0D + 1.0SF + EQ]; formula template only, not runnable."},
    ]
    assumptions = {
        "reference_code": "NSCP Volume II — Bridges, 2nd Edition (1997)",
        "companion_reference": "AASHTO Standard Specifications for Highway Bridges, 16th Edition (1996), cited in published bridge general notes",
        "method": "Legacy load-factor design reference; not NSCP 2015 Volume I building combinations",
        "main_span_assumed_m": main_span_L,
        "main_span_start_x_assumed_m": x_start,
        "main_span_end_x_assumed_m": x_end,
        "impact_formula": "I = min(0.30, 15.24/(L+38.1))",
        "impact_factor_demo": impact_factor,
        "hs20_ms18_axles_kN": list(v / 1000 for v in axle_loads_N),
        "truck_axle_positions_x_m": list(axle_x),
        "front_to_rear_spacing_m": axle_spacing_m[0],
        "rear_axle_spacing_m": axle_spacing_m[1],
        "wheel_line_spacing_assumed_m": wheel_spacing,
        "lane_load_kN_per_m": lane_udl / 1000,
        "lane_concentrated_for_moment_kN": 80.0,
        "lane_concentrated_for_shear_kN": 116.0,
        "loaded_lane_width_reference_m": 3.0,
        "wearing_surface_kN_per_m2": wearing_kpa / 1000,
        "modeled_deck_width_assumed_m": deck_width,
        "braking_fraction": 0.05,
        "braking_load_height_assumed_m": 1.80,
        "stream_flow_demo_assumption": "SF=0 only to permit partial Group I/IB teaching combinations; not a complete load combination.",
        "traffic_distribution": "one centered lane; axle loads shared to two wheel lines and interpolated to adjacent floorbeam stations; no lane-count reduction or moving-load envelope.",
        "geometry_note": "main span and loaded length are inferred from approximate model geometry/reference dimensions, not as-built survey data.",
    }
    return cases, combinations, assumptions


def apply_demo_defaults(model: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Populate editable tutorial properties plus legacy NSCP bridge-load demos.

    All material/section/restraint values remain synthetic. Loads and factors
    are based on legacy NSCP Vol II 1997 / AASHTO 16th Ed reference examples,
    mapped onto the conceptual CSV geometry with explicitly stated assumptions.
    This is not an actual Howrah Bridge assessment or a current code check.
    """
    groups = sorted({m["group"] for m in model["members"]})
    data["schema_version"] = 3
    data["materials"] = json.loads(json.dumps(DEMO_MATERIAL))
    data["sections"] = {}
    data["group_assignments"] = {}
    for group in groups:
        A, Iy, Iz, J = DEMO_SECTION_PROFILES.get(group, (25000.0, 4.0e9, 2.0e9, 1.0e9))
        section_id = f"DEMO_{group}"
        data["sections"][section_id] = {
            "A_mm2": A, "Iy_mm4": Iy, "Iz_mm4": Iz, "J_mm4": J,
            "status": "HYPOTHETICAL DEMO DEFAULT — NOT A BRIDGE SECTION",
            "source_note": "Synthetic tutorial placeholder. Replace with verified section schedule.",
        }
        data["group_assignments"][group] = {
            "material_id": "DEMO_STEEL", "section_id": section_id,
            "element_type": "FRAME", "beta_deg": 0.0,
            "release_i": "000000", "release_j": "000000",
            "status": "HYPOTHETICAL DEMO DEFAULT — REVIEW BEFORE ENGINEERING USE",
        }

    # Provisional restraints retained solely as a software demonstration.
    support_restraints = {}
    base_nodes = set()
    min_z = min(p[2] for p in model["nodes"].values())
    for support in model["supports"]:
        nid = int(support["node_id"])
        if abs(model["nodes"][nid][2] - min_z) < 1e-6:
            base_nodes.add(nid)
    for support in model["supports"]:
        nid = int(support["node_id"])
        flags = [True] * 6 if nid in base_nodes else [True, True, True, False, False, False]
        support_restraints[str(nid)] = flags
    data["support_restraints"] = support_restraints
    data["support_springs"] = {}
    data["member_overrides"] = {}

    cases, combinations, load_assumptions = _build_nscp_reference_demo_loads(model)
    data["load_cases"] = cases
    data["combinations"] = combinations
    data["demo_loads_version"] = 2
    data["load_assumptions"] = load_assumptions
    data["demo_defaults_loaded"] = True
    data["project_classification"] = "HYPOTHETICAL RESEARCH / SOFTWARE DEMONSTRATION — CONCEPTUAL GEOMETRY, SYNTHETIC PROPERTIES AND PROVISIONAL RESTRAINTS"
    data["code_basis"] = (
        "Legacy reference demo: NSCP Volume II—Bridges, 2nd Ed. (1997), with AASHTO Standard Specifications for Highway Bridges, 16th Ed. (1996), "
        "as cited in published bridge general notes. This is not NSCP 2015 Volume I building-combination compliance, not verified as current/applicable to Howrah Bridge, and not an actual bridge assessment."
    )
    data["default_assumption_notice"] = (
        "DEMO ONLY. Section profiles, material properties, geometry, and support restraints are hypothetical. "
        "Traffic actions are legacy MS18/HS20 reference examples mapped to the conceptual grillage using one centered lane, "
        "wheel-line spacing and a single static load placement. Wearing surface is applied over the complete modeled deck width. "
        "The assumed 457.2 m main span is not verified as-built. SF is set to zero only in partial Group I/IB demonstrations. "
        "Wind, seismic, sidewalk, temperature and Group VII EQ/SF combinations remain unassigned/disabled. "
        "No results may be used for actual bridge safety, capacity, serviceability, fatigue, construction or code-compliance decisions."
    )
    data["notes"] = [
        "Geometry: 495 nodes / 1,192 members imported from conceptual interpolation; not as-built or survey-verified.",
        "Material DEMO_STEEL and all DEMO_* sections are synthetic educational properties, not Howrah Bridge specifications.",
        "Support restraints are provisional software defaults, not verified bearing or foundation conditions.",
        "Traffic demo reference: NSCP Vol II—Bridges, 2nd Ed. (1997) / AASHTO 16th Ed. (1996) values as reproduced in published bridge notes.",
        "Group I and Group IB factors use 1.3[1.0D + 1.67(L+I) + 1.0SF] and 1.3[1.0D + 1.0(L+I) + 1.0SF]. SF is assumed zero; combinations are partial demonstrations, not complete bridge combinations.",
        "Truck and lane loading are alternatives and are not combined with each other. Lane load uses separate moment and shear concentrated-load values.",
        "Impact is a separate increment using I=min(0.30,15.24/(L+38.1)) and an assumed 457.2 m main span. Actual L depends on the component and effect.",
        "Braking is a separate one-lane demo: 5% of the unimpacted MS18 lane loading, with an assumed 1.80 m load height; no multi-lane reduction is modeled.",
        "No site wind, seismic, hydraulic/stream-flow, sidewalk-width, or temperature data are available; those cases are disabled/unassigned.",
        "This build performs linear first-order analysis only; it does not perform full NSCP bridge member design or capacity checks.",
    ]
    return data


def upgrade_legacy_demo_loads(model: dict[str, Any], data: dict[str, Any]) -> bool:
    """Upgrade only an untouched Rev 5.1 starter load set, preserving user properties.

    User-created/edited load cases are never overwritten automatically.
    """
    if not data.get("demo_defaults_loaded") or int(data.get("demo_loads_version", 0)) >= 2:
        return False
    old_cases = data.get("load_cases", [])
    old_combos = data.get("combinations", [])
    stock_signature = (
        len(old_cases) == 2 and len(old_combos) == 1
        and old_cases[0].get("id") == 1
        and old_cases[0].get("name") == "DEMO — 1 kN vertical solver check"
        and float(old_cases[0].get("self_weight_factor", -1)) == 0.0
        and len(old_cases[0].get("nodal_loads", [])) == 1
        and abs(float(old_cases[0]["nodal_loads"][0].get("fz_N", 0.0)) + 1000.0) < 1e-9
        and all(abs(float(old_cases[0]["nodal_loads"][0].get(k, 0.0))) < 1e-9
                for k in ("fx_N", "fy_N", "mx_Nm", "my_Nm", "mz_Nm"))
        and not old_cases[0].get("uniform_member_loads")
        and not old_cases[0].get("point_member_loads")
        and old_cases[1].get("id") == 2
        and old_cases[1].get("name") == "DEMO — member self-weight"
        and float(old_cases[1].get("self_weight_factor", -1)) == 1.0
        and not old_cases[1].get("nodal_loads")
        and not old_cases[1].get("uniform_member_loads")
        and not old_cases[1].get("point_member_loads")
        and old_combos[0].get("id") == 1
        and old_combos[0].get("name") == "DEMO — 1.0 unit check + 0.1 self-weight"
        and old_combos[0].get("factors") == {"1": 1.0, "2": 0.1}
    )
    if not stock_signature:
        data["demo_loads_upgrade_available"] = True
        return False
    cases, combinations, assumptions = _build_nscp_reference_demo_loads(model)
    data["load_cases"] = cases
    data["combinations"] = combinations
    data["load_assumptions"] = assumptions
    data["demo_loads_version"] = 2
    data["code_basis"] = (
        "Legacy reference demo: NSCP Volume II—Bridges, 2nd Ed. (1997), with AASHTO Standard Specifications for Highway Bridges, 16th Ed. (1996), "
        "as cited in published bridge general notes. Not verified as current/applicable to Howrah Bridge; not an actual bridge assessment."
    )
    data["default_assumption_notice"] = (
        str(data.get("default_assumption_notice", "")) + " Updated demo load set: legacy NSCP Vol II 1997 / AASHTO 16th Ed reference examples mapped to the conceptual model with explicit assumptions. "
        "Group I/IB have SF=0 partial-demo status; wind, EQ, sidewalk and temperature remain unassigned."
    )
    data.setdefault("notes", []).append("Rev 5.2 upgraded untouched Rev 5.1 demo loads to legacy NSCP Vol II bridge reference examples; custom load sets are never auto-overwritten.")
    return True


def is_pristine_assignment(data: dict[str, Any]) -> bool:
    """True only for a new/empty assignment file, never for an edited project."""
    return (
        not data.get("materials") and not data.get("sections")
        and not data.get("load_cases") and not data.get("combinations")
        and all(v is None for v in data.get("support_restraints", {}).values())
    )


def load_assignments(model: dict[str, Any], path: Path = ASSIGNMENT_FILE) -> dict[str, Any]:
    if not path.exists():
        data = starter_assignments(model)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return data
    data = json.loads(path.read_text(encoding="utf-8"))
    required = ("materials", "sections", "group_assignments", "support_restraints", "load_cases", "combinations")
    for key in required:
        if key not in data:
            raise ValueError(f"Assignment file is missing required key: {key}")
    data.setdefault("support_springs", {})
    data.setdefault("member_overrides", {})
    # Keep newly-added member groups and support locations visible in later model updates.
    for g in sorted({m["group"] for m in model["members"]}):
        data["group_assignments"].setdefault(g, {"material_id": "UNASSIGNED", "section_id": "UNASSIGNED",
            "element_type": "UNASSIGNED", "beta_deg": 0.0, "release_i": "000000", "release_j": "000000"})
    for s in model["supports"]:
        data["support_restraints"].setdefault(str(s["node_id"]), None)
    return data


def save_assignments(data: dict[str, Any], path: Path = ASSIGNMENT_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def effective_member_assignment(data: dict[str, Any], member: dict[str, Any]) -> dict[str, Any]:
    """Merge a group assignment with an optional individual member override."""
    base = dict(data["group_assignments"].get(member["group"], {}))
    override = data.get("member_overrides", {}).get(str(member["id"]), {})
    base.update(override)
    return base


def assignment_audit(model: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    group_counts = Counter(m["group"] for m in model["members"])
    group_missing = {}
    for g, count in group_counts.items():
        unresolved = []
        for member in (m for m in model["members"] if m["group"] == g):
            a = effective_member_assignment(data, member)
            missing = []
            if not a.get("material_id") or a.get("material_id") not in data["materials"]:
                missing.append("material definition")
            if not a.get("section_id") or a.get("section_id") not in data["sections"]:
                missing.append("section definition")
            if a.get("element_type") not in ("FRAME", "TRUSS"):
                missing.append("element formulation")
            if missing: unresolved.extend(missing)
        if unresolved:
            group_missing[g] = {"count": count, "missing": sorted(set(unresolved))}
    # An individual member override can complete a member even when its group
    # is not assigned. Count missing members, not just missing groups.
    missing_member_ids = []
    for member in model["members"]:
        a = effective_member_assignment(data, member)
        if (a.get("material_id") not in data["materials"]
                or a.get("section_id") not in data["sections"]
                or a.get("element_type") not in ("FRAME", "TRUSS")):
            missing_member_ids.append(member["id"])
    support_missing = [int(n) for n, flags in data["support_restraints"].items()
                       if flags is None or len(flags) != 6]
    spring_errors = []
    for nid, spring in data.get("support_springs", {}).items():
        if int(nid) not in model["nodes"] or not isinstance(spring, dict):
            spring_errors.append(nid); continue
        try:
            if any(not math.isfinite(float(v)) or float(v) < 0 for v in spring.values()):
                spring_errors.append(nid)
            if any(k not in DOFS for k in spring): spring_errors.append(nid)
        except (TypeError, ValueError):
            spring_errors.append(nid)
    return {"unassigned_groups": group_missing, "unassigned_supports": support_missing,
            "unassigned_member_count": len(missing_member_ids),
            "unassigned_member_ids": missing_member_ids,
            "invalid_support_springs": spring_errors,
            "material_count": len(data["materials"]), "section_count": len(data["sections"]),
            "load_case_count": len(data["load_cases"]), "combination_count": len(data["combinations"]),
            "demo_defaults_loaded": bool(data.get("demo_defaults_loaded", False)),
            "can_analyze": not missing_member_ids and not support_missing and not spring_errors}


def member_axes(xi, xj, beta_deg=0.0):
    d = np.asarray(xj, dtype=float) - np.asarray(xi, dtype=float)
    L = float(np.linalg.norm(d))
    if L <= 1e-10:
        raise ValueError("Zero-length member encountered.")
    x = d / L
    ref = np.array([0., 0., 1.])
    if np.linalg.norm(np.cross(ref, x)) < 1e-6:
        ref = np.array([1., 0., 0.])
    y = np.cross(ref, x); y /= np.linalg.norm(y)
    z = np.cross(x, y); z /= np.linalg.norm(z)
    if beta_deg:
        b = math.radians(beta_deg)
        y0, z0 = y.copy(), z.copy()
        y = y0 * math.cos(b) + z0 * math.sin(b)
        z = -y0 * math.sin(b) + z0 * math.cos(b)
    return L, np.vstack((x, y, z))


def transformation_matrix(R):
    T = np.zeros((12, 12))
    for k in range(4): T[3*k:3*k+3, 3*k:3*k+3] = R
    return T


def frame_stiffness(E, G, A, Iy, Iz, J, L):
    k = np.zeros((12, 12))
    ea = E*A/L; k[np.ix_([0, 6], [0, 6])] = ea*np.array([[1, -1], [-1, 1]])
    gj = G*J/L; k[np.ix_([3, 9], [3, 9])] = gj*np.array([[1, -1], [-1, 1]])
    c = E*Iz/L**3
    k[np.ix_([1, 5, 7, 11], [1, 5, 7, 11])] = c*np.array([
        [12, 6*L, -12, 6*L], [6*L, 4*L*L, -6*L, 2*L*L],
        [-12, -6*L, 12, -6*L], [6*L, 2*L*L, -6*L, 4*L*L]])
    c = E*Iy/L**3
    k[np.ix_([2, 4, 8, 10], [2, 4, 8, 10])] = c*np.array([
        [12, -6*L, -12, -6*L], [-6*L, 4*L*L, 6*L, 2*L*L],
        [-12, 6*L, 12, 6*L], [-6*L, 2*L*L, 6*L, 4*L*L]])
    return k


def truss_stiffness(E, A, L):
    """3D axial bar stiffness embedded in a 12x12 six-DOF-per-node matrix."""
    k = np.zeros((12, 12)); ea = E*A/L
    k[np.ix_([0, 6], [0, 6])] = ea*np.array([[1., -1.], [-1., 1.]])
    return k


def frame_mass(rho, A, Iy, Iz, L):
    m = np.zeros((12, 12)); ml = rho*A*L
    m[np.ix_([0, 6], [0, 6])] = ml/6*np.array([[2., 1.], [1., 2.]])
    ip = rho*(Iy+Iz)*L
    m[np.ix_([3, 9], [3, 9])] = ip/6*np.array([[2., 1.], [1., 2.]])
    c = ml/420
    m[np.ix_([1, 5, 7, 11], [1, 5, 7, 11])] = c*np.array([
        [156, 22*L, 54, -13*L], [22*L, 4*L*L, 13*L, -3*L*L],
        [54, 13*L, 156, -22*L], [-13*L, -3*L*L, -22*L, 4*L*L]])
    m[np.ix_([2, 4, 8, 10], [2, 4, 8, 10])] = c*np.array([
        [156, -22*L, 54, 13*L], [-22*L, 4*L*L, -13*L, -3*L*L],
        [54, -13*L, 156, 22*L], [13*L, -3*L*L, 22*L, 4*L*L]])
    return m


def truss_mass(rho, A, L):
    """Consistent translational mass matrix for a 3D axial member."""
    m = np.zeros((12, 12)); c = rho*A*L/6.0
    m[np.ix_([0, 1, 2, 6, 7, 8], [0, 1, 2, 6, 7, 8])] = c*np.block([
        [2*np.eye(3), np.eye(3)], [np.eye(3), 2*np.eye(3)]])
    return m


def uniform_load_vector(w_local, L):
    wx, wy, wz = np.asarray(w_local, float)
    f = np.zeros(12)
    f[[0, 6]] = wx*L/2
    f[1] = f[7] = wy*L/2; f[5] = wy*L**2/12; f[11] = -wy*L**2/12
    f[2] = f[8] = wz*L/2; f[4] = -wz*L**2/12; f[10] = wz*L**2/12
    return f


def point_load_vector(P_local, a, L):
    if not 0.0 <= a <= L: raise ValueError(f"Member point-load position {a} outside [0, {L}].")
    px, py, pz = np.asarray(P_local, float); b = L-a; f = np.zeros(12)
    f[0], f[6] = px*b/L, px*a/L
    n1 = b*b*(3*a+b)/L**3; n3 = a*a*(a+3*b)/L**3
    n2 = a*b*b/L**2; n4 = a*a*b/L**2
    f[1], f[5], f[7], f[11] = py*n1, py*n2, py*n3, -py*n4
    f[2], f[4], f[8], f[10] = pz*n1, -pz*n2, pz*n3, pz*n4
    return f


def condense_releases(k, f, release_i, release_j):
    mask = np.array([c == "1" for c in str(release_i)+str(release_j)], dtype=bool)
    if mask.size != 12: raise ValueError("Member releases must be two six-character 0/1 strings.")
    r = np.flatnonzero(mask)
    if not len(r): return k.copy(), f.copy()
    c = np.setdiff1d(np.arange(12), r)
    krr = k[np.ix_(r, r)]
    try:
        inv_krc = np.linalg.solve(krr, k[np.ix_(r, c)])
        inv_fr = np.linalg.solve(krr, f[r])
    except np.linalg.LinAlgError as exc:
        raise ValueError("Selected end releases create a singular release block. Check release pattern.") from exc
    kc = np.zeros_like(k); fc = np.zeros_like(f)
    kc[np.ix_(c, c)] = k[np.ix_(c, c)] - k[np.ix_(c, r)] @ inv_krc
    fc[c] = f[c] - k[np.ix_(c, r)] @ inv_fr
    return kc, fc


def resolve_group_assignment(data, group, member_id=None):
    a = dict(data["group_assignments"].get(group, {}))
    if member_id is not None:
        a.update(data.get("member_overrides", {}).get(str(member_id), {}))
    mid, sid, etype = a.get("material_id"), a.get("section_id"), a.get("element_type")
    if mid not in data["materials"]: raise ValueError(f"Group {group}: material is not assigned or defined.")
    if sid not in data["sections"]: raise ValueError(f"Group {group}: section is not assigned or defined.")
    if etype not in ("FRAME", "TRUSS"): raise ValueError(f"Group {group}: element type must be FRAME or TRUSS.")
    mat, sec = data["materials"][mid], data["sections"][sid]
    E = float(mat["E_MPa"])*1e6; G = float(mat["G_MPa"])*1e6
    rho = float(mat["density_kg_m3"])
    A = float(sec["A_mm2"])*1e-6
    Iy = float(sec.get("Iy_mm4", 0.0))*1e-12
    Iz = float(sec.get("Iz_mm4", 0.0))*1e-12
    J = float(sec.get("J_mm4", 0.0))*1e-12
    if not all(math.isfinite(v) and v > 0 for v in (E, G, rho, A)):
        raise ValueError(f"Group {group}: E, G, density and area must be positive finite values.")
    if etype == "FRAME" and not all(math.isfinite(v) and v > 0 for v in (Iy, Iz, J)):
        raise ValueError(f"Group {group}: FRAME requires positive Iy, Iz and J.")
    if etype == "TRUSS": Iy = Iz = J = 0.0
    ri, rj = a.get("release_i", "000000"), a.get("release_j", "000000")
    if len(ri) != 6 or len(rj) != 6 or any(ch not in "01" for ch in ri+rj):
        raise ValueError(f"Group {group}: releases must be six-character 0/1 strings.")
    if etype == "TRUSS" and (ri != "000000" or rj != "000000"):
        raise ValueError(f"Group {group}: TRUSS does not use frame end-release masks.")
    return {"E": E, "G": G, "rho": rho, "A": A, "Iy": Iy, "Iz": Iz, "J": J,
            "Fy_MPa": float(mat.get("Fy_MPa", 0.0)), "material_id": mid, "section_id": sid,
            "element_type": etype, "beta_deg": float(a.get("beta_deg", 0.0)),
            "release_i": ri, "release_j": rj}


def build_elements(model, data):
    node_ids = sorted(model["nodes"]); index = {n: i for i, n in enumerate(node_ids)}
    elements = []
    for m in model["members"]:
        p = resolve_group_assignment(data, m["group"], m["id"])
        L, R = member_axes(model["nodes"][m["i"]], model["nodes"][m["j"]], p["beta_deg"])
        T = transformation_matrix(R)
        dofs = np.r_[6*index[m["i"]]:6*index[m["i"]]+6, 6*index[m["j"]]:6*index[m["j"]]+6]
        if p["element_type"] == "FRAME":
            k = frame_stiffness(p["E"], p["G"], p["A"], p["Iy"], p["Iz"], p["J"], L)
            mass = frame_mass(p["rho"], p["A"], p["Iy"], p["Iz"], L)
        else:
            k = truss_stiffness(p["E"], p["A"], L)
            mass = truss_mass(p["rho"], p["A"], L)
        elements.append({**m, **p, "L": L, "R": R, "T": T, "dofs": dofs,
                         "k_local": k, "m_local": mass, "f_local": np.zeros(12)})
    return node_ids, index, elements


def assemble(elements, ndof, include_mass=False):
    rows, cols, vals = [], [], []
    F = np.zeros(ndof); M = np.zeros((ndof, ndof)) if include_mass else None
    for e in elements:
        if e["element_type"] == "FRAME":
            kc, fc = condense_releases(e["k_local"], e["f_local"], e["release_i"], e["release_j"])
        else:
            kc, fc = e["k_local"], e["f_local"]
        e["k_cond"], e["f_cond"] = kc, fc
        kg = e["T"].T @ kc @ e["T"]
        d = e["dofs"]
        rows.append(np.repeat(d, 12)); cols.append(np.tile(d, 12)); vals.append(kg.ravel())
        F[d] += e["T"].T @ fc
        if include_mass: M[np.ix_(d, d)] += e["T"].T @ e["m_local"] @ e["T"]
    K = coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                   shape=(ndof, ndof)).tocsr()
    return K, F, M


def load_factor_map(item, data):
    if item["kind"] == "case": return {str(item["id"]): 1.0}
    combos = {str(c["id"]): c for c in data["combinations"]}
    c = combos[str(item["id"])]
    return {str(k): float(v) for k, v in c["factors"].items()}


def assemble_load_vector(model, elements, node_ids, index, data, item, self_weight=True):
    """Assemble nodal and member loads; condense frame releases consistently."""
    ndof = 6*len(node_ids); F = np.zeros(ndof)
    cases = {str(c["id"]): c for c in data["load_cases"]}
    factors = load_factor_map(item, data)
    by_id = {e["id"]: e for e in elements}
    member_f = {e["id"]: np.zeros(12) for e in elements}
    for cid, factor in factors.items():
        if cid not in cases: raise ValueError(f"Combination references missing load case ID {cid}.")
        lc = cases[cid]
        for nl in lc.get("nodal_loads", []):
            nid = int(nl["node_id"])
            if nid not in index: raise ValueError(f"Load case {lc['name']}: unknown node {nid}.")
            vec = np.array([nl.get(k, 0.0) for k in ("fx_N", "fy_N", "fz_N", "mx_Nm", "my_Nm", "mz_Nm")], float)
            F[6*index[nid]:6*index[nid]+6] += factor*vec
        for dl in lc.get("uniform_member_loads", []):
            mid = int(dl["member_id"])
            if mid not in by_id: raise ValueError(f"Load case {lc['name']}: unknown member {mid}.")
            e = by_id[mid]
            w = np.array([dl.get("wx_N_m", 0.0), dl.get("wy_N_m", 0.0), dl.get("wz_N_m", 0.0)], float)
            system = dl.get("system", "global").lower()
            if system == "global": w = e["R"] @ w
            elif system != "local": raise ValueError("Uniform-load system must be global or local.")
            f = uniform_load_vector(w, e["L"])
            if e["element_type"] == "TRUSS" and np.linalg.norm(f[[1,2,3,4,5,7,8,9,10,11]]) > 1e-8:
                raise ValueError(f"Member {mid} is TRUSS; transverse member loads need a separately justified load path or FRAME formulation.")
            member_f[mid] += factor*f
        for pl in lc.get("point_member_loads", []):
            mid = int(pl["member_id"])
            if mid not in by_id: raise ValueError(f"Load case {lc['name']}: unknown member {mid}.")
            e = by_id[mid]
            P = np.array([pl.get("px_N", 0.0), pl.get("py_N", 0.0), pl.get("pz_N", 0.0)], float)
            if pl.get("system", "global").lower() == "global": P = e["R"] @ P
            elif pl.get("system", "global").lower() != "local": raise ValueError("Point-load system must be global or local.")
            f = point_load_vector(P, float(pl["distance_m"]), e["L"])
            if e["element_type"] == "TRUSS" and np.linalg.norm(f[[1,2,3,4,5,7,8,9,10,11]]) > 1e-8:
                raise ValueError(f"Member {mid} is TRUSS; transverse point loads need a separately justified load path or FRAME formulation.")
            member_f[mid] += factor*f
        for tl in lc.get("temperature_member_loads", []):
            mid = int(tl["member_id"])
            if mid not in by_id: raise ValueError(f"Load case {lc['name']}: unknown thermal-load member {mid}.")
            e = by_id[mid]
            dt = float(tl.get("deltaT_C", 0.0))
            alpha = float(tl.get("alpha_per_C", data["materials"].get(e["material_id"], {}).get("alpha_per_C", 0.0)))
            if not math.isfinite(dt) or not math.isfinite(alpha) or alpha < 0:
                raise ValueError(f"Member {mid}: invalid temperature change or thermal expansion coefficient.")
            # Equivalent nodal actions for a uniform free thermal strain.
            eps_t = alpha * dt
            fthermal = np.zeros(12)
            fthermal[0] = -e["E"] * e["A"] * eps_t
            fthermal[6] = +e["E"] * e["A"] * eps_t
            member_f[mid] += factor * fthermal
        if self_weight and float(lc.get("self_weight_factor", 0.0)) != 0:
            swf = factor*float(lc["self_weight_factor"])
            for e in elements:
                wNpm = e["rho"]*e["A"]*GRAVITY*swf
                if e["element_type"] == "FRAME":
                    wglobal = np.array([0.0, 0.0, -wNpm])
                    member_f[e["id"]] += uniform_load_vector(e["R"] @ wglobal, e["L"])
                else:
                    # Axial-only elements receive self-weight as consistent half-end
                    # nodal weights; this avoids assigning transverse bending stiffness.
                    half = -wNpm*e["L"]/2.0
                    F[6*index[e["i"]]+2] += half
                    F[6*index[e["j"]]+2] += half
    # Member loads are condensed using the same release definition as stiffness.
    for e in elements:
        fraw = member_f[e["id"]]
        if e["element_type"] == "FRAME":
            kc, fc = condense_releases(e["k_local"], fraw, e["release_i"], e["release_j"])
        else:
            kc, fc = e["k_local"], fraw
        e["k_cond"], e["f_cond"] = kc, fc
        F[e["dofs"]] += e["T"].T @ fc
    return F


def analyze(model, data, item):
    audit = assignment_audit(model, data)
    if not audit["can_analyze"]:
        raise ValueError(f"Analysis blocked: {audit['unassigned_member_count']} members in unassigned groups and {len(audit['unassigned_supports'])} unassigned supports. Complete the property/support manager first.")
    selected_record = None
    if item["kind"] == "case":
        selected_record = next((c for c in data["load_cases"] if str(c["id"]) == str(item["id"])), None)
        if selected_record is None:
            raise ValueError("Selected load case was not found.")
        if selected_record.get("enabled", True) is False:
            raise ValueError(selected_record.get("disabled_reason", selected_record.get("status", "This load case is disabled until its required project data are supplied.")))
    elif item["kind"] == "combination":
        selected_record = next((c for c in data["combinations"] if str(c["id"]) == str(item["id"])), None)
        if selected_record is None:
            raise ValueError("Selected load combination was not found.")
        if selected_record.get("enabled", True) is False:
            raise ValueError(selected_record.get("disabled_reason", selected_record.get("status", "This load combination is disabled until its required project data are supplied.")))
    else:
        raise ValueError("Analysis item kind must be 'case' or 'combination'.")
    result_item = {**selected_record, "kind": item["kind"]}
    node_ids, index, elements = build_elements(model, data)
    ndof = 6*len(node_ids); K, _, _ = assemble(elements, ndof)
    K_structure = K
    # Translational support springs use N/m; rotational springs use N.m/rad.
    spring_rows, spring_cols, spring_vals = [], [], []
    for nid_s, spring_map in data.get("support_springs", {}).items():
        nid = int(nid_s)
        if nid not in index:
            raise ValueError(f"Support spring references unknown node {nid}.")
        if not isinstance(spring_map, dict):
            raise ValueError(f"Support spring data for node {nid} must be a DOF:value mapping.")
        for dof_name, stiffness in spring_map.items():
            if dof_name not in DOFS:
                raise ValueError(f"Unknown spring DOF {dof_name!r} at node {nid}.")
            kspring = float(stiffness)
            if not math.isfinite(kspring) or kspring < 0:
                raise ValueError(f"Spring stiffness at node {nid} {dof_name} must be finite and non-negative.")
            if kspring > 0:
                gdof = 6*index[nid] + DOFS.index(dof_name)
                spring_rows.append(gdof); spring_cols.append(gdof); spring_vals.append(kspring)
    if spring_vals:
        Ks = coo_matrix((spring_vals, (spring_rows, spring_cols)), shape=(ndof, ndof)).tocsr()
        K = K + Ks
    F = assemble_load_vector(model, elements, node_ids, index, data, item)
    if not np.any(np.abs(F) > 0.0):
        raise ValueError("The selected load case/combination contains no applied load. Add loads or a non-zero self-weight factor before analysis.")
    fixed = np.zeros(ndof, dtype=bool)
    for nid_s, flags in data["support_restraints"].items():
        if flags is None or len(flags) != 6:
            raise ValueError(f"Support at node {nid_s} has no complete six-DOF restraint assignment.")
        nid = int(nid_s)
        if nid not in index: raise ValueError(f"Support node {nid} is not in model.")
        fixed[6*index[nid]:6*index[nid]+6] = np.asarray(flags, bool)
    diag = np.abs(K.diagonal())
    # DOFs absent from every assigned element formulation are inactive, not restraints.
    inactive = np.flatnonzero(diag < max(1.0, float(diag.max(initial=0.0)))*1e-14)
    free = np.flatnonzero((~fixed) & (diag >= max(1.0, float(diag.max(initial=0.0)))*1e-14))
    if not len(free): raise RuntimeError("No active free DOFs remain after restraints.")
    Kff = K[free][:, free].tocsc()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", MatrixRankWarning)
        U = np.zeros(ndof); U[free] = spsolve(Kff, F[free])
        singular_warning = any(issubclass(w.category, MatrixRankWarning) for w in caught)
    if singular_warning or not np.all(np.isfinite(U)):
        raise RuntimeError("Stiffness matrix is singular/non-finite. The model may contain a mechanism, missing restraints, incorrect element types, or invalid releases. This is not proof of stability.")
    solve_residual = Kff @ U[free] - F[free]
    relative_residual = float(np.linalg.norm(solve_residual) / max(np.linalg.norm(F[free]), 1.0))
    if not math.isfinite(relative_residual) or relative_residual > 1e-7:
        raise RuntimeError(f"Linear solve residual is too large ({relative_residual:.3e}). Review conditioning, restraints and section properties.")
    # Report support actions separately from the structural stiffness. For a
    # free DOF restrained by a spring, K_structure*U-F is the spring's reaction
    # on the structure; fixed DOFs contain the conventional fixed-support
    # reactions. Using K_total*U-F here would incorrectly return zero at a
    # free spring DOF and fail the external equilibrium audit.
    R = K_structure @ U - F
    member_results = []
    for e in elements:
        ul = e["T"] @ U[e["dofs"]]
        fend = e["k_cond"] @ ul - e["f_cond"]
        if e["element_type"] == "TRUSS":
            axial = e["E"]*e["A"]/e["L"]*(ul[6]-ul[0])
        else:
            axial = float(fend[6])
        member_results.append({"member_id": e["id"], "group": e["group"],
            "element_type": e["element_type"], "section_id": e["section_id"],
            "material_id": e["material_id"], "length_m": e["L"],
            "axial_tension_positive_N": axial, "end_forces_local": fend})
    # Whole model equilibrium check, including reaction residuals.
    total = (F+R).reshape(-1, 6)
    xyz = np.asarray([model["nodes"][n] for n in node_ids])
    sum_f = total[:, :3].sum(axis=0)
    sum_m = total[:, 3:].sum(axis=0) + np.cross(xyz, total[:, :3]).sum(axis=0)
    force_scale = max(float(np.max(np.abs(F))), 1.0)
    length_scale = max(float(np.max(np.abs(xyz))), 1.0)
    equilibrium = max(float(np.max(np.abs(sum_f))), float(np.max(np.abs(sum_m)))/length_scale) < 1e-6*force_scale
    return {"item": result_item, "node_ids": node_ids, "U": U, "F": F, "reactions": R,
            "member_results": member_results, "sum_force_N": sum_f, "sum_moment_Nm": sum_m,
            "equilibrium_ok": bool(equilibrium), "inactive_dofs": inactive,
            "solve_relative_residual": relative_residual,
            "fixed": fixed, "index": index, "elements": elements,
            "support_springs": data.get("support_springs", {}),
            "project_classification": data.get("project_classification", "USER-DEFINED PROJECT INPUTS"),
            "default_assumption_notice": data.get("default_assumption_notice", "No automatic defaults recorded."),
            "load_basis_notice": data.get("code_basis", "No code/load basis recorded."),
            "load_assumptions": data.get("load_assumptions", {}),
            "item_status": selected_record.get("status", selected_record.get("basis", "")),
            "partial_combination": bool(item["kind"] == "combination" and selected_record.get("complete") is False)}


# Additive Week 3 preflight, preserving the exact R03 numerical analyze() body.
_analyze_r03 = analyze

def analyze(model, data, item):
    from loading_validation import validate_selected_loads
    validate_selected_loads(model, data, item)
    return _analyze_r03(model, data, item)


def modal_analysis(model, data, n_modes=5):
    """Small/medium model eigenvalue analysis using a sparse generalized solve.

    Returns elastic frequencies and mass-normalized mode vectors. This is a
    linear undamped eigenvalue analysis, not a seismic response-spectrum check.
    """
    from scipy.sparse import diags
    audit = assignment_audit(model, data)
    if not audit["can_analyze"]:
        raise ValueError("Modal analysis blocked: assign every member's material, section and formulation, and all support restraints first.")
    node_ids, index, elements = build_elements(model, data)
    if any(e["release_i"] != "000000" or e["release_j"] != "000000" for e in elements):
        raise ValueError("Modal analysis is blocked when member-end releases are present because the current consistent-mass formulation does not yet condense released-end mass DOFs. Use an unreleased tutorial model or a separately validated modal model.")
    ndof = 6 * len(node_ids)
    K, _, _ = assemble(elements, ndof)
    # Assemble consistent element mass sparsely to avoid a dense ndof x ndof array.
    rows, cols, vals = [], [], []
    for e in elements:
        d = e["dofs"]
        mg = e["T"].T @ e["m_local"] @ e["T"]
        rows.append(np.repeat(d, 12)); cols.append(np.tile(d, 12)); vals.append(mg.ravel())
    M = coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                   shape=(ndof, ndof)).tocsr()
    fixed = np.zeros(ndof, dtype=bool)
    for nid_s, flags in data["support_restraints"].items():
        if flags is None or len(flags) != 6:
            raise ValueError(f"Modal analysis blocked: support at node {nid_s} has no six-DOF restraints.")
        fixed[6*index[int(nid_s)]:6*index[int(nid_s)]+6] = np.asarray(flags, bool)
    # Springs contribute to modal stiffness as well.
    spr = np.zeros(ndof)
    for nid_s, mp in data.get("support_springs", {}).items():
        for name, kval in mp.items(): spr[6*index[int(nid_s)] + DOFS.index(name)] += float(kval)
    if np.any(spr): K = K + diags(spr, format="csr")
    kdiag = np.abs(K.diagonal())
    mdiag = np.abs(M.diagonal())
    tol_k = max(float(kdiag.max(initial=0.0)), 1.0) * 1e-14
    tol_m = max(float(mdiag.max(initial=0.0)), 1.0) * 1e-14
    active = (kdiag > tol_k) & (mdiag > tol_m) & (~fixed)
    free = np.flatnonzero(active)
    if free.size <= 2:
        raise RuntimeError("Not enough active free DOFs for modal analysis.")
    k = min(int(n_modes), free.size - 1)
    Kff, Mff = K[free][:, free].tocsc(), M[free][:, free].tocsc()
    try:
        w2, phi = eigsh(Kff, k=k, M=Mff, sigma=0.0, which="LM")
    except Exception as exc:
        raise RuntimeError(f"Modal eigenvalue solve failed; check restraints, mass and stability: {exc}") from exc
    order = np.argsort(w2)
    w2, phi = w2[order], phi[:, order]
    if np.any(w2 <= 0):
        raise RuntimeError("One or more non-positive eigenvalues were found. The model may be unstable or have mechanisms.")
    omega = np.sqrt(w2)
    frequencies = omega / (2*np.pi)
    shapes = np.zeros((ndof, len(frequencies)))
    shapes[free] = phi
    return {"frequencies_hz": frequencies, "periods_s": 1.0/frequencies,
            "mode_shapes": shapes, "node_ids": node_ids, "free_dofs": free}


def enrich_analysis_result_for_reporting(result, model, data):
    """Attach presentation metadata needed by the organized report/exporters.

    This helper derives counts, support definitions, bounds and applied
    load-case factors from existing model inputs. It does not modify any
    calculated response quantities or analysis calculations.
    """
    item = result.get("item", {})
    factors = load_factor_map(item, data)
    case_lookup = {str(c["id"]): c for c in data.get("load_cases", [])}
    load_case_details = []
    for cid, factor in factors.items():
        lc = case_lookup.get(str(cid))
        if lc is None:
            raise ValueError(f"Result reporting cannot find referenced load case {cid}.")
        load_case_details.append({
            "id": int(cid),
            "factor": float(factor),
            "name": lc.get("name", "Unnamed load case"),
            "category": lc.get("category", "USER_DEFINED"),
            "self_weight_factor": float(lc.get("self_weight_factor", 0.0)),
            "nodal_count": len(lc.get("nodal_loads", [])),
            "uniform_count": len(lc.get("uniform_member_loads", [])),
            "point_count": len(lc.get("point_member_loads", [])),
            "temperature_count": len(lc.get("temperature_member_loads", [])),
            "status": lc.get("status", ""),
        })

    fixed = np.asarray(result.get("fixed", []), dtype=bool)
    inactive = set(int(v) for v in np.asarray(result.get("inactive_dofs", []), dtype=int).tolist())
    n_free = sum(1 for i, is_fixed in enumerate(fixed) if not is_fixed and i not in inactive)
    restraints = {
        str(k): (list(v) if v is not None else None)
        for k, v in data.get("support_restraints", {}).items()
    }
    result.update({
        "n_dof": int(6 * len(result.get("node_ids", []))),
        "n_free_dof": int(n_free),
        "n_fixed_dof": int(np.count_nonzero(fixed)),
        "support_nodes": [int(s["node_id"]) for s in model.get("supports", [])],
        "support_restraints": restraints,
        "model_bounds_m": validate_geometry(model).get("bounds_m"),
        "load_case_details": load_case_details,
    })
    return result


def _result_member_envelopes(result):
    """Return signed and absolute local-force envelopes for the current result."""
    specs = [
        ("Vy", 1, 7, "kN"),
        ("Vz", 2, 8, "kN"),
        ("T", 3, 9, "kN.m"),
        ("My", 4, 10, "kN.m"),
        ("Mz", 5, 11, "kN.m"),
    ]
    rows = []
    members = result.get("member_results", [])
    if not members:
        return rows

    # Axial force is recovered separately by the element formulation and is
    # reported tension-positive. The local end-force vector is also retained
    # in the detailed member table without changing its sign convention.
    axial = [(float(m["axial_tension_positive_N"]), m, "Member") for m in members]
    tension = max(axial, key=lambda x: x[0])
    compression = min(axial, key=lambda x: x[0])
    axial_abs = max(axial, key=lambda x: abs(x[0]))
    rows.append({
        "action": "Axial N (member result)", "unit": "kN",
        "max_positive": tension[0] / 1000.0,
        "max_positive_member": tension[1]["member_id"],
        "max_positive_end": "Member",
        "max_negative": compression[0] / 1000.0,
        "max_negative_member": compression[1]["member_id"],
        "max_negative_end": "Member",
        "max_abs": abs(axial_abs[0]) / 1000.0,
        "max_abs_member": axial_abs[1]["member_id"],
        "max_abs_end": "Member",
        "unit_label": "kN (tension +)",
    })
    for name, ii, jj, unit in specs:
        candidates = []
        for m in members:
            fend = np.asarray(m["end_forces_local"], dtype=float)
            candidates.append((float(fend[ii]), m, "i"))
            candidates.append((float(fend[jj]), m, "j"))
        pos = max(candidates, key=lambda x: x[0])
        neg = min(candidates, key=lambda x: x[0])
        ab = max(candidates, key=lambda x: abs(x[0]))
        scale = 1000.0
        rows.append({
            "action": name, "unit": unit,
            "max_positive": pos[0] / scale,
            "max_positive_member": pos[1]["member_id"],
            "max_positive_end": pos[2],
            "max_negative": neg[0] / scale,
            "max_negative_member": neg[1]["member_id"],
            "max_negative_end": neg[2],
            "max_abs": abs(ab[0]) / scale,
            "max_abs_member": ab[1]["member_id"],
            "max_abs_end": ab[2],
            "unit_label": unit,
        })
    return rows


def _result_displacement_summary(result):
    """Calculate translation and rotation maxima with their governing nodes."""
    node_ids = result["node_ids"]
    U = np.asarray(result["U"], dtype=float).reshape(-1, 6)
    summary = {"max_translation_m": 0.0, "max_translation_node": None,
               "max_rotation_rad": 0.0, "max_rotation_node": None,
               "components": []}
    trans = np.linalg.norm(U[:, :3], axis=1)
    rot = np.linalg.norm(U[:, 3:], axis=1)
    if len(node_ids):
        it = int(np.argmax(trans)); ir = int(np.argmax(rot))
        summary["max_translation_m"] = float(trans[it])
        summary["max_translation_node"] = int(node_ids[it])
        summary["max_rotation_rad"] = float(rot[ir])
        summary["max_rotation_node"] = int(node_ids[ir])
    labels = ("UX", "UY", "UZ", "RX", "RY", "RZ")
    units = ("m", "m", "m", "rad", "rad", "rad")
    for j, (label, unit) in enumerate(zip(labels, units)):
        if len(node_ids):
            i = int(np.argmax(np.abs(U[:, j])))
            summary["components"].append({
                "dof": label, "unit": unit, "value": float(U[i, j]),
                "absolute": abs(float(U[i, j])), "node": int(node_ids[i]),
            })
    return summary


def build_static_analysis_report(result):
    """Create a readable, organized text report for the GUI and TXT export."""
    item = result.get("item", {})
    U_summary = _result_displacement_summary(result)
    member_rows = result.get("member_results", [])
    elements = result.get("elements", [])
    element_by_id = {e["id"]: e for e in elements}
    envelope = _result_member_envelopes(result)
    U = np.asarray(result["U"], dtype=float).reshape(-1, 6)
    R = np.asarray(result["reactions"], dtype=float).reshape(-1, 6)
    F = np.asarray(result["F"], dtype=float).reshape(-1, 6)
    lines = []

    def section(title):
        lines.extend(["", title, "-" * max(12, len(title))])

    def kv(label, value):
        lines.append(f"{label:<38} : {value}")

    lines.extend([
        "SANDAGON REV. 5.2 — STRUCTURAL ANALYSIS REPORT",
        "=" * 88,
        "LINEAR-ELASTIC, FIRST-ORDER 3D FRAME / TRUSS ANALYSIS",
        "All forces are reported in kN and moments in kN.m unless otherwise noted.",
    ])

    section("1. ANALYSIS IDENTIFICATION")
    kv("Analysis item", item.get("name", "Not recorded"))
    kv("Analysis type", "Load combination" if item.get("kind") == "combination" else "Load case")
    kv("Item ID", item.get("id", "Not recorded"))
    kv("Project classification", result.get("project_classification", "Not recorded"))
    kv("Code / load basis", result.get("load_basis_notice", "Not recorded"))
    kv("Selected item status", result.get("item_status", "Not recorded"))
    if result.get("partial_combination"):
        kv("Combination completeness", "PARTIAL — not a complete design combination")

    section("2. MODEL AND ELEMENT INFORMATION")
    kv("Number of nodes", f"{len(result.get('node_ids', [])):,}")
    kv("Number of members", f"{len(member_rows):,}")
    frame_count = sum(1 for e in elements if e.get("element_type") == "FRAME")
    truss_count = sum(1 for e in elements if e.get("element_type") == "TRUSS")
    kv("FRAME elements", f"{frame_count:,}")
    kv("TRUSS elements", f"{truss_count:,}")
    groups = Counter(e.get("group", "UNCLASSIFIED") for e in elements)
    kv("Member groups", ", ".join(f"{g} ({n})" for g, n in sorted(groups.items())) or "None")
    bounds = result.get("model_bounds_m")
    if bounds and len(bounds) == 2:
        kv("Model X bounds", f"{bounds[0][0]:.3f} to {bounds[1][0]:.3f} m")
        kv("Model Y bounds", f"{bounds[0][1]:.3f} to {bounds[1][1]:.3f} m")
        kv("Model Z bounds", f"{bounds[0][2]:.3f} to {bounds[1][2]:.3f} m")

    section("3. NUMERICAL SOLUTION AND EQUILIBRIUM CHECKS")
    kv("Global degrees of freedom", f"{result.get('n_dof', 6 * len(result.get('node_ids', []))):,}")
    kv("Active free DOFs solved", f"{result.get('n_free_dof', 'Not recorded')}")
    kv("Restrained DOFs", f"{result.get('n_fixed_dof', int(np.count_nonzero(result.get('fixed', []))))}")
    kv("Inactive DOFs", f"{len(result.get('inactive_dofs', [])):,}")
    kv("Relative linear-solve residual", f"{result.get('solve_relative_residual', float('nan')):.6e}")
    kv("Global equilibrium", "PASS" if result.get("equilibrium_ok") else "REVIEW")
    kv("Residual force X", f"{result['sum_force_N'][0] / 1000:.6f} kN")
    kv("Residual force Y", f"{result['sum_force_N'][1] / 1000:.6f} kN")
    kv("Residual force Z", f"{result['sum_force_N'][2] / 1000:.6f} kN")
    kv("Residual moment X", f"{result['sum_moment_Nm'][0] / 1000:.6f} kN.m")
    kv("Residual moment Y", f"{result['sum_moment_Nm'][1] / 1000:.6f} kN.m")
    kv("Residual moment Z", f"{result['sum_moment_Nm'][2] / 1000:.6f} kN.m")
    lines.append("Note: numerical convergence and equilibrium closure do not validate the model inputs or structural adequacy.")

    section("4. GLOBAL DISPLACEMENT RESULTS")
    kv("Maximum resultant translation", f"{U_summary['max_translation_m']:.6e} m ({U_summary['max_translation_m'] * 1000:.6f} mm)")
    kv("Governing translation node", U_summary["max_translation_node"])
    kv("Maximum resultant rotation", f"{U_summary['max_rotation_rad']:.6e} rad")
    kv("Governing rotation node", U_summary["max_rotation_node"])
    lines.append("")
    lines.append(f"{'DOF':<8}{'Maximum absolute value':>25}{'Unit':>10}{'Governing node':>20}")
    for c in U_summary["components"]:
        value = c["absolute"] * (1000.0 if c["unit"] == "m" else 1.0)
        unit = "mm" if c["unit"] == "m" else c["unit"]
        lines.append(f"{c['dof']:<8}{value:>25.6e}{unit:>10}{c['node']:>20}")

    section("5. SUPPORT REACTION RESULTS")
    support_nodes = set(int(n) for n in result.get("support_nodes", []))
    spring_nodes = set(str(n) for n in result.get("support_springs", {}))
    support_nodes.update(int(n) for n in spring_nodes)
    restraints = result.get("support_restraints", {})
    spring_map = result.get("support_springs", {})
    lines.append(f"{'Node':>8} {'Restraint UX UY UZ RX RY RZ':<22} {'FX (kN)':>12} {'FY (kN)':>12} {'FZ (kN)':>12} {'MX (kN.m)':>12} {'MY (kN.m)':>12} {'MZ (kN.m)':>12}")
    if support_nodes:
        for nid in sorted(support_nodes):
            if nid not in result["index"]:
                continue
            idx = result["index"][nid]
            flags = restraints.get(str(nid))
            mask = "".join("1" if bool(v) else "0" for v in flags) if flags is not None else "SPRING / UNSET"
            vals = R[idx]
            lines.append(f"{nid:>8d} {mask:<30} " + " ".join(f"{v/1000:>12.4f}" for v in vals))
    else:
        lines.append("No support or spring reaction locations were recorded.")
    lines.append("Reaction convention: values are the structural residual K_structure·U − F at restrained DOFs and spring-supported DOFs.")

    section("6. MEMBER FORCE ENVELOPES — CURRENT ANALYSIS ONLY")
    lines.append("Local member axes. Axial member result is tension-positive; end-force components are reported as recovered by the element formulation.")
    lines.append(f"{'Action':<26}{'Maximum +':>14}{'Member / End':>18}{'Maximum -':>14}{'Member / End':>18}{'Max |value|':>14}{'Member / End':>18}")
    for e in envelope:
        p = f"{e['max_positive_member']} / {e['max_positive_end']}"
        n = f"{e['max_negative_member']} / {e['max_negative_end']}"
        a = f"{e['max_abs_member']} / {e['max_abs_end']}"
        lines.append(f"{e['action']:<26}{e['max_positive']:>14.4f}{p:>18}{e['max_negative']:>14.4f}{n:>18}{e['max_abs']:>14.4f}{a:>18}")

    section("7. MEMBERS WITH LARGEST AXIAL FORCE")
    lines.append(f"{'Rank':>5} {'Member':>8} {'Group':<22} {'Element':<8} {'Axial N (kN)':>16} {'Axial stress (MPa)':>20} {'Section':<18}")
    ordered = sorted(member_rows, key=lambda m: abs(float(m["axial_tension_positive_N"])), reverse=True)
    for rank, m in enumerate(ordered[:20], 1):
        e = element_by_id.get(m["member_id"], {})
        stress = float(m["axial_tension_positive_N"]) / max(float(e.get("A", 0.0)), 1e-30) / 1e6
        lines.append(f"{rank:>5d} {m['member_id']:>8d} {m['group']:<22.22} {m['element_type']:<8} {m['axial_tension_positive_N']/1000:>16.4f} {stress:>20.4f} {m['section_id']:<18.18}")
    lines.append("Axial stress is N/A only. No compression buckling, tension rupture, yielding, interaction, fatigue, or capacity check is performed.")

    section("8. LOAD CASES AND COMBINATION FACTORS")
    lines.append(f"{'Case ID':>8} {'Factor':>12} {'Category':<18} {'Load case':<48} {'Self-weight factor':>20}")
    details = result.get("load_case_details", [])
    if details:
        for d in details:
            lines.append(f"{d['id']:>8} {d['factor']:>12.4f} {d.get('category', 'USER_DEFINED'):<18.18} {d['name']:<48.48} {d.get('self_weight_factor', 0.0):>20.4f}")
    else:
        lines.append("Load-case factor detail was not recorded.")

    section("9. ASSUMPTIONS AND LIMITATIONS")
    kv("Default assumptions", result.get("default_assumption_notice", "None recorded"))
    kv("Load assumptions", json.dumps(result.get("load_assumptions", {}), sort_keys=True, default=str))
    lines.extend([
        "",
        "ANALYSIS SCOPE:",
        "• Linear-elastic, first-order 3D frame/truss analysis.",
        "• No geometric nonlinear / P-Delta analysis is included.",
        "• No complete bridge member capacity or code-compliance checks are included.",
        "• The result is conditional on the entered geometry, material properties, sections, releases, supports, springs, and loads.",
        "• A passing numerical equilibrium check is not proof of structural stability or safety.",
        "• For the conceptual Howrah Bridge model, results are not an actual-bridge assessment or certification.",
        "",
        "DETAILED TABLES:",
        "The accompanying Excel workbook contains every node displacement, all support reactions, and all member end-force components.",
        "END OF REPORT",
    ])
    return "\n".join(lines)


def export_report_txt(result, path: Path):
    """Write the organized static-analysis report as a plain-text file."""
    path.write_text(build_static_analysis_report(result), encoding="utf-8")


def export_report_pdf(result, path: Path):
    """Export the current static-analysis report as a paginated PDF.

    The PDF is generated from the same report text used by the TXT exporter.
    It does not add unverified design checks or substitute assumed inputs.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_CENTER
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            SimpleDocTemplate, Paragraph, Spacer, Preformatted, PageBreak
        )
    except ImportError as exc:
        raise RuntimeError("PDF export requires reportlab. Install it with: pip install reportlab") from exc

    report_text = build_static_analysis_report(result)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "SANDAGONTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=15, leading=19, textColor=colors.HexColor("#17365D"),
        alignment=TA_CENTER, spaceAfter=5 * mm
    )
    subtitle_style = ParagraphStyle(
        "SANDAGONSubtitle", parent=styles["Normal"], fontName="Helvetica",
        fontSize=8, leading=11, textColor=colors.HexColor("#526579"),
        alignment=TA_CENTER, spaceAfter=7 * mm
    )
    mono_style = ParagraphStyle(
        "SANDAGONMono", fontName="Courier", fontSize=6.4, leading=8.0,
        textColor=colors.HexColor("#202B36"), leftIndent=0, rightIndent=0,
        spaceAfter=0
    )

    def page_footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor("#CBD5E1"))
        canvas.setLineWidth(0.5)
        canvas.line(18 * mm, 14 * mm, A4[0] - 18 * mm, 14 * mm)
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(18 * mm, 9 * mm, "SANDAGON Rev. 5.2 | Research model — not an actual-bridge safety assessment")
        canvas.drawRightString(A4[0] - 18 * mm, 9 * mm, f"Page {doc.page}")
        canvas.restoreState()

    item = result.get("item", {})
    story = [
        Paragraph("SANDAGON — HOWRAH BRIDGE ANALYSIS", title_style),
        Paragraph(
            f"Automatic calculation report | {item.get('name', 'Analysis item')} | "
            f"Linear-elastic, first-order 3D frame/truss analysis",
            subtitle_style
        ),
        Paragraph(
            "<b>Important limitation:</b> This report is conditional on the supplied conceptual "
            "geometry and user-entered properties, supports, releases and loads. It is not an "
            "assessment, capacity rating, safety determination, or certification of the actual bridge.",
            styles["BodyText"]
        ),
        Spacer(1, 5 * mm),
    ]

    # Keep the existing report wording and numerical tables intact. Use a
    # monospaced, paginated flowable so columns remain aligned in the PDF.
    body = report_text.replace("\t", "    ")
    body = body.replace("•", "-")
    story.append(Preformatted(body, mono_style, maxLineLength=112))
    doc = SimpleDocTemplate(
        str(path), pagesize=A4, rightMargin=17 * mm, leftMargin=17 * mm,
        topMargin=16 * mm, bottomMargin=19 * mm,
        title="SANDAGON Howrah Bridge Analysis Report",
        author="SANDAGON Structural Analysis Software"
    )
    doc.build(story, onFirstPage=page_footer, onLaterPages=page_footer)


def export_results_csv_bundle(result, path: Path):
    """Export result tables as a ZIP bundle of ordinary CSV files."""
    item = result.get("item", {})
    item_id = item.get("id", "")
    item_name = item.get("name", "")
    output = io.BytesIO()

    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        def write_csv(filename, header, rows):
            stream = io.StringIO(newline="")
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(rows)
            archive.writestr(filename, stream.getvalue().encode("utf-8-sig"))

        U = np.asarray(result["U"], dtype=float).reshape(-1, 6)
        nodal_rows = []
        for i, nid in enumerate(result["node_ids"]):
            u = U[i]
            nodal_rows.append([
                nid, *[float(v) for v in u[:3]],
                float(np.linalg.norm(u[:3])),
                *[float(v) for v in u[3:]],
                float(np.linalg.norm(u[3:]))
            ])
        write_csv(
            "nodal_displacements.csv",
            ["node_id", "ux_m", "uy_m", "uz_m", "resultant_translation_m",
             "rx_rad", "ry_rad", "rz_rad", "resultant_rotation_rad"],
            nodal_rows
        )

        support_nodes = set(int(n) for n in result.get("support_nodes", []))
        support_nodes.update(int(n) for n in result.get("support_springs", {}))
        restraints = result.get("support_restraints", {})
        reactions = np.asarray(result["reactions"], dtype=float).reshape(-1, 6)
        reaction_rows = []
        for nid in sorted(support_nodes):
            if nid not in result["index"]:
                continue
            idx = result["index"][nid]
            flags = restraints.get(str(nid))
            mask = "".join("1" if bool(v) else "0" for v in flags) if flags is not None else ""
            reaction_rows.append([nid, mask, *[float(v) for v in reactions[idx]]])
        write_csv(
            "support_reactions.csv",
            ["node_id", "restraint_mask_ux_uy_uz_rx_ry_rz",
             "fx_N", "fy_N", "fz_N", "mx_Nm", "my_Nm", "mz_Nm"],
            reaction_rows
        )

        element_by_id = {e["id"]: e for e in result.get("elements", [])}
        member_rows = []
        for m in result.get("member_results", []):
            e = element_by_id.get(m["member_id"], {})
            member_rows.append([
                m.get("member_id"), m.get("group"), m.get("element_type"),
                m.get("section_id"), m.get("material_id"), m.get("length_m", e.get("L")),
                m.get("axial_tension_positive_N"),
                *[float(value) for value in np.asarray(m["end_forces_local"], dtype=float).reshape(12)]
            ])
        write_csv(
            "member_end_forces.csv",
            ["member_id", "group", "element_type", "section_id", "material_id",
             "length_m", "axial_tension_positive_N", *END_FORCE_NAMES],
            member_rows
        )

        summary_rows = [
            ["analysis_item_id", item_id],
            ["analysis_item_name", item_name],
            ["analysis_kind", item.get("kind", "")],
            ["node_count", len(result.get("node_ids", []))],
            ["member_count", len(result.get("member_results", []))],
            ["equilibrium_ok", result.get("equilibrium_ok")],
            ["solve_relative_residual", result.get("solve_relative_residual")],
            ["residual_fx_N", float(result["sum_force_N"][0])],
            ["residual_fy_N", float(result["sum_force_N"][1])],
            ["residual_fz_N", float(result["sum_force_N"][2])],
            ["residual_mx_Nm", float(result["sum_moment_Nm"][0])],
            ["residual_my_Nm", float(result["sum_moment_Nm"][1])],
            ["residual_mz_Nm", float(result["sum_moment_Nm"][2])],
            ["model_classification", result.get("project_classification", "")],
            ["load_basis_notice", result.get("load_basis_notice", "")],
            ["limitation", "Numerical results do not establish bridge safety, capacity, or code compliance."]
        ]
        write_csv("analysis_summary.csv", ["parameter", "value"], summary_rows)

    Path(path).write_bytes(output.getvalue())


def _style_workbook_sheet(ws, header_row=1, freeze="A2", widths=None):
    """Apply consistent, readable formatting to an analysis workbook sheet."""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    ws.freeze_panes = freeze
    ws.sheet_view.showGridLines = False
    if header_row:
        for cell in ws[header_row]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="24476B")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[header_row].height = 32
    thin = Side(style="hair", color="D7DEE7")
    for row in ws.iter_rows(min_row=header_row + 1 if header_row else 1):
        for cell in row:
            cell.border = Border(bottom=thin)
            if cell.column > 1:
                cell.alignment = Alignment(vertical="center")
    if ws.max_row >= header_row and ws.max_column:
        from openpyxl.utils import get_column_letter
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(ws.max_column)}{ws.max_row}"
    if widths:
        for col, width in widths.items():
            ws.column_dimensions[col].width = width
    else:
        for col in range(1, ws.max_column + 1):
            letter = get_column_letter(col)
            ws.column_dimensions[letter].width = min(34, max(12, max(
                (len(str(ws.cell(r, col).value or "")) for r in range(1, min(ws.max_row, 100) + 1)),
                default=10) + 2))


def export_results_xlsx(result, path: Path):
    """Export a complete, organized structural-analysis workbook."""
    if openpyxl is None:
        raise RuntimeError("Install openpyxl to export Excel results.")
    from openpyxl.styles import Font, PatternFill, Alignment

    wb = openpyxl.Workbook()
    summary = wb.active
    summary.title = "Analysis Summary"
    summary.append(["SANDAGON REV. 5.2 — STRUCTURAL ANALYSIS RESULTS", ""])
    summary.merge_cells("A1:B1")
    summary["A1"].font = Font(bold=True, color="FFFFFF", size=14)
    summary["A1"].fill = PatternFill("solid", fgColor="17365D")
    summary["A1"].alignment = Alignment(vertical="center")
    summary.row_dimensions[1].height = 28
    summary.append(["Parameter", "Result"])
    item = result.get("item", {})
    disp = _result_displacement_summary(result)
    summary_rows = [
        ("Analysis item", item.get("name", "Not recorded")),
        ("Analysis type", "Load combination" if item.get("kind") == "combination" else "Load case"),
        ("Item ID", item.get("id", "Not recorded")),
        ("Project classification", result.get("project_classification", "Not recorded")),
        ("Code / load basis", result.get("load_basis_notice", "Not recorded")),
        ("Selected item status", result.get("item_status", "Not recorded")),
        ("Partial combination", bool(result.get("partial_combination", False))),
        ("Node count", len(result.get("node_ids", []))),
        ("Member count", len(result.get("member_results", []))),
        ("FRAME count", sum(1 for e in result.get("elements", []) if e.get("element_type") == "FRAME")),
        ("TRUSS count", sum(1 for e in result.get("elements", []) if e.get("element_type") == "TRUSS")),
        ("Global DOF count", result.get("n_dof", 6 * len(result.get("node_ids", [])))),
        ("Solved free DOF count", result.get("n_free_dof", "Not recorded")),
        ("Restrained DOF count", result.get("n_fixed_dof", "Not recorded")),
        ("Inactive DOF count", len(result.get("inactive_dofs", []))),
        ("Maximum resultant translation (m)", disp["max_translation_m"]),
        ("Maximum resultant translation (mm)", disp["max_translation_m"] * 1000.0),
        ("Governing translation node", disp["max_translation_node"]),
        ("Maximum resultant rotation (rad)", disp["max_rotation_rad"]),
        ("Governing rotation node", disp["max_rotation_node"]),
        ("Relative linear-solve residual", result.get("solve_relative_residual")),
        ("Global equilibrium", "PASS" if result.get("equilibrium_ok") else "REVIEW"),
        ("Residual FX (N)", float(result["sum_force_N"][0])),
        ("Residual FY (N)", float(result["sum_force_N"][1])),
        ("Residual FZ (N)", float(result["sum_force_N"][2])),
        ("Residual MX (N.m)", float(result["sum_moment_Nm"][0])),
        ("Residual MY (N.m)", float(result["sum_moment_Nm"][1])),
        ("Residual MZ (N.m)", float(result["sum_moment_Nm"][2])),
    ]
    for row in summary_rows:
        summary.append(list(row))
    summary.append(["Interpretation", "Numerical equilibrium and solution residual do not establish model validity, structural stability, member capacity, or code compliance."])
    _style_workbook_sheet(summary, header_row=2, freeze="A3", widths={"A": 38, "B": 110})
    summary.row_dimensions[2].height = 30

    # Full nodal result table.
    ws = wb.create_sheet("Nodal Displacements")
    ws.append(["Node", "UX (m)", "UY (m)", "UZ (m)", "Resultant U (mm)", "RX (rad)", "RY (rad)", "RZ (rad)", "Resultant R (rad)"])
    u_all = np.asarray(result["U"], dtype=float).reshape(-1, 6)
    for i, nid in enumerate(result["node_ids"]):
        u = u_all[i]
        ws.append([nid, *[float(v) for v in u[:3]], float(np.linalg.norm(u[:3]) * 1000.0),
                    *[float(v) for v in u[3:]], float(np.linalg.norm(u[3:]))])
    _style_workbook_sheet(ws, widths={"A": 12, "B": 16, "C": 16, "D": 16, "E": 20, "F": 16, "G": 16, "H": 16, "I": 20})

    # Support reactions, including fixed and spring-supported DOFs.
    ws = wb.create_sheet("Support Reactions")
    ws.append(["Node", "Restraint UX UY UZ RX RY RZ", "FX (kN)", "FY (kN)", "FZ (kN)",
               "MX (kN.m)", "MY (kN.m)", "MZ (kN.m)",
               "kUX (N/m)", "kUY (N/m)", "kUZ (N/m)", "kRX (N.m/rad)", "kRY (N.m/rad)", "kRZ (N.m/rad)"])
    support_nodes = set(int(n) for n in result.get("support_nodes", []))
    support_nodes.update(int(n) for n in result.get("support_springs", {}))
    restraints = result.get("support_restraints", {})
    springs = result.get("support_springs", {})
    reactions = np.asarray(result["reactions"], dtype=float).reshape(-1, 6)
    for nid in sorted(support_nodes):
        if nid not in result["index"]:
            continue
        i = result["index"][nid]
        flags = restraints.get(str(nid))
        mask = "".join("1" if bool(v) else "0" for v in flags) if flags is not None else "UNASSIGNED"
        spring_vals = springs.get(str(nid), {})
        ws.append([nid, mask, *[float(v) / 1000.0 for v in reactions[i]],
                   *[float(spring_vals.get(dof, 0.0)) for dof in DOFS]])
    _style_workbook_sheet(ws, widths={"A": 10, "B": 28, **{c: 16 for c in "CDEFGH"}, **{c: 20 for c in "IJKLMN"}})

    # Complete global force / moment vector used by the static solution.
    # It includes nodal actions plus equivalent nodal actions from member loads.
    ws = wb.create_sheet("Assembled Load Vector")
    ws.append(["Node", "FX (N)", "FY (N)", "FZ (N)", "MX (N.m)", "MY (N.m)", "MZ (N.m)"])
    f_all = np.asarray(result["F"], dtype=float).reshape(-1, 6)
    for i, nid in enumerate(result["node_ids"]):
        ws.append([nid, *[float(v) for v in f_all[i]]])
    _style_workbook_sheet(ws, widths={"A": 12, "B": 18, "C": 18, "D": 18, "E": 20, "F": 20, "G": 20})

    # Full local member end forces and axial stress N/A.
    ws = wb.create_sheet("Member End Forces")
    headers = ["Member", "Group", "Element", "Section", "Material", "Length (m)",
               "Area (mm2)", "Axial N (kN, tension +)", "Axial stress N/A (MPa)"]
    headers += [f"{name} ({'kN' if name.startswith(('N', 'Vy', 'Vz')) else 'kN.m'})" for name in END_FORCE_NAMES]
    ws.append(headers)
    element_by_id = {e["id"]: e for e in result.get("elements", [])}
    for m in result["member_results"]:
        e = element_by_id.get(m["member_id"], {})
        area = float(e.get("A", 0.0))
        axial_stress = float(m["axial_tension_positive_N"]) / area / 1e6 if area > 0 else None
        ws.append([m["member_id"], m["group"], m["element_type"], m["section_id"], m["material_id"],
                   float(m["length_m"]), area * 1e6, float(m["axial_tension_positive_N"]) / 1000.0,
                   axial_stress, *[float(v) / 1000.0 for v in m["end_forces_local"]]])
    _style_workbook_sheet(ws, widths={"A": 10, "B": 22, "C": 12, "D": 20, "E": 20, "F": 14, "G": 16, "H": 22, "I": 22,
                                     **{openpyxl.utils.get_column_letter(c): 16 for c in range(10, 22)}})

    # Per-member axial and local-force envelopes.
    ws = wb.create_sheet("Force Envelopes")
    ws.append(["Action", "Unit", "Maximum positive", "Member", "End", "Maximum negative", "Member", "End",
               "Maximum absolute", "Member", "End"])
    for e in _result_member_envelopes(result):
        ws.append([e["action"], e["unit_label"], e["max_positive"], e["max_positive_member"], e["max_positive_end"],
                   e["max_negative"], e["max_negative_member"], e["max_negative_end"],
                   e["max_abs"], e["max_abs_member"], e["max_abs_end"]])
    _style_workbook_sheet(ws, widths={"A": 28, "B": 18, "C": 18, "D": 12, "E": 12, "F": 18, "G": 12, "H": 12, "I": 18, "J": 12, "K": 12})

    # Effective element assignments for traceability.
    ws = wb.create_sheet("Element Assignments")
    ws.append(["Member", "Group", "Element type", "Material", "Section", "Length (m)", "A (mm2)",
               "Iy (mm4)", "Iz (mm4)", "J (mm4)", "E (MPa)", "G (MPa)", "Density (kg/m3)",
               "Beta (deg)", "Release i", "Release j"])
    for e in result.get("elements", []):
        ws.append([e["id"], e["group"], e["element_type"], e["material_id"], e["section_id"], e["L"],
                   e["A"] * 1e6, e["Iy"] * 1e12, e["Iz"] * 1e12, e["J"] * 1e12,
                   e["E"] / 1e6, e["G"] / 1e6, e["rho"], e.get("beta_deg", 0.0),
                   e.get("release_i", "000000"), e.get("release_j", "000000")])
    _style_workbook_sheet(ws, widths={"A": 10, "B": 22, "C": 14, "D": 18, "E": 18, "F": 14,
                                     **{openpyxl.utils.get_column_letter(c): 16 for c in range(7, 17)}})

    # Factors and selected load-case details.
    ws = wb.create_sheet("Load Combination")
    ws.append(["Case ID", "Factor", "Category", "Load case", "Self-weight factor", "Nodal loads", "Uniform loads",
               "Point loads", "Temperature loads", "Status"])
    for d in result.get("load_case_details", []):
        ws.append([d["id"], d["factor"], d.get("category", "USER_DEFINED"), d["name"],
                   d.get("self_weight_factor", 0.0), d.get("nodal_count", 0), d.get("uniform_count", 0),
                   d.get("point_count", 0), d.get("temperature_count", 0), d.get("status", "")])
    if ws.max_row == 1:
        ws.append(["N/A", 1.0, "Not recorded", "Load factor detail not available", 0, 0, 0, 0, 0, ""])
    _style_workbook_sheet(ws, widths={"A": 12, "B": 12, "C": 18, "D": 52, "E": 20, "F": 14, "G": 14, "H": 14, "I": 18, "J": 70})

    # Equilibrium and numerical diagnostics.
    ws = wb.create_sheet("Equilibrium Checks")
    ws.append(["Check", "Result", "Unit / Interpretation"])
    checks = [
        ("Global force residual X", float(result["sum_force_N"][0]), "N"),
        ("Global force residual Y", float(result["sum_force_N"][1]), "N"),
        ("Global force residual Z", float(result["sum_force_N"][2]), "N"),
        ("Global moment residual X", float(result["sum_moment_Nm"][0]), "N.m"),
        ("Global moment residual Y", float(result["sum_moment_Nm"][1]), "N.m"),
        ("Global moment residual Z", float(result["sum_moment_Nm"][2]), "N.m"),
        ("Equilibrium closure", "PASS" if result.get("equilibrium_ok") else "REVIEW", "Numerical check only"),
        ("Relative linear-solve residual", result.get("solve_relative_residual"), "Dimensionless"),
        ("Inactive DOF count", len(result.get("inactive_dofs", [])), "DOFs omitted from solve"),
    ]
    for row in checks:
        ws.append(list(row))
    _style_workbook_sheet(ws, widths={"A": 38, "B": 24, "C": 48})

    # Assumptions / caveats kept visible in the deliverable.
    ws = wb.create_sheet("Assumptions & Limits")
    ws.append(["Item", "Recorded information"])
    assumption_rows = [
        ("Project classification", result.get("project_classification", "Not recorded")),
        ("Default assumptions", result.get("default_assumption_notice", "Not recorded")),
        ("Load / code basis", result.get("load_basis_notice", "Not recorded")),
        ("Selected item status", result.get("item_status", "Not recorded")),
        ("Partial combination", bool(result.get("partial_combination", False))),
        ("Load assumptions (JSON)", json.dumps(result.get("load_assumptions", {}), sort_keys=True, default=str)),
        ("Analysis formulation", "Linear-elastic, first-order 3D frame/truss analysis"),
        ("Not included", "Geometric nonlinear/P-Delta analysis, complete bridge member capacity checks, fatigue checks, and code-compliance certification."),
        ("Interpretation", "Results depend on the supplied geometry, assigned properties, releases, restraints, springs and load data. Numerical equilibrium is not proof of structural adequacy."),
    ]
    for row in assumption_rows:
        ws.append(list(row))
    _style_workbook_sheet(ws, widths={"A": 34, "B": 120})
    for row in range(3, ws.max_row + 1):
        ws.cell(row, 2).alignment = Alignment(wrap_text=True, vertical="top")
        ws.row_dimensions[row].height = 42

    wb.save(path)



# -------------------- additive drawing / poster exports --------------------
# These exporters use the existing model and assignments only. They do not
# alter the FEM formulation, loads, solver, or stored analysis quantities.
A1_LANDSCAPE_IN = (841.0 / 25.4, 594.0 / 25.4)


def _drawing_assignment_rows(model, data):
    """Summarize existing member assignments for drawing schedules."""
    grouped = defaultdict(list)
    for member in model.get("members", []):
        try:
            assignment = effective_member_assignment(data, member)
        except Exception:
            assignment = {}
        key = (
            str(member.get("group", "UNCLASSIFIED")),
            str(assignment.get("element_type", "UNASSIGNED")),
            str(assignment.get("section_id", member.get("section_id", "UNASSIGNED"))),
            str(assignment.get("material_id", member.get("material_id", "UNASSIGNED"))),
        )
        grouped[key].append(int(member["id"]))

    rows = []
    for (group, element_type, section_id, material_id), ids in sorted(grouped.items()):
        section = data.get("sections", {}).get(section_id, {})
        ids = sorted(ids)
        # A concise representative list is used on the printed schedule;
        # all members are still drawn in the plans/elevations.
        if len(ids) <= 5:
            id_text = ", ".join(str(v) for v in ids)
        else:
            id_text = ", ".join(str(v) for v in (ids[0], ids[1], ids[len(ids)//2], ids[-2], ids[-1])) + ", ..."
        rows.append({
            "group": group, "element_type": element_type,
            "section_id": section_id, "material_id": material_id,
            "count": len(ids), "sample_ids": id_text,
            "A_mm2": section.get("A_mm2", "—"),
            "Iy_mm4": section.get("Iy_mm4", "—"),
            "Iz_mm4": section.get("Iz_mm4", "—"),
            "J_mm4": section.get("J_mm4", "—"),
        })
    return rows


def _drawing_projection(ax, model, horizontal_axis, vertical_axis, title,
                        label_members=False, support_nodes=True, members=None):
    """Draw a true-coordinate 2D projection of the supplied analytical model."""
    from matplotlib.collections import LineCollection

    axis_names = ("X", "Y", "Z")
    node_map = model["nodes"]
    selected_members = list(model.get("members", []) if members is None else members)
    segments = []
    for member in selected_members:
        p1 = np.asarray(node_map[member["i"]], dtype=float)
        p2 = np.asarray(node_map[member["j"]], dtype=float)
        segments.append([[p1[horizontal_axis], p1[vertical_axis]],
                          [p2[horizontal_axis], p2[vertical_axis]]])
    if segments:
        ax.add_collection(LineCollection(segments, colors="#263746", linewidths=1.05,
                                         alpha=0.96, zorder=2))

    if members is None:
        view_node_ids = list(node_map)
    else:
        view_node_ids = sorted({int(member["i"]) for member in selected_members} |
                               {int(member["j"]) for member in selected_members})
    xy = np.asarray([node_map[nid] for nid in view_node_ids], dtype=float)
    if len(xy):
        ax.scatter(xy[:, horizontal_axis], xy[:, vertical_axis], s=5.0,
                   c="#245b85", alpha=0.48, zorder=3)

    if support_nodes:
        support_ids = sorted({int(v["node_id"]) for v in model.get("supports", [])})
        support_xy = [node_map[n] for n in support_ids if n in node_map]
        if support_xy:
            support_xy = np.asarray(support_xy, dtype=float)
            ax.scatter(support_xy[:, horizontal_axis], support_xy[:, vertical_axis],
                       marker="^", s=78, facecolor="#f2b84b", edgecolor="#7a4b00",
                       linewidth=1.0, zorder=5, label="Support location")

    if label_members and selected_members:
        grouped = defaultdict(list)
        for member in selected_members:
            grouped[str(member.get("group", "UNCLASSIFIED"))].append(member)
        label_candidates = []
        for group in sorted(grouped):
            candidates = sorted(grouped[group], key=lambda m: int(m["id"]))
            if candidates:
                label_candidates.append(candidates[len(candidates) // 2])
        if len(label_candidates) > 24:
            keep = np.linspace(0, len(label_candidates) - 1, 24).astype(int)
            label_candidates = [label_candidates[int(i)] for i in keep]
        callout_offsets = [(0, 9), (10, 13), (12, -5), (-10, 13), (-12, -5),
                           (0, -12), (18, 8), (-18, 8), (18, -10), (-18, -10)]
        for callout_index, member in enumerate(label_candidates):
            p1 = np.asarray(node_map[member["i"]], dtype=float)
            p2 = np.asarray(node_map[member["j"]], dtype=float)
            mx = (p1[horizontal_axis] + p2[horizontal_axis]) / 2.0
            my = (p1[vertical_axis] + p2[vertical_axis]) / 2.0
            offset = callout_offsets[callout_index % len(callout_offsets)]
            ax.annotate(str(member["id"]), (mx, my), xytext=offset,
                        textcoords="offset points", fontsize=9.6, color="#a34a18",
                        bbox={"boxstyle": "round,pad=0.18", "fc": "white", "ec": "none", "alpha": 0.86},
                        zorder=6)

    ax.set_title(title, fontsize=16.5, fontweight="bold", loc="left", pad=11, color="#17365d")
    ax.set_xlabel(f"Global {axis_names[horizontal_axis]} coordinate (m)", fontsize=11.5, labelpad=7)
    ax.set_ylabel(f"Global {axis_names[vertical_axis]} coordinate (m)", fontsize=11.5, labelpad=7)
    ax.grid(True, color="#d9e1e8", linewidth=0.7, linestyle="--", zorder=0)
    ax.tick_params(axis="both", labelsize=10.2, length=4, width=0.8, pad=4)
    ax.set_aspect("equal", adjustable="datalim")
    ax.margins(0.055)
    if len(xy):
        hspan = float(np.ptp(xy[:, horizontal_axis]))
        vspan = float(np.ptp(xy[:, vertical_axis]))
        ax.text(0.012, 0.018,
                f"Overall extents: {hspan:.3f} m × {vspan:.3f} m  |  Members shown: {len(selected_members):,}",
                transform=ax.transAxes, fontsize=10.0, color="#526579",
                bbox={"boxstyle": "round,pad=0.32", "fc": "white", "ec": "#d5dde5", "alpha": 0.95})
        # Coordinate-derived reference bubbles; these are not asserted to be
        # original construction grid names because such data are not supplied.
        if horizontal_axis == 0 and len(xy) > 1 and hspan > 1e-9:
            stations = np.unique(np.round(xy[:, horizontal_axis], 3))
            picks = np.unique(np.linspace(0, len(stations)-1, min(7, len(stations))).astype(int))
            for number, station_index in enumerate(picks, 1):
                station = float(stations[station_index])
                ax.annotate(f"X{number}", (station, float(np.max(xy[:, vertical_axis]))),
                            xytext=(0, 10), textcoords="offset points", ha="center", va="bottom",
                            fontsize=9.2, bbox={"boxstyle": "circle,pad=0.34", "fc": "white", "ec": "#7f91a3", "lw": 0.8})
        if vertical_axis == 2 and len(xy) > 1 and vspan > 1e-9:
            levels = np.unique(np.round(xy[:, vertical_axis], 3))
            picks = np.unique(np.linspace(0, len(levels)-1, min(5, len(levels))).astype(int))
            x_edge = float(np.max(xy[:, horizontal_axis]))
            for number, level_index in enumerate(picks, 1):
                level = float(levels[level_index])
                ax.annotate(f"Z{number}", (x_edge, level), xytext=(10, 0),
                            textcoords="offset points", ha="left", va="center", fontsize=8.3,
                            bbox={"boxstyle": "circle,pad=0.34", "fc": "white", "ec": "#7f91a3", "lw": 0.8})
    if support_nodes and model.get("supports"):
        ax.legend(loc="upper right", fontsize=10.0, frameon=True, borderpad=0.7)


def _drawing_sheet_header(fig, heading, subtitle, sheet_number):
    from matplotlib.lines import Line2D
    fig.text(0.035, 0.968, "SANDAGON  |  HOWRAH BRIDGE", fontsize=23,
             fontweight="bold", color="#17365d", va="top")
    fig.text(0.035, 0.922, heading, fontsize=18, fontweight="bold",
             color="#25364a", va="top")
    fig.text(0.965, 0.958, sheet_number, fontsize=18, fontweight="bold",
             color="#245b85", ha="right", va="top")
    fig.text(0.035, 0.883, subtitle, fontsize=11.5, color="#5b6b7b", va="top")
    fig.add_artist(Line2D(
        [0.035, 0.965], [0.858, 0.858], transform=fig.transFigure,
        color="#7f91a3", linewidth=1.1))


def _drawing_sheet_footer(fig, sheet_title, model, data, result=None):
    from matplotlib.lines import Line2D
    metadata = model.get("metadata", {})
    classification = data.get("project_classification", metadata.get("classification", "CONCEPTUAL MODEL"))
    analysis_name = "Geometry only — no analysis result attached"
    if result is not None:
        analysis_name = str(result.get("item", {}).get("name", "Current analysis result"))
    fig.add_artist(Line2D(
        [0.035, 0.965], [0.052, 0.052], transform=fig.transFigure,
        color="#9aa9b7", linewidth=0.8))
    fig.text(0.035, 0.028, f"{sheet_title}  |  {classification}",
             fontsize=10.0, color="#526579", va="center")
    fig.text(0.965, 0.028, f"{analysis_name}  |  SI units  |  {__import__('datetime').date.today().isoformat()}",
             fontsize=9.5, color="#526579", ha="right", va="center")


def _drawing_schedule_table(ax, rows, columns, labels, font_size=11.5, scale_y=1.10,
                            col_widths=None):
    ax.axis("off")
    if not rows:
        ax.text(0.02, 0.95, "No schedule data available.", fontsize=10.5, va="top")
        return
    cell_text = [[str(row.get(column, "—")) for column in columns] for row in rows]
    table = ax.table(cellText=cell_text, colLabels=labels, loc="center",
                     cellLoc="center", colLoc="center", bbox=[0, 0, 1, 1],
                     colWidths=col_widths)
    table.auto_set_font_size(False)
    table.set_fontsize(font_size)
    table.scale(1.0, scale_y)
    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor("#aebbc7")
        cell.set_linewidth(0.75)
        if r == 0:
            cell.set_facecolor("#e8eef4")
            cell.set_text_props(weight="bold", color="#17365d", fontsize=font_size)
        else:
            cell.set_facecolor("#ffffff" if r % 2 else "#f6f8fa")
            cell.set_text_props(color="#263746", fontsize=font_size)


def export_structural_drawing_set(model, data, path: Path, result=None):
    """Write a three-sheet, vector A1 landscape structural drawing set.

    The sheets show actual model coordinates and assignment records. Where
    member section profile dimensions are unavailable, only entered section
    properties (A, Iy, Iz, J) are scheduled; physical profiles are not guessed.
    """
    try:
        import matplotlib.pyplot as plt
        from matplotlib.backends.backend_pdf import PdfPages
    except ImportError as exc:
        raise RuntimeError("Structural drawing export requires matplotlib.") from exc

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    nodes = model.get("nodes", {})
    members = model.get("members", [])
    if not nodes or not members:
        raise ValueError("Cannot create structural drawings: the model has no nodes or members.")
    xyz = np.asarray(list(nodes.values()), dtype=float)
    xvals = xyz[:, 0]
    x_station_values = np.unique(np.round(xvals, 6))
    x_station = float(x_station_values[len(x_station_values) // 2])
    x_span = max(float(np.ptp(xvals)), 1e-9)
    x_tolerance = max(1e-6, x_span * 1e-6)
    section_members = []
    for member in members:
        xi = float(nodes[member["i"]][0])
        xj = float(nodes[member["j"]][0])
        if abs(xi - x_station) <= x_tolerance and abs(xj - x_station) <= x_tolerance:
            section_members.append(member)
    section_note = f"Transverse frame at X = {x_station:.3f} m"
    if not section_members:
        section_members = members
        section_note = "Full Y–Z projection used; no members lie in one constant-X section plane"

    schedule_rows = _drawing_assignment_rows(model, data)
    support_rows = []
    restraint_map = data.get("support_restraints", {})
    spring_map = data.get("support_springs", {})
    for support in sorted(model.get("supports", []), key=lambda item: int(item["node_id"])):
        nid = int(support["node_id"])
        coord = nodes[nid]
        flags = restraint_map.get(str(nid))
        mask = "".join("1" if bool(v) else "0" for v in flags) if flags is not None else "UNASSIGNED"
        springs = spring_map.get(str(nid), {})
        spring_text = ", ".join(f"{k}:{float(v):g}" for k, v in springs.items()) if springs else "—"
        support_rows.append({
            "node": nid, "x": f"{coord[0]:.3f}", "y": f"{coord[1]:.3f}",
            "z": f"{coord[2]:.3f}", "mask": mask, "springs": spring_text,
        })

    with PdfPages(path) as pdf:
        # G-001: General arrangement and coordinate projections.
        fig = plt.figure(figsize=A1_LANDSCAPE_IN, facecolor="white")
        _drawing_sheet_header(fig, "GENERAL ARRANGEMENT",
                              "Bridge analytical geometry — X longitudinal, Y transverse, Z vertical. Reference bubbles are coordinate-derived, not original construction grid IDs.",
                              "G-001")
        ax_elev = fig.add_axes([0.055, 0.495, 0.89, 0.335])
        _drawing_projection(ax_elev, model, 0, 2, "LONGITUDINAL ELEVATION  |  X–Z")
        ax_plan = fig.add_axes([0.055, 0.105, 0.575, 0.335])
        _drawing_projection(ax_plan, model, 0, 1, "DECK / FRAMING PLAN  |  X–Y")
        ax_trans = fig.add_axes([0.665, 0.105, 0.28, 0.335])
        _drawing_projection(ax_trans, model, 1, 2, "TRANSVERSE PROJECTION  |  Y–Z")
        _drawing_sheet_footer(fig, "GENERAL ARRANGEMENT", model, data, result)
        pdf.savefig(fig, bbox_inches=None)
        plt.close(fig)

        # S-101: Structural framing layout with representative member callouts.
        fig = plt.figure(figsize=A1_LANDSCAPE_IN, facecolor="white")
        _drawing_sheet_header(fig, "STRUCTURAL FRAMING LAYOUT",
                              "All analytical members are represented; callouts identify representative member IDs by group.",
                              "S-101")
        ax_plan = fig.add_axes([0.055, 0.495, 0.89, 0.335])
        _drawing_projection(ax_plan, model, 0, 1, "DECK / PLAN FRAMING — REPRESENTATIVE MEMBER IDs",
                            label_members=True)
        ax_elev = fig.add_axes([0.055, 0.105, 0.89, 0.335])
        _drawing_projection(ax_elev, model, 0, 2, "LONGITUDINAL FRAMING ELEVATION — REPRESENTATIVE MEMBER IDs",
                            label_members=True)
        fig.text(0.055, 0.075,
                 "Member callouts are representative labels for legibility. Group counts and assigned section properties are listed on S-201. Units: m unless noted.",
                 fontsize=10.0, color="#526579")
        _drawing_sheet_footer(fig, "STRUCTURAL FRAMING LAYOUT", model, data, result)
        pdf.savefig(fig, bbox_inches=None)
        plt.close(fig)

        # S-201: A representative transverse section and model schedules.
        fig = plt.figure(figsize=A1_LANDSCAPE_IN, facecolor="white")
        _drawing_sheet_header(fig, "TYPICAL TRANSVERSE FRAMING AND MEMBER SCHEDULES",
                              "Transverse member layout is taken from the analytical model; section properties are transcribed from current assignments.",
                              "S-201")
        ax_section = fig.add_axes([0.055, 0.505, 0.415, 0.315])
        _drawing_projection(ax_section, {**model, "supports": []}, 1, 2,
                            "TYPICAL TRANSVERSE FRAMING SECTION / PROJECTION", members=section_members)
        fig.text(0.065, 0.478, section_note, fontsize=10.2, color="#526579")

        ax_support_title = fig.add_axes([0.505, 0.815, 0.44, 0.04]); ax_support_title.axis("off")
        ax_support_title.text(0, 0.5, "SUPPORT / RESTRAINT SCHEDULE", fontsize=13,
                              weight="bold", color="#17365d", va="center")
        ax_support = fig.add_axes([0.505, 0.505, 0.44, 0.285])
        _drawing_schedule_table(ax_support, support_rows,
                                ["node", "x", "y", "z", "mask", "springs"],
                                ["Node", "X (m)", "Y (m)", "Z (m)", "UX UY UZ RX RY RZ", "Springs"],
                                font_size=11.5, scale_y=1.10,
                                col_widths=[0.08, 0.10, 0.10, 0.10, 0.31, 0.31])

        ax_member_title = fig.add_axes([0.055, 0.425, 0.89, 0.04]); ax_member_title.axis("off")
        ax_member_title.text(0, 0.5, "MEMBER GROUP / SECTION PROPERTY SCHEDULE",
                             fontsize=14, weight="bold", color="#17365d", va="center")
        member_table_rows = []
        for row in schedule_rows:
            member_table_rows.append({
                "group": row["group"], "ids": row["sample_ids"], "count": row["count"],
                "type": row["element_type"], "section": row["section_id"], "material": row["material_id"],
                "A": row["A_mm2"], "Iy": row["Iy_mm4"], "Iz": row["Iz_mm4"], "J": row["J_mm4"],
            })
        ax_members = fig.add_axes([0.055, 0.105, 0.89, 0.285])
        _drawing_schedule_table(ax_members, member_table_rows,
                                ["group", "ids", "count", "type", "section", "material", "A", "Iy", "Iz", "J"],
                                ["Member group", "Representative member IDs", "No.", "Element", "Section ID", "Material ID", "A (mm²)", "Iy (mm⁴)", "Iz (mm⁴)", "J (mm⁴)"],
                                font_size=12.0, scale_y=1.04,
                                col_widths=[0.14, 0.18, 0.055, 0.075, 0.09, 0.09, 0.09, 0.095, 0.095, 0.09])
        fig.text(0.055, 0.075,
                 "NOTE: Physical flange/web or section width/depth dimensions are not present in the current assignment data and are therefore not invented. UNASSIGNED values remain visible.",
                 fontsize=9.8, color="#8a4b18")
        _drawing_sheet_footer(fig, "TRANSVERSE FRAMING / SCHEDULES", model, data, result)
        pdf.savefig(fig, bbox_inches=None)
        plt.close(fig)

    return {"pdf": str(path), "sheets": 3, "page_size": "A1 landscape", "vector_pdf": True}


def export_a1_landscape_poster(model, data, result, pdf_path: Path, png_path: Path | None = None, dpi=300):
    """Export a one-page A1 landscape poster and high-resolution PNG.

    All numerical poster values are taken from the supplied current analysis
    result. The poster does not create missing benchmark or design-capacity data.
    """
    try:
        import matplotlib.pyplot as plt
        from matplotlib.lines import Line2D
        from mpl_toolkits.mplot3d.art3d import Line3DCollection
    except ImportError as exc:
        raise RuntimeError("A1 poster export requires matplotlib.") from exc
    if result is None:
        raise ValueError("Run a current linear static analysis before exporting the A1 poster.")
    if not result.get("member_results") or not result.get("node_ids"):
        raise ValueError("The current result does not contain the required static-analysis data.")

    pdf_path = Path(pdf_path)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if png_path is None:
        png_path = pdf_path.with_suffix(".png")
    png_path = Path(png_path)
    png_path.parent.mkdir(parents=True, exist_ok=True)

    xyz = np.asarray([model["nodes"][nid] for nid in result["node_ids"]], dtype=float)
    group_segments = defaultdict(list)
    for member in model["members"]:
        p1 = np.asarray(model["nodes"][member["i"]], dtype=float)
        p2 = np.asarray(model["nodes"][member["j"]], dtype=float)
        group_segments[str(member.get("group", "UNCLASSIFIED"))].append([p1, p2])
    groups = sorted(group_segments)
    cmap = plt.get_cmap("tab20")
    group_colors = {group: cmap(i % 20) for i, group in enumerate(groups)}

    U_summary = _result_displacement_summary(result)
    max_axial = max(result["member_results"],
                    key=lambda item: abs(float(item["axial_tension_positive_N"])))
    max_axial_kN = float(max_axial["axial_tension_positive_N"]) / 1000.0
    item = result.get("item", {})
    max_translation_mm = float(U_summary["max_translation_m"]) * 1000.0
    residual_force = float(np.linalg.norm(np.asarray(result.get("sum_force_N", [0, 0, 0]), dtype=float)))
    residual_moment = float(np.linalg.norm(np.asarray(result.get("sum_moment_Nm", [0, 0, 0]), dtype=float)))
    max_xyz = np.max(xyz, axis=0)
    min_xyz = np.min(xyz, axis=0)
    spans = np.maximum(max_xyz - min_xyz, 1e-8)
    classification = data.get("project_classification", model.get("metadata", {}).get("classification", "USER-DEFINED PROJECT MODEL"))
    load_basis = result.get("load_basis_notice", data.get("code_basis", "Not recorded"))
    analysis_status = "PASS" if result.get("equilibrium_ok") else "REVIEW"
    load_details = result.get("load_case_details", [])
    load_factor_text = "; ".join(
        f"LC {detail.get('id', '?')} × {float(detail.get('factor', 1.0)):g}: {detail.get('name', 'Unnamed')}"
        for detail in load_details[:3]
    ) or "Load case factor detail is not present in this result record."
    if len(load_details) > 3:
        load_factor_text += f"; +{len(load_details)-3} additional case(s)"
    U = np.asarray(result["U"], dtype=float).reshape(-1, 6)

    fig = plt.figure(figsize=A1_LANDSCAPE_IN, facecolor="white")
    fig.text(0.035, 0.968, "SANDAGON  |  HOWRAH BRIDGE", fontsize=25,
             fontweight="bold", color="#17365d", va="top")
    fig.text(0.035, 0.923, "STRUCTURAL MODEL & LINEAR-ELASTIC ANALYSIS", fontsize=18,
             fontweight="bold", color="#245b85", va="top")
    fig.text(0.965, 0.958, "A1  |  LANDSCAPE", fontsize=12,
             color="#526579", ha="right", va="top")
    fig.add_artist(Line2D([0.035, 0.965], [0.895, 0.895], transform=fig.transFigure,
                              color="#8ea0b2", linewidth=1.2))

    # Main axonometric structural view. The optional visual-context layer is
    # drawn in a separate muted style and is never used in FEM or force results.
    ax3 = fig.add_axes([0.035, 0.405, 0.59, 0.455], projection="3d")
    line_segments = []
    line_colors = []
    for group in groups:
        for segment in group_segments[group]:
            line_segments.append(segment)
            line_colors.append(group_colors[group])
    ax3.add_collection3d(Line3DCollection(line_segments, colors=line_colors,
                                          linewidths=1.25, alpha=0.98))
    drew_visual_context = False
    dxf_path = model.get("data_dir", ROOT) / "model_3d.dxf"
    try:
        import ezdxf
        doc = ezdxf.readfile(dxf_path)
        for entity in doc.modelspace().query("LINE"):
            if str(entity.dxf.layer).upper() == "VISUAL_ONLY":
                a = np.asarray(entity.dxf.start, dtype=float)
                b = np.asarray(entity.dxf.end, dtype=float)
                ax3.plot([a[0], b[0]], [a[1], b[1]], [a[2], b[2]],
                         color="#ba9a7b", linewidth=1.0, alpha=0.48)
                drew_visual_context = True
    except Exception:
        drew_visual_context = False
    if not drew_visual_context:
        visual_path = model.get("data_dir", ROOT) / "visual_context.csv"
        if visual_path.exists():
            try:
                for row in read_csv(visual_path):
                    a = [float(row[k]) for k in ("x1_m", "y1_m", "z1_m")]
                    b = [float(row[k]) for k in ("x2_m", "y2_m", "z2_m")]
                    ax3.plot([a[0], b[0]], [a[1], b[1]], [a[2], b[2]],
                             color="#ba9a7b", linewidth=1.0, alpha=0.48)
                    drew_visual_context = True
            except Exception:
                drew_visual_context = False
    support_ids = sorted({int(s["node_id"]) for s in model.get("supports", [])})
    support_points = [model["nodes"][n] for n in support_ids if n in model["nodes"]]
    if support_points:
        sp = np.asarray(support_points, dtype=float)
        ax3.scatter(sp[:, 0], sp[:, 1], sp[:, 2], marker="^", s=38,
                    color="#e2a23b", edgecolor="#704b18", linewidth=0.7, depthshade=False)
    ax3.set_xlim(min_xyz[0] - spans[0]*0.025, max_xyz[0] + spans[0]*0.025)
    ax3.set_ylim(min_xyz[1] - spans[1]*0.025, max_xyz[1] + spans[1]*0.025)
    ax3.set_zlim(min_xyz[2] - spans[2]*0.025, max_xyz[2] + spans[2]*0.025)
    # Display-only transverse / vertical emphasis makes the bridge legible on
    # the poster; all member coordinates and FEM calculations remain unchanged.
    ax3.set_box_aspect((spans[0], max(spans[1] * 2.2, spans[0] * 0.10), spans[2] * 1.55))
    ax3.set_proj_type("ortho")
    ax3.view_init(elev=20, azim=-58)
    ax3.set_xlabel("X longitudinal (m)", fontsize=11.5, labelpad=8)
    ax3.set_ylabel("Y transverse (m)", fontsize=11.5, labelpad=8)
    ax3.set_zlabel("Z vertical (m)", fontsize=11.5, labelpad=8)
    ax3.tick_params(labelsize=10, pad=3)
    ax3.set_title("ANALYTICAL 3D MODEL — MEMBER GROUPS", fontsize=16.5,
                  fontweight="bold", loc="left", pad=13, color="#17365d")
    legend_handles = [Line2D([0], [0], color=group_colors[g], lw=2.8, label=g)
                      for g in groups[:14]]
    if drew_visual_context:
        legend_handles.append(Line2D([0], [0], color="#ba9a7b", lw=2.8,
                                     label="Architectural context (visual only)"))
    if legend_handles:
        ax3.legend(handles=legend_handles, loc="lower left", fontsize=9.5,
                   ncol=2, frameon=True, title="Member groups / context", title_fontsize=10.5,
                   borderpad=0.7, labelspacing=0.45)

    # Right-side project and response summary, using larger type and concise lines.
    ax_info = fig.add_axes([0.65, 0.405, 0.315, 0.455])
    ax_info.axis("off")
    info_lines = [
        ("PROJECT / MODEL", "heading", "#17365d"),
        (f"Classification: {classification}", "body", "#263746"),
        (f"Geometry: {len(result['node_ids']):,} nodes  |  {len(model['members']):,} members", "body", "#263746"),
        (f"Extent X × Y × Z: {spans[0]:.2f} × {spans[1]:.2f} × {spans[2]:.2f} m", "body", "#263746"),
        (f"Assigned member groups: {len(groups)}", "body", "#263746"),
        ("", "gap", "#263746"),
        ("ANALYSIS CASE / COMBINATION", "heading", "#17365d"),
        (str(item.get("name", "Not recorded")), "emphasis", "#245b85"),
        (f"Type: {'Load combination' if item.get('kind') == 'combination' else 'Load case'}", "body", "#263746"),
        ("Method: linear-elastic, first-order 3D frame / truss", "body", "#263746"),
        (f"Load basis: {str(load_basis)[:118]}", "note", "#526579"),
        (f"Included load cases / factors: {load_factor_text[:118]}", "note", "#526579"),
        ("", "gap", "#263746"),
        ("KEY NUMERICAL RESULTS", "heading", "#17365d"),
        (f"Maximum resultant translation: {max_translation_mm:.4f} mm", "emphasis_dark", "#263746"),
        (f"Governing translation node: {U_summary['max_translation_node']}", "body", "#263746"),
        (f"Maximum absolute axial force: {abs(max_axial_kN):.3f} kN", "emphasis_dark", "#263746"),
        (f"Governing member: {max_axial['member_id']}  |  {max_axial['group']}", "body", "#263746"),
        (f"Linear-solve relative residual: {float(result.get('solve_relative_residual', float('nan'))):.3e}", "body", "#263746"),
        (f"Global equilibrium: {analysis_status}", "emphasis", "#177245" if result.get("equilibrium_ok") else "#b45309"),
        (f"Residual force: {residual_force/1000.0:.5f} kN  |  Moment: {residual_moment/1000.0:.5f} kN·m", "note", "#526579"),
        ("", "gap", "#263746"),
        ("WORKFLOW / VALIDATION", "heading", "#17365d"),
        ("CSV geometry → assignments → load cases and combinations → global stiffness solution → response exports", "note", "#263746"),
        ("Current-result checks: solver residual and global force / moment equilibrium.", "note", "#263746"),
        ("Independent benchmark error comparisons are not stored in this result and are not claimed.", "note_warning", "#8a4b18"),
        ("", "gap", "#263746"),
        ("ANALYSIS SCOPE / LIMITATIONS", "heading", "#17365d"),
        ("First-order linear static response only; no member capacity, fatigue, buckling, bridge rating or code-compliance assessment.", "note", "#263746"),
        ("Results depend on the entered geometry, material and section properties, restraints, releases and loads.", "note", "#263746"),
        ("Architectural context is a display-only overlay and is excluded from the finite-element model.", "note", "#526579"),
    ]
    y = 0.985
    for text_line, kind, color in info_lines:
        if kind == "gap":
            y -= 0.012
            continue
        if kind == "heading":
            size, step, bold = 16.5, 0.034, True
        elif kind == "emphasis":
            size, step, bold = 14.0, 0.029, True
        elif kind == "emphasis_dark":
            size, step, bold = 13.2, 0.028, True
        elif kind == "body":
            size, step, bold = 12.5, 0.026, False
        elif kind == "note_warning":
            size, step, bold = 11.3, 0.024, False
        else:
            size, step, bold = 11.3, 0.024, False
        ax_info.text(0.012, y, text_line, transform=ax_info.transAxes,
                     fontsize=size, fontweight="bold" if bold else "normal",
                     color=color, va="top", wrap=True)
        y -= step

    # Three bottom technical views receive more of the page and heavier marks.
    ax_plan = fig.add_axes([0.04, 0.105, 0.29, 0.255])
    _drawing_projection(ax_plan, model, 0, 1, "PLAN VIEW — X–Y", support_nodes=False)
    # Presentation-only panel scaling: the transverse width is enlarged so
    # the deck framing is visible at poster size. Dimensioned drawings remain
    # true-coordinate / equal-scale projections.
    ax_plan.set_aspect("auto")
    ax_plan.set_xlim(min_xyz[0] - spans[0] * 0.025, max_xyz[0] + spans[0] * 0.025)
    ax_plan.set_ylim(min_xyz[1] - max(spans[1] * 0.12, 1.0),
                     max_xyz[1] + max(spans[1] * 0.12, 1.0))

    from matplotlib.collections import LineCollection
    force_by_member = {int(row["member_id"]): float(row["axial_tension_positive_N"])
                       for row in result["member_results"]}
    ax_force = fig.add_axes([0.355, 0.105, 0.29, 0.255])
    force_segments = []
    force_colors = []
    for member in model["members"]:
        p1 = np.asarray(model["nodes"][member["i"]], dtype=float)
        p2 = np.asarray(model["nodes"][member["j"]], dtype=float)
        force = force_by_member.get(int(member["id"]), 0.0)
        force_segments.append([[p1[0], p1[2]], [p2[0], p2[2]]])
        force_colors.append("#1f77b4" if force > 1e-6 else ("#c43b3b" if force < -1e-6 else "#8b98a5"))
    if force_segments:
        ax_force.add_collection(LineCollection(force_segments, colors=force_colors,
                                                linewidths=1.45, zorder=2))
    ax_force.scatter(xyz[:, 0], xyz[:, 2], s=3.5, c="#50677b", alpha=0.42, zorder=3)
    ax_force.set_title("LONGITUDINAL AXIAL-FORCE MAP", fontsize=16.5, fontweight="bold", loc="left", pad=12)
    ax_force.set_xlabel("X (m)", fontsize=12, labelpad=7)
    ax_force.set_ylabel("Z (m)", fontsize=12, labelpad=7)
    ax_force.grid(True, color="#d9e1e8", linewidth=0.65, linestyle="--")
    ax_force.tick_params(labelsize=10.5, pad=4)
    ax_force.set_aspect("auto")
    ax_force.set_xlim(min_xyz[0] - spans[0] * 0.025, max_xyz[0] + spans[0] * 0.025)
    ax_force.set_ylim(min_xyz[2] - spans[2] * 0.10, max_xyz[2] + spans[2] * 0.10)
    ax_force.margins(0.01)
    ax_force.legend(handles=[Line2D([0], [0], color="#1f77b4", lw=2.8, label="Tension (+)"),
                             Line2D([0], [0], color="#c43b3b", lw=2.8, label="Compression (−)"),
                             Line2D([0], [0], color="#8b98a5", lw=2.8, label="Near zero")],
                    loc="upper right", fontsize=9.5, frameon=True, borderpad=0.65)

    ax_def = fig.add_axes([0.67, 0.105, 0.29, 0.255])
    base_segments = []
    displaced_segments = []
    node_disp = {nid: U[i, :3] for i, nid in enumerate(result["node_ids"])}
    max_disp = max((float(np.linalg.norm(v)) for v in node_disp.values()), default=0.0)
    target_visual = 0.06 * float(np.max(spans))
    deformation_scale = target_visual / max_disp if max_disp > 1e-14 else 1.0
    for member in model["members"]:
        p1 = np.asarray(model["nodes"][member["i"]], dtype=float)
        p2 = np.asarray(model["nodes"][member["j"]], dtype=float)
        q1 = p1 + deformation_scale * node_disp.get(member["i"], np.zeros(3))
        q2 = p2 + deformation_scale * node_disp.get(member["j"], np.zeros(3))
        base_segments.append([[p1[0], p1[2]], [p2[0], p2[2]]])
        displaced_segments.append([[q1[0], q1[2]], [q2[0], q2[2]]])
    ax_def.add_collection(LineCollection(base_segments, colors="#9aa7b2", linewidths=1.0, alpha=0.78))
    ax_def.add_collection(LineCollection(displaced_segments, colors="#d04b32", linewidths=1.55, alpha=0.98))
    ax_def.autoscale()
    displaced_z = [point[1] for segment in displaced_segments for point in segment]
    def_z_min = min(float(min_xyz[2]), min(displaced_z, default=float(min_xyz[2])))
    def_z_max = max(float(max_xyz[2]), max(displaced_z, default=float(max_xyz[2])))
    def_z_pad = max((def_z_max - def_z_min) * 0.08, spans[2] * 0.05)
    ax_def.set_aspect("auto")
    ax_def.set_xlim(min_xyz[0] - spans[0] * 0.025, max_xyz[0] + spans[0] * 0.025)
    ax_def.set_ylim(def_z_min - def_z_pad, def_z_max + def_z_pad)
    ax_def.margins(0.01)
    ax_def.set_title(f"JOINT-CHORD DISPLACED SHAPE — VISUAL ×{deformation_scale:.2g}",
                     fontsize=16.5, fontweight="bold", loc="left", pad=12)
    ax_def.set_xlabel("X (m)", fontsize=12, labelpad=7)
    ax_def.set_ylabel("Z (m)", fontsize=12, labelpad=7)
    ax_def.grid(True, color="#d9e1e8", linewidth=0.65, linestyle="--")
    ax_def.tick_params(labelsize=10.5, pad=4)
    ax_def.set_aspect("equal", adjustable="datalim")
    ax_def.legend(handles=[Line2D([0], [0], color="#9aa7b2", lw=2.5, label="Original"),
                           Line2D([0], [0], color="#d04b32", lw=2.8, label="Displaced")],
                  loc="upper right", fontsize=9.5, frameon=True, borderpad=0.65)

    fig.text(0.035, 0.073,
             "DISPLAY NOTE: 3D view and bottom poster panels use display-only axis emphasis to enlarge the bridge geometry; use the drawing set for true-scale projections. Displaced shape is visually amplified, not a member-deflection diagram.",
             fontsize=9.6, color="#526579")
    fig.add_artist(Line2D([0.035, 0.965], [0.052, 0.052], transform=fig.transFigure,
                              color="#9aa9b7", linewidth=0.8))
    fig.text(0.035, 0.027,
             "Research / software demonstration output — not an actual Howrah Bridge assessment, safety determination, capacity rating, or certification.",
             fontsize=9.6, color="#8a4b18", va="center")
    fig.text(0.965, 0.027,
             f"SANDAGON Rev. 5.2  |  SI units  |  {__import__('datetime').date.today().isoformat()}",
             fontsize=9.4, color="#526579", ha="right", va="center")

    try:
        fig.savefig(pdf_path, format="pdf", dpi=dpi, facecolor="white")
        fig.savefig(png_path, format="png", dpi=dpi, facecolor="white")
    finally:
        plt.close(fig)
    return {"pdf": str(pdf_path), "png": str(png_path), "page_size": "A1 landscape", "png_dpi": int(dpi)}

def self_test():
    """Independent analytical cantilever test, including full assembly/solve."""
    E, G, A, Iy, Iz, J, L = 200e9, 77e9, 0.01, 8e-5, 8e-5, 1e-5, 3.0
    k = frame_stiffness(E, G, A, Iy, Iz, J, L)
    assert k.shape == (12, 12) and np.allclose(k, k.T, rtol=1e-12, atol=1e-6)
    # Horizontal cantilever aligned with global X; global Z is vertical.
    mini_model = {"nodes": {1:(0.,0.,0.), 2:(L,0.,0.)},
        "members": [{"id":1,"i":1,"j":2,"group":"TEST","section_id":"S1","material_id":"M1","length":L}],
        "supports": [{"node_id":1,"restraint":"FIXED","status":"TEST"}],
        "node_status": {1:"TEST",2:"TEST"}, "metadata": {}}
    mini_data = {"materials":{"M1":{"E_MPa":200000.,"G_MPa":77000.,"density_kg_m3":7850.,"Fy_MPa":345}},
        "sections":{"S1":{"A_mm2":10000.,"Iy_mm4":8e7,"Iz_mm4":8e7,"J_mm4":1e7}},
        "group_assignments":{"TEST":{"material_id":"M1","section_id":"S1","element_type":"FRAME","beta_deg":0.,"release_i":"000000","release_j":"000000"}},
        "support_restraints":{"1":[True,True,True,True,True,True]},
        "load_cases":[{"id":1,"name":"TIP LOAD","self_weight_factor":0.,"nodal_loads":[{"node_id":2,"fz_N":-1000.}],"uniform_member_loads":[],"point_member_loads":[]}],
        "combinations":[]}
    res = analyze(mini_model, mini_data, {"id":1,"name":"TIP LOAD","kind":"case"})
    expected = -1000.*L**3/(3.*E*Iy)
    tip_uz = res["U"][6*res["index"][2]+2]
    assert abs(tip_uz-expected)/abs(expected) < 1e-9, (tip_uz,expected)
    assert res["equilibrium_ok"], (res["sum_force_N"],res["sum_moment_Nm"])
    test_modes = modal_analysis(mini_model, mini_data, n_modes=3)
    assert len(test_modes["frequencies_hz"]) == 3 and np.all(test_modes["frequencies_hz"] > 0)

    # Axial bar on a translational spring: u = P / (EA/L + k_s).
    spring_model = {"nodes": {1:(0.,0.,0.), 2:(L,0.,0.)},
        "members": [{"id":1,"i":1,"j":2,"group":"TEST","section_id":"S1","material_id":"M1","length":L}],
        "supports": [{"node_id":1,"restraint":"FIXED","status":"TEST"}],
        "node_status": {1:"TEST",2:"TEST"}, "metadata": {}}
    spring_data = {"materials":{"M1":{"E_MPa":200000.,"G_MPa":77000.,"density_kg_m3":7850.,"alpha_per_C":1.2e-5}},
        "sections":{"S1":{"A_mm2":10000.,"Iy_mm4":8e7,"Iz_mm4":8e7,"J_mm4":1e7}},
        "group_assignments":{"TEST":{"material_id":"M1","section_id":"S1","element_type":"TRUSS","beta_deg":0.,"release_i":"000000","release_j":"000000"}},
        "member_overrides":{}, "support_springs":{"2":{"UX":1.0e6}},
        "support_restraints":{"1":[True]*6,"2":[False,True,True,False,False,False]},
        "load_cases":[{"id":1,"name":"AXIAL SPRING","self_weight_factor":0.,
            "nodal_loads":[{"node_id":2,"fx_N":1000.}],"uniform_member_loads":[],"point_member_loads":[]}],
        "combinations":[]}
    spring_result = analyze(spring_model, spring_data, {"id":1,"name":"AXIAL SPRING","kind":"case"})
    expected_spring_u = 1000.0 / (200e9*0.01/L + 1.0e6)
    actual_spring_u = spring_result["U"][6*spring_result["index"][2]]
    assert abs(actual_spring_u-expected_spring_u)/expected_spring_u < 1e-9
    assert spring_result["equilibrium_ok"]

    # Free uniform thermal expansion of an axial bar: u = alpha * dT * L.
    thermal_data = json.loads(json.dumps(spring_data))
    thermal_data["support_springs"] = {}
    thermal_data["load_cases"] = [{"id":1,"name":"FREE THERMAL EXPANSION","self_weight_factor":0.,
        "nodal_loads":[],"uniform_member_loads":[],"point_member_loads":[],
        "temperature_member_loads":[{"member_id":1,"deltaT_C":20.0,"alpha_per_C":1.2e-5}]}]
    thermal_data["support_restraints"] = {"1":[True]*6,"2":[False,True,True,False,False,False]}
    thermal_result = analyze(spring_model, thermal_data, {"id":1,"name":"FREE THERMAL EXPANSION","kind":"case"})
    expected_thermal_u = 1.2e-5 * 20.0 * L
    actual_thermal_u = thermal_result["U"][6*thermal_result["index"][2]]
    assert abs(actual_thermal_u-expected_thermal_u)/expected_thermal_u < 1e-9
    assert thermal_result["equilibrium_ok"]
    print("SELF-TEST PASS: frame cantilever deflection, modal eigenvalues, axial bar, member load assembly, support spring stiffness, thermal free expansion, and global equilibrium.")


def run_demo_load_checks(model, data):
    """Run every enabled, non-empty default case and enabled default combination."""
    passed = []
    blocked = []
    for item in data.get("load_cases", []):
        if item.get("enabled", True) is False:
            blocked.append({"kind": "case", "id": item["id"], "name": item["name"], "status": "disabled"})
            continue
        # The zero-valued SF placeholder is used only as a factor component in
        # explicitly partial Group I/IB demonstrations, not as a standalone case.
        if (float(item.get("self_weight_factor", 0.0)) == 0.0
                and not item.get("nodal_loads") and not item.get("uniform_member_loads")
                and not item.get("point_member_loads") and not item.get("temperature_member_loads")):
            blocked.append({"kind": "case", "id": item["id"], "name": item["name"], "status": "zero placeholder"})
            continue
        result = analyze(model, data, {**item, "kind": "case"})
        if not result["equilibrium_ok"]:
            raise RuntimeError(f"Equilibrium check failed for load case {item['id']}: {item['name']}")
        passed.append({"kind": "case", "id": item["id"], "name": item["name"],
                       "equilibrium_ok": True, "relative_residual": result["solve_relative_residual"]})
    for item in data.get("combinations", []):
        if item.get("enabled", True) is False:
            blocked.append({"kind": "combination", "id": item["id"], "name": item["name"], "status": "disabled"})
            continue
        result = analyze(model, data, {**item, "kind": "combination"})
        if not result["equilibrium_ok"]:
            raise RuntimeError(f"Equilibrium check failed for combination {item['id']}: {item['name']}")
        passed.append({"kind": "combination", "id": item["id"], "name": item["name"],
                       "equilibrium_ok": True, "relative_residual": result["solve_relative_residual"],
                       "partial": item.get("complete") is False})
    return {"passed_count": len(passed), "blocked_count": len(blocked),
            "passed": passed, "blocked": blocked,
            "warning": "These checks only verify numerical solving and equilibrium for hypothetical defaults; they do not validate bridge geometry, real properties, supports, loading completeness or code compliance."}


# ----------------------------- GUI -----------------------------------
class HowrahGUI:
    def __init__(self, model, data, assignment_path=ASSIGNMENT_FILE):
        import tkinter as tk
        from tkinter import ttk, messagebox
        self.tk, self.ttk, self.messagebox = tk, ttk, messagebox
        self.model, self.data, self.assignment_path = model, data, assignment_path
        self.root = tk.Tk()
        self.root.title("AVELON | Structural Analysis Suite — Howrah Bridge")
        # Match the original desktop layout, but avoid extending off a small display.
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry(f"{min(1580, int(sw*.96))}x{min(980, int(sh*.90))}")
        self.root.minsize(min(1180, max(920, sw-40)), min(760, max(480, sh-80)))
        self.root.configure(bg="#EEF1F6")
        self.result = None
        self.show_deformed = tk.BooleanVar(master=self.root, value=False)
        self.show_force_colors = tk.BooleanVar(master=self.root, value=False)
        self.status = tk.StringVar(value="Conceptual geometry imported. Review properties, supports and load assumptions before analysis.")
        self._configure_style()
        self._build_ui()
        self.refresh_all()
        self.root.bind("<Control-s>", lambda _event: self.save())
        self.root.bind("<F5>", lambda _event: self.refresh_all())

    def _configure_style(self):
        """Configure the desktop presentation theme only; solver computations are untouched."""
        style = self.ttk.Style(self.root)
        try:
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except Exception:
            pass
        bg, panel = "#EEF1F6", "#ffffff"
        navy, blue, text, muted, line = "#0E1F3D", "#2B4C7E", "#1C2B40", "#6B7889", "#C5CDD8"
        self._ui_colors = {"bg": bg, "panel": panel, "navy": navy, "blue": blue,
                           "text": text, "muted": muted, "line": line}
        style.configure("TFrame", background=bg)
        style.configure("TLabel", background=bg, foreground=text, font=("Segoe UI", 9))
        style.configure("Muted.TLabel", background=bg, foreground=muted, font=("Segoe UI", 8))
        style.configure("Title.TLabel", background=bg, foreground=navy, font=("Bahnschrift", 15, "bold"))
        style.configure("Section.TLabel", background=panel, foreground=navy, font=("Segoe UI", 10, "bold"))
        style.configure("TLabelframe", background=panel, bordercolor=line, relief="solid", borderwidth=1, lightcolor="#FFFFFF", darkcolor="#B7C2D1")
        style.configure("TLabelframe.Label", background=panel, foreground=navy, font=("Segoe UI", 9, "bold"))
        style.configure("TButton", font=("Segoe UI", 9), padding=(10, 6), background="#E4E9F1", foreground=navy, bordercolor="#AEB9CA", lightcolor="#FFFFFF", darkcolor="#AEB9CA")
        style.map("TButton", background=[("active", "#D2DCEA"), ("pressed", "#C0CEE2")], lightcolor=[("pressed", "#AEB9CA")], darkcolor=[("pressed", "#FFFFFF")])
        style.configure("Primary.TButton", font=("Segoe UI", 9, "bold"), padding=(12, 7), background=blue, foreground="#ffffff", bordercolor="#0E1F3D", lightcolor="#5C84B8", darkcolor="#091730")
        style.map("Primary.TButton", background=[("active", "#1E3A63"), ("pressed", "#14305A")], foreground=[("active", "#ffffff")], lightcolor=[("pressed", "#091730")], darkcolor=[("pressed", "#5C84B8")])
        style.configure("Accent.TButton", font=("Segoe UI", 9, "bold"), padding=(10, 6), background="#DCE4F0", foreground=navy, bordercolor="#8FA2BC", lightcolor="#FFFFFF", darkcolor="#9AA8BD")
        style.map("Accent.TButton", background=[("active", "#CAD6E8")])
        style.configure("TNotebook", background=bg, borderwidth=0, tabmargins=(2, 4, 2, 0))
        style.configure("TNotebook.Tab", background="#DCE3EC", foreground="#43546B", padding=(17, 10), font=("Segoe UI", 9, "bold"), bordercolor="#AEB9CA", lightcolor="#FFFFFF", darkcolor="#AEB9CA")
        style.map("TNotebook.Tab", background=[("selected", panel), ("active", "#EDF2F8")], foreground=[("selected", navy), ("active", navy)], lightcolor=[("selected", "#5C84B8")], bordercolor=[("selected", "#5C84B8")])
        style.configure("Treeview", background="#ffffff", fieldbackground="#ffffff", foreground=text,
                        rowheight=27, bordercolor=line, borderwidth=1, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", background="#E2E8F0", foreground=navy,
                        relief="flat", padding=(7, 7), font=("Segoe UI", 9, "bold"), bordercolor="#AEB9CA", lightcolor="#FFFFFF", darkcolor="#AEB9CA")
        style.map("Treeview", background=[("selected", "#D3E0F0")], foreground=[("selected", navy)])
        style.configure("TCombobox", padding=5, fieldbackground="#ffffff", background="#ffffff", bordercolor="#AEB9CA", lightcolor="#FFFFFF", darkcolor="#AEB9CA", arrowcolor=navy)
        style.configure("TCheckbutton", background=bg, foreground=text, font=("Segoe UI", 9))
        style.configure("TRadiobutton", background=bg, foreground=text, font=("Segoe UI", 9))
    def _build_ui(self):
        tk, ttk = self.tk, self.ttk
        header = tk.Frame(self.root, bg=self._ui_colors["navy"], height=76)
        header.pack(fill="x")
        tk.Frame(header, bg="#A9B6C8", height=1).pack(side="bottom", fill="x")
        tk.Frame(header, bg="#061228", height=3).pack(side="bottom", fill="x")
        tk.Frame(header, bg="#5B82B9", height=2).pack(side="top", fill="x")
        brand = tk.Frame(header, bg=self._ui_colors["navy"]); brand.pack(side="left", padx=22, pady=12)
        from tkinter import font as tkfont
        available_fonts = {name.casefold(): name for name in tkfont.families(self.root)}
        wordmark_font = next((available_fonts[n.casefold()] for n in
            ("Playfair Display", "Georgia", "Noto Serif Display", "Bahnschrift", "Segoe UI")
            if n.casefold() in available_fonts), "TkDefaultFont")
        # Wordmark only; every other tab keeps the original R06 typography.
        tk.Label(brand, text="AVELON", bg=self._ui_colors["navy"], fg="#F5F2EA",
                 font=(wordmark_font, 23, "bold")).pack(anchor="w")
        tk.Label(brand, text="by S² Structures  |  Beyond the Ordinary", bg=self._ui_colors["navy"],
                 fg="#C7B89F", font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Frame(header, bg="#51647C", width=1).pack(side="left", fill="y", pady=12)
        project = tk.Frame(header, bg=self._ui_colors["navy"]); project.pack(side="left", padx=18, pady=9)
        tk.Label(project, text="HOWRAH BRIDGE", bg=self._ui_colors["navy"], fg="#FFFFFF",
                 font=("Bahnschrift", 15, "bold")).pack(anchor="w")
        tk.Label(project, text="STRUCTURAL ANALYSIS SUITE", bg=self._ui_colors["navy"],
                 fg="#B3C1D6", font=("Segoe UI", 8, "bold")).pack(anchor="w", pady=(1, 0))
        tk.Label(header, text="CONCEPTUAL MODEL  •  DEMO INPUTS ARE HYPOTHETICAL", bg="#C9CED6", fg="#0E1F3D",
                 padx=13, pady=7, font=("Segoe UI", 8, "bold")).pack(side="right", padx=20, pady=19)

        toolbar = tk.Frame(self.root, bg="#E6EBF2", height=46, highlightbackground=self._ui_colors["line"], highlightthickness=1)
        toolbar.pack(fill="x"); toolbar.pack_propagate(False)
        tk.Label(toolbar, text="PROJECT WORKSPACE", bg="#E6EBF2", fg=self._ui_colors["muted"],
                 font=("Segoe UI", 8, "bold")).pack(side="left", padx=(19, 12))
        ttk.Button(toolbar, text="Save project", command=self.save, style="Primary.TButton").pack(side="left", padx=4, pady=6)
        ttk.Button(toolbar, text="Validate model", command=self.refresh_all, style="Accent.TButton").pack(side="left", padx=4, pady=6)
        ttk.Button(toolbar, text="Reset demo defaults", command=self.reset_demo_defaults).pack(side="left", padx=4, pady=6)
        ttk.Button(toolbar, text="Open model folder", command=self.open_model_folder).pack(side="left", padx=4, pady=6)
        tk.Label(toolbar, text="Ctrl+S  Save     F5  Revalidate", bg="#E6EBF2", fg=self._ui_colors["muted"],
                 font=("Segoe UI", 8)).pack(side="right", padx=18)

        workspace = tk.Frame(self.root, bg=self._ui_colors["bg"])
        workspace.pack(fill="both", expand=True, padx=13, pady=(10, 8))
        self.nb = ttk.Notebook(workspace); self.nb.pack(fill="both", expand=True)
        self.tab_model = ttk.Frame(self.nb, padding=11)
        self.tab_props = ttk.Frame(self.nb, padding=11)
        self.tab_support = ttk.Frame(self.nb, padding=11)
        self.tab_loads = ttk.Frame(self.nb, padding=11)
        self.tab_analysis = ttk.Frame(self.nb, padding=11)
        for tab, name in [(self.tab_model, "01  Bridge Model"),
                          (self.tab_props, "02  Materials & Sections"),
                          (self.tab_support, "03  Supports & Restraints"),
                          (self.tab_loads, "04  Loads & Combinations"),
                          (self.tab_analysis, "05  Analysis & Results")]:
            self.nb.add(tab, text=name)
        self._build_model_tab(); self._build_properties_tab(); self._build_support_tab(); self._build_load_tab(); self._build_analysis_tab()

        footer = tk.Frame(self.root, bg="#0E1F3D", height=31, highlightbackground=self._ui_colors["line"], highlightthickness=1)
        footer.pack(fill="x", side="bottom"); footer.pack_propagate(False)
        tk.Label(footer, text="●", bg="#0E1F3D", fg="#D4A65A", font=("Segoe UI", 10, "bold")).pack(side="left", padx=(13, 7))
        tk.Label(footer, textvariable=self.status, bg="#0E1F3D", fg="#D6DEEA", anchor="w",
                 font=("Segoe UI", 8)).pack(side="left", fill="both", expand=True, pady=4)
        tk.Label(footer, text="SI UNITS  |  X LONGITUDINAL  •  Y TRANSVERSE  •  Z VERTICAL",
                 bg="#0E1F3D", fg="#9AA9BE", font=("Segoe UI", 8, "bold")).pack(side="right", padx=14)
    def _tree(self, parent, columns, headings, height=12):
        tv = self.ttk.Treeview(parent, columns=columns, show="headings", height=height, style="Treeview")
        widths = {"group":180,"count":80,"assigned":115,"id":85,"E":110,"G":110,"rho":115,"fy":90,
                  "A":115,"Iy":125,"Iz":125,"J":120,"type":100,"material":125,"section":125,"status":170,
                  "node":75,"x":105,"y":105,"z":105,"restraint":230,"name":230,"selfweight":105,
                  "factors":350,"kind":145,"target":105,"values":550}
        for c, h in zip(columns, headings):
            tv.heading(c, text=h)
            tv.column(c, width=widths.get(c, max(90, int(1050/max(1, len(columns))))), minwidth=65,
                      anchor="w" if c in ("group","name","status","factors","values","material","section") else "center",
                      stretch=True)
        return tv
    def _build_model_tab(self):
        tk, ttk = self.tk, self.ttk
        pan = ttk.Panedwindow(self.tab_model, orient="horizontal"); pan.pack(fill="both", expand=True)
        left = ttk.Frame(pan, width=405); right = ttk.Frame(pan)
        pan.add(left, weight=0); pan.add(right, weight=1); left.pack_propagate(False)
        self._model_split, self._model_left, self._model_right = pan, left, right
        self._model_focused = False
        self._model_sidebar_width = 405
        v = validate_geometry(self.model); audit = assignment_audit(self.model, self.data)

        metrics = tk.Frame(left, bg=self._ui_colors["bg"]); metrics.pack(fill="x", pady=(0, 8))
        cards = [("NODES", f"{v['node_count']:,}"), ("MEMBERS", f"{v['member_count']:,}"),
                 ("GROUPS", f"{len(v['group_counts']):,}"), ("SUPPORTS", f"{v['support_locations']:,}")]
        for i, (label, value) in enumerate(cards):
            card = tk.Frame(metrics, bg="#ffffff", highlightbackground=self._ui_colors["line"], highlightthickness=1, padx=9, pady=7)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0))
            metrics.grid_columnconfigure(i, weight=1, uniform="metric")
            tk.Label(card, text=label, bg="#ffffff", fg=self._ui_colors["muted"], font=("Segoe UI", 7, "bold")).pack(anchor="w")
            tk.Label(card, text=value, bg="#ffffff", fg=self._ui_colors["navy"], font=("Bahnschrift", 16, "bold")).pack(anchor="w", pady=(2,0))

        summary = ttk.LabelFrame(left, text="Model extents", padding=9); summary.pack(fill="x", pady=4)
        ttk.Label(summary, text=(f"X  {v['bounds_m'][0][0]:.2f} to {v['bounds_m'][1][0]:.2f} m     "
                                 f"Y  {v['bounds_m'][0][1]:.2f} to {v['bounds_m'][1][1]:.2f} m\n"
                                 f"Z  {v['bounds_m'][0][2]:.2f} to {v['bounds_m'][1][2]:.2f} m     "
                                 f"Components  {v['component_count']}"), justify="left").pack(anchor="w")

        warning = tk.Frame(left, bg="#F4EFE6", highlightbackground="#CDBA90", highlightthickness=1, padx=11, pady=9)
        warning.pack(fill="x", pady=6)
        status_text = ("DEMO DEFAULTS ACTIVE — HYPOTHETICAL INPUTS" if self.data.get("demo_defaults_loaded")
                       else "CONCEPTUAL GEOMETRY — NOT AS-BUILT")
        tk.Label(warning, text="MODEL PROVENANCE", bg="#F4EFE6", fg="#6E4F1F", font=("Segoe UI", 8, "bold")).pack(anchor="w")
        tk.Label(warning, text=status_text, bg="#F4EFE6", fg="#5C4219", font=("Segoe UI", 9, "bold"),
                 wraplength=355, justify="left").pack(anchor="w", pady=(3,2))
        tk.Label(warning, text=(f"Unassigned members: {audit['unassigned_member_count']}    "
                                f"Unassigned supports: {len(audit['unassigned_supports'])}\n"
                                "Connectivity PASS does not establish stability, capacity or as-built accuracy."),
                 bg="#F4EFE6", fg="#5E5140", font=("Segoe UI", 8), wraplength=355, justify="left").pack(anchor="w")

        groupbox = ttk.LabelFrame(left, text="Member group register", padding=7); groupbox.pack(fill="both", expand=True, pady=5)
        self.group_tree = self._tree(groupbox, ("group","count","assigned"), ("Member group","Qty.","Properties"), height=14)
        sc = ttk.Scrollbar(groupbox, orient="vertical", command=self.group_tree.yview)
        self.group_tree.configure(yscrollcommand=sc.set)
        sc.pack(side="right", fill="y")
        self.group_tree.pack(fill="both", expand=True, side="left")
        opt = ttk.LabelFrame(left, text="View options", padding=8)
        opt.pack(side="bottom", fill="x", pady=4, before=groupbox)
        ttk.Checkbutton(opt, text="Show deformed shape after analysis", variable=self.show_deformed, command=self.draw_model).pack(anchor="w", pady=2)
        ttk.Checkbutton(opt, text="Color members by axial tension / compression", variable=self.show_force_colors, command=self.draw_model).pack(anchor="w", pady=2)

        view = ttk.LabelFrame(right, text="Three-dimensional structural model", padding=8)
        view.pack(fill="both", expand=True)
        view_head = ttk.Frame(view); view_head.pack(fill="x", pady=(0,5))
        ttk.Label(view_head, text="HOWRAH BRIDGE  /  GEOMETRY VIEW", style="Section.TLabel").pack(side="left")
        zoom_controls = ttk.Frame(view); zoom_controls.pack(fill="x", pady=(0,4))
        for label, callback in (("Zoom +", lambda: self.zoom_model(0.8)),
                                ("Zoom -", lambda: self.zoom_model(1.25)),
                                ("Fit model", self.fit_model_view),
                                ("Reset view", self.reset_model_view)):
            ttk.Button(zoom_controls, text=label, command=callback).pack(side="left", padx=3)
        view_menu = ttk.Menubutton(zoom_controls, text="Camera")
        menu = tk.Menu(view_menu, tearoff=False)
        for name, elev, azim in (("Isometric",18,-62),("Front",0,-90),("Rear",0,90),
                                 ("Left",0,180),("Right",0,0),("Top",90,-90),("Bottom",-90,-90)):
            menu.add_command(label=name, command=lambda e=elev,a=azim:self._camera_view(e,a))
        view_menu.configure(menu=menu); view_menu.pack(side="left",padx=3)
        self._focus_button=ttk.Button(zoom_controls,text="Focus model",command=self._toggle_model_focus)
        self._focus_button.pack(side="left",padx=3)
        hint = ttk.Label(view,text="Left drag: orbit  |  Middle drag: pan  |  Scroll: zoom",style="Muted.TLabel")
        hint.pack(fill="x",pady=(0,4))
        self._view_zoom = 1.0
        self._view_elev, self._view_azim = 12.0, -72.0
        self._camera_bounds = None
        self.fig = None
        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
            from mpl_toolkits.mplot3d import Axes3D
            # Rectangular rather than square viewport, preserving equal projected pixel scales.
            class WideViewport(Axes3D):
                def apply_aspect(ax, position=None):
                    if position is None: position=ax.get_position(original=True)
                    ax._set_position(position.frozen(),"active")
                    ratio=max(.1,ax.bbox.width/max(1.,ax.bbox.height))
                    half=.095
                    ax.viewLim.intervalx=(-half*ratio,half*ratio)
                    ax.viewLim.intervaly=(-half,half)
                    ax._pseudo_w=2*half*ratio; ax._pseudo_h=2*half
            viewport=tk.Frame(view,bg="#FFFFFF",highlightthickness=0)
            viewport.pack(fill="both",expand=True)
            self._viewport_title=tk.Label(viewport,text="Howrah Bridge – conceptual structural geometry",
                bg="#FFFFFF",fg="#0E1F3D",font=("Segoe UI",9,"bold"),anchor="w",padx=10,pady=5)
            self._viewport_title.pack(fill="x")
            self._viewport_title.bind("<Configure>",lambda e:self._viewport_title.configure(wraplength=max(100,e.width-20)))
            self.fig=Figure(figsize=(3,2),dpi=100,facecolor="#FFFFFF")
            self.ax=WideViewport(self.fig,[.025,.10,.95,.86],facecolor="#FFFFFF",proj_type="ortho")
            self.fig.add_axes(self.ax)
            try: self.ax.mouse_init(rotate_btn=1,pan_btn=2,zoom_btn=3)
            except TypeError: self.ax.mouse_init(rotate_btn=1,zoom_btn=3)
            import matplotlib
            if "axes3d.mouserotationstyle" in matplotlib.rcParams:
                matplotlib.rcParams["axes3d.mouserotationstyle"]="azel"
            self.canvas=FigureCanvasTkAgg(self.fig,master=viewport)
            # Keep original plot toolbar, but reserve its space before the canvas expands.
            self.plot_toolbar=NavigationToolbar2Tk(self.canvas,viewport,pack_toolbar=False)
            self.plot_toolbar.pack(side="bottom",fill="x",pady=(3,0))
            w=self.canvas.get_tk_widget(); w.configure(bg="#FFFFFF",highlightthickness=0)
            w.pack(fill="both",expand=True)
            self.canvas.mpl_connect("scroll_event",self._on_view_scroll)
            self.canvas.mpl_connect("button_release_event",self._save_view_angles)
            self.canvas.mpl_connect("resize_event",self._viewport_resize)
            self.draw_model()
        except Exception as exc:
            self.fig=None
            ttk.Label(view, text=f"3D view unavailable: {exc}").pack()

    def _toggle_model_focus(self):
        """Temporarily hide only the original model summary, never other tabs."""
        if not self._model_focused:
            self._model_sidebar_width=self._model_split.sashpos(0)
            self._model_split.forget(self._model_left)
            self._model_focused=True
            self._focus_button.configure(text="Restore panel")
        else:
            self._model_split.insert(0,self._model_left,weight=0)
            self._model_focused=False
            self._focus_button.configure(text="Focus model")
            self.root.after_idle(lambda:self._model_split.sashpos(0,self._model_sidebar_width))

    def _build_properties_tab(self):
        ttk = self.ttk
        pan = ttk.Panedwindow(self.tab_props,orient="horizontal"); pan.pack(fill="both",expand=True)
        l=ttk.Frame(pan); r=ttk.Frame(pan); pan.add(l,weight=1); pan.add(r,weight=2)
        mats=ttk.LabelFrame(l,text="Material library",padding=6); mats.pack(fill="both",expand=True,pady=4)
        self.mat_tree=self._tree(mats,("id","E","G","rho","fy"),("ID","E MPa","G MPa","Density kg/m³","Fy MPa"),height=8); self.mat_tree.pack(fill="both",expand=True)
        ttk.Button(mats,text="Add material",command=self.add_material).pack(side="left",pady=4)
        ttk.Button(mats,text="Edit selected",command=self.edit_material).pack(side="left",pady=4)
        ttk.Button(mats,text="Remove selected",command=lambda:self.remove_item("materials",self.mat_tree)).pack(side="left",pady=4)
        secs=ttk.LabelFrame(l,text="Section library",padding=6); secs.pack(fill="both",expand=True,pady=4)
        self.sec_tree=self._tree(secs,("id","A","Iy","Iz","J"),("ID","A mm²","Iy mm⁴","Iz mm⁴","J mm⁴"),height=8); self.sec_tree.pack(fill="both",expand=True)
        ttk.Button(secs,text="Add section",command=self.add_section).pack(side="left",pady=4)
        ttk.Button(secs,text="Edit selected",command=self.edit_section).pack(side="left",pady=4)
        ttk.Button(secs,text="Remove selected",command=lambda:self.remove_item("sections",self.sec_tree)).pack(side="left",pady=4)
        assign=ttk.LabelFrame(r,text="Assign properties by member group",padding=10); assign.pack(fill="x",pady=4)
        self.group_var=self.tk.StringVar(); self.mat_var=self.tk.StringVar(); self.sec_var=self.tk.StringVar(); self.type_var=self.tk.StringVar(value="FRAME")
        self.beta_var=self.tk.StringVar(value="0.0"); self.release_i_var=self.tk.StringVar(value="000000"); self.release_j_var=self.tk.StringVar(value="000000")
        for label,var in [("Member group",self.group_var),("Material",self.mat_var),("Section",self.sec_var),("Element formulation",self.type_var),
                          ("Local roll beta (deg)",self.beta_var),("End i release (6 chars)",self.release_i_var),("End j release (6 chars)",self.release_j_var)]:
            row=ttk.Frame(assign); row.pack(fill="x",pady=4); ttk.Label(row,text=label,width=20).pack(side="left")
            if label=="Member group":
                self.group_box=ttk.Combobox(row,textvariable=var,state="readonly"); self.group_box.pack(side="left",fill="x",expand=True)
                self.group_box.bind("<<ComboboxSelected>>",self.load_group_assignment)
            elif label=="Material":
                self.mat_box=ttk.Combobox(row,textvariable=var,state="readonly"); self.mat_box.pack(side="left",fill="x",expand=True)
            elif label=="Section":
                self.sec_box=ttk.Combobox(row,textvariable=var,state="readonly"); self.sec_box.pack(side="left",fill="x",expand=True)
            else:
                ttk.Combobox(row,textvariable=var,state="readonly",values=["FRAME","TRUSS"]).pack(side="left",fill="x",expand=True)
        ttk.Button(assign,text="Load selected group's current values",command=self.load_group_assignment).pack(anchor="e",pady=3)
        ttk.Button(assign,text="Apply assignment to entire group",command=self.assign_group).pack(anchor="e",pady=6)
        override_row=ttk.Frame(r); override_row.pack(fill="x",pady=4)
        ttk.Button(override_row,text="Create / edit individual member override",command=self.edit_member_override).pack(side="left",padx=3)
        ttk.Button(override_row,text="Remove individual override",command=self.remove_member_override).pack(side="left",padx=3)
        ttk.Label(r,text="Frame elements require A, Iy, Iz and J. Truss elements use axial EA only. Member overrides take precedence over group assignments. DEMO_* property defaults are synthetic tutorial values, not Howrah Bridge data.",wraplength=650,foreground="#8b4513").pack(anchor="w",pady=8)
        self.assignment_tree=self._tree(r,("group","count","type","material","section","status"),("Group","Members","Type","Material","Section","Status"),height=18)
        self.assignment_tree.pack(fill="both",expand=True)

    def _build_support_tab(self):
        tk, ttk = self.tk, self.ttk
        note = tk.Frame(self.tab_support, bg="#F4EFE6", highlightbackground="#CDBA90", highlightthickness=1, padx=12, pady=10)
        note.pack(fill="x", pady=(0,8))
        tk.Label(note, text="SUPPORT CONDITIONS REQUIRE ENGINEERING CONFIRMATION", bg="#F4EFE6", fg="#6E4F1F",
                 font=("Segoe UI",9,"bold")).pack(anchor="w")
        tk.Label(note, text="Imported coordinates identify support locations only. Restraints and spring stiffnesses are model inputs; presets are not evidence of actual bridge bearing behavior.",
                 bg="#F4EFE6", fg="#5E5140", font=("Segoe UI",8), wraplength=1200, justify="left").pack(anchor="w", pady=(3,0))
        card = ttk.LabelFrame(self.tab_support, text="Support location register", padding=8); card.pack(fill="both",expand=True,pady=4)
        self.support_tree = self._tree(card,("node","x","y","z","restraint","status"),
                                       ("Node","X (m)","Y (m)","Z (m)","DOF mask  UX UY UZ RX RY RZ","Assignment status"),height=18)
        self.support_tree.pack(fill="both",expand=True)
        actions = ttk.LabelFrame(self.tab_support, text="Restraint assignment", padding=10); actions.pack(fill="x",pady=5)
        row = ttk.Frame(actions); row.pack(fill="x")
        ttk.Label(row,text="Preset for conceptual studies:").pack(side="left",padx=(0,8))
        self.support_preset = self.tk.StringVar(value="FIXED")
        ttk.Combobox(row,textvariable=self.support_preset,state="readonly",values=["FIXED","PINNED","ROLLER_X","ROLLER_Y","ROLLER_Z","FREE"],width=18).pack(side="left",padx=4)
        ttk.Button(row,text="Assign preset",command=self.assign_support,style="Primary.TButton").pack(side="left",padx=4)
        ttk.Button(row,text="Custom six-DOF mask",command=self.custom_support).pack(side="left",padx=4)
        ttk.Button(row,text="Support springs",command=self.assign_support_springs).pack(side="left",padx=4)
        ttk.Button(row,text="Clear assignment",command=self.clear_support).pack(side="left",padx=4)
        ttk.Label(actions,text="Mask: 1 = restrained, 0 = free. Spring stiffness uses consistent SI units (N/m or N·m/rad).",
                  style="Muted.TLabel").pack(anchor="w",pady=(7,0))
    def _build_load_tab(self):
        tk, ttk = self.tk, self.ttk
        note = tk.Frame(self.tab_loads, bg="#F4EFE6", highlightbackground="#CDBA90", highlightthickness=1, padx=12, pady=9)
        note.pack(fill="x",pady=(0,8))
        tk.Label(note,text="LOAD BASIS / REVIEW REQUIRED",bg="#F4EFE6",fg="#6E4F1F",font=("Segoe UI",8,"bold")).pack(anchor="w")
        tk.Label(note,text="SI units: nodal forces N, moments N·m, member loads N/m. X = bridge longitudinal, Y = transverse, Z = vertical. Demonstration traffic values and Group I/IB factors reference legacy NSCP Vol. II—Bridges (1997) / AASHTO 16th Ed. (1996); examples are partial and are not verified current requirements or Howrah Bridge design actions. Missing stream-flow, wind, sidewalk, seismic and project temperature inputs remain identified or disabled.",
                 bg="#F4EFE6",fg="#5E5140",font=("Segoe UI",8),wraplength=1200,justify="left").pack(anchor="w",pady=(3,0))
        pan=ttk.Panedwindow(self.tab_loads,orient="horizontal");pan.pack(fill="both",expand=True)
        left=ttk.Frame(pan);right=ttk.Frame(pan);pan.add(left,weight=1);pan.add(right,weight=2)
        cases=ttk.LabelFrame(left,text="Load cases",padding=8);cases.pack(fill="both",expand=True,pady=(0,6))
        self.case_tree=self._tree(cases,("id","name","selfweight"),("ID","Load case","SW factor"),height=11);self.case_tree.pack(fill="both",expand=True)
        buttons=ttk.Frame(cases);buttons.pack(fill="x",pady=(6,0))
        ttk.Button(buttons,text="Add case",command=self.add_load_case).pack(side="left",padx=2)
        ttk.Button(buttons,text="Remove",command=self.remove_load_case).pack(side="left",padx=2)
        ttk.Button(buttons,text="Reload Rev. 5.2 preset",command=self.reset_demo_loads,style="Accent.TButton").pack(side="right",padx=2)
        combos=ttk.LabelFrame(left,text="Load combinations",padding=8);combos.pack(fill="both",expand=True,pady=(6,0))
        self.combo_tree=self._tree(combos,("id","name","factors"),("ID","Combination","Factors"),height=9);self.combo_tree.pack(fill="both",expand=True)
        row=ttk.Frame(combos);row.pack(fill="x",pady=(6,0))
        ttk.Button(row,text="Add combination",command=self.add_combination).pack(side="left",padx=2)
        ttk.Button(row,text="Remove",command=self.remove_combination).pack(side="left",padx=2)
        self.load_detail=ttk.LabelFrame(right,text="Selected load case — applied actions",padding=8);self.load_detail.pack(fill="both",expand=True)
        self.load_tree=self._tree(self.load_detail,("kind","target","values"),("Load type","Node / member","Magnitude and direction"),height=21)
        self.load_tree.pack(fill="both",expand=True)
        action=ttk.LabelFrame(right,text="Load editing tools",padding=8);action.pack(fill="x",pady=(7,0))
        for text,cmd in [("Nodal load",self.add_nodal_load),("Uniform member load",self.add_uniform_load),
                         ("Member point load",self.add_point_load),("Temperature load",self.add_temperature_load),
                         ("Self-weight factor",self.set_selfweight),("Remove selected",self.remove_selected_load)]:
            ttk.Button(action,text=text,command=cmd).pack(side="left",padx=3,pady=2)
        self.case_tree.bind("<<TreeviewSelect>>",lambda e:self.refresh_load_details())
    def _build_analysis_tab(self):
        ttk = self.ttk
        head=ttk.Frame(self.tab_analysis);head.pack(fill="x",pady=(0,8))
        ttk.Label(head,text="ANALYSIS WORKSPACE",style="Title.TLabel").pack(side="left")
        ttk.Label(head,text="Linear static response  •  Modal eigenvalue analysis",style="Muted.TLabel").pack(side="right",pady=5)
        actions=ttk.LabelFrame(self.tab_analysis,text="Run analysis",padding=10);actions.pack(fill="x",pady=4)
        row=ttk.Frame(actions);row.pack(fill="x")
        ttk.Label(row,text="Analysis item").pack(side="left")
        self.analysis_var=self.tk.StringVar()
        self.analysis_box=ttk.Combobox(row,textvariable=self.analysis_var,state="readonly",width=58)
        self.analysis_box.pack(side="left",padx=7)
        ttk.Button(row,text="Run linear static",command=self.run_analysis,style="Primary.TButton").pack(side="left",padx=5)
        ttk.Button(row,text="Run modal analysis",command=self.run_modal_analysis,style="Accent.TButton").pack(side="left",padx=5)
        ttk.Button(row,text="Export results to Excel",command=self.export_results).pack(side="left",padx=5)
        ttk.Button(row,text="Export results CSV bundle",command=self.export_csv).pack(side="left",padx=5)
        ttk.Button(row,text="Export calculation PDF",command=self.export_report_pdf).pack(side="left",padx=5)
        ttk.Button(row,text="Export detailed report (.txt)",command=self.export_report).pack(side="left",padx=5)
        self.audit_label=ttk.Label(self.tab_analysis,text="Analysis requires material/section/formulation assignments for every member and six-DOF restraints at all support locations.",wraplength=1200)
        self.audit_label.pack(anchor="w",pady=7)
        view=ttk.Frame(self.tab_analysis);view.pack(fill="x",pady=(0,6))
        ttk.Button(view,text="Show deformed shape",command=self.show_deformed_shape).pack(side="left",padx=(0,5))
        ttk.Button(view,text="Show original geometry",command=self.show_original_shape).pack(side="left",padx=5)
        export_views = ttk.Frame(self.tab_analysis)
        export_views.pack(fill="x", pady=(2, 7))
        ttk.Button(export_views, text="Export structural drawing set (A1 PDF)",
                   command=self.export_structural_drawings, style="Accent.TButton").pack(side="left", padx=(0, 6))
        ttk.Button(export_views, text="Export A1 landscape poster (PDF + PNG)",
                   command=self.export_a1_poster, style="Primary.TButton").pack(side="left", padx=6)
        ttk.Label(export_views, text="Drawing sheets are vector PDF; poster PNG is exported at 300 dpi.",
                  style="Muted.TLabel").pack(side="left", padx=10)
        result_card=ttk.LabelFrame(self.tab_analysis,text="Analysis report / numerical results",padding=8);result_card.pack(fill="both",expand=True)
        self.result_text=self.tk.Text(result_card,wrap="none",height=28,font=("Consolas",9),bg="#F6F8FB",fg="#1C2B40",
                                      insertbackground="#1C2B40",relief="flat",padx=12,pady=10,selectbackground="#C9D8EC")
        yscroll=ttk.Scrollbar(result_card,orient="vertical",command=self.result_text.yview)
        xscroll=ttk.Scrollbar(result_card,orient="horizontal",command=self.result_text.xview)
        self.result_text.configure(yscrollcommand=yscroll.set,xscrollcommand=xscroll.set)
        result_card.rowconfigure(0,weight=1);result_card.columnconfigure(0,weight=1)
        self.result_text.grid(row=0,column=0,sticky="nsew")
        yscroll.grid(row=0,column=1,sticky="ns");xscroll.grid(row=1,column=0,sticky="ew")
    def refresh_all(self):
        # Any input change invalidates previously calculated results.
        had_results = self.result is not None
        self.result = None
        self.show_deformed.set(False)
        if had_results:
            self.status.set("Inputs changed — previous results cleared as stale. Run analysis again before exporting.")
        self.refresh_model_groups(); self.refresh_properties(); self.refresh_supports(); self.refresh_loads(); self.refresh_analysis()
        self.draw_model()

    def refresh_model_groups(self):
        self.group_tree.delete(*self.group_tree.get_children())
        counts=Counter(m["group"] for m in self.model["members"])
        for g,n in sorted(counts.items()):
            a=self.data["group_assignments"].get(g,{})
            status="ASSIGNED" if a.get("material_id") in self.data["materials"] and a.get("section_id") in self.data["sections"] and a.get("element_type") in ("FRAME","TRUSS") else "UNASSIGNED"
            self.group_tree.insert("","end",values=(g,n,status))

    def refresh_properties(self):
        for tree in (self.mat_tree,self.sec_tree,self.assignment_tree): tree.delete(*tree.get_children())
        for mid,m in sorted(self.data["materials"].items()): self.mat_tree.insert("","end",iid=mid,values=(mid,m.get("E_MPa"),m.get("G_MPa"),m.get("density_kg_m3"),m.get("Fy_MPa","")))
        for sid,s in sorted(self.data["sections"].items()): self.sec_tree.insert("","end",iid=sid,values=(sid,s.get("A_mm2"),s.get("Iy_mm4"),s.get("Iz_mm4"),s.get("J_mm4")))
        counts=Counter(m["group"] for m in self.model["members"])
        groups=sorted(counts)
        self.group_box["values"]=groups
        self.mat_box["values"]=list(self.data["materials"])
        self.sec_box["values"]=list(self.data["sections"])
        for g in groups:
            a=self.data["group_assignments"].get(g,{})
            complete=a.get("material_id") in self.data["materials"] and a.get("section_id") in self.data["sections"] and a.get("element_type") in ("FRAME","TRUSS")
            self.assignment_tree.insert("","end",values=(g,counts[g],a.get("element_type","UNASSIGNED"),a.get("material_id","UNASSIGNED"),a.get("section_id","UNASSIGNED"),"ASSIGNED" if complete else "UNASSIGNED"))
        if groups and not self.group_var.get(): self.group_var.set(groups[0])

    def refresh_supports(self):
        self.support_tree.delete(*self.support_tree.get_children())
        for s in self.model["supports"]:
            nid=s["node_id"]; x,y,z=self.model["nodes"][nid]; flags=self.data["support_restraints"].get(str(nid))
            mask="TBD" if flags is None else "".join("1" if b else "0" for b in flags)
            springs=self.data.get("support_springs",{}).get(str(nid),{})
            spring_text="; springs: "+", ".join(springs) if springs else ""
            status="UNASSIGNED" if flags is None else ("DEMO ASSUMPTION" if self.data.get("demo_defaults_loaded") else "USER ASSIGNED — verify physically")
            status += spring_text
            self.support_tree.insert("","end",iid=str(nid),values=(nid,f"{x:.3f}",f"{y:.3f}",f"{z:.3f}",mask,status))

    def refresh_loads(self):
        self.case_tree.delete(*self.case_tree.get_children()); self.combo_tree.delete(*self.combo_tree.get_children())
        for c in self.data["load_cases"]:
            self.case_tree.insert("","end",iid=f"lc{c['id']}",values=(c["id"],c["name"],c.get("self_weight_factor",0.0)))
        for c in self.data["combinations"]:
            factors=", ".join(f"{k}:{v:g}" for k,v in c["factors"].items())
            display_name = ("[DISABLED] " if c.get("enabled", True) is False else ("[PARTIAL] " if c.get("complete") is False else "")) + c["name"]
            self.combo_tree.insert("","end",iid=f"comb{c['id']}",values=(c["id"],display_name,factors))
        self.refresh_load_details()

    def refresh_load_details(self):
        if not hasattr(self,"load_tree"): return
        self.load_tree.delete(*self.load_tree.get_children())
        sel=self.case_tree.selection()
        if not sel: return
        cid=sel[0][2:]; lc=next((c for c in self.data["load_cases"] if str(c["id"])==cid),None)
        if not lc:return
        for i,n in enumerate(lc.get("nodal_loads",[])):
            vals=f"FX={n.get('fx_N',0)}, FY={n.get('fy_N',0)}, FZ={n.get('fz_N',0)} N; M=({n.get('mx_Nm',0)}, {n.get('my_Nm',0)}, {n.get('mz_Nm',0)}) N.m"
            self.load_tree.insert("","end",iid=f"nodal:{i}",values=("NODAL",n["node_id"],vals))
        for i,d in enumerate(lc.get("uniform_member_loads",[])):
            vals=f"({d.get('wx_N_m',0)}, {d.get('wy_N_m',0)}, {d.get('wz_N_m',0)}) N/m [{d.get('system','global')}]"
            self.load_tree.insert("","end",iid=f"uniform:{i}",values=("UNIFORM MEMBER",d["member_id"],vals))
        for i,p in enumerate(lc.get("point_member_loads",[])):
            vals=f"a={p['distance_m']} m; P=({p.get('px_N',0)}, {p.get('py_N',0)}, {p.get('pz_N',0)}) N"
            self.load_tree.insert("","end",iid=f"point:{i}",values=("POINT MEMBER",p["member_id"],vals))
        for i,t in enumerate(lc.get("temperature_member_loads",[])):
            vals=f"ΔT={t.get('deltaT_C',0)} °C; alpha={t.get('alpha_per_C','material default')} 1/°C"
            self.load_tree.insert("","end",iid=f"temperature:{i}",values=("TEMPERATURE",t["member_id"],vals))

    def refresh_analysis(self):
        audit=assignment_audit(self.model,self.data)
        prefix = "DEMO DEFAULTS ACTIVE — HYPOTHETICAL ONLY | " if self.data.get("demo_defaults_loaded") else ""
        self.audit_label.config(text=prefix + f"Unassigned groups: {len(audit['unassigned_groups'])} ({audit['unassigned_member_count']} members) | Supports unassigned: {len(audit['unassigned_supports'])} | Materials: {audit['material_count']} | Sections: {audit['section_count']} | Load cases: {audit['load_case_count']} | Combinations: {audit['combination_count']} | Analysis ready: {audit['can_analyze']}")
        items=[]
        for c in self.data["load_cases"]:
            label = "[DISABLED] " if c.get("enabled", True) is False else ""
            items.append(f"CASE {c['id']}: {label}{c['name']}")
        for c in self.data["combinations"]:
            label = "[DISABLED] " if c.get("enabled", True) is False else ("[PARTIAL] " if c.get("complete") is False else "")
            items.append(f"COMB {c['id']}: {label}{c['name']}")
        self.analysis_box["values"]=items
        if items and self.analysis_var.get() not in items:self.analysis_var.set(items[0])
        if audit["can_analyze"]:
            self.status.set("HYPOTHETICAL DEMO DEFAULTS ACTIVE — results are for software demonstration only." if self.data.get("demo_defaults_loaded") else "Analysis inputs assigned. Verify all inputs before interpretation.")
        else:
            self.status.set("Input incomplete. Analysis is blocked until member properties and support restraints are assigned.")

    def _save_view_angles(self, _event=None):
        if self.fig is not None:
            self._view_elev,self._view_azim=float(self.ax.elev),float(self.ax.azim)
            self._camera_bounds=tuple((float(a),float(b)) for a,b in
                 (self.ax.get_xlim3d(),self.ax.get_ylim3d(),self.ax.get_zlim3d()))

    def _on_view_scroll(self,event):
        if self.fig is not None and event.inaxes is self.ax:
            self.zoom_model(.85 if event.button=="up" else 1/.85)

    def _camera_view(self,elev,azim):
        if self.fig is None:return
        self._view_elev,self._view_azim=elev,azim
        self.ax.view_init(elev=elev,azim=azim)
        self._fit_camera_box();self.canvas.draw_idle()

    def _fit_camera_box(self):
        from itertools import product
        from mpl_toolkits.mplot3d import proj3d
        bounds=(self.ax.get_xlim3d(),self.ax.get_ylim3d(),self.ax.get_zlim3d())
        spans=[abs(b-a) for a,b in bounds]
        self.ax.set_box_aspect(spans,zoom=1.)
        self.ax.apply_aspect()
        corners=np.array(list(product(*bounds)),float)
        x,y,_=proj3d.proj_transform(corners[:,0],corners[:,1],corners[:,2],self.ax.get_proj())
        px=max(float(np.ptp(x)),1e-9);py=max(float(np.ptp(y)),1e-9)
        ratio=max(.1,self.ax.bbox.width/max(1.,self.ax.bbox.height))
        zoom=max(.3,min(5.5,.86*min(.19*ratio/px,.19/py)))
        self.ax.set_box_aspect(spans,zoom=zoom)

    def _viewport_resize(self,event=None):
        if self.fig is not None and self._camera_bounds is not None:
            self._fit_camera_box();self.canvas.draw_idle()

    def _apply_view_bounds(self):
        if self._camera_bounds is None:
            xyz=np.asarray(list(self.model["nodes"].values()),dtype=float)
            lo,hi=xyz.min(axis=0),xyz.max(axis=0)
            span=hi-lo;span=np.maximum(span,max(float(span.max()),1.)*.035)*1.045
            center=(lo+hi)/2
            self._camera_bounds=tuple((c-s/2,c+s/2) for c,s in zip(center,span))
        for fn,(a,b) in zip((self.ax.set_xlim3d,self.ax.set_ylim3d,self.ax.set_zlim3d),self._camera_bounds):fn(a,b)
        self.ax.view_init(elev=self._view_elev,azim=self._view_azim)
        self._fit_camera_box()

    def zoom_model(self,scale):
        if self.fig is None:return
        self._save_view_angles()
        z=max(.04,min(30.,self._view_zoom*scale)); factor=z/self._view_zoom;self._view_zoom=z
        self._camera_bounds=tuple(((a+b)/2-(b-a)*factor/2,(a+b)/2+(b-a)*factor/2)
            for a,b in (self.ax.get_xlim3d(),self.ax.get_ylim3d(),self.ax.get_zlim3d()))
        self._apply_view_bounds();self.canvas.draw_idle()

    def fit_model_view(self):
        if self.fig is None:return
        self._save_view_angles();self._view_zoom=1.;self._camera_bounds=None
        self._apply_view_bounds();self.canvas.draw_idle()

    def reset_model_view(self):
        if self.fig is None:return
        self._view_elev,self._view_azim=12.,-72.;self._view_zoom=1.;self._camera_bounds=None
        self._apply_view_bounds();self.canvas.draw_idle()

    def draw_model(self):
        if self.fig is None:return
        from mpl_toolkits.mplot3d.art3d import Line3DCollection
        from matplotlib.lines import Line2D
        self.ax.clear(); segs=[]; deformed_segs=[]; deformation_scale=1.0
        disp={}
        if self.show_deformed.get() and self.result is not None:
            for i,nid in enumerate(self.result["node_ids"]):
                disp[nid]=self.result["U"][6*i:6*i+3]
            dmax=max((float(np.linalg.norm(v)) for v in disp.values()),default=0.0)
            if dmax>1e-14: deformation_scale=1.0/dmax  # auto-scale maximum translation to 1 m for visibility
        for m in self.model["members"]:
            p1=np.asarray(self.model["nodes"][m["i"]],float); p2=np.asarray(self.model["nodes"][m["j"]],float)
            segs.append([p1,p2])
            if disp:
                q1=p1+deformation_scale*disp[m["i"]];q2=p2+deformation_scale*disp[m["j"]]
                deformed_segs.append([q1,q2])
        display_segments = deformed_segs if deformed_segs else segs
        if self.show_force_colors.get() and self.result is not None:
            force_map = {r["member_id"]: r["axial_tension_positive_N"] for r in self.result["member_results"]}
            colors = ["#777777" if abs(force_map.get(m["id"], 0.0)) < 1e-6
                      else ("#2E6DB4" if force_map.get(m["id"], 0.0) > 0 else "#c43b3b")
                      for m in self.model["members"]]
            self.ax.add_collection3d(Line3DCollection(display_segments,colors=colors,linewidths=1.0,alpha=.95))
            self.ax.legend(handles=[Line2D([0],[0],color="#2E6DB4",lw=2,label="Axial tension"),
                                    Line2D([0],[0],color="#c43b3b",lw=2,label="Axial compression"),
                                    Line2D([0],[0],color="#777777",lw=2,label="Near zero")],loc="upper left")
        else:
            self.ax.add_collection3d(Line3DCollection(segs,colors="#A9B3BF" if disp else self._ui_colors["blue"],linewidths=.55 if disp else .64,alpha=.35 if disp else .92))
            if deformed_segs:
                self.ax.add_collection3d(Line3DCollection(deformed_segs,colors="#C58B2A",linewidths=.8,alpha=.95))
        pts=np.asarray(list(self.model["nodes"].values()))
        self.ax.scatter(pts[:,0],pts[:,1],pts[:,2],s=2,c="#7D8898",alpha=.45)
        # Architectural context: DXF VISUAL_ONLY layer is display-only and
        # must never enter the FEM incidence/analysis model.
        dxf_path=self.model["data_dir"]/"model_3d.dxf"
        drew_dxf=False
        try:
            import ezdxf
            doc=ezdxf.readfile(dxf_path)
            for ent in doc.modelspace().query("LINE"):
                if str(ent.dxf.layer).upper()=="VISUAL_ONLY":
                    a=np.asarray(ent.dxf.start,float); b=np.asarray(ent.dxf.end,float)
                    self.ax.plot([a[0],b[0]],[a[1],b[1]],[a[2],b[2]],color="#A3ACB9",linewidth=.8,alpha=.55)
                    drew_dxf=True
        except Exception:
            drew_dxf=False
        if not drew_dxf:
            p=self.model["data_dir"]/"visual_context.csv"
            if p.exists():
                try:
                    for r in read_csv(p):
                        a=[float(r[k]) for k in ("x1_m","y1_m","z1_m")]; b=[float(r[k]) for k in ("x2_m","y2_m","z2_m")]
                        self.ax.plot([a[0],b[0]],[a[1],b[1]],[a[2],b[2]],color="#A3ACB9",linewidth=.7,alpha=.5)
                except Exception: pass
        self.ax.set_xlabel("X – bridge length (m)"); self.ax.set_ylabel("Y – transverse (m)"); self.ax.set_zlabel("Z – vertical (m)")
        title="Howrah Bridge – imported conceptual node/member geometry"
        if deformed_segs:title += f" | deformed shape (visual scale {deformation_scale:.3g}×; max shown displacement 1 m)"
        if self.show_force_colors.get() and self.result is not None:title += " | axial force coloring"
        self._viewport_title.configure(text=title)
        self.ax.set_title("")
        self.fig.set_facecolor("#FFFFFF")
        self.ax.set_facecolor("#FFFFFF")
        self.ax.grid(False)
        self.ax.tick_params(labelsize=6,pad=1,colors="#6B7889")
        from matplotlib.ticker import MaxNLocator, FixedLocator
        self.ax.xaxis.set_major_locator(MaxNLocator(6))
        self.ax.yaxis.set_major_locator(FixedLocator([0.]))
        self.ax.zaxis.set_major_locator(MaxNLocator(3))
        for axis in (self.ax.xaxis,self.ax.yaxis,self.ax.zaxis):
            axis.set_pane_color((1.,1.,1.,0.))
            axis.line.set_color("#8A97A8")
        self.ax.set_xlabel("X (m)",labelpad=1,fontsize=7,color="#6B7889")
        self.ax.set_ylabel("Y (m)",labelpad=1,fontsize=7,color="#6B7889")
        self.ax.set_zlabel("Z (m)",labelpad=1,fontsize=7,color="#6B7889")
        self._apply_view_bounds()
        self.canvas.draw_idle()

    # ----------------------- library editing --------------------------
    def add_material(self):
        from tkinter import simpledialog
        vals={}
        for key,label,default in [("E_MPa","Elastic modulus E (MPa)",200000),("G_MPa","Shear modulus G (MPa)",76923),
            ("density_kg_m3","Mass density (kg/m3)",7850),("Fy_MPa","Yield strength Fy (MPa)",0),
            ("Fu_MPa","Ultimate strength Fu (MPa)",0),("alpha_per_C","Thermal expansion coefficient (1/C)",1.2e-5)]:
            v=simpledialog.askfloat("Add material",label,initialvalue=default,parent=self.root)
            if v is None:return
            vals[key]=v
        mid=simpledialog.askstring("Material ID","Enter unique material ID",parent=self.root)
        if not mid:return
        if mid in self.data["materials"]: self.messagebox.showerror("Duplicate","Material ID already exists.");return
        vals["status"]="USER_ENTERED — verification/source not recorded"
        vals["source_note"]="User-entered. Not verified as Howrah Bridge material."
        self.data["materials"][mid]=vals; self.refresh_all()

    def add_section(self):
        from tkinter import simpledialog
        sid=simpledialog.askstring("Section ID","Enter unique section ID",parent=self.root)
        if not sid:return
        if sid in self.data["sections"]:self.messagebox.showerror("Duplicate","Section ID already exists.");return
        vals={}
        for key,label,default,minval in [("A_mm2","Area A (mm2)",10000,1e-12),("Iy_mm4","Iy (mm4) - 0 for TRUSS-only section",0,0),("Iz_mm4","Iz (mm4) - 0 for TRUSS-only section",0,0),("J_mm4","Torsion constant J (mm4) - 0 for TRUSS-only section",0,0)]:
            v=simpledialog.askfloat("Add section",f"{sid}: {label}",initialvalue=default,minvalue=minval,parent=self.root)
            if v is None:return
            vals[key]=v
        vals["status"]="USER_ENTERED — verify source and section geometry"
        vals["source_note"]="User-entered. Not verified as a Howrah Bridge section."
        self.data["sections"][sid]=vals; self.refresh_all()

    def edit_material(self):
        from tkinter import simpledialog
        sel=self.mat_tree.selection()
        if not sel:return
        mid=sel[0]; m=self.data["materials"][mid]
        fields=[("E_MPa","Elastic modulus E (MPa)"),("G_MPa","Shear modulus G (MPa)"),
                ("density_kg_m3","Mass density (kg/m3)"),("Fy_MPa","Yield strength Fy (MPa)"),
                ("Fu_MPa","Ultimate strength Fu (MPa)"),("alpha_per_C","Thermal expansion coefficient (1/C)")]
        updated=dict(m)
        for key,label in fields:
            value=simpledialog.askfloat("Edit material",label,initialvalue=float(m.get(key,0.0)),minvalue=0.0,parent=self.root)
            if value is None:return
            updated[key]=value
        updated["status"]="USER_EDITED — verification/source not recorded"
        self.data["materials"][mid]=updated;self.refresh_all()

    def edit_section(self):
        from tkinter import simpledialog
        sel=self.sec_tree.selection()
        if not sel:return
        sid=sel[0]; sec=self.data["sections"][sid]
        fields=[("A_mm2","Area A (mm2)",1e-12),("Iy_mm4","Iy (mm4)",0.0),
                ("Iz_mm4","Iz (mm4)",0.0),("J_mm4","Torsion constant J (mm4)",0.0)]
        updated=dict(sec)
        for key,label,minval in fields:
            value=simpledialog.askfloat("Edit section",label,initialvalue=float(sec.get(key,0.0)),minvalue=minval,parent=self.root)
            if value is None:return
            updated[key]=value
        updated["status"]="USER_EDITED — verify source and section geometry"
        self.data["sections"][sid]=updated;self.refresh_all()

    def remove_item(self,kind,tree):
        sel=tree.selection()
        if not sel:return
        key=sel[0]
        if self.messagebox.askyesno("Confirm",f"Remove {kind[:-1]} {key}? Existing group assignments may become unassigned."):
            self.data[kind].pop(key,None)
            if kind=="materials":
                for a in self.data["group_assignments"].values():
                    if a.get("material_id")==key:a["material_id"]="UNASSIGNED"
            else:
                for a in self.data["group_assignments"].values():
                    if a.get("section_id")==key:a["section_id"]="UNASSIGNED"
            self.refresh_all()

    def load_group_assignment(self,event=None):
        g=self.group_var.get()
        if not g:return
        a=self.data["group_assignments"].get(g,{})
        self.mat_var.set(a.get("material_id","UNASSIGNED"));self.sec_var.set(a.get("section_id","UNASSIGNED"))
        self.type_var.set(a.get("element_type","UNASSIGNED"));self.beta_var.set(str(a.get("beta_deg",0.0)))
        self.release_i_var.set(a.get("release_i","000000"));self.release_j_var.set(a.get("release_j","000000"))

    def assign_group(self):
        g=self.group_var.get(); mid=self.mat_var.get(); sid=self.sec_var.get(); et=self.type_var.get()
        if not g or mid not in self.data["materials"] or sid not in self.data["sections"]:
            self.messagebox.showwarning("Incomplete","Create/select a material and section first.");return
        try:
            beta=float(self.beta_var.get()); ri=self.release_i_var.get().strip();rj=self.release_j_var.get().strip()
            if len(ri)!=6 or len(rj)!=6 or any(ch not in "01" for ch in ri+rj):raise ValueError("Each end release must be six characters containing only 0 or 1.")
            if et=="TRUSS" and (ri!="000000" or rj!="000000"):raise ValueError("TRUSS formulation does not use frame release masks.")
        except Exception as exc:self.messagebox.showerror("Invalid assignment",str(exc));return
        a=self.data["group_assignments"][g]
        a.update({"material_id":mid,"section_id":sid,"element_type":et,"beta_deg":beta,"release_i":ri,"release_j":rj})
        a["status"]="USER_ASSIGNED — verify against engineering records"
        self.refresh_all(); self.status.set(f"Assigned {g}: {et}, {mid}, {sid}. Verify before engineering use.")

    def edit_member_override(self):
        """Assign properties to one member without changing its whole group."""
        from tkinter import simpledialog
        mid = simpledialog.askinteger("Member override", "Member ID", minvalue=1, parent=self.root)
        if mid is None: return
        member = next((m for m in self.model["members"] if m["id"] == mid), None)
        if member is None:
            self.messagebox.showerror("Unknown member", f"Member {mid} does not exist."); return
        current = effective_member_assignment(self.data, member)
        mat_id = simpledialog.askstring("Member override", "Material ID", initialvalue=current.get("material_id", ""), parent=self.root)
        if mat_id is None: return
        sec_id = simpledialog.askstring("Member override", "Section ID", initialvalue=current.get("section_id", ""), parent=self.root)
        if sec_id is None: return
        etype = simpledialog.askstring("Member override", "Element type: FRAME or TRUSS", initialvalue=current.get("element_type", "FRAME"), parent=self.root)
        if etype is None: return
        etype = etype.strip().upper()
        beta = simpledialog.askfloat("Member override", "Local roll beta (degrees)", initialvalue=float(current.get("beta_deg", 0.0)), parent=self.root)
        if beta is None: return
        ri = simpledialog.askstring("Member override", "End i release (6 chars, 0/1)", initialvalue=current.get("release_i", "000000"), parent=self.root)
        if ri is None: return
        rj = simpledialog.askstring("Member override", "End j release (6 chars, 0/1)", initialvalue=current.get("release_j", "000000"), parent=self.root)
        if rj is None: return
        candidate = {"material_id": mat_id.strip(), "section_id": sec_id.strip(), "element_type": etype,
                     "beta_deg": beta, "release_i": ri.strip(), "release_j": rj.strip()}
        if candidate["material_id"] not in self.data["materials"] or candidate["section_id"] not in self.data["sections"]:
            self.messagebox.showerror("Unknown property", "Choose material and section IDs that exist in the libraries."); return
        if etype not in ("FRAME", "TRUSS") or len(candidate["release_i"]) != 6 or len(candidate["release_j"]) != 6 or any(c not in "01" for c in candidate["release_i"] + candidate["release_j"]):
            self.messagebox.showerror("Invalid override", "Use FRAME/TRUSS and two six-character 0/1 release masks."); return
        if etype == "TRUSS" and (candidate["release_i"] != "000000" or candidate["release_j"] != "000000"):
            self.messagebox.showerror("Invalid override", "TRUSS formulation does not use frame end-release masks."); return
        candidate["status"] = "INDIVIDUAL USER OVERRIDE — VERIFY SOURCE"
        self.data.setdefault("member_overrides", {})[str(mid)] = candidate
        # Validate the final effective section/material combination now.
        try:
            resolve_group_assignment(self.data, member["group"], mid)
        except Exception as exc:
            self.data["member_overrides"].pop(str(mid), None)
            self.messagebox.showerror("Invalid properties", str(exc)); return
        self.refresh_all()
        self.status.set(f"Individual override saved for member {mid}. Verify against engineering records.")

    def remove_member_override(self):
        from tkinter import simpledialog
        mid = simpledialog.askinteger("Remove member override", "Member ID", minvalue=1, parent=self.root)
        if mid is None: return
        if str(mid) not in self.data.get("member_overrides", {}):
            self.messagebox.showinfo("No override", f"Member {mid} has no individual override."); return
        self.data["member_overrides"].pop(str(mid), None)
        self.refresh_all()

    def reset_demo_defaults(self):
        if not self.messagebox.askyesno(
            "Reset to DEMO defaults",
            "This replaces the current materials, sections, group assignments, member overrides, supports, loads and combinations with synthetic tutorial defaults. These are NOT Howrah Bridge as-built values and are NOT for actual bridge assessment. Continue?"
        ):
            return
        self.data = apply_demo_defaults(self.model, self.data)
        self.result = None
        self.refresh_all()
        self.save()
        self.status.set("Synthetic DEMO defaults applied. Results are educational only, not an actual bridge assessment.")

    # ------------------------- supports -------------------------------
    def assign_support(self):
        sel=self.support_tree.selection()
        if not sel:self.messagebox.showinfo("Select support","Select a support location first.");return
        preset=self.support_preset.get()
        masks={"FIXED":"111111","PINNED":"111000","ROLLER_X":"011000","ROLLER_Y":"101000","ROLLER_Z":"110000","FREE":"000000"}
        self.data["support_restraints"][sel[0]]=[c=="1" for c in masks[preset]]
        self.refresh_all()

    def clear_support(self):
        sel=self.support_tree.selection()
        if sel:self.data["support_restraints"][sel[0]]=None;self.refresh_all()

    def custom_support(self):
        import tkinter as tk
        from tkinter import ttk
        sel=self.support_tree.selection()
        if not sel:self.messagebox.showinfo("Select support","Select a support location first.");return
        nid=sel[0]; old=self.data["support_restraints"].get(nid) or [False]*6
        win=tk.Toplevel(self.root);win.title(f"Custom restraints – node {nid}");win.transient(self.root);win.grab_set()
        vars=[]
        ttk.Label(win,text="1 = restrained, 0 = free. Confirm against bearing/support documentation.").pack(padx=10,pady=8)
        for name,val in zip(DOFS,old):
            v=tk.BooleanVar(value=val);vars.append(v);ttk.Checkbutton(win,text=name,variable=v).pack(anchor="w",padx=15)
        def save():
            self.data["support_restraints"][nid]=[v.get() for v in vars];win.destroy();self.refresh_all()
        ttk.Button(win,text="Save",command=save).pack(pady=8)

    def assign_support_springs(self):
        from tkinter import simpledialog
        sel = self.support_tree.selection()
        if not sel:
            self.messagebox.showinfo("Select support", "Select a support location first."); return
        nid = sel[0]
        current = self.data.setdefault("support_springs", {}).get(nid, {})
        updated = {}
        for dof in DOFS:
            unit = "N/m" if dof.startswith("U") else "N.m/rad"
            value = simpledialog.askfloat(
                "Support spring stiffness", f"Node {nid} – {dof} stiffness ({unit})",
                initialvalue=float(current.get(dof, 0.0)), minvalue=0.0, parent=self.root)
            if value is None: return
            if value > 0: updated[dof] = value
        if updated: self.data["support_springs"][nid] = updated
        else: self.data["support_springs"].pop(nid, None)
        self.refresh_all()
        self.status.set(f"Support spring values updated at node {nid}; verify their source and units.")

    # ----------------------------- loads ------------------------------
    def selected_case(self):
        sel=self.case_tree.selection()
        if not sel:return None
        cid=sel[0][2:]
        return next((c for c in self.data["load_cases"] if str(c["id"])==cid),None)

    def reset_demo_loads(self):
        if not self.messagebox.askyesno(
            "Load Rev. 5.2 demo preset",
            "Replace the current load cases and combinations with the legacy NSCP Vol II reference demo set? This removes user-created load cases/combinations but preserves materials, sections, member assignments, overrides and support restraints. SF is zero only in partial Group I/IB demos; Group VII remains disabled. Continue?"
        ):
            return
        cases, combinations, assumptions = _build_nscp_reference_demo_loads(self.model)
        self.data["load_cases"] = cases
        self.data["combinations"] = combinations
        self.data["load_assumptions"] = assumptions
        self.data["demo_loads_version"] = 2
        self.data["demo_loads_upgrade_available"] = False
        self.data["code_basis"] = (
            "Legacy reference demo: NSCP Volume II—Bridges, 2nd Ed. (1997), with AASHTO Standard Specifications for Highway Bridges, 16th Ed. (1996), "
            "as cited in published bridge general notes. Not verified as current/applicable to Howrah Bridge; not an actual bridge assessment."
        )
        self.result = None
        self.refresh_all()
        self.save()
        self.status.set("Rev. 5.2 demo load preset installed. Review each load/combination status and project assumptions.")

    def add_load_case(self):
        from tkinter import simpledialog
        name=simpledialog.askstring("New load case","Enter load case name (e.g. DEAD, LIVE, WIND)",parent=self.root)
        if not name:return
        cid=max([int(c["id"]) for c in self.data["load_cases"]] or [0])+1
        self.data["load_cases"].append({"id":cid,"name":name,"self_weight_factor":0.0,"nodal_loads":[],"uniform_member_loads":[],"point_member_loads":[],"category":"USER_DEFINED","status":"USER_DEFINED — verify load basis"})
        self.refresh_all();self.case_tree.selection_set(f"lc{cid}")

    def remove_load_case(self):
        lc=self.selected_case()
        if not lc:return
        cid=str(lc["id"])
        self.data["load_cases"]=[c for c in self.data["load_cases"] if str(c["id"])!=cid]
        for c in self.data["combinations"]:c["factors"].pop(cid,None)
        self.refresh_all()

    def _get_load_case(self):
        lc=self.selected_case()
        if lc is None:self.messagebox.showwarning("Select load case","Select or create a load case first.")
        return lc

    def add_nodal_load(self):
        from tkinter import simpledialog
        lc=self._get_load_case()
        if not lc:return
        nid=simpledialog.askinteger("Nodal load","Node ID",parent=self.root)
        if nid is None:return
        if nid not in self.model["nodes"]:self.messagebox.showerror("Invalid node","Node ID not found.");return
        keys=[("fx_N","FX (N)"),("fy_N","FY (N)"),("fz_N","FZ (N)"),("mx_Nm","MX (N.m)"),("my_Nm","MY (N.m)"),("mz_Nm","MZ (N.m)")]
        item={"node_id":nid}
        for k,label in keys:
            v=simpledialog.askfloat("Nodal load",label,initialvalue=0.0,parent=self.root)
            if v is None:return
            item[k]=v
        lc.setdefault("nodal_loads",[]).append(item);self.refresh_loads()

    def add_uniform_load(self):
        from tkinter import simpledialog
        lc=self._get_load_case()
        if not lc:return
        mid=simpledialog.askinteger("Uniform member load","Member ID",parent=self.root)
        if mid is None:return
        em=next((m for m in self.model["members"] if m["id"]==mid),None)
        if em is None:self.messagebox.showerror("Invalid member","Member ID not found.");return
        item={"member_id":mid,"system":"global"}
        for k,label in [("wx_N_m","WX global (N/m)"),("wy_N_m","WY global (N/m)"),("wz_N_m","WZ global (N/m)")]:
            v=simpledialog.askfloat("Uniform member load",label,initialvalue=0.0,parent=self.root)
            if v is None:return
            item[k]=v
        lc.setdefault("uniform_member_loads",[]).append(item);self.refresh_loads()

    def add_point_load(self):
        from tkinter import simpledialog
        lc=self._get_load_case()
        if not lc:return
        mid=simpledialog.askinteger("Member point load","Member ID",parent=self.root)
        if mid is None:return
        em=next((m for m in self.model["members"] if m["id"]==mid),None)
        if em is None:self.messagebox.showerror("Invalid member","Member ID not found.");return
        distance=simpledialog.askfloat("Member point load","Distance from member i-end (m)",initialvalue=em["length"]/2,minvalue=0,maxvalue=em["length"],parent=self.root)
        if distance is None:return
        item={"member_id":mid,"distance_m":distance,"system":"global"}
        for k,label in [("px_N","PX global (N)"),("py_N","PY global (N)"),("pz_N","PZ global (N)")]:
            v=simpledialog.askfloat("Member point load",label,initialvalue=0.0,parent=self.root)
            if v is None:return
            item[k]=v
        lc.setdefault("point_member_loads",[]).append(item);self.refresh_loads()

    def add_temperature_load(self):
        from tkinter import simpledialog
        lc = self._get_load_case()
        if not lc: return
        mid = simpledialog.askinteger("Member temperature load", "Member ID", minvalue=1, parent=self.root)
        if mid is None: return
        member = next((m for m in self.model["members"] if m["id"] == mid), None)
        if member is None:
            self.messagebox.showerror("Invalid member", "Member ID not found."); return
        try:
            props = resolve_group_assignment(self.data, member["group"], mid)
        except Exception as exc:
            self.messagebox.showerror("Temperature load unavailable", f"Assign a material and section to member {mid} first.\n\n{exc}")
            return
        alpha_default = float(self.data["materials"][props["material_id"]].get("alpha_per_C", 0.0))
        dt = simpledialog.askfloat("Member temperature load", "Uniform temperature change ΔT (°C)", initialvalue=15.0, parent=self.root)
        if dt is None: return
        alpha = simpledialog.askfloat("Member temperature load", "Thermal expansion coefficient alpha (1/°C)", initialvalue=alpha_default, minvalue=0.0, parent=self.root)
        if alpha is None: return
        lc.setdefault("temperature_member_loads", []).append({"member_id": mid, "deltaT_C": dt,
            "alpha_per_C": alpha, "status": "USER-DEFINED; verify project temperature basis"})
        self.refresh_loads()

    def remove_selected_load(self):
        lc=self._get_load_case()
        if not lc:return
        sel=self.load_tree.selection()
        if not sel:return
        kind,index=sel[0].split(":",1); index=int(index)
        key={"nodal":"nodal_loads","uniform":"uniform_member_loads","point":"point_member_loads",
             "temperature":"temperature_member_loads"}[kind]
        if 0<=index<len(lc.get(key,[])):
            lc[key].pop(index);self.refresh_load_details()

    def set_selfweight(self):
        from tkinter import simpledialog
        lc=self._get_load_case()
        if not lc:return
        v=simpledialog.askfloat("Self-weight","Self-weight factor (e.g. 1.0 for full member self-weight)",initialvalue=float(lc.get("self_weight_factor",0)),parent=self.root)
        if v is not None:lc["self_weight_factor"]=v;self.refresh_loads()

    def add_combination(self):
        from tkinter import simpledialog
        name=simpledialog.askstring("Combination","Combination name (only after verifying NSCP basis)",parent=self.root)
        if not name:return
        ids=[str(c["id"]) for c in self.data["load_cases"]]
        if not ids:self.messagebox.showwarning("No load cases","Create load cases first.");return
        factors_text=simpledialog.askstring("Factors","Enter comma-separated case_id:factor pairs, e.g. 1:1.2,2:1.6",parent=self.root)
        if not factors_text:return
        try:
            factors={}
            for part in factors_text.split(","):
                k,v=part.strip().split(":");k=str(int(k));factor=float(v)
                if k not in ids:raise ValueError(f"Load case ID {k} does not exist.")
                if not math.isfinite(factor):raise ValueError("Factor must be finite.")
                factors[k]=factor
            if not factors:raise ValueError("No factors entered.")
        except Exception as exc:self.messagebox.showerror("Invalid factors",str(exc));return
        cid=max([int(c["id"]) for c in self.data["combinations"]] or [0])+1
        self.data["combinations"].append({"id":cid,"name":name,"factors":factors,"basis":"USER_DEFINED — code verification required"})
        self.refresh_all()

    def remove_combination(self):
        sel=self.combo_tree.selection()
        if not sel:return
        cid=sel[0][4:]
        self.data["combinations"]=[c for c in self.data["combinations"] if str(c["id"])!=cid]
        self.refresh_all()

    # -------------------------- analysis ------------------------------
    def show_deformed_shape(self):
        if self.result is None:
            self.messagebox.showinfo("No results","Run a static analysis first.");return
        self.show_deformed.set(True);self.nb.select(self.tab_model);self.draw_model()

    def show_original_shape(self):
        self.show_deformed.set(False);self.nb.select(self.tab_model);self.draw_model()

    def run_analysis(self):
        choice=self.analysis_var.get()
        if not self.messagebox.askyesno("Conceptual model warning",
            "The imported geometry is conceptual, and any user-entered properties/restraints/loads may be provisional. Results are not an assessment of the actual Howrah Bridge and must not be used for real-bridge safety or capacity decisions. Continue with this research model?"):
            return
        try:
            if choice.startswith("CASE "):
                sid=int(choice.split(":",1)[0].split()[1]); item=next(c for c in self.data["load_cases"] if int(c["id"])==sid); item={**item,"kind":"case"}
            elif choice.startswith("COMB "):
                sid=int(choice.split(":",1)[0].split()[1]); item=next(c for c in self.data["combinations"] if int(c["id"])==sid); item={**item,"kind":"combination"}
            else:raise ValueError("Create or select a load case or combination.")
            self.result=analyze(self.model,self.data,item)
            enrich_analysis_result_for_reporting(self.result,self.model,self.data)
            report=build_static_analysis_report(self.result)
            self.result_text.delete("1.0","end")
            self.result_text.insert("1.0",report)
            self.show_deformed.set(True);self.draw_model()
            self.status.set("Analysis completed. Review model provenance and input assumptions; not an actual-bridge assessment.")
        except Exception as exc:
            self.messagebox.showerror("Analysis blocked/failed",str(exc));self.status.set("Analysis unavailable; correct the inputs or review model stability.")

    def run_modal_analysis(self):
        from tkinter import simpledialog
        n_modes = simpledialog.askinteger("Modal analysis", "Number of modes to calculate",
                                          initialvalue=5, minvalue=1, maxvalue=30, parent=self.root)
        if n_modes is None: return
        if not self.messagebox.askyesno(
            "Modal analysis warning",
            "This is a linear undamped eigenvalue calculation using the current geometry and assigned mass/stiffness inputs. It is not a seismic response-spectrum assessment or an actual-bridge evaluation. Continue?"
        ):
            return
        try:
            self.status.set("Calculating natural frequencies...")
            self.root.update_idletasks()
            result = modal_analysis(self.model, self.data, n_modes=n_modes)
            lines = ["HOWRAH BRIDGE — TRUSS BRIDGE MODAL ANALYSIS", "="*82,
                     "Linear undamped eigenvalue analysis; default inputs may be hypothetical.",
                     f"Nodes: {len(self.model['nodes'])} | Members: {len(self.model['members'])}",
                     f"Modes returned: {len(result['frequencies_hz'])}", "",
                     f"{'Mode':>6} {'Frequency (Hz)':>20} {'Period (s)':>18}", "-"*48]
            for i, (freq, period) in enumerate(zip(result["frequencies_hz"], result["periods_s"]), 1):
                lines.append(f"{i:>6d} {freq:>20.6f} {period:>18.6f}")
            lines += ["", "Frequencies depend on assumed geometry, member properties, mass and support conditions.",
                      "Do not use these values for actual bridge seismic design or assessment without verified inputs and independent validation."]
            self.result_text.delete("1.0", "end")
            self.result_text.insert("1.0", "\n".join(lines))
            self.status.set("Modal analysis completed. Review the input assumptions and limitations.")
        except Exception as exc:
            self.messagebox.showerror("Modal analysis failed", str(exc))
            self.status.set("Modal analysis did not complete; review model stability, mass and restraints.")

    def export_results(self):
        from tkinter import filedialog
        if self.result is None:self.messagebox.showwarning("No results","Run an analysis first.");return
        path=filedialog.asksaveasfilename(defaultextension=".xlsx",filetypes=[("Excel workbook","*.xlsx")],initialfile="Howrah_Rev5_Analysis.xlsx")
        if not path:return
        try:export_results_xlsx(self.result,Path(path));self.status.set(f"Results exported: {path}")
        except Exception as exc:self.messagebox.showerror("Export failed",str(exc))

    def export_csv(self):
        from tkinter import filedialog
        if self.result is None:
            self.messagebox.showwarning("No results", "Run a static analysis first.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".zip",
            filetypes=[("CSV bundle (ZIP)", "*.zip")],
            initialfile="SANDAGON_Howrah_Results_CSV.zip")
        if not path:
            return
        try:
            export_results_csv_bundle(self.result, Path(path))
            self.status.set(f"CSV results bundle exported: {path}")
        except Exception as exc:
            self.messagebox.showerror("CSV export failed", str(exc))

    def export_report_pdf(self):
        from tkinter import filedialog
        if self.result is None:
            self.messagebox.showwarning("No results", "Run a static analysis first.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".pdf",
            filetypes=[("Calculation report PDF", "*.pdf")],
            initialfile="SANDAGON_Howrah_Analysis_Report.pdf")
        if not path:
            return
        try:
            export_report_pdf(self.result, Path(path))
            self.status.set(f"Calculation PDF exported: {path}")
        except Exception as exc:
            self.messagebox.showerror("PDF export failed", str(exc))

    def export_report(self):
        from tkinter import filedialog
        if self.result is None:
            self.messagebox.showwarning("No results","Run a static analysis first.")
            return
        path=filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text report","*.txt")],
            initialfile="SANDAGON_Howrah_Analysis_Report.txt")
        if not path:
            return
        try:
            export_report_txt(self.result,Path(path))
            self.status.set(f"Detailed analysis report exported: {path}")
        except Exception as exc:
            self.messagebox.showerror("Report export failed",str(exc))

    def export_structural_drawings(self):
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(
            defaultextension=".pdf",
            filetypes=[("A1 structural drawing set (PDF)", "*.pdf")],
            initialfile="SANDAGON_Howrah_Structural_Drawing_Set.pdf")
        if not path:
            return
        try:
            export_structural_drawing_set(self.model, self.data, Path(path), self.result)
            self.status.set(f"Structural drawing set exported: {path}")
            self.messagebox.showinfo("Drawing export complete",
                                     "The three-sheet A1 landscape vector PDF was created successfully.")
        except Exception as exc:
            self.messagebox.showerror("Drawing export failed", str(exc))

    def export_a1_poster(self):
        from tkinter import filedialog
        if self.result is None:
            self.messagebox.showwarning("No current analysis",
                                        "Run a linear static analysis after the latest model/load changes before creating the poster.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".pdf",
            filetypes=[("A1 poster PDF", "*.pdf")],
            initialfile="SANDAGON_Howrah_A1_Landscape_Poster.pdf")
        if not path:
            return
        pdf_path = Path(path)
        png_path = pdf_path.with_suffix(".png")
        try:
            export_a1_landscape_poster(self.model, self.data, self.result,
                                       pdf_path, png_path, dpi=300)
            self.status.set(f"A1 poster exported: {pdf_path} and {png_path}")
            self.messagebox.showinfo("Poster export complete",
                                     f"Created the A1 landscape PDF and 300 dpi PNG:\n{pdf_path}\n{png_path}")
        except Exception as exc:
            self.messagebox.showerror("Poster export failed", str(exc))

    def save(self):
        try:save_assignments(self.data,self.assignment_path);self.status.set(f"Saved project assignments: {self.assignment_path}")
        except Exception as exc:self.messagebox.showerror("Save failed",str(exc))

    def open_model_folder(self):
        import subprocess, os
        try:
            if sys.platform.startswith("win"):os.startfile(self.model["data_dir"])
            elif sys.platform=="darwin":subprocess.Popen(["open",str(self.model["data_dir"])])
            else:subprocess.Popen(["xdg-open",str(self.model["data_dir"])])
        except Exception as exc:self.messagebox.showerror("Open folder",str(exc))

    def run(self):self.root.mainloop()


def main(argv=None):
    parser=argparse.ArgumentParser(description=APP_TITLE)
    parser.add_argument("--validate-model",action="store_true",help="Validate imported CSV geometry and print audit JSON")
    parser.add_argument("--self-test",action="store_true",help="Run small analytical cantilever test")
    parser.add_argument("--benchmarks", action="store_true", help="Run independent Week 2 numerical validation benchmarks")
    parser.add_argument("--benchmark-output", default=None, help="Directory for generated benchmark CSV/TXT/JSON reports")
    parser.add_argument("--loading-tests", action="store_true", help="Run Week 3 independent loading and regression checks")
    parser.add_argument("--output-dir", default=None, help="Output directory for Week 3 validation files")
    parser.add_argument("--load-audit",action="store_true",help="Print generated demo load cases and NSCP reference combination factors")
    parser.add_argument("--demo-check",action="store_true",help="Run all enabled demonstration load cases/combinations and equilibrium checks")
    parser.add_argument("--data-dir",default=None,help="Optional folder containing nodes.csv, members.csv, supports.csv. If omitted, the program searches the script folder, current folder, and nearby extracted package folders.")
    parser.add_argument("--assignments",default=None,help="Assignments JSON path")
    parser.add_argument("--blank-project", action="store_true",
                        help="Do not auto-populate the hypothetical demonstration defaults on a pristine assignment file.")
    args=parser.parse_args(argv)
    if args.self_test:self_test();return 0
    if args.loading_tests:
        import loading_validation
        return loading_validation.run_suite(Path(args.output_dir or ROOT / "week3_validation"), source_path=Path(__file__))
    if args.benchmarks:
        import benchmark_validation
        out = Path(args.benchmark_output) if args.benchmark_output else ROOT / "week2_validation_reports"
        return benchmark_validation.run(sys.modules[__name__], out)
    data_dir=discover_model_data_dir(args.data_dir)
    print(f"Using Howrah Bridge model data: {data_dir}")
    model=load_model(data_dir)
    assignment_path=Path(args.assignments).expanduser().resolve() if args.assignments else data_dir/"rev5_assignments.json"
    data=load_assignments(model,assignment_path)
    if upgrade_legacy_demo_loads(model, data):
        save_assignments(data, assignment_path)
        print("Upgraded untouched Rev 5.1 demo load cases to Rev 5.2 legacy NSCP bridge-reference examples; user material/section/support assignments were preserved.")
    if is_pristine_assignment(data) and not args.blank_project:
        data = apply_demo_defaults(model, data)
        save_assignments(data, assignment_path)
        print("Applied hypothetical DEMO defaults. Traffic loads/factors use legacy NSCP Vol II 1997 reference examples; not Howrah Bridge as-built data or a compliance determination.")
    if args.load_audit:
        print(json.dumps({"load_cases": data.get("load_cases", []), "combinations": data.get("combinations", []),
                          "load_assumptions": data.get("load_assumptions", {}), "code_basis": data.get("code_basis")}, indent=2))
        return 0
    if args.demo_check:
        print(json.dumps(run_demo_load_checks(model, data), indent=2))
        return 0
    if args.validate_model:
        print(json.dumps({"geometry":validate_geometry(model),"assignments":assignment_audit(model,data),
            "metadata_classification":model["metadata"].get("classification","NOT DECLARED"),
            "dxf_audit":audit_dxf_layers(data_dir/"model_3d.dxf"),
            "code_basis":data.get("code_basis")},indent=2));return 0
    app=HowrahGUI(model,data,assignment_path);app.run();return 0

if __name__ == "__main__":
    raise SystemExit(main())
