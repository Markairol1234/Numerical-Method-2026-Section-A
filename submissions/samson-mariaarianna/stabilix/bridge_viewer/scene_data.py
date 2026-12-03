"""Non-visual scene preparation for the geometry viewer.

Takes a GeometryModel from bridge_importer (which does all reading and
validation) and builds what is drawn:
  * node positions, unchanged from the importer (source coordinates, m);
  * line segments for members whose endpoints exist and whose length is
    above the importer's zero-length tolerance (the importer computes
    length_m only for members with valid endpoints and no self-loop);
  * support LOCATIONS only (restraints stay TBD);
  * status panel text.

Visual-only context lines are never part of GeometryModel.members, so they
cannot appear here.  No loads, displacements, forces or results exist here.
Colours and camera values are display-only and do not change the geometry.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

from bridge_importer import GEOMETRY_STATUS, GeometryModel
from bridge_importer.importer import ZERO_LENGTH_TOL_M

STATUS_BANNER = "GEOMETRY ONLY — NOT ANALYSIS READY"

# Display-only colours (RGBA 0-1), assigned to groups in sorted order.
PALETTE = [
    (0.12, 0.47, 0.71, 1), (1.00, 0.50, 0.05, 1), (0.17, 0.63, 0.17, 1),
    (0.84, 0.15, 0.16, 1), (0.58, 0.40, 0.74, 1), (0.55, 0.34, 0.29, 1),
    (0.89, 0.47, 0.76, 1), (0.50, 0.50, 0.50, 1), (0.74, 0.74, 0.13, 1),
    (0.09, 0.75, 0.81, 1), (0.10, 0.10, 0.10, 1), (0.40, 0.60, 0.20, 1),
]


@dataclass
class SceneData:
    model_name: str
    status: str
    node_ids: List[int]
    positions: np.ndarray                 # (n, 3) float64, unchanged source coords
    member_ids: List[int]                 # drawn members, source IDs
    member_nodes: List[Tuple[int, int]]   # (start_node, end_node), source IDs
    member_groups: List[str]
    segments: np.ndarray                  # (2m, 3) endpoints, pairs in member order
    excluded_member_ids: List[int]
    support_node_ids: List[int]
    support_positions: np.ndarray         # (s, 3)
    group_colors: Dict[str, Tuple[float, float, float, float]]
    bounds_min: np.ndarray
    bounds_max: np.ndarray
    conventions: Dict[str, str]
    import_error_count: int
    status_lines: List[str] = field(default_factory=list)

    @property
    def center(self) -> np.ndarray:
        return (self.bounds_min + self.bounds_max) / 2.0

    @property
    def extent(self) -> float:
        """Largest bounding-box side (m); used only to place the camera."""
        return float(np.max(self.bounds_max - self.bounds_min))

    def segment_colors(self) -> np.ndarray:
        cols = [self.group_colors[g] for g in self.member_groups for _ in (0, 1)]
        return np.array(cols, dtype=float).reshape(-1, 4)


def build_scene_data(model: GeometryModel) -> SceneData:
    node_ids = sorted(model.nodes)
    positions = np.array([[model.nodes[n].x, model.nodes[n].y, model.nodes[n].z]
                          for n in node_ids], dtype=float).reshape(-1, 3)

    member_ids, member_nodes, member_groups, seg, excluded = [], [], [], [], []
    for mid in sorted(model.members):
        m = model.members[mid]
        if m.length_m is None or m.length_m <= ZERO_LENGTH_TOL_M:
            excluded.append(mid)
            continue
        a, b = model.nodes[m.start_node], model.nodes[m.end_node]
        member_ids.append(mid)
        member_nodes.append((m.start_node, m.end_node))
        member_groups.append(m.group or "UNGROUPED")
        seg.append([a.x, a.y, a.z])
        seg.append([b.x, b.y, b.z])
    segments = np.array(seg, dtype=float).reshape(-1, 3)

    groups = sorted(set(member_groups))
    group_colors = {g: PALETTE[i % len(PALETTE)] for i, g in enumerate(groups)}

    sup_ids = [s.node_id for s in model.support_locations if s.node_id in model.nodes]
    sup_pos = np.array([[model.nodes[n].x, model.nodes[n].y, model.nodes[n].z]
                        for n in sup_ids], dtype=float).reshape(-1, 3)

    if len(positions):
        bmin, bmax = positions.min(axis=0), positions.max(axis=0)
    else:
        bmin = bmax = np.zeros(3)

    name = (model.metadata or {}).get("name") or "Unnamed model"
    errors = len(model.errors)
    sd = SceneData(
        model_name=name, status=model.status, node_ids=node_ids,
        positions=positions, member_ids=member_ids, member_nodes=member_nodes,
        member_groups=member_groups, segments=segments,
        excluded_member_ids=excluded, support_node_ids=sup_ids,
        support_positions=sup_pos, group_colors=group_colors,
        bounds_min=bmin, bounds_max=bmax, conventions=dict(model.conventions),
        import_error_count=errors)
    sd.status_lines = status_lines(sd, len(model.members))
    return sd


def status_lines(sd: SceneData, total_members: int) -> List[str]:
    lines = [
        STATUS_BANNER,
        f"Status code: {sd.status}",
        f"Nodes: {len(sd.node_ids)}",
        f"Members shown: {len(sd.member_ids)} of {total_members}",
        f"Support locations: {len(sd.support_node_ids)} (restraints TBD)",
        "Sections / materials / loads: not assigned",
    ]
    if sd.excluded_member_ids:
        lines.append(f"Members not drawn (invalid geometry): {len(sd.excluded_member_ids)}")
    if sd.import_error_count:
        lines.append(f"IMPORT CHECKS FAILED: {sd.import_error_count} error(s)")
    unit = sd.conventions.get("length_unit", "UNKNOWN")
    vert = sd.conventions.get("vertical_axis", "UNKNOWN")
    lines.append(f"Units: {unit} | vertical axis: {vert} (source convention)")
    return lines


def default_camera(sd: SceneData) -> dict:
    """Display-only camera settings (VisPy TurntableCamera). They do not
    alter coordinates; 'up' follows the source vertical axis."""
    # Source convention for this model family is Z vertical (recorded by the
    # importer as an inference).  If it were unknown, +z is still used, and
    # up_basis says so; the viewer never rotates or rescales coordinates.
    vertical = sd.conventions.get("vertical_axis")
    up_basis = ("source vertical axis Z" if vertical == "Z"
                else f"vertical axis {vertical!r}: +z used as display default only")
    return {
        "up": "+z",
        "up_basis": up_basis,
        "center": tuple(float(v) for v in sd.center),
        # VisPy derives the eye distance from scale_factor and fov.
        "scale_factor": 1.15 * max(sd.extent, 1.0),
        "fov": 35.0,
        "azimuth": -60.0,
        "elevation": 22.0,
    }


def axis_triad(sd: SceneData) -> Tuple[np.ndarray, float]:
    """Display-only axis triad at the source origin, length 10 % of extent."""
    length = 0.10 * max(sd.extent, 1.0)
    o = np.zeros(3)
    pts = np.array([o, [length, 0, 0], o, [0, length, 0], o, [0, 0, length]], dtype=float)
    return pts, length
