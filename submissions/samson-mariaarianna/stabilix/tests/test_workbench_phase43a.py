"""Phase 4.3A audit-resolution tests (workbench_benchmark_library).

Global frame, modelling-only restraints and releases, provenance classes, placeholder
states, reference provenance, BM05's Y-up reference with its Z-up alternative, and the
matching-input cases BM06 / BM07. Existing rev03_verification and reference files are
read as TEXT only; nothing there is imported or executed. No solver is run."""
from __future__ import annotations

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
DESK = Path(r"C:\Users\Maria Arianna\Desktop")
VERIF = DESK / "rev03_verification"
PROF_FILE = DESK / "Structural_Project_References" / "frame3d_analysis" / "frame3d_analysis.py"
R, F, U = am.RESTRAINED, am.FREE, am.UNKNOWN
C, X = am.CONNECTED, am.RELEASED
PLANAR = ("UZ", "RX", "RY")


def B(bid):
    return bl.get(bid)


def report(bm):
    return bl.validate_benchmark(bm)


def with_model(bm, **kw):
    return replace(bm, model=replace(bm.model, **kw))


def text(path):
    return path.read_text(encoding="utf-8")


class Base(unittest.TestCase):
    def assertStatus(self, bm, status, code=None):
        r = report(bm)
        self.assertEqual(r.status, status, r.codes())
        if code:
            self.assertIn(code, r.codes())
        return r

    def assertClose(self, a, b, tol=1e-12):
        self.assertTrue(math.isclose(a, b, rel_tol=tol, abs_tol=tol), f"{a} != {b}")


# ---------------------------------------------------------------- library layout
class Layout(Base):
    def test_core_library_unchanged_and_reference_cases_separate(self):
        self.assertEqual([b.id for b in bl.benchmarks()], ["BM01", "BM02", "BM03", "BM04", "BM05"])
        self.assertEqual([b.id for b in bl.reference_cases()], ["BM06", "BM07"])
        self.assertEqual([b.id for b in bl.all_benchmarks()],
                         ["BM01", "BM02", "BM03", "BM04", "BM05", "BM06", "BM07"])

    def test_all_seven_complete_without_diagnostics(self):
        lib, reps = bl.validate_library(bl.all_benchmarks())
        self.assertEqual(lib, ())
        for r in reps:
            self.assertEqual(r.status, am.COMPLETE, (r.benchmark_id, r.codes()))
            self.assertEqual((r.diagnostics, r.schema.diagnostics), ((), ()))

    def test_core_reference_values_unchanged(self):
        expect = {("BM01", "B01_UY_MID"): -0.10546875, ("BM01", "B01_MMAX"): 45_000.0,
                  ("BM02", "B02_UY_TIP"): -0.05625, ("BM03", "B03_N1"): 10_000.0 / 3,
                  ("BM03", "B03_N2"): -10_000.0 * math.sqrt(13) / 6, ("BM04", "B04_N1"): 8_250.0,
                  ("BM04", "B04_M2_B"): -7_500.0, ("BM05", "B05_UX_TIP"): 0.09,
                  ("BM05", "B05_R1_MY"): -30_000.0}
        for (bid, rid), v in expect.items():
            self.assertClose(B(bid).result(rid).value, v)


# ---------------------------------------------------------------- global frame
class Frame(Base):
    def test_every_benchmark_declares_rev03_yup(self):
        for b in bl.all_benchmarks():
            self.assertEqual(b.frame, bl.REV03_YUP, b.id)
        self.assertIn("Global Y vertical", bl.FRAMES[bl.REV03_YUP])
        self.assertIn("Global Z vertical", bl.FRAMES[bl.PROF_ZUP])
        self.assertEqual(bl.BENCHMARK_FRAMES, (bl.REV03_YUP,))

    def test_missing_or_other_frame_rejected(self):
        for frame in ("", "Y_UP", bl.PROF_ZUP):
            self.assertStatus(replace(B("BM01"), frame=frame), am.INVALID, "BA101")

    def test_zup_description_matches_the_professor_file_text(self):
        # read as text only: the professor's file states a Z-up frame
        self.assertIn("Z is vertical (up)", text(PROF_FILE))


