"""Bridge source frame (Z up) <-> solver frame REV03_YUP (Y up) (2026-11-06).

Frames
- BRIDGE_ZUP (source: nodes.csv / model_metadata.json of the bridge): X along the
  bridge, Y transverse (both stated in the metadata), Z vertical, positive up.
  Z-up is recorded by the importer as an inference; the data confirm it: z runs from
  16 m (the four support nodes at the abutments) to 134 m, and 134 m is the metadata's
  `crown_above_water_m`.
- REV03_YUP (solver, frame_solver_protocol.FRAME; not imported): right-handed,
  Y vertical up (frame_solver_axes: "X, Y = vertical up, Z; right-hand rule").

Conversion (solver = R . bridge, bridge = R^T . solver)
        Xs =  Xb               Xb =  Xs
        Ys =  Zb               Yb = -Zs
        Zs = -Yb               Zb =  Ys
    R = [[1, 0, 0], [0, 0, 1], [0, -1, 0]],  det R = +1
R is a proper rotation (+90 degrees about X): lengths, angles and handedness are
kept, "up" stays up, and gravity (-Zb) becomes -Ys.  The other possible choice,
Zs = +Yb, has det = -1 (a mirror image) and is not used.

What converts
- Every quantity given in GLOBAL components: coordinates, forces, moments,
  translations, rotations, six-component nodal vectors (loads, displacements,
  reactions, global-component end forces), global load-direction labels, and
  support restraint flags (reordered only: a restraint has no sign).
- Moments and rotations are axial vectors.  Under a mirror they would need an extra
  sign; because det R = +1 they use the same R as forces and translations.

What does not convert
- Anything in member LOCAL axes (local end forces, end releases, local member
  loads), the roll angle beta, and section properties (I_strong, I_weak).  Local
  axes are built by the solver from solver coordinates with solver Y (= true
  vertical) as reference, so beta = 0 puts local y in the vertical plane of the
  member.  Near-vertical members (|x . Ys| >= 0.95) use solver Z as reference,
  which is bridge -Y.

Every function is exact: components are only reordered and negated (no rounding).
Standard library only; no solver import.
"""
from __future__ import annotations

import math
from typing import Sequence, Tuple

BRIDGE_FRAME = "BRIDGE_ZUP"
SOLVER_FRAME = "REV03_YUP"
BRIDGE_TO_SOLVER = ((1, 0, 0), (0, 0, 1), (0, -1, 0))
SOLVER_TO_BRIDGE = ((1, 0, 0), (0, 0, -1), (0, 1, 0))          # transpose (= inverse)

Vec3 = Tuple[float, float, float]
Vec6 = Tuple[float, float, float, float, float, float]

NODAL_DIRECTIONS = ("FX", "FY", "FZ", "MX", "MY", "MZ")
GLOBAL_AXES = ("X", "Y", "Z")
# label -> (label in the other frame, sign); derived from the equations above
_AXIS_TO_SOLVER = {"X": ("X", 1.0), "Y": ("Z", -1.0), "Z": ("Y", 1.0)}
_AXIS_TO_BRIDGE = {"X": ("X", 1.0), "Y": ("Z", 1.0), "Z": ("Y", -1.0)}


