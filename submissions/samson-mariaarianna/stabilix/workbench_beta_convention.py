"""Beta-angle convention C1 for the Sydney Harbour Bridge conceptual model R1 (2026-11-06).

CONCEPTUAL MODELLING ASSUMPTION (approved by the project owner): section orientations
are NOT verified orientations of the real bridge.  See ADR-0011.

Convention C1: strong-axis bending (I_strong = Iz, bending in the local x-y plane of the
frozen solver) acts in the plane of the structural system the member belongs to:
  STRUCTURAL_PLANE   rib planes (y = +/-18.62) and side-truss planes (y = +/-24.5) and the
                     vertical longitudinal planes of the deck lines: local z must be +/- bridge Y
                     (ARCH_CHORD, ARCH_DIAGONAL, ARCH_WEB, HANGER, SPANDREL_POST, DECK_CHORD,
                     DECK_WEB)
  TRANSVERSE_PLANE   transverse horizontal members bend in the vertical transverse plane:
                     local y must be +/- bridge Z (FLOOR_BEAM, ARCH_TRANSVERSE)
  SOLVER_DEFAULT     bracing keeps the solver default (beta = 0): local y is the projection of
                     bridge +Z (ARCH_LATERAL, DECK_PLAN_BRACE)
Beta values: 90 deg for ARCH_WEB, HANGER, SPANDREL_POST; 0 deg for the other groups;
90 deg member overrides for ARCH_DIAGONAL 513, 594, 655, 736 and the 58 vertical DECK_WEB
members.  R1 members 853-864 are ARCH_WEB and follow the group rule.

This module (a tool; the GUI never imports it, because it uses the frozen solver's
member_axes):
  definitions()  the R1 definitions document: beta only; materials, sections, releases and
                 supports stay unknown (null), so it validates INCOMPLETE
  validate()     loads the written file with workbench_definitions_file against the R1
                 geometry and checks every member with frame_solver_axes.member_axes, plus a
                 guard for the near-threshold members 519, 588, 661, 730

Command line
  python -B workbench_beta_convention.py write    write definitions/sydney_harbour_bridge_R1.definitions.json
                                                   (identical file: no-op; different file: refused)
  python -B workbench_beta_convention.py verify   regenerate, compare and validate
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

import frame_solver_axes as fsa                       # frozen; read only
import workbench_analysis_model as am
import workbench_core as core
import workbench_definitions_file as wdf
import workbench_frame_conversion as wfc
import workbench_geometry_digest as gd

PROJECT_DIR = Path(__file__).resolve().parent
R1_GEOMETRY = PROJECT_DIR / "geometry_revisions" / "sydney_harbour_bridge_R1.geometry.json"
R1_MANIFEST = PROJECT_DIR / "geometry_revisions" / "sydney_harbour_bridge_R1.manifest.json"
OUT_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1.definitions.json"
CONVENTION = "C1"
ADR = "ADR-0011_BETA_CONVENTION_C1"
UNIT = "deg"
TOL = 1e-9

STRUCTURAL_PLANE, TRANSVERSE_PLANE, SOLVER_DEFAULT = "STRUCTURAL_PLANE", "TRANSVERSE_PLANE", "SOLVER_DEFAULT"
GROUP_BETA_DEG: Dict[str, float] = {
    "ARCH_CHORD": 0.0, "ARCH_DIAGONAL": 0.0, "ARCH_WEB": 90.0, "ARCH_TRANSVERSE": 0.0,
    "ARCH_LATERAL": 0.0, "HANGER": 90.0, "SPANDREL_POST": 90.0, "DECK_CHORD": 0.0,
    "DECK_WEB": 0.0, "FLOOR_BEAM": 0.0, "DECK_PLAN_BRACE": 0.0}
GROUP_RULE: Dict[str, str] = {
    "ARCH_CHORD": STRUCTURAL_PLANE, "ARCH_DIAGONAL": STRUCTURAL_PLANE, "ARCH_WEB": STRUCTURAL_PLANE,
    "HANGER": STRUCTURAL_PLANE, "SPANDREL_POST": STRUCTURAL_PLANE, "DECK_CHORD": STRUCTURAL_PLANE,
    "DECK_WEB": STRUCTURAL_PLANE, "FLOOR_BEAM": TRANSVERSE_PLANE, "ARCH_TRANSVERSE": TRANSVERSE_PLANE,
    "ARCH_LATERAL": SOLVER_DEFAULT, "DECK_PLAN_BRACE": SOLVER_DEFAULT}
ARCH_DIAGONAL_OVERRIDES: Tuple[int, ...] = (513, 594, 655, 736)
DECK_WEB_VERTICAL_OVERRIDES: Tuple[int, ...] = tuple(range(285, 342, 2)) + tuple(range(370, 427, 2))
OVERRIDE_BETA_DEG = 90.0
GUARD_MEMBERS: Tuple[int, ...] = (519, 588, 661, 730)     # |x . Z| = 0.9490, just below 0.95

APPROVAL = "project owner (conceptual modelling approval, 2026-11-06)"
SOURCE_TEXT = (f"Convention {CONVENTION}: conceptual section-orientation assumption (strong-axis "
               f"bending in the plane of the member's structural system); see {ADR}")
NOTE_TEXT = ("Conceptual section-orientation assumption, NOT a verified orientation of the real "
             "Sydney Harbour Bridge. Intended for hypothetical doubly symmetric sections with "
             "I_strong != I_weak (values not assigned).")


class ConventionError(ValueError):
    pass


def _provenance(detail: str) -> dict:
    return {"basis": "assumption", "source": SOURCE_TEXT, "reference": ADR,
            "note": f"{NOTE_TEXT} {detail}", "approved_by": APPROVAL}


def _beta(value: float, detail: str) -> dict:
    return {"value": value, "unit": UNIT, "provenance": _provenance(detail)}


# ---------------------------------------------------------------- R1 geometry
def r1_geometry():
    """(nodes, members {id: (i, j, group)}, digest), after checking the file against its manifest."""
    raw = R1_GEOMETRY.read_bytes()
    manifest = json.loads(R1_MANIFEST.read_text(encoding="utf-8"))
    if hashlib.sha256(raw).hexdigest() != manifest["revised"]["file_sha256"]:
        raise ConventionError("R1 geometry file does not match its manifest SHA-256")
    doc = json.loads(raw.decode("utf-8"))
    nodes = {n["id"]: tuple(n["xyz"]) for n in doc["nodes"]}
    members = {m["id"]: (m["i"], m["j"], m["group"]) for m in doc["members"]}
    digest = gd.compute(nodes, {m: v[:2] for m, v in members.items()}, {m: v[2] for m, v in members.items()})
    if digest != manifest["revised"]["geometry_digest"]:
        raise ConventionError("R1 geometry digest does not match its manifest")
    return nodes, members, digest


def deck_web_verticals(nodes, members) -> Tuple[int, ...]:
    """DECK_WEB members whose two ends have the same x and y (exactly vertical), from geometry."""
    return tuple(sorted(m for m, (i, j, g) in members.items() if g == "DECK_WEB"
                        and nodes[i][0] == nodes[j][0] and nodes[i][1] == nodes[j][1]))


# ---------------------------------------------------------------- the definitions document
def definitions() -> dict:
    nodes, members, digest = r1_geometry()
    groups = sorted({g for *_, g in members.values()})
    if set(groups) != set(GROUP_BETA_DEG):
        raise ConventionError(f"R1 groups {groups} differ from the convention's groups")
    if deck_web_verticals(nodes, members) != tuple(sorted(DECK_WEB_VERTICAL_OVERRIDES)):
        raise ConventionError("the DECK_WEB vertical override list does not match the R1 geometry")
    for m in ARCH_DIAGONAL_OVERRIDES:
        if members.get(m, (None, None, None))[2] != "ARCH_DIAGONAL":
            raise ConventionError(f"override member {m} is not an ARCH_DIAGONAL in R1")
    doc = wdf.template(core.load_bridge())                # group-based template; same 11 groups, supports
    doc["name"] = "Sydney Harbour Bridge (conceptual geometry R1) - analysis definitions, beta convention C1"
    doc["description"] = (
        "Beta (section orientation) only, by convention C1: a CONCEPTUAL MODELLING ASSUMPTION, not "
        "verified orientations of the real bridge. Every material, section, release, support "
        "restraint and load stays unknown (null), so this file validates INCOMPLETE. Frame "
        "BRIDGE_ZUP. Generated by workbench_beta_convention.py; see " + ADR + ".")
    doc["geometry_source"] = f"geometry_revisions/{R1_GEOMETRY.name} (geometry digest {digest})"
    for ga in doc["group_assignments"]:
        g = ga["group"]
        ga["beta"] = _beta(GROUP_BETA_DEG[g], f"Group rule {GROUP_RULE[g]}, beta {GROUP_BETA_DEG[g]:g} deg.")
    overrides = [{"member": m, "beta": _beta(OVERRIDE_BETA_DEG, "Near-vertical ARCH_DIAGONAL (solver "
                                             "reference switch): 90 deg puts strong bending in the rib plane."),
                  "note": "C1 override (ARCH_DIAGONAL near-vertical)"} for m in ARCH_DIAGONAL_OVERRIDES]
    overrides += [{"member": m, "beta": _beta(OVERRIDE_BETA_DEG, "Vertical DECK_WEB member: 90 deg puts "
                                              "strong bending in the side-truss plane."),
                   "note": "C1 override (DECK_WEB vertical)"} for m in DECK_WEB_VERTICAL_OVERRIDES]
    doc["member_overrides"] = sorted(overrides, key=lambda o: o["member"])
    return doc


def text() -> str:
    return json.dumps(definitions(), indent=2, ensure_ascii=True, allow_nan=False) + "\n"


# ---------------------------------------------------------------- validation
@dataclass
class Validation:
    members_checked: int = 0
    by_group: Dict[str, Counter] = field(default_factory=dict)
    beta_counts: Counter = field(default_factory=Counter)
    references: Counter = field(default_factory=Counter)
    guard: List[Tuple[int, float, str]] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)
    report_status: str = ""
    report_codes: Counter = field(default_factory=Counter)
    assumptions: int = 0

    @property
    def ok(self) -> bool:
        return not self.problems


def _bridge(v):
    return wfc.translation_to_bridge(v)


def _dot(a, b):
    return sum(a[k] * b[k] for k in range(3))


def check_member(mid, start, end, group, beta_deg) -> Tuple[object, List[str]]:
    """Axes from the frozen solver (in the solver frame) and the C1 check in bridge axes."""
    ax = fsa.member_axes(wfc.coords_to_solver(start), wfc.coords_to_solver(end),
                         beta_deg * am.UNITS["angle"]["deg"], mid)
    x, y, z = _bridge(ax.x), _bridge(ax.y), _bridge(ax.z)
    rule, probs = GROUP_RULE[group], []
    if rule == STRUCTURAL_PLANE:
        if start[1] != end[1]:
            probs.append(f"member {mid} ({group}) is not in a plane y = const")
        if abs(abs(z[1]) - 1.0) > TOL:
            probs.append(f"member {mid} ({group}): strong bending not in its structural plane "
                         f"(local z = {tuple(round(c, 6) for c in z)}, expected +/-Y)")
    elif rule == TRANSVERSE_PLANE:
        if abs(abs(x[1]) - 1.0) > TOL or abs(abs(y[2]) - 1.0) > TOL:
            probs.append(f"member {mid} ({group}): expected x along Y and local y vertical, "
                         f"got x {tuple(round(c, 6) for c in x)}, y {tuple(round(c, 6) for c in y)}")
    else:
        p = tuple((1.0 if k == 2 else 0.0) - x[2] * x[k] for k in range(3))
        n = math.sqrt(_dot(p, p))
        if beta_deg != 0.0 or _dot(y, tuple(c / n for c in p)) < 1.0 - TOL:
            probs.append(f"member {mid} ({group}): expected the solver default (local y = projection of +Z)")
    return ax, probs


def validate(path: Path = OUT_PATH) -> Validation:
    v = Validation()
    nodes, members, _ = r1_geometry()
    ref = am.GeometryRef(frozenset(nodes), {m: (i, j, math.dist(nodes[i], nodes[j])) for m, (i, j, _) in members.items()})
    loaded = wdf.load_file(path, ref, {m: g for m, (_, _, g) in members.items()})
    v.report_status = loaded.report.status
    v.report_codes = Counter(d.code for d in loaded.report.diagnostics)
    v.assumptions = len(loaded.assumptions)
    if v.report_codes.get("AM603"):
        v.problems.append("beta is still unknown for some members (AM603)")
    if v.report_status == am.COMPLETE:
        v.problems.append("definitions must not be COMPLETE (materials, sections and supports are unassigned)")
    defs = {md.member_id: md for md in loaded.model.members}
    if set(defs) != set(members):
        v.problems.append("member definitions do not cover exactly the R1 members")
    for mid in sorted(members):
        i, j, g = members[mid]
        md = defs.get(mid)
        if md is None:
            continue
        b = md.beta
        if not (isinstance(b.value, (int, float)) and b.unit == UNIT and isinstance(b.provenance, am.Provenance)
                and b.provenance.source.startswith(wdf.ASSUMPTION_PREFIX)):
            v.problems.append(f"member {mid}: beta must be a known value in deg with assumption provenance")
            continue
        expected = OVERRIDE_BETA_DEG if mid in ARCH_DIAGONAL_OVERRIDES + DECK_WEB_VERTICAL_OVERRIDES \
            else GROUP_BETA_DEG[g]
        if float(b.value) != expected:
            v.problems.append(f"member {mid} ({g}): beta {b.value} deg, expected {expected:g}")
        ax, probs = check_member(mid, nodes[i], nodes[j], g, float(b.value))
        v.problems += probs
        v.members_checked += 1
        v.beta_counts[(g, float(b.value))] += 1
        v.references[(g, ax.reference)] += 1
        v.by_group.setdefault(g, Counter())["ok" if not probs else "fail"] += 1
        if mid in GUARD_MEMBERS:
            xz = abs(_bridge(ax.x)[2])
            v.guard.append((mid, xz, ax.reference))
            if ax.reference != "Y" or not xz < fsa.REFERENCE_THRESHOLD:
                v.problems.append(f"GUARD member {mid}: solver reference {ax.reference} (|x.Z| = {xz:.4f}); "
                                  f"the C1 beta for this member was set for reference Y and must be reviewed")
    if sorted(m for m, *_ in v.guard) != sorted(GUARD_MEMBERS):
        v.problems.append("guard members missing from R1")
    return v


# ---------------------------------------------------------------- files and command line
def write(path: Path = OUT_PATH) -> Path:
    t = text()
    if path.exists():
        if path.read_bytes() != t.encode("utf-8"):
            raise ConventionError(f"{path} exists with different content; not overwritten")
        return path
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(t.encode("utf-8"))
    tmp.replace(path)
    return path


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["write"], ["verify"]):
        print("usage: workbench_beta_convention.py write|verify")
        return 2
    try:
        if args == ["write"]:
            print(f"written (or already identical): {write()}")
        if not OUT_PATH.exists() or OUT_PATH.read_bytes() != text().encode("utf-8"):
            print(f"{OUT_PATH} is missing or differs from a fresh regeneration")
            return 1
        v = validate()
    except (ConventionError, wdf.DefinitionsFileError) as exc:
        print(f"CONVENTION ERROR: {exc}")
        return 1
    print(f"members checked: {v.members_checked}; definitions status {v.report_status} "
          f"(codes {dict(sorted(v.report_codes.items()))}); assumption uses {v.assumptions}")
    for g in sorted(v.by_group):
        print(f"  {g}: {dict(v.by_group[g])}  beta {sorted((b, n) for (gg, b), n in v.beta_counts.items() if gg == g)}"
              f"  solver reference {sorted((r, n) for (gg, r), n in v.references.items() if gg == g)}")
    print("  guard:", [(m, round(xz, 4), r) for m, xz, r in v.guard])
    for p in v.problems:
        print("PROBLEM:", p)
    return 0 if v.ok else 1


if __name__ == "__main__":
    sys.exit(main())
