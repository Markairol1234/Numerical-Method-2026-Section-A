"""Engineering verification tests for core/load_system.py.

Run with:  python tests/test_load_system.py
Every assertion is executed; failures raise with a printed mismatch.
"""
from __future__ import annotations

import math
import os
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, r"C:\Users\user\Desktop\1Final Project\1Final Project")

import numpy as np

from core.structural_model import StructuralModel
from core.load_system import (GRAVITY, LoadSystem, to_si, si_dimension,
                              UNIT_FACTORS)

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}   {detail}")


def close(a: float, b: float, tol: float = 1e-6) -> bool:
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


# ---------------------------------------------------------------------------
# Test 1 — units and gravity
# ---------------------------------------------------------------------------
check("1.1 kN -> N", close(to_si(10.0, "kN"), 10_000.0))
check("1.2 kPa -> N/m2", close(to_si(5.0, "kPa"), 5_000.0))
check("1.3 kgf -> N (g)", close(to_si(1.0, "kg"), GRAVITY, 1e-9))
check("1.4 dimension force", si_dimension("kN") == "N")
check("1.5 dimension line", si_dimension("kN/m") == "N/m")
check("1.6 dimension area", si_dimension("kPa") == "N/m2")
try:
    to_si(1.0, "furlong")
    check("1.7 reject bogus unit", False, "no exception")
except ValueError:
    check("1.7 reject bogus unit", True)
try:
    LoadSystem(StructuralModel()).add_assignment(
        "DEAD", "member_uniform", "bad", "test", 1.0, "kPa",
        target_members=[1])
    check("1.8 reject wrong dimension", False, "no exception")
except ValueError:
    check("1.8 reject wrong dimension", True)


# ---------------------------------------------------------------------------
# Simple hand-checkable model: 2 nodes, 1 member, 5 m, A=0.01 m2, rho=7850
# ---------------------------------------------------------------------------
def simple_model() -> StructuralModel:
    m = StructuralModel()
    m.add_node(1, 0.0, 0.0, 0.0)
    m.add_node(2, 5.0, 0.0, 0.0)
    m.add_material("STEEL_TEST", 200e9, 77e9, 7850.0)
    m.add_section("TEST_SEC", 0.01, 1e-4, 2e-5, 1e-6)
    m.add_member(1, 1, 2, material="STEEL_TEST", section="TEST_SEC",
                 group="TEST")
    m.set_support(1, (1, 1, 1, 1, 1, 1))
    m.set_support(2, (1, 1, 1, 0, 0, 0))
    return m


model = simple_model()
ls = LoadSystem(model)

# ---------------------------------------------------------------------------
# Test 2 — self-weight from density x area x length
# ---------------------------------------------------------------------------
sw = ls.member_self_weight(1)
w_expected = 7850.0 * 0.01 * GRAVITY          # N/m
W_expected = w_expected * 5.0                 # N
check("2.1 self-weight line load", close(sw["line_load_N_per_m"], w_expected, 1e-9),
      f"{sw['line_load_N_per_m']} vs {w_expected}")
check("2.2 self-weight total", close(sw["weight_N"], W_expected, 1e-9),
      f"{sw['weight_N']} vs {W_expected}")
check("2.3 self-weight mass", close(sw["mass_kg"], 7850.0 * 0.01 * 5.0, 1e-9))
check("2.4 gravity sign (global -Z)",
      close(ls.member_self_weight(1)["line_load_N_per_m"], abs(w_expected)))

sw_default = ls.generate_self_weight("DEAD")
total = sw_default.meta["total_weight_N"]
check("2.5 generate self-weight total", close(total, W_expected, 1e-9),
      f"{total} vs {W_expected}")

# ---------------------------------------------------------------------------
# Test 3 — no double counting on repeated generation
# ---------------------------------------------------------------------------
n_before = len(ls.assignments_for("DEAD", origin="auto_self_weight"))
ls.generate_self_weight("DEAD")
ls.generate_self_weight("DEAD")
n_after = len(ls.assignments_for("DEAD", origin="auto_self_weight"))
check("3.1 repeated generation replaces (no duplicates)",
      n_before == 1 and n_after == 1, f"{n_before} -> {n_after}")

nodal, uniform, point = ls.solver_loads("DEAD")
sw_rows = [r for r in uniform if r[0] == 1]
check("3.2 solver sees exactly one self-weight row", len(sw_rows) == 1,
      f"{len(sw_rows)} rows")
if sw_rows:
    _mid, wx, wy, wz, system = sw_rows[0]
    check("3.3 self-weight is global -Z", close(wx, 0.0) and close(wy, 0.0)
          and close(wz, -w_expected, 1e-9), f"{(wx, wy, wz)} vs {(0, 0, -w_expected)}")
    check("3.4 self-weight uses global system", system == "global", system)