# ---------------------------------------------------------------- BM05 reference and alternative
class Bm05(Base):
    def test_reference_is_the_yup_value(self):
        b = B("BM05")
        r = b.result("B05_UX_TIP")
        self.assertClose(r.value, 10_000 * 27 / (3 * 200e9 * 5.0e-6))
        self.assertIn("section B05_SEC.I_weak", r.depends_on)
        self.assertEqual(bl.provenance_class(b.model.members[0].beta.provenance), bl.USER_DECISION)
        self.assertIn("User decision", " ".join(r.reference.checks))

    def test_zup_alternative_recorded_for_comparison_only(self):
        b = B("BM05")
        (alt,) = b.alternatives
        self.assertEqual((alt.id, alt.frame, alt.component, alt.unit, alt.status),
                         ("B05_UX_TIP_ZUP", bl.PROF_ZUP, "UX", "m", bl.COMPARISON_ONLY))
        self.assertClose(alt.value, 10_000 * 27 / (3 * 200e9 * 8.0e-6))
        self.assertClose(alt.value, 0.05625)
        self.assertNotIn(alt.id, [r.id for r in b.expected])
        self.assertIn("NOT the reference", alt.steps[-1])
        self.assertFalse(b.result("B05_UX_TIP").tolerance.allows(0.09, alt.value))

    def test_no_other_benchmark_has_alternatives(self):
        self.assertEqual([b.id for b in bl.all_benchmarks() if b.alternatives], ["BM05"])

    def test_alternative_matches_the_existing_zup_axis_table(self):
        src = text(VERIF / "independent_refs.py")
        self.assertIn('"+Z": [[0, 0, 1], [0, -1, 0], [1, 0, 0]]', src)

    def test_invalid_alternatives_rejected(self):
        b = B("BM05")
        alt = b.alternatives[0]
        for bad, code in ((replace(alt, frame=bl.REV03_YUP), "BA102"),
                          (replace(alt, frame="ELSEWHERE"), "BA102"),
                          (replace(alt, id="B05_UX_TIP"), "BA103"),
                          (replace(alt, status="REFERENCE"), "BA104"),
                          (replace(alt, steps=()), "BA104"),
                          (replace(alt, value=float("nan")), "BA104"),
                          (replace(alt, unit="mm"), "BA104")):
            self.assertStatus(replace(b, alternatives=(bad,)), am.INVALID, code)
        self.assertStatus(replace(b, alternatives=(alt, alt)), am.INVALID, "BA103")


# ---------------------------------------------------------------- modelling-only restraints
MODELLING = {"BM01": {1: PLANAR, 2: PLANAR}, "BM02": {2: PLANAR},
             "BM03": {1: PLANAR + ("RZ",), 2: PLANAR + ("RZ",), 3: PLANAR + ("RZ",)},
             "BM04": {k: PLANAR for k in (1, 2, 3, 4, 5)}, "BM05": {},
             "BM06": {1: PLANAR, 2: PLANAR, 3: PLANAR}, "BM07": {2: PLANAR}}
PHYSICAL = {"BM01": {1: ("UX", "UY"), 2: ("UY",)},
            "BM02": {1: ("UX", "UY", "UZ", "RX", "RY", "RZ"), 2: ()},
            "BM03": {1: ("UX", "UY"), 2: ("UY",), 3: ()},
            "BM04": {1: ("UX", "UY"), 2: (), 3: (), 4: (), 5: ("UX", "UY")},
            "BM05": {1: ("UX", "UY", "UZ", "RX", "RY", "RZ")},
            "BM06": {1: ("UX", "UY"), 2: (), 3: ("UY",)},
            "BM07": {1: ("UX", "UY", "UZ", "RX", "RY", "RZ"), 2: ()}}


