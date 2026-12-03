"""Phase 4.3D tests: resolution of the Phase 4.3C acceptance findings.

Approved-reference register (pinned by SHA-256), topology dependencies, independent
cross-check evaluation from the approved registry, the restricted formula grammar, and the
semantic fixes P1, P3/P4, P11, P14. Every mutation asserts the specific diagnostic AND the
affected record or result. Source files are parsed as text (ast); nothing there is imported
or executed. No solver is run."""
from __future__ import annotations

import ast
import hashlib
import math
import re
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402
from test_workbench_phase43b import (class_node, check_calls, evaluate as ast_evaluate,  # noqa: E402
                                     function_return_dict, module_constants, parse)

MODS_BEFORE = {m for m in SOLVER_MODULES if m in sys.modules}
import workbench_analysis_model as am  # noqa: E402
import workbench_benchmark_library as bl  # noqa: E402

MODULE_FILE = HERE.parent / "workbench_benchmark_library.py"
R, F, C, X = am.RESTRAINED, am.FREE, am.CONNECTED, am.RELEASED
# Phase 4.3F (intentional, approved update): the register gained comparison metadata
# (component, location, kind, quantity, unit, tolerances, full equation and sign-convention
# text). Values and input fingerprints are unchanged. Previous pin (Phase 4.3D):
# 522cd811db20b5895fc11ca70671feab3b5880687ad0097278b3e4ec74a45e6c
REGISTER_SHA256 = "8d91ae7607d1fbe41679476fdc468c76b7b3893806a0eac54359271bf422cd15"
REGISTRY_SHA256 = "b18545fbe7858cbc3cb4cb1cc6e2cb4d2c8e548067e7d0232df1a93d11b3d646"


def B(bid):
    return bl.get(bid)


def rep(bm):
    return bl.validate_benchmark(bm)


def where(r, code):
    """Locations at which a code is reported (any dimension)."""
    return {d.location for d in r.diagnostics + r.idealization_diagnostics + r.reference_diagnostics
            if d.code == code}


def with_model(bm, **kw):
    return replace(bm, model=replace(bm.model, **kw))


def set_member(bm, mid, **kw):
    return with_model(bm, members=tuple(replace(m, **kw) if m.member_id == mid else m
                                        for m in bm.model.members))


def set_result(bm, rid, **kw):
    return replace(bm, expected=tuple(replace(r, **kw) if r.id == rid else r for r in bm.expected))


def set_cc(bm, rid, **kw):
    return replace(bm, cross_check=tuple(replace(c, **kw) if c.result_id == rid else c
                                         for c in bm.cross_check))


def canon(o):
    if isinstance(o, dict):
        return "{" + ",".join(f"{canon(k)}:{canon(v)}" for k, v in sorted(o.items(), key=lambda kv: repr(kv[0]))) + "}"
    if isinstance(o, (tuple, list)):
        return "(" + ",".join(canon(x) for x in o) + ")"
    return repr(o)


def sha(o):
    return hashlib.sha256(canon(o).encode()).hexdigest()


def all_results(bm):
    return {f"result {r.id}" for r in bm.expected}


# ---------------------------------------------------------------- valid records, preserved values
class Preserved(unittest.TestCase):
    def test_all_seven_valid_in_every_dimension(self):
        lib, reps = bl.validate_library(bl.all_benchmarks())
        self.assertEqual(lib, ())
        for r in reps:
            self.assertEqual((r.status, r.schema_status, r.idealization_status, r.reference_status),
                             (am.COMPLETE, am.COMPLETE, bl.CONSISTENT, bl.INTACT), r.benchmark_id)
            self.assertEqual(r.diagnostics + r.idealization_diagnostics + r.reference_diagnostics, ())

    def test_reference_values_equal_the_register_and_the_approved_numbers(self):
        for b in bl.all_benchmarks():
            self.assertEqual({r.id: r.value for r in b.expected},
                             {k: v[0] for k, v in bl.APPROVED_REFERENCES[b.id].items()}, b.id)
        approved = {"B01_UY_MID": -0.10546875, "B02_UY_TIP": -0.05625, "B03_N2": -6009.252125773316,
                    "B04_N1": 8250.0, "B04_RA_FX": -7500.0, "B05_UX_TIP": 0.08999999999999998,
                    "B06_UY_MID": -0.0084375, "B07_UY_TIP": -0.036}
        for rid, v in approved.items():
            self.assertEqual(B("BM0" + rid[2]).result(rid).value, v, rid)

    def test_status_meaning_unchanged(self):
        r = rep(replace(B("BM01"), members=B("BM01").members + ((2, 1, 2),),
                        model=replace(B("BM01").model, members=B("BM01").model.members +
                                      (replace(B("BM01").model.members[0], member_id=2),))))
        self.assertEqual(r.status, am.COMPLETE)                  # schema + record completeness only
        self.assertEqual((r.idealization_status, r.reference_status), (bl.INCONSISTENT, bl.BROKEN))


