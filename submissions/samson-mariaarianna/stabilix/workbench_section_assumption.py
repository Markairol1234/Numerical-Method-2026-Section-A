"""Section assumption SC1 for the Sydney Harbour Bridge conceptual model R1 (2026-11-07).

APPROVED CONCEPTUAL MODELLING ASSUMPTION (project owner): HYPOTHETICAL cross-sections, not
verified sections of the actual bridge.  See ADR-0014.

Every section is defined by documented dimensions and its properties are computed here:
  - A, I_strong, I_weak: exact composite rectangles (non-overlapping plates);
    I_strong = integral y^2 dA (local y = depth D, the C1 strong-bending direction),
    I_weak = integral z^2 dA (local z = width B);
  - J of closed boxes: multi-cell Bredt-Batho (n webs -> n - 1 cells; cell compatibility and
    torque equilibrium solved as a linear system), thin-walled centreline dimensions;
  - J of open I-sections: thin-walled Saint-Venant with end correction
    2 B tf^3 / 3 (1 - 0.63 tf / B) + (D - 2 tf) tw^3 / 3  (uncertainty about +/-20 %);
  - SC_HANGER: provisional surrogate H-A (approved values stored exactly):
    A = 0.08100 m2 (two 900 x 45 mm plates), I_strong = I_weak = 1.36687e-5 m4 (independent
    plates, lower bound), J = 5.2953e-5 m4 (open two-plate lower bound).  The hanger bending
    and torsion values are NUMERICAL SURROGATES, not verified physical properties.
Sources of the few published dimensions (secondary, not verified against drawings):
Railway Wonders of the World, "Sydney Harbour" (lower chord depth 4 ft - 8 ft 3 in, web plates
2 in, upper chord depth 3 ft 4 in, hanger "box section open on two sides").

Assignments: 11 group-level sections and 140 member overrides (56 upper chords, 84 deck
interior longitudinals).  C1 beta, SA1 supports and MA1 material are unchanged.  Releases and
loads stay unknown, so the file validates INCOMPLETE (AM604, AM608) and the runner rejects it
before the solver.

Input  definitions/sydney_harbour_bridge_R1_C1_SA1_MA1.definitions.json (checked identical to a
       fresh MA1 regeneration)
Output definitions/sydney_harbour_bridge_R1_C1_SA1_MA1_SC1.definitions.json

Command line
  python -B workbench_section_assumption.py write    (identical file: no-op; different: refused)
  python -B workbench_section_assumption.py verify
"""
from __future__ import annotations

import copy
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
import workbench_material_assumption as ma
import workbench_support_assumption as sa

PROJECT_DIR = Path(__file__).resolve().parent
IN_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1.definitions.json"
OUT_PATH = PROJECT_DIR / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1.definitions.json"
ASSUMPTION_ID = "SC1"
ADR = "ADR-0014_SECTION_ASSUMPTION_SC1"
APPROVAL = "project owner (conceptual modelling approval, 2026-11-07)"
OPEN_J_UNCERTAINTY = 0.20
PUBLISHED = ("Railway Wonders of the World, 'Sydney Harbour' (secondary; text appears to derive from 1930s "
             "'Wonders of World Engineering'; not verified against drawings)")

