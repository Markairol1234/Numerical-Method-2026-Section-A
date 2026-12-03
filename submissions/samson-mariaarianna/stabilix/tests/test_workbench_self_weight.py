"""Tests for the self-weight -> nodal-load conversion (2026-11-06, written before the module).

W = density x area x length x g per member; half to each end node (two-node lumped);
gravity along bridge -Z; nodal forces converted to the solver frame REV03_YUP with
workbench_frame_conversion (bridge -Z -> solver -Y).  Synthetic TEST FIXTURE values only;
no bridge analysis is run.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_analysis_model as am  # noqa: E402
import workbench_self_weight as sw  # noqa: E402

CHECKPOINT = DEV / "_backups" / "2026-11-06_definitions_file_complete_checkpoint" / "MANIFEST.sha256"
SRC = am.Provenance("TEST FIXTURE - synthetic value, not engineering data")
RHO, A, G = 7850.0, 0.01, 9.81          # kg/m3, m2, m/s2 (test fixtures)


def sv(value, unit, prov=SRC):
    return am.SourcedValue(value, unit, prov)


def gravity(value=G, unit="m/s2", prov=SRC):
    return am.SourcedValue(value, unit, prov)


def model(member_ids, density=None, area=None, extra_sections=(), loads=None, cases=None,
          member_section=None):
    mat = am.Material("M1", density=density or sv(RHO, "kg/m3"))
    sec = am.Section("S1", A=area or sv(A, "m2"))
    members = tuple(am.MemberDefinition(mid, "M1", (member_section or {}).get(mid, "S1"), provenance=SRC)
                    for mid in member_ids)
    if cases is None:
        cases = (am.LoadCase("SW", "Self-weight", "dead", SRC),)
    if loads is None:
        loads = (am.Load("SW-1", "SW", am.SELF_WEIGHT, "Z", sv(-1, "1")),)
    return am.AnalysisModel("test", (mat,), (sec,) + tuple(extra_sections), members, (), cases, loads)


def compute(m, nodes, members, g=None, load_id="SW-1"):
    return sw.compute(m, nodes, members, load_id, g or gravity())


def problems(m, nodes, members, g=None, load_id="SW-1"):
    with unittest.TestCase().assertRaises(sw.SelfWeightError) as ctx:
        compute(m, nodes, members, g, load_id)
    return sorted({p.code for p in ctx.exception.problems}), ctx.exception


# ---------------------------------------------------------------- hand calculations
class HandCalculations(unittest.TestCase):
    def test_single_horizontal_member(self):
        # L = 10 m: W = 7850 * 0.01 * 10 * 9.81 = 7700.85 N; 3850.425 N to each end
        r = compute(model([1]), {1: (0, 0, 0), 2: (10, 0, 0)}, {1: (1, 2)})
        self.assertAlmostEqual(r.member_weights[1], 7700.85, places=9)
        self.assertAlmostEqual(r.total_weight, 7700.85, places=9)
        for n in (1, 2):
            fx, fy, fz = r.nodal_forces_solver[n]
            self.assertAlmostEqual(fy, -3850.425, places=9)
            self.assertEqual((fx, fz), (0.0, 0.0))
            self.assertEqual(r.nodal_forces_bridge[n][:2], (0.0, 0.0))
            self.assertAlmostEqual(r.nodal_forces_bridge[n][2], -3850.425, places=9)
        self.assertAlmostEqual(r.member_lengths[1], 10.0)

    def test_single_inclined_member_in_vertical_plane(self):
        # (0,0,0)-(3,0,4): L = 5 m; W = 7850*0.01*5*9.81 = 3850.425 N; 1925.2125 N per end
        r = compute(model([1]), {1: (0, 0, 0), 2: (3, 0, 4)}, {1: (1, 2)})
        self.assertAlmostEqual(r.member_lengths[1], 5.0)
        self.assertAlmostEqual(r.total_weight, 3850.425, places=9)
        for n in (1, 2):
            self.assertAlmostEqual(r.nodal_forces_solver[n][1], -1925.2125, places=9)

    def test_member_inclined_in_plan_and_elevation(self):
        # (1,2,3)-(3,5,9): L = sqrt(4+9+36) = 7 m
        r = compute(model([1]), {1: (1, 2, 3), 2: (3, 5, 9)}, {1: (1, 2)})
        self.assertAlmostEqual(r.member_lengths[1], 7.0)
        self.assertAlmostEqual(r.total_weight, RHO * A * 7 * G, places=9)
        self.assertAlmostEqual(r.nodal_forces_solver[1][1], -RHO * A * 7 * G / 2, places=9)

    def test_vertical_member(self):
        r = compute(model([1]), {1: (0, 0, 16), 2: (0, 0, 22)}, {1: (1, 2)})
        self.assertAlmostEqual(r.total_weight, RHO * A * 6 * G, places=9)

    def test_multiple_connected_members_and_shared_node(self):
        # triangle 1-2 (4 m), 2-3 (3 m), 1-3 (5 m); w = rho*A*g per metre
        w = RHO * A * G
        nodes = {1: (0, 0, 0), 2: (4, 0, 0), 3: (4, 0, 3)}
        r = compute(model([10, 11, 12]), nodes, {10: (1, 2), 11: (2, 3), 12: (1, 3)})
        expect = {1: w * (4 + 5) / 2, 2: w * (4 + 3) / 2, 3: w * (3 + 5) / 2}
        for n, f in expect.items():
            self.assertAlmostEqual(r.nodal_forces_solver[n][1], -f, places=9)
        self.assertAlmostEqual(r.total_weight, w * 12, places=9)
        self.assertEqual(r.member_count, 3)
        self.assertEqual(r.node_count, 3)

    def test_shared_node_receives_sum_of_all_connected_members(self):
        # star: centre node 0 joined to four nodes by members of 1, 2, 3, 4 m
        w = RHO * A * G
        nodes = {0: (0, 0, 0), 1: (1, 0, 0), 2: (0, 2, 0), 3: (-3, 0, 0), 4: (0, 0, 4)}
        mem = {1: (0, 1), 2: (2, 0), 3: (0, 3), 4: (4, 0)}
        r = compute(model(list(mem)), nodes, mem)
        self.assertAlmostEqual(r.nodal_forces_solver[0][1], -w * (1 + 2 + 3 + 4) / 2, places=9)
        for n, L in ((1, 1), (2, 2), (3, 3), (4, 4)):
            self.assertAlmostEqual(r.nodal_forces_solver[n][1], -w * L / 2, places=9)
        loads = [ld for ld in r.loads if ld.target == 0]
        self.assertEqual(len(loads), 1)                       # one aggregated load per node

    def test_different_sections_per_member(self):
        s2 = am.Section("S2", A=sv(0.03, "m2"))
        r = compute(model([1, 2], extra_sections=(s2,), member_section={2: "S2"}),
                    {1: (0, 0, 0), 2: (2, 0, 0), 3: (4, 0, 0)}, {1: (1, 2), 2: (2, 3)})
        self.assertAlmostEqual(r.member_weights[1], RHO * 0.01 * 2 * G, places=9)
        self.assertAlmostEqual(r.member_weights[2], RHO * 0.03 * 2 * G, places=9)
        self.assertAlmostEqual(r.nodal_forces_solver[2][1], -(RHO * 0.04 * 2 * G) / 2, places=9)

    def test_unloaded_node_gets_no_load(self):
        r = compute(model([1]), {1: (0, 0, 0), 2: (1, 0, 0), 9: (5, 5, 5)}, {1: (1, 2)})
        self.assertNotIn(9, r.nodal_forces_solver)
        self.assertNotIn(9, [ld.target for ld in r.loads])


# ---------------------------------------------------------------- direction and conservation
class DirectionAndConservation(unittest.TestCase):
    def setUp(self):
        nodes = {1: (0, 0, 0), 2: (4, 0, 0), 3: (4, 3, 2), 4: (0, -1, 5)}
        mem = {1: (1, 2), 2: (2, 3), 3: (3, 4), 4: (4, 1), 5: (1, 3)}
        self.r = compute(model(list(mem)), nodes, mem)

    def test_gravity_is_bridge_minus_z(self):
        for n, (fx, fy, fz) in self.r.nodal_forces_bridge.items():
            self.assertEqual((fx, fy), (0.0, 0.0))
            self.assertLess(fz, 0.0)

    def test_gravity_is_solver_minus_y_after_conversion(self):
        for n, (fx, fy, fz) in self.r.nodal_forces_solver.items():
            self.assertEqual(fx, 0.0)
            self.assertEqual(fz, 0.0)
            self.assertLess(fy, 0.0)
            self.assertEqual(fy, self.r.nodal_forces_bridge[n][2])   # Ys = Zb exactly

    def test_generated_loads_are_solver_fy_only(self):
        self.assertTrue(self.r.loads)
        for ld in self.r.loads:
            self.assertEqual((ld.kind, ld.direction, ld.system), (am.NODAL, "FY", "global"))
            self.assertEqual(ld.value.unit, "N")
            self.assertLess(ld.value.value, 0.0)
            self.assertEqual(ld.value.value, self.r.nodal_forces_solver[ld.target][1])

    def test_total_vertical_load_conserved(self):
        total_loads = math.fsum(ld.value.value for ld in self.r.loads)
        self.assertTrue(math.isclose(-total_loads, self.r.total_weight, rel_tol=1e-12))
        self.assertTrue(math.isclose(-self.r.total_nodal_solver[1], self.r.total_weight, rel_tol=1e-12))
        self.assertEqual((self.r.total_nodal_solver[0], self.r.total_nodal_solver[2]), (0.0, 0.0))
        self.assertTrue(math.isclose(math.fsum(self.r.member_weights.values()), self.r.total_weight,
                                     rel_tol=1e-15))

    def test_frames_recorded(self):
        self.assertEqual((self.r.input_frame, self.r.output_frame), ("BRIDGE_ZUP", "REV03_YUP"))

    def test_deterministic_and_order_independent(self):
        nodes = {1: (0, 0, 0), 2: (4, 0, 0), 3: (4, 3, 2), 4: (0, -1, 5)}
        mem = {1: (1, 2), 2: (2, 3), 3: (3, 4), 4: (4, 1), 5: (1, 3)}
        rev = dict(reversed(list(mem.items())))
        r2 = compute(model(list(rev)), dict(reversed(list(nodes.items()))), rev)
        self.assertEqual(r2.loads, self.r.loads)
        self.assertEqual(r2.total_weight, self.r.total_weight)
        self.assertEqual([ld.target for ld in self.r.loads], sorted(ld.target for ld in self.r.loads))


# ---------------------------------------------------------------- units
class Units(unittest.TestCase):
    NODES, MEM = {1: (0, 0, 0), 2: (10, 0, 0)}, {1: (1, 2)}

    def total(self, **kw):
        g = kw.pop("g", None)
        return compute(model([1], **kw), self.NODES, self.MEM, g).total_weight

    def test_reference_si(self):
        self.assertAlmostEqual(self.total(), 7700.85, places=9)

    def test_area_in_cm2_and_mm2(self):
        self.assertAlmostEqual(self.total(area=sv(100, "cm2")), 7700.85, places=9)
        self.assertAlmostEqual(self.total(area=sv(10000, "mm2")), 7700.85, places=9)

    def test_density_in_t_per_m3(self):
        self.assertAlmostEqual(self.total(density=sv(7.85, "t/m3")), 7700.85, places=9)

    def test_density_in_lb_per_ft3(self):
        rho_lb = RHO / 16.018463373960138
        self.assertAlmostEqual(self.total(density=sv(rho_lb, "lb/ft3")), 7700.85, places=8)

    def test_area_in_in2(self):
        self.assertAlmostEqual(self.total(area=sv(A / 0.00064516, "in2")), 7700.85, places=8)

    def test_gravity_in_ft_per_s2(self):
        self.assertAlmostEqual(self.total(g=gravity(G / 0.3048, "ft/s2")), 7700.85, places=9)

    def test_units_recorded(self):
        r = compute(model([1], area=sv(100, "cm2")), self.NODES, self.MEM)
        self.assertEqual(r.units["force"], "N")
        self.assertEqual(r.units["length"], "m")
        self.assertEqual(r.units["gravity"], "m/s2")
        self.assertIn("cm2", r.units["area"])
        self.assertIn("kg/m3", r.units["density"])
        self.assertEqual(r.gravity_si, G)


# ---------------------------------------------------------------- records and summary
class RecordsAndSummary(unittest.TestCase):
    def setUp(self):
        self.r = compute(model([1, 2]), {1: (0, 0, 0), 2: (3, 0, 4), 3: (6, 0, 0)}, {1: (1, 2), 2: (2, 3)})

    def test_case_and_load_ids_preserved(self):
        self.assertEqual((self.r.load_id, self.r.case_id), ("SW-1", "SW"))
        for ld in self.r.loads:
            self.assertEqual(ld.case, "SW")
            self.assertTrue(ld.id.startswith("SW-1:"))
        self.assertEqual(len({ld.id for ld in self.r.loads}), len(self.r.loads))
        self.assertTrue(all(len(ld.id) <= 128 for ld in self.r.loads))

    def test_generated_loads_have_derived_provenance(self):
        for ld in self.r.loads:
            p = ld.value.provenance
            self.assertTrue(p.source.startswith("DERIVED"))
            self.assertIn("SW-1", p.source)
            self.assertIn("lumped", p.source)

    def test_assumptions_recorded(self):
        text = " ".join(self.r.assumptions).lower()
        for word in ("half", "lumped", "-z", "mass density", "node coordinates", "fixed-end",
                     "9.81 m/s2", "test fixture"):
            self.assertIn(word, text)

    def test_summary(self):
        s = self.r.summary()
        self.assertIn("Load case: SW", s)
        self.assertIn("Members: 2", s)
        self.assertIn("Nodes loaded: 3", s)
        self.assertIn(f"{self.r.total_weight / 1000:.3f} kN", s)
        self.assertIn("Total generated nodal load", s)
        self.assertIn("REV03_YUP", s)
        self.assertIn("NOT", s)                          # states what it is not

    def test_loads_validate_with_analysis_model_schema(self):
        geo = am.GeometryRef(frozenset({1, 2, 3}), {1: (1, 2, 5.0), 2: (2, 3, 5.0)})
        m = am.AnalysisModel("t", load_cases=(am.LoadCase("SW", provenance=SRC),), loads=self.r.loads)
        rep = am.validate(m, geo)
        self.assertEqual([d for d in rep.errors if d.location.startswith("load")], [])

    def test_protocol_loads_match_solver_nodal_load_schema(self):
        import frame_solver_protocol as fsp          # read only: schema check, no solve
        loads = self.r.protocol_loads()
        for ld in loads:
            self.assertEqual(tuple(sorted(ld)), tuple(sorted(fsp.LOAD_FIELDS)))
            self.assertEqual((ld["kind"], ld["system"], ld["position"]), ("nodal", "global", None))
        proto = {"name": "t", "frame": "REV03_YUP", "units": dict(fsp.SI_UNITS),
                 "nodes": [{"id": n, "xyz": [float(n), 0.0, 0.0]} for n in (1, 2, 3)],
                 "materials": [], "sections": [], "members": [], "supports": [],
                 "load_cases": [{"id": "SW"}], "loads": loads}
        self.assertEqual(fsp.validate_model(proto), ())
        json.dumps(loads, allow_nan=False)


# ---------------------------------------------------------------- invalid and incomplete
class InvalidInputs(unittest.TestCase):
    N, M = {1: (0, 0, 0), 2: (10, 0, 0)}, {1: (1, 2)}

    def codes(self, m=None, nodes=None, members=None, g=None, load_id="SW-1"):
        return problems(m or model([1]), nodes or self.N, members or self.M, g, load_id)[0]

    def test_unknown_density(self):
        self.assertEqual(self.codes(model([1], density=am.SourcedValue.unknown())), ["SW303"])

    def test_bad_density_values_and_units(self):
        for d in (sv(0, "kg/m3"), sv(-7850, "kg/m3"), sv(float("nan"), "kg/m3"),
                  sv(float("inf"), "kg/m3"), sv(7850, "kN/m3"), sv(7850, None), sv(7850, "kg/m3", None),
                  sv("7850", "kg/m3"), sv(True, "kg/m3")):
            self.assertEqual(self.codes(model([1], density=d)), ["SW303"], d)

    def test_bad_area_values_and_units(self):
        for a in (am.SourcedValue.unknown(), sv(0, "m2"), sv(-1, "m2"), sv(0.01, "m4"),
                  sv(0.01, "m^2"), sv(0.01, "m2", None), sv(float("nan"), "m2")):
            self.assertEqual(self.codes(model([1], area=a)), ["SW304"], a)

    def test_gravity_missing_or_invalid(self):
        self.assertEqual(problems(model([1]), self.N, self.M, am.SourcedValue.unknown())[0], ["SW201"])
        with self.assertRaises(sw.SelfWeightError) as ctx:
            sw.compute(model([1]), self.N, self.M, "SW-1", None)
        self.assertEqual(ctx.exception.problems[0].code, "SW201")
        for g in (gravity(0), gravity(-9.81), gravity(float("nan")), gravity(9.81, "m/s^2"),
                  gravity(9.81, "N"), gravity(9.81, None), gravity(9.81, "m/s2", None), gravity("9.81")):
            self.assertEqual(self.codes(g=g), ["SW202"], g)

    def test_implausible_gravity_is_flagged(self):
        r = compute(model([1]), self.N, self.M, gravity(32.2, "m/s2"))   # ft/s2 value in m/s2
        self.assertTrue(r.warnings)
        self.assertIn("gravity", r.warnings[0].lower())
        self.assertIn("WARNING", r.summary())
        self.assertEqual(compute(model([1]), self.N, self.M).warnings, ())

    def test_missing_material_or_section_reference(self):
        m = model([1])
        bad = am.AnalysisModel("t", m.materials, m.sections,
                               (am.MemberDefinition(1, None, "S1", provenance=SRC),), (), m.load_cases, m.loads)
        self.assertEqual(self.codes(bad), ["SW302"])
        bad = am.AnalysisModel("t", m.materials, m.sections,
                               (am.MemberDefinition(1, "M1", "S9", provenance=SRC),), (), m.load_cases, m.loads)
        self.assertEqual(self.codes(bad), ["SW302"])

    def test_duplicate_material_or_section_ids(self):
        m = model([1])
        bad = am.AnalysisModel("t", m.materials * 2, m.sections, m.members, (), m.load_cases, m.loads)
        self.assertEqual(self.codes(bad), ["SW302"])

    def test_member_without_definition_not_skipped(self):
        self.assertEqual(self.codes(model([1]), {1: (0, 0, 0), 2: (1, 0, 0), 3: (2, 0, 0)},
                                    {1: (1, 2), 2: (2, 3)}), ["SW301"])

    def test_definition_for_member_not_in_geometry_or_duplicated(self):
        self.assertEqual(self.codes(model([1, 7])), ["SW301"])
        m = model([1])
        dup = am.AnalysisModel("t", m.materials, m.sections, m.members * 2, (), m.load_cases, m.loads)
        self.assertEqual(self.codes(dup), ["SW301"])

    def test_bad_geometry(self):
        self.assertEqual(self.codes(nodes={1: (0, 0, 0)}), ["SW401"])                       # node 2 missing
        self.assertEqual(self.codes(nodes={1: (0, 0, 0), 2: (0, 0, 0)}), ["SW402"])         # zero length
        self.assertEqual(self.codes(nodes={1: (0, 0, 0), 2: (float("nan"), 0, 0)}), ["SW401"])
        self.assertEqual(self.codes(nodes={1: (0, 0, 0), 2: (1, 0)}), ["SW401"])
        self.assertEqual(self.codes(nodes={1: (0, 0, 0), 2: (True, 0, 0)}), ["SW401"])
        self.assertEqual(self.codes(members={1: (1, 1)}), ["SW402"])
        self.assertEqual(self.codes(members={1: (1,)}), ["SW402"])

    def test_self_weight_load_problems(self):
        self.assertEqual(self.codes(load_id="SW-9"), ["SW101"])
        nodal = (am.Load("SW-1", "SW", am.NODAL, "FZ", sv(-1, "kN"), 1),)
        self.assertEqual(self.codes(model([1], loads=nodal)), ["SW102"])
        for direction, factor, unit in (("Y", -1, "1"), ("X", -1, "1"), ("Z", 1, "1"), ("Z", -2, "1"),
                                        ("Z", -1, None), ("Z", None, None)):
            ld = (am.Load("SW-1", "SW", am.SELF_WEIGHT, direction, sv(factor, unit)),)
            self.assertEqual(self.codes(model([1], loads=ld)), ["SW102"], (direction, factor, unit))
        two = (am.Load("SW-1", "SW", am.SELF_WEIGHT, "Z", sv(-1, "1")),) * 2
        self.assertEqual(self.codes(model([1], loads=two)), ["SW101"])

    def test_load_case_must_exist(self):
        self.assertEqual(self.codes(model([1], cases=())), ["SW103"])

    def test_all_problems_reported_together(self):
        codes, err = problems(model([1], density=am.SourcedValue.unknown(), area=sv(0, "m2")),
                              {1: (0, 0, 0), 2: (10, 0, 0)}, {1: (1, 2)}, gravity(9.81, "g"))
        self.assertEqual(codes, ["SW202", "SW303", "SW304"])
        self.assertIn("SW303", str(err))

    def test_no_partial_result_on_error(self):
        m = model([1, 2], extra_sections=(am.Section("S2"),), member_section={2: "S2"})
        codes, err = problems(m, {1: (0, 0, 0), 2: (1, 0, 0), 3: (2, 0, 0)}, {1: (1, 2), 2: (2, 3)})
        self.assertEqual(codes, ["SW304"])
        self.assertIn("member 2", str(err))


# ---------------------------------------------------------------- through the definitions file
class FromDefinitionsFile(unittest.TestCase):
    def test_loaded_definitions_convert(self):
        import workbench_definitions_file as wdf
        prov = {"basis": "source", "source": "TEST FIXTURE - synthetic"}
        val = lambda v, u: {"value": v, "unit": u, "provenance": prov}  # noqa: E731
        unk = {"value": None, "unit": None, "provenance": None}
        doc = {"format": "bridge-definitions/1", "schema_version": am.SCHEMA_VERSION, "frame": "BRIDGE_ZUP",
               "name": "t",
               "materials": [{"id": "M1", "E": unk, "G": unk, "density": val(7.85, "t/m3")}],
               "sections": [{"id": "S1", "A": val(100, "cm2"), "I_strong": unk, "I_weak": unk, "J": unk}],
               "group_assignments": [{"group": "G", "material": "M1", "section": "S1", "beta": unk,
                                      "release_i": ["unknown"] * 6, "release_j": ["unknown"] * 6,
                                      "provenance": prov}],
               "member_overrides": [], "supports": [],
               "load_cases": [{"id": "SW", "provenance": prov}],
               "loads": [{"id": "SW-1", "case": "SW", "kind": "self_weight", "direction": "Z",
                          "value": val(-1, "1")}]}
        nodes, mem = {1: (0, 0, 0), 2: (10, 0, 0)}, {1: (1, 2)}
        geo = am.GeometryRef(frozenset(nodes), {1: (1, 2, 10.0)})
        loaded = wdf.load_text(json.dumps(doc), geo, {1: "G"})
        self.assertEqual(loaded.report.status, am.INCOMPLETE)        # E, G etc. still unknown
        r = sw.compute(loaded.model, nodes, mem, "SW-1", gravity())
        self.assertAlmostEqual(r.total_weight, 7700.85, places=9)


# ---------------------------------------------------------------- isolation
class Isolation(unittest.TestCase):
    def test_imports(self):
        tree = ast.parse((DEV / "workbench_self_weight.py").read_text(encoding="utf-8"))
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
        self.assertLessEqual(mods, {"__future__", "math", "dataclasses", "typing",
                                    "workbench_analysis_model", "workbench_frame_conversion"})

    def test_uses_frame_conversion_module(self):
        src = (DEV / "workbench_self_weight.py").read_text(encoding="utf-8")
        self.assertIn("wfc.force_to_solver(", src)

    def test_import_loads_no_solver(self):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, r'%s');"
                "import workbench_self_weight;"
                "print(sorted(m for m in sys.modules if m.startswith('frame_solver')))" % DEV)
        out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[]")

    def test_protected_files_unchanged(self):
        recorded = {}
        for line in CHECKPOINT.read_text(encoding="utf-8").splitlines():
            h, rel = line.split(" *", 1)
            recorded[rel] = h
        keep = sorted(r for r in recorded if r.startswith("frame_solver_")) + [
            "workbench_analysis_model.py", "workbench_definitions_file.py", "workbench_frame_conversion.py",
            "workbench_benchmark_library.py", "definitions/sydney_harbour_bridge.template.json"]
        self.assertEqual(len(keep), 11)
        for rel in keep:
            self.assertEqual(hashlib.sha256((DEV / rel).read_bytes()).hexdigest(), recorded[rel], rel)


if __name__ == "__main__":
    unittest.main()
