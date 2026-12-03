"""Local member axes for the independent frame solver (Path B, Stage 1).

Coordinate axes only - no structural calculation. Pure Python (3-vectors need no
array library). Full derivation: Obsidian note STAGE1_LOCAL_AXES_DERIVATION.

Derivation (global frame REV03_YUP: X, Y = vertical up, Z; right-hand rule)
1. Member direction. d = p_j - p_i, L = |d| > 0, local x = d / L (from node i to node j).
2. Reference vector. Preferred reference r = global Y, so that local y lies in the
   vertical plane of the member and points "up" for a horizontal member. If
   |x . Y| >= 0.95 the member is nearly vertical and r = global Z is used instead.
3. Projection. r is generally not perpendicular to x, so we project it onto the plane
   normal to the member (one Gram-Schmidt step): p = r - (r . x) x, giving p . x = 0;
   y0 = p / |p|. Since |p|^2 = 1 - (r . x)^2, the projection vanishes as the member
   approaches r; the 0.95 switch keeps |p| >= sqrt(1 - 0.95^2) = 0.312 in both branches
   (with r = Z we have |x . Z| <= 0.312, hence |p| >= 0.95). |p| < 1e-12 is still
   rejected as degenerate (FA204) if this function is ever called with a bad reference.
4. Third axis. z0 = x cross y. This order makes (x, y0, z0) right-handed:
   x cross y0 = z0, y0 cross z0 = x, z0 cross x = y0, det[x; y0; z0] = +1. The reverse
   order would give a left-handed triad.
5. Beta rotation (roll about local x, right-hand rule). From Rodrigues' formula
   R v = v cos b + (k cross v) sin b + k (k . v)(1 - cos b) with k = x, and using
   x . y0 = x . z0 = 0, x cross y0 = z0, x cross z0 = -y0:
        y = y0 cos(beta) + z0 sin(beta)
        z = z0 cos(beta) - y0 sin(beta)
   Sign convention: positive beta rotates local y towards local z (counter-clockwise
   seen looking back along +x, from node j towards node i). beta = +90 deg gives
   y = z0, z = -y0. x is unchanged; the final z is formed as x cross y (equal to the
   rotated z) so the triad stays exactly right-handed.
6. Direction cosine matrix. dcm = (x, y, z): row 1 = local x, row 2 = local y,
   row 3 = local z, each in global components; dcm[a][b] = cos(local a, global b).
   Global -> local: v_local = dcm . v_global; local -> global: v_global = dcm^T . v_local.
   dcm is orthogonal with determinant +1. Stage 3 will use four copies of this same
   global -> local block.

Diagnostics: FA101 member not in the model; FA102 node not in the model; FA103 invalid
connectivity; FA201 invalid or non-finite coordinates; FA202 zero-length member;
FA203 invalid or non-finite beta; FA204 degenerate reference projection; FA205 invalid
or inconsistent supplied length; FA301 axes not orthonormal / right-handed.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import frame_solver_model as fsm
import frame_solver_protocol as fsp

Vec3 = Tuple[float, float, float]

REFERENCE_THRESHOLD = 0.95        # |x . Y| >= this -> reference global Z
DEGENERACY_TOL = 1e-12            # |p| below this is a degenerate projection
ORTHONORMALITY_TOL = 1e-12        # unit length, orthogonality and det = +1
LENGTH_REL_TOL = 1e-12            # agreement of a supplied length with the geometry
GLOBAL_Y: Vec3 = (0.0, 1.0, 0.0)
GLOBAL_Z: Vec3 = (0.0, 0.0, 1.0)


class AxesError(ValueError):
    """Controlled failure; `diagnostics` lists every problem found."""

    def __init__(self, diagnostics: Sequence[fsp.Diagnostic]):
        self.diagnostics = tuple(diagnostics)
        super().__init__("; ".join(f"{d.code} {d.location}: {d.message}" for d in self.diagnostics))


@dataclass(frozen=True)
class MemberAxes:
    """Local axes of one member (all vectors in global components, unit length)."""
    member_id: object
    length: float                     # m
    x: Vec3                           # from node i towards node j
    y: Vec3
    z: Vec3                           # x cross y
    dcm: Tuple[Vec3, Vec3, Vec3]      # rows (x, y, z): v_local = dcm . v_global
    reference: str                    # "Y" or "Z" (the reference actually used)
    beta: float                       # rad, as applied
    diagnostics: Tuple[fsp.Diagnostic, ...]   # validation diagnostics of the result (empty)


# ---------------------------------------------------------------- vector helpers
def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _vector(p) -> Optional[Vec3]:
    if isinstance(p, (tuple, list)) and len(p) == 3 and all(_is_number(c) and math.isfinite(c) for c in p):
        return (float(p[0]), float(p[1]), float(p[2]))
    return None


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _norm(a: Vec3) -> float:
    return math.hypot(a[0], a[1], a[2])


def _scaled(a: Vec3, s: float) -> Vec3:
    return (a[0] * s, a[1] * s, a[2] * s)


# ---------------------------------------------------------------- construction steps
def select_reference(x: Vec3) -> Tuple[str, Vec3]:
    """Step 2: global Y, or global Z when |x . Y| >= REFERENCE_THRESHOLD."""
    if abs(x[1]) >= REFERENCE_THRESHOLD:
        return "Z", GLOBAL_Z
    return "Y", GLOBAL_Y


def project_reference(x: Vec3, r: Vec3, member_id: object = None) -> Vec3:
    """Step 3: unit vector of r projected onto the plane normal to the unit vector x."""
    rx = _dot(r, x)
    p = (r[0] - rx * x[0], r[1] - rx * x[1], r[2] - rx * x[2])
    n = _norm(p)
    if not n >= DEGENERACY_TOL:
        raise AxesError([fsp.Diagnostic("FA204", f"member {member_id}",
                                        f"reference projection is degenerate (|p| = {n:.3g})")])
    return _scaled(p, 1.0 / n)


def rotate_about_x(y0: Vec3, z0: Vec3, beta: float) -> Tuple[Vec3, Vec3]:
    """Step 5: roll the (y0, z0) pair by beta about local x (positive: y towards z)."""
    c, s = math.cos(beta), math.sin(beta)
    y = (c * y0[0] + s * z0[0], c * y0[1] + s * z0[1], c * y0[2] + s * z0[2])
    z = (c * z0[0] - s * y0[0], c * z0[1] - s * y0[1], c * z0[2] - s * y0[2])
    return y, z


def check_axes(x: Vec3, y: Vec3, z: Vec3, tol: float = ORTHONORMALITY_TOL,
               member_id: object = None) -> Tuple[fsp.Diagnostic, ...]:
    """Step 7: unit length, pairwise orthogonality and right-handedness (det = +1)."""
    problems = []
    for name, v in (("x", x), ("y", y), ("z", z)):
        if abs(_dot(v, v) - 1.0) > tol:
            problems.append(f"{name} is not of unit length")
    for name, a, b in (("x.y", x, y), ("y.z", y, z), ("z.x", z, x)):
        if abs(_dot(a, b)) > tol:
            problems.append(f"{name} = {_dot(a, b):.3g} (not orthogonal)")
    det = _dot(x, _cross(y, z))
    if abs(det - 1.0) > tol:
        problems.append(f"det = {det:.15g} (not a right-handed orthonormal triad)")
    return tuple(fsp.Diagnostic("FA301", f"member {member_id}", p) for p in problems)


# ---------------------------------------------------------------- public API
def member_axes(start, end, beta, member_id: object = 0, length=None) -> MemberAxes:
    """Local axes of a member from `start` (node i) to `end` (node j) with roll `beta` (rad).
    `length`, if supplied, must be finite, positive and agree with the geometry."""
    loc = f"member {member_id}"
    diags = []
    a, b = _vector(start), _vector(end)
    if a is None or b is None:
        diags.append(fsp.Diagnostic("FA201", loc, "node coordinates must be three finite numbers"))
    if not (_is_number(beta) and math.isfinite(beta)):
        diags.append(fsp.Diagnostic("FA203", loc, f"beta must be a finite number (rad), got {beta!r}"))
    L = None
    if a is not None and b is not None:
        d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        L = _norm(d)
        if not math.isfinite(L):
            diags.append(fsp.Diagnostic("FA201", loc, "coordinates are too large (length overflows)"))
            L = None
        elif L == 0.0:
            diags.append(fsp.Diagnostic("FA202", loc, "zero-length member (node i and node j coincide)"))
            L = None
    if length is not None:
        if not (_is_number(length) and math.isfinite(length) and length > 0.0):
            diags.append(fsp.Diagnostic("FA205", loc, f"supplied length {length!r} must be finite and positive"))
        elif L is not None and abs(length - L) > LENGTH_REL_TOL * L:
            diags.append(fsp.Diagnostic("FA205", loc, f"supplied length {length!r} differs from the "
                                        f"geometric length {L!r}"))
    if diags:
        raise AxesError(diags)
    x = _scaled(d, 1.0 / L)
    reference, r = select_reference(x)
    y0 = project_reference(x, r, member_id)
    z0 = _cross(x, y0)
    y_rot, _z_rot = rotate_about_x(y0, z0, float(beta))
    y = _scaled(y_rot, 1.0 / _norm(y_rot))
    z = _cross(x, y)
    problems = check_axes(x, y, z, member_id=member_id)
    if problems:
        raise AxesError(problems)
    return MemberAxes(member_id, L, x, y, z, (x, y, z), reference, float(beta), ())


def axes_for_member(model: "fsm.FrameModel", member_id: int) -> MemberAxes:
    """Local axes of one member of a Stage 0 FrameModel."""
    members = [m for m in model.members if m.id == member_id]
    if not members:
        raise AxesError([fsp.Diagnostic("FA101", f"member {member_id}", "member is not in the model")])
    m = members[0]
    loc = f"member {m.id}"
    ok_ids = all(isinstance(n, int) and not isinstance(n, bool) for n in (m.i, m.j))
    if not ok_ids or m.i == m.j:
        raise AxesError([fsp.Diagnostic("FA103", loc, f"invalid connectivity i = {m.i!r}, j = {m.j!r}")])
    xyz = {n.id: n.xyz for n in model.nodes}
    missing = [n for n in (m.i, m.j) if n not in xyz]
    if missing:
        raise AxesError([fsp.Diagnostic("FA102", loc, f"node(s) {missing} not in the model")])
    return member_axes(xyz[m.i], xyz[m.j], m.beta, member_id=m.id)


def axes_for_model(model: "fsm.FrameModel") -> Tuple[MemberAxes, ...]:
    """Local axes of every member, in model order."""
    return tuple(axes_for_member(model, m.id) for m in model.members)