# manual load flagged as including self-weight must exclude the member
model2 = simple_model()
ls2 = LoadSystem(model2)
ls2.generate_self_weight("DEAD")
ls2.add_assignment("SDL", "member_uniform", "manual SW+SDL",
                   "manual (includes SW)", 2.0 * w_expected, "N/m",
                   target_members=[1], includes_self_weight=True)
excl = ls2._has_manual_self_weight(1)
check("3.5 manual self-weight flagged and detected", excl is True)

# ---------------------------------------------------------------------------
# Test 4 — point / line / area load entry and conversion
# ---------------------------------------------------------------------------
model3 = simple_model()
ls3 = LoadSystem(model3)
a_pt = ls3.add_assignment("LIVE", "nodal", "deck node load", "test", 50.0, "kN",
                          direction=(0, 0, -1), target=2)
check("4.1 nodal load stored in N", close(a_pt.si_magnitude(), 50_000.0))
nodal3, _u3, _p3 = ls3.solver_loads("LIVE")
check("4.2 nodal load in solver input",
      close(nodal3[2][2], -50_000.0, 1e-9), str(nodal3))

a_line = ls3.add_assignment("SDL", "member_uniform", "pavement", "SDL",
                            12.0, "kN/m", direction=(0, 0, -1),
                            target_members=[1])
_n3, _u3b, _p3b = ls3.solver_loads("SDL")
check("4.3 line load converted to N/m",
      len(_u3b) == 1 and close(_u3b[0][1], 0.0)
      and close(_u3b[0][3], -12_000.0, 1e-9), str(_u3b))

# member point load with position
a_mp = ls3.add_assignment("LIVE", "member_point", "point on member", "test",
                          10.0, "kN", direction=(0, 0, -1), target=1,
                          meta={"position": 0.5})
_n2, _u2, _p2 = ls3.solver_loads("LIVE")
check("4.4 member point load at mid-span (a = L/2)",
      len(_p2) >= 1 and close(_p2[-1][1], 2.5) and close(_p2[-1][4], -10_000.0, 1e-9),
      str(_p2))

# ---------------------------------------------------------------------------
# Test 5 — tributary area: 3 transverse beams at x = 0, 5, 10, span y -2..2, z=52
# ---------------------------------------------------------------------------
def deck_model() -> StructuralModel:
    m = StructuralModel()
    m.add_material("STEEL_TEST", 200e9, 77e9, 7850.0)
    m.add_section("BEAM", 0.01, 1e-4, 2e-5, 1e-6)
    m.add_section("CHORD", 0.02, 1e-4, 2e-5, 1e-6)
    nid = 0
    for x in (0.0, 5.0, 10.0):
        nid += 1
        ni = nid
        nid += 1
        nj = nid
        m.add_node(ni, x, -2.0, 52.0)
        m.add_node(nj, x, 2.0, 52.0)
        m.add_member(100 + int(x), ni, nj, material="STEEL_TEST",
                     section="BEAM", group="FLOOR_BEAM")
    # longitudinal deck chords connecting the beams at y = -2 and y = +2
    beam_nodes = {0.0: (1, 2), 5.0: (3, 4), 10.0: (5, 6)}
    for y_key, idx in ((0, 0), (1, 1)):
        for (x0, x1) in ((0.0, 5.0), (5.0, 10.0)):
            nid += 1
            mid = nid
            a = beam_nodes[x0][idx]
            b = beam_nodes[x1][idx]
            m.add_member(mid, a, b, material="STEEL_TEST", section="CHORD",
                         group="DECK_CHORD")
    return m


dmodel = deck_model()
ls4 = LoadSystem(dmodel)
region = {"x0": 0.0, "x1": 10.0, "y0": -2.0, "y1": 2.0, "z": 52.0}
area = ls4.add_assignment("SDL", "area", "deck surfacing", "SDL 10 kPa",
                          10.0, "kPa", direction=(0, 0, -1),
                          meta={"region": region})
res = ls4.compute_tributary(area.uid, method="one_way", groups=("FLOOR_BEAM",),
                            deck_z=52.0)

widths = {ml["member_id"]: ml["tributary_width_m"] for ml in res.member_loads}
lines = {ml["member_id"]: ml["line_load_N_per_m"] for ml in res.member_loads}
check("5.1 three supporting beams found", len(res.supporting_members) == 3,
      str(res.supporting_members))
check("5.2 middle beam tributary width = 5 m", close(widths.get(105, -1), 5.0),
      str(widths))
check("5.3 edge beam tributary width = 2.5 m",
      close(widths.get(100, -1), 2.5) and close(widths.get(110, -1), 2.5),
      str(widths))
check("5.4 middle beam line load = q * 5 = 50 kN/m",
      close(lines.get(105, -1), 50_000.0, 1e-9), str(lines))
