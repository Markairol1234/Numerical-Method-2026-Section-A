"""Modal analysis and response-spectrum analysis (CQC) on the SAME stiffness model as the static solver.

What is calculated (and the assumptions - state them in the report):
  MASS      lumped translational masses at the nodes (UX = UY = UZ = m, no rotational inertia), m = W/g with W from
            (a) the self-weight of the members and/or (b) selected load cases x a factor (the vertical -Y part of nodal loads
            and member loads, each member load split to its end nodes by its centroid) - the same idea as the instructor's
            'Mass from load cases SDL x 1'.
  STIFFNESS the static stiffness matrix of the model INCLUDING the geometric (tension-stiffening) part of the dead-load state
            (cables / hangers), supports, rigid diaphragms and links; deck bending is NOT released (service state).
  MODES     K x = w^2 M x.  Massless DOFs (rotations) are eliminated by exact static (Guyan) condensation, which is exact when
            their mass is zero; mode shapes are mass-normalised (phi' M phi = 1) and the rotations are recovered.
  PARTICIPATION  Gamma = phi' M r, effective modal mass = Gamma^2; ratios refer to the total UNRESTRAINED mass in that direction.
  SPECTRUM  parametric design spectrum of the UBC-97 type that NSCP 2015 sec. 208 is based on (Ca, Cv from nscp2015.py):
            Sa/g = Ca + 1.5 Ca T/T0 (T<=T0), 2.5 Ca (T0<=T<=Ts), Cv/T (T>Ts), Ts = Cv/(2.5 Ca), T0 = 0.2 Ts.
            *** UNVERIFIED against the instructor-approved NSCP 2015 copy (see nscp2015.CODE_REGISTER) ***
  RSA       peak modal displacement q_i = Gamma_i A_i / w_i^2 with A_i = Sa(T_i) g I/R x scale; member forces, reactions and
            diagrams of every mode are combined with CQC (equal damping, default 5 %).  CQC gives MAGNITUDES: the cases are
            created as '+' and '-' alternatives so that combinations (1.2D + 1.0E ...) envelope both signs.
  NOT included: orthogonal-direction (100 % + 30 %) combination, accidental torsion, P-delta, soil-structure interaction, scaling to a
            static base shear unless 'target_base_shear' is given.  Bridge-specific seismic provisions are NOT in NSCP.
UNITS: m, kN, kPa, s;  mass in t (= kN s2/m).
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

try:
    import scipy.linalg as _sla
    import scipy.sparse as _sp
    import scipy.sparse.linalg as _spla
    HAVE_SCIPY = True
except ImportError:                                           # pragma: no cover
    HAVE_SCIPY = False

from .model3d import LoadCase, NodalLoad
from .solver3d import (analyze, result_from_displacements, member_load_primitives, ModelError, station_map, Result, MemberResult)
from . import nscp2015 as N

G = 9.80665
DIRS = {"X": 0, "Y": 1, "Z": 2}


# ============================================================================= mass
def default_mass_source(model):
    """Dead (D) and superimposed-dead (SDL) cases x 1.0; the member self-weight is added separately only if no selected case already has it."""
    cases = {c.id: 1.0 for c in model.cases.values() if c.category in ("D", "SDL") and c.enabled and not c.spectrum}
    return {"cases": cases, "self_weight": not any(model.cases[i].self_weight_factor for i in cases)}


def lumped_masses(model, source=None):
    """-> (mass {node: t}, description string)."""
    source = source or default_mass_source(model)
    mass = {n: 0.0 for n in model.nodes}
    parts = []
    if source.get("self_weight"):
        for m in model.members.values():
            W = model.materials[m.material].gamma * model.sections[m.section].A * model.member_length(m)
            mass[m.i] += W / 2.0 / G
            mass[m.j] += W / 2.0 / G
        parts.append("self-weight x1")
    for cid, f in source.get("cases", {}).items():
        case = model.cases.get(cid)
        if case is None or not f:
            continue
        parts.append(f"{case.name} x{f:g}")
        for l in case.loads:
            if isinstance(l, NodalLoad) and l.fy < 0:
                mass[l.node] += -l.fy * f / G
        if not (case.self_weight_factor or any(l.kind in ("udl", "point") for l in case.loads)):
            continue
        for m in model.members.values():
            mat, sec = model.materials[m.material], model.sections[m.section]
            L, Rm = model.member_length(m), model.member_axes(m)
            udl, pts, dT, lvl = member_load_primitives(model, m, case, Rm, L, mat, sec)
            items = []                                              # (total vertical downward force, centroid position)
            for a1, a2, qx, qy, qz in udl:
                items.append((-float((Rm.T @ np.array([qx, qy, qz]))[1]) * (a2 - a1), 0.5 * (a1 + a2)))
            for a, Px, Py, Pz in pts:
                items.append((-float((Rm.T @ np.array([Px, Py, Pz]))[1]), a))
            for a1, a2, q1, q2 in lvl:
                y1, y2 = float((Rm.T @ np.asarray(q1))[1]), float((Rm.T @ np.asarray(q2))[1])
                tot = -(y1 + y2) / 2.0 * (a2 - a1)
                c = a1 + (a2 - a1) * (y1 + 2 * y2) / (3.0 * (y1 + y2)) if abs(y1 + y2) > 1e-300 else 0.5 * (a1 + a2)
                items.append((tot, c))
            for tot, c in items:
                tot *= f
                if tot > 0:                                         # upward loads carry no mass
                    sh = min(max(c / L, 0.0), 1.0)
                    mass[m.i] += tot * (1.0 - sh) / G
                    mass[m.j] += tot * sh / G
    return mass, " + ".join(parts) if parts else "none"


# ============================================================================= spectrum
@dataclass
class SpectrumInput:
    Z: float = 0.4
    soil: str = "SD"
    Na: float = 1.0
    Nv: float = 1.0
    I: float = 1.0
    R: float = 1.0                                  # 1.0 = elastic (unscaled) response; >1 divides the spectrum by R/I
    damping: float = 0.05
    scale: float = 1.0
    target_base_shear: Optional[float] = None       # kN: if the CQC base shear is smaller, scale the direction UP to this value

    def coefficients(self):
        return N.seismic_Ca_Cv(N.SeismicInput(Z=self.Z, soil=self.soil, Na=self.Na, Nv=self.Nv))

    def to_dict(self):
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: v for k, v in (d or {}).items() if k in cls.__dataclass_fields__})


def design_spectrum(T, Ca, Cv):
    """Sa/g of the parametric design spectrum (UBC-97 type; UNVERIFIED against NSCP 2015)."""
    Ts = Cv / (2.5 * Ca)
    T0 = 0.2 * Ts
    if T <= T0:
        return Ca + (2.5 * Ca - Ca) * T / T0
    if T <= Ts:
        return 2.5 * Ca
    return Cv / T


def cqc_matrix(omega, zeta=0.05):
    """CQC correlation coefficients (Der Kiureghian), equal damping."""
    w = np.asarray(omega, float)
    beta = w[None, :] / w[:, None]
    return 8.0 * zeta ** 2 * (1.0 + beta) * beta ** 1.5 / ((1.0 - beta ** 2) ** 2 + 4.0 * zeta ** 2 * beta * (1.0 + beta) ** 2)


# ============================================================================= modal analysis
@dataclass
class ModalResult:
    omega: np.ndarray
    freq: np.ndarray
    period: np.ndarray
    phi: np.ndarray                                  # (n_modes, ndof) full DOF vectors, mass-normalised
    gamma: Dict[str, np.ndarray]
    eff_mass: Dict[str, np.ndarray]
    ratio: Dict[str, np.ndarray]
    cum_ratio: Dict[str, np.ndarray]
    total_mass: Dict[str, float]
    mass_total: float
    n_mass_nodes: int
    mass_description: str
    mass_source: dict
    model_revision: int
    order: list
    seconds: float = 0.0
    notes: List[str] = field(default_factory=list)

    @property
    def n_modes(self):
        return len(self.omega)


def modal_analysis(model, n_modes=30, mass_source=None, N0=None, dense_limit=4000):
    t0 = time.perf_counter()
    source = mass_source or default_mass_source(model)
    system = analyze(model, LoadCase(0, "modal", "D", loads=[]), N0=N0, return_system=True)
    mass, desc = lumped_masses(model, source)
    order, dof0, ndof = system["order"], system["dof0"], system["ndof"]
    M = np.zeros(ndof)
    for n, m in mass.items():
        M[dof0[n]:dof0[n] + 3] = m
    if M.sum() <= 0:
        raise ModelError("modal analysis needs mass: the mass source has no weight (select a dead-load case or switch on the self-weight).")
    C, Kr, big = system["C"], system["Kr"], system["big"]
    Mr = (C.T @ _sp.diags(M) @ C).toarray() if big else C.T @ (M[:, None] * C)
    Kd = Kr.toarray() if big else np.asarray(Kr)
    nfree = Kd.shape[0]
    md = np.diag(Mr)
    a = np.nonzero(md > 1e-12 * md.max())[0]
    b = np.nonzero(md <= 1e-12 * md.max())[0]
    nm = int(min(max(1, n_modes), len(a)))
    notes = []
    if nfree <= dense_limit or not HAVE_SCIPY:                      # exact condensation + dense generalised eigen-solve
        Kaa = Kd[np.ix_(a, a)]
        X = None
        if len(b):
            try:
                X = np.linalg.solve(Kd[np.ix_(b, b)], Kd[np.ix_(b, a)])
            except np.linalg.LinAlgError:
                raise ModelError("UNSTABLE / singular model: the massless (rotational) DOFs have no stiffness - modal analysis impossible.")
            Kaa = Kaa - Kd[np.ix_(a, b)] @ X
        Maa = Mr[np.ix_(a, a)]
        try:
            if HAVE_SCIPY:
                w2, V = _sla.eigh(Kaa, Maa, subset_by_index=[0, nm - 1])
            else:
                Lc = np.linalg.cholesky(Maa)
                Li = np.linalg.inv(Lc)
                w2, V = np.linalg.eigh(Li @ Kaa @ Li.T)
                V = Li.T @ V
                w2, V = w2[:nm], V[:, :nm]
        except np.linalg.LinAlgError as e:
            raise ModelError(f"modal eigen-solution failed ({e}): the stiffness or mass matrix is not positive definite.")
        Xr = np.zeros((nfree, nm))
        Xr[a, :] = V
        if X is not None:
            Xr[b, :] = -X @ V
    else:                                                           # large model: sparse shift-invert (needs M positive SEMI-definite)
        w2, Xr = _spla.eigsh(_sp.csc_matrix(Kd), k=nm, M=_sp.csc_matrix(Mr), sigma=0.0, which="LM")
        idx = np.argsort(w2)
        w2, Xr = w2[idx], Xr[:, idx]
        notes.append("sparse shift-invert eigen-solver used")
    if not np.all(np.isfinite(w2)) or w2[0] <= 1e-9 * max(w2[-1], 1e-300):
        raise ModelError("UNSTABLE model: a zero or negative eigenvalue was found (mechanism / rigid-body mode). Check supports and releases.")
    U = (C @ Xr).T if not big else np.asarray((C @ _sp.csr_matrix(Xr)).todense()).T
    for k in range(nm):                                             # sign convention: largest component positive
        j = int(np.argmax(np.abs(U[k])))
        if U[k, j] < 0:
            U[k] = -U[k]
    omega = np.sqrt(w2)
    restrained = system["restrained"]
    gamma, eff, ratio, cum, tot = {}, {}, {}, {}, {}
    for d, i0 in DIRS.items():
        mk = M[i0::6]
        gamma[d] = (U[:, i0::6] * mk[None, :]).sum(axis=1)
        tot[d] = float(mk[~restrained[i0::6]].sum())
        eff[d] = gamma[d] ** 2
        ratio[d] = eff[d] / tot[d] if tot[d] > 0 else np.zeros(nm)
        cum[d] = np.cumsum(ratio[d])
    n_mass = int(sum(1 for v in mass.values() if v > 0))
    return ModalResult(omega=omega, freq=omega / (2 * math.pi), period=2 * math.pi / omega, phi=U, gamma=gamma, eff_mass=eff, ratio=ratio,
                       cum_ratio=cum, total_mass=tot, mass_total=float(sum(mass.values())), n_mass_nodes=n_mass, mass_description=desc,
                       mass_source=source, model_revision=model.revision, order=order, seconds=time.perf_counter() - t0, notes=notes)


def mode_system(model, N0=None):
    """Element data for converting a mode shape (displacement vector) into member results."""
    return analyze(model, LoadCase(0, "modal", "D", loads=[]), N0=N0, return_system=True)


def mode_result(model, modal: ModalResult, k, system=None, stations=None):
    """Result object (displacements, member forces, diagrams) of mode k (1-based), unit generalised mass amplitude."""
    system = system or mode_system(model)
    return result_from_displacements(model, system, modal.phi[k - 1], f"Mode {k}: T = {modal.period[k - 1]:.4f} s, f = {modal.freq[k - 1]:.4f} Hz",
                                     case_id=f"mode:{k}", stations=stations)


# ============================================================================= response spectrum (CQC)
def _cqc(arrs, amps, rho):
    S = np.stack([np.asarray(a) * q for a, q in zip(arrs, amps)])
    n = S.shape[0]
    flat = S.reshape(n, -1)
    R2 = np.einsum("ik,ij,jk->k", flat, rho, flat)
    return np.sqrt(np.maximum(R2, 0.0)).reshape(S.shape[1:])


@dataclass
class RSAInfo:
    direction: str
    n_modes: int
    mass_ratio: float                    # cumulative effective-mass ratio of the modes used
    base_shear: float                    # CQC, after scaling [kN]
    base_shear_unscaled: float
    scale_factor: float
    modal_base_shear: np.ndarray
    modal_amplitude: np.ndarray
    modal_accel: np.ndarray              # m/s2


def response_spectrum(model, modal: ModalResult, spec: SpectrumInput, directions=("X", "Y", "Z"), system=None, stations=None, n_stations=21):
    """-> ({(direction, sign): Result}, {direction: RSAInfo}).  Results hold the CQC MAGNITUDES (sign +1) or their negative (sign -1)."""
    system = system or mode_system(model)
    stations = stations or station_map(model, n_stations)
    Ca, Cv = spec.coefficients()
    rho = cqc_matrix(modal.omega, spec.damping)
    unit = [mode_result(model, modal, k + 1, system, stations) for k in range(modal.n_modes)]
    out, info = {}, {}
    for d in directions:
        g = modal.gamma[d]
        A = np.array([design_spectrum(T, Ca, Cv) * G * spec.I / spec.R * spec.scale for T in modal.period])      # m/s2
        q = g * A / modal.omega ** 2                                    # peak modal amplitudes
        Vm = g ** 2 * A                                                 # modal base shears [kN]
        V0 = float(math.sqrt(max(Vm @ rho @ Vm, 0.0)))
        f = 1.0
        if spec.target_base_shear and 0 < V0 < spec.target_base_shear:
            f = spec.target_base_shear / V0
        amps = q * f
        u = _cqc([r.u for r in unit], amps, rho)
        reac = {nid: _cqc([r.reactions[nid] for r in unit], amps, rho) for nid in unit[0].reactions}
        mem = {}
        for mid, m0 in unit[0].members.items():
            kw = {"id": mid, "L": m0.L, "x": m0.x}
            for arr in MemberResult.ARRAYS:
                kw[arr] = _cqc([r.members[mid].__dict__[arr] if hasattr(r.members[mid], "__dict__") else getattr(r.members[mid], arr) for r in unit], amps, rho)
            mem[mid] = MemberResult(**kw)
        info[d] = RSAInfo(d, modal.n_modes, float(modal.cum_ratio[d][-1]), V0 * f, V0, f, Vm, q, A)
        for sign in (1, -1):
            sgn = float(sign)
            disp = {n: sgn * u[modal.order.index(n) * 6:modal.order.index(n) * 6 + 6] for n in modal.order} if False else \
                   {n: sgn * u[6 * k:6 * k + 6] for k, n in enumerate(modal.order)}
            mm = {}
            for mid, mr in mem.items():
                mm[mid] = MemberResult(**{**{"id": mr.id, "L": mr.L, "x": mr.x}, **{a: sgn * getattr(mr, a) for a in MemberResult.ARRAYS}})
            lab = f"RS{d} ({'+' if sign > 0 else '-'})"
            out[(d, sign)] = Result(case_id=lab, label=lab, model_revision=model.revision, node_order=modal.order, u=sgn * u, disp=disp,
                                    reactions={n: sgn * v for n, v in reac.items()}, members=mm, equilibrium={"sum_applied": 0.0, "sum_reactions": 0.0, "relative_force": 0.0, "relative_moment": 0.0},
                                    stability={}, warnings=[], notes=[f"Response spectrum {d}: CQC of {modal.n_modes} modes, damping {spec.damping:.0%}; magnitudes with +/- alternatives."])
    return out, info
