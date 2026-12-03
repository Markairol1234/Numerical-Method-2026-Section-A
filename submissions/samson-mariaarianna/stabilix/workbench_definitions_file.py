"""JSON definitions file for the analysis model: format, loader and template (2026-11-06).

Reads a `bridge-definitions/1` JSON file, builds the existing (frozen)
`workbench_analysis_model` objects, expands group assignments to individual
members and runs the existing `am.validate()`.  Nothing here writes into the
source geometry or imports the solver.

Rules
- Unknown stays unknown.  A null value, material, section or provenance is passed
  on as unknown; no default is ever substituted, so an incomplete file validates
  INCOMPLETE (or INVALID), never COMPLETE.
- Values keep the unit they are given in (no conversion here) and their sources.
- Every provenance states its basis: "source" (a document, drawing or standard) or
  "assumption" (an engineering assumption, which must name who approved it).  An
  assumption is kept visible: its source text is prefixed "ASSUMPTION: ", the
  approval goes into the note, and the loader lists every place one is used.
- Two layers of checks.  Problems with the file itself (bad JSON, unknown or missing
  keys, wrong types, unknown groups ...) raise DefinitionsFileError with every
  problem listed (codes DF1xx / DF2xx).  Engineering completeness and consistency
  (units, references, duplicate IDs, unknown values ...) are reported by
  am.validate() (codes AM...) in the returned report.
- Frame: the file is written in the bridge source frame BRIDGE_ZUP (X along the
  bridge, Y transverse, Z up).  Load directions and restraint order are therefore
  bridge-frame; the model must go through workbench_frame_conversion before it can
  be given to the solver (which uses REV03_YUP).  Nothing is converted here.
- Self-weight loads are accepted as definitions (kind "self_weight") but are not
  converted into nodal loads; the solver currently rejects them.

File format (all keys listed; anything else is rejected)
{
  "format": "bridge-definitions/1",            required
  "schema_version": "4.2.0",                   required, = am.SCHEMA_VERSION
  "frame": "BRIDGE_ZUP",                       required
  "name": "...",                               required, non-empty
  "description": "...", "geometry_source": "...",           optional text
  "materials":  [{"id", "E", "G", "density", "name"?}],
  "sections":   [{"id", "A", "I_strong", "I_weak", "J", "name"?}],
  "group_assignments": [{"group", "material", "section", "beta",
                         "release_i", "release_j", "provenance", "note"?}],
                one entry for every member group of the geometry, exactly once
  "member_overrides": [{"member", "material"?, "section"?, "beta"?,
                        "release_i"?, "release_j"?, "provenance"?, "note"?}],
                replaces the group's value for one member (absent key = keep group value)
  "supports":   [{"node", "restraints", "provenance", "note"?}],
  "load_cases": [{"id", "provenance", "title"?, "category"?}],
  "loads":      [{"id", "case", "kind", "direction", "value",
                  "target"?, "position"?, "system"?}]
}
value object : {"value": number | null, "unit": text | null, "provenance": provenance | null,
                "note"?: text}            (null value = unknown)
provenance   : {"basis": "source" | "assumption", "source": text,
                "reference"?: text, "note"?: text, "approved_by"?: text}
                (approved_by is required when basis is "assumption")
material / section ids are text; material / section references are text or null (unknown)
release_i / release_j : 6 states over (N, Vy, Vz, T, My, Mz): "connected" | "released" | "unknown"
restraints            : 6 states over (UX, UY, UZ, RX, RY, RZ): "restrained" | "free" | "unknown"
Units are the spellings in am.UNITS (e.g. GPa, MPa, kg/m3, m2, mm2, m4, mm4, deg, rad).

A basic self-weight case would be written as
  "load_cases": [{"id": "SW", "title": "Self-weight", "category": "dead", "provenance": {...}}],
  "loads": [{"id": "SW-1", "case": "SW", "kind": "self_weight", "direction": "Z",
             "value": {"value": -1, "unit": "1", "provenance": {...}}}]
and needs a known density for every material in use.

Command line
  python -B workbench_definitions_file.py template OUT.json   write a new template (never overwrites)
  python -B workbench_definitions_file.py check FILE.json     load against the bridge and report
"""
from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

