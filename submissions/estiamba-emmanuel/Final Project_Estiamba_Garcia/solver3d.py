"""3D space-frame direct-stiffness solver (generalises REV5's FEASolver).

What REV4/REV5 could NOT do and this solver does:
  * per-member material / section / beta angle / moment-and-torsion RELEASES (static condensation)
  * member DISTRIBUTED loads (partial extents, global / local / projected), POINT loads, TEMPERATURE loads and
    SELF-WEIGHT as consistent fixed-end forces (REV4 only displayed them)
  * rigid floor DIAPHRAGMS enforced by master-slave constraints (REV4 only generated the equations)
  * reactions, member end forces, section forces at stations, deflected shape, global equilibrium check
  * stability / conditioning diagnostics, stale-result tracking
  * optional geometric (tension-stiffening) stiffness for prestressed members (cables, hangers)

FORMULATION (declare in every report): linear-elastic, small-displacement, Euler-Bernoulli beam-columns, 6 DOF/node,
no shear deformation, no warping.  Linear superposition of cases is valid only within these assumptions.

SIGN CONVENTIONS
  end forces / loads are forces ON the member by the nodes, in local axes (u,v,w,rx,ry,rz at i then j)
  N  tension +   Vy = Fy_i + int(qy)   Vz = Fz_i + int(qz)   T = -Mx_i
  Mz sagging + in the local x-y plane (dMz/dx = Vy)   My sagging + in the local x-z plane (dMy/dx = Vz)
  displacements: global ux, uy, uz, rx, ry, rz (right-hand rule)
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from .checks import check_model
from .model3d import (Model3D, Member, LoadCase, NodalLoad, MemberDistributedLoad, MemberPointLoad, TemperatureLoad)

try:                                    # optional: much faster for big bridge models
    import scipy.sparse as _sp
    import scipy.sparse.linalg as _spla
    HAVE_SCIPY = True
except Exception:                       # pragma: no cover
    HAVE_SCIPY = False

FORMULATION = ("3D linear-elastic small-displacement direct-stiffness analysis of space frames (Euler-Bernoulli, "
               "6 DOF/node) with member releases, consistent member loads, rigid diaphragms and optional "
               "geometric (tension-stiffening) stiffness.")
STABILITY_ERR = 1e-10          # scaled lambda_min below this = mechanism
STABILITY_WARN = 1e-6          # scaled lambda_min below this = poor conditioning

_GL5_X, _GL5_W = np.polynomial.legendre.leggauss(5)
_GL4_X, _GL4_W = np.polynomial.legendre.leggauss(4)


class ModelError(Exception):
    pass


# ============================================================================= element formulas
def local_stiffness(E, G, A, Iy, Iz, J, L):
    k = np.zeros((12, 12))
    a = E * A / L
    k[0, 0] = k[6, 6] = a; k[0, 6] = k[6, 0] = -a
    t = G * J / L
    k[3, 3] = k[9, 9] = t; k[3, 9] = k[9, 3] = -t
    # bending in local x-y plane (v, rz) with Iz
    a1, a2, a3, a4 = 12 * E * Iz / L ** 3, 6 * E * Iz / L ** 2, 4 * E * Iz / L, 2 * E * Iz / L
    k[1, 1] = k[7, 7] = a1; k[1, 7] = k[7, 1] = -a1
    k[1, 5] = k[5, 1] = k[1, 11] = k[11, 1] = a2
    k[5, 7] = k[7, 5] = k[7, 11] = k[11, 7] = -a2
    k[5, 5] = k[11, 11] = a3; k[5, 11] = k[11, 5] = a4
    # bending in local x-z plane (w, ry) with Iy
    b1, b2, b3, b4 = 12 * E * Iy / L ** 3, 6 * E * Iy / L ** 2, 4 * E * Iy / L, 2 * E * Iy / L
    k[2, 2] = k[8, 8] = b1; k[2, 8] = k[8, 2] = -b1
    k[2, 4] = k[4, 2] = k[2, 10] = k[10, 2] = -b2
    k[4, 8] = k[8, 4] = k[8, 10] = k[10, 8] = b2
    k[4, 4] = k[10, 10] = b3; k[4, 10] = k[10, 4] = b4
    return k


def geometric_stiffness(N, L):
    """Consistent geometric stiffness for axial force N (tension +): stiffens transverse motion of cables."""
    f = N / L
    k = np.zeros((12, 12))
    for (v, r) in ((1, 5), (2, 4)):                      # (transverse, rotation) pairs in the two planes
        s = 1.0 if v == 1 else -1.0                      # rotation sign convention differs between planes
        vj, rj = v + 6, r + 6
        k[v, v] = k[vj, vj] = 6 / 5 * f; k[v, vj] = k[vj, v] = -6 / 5 * f
        k[v, r] = k[r, v] = k[v, rj] = k[rj, v] = s * L / 10 * f
        k[vj, r] = k[r, vj] = k[vj, rj] = k[rj, vj] = -s * L / 10 * f
        k[r, r] = k[rj, rj] = 2 * L * L / 15 * f; k[r, rj] = k[rj, r] = -L * L / 30 * f
    return k


def point_fixed_end(L, a, Px, Py, Pz):
    """Fixed-end forces (forces by the joints ON the member, local axes) for a point load at distance a."""
    b = L - a
    f = np.zeros(12)
    f[0] = -Px * b / L; f[6] = -Px * a / L
    f[1] = -Py * b * b * (3 * a + b) / L ** 3; f[7] = -Py * a * a * (3 * b + a) / L ** 3
    f[5] = -Py * a * b * b / L ** 2;           f[11] = +Py * a * a * b / L ** 2
    f[2] = -Pz * b * b * (3 * a + b) / L ** 3; f[8] = -Pz * a * a * (3 * b + a) / L ** 3
    f[4] = +Pz * a * b * b / L ** 2;           f[10] = -Pz * a * a * b / L ** 2
    return f


def udl_fixed_end(L, a1, a2, qx, qy, qz):
    """Uniform load on [a1,a2] -> fixed-end forces, by 5-point Gauss integration of the point-load result
    (exact: the integrand is a cubic polynomial in the load position)."""
    h = 0.5 * (a2 - a1)
    c = 0.5 * (a1 + a2)
    f = np.zeros(12)
    for xg, wg in zip(_GL5_X, _GL5_W):
        s = c + h * xg
        f += wg * h * point_fixed_end(L, s, qx, qy, qz)
    return f


def lvl_fixed_end(L, a1, a2, q1, q2):
    """Linearly varying load on [a1,a2] (intensity vector q1 at a1, q2 at a2, local axes) -> fixed-end forces.
    5-point Gauss on the point-load result (cubic in the position) x linear intensity (degree 4): exact."""
    q1, q2 = np.asarray(q1, float), np.asarray(q2, float)
    h, c = 0.5 * (a2 - a1), 0.5 * (a1 + a2)
    f = np.zeros(12)
    for xg, wg in zip(_GL5_X, _GL5_W):
        s = c + h * xg
        q = q1 + (q2 - q1) * (s - a1) / (a2 - a1)
        f += wg * h * point_fixed_end(L, s, q[0], q[1], q[2])
    return f


def _particular_defl_lvl(w1, w2, a1, a2, L, EI, xs):
    """Deflection of a FIXED-FIXED beam under a linearly varying load (w1 at a1 -> w2 at a2); exact with 4-point Gauss
    on each side of the Green's-function kink (integrand degree <= 5)."""
    if w1 == 0.0 and w2 == 0.0:
        return np.zeros_like(xs)
    out = np.zeros_like(xs)
    for k, x in enumerate(xs):
        for lo, hi in ((a1, min(a2, x)), (max(a1, x), a2)):
            if hi > lo:
                h, c = 0.5 * (hi - lo), 0.5 * (hi + lo)
                s = c + h * _GL4_X
                q = w1 + (w2 - w1) * (s - a1) / (a2 - a1)
                out[k] += np.sum(_GL4_W * h * q * _particular_defl_point(1.0, s, L, EI, np.full_like(s, x)))
    return out


