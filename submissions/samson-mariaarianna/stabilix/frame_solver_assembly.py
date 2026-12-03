"""Path B, Stage 3: local/global transformation and global stiffness assembly (independent).

Scope: the 12x12 member transformation, member stiffness in global components and the
additive assembly of the unsupported global stiffness matrix. There are no supports, no
boundary conditions, no DOF partitioning, no equation solving, no member loads, no end
releases and no stability checks here; those belong to later stages.

Why a separate module: the Stage 3 authorisation names frame_solver_core.py, but the
accepted Stage 2 test test_no_later_stage_functionality (which must not be modified)
forbids names containing "transform", "assembl" or "global" in frame_solver_core.py,
and Stage 3 requires frame_solver_core.py to stay byte-identical. This module therefore
imports Stage 1 (frame_solver_axes) and Stage 2 (frame_solver_core) and copies neither.

Derivation (full text: Project-Knowledge/03-Structural-Calculations/
STAGE3_TRANSFORMATION_ASSEMBLY_DERIVATION.md):
- The Stage 1 direction cosine matrix L (3x3) has rows = local x, y, z written in
  global components, so L[r, c] = (local axis r) . (global axis c). A vector with global
  components a has local components L a, and L^T maps back.
- Nodal rotations are infinitesimal (small-displacement theory), so they are vectors.
  As axial vectors they transform exactly like translations under a proper rotation
  (det = +1); a reflection would flip their sign. Every L is therefore checked to be a
  proper rotation (Stage 1 fsa.check_axes) before use.
- T (12x12) = blockdiag(L, L, L, L) over [translation i, rotation i, translation j,
  rotation j]; row index = local DOF, column index = global DOF; d_local = T @ d_global
  and T^T T = I.
- The strain energy is a scalar: 1/2 d_l^T k_l d_l = 1/2 d_g^T (T^T k_l T) d_g for every
  d_g, hence k_global = T.T @ k_local @ T. It is symmetric, positive semidefinite, has
  the same eigenvalues as k_local and a 6-dimensional null space (the global rigid-body
  motions). The result is returned as 0.5*A + 0.5*A^T, which is exactly symmetric and
  cannot overflow where A itself is finite.
- Global DOFs: node IDs are sorted ascending (integers or strings, one type per model)
  to give index n = 0..N-1; node n owns DOFs 6*n + [0, 1, 2, 3, 4, 5] = UX, UY, UZ, RX,
  RY, RZ. A member i -> j has DOFs [6n_i .. 6n_i+5, 6n_j .. 6n_j+5] in the element order.
- Assembly: K = sum_e L_e^T k_e L_e (Boolean L_e), done as K[ix_(e, e)] += k_e. The 12
  indices of one member are distinct (i != j is enforced), so the block += is an exact
  scatter-add, and contributions at shared nodes add, never overwrite.
- Storage is a dense numpy float64 array (6N x 6N): simplest to verify, ample for the
  benchmarks (<= 30 DOFs). Memory grows as 36 N^2 x 8 bytes; a sparse format would be
  needed for a full bridge model.
- Member end releases and supports in the model are NOT applied (Stages 6 and 4). The
  matrix is that of the rigid-jointed, unsupported frame; members with releases are
  listed in the result so the matrix is never mistaken for a released one. Disconnected
  parts and unconnected nodes are reported, not repaired.

Diagnostic codes (AssemblyError):
FT101 direction cosine matrix is not a 3x3 of real numbers; FT102 it is non-finite;
FT103 it is not a proper rotation (Stage 1 FA301 details attached);
FT201 local stiffness is not a 12x12 of real numbers; FT202 it is non-finite;
FT203 it is not symmetric; FT204 transformation is not a 12x12 of real numbers;
FT205 transformation is non-finite, not orthogonal or not four equal 3x3 blocks;
FT301 transformed matrix is non-finite (overflow);
FK101 duplicate node ID; FK102 unsupported or mixed node ID types; FK103 invalid node
coordinates; FK104 duplicate member ID; FK105 duplicate material or section ID;
FK106 member references a node not in the model; FK107 invalid connectivity (i = j);
FK108 member references a material or section not in the model; FK109 member not in
the model; FK110 incomplete model (no nodes or no members); FK201 member stiffness
cannot be formed (Stage 1/2 diagnostics attached); FK301 global matrix is non-finite.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

import frame_solver_axes as fsa
import frame_solver_core as fsc
import frame_solver_model as fsm
import frame_solver_protocol as fsp

DOFS_PER_NODE = 6
GLOBAL_DOF_LABELS: Tuple[str, ...] = ("UX", "UY", "UZ", "RX", "RY", "RZ")
SYMMETRY_TOL = 1e-12
ORTHOGONALITY_TOL = 1e-12
STORAGE = "dense"


class AssemblyError(ValueError):
    """Controlled failure; `diagnostics` lists every problem found."""

    def __init__(self, diagnostics: Sequence[fsp.Diagnostic]):
        self.diagnostics = tuple(diagnostics)
        super().__init__("; ".join(f"{d.code} {d.location}: {d.message}" for d in self.diagnostics))


@dataclass(frozen=True, eq=False)
class MemberContribution:
    """One member's matrices and its place in the global system."""
    member_id: object
    i: object
    j: object
    dofs: Tuple[int, ...]
    dcm: np.ndarray          # 3x3, rows = local x, y, z in global components
    T: np.ndarray            # 12x12, d_local = T @ d_global
    k_local: np.ndarray      # Stage 2, 12x12
    k_global: np.ndarray     # T.T @ k_local @ T


