"""analysis/frame3d_adapter.py

Adapter between the mutable :class:`core.structural_model.StructuralModel`
and the frame3d direct-stiffness solver
(``frame3d_analysis_1.1.py``).

The adapter assembles the dashboard model with the existing frame kernel.
Explicit tension-only bars are handled by a small-displacement active set.

Runs in a background worker so the GUI never freezes.  Revision tracking
prevents stale results from overwriting a newer model.
"""
from __future__ import annotations

import importlib.util
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from core.structural_model import (
    StructuralModel, AnalysisResults, DEFAULT_MATERIAL, DEFAULT_SECTION,
)

SOLVER_FILE = Path(__file__).resolve().parent.parent / "frame3d_analysis" / "frame3d_analysis_1.1.py"


def _load_solver():
    """Load frame3d_analysis_1.1.py as a module (side-effect free, main() guarded)."""
    spec = importlib.util.spec_from_file_location("frame3d_analysis_adapter_v11", str(SOLVER_FILE))
    if spec is None or spec.loader is None:
        raise ImportError("cannot load the solver module: " + str(SOLVER_FILE))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@dataclass
class AnalysisResult:
    ok: bool
    message: str
    revision: int
    U: Optional[np.ndarray] = None
    reactions: Optional[np.ndarray] = None
    F: Optional[np.ndarray] = None
    fixed: Optional[np.ndarray] = None
    node_ids: List[int] = field(default_factory=list)
    index: Dict[int, int] = field(default_factory=dict)
    members: List[dict] = field(default_factory=list)
    axial: List[float] = field(default_factory=list)
    end_forces: Dict[int, np.ndarray] = field(default_factory=dict)
    equilibrium_ok: bool = False
    freqs: Optional[np.ndarray] = None
    mode_shapes: Optional[np.ndarray] = None
    dof: int = 0
    n_nodes: int = 0
    n_members: int = 0
    member_states: Dict[int, str] = field(default_factory=dict)
    active_set_iterations: int = 1
    modal_participation: Optional[np.ndarray] = None
    directional_mass: Optional[np.ndarray] = None
    modal_base_actions: Optional[np.ndarray] = None


# ---------------------------------------------------------------------------
# Solver input construction (pure functions, no module-global mutation)
# ---------------------------------------------------------------------------