def _particular_defl_point(P, a, L, EI, xs):
    """Deflection (along the load direction) of a FIXED-FIXED beam under a point load P at a."""
    b = L - a
    left = P * b * b * xs ** 2 * (3 * a * L - xs * (3 * a + b)) / (6 * EI * L ** 3)
    xr = L - xs
    right = P * a * a * xr ** 2 * (3 * b * L - xr * (3 * b + a)) / (6 * EI * L ** 3)
    return np.where(xs <= a, left, right)


def _particular_defl_udl(q, a1, a2, L, EI, xs):
    if q == 0.0:
        return np.zeros_like(xs)
    if a1 <= 1e-12 * L and a2 >= L * (1 - 1e-12):
        return q * xs ** 2 * (L - xs) ** 2 / (24 * EI)
    out = np.zeros_like(xs)
    for k, x in enumerate(xs):                              # split at x (Green's function kink), exact with 4-pt Gauss
        for lo, hi in ((a1, min(a2, x)), (max(a1, x), a2)):
            if hi > lo:
                h, c = 0.5 * (hi - lo), 0.5 * (hi + lo)
                s = c + h * _GL4_X
                out[k] += np.sum(_GL4_W * h * q * _particular_defl_point(1.0, s, L, EI, np.full_like(s, x)))
    return out


def condense(k, f, rel):
    """Static condensation of released local DOFs: returns (k_c, f_c)."""
    r = [i for i in range(12) if rel[i]]
    if not r:
        return k, f
    fr = [i for i in range(12) if not rel[i]]
    Krr = k[np.ix_(r, r)]
    Kfr = k[np.ix_(fr, r)]
    try:
        X = np.linalg.solve(Krr, np.column_stack([Kfr.T, f[r]]))
    except np.linalg.LinAlgError:
        raise ModelError("member releases leave a rigid-body mode inside the member (e.g. torsion released at both ends "
                         "or every DOF of one plane released).")
    kc, fc = np.zeros((12, 12)), np.zeros(12)
    kc[np.ix_(fr, fr)] = k[np.ix_(fr, fr)] - Kfr @ X[:, :-1]
    fc[fr] = f[fr] - Kfr @ X[:, -1]
    return kc, fc


