"""Read-only Model Readiness Assessment (Phase 3.5).

Summarises what is verified, missing or unknown before the model could be
prepared for structural analysis.  It reads facts from the loaded model, the
Phase 3.3 inspector and the Phase 3.4 source audit; it assigns nothing,
repairs nothing, reloads nothing and imports no solver.

Statuses (missing information is never treated as a pass):
  VERIFIED      the specific check was performed and passed
  INCOMPLETE    required information is missing / assignments incomplete
  FAILED        an explicit check detected a problem
  UNKNOWN       the information or evidence is unavailable
  NOT ASSESSED  no applicable check exists in this workbench

Overall classification (first rule that applies; never "ready"):
  1. any FAILED                                -> Issues detected — review required
  2. an integrity category UNKNOWN / NOT ASSESSED
                                               -> Assessment incomplete — required evidence unavailable
  3. any definition category not VERIFIED      -> Incomplete — required model definitions are missing
  4. otherwise                                 -> Geometry checks passed — analysis readiness not established
No percentage score is used (there is no documented, defensible scoring method).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Sequence

VERIFIED, INCOMPLETE, FAILED, UNKNOWN, NOT_ASSESSED = (
    "VERIFIED", "INCOMPLETE", "FAILED", "UNKNOWN", "NOT ASSESSED")

ISSUES = "Issues detected — review required"
EVIDENCE_MISSING = "Assessment incomplete — required evidence unavailable"
DEFINITIONS_MISSING = "Incomplete — required model definitions are missing"
GEOMETRY_ONLY = "Geometry checks passed — analysis readiness not established"

UNASSIGNED_VALUES = {"", "UNASSIGNED", "TBD", "UNKNOWN", "NONE"}
INTEGRITY_KEYS = ("source_audit", "loaded_integrity", "geometry")
DEFINITION_KEYS = ("sections", "materials", "supports", "loads", "units", "analysis_model")

DISCLAIMER = ("Read-only readiness summary. Data-integrity checks confirm that the records are "
              "complete and consistent; they are NOT engineering verification. Passing them does "
              "not show that the geometry, boundary conditions, loading or analysis model is "
              "structurally correct, and no structural analysis has been performed.")


@dataclass
class SupportFact:
    node_id: int
    restraint_raw: Optional[str]
    restraint_defined: bool


@dataclass
class ModelFacts:
    name: Optional[str]
    source: Optional[str]
    node_count: int
    member_count: int
    groups: Sequence[str]
    sections: Sequence[Optional[str]]           # one per member (verbatim)
    materials: Sequence[Optional[str]]
    supports: Optional[Sequence[SupportFact]]   # None = support data unavailable
    loads: Optional[Sequence]                   # None = no load data structure / unknown
    length_unit: Optional[str]
    unit_basis: Optional[str]
    loaded_findings: Optional[Sequence]         # inspector Findings; None = unavailable
    loaded_error: Optional[str] = None          # why the loaded-model audit failed
    source_audit: Optional[object] = None       # AuditResult; None = not run / unavailable
    source_error: Optional[str] = None
    components: Optional[int] = None            # connected components (None = unknown)
    isolated: Optional[int] = None


@dataclass
class Category:
    key: str
    title: str
    status: str
    evidence: str
    missing: str
    next_action: str


@dataclass
class Assessment:
    facts: ModelFacts
    categories: List[Category] = field(default_factory=list)
    overall: str = ""
    overall_reason: str = ""
    warnings: List[str] = field(default_factory=list)

    def get(self, key: str) -> Category:
        return next(c for c in self.categories if c.key == key)


# ------------------------------------------------------------------ helpers
def _assigned(v) -> bool:
    return v is not None and str(v).strip().upper() not in UNASSIGNED_VALUES


def _assignment_category(key, title, values, what):
    n = len(values)
    assigned = sum(1 for v in values if _assigned(v))
    if n == 0:
        return Category(key, title, UNKNOWN, f"no members, so no {what} records to assess",
                        f"{what} information unavailable", "Load a model with members first.")
    if assigned == 0:
        return Category(key, title, INCOMPLETE,
                        f"0 of {n} members have a {what} (all UNASSIGNED / blank in the source)",
                        f"{what} for every member, with sourced properties",
                        f"Obtain sourced {what} data and assign it to all {n} members.")
    if assigned < n:
        return Category(key, title, INCOMPLETE, f"{assigned} of {n} members have a {what} ID; "
                        f"{n - assigned} are unassigned",
                        f"{what} for {n - assigned} members; property data for the assigned IDs",
                        f"Complete the {what} assignments and confirm their property data.")
    return Category(key, title, NOT_ASSESSED, f"all {n} members carry a {what} ID (verbatim text)",
                    f"the referenced {what} properties are not available or checked here",
                    f"Verify that every {what} ID maps to sourced, checked properties.")


# ------------------------------------------------------------------ assessment
def assess(f: ModelFacts) -> Assessment:
    a = Assessment(f)
    cats = a.categories

    # --- source audit (Phase 3.4)
    r = f.source_audit
    if r is None:
        cats.append(Category("source_audit", "Source-data audit", UNKNOWN,
                             f"source audit not available{': ' + f.source_error if f.source_error else ''}",
                             "comparison of the original files with the loaded model",
                             "Run Model > Data Integrity > Re-run source audit."))
    else:
        src_err = r.severity_counts("Source file")["ERROR"]
        cmp_err = r.severity_counts("Comparison")["ERROR"]
        if r.stale:
            a.warnings.append("Source files changed since the model was loaded; the loaded model "
                              "may be stale (it is not reloaded automatically — File > Reload Data).")
        unread = [k for k, v in r.files.items() if v not in ("read", "missing (optional)")]
        if src_err or cmp_err or r.stale:
            why = []
            if src_err:
                why.append(f"{src_err} source-file error(s)")
            if cmp_err:
                why.append(f"{cmp_err} source-vs-loaded discrepancy(ies)")
            if r.stale:
                why.append("files changed since load")
            cats.append(Category("source_audit", "Source-data audit", FAILED,
                                 f"audit of {r.source_dir} at {r.finished_at}: " + "; ".join(why)
                                 + (f"; not audited: {unread}" if unread else ""),
                                 "a clean, current source that matches the loaded model",
                                 "Review Model > Data Integrity (Source files / Source vs loaded); "
                                 "fix the source data and reload deliberately."))
        elif r.stale is None or not r.counts:
            cats.append(Category("source_audit", "Source-data audit", UNKNOWN,
                                 f"audit at {r.finished_at} could not compare with the loaded model",
                                 "comparison evidence", "Re-run the source audit."))
        else:
            c = r.counts
            cats.append(Category("source_audit", "Source-data audit", VERIFIED,
                                 f"audit of {r.source_dir} at {r.finished_at}: no source errors; "
                                 f"{c.get('node', {}).get('in_both', '?')} node and "
                                 f"{c.get('member', {}).get('in_both', '?')} member IDs match the "
                                 "loaded model with identical values; files unchanged since load",
                                 "none for record consistency (this is not an engineering check)",
                                 "None for data consistency."))

    # --- loaded-model integrity (Phase 3.3)
    if f.loaded_findings is None:
        cats.append(Category("loaded_integrity", "Loaded-model integrity", UNKNOWN,
                             f"loaded-model checks unavailable{': ' + f.loaded_error if f.loaded_error else ''}",
                             "integrity evidence for the loaded records",
                             "Open Model > Data Integrity to run the loaded-model checks."))
    else:
        errs = [x for x in f.loaded_findings if getattr(x, "severity", "") == "ERROR"]
        warns = [x for x in f.loaded_findings if getattr(x, "severity", "") == "WARNING"]
        if errs:
            cats.append(Category("loaded_integrity", "Loaded-model integrity", FAILED,
                                 f"{len(errs)} error(s), e.g. {errs[0].check}: {errs[0].message}",
                                 "error-free loaded records", "Review Model > Data Integrity (Loaded model)."))
        else:
            cats.append(Category("loaded_integrity", "Loaded-model integrity", VERIFIED,
                                 f"no errors in the checked categories (IDs, endpoint references, "
                                 f"finite coordinates, zero length); {len(warns)} warning(s)",
                                 "none for record integrity", "None for data integrity."))

    # --- geometry & connectivity
    li = cats[-1]
    if li.status == FAILED:
        geo = Category("geometry", "Geometry & connectivity", FAILED, "loaded-model integrity errors",
                       "valid geometry", "Resolve the integrity errors first.")
    elif li.status == UNKNOWN or f.components is None:
        geo = Category("geometry", "Geometry & connectivity", UNKNOWN,
                       "integrity or connectivity evidence unavailable", "connectivity evidence",
                       "Run the integrity checks.")
    elif f.components != 1 or (f.isolated or 0) > 0:
        geo = Category("geometry", "Geometry & connectivity", FAILED,
                       f"{f.components} connected component(s), {f.isolated} isolated node(s)",
                       "a single connected structure", "Review connectivity in Model > Data Integrity.")
    else:
        geo = Category("geometry", "Geometry & connectivity", VERIFIED,
                       f"{f.node_count} nodes, {f.member_count} members, 1 connected component, "
                       f"0 isolated nodes; integrity checks passed",
                       "engineering confirmation that the geometry represents the real structure "
                       "(source is conceptual, not as-built)",
                       "Have the geometry checked against sourced drawings before any analysis.")
    cats.append(geo)

    # --- definitions
    cats.append(_assignment_category("sections", "Cross-section assignments", list(f.sections), "section"))
    cats.append(_assignment_category("materials", "Material properties", list(f.materials), "material"))

    if f.supports is None:
        cats.append(Category("supports", "Supports & restraints", UNKNOWN, "support data unavailable",
                             "support locations and restraint conditions",
                             "Provide a supports source and restraint definitions."))
    elif not f.supports:
        cats.append(Category("supports", "Supports & restraints", INCOMPLETE,
                             "no support definitions in the loaded model",
                             "support locations and restraint conditions",
                             "Define support locations and sourced restraint conditions."))
    else:
        undefined = [s.node_id for s in f.supports if not s.restraint_defined]
        defined = [s.node_id for s in f.supports if s.restraint_defined]
        if undefined:
            cats.append(Category("supports", "Supports & restraints", INCOMPLETE,
                                 f"{len(f.supports)} support location(s) (nodes "
                                 f"{[s.node_id for s in f.supports]}); restraint undefined at "
                                 f"{len(undefined)} (e.g. '{f.supports[0].restraint_raw}')",
                                 "restraint conditions (fixity per degree of freedom)",
                                 "Obtain sourced bearing / restraint data for each support."))
        else:
            cats.append(Category("supports", "Supports & restraints", NOT_ASSESSED,
                                 f"restraint text present at nodes {defined} (verbatim)",
                                 "restraint text is not converted to restraint conditions or checked",
                                 "Interpret and verify the restraint conditions."))

    if f.loads is None:
        cats.append(Category("loads", "Loads & load cases", UNKNOWN,
                             "the loaded model has no load data structure (the importer does not read "
                             "loads); whether loads exist in any source is not established",
                             "load cases, magnitudes, locations, combinations and design basis",
                             "Identify a sourced loading basis (design code, load cases)."))
    elif not f.loads:
        cats.append(Category("loads", "Loads & load cases", INCOMPLETE, "no load cases defined",
                             "load cases and combinations", "Define sourced load cases."))
    else:
        cats.append(Category("loads", "Loads & load cases", NOT_ASSESSED,
                             f"{len(f.loads)} load record(s) present",
                             "loads are not checked by this workbench", "Verify the loading."))

    if not f.length_unit:
        cats.append(Category("units", "Consistent units", UNKNOWN,
                             "no length unit stated in the source metadata",
                             "length, force and derived units", "State the unit system in the source."))
    else:
        cats.append(Category("units", "Consistent units", INCOMPLETE,
                             f"length unit {f.length_unit} ({f.unit_basis or 'source-defined'}); "
                             "no force or other units defined",
                             "force / stress / mass units and a consistent unit system",
                             "Define the full unit system together with loads and properties."))

    cats.append(Category("analysis_model", "Structural model & analysis method", NOT_ASSESSED,
                         "no analysis model, member releases or method exists in this workbench "
                         "(geometry only; no solver is integrated)",
                         "idealisation, connection fixity / releases, analysis type, verification "
                         "against an independent reference",
                         "Choose and document the analysis approach; verify it independently."))

    # --- overall
    by = {c.key: c for c in cats}
    failed = [c.title for c in cats if c.status == FAILED]
    integ_gap = [by[k].title for k in INTEGRITY_KEYS if by[k].status in (UNKNOWN, NOT_ASSESSED)]
    defs_gap = [by[k].title for k in DEFINITION_KEYS if by[k].status != VERIFIED]
    if failed:
        a.overall, a.overall_reason = ISSUES, "failed: " + ", ".join(failed)
    elif integ_gap:
        a.overall, a.overall_reason = EVIDENCE_MISSING, "no evidence for: " + ", ".join(integ_gap)
    elif defs_gap:
        a.overall, a.overall_reason = DEFINITIONS_MISSING, "not established: " + ", ".join(defs_gap)
    else:
        a.overall, a.overall_reason = GEOMETRY_ONLY, "no analysis has been performed or verified"
    return a


# ------------------------------------------------------------------ facts from the workbench
def _components(node_ids: Iterable[int], edges: Iterable) -> tuple:
    parent = {n: n for n in node_ids}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    degree = {n: 0 for n in parent}
    for a, b in edges:
        if a in parent and b in parent and a != b:
            parent[find(a)] = find(b)
            degree[a] += 1
            degree[b] += 1
    return len({find(n) for n in parent}), sum(1 for d in degree.values() if d == 0)


def facts_from_workbench(data, inspector, source_audit, source_error=None) -> ModelFacts:
    m = data.model
    findings, loaded_error = None, None
    try:
        findings = inspector.integrity() if inspector is not None else None
    except Exception as exc:  # noqa: BLE001 - reported as unavailable, never as passed
        loaded_error = str(exc)
    comps, iso = (None, None)
    if inspector is not None and findings is not None:
        edges = []
        for mid in inspector.member_ids():
            info = inspector.member_info(mid)
            edges.append((info["start"]["id"], info["end"]["id"]))
        comps, iso = _components(inspector.node_ids(), edges)
    members = list(m.members.values())
    supports = [SupportFact(s.node_id, s.restraint_raw, bool(s.restraint_defined))
                for s in getattr(m, "support_locations", [])]
    meta = data.metadata or {}
    return ModelFacts(
        name=meta.get("name"), source=str(getattr(m, "source_dir", "") or "") or None,
        node_count=len(m.nodes), member_count=len(members),
        groups=sorted({e.group for e in members if e.group}),
        sections=[e.section_id for e in members], materials=[e.material_id for e in members],
        supports=supports, loads=None,                          # importer has no load structure
        length_unit=(data.conventions or {}).get("length_unit") if (data.conventions or {}).get(
            "length_unit") not in (None, "", "UNKNOWN") else None,
        unit_basis=(data.conventions or {}).get("length_unit_basis"),
        loaded_findings=findings, loaded_error=loaded_error,
        source_audit=source_audit, source_error=source_error, components=comps, isolated=iso)