class ModellingRestraints(Base):
    def test_modelling_and_physical_restraints_per_node(self):
        for b in bl.all_benchmarks():
            got = {mr.node_id: mr.dofs for mr in b.modelling_restraints}
            self.assertEqual(got, MODELLING[b.id], b.id)
            self.assertEqual({s.node_id: b.physical_dofs(s.node_id) for s in b.model.supports},
                             PHYSICAL[b.id], b.id)
            for mr in b.modelling_restraints:
                self.assertTrue(mr.reason.strip())
                self.assertIsNotNone(bl.provenance_class(mr.provenance))

    def test_modelling_restraints_never_cite_the_specification(self):
        for b in bl.benchmarks():
            for mr in b.modelling_restraints:
                self.assertEqual(bl.provenance_class(mr.provenance), bl.IDEALISATION, b.id)

    def test_supports_without_physical_restraints_do_not_cite_the_specification(self):
        for b in bl.all_benchmarks():
            for s in b.model.supports:
                cls = bl.provenance_class(s.provenance)
                if b.physical_dofs(s.node_id):
                    expected = bl.SPECIFIED if b in bl.benchmarks() else bl.EXISTING_REF_INPUT
                    self.assertEqual(cls, expected, (b.id, s.node_id))
                else:
                    self.assertNotEqual(cls, bl.SPECIFIED, (b.id, s.node_id))
                self.assertIn("modelling-only" if b.modelling_dofs(s.node_id) else "fixed", s.note)

    def test_corrected_supports(self):
        corrected = {("BM02", 2), ("BM03", 3), ("BM04", 2), ("BM04", 3), ("BM04", 4)}
        for bid, node in corrected:
            s = {x.node_id: x for x in B(bid).model.supports}[node]
            self.assertEqual(bl.provenance_class(s.provenance), bl.IDEALISATION, (bid, node))

    def test_modelling_dof_not_restrained_rejected(self):
        b = B("BM01")
        s1, s2 = b.model.supports
        bad = with_model(b, supports=(s1, replace(s2, restraints=(F, R, F, R, R, F))))
        self.assertStatus(bad, am.INVALID, "BA201")

    def test_modelling_restraint_without_support_is_missing(self):
        b = B("BM01")
        self.assertStatus(with_model(b, supports=b.model.supports[:1]), am.INCOMPLETE, "BA202")

    def test_malformed_modelling_restraints_rejected(self):
        b = B("BM01")
        mr = b.modelling_restraints[0]
        for bad in (replace(mr, dofs=("UZ", "UZ")), replace(mr, dofs=("UW",)), replace(mr, dofs=()),
                    replace(mr, reason=" "), replace(mr, provenance=None),
                    replace(mr, provenance=am.Provenance("my own notes"))):
            self.assertStatus(replace(b, modelling_restraints=(bad,) + b.modelling_restraints[1:]),
                              am.INVALID, "BA203")
        self.assertStatus(replace(b, modelling_restraints=b.modelling_restraints + (mr,)),
                          am.INVALID, "BA203")

    def test_modelling_only_support_citing_the_specification_rejected(self):
        b = B("BM02")
        s1, s2 = b.model.supports
        bad = with_model(b, supports=(s1, replace(s2, provenance=b.input_provenance)))
        self.assertStatus(bad, am.INVALID, "BA204")
        # an UNKNOWN DOF may be physical: no BA204, the record is merely incomplete
        b1 = B("BM01")
        t1, t2 = b1.model.supports
        r = self.assertStatus(with_model(b1, supports=(t1, replace(t2, restraints=(F, U, R, R, R, F)))),
                              am.INCOMPLETE, "AM606")
        self.assertNotIn("BA204", r.codes())


# ---------------------------------------------------------------- modelling-only releases, representation
class ModellingReleases(Base):
    def test_truss_torsion_release_is_modelling_only(self):
        b = B("BM03")
        self.assertEqual([(m.member_id, m.end, m.component) for m in b.modelling_releases],
                         [(1, "i", "T"), (2, "i", "T"), (3, "i", "T")])
        for m in b.modelling_releases:
            self.assertEqual(bl.provenance_class(m.provenance), bl.IDEALISATION)
        for md in b.model.members:                       # My, Mz: the specified pin joints
            self.assertEqual(bl.provenance_class(md.provenance), bl.SPECIFIED)
            self.assertIn("specified pin joints", md.note)

    def test_portal_hinge_is_specified_and_split_is_representation(self):
        b = B("BM04")
        self.assertEqual(b.modelling_releases, ())
        (note,) = b.representation
        self.assertEqual(bl.provenance_class(note.provenance), bl.IDEALISATION)
        self.assertIn("split", note.text)
        self.assertIn("specified, not modelling-only", note.text)

    def test_other_benchmarks_have_no_modelling_releases(self):
        self.assertEqual([b.id for b in bl.all_benchmarks() if b.modelling_releases], ["BM03"])

    def test_invalid_modelling_releases(self):
        b = B("BM03")
        ml = b.modelling_releases[0]
        for bad in (replace(ml, component="N"), replace(ml, end="k"), replace(ml, component="Q"),
                    replace(ml, end="j")):
            self.assertStatus(replace(b, modelling_releases=(bad,) + b.modelling_releases[1:]),
                              am.INVALID, "BA211")
        for bad in (replace(ml, reason=""), replace(ml, provenance=None)):
            self.assertStatus(replace(b, modelling_releases=(bad,) + b.modelling_releases[1:]),
                              am.INVALID, "BA213")
        self.assertStatus(with_model(b, members=b.model.members[:2]), am.INCOMPLETE, "BA212")


