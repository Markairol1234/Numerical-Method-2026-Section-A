"""Phase 4.3 tests: benchmark library (workbench_benchmark_library).

Benchmark definitions and independently derived reference results only. No solver,
adapter or professor function is imported or run. The tests recompute every
reference from its formula, check equilibrium using the recorded values, and
reject invalid or incomplete records. The bridge must stay INCOMPLETE."""
from __future__ import annotations

import ast
import math
import os
import re
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402

MODS_BEFORE = {m for m in SOLVER_MODULES if m in sys.modules}
import workbench_analysis_model as am  # noqa: E402
import workbench_benchmark_library as bl  # noqa: E402

MODULE_FILE = HERE.parent / "workbench_benchmark_library.py"
R, F, U = am.RESTRAINED, am.FREE, am.UNKNOWN
C, X = am.CONNECTED, am.RELEASED
E_STEEL, LOAD = 200e9, 10_000.0


def B(i):
    return bl.get(f"BM0{i}")


def val(bm, rid):
    return bm.result(rid).value


def report(bm):
    return bl.validate_benchmark(bm)


def with_model(bm, **kw):
    return replace(bm, model=replace(bm.model, **kw))


def sub(a, b):
    return tuple(a[k] - b[k] for k in range(3))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return sum(a[k] * b[k] for k in range(3))


def unit(a):
    n = math.sqrt(dot(a, a))
    return tuple(v / n for v in a)


class Base(unittest.TestCase):
    def assertStatus(self, bm, status, code=None):
        r = report(bm)
        self.assertEqual(r.status, status, r.codes())
        if code:
            self.assertIn(code, r.codes())
        return r

    def assertClose(self, a, b, tol=1e-9):
        self.assertTrue(math.isclose(a, b, rel_tol=tol, abs_tol=tol), f"{a} != {b}")


# ---------------------------------------------------------------- construction
class Construction(Base):
    def test_five_benchmarks_with_unique_ids(self):
        bms = bl.benchmarks()
        self.assertEqual([b.id for b in bms], ["BM01", "BM02", "BM03", "BM04", "BM05"])
        lib, reps = bl.validate_library(bms)
        self.assertEqual(lib, ())
        self.assertEqual(len({b.name for b in bms}), 5)

    def test_all_benchmarks_complete_without_diagnostics(self):
        for b in bl.benchmarks():
            r = report(b)
            self.assertEqual(r.status, am.COMPLETE, (b.id, r.codes()))
            self.assertEqual(r.schema.status, am.COMPLETE)
            self.assertEqual(r.schema.diagnostics, ())
            self.assertEqual(r.diagnostics, ())
            self.assertIn("No solver has been run", r.disclaimer)
            self.assertIn("does not mean the model is analysis-ready", r.schema.disclaimer)

    def test_every_required_record_field_is_present(self):
        for b in bl.benchmarks():
            for attr in ("id", "name", "description", "idealization"):
                self.assertTrue(getattr(b, attr).strip(), (b.id, attr))
            for attr in ("nodes", "members", "assumptions", "sign_conventions", "limitations",
                         "expected", "orientation", "units"):
                self.assertTrue(getattr(b, attr), (b.id, attr))
            m = b.model
            for attr in ("materials", "sections", "members", "supports", "load_cases", "loads"):
                self.assertTrue(getattr(m, attr), (b.id, attr))
            self.assertTrue(b.input_provenance.source.startswith("Phase 4.3 specification"))

    def test_deterministic_and_immutable(self):
        self.assertEqual(bl.benchmarks(), bl.benchmarks())
        b = B(1)
        with self.assertRaises(Exception):
            b.name = "changed"
        with self.assertRaises(Exception):
            b.expected[0].value = 1.0
        self.assertIsInstance(b.nodes, tuple)
        with self.assertRaises(KeyError):
            bl.get("BM99")

    def test_specified_coordinates(self):
        self.assertEqual(B(1).node_xyz(), {1: (0, 0, 0), 2: (6, 0, 0)})
        self.assertEqual(B(2).node_xyz(), {1: (0, 0, 0), 2: (3, 0, 0)})
        self.assertEqual(B(3).node_xyz(), {1: (0, 0, 0), 2: (4, 0, 0), 3: (2, 3, 0)})
        self.assertEqual(B(4).node_xyz(), {1: (0, 0, 0), 2: (4, 3, 0), 3: (6, 3, 0),
                                           4: (8, 3, 0), 5: (8, 0, 0)})
        self.assertEqual(B(5).node_xyz(), {1: (0, 0, 0), 2: (0, 0, 3)})


# ---------------------------------------------------------------- connectivity
class Connectivity(Base):
    def test_members_reference_valid_nodes_and_lengths(self):
        lengths = {"BM01": {1: 6.0}, "BM02": {1: 3.0},
                   "BM03": {1: 4.0, 2: math.sqrt(13), 3: math.sqrt(13)},
                   "BM04": {1: 5.0, 2: 2.0, 3: 2.0, 4: 3.0}, "BM05": {1: 3.0}}
        for b in bl.benchmarks():
            g = bl.geometry(b)
            self.assertEqual(g.node_ids, frozenset(b.node_xyz()))
            for mid, (i, j, L) in g.members.items():
                self.assertIn(i, g.node_ids)
                self.assertIn(j, g.node_ids)
                self.assertClose(L, lengths[b.id][mid])

    def test_every_member_has_exactly_one_definition(self):
        for b in bl.benchmarks():
            self.assertEqual(sorted(md.member_id for md in b.model.members),
                             sorted(mid for mid, _, _ in b.members))

    def test_portal_beam_is_split_at_the_hinge(self):
        b = B(4)
        self.assertEqual(b.members, ((1, 1, 2), (2, 2, 3), (3, 3, 4), (4, 4, 5)))
        xyz = b.node_xyz()
        self.assertEqual(xyz[3], tuple((xyz[2][k] + xyz[4][k]) / 2 for k in range(3)))  # midpoint
        self.assertIn("NOT symmetric", b.description)
        self.assertIn("statically determinate", b.idealization)