def build_solver_input(model: StructuralModel):
    """Build frame3d solver inputs from the live dashboard model.

    Returns (node_ids, index, members, supports, nodal_loads, uniform_loads,
    point_loads) where ``members`` are dicts with pre-assembled local
    stiffness/mass matrices, transformation matrices and equivalent nodal
    load vectors (already transformed into local axes).
    """
    solver = _load_solver()
    node_ids = sorted(model.nodes)
    index = {n: i for i, n in enumerate(node_ids)}

    materials = model.materials
    sections = model.sections

    members = []
    member_loads = {row[0] for row in (*model.uniform_loads,*model.point_loads)} | set(model.area_loads)
    if model.self_weight_active:
        member_loads.update(model.self_weight_info)
    for mid in sorted(model.members):
        m = model.members[mid]
        ni, nj = m.node_i, m.node_j
        if ni not in index or nj not in index:
            raise ValueError(f"member {mid} uses undefined node {ni} or {nj}")
        # Fall back to placeholders when a member references an unregistered
        # material/section so a single bad assignment cannot abort analysis.
        mat_key = m.material if m.material in materials else DEFAULT_MATERIAL
        sec_key = m.section if m.section in sections else DEFAULT_SECTION
        E, G, rho = materials[mat_key].as_tuple()
        A, Iy, Iz, J = sections[sec_key].as_tuple()
        L, R = solver.member_axes(model.nodes[ni].coords(), model.nodes[nj].coords(), m.beta)
        T = solver.transformation_matrix(R)
        dofs = np.r_[6 * index[ni]:6 * index[ni] + 6,
                     6 * index[nj]:6 * index[nj] + 6]
        f_local = np.zeros(12)
        strain = getattr(model, "thermal_strains", {}).get(mid, 0.)
        # Uniform initial axial strain: integral B^T E A epsilon over the member.
        f_local[0] -= E * A * strain
        f_local[6] += E * A * strain

        # Apply this member's uniform / point loads (solver's equivalent
        # nodal load vectors, transformed into local axes).
        for (umid, wx, wy, wz, system) in model.uniform_loads:
            if umid != mid:
                continue
            w = np.array([wx, wy, wz], float)
            if system == "global":
                w = R @ w
            f_local += solver.uniform_load_vector(w, L)
        for (pmid, a, Px, Py, Pz, system) in model.point_loads:
            if pmid != mid:
                continue
            P = np.array([Px, Py, Pz], float)
            if system == "global":
                P = R @ P
            f_local += solver.point_load_vector(P, a, L)

        released = np.zeros(12, bool)
        released[0:6] = [bool(v) for v in m.effective_releases("i")]
        released[6:12] = [bool(v) for v in m.effective_releases("j")]

        behavior = m.behavior
        stiffness = solver.local_stiffness(E,G,A,Iy,Iz,J,L)
        if behavior == "tension_only":
            if mid in member_loads or released.any():
                raise ValueError(f"Member {mid}: tension-only bars require nodal loading and no custom end releases. "
                                 "Apply transverse loads to real joints and exclude the bar from member self-weight.")
            stiffness = np.zeros((12,12))
            stiffness[np.ix_([0,6],[0,6])] = E*A/L * np.array([[1.,-1.],[-1.,1.]])
        elif behavior not in ("frame","pin_ended"):
            raise ValueError(f"Member {mid}: unsupported behavior {behavior}.")

        members.append(dict(
            id=mid, ni=ni, nj=nj, L=L, R=R, T=T, dofs=dofs,
            k_local=stiffness, behavior=behavior, axial_stiffness=E*A/L, strain=strain,
            m_local=solver.local_mass(rho, A, Iy, Iz, L),
            f_local=f_local,
            released=released,
            rho=rho, A=A,
        ))

    supports = dict(model.supports)
    nodal_loads = dict(model.nodal_loads)
    uniform_loads = list(model.uniform_loads)
    # Add self-weight loads if active
    self_weight_loads = []
    if model.self_weight_active:
        for mid, sw in model.self_weight_info.items():
            if sw.auto_generated and sw.distributed_load != 0.0:
                self_weight_loads.append((mid, sw.distributed_load, "global"))
    # Add area load contributions
    area_loads = []
    for mid, (wx, wy, wz, system, distribution) in model.area_loads.items():
        area_loads.append((mid, wx, wy, wz, system, distribution))
    # Combine all loads
    all_uniform_loads = list(model.uniform_loads) + self_weight_loads
    all_point_loads = list(model.point_loads)
    all_area_loads = area_loads
    uniform_loads = tuple(all_uniform_loads) if all_uniform_loads else ()
    point_loads = tuple(all_point_loads) if all_point_loads else ()
    area_loads = tuple(all_area_loads) if all_area_loads else ()
    return node_ids, index, members, supports, nodal_loads, uniform_loads, point_loads, area_loads


