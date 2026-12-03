"""Material assumption MA1 for the Sydney Harbour Bridge conceptual model R1 (2026-11-07).

APPROVED CONCEPTUAL MODELLING ASSUMPTION (project owner): nominal structural-steel
properties, NOT verified properties of the actual Sydney Harbour Bridge steel.  See ADR-0013.

STEEL_NOMINAL:  E = 200 GPa,  G = 80 GPa,  density = 7850 kg/m3
                implied Poisson's ratio nu = E / (2 G) - 1 = 0.25 (documented; the schema has no nu field)
Source directly checked: Australian Steel Institute design capacity tables, Table T2.2
"Properties of Steel" (E 200 x 10^3 MPa, G 80 x 10^3 MPa, density 7850 kg/m3, nu 0.25),
which cites AS 4100.  The AS 4100 clause itself was NOT independently verified.
STEEL_NOMINAL is assigned to all 11 member groups.  Density is stored but self-weight is
NOT activated (no load case).  Sections, releases and loads stay unknown, so the file
validates INCOMPLETE and the runner rejects it before the solver.

Stage file: input definitions/sydney_harbour_bridge_R1_C1_SA1.definitions.json (checked
byte-identical to a fresh SA1 regeneration), output
definitions/sydney_harbour_bridge_R1_C1_SA1_MA1.definitions.json.  Only the material list,
the group material references, the group assignment provenance, the name and the
description change; everything else (C1 beta, SA1 supports, ...) is checked identical.

Strict material check (in addition to am.validate's AM501 warning): exactly one material,
id STEEL_NOMINAL, with E 200 GPa, G 80 GPa, density 7850 kg/m3 (exact values AND unit
spellings), SI values 2e11 Pa / 8e10 Pa / 7850 kg/m3, and implied nu = 0.25 within 1e-12.
Any other unit (e.g. MPa) or value is rejected, so an MPa/GPa mix-up cannot pass.

Command line
  python -B workbench_material_assumption.py write    (identical file: no-op; different: refused)
  python -B workbench_material_assumption.py verify
"""
from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import workbench_analysis_model as am
import workbench_beta_convention as bc
import workbench_definitions_file as wdf
import workbench_support_assumption as sa

PROJECT_DIR = Path(__file__).resolve().parent
IN_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1.definitions.json"
OUT_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1.definitions.json"
ASSUMPTION_ID = "MA1"
ADR = "ADR-0013_MATERIAL_ASSUMPTION_MA1"
MATERIAL_ID = "STEEL_NOMINAL"
E_VALUE, E_UNIT = 200, "GPa"
G_VALUE, G_UNIT = 80, "GPa"
RHO_VALUE, RHO_UNIT = 7850, "kg/m3"
NU = 0.25
NU_TOL = 1e-12
E_SI, G_SI, RHO_SI = 200e9, 80e9, 7850.0
APPROVAL = "project owner (conceptual modelling approval, 2026-11-07)"
SOURCE_TEXT = ("Australian Steel Institute design capacity tables, Table T2.2 'Properties of Steel' "
               "(directly checked; cites AS 4100). The AS 4100 clause itself was not independently verified.")
NOTE_TEXT = ("Approved conceptual modelling assumption MA1: nominal structural-steel property, NOT a verified "
             "property of the actual Sydney Harbour Bridge steel (grades, chemistry and measured moduli unknown). "
             "One material for all members; implied Poisson's ratio 0.25.")
ASSIGN_SOURCE = (f"Material assumption {ASSUMPTION_ID}: {MATERIAL_ID} assigned to every member group; see {ADR}")
ASSIGN_NOTE = ("Approved conceptual assumption: one nominal steel for all members (different real steel grades, "
               "riveted built-up construction and non-structural mass are not represented). Section, releases "
               "and loads are NOT assigned by this stage.")
LIMITATIONS = ("Real steel grades and any stiffness differences between members are not represented.",
               "Riveted built-up members are treated as homogeneous solid steel.",
               "Density covers member steel only (no rivets, gussets, deck, road surface or rail); self-weight "
               "is not activated in this stage.",
               "No thermal properties (no schema field; temperature is outside scope).")
_CHANGED_TOP = ("name", "description", "materials")


class MaterialError(ValueError):
    pass


def _prov(note: str) -> dict:
    return {"basis": "assumption", "source": SOURCE_TEXT, "reference": ADR, "note": note, "approved_by": APPROVAL}


def material() -> dict:
    return {"id": MATERIAL_ID,
            "name": "Nominal structural steel (conceptual assumption MA1; not verified bridge steel)",
            "E": {"value": E_VALUE, "unit": E_UNIT, "provenance": _prov(NOTE_TEXT + " E = 200 x 10^3 MPa.")},
            "G": {"value": G_VALUE, "unit": G_UNIT,
                  "provenance": _prov(NOTE_TEXT + " G = 80 x 10^3 MPa = E / (2 (1 + 0.25)).")},
            "density": {"value": RHO_VALUE, "unit": RHO_UNIT,
                        "provenance": _prov(NOTE_TEXT + " Mass density; stored only, self-weight not activated.")}}