@dataclass(frozen=True, eq=False)
class GlobalStiffness:
    """Unsupported, unreleased global stiffness with assembly metadata."""
    K: np.ndarray
    node_ids: Tuple[object, ...]
    node_index: Dict[object, int]
    dof_labels: Tuple[Tuple[object, str], ...]
    member_dofs: Dict[object, Tuple[int, ...]]
    contributions: Tuple[MemberContribution, ...]
    n_nodes: int
    n_dofs: int
    storage: str
    components: Tuple[Tuple[object, ...], ...]
    unconnected_nodes: Tuple[object, ...]
    members_with_releases: Tuple[object, ...]


# ---------------------------------------------------------------- input checks
def _is_real(v: object) -> bool:
    return isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_))


def _matrix(obj: object, rows: int, cols: int) -> Optional[np.ndarray]:
    """obj as a float64 (rows x cols) array, or None if it is not one of real numbers."""
    if isinstance(obj, np.ndarray):
        if obj.shape != (rows, cols) or obj.dtype.kind not in "fiu":
            return None
        return obj.astype(np.float64)
    if not isinstance(obj, (list, tuple)) or len(obj) != rows:
        return None
    for row in obj:
        if not isinstance(row, (list, tuple, np.ndarray)) or len(row) != cols:
            return None
        if not all(_is_real(v) for v in row):
            return None
    return np.array(obj, dtype=np.float64)


def _err(code: str, location: str, message: str) -> fsp.Diagnostic:
    return fsp.Diagnostic(code, location, message)


# ---------------------------------------------------------------- transformation
def transformation_matrix(dcm: object) -> np.ndarray:
    """12x12 T = blockdiag(dcm, dcm, dcm, dcm), with d_local = T @ d_global."""
    lam = _matrix(dcm, 3, 3)
    if lam is None:
        raise AssemblyError([_err("FT101", "dcm", "direction cosine matrix must be a 3x3 of real numbers")])
    if not np.all(np.isfinite(lam)):
        raise AssemblyError([_err("FT102", "dcm", "direction cosine matrix has a non-finite entry")])
    problems = fsa.check_axes(tuple(lam[0]), tuple(lam[1]), tuple(lam[2]), member_id="dcm")
    if problems:
        raise AssemblyError([_err("FT103", "dcm", "direction cosine matrix is not a proper rotation")]
                            + list(problems))
    T = np.zeros((12, 12), dtype=np.float64)
    for b in range(4):
        T[3 * b:3 * b + 3, 3 * b:3 * b + 3] = lam
    return T


def transform_stiffness(k_local: object, T: object) -> np.ndarray:
    """k_global = T.T @ k_local @ T, returned exactly symmetric."""
    k = _matrix(k_local, 12, 12)
    t = _matrix(T, 12, 12)
    diags: List[fsp.Diagnostic] = []
    if k is None:
        diags.append(_err("FT201", "k_local", "local stiffness must be a 12x12 of real numbers"))
    elif not np.all(np.isfinite(k)):
        diags.append(_err("FT202", "k_local", "local stiffness has a non-finite entry"))
    elif np.max(np.abs(k - k.T)) > SYMMETRY_TOL * max(np.max(np.abs(k)), 1e-300):
        diags.append(_err("FT203", "k_local", "local stiffness is not symmetric"))
    if t is None:
        diags.append(_err("FT204", "T", "transformation must be a 12x12 of real numbers"))
    elif not np.all(np.isfinite(t)):
        diags.append(_err("FT205", "T", "transformation has a non-finite entry"))
    else:
        mask = np.zeros((12, 12), bool)
        for b in range(4):
            mask[3 * b:3 * b + 3, 3 * b:3 * b + 3] = True
        blocks_equal = all(np.array_equal(t[3 * b:3 * b + 3, 3 * b:3 * b + 3], t[0:3, 0:3]) for b in range(4))
        if np.any(t[~mask] != 0.0) or not blocks_equal:
            diags.append(_err("FT205", "T", "transformation is not four equal 3x3 diagonal blocks"))
        elif np.max(np.abs(t.T @ t - np.eye(12))) > ORTHOGONALITY_TOL:
            diags.append(_err("FT205", "T", "transformation is not orthogonal (T^T T != I)"))
    if diags:
        raise AssemblyError(diags)
    with np.errstate(over="ignore", invalid="ignore"):
        a = t.T @ k @ t
        kg = 0.5 * a + 0.5 * a.T
    if not np.all(np.isfinite(kg)):
        raise AssemblyError([_err("FT301", "k_global", "transformed stiffness has a non-finite entry (overflow)")])
    return kg


