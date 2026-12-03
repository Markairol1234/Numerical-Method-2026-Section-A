"""Support assumption SA1 for the Sydney Harbour Bridge conceptual model R1 (2026-11-06).

APPROVED CONCEPTUAL MODELLING ASSUMPTION (project owner), NOT a verified representation
of the real bridge bearings.  See ADR-0012.

SA1 (audit option O2): symmetric spherical-pin idealisation at the four lower-chord
springing nodes 204, 232, 262, 290.  Bridge-axis order (UX, UY, UZ, RX, RY, RZ):
    restrained, restrained, restrained, free, free, free
Deck end nodes stay unsupported (gravity-only, vertical-connection idealisation, R1 P7).
Recorded limitations: horizontal deck restraint, bearing movement, thermal expansion and
foundation flexibility are not represented.  Future sensitivity cases O3 (cylindrical pins,
RX and RZ restrained), O5 (UY free on rib +y: nodes 262, 290) and O1 (fixed) are recorded
only; they are not implemented.

Stage file: this module builds on the beta convention C1 document
(workbench_beta_convention.definitions(), unchanged: all 852 beta assignments) and adds the
supports.  Output: definitions/sydney_harbour_bridge_R1_C1_SA1.definitions.json.  The C1
beta-only file stays as the earlier stage.  Materials, sections, releases and loads stay
unknown, so the file validates INCOMPLETE and the runner rejects it before the solver.

validate_document() checks, without any solver call:
  - the supports are exactly the four R1 manifest support nodes, each restraint as SA1,
    with assumption provenance (owner approval, ADR reference);
  - the loader (workbench_definitions_file) builds the same supports and am.validate()
    reports no support diagnostic (AM606 / AM607 / AM4xx);
  - bridge -> solver conversion with workbench_frame_conversion (coordinates and restraint
    reordering UY<->UZ, RY<->RZ), compared with a hand mapping;
  - the restrained DOFs remove all six rigid-body motions (rank 6 of the constraint matrix);
  - the C1 beta values are unchanged (workbench_beta_convention.validate on the same file).

Command line
  python -B workbench_support_assumption.py write    (identical file: no-op; different: refused)
  python -B workbench_support_assumption.py verify
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np

import workbench_analysis_model as am
import workbench_beta_convention as bc
import workbench_definitions_file as wdf
import workbench_frame_conversion as wfc

PROJECT_DIR = Path(__file__).resolve().parent
OUT_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1.definitions.json"
ASSUMPTION_ID = "SA1"
ADR = "ADR-0012_SUPPORT_ASSUMPTION_SA1"
SUPPORT_NODES: Tuple[int, ...] = (204, 232, 262, 290)
RESTRAINTS: Tuple[str, ...] = (am.RESTRAINED, am.RESTRAINED, am.RESTRAINED, am.FREE, am.FREE, am.FREE)
# hand mapping bridge -> solver order (Xs = Xb, Ys = Zb, Zs = -Yb; restraints have no sign)
_SOLVER_ORDER_FROM_BRIDGE = (0, 2, 1, 3, 5, 4)
APPROVAL = "project owner (conceptual modelling approval, 2026-11-06)"
SOURCE_TEXT = (f"Support assumption {ASSUMPTION_ID}: symmetric spherical-pin idealisation (audit option O2) at "
               f"the lower-chord springing nodes; see {ADR}")
NOTE_TEXT = ("Approved conceptual modelling assumption, NOT a verified representation of the real Sydney "
             "Harbour Bridge bearings (pin axis, rotational restraint, guiding and foundation stiffness unknown). "
             "Translations restrained, rotations free (UX UY UZ RX RY RZ, bridge axes). External secondary "
             "evidence (Grace's Guide) describes a two-hinged arch with bottom-chord hinge pins; not verified.")
LIMITATIONS = ("Deck end nodes unsupported: horizontal deck restraint comes only from the 58 verticals.",
               "No bearing movement, thermal expansion or settlement (zero-displacement supports only).",
               "No foundation or bearing flexibility (the solver has no spring supports).")
FUTURE_SENSITIVITY = ("O3: cylindrical pins about bridge Y (RX and RZ also restrained)",
                      "O5: as SA1 but UY free at nodes 262 and 290",
                      "O1: fixed supports (all six restrained), upper bound")


class SupportError(ValueError):
    pass


def provenance() -> dict:
    return {"basis": "assumption", "source": SOURCE_TEXT, "reference": ADR, "note": NOTE_TEXT,
            "approved_by": APPROVAL}


def manifest_supports() -> List[int]:
    man = json.loads(bc.R1_MANIFEST.read_text(encoding="utf-8"))
    return [s["node"] for s in man["supports"]]


def definitions() -> dict:
    if tuple(manifest_supports()) != SUPPORT_NODES:
        raise SupportError(f"R1 manifest support nodes {manifest_supports()} differ from {SUPPORT_NODES}")
    doc = bc.definitions()                                  # C1 beta document, unchanged
    if [s["node"] for s in doc["supports"]] != list(SUPPORT_NODES):
        raise SupportError("template supports differ from the R1 support nodes")
    doc["name"] = ("Sydney Harbour Bridge (conceptual geometry R1) - analysis definitions, beta convention C1, "
                   "support assumption SA1")
    doc["description"] = (
        "Beta by convention C1 (ADR-0011) and supports by assumption SA1 (" + ADR + "): CONCEPTUAL "
        "MODELLING ASSUMPTIONS approved by the project owner, not verified properties of the real bridge. "
        "Materials, sections, member end releases and loads stay unknown (null), so this file validates "
        "INCOMPLETE. Limitations: " + " ".join(LIMITATIONS) + " Future sensitivity cases (not "
        "implemented): " + "; ".join(FUTURE_SENSITIVITY) + ". Frame BRIDGE_ZUP. Generated by "
        "workbench_support_assumption.py.")
    doc["supports"] = [{"node": n, "restraints": list(RESTRAINTS), "provenance": provenance(),
                        "note": f"{ASSUMPTION_ID}: spherical pin at lower-chord springing node {n} "
                                f"(source restraint text 'TBD')"} for n in SUPPORT_NODES]
    return doc


def text() -> str:
    return json.dumps(definitions(), indent=2, ensure_ascii=True, allow_nan=False) + "\n"


# ---------------------------------------------------------------- checks
def to_solver_by_hand(flags) -> Tuple[bool, ...]:
    return tuple(flags[k] for k in _SOLVER_ORDER_FROM_BRIDGE)


def rigid_body_rank(supports: Dict[int, Tuple[bool, ...]], coords) -> int:
    """Rank of the restrained-DOF rows of the 6 rigid-body motions (bridge axes); 6 = all removed."""
    rows = []
    for n, flags in supports.items():
        p = coords[n]
        modes = []
        for k in range(6):                                  # tx, ty, tz, wx, wy, wz about the origin
            t = [1.0 if k == a else 0.0 for a in range(3)]
            w = [1.0 if k == 3 + a else 0.0 for a in range(3)]
            u = [t[0] + w[1] * p[2] - w[2] * p[1], t[1] + w[2] * p[0] - w[0] * p[2],
                 t[2] + w[0] * p[1] - w[1] * p[0]]
            modes.append(u + w)
        for dof, restrained in enumerate(flags):
            if restrained:
                rows.append([modes[k][dof] for k in range(6)])
    return int(np.linalg.matrix_rank(np.array(rows, dtype=float))) if rows else 0


@dataclass
class Validation:
    supports: Dict[int, Tuple[str, ...]] = field(default_factory=dict)
    solver: Dict[int, Tuple[Tuple[float, ...], Tuple[bool, ...]]] = field(default_factory=dict)
    rigid_body_rank: int = 0
    report_status: str = ""
    report_codes: Counter = field(default_factory=Counter)
    beta_ok: bool = False
    problems: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def validate_document(doc: dict, check_beta_file: Path = None) -> Validation:
    v = Validation()
    nodes, members, _ = bc.r1_geometry()
    expected_nodes = manifest_supports()
    entries = doc.get("supports")
    if not isinstance(entries, list):
        v.problems.append("supports must be a list")
        return v
    seen = [e.get("node") if isinstance(e, dict) else None for e in entries]
    if sorted(n for n in seen if isinstance(n, int)) != sorted(expected_nodes) or len(seen) != len(expected_nodes):
        v.problems.append(f"support nodes {seen} must be exactly the R1 manifest nodes {expected_nodes}")
    for e in entries:
        if not isinstance(e, dict):
            continue
        n = e.get("node")
        if e.get("restraints") != list(RESTRAINTS):
            v.problems.append(f"node {n}: restraints {e.get('restraints')} differ from {ASSUMPTION_ID} {list(RESTRAINTS)}")
        p = e.get("provenance") or {}
        if not (p.get("basis") == "assumption" and p.get("approved_by") and p.get("reference") == ADR):
            v.problems.append(f"node {n}: provenance must be an approved assumption referencing {ADR}")
    ref = am.GeometryRef(frozenset(nodes), {m: (i, j, math.dist(nodes[i], nodes[j])) for m, (i, j, _) in members.items()})
    try:
        loaded = wdf.load_text(json.dumps(doc), ref, {m: g for m, (_, _, g) in members.items()})
    except wdf.DefinitionsFileError as exc:
        v.problems.append(f"definitions file rejected by the loader: {exc}")
        return v
    v.report_status = loaded.report.status
    v.report_codes = Counter(d.code for d in loaded.report.diagnostics)
    bad = sorted(c for c in v.report_codes if c in ("AM606", "AM607") or c.startswith("AM4"))
    if bad:
        v.problems.append(f"support diagnostics reported: {bad}")
    if v.report_status == am.COMPLETE:
        v.problems.append("definitions must stay INCOMPLETE (materials, sections, releases, loads unknown)")
    for code in ("AM601", "AM602", "AM604", "AM608"):
        if code not in v.report_codes:
            v.problems.append(f"{code} expected (still unknown) but not reported")
    if "AM603" in v.report_codes:
        v.problems.append("beta unknown for some members (AM603)")
    flags = {}
    for s in loaded.model.supports:
        v.supports[s.node_id] = tuple(s.restraints)
        if s.node_id not in nodes or not (isinstance(s.restraints, (list, tuple)) and len(s.restraints) == 6
                                          and all(r in am.RESTRAINT_STATES for r in s.restraints)):
            continue                                      # already reported (restraints / node mismatch)
        f = tuple(r == am.RESTRAINED for r in s.restraints)
        flags[s.node_id] = f
        solver_flags = wfc.restraints_to_solver(f)
        if solver_flags != to_solver_by_hand(f):
            v.problems.append(f"node {s.node_id}: restraint conversion differs from the hand mapping")
        xyz = wfc.coords_to_solver(nodes[s.node_id])
        if xyz != (nodes[s.node_id][0], nodes[s.node_id][2], -nodes[s.node_id][1]):
            v.problems.append(f"node {s.node_id}: coordinate conversion differs from the hand mapping")
        v.solver[s.node_id] = (xyz, solver_flags)
    v.rigid_body_rank = rigid_body_rank(flags, nodes)
    if v.rigid_body_rank != 6:
        v.problems.append(f"supports leave rigid-body motion free (rank {v.rigid_body_rank} of 6)")
    if check_beta_file is not None:
        b = bc.validate(check_beta_file)
        v.beta_ok = b.ok and b.members_checked == 852
        if not v.beta_ok:
            v.problems.append("C1 beta validation failed on this file: " + "; ".join(b.problems[:3]))
    return v


def validate(path: Path = OUT_PATH) -> Validation:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return validate_document(doc, check_beta_file=path)


# ---------------------------------------------------------------- files and command line
def write(path: Path = OUT_PATH) -> Path:
    t = text()
    if path.exists():
        if path.read_bytes() != t.encode("utf-8"):
            raise SupportError(f"{path} exists with different content; not overwritten")
        return path
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(t.encode("utf-8"))
    tmp.replace(path)
    return path


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["write"], ["verify"]):
        print("usage: workbench_support_assumption.py write|verify")
        return 2
    try:
        if args == ["write"]:
            print(f"written (or already identical): {write()}")
        if not OUT_PATH.exists() or OUT_PATH.read_bytes() != text().encode("utf-8"):
            print(f"{OUT_PATH} is missing or differs from a fresh regeneration")
            return 1
        v = validate()
    except (SupportError, bc.ConventionError, wdf.DefinitionsFileError) as exc:
        print(f"SUPPORT ERROR: {exc}")
        return 1
    print(f"definitions status {v.report_status}; codes {dict(sorted(v.report_codes.items()))}")
    for n, (xyz, f) in sorted(v.solver.items()):
        print(f"  node {n}: bridge {v.supports[n]} -> solver xyz {xyz}, restraints (UX UY UZ RX RY RZ, solver) {f}")
    print(f"  rigid-body rank {v.rigid_body_rank}/6; C1 beta preserved: {v.beta_ok}")
    for p in v.problems:
        print("PROBLEM:", p)
    return 0 if v.ok else 1


if __name__ == "__main__":
    sys.exit(main())
