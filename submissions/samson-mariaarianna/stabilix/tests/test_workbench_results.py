"""Tests for the nodal displacement result checks (v1, 2026-11-05, written before the code).

workbench_results checks a solver response before anything is displayed:
status OK plus every displacement check -> "Accepted result"; anything else ->
rejected with reasons and no values.  Components are labelled solver X / Y / Z
(REV03_YUP); the bridge axis mapping is unresolved, so "vertical" is never used.
Pure logic: no Qt, no frame_solver_* import.
"""
from __future__ import annotations

import copy
import math
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_results as wr  # noqa: E402

NODES = (1, 2, 3, 5)
FIXED = [True] * 6
FREE = [False] * 6
VALUES = {1: [0.0] * 6,                                        # fully restrained
          2: [0.003, -0.004, 0.0, 0.0001, -0.0002, 0.0003],     # |U| = 5 mm
          3: [-0.0012, 0.0016, 0.0, 0.0, 0.0, 0.0],              # |U| = 2 mm
          5: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]}                     # restrained UY only


def context(**kw):
    c = {"request_id": "req-1", "case_id": "LC1",
         "supports": [{"node": 1, "restraints": list(FIXED)},
                      {"node": 5, "restraints": [False, True, False, False, False, False]}]}
    c.update(kw)
    return c


def response(values=None, **kw):
    values = VALUES if values is None else values
    r = {"protocol": "frame-solver/1", "kind": "response", "request_id": "req-1",
         "status": "OK", "diagnostics": [],
         "results": {"displacements": {
             "order": ["UX", "UY", "UZ", "RX", "RY", "RZ"],
             "units": ["m", "m", "m", "rad", "rad", "rad"],
             "nodes": [{"node": n, "values": list(v)} for n, v in values.items()]}}}
    r.update(kw)
    return r


def evaluate(resp=None, ctx=None, nodes=NODES, source=wr.SOURCE_SOLVER):
    return wr.evaluate(response() if resp is None else resp, context() if ctx is None else ctx,
                       nodes, source)


def disp(r):
    return r["results"]["displacements"]


class Accepted(unittest.TestCase):
    def test_valid_response_is_accepted_with_exact_values(self):
        res = evaluate()
        self.assertTrue(res.accepted, res.reasons)
        self.assertEqual(res.reasons, ())
        self.assertEqual(set(res.values), set(NODES))
        for n, v in VALUES.items():
            self.assertEqual(res.values[n], tuple(v))               # stored unchanged (SI)
        self.assertEqual((res.request_id, res.case_id, res.source), ("req-1", "LC1", "SOLVER"))

    def test_state_text_is_accepted_result_never_verified(self):
        res = evaluate()
        self.assertEqual(wr.state_text(res), "Accepted result")
        self.assertNotIn("verif", wr.summary_text(res).lower())
        self.assertIn("not a structural verification", wr.ACCEPTED_TIP)

    def test_units_array_is_ignored(self):
        r = response()
        disp(r)["units"] = ["mm", "ft", "?", "deg", "x", "y"]       # pending Q2: not relied on
        self.assertTrue(evaluate(r).accepted)
        del disp(r)["units"]
        self.assertTrue(evaluate(r).accepted)

    def test_integer_values_and_ids_accepted(self):
        r = response({1: [0] * 6, 2: [1, 0, 0, 0, 0, 0], 3: [0] * 6, 5: [0] * 6})
        res = evaluate(r)
        self.assertTrue(res.accepted, res.reasons)
        self.assertEqual(res.values[2][0], 1.0)

    def test_warnings_from_ok_response_are_kept(self):
        r = response(diagnostics=[{"code": "FS401", "location": "K",
                                   "message": "ill-conditioned system (solved)"}])
        res = evaluate(r)
        self.assertTrue(res.accepted)
        self.assertEqual(res.warnings, ("FS401 K: ill-conditioned system (solved)",))
        self.assertEqual(wr.state_text(res), "Accepted result (with warnings)")


