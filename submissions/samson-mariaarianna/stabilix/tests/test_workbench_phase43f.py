"""Phase 4.3F tests: comparison metadata in the approved-reference register, and the
hardened restricted formula evaluator. Every mutation asserts the diagnostic code AND the
affected result. No solver is run; no source file is imported or executed."""
from __future__ import annotations

import hashlib
import math
import random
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
from test_workbench_phase43d import REGISTER_SHA256, REGISTRY_SHA256, canon, sha  # noqa: E402

MODS_BEFORE = {m for m in SOLVER_MODULES if m in sys.modules}
import workbench_analysis_model as am  # noqa: E402
import workbench_benchmark_library as bl  # noqa: E402

MODULE_FILE = HERE.parent / "workbench_benchmark_library.py"
FIELDS = [f for f, _ in bl.METADATA_FIELDS]
CODE = dict(bl.METADATA_FIELDS)
BF_CODES = {"BF101", "BF102", "BF103", "BF104"} | set(CODE.values())


def B(bid):
    return bl.get(bid)


def rep(bm):
    return bl.validate_benchmark(bm)


def where(r, code):
    return {d.location for d in r.diagnostics + r.idealization_diagnostics + r.reference_diagnostics
            if d.code == code}


def bf(r):
    return {(d.code, d.location) for d in r.reference_diagnostics if d.code.startswith("BF")}


def set_result(bm, rid, **kw):
    return replace(bm, expected=tuple(replace(r, **kw) if r.id == rid else r for r in bm.expected))


def mutate(r, field, value):
    """A copy of result r with one comparison-metadata field changed."""
    if field in ("abs_tol", "rel_tol"):
        return replace(r, tolerance=replace(r.tolerance, **{field: value}))
    if field == "tol_unit":
        return replace(r, tolerance=replace(r.tolerance, unit=value))
    return replace(r, **{field: value})


ALTERED = {"component": "QQ", "location": "node 99", "kind": "rotation", "quantity": "something else",
           "unit": "mm", "abs_tol": 7.0e-3, "rel_tol": 3.0e-6, "tol_unit": "kN",
           "equation": "delta = 1 (altered)", "sign_convention": "altered convention"}


# ---------------------------------------------------------------- preserved
class Preserved(unittest.TestCase):
    def test_all_seven_valid(self):
        for b in bl.all_benchmarks():
            r = rep(b)
            self.assertEqual((r.status, r.idealization_status, r.reference_status),
                             (am.COMPLETE, bl.CONSISTENT, bl.INTACT), b.id)
            self.assertEqual(r.diagnostics + r.idealization_diagnostics + r.reference_diagnostics, ())

    def test_55_values_unchanged(self):
        approved = {"B01_R1_FY": 30000.0, "B01_R2_FY": 30000.0, "B01_R1_FX": 0.0, "B01_MMAX": 45000.0,
                    "B01_UY_MID": -0.10546875, "B02_R1_FY": 10000.0, "B02_R1_FX": 0.0, "B02_R1_MZ": 30000.0,
                    "B02_M_FIXED": -30000.0, "B02_UY_TIP": -0.05625, "B03_R1_FY": 5000.0, "B03_R2_FY": 5000.0,
                    "B03_R1_FX": 0.0, "B03_N2": -6009.252125773316, "B03_N3": -6009.252125773316,
                    "B03_N1": 3333.3333333333335, "B04_RA_FX": -7500.0, "B04_RA_FY": -3750.0,
                    "B04_RD_FX": -2500.0, "B04_RD_FY": 3750.0, "B04_H_FX": 2500.0, "B04_H_FY": -3750.0,
                    "B04_H_M": 0.0, "B04_N1": 8250.0, "B04_N2": -2500.0, "B04_N3": -2500.0, "B04_N4": -3750.0,
                    "B04_M1_B": 7500.0, "B04_M2_B": -7500.0, "B04_M3_C": -7500.0, "B04_M4_C": 7500.0,
                    "B05_R1_FX": -10000.0, "B05_R1_FY": 0.0, "B05_R1_FZ": 0.0, "B05_R1_MX": 0.0,
                    "B05_R1_MY": -30000.0, "B05_R1_MZ": 0.0, "B05_N": 0.0, "B05_T": 0.0, "B05_M_BASE": 30000.0,
                    "B05_UX_TIP": 0.08999999999999998, "B05_UY_TIP": 0.0, "B05_UZ_TIP": 0.0,
                    "B06_R1_FY": 30000.0, "B06_R3_FY": 30000.0, "B06_R1_FX": 0.0, "B06_M_MID": 45000.0,
                    "B06_UY_MID": -0.0084375, "B06_RZ1": -0.0045, "B06_RZ3": 0.0045, "B07_R1_FY": 10000.0,
                    "B07_R1_FX": 0.0, "B07_R1_MZ": 60000.0, "B07_UY_TIP": -0.036, "B07_RZ_TIP": -0.009}
        records = {r.id: r.value for b in bl.all_benchmarks() for r in b.expected}
        register = {rid: v[0] for d in bl.APPROVED_REFERENCES.values() for rid, v in d.items()}
        self.assertEqual(len(approved), 55)
        self.assertEqual(records, approved)
        self.assertEqual(register, approved)

    def test_input_fingerprints_unchanged_since_phase43d(self):
        for b in bl.all_benchmarks():
            for r in b.expected:
                self.assertEqual(bl.APPROVED_REFERENCES[b.id][r.id][1], bl.input_fingerprint(r.inputs))