# ---------------------------------------------------------------- the 13 sections (approved dimensions, metres)
# kind: box (D, B, tf, tw, n_webs) | I (D, B, tf, tw) | plates (b, t, spacing)
SECTION_DIMS: Dict[str, Tuple[str, Tuple[float, ...], str]] = {
    "SC_ARCH_CHORD_LOWER": ("box", (1.85, 1.20, 0.050, 0.0508, 4),
                            "D 1.85 = midpoint of published 1.22-2.51 m depth range; web plates 50.8 mm (2 in) "
                            "published; B 1.20, tf 50 mm and 4 webs hypothetical"),
    "SC_ARCH_CHORD_UPPER": ("box", (1.016, 0.90, 0.032, 0.032, 4),
                            "D 1.016 (3 ft 4 in) published; B 0.90 by the hypothetical rule B <= 0.9 D (C1); "
                            "t 32 mm and 4 webs hypothetical"),
    "SC_ARCH_VERTICAL": ("box", (1.00, 0.80, 0.025, 0.025, 2), "all dimensions hypothetical"),
    "SC_ARCH_DIAGONAL": ("box", (1.00, 0.80, 0.025, 0.025, 2), "all dimensions hypothetical (same as vertical)"),
    "SC_SPANDREL_POST": ("box", (1.00, 0.80, 0.030, 0.030, 2), "all dimensions hypothetical"),
    "SC_DECK_TRUSS_CHORD": ("box", (0.80, 0.60, 0.025, 0.025, 2), "all dimensions hypothetical"),
    "SC_ARCH_TRANSVERSE": ("I", (1.00, 0.50, 0.025, 0.016), "all dimensions hypothetical"),
    "SC_ARCH_LATERAL": ("I", (0.60, 0.45, 0.020, 0.012), "laced bracing treated as solid built-up I; hypothetical"),
    "SC_DECK_PLAN_BRACE": ("I", (0.60, 0.45, 0.020, 0.012), "laced bracing treated as solid built-up I; hypothetical"),
    "SC_DECK_STRINGER": ("I", (1.50, 0.60, 0.040, 0.016),
                         "several plate-girder stringers (published form) lumped into one R1 line; dimensions "
                         "hypothetical"),
    "SC_DECK_TRUSS_WEB": ("I", (0.50, 0.40, 0.020, 0.012), "all dimensions hypothetical"),
    "SC_FLOOR_BEAM": ("I", (3.00, 0.80, 0.080, 0.025),
                      "continuous cross girder (published 160 ft, up to 110 tons -> ~0.29 m2 gross); dimensions "
                      "hypothetical"),
    "SC_HANGER": ("plates", (0.90, 0.045, 0.90),
                  "H-A surrogate: published form 'box section open on two sides'; plates 900 x 45 mm at 900 mm "
                  "hypothetical; lacing ignored"),
}
HANGER_HA = {"A": 0.08100, "I_strong": 1.36687e-5, "I_weak": 1.36687e-5, "J": 5.2953e-5}
GROUP_SECTION: Dict[str, str] = {
    "ARCH_CHORD": "SC_ARCH_CHORD_LOWER", "ARCH_WEB": "SC_ARCH_VERTICAL", "ARCH_DIAGONAL": "SC_ARCH_DIAGONAL",
    "ARCH_TRANSVERSE": "SC_ARCH_TRANSVERSE", "ARCH_LATERAL": "SC_ARCH_LATERAL",
    "DECK_PLAN_BRACE": "SC_DECK_PLAN_BRACE", "HANGER": "SC_HANGER", "SPANDREL_POST": "SC_SPANDREL_POST",
    "DECK_CHORD": "SC_DECK_TRUSS_CHORD", "DECK_WEB": "SC_DECK_TRUSS_WEB", "FLOOR_BEAM": "SC_FLOOR_BEAM"}
UPPER_CHORD_OVERRIDES: Tuple[int, ...] = tuple(range(483, 511)) + tuple(range(625, 653))
STRINGER_OVERRIDES: Tuple[int, ...] = tuple(range(29, 113))
LIMITATIONS = (
    "Hypothetical gross homogeneous prismatic sections: no rivet holes, lacing flexibility, shear lag, local "
    "buckling or connection eccentricity.",
    "Euler-Bernoulli elements: no shear deformation (significant for outer floor-beam bays and short members).",
    "Saint-Venant torsion only, no warping; open-section J uncertain by about +/-20 %.",
    "Rigid joints everywhere (no truss elements or releases at Stage 4): bending in hangers and bracing is not "
    "meaningful.",
    "Hanger bending and torsion are numerical surrogates (H-A); the 2.15 m hangers are a conceptual-geometry "
    "artefact (published shortest hanger about 6.1 m); deck horizontal restraint relies mainly on the spandrel "
    "posts.",
    "No capacity, buckling, fatigue or code-compliance conclusions can be drawn.")