# ---------------------------------------------------------------- provenance classes and property states
class ProvenanceClasses(Base):
    def test_classifier(self):
        P = am.Provenance
        self.assertEqual(bl.provenance_class(P("Phase 4.3 specification (x)")), bl.SPECIFIED)
        self.assertEqual(bl.provenance_class(P("User decision (x)")), bl.USER_DECISION)
        self.assertEqual(bl.provenance_class(P("IDEALISATION - x")), bl.IDEALISATION)
        self.assertEqual(bl.provenance_class(P("ILLUSTRATIVE - x")), bl.ILLUSTRATIVE)
        self.assertEqual(bl.provenance_class(P("PLACEHOLDER - x")), bl.PLACEHOLDER)
        self.assertEqual(bl.provenance_class(P("rev03_verification inputs")), bl.EXISTING_REF_INPUT)
        self.assertIsNone(bl.provenance_class(P("somewhere")))
        self.assertIsNone(bl.provenance_class(None))

    def test_every_provenance_is_classified(self):
        for b in bl.all_benchmarks():
            for loc, p in bl._record_provenances(b):
                self.assertIsNotNone(bl.provenance_class(p), (b.id, loc))
            for state in bl.property_states(b).values():
                self.assertNotEqual(state, "UNRECOGNISED", b.id)

    def test_property_states(self):
        for b in bl.all_benchmarks():
            st = bl.property_states(b)
            self.assertEqual({k for k, v in st.items() if v == bl.PLACEHOLDER},
                             {p.key for p in b.placeholders}, b.id)
            self.assertTrue(all(v == bl.UNKNOWN_STATE for k, v in st.items() if k.endswith(".density")))
        s5 = bl.property_states(B("BM05"))
        self.assertEqual({v for k, v in s5.items() if not k.endswith((".density", ".beta"))}, {bl.SPECIFIED})
        self.assertEqual(s5["member 1.beta"], bl.USER_DECISION)
        s4 = bl.property_states(B("BM04"))
        self.assertEqual((s4["section B04_SEC.A"], s4["section B04_SEC.I_strong"]),
                         (bl.ILLUSTRATIVE, bl.ILLUSTRATIVE))
        for i in ("BM01", "BM02", "BM03", "BM04"):
            st = bl.property_states(B(i))
            self.assertEqual({v for k, v in st.items() if k.endswith(".beta")}, {bl.IDEALISATION})
        for i in ("BM06", "BM07"):
            st = bl.property_states(B(i))
            # Phase 4.3B (user-approved correction): BM06's source case is Z-up, so its
            # beta = 0 in the Y-up benchmark is a mapping decision (IDEALISATION), not a
            # source input. Every other BM06/BM07 property is still a source input.
            self.assertEqual({v for k, v in st.items()
                              if not k.endswith(".density") and not (i == "BM06" and k.endswith(".beta"))},
                             {bl.EXISTING_REF_INPUT})
        self.assertEqual({v for k, v in bl.property_states(B("BM06")).items() if k.endswith(".beta")},
                         {bl.IDEALISATION})
        self.assertEqual(bl.property_states(B("BM07"))["member 1.beta"], bl.EXISTING_REF_INPUT)

    def test_unrecognised_provenance_rejected(self):
        b = B("BM01")
        m = b.model.materials[0]
        bad = with_model(b, materials=(replace(m, E=am.SourcedValue(200e9, "Pa", am.Provenance("notes"))),))
        self.assertStatus(bad, am.INVALID, "BA301")
        self.assertEqual(bl.property_states(bad)["material B01_STEEL.E"], "UNRECOGNISED")
        s1, s2 = b.model.supports
        self.assertStatus(with_model(b, supports=(replace(s1, provenance=am.Provenance("notes")), s2)),
                          am.INVALID, "BA301")