# ---------------------------------------------------------------- register metadata
class RegisterMetadata(unittest.TestCase):
    def test_every_result_has_complete_registered_metadata_matching_the_record(self):
        for b in bl.all_benchmarks():
            for r in b.expected:
                entry = bl.APPROVED_REFERENCES[b.id][r.id]
                self.assertEqual(len(entry), 3, r.id)
                meta = entry[2]
                self.assertEqual(list(meta), FIELDS, r.id)
                self.assertEqual(meta, bl.result_metadata(r), r.id)
                self.assertTrue(meta["equation"].strip() and meta["sign_convention"].strip())

    def test_full_text_is_stored_not_a_fingerprint(self):
        meta = bl.APPROVED_REFERENCES["BM04"]["B04_M2_B"][2]
        self.assertIn("exerted ON the member end BY the joint", meta["sign_convention"])
        self.assertEqual(meta["equation"], "M_B = -(r_H - r_B) x F_H")

    def test_register_pin_is_the_updated_one_and_detects_metadata_tampering(self):
        self.assertEqual(sha(bl.APPROVED_REFERENCES), REGISTER_SHA256)
        self.assertNotEqual(REGISTER_SHA256, "522cd811db20b5895fc11ca70671feab3b5880687ad0097278b3e4ec74a45e6c")
        for field in FIELDS:
            tampered = {k: {rid: (v[0], v[1], dict(v[2])) for rid, v in d.items()}
                        for k, d in bl.APPROVED_REFERENCES.items()}
            tampered["BM03"]["B03_N1"][2][field] = ALTERED[field]
            self.assertNotEqual(sha(tampered), REGISTER_SHA256, field)

    def test_cross_check_registry_pin_unchanged(self):
        self.assertEqual(REGISTRY_SHA256, "b18545fbe7858cbc3cb4cb1cc6e2cb4d2c8e548067e7d0232df1a93d11b3d646")
        self.assertEqual(sha((bl.REFERENCE_SOURCES, bl.INPUT_SOURCES, bl.INPUT_CONSTANTS,
                              bl.FORMULA_VARIABLES, bl.APPROVED_CROSS_CHECKS)), REGISTRY_SHA256)

    def test_serialisation_is_deterministic(self):
        self.assertEqual(canon(bl.APPROVED_REFERENCES), canon(bl.APPROVED_REFERENCES))
        self.assertEqual(sha(bl.APPROVED_REFERENCES), sha(dict(reversed(list(bl.APPROVED_REFERENCES.items())))))