# ---------------------------------------------------------------- approved-reference register
class Register(unittest.TestCase):
    def test_register_sha256_is_pinned(self):
        # revising an approved reference requires editing the register AND this hash
        self.assertEqual(sha(bl.APPROVED_REFERENCES), REGISTER_SHA256)

    def test_registry_sha256_is_pinned(self):
        self.assertEqual(sha((bl.REFERENCE_SOURCES, bl.INPUT_SOURCES, bl.INPUT_CONSTANTS,
                              bl.FORMULA_VARIABLES, bl.APPROVED_CROSS_CHECKS)), REGISTRY_SHA256)

    def test_tampering_with_the_register_changes_its_hash(self):
        tampered = {k: dict(v) for k, v in bl.APPROVED_REFERENCES.items()}
        tampered["BM01"]["B01_UY_MID"] = (-5.2734e-3, tampered["BM01"]["B01_UY_MID"][1])
        self.assertNotEqual(sha(tampered), REGISTER_SHA256)
        tampered = {k: dict(v) for k, v in bl.APPROVED_REFERENCES.items()}
        tampered["BM06"]["B06_RZ1"] = (tampered["BM06"]["B06_RZ1"][0], "0" * 16)
        self.assertNotEqual(sha(tampered), REGISTER_SHA256)

    def test_register_covers_exactly_every_result(self):
        self.assertEqual(set(bl.APPROVED_REFERENCES), {b.id for b in bl.all_benchmarks()})
        for b in bl.all_benchmarks():
            reg = bl.APPROVED_REFERENCES[b.id]
            self.assertEqual(set(reg), {r.id for r in b.expected})
            for r in b.expected:
                self.assertEqual(reg[r.id][1], bl.input_fingerprint(r.inputs), r.id)

    def test_changed_reference_value_with_unchanged_inputs(self):
        b = set_result(B("BM01"), "B01_UY_MID", value=-5.2734e-3)
        r = rep(b)
        self.assertEqual(where(r, "BD202"), {"result B01_UY_MID"})
        self.assertEqual(where(r, "BB504"), set())               # inputs untouched
        self.assertEqual(r.reference_status, bl.BROKEN)
        for bid, rid in (("BM03", "B03_N2"), ("BM05", "B05_UX_TIP"), ("BM07", "B07_RZ_TIP")):
            self.assertEqual(where(rep(set_result(B(bid), rid, value=1.0)), "BD202"), {f"result {rid}"})

    def test_re_recording_inputs_does_not_restore_integrity(self):
        b = B("BM01")
        s = b.model.sections[0]
        b = with_model(b, sections=(replace(s, I_strong=am.SourcedValue(9.0e-6, "m4", s.I_strong.provenance)),))
        self.assertEqual(where(rep(b), "BB504"), {"result B01_UY_MID"})
        resealed = replace(b, expected=tuple(replace(r, inputs=tuple((k, bl.input_value(b, k)) for k in r.depends_on))
                                             for r in b.expected))
        r = rep(resealed)
        self.assertEqual(where(r, "BB504"), set())               # the snapshot alone would pass ...
        self.assertEqual(where(r, "BD203"), {"result B01_UY_MID"})   # ... the register does not
        self.assertEqual(r.reference_status, bl.BROKEN)

    def test_missing_unregistered_and_unknown(self):
        b = B("BM02")
        self.assertEqual(where(rep(replace(b, expected=b.expected[:-1])), "BD204"), {"result B02_UY_TIP"})
        extra = replace(b.expected[0], id="B02_NEW")
        self.assertEqual(where(rep(replace(b, expected=b.expected + (extra,))), "BD201"), {"result B02_NEW"})
        self.assertEqual(where(rep(replace(b, id="BM09")), "BD205"), {"benchmark BM09"})