# ---------------------------------------------------------------- DOF mapping
def _node_id_problems(model: "fsm.FrameModel") -> List[fsp.Diagnostic]:
    nodes = tuple(model.nodes)
    if not nodes:
        return [_err("FK110", "model", "the model has no nodes")]
    diags = []
    kinds = set()
    for n in nodes:
        if isinstance(n.id, bool) or not isinstance(n.id, (int, str)):
            diags.append(_err("FK102", f"node {n.id!r}", "node ID must be an integer or a string"))
        else:
            kinds.add(int if isinstance(n.id, int) else str)
    if len(kinds) > 1:
        diags.append(_err("FK102", "model", "node IDs mix integers and strings"))
    if not diags:
        seen, dup = set(), []
        for n in nodes:
            if n.id in seen and n.id not in dup:
                dup.append(n.id)
            seen.add(n.id)
        diags += [_err("FK101", f"node {d!r}", "duplicate node ID") for d in dup]
    return diags


def node_index_map(model: "fsm.FrameModel") -> Dict[object, int]:
    """Deterministic node ID -> index map (IDs sorted ascending); node n owns 6*n + [0..5]."""
    diags = _node_id_problems(model)
    if diags:
        raise AssemblyError(diags)
    return {nid: k for k, nid in enumerate(sorted(n.id for n in model.nodes))}


def _dofs(n_i: int, n_j: int) -> Tuple[int, ...]:
    return tuple(DOFS_PER_NODE * n_i + r for r in range(6)) + tuple(DOFS_PER_NODE * n_j + r for r in range(6))


def _hashable(v: object) -> bool:
    try:
        hash(v)
        return True
    except TypeError:
        return False


def _model_problems(model: "fsm.FrameModel") -> List[fsp.Diagnostic]:
    diags = _node_id_problems(model)
    for n in model.nodes:
        xyz = n.xyz
        ok = (isinstance(xyz, (tuple, list)) and len(xyz) == 3 and all(_is_real(c) for c in xyz)
              and all(math.isfinite(c) for c in xyz))
        if not ok:
            diags.append(_err("FK103", f"node {n.id!r}", f"coordinates must be three finite numbers, got {xyz!r}"))
    members = tuple(model.members)
    if not members:
        diags.append(_err("FK110", "model", "the model has no members"))
    for label, items, code in (("member", members, "FK104"), ("material", model.materials, "FK105"),
                               ("section", model.sections, "FK105")):
        seen, dup = set(), []
        for it in items:
            key = it.id if _hashable(it.id) else repr(it.id)
            if key in seen and key not in dup:
                dup.append(key)
            seen.add(key)
        diags += [_err(code, f"{label} {d!r}", f"duplicate {label} ID") for d in dup]
    node_ids = {n.id for n in model.nodes if _hashable(n.id)}
    mats = {m.id for m in model.materials if _hashable(m.id)}
    secs = {s.id for s in model.sections if _hashable(s.id)}
    for m in members:
        loc = f"member {m.id!r}"
        missing = [e for e in (m.i, m.j) if not _hashable(e) or e not in node_ids]
        if missing:
            diags.append(_err("FK106", loc, f"node(s) {missing!r} not in the model"))
        elif m.i == m.j:
            diags.append(_err("FK107", loc, f"invalid connectivity i = j = {m.i!r}"))
        if not _hashable(m.material) or m.material not in mats:
            diags.append(_err("FK108", loc, f"material {m.material!r} is not in the model"))
        if not _hashable(m.section) or m.section not in secs:
            diags.append(_err("FK108", loc, f"section {m.section!r} is not in the model"))
    return diags


def _checked(model: "fsm.FrameModel", member_id: object = None, need_member: bool = False):
    diags = _model_problems(model)
    member = None
    if need_member:
        found = [m for m in model.members if m.id == member_id]
        if not found:
            diags.append(_err("FK109", f"member {member_id!r}", "member is not in the model"))
        else:
            member = found[0]
    if diags:
        raise AssemblyError(diags)
    index = {nid: k for k, nid in enumerate(sorted(n.id for n in model.nodes))}
    return index, member