class SectionError(ValueError):
    pass


# ---------------------------------------------------------------- property calculations
def rectangles(kind: str, d: Tuple[float, ...]) -> List[Tuple[float, float, float, float]]:
    """Non-overlapping plates (y0, y1, z0, z1), centred on the origin."""
    if kind == "box":
        D, B, tf, tw, n = d
        r = [(D / 2 - tf, D / 2, -B / 2, B / 2), (-D / 2, -D / 2 + tf, -B / 2, B / 2)]
        for k in range(int(n)):
            zc = -(B - tw) / 2 + k * (B - tw) / (n - 1)
            r.append((-D / 2 + tf, D / 2 - tf, zc - tw / 2, zc + tw / 2))
        return r
    if kind == "I":
        D, B, tf, tw = d
        return [(D / 2 - tf, D / 2, -B / 2, B / 2), (-D / 2, -D / 2 + tf, -B / 2, B / 2),
                (-D / 2 + tf, D / 2 - tf, -tw / 2, tw / 2)]
    if kind == "plates":
        b, t, s = d
        return [(s / 2 - t / 2, s / 2 + t / 2, -b / 2, b / 2), (-s / 2 - t / 2, -s / 2 + t / 2, -b / 2, b / 2)]
    raise SectionError(f"unknown section kind {kind!r}")


def composite(rects) -> Tuple[float, float, float, float, float, float]:
    """(A, I_strong = int (y - yc)^2 dA, I_weak = int (z - zc)^2 dA, yc, zc, Iyz) exactly."""
    for i, a in enumerate(rects):
        if not (a[1] > a[0] and a[3] > a[2]):
            raise SectionError(f"degenerate plate {a}")
        for b in rects[i + 1:]:
            if min(a[1], b[1]) - max(a[0], b[0]) > 1e-12 and min(a[3], b[3]) - max(a[2], b[2]) > 1e-12:
                raise SectionError("plates overlap")
    areas = [(r[1] - r[0]) * (r[3] - r[2]) for r in rects]
    A = math.fsum(areas)
    yc = math.fsum(a * (r[0] + r[1]) / 2 for a, r in zip(areas, rects)) / A
    zc = math.fsum(a * (r[2] + r[3]) / 2 for a, r in zip(areas, rects)) / A
    Is = math.fsum((r[3] - r[2]) * ((r[1] - yc) ** 3 - (r[0] - yc) ** 3) / 3 for r in rects)
    Iw = math.fsum((r[1] - r[0]) * ((r[3] - zc) ** 3 - (r[2] - zc) ** 3) / 3 for r in rects)
    Iyz = math.fsum(((r[1] - yc) ** 2 - (r[0] - yc) ** 2) / 2 * ((r[3] - zc) ** 2 - (r[2] - zc) ** 2) / 2
                    for r in rects)
    return A, Is, Iw, yc, zc, Iyz


def j_multicell(D, B, tf, tw, n) -> Tuple[float, List[float]]:
    """Bredt-Batho for n - 1 side-by-side cells (G theta' = 1):
    compatibility (1 / 2A_i) [q_i sum_i(s/t) - (q_{i-1} + q_{i+1}) h / tw] = 1, J = sum 2 A_i q_i."""
    n = int(n)
    h = D - tf
    zs = [-(B - tw) / 2 + k * (B - tw) / (n - 1) for k in range(n)]
    widths = [zs[k + 1] - zs[k] for k in range(n - 1)]
    m = len(widths)
    M = np.zeros((m, m))
    for i, b in enumerate(widths):
        Ai = b * h
        M[i, i] = (2 * b / tf + 2 * h / tw) / (2 * Ai)
        if i > 0:
            M[i, i - 1] = -(h / tw) / (2 * Ai)
        if i < m - 1:
            M[i, i + 1] = -(h / tw) / (2 * Ai)
    q = np.linalg.solve(M, np.ones(m))
    return float(math.fsum(2 * b * h * qi for b, qi in zip(widths, q))), [float(x) for x in q]


