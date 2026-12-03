"""Load assumption LC1 (member self-weight) for the Sydney Harbour Bridge conceptual model R1 (2026-11-07).

APPROVED MODEL-VALIDATION LOAD CASE (project owner).  It represents the SELF-WEIGHT OF THE
HYPOTHETICAL SC1 MEMBER SECTIONS ONLY, NOT the actual Sydney Harbour Bridge dead load and not
a complete design load case.  See ADR-0016.

LC1: one load case SW_MEMBERS (category dead) with one load SW_MEMBERS-1:
     kind self_weight, direction Z (bridge axes), value -1 (unit "1") = gravity along bridge -Z.
At execution time the runner converts it with workbench_self_weight:
     W_m = rho (MA1, 7850 kg/m3) * A_m (SC1, hypothetical) * L_m (R1 node coordinates) * g,
     half of W_m to each end node, along bridge -Z (solver -Y).
Gravity is NOT stored here and has NO default: it must be given explicitly when running,
with the approved value and source:
     --gravity 9.80665 --gravity-unit m/s2 --gravity-source "standard gravity (CGPM 1901 / ISO 80000-3)"

Limitations: weight of hypothetical SC1 member sections only; excludes deck slab, roadway,
rails, parapets, rivets, gussets and all other non-structural components; member weight is
lumped as equivalent nodal loads (half at each end), so member bending under distributed
self-weight is not represented; a model-validation case, not the bridge dead load or a
complete NSCP / code design load case.

Stage file: input definitions/sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1.definitions.json (checked
identical to a fresh RJ1 regeneration), output
definitions/sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1_LC1.definitions.json.  Only the load cases,
loads, name and description change.  The validator then reports COMPLETE.

Model name (FP201 fix, 2026-11-07): "Sydney Harbour Bridge Conceptual R1 LC1" (39 characters).  The first
LC1 file used a 207-character name, which the solver protocol rejects (FP201, limit 128).  The stage
list R1, C1, SA1, MA1, SC1, RJ1, LC1 is recorded in the description.  The superseded file is kept in
_backups/2026-11-07_load_assumption_LC1_complete_checkpoint.

Command line
  python -B workbench_load_assumption.py write    (identical file: no-op; different: refused)
  python -B workbench_load_assumption.py verify   (no solver is executed)
"""
from __future__ import annotations

import copy
import json
import math
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import workbench_analysis_model as am
import workbench_beta_convention as bc
import workbench_definitions_file as wdf
import workbench_material_assumption as ma
import workbench_release_assumption as rj
import workbench_section_assumption as sc
import workbench_support_assumption as sa

PROJECT_DIR = Path(__file__).resolve().parent
IN_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1.definitions.json"
OUT_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1_LC1.definitions.json"
ASSUMPTION_ID = "LC1"
ADR = "ADR-0016_LOAD_ASSUMPTION_LC1"
CASE_ID = "SW_MEMBERS"
LOAD_ID = "SW_MEMBERS-1"
APPROVAL = "project owner (model-validation load approval, 2026-11-07)"
# execution-time gravity (approved); NOT written into the definitions and never used as a default
APPROVED_GRAVITY = {"value": 9.80665, "unit": "m/s2", "source": "standard gravity (CGPM 1901 / ISO 80000-3)"}
RUN_ARGS = ("--gravity", "9.80665", "--gravity-unit", "m/s2", "--gravity-source", APPROVED_GRAVITY["source"])
# FP201 fix (2026-11-07): the solver protocol accepts model names of at most 128 characters
# (frame_solver_protocol.MAX_ID_LENGTH); the earlier 207-character name was rejected at conversion.
# The full stage list is kept in the description instead.
MODEL_NAME = "Sydney Harbour Bridge Conceptual R1 LC1"
SOLVER_NAME_LIMIT = 128
STAGES_TEXT = ("Development stages: geometry revision R1 (ADR-0010), beta convention C1 (ADR-0011), support "
               "assumption SA1 (ADR-0012), material assumption MA1 (ADR-0013), section assumption SC1 (ADR-0014), "
               "release assumption RJ1 (ADR-0015), load assumption LC1 (ADR-0016).")
LIMITATIONS = (
    "Represents the self-weight of the hypothetical SC1 member sections only, NOT the actual Sydney Harbour "
    "Bridge dead load.",
    "Excludes the deck slab, roadway, rails, parapets, rivets, gussets and all other non-structural components.",
    "Member weight is converted into equivalent nodal loads, half at each member end; member bending under "
    "distributed self-weight is not represented.",
    "A model-validation load case, not the bridge dead load and not a complete NSCP or other code design load case.")