# ---------------------------------------------------------------- topology
class Topology(unittest.TestCase):
    def test_parallel_member_detected(self):
        b = B("BM01")
        md = b.model.members[0]
        bad = replace(b, members=b.members + ((2, 1, 2),),
                      model=replace(b.model, members=b.model.members + (replace(md, member_id=2),)))
        r = rep(bad)
        self.assertEqual(where(r, "BD101"), {"member 2"})
        self.assertEqual(where(r, "BB504"), all_results(b))      # every BM01 result invalidated
        reversed_pair = replace(bad, members=b.members + ((2, 2, 1),))
        self.assertEqual(where(rep(reversed_pair), "BD101"), {"member 2"})

    def test_member_removed(self):
        b = B("BM06")
        bad = replace(b, members=b.members[:1],
                      model=replace(b.model, members=b.model.members[:1], loads=b.model.loads[:1]))
        self.assertEqual(where(rep(bad), "BB504"), all_results(b))

    def test_node_and_member_added_in_3d_benchmark(self):
        b = B("BM05")                    # no planar support rule: topology alone must catch it
        md = b.model.members[0]
        bad = replace(b, nodes=b.nodes + ((3, (0.0, 0.0, 6.0)),), members=b.members + ((2, 2, 3),),
                      model=replace(b.model, members=b.model.members + (replace(md, member_id=2),)))
        r = rep(bad)
        self.assertEqual(where(r, "BB504"), all_results(b))
        self.assertEqual(r.reference_status, bl.BROKEN)

    def test_connectivity_and_coordinates(self):
        b = B("BM04")
        swapped = replace(b, members=tuple((m, j, i) if m == 3 else (m, i, j) for m, i, j in b.members))
        self.assertEqual(where(rep(swapped), "BB504"), all_results(b))
        b5 = B("BM05")
        moved = replace(b5, nodes=((1, (0.0, 0.0, 0.0)), (2, (0.0, 0.0, 3.5))))
        self.assertEqual(where(rep(moved), "BB504"), all_results(b5))

    def test_reordering_lists_is_not_a_change(self):
        b6, b4 = B("BM06"), B("BM04")
        for bm in (replace(b6, nodes=(b6.nodes[1], b6.nodes[0], b6.nodes[2])),
                   replace(b4, members=tuple(reversed(b4.members))),
                   replace(b4, nodes=tuple(reversed(b4.nodes)))):
            r = rep(bm)
            self.assertEqual(r.idealization_diagnostics + r.reference_diagnostics, (), bm.id)