def j_open_i(D, B, tf, tw) -> float:
    return 2 * B * tf ** 3 / 3 * (1 - 0.63 * tf / B) + (D - 2 * tf) * tw ** 3 / 3


def j_open_plates(b, t) -> float:
    return 2 * b * t ** 3 / 3 * (1 - 0.63 * t / b)


def compute(sid: str) -> dict:
    """Computed properties and the method text for one section."""
    kind, d, basis = SECTION_DIMS[sid]
    A, Is, Iw, yc, zc, Iyz = composite(rectangles(kind, d))
    if abs(yc) > 1e-12 or abs(zc) > 1e-12 or abs(Iyz) > 1e-15:
        raise SectionError(f"{sid} is not doubly symmetric about its centroid")
    if kind == "box":
        J, q = j_multicell(*d)
        jm = (f"multi-cell Bredt-Batho, {int(d[4]) - 1} cell(s), shear flows q/(G theta') = "
              f"{[round(x, 6) for x in q]}")
    elif kind == "I":
        J = j_open_i(*d)
        jm = f"thin-walled open section with end correction (uncertainty about +/-{OPEN_J_UNCERTAINTY:.0%})"
    else:
        J = j_open_plates(d[0], d[1])
        jm = "open two-plate lower bound with end correction (lacing ignored)"
    return {"kind": kind, "dims": d, "basis": basis, "A": A, "I_strong": Is, "I_weak": Iw, "J": J,
            "j_method": jm, "composite_I_strong": Is}


def stored(sid: str) -> Dict[str, float]:
    """Values written to the file: computed values, except the approved H-A hanger surrogate."""
    c = compute(sid)
    if sid == "SC_HANGER":
        return dict(HANGER_HA)
    return {k: c[k] for k in ("A", "I_strong", "I_weak", "J")}


def hanger_derivation() -> Dict[str, float]:
    """The documented H-A derivation (independent plates)."""
    b, t, _ = SECTION_DIMS["SC_HANGER"][1]
    I_ind = 2 * b * t ** 3 / 12
    return {"A": 2 * b * t, "I_strong": I_ind, "I_weak": I_ind, "J": j_open_plates(b, t)}


# ---------------------------------------------------------------- the definitions document
def _prov(note: str) -> dict:
    return {"basis": "assumption",
            "source": (f"Section assumption {ASSUMPTION_ID}: hypothetical section computed from documented "
                       f"dimensions (see {ADR}); published dimensions only from {PUBLISHED}"),
            "reference": ADR, "note": note, "approved_by": APPROVAL}


def _dims_text(kind, d) -> str:
    if kind == "box":
        return f"built-up box D {d[0]} x B {d[1]} m, tf {d[2]} m, tw {d[3]} m, {int(d[4])} webs"
    if kind == "I":
        return f"built-up I D {d[0]} x B {d[1]} m, tf {d[2]} m, tw {d[3]} m"
    return f"two plates {d[0]} x {d[1]} m, centroids {d[2]} m apart (lacing ignored)"


