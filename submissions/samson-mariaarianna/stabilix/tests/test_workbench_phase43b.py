"""Phase 4.3B tests: semantic validation of the benchmark library.

Mutation tests deliberately break benchmark records and require a specific diagnostic;
valid records must keep passing. The existing rev03_verification sources are PARSED
(ast) as text; nothing there is imported or executed. No solver is run."""
from __future__ import annotations

import ast
import math
import re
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
SCHEMA_FILE = HERE.parent / "workbench_analysis_model.py"
DESK = Path(r"C:\Users\Maria Arianna\Desktop")
R, F, U = am.RESTRAINED, am.FREE, am.UNKNOWN
C, X = am.CONNECTED, am.RELEASED


def B(bid):
    return bl.get(bid)


def rep(bm):
    return bl.validate_benchmark(bm)


def with_model(bm, **kw):
    return replace(bm, model=replace(bm.model, **kw))


def set_support(bm, node, restraints):
    return with_model(bm, supports=tuple(replace(s, restraints=restraints) if s.node_id == node else s
                                         for s in bm.model.supports))


def set_member(bm, mid, **kw):
    return with_model(bm, members=tuple(replace(m, **kw) if m.member_id == mid else m
                                        for m in bm.model.members))


def set_result(bm, rid, **kw):
    return replace(bm, expected=tuple(replace(r, **kw) if r.id == rid else r for r in bm.expected))


def set_cc(bm, rid, **kw):
    return replace(bm, cross_check=tuple(replace(c, **kw) if c.result_id == rid else c
                                         for c in bm.cross_check))


def ideal_codes(r):
    return {d.code for d in r.idealization_diagnostics}


def ref_codes(r):
    return {d.code for d in r.reference_diagnostics}


# ---------------------------------------------------------------- source parsing (ast; no import)
def parse(rel):
    return ast.parse((DESK / rel).read_text(encoding="utf-8"))


def module_constants(tree):
    """Module-level numeric constants, including tuple assignments and EI = E * I."""
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        t, v = node.targets[0], node.value
        if isinstance(t, ast.Tuple) and isinstance(v, ast.Tuple):
            for n, c in zip(t.elts, v.elts):
                if isinstance(n, ast.Name) and isinstance(c, ast.Constant) and \
                        isinstance(c.value, (int, float)):
                    out[n.id] = float(c.value)
        elif isinstance(t, ast.Name):
            if isinstance(v, ast.Constant) and isinstance(v.value, (int, float)):
                out[t.id] = float(v.value)
            elif t.id == "EI":
                out["EI"] = evaluate(v, out)
    return out


def evaluate(node, env):
    """Evaluate +, -, *, /, ** and names over numbers (no eval)."""
    if isinstance(node, ast.Expression):
        return evaluate(node.body, env)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = evaluate(node.operand, env)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        a, b = evaluate(node.left, env), evaluate(node.right, env)
        ops = {ast.Add: a + b, ast.Sub: a - b, ast.Mult: a * b}
        if type(node.op) in ops:
            return ops[type(node.op)]
        if isinstance(node.op, ast.Div):
            return a / b
        if isinstance(node.op, ast.Pow):
            return a ** b
    raise ValueError(f"unsupported expression {ast.dump(node)}")


