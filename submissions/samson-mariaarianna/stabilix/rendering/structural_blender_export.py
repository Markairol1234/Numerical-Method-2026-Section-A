"""Export the analytical bridge and verified static results for Blender."""
from collections import defaultdict
from dataclasses import asdict
from datetime import datetime, timezone
from functools import lru_cache
import json
from pathlib import Path

import numpy as np

from core.dashboard_load_analysis import member_force_profile
from core.materials_sections_lib import load_materials
from rendering.bridge_connection_geometry import bearing_kind, bearing_mesh
from rendering.result_palette import PALETTE
from rendering.solid_bridge_geometry import (catalog, generate_steel_member, section_rectangles,
                                             solver_axes)


material_library = lru_cache(maxsize=1)(load_materials)


def mesh_data(vertices, faces):
    return {"vertices": np.asarray(vertices).tolist(), "faces": np.asarray(faces).tolist()}


def section_data(section):
    parts, note = section_rectangles(section)
    row = catalog().get(section.name.upper().replace(" ", ""), {})
    detailed = bool(parts) and note.startswith("AISC")
    dimensions = {name: row[key] * .0254 for key, name in (
        ("d", "depth"), ("bf", "flange_width"), ("tf", "flange_thickness"),
        ("tw", "web_thickness"), ("B", "width"), ("Ht", "height"),
        ("tdes", "design_wall"), ("t", "nominal_wall"), ("OD", "outside_diameter"),
        ("ID", "inside_diameter"), ("b", "leg_width"))
        if isinstance(row.get(key), (int, float)) and row[key] > 0}
    if detailed and len(parts[0]) == 2:
        dimensions.update(inside_diameter=2*parts[0][1], design_wall=parts[0][0]-parts[0][1])
    return {**asdict(section), "type": row.get("Type"), "source": note,
            "dimensions_m": dimensions, "profile_parts_m": parts if detailed else [],
            "profile_mesh": mesh_data(*generate_steel_member((0.,0.,0.), (1.,0.,0.), parts))
            if detailed else None}


def result_data(selection, run, record):
    if not record:
        return None
    result, snapshot, _ = record
    displacements = {}
    reactions = {}
    for nid, i in result.index.items():
        dofs = slice(6*i, 6*i+6)
        displacements[str(nid)] = result.U[dofs].tolist()
        if np.any(result.fixed[dofs]):
            reactions[str(nid)] = np.where(result.fixed[dofs], result.reactions[dofs], 0).tolist()
    profiles = {}
    for member in result.members:
        mid = member["id"]
        if mid in result.end_forces:
            profiles[str(mid)] = [
                {"stations_m": x.tolist(), "actions_si": y.tolist()}
                for x, y in member_force_profile(snapshot, result, mid, member=member,
                                                  subdivisions=12, include_zeros=True)]
    return {"selection": selection, "run_id": run.id, "displacements": displacements,
            "reactions": reactions, "member_profiles": profiles}


def export_structural_model(path, model, *, surfaces=None, rails=None, selection=None,
                            run=None, record=None):
    """Write an SI snapshot. Optional results must come from current_record()."""
    project = model.project_metadata
    payload = {
        "schema": "bridge-structural-blender/1",
        "project": {"id": str(project.get("id") or project.get("project_id") or "sydney-harbour-bridge"),
                    "name": project.get("name") or project.get("project_name") or "Sydney Harbour Bridge Solver",
                    "revision": model.revision, "exported_utc": datetime.now(timezone.utc).isoformat()},
        "units": {"length": "m", "force": "N", "moment": "N m", "rotation": "rad",
                  "modulus": "Pa", "density": "kg/m3"},
        "axes": "right-handed global XYZ, Z up",
        "nodes": {}, "members": {}, "materials": {}, "sections": {}, "supports": {},
        "architecture": {}, "palette": dict(PALETTE),
    }
    connected = defaultdict(list)
    for mid, member in model.members.items():
        try:
            start, end = (model.nodes[nid].coords() for nid in (member.node_i, member.node_j))
        except KeyError as error:
            raise ValueError(f"Member {mid} references missing node {error.args[0]}.") from error
        if start == end:
            raise ValueError(f"Member {mid} has zero length.")
        length, axes = solver_axes()(start, end, member.beta)
        payload["members"][str(mid)] = {**asdict(member), "length_m": length,
            "local_axes": axes.tolist(), "effective_releases_i": member.effective_releases("i"),
            "effective_releases_j": member.effective_releases("j")}
        for end_name, nid in (("i", member.node_i), ("j", member.node_j)):
            connected[nid].append({"member_id": mid, "end": end_name, "behavior": member.behavior,
                                   "releases": member.effective_releases(end_name)})
    for nid, node in model.nodes.items():
        payload["nodes"][str(nid)] = {"xyz": node.coords(), "ends": connected[nid],
                                      "support": nid in model.supports}
    library = material_library()
    finishes = project.get("material_finishes", {})
    for name, material in model.materials.items():
        raw = library.get(name)
        payload["materials"][name] = {**asdict(material), "category": raw.category if raw else None,
            "poisson_ratio_catalog": raw.Nu if raw else None,
            "poisson_ratio_from_model_E_G": material.E/(2*material.G)-1 if material.G else None,
            "yield_strength_catalog_pa": raw.yield_strength if raw else None,
            "ultimate_strength_catalog_pa": raw.ultimate_strength if raw and raw.ultimate_strength_recorded else None,
            "finish": finishes.get(name) if isinstance(finishes, dict) else None}
    payload["sections"] = {name: section_data(section) for name, section in model.sections.items()}
    for nid, flags in model.supports.items():
        if nid not in model.nodes:
            raise ValueError(f"Support {nid} references a missing node.")
        if len(flags) != 6 or any(flag not in (0, 1) for flag in flags) or not any(flags):
            raise ValueError(f"Support {nid} has invalid restraint flags.")
        vertices, faces, _ = bearing_mesh(model, [nid])
        payload["supports"][str(nid)] = {"restraints": flags, "orientation": "global XYZ",
            "type": "Fixed" if all(flags) else bearing_kind(flags),
            "symbol": mesh_data(vertices - model.nodes[nid].coords(), faces)}
    for name, data in (surfaces or {}).items():
        if data is not None and len(data[1]):
            payload["architecture"][name] = mesh_data(*data[:2])
    for name, segments in (rails or {}).items():
        if len(segments):
            payload["architecture"][name] = {"segments": np.asarray(segments).tolist()}
    project_data = model.to_dict()
    payload["load_definitions"] = {key: project_data[key] for key in
                                   ("dashboard_loads", "nodal_loads", "uniform_loads", "point_loads")}
    payload["load_definitions"]["solver_cases"] = {key: case.to_dict() for key, case in model.load_cases.items()}
    payload["results"] = result_data(selection, run, record)
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                          encoding="utf-8")
    return payload