class Rejected(unittest.TestCase):
    def assertRejected(self, res, fragment):
        self.assertFalse(res.accepted)
        self.assertEqual(res.values, {})                          # nothing to display
        self.assertTrue(any(fragment in r for r in res.reasons), res.reasons)

    def test_status_not_ok(self):
        for status in ("REJECTED", "ERROR"):
            r = response(status=status, results=None,
                         diagnostics=[{"code": "FS302", "location": "model", "message": "singular"}])
            res = evaluate(r)
            self.assertRejected(res, f"status {status}")
            self.assertTrue(any("FS302" in x for x in res.reasons), res.reasons)

    def test_status_missing(self):
        r = response()
        del r["status"]
        self.assertRejected(evaluate(r), "status")

    def test_not_a_response(self):
        self.assertRejected(evaluate("not json object"), "JSON object")
        self.assertRejected(evaluate(response(kind="request")), "kind")
        self.assertRejected(evaluate(response(protocol="frame-solver/2")), "protocol")

    def test_wrong_request_id(self):
        self.assertRejected(evaluate(response(request_id="req-2")), "request_id")

    def test_missing_displacements(self):
        self.assertRejected(evaluate(response(results={})), "displacements")
        self.assertRejected(evaluate(response(results=None)), "results")

    def test_displacements_must_be_an_object(self):
        r = response()
        r["results"]["displacements"] = disp(r)["nodes"]          # bare list (FP302 in the protocol)
        self.assertRejected(evaluate(r), "object")

    def test_order_changed(self):
        for order in (["UY", "UX", "UZ", "RX", "RY", "RZ"], ["UX", "UY", "UZ"], "UXUYUZ"):
            r = response()
            disp(r)["order"] = order
            self.assertRejected(evaluate(r), "order")

    def test_unknown_field(self):
        r = response()
        disp(r)["frame"] = "REV03_YUP"
        self.assertRejected(evaluate(r), "unknown field")

    def test_wrong_value_count(self):
        for n in (5, 7):
            r = response()
            disp(r)["nodes"][1]["values"] = [0.0] * n
            self.assertRejected(evaluate(r), "6 values")

    def test_non_finite_or_non_numeric(self):
        for bad in (math.nan, math.inf, -math.inf, "0.1", None, True):
            r = response()
            disp(r)["nodes"][1]["values"][0] = bad
            self.assertRejected(evaluate(r), "finite number")

    def test_node_id_type(self):
        for bad in (2.0, "2", True, None):
            r = response()
            disp(r)["nodes"][1]["node"] = bad
            self.assertRejected(evaluate(r), "whole number")

    def test_duplicate_missing_extra_nodes(self):
        r = response()
        disp(r)["nodes"].append(copy.deepcopy(disp(r)["nodes"][1]))
        self.assertRejected(evaluate(r), "duplicate")
        r = response()
        del disp(r)["nodes"][2]
        self.assertRejected(evaluate(r), "missing")
        r = response()
        disp(r)["nodes"].append({"node": 99, "values": [0.0] * 6})
        self.assertRejected(evaluate(r), "not in the loaded model")

    def test_node_entry_shape(self):
        r = response()
        disp(r)["nodes"][1] = {"node": 2, "values": [0.0] * 6, "extra": 1}
        self.assertRejected(evaluate(r), "node entry")
        r = response()
        disp(r)["nodes"][1] = [2, [0.0] * 6]
        self.assertRejected(evaluate(r), "node entry")

    def test_non_zero_restrained_component(self):
        r = response()
        disp(r)["nodes"][3]["values"][1] = 1e-12                  # node 5, UY restrained
        self.assertRejected(evaluate(r), "restrained")

    def test_bad_support_context(self):
        for supports in ([{"node": 77, "restraints": FIXED}],
                         [{"node": 1, "restraints": [True] * 5}],
                         [{"node": 1, "restraints": [1, 1, 1, 1, 1, 1]}],
                         [{"node": 1, "restraints": FIXED}, {"node": 1, "restraints": FREE}]):
            self.assertRejected(evaluate(ctx=context(supports=supports)), "support")

    def test_malformed_diagnostics(self):
        self.assertRejected(evaluate(response(diagnostics=[{"code": "X"}])), "diagnostics")

    def test_unknown_source_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            evaluate(source="VERIFIED")


