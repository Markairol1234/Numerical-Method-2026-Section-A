"""Recover joint equilibrium from solved member end actions."""
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from analysis.frame3d_adapter import AnalysisResult
    from core.structural_model import StructuralModel


@dataclass(frozen=True)
class MemberJointAction:
    member_id: int
    end: str
    global_action: np.ndarray


@dataclass(frozen=True)
class JointBalance:
    node_id: int
    applied: np.ndarray
    member_actions: tuple[MemberJointAction, ...]
    member_total: np.ndarray
    reaction: np.ndarray
    residual: np.ndarray
    tolerance: np.ndarray
    balanced: bool


def _vector(values, size, description):
    vector = np.asarray(values, dtype=float)
    if vector.shape != (size,) or not np.all(np.isfinite(vector)):
        raise ValueError(f"Invalid or incomplete {description}.")
    return vector


def joint_balance(snapshot: "StructuralModel", result: "AnalysisResult", node_id: int) -> JointBalance:
    """Return the joint free-body balance in global axes and solver SI units.

    Each vector is ordered FX, FY, FZ, MX, MY, MZ. The solver's local end
    forces act on the member. The opposite actions act on the joint. The
    recovered end forces already account for member loads and end releases,
    so only directly assigned nodal loads enter the applied-load row.
    """
    if not getattr(result, "ok", False) or result.fixed is None or result.reactions is None:
        raise ValueError("Joint balance requires completed static analysis.")
    if snapshot.revision != result.revision:
        raise ValueError("Joint balance requires results from the current analysis snapshot.")
    if node_id not in result.index:
        raise ValueError(f"Node {node_id} is absent from the solver result.")

    start = 6 * result.index[node_id]
    dofs = slice(start, start + 6)
    fixed = np.asarray(result.fixed[dofs], dtype=bool)
    if fixed.shape != (6,):
        raise ValueError("Invalid or incomplete joint restraint flags.")
    reaction = np.where(fixed, _vector(result.reactions[dofs], 6, "support reaction"), 0.0)
    applied = _vector(snapshot.nodal_loads.get(node_id, (0.0,) * 6), 6, "direct nodal load")

    actions = []
    member_total = np.zeros(6)
    member_scale = np.zeros(6)
    for member in result.members:
        if node_id == member["ni"]:
            end, local_dofs = "I", slice(0, 6)
        elif node_id == member["nj"]:
            end, local_dofs = "J", slice(6, 12)
        else:
            continue

        member_id = member["id"]
        end_forces = _vector(result.end_forces.get(member_id), 12, f"end forces for member {member_id}")
        transform = np.asarray(member["T"], dtype=float)
        if transform.shape != (12, 12) or not np.all(np.isfinite(transform)):
            raise ValueError(f"Invalid local-to-global transform for member {member_id}.")
        joint_action = -(transform.T @ end_forces)[local_dofs]
        actions.append(MemberJointAction(member_id, end, joint_action))
        member_total += joint_action
        member_scale += np.abs(joint_action)

    residual = applied + member_total + reaction
    # Each force or moment component gets its own scale so a large force
    # cannot mask a smaller imbalance in a different direction.
    tolerance = 1e-4 + 1e-7 * (np.abs(applied) + member_scale + np.abs(reaction))
    return JointBalance(
        node_id, applied, tuple(actions), member_total, reaction, residual, tolerance,
        bool(np.all(np.abs(residual) <= tolerance)),
    )