# ---------------------------------------------------------------- materials, sections
class MaterialsAndSections(Base):
    def test_references_exist(self):
        for b in bl.benchmarks():
            mats = {m.id for m in b.model.materials}
            secs = {s.id for s in b.model.sections}
            for md in b.model.members:
                self.assertIn(md.material, mats)
                self.assertIn(md.section, secs)

    def test_specified_inputs_are_preserved(self):
        for b in bl.benchmarks():
            self.assertEqual(b.model.materials[0].E.value, E_STEEL)
            self.assertEqual(b.model.materials[0].E.unit, "Pa")
        for i in (1, 2):
            s = B(i).model.sections[0]
            self.assertEqual((s.A.value, s.I_strong.value), (0.010, 8.0e-6))
        self.assertEqual(B(3).model.sections[0].A.value, 0.001)
        m5, s5 = B(5).model.materials[0], B(5).model.sections[0]
        self.assertEqual((m5.G.value, s5.A.value, s5.I_strong.value, s5.I_weak.value, s5.J.value),
                         (77e9, 0.010, 8.0e-6, 5.0e-6, 1.0e-5))
        for v in (m5.E, m5.G, s5.A, s5.I_strong, s5.I_weak, s5.J):
            self.assertTrue(v.provenance.source.startswith("Phase 4.3 specification"))

    def test_density_stays_unknown_not_zero(self):
        for b in bl.benchmarks():
            d = b.model.materials[0].density
            self.assertFalse(d.known)
            self.assertIsNone(d.value)
            self.assertNotEqual(d.value, 0)


# ---------------------------------------------------------------- supports
class Supports(Base):
    def sup(self, i):
        return {s.node_id: s.restraints for s in B(i).model.supports}

    def test_every_restraint_is_explicit_and_sourced(self):
        for b in bl.benchmarks():
            for s in b.model.supports:
                self.assertEqual(len(s.restraints), 6)
                self.assertNotIn(U, s.restraints, (b.id, s.node_id))
                self.assertTrue(s.provenance.source.strip())
                self.assertTrue(s.note.strip())

    def test_specified_support_types(self):
        self.assertEqual(self.sup(1), {1: (R, R, R, R, R, F), 2: (F, R, R, R, R, F)})
        self.assertEqual(self.sup(2), {1: (R,) * 6, 2: (F, F, R, R, R, F)})
        s3 = self.sup(3)
        self.assertEqual(s3[1][:2], (R, R))           # pin
        self.assertEqual(s3[2][:2], (F, R))           # roller: vertical only (in-plane)
        self.assertEqual(s3[3][:2], (F, F))           # loaded joint free in-plane
        s4 = self.sup(4)
        for base in (1, 5):
            self.assertEqual(s4[base], (R, R, R, R, R, F))   # hinged: rotation RZ free
        for joint in (2, 3, 4):
            self.assertEqual(s4[joint][:2] + s4[joint][5:], (F, F, F))
        self.assertEqual(self.sup(5), {1: (R,) * 6})  # node 2 completely free

    def test_planar_models_restrain_out_of_plane_dofs(self):
        for i in (1, 2, 3, 4):
            sup = self.sup(i)
            self.assertEqual(set(sup), set(B(i).node_xyz()), i)
            for restraints in sup.values():
                self.assertEqual(restraints[2:5], (R, R, R), i)   # UZ, RX, RY

    def test_truss_rotations_restrained_because_they_have_no_stiffness(self):
        for restraints in self.sup(3).values():
            self.assertEqual(restraints[3:], (R, R, R))


# ---------------------------------------------------------------- releases
class Releases(Base):
    def test_every_release_is_explicit(self):
        for b in bl.benchmarks():
            for md in b.model.members:
                for rel in (md.release_i, md.release_j):
                    self.assertEqual(len(rel), 6)
                    self.assertNotIn(U, rel)
                    self.assertEqual(rel[:3], (C, C, C))         # forces never released

    def test_truss_members_are_axial_only(self):
        for md in B(3).model.members:
            self.assertEqual(md.release_i[4:], (X, X))
            self.assertEqual(md.release_j[4:], (X, X))
            self.assertIn(X, (md.release_i[3], md.release_j[3]))   # torsion released once

    def test_portal_has_exactly_one_internal_hinge(self):
        released = [(md.member_id, end, k) for md in B(4).model.members
                    for end, rel in (("i", md.release_i), ("j", md.release_j))
                    for k, r in enumerate(rel) if r == X]
        self.assertEqual(released, [(2, "j", 5)])                 # Mz at H, member 2

    def test_other_members_fully_connected(self):
        for i in (1, 2, 5):
            for md in B(i).model.members:
                self.assertEqual((md.release_i, md.release_j), (bl.CONN, bl.CONN))