import workbench_analysis_model as am
import workbench_frame_conversion as wfc

FORMAT = "bridge-definitions/1"
FRAME = wfc.BRIDGE_FRAME
HERE = Path(__file__).resolve().parent
TEMPLATE_PATH = HERE / "definitions" / "sydney_harbour_bridge.template.json"
ASSUMPTION_PREFIX = "ASSUMPTION: "
BASES = ("source", "assumption")

_TOP_REQUIRED = ("format", "schema_version", "frame", "name", "materials", "sections",
                 "group_assignments", "member_overrides", "supports", "load_cases", "loads")
_TOP_OPTIONAL = ("description", "geometry_source")
_VALUE_KEYS = (("value", "unit", "provenance"), ("note",))
_PROV_KEYS = (("basis", "source"), ("reference", "note", "approved_by"))
_MATERIAL_KEYS = (("id", "E", "G", "density"), ("name",))
_SECTION_KEYS = (("id", "A", "I_strong", "I_weak", "J"), ("name",))
_GROUP_KEYS = (("group", "material", "section", "beta", "release_i", "release_j", "provenance"),
               ("note",))
_OVERRIDE_KEYS = (("member",), ("material", "section", "beta", "release_i", "release_j",
                                "provenance", "note"))
_SUPPORT_KEYS = (("node", "restraints", "provenance"), ("note",))
_CASE_KEYS = (("id", "provenance"), ("title", "category"))
_LOAD_KEYS = (("id", "case", "kind", "direction", "value"), ("target", "position", "system"))


# ---------------------------------------------------------------- results and errors
@dataclass(frozen=True)
class Problem:
    code: str
    location: str
    message: str


class DefinitionsFileError(ValueError):
    """The file cannot be turned into definitions; `problems` lists every reason."""

    def __init__(self, problems: Sequence[Problem]):
        self.problems = tuple(problems)
        super().__init__("; ".join(f"{p.code} {p.location}: {p.message}" for p in self.problems))


@dataclass(frozen=True)
class LoadedDefinitions:
    path: Optional[str]
    name: str
    frame: str
    model: am.AnalysisModel
    report: am.ValidationReport
    assumptions: Tuple[str, ...]          # where an approved assumption is used (sorted)
    member_groups: Dict[int, str]


# ---------------------------------------------------------------- strict JSON
def _pairs(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"duplicate key {k!r}")
        out[k] = v
    return out


def _no_constant(token):
    raise ValueError(f"{token} is not allowed (values must be finite numbers or null)")


def parse_text(text: str) -> dict:
    """Strict JSON: duplicate keys, NaN and Infinity are rejected; top level must be an object."""
    try:
        doc = json.loads(text, object_pairs_hook=_pairs, parse_constant=_no_constant)
    except ValueError as exc:                 # JSONDecodeError is a ValueError
        raise DefinitionsFileError([Problem("DF101", "file", f"not valid JSON: {exc}")]) from None
    if not isinstance(doc, dict):
        raise DefinitionsFileError([Problem("DF102", "file", "the top level must be a JSON object")])
    return doc