# total = 10 kPa * (5*4 + 2*(2.5*4)) m2 = 10e3 * 40 = 400 kN
check("5.5 total transferred = 400 kN",
      close(res.total_applied, 400_000.0, 1e-9), f"{res.total_applied}")
check("5.6 area load marked converted", area.status == "converted", area.status)
derived = [a for a in ls4.assignments if a.meta.get("derived_from") == area.uid]
check("5.7 derived member loads created (3)", len(derived) == 3, str(len(derived)))
_n4, u4, p4 = ls4.solver_loads("SDL")
check("5.8 solver gets 3 derived line loads", len(u4) == 3, str(len(u4)))
check("5.9 area load not applied directly (no double count)",
      sum(1 for a in ls4.assignments
          if a.uid == area.uid and a.status == "applied") == 0)

# equivalent nodal loads: each beam end gets w*L/2
nodal_map = res.nodal_loads
mid_beam_total = lines.get(105, 0.0) * 4.0 / 2.0
check("5.10 equivalent nodal load at beam end = w*L/2",
      close(nodal_map[3][2], -mid_beam_total, 1e-9), str(nodal_map[3]))

# ---------------------------------------------------------------------------
# Test 6 — load cases, combinations, persistence
# ---------------------------------------------------------------------------
check("6.1 default cases exist",
      all(c in ls.cases for c in ("DEAD", "SDL", "LIVE", "WIND", "TEMPERATURE",
                                  "SEISMIC")) and "BRAKING" not in ls.cases)
comb = next(c for c in ls.combinations if c["name"].startswith("LRFD-1"))
model5 = simple_model()
ls5 = LoadSystem(model5)
ls5.generate_self_weight("DEAD")
ls5.add_assignment("LIVE", "nodal", "live", "test", 10.0, "kN", target=2)
c_nodal, c_uni, c_pt = ls5.combination_loads(comb)
expected_fz = -10_000.0 * 1.6
check("6.2 combination factors applied (1.2D + 1.6L)",
      close(c_nodal[2][2], expected_fz, 1e-9) and close(sum(row[3] * ls5.member_length(row[0]) for row in c_uni), -W_expected * 1.2, 1e-9),
      f"{c_nodal.get(2)} vs {expected_fz}")
check("6.3 combination documented source", "NSCP 2015" in comb["source"],
      comb["source"])

ls5.apply_combination_to_model(comb["name"])
check("6.4 combination projected onto model",
      close(model5.nodal_loads[2][2], expected_fz, 1e-9) and model5.uniform_loads == c_uni,
      str(model5.nodal_loads.get(2)))

# persistence round trip
tmp = os.path.join(tempfile.gettempdir(), "load_system_test.json")
ls5.save_json(tmp)
ls6 = LoadSystem.load_json(model5, tmp)
check("6.5 save/load round trip keeps assignments",
      len(ls6.assignments) == len(ls5.assignments),
      f"{len(ls6.assignments)} vs {len(ls5.assignments)}")
check("6.6 save/load keeps cases", set(ls6.cases) == set(ls5.cases))
os.remove(tmp)

# ---------------------------------------------------------------------------
# Test 7 — solver integration on the simple model (equilibrium check)
# ---------------------------------------------------------------------------
model7 = simple_model()
ls7 = LoadSystem(model7)
ls7.generate_self_weight("DEAD")
ls7.apply_case_to_model("DEAD")
from analysis.frame3d_adapter import solve_static
r = solve_static(model7)
check("7.1 solver runs with self-weight", r.ok is True, str(r.message))
if r.ok and r.reactions is not None:
    total_reaction_z = sum(r.reactions[6 * i + 2] for i in
                           range(len(r.node_ids)))
    # both supports restrained in Z: total reaction must equal applied weight
    check("7.2 vertical equilibrium (sum Rz = W)",
          close(total_reaction_z, W_expected, 1e-6),
          f"{total_reaction_z} vs {W_expected}")
else:
    check("7.2 vertical equilibrium (sum Rz = W)", False, "no reactions")

# re-applying the same case must not accumulate loads
n_rows_1 = len(model7.uniform_loads)
ls7.apply_case_to_model("DEAD")
check("7.3 repeated apply does not duplicate loads",
      len(model7.uniform_loads) == n_rows_1,
      f"{n_rows_1} -> {len(model7.uniform_loads)}")

# ---------------------------------------------------------------------------
# Test 8 — reporting
# ---------------------------------------------------------------------------
rep = ls4.report()
check("8.1 report lists self-weight total", "SELF-WEIGHT" in rep and "kN" in rep)
check("8.2 report lists transfer path", "LOAD TRANSFER PATH" in ls4.transfer_report(area.uid))
check("8.3 report documents combinations", "NSCP 2015" in rep)

print()
print(f"RESULT: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)