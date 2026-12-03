"""Beta convention C1 for geometry R1 (2026-11-06): definitions file and solver-axis checks.

Override IDs below are written out independently of the module.  Beta is a conceptual
section-orientation assumption; no material, section or support value is assigned.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_analysis_model as am  # noqa: E402
import workbench_beta_convention as bc  # noqa: E402
import workbench_definitions_file as wdf  # noqa: E402

DEFS = DEV / "definitions" / "sydney_harbour_bridge_R1.definitions.json"
GROUP_BETA = {"ARCH_CHORD": 0, "ARCH_DIAGONAL": 0, "ARCH_WEB": 90, "ARCH_TRANSVERSE": 0, "ARCH_LATERAL": 0,
              "HANGER": 90, "SPANDREL_POST": 90, "DECK_CHORD": 0, "DECK_WEB": 0, "FLOOR_BEAM": 0,
              "DECK_PLAN_BRACE": 0}
DIAG_90 = [513, 594, 655, 736]
DECK_WEB_VERTICALS = [n for n in range(285, 342) if n % 2 == 1] + [n for n in range(370, 427) if n % 2 == 0]
GUARD = [519, 588, 661, 730]
DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for pat in ("*.py", "geometry_revisions/*", "definitions/*", "benchmarks/synthetic/*"):
        for p in DEV.glob(pat):
            out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def setUpModule():
    global BEFORE, DOC, NODES, MEMBERS, V
    BEFORE = snapshot()
    DOC = json.loads(DEFS.read_text(encoding="utf-8"))
    NODES, MEMBERS, _ = bc.r1_geometry()
    V = bc.validate()


class DefinitionsFile(unittest.TestCase):
    def test_regenerates_identically(self):
        self.assertEqual(bc.text(), DEFS.read_text(encoding="utf-8"))
        self.assertEqual(bc.text(), bc.text())
        import io
        from contextlib import redirect_stdout
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(bc.main(["verify"]), 0)
        self.assertIn("members checked: 852", out.getvalue())

    def test_group_beta_values_degrees_and_assumption_provenance(self):
        ga = {g["group"]: g for g in DOC["group_assignments"]}
        self.assertEqual(set(ga), set(GROUP_BETA))
        for g, b in GROUP_BETA.items():
            beta = ga[g]["beta"]
            self.assertEqual((beta["value"], beta["unit"]), (b, "deg"), g)
            p = beta["provenance"]
            self.assertEqual(p["basis"], "assumption")
            self.assertTrue(p["approved_by"])
            self.assertIn("ADR-0011", p["reference"])
            self.assertIn("NOT a verified orientation of the real", p["note"])

    def test_overrides_exact_ids(self):
        ov = {o["member"]: o for o in DOC["member_overrides"]}
        self.assertEqual(len(DECK_WEB_VERTICALS), 58)
        self.assertEqual(sorted(ov), sorted(DIAG_90 + DECK_WEB_VERTICALS))
        for m, o in ov.items():
            self.assertEqual(set(o), {"member", "beta", "note"}, m)       # beta only
            self.assertEqual((o["beta"]["value"], o["beta"]["unit"]), (90.0, "deg"))
            self.assertEqual(o["beta"]["provenance"]["basis"], "assumption")
        for m in DIAG_90:
            self.assertEqual(MEMBERS[m][2], "ARCH_DIAGONAL")
        verticals = sorted(m for m, (i, j, g) in MEMBERS.items() if g == "DECK_WEB"
                           and NODES[i][:2] == NODES[j][:2])
        self.assertEqual(verticals, sorted(DECK_WEB_VERTICALS))         # from geometry, independently
        self.assertTrue(all(NODES[MEMBERS[m][0]][2] != NODES[MEMBERS[m][1]][2] for m in DECK_WEB_VERTICALS))

    def test_nothing_else_assigned(self):
        for m in DOC["materials"]:
            self.assertTrue(all(m[k]["value"] is None for k in ("E", "G", "density")))
        for s in DOC["sections"]:
            self.assertTrue(all(s[k]["value"] is None for k in ("A", "I_strong", "I_weak", "J")))
        for g in DOC["group_assignments"]:
            self.assertIsNone(g["material"])
            self.assertIsNone(g["section"])
            self.assertEqual(g["release_i"] + g["release_j"], ["unknown"] * 12)
        self.assertEqual([(s["node"], s["restraints"]) for s in DOC["supports"]],
                         [(n, ["unknown"] * 6) for n in (204, 232, 262, 290)])
        self.assertEqual((DOC["load_cases"], DOC["loads"]), ([], []))
        self.assertIn(bc.r1_geometry()[2], DOC["geometry_source"])

    def test_write_never_overwrites_a_different_file(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "d.json"
            bc.write(p)
            self.assertEqual(p.read_bytes(), DEFS.read_bytes())
            bc.write(p)                                                   # identical: no-op
            p.write_text("{}", encoding="utf-8")
            with self.assertRaises(bc.ConventionError):
                bc.write(p)
            self.assertEqual(p.read_text(encoding="utf-8"), "{}")

    def test_loader_rejects_overrides_on_retired_or_unknown_members(self):
        import math
        ref = am.GeometryRef(frozenset(NODES), {m: (i, j, math.dist(NODES[i], NODES[j]))
                                                for m, (i, j, _) in MEMBERS.items()})
        groups = {m: g for m, (_, _, g) in MEMBERS.items()}
        for bad in (511, 9999):                                           # 511 retired in R1
            doc = copy.deepcopy(DOC)
            doc["member_overrides"][0]["member"] = bad
            with self.assertRaises(wdf.DefinitionsFileError):
                wdf.load_text(json.dumps(doc), ref, groups)


class SolverAxes(unittest.TestCase):
    def test_all_852_members_match_c1(self):
        self.assertTrue(V.ok, V.problems[:5])
        self.assertEqual(V.members_checked, 852)
        self.assertEqual(sum(sum(c.values()) for c in V.by_group.values()), 852)
        self.assertTrue(all(set(c) == {"ok"} for c in V.by_group.values()))

    def test_definitions_status(self):
        self.assertEqual(V.report_status, am.INCOMPLETE)
        self.assertNotIn("AM603", V.report_codes)                        # beta known everywhere
        self.assertEqual(V.report_codes["AM606"], 4)                     # supports still unknown
        self.assertIn("AM601", V.report_codes)                           # materials unknown
        self.assertIn("AM602", V.report_codes)                           # sections unknown

    def test_beta_counts_and_reference_switch(self):
        b, r = V.beta_counts, V.references
        self.assertEqual(b[("ARCH_DIAGONAL", 90.0)], 4)
        self.assertEqual(b[("DECK_WEB", 90.0)], 58)
        self.assertEqual(b[("ARCH_WEB", 90.0)], 58)                      # includes 853-864
        self.assertEqual(b[("HANGER", 90.0)], 46)
        self.assertEqual(b[("SPANDREL_POST", 90.0)], 12)
        self.assertEqual(sum(n for (g, ref), n in r.items() if ref == "Z"), 178)
        self.assertEqual(r[("ARCH_DIAGONAL", "Z")], 4)

    def test_r1_members_follow_the_arch_web_rule(self):
        for m in range(853, 865):
            i, j, g = MEMBERS[m]
            self.assertEqual(g, "ARCH_WEB")
            ax, probs = bc.check_member(m, NODES[i], NODES[j], g, 90.0)
            self.assertEqual(probs, [])
            self.assertEqual(ax.reference, "Z")

    def test_the_check_detects_wrong_beta(self):
        cases = [(853, 0.0), (520, 0.0), (513, 0.0), (285, 0.0), (521, 0.0), (512, 0.0),   # need 90
                 (457, 90.0), (519, 90.0), (286, 90.0), (1, 90.0), (141, 90.0),            # need 0
                 (427, 90.0), (427, 45.0)]
        for m, beta in cases:
            i, j, g = MEMBERS[m]
            _, probs = bc.check_member(m, NODES[i], NODES[j], g, beta)
            self.assertTrue(probs, (m, g, beta))
        for m, beta in ((853, -90.0), (513, 270.0)):                     # same plane, other sign
            i, j, g = MEMBERS[m]
            self.assertEqual(bc.check_member(m, NODES[i], NODES[j], g, beta)[1], [])

    def test_guard_members(self):
        self.assertEqual(sorted(m for m, *_ in V.guard), GUARD)
        for m, xz, ref in V.guard:
            self.assertEqual(ref, "Y")
            self.assertAlmostEqual(xz, 0.9490, 4)
            self.assertLess(xz, 0.95)

    def test_guard_fires_if_geometry_flips_a_member(self):
        nodes = dict(NODES)
        i, j, _ = MEMBERS[519]                                            # 206 -> 236
        x0 = nodes[i][0]
        nodes[j] = (x0 + 5.0,) + nodes[j][1:]                             # steeper: |x.Z| > 0.95
        with mock.patch.object(bc, "r1_geometry", return_value=(nodes, MEMBERS, "x")):
            v = bc.validate()
        self.assertFalse(v.ok)
        self.assertTrue(any(p.startswith("GUARD member 519") for p in v.problems), v.problems[:5])


class Isolation(unittest.TestCase):
    def test_imports(self):
        tree = ast.parse((DEV / "workbench_beta_convention.py").read_text(encoding="utf-8"))
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertLessEqual({m for m in mods if m.startswith("frame_solver")}, {"frame_solver_axes"})
        self.assertNotIn("workbench_analysis_runner", mods)
        gui = (DEV / "bridge_workbench.py").read_text(encoding="utf-8")
        self.assertNotIn("workbench_beta_convention", gui)

    def test_runner_rejects_without_solving(self):
        import frame_solver_model as fsm
        import frame_solver_solve as fss
        import workbench_analysis_runner as war
        geo = war.load_geometry_file(bc.R1_GEOMETRY)
        with mock.patch.object(fsm, "from_definitions") as fd, mock.patch.object(fss, "solve_static") as ss:
            doc = war.run(DEFS, geo, "SW")
        fd.assert_not_called()
        ss.assert_not_called()
        self.assertEqual(doc["status"], "REJECTED")
        self.assertIn("RN101", {d["code"] for d in doc["diagnostics"]})
        self.assertNotIn("AM603", {d["code"] for d in doc["diagnostics"]})

    def test_zz_no_writes(self):
        self.assertEqual(snapshot(), BEFORE)


if __name__ == "__main__":
    unittest.main()