# ---------------------------------------------------------------- cross-check integrity
class CrossCheckIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t06, cls.t03, cls.refb = parse(bl._T06), parse(bl._T03), parse(bl._REFB)

    def test_registry_constants_equal_the_parsed_sources(self):
        parsed = {bl._T06: module_constants(self.t06), bl._T03: module_constants(self.t03)}
        for (file, _cls), consts in bl.INPUT_CONSTANTS.items():
            for name, (value, _u, _k) in consts.items():
                self.assertEqual(parsed[file][name], value, (file, name))

    def test_registered_values_equal_ast_evaluation_of_the_sources(self):
        c06, c03 = module_constants(self.t06), module_constants(self.t03)
        _, f_ss = function_return_dict(self.refb, "ss_udl")
        f_b2 = check_calls(class_node(self.t03, "B2_Cantilever"))
        env = {bl._REFB: {"w": c06["W"], "L": c06["L"], "EI": c06["EI"]},
               bl._T03: {"P": c03["P"], "L": c03["L"], "EI": c03["EI"]}}
        for rid, (file, sym, qty, _u, _s) in bl.APPROVED_CROSS_CHECKS.items():
            src_text = (f_ss if sym == "ss_udl" else f_b2)[qty]
            from_source = ast_evaluate(ast.parse(src_text, mode="eval"), env[file])
            cc = [c for c in B("BM0" + rid[2]).cross_check if c.result_id == rid][0]
            ours = bl.registered_source_value(file, sym, qty, cc.constants_file, cc.constants_symbol)
            self.assertTrue(math.isclose(ours, from_source, rel_tol=1e-14), rid)

    def test_missing_required_constant(self):
        b = B("BM06")
        bad = set_cc(b, "B06_UY_MID", constants=tuple(k for k in b.cross_check[3].constants if k.name != "I"))
        r = rep(bad)
        self.assertEqual(where(r, "BD301"), {"cross-check B06_UY_MID"})
        self.assertIn("['I']", [d.message for d in r.reference_diagnostics if d.code == "BD301"][0])

    def test_altered_constant_value_unit_or_kind(self):
        b = B("BM07")
        c0 = b.cross_check[0]
        for change in ({"value": 2.1e8}, {"unit": "MPa"}, {"kind": "line_force"}):
            consts = tuple(replace(k, **change) if k.name == "E" else k for k in c0.constants)
            self.assertEqual(where(rep(set_cc(b, c0.result_id, constants=consts)), "BD302"),
                             {f"cross-check {c0.result_id}"}, change)

    def test_value_and_sign_changed_together(self):
        b = B("BM06")
        bad = set_cc(set_result(b, "B06_RZ1", value=+0.0045), "B06_RZ1", sign=1.0)
        r = rep(bad)
        self.assertEqual(where(r, "BB605"), set())               # consistent with itself ...
        self.assertEqual(where(r, "BD304"), {"cross-check B06_RZ1"})   # ... but not the approved sign
        self.assertEqual(where(r, "BD305"), {"cross-check B06_RZ1"})
        self.assertEqual(where(r, "BD202"), {"result B06_RZ1"})

    def test_value_and_source_value_changed_together(self):
        b = B("BM07")
        bad = set_cc(set_result(b, "B07_UY_TIP", value=-0.072), "B07_UY_TIP", source_value=-0.072)
        r = rep(bad)
        self.assertEqual(where(r, "BB605"), set())
        self.assertEqual(where(r, "BD303"), {"cross-check B07_UY_TIP"})
        self.assertEqual(where(r, "BD305"), {"cross-check B07_UY_TIP"})
        self.assertEqual(where(r, "BD202"), {"result B07_UY_TIP"})

    def test_source_unit_and_mapping_changes(self):
        b = B("BM07")
        self.assertEqual(where(rep(set_cc(b, "B07_R1_FY", source_unit="N")), "BD304"), {"cross-check B07_R1_FY"})
        self.assertEqual(where(rep(set_cc(b, "B07_R1_MZ", quantity="R_y = P")), "BD304"), {"cross-check B07_R1_MZ"})
        self.assertEqual(where(rep(set_cc(b, "B07_R1_FY", constants_symbol="B3_Portal")), "BD302"),
                         {"cross-check B07_R1_FY"})

    def test_missing_approved_cross_check(self):
        b = B("BM06")
        r = rep(replace(b, cross_check=tuple(c for c in b.cross_check if c.result_id != "B06_RZ3")))
        self.assertEqual(where(r, "BD307"), {"cross-check B06_RZ3"})

    def test_unevaluable_registered_formula(self):
        with mock.patch.dict(bl.FORMULA_VARIABLES, {(bl._REFB, "ss_udl"): {"w": "W", "L": "L", "EI": "sqrt(E)"}}):
            r = rep(B("BM06"))
            self.assertEqual(where(r, "BD306"), {f"cross-check {c.result_id}" for c in B("BM06").cross_check})

    def test_validation_uses_the_registry_not_the_record(self):
        # a record formula is not what gets evaluated: the registered one is
        b = B("BM06")
        r = rep(set_cc(b, "B06_UY_MID", formula="1 + 1"))
        self.assertEqual(where(r, "BB604"), {"cross-check B06_UY_MID"})
        self.assertEqual(where(r, "BD303") | where(r, "BD305"), set())