# ---------------------------------------------------------------- loads
class Loads(Base):
    def test_loads_reference_valid_targets_and_cases(self):
        for b in bl.benchmarks():
            g = bl.geometry(b)
            cases = {lc.id for lc in b.model.load_cases}
            for ld in b.model.loads:
                self.assertIn(ld.case, cases)
                pool = g.node_ids if ld.kind == am.NODAL else g.members
                self.assertIn(ld.target, pool)
                self.assertTrue(ld.value.provenance.source.startswith("Phase 4.3 specification"))

    def test_specified_loads(self):
        def one(i):
            (ld,) = B(i).model.loads
            return ld.kind, ld.direction, ld.value.value, ld.value.unit, ld.target
        self.assertEqual(one(1), (am.UNIFORM, "Y", -10_000.0, "N/m", 1))
        self.assertEqual(B(1).model.loads[0].system, "global")
        self.assertEqual(one(2), (am.NODAL, "FY", -10_000.0, "N", 2))
        self.assertEqual(one(3), (am.NODAL, "FY", -10_000.0, "N", 3))
        self.assertEqual(one(4), (am.NODAL, "FX", 10_000.0, "N", 2))
        self.assertEqual(one(5), (am.NODAL, "FX", 10_000.0, "N", 2))

    def test_no_self_weight(self):
        for b in bl.benchmarks():
            self.assertNotIn(am.SELF_WEIGHT, [ld.kind for ld in b.model.loads])


# ---------------------------------------------------------------- units
class Units(Base):
    def test_all_stored_values_use_one_si_unit(self):
        for b in bl.benchmarks():
            for loc, lab, kind, v in bl._model_values(b.model):
                if v.known:
                    self.assertEqual(v.unit, bl.SI_UNITS[kind], (b.id, loc, lab))
            for r in b.expected:
                self.assertEqual(r.unit, bl.RESULT_UNITS[r.kind])
                self.assertEqual(r.tolerance.unit, r.unit)

    def test_non_si_unit_is_rejected(self):
        b = B(1)
        m = b.model.materials[0]
        bad = with_model(b, materials=(replace(m, E=am.SourcedValue(200, "GPa", m.E.provenance)),))
        self.assertStatus(bad, am.INVALID, "BL301")
        self.assertEqual(report(bad).schema.status, am.COMPLETE)   # schema alone accepts GPa

    def test_wrong_result_unit_is_rejected(self):
        b = B(2)
        r0 = replace(b.expected[0], unit="kN")
        self.assertStatus(replace(b, expected=(r0,) + b.expected[1:]), am.INVALID, "BL302")


# ---------------------------------------------------------------- provenance, placeholders
class Provenance(Base):
    def test_every_known_value_has_provenance(self):
        for b in bl.benchmarks():
            for loc, lab, kind, v in bl._model_values(b.model):
                if v.known:
                    self.assertTrue(v.provenance.source.strip(), (b.id, loc, lab))
            for md in b.model.members:
                self.assertTrue(md.provenance.source.strip())
            for lc in b.model.load_cases:
                self.assertTrue(lc.provenance.source.strip())

    def test_placeholders_are_labelled_and_declared(self):
        expected = {"BM01": {"material B01_STEEL.G", "section B01_SEC.I_weak", "section B01_SEC.J"},
                    "BM02": {"material B02_STEEL.G", "section B02_SEC.I_weak", "section B02_SEC.J"},
                    "BM03": {"material B03_STEEL.G", "section B03_BAR.I_strong",
                             "section B03_BAR.I_weak", "section B03_BAR.J"},
                    "BM04": {"material B04_STEEL.G", "section B04_SEC.I_weak", "section B04_SEC.J"},
                    "BM05": set()}
        for b in bl.benchmarks():
            self.assertEqual({p.key for p in b.placeholders}, expected[b.id])
            tagged = {f"{loc}.{lab}" for loc, lab, _, v in bl._model_values(b.model)
                      if v.known and v.provenance.source.startswith(bl.PLACEHOLDER_TAG)}
            self.assertEqual(tagged, expected[b.id])
            for loc, lab, _, v in bl._model_values(b.model):
                if f"{loc}.{lab}" in expected[b.id]:
                    self.assertIn("not a physically verified", v.provenance.note)

    def test_no_reference_depends_on_a_placeholder(self):
        for b in bl.benchmarks():
            keys = {p.key for p in b.placeholders}
            for r in b.expected:
                self.assertFalse(set(r.depends_on) & keys, (b.id, r.id))

    def test_portal_section_is_illustrative_not_specified(self):
        s = B(4).model.sections[0]
        for v in (s.A, s.I_strong):
            self.assertTrue(v.provenance.source.startswith(bl.ILLUSTRATIVE_TAG))

    def test_untagged_placeholder_rejected(self):
        b = B(1)
        s = b.model.sections[0]
        bad = with_model(b, sections=(replace(s, J=am.SourcedValue(1e-5, "m4", b.input_provenance)),))
        self.assertStatus(bad, am.INVALID, "BL501")

    def test_undeclared_placeholder_rejected(self):
        b = B(1)
        self.assertStatus(replace(b, placeholders=b.placeholders[:2]), am.INVALID, "BL502")

    def test_placeholder_for_missing_property_rejected(self):
        b = B(1)
        extra = bl.PlaceholderNote("section NOPE", "J", "x")
        self.assertStatus(replace(b, placeholders=b.placeholders + (extra,)), am.INVALID, "BL504")

    def test_placeholder_without_reason_rejected(self):
        b = B(1)
        ph = (replace(b.placeholders[0], reason=" "),) + b.placeholders[1:]
        self.assertStatus(replace(b, placeholders=ph), am.INVALID, "BL505")

    def test_result_depending_on_placeholder_rejected(self):
        b1 = B(1)
        r0 = replace(b1.expected[-1], depends_on=b1.expected[-1].depends_on + ("section B01_SEC.J",))
        self.assertStatus(replace(b1, expected=b1.expected[:-1] + (r0,)), am.INVALID, "BL503")
        self.assertEqual(report(B(1)).status, am.COMPLETE)

    def test_missing_input_provenance_rejected(self):
        self.assertStatus(replace(B(2), input_provenance=None), am.INVALID, "BL603")
        self.assertStatus(replace(B(2), input_provenance=am.Provenance(" ")), am.INVALID, "BL603")

    def test_value_without_provenance_rejected_by_schema(self):
        b = B(1)
        m = b.model.materials[0]
        bad = with_model(b, materials=(replace(m, E=am.SourcedValue(200e9, "Pa", None)),))
        self.assertStatus(bad, am.INVALID, "AM204")


