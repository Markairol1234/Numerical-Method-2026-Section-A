"""Release assumption RJ1 for the Sydney Harbour Bridge conceptual model R1 (2026-11-07).

APPROVED PROVISIONAL MODELLING ASSUMPTION (project owner): every member is rigidly connected
at both ends.  Rigid connections are NOT verified connection details of the actual bridge.
See ADR-0015.

RJ1: release_i = release_j = connected for all six components (N, Vy, Vz, T, My, Mz) of all
852 members, set at group level; no member-specific release overrides.  This is the only
release state the frozen Stage 4 solver can represent (any release -> FS111).  Hanger pin
behaviour stays represented by the SC1 H-A stiffness surrogate, not by releases.

Limitations (recorded): truss-like members (rib webs and diagonals, lateral and plan bracing,
deck truss webs, hangers, posts) carry artificial bending and torsion through rigid joints;
member bending results for them are not meaningful; R1 has no transverse sway bracing, so
sway of the rib pair and of the deck cross-section is resisted only by this rigid-joint
frame action; short members (9.55 m posts, 2.15 m hangers) are artificially stiff; no
semi-rigid joints, eccentric gussets, pin clearance or sliding.

Stage file: input definitions/sydney_harbour_bridge_R1_C1_SA1_MA1_SC1.definitions.json (checked
identical to a fresh SC1 regeneration), output
definitions/sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1.definitions.json.  Only the group
release states, the group assignment provenance, the name and the description change.
Loads stay unknown (AM608), so the file validates INCOMPLETE and the runner rejects it.

Command line
  python -B workbench_release_assumption.py write    (identical file: no-op; different: refused)
  python -B workbench_release_assumption.py verify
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
import workbench_section_assumption as sc
import workbench_support_assumption as sa

PROJECT_DIR = Path(__file__).resolve().parent
IN_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1.definitions.json"
OUT_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1.definitions.json"
ASSUMPTION_ID = "RJ1"
ADR = "ADR-0015_RELEASE_ASSUMPTION_RJ1"
APPROVAL = "project owner (provisional conceptual modelling approval, 2026-11-07)"
CONNECTED_6 = [am.CONNECTED] * 6
LIMITATIONS = (
    "Rigid connections are NOT verified connection details of the actual bridge.",
    "Truss-like members (rib webs and diagonals, lateral and deck plan bracing, deck truss webs, hangers, "
    "spandrel posts) carry artificial bending and torsion through the rigid joints; their member bending "
    "results are not meaningful.",
    "R1 has no transverse sway bracing (cross-frames): sway of the rib pair and of the deck cross-section is "
    "resisted only by rigid-joint frame action.",
    "Short members (9.55 m spandrel posts, 2.15 m hangers) are artificially stiff; hanger pin behaviour is "
    "approximated only by the SC1 H-A stiffness surrogate.",
    "No semi-rigid riveted joints, eccentric gussets, pin clearance, sliding or expansion joints; true truss "
    "(moment-released) behaviour needs Stage 6 releases, which the frozen Stage 4 solver rejects (FS111).")


class ReleaseError(ValueError):
    pass


def assignment_provenance() -> dict:
    return {"basis": "assumption",
            "source": (f"Material assumption MA1 ({ma.ADR}), section assumption SC1 ({sc.ADR}) and release assumption "
                       f"{ASSUMPTION_ID} ({ADR}): {ma.MATERIAL_ID}, the SC1 group section and rigid (connected) member "
                       f"ends assigned to every member of the group"),
            "reference": ADR,
            "note": ("Approved conceptual assumptions. Sections are hypothetical (140 SC1 member overrides). Member "
                     "ends: all six components connected at both ends (RJ1, provisional); rigid connections are NOT "
                     "verified connection details of the actual bridge. Loads are NOT assigned."),
            "approved_by": APPROVAL}


def base_document() -> dict:
    if not IN_PATH.exists() or IN_PATH.read_bytes() != sc.text().encode("utf-8"):
        raise ReleaseError(f"{IN_PATH} is missing or differs from a fresh SC1 regeneration")
    return json.loads(IN_PATH.read_text(encoding="utf-8"))


def definitions() -> dict:
    doc = base_document()
    if len(doc["group_assignments"]) != 11:
        raise ReleaseError("expected 11 member groups")
    if any("release_i" in o or "release_j" in o for o in doc["member_overrides"]):
        raise ReleaseError("the SC1 input already contains member release overrides")
    doc["name"] = ("Sydney Harbour Bridge (conceptual geometry R1) - analysis definitions, beta convention C1, "
                   "support assumption SA1, material assumption MA1, section assumption SC1, release assumption RJ1")
    doc["description"] = (
        "Beta by convention C1 (ADR-0011), supports by SA1 (ADR-0012), material by MA1 (ADR-0013), sections by SC1 "
        "(ADR-0014) and member ends by RJ1 (" + ADR + "): CONCEPTUAL MODELLING ASSUMPTIONS approved by the project "
        "owner, not verified properties of the real bridge. RJ1 (provisional): every member rigidly connected at both "
        "ends (all six components connected). Release limitations: " + " ".join(LIMITATIONS) + " Section limitations: "
        + " ".join(sc.LIMITATIONS) + " Material limitations: " + " ".join(ma.LIMITATIONS) + " Support limitations: "
        + " ".join(sa.LIMITATIONS) + " Loads stay unknown, so this file validates INCOMPLETE. Frame BRIDGE_ZUP. "
        "Generated by workbench_release_assumption.py.")
    for g in doc["group_assignments"]:
        g["release_i"] = list(CONNECTED_6)
        g["release_j"] = list(CONNECTED_6)
        g["provenance"] = assignment_provenance()
    return doc


def text() -> str:
    return json.dumps(definitions(), indent=2, ensure_ascii=True, allow_nan=False) + "\n"


# ---------------------------------------------------------------- validation
@dataclass
class Validation:
    report_status: str = ""
    report_codes: Counter = field(default_factory=Counter)
    member_releases: Counter = field(default_factory=Counter)
    problems: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def validate_document(doc: dict, check_beta_file: Path = None) -> Validation:
    v = Validation()
    groups = doc.get("group_assignments", [])
    if len(groups) != 11:
        v.problems.append("all 11 member groups must be present")
    for g in groups:
        for end in ("release_i", "release_j"):
            if g.get(end) != CONNECTED_6:
                v.problems.append(f"group {g.get('group')}: {end} {g.get(end)!r} must be six 'connected'")
        if g.get("provenance") != assignment_provenance():
            v.problems.append(f"group {g.get('group')}: assignment provenance must be the MA1 + SC1 + RJ1 assumption")
    if any("release_i" in o or "release_j" in o for o in doc.get("member_overrides", [])):
        v.problems.append("member-specific release overrides are not allowed in RJ1")
    if doc.get("load_cases") or doc.get("loads"):
        v.problems.append("no load case or load may be defined in RJ1 (self-weight not activated)")
    try:
        base = base_document()
    except ReleaseError as exc:
        v.problems.append(str(exc))
        base = None
    if base is not None:
        for key, label in (("sections", "SC1 sections"), ("materials", "MA1 materials"), ("supports", "SA1 supports"),
                           ("member_overrides", "C1 / SC1 member overrides")):
            if doc.get(key) != base[key]:
                v.problems.append(f"{label} changed")
        a, b = copy.deepcopy(doc), copy.deepcopy(base)
        for d in (a, b):
            for k in ("name", "description"):
                d.pop(k, None)
            for g in d.get("group_assignments", []):
                for k in ("release_i", "release_j", "provenance"):
                    g.pop(k, None)
        if a != b:
            v.problems.append("content other than the RJ1 fields differs from the SC1 stage file")
    nodes, members, _ = bc.r1_geometry()
    ref = am.GeometryRef(frozenset(nodes), {m: (i, j, math.dist(nodes[i], nodes[j])) for m, (i, j, _) in members.items()})
    try:
        loaded = wdf.load_text(json.dumps(doc), ref, {m: g for m, (_, _, g) in members.items()})
    except wdf.DefinitionsFileError as exc:
        v.problems.append(f"definitions file rejected by the loader: {exc}")
        return v
    v.report_status = loaded.report.status
    v.report_codes = Counter(d.code for d in loaded.report.diagnostics)
    v.member_releases = Counter((tuple(md.release_i), tuple(md.release_j)) for md in loaded.model.members)
    if len(loaded.model.members) != 852 or v.member_releases != Counter({(tuple(CONNECTED_6), tuple(CONNECTED_6)): 852}):
        v.problems.append("all 852 members must have six 'connected' states at both ends")
    if set(v.report_codes) != {"AM608"}:
        v.problems.append(f"only AM608 (loads) may remain, got {sorted(v.report_codes)}")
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
            raise ReleaseError(f"{path} exists with different content; not overwritten")
        return path
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(t.encode("utf-8"))
    tmp.replace(path)
    return path


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["write"], ["verify"]):
        print("usage: workbench_release_assumption.py write|verify")
        return 2
    try:
        if args == ["write"]:
            print(f"written (or already identical): {write()}")
        if not OUT_PATH.exists() or OUT_PATH.read_bytes() != text().encode("utf-8"):
            print(f"{OUT_PATH} is missing or differs from a fresh regeneration")
            return 1
        v = validate()
    except (ReleaseError, sc.SectionError, ma.MaterialError, sa.SupportError, bc.ConventionError,
            wdf.DefinitionsFileError) as exc:
        print(f"RELEASE ERROR: {exc}")
        return 1
    print(f"definitions status {v.report_status}; codes {dict(sorted(v.report_codes.items()))}")
    print(f"member end states: {sum(v.member_releases.values())} members, "
          f"{'all connected' if len(v.member_releases) == 1 else dict(v.member_releases)}")
    for p in v.problems:
        print("PROBLEM:", p)
    return 0 if v.ok else 1


if __name__ == "__main__":
    sys.exit(main())