def solve_static(model: StructuralModel) -> AnalysisResult:
    """Run linear static analysis on the live model.

    Equivalent to the solver's ``linear_static`` but fed from the dashboard
    model instead of module globals.  Returns an :class:`AnalysisResult`.
    """
    solver = _load_solver()
    (node_ids, index, members, supports, nodal_loads,
     uniform_loads, point_loads, _area_loads) = build_solver_input(model)

    ndof = 6 * len(node_ids)

    fixed = np.zeros(ndof, bool)
    joint_loads = np.zeros(ndof)
    for nid in node_ids:
        start = 6*index[nid]
        fixed[start:start+6] = supports.get(nid,(False,)*6)
        joint_loads[start:start+6] = nodal_loads.get(nid,(0.,)*6)
    free_all = np.flatnonzero(~fixed)
    bars = {m["id"]:m for m in members if m["behavior"]=="tension_only"}
    nonlinear = bool(bars)
    screened = any(m["behavior"]!="frame" or m["released"].any() for m in members)
    active = frozenset(bars)
    visited = set()
    connected = {n for m in members for n in (m["ni"],m["nj"])}
    dof_names = ("UX","UY","UZ","RX","RY","RZ")

    def names(dofs):
        return ", ".join(f"J{node_ids[d//6]} {dof_names[d%6]}" for d in dofs[:8])

    for iteration in range(1,101):
        if active in visited:
            raise RuntimeError("Tension-only active set cycled. No results accepted. Review load paths and restraints.")
        visited.add(active)
        participating = [m for m in members if m["id"] not in bars or m["id"] in active]
        if participating:
            K,F,_ = solver.assemble(participating,ndof)
            F += joint_loads
        else:
            from scipy.sparse import csr_matrix
            K,F = csr_matrix((ndof,ndof)),joint_loads.copy()
        diag = K.diagonal()
        detached = free_all[diag[free_all]==0]
        unstable = [d for d in detached if F[d] or (screened and d%6<3 and node_ids[d//6] in connected)]
        detail = f" Slack members: {sorted(bars.keys()-active)[:12]}." if nonlinear else ""
        if unstable:
            raise ValueError(f"Unrestrained stiffness mechanism at {names(unstable)}. "
                             f"Review support directions and triangulation.{detail}")
        free = free_all[diag[free_all]!=0]
        U = np.zeros(ndof)
        if free.size:
            Kff = K[free][:,free].tocsc()
            if screened:
                from scipy.sparse import diags
                from scipy.sparse.linalg import splu

                if np.any(diag[free]<=0):
                    raise ValueError(f"Nonpositive stiffness at {names(free[diag[free]<=0])}.{detail}")
                d = 1/np.sqrt(diag[free])
                D = diags(d)
                try:
                    lu = splu((D @ Kff @ D).tocsc())
                    pivots = np.abs(lu.U.diagonal())
                    if pivots.min() < 1e-12:
                        near = free[lu.perm_c.argsort()[np.argsort(pivots)[:6]]]
                        raise RuntimeError(f"Near-zero stiffness near {names(near)}")
                    U[free] = d * lu.solve(d*F[free])
                except RuntimeError as error:
                    raise RuntimeError(f"Unstable restrained stiffness: {error}. "
                                       f"Review restraints, releases and triangulation.{detail}") from error
            else:
                U[free] = solver.spsolve(Kff,F[free])
        if not np.all(np.isfinite(U)):
            raise RuntimeError("Solver found an unstable or inadequately restrained structure.")
        next_active = set()
        for mid,m in bars.items():
            u = m["T"] @ U[m["dofs"]]
            trial = m["axial_stiffness"]*(u[6]-u[0]-m["L"]*m["strain"])
            if trial > 1e-8:
                next_active.add(mid)
        if next_active == active:
            break
        active = frozenset(next_active)
    else:
        raise RuntimeError("Tension-only equilibrium did not converge in 100 active-set iterations.")

    # Reactions: R = K U - F at restrained DOFs.
    reactions = K @ U - F
    reactions[free] = 0.0

    # Member end forces (local axes): f = k_c u_local - f_eq.
    end_forces: Dict[int, np.ndarray] = {}
    axial: List[float] = []
    for m in members:
        k_c, f_c = solver.condense_releases(m["k_local"], m["f_local"], m["released"])
        u_local = m["T"] @ U[m["dofs"]]
        ef = (np.zeros(12) if m["id"] in bars and m["id"] not in active
              else k_c @ u_local - f_c)
        if np.any(np.abs(ef[m["released"]]) > 1e-8):
            raise RuntimeError(f"Member {m['id']} transfers action at a released end DOF.")
        end_forces[m["id"]] = ef
        axial.append(float(ef[6]))  # positive tension at local end j

    # Equilibrium check (loads + reactions ~ 0).
    coords = np.array([model.nodes[n].coords() for n in node_ids])
    total = F + reactions
    force = total.reshape(-1, 6)[:, :3].sum(axis=0)
    moment = (total.reshape(-1, 6)[:, 3:].sum(axis=0)
              + np.cross(coords, total.reshape(-1, 6)[:, :3]).sum(axis=0))
    scale = max(float(np.abs(F).max()), 1.0)
    ok = (max(float(np.abs(force).max()), float(np.abs(moment).max()))
          < 1e-6 * scale * max(1.0, float(np.abs(coords).max())))

    return AnalysisResult(
        ok=True, message="", revision=model.revision,
        U=U, reactions=reactions, F=F, fixed=fixed,
        node_ids=node_ids, index=index, members=members,
        axial=axial, end_forces=end_forces,
        equilibrium_ok=bool(ok), dof=ndof,
        n_nodes=len(node_ids), n_members=len(members),
        member_states={m["id"]:("active" if m["id"] in active else "slack") if m["id"] in bars
                       else m["behavior"] for m in members},
        active_set_iterations=iteration,
    )


def solve_modal(model: StructuralModel, n_modes: int = 5, *, lumped_masses=None) -> AnalysisResult:
    """Run modal analysis with consistent member mass and optional deck masses."""
    solver = _load_solver()
    (node_ids, index, members, supports, nodal_loads,
     uniform_loads, point_loads, _area_loads) = build_solver_input(model)

    if any(m["behavior"] == "tension_only" for m in members):
        raise ValueError("Modal analysis of tension-only bars requires a verified prestressed tangent model.")
    if any(m["behavior"] == "pin_ended" for m in members):
        raise ValueError("Modal analysis of the pin-ended preset requires verified released-end mass condensation.")
    if lumped_masses is not None and any(m["released"].any() for m in members):
        raise ValueError("Response-spectrum analysis requires verified released-end mass condensation.")
    ndof = 6 * len(node_ids)
    K, _, M = solver.assemble(members, ndof, use_mass=True)
    for node, value in (lumped_masses or {}).items():
        if node not in index or not np.isfinite(value) or value < 0:
            raise ValueError(f"Invalid lumped seismic mass at node {node}.")
        dofs = 6 * index[node] + np.arange(3)
        M[dofs, dofs] += value

    fixed = np.zeros(ndof, bool)
    for n, flags in supports.items():
        if n in index:
            fixed[6 * index[n]:6 * index[n] + 6] = np.asarray(flags, bool)

    free = np.flatnonzero(~fixed)
    free = free[np.abs(K.diagonal()[free]) > 0]
    Kff = K.toarray()[np.ix_(free, free)]
    Mff = M[np.ix_(free, free)]
    n_modes = min(n_modes, free.size)
    if n_modes < 1:
        raise ValueError("The model has no active free degrees of freedom for modal analysis.")
    w2, phi = solver.eigh(Kff, Mff, subset_by_index=[0, n_modes - 1])
    freqs = np.sqrt(np.clip(w2, 0.0, None)) / (2.0 * np.pi)
    shapes = np.zeros((ndof, len(freqs)))
    shapes[free] = phi
    participation = directional_mass = base_actions = None
    if lumped_masses is not None:
        influence = free[:, None] % 6 == np.arange(2)
        mass_influence = Mff @ influence
        participation = phi.T @ mass_influence
        directional_mass = np.sum(influence * mass_influence, axis=0)
        support_dofs = np.flatnonzero(fixed)
        support_actions = K[support_dofs, :] @ shapes
        base_actions = np.array([support_actions[support_dofs % 6 == i].sum(axis=0) for i in range(3)])

    return AnalysisResult(
        ok=True, message="", revision=model.revision,
        node_ids=node_ids, index=index, members=members,
        freqs=freqs, mode_shapes=shapes, dof=ndof,
        modal_participation=participation, directional_mass=directional_mass, modal_base_actions=base_actions,
        n_nodes=len(node_ids), n_members=len(members),
    )