# ---------------------------------------------------------------- builder
def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class _Builder:
    def __init__(self):
        self.problems: List[Problem] = []
        self.assumptions = set()

    def add(self, code, loc, msg):
        self.problems.append(Problem(code, loc, msg))

    def obj(self, o, loc, keys) -> bool:
        """o must be an object with the required keys and no others."""
        required, optional = keys
        if not isinstance(o, dict):
            self.add("DF102", loc, "must be a JSON object")
            return False
        ok = True
        for k in required:
            if k not in o:
                self.add("DF103", loc, f"missing required key {k!r}")
                ok = False
        for k in o:
            if k not in required and k not in optional:
                self.add("DF104", loc, f"unknown key {k!r} (allowed: {', '.join(required + optional)})")
                ok = False
        return ok

    def text(self, o, key, loc, nullable=False, nonempty=False, default=None):
        v = o.get(key, default)
        if v is None and nullable:
            return None
        if not isinstance(v, str) or (nonempty and not v.strip()):
            kind = "non-empty text" if nonempty else "text"
            self.add("DF102", f"{loc}.{key}", f"must be {kind}{' or null' if nullable else ''}, got {v!r}")
            return None
        return v

    def int_id(self, o, key, loc, nullable=False):
        v = o.get(key)
        if v is None and nullable:
            return None
        if not _is_int(v):
            self.add("DF102", f"{loc}.{key}", f"must be an integer{' or null' if nullable else ''}, got {v!r}")
            return None
        return v

    def states(self, o, key, loc):
        v = o.get(key)
        if not (isinstance(v, list) and all(isinstance(s, str) for s in v)):
            self.add("DF102", f"{loc}.{key}", f"must be a list of state names, got {v!r}")
            return am.UNKNOWN_RELEASES
        return tuple(v)                       # count and names are checked by am.validate

    def provenance(self, p, loc, where) -> Optional[am.Provenance]:
        if p is None:
            return None
        if not self.obj(p, loc, _PROV_KEYS):
            return None
        basis, source = p.get("basis"), p.get("source")
        ok = True
        if basis not in BASES:
            self.add("DF106", f"{loc}.basis", f"must be one of {BASES}, got {basis!r}")
            ok = False
        if not (isinstance(source, str) and source.strip()):
            self.add("DF106", f"{loc}.source", "must be non-empty text naming the source or assumption")
            ok = False
        ref = self.text(p, "reference", loc, default="")
        note = self.text(p, "note", loc, default="")
        approved = p.get("approved_by")
        if approved is not None and not isinstance(approved, str):
            self.add("DF102", f"{loc}.approved_by", f"must be text, got {approved!r}")
            ok = False
        if basis == "assumption" and not (isinstance(approved, str) and approved.strip()):
            self.add("DF106", f"{loc}.approved_by", "an assumption must name who approved it")
            ok = False
        if not ok or ref is None or note is None:
            return None
        if approved:
            note = f"{note}; approved by {approved}" if note else f"approved by {approved}"
        if basis == "assumption":
            self.assumptions.add(where)
            source = ASSUMPTION_PREFIX + source
        return am.Provenance(source, ref, note)

    def value(self, v, loc, where) -> am.SourcedValue:
        if not self.obj(v, loc, _VALUE_KEYS):
            return am.UNKNOWN_VALUE
        num, unit = v.get("value"), v.get("unit")
        if num is not None and not _is_num(num):
            self.add("DF102", f"{loc}.value", f"must be a finite number or null (unknown), got {num!r}")
            num = None
        if unit is not None and not isinstance(unit, str):
            self.add("DF102", f"{loc}.unit", f"must be text or null, got {unit!r}")
            unit = None
        note = self.text(v, "note", loc, default="") or ""
        prov = self.provenance(v.get("provenance"), f"{loc}.provenance", where)
        return am.SourcedValue(num, unit, prov, note)

    def items(self, doc, key):
        v = doc.get(key)
        if not isinstance(v, list):
            if key in doc:
                self.add("DF102", key, f"must be a list, got {type(v).__name__}")
            return []
        return v


def _member_fields(b: _Builder, o, loc, where, keys):
    """Material, section, beta, releases, provenance and note present in `o` (by key)."""
    out = {}
    if "material" in keys:
        out["material"] = b.text(o, "material", loc, nullable=True)
    if "section" in keys:
        out["section"] = b.text(o, "section", loc, nullable=True)
    if "beta" in keys:
        out["beta"] = b.value(o["beta"], f"{loc}.beta", f"{where} beta")
    for end in ("release_i", "release_j"):
        if end in keys:
            out[end] = b.states(o, end, loc)
    if "provenance" in keys:
        out["provenance"] = b.provenance(o["provenance"], f"{loc}.provenance", where)
    if "note" in keys:
        out["note"] = b.text(o, "note", loc) or ""
    return out