# ---------------------------------------------------------------- restricted formula grammar
class FormulaGrammar(unittest.TestCase):
    def test_supported_expressions(self):
        env = {"w": 10.0, "L": 6.0, "EI": 2.0e4, "x": 2.0}
        cases = {"5 * w * L ** 4 / (384 * EI)": 8.4375e-3, "-x ** 2": -4.0, "x ** -1": 0.5,
                 "x ** 3 ** 2": 512.0, "(1 + 2) * 3": 9.0, "1e-3 * 2": 2e-3, ".5 + 1": 1.5,
                 "+x - -x": 4.0, "w*L/2": 30.0, "2.5E+1": 25.0}
        for text, v in cases.items():
            self.assertTrue(math.isclose(bl.evaluate_formula(text, env), v, rel_tol=1e-15), text)

    def test_unsupported_syntax_rejected(self):
        env = {"x": 2.0, "True": 1.0}
        bad = ["sqrt(2)", "x(1)", "a.b", "x.real", "x[0]", "1 < 2", "x == 2", "'s'", '"s"', "1 +", "(1",
               "1)", "2 // 3", "2 % 3", "lambda: 1", "__import__('os')", "", "   ", "1 2", "unknown",
               "1/0", "10 ** 400", "1e", "1e+", "x, x", "x if x else x", "not x", "x and x", "~x",
               "x @ x", "x ** ", "*x", "x = 1", "[x]", "{x}", "1 ^ 2", "1 & 2", "1 | 2", "x;x",
               "#x", "x\nx", "1_000"]
        for text in bad:
            with self.assertRaises(bl.FormulaError, msg=text):
                bl.evaluate_formula(text, env)
        with self.assertRaises(bl.FormulaError):
            bl.evaluate_formula("True", {"True": True})          # booleans are not numbers
        with self.assertRaises(bl.FormulaError):
            bl.evaluate_formula(None, {})

    def test_grammar_is_documented_and_no_dynamic_code(self):
        self.assertIn("expression := term", bl.FORMULA_GRAMMAR)
        self.assertIn("not a Python evaluator", bl.FORMULA_GRAMMAR)
        tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
        names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        for forbidden in ("eval", "exec", "compile", "__import__", "importlib", "globals", "locals",
                          "getattr_static"):
            self.assertNotIn(forbidden, names | attrs, forbidden)
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertLessEqual(imported, {"__future__", "math", "dataclasses", "typing", "workbench_analysis_model"})

    def test_registered_formulas_all_evaluate(self):
        for rid, (file, sym, qty, _u, _s) in bl.APPROVED_CROSS_CHECKS.items():
            cc = [c for c in B("BM0" + rid[2]).cross_check if c.result_id == rid][0]
            self.assertTrue(math.isclose(bl.registered_source_value(file, sym, qty, cc.constants_file,
                                                                    cc.constants_symbol),
                                         cc.source_value, rel_tol=1e-12), rid)
        with self.assertRaises(bl.FormulaError):
            bl.registered_source_value(bl._REFB, "ss_udl", "nope", bl._T06, "VerifySimplySupportedUDL")


# ---------------------------------------------------------------- semantic fixes P1, P3/P4, P11, P14
class SemanticFixes(unittest.TestCase):
    def test_p1_dof_order_is_irrelevant(self):
        b = B("BM01")
        same = replace(b, physical_supports=(replace(b.physical_supports[0], dofs=("UY", "UX")),) +
                       b.physical_supports[1:])
        r = rep(same)
        self.assertEqual(r.idealization_diagnostics + r.reference_diagnostics, ())
        dup = replace(b, physical_supports=(replace(b.physical_supports[0], dofs=("UX", "UX", "UY")),) +
                      b.physical_supports[1:])
        self.assertEqual(where(rep(dup), "BB106"), {"physical support at node 1"})
        b2 = B("BM02")
        rev = replace(b2, physical_supports=(replace(b2.physical_supports[0],
                                                     dofs=tuple(reversed(am.DOF_NAMES))),))
        self.assertEqual(rep(rev).idealization_diagnostics, ())

    def test_p3_p4_rev03_provenance_without_source_case(self):
        b = B("BM01")
        ext = am.Provenance("rev03_verification inputs (read as text, not imported)", "x")
        mr = (replace(b.modelling_restraints[0], provenance=ext),) + b.modelling_restraints[1:]
        self.assertEqual(where(rep(replace(b, modelling_restraints=mr)), "BD401"), {"modelling restraint at node 1"})
        ps = (replace(b.physical_supports[0], provenance=ext),) + b.physical_supports[1:]
        self.assertEqual(where(rep(replace(b, physical_supports=ps)), "BD401"), {"physical support at node 1"})
        m = b.model.materials[0]
        bad_e = with_model(b, materials=(replace(m, E=am.SourcedValue(200e9, "Pa", ext)),))
        self.assertEqual(where(rep(bad_e), "BD401"), {"material B01_STEEL.E"})
        # a matching-input case may cite its source; without a source case it may not
        self.assertEqual(where(rep(B("BM06")), "BD401"), set())
        self.assertTrue(where(rep(replace(B("BM07"), variant_of="", reference_case="")), "BD401"))

    def test_p11_span_from_explicit_endpoints(self):
        self.assertNotIn("span", bl.declared_inputs(B("BM06")))
        self.assertEqual(bl.input_value(B("BM06"), "span"), bl.NOT_DECLARED)
        self.assertEqual(bl.input_value(B("BM06"), "distance 1-3"), (6.0,))
        self.assertEqual(bl.input_value(B("BM06"), "distance 9-3"), bl.NOT_DECLARED)
        for bid, key in (("BM06", "distance 1-3"), ("BM07", "distance 1-2")):
            self.assertTrue(all(k.input_key == key for c in B(bid).cross_check for k in c.constants if k.name == "L"))
        b6 = B("BM06")
        r = rep(replace(b6, nodes=(b6.nodes[2], b6.nodes[1], b6.nodes[0])))
        self.assertEqual(where(r, "BB603"), set())               # no false positive
        c0 = b6.cross_check[0]
        stale = tuple(replace(k, input_key="span") if k.name == "L" else k for k in c0.constants)
        self.assertEqual(where(rep(set_cc(b6, c0.result_id, constants=stale)), "BB603"),
                         {f"cross-check {c0.result_id}"})

    def test_p14_orientation_activates_placeholder_inertia(self):
        b4 = B("BM04")
        bad = set_member(b4, 4, beta=am.SourcedValue(0.0, "rad", b4.model.members[3].beta.provenance))
        r = rep(bad)
        self.assertEqual(where(r, "BB302"), {"placeholder section B04_SEC.I_weak"})
        self.assertIn("bending_axis 4", [d.message for d in r.idealization_diagnostics if d.code == "BB302"][0])
        b1 = B("BM01")
        rot = set_member(b1, 1, beta=am.SourcedValue(math.pi / 2, "rad", b1.model.members[0].beta.provenance))
        r1 = rep(rot)
        self.assertEqual(where(r1, "BB302"), {"placeholder section B01_SEC.I_weak"})
        self.assertEqual(where(r1, "BB504"), {"result B01_UY_MID"})     # the stiffness result
        full_turn = set_member(b1, 1, beta=am.SourcedValue(math.pi, "rad", b1.model.members[0].beta.provenance))
        self.assertEqual(where(rep(full_turn), "BB302"), set())          # still bends on I_strong

    def test_p14_condition_recorded_and_malformed_detected(self):
        for bid, members in (("BM01", {1}), ("BM02", {1}), ("BM04", {1, 2, 3, 4})):
            p = [p for p in B(bid).placeholders if p.prop == "I_weak"][0]
            self.assertEqual({c.target for c in p.conditions if c.kind == "bending_axis"}, members, bid)
        b = B("BM01")
        p = [p for p in b.placeholders if p.prop == "I_weak"][0]
        bad = replace(p, conditions=p.conditions + (bl.InactivityCondition("bending_axis", 9, "I_strong"),))
        r = rep(replace(b, placeholders=tuple(bad if x is p else x for x in b.placeholders)))
        self.assertEqual(where(r, "BB303"), {"placeholder section B01_SEC.I_weak"})