# ---------------------------------------------------------------- analytical references
class AnalyticalReferences(Base):
    """Every reference is recomputed here from its formula, independently of the library."""

    def test_b01_simply_supported_beam(self):
        b, w, L, EI = B(1), 10_000.0, 6.0, 200e9 * 8.0e-6
        self.assertClose(val(b, "B01_R1_FY"), 30_000.0)
        self.assertClose(val(b, "B01_R2_FY"), 30_000.0)
        self.assertClose(val(b, "B01_R1_FX"), 0.0)
        self.assertClose(val(b, "B01_MMAX"), w * L ** 2 / 8)
        self.assertClose(val(b, "B01_MMAX"), 45_000.0)
        self.assertClose(val(b, "B01_UY_MID"), -5 * w * L ** 4 / (384 * EI))
        self.assertClose(val(b, "B01_UY_MID"), -0.10546875)
        # the deflection curve in the steps gives the same value at x = L/2
        x = L / 2
        self.assertClose(-w * x * (L ** 3 - 2 * L * x ** 2 + x ** 3) / (24 * EI), val(b, "B01_UY_MID"))
        self.assertIn("midspan", b.result("B01_MMAX").location)

    def test_b02_cantilever(self):
        b, P, L, EI = B(2), 10_000.0, 3.0, 200e9 * 8.0e-6
        self.assertClose(val(b, "B02_R1_FY"), P)
        self.assertClose(val(b, "B02_R1_FX"), 0.0)
        self.assertClose(val(b, "B02_R1_MZ"), 30_000.0)
        self.assertClose(val(b, "B02_M_FIXED"), -30_000.0)
        self.assertClose(val(b, "B02_UY_TIP"), -P * L ** 3 / (3 * EI))
        self.assertClose(val(b, "B02_UY_TIP"), -0.05625)

    def test_b03_truss(self):
        b = B(3)
        s = 3 / math.sqrt(13)                      # sin of the bar angle
        self.assertClose(val(b, "B03_R1_FY"), 5_000.0)
        self.assertClose(val(b, "B03_R2_FY"), 5_000.0)
        self.assertClose(val(b, "B03_R1_FX"), 0.0)
        self.assertClose(val(b, "B03_N2"), -5_000.0 / s)
        self.assertClose(val(b, "B03_N3"), -5_000.0 / s)
        self.assertClose(val(b, "B03_N2"), -6_009.252125773315)
        self.assertClose(val(b, "B03_N1"), 10_000.0 / 3)

    def test_b04_portal(self):
        b = B(4)
        # whole frame: 8 Dy = 3 P; hinge (right part about H): 2 Dy + 3 Dx = 0
        Dy = 3 * LOAD / 8
        Dx = -2 * Dy / 3
        exp = {"B04_RD_FY": Dy, "B04_RD_FX": Dx, "B04_RA_FX": -LOAD - Dx, "B04_RA_FY": -Dy,
               "B04_H_FX": -Dx, "B04_H_FY": -Dy, "B04_H_M": 0.0}
        for rid, v in exp.items():
            self.assertClose(val(b, rid), v)
        self.assertClose(val(b, "B04_RA_FX"), -7_500.0)
        self.assertClose(val(b, "B04_RD_FY"), 3_750.0)

    def test_b05_3d_cantilever(self):
        b, P, L = B(5), 10_000.0, 3.0
        self.assertClose(val(b, "B05_N"), 0.0)
        self.assertClose(val(b, "B05_T"), 0.0)
        self.assertClose(val(b, "B05_M_BASE"), P * L)
        self.assertClose(val(b, "B05_R1_MY"), -P * L)
        self.assertClose(val(b, "B05_UX_TIP"), P * L ** 3 / (3 * 200e9 * 5.0e-6))
        self.assertClose(val(b, "B05_UX_TIP"), 0.09)
        self.assertIn("section B05_SEC.I_weak", b.result("B05_UX_TIP").depends_on)
        self.assertNotIn("section B05_SEC.I_strong", b.result("B05_UX_TIP").depends_on)

    def test_every_result_is_documented(self):
        for b in bl.benchmarks():
            for r in b.expected:
                self.assertTrue(r.equation.strip() and r.steps and r.sign_convention.strip(), r.id)
                self.assertEqual(r.derivation, bl.INDEPENDENT)
                self.assertNotIn("solver", r.derivation.lower())
                self.assertTrue(r.quantity and r.location and r.component, r.id)
                self.assertTrue(math.isfinite(r.value))

    def test_specification_mismatches_are_recorded(self):
        notes = {(b.id, r.id): r.spec_stated for b in bl.benchmarks() for r in b.expected if r.spec_stated}
        self.assertEqual(set(notes), {("BM01", "B01_UY_MID"), ("BM02", "B02_UY_TIP"),
                                      ("BM03", "B03_N2"), ("BM03", "B03_N3")})
        self.assertIn("5.2734 mm", notes[("BM01", "B01_UY_MID")])
        self.assertIn("1.6e-4", notes[("BM01", "B01_UY_MID")])
        self.assertIn("5.625 mm", notes[("BM02", "B02_UY_TIP")])
        self.assertIn("4.167 kN", notes[("BM03", "B03_N2")])
        # the specification's values are NOT the stored references
        self.assertNotAlmostEqual(abs(val(B(1), "B01_UY_MID")), 5.2734e-3, places=4)
        self.assertNotAlmostEqual(abs(val(B(3), "B03_N2")), 4_167.0, places=0)

    def test_result_ids_unique_within_library(self):
        ids = [r.id for b in bl.benchmarks() for r in b.expected]
        self.assertEqual(len(ids), len(set(ids)))