def build_model(doc: dict, member_groups: Mapping[int, str]):
    """(AnalysisModel, assumptions) from a parsed document; DefinitionsFileError on problems."""
    b = _Builder()
    if not b.obj(doc, "file", (_TOP_REQUIRED, _TOP_OPTIONAL)):
        pass                                     # keep going: report every problem at once
    for key, want in (("format", FORMAT), ("schema_version", am.SCHEMA_VERSION), ("frame", FRAME)):
        if key in doc and doc[key] != want:
            b.add("DF105", key, f"must be {want!r}, got {doc[key]!r}")
    name = b.text(doc, "name", "file", nonempty=True) if "name" in doc else None
    for key in _TOP_OPTIONAL:
        if key in doc:
            b.text(doc, key, "file")

    materials = []
    for k, m in enumerate(b.items(doc, "materials")):
        loc = f"materials[{k}]"
        if b.obj(m, loc, _MATERIAL_KEYS):
            mid = b.text(m, "id", loc)
            where = f"material {mid}"
            materials.append(am.Material(
                mid, *(b.value(m[f], f"{loc}.{f}", f"{where} {f}") for f in ("E", "G", "density")),
                name=b.text(m, "name", loc, default="") or ""))

    sections = []
    for k, s in enumerate(b.items(doc, "sections")):
        loc = f"sections[{k}]"
        if b.obj(s, loc, _SECTION_KEYS):
            sid = b.text(s, "id", loc)
            where = f"section {sid}"
            sections.append(am.Section(
                sid, *(b.value(s[f], f"{loc}.{f}", f"{where} {f}") for f in ("A", "I_strong", "I_weak", "J")),
                name=b.text(s, "name", loc, default="") or ""))

    # --- group assignments: every geometry group exactly once
    geometry_groups = set(member_groups.values())
    groups: Dict[str, dict] = {}
    for k, g in enumerate(b.items(doc, "group_assignments")):
        loc = f"group_assignments[{k}]"
        if not b.obj(g, loc, _GROUP_KEYS):
            continue
        gname = b.text(g, "group", loc, nonempty=True)
        if gname is None:
            continue
        fields = _member_fields(b, g, loc, f"group {gname}", g.keys())
        if gname not in geometry_groups:
            b.add("DF201", loc, f"group {gname!r} is not a member group of the geometry "
                  f"({', '.join(sorted(geometry_groups))})")
        elif gname in groups:
            b.add("DF202", loc, f"group {gname!r} is listed more than once")
        else:
            groups[gname] = fields
    if "group_assignments" in doc and isinstance(doc["group_assignments"], list):
        for gname in sorted(geometry_groups - set(groups)):
            if not any(isinstance(g, dict) and g.get("group") == gname for g in doc["group_assignments"]):
                b.add("DF203", "group_assignments", f"group {gname!r} has no entry (list every group; "
                      "use null values for unknowns)")

    overrides: Dict[int, dict] = {}
    for k, o in enumerate(b.items(doc, "member_overrides")):
        loc = f"member_overrides[{k}]"
        if not b.obj(o, loc, _OVERRIDE_KEYS):
            continue
        mid = b.int_id(o, "member", loc)
        if mid is None:
            continue
        fields = _member_fields(b, o, loc, f"member {mid}", o.keys())
        if mid not in member_groups:
            b.add("DF204", loc, f"member {mid} is not in the geometry")
        elif mid in overrides:
            b.add("DF205", loc, f"member {mid} is overridden more than once")
        else:
            overrides[mid] = fields

    members = []
    for mid in sorted(member_groups):
        gname = member_groups[mid]
        g = groups.get(gname, {})
        ov = overrides.get(mid, {})
        f = {key: ov[key] if key in ov else g.get(key) for key in
             ("material", "section", "beta", "release_i", "release_j", "provenance")}
        note = f"group {gname}"
        if g.get("note"):
            note += f"; {g['note']}"
        if ov.get("note"):
            note += f"; override: {ov['note']}"
        members.append(am.MemberDefinition(
            mid, f["material"], f["section"],
            am.UNKNOWN_VALUE if f["beta"] is None else f["beta"],
            am.UNKNOWN_RELEASES if f["release_i"] is None else f["release_i"],
            am.UNKNOWN_RELEASES if f["release_j"] is None else f["release_j"],
            f["provenance"], note))

    supports = []
    for k, s in enumerate(b.items(doc, "supports")):
        loc = f"supports[{k}]"
        if b.obj(s, loc, _SUPPORT_KEYS):
            node = b.int_id(s, "node", loc)
            supports.append(am.SupportDefinition(
                node, b.states(s, "restraints", loc),
                b.provenance(s["provenance"], f"{loc}.provenance", f"support at node {node}"),
                b.text(s, "note", loc, default="") or ""))

    cases = []
    for k, c in enumerate(b.items(doc, "load_cases")):
        loc = f"load_cases[{k}]"
        if b.obj(c, loc, _CASE_KEYS):
            cid = b.text(c, "id", loc)
            cases.append(am.LoadCase(cid, b.text(c, "title", loc, default="") or "",
                                     b.text(c, "category", loc, default="") or "",
                                     b.provenance(c["provenance"], f"{loc}.provenance", f"load case {cid}")))

    loads = []
    for k, ld in enumerate(b.items(doc, "loads")):
        loc = f"loads[{k}]"
        if not b.obj(ld, loc, _LOAD_KEYS):
            continue
        lid = b.text(ld, "id", loc)
        position = (b.value(ld["position"], f"{loc}.position", f"load {lid} position")
                    if ld.get("position") is not None else am.UNKNOWN_VALUE)
        loads.append(am.Load(
            lid, b.text(ld, "case", loc), b.text(ld, "kind", loc), b.text(ld, "direction", loc),
            b.value(ld["value"], f"{loc}.value", f"load {lid} value"),
            b.int_id(ld, "target", loc, nullable=True), position,
            b.text(ld, "system", loc, default="global")))

    if b.problems:
        raise DefinitionsFileError(b.problems)
    model = am.AnalysisModel(name, tuple(materials), tuple(sections), tuple(members),
                             tuple(supports), tuple(cases), tuple(loads))
    return model, tuple(sorted(b.assumptions))


