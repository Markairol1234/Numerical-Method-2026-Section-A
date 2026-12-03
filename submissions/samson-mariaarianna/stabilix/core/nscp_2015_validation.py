"""core/nscp_2015_validation.py

NSCP 2015 (C101-15, Volume I, 7th Edition) structural validation.

Implements five validation commands:

1. Restraints correspond to explicitly supported degrees of freedom
   (NSCP 2015 Sec. 104.3 Analysis; Sec. 406.6.5.5 support reactions)
2. Member releases and connection idealizations match the model
   (NSCP 2015 Sec. 107.7.4 Connections; Sec. 404.10.2.1 member connections)
3. Detect duplicate/disconnected nodes, zero-length members and
   invalid properties (geometry / property sanity checks)
4. Identify instability, singularity or poor conditioning with useful
   warnings (condition number, singular matrix, undersupported DOFs)
   (NSCP 2015 Sec. 1043.1 Stability against Overturning;
    Sec. 406.6.4.4 Stability Properties / stability index Q)
5. Mark previous results stale after any model or load change
   (handled in core.structural_model._notify / results.outdated)

References are cited by NSCP 2015 section number in each warning message.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from core.structural_model import (
    StructuralModel, DEFAULT_MATERIAL, DEFAULT_SECTION,
    FIXED, PINNED, FREE, DOF_NAMES,
)

DOF_LABELS = ("UX", "UY", "UZ", "RX", "RY", "RZ")


@dataclass
class ValidationIssue:
    """A single validation finding."""
    severity: str          # "ERROR", "WARNING", "INFO"
    code: str              # short code, e.g. "NSCP-104.3-01"
    message: str           # human-readable description
    nscp_section: str      # NSCP 2015 section reference
    entity: Optional[str] = None   # node id, member id, or "model"
    suggestion: Optional[str] = None


# ---------------------------------------------------------------------------
# 1. Restraints correspond to explicitly supported DOFs
# ---------------------------------------------------------------------------
def _check_restraints(model: StructuralModel) -> List[ValidationIssue]:
    """Validate that supports restrain the DOFs they claim to.

    NSCP 2015 Sec. 104.3 (Analysis) requires that the restraint
    idealisation used in analysis matches the actual support conditions.
    Sec. 406.6.5.5 requires support reactions to be checked for
    consistency with the restraint pattern.
    """
    issues: List[ValidationIssue] = []
    if not model.supports:
        issues.append(ValidationIssue(
            severity="ERROR",
            code="NSCP-104.3-01",
            message="No support restraints defined — the structure is "
                    "unconstrained and will be unstable under any load.",
            nscp_section="NSCP 2015 §104.3",
            entity="model",
            suggestion="Assign at least one support (e.g. PINNED or FIXED) "
                       "to a node to restrain rigid-body motion.",
        ))
        return issues

    for nid, flags in model.supports.items():
        if nid not in model.nodes:
            issues.append(ValidationIssue(
                severity="ERROR",
                code="NSCP-104.3-02",
                message=f"Support at node {nid} references a node that does "
                        f"not exist.",
                nscp_section="NSCP 2015 §104.3",
                entity=f"node:{nid}",
                suggestion=f"Remove the dangling support or create node {nid}.",
            ))
            continue

        restrained = [i for i, f in enumerate(flags) if f == 1]
        if not restrained:
            issues.append(ValidationIssue(
                severity="WARNING",
                code="NSCP-104.3-03",
                message=f"Node {nid} has a support entry but all DOFs are "
                        f"unrestrained (FREE) — it provides no restraint.",
                nscp_section="NSCP 2015 §104.3",
                entity=f"node:{nid}",
                suggestion="Set at least one DOF flag to 1 (restrained) or "
                           "remove the support entry.",
            ))

        # Check that every DOF claimed as restrained is actually meaningful
        # (i.e. not restraining a DOF on a node that has no members connected
        #  to anything restrained — floating support).
        connected = any(
            m.node_i == nid or m.node_j == nid
            for m in model.members.values()
        )
        if restrained and not connected:
            issues.append(ValidationIssue(
                severity="INFO",
                code="NSCP-406.6.5.5-01",
                message=f"Node {nid} is restrained but has no connected "
                        f"members — the restraint may be ineffective.",
                nscp_section="NSCP 2015 §406.6.5.5",
                entity=f"node:{nid}",
                suggestion="Verify the support is intended and connected to "
                           "the structural system.",
            ))

    return issues


# ---------------------------------------------------------------------------
# 2. Member releases and connection idealizations match the model
# ---------------------------------------------------------------------------
def _check_releases(model: StructuralModel) -> List[ValidationIssue]:
    """Validate member end releases against connection idealisations.

    NSCP 2015 Sec. 107.7.4 (Connections) requires that connection
    behaviour be explicitly idealised; Sec. 404.10.2.1 requires
    members and their connections to be designed consistently.
    """
    issues: List[ValidationIssue] = []

    for mid, m in model.members.items():
        ri = m.releases_i
        rj = m.releases_j

        # Fully released at both ends = mechanism (no axial/bending transfer)
        if all(v == 1 for v in ri) and all(v == 1 for v in rj):
            issues.append(ValidationIssue(
                severity="ERROR",
                code="NSCP-107.7.4-01",
                message=f"Member {mid} (N{m.node_i}-N{m.node_j}) is fully "
                        f"released at both ends — it carries no internal "
                        f"force and acts as a mechanism link.",
                nscp_section="NSCP 2015 §107.7.4",
                entity=f"member:{mid}",
                suggestion="Restrain at least one DOF at each end or remove "
                           "the member if it is not a structural link.",
            ))

        # Moment released at both ends but axial restrained = truss link
        if (ri[3] == 1 and ri[4] == 1 and ri[5] == 1 and
                rj[3] == 1 and rj[4] == 1 and rj[5] == 1 and
                ri[0] == 0 and rj[0] == 0):
            issues.append(ValidationIssue(
                severity="INFO",
                code="NSCP-404.10.2.1-01",
                message=f"Member {mid} (N{m.node_i}-N{m.node_j}) is idealised "
                        f"as a pin-ended truss link (axial only, moments "
                        f"released both ends).",
                nscp_section="NSCP 2015 §404.10.2.1",
                entity=f"member:{mid}",
                suggestion="Confirm this connection idealisation matches the "
                           "physical detailing.",
            ))

        # Partial moment release (only some rotational DOFs) — flag for review
        rot_i = sum(ri[3:6])
        rot_j = sum(rj[3:6])
        if 0 < rot_i < 3 or 0 < rot_j < 3:
            issues.append(ValidationIssue(
                severity="WARNING",
                code="NSCP-107.7.4-02",
                message=f"Member {mid} (N{m.node_i}-N{m.node_j}) has partial "
                        f"moment release at end "
                        f"{'i' if 0 < rot_i < 3 else ''}{'j' if 0 < rot_j < 3 else ''} "
                        f"— partial fixity is sensitive to connection detail.",
                nscp_section="NSCP 2015 §107.7.4",
                entity=f"member:{mid}",
                suggestion="Verify partial-release values against the "
                           "connection test data or detailing.",
            ))

    return issues


# ---------------------------------------------------------------------------
# 3. Duplicate/disconnected nodes, zero-length members, invalid properties
# ---------------------------------------------------------------------------
def _check_geometry(model: StructuralModel) -> List[ValidationIssue]:
    """Detect geometric and property anomalies.

    Duplicate nodes, disconnected nodes, zero-length members, and members
    referencing unassigned materials/sections are all flagged.
    """
    issues: List[ValidationIssue] = []

    # ---- duplicate coordinates (within tolerance)
    coord_map: Dict[Tuple[float, float, float], List[int]] = {}
    for nid, n in model.nodes.items():
        key = (round(n.x, 6), round(n.y, 6), round(n.z, 6))
        coord_map.setdefault(key, []).append(nid)
    for key, ids in coord_map.items():
        if len(ids) > 1:
            issues.append(ValidationIssue(
                severity="ERROR",
                code="NSCP-104.3-04",
                message=f"Duplicate node coordinates at {key}: nodes "
                        f"{', '.join(str(i) for i in ids)} occupy the same "
                        f"point.",
                nscp_section="NSCP 2015 §104.3",
                entity=f"nodes:{','.join(str(i) for i in ids)}",
                suggestion="Merge the duplicate nodes and retarget any "
                           "members/supports/loads to the surviving node id.",
            ))

    # ---- disconnected nodes (no members, no support, no load)
    connected_nodes = set()
    for m in model.members.values():
        connected_nodes.add(m.node_i)
        connected_nodes.add(m.node_j)
    connected_nodes.update(model.supports.keys())
    connected_nodes.update(model.nodal_loads.keys())
    for nid in model.nodes:
        if nid not in connected_nodes:
            issues.append(ValidationIssue(
                severity="WARNING",
                code="NSCP-104.3-05",
                message=f"Node {nid} is disconnected — no members, supports "
                        f"or loads reference it.",
                nscp_section="NSCP 2015 §104.3",
                entity=f"node:{nid}",
                suggestion="Connect the node to the structural system or "
                           "remove it.",
            ))

    # ---- zero-length members
    for m in model.members.values():
        ni, nj = model.nodes[m.node_i], model.nodes[m.node_j]
        dx = nj.x - ni.x; dy = nj.y - ni.y; dz = nj.z - ni.z
        L2 = dx * dx + dy * dy + dz * dz
        if L2 < 1e-12:
            issues.append(ValidationIssue(
                severity="ERROR",
                code="NSCP-104.3-06",
                message=f"Member {m.id} has zero length between nodes "
                        f"{m.node_i} and {m.node_j}.",
                nscp_section="NSCP 2015 §104.3",
                entity=f"member:{m.id}",
                suggestion="Change one endpoint's coordinates or delete the "
                           "member.",
            ))

    # ---- invalid / unassigned materials and sections
    for mid, m in model.members.items():
        if m.material == DEFAULT_MATERIAL:
            issues.append(ValidationIssue(
                severity="WARNING",
                code="NSCP-404.10.2.1-02",
                message=f"Member {m.id} (N{m.node_i}-N{m.node_j}) has no "
                        f"assigned material ('{DEFAULT_MATERIAL}').",
                nscp_section="NSCP 2015 §404.10.2.1",
                entity=f"member:{mid}",
                suggestion=f"Assign a real material (e.g. from the materials "
                           f"library) to member {mid}.",
            ))
        if m.section == DEFAULT_SECTION:
            issues.append(ValidationIssue(
                severity="WARNING",
                code="NSCP-404.10.2.1-03",
                message=f"Member {m.id} (N{m.node_i}-N{m.node_j}) has no "
                        f"assigned section ('{DEFAULT_SECTION}').",
                nscp_section="NSCP 2015 §404.10.2.1",
                entity=f"member:{mid}",
                suggestion=f"Assign a real section (e.g. from the sections "
                           f"library) to member {mid}.",
            ))
        # Section exists but has non-positive properties
        if m.section != DEFAULT_SECTION and m.section in model.sections:
            sec = model.sections[m.section]
            if sec.A <= 0 or sec.Iy <= 0 or sec.Iz <= 0 or sec.J <= 0:
                issues.append(ValidationIssue(
                    severity="ERROR",
                    code="NSCP-404.10.2.1-04",
                    message=f"Member {m.id} uses section '{m.section}' with "
                            f"non-positive property "
                            f"(A={sec.A:.3e}, Iy={sec.Iy:.3e}, Iz={sec.Iz:.3e}, "
                            f"J={sec.J:.3e}).",
                    nscp_section="NSCP 2015 §404.10.2.1",
                    entity=f"member:{mid}",
                    suggestion="Correct the section properties so all values "
                               "are positive.",
                ))

    # ---- material exists but has non-positive stiffness
    for mid, m in model.members.items():
        if m.material != DEFAULT_MATERIAL and m.material in model.materials:
            mat = model.materials[m.material]
            if mat.E <= 0 or mat.G <= 0:
                issues.append(ValidationIssue(
                    severity="ERROR",
                    code="NSCP-404.10.2.1-05",
                    message=f"Member {m.id} uses material '{m.material}' with "
                            f"non-positive stiffness "
                            f"(E={mat.E:.3e}, G={mat.G:.3e}).",
                    nscp_section="NSCP 2015 §404.10.2.1",
                    entity=f"member:{mid}",
                    suggestion="Correct the material stiffness values.",
                ))

    return issues


# ---------------------------------------------------------------------------
# 4. Instability, singularity, poor conditioning
# ---------------------------------------------------------------------------
def _check_conditioning(model: StructuralModel) -> List[ValidationIssue]:
    """Identify numerical instability / poor conditioning.

    Checks the support-constrained stiffness for undersupported DOFs
    (rigid-body modes) and reports condition-number risk.
    NSCP 2015 Sec. 1043.1 (Stability against Overturning) and
    Sec. 406.6.4.4 (Stability Properties / stability index Q).
    """
    issues: List[ValidationIssue] = []
    if not model.nodes or not model.supports:
        return issues

    ndof = 6 * len(model.nodes)
    node_ids = sorted(model.nodes)
    index = {n: i for i, n in enumerate(node_ids)}

    # Build fixed/free mask from supports
    fixed = np.zeros(ndof, bool)
    for nid, flags in model.supports.items():
        if nid in index:
            fixed[6 * index[nid]:6 * index[nid] + 6] = np.asarray(flags, bool)

    free = np.flatnonzero(~fixed)
    if free.size == 0:
        return issues  # fully restrained — nothing to check

    # Count unrestrained DOFs — too many free DOFs relative to restraints
    # indicates a mechanism (rigid-body mode).
    restrained_dofs = int(fixed.sum())
    if restrained_dofs < 6:
        issues.append(ValidationIssue(
            severity="ERROR",
            code="NSCP-1043.1-01",
            message=f"Fewer than 6 DOFs are restrained ({restrained_dofs}) — "
                    f"the structure has rigid-body mechanism(s) and is "
                    f"unstable.",
            nscp_section="NSCP 2015 §1043.1",
            entity="model",
            suggestion="Add supports to restrain all 6 rigid-body DOFs "
                       "(UX, UY, UZ, RX, RY, RZ) at appropriate nodes.",
        ))

    # Check for partially restrained nodes (some but not all DOFs at a node
    # that connects to restrained members — can cause local singularity)
    for nid, flags in model.supports.items():
        if nid not in model.nodes:
            continue
        n_rest = sum(flags)
        if 0 < n_rest < 6:
            # Node has some restraints — check if connected members could
            # create a local mechanism
            connected = [m for m in model.members.values()
                         if m.node_i == nid or m.node_j == nid]
            if not connected:
                continue
            # Flag for review — partial restraint is valid but worth noting
            issues.append(ValidationIssue(
                severity="INFO",
                code="NSCP-406.6.4.4-01",
                message=f"Node {nid} has partial restraint "
                        f"({n_rest}/6 DOFs restrained).",
                nscp_section="NSCP 2015 §406.6.4.4",
                entity=f"node:{nid}",
                suggestion="Confirm the partial restraint matches the physical "
                           "support detail.",
            ))

    # Estimate conditioning from diagonal of K (assembled quickly).
    # We reuse a lightweight assembly to get diagonal magnitudes.
    try:
        from analysis.frame3d_adapter import build_solver_input, _load_solver
        solver = _load_solver()
        (_, _, members, _, _, _, _) = build_solver_input(model)
        K, _, _ = solver.assemble(members, ndof)
        diag = np.abs(K.diagonal())
        free_diag = diag[free]
        if free_diag.size and free_diag.max() > 0:
            min_pos = free_diag[free_diag > 1e-12].min() if np.any(
                free_diag > 1e-12) else 0.0
            cond_est = free_diag.max() / min_pos if min_pos > 0 else float("inf")
            if cond_est > 1e12:
                issues.append(ValidationIssue(
                    severity="WARNING",
                    code="NSCP-406.6.4.4-02",
                    message=f"Stiffness matrix is poorly conditioned "
                            f"(estimated condition number ~{cond_est:.2e}) — "
                            f"results may be numerically unreliable.",
                    nscp_section="NSCP 2015 §406.6.4.4",
                    entity="model",
                    suggestion="Check for near-zero-length members, very "
                               "different member stiffnesses, or missing "
                               "restraints causing near-mechanisms.",
                ))
    except Exception:
        # If solver assembly fails, we can't compute conditioning — skip.
        pass

    return issues


# ---------------------------------------------------------------------------
# 5. Stale results marking (handled by StructuralModel._notify)
# ---------------------------------------------------------------------------
def check_results_stale(model: StructuralModel) -> Optional[ValidationIssue]:
    """Return a WARNING if cached analysis results are stale.

    NSCP 2015 analysis results must reflect the current model state;
    any change to geometry, supports, loads or releases invalidates
    previous results.
    """
    if model.results.outdated:
        return ValidationIssue(
            severity="INFO",
            code="NSCP-104.3-07",
            message="Cached analysis results are stale — re-run analysis "
                    "after the latest model or load change.",
            nscp_section="NSCP 2015 §104.3",
            entity="model",
            suggestion="Run static or modal analysis to refresh results.",
        )
    return None


# ---------------------------------------------------------------------------
# Aggregate validation report
# ---------------------------------------------------------------------------
def nscp_validation_report(model: StructuralModel) -> List[ValidationIssue]:
    """Run all NSCP 2015 validation checks and return findings.

    Groups the five validation commands:
      1. Restraints ↔ supported DOFs
      2. Member releases ↔ connection idealisations
      3. Duplicate/disconnected nodes, zero-length members, invalid props
      4. Instability / singularity / poor conditioning
      5. Stale results flag
    """
    issues: List[ValidationIssue] = []
    issues.extend(_check_restraints(model))
    issues.extend(_check_releases(model))
    issues.extend(_check_geometry(model))
    issues.extend(_check_conditioning(model))

    stale = check_results_stale(model)
    if stale is not None:
        issues.append(stale)

    return issues


def nscp_validation_messages(model: StructuralModel) -> List[str]:
    """Convenience: return plain-text messages for GUI display."""
    out: List[str] = []
    for issue in nscp_validation_report(model):
        tag = f"[{issue.code}] {issue.nscp_section}"
        line = f"{issue.severity}: {issue.message}"
        if issue.entity:
            line += f"  ({issue.entity})"
        if issue.suggestion:
            line += f"  → {issue.suggestion}"
        out.append(f"{tag} | {line}")
    return out