# ---------------------------------------------------------------- equilibrium of the references
class Equilibrium(Base):
    """The recorded references must satisfy equilibrium (a check, not a solution)."""

    def test_b01_global(self):
        b = B(1)
        w, L = 10_000.0, 6.0
        self.assertClose(val(b, "B01_R1_FY") + val(b, "B01_R2_FY") - w * L, 0.0)
        self.assertClose(val(b, "B01_R2_FY") * L - w * L * L / 2, 0.0)

    def test_b02_global(self):
        b = B(2)
        self.assertClose(val(b, "B02_R1_FY") - LOAD, 0.0)
        self.assertClose(val(b, "B02_R1_MZ") + cross((3, 0, 0), (0, -LOAD, 0))[2], 0.0)
        self.assertClose(val(b, "B02_M_FIXED"), -val(b, "B02_R1_MZ"))

    def test_b03_every_joint(self):
        b = B(3)
        xyz = b.node_xyz()
        N = {1: val(b, "B03_N1"), 2: val(b, "B03_N2"), 3: val(b, "B03_N3")}
        ext = {1: (val(b, "B03_R1_FX"), val(b, "B03_R1_FY"), 0.0), 2: (0.0, val(b, "B03_R2_FY"), 0.0),
               3: (0.0, -LOAD, 0.0)}
        for node in (1, 2, 3):
            total = list(ext[node])
            for mid, i, j in b.members:
                if node in (i, j):
                    other = j if node == i else i
                    u = unit(sub(xyz[other], xyz[node]))      # tension pulls the joint along u
                    for k in range(3):
                        total[k] += N[mid] * u[k]
            for k in range(3):
                self.assertClose(total[k], 0.0, 1e-8)

    def test_b04_free_bodies_members_and_joints(self):
        b = B(4)
        xyz = {k: v[:2] for k, v in b.node_xyz().items()}
        RA = (val(b, "B04_RA_FX"), val(b, "B04_RA_FY"))
        RD = (val(b, "B04_RD_FX"), val(b, "B04_RD_FY"))
        H = (val(b, "B04_H_FX"), val(b, "B04_H_FY"))

        def mz(r, f):
            return r[0] * f[1] - r[1] * f[0]

        def rel(a, o):
            return (xyz[a][0] - xyz[o][0], xyz[a][1] - xyz[o][1])
        # whole frame
        self.assertClose(RA[0] + RD[0] + LOAD, 0.0)
        self.assertClose(RA[1] + RD[1], 0.0)
        self.assertClose(mz(rel(5, 1), RD) + mz(rel(2, 1), (LOAD, 0.0)), 0.0)
        # hinge: both parts have zero moment about H; right part in force balance with H
        self.assertClose(mz(rel(5, 3), RD), 0.0)
        self.assertClose(mz(rel(1, 3), RA) + mz(rel(2, 3), (LOAD, 0.0)), 0.0)
        self.assertClose(H[0] + RD[0], 0.0)
        self.assertClose(H[1] + RD[1], 0.0)
        # member end forces by walking the joints from D to A (force ON the member)
        F4_D = RD
        F4_C = (-F4_D[0], -F4_D[1])
        F3_C = (-F4_C[0], -F4_C[1])                    # joint C: no load
        F3_H = (-F3_C[0], -F3_C[1])
        self.assertClose(F3_H[0], H[0])
        self.assertClose(F3_H[1], H[1])
        F2_H = (-F3_H[0], -F3_H[1])                    # joint H: no load
        F2_B = (-F2_H[0], -F2_H[1])
        F1_B = (LOAD - F2_B[0], 0.0 - F2_B[1])         # joint B: -F1_B - F2_B + P = 0
        F1_A = (-F1_B[0], -F1_B[1])
        self.assertClose(F1_A[0], RA[0])               # closes at support A
        self.assertClose(F1_A[1], RA[1])
        # axial force = force at end j . local x
        for rid, mid, Fj in (("B04_N1", 1, F1_B), ("B04_N2", 2, F2_H), ("B04_N3", 3, F3_C),
                             ("B04_N4", 4, F4_D)):
            i, j = {m: (a, c) for m, a, c in b.members}[mid]
            x = unit(sub(b.node_xyz()[j], b.node_xyz()[i]))
            self.assertClose(val(b, rid), Fj[0] * x[0] + Fj[1] * x[1])
        # member moment balance about end i: M_i + M_j + (r_j - r_i) x F_j = 0
        for mid, Mi, Mj, Fj in ((1, 0.0, val(b, "B04_M1_B"), F1_B),
                                (2, val(b, "B04_M2_B"), val(b, "B04_H_M"), F2_H),
                                (3, 0.0, val(b, "B04_M3_C"), F3_C),
                                (4, val(b, "B04_M4_C"), 0.0, F4_D)):
            i, j = {m: (a, c) for m, a, c in b.members}[mid]
            self.assertClose(Mi + Mj + mz(rel(j, i), Fj), 0.0)
        # rigid joints: end moments cancel
        self.assertClose(val(b, "B04_M1_B") + val(b, "B04_M2_B"), 0.0)
        self.assertClose(val(b, "B04_M3_C") + val(b, "B04_M4_C"), 0.0)
        self.assertClose(abs(val(b, "B04_M1_B")), 7_500.0)

    def test_b05_global_3d(self):
        b = B(5)
        Rf = tuple(val(b, f"B05_R1_F{a}") for a in "XYZ")
        Rm = tuple(val(b, f"B05_R1_M{a}") for a in "XYZ")
        load = (LOAD, 0.0, 0.0)
        m_load = cross((0.0, 0.0, 3.0), load)
        for k in range(3):
            self.assertClose(Rf[k] + load[k], 0.0)
            self.assertClose(Rm[k] + m_load[k], 0.0)
        self.assertClose(abs(Rm[1]), val(b, "B05_M_BASE"))
        self.assertClose(dot(m_load, (0, 0, 1)), val(b, "B05_T"))       # torsion about the axis
        self.assertClose(dot(load, (0, 0, 1)), val(b, "B05_N"))         # axial component