def section_entry(sid: str) -> dict:
    c = compute(sid)
    v = stored(sid)
    base = (f"{_dims_text(c['kind'], c['dims'])}; {c['basis']}. HYPOTHETICAL section (conceptual modelling "
            f"assumption), NOT a verified section of the actual Sydney Harbour Bridge.")
    notes = {"A": base + " A from exact composite rectangles.",
             "I_strong": base + " I_strong = integral y^2 dA (exact composite rectangles), bending in the C1 "
                               "strong plane.",
             "I_weak": base + " I_weak = integral z^2 dA (exact composite rectangles).",
             "J": base + f" J by {c['j_method']}."}
    if sid == "SC_HANGER":
        surrogate = (" H-A NUMERICAL SURROGATE, not a verified physical property: I_strong = I_weak = 2 b t^3 / 12 "
                     "(plates acting independently, lower bound; composite value with perfect lacing would be "
                     f"{c['composite_I_strong']:.6g} m4) and J = open two-plate lower bound. Approved values "
                     "stored exactly.")
        for k in ("I_strong", "I_weak", "J"):
            notes[k] += surrogate
        notes["A"] += " Axial area is the best-founded hanger property."
    return {"id": sid, "name": f"{sid}: {_dims_text(c['kind'], c['dims'])} (hypothetical, {ASSUMPTION_ID})",
            "A": {"value": v["A"], "unit": "m2", "provenance": _prov(notes["A"])},
            "I_strong": {"value": v["I_strong"], "unit": "m4", "provenance": _prov(notes["I_strong"])},
            "I_weak": {"value": v["I_weak"], "unit": "m4", "provenance": _prov(notes["I_weak"])},
            "J": {"value": v["J"], "unit": "m4", "provenance": _prov(notes["J"])}}


def assignment_provenance() -> dict:
    return {"basis": "assumption",
            "source": (f"Material assumption MA1 ({ma.ADR}) and section assumption {ASSUMPTION_ID} ({ADR}): "
                       f"{ma.MATERIAL_ID} and the SC1 group section assigned to every member of the group"),
            "reference": ADR,
            "note": ("Approved conceptual assumptions. Sections are hypothetical; 140 member overrides assign "
                     "SC_ARCH_CHORD_UPPER (upper chords) and SC_DECK_STRINGER (deck interior longitudinals). "
                     "Member end releases and loads are NOT assigned."),
            "approved_by": APPROVAL}


def base_document() -> dict:
    if not IN_PATH.exists() or IN_PATH.read_bytes() != ma.text().encode("utf-8"):
        raise SectionError(f"{IN_PATH} is missing or differs from a fresh MA1 regeneration")
    return json.loads(IN_PATH.read_text(encoding="utf-8"))


def definitions() -> dict:
    doc = base_document()
    if sorted(g["group"] for g in doc["group_assignments"]) != sorted(GROUP_SECTION):
        raise SectionError("member groups differ from the SC1 schedule")
    existing = {o["member"] for o in doc["member_overrides"]}
    if existing & set(UPPER_CHORD_OVERRIDES + STRINGER_OVERRIDES):
        raise SectionError("an SC1 override member already has an override entry")
    doc["name"] = ("Sydney Harbour Bridge (conceptual geometry R1) - analysis definitions, beta convention C1, "
                   "support assumption SA1, material assumption MA1, section assumption SC1")
    doc["description"] = (
        "Beta by convention C1 (ADR-0011), supports by SA1 (ADR-0012), material by MA1 (ADR-0013) and sections by "
        "SC1 (" + ADR + "): CONCEPTUAL MODELLING ASSUMPTIONS approved by the project owner, not verified properties "
        "of the real bridge. All 13 sections are HYPOTHETICAL and computed from documented dimensions; hanger "
        "bending and torsion are numerical surrogates (H-A). Section limitations: " + " ".join(LIMITATIONS) +
        " Material limitations: " + " ".join(ma.LIMITATIONS) + " Support limitations: " + " ".join(sa.LIMITATIONS) +
        " Member end releases and loads stay unknown, so this file validates INCOMPLETE. Frame BRIDGE_ZUP. "
        "Generated by workbench_section_assumption.py.")
    doc["sections"] = [section_entry(sid) for sid in sorted(SECTION_DIMS)]
    for g in doc["group_assignments"]:
        g["section"] = GROUP_SECTION[g["group"]]
        g["provenance"] = assignment_provenance()
    new = [{"member": m, "section": "SC_ARCH_CHORD_UPPER", "note": "SC1 override: upper arch chord"}
           for m in UPPER_CHORD_OVERRIDES]
    new += [{"member": m, "section": "SC_DECK_STRINGER", "note": "SC1 override: deck interior longitudinal "
             "(lumped stringers)"} for m in STRINGER_OVERRIDES]
    doc["member_overrides"] = sorted(doc["member_overrides"] + new, key=lambda o: o["member"])
    return doc