# ---------------------------------------------------------------- loading
def load_text(text: str, geometry: am.GeometryRef, member_groups: Mapping[int, str],
              path: Optional[str] = None) -> LoadedDefinitions:
    """Load definitions from JSON text and validate them against the geometry."""
    if set(member_groups) != set(geometry.members):
        raise ValueError("member_groups must name the group of every geometry member, and only those")
    doc = parse_text(text)
    model, assumptions = build_model(doc, member_groups)
    return LoadedDefinitions(path, model.name, doc["frame"], model, am.validate(model, geometry),
                             assumptions, dict(member_groups))


def load_file(path, geometry: am.GeometryRef, member_groups: Mapping[int, str]) -> LoadedDefinitions:
    p = Path(path)
    try:
        text = p.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise DefinitionsFileError([Problem("DF100", str(p), f"cannot read the file as UTF-8 text: {exc}")]) \
            from None
    return load_text(text, geometry, member_groups, str(p))


def bridge_member_groups(data) -> Dict[int, str]:
    return {mid: r["group"] for mid, r in data.member_rows.items()}


def load_for_bridge(path, data) -> LoadedDefinitions:
    """Load a definitions file against the loaded bridge (BridgeData; read only)."""
    return load_file(path, am.geometry_from_bridge(data), bridge_member_groups(data))


# ---------------------------------------------------------------- template
def _unknown() -> dict:
    return {"value": None, "unit": None, "provenance": None}