# ---------------------------------------------------------------- orientation
class Orientation(Base):
    def axes(self, s, e, beta):
        return [tuple(round(v, 12) + 0.0 for v in a) for a in bl.local_axes(s, e, beta)]

    def test_axes_are_orthonormal_and_right_handed(self):
        for b in bl.benchmarks():
            xyz = b.node_xyz()
            betas = {md.member_id: md.beta.value for md in b.model.members}
            for mid, i, j in b.members:
                x, y, z = bl.local_axes(xyz[i], xyz[j], betas[mid])
                for a in (x, y, z):
                    self.assertClose(dot(a, a), 1.0)
                self.assertClose(dot(x, y), 0.0)
                self.assertClose(dot(y, z), 0.0)
                self.assertClose(dot(x, z), 0.0)
                cz = cross(x, y)
                for k in range(3):
                    self.assertClose(cz[k], z[k])

    def test_matches_documented_rev03_vertical_member_convention(self):
        # STIFFNESS_FORMULATION: member along +Y; beta 0 -> y=+Z, z=+X; beta 90 -> y=+X, z=-Z
        self.assertEqual(self.axes((0, 0, 0), (0, 1, 0), 0.0)[1:], [(0, 0, 1), (1, 0, 0)])
        self.assertEqual(self.axes((0, 0, 0), (0, 1, 0), math.pi / 2)[1:], [(1, 0, 0), (0, 0, -1)])

    def test_b05_load_bends_about_local_y_so_i_weak_is_active(self):
        b = B(5)
        self.assertEqual(b.model.members[0].beta.value, 0.0)
        x, y, z = self.axes((0, 0, 0), (0, 0, 3), 0.0)
        self.assertEqual((x, y, z), ((0, 0, 1), (0, 1, 0), (-1, 0, 0)))
        load = (1.0, 0.0, 0.0)
        self.assertEqual((dot(load, x), dot(load, y), dot(load, z)), (0.0, 0.0, -1.0))
        # transverse along local z -> bending about local y -> Iy = I_weak
        moment_axis = unit(cross(x, load))
        self.assertClose(abs(dot(moment_axis, y)), 1.0)
        self.assertClose(val(b, "B05_UX_TIP"), LOAD * 27 / (3 * 200e9 * b.model.sections[0].I_weak.value))

    def test_planar_in_plane_bending_uses_local_z(self):
        for i in (1, 2, 4):
            b = B(i)
            xyz = b.node_xyz()
            betas = {md.member_id: md.beta.value for md in b.model.members}
            for mid, s, e in b.members:
                z = bl.local_axes(xyz[s], xyz[e], betas[mid])[2]
                self.assertClose(abs(z[2]), 1.0)          # local z parallel to global Z
        self.assertClose(B(4).model.members[3].beta.value, math.pi / 2)

    def test_zero_length_vector_rejected(self):
        with self.assertRaises(ValueError):
            bl.local_axes((1, 1, 1), (1, 1, 1), 0.0)


# ---------------------------------------------------------------- tolerances
class Tolerances(Base):
    def test_each_result_has_a_kind_specific_tolerance(self):
        by_kind = {"force": bl.TOL_FORCE, "moment": bl.TOL_MOMENT, "displacement": bl.TOL_DISP}
        for b in bl.benchmarks():
            for r in b.expected:
                self.assertIs(r.tolerance, by_kind[r.kind])
                self.assertTrue(r.tolerance.reason.strip())
        self.assertNotEqual(bl.TOL_FORCE, bl.TOL_DISP)

    def test_tolerances_are_tight(self):
        self.assertLessEqual(bl.TOL_FORCE.rel_tol, 1e-6)
        self.assertLessEqual(bl.TOL_MOMENT.rel_tol, 1e-6)
        self.assertLessEqual(bl.TOL_DISP.rel_tol, 1e-5)
        self.assertLessEqual(bl.TOL_FORCE.abs_tol, 1e-3)
        self.assertLessEqual(bl.TOL_DISP.abs_tol, 1e-9)

    def test_exact_value_allowed_and_errors_rejected(self):
        for b in bl.benchmarks():
            for r in b.expected:
                t = r.tolerance
                self.assertTrue(t.allows(r.value, r.value))
                if r.value != 0.0:
                    self.assertFalse(t.allows(r.value, r.value * 1.001), r.id)   # 0.1 % error
                    self.assertFalse(t.allows(r.value, -r.value), r.id)          # sign error
                else:
                    self.assertFalse(t.allows(0.0, 10 * t.abs_tol), r.id)

    def test_specification_values_would_fail_the_tolerance(self):
        r = B(1).result("B01_UY_MID")
        self.assertFalse(r.tolerance.allows(r.value, -5.2734e-3))
        r = B(3).result("B03_N2")
        self.assertFalse(r.tolerance.allows(r.value, -4_167.0))

    def test_invalid_tolerances_rejected(self):
        b = B(1)
        for t in (bl.Tolerance(0.0, 1e-6, "N", "x"), bl.Tolerance(1e-3, -1.0, "N", "x"),
                  bl.Tolerance(1e-3, 0.05, "N", "x"), bl.Tolerance(1e-3, 1e-6, "kN", "x"),
                  bl.Tolerance(1e-3, 1e-6, "N", "  ")):
            r0 = replace(b.expected[0], tolerance=t)
            self.assertStatus(replace(b, expected=(r0,) + b.expected[1:]), am.INVALID, "BL404")