def text() -> str:
    return json.dumps(definitions(), indent=2, ensure_ascii=True, allow_nan=False) + "\n"


# ---------------------------------------------------------------- validation
@dataclass
class Validation:
    report_status: str = ""
    report_codes: Counter = field(default_factory=Counter)
    member_sections: Counter = field(default_factory=Counter)
    problems: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _expected_value(sid, key):
    return stored(sid)[key]


def check_sections(sections) -> List[str]:
    probs = []
    if not isinstance(sections, list):
        return ["sections must be a list"]
    ids = [s.get("id") if isinstance(s, dict) else None for s in sections]
    if sorted(i for i in ids if isinstance(i, str)) != sorted(SECTION_DIMS) or len(ids) != len(SECTION_DIMS):
        probs.append(f"sections must be exactly the 13 SC1 ids, got {ids}")
    for s in sections:
        if not isinstance(s, dict) or s.get("id") not in SECTION_DIMS:
            continue
        sid = s["id"]
        vals = {}
        for key, unit in (("A", "m2"), ("I_strong", "m4"), ("I_weak", "m4"), ("J", "m4")):
            v = s.get(key)
            if not isinstance(v, dict):
                probs.append(f"{sid}: {key} missing")
                continue
            val = v.get("value")
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
                probs.append(f"{sid}: {key} value {val!r} is not a finite number")
                continue
            if val <= 0:
                probs.append(f"{sid}: {key} = {val!r} must be positive")
            if v.get("unit") != unit:
                probs.append(f"{sid}: {key} unit {v.get('unit')!r} must be exactly {unit!r}")
            if val != _expected_value(sid, key):
                probs.append(f"{sid}: {key} = {val!r} differs from the approved value {_expected_value(sid, key)!r}")
            p = v.get("provenance") or {}
            if not (p.get("basis") == "assumption" and p.get("approved_by") and p.get("reference") == ADR
                    and "NOT a verified section" in p.get("note", "")):
                probs.append(f"{sid}: {key} provenance must be the approved SC1 assumption ({ADR})")
            if sid == "SC_HANGER" and key != "A" and "NUMERICAL SURROGATE" not in p.get("note", ""):
                probs.append(f"SC_HANGER: {key} must be labelled as a numerical surrogate")
            vals[key] = val
        if "I_strong" in vals and "I_weak" in vals and vals["I_strong"] < vals["I_weak"]:
            probs.append(f"{sid}: I_strong < I_weak (C1 strong plane would carry the smaller inertia)")
    return probs