# ============================================================================= results
@dataclass
class MemberResult:
    id: int
    L: float
    x: np.ndarray
    N: np.ndarray
    Vy: np.ndarray
    Vz: np.ndarray
    T: np.ndarray
    My: np.ndarray
    Mz: np.ndarray
    v: np.ndarray                # local-y deflection along the member [m]
    w: np.ndarray                # local-z deflection
    end_forces: np.ndarray       # 12, local, forces ON the member by the nodes
    u_local: np.ndarray          # 12, local end displacements (released DOFs recovered)

    ARRAYS = ("N", "Vy", "Vz", "T", "My", "Mz", "v", "w", "end_forces", "u_local")

    def peak(self, name):
        a = getattr(self, name)
        i = int(np.argmax(np.abs(a)))
        return float(a[i]), float(self.x[i])


@dataclass
class Result:
    case_id: object
    label: str
    model_revision: int
    node_order: List[int]
    u: np.ndarray                                   # full DOF vector (6 per node, sorted node order)
    disp: Dict[int, np.ndarray]
    reactions: Dict[int, np.ndarray]                # global components at supported nodes
    members: Dict[int, MemberResult]
    equilibrium: dict
    stability: dict
    warnings: List[str]
    notes: List[str]
    geometric: bool = False
    seconds: float = 0.0
    components: Optional[dict] = None               # for combinations: {case_id: factor}

    def is_stale(self, model):
        return model.revision != self.model_revision

    def max_displacement(self):
        d = {n: np.linalg.norm(v[:3]) for n, v in self.disp.items()}
        n = max(d, key=d.get)
        return n, d[n]


def combine(results: Dict[object, Result], factors: Dict[object, float], label="combination") -> Result:
    """Linear superposition  sum(f_i * R_i)  (valid within the linear assumptions)."""
    items = [(results[k], f) for k, f in factors.items() if f != 0.0]
    if not items:
        raise ModelError("combination has no non-zero factors")
    r0 = items[0][0]
    u = sum(f * r.u for r, f in items)
    disp = {n: sum(f * r.disp[n] for r, f in items) for n in r0.disp}
    reac = {n: sum(f * r.reactions[n] for r, f in items) for n in r0.reactions}
    mem = {}
    for mid, m0 in r0.members.items():
        kw = {"id": mid, "L": m0.L, "x": m0.x}
        for a in MemberResult.ARRAYS:
            kw[a] = sum(f * getattr(r.members[mid], a) for r, f in items)
        mem[mid] = MemberResult(**kw)
    eq = {k: sum(f * r.equilibrium.get(k, 0.0) for r, f in items) for k in ("sum_applied", "sum_reactions")}
    warns = sorted({w for r, _ in items for w in r.warnings})
    return Result(case_id=label, label=label, model_revision=r0.model_revision, node_order=r0.node_order, u=u, disp=disp,
                  reactions=reac, members=mem, equilibrium=r0.equilibrium, stability=r0.stability, warnings=warns,
                  notes=r0.notes, geometric=any(r.geometric for r, _ in items), components=dict(factors))


# ============================================================================= assembly helpers
def _dir_vector(direction, coord, R):
    """Unit vector of the load direction in GLOBAL coordinates."""
    if coord == "global":
        return np.eye(3)["XYZ".index(direction.upper())]
    return R["xyz".index(direction.lower())]


def member_load_primitives(model, m: Member, case: LoadCase, R, L, mat, sec):
    """-> (udl list [(a1,a2,qx,qy,qz) local], point list [(a,Px,Py,Pz) local], thermal EA*alpha*dT)"""
    udl, pts, dT, lvl = [], [], 0.0, []
    if case.self_weight_factor:
        q_g = np.array([0.0, -mat.gamma * sec.A * case.self_weight_factor, 0.0])
        q = R @ q_g
        udl.append((0.0, L, q[0], q[1], q[2]))
    for l in case.loads:
        if isinstance(l, MemberDistributedLoad) and l.member == m.id:
            e = _dir_vector(l.direction, l.coord, R)
            w = l.magnitude * l.direction_factor
            if l.projected:
                w *= math.sqrt(max(0.0, 1.0 - float(np.dot(R[0], e)) ** 2))
            q = R @ (w * e)
            if l.magnitude_end is not None and l.magnitude_end != l.magnitude:
                w2 = l.magnitude_end * l.direction_factor
                if l.projected:
                    w2 *= math.sqrt(max(0.0, 1.0 - float(np.dot(R[0], e)) ** 2))
                lvl.append((l.start * L, l.end * L, q, R @ (w2 * e)))
            else:
                udl.append((l.start * L, l.end * L, q[0], q[1], q[2]))
        elif isinstance(l, MemberPointLoad) and l.member == m.id:
            e = _dir_vector(l.direction, l.coord, R)
            P = R @ (l.magnitude * l.direction_factor * e)
            pts.append((l.location * L, P[0], P[1], P[2]))
        elif isinstance(l, TemperatureLoad) and (l.members is None or m.id in l.members):
            alpha = l.alpha if l.alpha is not None else mat.alpha
            dT += mat.E * sec.A * alpha * l.temperature_change
    return udl, pts, dT, lvl


class _Mem:
    __slots__ = ("m", "L", "R", "T", "k_full", "f_full", "k_c", "f_c", "rel", "udl", "pts", "EIy", "EIz", "dofs", "N0", "lvl")