# ---------------------------------------------------------------- invalid records
class InvalidRecords(Base):
    def test_undefined_material_and_section_rejected(self):
        b = B(1)
        md = b.model.members[0]
        self.assertStatus(with_model(b, members=(replace(md, material="NOPE"),)), am.INVALID, "AM302")
        self.assertStatus(with_model(b, members=(replace(md, section="NOPE"),)), am.INVALID, "AM303")

    def test_member_with_missing_node_rejected(self):
        b = B(3)
        self.assertStatus(replace(b, members=((1, 1, 2), (2, 1, 9), (3, 2, 3))), am.INVALID, "BL201")

    def test_zero_length_member_rejected(self):
        b = B(1)
        self.assertStatus(replace(b, nodes=((1, (0.0, 0.0, 0.0)), (2, (0.0, 0.0, 0.0)))),
                          am.INVALID, "BL202")

    def test_duplicate_node_and_member_ids_rejected(self):
        b = B(1)
        self.assertStatus(replace(b, nodes=b.nodes + ((1, (1.0, 0.0, 0.0)),)), am.INVALID, "BL203")
        self.assertStatus(replace(b, members=b.members * 2), am.INVALID, "BL203")

    def test_bad_coordinates_rejected(self):
        b = B(1)
        self.assertStatus(replace(b, nodes=((1, (0.0, 0.0, 0.0)), (2, (6.0, float("nan"), 0.0)))),
                          am.INVALID, "BL204")

    def test_load_on_missing_node_or_member_rejected(self):
        b = B(2)
        self.assertStatus(with_model(b, loads=(replace(b.model.loads[0], target=9),)), am.INVALID, "AM305")
        b1 = B(1)
        self.assertStatus(with_model(b1, loads=(replace(b1.model.loads[0], target=9),)), am.INVALID, "AM305")

    def test_load_on_undefined_case_rejected(self):
        b = B(2)
        self.assertStatus(with_model(b, loads=(replace(b.model.loads[0], case="LC9"),)), am.INVALID, "AM306")

    def test_support_on_missing_node_rejected(self):
        b = B(5)
        extra = am.SupportDefinition(9, (R,) * 6, b.input_provenance)
        self.assertStatus(with_model(b, supports=b.model.supports + (extra,)), am.INVALID, "AM304")

    def test_malformed_restraints_and_releases_rejected(self):
        b = B(5)
        s = b.model.supports[0]
        self.assertStatus(with_model(b, supports=(replace(s, restraints=("fixed",) * 6),)), am.INVALID, "AM402")
        md = b.model.members[0]
        self.assertStatus(with_model(b, members=(replace(md, release_i=(C,) * 5),)), am.INVALID, "AM401")
        self.assertStatus(with_model(b, members=(replace(md, release_i=(X, C, C, C, C, C)),)),
                          am.INVALID, "AM406")

    def test_duplicate_benchmark_ids_rejected(self):
        lib, _ = bl.validate_library(bl.benchmarks() + (B(1),))
        self.assertEqual([d.code for d in lib], ["BL101"])
        self.assertEqual(lib[0].severity, am.ERROR)

    def test_bad_benchmark_id_rejected(self):
        self.assertStatus(replace(B(1), id="bench-1"), am.INVALID, "BL102")

    def test_duplicate_result_id_rejected(self):
        b = B(1)
        self.assertStatus(replace(b, expected=b.expected + b.expected[:1]), am.INVALID, "BL103")

    def test_undocumented_results_rejected(self):
        b = B(2)
        for kw, code in (({"equation": " "}, "BL401"), ({"steps": ()}, "BL402"), ({"steps": ("",)}, "BL402"),
                         ({"sign_convention": ""}, "BL403"), ({"value": float("inf")}, "BL405"),
                         ({"value": 1}, "BL405"), ({"derivation": "solver output"}, "BL406"),
                         ({"kind": "stress"}, "BL302")):
            r0 = replace(b.expected[0], **kw)
            self.assertStatus(replace(b, expected=(r0,) + b.expected[1:]), am.INVALID, code)