SOURCE_TEXT = (f"Load assumption {ASSUMPTION_ID}: self-weight of the conceptual model members = MA1 density "
               f"({ma.ADR}) x SC1 hypothetical section areas ({sc.ADR}) x R1 member lengths from node coordinates "
               f"(ADR-0010) x g, with g supplied at execution time: {APPROVED_GRAVITY['value']} "
               f"{APPROVED_GRAVITY['unit']}, {APPROVED_GRAVITY['source']}; see {ADR}")


class LoadError(ValueError):
    pass


def _prov(note: str) -> dict:
    return {"basis": "assumption", "source": SOURCE_TEXT, "reference": ADR, "note": note, "approved_by": APPROVAL}


def load_case() -> dict:
    return {"id": CASE_ID, "title": "Self-weight of hypothetical member sections (model validation only)",
            "category": "dead",
            "provenance": _prov("Model-validation load case, NOT the actual bridge dead load. " + " ".join(LIMITATIONS))}


def load() -> dict:
    return {"id": LOAD_ID, "case": CASE_ID, "kind": am.SELF_WEIGHT, "direction": "Z",
            "value": {"value": -1, "unit": "1",
                      "provenance": _prov("Factor -1 along bridge Z = gravity along bridge -Z (solver -Y). "
                                          "Gravity is supplied explicitly at execution time; there is no default.")}}


def base_document() -> dict:
    if not IN_PATH.exists() or IN_PATH.read_bytes() != rj.text().encode("utf-8"):
        raise LoadError(f"{IN_PATH} is missing or differs from a fresh RJ1 regeneration")
    return json.loads(IN_PATH.read_text(encoding="utf-8"))


def definitions() -> dict:
    doc = base_document()
    if doc["load_cases"] or doc["loads"]:
        raise LoadError("the RJ1 input already defines loads")
    doc["name"] = MODEL_NAME
    doc["description"] = (
        STAGES_TEXT + " Beta by convention C1 (ADR-0011), supports by SA1 (ADR-0012), material by MA1 (ADR-0013), sections by SC1 "
        "(ADR-0014), member ends by RJ1 (ADR-0015) and load case SW_MEMBERS by LC1 (" + ADR + "): CONCEPTUAL "
        "MODELLING ASSUMPTIONS approved by the project owner, not verified properties of the real bridge. LC1: "
        "self-weight of the hypothetical member sections only (MA1 density x SC1 area x R1 length x g, g supplied at "
        "execution time: 9.80665 m/s2, standard gravity). Load limitations: " + " ".join(LIMITATIONS) +
        " Release limitations: " + " ".join(rj.LIMITATIONS) + " Section limitations: " + " ".join(sc.LIMITATIONS) +
        " Material limitations: " + " ".join(ma.LIMITATIONS) + " Support limitations: " + " ".join(sa.LIMITATIONS) +
        " Frame BRIDGE_ZUP. Generated by workbench_load_assumption.py.")
    doc["load_cases"] = [load_case()]
    doc["loads"] = [load()]
    return doc


def text() -> str:
    return json.dumps(definitions(), indent=2, ensure_ascii=True, allow_nan=False) + "\n"