def template(data) -> dict:
    """A definitions document for the loaded bridge in which every engineering value is
    unknown (null).  Placeholder ids are only names; nothing is assigned."""
    name = (data.metadata or {}).get("name") or "bridge"
    groups = sorted(set(bridge_member_groups(data).values()))
    counts = {g: sum(1 for r in data.member_rows.values() if r["group"] == g) for g in groups}
    source_dir = Path(str(getattr(data.model, "source_dir", "") or ""))
    return {
        "format": FORMAT,
        "schema_version": am.SCHEMA_VERSION,
        "frame": FRAME,
        "name": f"{name} - analysis definitions",
        "description": ("TEMPLATE. Every engineering value is unknown (null). Enter a value only with "
                        "a documented source (basis 'source') or an explicitly approved assumption "
                        "(basis 'assumption' with 'approved_by'). Frame BRIDGE_ZUP: X along the "
                        "bridge, Y transverse, Z up. Placeholder materials and sections are unused "
                        "until a group refers to them."),
        "geometry_source": f"{source_dir.parent.name}/{source_dir.name}" if source_dir.name else "",
        "materials": [{"id": "MATERIAL_1", "name": "", "E": _unknown(), "G": _unknown(),
                       "density": _unknown()}],
        "sections": [{"id": f"SECTION_{g}", "name": "", "A": _unknown(), "I_strong": _unknown(),
                      "I_weak": _unknown(), "J": _unknown()} for g in groups],
        "group_assignments": [{"group": g, "material": None, "section": None, "beta": _unknown(),
                               "release_i": [am.UNKNOWN] * 6, "release_j": [am.UNKNOWN] * 6,
                               "provenance": None, "note": f"{counts[g]} members"} for g in groups],
        "member_overrides": [],
        "supports": [{"node": s.node_id, "restraints": [am.UNKNOWN] * 6, "provenance": None,
                      "note": (f"source restraint text {getattr(s, 'restraint_raw', None)!r}, status "
                               f"{getattr(s, 'status_raw', None)!r}; restraints not assigned")}
                     for s in getattr(data.model, "support_locations", [])],
        "load_cases": [],
        "loads": [],
    }


def template_text(data) -> str:
    return json.dumps(template(data), indent=2, ensure_ascii=True) + "\n"


# ---------------------------------------------------------------- command line
USAGE = ("usage:\n  python -B workbench_definitions_file.py template OUT.json\n"
         "  python -B workbench_definitions_file.py check FILE.json")


def main(argv: Optional[Sequence[str]] = None) -> int:
    """template: write a new template file (never overwrites; exit 0, or 2 on refusal).
    check: load against the bridge; exit 0 COMPLETE, 1 INCOMPLETE, 2 INVALID or file problems."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2 or args[0] not in ("template", "check"):
        print(USAGE)
        return 2
    import workbench_core as wc
    data = wc.load_bridge()
    path = Path(args[1])
    if args[0] == "template":
        if path.exists():
            print(f"{path} already exists; not overwritten")
            return 2
        with open(path, "x", encoding="utf-8", newline="\n") as fh:
            fh.write(template_text(data))
        print(f"template written to {path}")
        return 0
    try:
        res = load_for_bridge(path, data)
    except DefinitionsFileError as exc:
        print(f"FILE PROBLEMS in {path}:")
        for p in exc.problems:
            print(f"  {p.code} {p.location}: {p.message}")
        return 2
    r = res.report
    print(f"{path}\nstatus: {r.status}  ({len(r.errors)} errors, {len(r.missing)} missing, "
          f"{len(r.warnings)} warnings)\nmembers defined: {len(res.model.members)}")
    for d in r.diagnostics:
        print(f"  {d.severity:<7} {d.code} {d.location}: {d.message}")
    if res.assumptions:
        print("approved assumptions used at: " + ", ".join(res.assumptions))
    print(r.disclaimer)
    return {am.COMPLETE: 0, am.INCOMPLETE: 1}.get(r.status, 2)


if __name__ == "__main__":
    sys.exit(main())