def member_global_dofs(model: "fsm.FrameModel", member_id: object) -> Tuple[int, ...]:
    """The 12 global DOF indices of a member, in the element DOF order (node i, then j)."""
    index, m = _checked(model, member_id, need_member=True)
    return _dofs(index[m.i], index[m.j])


# ---------------------------------------------------------------- member and global stiffness
def _relabelled(model: "fsm.FrameModel", index: Dict[object, int]) -> "fsm.FrameModel":
    """Copy of the model with node IDs replaced by their global index, so the accepted
    Stage 1/2 functions (which require integer node IDs) can be reused unchanged."""
    return replace(model,
                   nodes=tuple(fsm.FrameNode(index[n.id], n.xyz) for n in model.nodes),
                   members=tuple(replace(m, i=index[m.i], j=index[m.j]) for m in model.members))


def _contribution(rel: "fsm.FrameModel", member: "fsm.FrameMember", index: Dict[object, int]) -> MemberContribution:
    try:
        axes = fsa.axes_for_member(rel, member.id)
        k_local = fsc.member_local_stiffness(rel, member.id)
    except (fsa.AxesError, fsc.StiffnessError) as exc:
        raise AssemblyError([_err("FK201", f"member {member.id!r}", "member stiffness cannot be formed")]
                            + list(exc.diagnostics)) from None
    dcm = np.array(axes.dcm, dtype=np.float64)
    T = transformation_matrix(dcm)
    k_global = transform_stiffness(k_local, T)
    return MemberContribution(member.id, member.i, member.j, _dofs(index[member.i], index[member.j]),
                              dcm, T, k_local, k_global)


def member_global_stiffness(model: "fsm.FrameModel", member_id: object) -> MemberContribution:
    """Transformation, local and global stiffness and global DOFs of one member."""
    index, m = _checked(model, member_id, need_member=True)
    return _contribution(_relabelled(model, index), m, index)


def _components(node_ids: Sequence[object], members: Sequence["fsm.FrameMember"]):
    parent = {n: n for n in node_ids}

    def root(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    used = set()
    for m in members:
        used |= {m.i, m.j}
        a, b = root(m.i), root(m.j)
        if a != b:
            parent[max(a, b)] = min(a, b)
    groups: Dict[object, List[object]] = {}
    for n in node_ids:                                   # node_ids are sorted
        if n in used:
            groups.setdefault(root(n), []).append(n)
    comps = tuple(tuple(g) for g in sorted(groups.values(), key=lambda g: node_ids.index(g[0])))
    return comps, tuple(n for n in node_ids if n not in used)


def assemble_global_stiffness(model: "fsm.FrameModel") -> GlobalStiffness:
    """Dense 6N x 6N global stiffness of the unsupported, unreleased frame, by K[e, e] += k_e."""
    index, _ = _checked(model)
    rel = _relabelled(model, index)
    contributions: List[MemberContribution] = []
    diags: List[fsp.Diagnostic] = []
    for m in model.members:
        try:
            contributions.append(_contribution(rel, m, index))
        except AssemblyError as exc:
            diags += list(exc.diagnostics)
    if diags:
        raise AssemblyError(diags)
    node_ids = tuple(sorted(index, key=index.get))
    n_dofs = DOFS_PER_NODE * len(node_ids)
    K = np.zeros((n_dofs, n_dofs), dtype=np.float64)
    with np.errstate(over="ignore", invalid="ignore"):
        for c in contributions:
            e = np.array(c.dofs)
            K[np.ix_(e, e)] += c.k_global
    labels = tuple((nid, lab) for nid in node_ids for lab in GLOBAL_DOF_LABELS)
    bad = np.argwhere(~np.isfinite(K))
    if bad.size:
        r, c = (int(v) for v in bad[0])
        raise AssemblyError([_err("FK301", f"K[{labels[r]}, {labels[c]}]",
                                  "global stiffness has a non-finite entry (overflow)")])
    comps, unconnected = _components(list(node_ids), model.members)
    return GlobalStiffness(
        K=K, node_ids=node_ids, node_index=dict(index), dof_labels=labels,
        member_dofs={c.member_id: c.dofs for c in contributions}, contributions=tuple(contributions),
        n_nodes=len(node_ids), n_dofs=n_dofs, storage=STORAGE, components=comps,
        unconnected_nodes=unconnected,
        members_with_releases=tuple(m.id for m in model.members if any(m.release_i) or any(m.release_j)))
