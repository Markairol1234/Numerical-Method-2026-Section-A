"""Synthetic end-to-end benchmarks for the analysis runner (2026-11-06).

Every input here is either taken from the frozen benchmark library (BM02, BM05, BM07:
independent hand / closed-form references, Phase 4.3) or is a SYNTHETIC test value chosen
for a hand calculation.  None of it is Sydney Harbour Bridge data.

The cases are written in the bridge frame (BRIDGE_ZUP: X along, Y transverse, Z up) and run
through the whole pipeline (definitions file -> validation -> frame conversion -> Stage 4
solver -> results converted back to the bridge frame), then compared with references:

  BM02_CANTILEVER   library BM02, planar cantilever, tip load (solver -FY = bridge -FZ)
  BM05_3D           library BM05, vertical 3D cantilever, horizontal tip load
  BM07_CANTILEVER   library BM07, cantilever with tip rotation reference
  MULTI_3D          synthetic: horizontal cantilever, tip loads FX, FY, FZ and MX at once
                    (closed-form Euler-Bernoulli superposition, below)
  SELF_WEIGHT       synthetic: two-element cantilever under self-weight only (two-node
                    lumped nodal loads; closed-form point-load superposition, below)
  ROUND_TRIP        synthetic: 3-member space frame with partial supports, beta = 30 deg on
                    one member and loads in several directions; compared with a direct
                    solver run on solver-frame inputs written out by hand (not converted
                    by workbench_frame_conversion), mapped back to the bridge frame by hand.

Library references are in solver axes; they are mapped to bridge axes by hand
(solver UX, UY, UZ, RX, RY, RZ = bridge UX, UZ, -UY, RX, RZ, -RY), not by the converter.

Command line
  python -B workbench_synthetic_benchmarks.py write [--force]   regenerate benchmarks/synthetic/
  python -B workbench_synthetic_benchmarks.py verify [--out-dir DIR]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import workbench_analysis_model as am
import workbench_analysis_runner as war
import workbench_benchmark_library as bl
import workbench_frame_conversion as wfc

HERE = Path(__file__).resolve().parent
CASES_DIR = HERE / "benchmarks" / "synthetic"
SYN = "SYNTHETIC BENCHMARK - chosen test value, not engineering data"
SYN_REF = "workbench_synthetic_benchmarks.py"
DISP, REAC = "displacement", "reaction"
# solver component index -> (bridge index, sign), written by hand (not by the converter)
SOLVER_TO_BRIDGE_INDEX = {0: (0, 1.0), 1: (2, 1.0), 2: (1, -1.0), 3: (3, 1.0), 4: (5, 1.0), 5: (4, -1.0)}


def solver6_to_bridge_by_hand(v: Sequence[float]) -> Tuple[float, ...]:
    out = [0.0] * 6
    for k, (b, s) in SOLVER_TO_BRIDGE_INDEX.items():
        out[b] = s * v[k] + 0.0
    return tuple(out)


@dataclass(frozen=True)
class Expected:
    node: int
    quantity: str                     # DISP or REAC
    component: str                    # bridge-frame label (UX..RZ or FX..MZ)
    value: float                      # SI
    abs_tol: float
    rel_tol: float
    source: str

    def passes(self, got: float) -> bool:
        return abs(got - self.value) <= max(self.abs_tol, self.rel_tol * abs(self.value))


@dataclass(frozen=True)
class Case:
    id: str
    title: str
    description: str
    geometry: dict
    definitions: dict
    case_id: str
    gravity: Optional[dict]
    expected: Tuple[Expected, ...]
    equations: Tuple[str, ...]
    reference: str                    # "benchmark library", "hand calculation", "direct solver run"
    direct: Optional[Callable[[], Tuple[Expected, ...]]] = field(default=None, compare=False)

    @property
    def geometry_path(self) -> Path:
        return CASES_DIR / f"{self.id.lower()}.geometry.json"

    @property
    def definitions_path(self) -> Path:
        return CASES_DIR / f"{self.id.lower()}.definitions.json"


# ---------------------------------------------------------------- JSON builders
def _z(v):
    return float(v) + 0.0


def _prov(source, reference=""):
    p = {"basis": "source", "source": source}
    if reference:
        p["reference"] = reference
    return p


def _val(v, unit, prov):
    return {"value": v, "unit": unit, "provenance": prov}


def _unk():
    return {"value": None, "unit": None, "provenance": None}


def _sv_json(sv: am.SourcedValue, fallback: str) -> dict:
    if not sv.known:
        return _unk()
    p = sv.provenance
    src = p.source if isinstance(p, am.Provenance) and p.source.strip() else fallback
    d = {"value": sv.value, "unit": sv.unit,
         "provenance": _prov(src, p.reference if isinstance(p, am.Provenance) else "")}
    note = " ".join(x for x in (sv.note, p.note if isinstance(p, am.Provenance) else "") if x)
    if note:
        d["note"] = note
    return d


def _geometry(name, nodes, members, description):
    return {"format": war.GEOMETRY_FORMAT, "frame": wfc.BRIDGE_FRAME, "units": {"length": "m"},
            "name": name, "description": description,
            "nodes": [{"id": n, "xyz": [_z(c) for c in p]} for n, p in nodes],
            "members": [{"id": m, "i": i, "j": j, "group": g} for m, i, j, g in members]}


def _definitions(name, description, materials, sections, groups, supports, cases, loads, overrides=()):
    return {"format": wdf_format(), "schema_version": am.SCHEMA_VERSION, "frame": wfc.BRIDGE_FRAME,
            "name": name, "description": description, "materials": materials, "sections": sections,
            "group_assignments": groups, "member_overrides": list(overrides), "supports": supports,
            "load_cases": cases, "loads": loads}


def wdf_format():
    import workbench_definitions_file as wdf
    return wdf.FORMAT


CONNECTED = ["connected"] * 6


# ---------------------------------------------------------------- library benchmarks
def _from_library(bid: str, case_name: str) -> Case:
    b = bl.get(bid)
    fallback = f"workbench_benchmark_library {bid} ({b.name})"
    nodes = [(n, wfc.coords_to_bridge(p)) for n, p in b.nodes]
    members = [(m, i, j, "MEMBERS") for m, i, j in b.members]
    m0 = b.model.members[0]
    assert all((md.material, md.section, md.beta, md.release_i, md.release_j) ==
               (m0.material, m0.section, m0.beta, m0.release_i, m0.release_j) for md in b.model.members)
    mats = [{"id": m.id, "E": _sv_json(m.E, fallback), "G": _sv_json(m.G, fallback),
             "density": _sv_json(m.density, fallback)} for m in b.model.materials]
    secs = [{"id": s.id, "A": _sv_json(s.A, fallback), "I_strong": _sv_json(s.I_strong, fallback),
             "I_weak": _sv_json(s.I_weak, fallback), "J": _sv_json(s.J, fallback)} for s in b.model.sections]
    groups = [{"group": "MEMBERS", "material": m0.material, "section": m0.section,
               "beta": _sv_json(m0.beta, fallback), "release_i": list(m0.release_i),
               "release_j": list(m0.release_j), "provenance": _prov(fallback)}]
    supports = []
    for s in b.model.supports:
        flags = wfc.restraints_to_bridge(tuple(r == am.RESTRAINED for r in s.restraints))
        supports.append({"node": s.node_id, "restraints": [am.RESTRAINED if f else am.FREE for f in flags],
                         "provenance": _prov(fallback), "note": f"{bid} supports, reordered to bridge axes"})
    cases = [{"id": c.id, "title": c.title or c.id, "category": c.category or "benchmark",
              "provenance": _prov(fallback)} for c in b.model.load_cases]
    loads = []
    for ld in b.model.loads:
        direction, value = wfc.nodal_direction_to_bridge(ld.direction, ld.value.value)
        loads.append({"id": ld.id, "case": ld.case, "kind": "nodal", "direction": direction,
                      "target": ld.target, "value": {**_sv_json(ld.value, fallback), "value": _z(value)}})
    expected = []
    for e in b.expected:
        if not e.location.startswith("node ") or e.kind not in ("force", "moment", "displacement", "rotation"):
            continue                                   # member forces: not produced by Stage 4
        node = int(e.location.split()[1])
        quantity = DISP if e.kind in ("displacement", "rotation") else REAC
        labels = war.DISP_ORDER if quantity == DISP else war.FORCE_ORDER
        k, sign = SOLVER_TO_BRIDGE_INDEX[labels.index(e.component)]
        expected.append(Expected(node, quantity, labels[k], _z(sign * e.value), e.tolerance.abs_tol,
                                 e.tolerance.rel_tol, f"{bid} {e.id} ({e.equation})"))
    desc = (f"Benchmark library {bid} '{b.name}' (frozen, independent references) rewritten in bridge "
            "axes: coordinates, supports and loads converted; values and sources unchanged.")
    return Case(case_name, b.name, desc,
                _geometry(f"{bid} geometry (bridge frame)", nodes, members, desc),
                _definitions(f"{bid} {b.name}", desc, mats, secs, groups, supports, cases, loads),
                b.model.load_cases[0].id, None, tuple(expected),
                tuple(f"{e.id}: {e.equation}" for e in b.expected), "benchmark library")


# ---------------------------------------------------------------- synthetic: multi-direction 3D
E, G_MOD = 200e9, 80e9                      # Pa (synthetic)


def _multi_3d() -> Case:
    L, A, Is, Iw, J = 4.0, 0.02, 3e-4, 1e-4, 2e-4
    FX, FY, FZ, MX = 50e3, 10e3, -20e3, 5e3
    p = _prov(SYN, SYN_REF + " MULTI_3D")
    nodes = [(1, (0.0, 0.0, 0.0)), (2, (L, 0.0, 0.0))]
    desc = ("Synthetic horizontal cantilever along bridge X (L = 4 m), fixed at node 1, with tip loads "
            "FX = 50 kN, FY = 10 kN, FZ = -20 kN and MX = 5 kN*m at node 2. beta = 0, so local y is "
            "vertical: I_strong carries vertical (Z) bending and I_weak horizontal (Y) bending.")
    defs = _definitions(
        "MULTI_3D synthetic cantilever", desc,
        [{"id": "SYN_STEEL", "E": _val(E, "Pa", p), "G": _val(G_MOD, "Pa", p), "density": _unk()}],
        [{"id": "SYN_SEC", "A": _val(A, "m2", p), "I_strong": _val(Is, "m4", p), "I_weak": _val(Iw, "m4", p),
          "J": _val(J, "m4", p)}],
        [{"group": "MEMBERS", "material": "SYN_STEEL", "section": "SYN_SEC", "beta": _val(0, "rad", p),
          "release_i": CONNECTED, "release_j": CONNECTED, "provenance": p}],
        [{"node": 1, "restraints": [am.RESTRAINED] * 6, "provenance": p}],
        [{"id": "LC1", "title": "tip loads", "category": "synthetic", "provenance": p}],
        [{"id": f"P_{d}", "case": "LC1", "kind": "nodal", "direction": d, "target": 2, "value": _val(v, u, p)}
         for d, v, u in (("FX", FX / 1e3, "kN"), ("FY", FY / 1e3, "kN"), ("FZ", FZ / 1e3, "kN"),
                         ("MX", MX / 1e3, "kN*m"))])
    tol = dict(abs_tol=1e-12, rel_tol=1e-9)
    hand = "closed form (Euler-Bernoulli cantilever, tip loads)"
    exp = [
        Expected(2, DISP, "UX", FX * L / (E * A), source=f"{hand}: FX L / (E A)", **tol),
        Expected(2, DISP, "UY", FY * L ** 3 / (3 * E * Iw), source=f"{hand}: FY L^3 / (3 E I_weak)", **tol),
        Expected(2, DISP, "UZ", FZ * L ** 3 / (3 * E * Is), source=f"{hand}: FZ L^3 / (3 E I_strong)", **tol),
        Expected(2, DISP, "RX", MX * L / (G_MOD * J), source=f"{hand}: MX L / (G J)", **tol),
        Expected(2, DISP, "RY", -FZ * L ** 2 / (2 * E * Is), source=f"{hand}: -FZ L^2 / (2 E I_strong)", **tol),
        Expected(2, DISP, "RZ", FY * L ** 2 / (2 * E * Iw), source=f"{hand}: FY L^2 / (2 E I_weak)", **tol),
        Expected(1, REAC, "FX", -FX, 1e-6, 1e-9, "equilibrium: -FX"),
        Expected(1, REAC, "FY", -FY, 1e-6, 1e-9, "equilibrium: -FY"),
        Expected(1, REAC, "FZ", -FZ, 1e-6, 1e-9, "equilibrium: -FZ"),
        Expected(1, REAC, "MX", -MX, 1e-6, 1e-9, "equilibrium: -MX"),
        Expected(1, REAC, "MY", L * FZ, 1e-6, 1e-9, "equilibrium: -(r x F)_Y = L FZ"),
        Expected(1, REAC, "MZ", -L * FY, 1e-6, 1e-9, "equilibrium: -(r x F)_Z = -L FY"),
    ]
    eq = ("UX = FX L/(E A)", "UY = FY L^3/(3 E I_weak)", "UZ = FZ L^3/(3 E I_strong)", "RX = MX L/(G J)",
          "RY = -FZ L^2/(2 E I_strong)", "RZ = FY L^2/(2 E I_weak)",
          "R1 = -(FX, FY, FZ, MX) and moments -(r x F) with r = (L, 0, 0)")
    return Case("MULTI_3D", "Synthetic 3D cantilever with loads in several directions", desc,
                _geometry("MULTI_3D geometry", nodes, [(1, 1, 2, "MEMBERS")], desc), defs, "LC1", None,
                tuple(exp), eq, "hand calculation")


# ---------------------------------------------------------------- synthetic: self-weight
G_ACC = 9.81                                # m/s2, synthetic choice for the benchmark


def _self_weight() -> Case:
    L, A, Is, Iw, J, RHO = 6.0, 0.01, 2e-5, 1e-5, 1e-5, 7850.0
    p = _prov(SYN, SYN_REF + " SELF_WEIGHT")
    nodes = [(1, (0.0, 0.0, 0.0)), (2, (L / 2, 0.0, 0.0)), (3, (L, 0.0, 0.0))]
    desc = ("Synthetic horizontal cantilever along bridge X (L = 6 m, two 3 m elements), fixed at node 1, "
            "loaded only by self-weight (density 7850 kg/m3, A = 0.01 m2, g = 9.81 m/s2), converted to "
            "two-node lumped nodal loads along bridge -Z.")
    defs = _definitions(
        "SELF_WEIGHT synthetic cantilever", desc,
        [{"id": "SYN_STEEL", "E": _val(E, "Pa", p), "G": _val(77e9, "Pa", p), "density": _val(RHO, "kg/m3", p)}],
        [{"id": "SYN_SEC", "A": _val(A, "m2", p), "I_strong": _val(Is, "m4", p), "I_weak": _val(Iw, "m4", p),
          "J": _val(J, "m4", p)}],
        [{"group": "MEMBERS", "material": "SYN_STEEL", "section": "SYN_SEC", "beta": _val(0, "rad", p),
          "release_i": CONNECTED, "release_j": CONNECTED, "provenance": p}],
        [{"node": 1, "restraints": [am.RESTRAINED] * 6, "provenance": p}],
        [{"id": "SW", "title": "self-weight", "category": "dead", "provenance": p}],
        [{"id": "SW-1", "case": "SW", "kind": "self_weight", "direction": "Z", "value": _val(-1, "1", p)}])
    w = RHO * A * G_ACC                       # N/m
    W = w * L
    P1, P2, a = w * L / 2, w * L / 4, L / 2    # lumped: middle node w*3, tip node w*1.5
    EI = E * Is
    tip = -(P2 * L ** 3 / (3 * EI) + P1 * a ** 2 * (3 * L - a) / (6 * EI))
    tip_rot = P2 * L ** 2 / (2 * EI) + P1 * a ** 2 / (2 * EI)        # magnitude; RY positive (Z down)
    tol = dict(abs_tol=1e-12, rel_tol=1e-9)
    exp = [
        Expected(1, REAC, "FZ", W, 1e-6, 1e-9, "equilibrium: rho A g L"),
        Expected(1, REAC, "MY", -w * L ** 2 / 2, 1e-6, 1e-9, "equilibrium: -w L^2 / 2 (exact also for lumping)"),
        Expected(1, REAC, "FX", 0.0, 1e-6, 1e-9, "no horizontal load"),
        Expected(1, REAC, "FY", 0.0, 1e-6, 1e-9, "no transverse load"),
        Expected(3, DISP, "UZ", tip, source="point loads w L/2 at L/2 and w L/4 at L: "
                 "P2 L^3/(3EI) + P1 a^2 (3L - a)/(6EI)", **tol),
        Expected(3, DISP, "RY", tip_rot, source="P2 L^2/(2EI) + P1 a^2/(2EI)", **tol),
        Expected(3, DISP, "UY", 0.0, 1e-12, 1e-9, "no transverse load"),
    ]
    eq = ("w = rho A g; W = w L", "lumped loads: node 1 w L/4, node 2 w L/2, node 3 w L/4 (downward)",
          "R1_FZ = W; R1_MY = -w L^2/2",
          "UZ_tip = -[P2 L^3/(3EI) + P1 a^2 (3L - a)/(6EI)], P1 = w L/2 at a = L/2, P2 = w L/4 at L",
          f"for comparison only, the exact uniform-load tip deflection w L^4/(8EI) = "
          f"{w * L ** 4 / (8 * EI):.6g} m (lumping error is expected and not tested)")
    return Case("SELF_WEIGHT", "Synthetic cantilever under self-weight", desc,
                _geometry("SELF_WEIGHT geometry", nodes, [(1, 1, 2, "MEMBERS"), (2, 2, 3, "MEMBERS")], desc),
                defs, "SW", {"value": G_ACC, "unit": "m/s2", "source": SYN + " (benchmark g)"},
                tuple(exp), eq, "hand calculation")


# ---------------------------------------------------------------- synthetic: coordinate round trip
RT_BRIDGE_NODES = {1: (0.0, 0.0, 0.0), 2: (4.0, 0.0, 3.0), 3: (4.0, 3.0, 3.0), 4: (4.0, 3.0, 0.0)}
RT_SOLVER_NODES = {1: (0.0, 0.0, 0.0), 2: (4.0, 3.0, 0.0), 3: (4.0, 3.0, -3.0), 4: (4.0, 0.0, -3.0)}  # by hand
RT_MEMBERS = ((1, 1, 2), (2, 2, 3), (3, 3, 4))
RT_BRIDGE_SUPPORT_4 = (True, True, True, False, True, False)        # UX UY UZ restrained, RY restrained
RT_SOLVER_SUPPORT_4 = (True, True, True, False, False, True)        # bridge RY = solver RZ (by hand)
# bridge loads (node, direction, kN or kN*m) and the same loads written in solver axes by hand
RT_BRIDGE_LOADS = ((2, "FX", 5.0), (2, "FY", -3.0), (2, "FZ", -8.0), (2, "MZ", 2.0), (3, "FY", 4.0),
                   (3, "MX", 1.5))
RT_SOLVER_LOADS = ((2, "FX", 5.0), (2, "FZ", 3.0), (2, "FY", -8.0), (2, "MY", 2.0), (3, "FZ", -4.0),
                   (3, "MX", 1.5))


def _round_trip_values():
    p = _prov(SYN, SYN_REF + " ROUND_TRIP")
    return p, dict(A=0.015, Is=4e-5, Iw=1.5e-5, J=2.5e-5)


def _round_trip() -> Case:
    p, s = _round_trip_values()
    desc = ("Synthetic space frame: member 1 inclined in the bridge XZ plane, member 2 horizontal along "
            "bridge Y (beta = 30 deg), member 3 vertical. Node 1 fixed; node 4 restrains UX, UY, UZ and RY "
            "(bridge axes). Loads in several directions at nodes 2 and 3. The pipeline result is compared "
            "with a direct Stage 4 run on solver-frame inputs written out by hand.")
    defs = _definitions(
        "ROUND_TRIP synthetic space frame", desc,
        [{"id": "SYN_STEEL", "E": _val(E, "Pa", p), "G": _val(G_MOD, "Pa", p), "density": _unk()}],
        [{"id": "SYN_SEC", "A": _val(s["A"], "m2", p), "I_strong": _val(s["Is"], "m4", p),
          "I_weak": _val(s["Iw"], "m4", p), "J": _val(s["J"], "m4", p)}],
        [{"group": "MEMBERS", "material": "SYN_STEEL", "section": "SYN_SEC", "beta": _val(0, "deg", p),
          "release_i": CONNECTED, "release_j": CONNECTED, "provenance": p}],
        [{"node": 1, "restraints": [am.RESTRAINED] * 6, "provenance": p},
         {"node": 4, "restraints": [am.RESTRAINED if f else am.FREE for f in RT_BRIDGE_SUPPORT_4],
          "provenance": p}],
        [{"id": "LC1", "title": "mixed loads", "category": "synthetic", "provenance": p}],
        [{"id": f"L{k + 1}", "case": "LC1", "kind": "nodal", "direction": d, "target": n,
          "value": _val(v, "kN*m" if d.startswith("M") else "kN", p)}
         for k, (n, d, v) in enumerate(RT_BRIDGE_LOADS)],
        overrides=[{"member": 2, "beta": _val(30, "deg", p), "note": "rolled section"}])
    eq = ("direct reference: frame_solver_model.from_definitions + frame_solver_solve.solve_static on the "
          "hand-written solver-frame nodes, supports and loads below",
          f"solver nodes {RT_SOLVER_NODES}", f"solver support at node 4 {RT_SOLVER_SUPPORT_4}",
          f"solver loads {RT_SOLVER_LOADS}",
          "bridge = (UX, -UZs, UYs, RX, -RZs, RYs) applied by hand to the direct results")
    return Case("ROUND_TRIP", "Synthetic space frame: coordinate-conversion round trip", desc,
                _geometry("ROUND_TRIP geometry", sorted(RT_BRIDGE_NODES.items()),
                          [(m, i, j, "MEMBERS") for m, i, j in RT_MEMBERS], desc),
                defs, "LC1", None, (), eq, "direct solver run", direct=_round_trip_direct)


def _round_trip_direct() -> Tuple[Expected, ...]:
    import frame_solver_model as fsm
    import frame_solver_solve as fss
    p, s = _round_trip_values()
    prov = am.Provenance(p["source"], p.get("reference", ""))
    sv = lambda v, u: am.SourcedValue(v, u, prov)  # noqa: E731
    conn = ("connected",) * 6
    mat = am.Material("SYN_STEEL", sv(E, "Pa"), sv(G_MOD, "Pa"))
    sec = am.Section("SYN_SEC", sv(s["A"], "m2"), sv(s["Is"], "m4"), sv(s["Iw"], "m4"), sv(s["J"], "m4"))
    members = tuple(am.MemberDefinition(m, "SYN_STEEL", "SYN_SEC", sv(30 if m == 2 else 0, "deg"), conn, conn, prov)
                    for m, _, _ in RT_MEMBERS)
    st = lambda flags: tuple("restrained" if f else "free" for f in flags)  # noqa: E731
    supports = (am.SupportDefinition(1, ("restrained",) * 6, prov),
                am.SupportDefinition(4, st(RT_SOLVER_SUPPORT_4), prov))
    loads = tuple(am.Load(f"L{k + 1}", "LC1", am.NODAL, d, sv(v, "kN*m" if d.startswith("M") else "kN"), n)
                  for k, (n, d, v) in enumerate(RT_SOLVER_LOADS))
    model = am.AnalysisModel("direct", (mat,), (sec,), members, supports, (am.LoadCase("LC1", provenance=prov),), loads)
    fm = fsm.from_definitions("direct", model, sorted(RT_SOLVER_NODES.items()), list(RT_MEMBERS))
    sol = fss.solve_static(fm, "LC1")
    out = []
    for n, v in sorted(sol.displacements.items()):
        b = solver6_to_bridge_by_hand(v)
        out += [Expected(n, DISP, war.DISP_ORDER[k], b[k], 1e-15, 1e-9, "direct solver run (solver frame)")
                for k in range(6)]
    for n, v in sorted(sol.reactions.items()):
        b = solver6_to_bridge_by_hand(v)
        out += [Expected(n, REAC, war.FORCE_ORDER[k], b[k], 1e-6, 1e-9, "direct solver run (solver frame)")
                for k in range(6)]
    return tuple(out)


# ---------------------------------------------------------------- registry, files, verification
def all_cases() -> Tuple[Case, ...]:
    return (_from_library("BM02", "BM02_CANTILEVER"), _from_library("BM05", "BM05_3D"),
            _from_library("BM07", "BM07_CANTILEVER"), _multi_3d(), _self_weight(), _round_trip())


def get(case_id: str) -> Case:
    for c in all_cases():
        if c.id == case_id:
            return c
    raise KeyError(case_id)


def _text(d: dict) -> str:
    return json.dumps(d, indent=2, ensure_ascii=True, allow_nan=False) + "\n"


def manifest() -> dict:
    return {"description": ("Synthetic end-to-end benchmarks for workbench_analysis_runner. NOT Sydney "
                            "Harbour Bridge data. Library cases reuse frozen benchmark inputs and references; "
                            "the others use synthetic values chosen for hand calculations."),
            "cases": [{"id": c.id, "title": c.title, "description": c.description,
                       "geometry": c.geometry_path.name, "definitions": c.definitions_path.name,
                       "case": c.case_id, "gravity": c.gravity, "reference": c.reference,
                       "equations": list(c.equations),
                       "expected": [{"node": e.node, "quantity": e.quantity, "component": e.component,
                                     "value": e.value, "abs_tol": e.abs_tol, "rel_tol": e.rel_tol,
                                     "source": e.source} for e in c.expected]}
                      for c in all_cases()]}


def files() -> Dict[Path, str]:
    out = {CASES_DIR / "cases.json": _text(manifest())}
    for c in all_cases():
        out[c.geometry_path] = _text(c.geometry)
        out[c.definitions_path] = _text(c.definitions)
    return out


def write_files(force: bool = False) -> List[Path]:
    CASES_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    for path, text in files().items():
        if path.exists() and not force:
            if path.read_text(encoding="utf-8") != text:
                raise FileExistsError(f"{path} exists with different content (use --force)")
            continue
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        written.append(path)
    return written


def _gravity(case: Case):
    if case.gravity is None:
        return None
    return am.SourcedValue(case.gravity["value"], case.gravity["unit"], am.Provenance(case.gravity["source"]))


@dataclass(frozen=True)
class Row:
    case: str
    expected: Expected
    got: Optional[float]

    @property
    def passed(self) -> bool:
        return self.got is not None and self.expected.passes(self.got)


def verify_case(case: Case, out_dir: Optional[Path] = None) -> Tuple[dict, List[Row]]:
    """Run the case through the runner (from its files on disk) and compare."""
    geo = war.load_geometry_file(case.geometry_path)
    doc = war.run(case.definitions_path, geo, case.case_id, _gravity(case))
    if out_dir is not None:
        war.write_results(doc, Path(out_dir) / f"{case.id.lower()}.results.json", overwrite=True)
    expected = case.expected + (case.direct() if case.direct else ())
    rows = []
    res = doc["results"] if doc["accepted"] else None
    for e in expected:
        got = None
        if res is not None:
            table = res["displacements"] if e.quantity == DISP else res["reactions"]
            labels = war.DISP_ORDER if e.quantity == DISP else war.FORCE_ORDER
            vec = table.get(str(e.node))
            got = None if vec is None else vec[labels.index(e.component)]
        rows.append(Row(case.id, e, got))
    return doc, rows


def verify(out_dir: Optional[Path] = None) -> Tuple[bool, List[str]]:
    lines, ok = [], True
    for c in all_cases():
        doc, rows = verify_case(c, out_dir)
        passed = doc["accepted"] and all(r.passed for r in rows) and rows
        ok = ok and bool(passed)
        eq = doc["results"]["equilibrium"] if doc["results"] else None
        lines.append(f"{c.id:<16} {doc['status']:<9} {sum(r.passed for r in rows)}/{len(rows)} match  "
                     f"[{c.reference}]" + (f"  equilibrium {max(eq['bridge_force_residual'], eq['bridge_moment_residual']):.1e}"
                                            if eq else ""))
        for r in rows:
            if not r.passed:
                lines.append(f"    FAIL node {r.expected.node} {r.expected.quantity} {r.expected.component}: "
                             f"got {r.got!r}, expected {r.expected.value!r} ({r.expected.source})")
    lines.append("ALL CASES MATCH" if ok else "SOME CASES DO NOT MATCH")
    return ok, lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="workbench_synthetic_benchmarks")
    sub = ap.add_subparsers(dest="cmd")
    w = sub.add_parser("write")
    w.add_argument("--force", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--out-dir")
    try:
        a = ap.parse_args(list(sys.argv[1:] if argv is None else argv))
    except SystemExit:
        return 2
    if a.cmd == "write":
        try:
            done = write_files(a.force)
        except FileExistsError as exc:
            print(exc)
            return 2
        print(f"{len(done)} file(s) written to {CASES_DIR}")
        return 0
    if a.cmd == "verify":
        out = Path(a.out_dir) if a.out_dir else None
        if out is not None:
            out.mkdir(parents=True, exist_ok=True)
        ok, lines = verify(out)
        print("\n".join(lines))
        if out is not None:
            print(f"results files written to {out}")
        return 0 if ok else 1
    ap.print_usage()
    return 2


if __name__ == "__main__":
    sys.exit(main())
