"""Solver-ready model for the independent frame solver (Path B, Stage 0).

Converts analysis definitions (`workbench_analysis_model`, read-only) plus geometry - or a
whole benchmark record (`workbench_benchmark_library`, read-only) - into an immutable
`FrameModel` in SI units and the Y-up frame "REV03_YUP", and converts it to and from the
`frame-solver/1` model object.

Rules
- Nothing is invented: an unknown engineering value that the analysis needs (E, G, A,
  I_strong, I_weak, J, beta, a release or restraint state, a load value or position) makes
  the conversion fail with a diagnostic. Material density, which no supported load needs,
  stays unknown (None) instead of being defaulted.
- A benchmark converts only when its validation is COMPLETE / CONSISTENT / INTACT.
- Self-weight loads are not supported yet (rejected, not ignored).
- No structural calculation happens here: geometry is used only to check connectivity,
  zero-length members and point-load positions.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import frame_solver_protocol as fsp
import workbench_analysis_model as am
import workbench_benchmark_library as bl

FRAME = fsp.FRAME


# ---------------------------------------------------------------- model records
@dataclass(frozen=True)
class FrameNode:
    id: int
    xyz: Tuple[float, float, float]


@dataclass(frozen=True)
class FrameMaterial:
    id: str
    E: float
    G: float
    density: Optional[float]          # None = unknown (never defaulted)


@dataclass(frozen=True)
class FrameSection:
    id: str
    A: float
    I_strong: float
    I_weak: float
    J: float


@dataclass(frozen=True)
class FrameMember:
    id: int
    i: int
    j: int
    material: str
    section: str
    beta: float                       # rad
    release_i: Tuple[bool, ...]       # True = released, over (N, Vy, Vz, T, My, Mz)
    release_j: Tuple[bool, ...]


@dataclass(frozen=True)
class FrameSupport:
    node: int
    restraints: Tuple[bool, ...]      # True = restrained, over (UX, UY, UZ, RX, RY, RZ)


@dataclass(frozen=True)
class FrameLoadCase:
    id: str


@dataclass(frozen=True)
class FrameLoad:
    id: str
    case: str
    kind: str                         # nodal / member_uniform / member_point
    direction: str
    system: str                       # global / local
    value: float                      # N, N*m or N/m
    target: int                       # node (nodal) or member id
    position: Optional[float]         # m from node i (member_point only)


@dataclass(frozen=True)
class FrameModel:
    name: str
    frame: str
    nodes: Tuple[FrameNode, ...]
    materials: Tuple[FrameMaterial, ...]
    sections: Tuple[FrameSection, ...]
    members: Tuple[FrameMember, ...]
    supports: Tuple[FrameSupport, ...]
    load_cases: Tuple[FrameLoadCase, ...]
    loads: Tuple[FrameLoad, ...]


class ConversionError(ValueError):
    """Raised when definitions cannot become a solver model; `diagnostics` lists why."""

    def __init__(self, diagnostics: Sequence[fsp.Diagnostic]):
        self.diagnostics = tuple(diagnostics)
        super().__init__("; ".join(f"{d.code} {d.location}: {d.message}" for d in self.diagnostics))


# ---------------------------------------------------------------- helpers
def _si(sv, quantity: str) -> Optional[float]:
    """SI value of a known, well-formed SourcedValue; None otherwise."""
    if not (isinstance(sv, am.SourcedValue) and sv.known):
        return None
    factor = am.UNITS.get(quantity, {}).get(sv.unit)
    v = sv.value
    if factor is None or not (isinstance(v, (int, float)) and not isinstance(v, bool)) or \
            not math.isfinite(v):
        return None
    return float(v) * factor


_LOAD_QUANTITY = {am.UNIFORM: "line_force", am.POINT: "force"}


def _load_quantity(ld) -> Optional[str]:
    if ld.kind == am.NODAL:
        return am.NODAL_DIRECTIONS.get(ld.direction)
    return _LOAD_QUANTITY.get(ld.kind)


# ---------------------------------------------------------------- conversion
def from_definitions(name: str, model: am.AnalysisModel,
                     nodes: Sequence[Tuple[int, Tuple[float, float, float]]],
                     members: Sequence[Tuple[int, int, int]], frame: str = FRAME) -> FrameModel:
    """Convert analysis definitions plus geometry into a FrameModel (SI, Y-up)."""
    diags: List[fsp.Diagnostic] = []

    def add(code, loc, msg):
        diags.append(fsp.Diagnostic(code, loc, msg))

    if frame != FRAME:
        add("FM102", "frame", f"the solver works in {FRAME!r}, not {frame!r}")

    # --- geometry
    xyz: Dict[int, Tuple[float, float, float]] = {}
    for nid, p in nodes:
        loc = f"node {nid!r}"
        if not (isinstance(nid, int) and not isinstance(nid, bool)):
            add("FM201", loc, "node id must be an integer")
            continue
        if not (isinstance(p, (tuple, list)) and len(p) == 3 and all(
                isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c) for c in p)):
            add("FM201", loc, "coordinates must be three finite numbers")
            continue
        if nid in xyz:
            add("FM202", loc, "duplicate node id")
            continue
        xyz[nid] = (float(p[0]), float(p[1]), float(p[2]))
    geo_members: Dict[int, Tuple[int, int, Optional[float]]] = {}
    for mid, i, j in members:
        loc = f"member {mid!r}"
        if mid in geo_members:
            add("FM202", loc, "duplicate member id")
            continue
        length = None
        if i not in xyz or j not in xyz:
            add("FM203", loc, f"references a node that does not exist ({i!r}, {j!r})")
        else:
            a, b = xyz[i], xyz[j]
            length = math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2])
            if length == 0.0:
                add("FM204", loc, "zero-length member")
        geo_members[mid] = (i, j, length)

    # --- Phase 4.2 schema validation must be COMPLETE
    report = am.validate(model, am.GeometryRef(frozenset(xyz), dict(geo_members)))
    if report.status != am.COMPLETE:
        listed = ", ".join(sorted({d.code for d in report.diagnostics if d.severity != am.WARNING}))
        add("FM100", "model", f"analysis definitions are {report.status} ({listed})")

    # --- materials and sections (unknown values are rejected, never defaulted)
    materials: List[FrameMaterial] = []
    for m in model.materials:
        E, G = _si(m.E, "stress"), _si(m.G, "stress")
        for label, v in (("E", E), ("G", G)):
            if v is None:
                add("FM301", f"material {m.id}", f"{label} is unknown or malformed")
        if E is not None and G is not None:
            materials.append(FrameMaterial(m.id, E, G, _si(m.density, "density")))
    sections: List[FrameSection] = []
    for s in model.sections:
        vals = {f: _si(getattr(s, f), "area" if f == "A" else "inertia")
                for f in ("A", "I_strong", "I_weak", "J")}
        for f, v in vals.items():
            if v is None:
                add("FM302", f"section {s.id}", f"{f} is unknown or malformed")
        if all(v is not None for v in vals.values()):
            sections.append(FrameSection(s.id, vals["A"], vals["I_strong"], vals["I_weak"], vals["J"]))
    mat_ids = {m.id for m in model.materials}
    sec_ids = {s.id for s in model.sections}

    # --- members: one definition per geometry member
    defs: Dict[int, am.MemberDefinition] = {}
    for md in model.members:
        if md.member_id not in geo_members:
            add("FM206", f"member {md.member_id!r}", "definition for a member that is not in the geometry")
        elif md.member_id in defs:
            add("FM206", f"member {md.member_id!r}", "more than one definition for this member")
        else:
            defs[md.member_id] = md
    frame_members: List[FrameMember] = []
    rel_flag = {am.CONNECTED: False, am.RELEASED: True}
    for mid, (i, j, _length) in geo_members.items():
        loc = f"member {mid!r}"
        md = defs.get(mid)
        if md is None:
            add("FM205", loc, "no member definition (material, section, orientation, releases)")
            continue
        ok = True
        if md.material not in mat_ids:
            add("FM207", loc, f"material {md.material!r} is not defined")
            ok = False
        if md.section not in sec_ids:
            add("FM207", loc, f"section {md.section!r} is not defined")
            ok = False
        beta = _si(md.beta, "angle")
        if beta is None:
            add("FM303", loc, "orientation beta is unknown or malformed")
            ok = False
        rels = []
        for end, rel in (("i", md.release_i), ("j", md.release_j)):
            if not (isinstance(rel, tuple) and len(rel) == 6 and all(r in rel_flag for r in rel)):
                add("FM304", loc, f"release_{end} is unknown or malformed ({rel!r})")
                ok = False
            else:
                rels.append(tuple(rel_flag[r] for r in rel))
        if ok:
            frame_members.append(FrameMember(mid, i, j, md.material, md.section, beta, rels[0], rels[1]))

    # --- supports
    res_flag = {am.RESTRAINED: True, am.FREE: False}
    supports: List[FrameSupport] = []
    for s in model.supports:
        if not (isinstance(s.restraints, tuple) and len(s.restraints) == 6 and
                all(r in res_flag for r in s.restraints)):
            add("FM305", f"support at node {s.node_id!r}", f"restraints unknown or malformed ({s.restraints!r})")
            continue
        supports.append(FrameSupport(s.node_id, tuple(res_flag[r] for r in s.restraints)))

    # --- load cases and loads
    cases = tuple(FrameLoadCase(lc.id) for lc in model.load_cases)
    loads: List[FrameLoad] = []
    for ld in model.loads:
        loc = f"load {ld.id}"
        if ld.kind not in (am.NODAL, am.UNIFORM, am.POINT):
            add("FM306", loc, f"load kind {ld.kind!r} is not supported by the solver (yet)")
            continue
        quantity = _load_quantity(ld)
        value = _si(ld.value, quantity) if quantity else None
        if value is None:
            add("FM307", loc, "load value is unknown or malformed")
            continue
        position = None
        if ld.kind == am.POINT:
            position = _si(ld.position, "length")
            length = geo_members.get(ld.target, (None, None, None))[2]
            if position is None or (length is not None and not (0.0 <= position <= length)):
                add("FM308", loc, "point-load position is unknown or outside the member")
                continue
        system = "global" if ld.kind == am.NODAL else ld.system
        loads.append(FrameLoad(ld.id, ld.case, ld.kind, ld.direction, system, value, ld.target, position))

    if diags:
        raise ConversionError(diags)
    fm = FrameModel(name, frame, tuple(FrameNode(n, p) for n, p in xyz.items()), tuple(materials),
                    tuple(sections), tuple(frame_members), tuple(supports), cases, tuple(loads))
    proto = fsp.validate_model(to_protocol(fm))
    if proto:
        raise ConversionError(proto)
    return fm


def from_benchmark(bm: bl.Benchmark) -> FrameModel:
    """Convert a benchmark record; it must validate COMPLETE / CONSISTENT / INTACT."""
    diags: List[fsp.Diagnostic] = []
    if bm.frame != FRAME:
        diags.append(fsp.Diagnostic("FM102", f"benchmark {bm.id}", f"frame {bm.frame!r} is not {FRAME!r}"))
    rep = bl.validate_benchmark(bm)
    if (rep.status, rep.idealization_status, rep.reference_status) != \
            (am.COMPLETE, bl.CONSISTENT, bl.INTACT):
        diags.append(fsp.Diagnostic(
            "FM101", f"benchmark {bm.id}",
            f"benchmark validation is {rep.status} / {rep.idealization_status} / "
            f"{rep.reference_status} ({', '.join(rep.codes())})"))
    if diags:
        raise ConversionError(diags)
    return from_definitions(bm.id, bm.model, bm.nodes, bm.members)


# ---------------------------------------------------------------- protocol mapping
def to_protocol(fm: FrameModel) -> dict:
    """The `frame-solver/1` model object (JSON-ready; a fresh object every call)."""
    return {
        "name": fm.name, "frame": fm.frame, "units": dict(fsp.SI_UNITS),
        "nodes": [{"id": n.id, "xyz": list(n.xyz)} for n in fm.nodes],
        "materials": [{"id": m.id, "E": m.E, "G": m.G, "density": m.density} for m in fm.materials],
        "sections": [{"id": s.id, "A": s.A, "I_strong": s.I_strong, "I_weak": s.I_weak, "J": s.J}
                     for s in fm.sections],
        "members": [{"id": m.id, "i": m.i, "j": m.j, "material": m.material, "section": m.section,
                     "beta": m.beta, "release_i": list(m.release_i), "release_j": list(m.release_j)}
                    for m in fm.members],
        "supports": [{"node": s.node, "restraints": list(s.restraints)} for s in fm.supports],
        "load_cases": [{"id": c.id} for c in fm.load_cases],
        "loads": [{"id": l.id, "case": l.case, "kind": l.kind, "direction": l.direction,
                   "system": l.system, "value": l.value, "target": l.target, "position": l.position}
                  for l in fm.loads],
    }


def from_protocol(model: dict) -> FrameModel:
    """Rebuild a FrameModel from a validated `frame-solver/1` model object."""
    diags = fsp.validate_model(model)
    if diags:
        raise ConversionError(diags)
    f = float
    return FrameModel(
        model["name"], model["frame"],
        tuple(FrameNode(n["id"], tuple(f(c) for c in n["xyz"])) for n in model["nodes"]),
        tuple(FrameMaterial(m["id"], f(m["E"]), f(m["G"]), None if m["density"] is None else f(m["density"]))
              for m in model["materials"]),
        tuple(FrameSection(s["id"], f(s["A"]), f(s["I_strong"]), f(s["I_weak"]), f(s["J"]))
              for s in model["sections"]),
        tuple(FrameMember(m["id"], m["i"], m["j"], m["material"], m["section"], f(m["beta"]),
                          tuple(m["release_i"]), tuple(m["release_j"])) for m in model["members"]),
        tuple(FrameSupport(s["node"], tuple(s["restraints"])) for s in model["supports"]),
        tuple(FrameLoadCase(c["id"]) for c in model["load_cases"]),
        tuple(FrameLoad(l["id"], l["case"], l["kind"], l["direction"], l["system"], f(l["value"]),
                        l["target"], None if l["position"] is None else f(l["position"]))
              for l in model["loads"]))
