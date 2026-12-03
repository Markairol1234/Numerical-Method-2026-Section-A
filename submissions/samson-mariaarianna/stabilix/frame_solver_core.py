"""Path B, Stage 2: local 12x12 Euler-Bernoulli 3D frame element stiffness (independent).

Scope: the element stiffness matrix in LOCAL member axes only. There is no
local/global rotation, no system matrix, no boundary conditions, no member loads, no
end releases and no analysis here; those belong to later stages.

Derivation (full text: Project-Knowledge/03-Structural-Calculations/
STAGE2_ELEMENT_STIFFNESS_DERIVATION.md). Written independently from the strain energy
U = 1/2 d^T k d with k = integral_0^L B^T D B dx; no existing stiffness code was used.

DOF order (indices 0..11), node i at x = 0, node j at x = L:
    [u_i, v_i, w_i, theta_x_i, theta_y_i, theta_z_i,
     u_j, v_j, w_j, theta_x_j, theta_y_j, theta_z_j]
Right-hand rotations about the Stage 1 local axes, so theta_z = +dv/dx and
theta_y = -dw/dx.

Assumptions: prismatic, linear elastic, small displacements, no shear deformation,
Saint-Venant torsion without warping, doubly symmetric section (shear centre at the
centroid), so the four actions below are uncoupled.

- Axial, DOFs (0, 6): u linear, B = [-1, 1]/L, k = EA/L [[1, -1], [-1, 1]].
- Torsion, DOFs (3, 9): theta_x linear, k = GJ/L [[1, -1], [-1, 1]].
- Bending in x-y, DOFs (1, 5, 7, 11) = (v_i, theta_z_i, v_j, theta_z_j), rigidity EIz:
  cubic Hermite H1 = 1 - 3s^2 + 2s^3, H2 = L(s - 2s^2 + s^3), H3 = 3s^2 - 2s^3,
  H4 = L(s^3 - s^2), s = x/L; curvature v'' = B q with
  B = [(-6 + 12s)/L^2, (-4 + 6s)/L, (6 - 12s)/L^2, (6s - 2)/L], giving
  EIz/L^3 [[12, 6L, -12, 6L], [6L, 4L^2, -6L, 2L^2],
           [-12, -6L, 12, -6L], [6L, 2L^2, -6L, 4L^2]].
- Bending in x-z, DOFs (2, 4, 8, 10) = (w_i, theta_y_i, w_j, theta_y_j), rigidity EIy:
  the slopes are w' = -theta_y, so B = [H1'', -H2'', H3'', -H4''] and every
  translation-rotation term changes sign:
  EIy/L^3 [[12, -6L, -12, -6L], [-6L, 4L^2, 6L, 2L^2],
           [-12, 6L, 12, 6L], [-6L, 2L^2, 6L, 4L^2]].

Section mapping for Stage 0 models (REV03_YUP): Iz = I_strong (bending about local z,
in the x-y plane) and Iy = I_weak (about local y, in the x-z plane). Iy and Iz are never
assumed equal, swapped or defaulted. All inputs are SI (Pa, m^2, m^4, m).

Diagnostic codes:
FC101 member not in the model; FC102 member geometry invalid (Stage 1 axes diagnostics
attached); FC103 material or section referenced by the member not in the model;
FC201 property <= 0; FC202 property missing, not a real number, or non-finite;
FC301 matrix contains a non-finite entry (overflow).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Sequence, Tuple

import numpy as np

import frame_solver_axes as fsa
import frame_solver_model as fsm
import frame_solver_protocol as fsp

DOF_ORDER: Tuple[str, ...] = ("u_i", "v_i", "w_i", "theta_x_i", "theta_y_i", "theta_z_i",
                              "u_j", "v_j", "w_j", "theta_x_j", "theta_y_j", "theta_z_j")
AXIAL_DOFS: Tuple[int, ...] = (0, 6)
TORSION_DOFS: Tuple[int, ...] = (3, 9)
BENDING_Z_DOFS: Tuple[int, ...] = (1, 5, 7, 11)   # v, theta_z  -> EIz
BENDING_Y_DOFS: Tuple[int, ...] = (2, 4, 8, 10)   # w, theta_y  -> EIy
PROPERTY_NAMES: Tuple[str, ...] = ("E", "G", "A", "Iy", "Iz", "J", "L")


class StiffnessError(ValueError):
    """Controlled failure; `diagnostics` lists every problem found."""

    def __init__(self, diagnostics: Sequence[fsp.Diagnostic]):
        self.diagnostics = tuple(diagnostics)
        super().__init__("; ".join(f"{d.code} {d.location}: {d.message}" for d in self.diagnostics))


@dataclass(frozen=True)
class MemberProperties:
    """Element inputs taken from a Stage 0 model, with the inertia mapping explicit."""
    member_id: int
    E: float
    G: float
    A: float
    Iy: float
    Iz: float
    J: float
    L: float
    I_strong: float
    I_weak: float


def _check_properties(values: Sequence[object], location: str) -> List[fsp.Diagnostic]:
    diags: List[fsp.Diagnostic] = []
    for name, value in zip(PROPERTY_NAMES, values):
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            diags.append(fsp.Diagnostic("FC202", location, f"{name} is missing or not a real number ({value!r})"))
        elif not math.isfinite(value):
            diags.append(fsp.Diagnostic("FC202", location, f"{name} is not finite ({value!r})"))
        elif value <= 0:
            diags.append(fsp.Diagnostic("FC201", location, f"{name} must be > 0 (got {value!r})"))
    return diags


def _place(k: np.ndarray, dofs: Sequence[int], block: Sequence[Sequence[float]]) -> None:
    for p, a in enumerate(dofs):
        for q, b in enumerate(dofs):
            k[a, b] = block[p][q]


def local_stiffness(E: float, G: float, A: float, Iy: float, Iz: float, J: float, L: float,
                    location: str = "element") -> np.ndarray:
    """12x12 local stiffness [SI] in DOF_ORDER. Raises StiffnessError (FC201/FC202/FC301)."""
    diags = _check_properties((E, G, A, Iy, Iz, J, L), location)
    if diags:
        raise StiffnessError(diags)
    E, G, A, Iy, Iz, J, L = (float(v) for v in (E, G, A, Iy, Iz, J, L))
    L2, L3 = L * L, L * L * L

    ea, gj = E * A / L, G * J / L
    axial = ((ea, -ea), (-ea, ea))
    torsion = ((gj, -gj), (-gj, gj))

    def bending(EI: float, s: float) -> Tuple[Tuple[float, ...], ...]:
        # s = +1 for x-y (theta_z = +v'), s = -1 for x-z (theta_y = -w')
        a, b, c, d = 12 * EI / L3, 6 * EI / L2, 4 * EI / L, 2 * EI / L
        return ((a, s * b, -a, s * b),
                (s * b, c, -s * b, d),
                (-a, -s * b, a, -s * b),
                (s * b, d, -s * b, c))

    k = np.zeros((12, 12), dtype=np.float64)
    _place(k, AXIAL_DOFS, axial)
    _place(k, TORSION_DOFS, torsion)
    _place(k, BENDING_Z_DOFS, bending(E * Iz, +1.0))
    _place(k, BENDING_Y_DOFS, bending(E * Iy, -1.0))
    if not np.all(np.isfinite(k)):
        raise StiffnessError([fsp.Diagnostic("FC301", location, "stiffness contains a non-finite entry (overflow)")])
    return k


def member_properties(model: "fsm.FrameModel", member_id: int) -> MemberProperties:
    """E, G, A, Iy = I_weak, Iz = I_strong, J and the Stage 1 length of one member."""
    loc = f"member {member_id}"
    members = [m for m in model.members if m.id == member_id]
    if not members:
        raise StiffnessError([fsp.Diagnostic("FC101", loc, "member is not in the model")])
    member = members[0]
    try:
        axes = fsa.axes_for_member(model, member_id)
    except fsa.AxesError as exc:
        raise StiffnessError([fsp.Diagnostic("FC102", loc, "member geometry is invalid")]
                             + list(exc.diagnostics)) from None
    mats = [m for m in model.materials if m.id == member.material]
    secs = [s for s in model.sections if s.id == member.section]
    diags = []
    if not mats:
        diags.append(fsp.Diagnostic("FC103", loc, f"material {member.material!r} is not in the model"))
    if not secs:
        diags.append(fsp.Diagnostic("FC103", loc, f"section {member.section!r} is not in the model"))
    if diags:
        raise StiffnessError(diags)
    mat, sec = mats[0], secs[0]
    values = (mat.E, mat.G, sec.A, sec.I_weak, sec.I_strong, sec.J, axes.length)
    diags = _check_properties(values, loc)
    if diags:
        raise StiffnessError(diags)
    return MemberProperties(member_id, mat.E, mat.G, sec.A, sec.I_weak, sec.I_strong, sec.J,
                            axes.length, sec.I_strong, sec.I_weak)


def member_local_stiffness(model: "fsm.FrameModel", member_id: int) -> np.ndarray:
    """Local 12x12 stiffness of one member of a Stage 0 FrameModel."""
    p = member_properties(model, member_id)
    return local_stiffness(p.E, p.G, p.A, p.Iy, p.Iz, p.J, p.L, location=f"member {member_id}")