# ---------------------------------------------------------------- validation (no solver)
@dataclass
class Validation:
    report_status: str = ""
    report_codes: Counter = field(default_factory=Counter)
    problems: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def validate_document(doc: dict) -> Validation:
    v = Validation()
    name = doc.get("name")
    if not (isinstance(name, str) and name == name.strip() and 0 < len(name) <= SOLVER_NAME_LIMIT):
        v.problems.append(f"model name must be non-empty trimmed text of at most {SOLVER_NAME_LIMIT} characters "
                          "(solver protocol FP201)")
    cases, loads = doc.get("load_cases"), doc.get("loads")
    if not (isinstance(cases, list) and len(cases) == 1 and cases[0] == load_case()):
        v.problems.append(f"exactly one load case {CASE_ID!r} (category dead, LC1 provenance) is required")
    if not (isinstance(loads, list) and len(loads) == 1):
        v.problems.append("exactly one load (the LC1 self-weight) is required")
    elif loads[0] != load():
        ld = loads[0] if isinstance(loads[0], dict) else {}
        val = ld.get("value") if isinstance(ld.get("value"), dict) else {}
        detail = []
        if ld.get("kind") != am.SELF_WEIGHT:
            detail.append(f"kind {ld.get('kind')!r} must be 'self_weight'")
        if ld.get("direction") != "Z":
            detail.append(f"direction {ld.get('direction')!r} must be 'Z'")
        if val.get("value") != -1 or isinstance(val.get("value"), bool):
            detail.append(f"factor {val.get('value')!r} must be -1")
        if val.get("unit") != "1":
            detail.append(f"factor unit {val.get('unit')!r} must be '1'")
        if ld.get("case") != CASE_ID or ld.get("id") != LOAD_ID:
            detail.append("id / case must be SW_MEMBERS-1 / SW_MEMBERS")
        if val.get("provenance") != load()["value"]["provenance"]:
            detail.append("provenance must be the approved LC1 assumption")
        extra = set(ld) - set(load())
        if extra:
            detail.append(f"unsupported fields {sorted(extra)}")
        v.problems.append("the LC1 load differs from the approved definition: " + ("; ".join(detail) or "changed"))
    try:
        base = base_document()
    except LoadError as exc:
        v.problems.append(str(exc))
        base = None
    if base is not None:
        a, b = copy.deepcopy(doc), copy.deepcopy(base)
        for d in (a, b):
            for k in ("name", "description", "load_cases", "loads"):
                d.pop(k, None)
        if a != b:
            v.problems.append("content other than the LC1 fields differs from the RJ1 stage file")
    nodes, members, _ = bc.r1_geometry()
    ref = am.GeometryRef(frozenset(nodes), {m: (i, j, math.dist(nodes[i], nodes[j])) for m, (i, j, _) in members.items()})
    try:
        loaded = wdf.load_text(json.dumps(doc), ref, {m: g for m, (_, _, g) in members.items()})
    except wdf.DefinitionsFileError as exc:
        v.problems.append(f"definitions file rejected by the loader: {exc}")
        return v
    v.report_status = loaded.report.status
    v.report_codes = Counter(d.code for d in loaded.report.diagnostics)
    if v.report_codes:
        v.problems.append(f"no AM diagnostic may remain, got {dict(v.report_codes)}")
    if v.report_status != am.COMPLETE:
        v.problems.append(f"definitions must be COMPLETE, got {v.report_status}")
    flags = {s.node_id: tuple(r == am.RESTRAINED for r in s.restraints) for s in loaded.model.supports}
    if sa.rigid_body_rank(flags, nodes) != 6:
        v.problems.append("supports no longer remove all rigid-body motions")
    # C1 axes, checked member by member with the frozen solver's member_axes (bc.validate is not used here:
    # it is written for the beta-only stage and rejects COMPLETE definitions by design)
    checked = 0
    for md in loaded.model.members:
        i, j, g = members[md.member_id]
        expected = (bc.OVERRIDE_BETA_DEG if md.member_id in bc.ARCH_DIAGONAL_OVERRIDES + bc.DECK_WEB_VERTICAL_OVERRIDES
                    else bc.GROUP_BETA_DEG[g])
        if md.beta.unit != bc.UNIT or float(md.beta.value) != expected:
            v.problems.append(f"member {md.member_id}: beta {md.beta.value} {md.beta.unit}, expected {expected:g} deg")
            continue
        _, probs = bc.check_member(md.member_id, nodes[i], nodes[j], g, expected)
        v.problems += probs
        checked += 0 if probs else 1
    if checked != 852:
        v.problems.append(f"C1 axis check passed for {checked} of 852 members")
    return v


def validate(path: Path = OUT_PATH) -> Validation:
    return validate_document(json.loads(path.read_text(encoding="utf-8")))


# ---------------------------------------------------------------- files and command line
def write(path: Path = OUT_PATH) -> Path:
    t = text()
    if path.exists():
        if path.read_bytes() != t.encode("utf-8"):
            raise LoadError(f"{path} exists with different content; not overwritten")
        return path
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(t.encode("utf-8"))
    tmp.replace(path)
    return path


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["write"], ["verify"]):
        print("usage: workbench_load_assumption.py write|verify")
        return 2
    try:
        if args == ["write"]:
            print(f"written (or already identical): {write()}")
        if not OUT_PATH.exists() or OUT_PATH.read_bytes() != text().encode("utf-8"):
            print(f"{OUT_PATH} is missing or differs from a fresh regeneration")
            return 1
        v = validate()
    except (LoadError, rj.ReleaseError, sc.SectionError, ma.MaterialError, sa.SupportError, bc.ConventionError,
            wdf.DefinitionsFileError) as exc:
        print(f"LOAD ERROR: {exc}")
        return 1
    print(f"definitions status {v.report_status}; codes {dict(sorted(v.report_codes.items())) or 'none'}")
    print(f"load case {CASE_ID}: one self_weight load (Z, -1); gravity at run time: {' '.join(RUN_ARGS)}")
    for p in v.problems:
        print("PROBLEM:", p)
    return 0 if v.ok else 1


if __name__ == "__main__":
    sys.exit(main())