# ---------------------------------------------------------------- checks
def _real(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _vec(v, n: int, what: str) -> Tuple[float, ...]:
    if not (isinstance(v, (tuple, list)) and len(v) == n and all(_real(c) for c in v)):
        raise ValueError(f"{what} must be {n} finite numbers, got {v!r}")
    return tuple(float(c) for c in v)


# ---------------------------------------------------------------- 3-vectors
def _to_solver(v, what: str) -> Vec3:
    x, y, z = _vec(v, 3, what)
    return (x, z, -y)


def _to_bridge(v, what: str) -> Vec3:
    x, y, z = _vec(v, 3, what)
    return (x, -z, y)


def coords_to_solver(p: Sequence[float]) -> Vec3:
    """Node coordinates (m), bridge -> solver."""
    return _to_solver(p, "coordinates")


def coords_to_bridge(p: Sequence[float]) -> Vec3:
    """Node coordinates (m), solver -> bridge."""
    return _to_bridge(p, "coordinates")


def force_to_solver(f: Sequence[float]) -> Vec3:
    """Force components (FX, FY, FZ), bridge -> solver."""
    return _to_solver(f, "force")


def force_to_bridge(f: Sequence[float]) -> Vec3:
    return _to_bridge(f, "force")


def moment_to_solver(m: Sequence[float]) -> Vec3:
    """Moment components (MX, MY, MZ), bridge -> solver (axial vector; det R = +1)."""
    return _to_solver(m, "moment")


def moment_to_bridge(m: Sequence[float]) -> Vec3:
    return _to_bridge(m, "moment")


def translation_to_solver(u: Sequence[float]) -> Vec3:
    """Translations (UX, UY, UZ), bridge -> solver."""
    return _to_solver(u, "translation")


def translation_to_bridge(u: Sequence[float]) -> Vec3:
    return _to_bridge(u, "translation")


def rotation_to_solver(r: Sequence[float]) -> Vec3:
    """Rotations (RX, RY, RZ), bridge -> solver (axial vector; det R = +1)."""
    return _to_solver(r, "rotation")


def rotation_to_bridge(r: Sequence[float]) -> Vec3:
    return _to_bridge(r, "rotation")


# ---------------------------------------------------------------- 6-vectors and flags
def nodal6_to_solver(v: Sequence[float]) -> Vec6:
    """(FX, FY, FZ, MX, MY, MZ) or (UX, UY, UZ, RX, RY, RZ), bridge -> solver:
    the translational and the rotational triple each convert with R."""
    v = _vec(v, 6, "six-component vector")
    return _to_solver(v[:3], "six-component vector") + _to_solver(v[3:], "six-component vector")


def nodal6_to_bridge(v: Sequence[float]) -> Vec6:
    v = _vec(v, 6, "six-component vector")
    return _to_bridge(v[:3], "six-component vector") + _to_bridge(v[3:], "six-component vector")


def _flags(f) -> Tuple[bool, ...]:
    if not (isinstance(f, (tuple, list)) and len(f) == 6 and all(isinstance(x, bool) for x in f)):
        raise ValueError(f"restraints must be six booleans (UX, UY, UZ, RX, RY, RZ), got {f!r}")
    return tuple(f)


def restraints_to_solver(flags: Sequence[bool]) -> Tuple[bool, ...]:
    """Support restraint flags over (UX, UY, UZ, RX, RY, RZ), bridge -> solver.
    Reordered only (a restraint along -Z is the same restraint as along +Z)."""
    ux, uy, uz, rx, ry, rz = _flags(flags)
    return (ux, uz, uy, rx, rz, ry)


def restraints_to_bridge(flags: Sequence[bool]) -> Tuple[bool, ...]:
    ux, uy, uz, rx, ry, rz = _flags(flags)
    return (ux, uz, uy, rx, rz, ry)


# ---------------------------------------------------------------- direction labels
def _label(table, prefix: str, direction, value, what: str) -> Tuple[str, float]:
    if not _real(value):
        raise ValueError(f"{what} value must be a finite number, got {value!r}")
    axis = direction[len(prefix):] if isinstance(direction, str) and direction.startswith(prefix) else None
    if axis not in table:
        raise ValueError(f"unknown {what} direction {direction!r}")
    new, sign = table[axis]
    return prefix + new, sign * float(value)


def nodal_direction_to_solver(direction: str, value: float) -> Tuple[str, float]:
    """A signed nodal load given by label (FX … MZ, global), bridge -> solver."""
    if direction not in NODAL_DIRECTIONS:
        raise ValueError(f"unknown nodal load direction {direction!r}")
    return _label(_AXIS_TO_SOLVER, direction[0], direction, value, "nodal load")


def nodal_direction_to_bridge(direction: str, value: float) -> Tuple[str, float]:
    if direction not in NODAL_DIRECTIONS:
        raise ValueError(f"unknown nodal load direction {direction!r}")
    return _label(_AXIS_TO_BRIDGE, direction[0], direction, value, "nodal load")


def global_axis_to_solver(axis: str, value: float) -> Tuple[str, float]:
    """A signed member-load direction on a GLOBAL axis (X, Y, Z), bridge -> solver.
    Local axes (x, y, z) are not converted and are rejected here."""
    return _label(_AXIS_TO_SOLVER, "", axis, value, "global axis")


def global_axis_to_bridge(axis: str, value: float) -> Tuple[str, float]:
    return _label(_AXIS_TO_BRIDGE, "", axis, value, "global axis")
