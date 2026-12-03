"""Self-weight -> equivalent nodal loads (two-node lumped approximation) (2026-11-06).

The solver accepts only nodal loads (Stage 4); the analysis-model schema can declare a
`self_weight` load.  This module turns one such declaration into nodal forces in the
solver frame.  It reads the definitions and the geometry; it changes neither, and it
imports no solver module.

Equations (SI after unit conversion; nothing is rounded)
    L_m  = |x_j - x_i|                     member length from node coordinates (m)
    W_m  = rho_m * A_m * L_m * g           member weight (N);  rho = MASS density (kg/m3)
    F_n  = - sum over members m at node n of  W_m / 2       along bridge Z (N)
    bridge force at node n: (0, 0, F_n)  ->  solver force: force_to_solver = (0, F_n, 0)
    (bridge -Z becomes solver -Y; Xs = Xb, Ys = Zb, Zs = -Yb, see workbench_frame_conversion)
    Check: sum_n F_n = - sum_m W_m  (vertical load is conserved exactly up to rounding)

Inputs
- model: am.AnalysisModel (e.g. from workbench_definitions_file) in the BRIDGE_ZUP frame.
- nodes: {node id: (x, y, z)} in metres, bridge frame;  members: {member id: (i, j)}.
- load_id: the model's `self_weight` load to convert.  It must be direction "Z" with
  factor exactly -1 (unit "1"), i.e. gravity along bridge -Z; anything else is rejected
  rather than interpreted.  Its load case is kept for the generated loads.
- gravity: a SourcedValue with unit "m/s2" or "ft/s2" and a provenance.  There is no
  default value.

Rules
- Every geometry member must have exactly one definition with a defined material
  (known, positive density with unit and provenance) and section (known, positive area
  with unit and provenance).  Missing or invalid inputs raise SelfWeightError listing
  every problem; no member is skipped and no value is replaced by zero.
- Units: am.UNITS for density and area; GRAVITY_UNITS for g; coordinates in metres.

Approximation (recorded in every result)
- Half of each member's weight goes to each end node.  The member's own bending under
  its weight (fixed-end moments) is not represented, so member end forces and mid-span
  moments from self-weight will be incomplete; joint displacements and support
  reactions are the intended use.
- Straight prismatic members along the node-to-node centreline; joint, gusset, deck
  and other non-structural mass is not included.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import workbench_analysis_model as am
import workbench_frame_conversion as wfc

GRAVITY_UNITS: Dict[str, float] = {"m/s2": 1.0, "ft/s2": 0.3048}
PLAUSIBLE_G = (9.7, 9.9)                     # m/s2, Earth surface; outside -> warning
FACTOR = -1.0                                # self-weight factor along bridge Z
DIRECTIONS = ("FX", "FY", "FZ")
METHOD = "two-node lumped self-weight"


@dataclass(frozen=True)
class Problem:
    code: str
    location: str
    message: str


class SelfWeightError(ValueError):
    def __init__(self, problems: Sequence[Problem]):
        self.problems = tuple(problems)
        super().__init__("; ".join(f"{p.code} {p.location}: {p.message}" for p in self.problems))


Vec3 = Tuple[float, float, float]


@dataclass(frozen=True)
class SelfWeightResult:
    load_id: str
    case_id: str
    input_frame: str
    output_frame: str
    gravity: am.SourcedValue
    gravity_si: float                                   # m/s2
    member_lengths: Dict[int, float]                    # m
    member_weights: Dict[int, float]                    # N
    nodal_forces_bridge: Dict[int, Vec3]                # N, bridge frame
    nodal_forces_solver: Dict[int, Vec3]                # N, solver frame
    total_weight: float                                 # N (sum of member weights)
    total_nodal_solver: Vec3                            # N (sum of generated loads)
    loads: Tuple[am.Load, ...]                          # nodal loads, solver frame, SI
    units: Dict[str, str]
    assumptions: Tuple[str, ...]
    warnings: Tuple[str, ...] = field(default=())

    @property
    def member_count(self) -> int:
        return len(self.member_weights)

    @property
    def node_count(self) -> int:
        return len(self.nodal_forces_solver)

    def protocol_loads(self) -> List[dict]:
        """The loads as `frame-solver/1` nodal-load objects (global system, SI)."""
        return [{"id": ld.id, "case": ld.case, "kind": "nodal", "direction": ld.direction,
                 "system": "global", "value": float(ld.value.value), "target": ld.target,
                 "position": None} for ld in self.loads]

    def summary(self) -> str:
        sx, sy, sz = self.total_nodal_solver
        heaviest = max(self.nodal_forces_solver.items(), key=lambda kv: (-kv[1][1], -kv[0]))
        lines = [
            f"Self-weight conversion ({METHOD}) - generated loads, NOT an analysis result",
            f"Load: {self.load_id}   Load case: {self.case_id}",
            f"Members: {self.member_count}   Nodes loaded: {self.node_count}   "
            f"Generated nodal loads: {len(self.loads)}",
            f"g = {self.gravity.value:g} {self.gravity.unit} ({self.gravity_si:.6g} m/s2)",
            f"Total structural weight: {self.total_weight:.6g} N = {self.total_weight / 1000:.3f} kN",
            f"Total generated nodal load ({self.output_frame}): FX = {sx:.6g} N, FY = {sy:.6g} N, "
            f"FZ = {sz:.6g} N",
            f"Balance: weight + FY = {self.total_weight + sy:.3g} N",
            f"Largest nodal load: node {heaviest[0]}, FY = {heaviest[1][1]:.6g} N",
            "Assumptions:",
        ] + [f"  - {a}" for a in self.assumptions]
        lines += [f"WARNING: {w}" for w in self.warnings]
        return "\n".join(lines)


# ---------------------------------------------------------------- helpers
def _real(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _has_source(p) -> bool:
    return isinstance(p, am.Provenance) and isinstance(p.source, str) and p.source.strip() != ""


def _ids_text(ids, limit=5) -> str:
    ids = sorted(ids)
    head = ", ".join(str(i) for i in ids[:limit])
    return head + (f" ... ({len(ids)} in total)" if len(ids) > limit else "")


def _si(sv, table: Dict[str, float], label: str, problems: List[Problem], code: str, loc: str,
        users: str) -> Optional[float]:
    """SI value of a known, positive, sourced value; otherwise record a problem."""
    if not isinstance(sv, am.SourcedValue) or not sv.known:
        problems.append(Problem(code, loc, f"{label} is unknown{users}"))
        return None
    msg = []
    if not _real(sv.value):
        msg.append(f"{label} = {sv.value!r} is not a finite number")
    elif sv.value <= 0:
        msg.append(f"{label} = {sv.value!r} must be greater than zero")
    if sv.unit not in table:
        msg.append(f"{label} unit {sv.unit!r} is not one of {', '.join(table)}")
    if not _has_source(sv.provenance):
        msg.append(f"{label} has no provenance")
    if msg:
        problems.append(Problem(code, loc, "; ".join(msg) + users))
        return None
    return float(sv.value) * table[sv.unit]


def _point(p) -> bool:
    return isinstance(p, (tuple, list)) and len(p) == 3 and all(_real(c) for c in p)


# ---------------------------------------------------------------- conversion
def compute(model: am.AnalysisModel, nodes: Mapping[int, Sequence[float]],
            members: Mapping[int, Sequence[int]], load_id: str, gravity) -> SelfWeightResult:
    """Convert the self-weight load `load_id` of `model` into solver-frame nodal loads."""
    problems: List[Problem] = []

    # --- the self-weight load and its case
    found = [ld for ld in model.loads if ld.id == load_id]
    ld = found[0] if len(found) == 1 else None
    if not found:
        problems.append(Problem("SW101", f"load {load_id!r}", "no load with this id in the model"))
    elif len(found) > 1:
        problems.append(Problem("SW101", f"load {load_id!r}", "more than one load has this id"))
    else:
        bad = []
        if ld.kind != am.SELF_WEIGHT:
            bad.append(f"kind is {ld.kind!r}, not {am.SELF_WEIGHT!r}")
        if ld.direction != "Z":
            bad.append(f"direction is {ld.direction!r}; gravity must act along bridge Z")
        v = ld.value
        if not (isinstance(v, am.SourcedValue) and v.known and _real(v.value) and v.unit == "1"
                and float(v.value) == FACTOR):
            bad.append(f"factor must be exactly {FACTOR:g} with unit '1' (gravity along -Z), "
                       f"got {getattr(v, 'value', v)!r} {getattr(v, 'unit', '')!r}")
        if bad:
            problems.append(Problem("SW102", f"load {load_id!r}", "; ".join(bad)))
        if ld.case not in {c.id for c in model.load_cases}:
            problems.append(Problem("SW103", f"load {load_id!r}", f"load case {ld.case!r} is not defined"))

    # --- gravity (required; never defaulted)
    g_si = None
    if gravity is None or not isinstance(gravity, am.SourcedValue) or not gravity.known:
        problems.append(Problem("SW201", "gravity", "gravitational acceleration is missing (no default "
                                "is used); give a value, a unit (m/s2 or ft/s2) and a source"))
    else:
        g_si = _si(gravity, GRAVITY_UNITS, "g", problems, "SW202", "gravity", "")

    # --- geometry
    lengths: Dict[int, float] = {}
    for mid in sorted(members):
        ends = members[mid]
        loc = f"member {mid}"
        if not (isinstance(ends, (tuple, list)) and len(ends) == 2) or ends[0] == ends[1]:
            problems.append(Problem("SW402", loc, f"must join two different nodes, got {ends!r}"))
            continue
        bad_nodes = [n for n in ends if n not in nodes or not _point(nodes[n])]
        if bad_nodes:
            problems.append(Problem("SW401", loc, f"node(s) {bad_nodes} missing or without three finite "
                                    "coordinates (m)"))
            continue
        a, b = nodes[ends[0]], nodes[ends[1]]
        L = math.sqrt(math.fsum((float(q) - float(p)) ** 2 for p, q in zip(a, b)))
        if L == 0.0:
            problems.append(Problem("SW402", loc, "zero-length member"))
            continue
        lengths[mid] = L

    # --- member definitions: exactly one per geometry member
    defs: Dict[int, am.MemberDefinition] = {}
    counts: Dict[object, int] = {}
    for md in model.members:
        counts[md.member_id] = counts.get(md.member_id, 0) + 1
        defs.setdefault(md.member_id, md)
    no_def = [m for m in members if m not in defs]
    extra = [m for m in defs if m not in members]
    dup = [m for m, c in counts.items() if c > 1]
    for ids, what in ((no_def, "have no member definition (their weight would be lost)"),
                      (extra, "are defined but not in the geometry"),
                      (dup, "have more than one definition")):
        if ids:
            problems.append(Problem("SW301", "members", f"{len(ids)} member(s) {what}: {_ids_text(ids)}"))

    # --- materials and sections actually used
    mats: Dict[str, List[am.Material]] = {}
    for m in model.materials:
        mats.setdefault(m.id, []).append(m)
    secs: Dict[str, List[am.Section]] = {}
    for s in model.sections:
        secs.setdefault(s.id, []).append(s)
    used_m: Dict[str, List[int]] = {}
    used_s: Dict[str, List[int]] = {}
    for mid in sorted(members):
        md = defs.get(mid)
        if md is None:
            continue
        for ref, table, used, kind in ((md.material, mats, used_m, "material"),
                                       (md.section, secs, used_s, "section")):
            if ref is None:
                problems.append(Problem("SW302", f"member {mid}", f"{kind} is unknown"))
            elif ref not in table:
                problems.append(Problem("SW302", f"member {mid}", f"{kind} {ref!r} is not defined"))
            elif len(table[ref]) > 1:
                used.setdefault(ref, [])            # reported once below
            else:
                used.setdefault(ref, []).append(mid)
    rho: Dict[str, float] = {}
    for mid_, ids in sorted(used_m.items()):
        if len(mats[mid_]) > 1:
            problems.append(Problem("SW302", f"material {mid_}", "material id is defined more than once"))
            continue
        v = _si(mats[mid_][0].density, am.UNITS["density"], "density", problems, "SW303",
                f"material {mid_}", f" (used by member {_ids_text(ids)})")
        if v is not None:
            rho[mid_] = v
    area: Dict[str, float] = {}
    for sid, ids in sorted(used_s.items()):
        if len(secs[sid]) > 1:
            problems.append(Problem("SW302", f"section {sid}", "section id is defined more than once"))
            continue
        v = _si(secs[sid][0].A, am.UNITS["area"], "area A", problems, "SW304",
                f"section {sid}", f" (used by member {_ids_text(ids)})")
        if v is not None:
            area[sid] = v

    if problems:
        raise SelfWeightError(sorted(problems, key=lambda p: (p.code, p.location)))

    # --- weights and lumping
    weights: Dict[int, float] = {}
    contrib: Dict[int, List[float]] = {}
    for mid in sorted(members):
        md = defs[mid]
        W = rho[md.material] * area[md.section] * lengths[mid] * g_si
        weights[mid] = W
        for n in members[mid]:
            contrib.setdefault(n, []).append(FACTOR * W / 2.0)
    bridge: Dict[int, Vec3] = {}
    solver: Dict[int, Vec3] = {}
    for n in sorted(contrib):
        f = (0.0, 0.0, math.fsum(contrib[n]))
        bridge[n] = f
        solver[n] = tuple(c + 0.0 for c in wfc.force_to_solver(f))   # + 0.0 turns -0.0 into 0.0
    total = math.fsum(weights.values())
    totals = tuple(math.fsum(v[k] for v in solver.values()) + 0.0 for k in range(3))

    case_id = ld.case
    prov = am.Provenance(
        f"DERIVED: {METHOD} from load {load_id}",
        f"workbench_self_weight; g = {gravity.value:g} {gravity.unit} ({gravity.provenance.source})",
        f"frame {wfc.SOLVER_FRAME}; half of each member weight to each end node")
    loads = []
    for n in sorted(solver):
        for k, d in enumerate(DIRECTIONS):
            if solver[n][k] != 0.0:
                loads.append(am.Load(f"{load_id}:N{n}:{d}", case_id, am.NODAL, d,
                                     am.SourcedValue(solver[n][k], "N", prov), n, am.UNKNOWN_VALUE, "global"))

    used_d = sorted({mats[m][0].density.unit for m in rho})
    used_a = sorted({secs[s][0].A.unit for s in area})
    units = {"force": "N", "length": "m", "gravity": gravity.unit,
             "density": f"input {', '.join(used_d)}; converted to kg/m3",
             "area": f"input {', '.join(used_a)}; converted to m2"}
    assumptions = (
        f"{METHOD}: half of each member's weight to each end node",
        "member bending under its own weight (fixed-end moments) is not represented",
        "gravity along bridge -Z (self-weight factor -1), converted to solver -Y",
        "density is mass density; W = density x area x length x g",
        "length from node coordinates in metres (straight centreline, prismatic member)",
        f"g = {gravity.value:g} {gravity.unit}, source: {gravity.provenance.source}",
        "only modelled members are included (no joint, deck or non-structural mass)",
    )
    warnings = ()
    if not (PLAUSIBLE_G[0] <= g_si <= PLAUSIBLE_G[1]):
        warnings = (f"gravity {g_si:.6g} m/s2 is outside {PLAUSIBLE_G[0]}-{PLAUSIBLE_G[1]} m/s2; "
                    "check the value and its unit",)
    return SelfWeightResult(load_id, case_id, wfc.BRIDGE_FRAME, wfc.SOLVER_FRAME, gravity, g_si,
                            lengths, weights, bridge, solver, total, totals, tuple(loads), units,
                            assumptions, warnings)


def bridge_geometry(data) -> Tuple[Dict[int, Vec3], Dict[int, Tuple[int, int]]]:
    """Node coordinates (m, bridge frame) and member connectivity from BridgeData (read only)."""
    nodes = {nid: (r["x"], r["y"], r["z"]) for nid, r in data.node_rows.items()}
    members = {mid: (r["start"], r["end"]) for mid, r in data.member_rows.items()}
    return nodes, members