def validate_document(doc: dict, check_beta_file: Path = None) -> Validation:
    v = Validation()
    v.problems += check_sections(doc.get("sections"))
    gmap = {g.get("group"): g for g in doc.get("group_assignments", [])}
    if set(gmap) != set(GROUP_SECTION):
        v.problems.append("all 11 member groups must be present")
    for gname, sid in GROUP_SECTION.items():
        g = gmap.get(gname, {})
        if g.get("section") != sid:
            v.problems.append(f"group {gname}: section {g.get('section')!r}, expected {sid}")
        if g.get("material") != ma.MATERIAL_ID:
            v.problems.append(f"group {gname}: MA1 material changed")
        if g.get("provenance") != assignment_provenance():
            v.problems.append(f"group {gname}: assignment provenance must be the MA1 + SC1 assumption")
    sec_over = {o.get("member"): o.get("section") for o in doc.get("member_overrides", []) if "section" in o}
    expected = {m: "SC_ARCH_CHORD_UPPER" for m in UPPER_CHORD_OVERRIDES}
    expected.update({m: "SC_DECK_STRINGER" for m in STRINGER_OVERRIDES})
    if sec_over != expected:
        extra, missing = set(sec_over) - set(expected), set(expected) - set(sec_over)
        wrong = sorted(m for m in set(sec_over) & set(expected) if sec_over[m] != expected[m])
        v.problems.append(f"section overrides differ from the 140 approved (extra {sorted(extra)[:5]}, "
                          f"missing {sorted(missing)[:5]}, wrong section {wrong[:5]})")
    if any("material" in o for o in doc.get("member_overrides", [])):
        v.problems.append("member overrides must not set material")
    if doc.get("load_cases") or doc.get("loads"):
        v.problems.append("no load case or load may be defined in SC1 (self-weight not activated)")
    # earlier stages preserved
    try:
        base = base_document()
    except SectionError as exc:
        v.problems.append(str(exc))
        base = None
    if base is not None:
        if doc.get("materials") != base["materials"]:
            v.problems.append("MA1 materials changed")
        if doc.get("supports") != base["supports"]:
            v.problems.append("SA1 supports changed")
        c1 = [o for o in doc.get("member_overrides", []) if "beta" in o]
        if c1 != base["member_overrides"]:
            v.problems.append("C1 beta overrides changed")
        a, b = copy.deepcopy(doc), copy.deepcopy(base)
        for d in (a, b):
            for k in ("name", "description", "sections", "member_overrides"):
                d.pop(k, None)
            for g in d.get("group_assignments", []):
                g.pop("section", None)
                g.pop("provenance", None)
        if a != b:
            v.problems.append("content other than the SC1 fields differs from the MA1 stage file")
    # loader + validator
    nodes, members, _ = bc.r1_geometry()
    ref = am.GeometryRef(frozenset(nodes), {m: (i, j, math.dist(nodes[i], nodes[j])) for m, (i, j, _) in members.items()})
    try:
        loaded = wdf.load_text(json.dumps(doc), ref, {m: g for m, (_, _, g) in members.items()})
    except wdf.DefinitionsFileError as exc:
        v.problems.append(f"definitions file rejected by the loader: {exc}")
        return v
    v.report_status = loaded.report.status
    v.report_codes = Counter(d.code for d in loaded.report.diagnostics)
    v.member_sections = Counter(md.section for md in loaded.model.members)
    ids = {s.get("id") for s in doc.get("sections", []) if isinstance(s, dict)}
    if len(loaded.model.members) != 852 or any(md.section not in ids for md in loaded.model.members):
        v.problems.append("every one of the 852 members must have exactly one defined section")
    for code in ("AM602", "AM502", "AM504", "AM601", "AM603", "AM606", "AM607", "AM201", "AM202", "AM203",
                 "AM204", "AM303"):
        if code in v.report_codes:
            v.problems.append(f"unexpected diagnostic {code}")
    for code in ("AM604", "AM608"):
        if code not in v.report_codes:
            v.problems.append(f"{code} expected (releases / loads still unknown)")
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
            raise SectionError(f"{path} exists with different content; not overwritten")
        return path
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(t.encode("utf-8"))
    tmp.replace(path)
    return path


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args not in (["write"], ["verify"]):
        print("usage: workbench_section_assumption.py write|verify")
        return 2
    try:
        if args == ["write"]:
            print(f"written (or already identical): {write()}")
        if not OUT_PATH.exists() or OUT_PATH.read_bytes() != text().encode("utf-8"):
            print(f"{OUT_PATH} is missing or differs from a fresh regeneration")
            return 1
        v = validate()
    except (SectionError, ma.MaterialError, sa.SupportError, bc.ConventionError, wdf.DefinitionsFileError) as exc:
        print(f"SECTION ERROR: {exc}")
        return 1
    print(f"definitions status {v.report_status}; codes {dict(sorted(v.report_codes.items()))}")
    print(f"members per section {dict(sorted(v.member_sections.items()))}")
    for sid in sorted(SECTION_DIMS):
        s = stored(sid)
        print(f"  {sid:21s} A {s['A']:.6g} m2  I_strong {s['I_strong']:.6g}  I_weak {s['I_weak']:.6g}  J {s['J']:.6g} m4")
    for p in v.problems:
        print("PROBLEM:", p)
    return 0 if v.ok else 1


if __name__ == "__main__":
    sys.exit(main())