def assignment_provenance() -> dict:
    return {"basis": "assumption", "source": ASSIGN_SOURCE, "reference": ADR, "note": ASSIGN_NOTE,
            "approved_by": APPROVAL}


def base_document() -> dict:
    """The SA1 stage file, after checking it equals a fresh SA1 regeneration."""
    if not IN_PATH.exists() or IN_PATH.read_bytes() != sa.text().encode("utf-8"):
        raise MaterialError(f"{IN_PATH} is missing or differs from a fresh SA1 regeneration")
    return json.loads(IN_PATH.read_text(encoding="utf-8"))


def definitions() -> dict:
    doc = base_document()
    groups = [g["group"] for g in doc["group_assignments"]]
    if len(groups) != 11 or len(set(groups)) != 11:
        raise MaterialError(f"expected 11 member groups, got {groups}")
    doc["name"] = ("Sydney Harbour Bridge (conceptual geometry R1) - analysis definitions, beta convention C1, "
                   "support assumption SA1, material assumption MA1")
    doc["description"] = (
        "Beta by convention C1 (ADR-0011), supports by assumption SA1 (ADR-0012) and material by assumption MA1 "
        "(" + ADR + "): CONCEPTUAL MODELLING ASSUMPTIONS approved by the project owner, not verified properties of "
        "the real bridge. Material " + MATERIAL_ID + ": E 200 GPa, G 80 GPa, density 7850 kg/m3, implied Poisson's "
        "ratio 0.25 (" + SOURCE_TEXT + ") Limitations: " + " ".join(LIMITATIONS) + " Supports limitations: "
        + " ".join(sa.LIMITATIONS) + " Sections, member end releases and loads stay unknown (null), so this file "
        "validates INCOMPLETE. Frame BRIDGE_ZUP. Generated by workbench_material_assumption.py.")
    doc["materials"] = [material()]
    for g in doc["group_assignments"]:
        g["material"] = MATERIAL_ID
        g["provenance"] = assignment_provenance()
    return doc


def text() -> str:
    return json.dumps(definitions(), indent=2, ensure_ascii=True, allow_nan=False) + "\n"


# ---------------------------------------------------------------- strict checks
def check_material(m) -> List[str]:
    """Strict check of the one material entry (document form)."""
    probs = []
    if not isinstance(m, dict) or m.get("id") != MATERIAL_ID:
        return [f"material must have id {MATERIAL_ID!r}"]
    si = {}
    for key, value, unit, kind, expected_si in (("E", E_VALUE, E_UNIT, "stress", E_SI),
                                                ("G", G_VALUE, G_UNIT, "stress", G_SI),
                                                ("density", RHO_VALUE, RHO_UNIT, "density", RHO_SI)):
        v = m.get(key)
        if not isinstance(v, dict):
            probs.append(f"{key} missing")
            continue
        val, u = v.get("value"), v.get("unit")
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            probs.append(f"{key} value {val!r} is not a number")
            continue
        if u != unit:
            probs.append(f"{key} unit {u!r} must be exactly {unit!r}")
        if val != value:
            probs.append(f"{key} = {val!r} {u}, approved value is {value} {unit}")
        factor = am.UNITS[kind].get(u)
        si[key] = None if factor is None else float(val) * factor
        if si[key] is not None and si[key] != expected_si:
            probs.append(f"{key} = {si[key]!r} in SI, expected {expected_si!r}")
        p = v.get("provenance") or {}
        if not (p.get("basis") == "assumption" and p.get("approved_by") and p.get("reference") == ADR
                and "Table T2.2" in p.get("source", "") and "not independently verified" in p.get("source", "")
                and "NOT a verified property" in p.get("note", "")):
            probs.append(f"{key}: provenance must be the approved MA1 assumption citing ASI Table T2.2 ({ADR})")
    if si.get("E") and si.get("G"):
        nu = si["E"] / (2.0 * si["G"]) - 1.0
        if abs(nu - NU) > NU_TOL:
            probs.append(f"implied Poisson's ratio {nu!r} differs from {NU} (E and G inconsistent or unit mix-up)")
    return probs