def function_return_dict(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            params = [a.arg for a in node.args.args]
            for sub in ast.walk(node):
                if isinstance(sub, ast.Return) and isinstance(sub.value, ast.Dict):
                    return params, {k.value: ast.unparse(v) for k, v in zip(sub.value.keys, sub.value.values)}
    raise AssertionError(f"function {name} not found")


def class_node(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == name:
            return node
    raise AssertionError(f"class {name} not found")


def check_calls(cls):
    """label -> expected-value expression of check(self, label, got, expected, tol) calls."""
    out = {}
    for node in ast.walk(cls):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "check" \
                and len(node.args) >= 4 and isinstance(node.args[1], ast.Constant):
            out[node.args[1].value] = ast.unparse(node.args[3])
    return out


# ---------------------------------------------------------------- valid records and status design
class ValidRecords(unittest.TestCase):
    def test_all_seven_pass_every_dimension(self):
        for b in bl.all_benchmarks():
            r = rep(b)
            self.assertEqual((r.status, r.schema_status, r.idealization_status, r.reference_status),
                             (am.COMPLETE, am.COMPLETE, bl.CONSISTENT, bl.INTACT), (b.id, r.codes()))
            self.assertEqual((r.idealization_diagnostics, r.reference_diagnostics), ((), ()))

    def test_protected_reference_values_unchanged(self):
        expect = {"B01_UY_MID": -0.10546875, "B02_UY_TIP": -0.05625,
                  "B03_N2": -10_000 * math.sqrt(13) / 6, "B03_N3": -10_000 * math.sqrt(13) / 6,
                  "B05_UX_TIP": 0.09, "B06_UY_MID": -8.4375e-3, "B06_RZ1": -4.5e-3,
                  "B07_UY_TIP": -0.036, "B07_RZ_TIP": -9.0e-3, "B07_R1_MZ": 60_000.0}
        for rid, v in expect.items():
            self.assertTrue(math.isclose(B("BM0" + rid[2]).result(rid).value, v, rel_tol=1e-12), rid)
        b4 = B("BM04")
        self.assertEqual(b4.node_xyz(), {1: (0, 0, 0), 2: (4, 3, 0), 3: (6, 3, 0), 4: (8, 3, 0), 5: (8, 0, 0)})
        self.assertEqual([(m.member_id, m.release_j[5]) for m in b4.model.members],
                         [(1, C), (2, X), (3, C), (4, C)])

    def test_legitimate_edits_still_pass(self):
        ok = [replace(B("BM01"), description="A 6.0 m beam (text edited)."),
              replace(B("BM02"), out_of_plane_loads_permitted=True),        # permission, no such load
              replace(B("BM04"), limitations=B("BM04").limitations + ("extra note",))]
        for b in ok:
            r = rep(b)
            self.assertEqual((r.status, r.idealization_status, r.reference_status),
                             (am.COMPLETE, bl.CONSISTENT, bl.INTACT), b.id)

    def test_status_keeps_its_meaning_and_does_not_imply_validity(self):
        # a semantically broken record is still COMPLETE in `status` (schema + record
        # completeness only); the new fields carry the semantic verdict
        broken = replace(B("BM01"), modelling_restraints=())
        r = rep(broken)
        self.assertEqual(r.status, am.COMPLETE)
        self.assertEqual(r.schema_status, am.COMPLETE)
        self.assertEqual(r.idealization_status, bl.INCONSISTENT)
        self.assertIn("BB101", r.codes())                 # codes() covers every dimension
        self.assertIn("does NOT mean", bl.BenchmarkReport.__doc__)
        self.assertIn("does NOT mean", bl.__doc__)

    def test_schema_status_is_the_phase42_result(self):
        b = with_model(B("BM01"), supports=())
        r = rep(b)
        self.assertEqual(r.schema_status, am.validate(b.model, bl.geometry(b)).status)
        self.assertEqual(r.schema_status, am.INCOMPLETE)


# ---------------------------------------------------------------- A: modelling-only restraints
class ModellingRestraintMutations(unittest.TestCase):
    def test_remove_all_required_modelling_restraints(self):
        r = rep(replace(B("BM01"), modelling_restraints=()))
        self.assertTrue({"BB101", "BB104"} <= ideal_codes(r))

    def test_remove_one_required_modelling_restraint(self):
        b = B("BM04")
        r = rep(replace(b, modelling_restraints=tuple(m for m in b.modelling_restraints if m.node_id != 3)))
        self.assertTrue({"BB101", "BB104"} <= ideal_codes(r))
        self.assertTrue(any(d.location == "node 3" for d in r.idealization_diagnostics if d.code == "BB104"))

    def test_out_of_plane_restraint_changed_to_free(self):
        for bid, node, rs in (("BM04", 3, (F, F, F, R, R, F)), ("BM02", 2, (F, F, R, F, R, F))):
            r = rep(set_support(B(bid), node, rs))
            self.assertIn("BB104", ideal_codes(r), bid)
            self.assertEqual(r.idealization_status, bl.INCONSISTENT)

    def test_modelling_restraint_labelled_as_physical_support(self):
        b = B("BM01")
        ps = (replace(b.physical_supports[0], dofs=("UX", "UY", "UZ", "RX", "RY")),) + b.physical_supports[1:]
        r = rep(replace(b, physical_supports=ps))
        self.assertTrue({"BB106", "BB102"} <= ideal_codes(r))

    def test_modelling_restraint_with_physical_provenance(self):
        b = B("BM01")
        mr = (replace(b.modelling_restraints[0], provenance=b.input_provenance),) + b.modelling_restraints[1:]
        self.assertIn("BB105", ideal_codes(rep(replace(b, modelling_restraints=mr))))

    def test_physical_support_errors(self):
        b = B("BM01")
        ps0 = b.physical_supports[0]
        self.assertIn("BB106", ideal_codes(rep(replace(b, physical_supports=(replace(ps0, kind="clamp"),) + b.physical_supports[1:]))))
        self.assertIn("BB107", ideal_codes(rep(replace(b, physical_supports=(replace(ps0, provenance=b.modelling_restraints[0].provenance),) + b.physical_supports[1:]))))
        self.assertIn("BB108", ideal_codes(rep(replace(b, physical_supports=b.physical_supports + (ps0,)))))
        self.assertIn("BB103", ideal_codes(rep(set_support(b, 1, (F, R, R, R, R, F)))))
        self.assertIn("BB101", ideal_codes(rep(replace(b, physical_supports=b.physical_supports[1:]))))

    def test_physical_and_modelling_remain_distinguishable(self):
        for b in bl.all_benchmarks():
            for s in b.model.supports:
                phys, mod = set(b.declared_physical_dofs(s.node_id)), set(b.modelling_dofs(s.node_id))
                self.assertFalse(phys & mod, (b.id, s.node_id))
                self.assertEqual(phys, set(b.physical_dofs(s.node_id)), (b.id, s.node_id))
                for ps in b.physical_supports:
                    self.assertEqual(tuple(ps.dofs), bl.SUPPORT_KINDS[ps.kind])


# ---------------------------------------------------------------- B: BM03 truss
class TrussMutations(unittest.TestCase):
    def test_bm03_declares_truss_members(self):
        self.assertEqual(B("BM03").element_kinds, ((1, bl.TRUSS), (2, bl.TRUSS), (3, bl.TRUSS)))
        for b in bl.all_benchmarks():
            if b.id != "BM03":
                self.assertEqual(b.element_kinds, ())

    def test_all_releases_connected_rejected(self):
        b = B("BM03")
        for m in (1, 2, 3):
            b = set_member(b, m, release_i=bl.CONN, release_j=bl.CONN)
        r = rep(b)
        self.assertTrue({"BB201", "BB202", "BB302"} <= ideal_codes(r))
        self.assertEqual(r.idealization_status, bl.INCONSISTENT)

    def test_one_moment_release_connected_rejected(self):
        r = rep(set_member(B("BM03"), 2, release_j=bl.CONN))
        self.assertTrue({"BB201", "BB302"} <= ideal_codes(r))

    def test_modelling_release_records_removed(self):
        self.assertIn("BB203", ideal_codes(rep(replace(B("BM03"), modelling_releases=()))))

    def test_torsion_released_at_both_or_no_end(self):
        r = rep(set_member(B("BM03"), 1, release_i=(C, C, C, C, X, X)))
        self.assertIn("BB202", ideal_codes(r))

    def test_member_load_on_truss_bar(self):
        b = B("BM03")
        ld = am.Load("EXTRA", "LC1", am.UNIFORM, "Y", am.SourcedValue(-1.0, "N/m", b.input_provenance), target=2)
        r = rep(with_model(b, loads=b.model.loads + (ld,)))
        self.assertTrue({"BB205", "BB302"} <= ideal_codes(r))

    def test_joint_rotation_not_restrained(self):
        b = B("BM03")
        b = set_support(b, 3, (F, F, R, R, R, F))
        b = replace(b, modelling_restraints=tuple(replace(m, dofs=("UZ", "RX", "RY")) if m.node_id == 3 else m
                                                  for m in b.modelling_restraints))
        self.assertIn("BB204", ideal_codes(rep(b)))

    def test_unknown_element_kind(self):
        self.assertIn("BB206", ideal_codes(rep(replace(B("BM03"), element_kinds=((1, "cable"),)))))
        self.assertIn("BB206", ideal_codes(rep(replace(B("BM03"), element_kinds=((9, bl.TRUSS),)))))

    def test_placeholder_properties_are_not_evidence_of_moment_transfer(self):
        # the bending/torsion placeholders stay inactive only through the releases
        b = B("BM03")
        for p in b.placeholders:
            self.assertTrue(p.conditions, p.key)
            self.assertTrue(all(c.kind in ("released", "no_member_load") for c in p.conditions), p.key)


# ---------------------------------------------------------------- C: placeholders
class PlaceholderMutations(unittest.TestCase):
    def test_every_placeholder_is_fully_recorded(self):
        for b in bl.all_benchmarks():
            values = {f"{l}.{p}": v for l, p, _k, v in bl._model_values(b.model)}
            for p in b.placeholders:
                self.assertEqual(p.value, values[p.key].value, p.key)
                self.assertIn("schema completeness", p.reason)
                self.assertTrue(p.inactive_because.strip() and p.conditions, p.key)
                self.assertEqual(set(p.excluded_results), {r.id for r in b.expected}, p.key)

    def test_restraint_change_makes_placeholder_active(self):
        r = rep(set_support(B("BM01"), 2, (F, R, R, F, R, F)))          # RX freed at node 2
        diags = [d for d in r.idealization_diagnostics if d.code == "BB302"]
        self.assertEqual({d.location for d in diags},
                         {"placeholder material B01_STEEL.G", "placeholder section B01_SEC.J"})

    def test_out_of_plane_load_makes_placeholder_active(self):
        b = B("BM02")
        ld = am.Load("EXTRA", "LC1", am.NODAL, "FZ", am.SourcedValue(-1.0, "N", b.input_provenance), target=2)
        r = rep(with_model(b, loads=b.model.loads + (ld,)))
        self.assertIn("placeholder section B02_SEC.I_weak",
                      {d.location for d in r.idealization_diagnostics if d.code == "BB302"})

    def test_permission_does_not_silence_placeholder_activation(self):
        b = replace(B("BM02"), out_of_plane_loads_permitted=True)
        ld = am.Load("EXTRA", "LC1", am.NODAL, "FZ", am.SourcedValue(-1.0, "N", b.input_provenance), target=2)
        r = rep(with_model(b, loads=b.model.loads + (ld,)))
        self.assertNotIn("BB401", ideal_codes(r))
        self.assertIn("BB302", ideal_codes(r))

    def test_placeholder_record_errors(self):
        b = B("BM01")
        p0 = b.placeholders[0]
        for bad, code in ((replace(p0, value=1.0), "BB301"), (replace(p0, value=None), "BB301"),
                          (replace(p0, conditions=()), "BB305"), (replace(p0, inactive_because=" "), "BB305"),
                          (replace(p0, conditions=(bl.InactivityCondition("restrained", 1, "UW"),)), "BB303"),
                          (replace(p0, conditions=(bl.InactivityCondition("magic", 1, ""),)), "BB303"),
                          (replace(p0, conditions=(bl.InactivityCondition("released", 1, "k:T"),)), "BB303"),
                          (replace(p0, conditions=(bl.InactivityCondition("no_load", None, "QQ"),)), "BB303"),
                          (replace(p0, excluded_results=p0.excluded_results[1:]), "BB304"),
                          (replace(p0, excluded_results=p0.excluded_results + ("NOPE",)), "BB304")):
            self.assertIn(code, ideal_codes(rep(replace(b, placeholders=(bad,) + b.placeholders[1:]))), code)


# ---------------------------------------------------------------- D: load directions
class LoadPlaneMutations(unittest.TestCase):
    def test_planar_load_moved_out_of_plane(self):
        b = B("BM04")
        r = rep(with_model(b, loads=(replace(b.model.loads[0], direction="FZ"),)))
        self.assertIn("BB401", ideal_codes(r))
        b1 = B("BM01")
        r1 = rep(with_model(b1, loads=(replace(b1.model.loads[0], direction="Z"),)))
        self.assertTrue({"BB401", "BB302"} <= ideal_codes(r1))

    def test_out_of_plane_moments_rejected(self):
        b = B("BM02")
        for d in ("MX", "MY"):
            ld = am.Load("M", "LC1", am.NODAL, d, am.SourcedValue(1.0, "N*m", b.input_provenance), target=2)
            self.assertIn("BB401", ideal_codes(rep(with_model(b, loads=b.model.loads + (ld,)))), d)

    def test_local_member_load_direction_is_resolved(self):
        b = B("BM01")                      # member 1: local z = +Z (out of plane), local y = +Y
        out = am.Load("L", "LC1", am.UNIFORM, "z", am.SourcedValue(-1.0, "N/m", b.input_provenance),
                      target=1, system="local")
        inp = replace(out, direction="y")
        self.assertIn("BB401", ideal_codes(rep(with_model(b, loads=b.model.loads + (out,)))))
        self.assertNotIn("BB401", ideal_codes(rep(with_model(b, loads=b.model.loads + (inp,)))))

    def test_in_plane_loads_accepted_and_3d_benchmark_unrestricted(self):
        b = B("BM02")
        ld = am.Load("X", "LC1", am.NODAL, "FX", am.SourcedValue(5.0, "N", b.input_provenance), target=2)
        self.assertNotIn("BB401", ideal_codes(rep(with_model(b, loads=b.model.loads + (ld,)))))
        b5 = B("BM05")
        self.assertEqual(b5.analysis_plane, "")
        ldz = am.Load("Z", "LC1", am.NODAL, "FZ", am.SourcedValue(5.0, "N", b5.input_provenance), target=2)
        self.assertNotIn("BB401", ideal_codes(rep(with_model(b5, loads=b5.model.loads + (ldz,)))))

    def test_unknown_plane(self):
        self.assertIn("BB402", ideal_codes(rep(replace(B("BM01"), analysis_plane="XZ"))))


# ---------------------------------------------------------------- E: dependencies
class DependencyMutations(unittest.TestCase):
    def test_every_result_declares_valid_dependencies(self):
        for b in bl.all_benchmarks():
            declared = set(bl.declared_inputs(b))
            for r in b.expected:
                self.assertTrue(r.depends_on, r.id)
                self.assertLessEqual(set(r.depends_on), declared, r.id)
                self.assertEqual(dict(r.inputs), {k: bl.input_value(b, k) for k in r.depends_on}, r.id)
                self.assertIn("load set", r.depends_on)

    def test_remove_a_dependency(self):
        b = B("BM01")
        r0 = b.result("B01_UY_MID")
        deps = tuple(d for d in r0.depends_on if d != "section B01_SEC.I_strong")
        r = rep(set_result(b, "B01_UY_MID", depends_on=deps))
        self.assertTrue({"BB505", "BB506"} <= ref_codes(r))
        self.assertEqual(r.reference_status, bl.BROKEN)
        self.assertIn("BB501", ref_codes(rep(set_result(b, "B01_R1_FY", depends_on=()))))

    def test_insert_an_invalid_dependency(self):
        b = B("BM02")
        r0 = b.result("B02_R1_FY")
        r = rep(set_result(b, "B02_R1_FY", depends_on=r0.depends_on + ("section NOPE.I_strong",)))
        self.assertTrue({"BB502", "BB506"} <= ref_codes(r))

    def test_depend_on_a_placeholder(self):
        b = B("BM01")
        r0 = b.result("B01_UY_MID")
        bad = set_result(b, "B01_UY_MID", depends_on=r0.depends_on + ("section B01_SEC.J",),
                         inputs=r0.inputs + (("section B01_SEC.J", bl.input_value(b, "section B01_SEC.J")),))
        r = rep(bad)
        self.assertIn("BB503", ref_codes(r))
        self.assertIn("BL503", r.codes())

    def test_input_change_invalidates_only_the_dependent_results(self):
        b = B("BM01")
        s = b.model.sections[0]
        r = rep(with_model(b, sections=(replace(s, I_strong=am.SourcedValue(9.0e-6, "m4", s.I_strong.provenance)),)))
        hits = {d.location for d in r.reference_diagnostics if d.code == "BB504"}
        self.assertEqual(hits, {"result B01_UY_MID"})            # statics do not depend on I

    def test_geometry_release_load_and_support_changes_detected(self):
        b3 = B("BM03")
        moved = replace(b3, nodes=((1, (0.0, 0.0, 0.0)), (2, (4.0, 0.0, 0.0)), (3, (2.0, 4.0, 0.0))))
        self.assertEqual({d.location for d in rep(moved).reference_diagnostics if d.code == "BB504"},
                         {f"result {r.id}" for r in b3.expected})
        b4 = B("BM04")
        self.assertIn("BB504", ref_codes(rep(set_member(b4, 2, release_j=bl.CONN))))
        b2 = B("BM02")
        ld = am.Load("X", "LC1", am.NODAL, "FX", am.SourcedValue(5.0, "N", b2.input_provenance), target=2)
        self.assertIn("BB504", ref_codes(rep(with_model(b2, loads=b2.model.loads + (ld,)))))   # new load
        self.assertIn("BB504", ref_codes(rep(set_support(b2, 2, (F, R, R, R, R, F)))))          # new support

    def test_missing_category_detected_even_with_consistent_snapshot(self):
        b = B("BM06")
        r0 = b.result("B06_UY_MID")
        deps = tuple(d for d in r0.depends_on if not d.startswith("material "))
        bad = set_result(b, "B06_UY_MID", depends_on=deps, inputs=tuple(i for i in r0.inputs if i[0] in deps))
        r = rep(bad)
        self.assertIn("BB505", ref_codes(r))
        self.assertNotIn("BB506", ref_codes(r))


# ---------------------------------------------------------------- F: structured cross-checks
class StructuredCrossChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t06, cls.t03, cls.refb = parse(bl._T06), parse(bl._T03), parse(bl._REFB)

    def test_cross_checks_are_structured(self):
        for bid in ("BM06", "BM07"):
            for c in B(bid).cross_check:
                self.assertIsInstance(c, bl.CrossCheck)
                self.assertEqual(c.status, bl.MATCHED)
                self.assertTrue(c.unit_system and c.conversion and c.constants)
        self.assertEqual(B("BM06").source_frame, bl.PROF_ZUP)
        self.assertEqual(B("BM07").source_frame, bl.REV03_YUP)

    def test_registered_formulas_match_the_parsed_sources(self):
        params, formulas = function_return_dict(self.refb, "ss_udl")
        self.assertEqual(params, ["w", "L", "EI"])
        for q, f in bl.REFERENCE_SOURCES[(bl._REFB, "ss_udl")][2].items():
            self.assertEqual(formulas[q], f, q)
        calls = check_calls(class_node(self.t03, "B2_Cantilever"))
        for q, f in bl.REFERENCE_SOURCES[(bl._T03, "B2_Cantilever")][2].items():
            self.assertEqual(calls[q], f, q)

    def test_constants_match_the_parsed_sources(self):
        consts = {bl._T06: module_constants(self.t06), bl._T03: module_constants(self.t03)}
        for bid in ("BM06", "BM07"):
            for c in B(bid).cross_check:
                src = consts[c.constants_file]
                for k in c.constants:
                    name = {"W": "W", "P": "P"}.get(k.name, k.name)
                    self.assertEqual(src[name], k.value, (bid, k.name))

    def test_source_values_follow_from_the_parsed_formulas(self):
        consts06, consts03 = module_constants(self.t06), module_constants(self.t03)
        # test_06 passes (W, L, EI) to ss_udl(w, L, EI)
        env06 = {"w": consts06["W"], "L": consts06["L"], "EI": consts06["EI"]}
        env03 = {"P": consts03["P"], "L": consts03["L"], "EI": consts03["EI"]}
        for bid, env in (("BM06", env06), ("BM07", env03)):
            for c in B(bid).cross_check:
                v = evaluate(ast.parse(c.formula, mode="eval"), env)
                self.assertTrue(math.isclose(v, c.source_value, rel_tol=1e-12), (c.result_id, v))

    def test_input_case_structure_matches_the_source(self):
        cls06 = class_node(self.t06, "VerifySimplySupportedUDL")
        calls = [n for n in ast.walk(cls06) if isinstance(n, ast.Call)]
        ss = [n for n in calls if isinstance(n.func, ast.Attribute) and n.func.attr == "ss_udl"]
        self.assertEqual([[a.id for a in n.args] for n in ss], [["W", "L", "EI"]])
        setup = [n for n in cls06.body if isinstance(n, ast.FunctionDef) and n.name == "setUpClass"][0]
        beam = [n for n in ast.walk(setup) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "beam"]
        self.assertEqual([n.args[0].value for n in beam], [2])                 # BM06: two elements
        # the class also checks a one-element variant (BM01's topology) with the same inputs
        all_beams = [n.args[0].value for n in calls if isinstance(n.func, ast.Name) and n.func.id == "beam"]
        self.assertEqual(sorted(all_beams), [1, 2])
        udl = [k.value for n in beam for k in n.keywords if k.arg == "udl"][0]
        self.assertEqual([ast.unparse(e) for e in udl.elts], ["(1, 0, 0, -W)", "(2, 0, 0, -W)"])  # -Z load
        self.assertEqual(len(B("BM06").members), 2)
        self.assertEqual([(l.direction, l.value.value < 0) for l in B("BM06").model.loads], [("Y", True)] * 2)

    def test_unrelated_source_rejected(self):
        b = B("BM06")
        for kw in ({"source_file": bl._T03, "symbol": "B2_Cantilever"},
                   {"source_file": "rev03_verification/test_03_benchmarks.py", "symbol": "B3_PortalFrame"},
                   {"constants_file": bl._T03, "constants_symbol": "B2_Cantilever"},
                   {"unit_system": "N, mm"}):
            self.assertIn("BB602", ref_codes(rep(set_cc(b, "B06_UY_MID", **kw))), kw)
        self.assertIn("BB602", ref_codes(rep(replace(b, reference_case="portal"))))

    def test_formula_and_unit_conversion_changes_rejected(self):
        b6, b7 = B("BM06"), B("BM07")
        self.assertIn("BB604", ref_codes(rep(set_cc(b6, "B06_UY_MID", formula="w * L ** 4 / (384 * EI)"))))
        self.assertIn("BB604", ref_codes(rep(set_cc(b7, "B07_UY_TIP", quantity="v_mid"))))
        c0 = b6.cross_check[0]
        bad_e = tuple(replace(k, unit="MPa") if k.name == "E" else k for k in c0.constants)
        self.assertIn("BB603", ref_codes(rep(set_cc(b6, c0.result_id, constants=bad_e))))
        bad_v = tuple(replace(k, value=2.1e8) if k.name == "E" else k for k in c0.constants)
        self.assertIn("BB603", ref_codes(rep(set_cc(b6, c0.result_id, constants=bad_v))))
        bad_k = tuple(replace(k, input_key="section NOPE.A") if k.name == "A" else k for k in c0.constants)
        self.assertIn("BB603", ref_codes(rep(set_cc(b6, c0.result_id, constants=bad_k))))
        self.assertIn("BB605", ref_codes(rep(set_cc(b7, "B07_R1_FY", source_unit="N"))))
        self.assertIn("BB605", ref_codes(rep(set_cc(b6, "B06_RZ1", sign=1.0))))
        self.assertIn("BB605", ref_codes(rep(set_cc(b7, "B07_UY_TIP", source_value=-0.0360001))))
        self.assertIn("BB605", ref_codes(rep(set_cc(b7, "B07_UY_TIP", result_id="NOPE"))))

    def test_model_input_change_breaks_the_cross_check(self):
        b = B("BM07")
        m = b.model.materials[0]
        r = rep(with_model(b, materials=(replace(m, E=am.SourcedValue(2.1e11, "Pa", m.E.provenance)),)))
        self.assertTrue({"BB603", "BB504"} <= ref_codes(r))

    def test_free_text_and_incomplete_cross_checks_rejected(self):
        b = B("BM06")
        r = rep(replace(b, cross_check=b.cross_check + ("rev03_verification somewhere",)))
        self.assertIn("BB601", ref_codes(r))
        self.assertIn("BA302", r.codes())
        self.assertIn("BB601", ref_codes(rep(set_cc(b, "B06_M_MID", status="LOOKS FINE"))))
        self.assertIn("BB601", ref_codes(rep(set_cc(b, "B06_M_MID", conversion=""))))
        self.assertIn("BB606", ref_codes(rep(replace(b, cross_check=b.cross_check[1:]))))


# ---------------------------------------------------------------- G: BM06 mapped provenance
class MappedProvenanceMutations(unittest.TestCase):
    def test_bm06_mapped_items_are_idealisation(self):
        b = B("BM06")
        for md in b.model.members:
            self.assertEqual(bl.provenance_class(md.beta.provenance), bl.IDEALISATION)
            self.assertIn("mapped from the Z-up source", md.beta.provenance.source)
        for mr in b.modelling_restraints:
            self.assertEqual(bl.provenance_class(mr.provenance), bl.IDEALISATION)
        for ps in b.physical_supports:                       # pin / roller come from the source
            self.assertEqual(bl.provenance_class(ps.provenance), bl.EXISTING_REF_INPUT)

    def test_mislabel_mapped_beta_as_direct_source(self):
        b = B("BM06")
        r = rep(set_member(b, 1, beta=am.SourcedValue(0.0, "rad", b.input_provenance)))
        self.assertIn("BB701", ideal_codes(r))
        self.assertEqual(r.status, am.COMPLETE)              # status alone would not notice

    def test_mislabel_mapped_planar_restraint_as_direct_source(self):
        b = B("BM06")
        mr = (replace(b.modelling_restraints[0], provenance=b.input_provenance),) + b.modelling_restraints[1:]
        self.assertIn("BB701", ideal_codes(rep(replace(b, modelling_restraints=mr))))

    def test_same_frame_source_may_supply_beta(self):
        self.assertEqual(bl.provenance_class(B("BM07").model.members[0].beta.provenance), bl.EXISTING_REF_INPUT)
        self.assertNotIn("BB701", ideal_codes(rep(B("BM07"))))

    def test_source_frame_required_and_known(self):
        self.assertIn("BB702", ideal_codes(rep(replace(B("BM06"), source_frame=""))))
        self.assertIn("BB702", ideal_codes(rep(replace(B("BM06"), source_frame="SIDEWAYS"))))


# ---------------------------------------------------------------- separation and coverage
class Separation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        cls.snap_before = snapshot()

    def test_schema_file_unchanged_since_phase42(self):
        import hashlib
        self.assertEqual(hashlib.sha256(SCHEMA_FILE.read_bytes()).hexdigest(),
                         "49399ab7ec03f40457df834d6d27a039bdbf456541504d8bf44952948ea8a4b9")

    def test_library_reads_no_files(self):
        tree = ast.parse(MODULE_FILE.read_text(encoding="utf-8"))
        calls = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                 for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for forbidden in ("open", "read_text", "read_bytes", "parse", "eval", "exec"):
            self.assertNotIn(forbidden, calls)

    def test_existing_reference_modules_not_imported(self):
        for m in ("independent_refs", "independent_refs_b", "bench_harness", "prof_kernel",
                  "prof_kernel_b", "frame_adapter", "frame3d_analysis"):
            self.assertNotIn(m, sys.modules)

    def test_every_semantic_code_has_a_test(self):
        codes = set(re.findall(r'"(BB\d{3})"', MODULE_FILE.read_text(encoding="utf-8")))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertGreaterEqual(len(codes), 30)
        self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [])

    def test_zz_no_solver_imports_and_no_protected_writes(self):
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before, set())
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - MODS_BEFORE
                         - {"rev3_dashboard_v27"}, set())     # v27: loaded only by the fallback's tests
        self.assertEqual(self.snap_before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
