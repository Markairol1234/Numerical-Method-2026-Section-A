"""Path B, Stage 4: supports, linear static solution and support reactions (independent).

Scope: zero-displacement supports, partitioning of the Stage 3 global stiffness,
solution of K_ff @ u_f = F_f for nodal loads, the complete displacement vector,
reactions R = K @ u - F and residual/equilibrium verification. There are no member
loads, fixed-end forces, self-weight, end releases, end-force recovery, interior
response, mechanism identification (Stage 7), worker or client here.

Why a separate module: the accepted Stage 3 test test_no_later_stage_functionality
(which must not be modified) forbids names containing "support", "solve", "reaction" or
"load" in frame_solver_assembly.py, and Stage 0-3 files must stay byte-identical. This
module calls fas.assemble_global_stiffness and duplicates no stiffness, axis,
transformation or assembly code.

Derivation (full text: Project-Knowledge/03-Structural-Calculations/
STAGE4_SUPPORTS_SOLUTION_REACTIONS_DERIVATION.md):
- Support flags (UX, UY, UZ, RX, RY, RZ) of node n control global DOFs
  6*index(n) + 0..5 (Stage 3 numbering). Restrained DOFs have prescribed displacement 0;
  nonzero prescribed displacements are not representable in the Stage 0 model and are
  not implemented. Free and restrained DOFs are listed in ascending global index.
- Equilibrium K u = F + R, where R (what the supports apply to the structure) is nonzero
  only at restrained DOFs. Free rows with u_r = 0 give K_ff @ u_f = F_f. Then u[free] =
  u_f, u[restrained] = 0, and R = K @ u - F for all DOFs (free entries are the solve
  residual, reported as computed, not overwritten).
- Numerics, in this order: input checks; a free DOF with zero or negative diagonal is
  exactly singular; scaling S = D K_ff D with D = diag(K_ff)^-1/2; eigvalsh of S gives
  rcond = lambda_min / lambda_max. With tau = 1000 * n_f * eps: lambda_min < -tau*lambda_max
  is indefinite (rejected), |lambda_min| <= tau*lambda_max is numerically singular
  (rejected: mechanism, unrestrained rigid-body motion or nearly singular), and
  rcond < 1e-8 is solved with an ill-conditioning warning. The solve uses
  numpy.linalg.solve (LAPACK gesv, LU with partial pivoting) on S y = D F_f and
  u_f = D y: no inverse is formed and nothing is regularised, stiffened or restrained.
- Acceptance of a solution: finite u and R; backward error
  ||K_ff u_f - F_f|| / (||K_ff|| ||u_f|| + ||F_f||) <= 1e-10 (infinity norms); global
  equilibrium of loads and reactions, sum f = 0 and sum (p x f + m) = 0 about the
  origin, each within 1e-9 of its magnitude scale.
- This establishes that K_ff is numerically positive definite; it does not identify or
  label mechanisms (Stage 7).
- Loads: nodal, global, FX FY FZ MX MY MZ only; same-DOF loads add. Every other kind or
  invalid load is rejected, never discarded. Models with member end releases are
  rejected because Stage 3 does not apply releases (Stage 6).

Diagnostic codes (SolveError):
FS101 model cannot be assembled (Stage 3 diagnostics attached); FS102 no supports
(no restrained DOF); FS103 support on a node not in the model; FS104 invalid restraint
array (not six booleans; unknown is never free); FS105 duplicate support for a node;
FS106 load case not in the model; FS107 load refers to an undefined load case;
FS108 nodal load on a node not in the model; FS109 load kind not supported in Stage 4;
FS110 invalid nodal load (direction, system, value); FS111 member end releases present
(not applied before Stage 6); FS112 load case has no loads; FS113 duplicate load or load
case ID; FS201 incompatible dimensions or non-numeric matrix/vector; FS202 non-finite
matrix or load vector; FS203 stiffness not symmetric; FS204 invalid DOF mapping;
FS301 singular: zero stiffness at a free DOF, or indefinite; FS302 numerically singular;
FS303 non-finite solution or reactions; FS304 residual above tolerance; FS305
equilibrium check failed; FS306 linear solver failure.
Warning: FS401 ill-conditioned system (solved).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

import frame_solver_assembly as fas
import frame_solver_model as fsm
import frame_solver_protocol as fsp

RESTRAINT_ORDER: Tuple[str, ...] = ("UX", "UY", "UZ", "RX", "RY", "RZ")
SYMMETRY_TOL = 1e-12
SINGULAR_FACTOR = 1000.0          # tau = SINGULAR_FACTOR * n_f * eps
RCOND_WARN = 1e-8
RESIDUAL_TOL = 1e-10
EQUILIBRIUM_TOL = 1e-9
EPS = float(np.finfo(np.float64).eps)
STATUS_VERIFIED = "VERIFIED"


class SolveError(ValueError):
    """Controlled failure; `diagnostics` lists every problem found."""

    def __init__(self, diagnostics: Sequence[fsp.Diagnostic]):
        self.diagnostics = tuple(diagnostics)
        super().__init__("; ".join(f"{d.code} {d.location}: {d.message}" for d in self.diagnostics))


@dataclass(frozen=True)
class DofPartition:
    free: Tuple[int, ...]
    restrained: Tuple[int, ...]
    free_labels: Tuple[Tuple[object, str], ...]
    restrained_labels: Tuple[Tuple[object, str], ...]


@dataclass(frozen=True, eq=False)
class PartitionedSolution:
    u: np.ndarray
    R: np.ndarray
    free: Tuple[int, ...]
    restrained: Tuple[int, ...]
    rcond: Optional[float]           # None when there is no free DOF
    residual: float
    warnings: Tuple[fsp.Diagnostic, ...]


@dataclass(frozen=True, eq=False)
class StaticSolution:
    case_id: str
    node_ids: Tuple[object, ...]
    dof_labels: Tuple[Tuple[object, str], ...]
    free_dofs: Tuple[int, ...]
    restrained_dofs: Tuple[int, ...]
    F: np.ndarray
    u: np.ndarray
    R: np.ndarray
    displacements: Dict[object, Tuple[float, ...]]   # node -> (UX, UY, UZ, RX, RY, RZ) [m, rad]
    reactions: Dict[object, Tuple[float, ...]]       # supported node -> (FX..MZ) [N, N*m]
    rcond: Optional[float]
    residual: float
    equilibrium: Tuple[float, float]                 # (force, moment) residual / scale
    warnings: Tuple[fsp.Diagnostic, ...]
    status: str


def _err(code: str, location: str, message: str) -> fsp.Diagnostic:
    return fsp.Diagnostic(code, location, message)


def _is_real(v: object) -> bool:
    return isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, (bool, np.bool_))


def _array(obj: object, ndim: int) -> Optional[np.ndarray]:
    """obj as a float64 array of the given rank, or None if it is not one of real numbers."""
    if isinstance(obj, np.ndarray):
        return obj.astype(np.float64) if obj.ndim == ndim and obj.dtype.kind in "fiu" else None
    try:
        arr = np.array(obj, dtype=object)
    except Exception:
        return None
    if arr.ndim != ndim or arr.size == 0 and ndim == 2:
        return None
    if not all(_is_real(v) for v in arr.ravel()):
        return None
    return arr.astype(np.float64)


def _inf_norm(a: np.ndarray) -> float:
    return float(np.max(np.sum(np.abs(a), axis=1))) if a.ndim == 2 else float(np.max(np.abs(a)))


def _dense_solve(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """LAPACK gesv (LU with partial pivoting); kept separate so failures can be injected in tests."""
    return np.linalg.solve(a, b)


# ---------------------------------------------------------------- residual and equilibrium
def check_residual(K_ff: np.ndarray, u_f: np.ndarray, F_f: np.ndarray) -> float:
    """Backward error ||K u - F|| / (||K|| ||u|| + ||F||) (infinity norms); FS304 above RESIDUAL_TOL."""
    K_ff, u_f, F_f = (np.asarray(x, dtype=np.float64) for x in (K_ff, u_f, F_f))
    if u_f.size == 0:
        return 0.0
    with np.errstate(over="ignore", invalid="ignore"):
        r = K_ff @ u_f - F_f
        denom = _inf_norm(K_ff) * _inf_norm(u_f) + _inf_norm(F_f)
        eta = _inf_norm(r) / denom if denom > 0 else (0.0 if _inf_norm(r) == 0 else math.inf)
    if not (eta <= RESIDUAL_TOL):
        raise SolveError([_err("FS304", "K_ff u_f = F_f",
                               f"relative residual {eta:.3e} exceeds {RESIDUAL_TOL:g} ({u_f.size} x {u_f.size} free system)")])
    return float(eta)


def equilibrium_residual(points: Sequence[Sequence[float]], F: np.ndarray, R: np.ndarray) -> Tuple[float, float]:
    """(|sum f| / force scale, |sum p x f + m| / moment scale) for the nodal vector F + R."""
    F, R = np.asarray(F, dtype=np.float64), np.asarray(R, dtype=np.float64)
    fsum, msum = np.zeros(3), np.zeros(3)
    fscale = mscale = 0.0
    for k, p in enumerate(points):
        p = np.asarray(p, dtype=np.float64)
        fa, ma = F[6 * k:6 * k + 3], F[6 * k + 3:6 * k + 6]
        fr, mr = R[6 * k:6 * k + 3], R[6 * k + 3:6 * k + 6]
        f, m = fa + fr, ma + mr
        fsum += f
        msum += np.cross(p, f) + m
        fmag = float(np.linalg.norm(fa) + np.linalg.norm(fr))
        fscale += fmag
        mscale += float(np.linalg.norm(p)) * fmag + float(np.linalg.norm(ma) + np.linalg.norm(mr))
    fres = float(np.max(np.abs(fsum))) / fscale if fscale > 0 else 0.0
    mres = float(np.max(np.abs(msum))) / mscale if mscale > 0 else 0.0
    return fres, mres


def check_equilibrium(points: Sequence[Sequence[float]], F: np.ndarray, R: np.ndarray) -> Tuple[float, float]:
    """FS305 unless loads and reactions balance in force and moment within EQUILIBRIUM_TOL."""
    fres, mres = equilibrium_residual(points, F, R)
    if not (fres <= EQUILIBRIUM_TOL and mres <= EQUILIBRIUM_TOL):
        raise SolveError([_err("FS305", "equilibrium", f"force residual {fres:.3e}, moment residual {mres:.3e} "
                                                       f"(limit {EQUILIBRIUM_TOL:g})")])
    return fres, mres


# ---------------------------------------------------------------- matrix-level solution
def solve_partitioned(K: object, F: object, restrained: Sequence[int],
                      labels: Optional[Sequence[Tuple[object, str]]] = None) -> PartitionedSolution:
    """Solve K_ff @ u_f = F_f with u_r = 0; return u, R = K @ u - F and diagnostics."""
    Ka, Fa = _array(K, 2), _array(F, 1)
    if Ka is None or Ka.shape[0] != Ka.shape[1]:
        raise SolveError([_err("FS201", "K", "stiffness must be a square matrix of real numbers")])
    n = Ka.shape[0]
    if Fa is None or Fa.shape != (n,):
        raise SolveError([_err("FS201", "F", f"load vector must have {n} real entries")])
    diags = []
    if not np.all(np.isfinite(Ka)):
        diags.append(_err("FS202", "K", "stiffness has a non-finite entry"))
    if not np.all(np.isfinite(Fa)):
        diags.append(_err("FS202", "F", "load vector has a non-finite entry"))
    if diags:
        raise SolveError(diags)
    if np.max(np.abs(Ka - Ka.T), initial=0.0) > SYMMETRY_TOL * max(np.max(np.abs(Ka), initial=0.0), 1e-300):
        raise SolveError([_err("FS203", "K", "stiffness is not symmetric")])
    rs = list(restrained)
    if (not all(isinstance(i, (int, np.integer)) and not isinstance(i, (bool, np.bool_)) for i in rs)
            or any(not 0 <= i < n for i in rs) or len(set(rs)) != len(rs)):
        raise SolveError([_err("FS204", "restrained", f"restrained DOFs must be distinct integers in 0..{n - 1}")])
    restr = tuple(sorted(int(i) for i in rs))
    rset = set(restr)
    free = tuple(i for i in range(n) if i not in rset)
    name = (lambda i: f"node {labels[i][0]} {labels[i][1]}") if labels is not None else (lambda i: f"DOF {i}")
    u = np.zeros(n)
    warnings: List[fsp.Diagnostic] = []
    rcond: Optional[float] = None
    eta = 0.0
    nf = len(free)
    if nf:
        ix = np.array(free)
        K_ff, F_f = Ka[np.ix_(ix, ix)], Fa[ix]
        d = np.diag(K_ff)
        zero = [free[k] for k in np.flatnonzero(d <= 0.0)]
        if zero:
            raise SolveError([_err("FS301", f"{nf} x {nf} free system",
                                   "zero or negative stiffness at free DOF(s): " + ", ".join(name(i) for i in zero))])
        D = 1.0 / np.sqrt(d)
        S = D[:, None] * K_ff * D[None, :]
        try:
            lam = np.linalg.eigvalsh(S)
        except np.linalg.LinAlgError as exc:
            raise SolveError([_err("FS306", f"{nf} x {nf} free system", f"eigenvalue routine failed: {exc}")]) from None
        lmin, lmax = float(lam[0]), float(lam[-1])
        tau = SINGULAR_FACTOR * nf * EPS
        if lmax <= 0.0 or lmin < -tau * lmax:
            raise SolveError([_err("FS301", f"{nf} x {nf} free system",
                                   f"stiffness is indefinite (scaled eigenvalues {lmin:.3e} .. {lmax:.3e})")])
        if abs(lmin) <= tau * lmax:
            raise SolveError([_err("FS302", f"{nf} x {nf} free system",
                                   f"numerically singular: rcond {lmin / lmax:.3e} <= {tau:.3e} "
                                   "(mechanism, unrestrained rigid-body motion or nearly singular)")])
        rcond = lmin / lmax
        if rcond < RCOND_WARN:
            warnings.append(_err("FS401", f"{nf} x {nf} free system",
                                 f"ill-conditioned: rcond {rcond:.3e} < {RCOND_WARN:g}; accuracy reduced"))
        try:
            with np.errstate(over="ignore", invalid="ignore"):
                y = _dense_solve(S, D * F_f)
                u_f = D * y
        except np.linalg.LinAlgError as exc:
            raise SolveError([_err("FS306", f"{nf} x {nf} free system", f"linear solver failed: {exc}")]) from None
        if not np.all(np.isfinite(u_f)):
            raise SolveError([_err("FS303", f"{nf} x {nf} free system", "displacements are not finite (overflow)")])
        eta = check_residual(K_ff, u_f, F_f)
        u[ix] = u_f
    with np.errstate(over="ignore", invalid="ignore"):
        R = Ka @ u - Fa
    if not np.all(np.isfinite(R)):
        raise SolveError([_err("FS303", "R", "reactions are not finite (overflow)")])
    return PartitionedSolution(u, R, free, restr, rcond, eta, tuple(warnings))


# ---------------------------------------------------------------- model-level checks
def _hashable(v: object) -> bool:
    try:
        hash(v)
        return True
    except TypeError:
        return False


def _support_problems(model: "fsm.FrameModel") -> List[fsp.Diagnostic]:
    diags = []
    node_ids = {n.id for n in model.nodes if _hashable(n.id)}
    seen, n_restrained = set(), 0
    for s in model.supports:
        loc = f"support {s.node!r}"
        if not _hashable(s.node) or s.node not in node_ids:
            diags.append(_err("FS103", loc, "support on a node that is not in the model"))
        elif s.node in seen:
            diags.append(_err("FS105", loc, "more than one support record for this node"))
        if _hashable(s.node):
            seen.add(s.node)
        r = s.restraints
        if not (isinstance(r, (tuple, list)) and len(r) == 6 and all(type(f) is bool for f in r)):
            diags.append(_err("FS104", loc, f"restraints must be six booleans (UX..RZ), got {r!r}"))
        else:
            n_restrained += sum(r)
    if not diags and n_restrained == 0:
        diags.append(_err("FS102", "supports", "the model has no restrained DOF"))
    return diags


def _load_problems(model: "fsm.FrameModel", case_id: object) -> List[fsp.Diagnostic]:
    diags = []
    case_ids = [c.id for c in model.load_cases]
    for cid in sorted({c for c in case_ids if case_ids.count(c) > 1}, key=repr):
        diags.append(_err("FS113", f"load case {cid!r}", "duplicate load case ID"))
    load_ids = [ld.id for ld in model.loads]
    for lid in sorted({x for x in load_ids if load_ids.count(x) > 1}, key=repr):
        diags.append(_err("FS113", f"load {lid!r}", "duplicate load ID"))
    for ld in model.loads:
        if ld.case not in case_ids:
            diags.append(_err("FS107", f"load {ld.id!r}", f"load case {ld.case!r} is not defined"))
    if case_id not in case_ids:
        diags.append(_err("FS106", f"load case {case_id!r}", "load case is not in the model"))
        return diags
    node_ids = {n.id for n in model.nodes if _hashable(n.id)}
    in_case = [ld for ld in model.loads if ld.case == case_id]
    if not in_case:
        diags.append(_err("FS112", f"load case {case_id!r}", "load case has no loads (none is assumed)"))
    for ld in in_case:
        loc = f"load {ld.id!r}"
        if ld.kind != fsp.NODAL:
            diags.append(_err("FS109", loc, f"load kind {ld.kind!r} is not supported in Stage 4 (nodal only)"))
            continue
        if ld.direction not in fsp.NODAL_DIRECTIONS:
            diags.append(_err("FS110", loc, f"direction must be one of {fsp.NODAL_DIRECTIONS}"))
        if ld.system != "global":
            diags.append(_err("FS110", loc, "nodal loads must be in the global system"))
        if not (_is_real(ld.value) and math.isfinite(ld.value)):
            diags.append(_err("FS110", loc, f"value must be a finite number (N or N*m), got {ld.value!r}"))
        if not _hashable(ld.target) or ld.target not in node_ids:
            diags.append(_err("FS108", loc, f"node {ld.target!r} is not in the model"))
    return diags


def _release_problems(model: "fsm.FrameModel") -> List[fsp.Diagnostic]:
    released = [m.id for m in model.members if any(m.release_i) or any(m.release_j)]
    return [_err("FS111", f"member {mid!r}", "member end releases are not applied before Stage 6")
            for mid in released]


def _assembly_for(model: "fsm.FrameModel", assembled: Optional["fas.GlobalStiffness"]):
    if assembled is None:
        try:
            return fas.assemble_global_stiffness(model), []
        except fas.AssemblyError as exc:
            return None, [_err("FS101", "model", "the model cannot be assembled")] + list(exc.diagnostics)
    n = 6 * len(model.nodes)
    K = getattr(assembled, "K", None)
    if not isinstance(assembled, fas.GlobalStiffness) or not isinstance(K, np.ndarray) or K.shape != (n, n):
        return None, [_err("FS201", "assembled", f"assembled stiffness must be a {n} x {n} GlobalStiffness")]
    try:
        expected = tuple(sorted(nd.id for nd in model.nodes))
    except TypeError:
        expected = None
    if assembled.node_ids != expected or len(assembled.dof_labels) != n:
        return None, [_err("FS204", "assembled", "assembled DOF mapping does not match the model's nodes")]
    return assembled, []


def _partition(model: "fsm.FrameModel", index: Dict[object, int], labels) -> DofPartition:
    restrained = sorted(6 * index[s.node] + k for s in model.supports for k in range(6) if s.restraints[k])
    rset = set(restrained)
    free = [i for i in range(6 * len(index)) if i not in rset]
    return DofPartition(tuple(free), tuple(restrained), tuple(labels[i] for i in free),
                        tuple(labels[i] for i in restrained))


def _labels(node_ids: Sequence[object]) -> Tuple[Tuple[object, str], ...]:
    return tuple((nid, lab) for nid in node_ids for lab in RESTRAINT_ORDER)


def dof_partition(model: "fsm.FrameModel") -> DofPartition:
    """Free and restrained global DOFs (ascending) from the model's supports."""
    diags = _support_problems(model)
    try:
        index = fas.node_index_map(model)
    except fas.AssemblyError as exc:
        diags = [_err("FS101", "model", "node IDs are invalid")] + list(exc.diagnostics) + diags
        index = None
    if diags:
        raise SolveError(diags)
    return _partition(model, index, _labels(sorted(index, key=index.get)))