@dataclass
class Validation:
    report_status: str = ""
    report_codes: Counter = field(default_factory=Counter)
    member_materials: Counter = field(default_factory=Counter)
    problems: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def validate_document(doc: dict, check_beta_file: Path = None) -> Validation:
    v = Validation()
    mats = doc.get("materials")
    if not (isinstance(mats, list) and len(mats) == 1):
        v.problems.append("exactly one material (STEEL_NOMINAL) is required")
    else:
        v.problems += check_material(mats[0])
    for g in doc.get("group_assignments", []):
        if g.get("material") != MATERIAL_ID:
            v.problems.append(f"group {g.get('group')}: material {g.get('material')!r}, expected {MATERIAL_ID}")
        if g.get("section") is not None:
            v.problems.append(f"group {g.get('group')}: a section must not be assigned in MA1")
        if g.get("provenance") != assignment_provenance():
            v.problems.append(f"group {g.get('group')}: assignment provenance must be the MA1 assumption")
    if len(doc.get("group_assignments", [])) != 11:
        v.problems.append("all 11 member groups must be present")
    if doc.get("load_cases") or doc.get("loads"):
        v.problems.append("no load case or load may be defined in MA1 (self-weight not activated)")
    if any("material" in o or "section" in o for o in doc.get("member_overrides", [])):
        v.problems.append("member overrides must not set material or section (C1 overrides are beta only)")
    # earlier stages preserved: everything except the MA1 fields equals the SA1 file
    try:
        base = base_document()
    except MaterialError as exc:
        v.problems.append(str(exc))
        base = None
    if base is not None:
        a, b = copy.deepcopy(doc), copy.deepcopy(base)
        for d in (a, b):
            for k in _CHANGED_TOP:
                d.pop(k, None)
            for g in d.get("group_assignments", []):
                g.pop("material", None)
                g.pop("provenance", None)
        if a != b:
            v.problems.append("content other than the MA1 material fields differs from the SA1 stage file")
        if doc.get("supports") != base["supports"]:
            v.problems.append("SA1 supports changed")
    # loader + validator
    nodes, members, _ = bc.r1_geometry()
    import math
    ref = am.GeometryRef(frozenset(nodes), {m: (i, j, math.dist(nodes[i], nodes[j])) for m, (i, j, _) in members.items()})
    try:
        loaded = wdf.load_text(json.dumps(doc), ref, {m: g for m, (_, _, g) in members.items()})
    except wdf.DefinitionsFileError as exc:
        v.problems.append(f"definitions file rejected by the loader: {exc}")
        return v
    v.report_status = loaded.report.status
    v.report_codes = Counter(d.code for d in loaded.report.diagnostics)
    v.member_materials = Counter(md.material for md in loaded.model.members)
    if v.member_materials != Counter({MATERIAL_ID: 852}):
        v.problems.append(f"member materials {dict(v.member_materials)}, expected all 852 = {MATERIAL_ID}")
    for code in ("AM501", "AM601", "AM603", "AM606", "AM607", "AM203", "AM204", "AM202", "AM201", "AM302"):
        if code in v.report_codes:
            v.problems.append(f"unexpected diagnostic {code}")
    for code in ("AM602", "AM604", "AM608"):
        if code not in v.report_codes:
            v.problems.append(f"{code} expected (sections / releases / loads still unknown)")
    if v.report_status != am.INCOMPLETE:
        v.problems.append(f"definitions must stay INCOMPLETE, got {v.report_status}")
    flags = {s.node_id: tuple(r == am.RESTRAINED for r in s.restraints) for s in loaded.model.supports}
    if sa.rigid_body_rank(flags, nodes) != 6:
        v.problems.append("supports no longer remove all rigid-body motions")
    if check_beta_file is not None:
        b = bc.validate(check_beta_file)
        if not (b.ok and b.members_checked == 852):
            v.problems.append("C1 beta validation failed: " + "; ".join(b.problems[:3]))
    return v


def validate(path: Path = OUT_PATH) -> Validation:
    return validate_document(json.loads(path.read_text(encoding="utf-8")), check_beta_file=path)


# ---------------------------------------------------------------- files and command line
def write(path: Path = OUT_PATH) -> Path:
    t = text()
    if path.exists():
        if path.read_bytes() != t.encode("utf-8"):
            raise MaterialError(f"{path} exists with different content; not overwritten")
        return path
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(t.encode("utf-8"))
    tmp.replace(path)
    return path


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["write"], ["verify"]):
        print("usage: workbench_material_assumption.py write|verify")
        return 2
    try:
        if args == ["write"]:
            print(f"written (or already identical): {write()}")
        if not OUT_PATH.exists() or OUT_PATH.read_bytes() != text().encode("utf-8"):
            print(f"{OUT_PATH} is missing or differs from a fresh regeneration")
            return 1
        v = validate()
    except (MaterialError, sa.SupportError, bc.ConventionError, wdf.DefinitionsFileError) as exc:
        print(f"MATERIAL ERROR: {exc}")
        return 1
    print(f"definitions status {v.report_status}; codes {dict(sorted(v.report_codes.items()))}")
    print(f"member materials {dict(v.member_materials)}; implied nu {E_SI / (2 * G_SI) - 1}")
    for p in v.problems:
        print("PROBLEM:", p)
    return 0 if v.ok else 1


if __name__ == "__main__":
    sys.exit(main())