class Derived(unittest.TestCase):
    def test_restrained_from_supports(self):
        res = evaluate()
        self.assertEqual(res.restrained[1], (True,) * 6)
        self.assertEqual(res.restrained[5], (False, True, False, False, False, False))
        self.assertEqual(res.restrained[2], (False,) * 6)          # unsupported node: all free

    def test_magnitude_and_maximum(self):
        res = evaluate()
        self.assertAlmostEqual(res.magnitude[2], 0.005, places=15)
        self.assertAlmostEqual(res.magnitude[3], 0.002, places=15)
        self.assertEqual((res.max_node, res.max_ties), (2, 0))
        self.assertAlmostEqual(res.max_u, 0.005, places=15)
        self.assertEqual(res.rank[2], 1)
        self.assertEqual(res.rank[3], 2)
        self.assertIn("|U|max = 5.000 mm at node 2", wr.summary_text(res))

    def test_ties_choose_lowest_id(self):
        v = dict(VALUES)
        v[3] = list(VALUES[2])                                     # exactly the same |U| as node 2
        res = evaluate(response(v))
        self.assertEqual((res.max_node, res.max_ties), (2, 1))
        self.assertIn("at node 2 (+1 other)", wr.summary_text(res))
        self.assertEqual(res.rank[2], res.rank[3])

    def test_all_zero_means_no_movement(self):
        res = evaluate(response({n: [0.0] * 6 for n in NODES}))
        self.assertTrue(res.accepted)
        self.assertEqual(res.max_u, 0.0)
        self.assertIn("0 (no movement)", wr.summary_text(res))


class Formatting(unittest.TestCase):
    def test_units_and_decimals(self):
        self.assertEqual(wr.fmt_mm(0.0123456), "12.346")
        self.assertEqual(wr.fmt_mm(-0.0419834), "-41.983")
        self.assertEqual(wr.fmt_mrad(0.00120347), "1.2035")
        self.assertEqual(wr.fmt_mrad(-0.0001), "-0.1000")

    def test_never_negative_zero(self):
        for v in (0.0, -0.0):
            self.assertEqual(wr.fmt_mm(v), "0.000")
            self.assertEqual(wr.fmt_mrad(v), "0.0000")

    def test_tiny_non_zero_uses_scientific(self):
        self.assertEqual(wr.fmt_mm(2.1e-8), "2.1e-05")
        self.assertEqual(wr.fmt_mm(-3e-10), "-3.0e-07")
        self.assertEqual(wr.fmt_mrad(4e-11), "4.0e-08")
        self.assertNotEqual(wr.fmt_mm(2.1e-8), "0.000")

    def test_fixed_text(self):
        self.assertEqual(wr.FIXED_TEXT, "0 (fixed)")


class Labels(unittest.TestCase):
    def test_solver_axes_and_no_vertical(self):
        texts = list(wr.COLUMNS) + list(wr.COMPONENT_LABELS.values()) + [
            wr.FRAME_NOTE, wr.ACCEPTED_TIP, wr.DEMO_LABEL, wr.summary_text(evaluate())]
        for axis in ("solver X", "solver Y", "solver Z"):
            self.assertTrue(any(axis in t for t in texts), axis)
        for t in texts:
            self.assertNotIn("vertical", t.lower(), t)
        self.assertEqual(wr.COLUMNS[0], "Node ID")
        self.assertEqual(len(wr.COLUMNS), 8)
        self.assertIn("|U|", wr.COLUMNS[4])
        self.assertIn("REV03_YUP", wr.FRAME_NOTE)
        self.assertIn("unresolved", wr.FRAME_NOTE)

    def test_demo_label_everywhere_for_demo_source(self):
        res = evaluate(source=wr.SOURCE_DEMO)
        self.assertTrue(res.accepted)
        self.assertEqual(wr.DEMO_LABEL, "DEMO DATA — NOT AN ENGINEERING ANALYSIS")
        for text in (wr.state_text(res), wr.summary_text(res)):
            self.assertIn(wr.DEMO_LABEL, text)
        solver = evaluate()
        for text in (wr.state_text(solver), wr.summary_text(solver)):
            self.assertNotIn("DEMO", text)


class Isolation(unittest.TestCase):
    def test_standard_library_only(self):
        src = (DEV / "workbench_results.py").read_text(encoding="utf-8")
        mods = set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M))
        self.assertLessEqual(mods, {"__future__", "math", "dataclasses", "typing"})
        self.assertFalse(any(m.startswith(("frame_solver", "PyQt")) for m in mods))


if __name__ == "__main__":
    unittest.main()
