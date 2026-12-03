"""Analysis-model definitions and their validation (Phase 4.2).

A separate, provenance-tracked layer for the information a structural analysis
would need: materials, sections, member properties (material/section reference,
orientation, end releases), support restraints and load cases.

Design rules
- Source geometry (the imported bridge model) is only read, never written.  The
  definitions live in their own immutable objects; nothing here writes files.
- Unknown is explicit.  A value is either known (number + unit + provenance) or
  UNKNOWN; no default is ever substituted.  A support location does not imply a
  restraint, and the absence of load cases means "loads unknown", not zero load.
- Validation is pure and deterministic: the same inputs always give the same,
  sorted diagnostics, whatever the input order.
- No solver, no UI.  A COMPLETE result means every required definition is present,
  sourced and well-formed.  It is NOT an analysis-readiness verdict.

Diagnostic severities
- ERROR    the definitions are invalid (bad reference, unit, number, duplicate ...)
- MISSING  a required definition is unknown (blocks analysis; not an error in the data)
- WARNING  plausible but suspicious, or informational
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

from workbench_readiness import UNASSIGNED_VALUES

SCHEMA_VERSION = "4.2.0"
DISCLAIMER = ("Definition validation only. A COMPLETE result means every required definition "
              "is present, sourced and well-formed; it is not structural verification and does "
              "not mean the model is analysis-ready. No analysis has been performed.")

# Report statuses (deliberately no "ready" status exists)
INVALID, INCOMPLETE, COMPLETE = "INVALID", "INCOMPLETE", "COMPLETE"
ERROR, MISSING, WARNING = "ERROR", "MISSING", "WARNING"
_SEVERITY_ORDER = {ERROR: 0, MISSING: 1, WARNING: 2}

# Restraint and release states
RESTRAINED, FREE, UNKNOWN = "restrained", "free", "unknown"
CONNECTED, RELEASED = "connected", "released"
RESTRAINT_STATES = (RESTRAINED, FREE, UNKNOWN)
RELEASE_STATES = (CONNECTED, RELEASED, UNKNOWN)
DOF_NAMES = ("UX", "UY", "UZ", "RX", "RY", "RZ")
END_FORCE_NAMES = ("N", "Vy", "Vz", "T", "My", "Mz")

# Units: recognised spellings per quantity, with the factor to SI (used only for
# comparisons inside validation; stored values keep the unit they were given in)
UNITS: Dict[str, Dict[str, float]] = {
    "stress": {"Pa": 1.0, "kPa": 1e3, "MPa": 1e6, "GPa": 1e9, "N/m2": 1.0, "kN/m2": 1e3,
               "N/mm2": 1e6, "psi": 6894.757293168361, "ksi": 6894757.293168361},
    "density": {"kg/m3": 1.0, "t/m3": 1e3, "lb/ft3": 16.018463373960138},
    "area": {"m2": 1.0, "cm2": 1e-4, "mm2": 1e-6, "in2": 0.00064516},
    "inertia": {"m4": 1.0, "cm4": 1e-8, "mm4": 1e-12, "in4": 4.162314256e-07},
    "angle": {"deg": math.pi / 180.0, "rad": 1.0},
    "length": {"m": 1.0, "cm": 1e-2, "mm": 1e-3, "ft": 0.3048, "in": 0.0254},
    "force": {"N": 1.0, "kN": 1e3, "MN": 1e6, "lbf": 4.4482216152605, "kip": 4448.2216152605},
    "moment": {"N*m": 1.0, "kN*m": 1e3, "MN*m": 1e6, "kip*ft": 1355.8179483314004,
               "kip*in": 112.98482902761668},
    "line_force": {"N/m": 1.0, "kN/m": 1e3, "kip/ft": 14593.902937206364,
                   "lbf/ft": 14.593902937206364},
    "factor": {"1": 1.0},
}

# Load types and their direction / unit rules
NODAL, UNIFORM, POINT, SELF_WEIGHT = "nodal", "member_uniform", "member_point", "self_weight"
LOAD_TYPES = (NODAL, UNIFORM, POINT, SELF_WEIGHT)
GLOBAL_AXES, LOCAL_AXES = ("X", "Y", "Z"), ("x", "y", "z")
NODAL_DIRECTIONS = {"FX": "force", "FY": "force", "FZ": "force",
                    "MX": "moment", "MY": "moment", "MZ": "moment"}


# ---------------------------------------------------------------- definitions
@dataclass(frozen=True)
class Provenance:
    """Where an engineering value comes from.  `source` is required."""
    source: str                 # document, dataset or standard (e.g. "AS 4100 Table 2.1")
    reference: str = ""         # page, table, clause, drawing number, URL ...
    note: str = ""


@dataclass(frozen=True)
class SourcedValue:
    """A known number with unit and provenance, or UNKNOWN (value None)."""
    value: Optional[float] = None
    unit: Optional[str] = None
    provenance: Optional[Provenance] = None
    note: str = ""

    @property
    def known(self) -> bool:
        return self.value is not None

    @staticmethod
    def unknown(note: str = "") -> "SourcedValue":
        return SourcedValue(None, None, None, note)


UNKNOWN_VALUE = SourcedValue()


@dataclass(frozen=True)
class Material:
    id: str
    E: SourcedValue = UNKNOWN_VALUE          # elastic modulus (stress)
    G: SourcedValue = UNKNOWN_VALUE          # shear modulus (stress)
    density: SourcedValue = UNKNOWN_VALUE    # mass density; needed only for self-weight
    name: str = ""


@dataclass(frozen=True)
class Section:
    id: str
    A: SourcedValue = UNKNOWN_VALUE          # area
    I_strong: SourcedValue = UNKNOWN_VALUE   # strong-axis second moment of area
    I_weak: SourcedValue = UNKNOWN_VALUE     # weak-axis second moment of area
    J: SourcedValue = UNKNOWN_VALUE          # torsional constant
    name: str = ""


UNKNOWN_RELEASES = (UNKNOWN,) * 6


@dataclass(frozen=True)
class MemberDefinition:
    """Analysis properties of one geometry member.  None / UNKNOWN = not known."""
    member_id: int
    material: Optional[str] = None
    section: Optional[str] = None
    beta: SourcedValue = UNKNOWN_VALUE       # orientation (roll) angle
    release_i: Tuple[str, ...] = UNKNOWN_RELEASES   # over (N, Vy, Vz, T, My, Mz)
    release_j: Tuple[str, ...] = UNKNOWN_RELEASES
    provenance: Optional[Provenance] = None  # source of the assignments / releases
    note: str = ""


@dataclass(frozen=True)
class SupportDefinition:
    node_id: int
    restraints: Tuple[str, ...] = (UNKNOWN,) * 6     # over (UX, UY, UZ, RX, RY, RZ)
    provenance: Optional[Provenance] = None
    note: str = ""


@dataclass(frozen=True)
class LoadCase:
    id: str
    title: str = ""
    category: str = ""                       # e.g. dead, live, wind (free text)
    provenance: Optional[Provenance] = None


@dataclass(frozen=True)
class Load:
    id: str
    case: str
    kind: str                                # one of LOAD_TYPES
    direction: str
    value: SourcedValue = UNKNOWN_VALUE      # force / moment / line force / factor
    target: Optional[int] = None             # node (nodal) or member id (member loads)
    position: SourcedValue = UNKNOWN_VALUE   # member_point: distance from node i
    system: str = "global"                   # member loads: "global" or "local"


@dataclass(frozen=True)
class AnalysisModel:
    """All analysis definitions.  Separate from (and never written into) the source."""
    name: str
    materials: Tuple[Material, ...] = ()
    sections: Tuple[Section, ...] = ()
    members: Tuple[MemberDefinition, ...] = ()
    supports: Tuple[SupportDefinition, ...] = ()
    load_cases: Tuple[LoadCase, ...] = ()
    loads: Tuple[Load, ...] = ()
    schema_version: str = SCHEMA_VERSION


@dataclass(frozen=True)
class GeometryRef:
    """Read-only view of the source geometry the definitions refer to."""
    node_ids: frozenset
    members: Dict[int, Tuple[int, int, Optional[float]]]   # id -> (start, end, length in m)


# ---------------------------------------------------------------- validation results
@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: str
    location: str
    message: str
    ids: Tuple = ()

    def sort_key(self):
        return (_SEVERITY_ORDER[self.severity], self.code, self.location, self.message)


@dataclass(frozen=True)
class ValidationReport:
    status: str
    diagnostics: Tuple[Diagnostic, ...]
    disclaimer: str = DISCLAIMER

    def of(self, severity: str) -> List[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == severity]

    @property
    def errors(self) -> List[Diagnostic]:
        return self.of(ERROR)

    @property
    def missing(self) -> List[Diagnostic]:
        return self.of(MISSING)

    @property
    def warnings(self) -> List[Diagnostic]:
        return self.of(WARNING)

    def codes(self) -> List[str]:
        return sorted({d.code for d in self.diagnostics})

    def summary(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for d in self.diagnostics:
            out[d.code] = out.get(d.code, 0) + 1
        return dict(sorted(out.items()))

    def to_dict(self) -> dict:
        return {"status": self.status, "disclaimer": self.disclaimer,
                "diagnostics": [{"code": d.code, "severity": d.severity, "location": d.location,
                                 "message": d.message, "ids": list(d.ids)}
                                for d in self.diagnostics]}


# ---------------------------------------------------------------- validation
def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_int_id(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_text_id(v) -> bool:
    return isinstance(v, str) and v.strip() != "" and v == v.strip()


def _has_source(p) -> bool:
    return isinstance(p, Provenance) and isinstance(p.source, str) and p.source.strip() != ""


def _known(sv) -> bool:
    return isinstance(sv, SourcedValue) and sv.known


def _states(x) -> tuple:
    """Release / restraint states as a tuple; anything malformed counts as unknown."""
    return tuple(x) if isinstance(x, (tuple, list)) else ()


def _ids_text(ids, limit=5) -> str:
    ids = sorted(ids, key=lambda x: (str(type(x)), x))
    head = ", ".join(str(i) for i in ids[:limit])
    return head + (f" … ({len(ids)} in total)" if len(ids) > limit else "")


class _Collector:
    def __init__(self):
        self.items: List[Diagnostic] = []

    def add(self, code, severity, location, message, ids=()):
        self.items.append(Diagnostic(code, severity, location, message, tuple(ids)))


def _check_value(c: _Collector, loc: str, label: str, sv, kind: str, positive=False,
                 required_provenance=True) -> Optional[float]:
    """Validate one SourcedValue.  Returns its SI value when known and valid."""
    if not isinstance(sv, SourcedValue):
        c.add("AM208", ERROR, loc, f"{label} must be a SourcedValue (use SourcedValue.unknown() "
              "for an unknown value)")
        return None
    if not sv.known:
        return None
    ok = True
    if not _is_number(sv.value) or not math.isfinite(float(sv.value)):
        c.add("AM201", ERROR, loc, f"{label} = {sv.value!r} is not a finite number")
        ok = False
    elif positive and sv.value <= 0:
        c.add("AM202", ERROR, loc, f"{label} = {sv.value!r} must be greater than zero")
        ok = False
    if sv.unit not in UNITS[kind]:
        c.add("AM203", ERROR, loc, f"{label} unit {sv.unit!r} is not a recognised {kind} unit "
              f"({', '.join(UNITS[kind])})")
        ok = False
    if required_provenance and not _has_source(sv.provenance):
        c.add("AM204", ERROR, loc, f"{label} has a value but no provenance (state its source)")
        ok = False
    return float(sv.value) * UNITS[kind][sv.unit] if ok else None


def _duplicates(values) -> List:
    seen, dup = set(), []
    for v in values:
        key = (type(v).__name__, v)
        if key in seen and v not in dup:
            dup.append(v)
        seen.add(key)
    return dup


def validate(model: AnalysisModel, geometry: GeometryRef) -> ValidationReport:
    """Validate analysis definitions against the (read-only) source geometry."""
    c = _Collector()

    # --- identifiers ----------------------------------------------------
    for kind, items, attr, check in (("material", model.materials, "id", _is_text_id),
                                     ("section", model.sections, "id", _is_text_id),
                                     ("member definition", model.members, "member_id", _is_int_id),
                                     ("support", model.supports, "node_id", _is_int_id),
                                     ("load case", model.load_cases, "id", _is_text_id),
                                     ("load", model.loads, "id", _is_text_id)):
        values = [getattr(x, attr) for x in items]
        for v in values:
            if not check(v):
                c.add("AM107", ERROR, f"{kind} {v!r}", f"invalid {kind} identifier {v!r}")
        code = {"material": "AM101", "section": "AM102", "member definition": "AM103",
                "support": "AM104", "load case": "AM105", "load": "AM106"}[kind]
        for v in _duplicates(values):
            c.add(code, ERROR, f"{kind} {v}", f"duplicate {kind} identifier {v!r}")

    materials = {m.id: m for m in model.materials if _is_text_id(m.id)}
    sections = {s.id: s for s in model.sections if _is_text_id(s.id)}

    # --- materials --------------------------------------------------------
    for m in model.materials:
        loc = f"material {m.id}"
        E = _check_value(c, loc, "E", m.E, "stress", positive=True)
        G = _check_value(c, loc, "G", m.G, "stress", positive=True)
        _check_value(c, loc, "density", m.density, "density", positive=True)
        if E is not None and G is not None:
            nu = E / (2.0 * G) - 1.0
            if not (0.0 <= nu <= 0.5):
                c.add("AM501", WARNING, loc, f"implied Poisson's ratio E/(2G) - 1 = {nu:.3f} is "
                      "outside 0 to 0.5; check E and G and their units")

    # --- sections ---------------------------------------------------------
    for s in model.sections:
        loc = f"section {s.id}"
        _check_value(c, loc, "A", s.A, "area", positive=True)
        Is = _check_value(c, loc, "I_strong", s.I_strong, "inertia", positive=True)
        Iw = _check_value(c, loc, "I_weak", s.I_weak, "inertia", positive=True)
        _check_value(c, loc, "J", s.J, "inertia", positive=True)
        if Is is not None and Iw is not None and Iw > Is * (1 + 1e-12):
            c.add("AM502", WARNING, loc, "I_weak is larger than I_strong; check the axis labels")

    # --- member definitions ----------------------------------------------
    defined = {}
    for md in model.members:
        loc = f"member {md.member_id}"
        if _is_int_id(md.member_id):
            defined.setdefault(md.member_id, md)
            if md.member_id not in geometry.members:
                c.add("AM301", ERROR, loc, "defines a member that is not in the source geometry")
        if md.material is not None and md.material not in materials:
            c.add("AM302", ERROR, loc, f"references undefined material {md.material!r}")
        if md.section is not None and md.section not in sections:
            c.add("AM303", ERROR, loc, f"references undefined section {md.section!r}")
        _check_value(c, loc, "beta", md.beta, "angle")
        for end, rel in (("i", md.release_i), ("j", md.release_j)):
            if not (isinstance(rel, tuple) and len(rel) == 6 and all(r in RELEASE_STATES for r in rel)):
                c.add("AM401", ERROR, loc, f"release_{end} must be 6 states from {RELEASE_STATES} "
                      f"over {END_FORCE_NAMES}, got {rel!r}")
            elif any(rel[k] == RELEASED for k in (0, 1, 2)):
                c.add("AM406", ERROR, loc, f"release_{end} releases a force component (N, Vy or Vz); "
                      "only moment and torsion releases are supported by a frame element")
        rel_ok = all(len(_states(r)) == 6 for r in (md.release_i, md.release_j))
        if rel_ok:
            md_rel_i, md_rel_j = _states(md.release_i), _states(md.release_j)
        if rel_ok and md_rel_i[3] == RELEASED and md_rel_j[3] == RELEASED:
            c.add("AM407", ERROR, loc, "torsion released at both ends (the member cannot carry torsion)")
        assigns = (md.material is not None or md.section is not None or
                   (rel_ok and any(r != UNKNOWN for r in md_rel_i + md_rel_j)))
        if assigns and not _has_source(md.provenance):
            c.add("AM204", ERROR, loc, "material / section / release assignment has no provenance")

    # --- supports -----------------------------------------------------------
    for s in model.supports:
        loc = f"support at node {s.node_id}"
        if _is_int_id(s.node_id) and s.node_id not in geometry.node_ids:
            c.add("AM304", ERROR, loc, "support on a node that is not in the source geometry")
        if not (isinstance(s.restraints, tuple) and len(s.restraints) == 6 and
                all(r in RESTRAINT_STATES for r in s.restraints)):
            c.add("AM402", ERROR, loc, f"restraints must be 6 states from {RESTRAINT_STATES} over "
                  f"{DOF_NAMES}, got {s.restraints!r}")
            continue
        if any(r != UNKNOWN for r in s.restraints) and not _has_source(s.provenance):
            c.add("AM204", ERROR, loc, "restraint states are given without provenance")
        unknown = [DOF_NAMES[k] for k, r in enumerate(s.restraints) if r == UNKNOWN]
        if unknown:
            c.add("AM606", MISSING, loc, f"restraint unknown for {', '.join(unknown)} "
                  "(a support location does not define its restraints)", ids=(s.node_id,))

    # --- load cases and loads ----------------------------------------------
    cases = {lc.id: lc for lc in model.load_cases if _is_text_id(lc.id)}
    for lc in model.load_cases:
        if not _has_source(lc.provenance):
            c.add("AM204", ERROR, f"load case {lc.id}", "load case has no provenance (its basis, "
                  "e.g. the design code clause or loading document)")
    loaded_cases = set()
    self_weight = False
    for ld in model.loads:
        loc = f"load {ld.id}"
        if ld.case not in cases:
            c.add("AM306", ERROR, loc, f"references undefined load case {ld.case!r}")
        else:
            loaded_cases.add(ld.case)
        if ld.kind not in LOAD_TYPES:
            c.add("AM403", ERROR, loc, f"unknown load type {ld.kind!r}; use one of {LOAD_TYPES}")
            continue
        if ld.kind == NODAL:
            if not (_is_int_id(ld.target) and ld.target in geometry.node_ids):
                c.add("AM305", ERROR, loc, f"nodal load on node {ld.target!r}, which is not in the "
                      "source geometry")
            kind = NODAL_DIRECTIONS.get(ld.direction)
            if kind is None:
                c.add("AM404", ERROR, loc, f"nodal direction {ld.direction!r} must be one of "
                      f"{tuple(NODAL_DIRECTIONS)}")
                kind = "force"
        elif ld.kind in (UNIFORM, POINT):
            if not (_is_int_id(ld.target) and ld.target in geometry.members):
                c.add("AM305", ERROR, loc, f"member load on member {ld.target!r}, which is not in "
                      "the source geometry")
            if ld.system not in ("global", "local"):
                c.add("AM405", ERROR, loc, f"load system must be 'global' or 'local', got {ld.system!r}")
            else:
                axes = GLOBAL_AXES if ld.system == "global" else LOCAL_AXES
                if ld.direction not in axes:
                    c.add("AM404", ERROR, loc, f"{ld.system} direction {ld.direction!r} must be "
                          f"one of {axes}")
            kind = "line_force" if ld.kind == UNIFORM else "force"
            if ld.kind == POINT:
                a = _check_value(c, loc, "position", ld.position, "length")
                if isinstance(ld.position, SourcedValue) and not ld.position.known:
                    c.add("AM209", ERROR, loc, "point load needs a known position along the member")
                elif a is not None and _is_int_id(ld.target) and ld.target in geometry.members:
                    L = geometry.members[ld.target][2]
                    if L is not None and not (0.0 <= a <= L * (1 + 1e-12)):
                        c.add("AM307", ERROR, loc, f"position {a:.6g} m is outside the member "
                              f"(0 to {L:.6g} m)")
        else:                                         # self-weight
            self_weight = True
            if ld.direction not in GLOBAL_AXES:
                c.add("AM404", ERROR, loc, f"self-weight direction {ld.direction!r} must be one "
                      f"of {GLOBAL_AXES}")
            kind = "factor"
        if isinstance(ld.value, SourcedValue) and not ld.value.known:
            c.add("AM209", ERROR, loc, "a load needs a known value; leave it out if its value is "
                  "not known (unknown loads are reported as missing, never as zero)")
        else:
            _check_value(c, loc, "value", ld.value, kind)
    for lc in model.load_cases:
        if _is_text_id(lc.id) and lc.id not in loaded_cases:
            c.add("AM503", WARNING, f"load case {lc.id}", "contains no loads; this is not evidence "
                  "that the load is zero")

    # --- completeness (MISSING): what an analysis would still need -----------
    geo_ids = sorted(geometry.members)
    used_materials, used_sections = set(), set()
    no_mat, no_sec, no_beta, no_rel = [], [], [], []
    for mid in geo_ids:
        md = defined.get(mid)
        if md is None or md.material is None:
            no_mat.append(mid)
        else:
            used_materials.add(md.material)
        if md is None or md.section is None:
            no_sec.append(mid)
        else:
            used_sections.add(md.section)
        if md is None or not _known(md.beta):
            no_beta.append(mid)
        rel = () if md is None else _states(md.release_i) + _states(md.release_j)
        if len(rel) != 12 or any(r == UNKNOWN for r in rel):
            no_rel.append(mid)
    total = len(geo_ids)
    for code, ids, what in (("AM601", no_mat, "material unknown"),
                            ("AM602", no_sec, "section unknown"),
                            ("AM603", no_beta, "orientation (beta) unknown"),
                            ("AM604", no_rel, "end releases unknown")):
        if ids:
            c.add(code, MISSING, "members", f"{len(ids)} of {total} members: {what} "
                  f"(e.g. {_ids_text(ids)})", ids=tuple(ids))
    for mid_ in sorted(used_materials & set(materials)):
        m = materials[mid_]
        miss = [n for n, v in (("E", m.E), ("G", m.G)) if not _known(v)]
        if self_weight and not _known(m.density):
            miss.append("density (needed for self-weight)")
        if miss:
            c.add("AM610", MISSING, f"material {mid_}", f"unknown property: {', '.join(miss)}")
    for sid in sorted(used_sections & set(sections)):
        s = sections[sid]
        miss = [n for n, v in (("A", s.A), ("I_strong", s.I_strong), ("I_weak", s.I_weak),
                               ("J", s.J)) if not _known(v)]
        if miss:
            c.add("AM611", MISSING, f"section {sid}", f"unknown property: {', '.join(miss)}")
    for mid_ in sorted(set(materials) - used_materials):
        c.add("AM504", WARNING, f"material {mid_}", "defined but not used by any member")
    for sid in sorted(set(sections) - used_sections):
        c.add("AM504", WARNING, f"section {sid}", "defined but not used by any member")
    if not model.supports:
        c.add("AM607", MISSING, "supports", "no supports are defined; the restraint conditions "
              "are unknown")
    if not model.load_cases:
        c.add("AM608", MISSING, "load cases", "no load cases are defined; the loads are unknown "
              "(not zero)")

    diags = tuple(sorted(c.items, key=Diagnostic.sort_key))
    status = INVALID if any(d.severity == ERROR for d in diags) else (
        INCOMPLETE if any(d.severity == MISSING for d in diags) else COMPLETE)
    return ValidationReport(status, diags)


# ---------------------------------------------------------------- bridge (read-only)
def geometry_from_bridge(data) -> GeometryRef:
    """Read-only geometry view of the loaded BridgeData (nothing is modified)."""
    return GeometryRef(frozenset(data.node_rows),
                       {mid: (r["start"], r["end"], r.get("length"))
                        for mid, r in data.member_rows.items()})


def bridge_analysis_definitions(data) -> AnalysisModel:
    """The analysis definitions the bridge source actually provides: none of its
    engineering values.  Members get unknown material, section, orientation and
    releases (the source's "UNASSIGNED" labels are not references); each support
    location gets six UNKNOWN restraints, whatever its source text says; there are
    no load cases (the source has no load structure).  Nothing is invented."""
    members = []
    for mid in sorted(data.member_rows):
        r = data.member_rows[mid]
        labels = [f"{k}={r.get(k)!r}" for k in ("section_id", "material_id")
                  if str(r.get(k) or "").strip().upper() not in UNASSIGNED_VALUES]
        note = ("source labels without sourced properties: " + ", ".join(labels)) if labels else \
            "source: section and material UNASSIGNED"
        members.append(MemberDefinition(mid, note=note))
    supports = []
    for s in getattr(data.model, "support_locations", []):
        raw = getattr(s, "restraint_raw", None)
        supports.append(SupportDefinition(
            s.node_id, note=f"source restraint text {raw!r} not interpreted; "
                            "location only, restraints unknown"))
    name = (data.metadata or {}).get("name") or "bridge"
    return AnalysisModel(f"{name} (from source; no analysis definitions supplied)",
                         members=tuple(members), supports=tuple(supports))