# ---------------------------------------------------------------- incomplete records
class IncompleteRejection(Base):
    def test_no_supports_is_incomplete(self):
        self.assertStatus(with_model(B(1), supports=()), am.INCOMPLETE, "AM607")

    def test_unknown_restraint_is_incomplete(self):
        b = B(1)
        s = b.model.supports[1]
        bad = with_model(b, supports=(b.model.supports[0], replace(s, restraints=(F, U, R, R, R, F))))
        self.assertStatus(bad, am.INCOMPLETE, "AM606")

    def test_unknown_modulus_is_missing_not_zero(self):
        b = B(1)
        m = b.model.materials[0]
        bad = with_model(b, materials=(replace(m, E=am.SourcedValue.unknown("not given")),))
        r = self.assertStatus(bad, am.INCOMPLETE, "AM610")
        self.assertIsNone(bad.model.materials[0].E.value)
        self.assertIn("E", [d for d in r.schema.diagnostics if d.code == "AM610"][0].message)

    def test_unknown_section_property_is_incomplete(self):
        b = B(5)
        s = b.model.sections[0]
        self.assertStatus(with_model(b, sections=(replace(s, J=am.UNKNOWN_VALUE),)), am.INCOMPLETE, "AM611")

    def test_unknown_release_beta_material_section(self):
        b = B(5)
        md = b.model.members[0]
        self.assertStatus(with_model(b, members=(replace(md, release_j=(C, C, C, C, U, C)),)),
                          am.INCOMPLETE, "AM604")
        self.assertStatus(with_model(b, members=(replace(md, beta=am.UNKNOWN_VALUE),)),
                          am.INCOMPLETE, "AM603")
        r = self.assertStatus(with_model(b, members=(replace(md, material=None, section=None),)),
                              am.INCOMPLETE, "AM601")
        self.assertIn("AM602", r.codes())

    def test_missing_member_definition_is_incomplete(self):
        b = B(3)
        self.assertStatus(with_model(b, members=b.model.members[:2]), am.INCOMPLETE, "AM601")

    def test_no_load_cases_is_incomplete(self):
        self.assertStatus(with_model(B(2), load_cases=(), loads=()), am.INCOMPLETE, "AM608")

    def test_no_expected_results_is_incomplete(self):
        self.assertStatus(replace(B(2), expected=()), am.INCOMPLETE, "BL602")

    def test_missing_record_text_is_incomplete(self):
        for kw in ({"name": ""}, {"description": " "}, {"idealization": ""}, {"assumptions": ()},
                   {"sign_conventions": ()}, {"limitations": ()}):
            self.assertStatus(replace(B(4), **kw), am.INCOMPLETE, "BL601")

    def test_incomplete_never_reported_complete(self):
        bad = with_model(B(1), supports=())
        self.assertNotEqual(report(bad).status, am.COMPLETE)
        self.assertEqual(report(B(1)).status, am.COMPLETE)       # original untouched


# ---------------------------------------------------------------- bridge
class BridgeStaysIncomplete(Base):
    @classmethod
    def setUpClass(cls):
        import workbench_core as core
        cls.data = core.load_bridge()                     # read-only, as in Phase 4.2
        cls.geo = am.geometry_from_bridge(cls.data)
        cls.before = am.validate(am.bridge_analysis_definitions(cls.data), cls.geo).to_dict()

    def test_bridge_incomplete_with_the_same_missing_diagnostics(self):
        bl.benchmarks()
        for b in bl.benchmarks():
            bl.validate_benchmark(b)
        model = am.bridge_analysis_definitions(self.data)
        r = am.validate(model, self.geo)
        self.assertEqual(r.status, am.INCOMPLETE)
        self.assertEqual(r.errors, [])
        self.assertEqual(sorted({d.code for d in r.missing}),
                         ["AM601", "AM602", "AM603", "AM604", "AM606", "AM608"])
        self.assertEqual(r.to_dict(), self.before)       # unchanged by the benchmark library

    def test_no_benchmark_value_is_transferred_to_the_bridge(self):
        m = am.bridge_analysis_definitions(self.data)
        self.assertEqual((m.materials, m.sections, m.load_cases, m.loads), ((), (), (), ()))
        ids = {x.id for b in bl.benchmarks() for x in b.model.materials + b.model.sections}
        self.assertTrue(all(md.material not in ids and md.section not in ids for md in m.members))
        self.assertTrue(all(s.restraints == (U,) * 6 for s in m.supports))

    def test_library_does_not_know_the_bridge(self):
        text = MODULE_FILE.read_text(encoding="utf-8")
        self.assertNotIn("load_bridge", text)
        self.assertNotIn("bridge_importer", text)


# ---------------------------------------------------------------- separation
class Separation(Base):
    @classmethod
    def setUpClass(cls):
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        cls.snap_before = snapshot()

    def tree(self):
        return ast.parse(MODULE_FILE.read_text(encoding="utf-8"))

    def test_imports_only_stdlib_and_the_schema(self):
        imported = set()
        for node in ast.walk(self.tree()):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertLessEqual(imported, {"__future__", "math", "dataclasses", "typing",
                                        "workbench_analysis_model"})

    def test_no_path_manipulation_files_or_dynamic_code(self):
        tree = self.tree()
        calls = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                 for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for forbidden in ("open", "write", "write_text", "write_bytes", "dump", "mkdir", "unlink",
                          "exec", "eval", "__import__", "import_module", "insert", "system", "run",
                          "Popen"):
            self.assertNotIn(forbidden, calls)
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        self.assertNotIn("sys", names)

    def test_clean_process_loads_no_solver_adapter_or_ui(self):
        """In a fresh interpreter: import the library, validate every benchmark, then list
        any solver, adapter, Qt or bridge module that got loaded and any adapter path."""
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '.')\n"
                "import workbench_benchmark_library as bl\n"
                "lib, reps = bl.validate_library(bl.benchmarks())\n"
                f"mods = {SOLVER_MODULES!r} + ('PyQt6', 'vispy', 'numpy', 'workbench_core', 'bridge_importer')\n"
                "bad = sorted(m for m in mods if m in sys.modules)\n"
                "paths = [p for p in sys.path if 'solver_adapter' in p or p.rstrip('/\\\\').endswith('rev03')]\n"
                "print(len(lib), [r.status for r in reps], bad, paths)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(HERE.parent), capture_output=True,
                             text=True, timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "0 ['COMPLETE', 'COMPLETE', 'COMPLETE', 'COMPLETE', 'COMPLETE'] [] []")

    def test_every_library_code_has_a_test(self):
        codes = set(re.findall(r'"(BL\d{3})"', MODULE_FILE.read_text(encoding="utf-8")))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertGreaterEqual(len(codes), 20)
        self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [])

    def test_zz_no_solver_imports_and_no_protected_writes(self):
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before, set())
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - MODS_BEFORE
                         - {"rev3_dashboard_v27"}, set())     # v27: loaded only by the fallback's tests
        self.assertEqual(self.snap_before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