# ---------------------------------------------------------------- reference provenance
class ReferenceProvenance(Base):
    def test_every_result_has_reference_provenance(self):
        for b in bl.all_benchmarks():
            for r in b.expected:
                ref = r.reference
                self.assertIn(ref.method, bl.REFERENCE_METHODS, r.id)
                self.assertTrue(ref.source.strip() and ref.checks, r.id)
                self.assertNotIn("solver", (ref.method + ref.source).lower())
        for b in bl.benchmarks():
            for r in b.expected:
                self.assertTrue(any("Phase 4.3A audit" in c for c in r.reference.checks), r.id)
        for b in bl.reference_cases():
            for r in b.expected:
                self.assertTrue(any("rev03_verification" in c for c in r.reference.checks), r.id)

    def test_missing_or_bad_reference_provenance_rejected(self):
        b = B("BM02")
        r0 = b.expected[0]
        for bad, code in ((replace(r0, reference=None), "BA401"),
                          (replace(r0, reference=replace(r0.reference, method="SOLVER")), "BA402"),
                          (replace(r0, reference=replace(r0.reference, source="solver output")), "BA402"),
                          (replace(r0, reference=replace(r0.reference, checks=())), "BA403"),
                          (replace(r0, reference=replace(r0.reference, source=" ")), "BA403")):
            self.assertStatus(replace(b, expected=(bad,) + b.expected[1:]), am.INVALID, code)


# ---------------------------------------------------------------- matching-input cases
class MatchingInputs(Base):
    """BM06 / BM07 use the inputs of existing rev03_verification cases (read as text)."""

    def test_existing_inputs_and_formulas_present_in_the_text(self):
        t06, t03, refb = (text(VERIF / f) for f in ("test_06_prof_analysis.py", "test_03_benchmarks.py",
                                                     "independent_refs_b.py"))
        for s in ("E, G, A, I, J = 2.0e8, 7.7e7, 1.0e-2, 1.0e-4, 1.0e-4", "L, W, P = 6.0, 10.0, 10.0",
                  "class VerifySimplySupportedUDL", "beam(2,"):
            self.assertIn(s, t06)
        for s in ('"v_mid": 5 * w * L**4 / (384 * EI)', '"theta_end": w * L**3 / (24 * EI)',
                  '"R": w * L / 2, "M_mid": w * L**2 / 8'):
            self.assertIn(s, refb)
        for s in ("E, G = 2.0e8, 7.7e7", "A, I, J = 1.0e-2, 1.0e-4, 1.0e-4", "L = 6.0", "P = 10.0",
                  "class B2_Cantilever", "-P * L**3 / (3 * EI)", "-P * L**2 / (2 * EI)",
                  '"M_support = +PL"'):
            self.assertIn(s, t03)

    def test_inputs_match_after_unit_conversion(self):
        kN = 1e3
        for bid in ("BM06", "BM07"):
            b = B(bid)
            m, s = b.model.materials[0], b.model.sections[0]
            self.assertEqual((m.E.value, m.G.value), (2.0e8 * kN, 7.7e7 * kN))   # kN/m2 -> Pa
            self.assertEqual((s.A.value, s.I_strong.value, s.I_weak.value, s.J.value),
                             (1.0e-2, 1.0e-4, 1.0e-4, 1.0e-4))
            self.assertEqual(max(x for _, (x, _, _) in b.nodes), 6.0)
        self.assertEqual([ld.value.value for ld in B("BM06").model.loads], [-10.0 * kN] * 2)
        self.assertEqual(B("BM07").model.loads[0].value.value, -10.0 * kN)
        self.assertEqual([x for _, (x, _, _) in B("BM06").nodes], [0.0, 3.0, 6.0])

    def test_values_equal_the_existing_closed_forms_with_the_existing_inputs(self):
        # the existing formulas, evaluated in the existing units (kN, m)
        E, I, L, W, P = 2.0e8, 1.0e-4, 6.0, 10.0, 10.0
        EI = E * I
        b6, b7 = B("BM06"), B("BM07")
        self.assertClose(b6.result("B06_R1_FY").value, W * L / 2 * 1e3)
        self.assertClose(b6.result("B06_M_MID").value, W * L ** 2 / 8 * 1e3)
        self.assertClose(-b6.result("B06_UY_MID").value, 5 * W * L ** 4 / (384 * EI))
        self.assertClose(-b6.result("B06_RZ1").value, W * L ** 3 / (24 * EI))
        self.assertClose(b6.result("B06_RZ3").value, W * L ** 3 / (24 * EI))
        self.assertClose(b7.result("B07_R1_FY").value, P * 1e3)
        self.assertClose(b7.result("B07_R1_MZ").value, P * L * 1e3)
        self.assertClose(b7.result("B07_UY_TIP").value, -P * L ** 3 / (3 * EI))
        self.assertClose(b7.result("B07_RZ_TIP").value, -P * L ** 2 / (2 * EI))
        self.assertClose(b6.result("B06_UY_MID").value, -8.4375e-3)
        self.assertClose(b7.result("B07_UY_TIP").value, -0.036)

    def test_values_follow_from_bm01_and_bm02_by_stiffness_scaling(self):
        # same load and span as BM01: statics identical, deflection scales with 1/EI
        self.assertEqual(B("BM06").result("B06_R1_FY").value, B("BM01").result("B01_R1_FY").value)
        self.assertEqual(B("BM06").result("B06_M_MID").value, B("BM01").result("B01_MMAX").value)
        self.assertClose(B("BM06").result("B06_UY_MID").value * (2.0e7 / 1.6e6),
                         B("BM01").result("B01_UY_MID").value)

    def test_equilibrium(self):
        b6, b7 = B("BM06"), B("BM07")
        self.assertClose(b6.result("B06_R1_FY").value + b6.result("B06_R3_FY").value - 10e3 * 6, 0.0)
        self.assertClose(b7.result("B07_R1_MZ").value + 6.0 * (-10e3), 0.0)

    def test_midspan_is_a_node_in_bm06(self):
        r = B("BM06").result("B06_UY_MID")
        self.assertEqual(r.location, "node 2 (midspan)")
        self.assertIn("no interior evaluation", " ".join(B("BM06").limitations))
        self.assertIn("BM06", " ".join(B("BM01").limitations))

    def test_rotation_results_and_tolerance(self):
        for rid in ("B06_RZ1", "B06_RZ3"):
            r = B("BM06").result(rid)
            self.assertEqual((r.kind, r.unit, r.tolerance), ("rotation", "rad", bl.TOL_ROT))
            self.assertFalse(r.tolerance.allows(r.value, r.value * 1.001))
            self.assertFalse(r.tolerance.allows(r.value, -r.value))
        self.assertEqual(bl.TOL_ROT.unit, "rad")
        self.assertTrue(bl.TOL_ROT.reason.strip())

    def test_variant_and_cross_check_recorded(self):
        self.assertEqual((B("BM06").variant_of, B("BM07").variant_of), ("BM01", "BM02"))
        for bid in ("BM06", "BM07"):
            b = B(bid)
            self.assertTrue(b.cross_check and all("rev03_verification" in c for c in b.cross_check))
            self.assertEqual(bl.provenance_class(b.input_provenance), bl.EXISTING_REF_INPUT)
            self.assertEqual(b.placeholders, ())
        for b in bl.benchmarks():
            self.assertEqual((b.variant_of, b.cross_check), ("", ()))

    def test_missing_cross_check_and_variant_target_rejected(self):
        self.assertStatus(replace(B("BM06"), cross_check=()), am.INVALID, "BA302")
        self.assertStatus(replace(B("BM06"), cross_check=(" ",)), am.INVALID, "BA302")
        lib, _ = bl.validate_library(bl.reference_cases())        # BM01 / BM02 absent
        self.assertEqual([d.code for d in lib], ["BA303", "BA303"])