def nodal_vector(model: "fsm.FrameModel", case_id: object, index: Dict[object, int]) -> np.ndarray:
    """Global nodal load vector F [N, N*m] of one (validated) load case."""
    F = np.zeros(6 * len(index))
    for ld in model.loads:
        if ld.case == case_id:
            F[6 * index[ld.target] + fsp.NODAL_DIRECTIONS.index(ld.direction)] += float(ld.value)
    return F


def solve_static(model: "fsm.FrameModel", case_id: object,
                 assembled: Optional["fas.GlobalStiffness"] = None) -> StaticSolution:
    """Linear static solution of one nodal load case with zero-displacement supports."""
    diags = _release_problems(model) + _support_problems(model) + _load_problems(model, case_id)
    gs, adiags = _assembly_for(model, assembled)
    diags += adiags
    if diags:
        raise SolveError(diags)
    part = _partition(model, gs.node_index, gs.dof_labels)
    F = nodal_vector(model, case_id, gs.node_index)
    sol = solve_partitioned(gs.K, F, part.restrained, labels=gs.dof_labels)
    xyz = {nd.id: nd.xyz for nd in model.nodes}
    points = [xyz[nid] for nid in gs.node_ids]
    eq = check_equilibrium(points, F, sol.R)
    k = {nid: i for i, nid in enumerate(gs.node_ids)}
    disp = {nid: tuple(float(v) for v in sol.u[6 * k[nid]:6 * k[nid] + 6]) for nid in gs.node_ids}
    supported = sorted({s.node for s in model.supports if any(s.restraints)}, key=k.get)
    reac = {nid: tuple(float(v) for v in sol.R[6 * k[nid]:6 * k[nid] + 6]) for nid in supported}
    return StaticSolution(case_id, gs.node_ids, gs.dof_labels, sol.free, sol.restrained, F, sol.u, sol.R,
                          disp, reac, sol.rcond, sol.residual, eq, sol.warnings, STATUS_VERIFIED)