# ---------------------------------------------------------------- record-side metadata mutations
class MetadataMutations(unittest.TestCase):
    def test_each_field_altered_gives_its_code_for_that_result_only(self):
        b = B("BM01")
        r0 = b.result("B01_UY_MID")
        for field in FIELDS:
            bad = replace(b, expected=tuple(mutate(r, field, ALTERED[field]) if r.id == r0.id else r
                                            for r in b.expected))
            r = rep(bad)
            self.assertEqual(bf(r), {(CODE[field], "result B01_UY_MID")}, field)
            self.assertEqual(r.reference_status, bl.BROKEN)

    def test_every_result_in_every_benchmark_detects_an_altered_equation(self):
        for b in bl.all_benchmarks():
            for res in b.expected:
                r = rep(set_result(b, res.id, equation=res.equation + " "))      # even whitespace
                self.assertEqual(bf(r), {("BF209", f"result {res.id}")}, res.id)

    def test_every_result_detects_altered_component_location_and_tolerance(self):
        for b in bl.all_benchmarks():
            for res in b.expected:
                for field in ("component", "location", "rel_tol"):
                    r = rep(replace(b, expected=tuple(mutate(x, field, ALTERED[field]) if x.id == res.id else x
                                                      for x in b.expected)))
                    self.assertEqual(bf(r), {(CODE[field], f"result {res.id}")}, (res.id, field))

    def test_sign_convention_text_changes_are_detected(self):
        b = B("BM05")
        res = b.result("B05_R1_MY")
        for text in (res.sign_convention.replace("BY the support ON the structure", "ON the support"),
                     res.sign_convention.upper(), res.sign_convention[:-1]):
            self.assertEqual(bf(rep(set_result(b, res.id, sign_convention=text))),
                             {("BF210", "result B05_R1_MY")})

    def test_missing_record_text_reported_as_missing(self):
        b = B("BM02")
        for field, code in (("equation", "BF209"), ("sign_convention", "BF210")):
            r = rep(set_result(b, "B02_UY_TIP", **{field: ""}))
            diag = [d for d in r.reference_diagnostics if d.code == code]
            self.assertEqual({d.location for d in diag}, {"result B02_UY_TIP"})
            self.assertIn(f"{field} missing", diag[0].message)

    def test_tolerance_object_replaced(self):
        b = B("BM06")
        r = rep(set_result(b, "B06_RZ1", tolerance=bl.TOL_DISP))      # wrong kind's tolerance
        # TOL_DISP and TOL_ROT share rel_tol 1e-5, so only abs_tol and the unit differ
        self.assertEqual(bf(r), {("BF206", "result B06_RZ1"), ("BF208", "result B06_RZ1")})

    def test_float_type_is_part_of_the_comparison(self):
        b = B("BM01")
        r = rep(replace(b, expected=tuple(mutate(x, "abs_tol", 1) if x.id == "B01_R1_FY" else x for x in b.expected)))
        self.assertEqual(bf(r), {("BF206", "result B01_R1_FY")})       # int 1 is not the approved float


# ---------------------------------------------------------------- register-side defects
class RegisterDefects(unittest.TestCase):
    def patched(self, bid, rid, entry):
        return mock.patch.dict(bl.APPROVED_REFERENCES[bid], {rid: entry})

    def test_missing_metadata(self):
        v, fp, _ = bl.APPROVED_REFERENCES["BM01"]["B01_R1_FY"]
        with self.patched("BM01", "B01_R1_FY", (v, fp)):
            self.assertEqual(bf(rep(B("BM01"))), {("BF101", "result B01_R1_FY")})
        with self.patched("BM01", "B01_R1_FY", (v, fp, "not a dict")):
            self.assertEqual(bf(rep(B("BM01"))), {("BF101", "result B01_R1_FY")})

    def test_missing_unknown_and_malformed_fields(self):
        v, fp, meta = bl.APPROVED_REFERENCES["BM04"]["B04_N1"]
        less = {k: x for k, x in meta.items() if k != "location"}
        with self.patched("BM04", "B04_N1", (v, fp, less)):
            self.assertEqual(bf(rep(B("BM04"))), {("BF102", "result B04_N1")})
        more = dict(meta, colour="blue")
        with self.patched("BM04", "B04_N1", (v, fp, more)):
            self.assertEqual(bf(rep(B("BM04"))), {("BF103", "result B04_N1")})
        for field, bad in (("abs_tol", "1e-3"), ("rel_tol", None), ("equation", ""), ("unit", 3),
                           ("abs_tol", True)):
            with self.patched("BM04", "B04_N1", (v, fp, dict(meta, **{field: bad}))):
                self.assertEqual(bf(rep(B("BM04"))), {("BF104", "result B04_N1")}, field)

    def test_register_change_is_detected_against_an_unchanged_record(self):
        v, fp, meta = bl.APPROVED_REFERENCES["BM07"]["B07_UY_TIP"]
        with self.patched("BM07", "B07_UY_TIP", (v, fp, dict(meta, component="UX"))):
            self.assertEqual(bf(rep(B("BM07"))), {("BF201", "result B07_UY_TIP")})