# ---------------------------------------------------------------- separation
class Separation(Base):
    @classmethod
    def setUpClass(cls):
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        cls.snap_before = snapshot()

    def test_clean_process_all_seven_without_solver(self):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '.')\n"
                "import workbench_benchmark_library as bl\n"
                "lib, reps = bl.validate_library(bl.all_benchmarks())\n"
                f"mods = {SOLVER_MODULES!r} + ('PyQt6', 'vispy', 'numpy', 'workbench_core', "
                "'bridge_importer', 'independent_refs', 'independent_refs_b', 'bench_harness')\n"
                "bad = sorted(m for m in mods if m in sys.modules)\n"
                "paths = [p for p in sys.path if 'solver_adapter' in p or 'rev03_verification' in p]\n"
                "print(len(lib), sorted({r.status for r in reps}), len(reps), bad, paths)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(HERE.parent), capture_output=True,
                             text=True, timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "0 ['COMPLETE'] 7 [] []")

    def test_existing_reference_modules_not_imported_here(self):
        for m in ("independent_refs", "independent_refs_b", "bench_harness", "prof_kernel",
                  "prof_kernel_b", "frame_adapter"):
            self.assertNotIn(m, sys.modules)

    def test_every_resolution_code_has_a_test(self):
        codes = set(re.findall(r'"(BA\d{3})"', MODULE_FILE.read_text(encoding="utf-8")))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertGreaterEqual(len(codes), 15)
        self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [])

    def test_zz_no_solver_imports_and_no_protected_writes(self):
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before, set())
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - MODS_BEFORE
                         - {"rev3_dashboard_v27"}, set())     # v27: loaded only by the fallback's tests
        self.assertEqual(self.snap_before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