# ---------------------------------------------------------------- BA302 (intentional stricter rule)
class BA302Regression(unittest.TestCase):
    def test_free_text_only_rejected(self):
        b = B("BM06")
        for text in (("rev03_verification/test_06_prof_analysis.py VerifySimplySupportedUDL",),
                     ("anything",), (" ",)):
            r = rep(replace(b, cross_check=text))
            self.assertEqual(r.status, am.INVALID, text)
            self.assertEqual(where(r, "BA302"), {"benchmark BM06"})

    def test_mixed_structured_and_text_rejected(self):
        b = B("BM06")
        r = rep(replace(b, cross_check=b.cross_check + ("free text",)))
        self.assertEqual(where(r, "BA302"), {"benchmark BM06"})

    def test_valid_structured_accepted(self):
        for bid in ("BM06", "BM07"):
            r = rep(B(bid))
            self.assertEqual((r.status, r.reference_status), (am.COMPLETE, bl.INTACT))
            self.assertEqual(where(r, "BA302"), set())


# ---------------------------------------------------------------- separation and coverage
class Separation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        cls.snap_before = snapshot()

    def test_every_43d_code_has_a_test(self):
        codes = set(re.findall(r'"(BD\d{3})"', MODULE_FILE.read_text(encoding="utf-8")))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertGreaterEqual(len(codes), 14)
        self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [])

    def test_schema_unchanged(self):
        self.assertEqual(hashlib.sha256((HERE.parent / "workbench_analysis_model.py").read_bytes()).hexdigest(),
                         "49399ab7ec03f40457df834d6d27a039bdbf456541504d8bf44952948ea8a4b9")

    def test_zz_no_solver_imports_and_no_protected_writes(self):
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before, set())
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - MODS_BEFORE
                         - {"rev3_dashboard_v27"}, set())     # v27: loaded only by the fallback's tests
        for m in ("independent_refs", "independent_refs_b", "bench_harness", "prof_kernel",
                  "prof_kernel_b", "frame_adapter", "frame3d_analysis"):
            self.assertNotIn(m, sys.modules)
        self.assertEqual(self.snap_before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