# ---------------------------------------------------------------- hardened formula evaluator
class EvaluatorHardening(unittest.TestCase):
    INVALID = ["0 ** -1", "0.0 ** -2", "1e-400 ** -1", "(1 - 1) ** -1", "1 / 0", "1 / (2 - 2)",
               "1.", "1.e5", "1.E5", "2. + 1", "1..2", "1e", "1e+", "1.5e",
               "(" * 33 + "1" + ")" * 33, "(" * 3000 + "1" + ")" * 3000, "-" * 40 + "1",
               "2" + " ** 2" * 40, "x" * 501, "+".join(["1"] * 120),
               "10 ** 400", "1e309", "1e309 * 0", "(-8) ** (1/3)", "sqrt(x)", "x.y", "unknown",
               "1 % 2", "1 // 2", "", None]

    def test_every_invalid_expression_raises_formula_error_only(self):
        for text in self.INVALID:
            try:
                bl.evaluate_formula(text, {"x": 2.0})
            except bl.FormulaError:
                continue
            except Exception as exc:                                   # noqa: BLE001
                self.fail(f"{text!r:.40} raised {type(exc).__name__}, not FormulaError")
            self.fail(f"{text!r:.40} was accepted")

    def test_limits_are_explicit_and_boundaries_accepted(self):
        self.assertEqual((bl.MAX_FORMULA_LENGTH, bl.MAX_FORMULA_TOKENS, bl.MAX_FORMULA_DEPTH), (500, 200, 32))
        self.assertEqual(bl.evaluate_formula("(" * 32 + "1" + ")" * 32, {}), 1.0)
        self.assertEqual(bl.evaluate_formula("1" + " " * 499, {}), 1.0)            # exactly 500 chars
        self.assertEqual(bl.evaluate_formula("+".join(["1"] * 100), {}), 100.0)    # 199 tokens
        for name in ("500 characters", "200 tokens", "nesting depth 32", '"1." is rejected'):
            self.assertIn(name, bl.FORMULA_GRAMMAR)

    def test_valid_numbers_and_precedence_preserved(self):
        env = {"x": 2.0}
        for text, v in {".5": 0.5, "1.0": 1.0, "1.5e3": 1500.0, "1E-3": 1e-3, "-x ** 2": -4.0,
                        "x ** 3 ** 2": 512.0, "x ** -1": 0.5, "2 * 3 + 4": 10.0, "2 * (3 + 4)": 14.0,
                        "8 / 4 / 2": 1.0, "2 - 3 - 4": -5.0, "--x": 2.0, "0 ** 0": 1.0}.items():
            self.assertTrue(math.isclose(bl.evaluate_formula(text, env), v, rel_tol=1e-15), text)

    def test_random_inputs_never_escape_formula_error(self):
        rng = random.Random(4303)
        alphabet = list("0123456789.eE+-*/() xw_LEI") + ["**", "1e309", "0", "(", ")"] + list("%$,[]'\"=<>!~^&|@#:;")
        for _ in range(3000):
            text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 30)))
            try:
                v = bl.evaluate_formula(text, {"x": 2.0, "w": 10.0, "L": 6.0, "EI": 2e4, "E": 2e8, "I": 1e-4})
                self.assertTrue(isinstance(v, float) and math.isfinite(v), text)
            except bl.FormulaError:
                pass

    def test_malformed_registered_formula_gives_bd306_not_a_crash(self):
        key = (bl._REFB, "ss_udl")
        name, units, formulas = bl.REFERENCE_SOURCES[key]
        for bad in ("0 ** -1", "(" * 40 + "w" + ")" * 40, "w" + " * 1" * 120, "1.", "w / 0", "w ** 400"):
            with mock.patch.dict(bl.REFERENCE_SOURCES, {key: (name, units, dict(formulas, v_mid=bad))}):
                r = rep(B("BM06"))                                    # must not raise
                self.assertEqual(where(r, "BD306"), {"cross-check B06_UY_MID"}, bad)
        with mock.patch.dict(bl.FORMULA_VARIABLES, {key: {"w": "W", "L": "L", "EI": "E * I * 0 ** -1"}}):
            r = rep(B("BM06"))
            self.assertEqual(where(r, "BD306"), {f"cross-check {c.result_id}" for c in B("BM06").cross_check})

    def test_no_dynamic_code_introduced(self):
        text = MODULE_FILE.read_text(encoding="utf-8")
        for forbidden in ("eval(", "exec(", "compile(", "__import__", "importlib", "import ast"):
            self.assertNotIn(forbidden, text)


# ---------------------------------------------------------------- separation and coverage
class Separation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        cls.snap_before = snapshot()

    def test_every_43f_code_has_a_test(self):
        codes = set(re.findall(r'"(BF\d{3})"', MODULE_FILE.read_text(encoding="utf-8")))
        self.assertEqual(codes, BF_CODES)
        here = Path(__file__).read_text(encoding="utf-8")
        for c in ("BF101", "BF102", "BF103", "BF104"):
            self.assertIn(f'"{c}"', here)
        # BF201-BF210 are exercised field by field through METADATA_FIELDS above
        self.assertEqual(set(CODE.values()), {f"BF2{n:02d}" for n in range(1, 11)})

    def test_schema_unchanged(self):
        self.assertEqual(hashlib.sha256((HERE.parent / "workbench_analysis_model.py").read_bytes()).hexdigest(),
                         "49399ab7ec03f40457df834d6d27a039bdbf456541504d8bf44952948ea8a4b9")

    def test_zz_no_solver_imports_and_no_protected_writes(self):
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before, set())
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - MODS_BEFORE
                         - {"rev3_dashboard_v27"}, set())     # v27: loaded only by the fallback's tests
        self.assertEqual(self.snap_before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
