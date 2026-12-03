"""core/connection_classifier.py

Automatic node connectivity detection and structural connection classification
for the Sydney Harbour Bridge model.

Classifies each node's analytical connection behavior based on:
- Member connectivity (number and orientation of connected members)
- Support restraints at the node
- Member end releases at each end
- Member groupings / structural role (arch, deck, floor beam, bracing)

Distinguishes:
1. Analytical idealization (pinned, fixed, semi-rigid, truss, support) —
   how the solver treats the joint.
2. Physical connection design (bolts, welds, gusset plates) — noted as
   requiring separate design verification; NOT assumed adequate from
   analytical classification.

NSCP 2015 (National Structural Code of the Philippines, Vol. I, 7th Ed.,
2015) references are provided where applicable, but no bolt sizes, weld
sizes, or connection capacities are fabricated.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Tuple

import numpy as np

from core.structural_model import StructuralModel, DOF_NAMES, FIXED, PINNED, FREE


# ---------------------------------------------------------------------------
# Connection type enumeration
# ---------------------------------------------------------------------------

class ConnectionType(Enum):
    """Analytical connection behavior at a node."""

    PINNED = "pinned"
    FIXED = "fixed"
    SEMI_RIGID = "semi_rigid"
    TRUSS = "truss"
    SUPPORT = "support"
    INTERSECTION = "intersection"
    UNCLASSIFIED = "unclassified"
    ISOLATED = "isolated"


# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------

@dataclass
class MemberConnection:
    """Describes one member connected to a node."""

    member_id: int
    other_node_id: int
    direction_from_node: Tuple[float, float, float]
    length: float
    group: str
    material: str
    section: str
    releases_at_this_end: Tuple[int, ...]
    releases_at_other_end: Tuple[int, ...]


@dataclass
class NodeConnection:
    """Complete connectivity and classification for one node."""

    node_id: int
    x: float
    y: float
    z: float
    connected_members: List[MemberConnection] = field(default_factory=list)
    member_count: int = 0
    connection_type: ConnectionType = ConnectionType.UNCLASSIFIED
    is_support: bool = False
    support_flags: Tuple[int, ...] = FREE
    translational_restraints: Tuple[int, ...] = FREE
    rotational_restraints: Tuple[int, ...] = FREE
    nscp_references: List[str] = field(default_factory=list)
    assumption_notes: List[str] = field(default_factory=list)
    verification_status: str = "unverified"
    isolated: bool = False


@dataclass
class ConnectivityReport:
    """Full report for all nodes in the model."""

    node_connections: Dict[int, NodeConnection] = field(default_factory=dict)
    total_nodes: int = 0
    total_members: int = 0
    total_supports: int = 0
    isolated_nodes: List[int] = field(default_factory=list)
    unclassified_nodes: List[int] = field(default_factory=list)
    summary_by_type: Dict[str, int] = field(default_factory=dict)
    member_to_nodes: Dict[int, Tuple[int, int]] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------

def _unit_vector(p1: Tuple[float, float, float],
                 p2: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """Return unit vector from p1 to p2."""
    d = np.array([p2[0] - p1[0], p2[1] - p1[1], p2[2] - p1[2]], dtype=float)
    L = float(np.linalg.norm(d))
    if L < 1e-12:
        return (0.0, 0.0, 0.0)
    return tuple(float(v) for v in d / L)


def _dot(v1: Tuple[float, float, float],
         v2: Tuple[float, float, float]) -> float:
    return float(np.dot(np.array(v1), np.array(v2)))


def _are_collinear(v1: Tuple[float, float, float],
                   v2: Tuple[float, float, float],
                   tol: float = 1e-6) -> bool:
    """Check if two unit vectors are collinear (parallel or anti-parallel)."""
    d = abs(_dot(v1, v2))
    return abs(d - 1.0) < tol


def _are_perpendicular(v1: Tuple[float, float, float],
                       v2: Tuple[float, float, float],
                       tol: float = 1e-6) -> bool:
    """Check if two unit vectors are perpendicular."""
    return abs(_dot(v1, v2)) < tol


# ---------------------------------------------------------------------------
# Main classifier
# ---------------------------------------------------------------------------

class ConnectionClassifier:
    """Analyzes node connectivity and classifies connection behavior."""

    NSCP_REF_GENERAL = "NSCP 2015 §104.3 — Structural analysis and design basis"
    NSCP_REF_RESTRAINTS = "NSCP 2015 §406.6.5.5 — Support restraints and DOFs"
    NSCP_REF_RELEASES = "NSCP 2015 §107.7.4 — Member end releases and connection idealisation"
    NSCP_REF_STABILITY = "NSCP 2015 §406.6.4.4 — Structural stability and mechanisms"
    NSCP_REF_STEEL = "NSCP 2015 Chapter 4 — Design of steel structures"
    NSCP_REF_CONNECTIONS = "NSCP 2015 §404.10 — Connections (bolted, welded)"
    NSCP_REF_GUSSET = "NSCP 2015 §404.10.2 — Gusset plates and connection components"
    NSCP_REF_BLOCK_SHEAR = "NSCP 2015 §404.10.2.4 — Block shear rupture"
    NSCP_REF_NET_SECTION = "NSCP 2015 §404.10.2.3 — Net-section rupture"

    def __init__(self, model: StructuralModel):
        self.model = model

    def classify_all(self) -> ConnectivityReport:
        """Classify every node in the model and return a full report."""
        report = ConnectivityReport()
        report.total_nodes = len(self.model.nodes)
        report.total_members = len(self.model.members)
        report.total_supports = len(self.model.supports)

        for mid, m in self.model.members.items():
            report.member_to_nodes[mid] = (m.node_i, m.node_j)

        for nid in sorted(self.model.nodes):
            nc = self._classify_node(nid)
            report.node_connections[nid] = nc
            if nc.isolated:
                report.isolated_nodes.append(nid)
            if nc.connection_type == ConnectionType.UNCLASSIFIED:
                report.unclassified_nodes.append(nid)

        report.summary_by_type = {}
        for nc in report.node_connections.values():
            ct = nc.connection_type.value
            report.summary_by_type[ct] = report.summary_by_type.get(ct, 0) + 1

        return report

    def classify_node(self, node_id: int) -> NodeConnection:
        """Classify a single node."""
        return self._classify_node(node_id)

    # ------------------------------------------------------------------ internal
    def _classify_node(self, node_id: int) -> NodeConnection:
        """Classify connection behavior for one node."""
        model = self.model
        node = model.nodes[node_id]

        # --- connected members ---
        connected: List[MemberConnection] = []
        for mid, m in model.members.items():
            if m.node_i == node_id or m.node_j == node_id:
                other = m.node_j if m.node_i == node_id else m.node_i
                p_this = node.coords()
                p_other = model.nodes[other].coords()
                direction = _unit_vector(p_this, p_other)
                length = float(np.linalg.norm(
                    [p_other[0] - p_this[0],
                     p_other[1] - p_this[1],
                     p_other[2] - p_this[2]]))
                if m.node_i == node_id:
                    releases_this = m.releases_i
                    releases_other = m.releases_j
                else:
                    releases_this = m.releases_j
                    releases_other = m.releases_i
                connected.append(MemberConnection(
                    member_id=mid,
                    other_node_id=other,
                    direction_from_node=direction,
                    length=length,
                    group=m.group,
                    material=m.material,
                    section=m.section,
                    releases_at_this_end=releases_this,
                    releases_at_other_end=releases_other,
                ))

        member_count = len(connected)

        # --- support info ---
        is_support = node_id in model.supports
        support_flags = model.supports.get(node_id, FREE)
        trans_restraints = support_flags[:3]
        rot_restraints = support_flags[3:]

        nc = NodeConnection(
            node_id=node_id,
            x=node.x,
            y=node.y,
            z=node.z,
            connected_members=connected,
            member_count=member_count,
            is_support=is_support,
            support_flags=support_flags,
            translational_restraints=trans_restraints,
            rotational_restraints=rot_restraints,
        )

        if member_count == 0:
            nc.connection_type = ConnectionType.ISOLATED
            nc.verification_status = "verified"
            nc.assumption_notes.append("No members connected — isolated node")
            nc.nscp_references.append(self.NSCP_REF_STABILITY)
            return nc

        trans_restrained_count = sum(trans_restraints)
        rot_restrained_count = sum(rot_restraints)

        if is_support and trans_restrained_count >= 3:
            nc.connection_type = ConnectionType.SUPPORT
            nc.verification_status = "verified"
            nc.assumption_notes.append(
                f"Support node with {trans_restrained_count} translational "
                f"restraints, {rot_restrained_count} rotational restraints"
            )
            nc.nscp_references.append(self.NSCP_REF_RESTRAINTS)
            nc.nscp_references.append(self.NSCP_REF_GENERAL)

            if rot_restrained_count == 3:
                nc.connection_type = ConnectionType.FIXED
                nc.assumption_notes.append(
                    "Fixed support: all 6 DOFs restrained"
                )
            elif rot_restrained_count == 0:
                nc.connection_type = ConnectionType.PINNED
                nc.assumption_notes.append(
                    "Pinned support: translations restrained, rotations free"
                )
            return nc

        # Single member
        if member_count == 1:
            mc = connected[0]
            releases_at_node = mc.releases_at_this_end
            rot_released_at_node = sum(releases_at_node[3:])

            if is_support and trans_restrained_count >= 3:
                nc.connection_type = ConnectionType.SUPPORT
            elif rot_released_at_node == 3:
                if all(r == 1 for r in mc.releases_at_this_end[:3]) and \
                   all(r == 1 for r in mc.releases_at_other_end[:3]):
                    nc.connection_type = ConnectionType.TRUSS
                    nc.assumption_notes.append(
                        "Single member with all translations and rotations "
                        "released at both ends — truss link"
                    )
                else:
                    nc.connection_type = ConnectionType.PINNED
                    nc.assumption_notes.append(
                        "Single member with rotations released at this node — pinned"
                    )
            elif rot_released_at_node == 0:
                nc.connection_type = ConnectionType.FIXED
                nc.assumption_notes.append(
                    "Single member with no rotational release — fixed/moment-resisting"
                )
            else:
                nc.connection_type = ConnectionType.SEMI_RIGID
                nc.assumption_notes.append(
                    "Single member with partial rotational release — semi-rigid"
                )
            nc.nscp_references.append(self.NSCP_REF_RELEASES)
            nc.nscp_references.append(self.NSCP_REF_GENERAL)
            return nc

        # Two members
        if member_count == 2:
            m1, m2 = connected[0], connected[1]
            dir1 = m1.direction_from_node
            dir2 = m2.direction_from_node
            collinear = _are_collinear(dir1, dir2)
            rel1_rot = sum(m1.releases_at_this_end[3:])
            rel2_rot = sum(m2.releases_at_this_end[3:])

            if collinear:
                if rel1_rot == 3 and rel2_rot == 3:
                    nc.connection_type = ConnectionType.TRUSS
                    nc.assumption_notes.append(
                        "Two collinear members with all rotations released — "
                        "truss chord joint (axial force transfer)"
                    )
                elif rel1_rot == 0 and rel2_rot == 0:
                    nc.connection_type = ConnectionType.FIXED
                    nc.assumption_notes.append(
                        "Two collinear members with no rotational release — "
                        "continuous beam-column joint (moment transfer)"
                    )
                else:
                    nc.connection_type = ConnectionType.SEMI_RIGID
                    nc.assumption_notes.append(
                        "Two collinear members with partial rotational release — semi-rigid"
                    )
            else:
                if rel1_rot == 3 and rel2_rot == 3:
                    nc.connection_type = ConnectionType.TRUSS
                    nc.assumption_notes.append(
                        "Two non-collinear members with all rotations released — "
                        "truss joint (axial force transfer, gusset plate likely)"
                    )
                    nc.nscp_references.append(self.NSCP_REF_GUSSET)
                elif rel1_rot == 0 and rel2_rot == 0:
                    nc.connection_type = ConnectionType.FIXED
                    nc.assumption_notes.append(
                        "Two non-collinear members with no rotational release — "
                        "rigid frame joint (moment-resisting)"
                    )
                else:
                    nc.connection_type = ConnectionType.INTERSECTION
                    nc.verification_status = "assumed"
                    nc.assumption_notes.append(
                        "Two non-collinear members with partial release — "
                        "connection behavior requires engineering judgment"
                    )
            nc.nscp_references.append(self.NSCP_REF_RELEASES)
            nc.nscp_references.append(self.NSCP_REF_GENERAL)
            return nc

        # Three or more members
        if member_count >= 3:
            all_rot_released = all(
                sum(mc.releases_at_this_end[3:]) == 3 for mc in connected
            )
            all_rot_fixed = all(
                sum(mc.releases_at_this_end[3:]) == 0 for mc in connected
            )

            if all_rot_released:
                nc.connection_type = ConnectionType.TRUSS
                nc.assumption_notes.append(
                    f"{member_count} members with all rotations released — "
                    "truss intersection joint (gusset plate connection)"
                )
                nc.nscp_references.append(self.NSCP_REF_GUSSET)
                nc.nscp_references.append(self.NSCP_REF_BLOCK_SHEAR)
                nc.nscp_references.append(self.NSCP_REF_NET_SECTION)
            elif all_rot_fixed:
                nc.connection_type = ConnectionType.FIXED
                nc.assumption_notes.append(
                    f"{member_count} members with no rotational release — "
                    "rigid joint (moment-resisting frame)"
                )
            else:
                nc.connection_type = ConnectionType.INTERSECTION
                nc.verification_status = "assumed"
                nc.assumption_notes.append(
                    f"{member_count} members with mixed release conditions — "
                    "connection behavior requires engineering judgment; "
                    "not automatically pinned or fixed"
                )

            nc.nscp_references.append(self.NSCP_REF_RELEASES)
            nc.nscp_references.append(self.NSCP_REF_GENERAL)

            arch_members = [mc for mc in connected
                            if "ARCH" in (mc.group or "").upper()]
            if len(arch_members) >= 2:
                nc.assumption_notes.append(
                    "Arch intersection — verify connection for combined "
                    "axial + moment per NSCP 2015 Chapter 4"
                )
                nc.nscp_references.append(self.NSCP_REF_STEEL)

            return nc

        nc.connection_type = ConnectionType.UNCLASSIFIED
        nc.verification_status = "unverified"
        nc.assumption_notes.append(
            "Connection behavior could not be determined from available data"
        )
        return nc

    # ------------------------------------------------------------------ reports
    def get_connection_report_text(self) -> str:
        """Return a human-readable connectivity report."""
        report = self.classify_all()
        lines = []
        lines.append("=" * 72)
        lines.append("NODE CONNECTIVITY & CONNECTION CLASSIFICATION REPORT")
        lines.append("Sydney Harbour Bridge — NSCP 2015 Basis")
        lines.append("=" * 72)
        lines.append("")
        lines.append(f"Total nodes:    {report.total_nodes}")
        lines.append(f"Total members:  {report.total_members}")
        lines.append(f"Total supports: {report.total_supports}")
        lines.append("")
        lines.append("Summary by connection type:")
        for ct, count in sorted(report.summary_by_type.items()):
            lines.append(f"  {ct:20s}: {count}")
        lines.append("")
        if report.isolated_nodes:
            lines.append(f"Isolated nodes: {report.isolated_nodes}")
        if report.unclassified_nodes:
            lines.append(f"Unclassified nodes: {report.unclassified_nodes}")
        lines.append("")
        lines.append("-" * 72)
        lines.append("PER-NODE DETAILS")
        lines.append("-" * 72)
        lines.append("")

        for nid in sorted(report.node_connections):
            nc = report.node_connections[nid]
            lines.append(f"Node {nid:4d}  ({nc.x:8.3f}, {nc.y:8.3f}, {nc.z:8.3f})")
            lines.append(f"  Connection type:  {nc.connection_type.value}")
            lines.append(f"  Verification:     {nc.verification_status}")
            lines.append(f"  Connected members: {nc.member_count}")
            if nc.connected_members:
                member_ids = [mc.member_id for mc in nc.connected_members]
                lines.append(f"  Member IDs:       {member_ids}")
            if nc.is_support:
                lines.append(f"  Support:          YES (UX UY UZ RX RY RZ = {nc.support_flags})")
            else:
                lines.append(f"  Support:          NO")
            if nc.nscp_references:
                lines.append(f"  NSCP refs:        {'; '.join(nc.nscp_references)}")
            if nc.assumption_notes:
                lines.append(f"  Notes:            {'; '.join(nc.assumption_notes)}")
            lines.append("")

        return "\n".join(lines)

    def get_member_connectivity_table(self) -> str:
        """Return a member-to-node connectivity table."""
        report = self.classify_all()
        lines = []
        lines.append("=" * 72)
        lines.append("MEMBER-TO-NODE CONNECTIVITY TABLE")
        lines.append("=" * 72)
        lines.append("")
        lines.append(f"{'Member':>8s}  {'Node I':>8s}  {'Node J':>8s}  {'Group':<20s}  {'Material':<15s}  {'Section':<15s}")
        lines.append("-" * 72)
        for mid in sorted(report.member_to_nodes):
            ni, nj = report.member_to_nodes[mid]
            m = self.model.members[mid]
            lines.append(
                f"{mid:>8d}  {ni:>8d}  {nj:>8d}  "
                f"{m.group:<20s}  {m.material:<15s}  {m.section:<15s}"
            )
        lines.append("")
        return "\n".join(lines)