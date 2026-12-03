"""Read-only Model Definition inventory (Phase 3.6).

Organises what is present, missing or not established for cross-sections,
materials, supports / restraints and loads, from the loaded model records and
the source metadata.  It is a planning view, not an editor: it creates,
assigns, saves and infers nothing (no section sizes, material grades,
restraint types or load values), never reloads and imports no solver.
The Model Readiness assessment (workbench_readiness) stays the authoritative
readiness summary; the statuses here use the same vocabulary.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence

from workbench_readiness import INCOMPLETE, NOT_ASSESSED, UNKNOWN, VERIFIED, _assigned

STATUS_LABEL = {VERIFIED: "Verified from available data", INCOMPLETE: "Incomplete",
                UNKNOWN: "Unknown", NOT_ASSESSED: "Not assessed"}

LOAD_REQUIREMENTS = (
    ("Load types and magnitudes", "dead, superimposed dead, wind, temperature, "
                                  "seismic … with sourced magnitudes"),
    ("Load directions and coordinate system", "direction of every load in the model axes (X along, "
                                              "Y transverse, Z vertical — Z is inferred)"),
    ("Application locations", "nodes / members / areas the loads act on"),
    ("Load cases and combinations", "named cases and factored combinations from the governing code"),
    ("Units", "force and moment units consistent with the length unit (m)"),
    ("Source or engineering justification", "design code, drawings or a documented engineering basis"),
)

_TERMS = {"load": r"\bloads?\b|\bloading\b|\bload[ _-]?cases?\b",
          "section": r"\bsections?\b|\bcross[ -]?sections?\b|\bprofiles?\b",
          "material": r"\bmaterials?\b|\bsteel grade\b|\byield\b|\belastic modulus\b",
          "support": r"\bsupports?\b|\bbearings?\b|\brestraints?\b"}


@dataclass
class AssignmentInventory:
    kind: str                                   # "section" / "material"
    total: int
    assigned: int
    unassigned: int
    coverage: Optional[float]                   # None when not meaningful (no members)
    missing_by_group: Dict[str, List[int]]
    assigned_ids: List[int]
    distinct_values: List[str]
    malformed: List[str]
    status: str
    evidence: str
    missing: str
    needed: str
    can_establish: str
    cannot_establish: str
    next_action: str


@dataclass
class SupportEntry:
    node_id: object
    coords: Optional[tuple]
    restraint_raw: Optional[str]
    status_raw: Optional[str]
    restraint_status: str
    evidence: str
    missing: str


@dataclass
class SupportInventory:
    entries: List[SupportEntry]
    status: str
    evidence: str
    missing: str
    needed: str
    can_establish: str
    cannot_establish: str
    next_action: str


@dataclass
class LoadInventory:
    in_model: str
    in_metadata: str
    not_established: str
    checklist: List[tuple]
    status: str
    evidence: str
    next_action: str


@dataclass
class DefinitionInventory:
    sections: AssignmentInventory
    materials: AssignmentInventory
    supports: SupportInventory
    loads: LoadInventory
    summary: List[tuple] = field(default_factory=list)   # (category, status, coverage, next action)


# ------------------------------------------------------------------ assignments
def assignment_inventory(kind: str, records: Iterable) -> AssignmentInventory:
    """records: (member_id, group, value) per member."""
    total = assigned = 0
    missing: Dict[str, List[int]] = {}
    assigned_ids: List[int] = []
    values, malformed = set(), []
    for i, rec in enumerate(list(records or [])):
        if not (isinstance(rec, (tuple, list)) and len(rec) >= 3 and isinstance(rec[0], int)
                and not isinstance(rec[0], bool)):
            malformed.append(f"record #{i + 1}: {rec!r}")
            continue
        mid, group, value = rec[0], rec[1], rec[2]
        total += 1
        if _assigned(value):
            assigned += 1
            assigned_ids.append(mid)
            values.add(str(value).strip())
        else:
            missing.setdefault(group or "UNGROUPED", []).append(mid)
    for ids in missing.values():
        ids.sort()
    unassigned = total - assigned
    coverage = assigned / total if total else None
    word = "section" if kind == "section" else "material"
    props = ("dimensions, area, inertias, torsion constant and orientation" if kind == "section"
             else "elastic modulus, Poisson's ratio, density, yield / ultimate strength")
    if total == 0:
        status, evidence = UNKNOWN, f"no valid member records, so {word} coverage cannot be measured"
    elif unassigned:
        status = INCOMPLETE
        evidence = (f"{assigned} of {total} members have a {word} value; {unassigned} are UNASSIGNED "
                    f"or blank in the loaded records")
    else:
        status = NOT_ASSESSED
        evidence = (f"all {total} members carry a {word} name ({len(values)} distinct); a name is not a "
                    f"verified {word} definition")
    if malformed:
        evidence += f"; {len(malformed)} malformed record(s) not counted"
    return AssignmentInventory(
        kind, total, assigned, unassigned, coverage, missing, sorted(assigned_ids), sorted(values),
        malformed, status, evidence,
        missing=(f"{word} for {unassigned} member(s) in {len(missing)} group(s)" if unassigned
                 else f"verified {props} for every {word} name"),
        needed=f"a sourced {word} schedule per member / group with {props}",
        can_establish=f"which members carry a {word} value (from the loaded records)",
        cannot_establish=f"any {word} property: the workbench holds only the {word} name / ID text",
        next_action=(f"Obtain a verified {word} schedule (drawings / specifications) for the "
                     f"{unassigned} unassigned member(s)." if unassigned else
                     f"Confirm the properties behind each {word} name against sourced data."))


# ------------------------------------------------------------------ supports
def support_inventory(support_locations: Optional[Sequence], node_coords: Dict[int, tuple],
                      validation: Optional[dict] = None) -> SupportInventory:
    """support_locations: objects with node_id / restraint_raw / status_raw /
    restraint_defined (importer SupportLocation), or None if unavailable."""
    if support_locations is None:
        return SupportInventory([], UNKNOWN, "support data unavailable in the loaded model",
                                "support locations and restraint conditions",
                                "a supports source with locations and restraints",
                                "nothing about supports", "support locations and restraints",
                                "Provide a supports source.")
    entries = []
    for s in support_locations:
        nid = getattr(s, "node_id", None)
        raw = getattr(s, "restraint_raw", None)
        status_raw = getattr(s, "status_raw", None)
        defined = bool(getattr(s, "restraint_defined", False))
        coords = node_coords.get(nid) if isinstance(nid, int) else None
        if defined:
            rstat = "Text present, not interpreted"
            miss = "restraint text is not converted to restraint conditions or checked"
        else:
            rstat = f"Not defined ({raw or 'blank'})"
            miss = "restraint condition for each degree of freedom"
        ev = f"supports.csv restraint={raw!r}, status={status_raw!r}"
        if status_raw and "CONCEPTUAL" in str(status_raw).upper():
            ev += " — reported conceptual support location, not a verified support"
        else:
            ev += " — reported support location (not verified)"
        if coords is None:
            ev += "; node not found in the loaded nodes"
        entries.append(SupportEntry(nid, coords, raw, status_raw, rstat, ev, miss))
    vcount = None
    if isinstance(validation, dict) and "support_locations" in validation:
        vcount = validation.get("support_locations")
    extra = f"; validation.json reports support_locations = {vcount!r}" if vcount is not None else ""
    if not entries:
        status, evidence = INCOMPLETE, "no support locations in the loaded model" + extra
    elif any(not getattr(s, "restraint_defined", False) for s in support_locations):
        status = INCOMPLETE
        evidence = (f"{len(entries)} reported support location(s) (nodes "
                    f"{[e.node_id for e in entries]}); restraints not defined" + extra)
    else:
        status = NOT_ASSESSED
        evidence = f"{len(entries)} location(s) with restraint text (not interpreted)" + extra
    return SupportInventory(
        entries, status, evidence,
        missing="verified support locations and restraint conditions (fixity per degree of freedom)",
        needed="bearing / support drawings: location, type, released directions, stiffness if any",
        can_establish="which nodes the source reports as support locations, and their recorded text",
        cannot_establish="whether these are real supports, or any pinned / fixed / roller condition "
                         "(nothing is inferred from geometry or position)",
        next_action="Obtain bearing and support details from sourced drawings for each location.")


# ------------------------------------------------------------------ loads
def metadata_mentions(metadata, term: str) -> List[str]:
    """Paths/values in the metadata that mention a term (whole words only)."""
    pat = re.compile(_TERMS[term], re.IGNORECASE)
    hits: List[str] = []

    def walk(o, path):
        if isinstance(o, dict):
            for k, v in o.items():
                if pat.search(str(k)):
                    hits.append(f"{path}/{k}")
                walk(v, f"{path}/{k}")
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")
        elif o is not None and pat.search(str(o)):
            hits.append(f"{path} = {str(o)[:80]}")
    walk(metadata, "")
    return hits


def load_inventory(model, metadata) -> LoadInventory:
    has_schema = any(hasattr(model, a) for a in ("loads", "load_cases", "load_combinations"))
    if has_schema:
        loads = getattr(model, "loads", None) or getattr(model, "load_cases", None)
        in_model = f"the loaded model has a load structure with {len(loads or [])} record(s)"
    else:
        in_model = ("none: the loaded model schema has no load structure (the importer does not read "
                    "loads), so the workbench cannot represent load definitions")
    hits = metadata_mentions(metadata or {}, "load") if metadata is not None else None
    if hits is None:
        in_meta = "source metadata unavailable"
    elif hits:
        in_meta = f"metadata mentions loads at {hits} (text only; not load definitions)"
    else:
        in_meta = "model_metadata.json contains no load, loading or load-case entries"
    not_est = ("load completeness: the absence of loads in this workbench does NOT mean the structure "
               "has no loads; loads are simply not represented in the available schema")
    checklist = [(req, detail, "Not established") for req, detail in LOAD_REQUIREMENTS]
    status = NOT_ASSESSED if has_schema else UNKNOWN
    return LoadInventory(in_model, in_meta, not_est, checklist, status,
                         evidence=f"{in_model}; {in_meta}",
                         next_action="Identify the governing loading criteria (design code, load "
                                     "cases, combinations) and a documented source for each load.")


# ------------------------------------------------------------------ whole inventory
def build_inventory(data) -> DefinitionInventory:
    m = data.model
    members = list(m.members.values())
    sec = assignment_inventory("section", [(e.member_id, e.group, e.section_id) for e in members])
    mat = assignment_inventory("material", [(e.member_id, e.group, e.material_id) for e in members])
    coords = {n.node_id: (n.x, n.y, n.z) for n in m.nodes.values()}
    sup = support_inventory(getattr(m, "support_locations", None), coords,
                            getattr(m, "source_validation", None))
    lod = load_inventory(m, data.metadata)
    inv = DefinitionInventory(sec, mat, sup, lod)

    def cov(a):
        return f"{a.assigned} / {a.total}" + (f" ({a.coverage:.0%})" if a.coverage is not None else "")
    inv.summary = [
        ("Cross-sections", sec.status, cov(sec), sec.next_action),
        ("Materials", mat.status, cov(mat), mat.next_action),
        ("Supports & restraints", sup.status,
         f"{sum(1 for s in sup.entries if s.restraint_status.startswith('Text'))} / {len(sup.entries)} "
         f"restraints with text", sup.next_action),
        ("Loads & load cases", lod.status, "not measurable (no load schema)", lod.next_action),
    ]
    return inv