def _diaphragm_map(model, dof0):
    """slave dof -> list of (master dof, coefficient)."""
    rel = {}
    for d in model.diaphragms:
        mp = model.nodes[d.master_node]
        for n in d.constrained_nodes:
            if n == d.master_node:
                continue
            nd = model.nodes[n]
            dx, dz = nd.x - mp.x, nd.z - mp.z
            b, a = dof0[n], dof0[d.master_node]
            rel[b + 0] = [(a + 0, 1.0), (a + 4, dz)]       # ux_s = ux_m + ry_m * dz
            rel[b + 2] = [(a + 2, 1.0), (a + 4, -dx)]      # uz_s = uz_m - ry_m * dx
            rel[b + 4] = [(a + 4, 1.0)]                    # ry_s = ry_m
    return rel


# ============================================================================= main entry point
def station_map(model, n=21):
    """Common stations for every member: n uniform points + both sides of every point load in ANY case.
    Using the same stations for all cases makes combinations / envelopes exact."""
    st = {}
    for mid, m in model.members.items():
        L = model.member_length(m)
        xs = list(np.linspace(0.0, L, n))
        for c in model.cases.values():
            for l in c.loads:
                if isinstance(l, MemberPointLoad) and l.member == mid:
                    a = l.location * L
                    xs += [max(0.0, a - 1e-6 * L), a]
                if isinstance(l, MemberDistributedLoad) and l.member == mid and (l.start > 0 or l.end < 1):
                    xs += [l.start * L, l.end * L]
        st[mid] = np.array(sorted(set(round(x, 12) for x in xs)))
    return st


def analyze(model: Model3D, case, N0=None, stations=None, n_stations=21, deep_check=True, ref_point=(0.0, 0.0, 0.0),
            label=None, return_system=False) -> Result:
    """Solve one load case.  case: LoadCase or case id.  N0: {member id: axial force} for geometric stiffness."""
    t0 = time.perf_counter()
    if not isinstance(case, LoadCase):
        case = model.cases[case]
    if N0 is None and model.prestress:
        N0 = model.prestress                            # tension stiffening of cables / hangers (see bridge_model)
    issues = check_model(model)
    errs = [i for i in issues if i.level == "error"]
    if errs:
        raise ModelError("model check failed:\n  " + "\n  ".join(str(i) for i in errs))
    warnings = [str(i) for i in issues if i.level == "warning"]
    notes = []

    order = sorted(model.nodes)
    dof0 = {n: 6 * k for k, n in enumerate(order)}
    ndof = 6 * len(order)

    # ---- elements
    mems: Dict[int, _Mem] = {}
    rows, cols, vals = [], [], []
    P = np.zeros(ndof)                                   # applied nodal loads (global)
    for l in case.loads:
        if isinstance(l, NodalLoad):
            P[dof0[l.node]:dof0[l.node] + 6] += (l.fx, l.fy, l.fz, l.mx, l.my, l.mz)
    Pfe = np.zeros(ndof)                                 # sum of T^T f_c  (fixed-end part)
    applied_member_resultant = np.zeros(6)               # global force + moment about ref (independent of fixed-end maths)
    abs_acc = np.zeros(2)                                # sum |F|, sum |r x F| (scale for the equilibrium check)
    ref = np.asarray(ref_point, float)
    for m in model.members.values():
        mat, sec = model.materials[m.material], model.sections[m.section]
        L = model.member_length(m)
        Rm = model.member_axes(m)
        k = local_stiffness(mat.E, mat.G, sec.A, sec.Iy, sec.Iz, sec.torsion_J(), L)
        Ng = (N0 or {}).get(m.id)
        if Ng:
            k = k + geometric_stiffness(Ng, L)
        udl, pts, dT, lvl = member_load_primitives(model, m, case, Rm, L, mat, sec)
        f = np.zeros(12)
        for (a1, a2, q1, q2) in lvl:
            f += lvl_fixed_end(L, a1, a2, q1, q2)
        for (a1, a2, qx, qy, qz) in udl:
            f += udl_fixed_end(L, a1, a2, qx, qy, qz)
        for (a, Px, Py, Pz) in pts:
            f += point_fixed_end(L, a, Px, Py, Pz)
        if dT:
            f[0] += dT; f[6] -= dT
        rel = np.array(list(m.release_i) + list(m.release_j), bool)
        if case.initial_state and m.group in model.dead_state_release_groups:
            rel[[4, 5, 10, 11]] = True                    # dead-load state: this member hangs, it does not bend
        if case.initial_state and m.group in model.dead_state_release_torsion_groups:
            rel[9] = True                                 # torsion released at j: no pure-rotation mechanism through the floor beams
        if m.kind == "truss":
            rel[[4, 5, 9, 10, 11]] = True          # axial-only: no bending, no torque (rx_j released => rx_i has no stiffness)
        kc, fc = condense(k, f, rel)
        T = np.zeros((12, 12))
        for b in range(4):
            T[3 * b:3 * b + 3, 3 * b:3 * b + 3] = Rm
        d = _Mem()
        d.m, d.L, d.R, d.T, d.k_full, d.f_full, d.k_c, d.f_c, d.rel = m, L, Rm, T, k, f, kc, fc, rel
        d.udl, d.pts, d.EIy, d.EIz, d.N0 = udl, pts, mat.E * sec.Iy, mat.E * sec.Iz, Ng
        d.lvl = lvl
        d.dofs = np.r_[np.arange(dof0[m.i], dof0[m.i] + 6), np.arange(dof0[m.j], dof0[m.j] + 6)]
        mems[m.id] = d
        kg = T.T @ kc @ T
        rows.append(np.repeat(d.dofs, 12)); cols.append(np.tile(d.dofs, 12)); vals.append(kg.ravel())
        Pfe[d.dofs] += T.T @ fc
        # independent applied-load resultants (global) for the equilibrium check
        pi = model.node_xyz(m.i)
        for (a1, a2, qx, qy, qz) in udl:
            Fg = Rm.T @ (np.array([qx, qy, qz]) * (a2 - a1))
            pos = pi + Rm[0] * 0.5 * (a1 + a2)
            applied_member_resultant[:3] += Fg
            applied_member_resultant[3:] += np.cross(pos - ref, Fg)
            abs_acc += (np.linalg.norm(Fg), np.linalg.norm(np.cross(pos - ref, Fg)))
        for (a, Px, Py, Pz) in pts:
            Fg = Rm.T @ np.array([Px, Py, Pz])
            applied_member_resultant[:3] += Fg
            applied_member_resultant[3:] += np.cross(pi + Rm[0] * a - ref, Fg)
            abs_acc += (np.linalg.norm(Fg), np.linalg.norm(np.cross(pi + Rm[0] * a - ref, Fg)))

    # ---- springs
    spring_dofs = {}
    for s in model.supports.values():
        for k_, kv in enumerate(s.spring):
            if kv:
                rows.append(np.array([dof0[s.node] + k_])); cols.append(np.array([dof0[s.node] + k_])); vals.append(np.array([kv]))
                spring_dofs[dof0[s.node] + k_] = kv
    r_all, c_all, v_all = np.concatenate(rows), np.concatenate(cols), np.concatenate(vals)
    big = ndof > 1500 and HAVE_SCIPY
    if ndof > 6000 and not HAVE_SCIPY:
        raise ModelError(f"{ndof} DOF need scipy (pip install scipy): a dense matrix would not fit in memory.")
    if big:
        K = _sp.coo_matrix((v_all, (r_all, c_all)), shape=(ndof, ndof)).tocsr()
        diag = K.diagonal()
    else:
        K = np.zeros((ndof, ndof))
        np.add.at(K, (r_all, c_all), v_all)
        diag = np.diag(K).copy()

    # ---- constraints: supports, inactive DOFs, diaphragm slaves
    restrained = np.zeros(ndof, bool)
    for s in model.supports.values():
        for k_, r_ in enumerate(s.restraint):
            if r_:
                restrained[dof0[s.node] + k_] = True
    if model.dimension == "2D":                          # plane frame: out-of-plane DOFs do not exist
        for n_ in order:
            for k_ in (2, 3, 4):                         # UZ, RX, RY
                restrained[dof0[n_] + k_] = True
    scale = diag.max() if diag.size else 1.0
    inactive = (diag <= 1e-14 * scale) & ~restrained
    connected = {m_.i for m_ in model.members.values()} | {m_.j for m_ in model.members.values()}
    for dof in np.nonzero(inactive)[0]:
        # only ROTATIONS at pin-type joints (and DOFs of isolated nodes) may be dropped; a translation with no
        # stiffness at a connected node is a MECHANISM and must stay in the system so it is reported as unstable.
        if dof in spring_dofs or (order[dof // 6] in connected and dof % 6 < 3):
            inactive[dof] = False
    slave_map = _diaphragm_map(model, dof0)
    dn_ = ("UX", "UY", "UZ", "RX", "RY", "RZ")
    for l in model.links:                                # equal-DOF links (bearings, wind shoes)
        for d_ in l.dofs:
            slave_map[dof0[l.slave] + dn_.index(d_)] = [(dof0[l.master] + dn_.index(d_), 1.0)]
    master_dofs = {m_ for lst in slave_map.values() for (m_, _) in lst}
    for md in master_dofs:
        inactive[md] = False
    n_inactive = int(inactive.sum())
    slaves = np.zeros(ndof, bool)
    for s_ in slave_map:
        slaves[s_] = True
    if n_inactive:
        notes.append(f"{n_inactive} DOF with no stiffness (e.g. rotations at pin-only joints) were eliminated.")
    indep = ~(restrained | inactive | slaves)
    ind_idx = np.nonzero(indep)[0]
    pos_ind = -np.ones(ndof, int)
    pos_ind[ind_idx] = np.arange(len(ind_idx))
    nfree = len(ind_idx)
    # C maps independent DOF -> full DOF vector
    cr, cc, cv = [ind_idx], [np.arange(len(ind_idx))], [np.ones(len(ind_idx))]
    for s_, lst in slave_map.items():
        for (mdof, coef) in lst:
            if pos_ind[mdof] < 0:
                continue                                  # master DOF restrained -> contributes zero
            cr.append(np.array([s_])); cc.append(np.array([pos_ind[mdof]])); cv.append(np.array([coef]))
    cr, cc, cv = np.concatenate(cr), np.concatenate(cc), np.concatenate(cv)
    if nfree == 0:
        C = np.zeros((ndof, 0)); Kr = np.zeros((0, 0)); big = False
    elif big:
        C = _sp.coo_matrix((cv, (cr, cc)), shape=(ndof, nfree)).tocsr()
        Kr = (C.T @ K @ C).tocsr()
    else:
        C = np.zeros((ndof, nfree))
        np.add.at(C, (cr, cc), cv)
        Kr = C.T @ K @ C
    Peff = P - Pfe
    bad = np.nonzero(inactive & (np.abs(Peff) > 1e-9))[0]
    if len(bad):
        d_ = bad[0]
        raise ModelError(f"load applied to a DOF with no stiffness (node {order[d_ // 6]}, "
                         f"{('UX','UY','UZ','RX','RY','RZ')[d_ % 6]}): hinge / isolated node = mechanism.")
    Fr = C.T @ Peff
    if return_system:                                     # used by dynamics.py: K, the DOF reduction and the element data, no solve
        return dict(K=K, Kr=Kr, C=C, ind_idx=ind_idx, order=order, dof0=dof0, ndof=ndof, mems=mems, restrained=restrained,
                    inactive=inactive, slaves=slaves, big=big, N0=N0, warnings=warnings, notes=notes)

    # ---- stability / conditioning (on the Jacobi-scaled matrix)
    stab = {"n_dof": ndof, "n_free": len(ind_idx), "lambda_min": None, "lambda_max": None, "cond": None, "zero_modes": 0}
    dk = ((Kr.diagonal() if big else np.diag(Kr)).copy()) if nfree else np.ones(0)
    dk[dk <= 0] = 1.0
    Dm = 1.0 / np.sqrt(dk)
    if deep_check and nfree:
        try:
            if big:
                Ks = _sp.diags(Dm) @ Kr @ _sp.diags(Dm)
                lam_max = _spla.eigsh(Ks, k=1, which="LA", return_eigenvectors=False)[0]
                lam_min = _spla.eigsh(Ks, k=1, sigma=-1e-9, which="LM", return_eigenvectors=False)[0]
                stab.update(lambda_min=float(lam_min), lambda_max=float(lam_max), cond=float(lam_max / max(lam_min, 1e-300)))
            elif len(ind_idx) > 1500:                    # big dense model: Cholesky + power iterations (no full eigen-solve)
                Ks = Kr * Dm[:, None] * Dm[None, :]
                try:
                    np.linalg.cholesky(Ks)
                except np.linalg.LinAlgError:
                    raise ModelError("UNSTABLE / singular model: the stiffness matrix is not positive definite "
                                     "(mechanism, missing supports or releases). Run a smaller sub-model to localise it.")
                Kinv = np.linalg.inv(Ks)
                v_ = np.ones(len(ind_idx)); lam_max = lam_inv = 1.0
                for _ in range(60):
                    v_ = Ks @ v_; lam_max = np.linalg.norm(v_); v_ /= lam_max
                v_ = np.ones(len(ind_idx))
                for _ in range(60):
                    v_ = Kinv @ v_; lam_inv = np.linalg.norm(v_); v_ /= lam_inv
                stab.update(lambda_min=float(1.0 / lam_inv), lambda_max=float(lam_max), cond=float(lam_max * lam_inv))
                del Kinv
            else:
                Ks = Kr * Dm[:, None] * Dm[None, :]
                w, V = np.linalg.eigh(Ks)
                stab.update(lambda_min=float(w[0]), lambda_max=float(w[-1]), cond=float(w[-1] / max(w[0], 1e-300)),
                            zero_modes=int((w < STABILITY_ERR * w[-1]).sum()))
                if stab["zero_modes"]:
                    vec = np.abs(V[:, :stab["zero_modes"]]).max(axis=1) * Dm
                    top = np.argsort(-vec)[:6]
                    sus = []
                    for t in top:
                        full = ind_idx[t]
                        sus.append(f"node {order[full // 6]} {('UX','UY','UZ','RX','RY','RZ')[full % 6]}")
                    raise ModelError(f"UNSTABLE / singular model: {stab['zero_modes']} mechanism mode(s) "
                                     f"(scaled lambda_min={w[0]:.2e}). Most affected DOFs: {', '.join(sus)}. "
                                     f"Check supports, releases and member connectivity.")
            if stab["lambda_min"] is not None and stab["lambda_min"] < STABILITY_ERR * stab["lambda_max"]:
                raise ModelError(f"UNSTABLE / singular model (scaled lambda_min={stab['lambda_min']:.2e}).")
            if stab["lambda_min"] is not None and stab["lambda_min"] < STABILITY_WARN * stab["lambda_max"]:
                warnings.append(f"POOR_CONDITIONING: scaled condition number {stab['cond']:.2e}; results may lose accuracy.")
        except np.linalg.LinAlgError as e:               # pragma: no cover
            raise ModelError(f"stability check failed: {e}")
        except RuntimeError as e:                        # sparse factorisation of a singular matrix
            raise ModelError(f"UNSTABLE / singular model (sparse factorisation failed: {e})")

    # ---- solve
    try:
        if nfree == 0:
            ur = np.zeros(0)
        elif big:
            ur = _spla.spsolve(Kr.tocsc(), Fr)
        else:
            ur = np.linalg.solve(Kr, Fr)
    except np.linalg.LinAlgError:
        raise ModelError("stiffness matrix is singular (mechanism).")
    if not np.all(np.isfinite(ur)):
        raise ModelError("solution contains NaN/Inf (singular system).")
    u = C @ ur
    # solution accuracy (residual)
    res = np.linalg.norm(Kr @ ur - Fr) / max(1e-300, np.linalg.norm(Fr)) if nfree else 0.0
    stab["relative_residual"] = float(res)
    if res > 1e-8:
        warnings.append(f"SOLVE_ACCURACY: relative residual {res:.2e} is larger than 1e-8 (ill-conditioned model).")

    # ---- member results
    sts = stations or {}
    mres = {}
    Fg_total = np.zeros(ndof)
    for mid, d in mems.items():
        ug = u[d.dofs]
        ul = d.T @ ug
        rel = d.rel
        if rel.any():
            r = np.nonzero(rel)[0]
            fr_ = np.nonzero(~rel)[0]
            ul[r] = -np.linalg.solve(d.k_full[np.ix_(r, r)], d.k_full[np.ix_(r, fr_)] @ ul[fr_] + d.f_full[r])
        F = d.k_full @ ul + d.f_full
        Fg_total[d.dofs] += d.T.T @ F
        xs = np.asarray(sts.get(mid, np.linspace(0.0, d.L, n_stations)))
        mres[mid] = _member_result(d, F, ul, xs)
    if case.initial_state:                                # geometry IS the dead-load shape: no movement relative to it
        notes.append("Initial (dead-load) state: displacements are reported as zero; forces are the dead-load forces "
                     f"with bending of {model.dead_state_release_groups or 'no group'} released.")
        u = np.zeros_like(u)
        for mr_ in mres.values():
            mr_.v[:] = 0.0; mr_.w[:] = 0.0
    Rvec = Fg_total - P
    reactions = {}
    for nid in model.supports:
        reactions[nid] = Rvec[dof0[nid]:dof0[nid] + 6].copy()
    disp = {n: u[dof0[n]:dof0[n] + 6].copy() for n in order}

    # ---- large-displacement warning (linear theory)
    xyz = np.array([[n.x, n.y, n.z] for n in model.nodes.values()])
    size = float(np.linalg.norm(xyz.max(axis=0) - xyz.min(axis=0))) or 1.0
    umax = max((float(np.linalg.norm(v[:3])) for v in disp.values()), default=0.0)
    if umax > 0.01 * size and not case.initial_state:
        warnings.append(f"LARGE_DISPLACEMENT: max displacement {umax:.3g} m is {100 * umax / size:.1f}% of the model size "
                        f"(> 1%): linear small-displacement results are NOT reliable for this case.")
    # ---- equilibrium check: applied loads + reactions = 0 (force and moment about ref_point)
    sumF = np.zeros(3); sumM = np.zeros(3)
    for l in case.loads:
        if isinstance(l, NodalLoad):
            F = np.array([l.fx, l.fy, l.fz]); Mo = np.array([l.mx, l.my, l.mz])
            sumF += F; sumM += Mo + np.cross(model.node_xyz(l.node) - ref, F)
            abs_acc += (np.linalg.norm(F), np.linalg.norm(Mo) + np.linalg.norm(np.cross(model.node_xyz(l.node) - ref, F)))
    sumF += applied_member_resultant[:3]; sumM += applied_member_resultant[3:]
    RF = np.zeros(3); RM = np.zeros(3)
    abs_r = np.zeros(2)
    for nid, rv in reactions.items():
        RF += rv[:3]; RM += rv[3:] + np.cross(model.node_xyz(nid) - ref, rv[:3])
        abs_r += (np.linalg.norm(rv[:3]), np.linalg.norm(rv[3:]) + np.linalg.norm(np.cross(model.node_xyz(nid) - ref, rv[:3])))
    resid_F = sumF + RF
    resid_M = sumM + RM
    free_resid = np.abs((Rvec)[indep]).max() if indep.any() else 0.0
    scaleF = max(1.0, abs_acc[0], abs_r[0])              # scale = sum of |load| magnitudes (net sums may cancel by symmetry)
    scaleM = max(1.0, abs_acc[1], abs_r[1])
    eq = {"applied_force": sumF, "applied_moment": sumM, "reaction_force": RF, "reaction_moment": RM,
          "residual_force": resid_F, "residual_moment": resid_M, "free_dof_residual": float(free_resid),
          "relative_force": float(np.abs(resid_F).max() / scaleF), "relative_moment": float(np.abs(resid_M).max() / scaleM),
          "reference_point": ref.tolist(), "sum_applied": float(np.abs(sumF).sum()), "sum_reactions": float(np.abs(RF).sum())}
    tol_eq = (1e-4 + 5.0 * umax / size) if N0 else 1e-8   # with geometric stiffness equilibrium holds in the DEFORMED configuration
    if eq["relative_force"] > tol_eq or eq["relative_moment"] > tol_eq:
        warnings.append(f"EQUILIBRIUM: global residual {eq['relative_force']:.1e} (force) / {eq['relative_moment']:.1e} (moment).")
    if N0:
        notes.append("Geometric stiffness active: N0 only adds tension-stiffening to the stiffness matrix. Reported member forces "
                     "are those produced by this load case (N0 itself is not added).")
    return Result(case_id=case.id, label=label or case.name, model_revision=model.revision, node_order=order, u=u, disp=disp,
                  reactions=reactions, members=mres, equilibrium=eq, stability=stab, warnings=warnings, notes=notes,
                  geometric=bool(N0), seconds=time.perf_counter() - t0)


def result_from_displacements(model: Model3D, system: dict, u, label, n_stations=21, case_id=None, stations=None) -> Result:
    """Member forces, diagrams, deflections and reactions for a GIVEN full displacement vector (no applied loads):
    used for mode shapes and the unit modal responses of the response-spectrum analysis."""
    mems, dof0, order = system["mems"], system["dof0"], system["order"]
    u = np.asarray(u, float)
    sts = stations or {}
    mres, Fg_total = {}, np.zeros(system["ndof"])
    for mid, d in mems.items():
        ul = d.T @ u[d.dofs]
        rel = d.rel
        if rel.any():
            r = np.nonzero(rel)[0]
            fr_ = np.nonzero(~rel)[0]
            ul[r] = -np.linalg.solve(d.k_full[np.ix_(r, r)], d.k_full[np.ix_(r, fr_)] @ ul[fr_])
        F = d.k_full @ ul
        Fg_total[d.dofs] += d.T.T @ F
        xs = np.asarray(sts.get(mid, np.linspace(0.0, d.L, n_stations)))
        mres[mid] = _member_result(d, F, ul, xs)
    rs = system["restrained"]                         # only RESTRAINED components are reactions (free components carry the inertial forces)
    reactions = {nid: np.where(rs[dof0[nid]:dof0[nid] + 6], Fg_total[dof0[nid]:dof0[nid] + 6], 0.0) for nid in model.supports}
    disp = {n: u[dof0[n]:dof0[n] + 6].copy() for n in order}
    return Result(case_id=case_id if case_id is not None else label, label=label, model_revision=model.revision, node_order=order, u=u,
                  disp=disp, reactions=reactions, members=mres, equilibrium={"sum_applied": 0.0, "sum_reactions": 0.0, "relative_force": 0.0, "relative_moment": 0.0}, stability={},
                  warnings=[], notes=["Modal / dynamic result: values are modal peaks (no applied static load)."], geometric=bool(system.get("N0")))


def _member_result(d: _Mem, F, ul, xs) -> MemberResult:
    L = d.L
    N = -(F[0] + 0 * xs)
    Vy = F[1] + 0 * xs
    Vz = F[2] + 0 * xs
    Mz = -F[5] + xs * F[1]
    My = F[4] + xs * F[2]
    T = -F[3] + 0 * xs
    v = np.zeros_like(xs); w = np.zeros_like(xs)
    for (a1, a2, qx, qy, qz) in d.udl:
        cover = np.clip(xs - a1, 0.0, a2 - a1)
        s2 = np.minimum(xs, a2)
        mom = np.where(xs > a1, ((xs - a1) ** 2 - (xs - s2) ** 2) / 2.0, 0.0)
        N -= qx * cover
        Vy += qy * cover; Vz += qz * cover
        Mz += qy * mom; My += qz * mom
        v += _particular_defl_udl(qy, a1, a2, L, d.EIz, xs)
        w += _particular_defl_udl(qz, a1, a2, L, d.EIy, xs)
    for (a1, a2, q1, q2) in d.lvl:                        # linearly varying loads: exact polynomial integrals
        ln = a2 - a1
        dd = np.maximum(xs - a1, 0.0)
        cc = np.clip(xs - a1, 0.0, ln)
        for comp in range(3):
            w1, w2 = q1[comp], q2[comp]
            g = (w2 - w1) / ln
            I0 = w1 * cc + g * cc ** 2 / 2.0
            I1 = w1 * (dd * cc - cc ** 2 / 2.0) + g * (dd * cc ** 2 / 2.0 - cc ** 3 / 3.0)
            if comp == 0:
                N -= I0
            elif comp == 1:
                Vy += I0; Mz += I1
                v += _particular_defl_lvl(w1, w2, a1, a2, L, d.EIz, xs)
            else:
                Vz += I0; My += I1
                w += _particular_defl_lvl(w1, w2, a1, a2, L, d.EIy, xs)
    for (a, Px, Py, Pz) in d.pts:
        mask = xs >= a - 1e-12 * L
        N -= Px * mask
        Vy += Py * mask; Vz += Pz * mask
        Mz += Py * np.where(mask, xs - a, 0.0)
        My += Pz * np.where(mask, xs - a, 0.0)
        v += _particular_defl_point(Py, a, L, d.EIz, xs)
        w += _particular_defl_point(Pz, a, L, d.EIy, xs)
    xi = xs / L
    N1, N3 = 1 - 3 * xi ** 2 + 2 * xi ** 3, 3 * xi ** 2 - 2 * xi ** 3
    N2, N4 = L * (xi - 2 * xi ** 2 + xi ** 3), L * (-xi ** 2 + xi ** 3)
    v += N1 * ul[1] + N2 * ul[5] + N3 * ul[7] + N4 * ul[11]
    w += N1 * ul[2] - N2 * ul[4] + N3 * ul[8] - N4 * ul[10]
    return MemberResult(id=d.m.id, L=L, x=xs, N=N, Vy=Vy, Vz=Vz, T=T, My=My, Mz=Mz, v=v, w=w,
                        end_forces=F.copy(), u_local=ul.copy())
