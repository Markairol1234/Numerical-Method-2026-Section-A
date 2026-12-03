"""Support assumption SA1 on geometry R1 with beta convention C1 (2026-11-06).

SA1 is an approved conceptual modelling assumption (symmetric spherical pins), not a
verified representation of the real bearings.  No analysis is run.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_analysis_model as am  # noqa: E402
import workbench_beta_convention as bc  # noqa: E402
import workbench_frame_conversion as wfc  # noqa: E402
import workbench_support_assumption as sa  # noqa: E402

SA1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1.definitions.json"
C1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1.definitions.json"
NODES = [204, 232, 262, 290]
SA1 = ["restrained", "restrained", "restrained", "free", "free", "free"]
COORDS = {204: (0.0, -18.62, 16.0), 232: (503.0, -18.62, 16.0), 262: (0.0, 18.62, 16.0), 290: (503.0, 18.62, 16.0)}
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
    global BEFORE, DOC, V
    BEFORE = snapshot()
    DOC = json.loads(SA1_FILE.read_text(encoding="utf-8"))
    V = sa.validate()


class Generation(unittest.TestCase):
    def test_deterministic_and_matches_file(self):
        self.assertEqual(sa.text(), sa.text())
        self.assertEqual(sa.text(), SA1_FILE.read_text(encoding="utf-8"))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(sa.main(["verify"]), 0)
        self.assertIn("rigid-body rank 6/6", out.getvalue())

    def test_write_never_overwrites_a_different_file(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "d.json"
            sa.write(p)
            self.assertEqual(p.read_bytes(), SA1_FILE.read_bytes())
            sa.write(p)
            p.write_text("{}", encoding="utf-8")
            with self.assertRaises(sa.SupportError):
                sa.write(p)
            self.assertEqual(p.read_text(encoding="utf-8"), "{}")

    def test_generator_refuses_if_manifest_supports_differ(self):
        with mock.patch.object(sa, "manifest_supports", return_value=[204, 232, 262]):
            with self.assertRaises(sa.SupportError):
                sa.definitions()

    def test_c1_preserved_and_c1_stage_file_unchanged(self):
        c1 = bc.definitions()
        self.assertEqual(DOC["group_assignments"], c1["group_assignments"])
        self.assertEqual(DOC["member_overrides"], c1["member_overrides"])
        self.assertEqual(bc.text(), C1_FILE.read_text(encoding="utf-8"))
        self.assertTrue(V.beta_ok)


class Supports(unittest.TestCase):
    def test_four_nodes_six_dofs(self):
        self.assertEqual([s["node"] for s in DOC["supports"]], NODES)
        for s in DOC["supports"]:
            self.assertEqual(s["restraints"], SA1, s["node"])
            for k, dof in enumerate(am.DOF_NAMES):
                self.assertEqual(s["restraints"][k], "restrained" if dof in ("UX", "UY", "UZ") else "free")
        self.assertEqual(V.supports, {n: tuple(SA1) for n in NODES})

    def test_provenance_and_labels(self):
        for s in DOC["supports"]:
            p = s["provenance"]
            self.assertEqual(p["basis"], "assumption")
            self.assertIn("project owner", p["approved_by"])
            self.assertEqual(p["reference"], "ADR-0012_SUPPORT_ASSUMPTION_SA1")
            self.assertIn("NOT a verified representation of the real", p["note"])
        for text in ("thermal expansion", "foundation", "O3", "O5", "O1", "Deck end nodes unsupported"):
            self.assertIn(text, DOC["description"])

    def test_deck_end_nodes_unsupported(self):
        deck_ends = {1, 29, 30, 58, 59, 87, 88, 116, 117, 145, 146, 174, 175, 203}
        self.assertFalse(deck_ends & {s["node"] for s in DOC["supports"]})

    def test_nothing_else_assigned(self):
        self.assertTrue(all(m[k]["value"] is None for m in DOC["materials"] for k in ("E", "G", "density")))
        self.assertTrue(all(s[k]["value"] is None for s in DOC["sections"] for k in ("A", "I_strong", "I_weak", "J")))
        self.assertTrue(all(g["material"] is None and g["section"] is None for g in DOC["group_assignments"]))
        self.assertTrue(all(g["release_i"] + g["release_j"] == ["unknown"] * 12 for g in DOC["group_assignments"]))
        self.assertEqual((DOC["load_cases"], DOC["loads"]), ([], []))

    def test_status_incomplete(self):
        self.assertTrue(V.ok, V.problems)
        self.assertEqual(V.report_status, am.INCOMPLETE)
        for code in ("AM601", "AM602", "AM604", "AM608"):
            self.assertIn(code, V.report_codes)
        for code in ("AM603", "AM606", "AM607"):
            self.assertNotIn(code, V.report_codes)


class Conversion(unittest.TestCase):
    def test_all_four_nodes(self):
        for n in NODES:
            xyz, flags = V.solver[n]
            x, y, z = COORDS[n]
            self.assertEqual(xyz, (x, z, -y))
            self.assertEqual(flags, (True, True, True, False, False, False))

    def test_each_dof_maps_to_the_right_solver_dof(self):
        # bridge UX UY UZ RX RY RZ -> solver UX UY UZ RX RY RZ: UY<->UZ and RY<->RZ swap
        expected_solver_index = {0: 0, 1: 2, 2: 1, 3: 3, 4: 5, 5: 4}
        for k in range(6):
            flags = tuple(i == k for i in range(6))
            s = wfc.restraints_to_solver(flags)
            self.assertEqual(s.index(True), expected_solver_index[k], am.DOF_NAMES[k])
            self.assertEqual(s, sa.to_solver_by_hand(flags))
            self.assertEqual(wfc.restraints_to_bridge(s), flags)

    def test_rigid_body_rank(self):
        c = COORDS
        self.assertEqual(V.rigid_body_rank, 6)
        only = lambda f: {n: f for n in NODES}  # noqa: E731
        self.assertEqual(sa.rigid_body_rank(only((False, False, True, False, False, False)), c), 3)  # UZ only
        self.assertEqual(sa.rigid_body_rank(only((True, False, True, False, False, False)), c), 5)   # no UY
        o7 = {204: (True, True, True, False, False, False), 262: (True, False, True, False, False, False),
              232: (False, False, True, False, False, False)}
        self.assertEqual(sa.rigid_body_rank(o7, c), 6)                    # minimal determinate set
        self.assertEqual(sa.rigid_body_rank({204: (True,) * 6}, c), 6)   # one fixed node


class Rejection(unittest.TestCase):
    def bad(self, mutate, fragment):
        doc = copy.deepcopy(DOC)
        mutate(doc)
        v = sa.validate_document(doc)
        self.assertFalse(v.ok)
        self.assertTrue(any(fragment in p for p in v.problems), v.problems)

    def test_wrong_node_ids(self):
        self.bad(lambda d: d["supports"][0].update(node=205), "R1 manifest nodes")
        self.bad(lambda d: d["supports"][0].update(node=999), "R1 manifest nodes")
        self.bad(lambda d: d["supports"].pop(), "R1 manifest nodes")
        self.bad(lambda d: d["supports"].append(dict(d["supports"][0], node=30)), "R1 manifest nodes")
        self.bad(lambda d: d["supports"].append(copy.deepcopy(d["supports"][0])), "R1 manifest nodes")

    def test_wrong_restraints(self):
        for k in range(6):                                                # flip each DOF in turn
            def m(d, k=k):
                r = d["supports"][1]["restraints"]
                r[k] = "free" if r[k] == "restrained" else "restrained"
            self.bad(m, "differ from SA1")
        self.bad(lambda d: d["supports"][2].update(restraints=["unknown"] * 6), "differ from SA1")
        self.bad(lambda d: d["supports"][2].update(restraints=["restrained"] * 5), "differ from SA1")
        self.bad(lambda d: d["supports"][3]["restraints"].__setitem__(0, "fixed"), "differ from SA1")

    def test_wrong_provenance(self):
        self.bad(lambda d: d["supports"][0].update(provenance=None), "approved assumption")
        self.bad(lambda d: d["supports"][0]["provenance"].pop("approved_by"), "approved assumption")
        self.bad(lambda d: d["supports"][0]["provenance"].update(reference="other"), "approved assumption")


class Runner(unittest.TestCase):
    def test_rejected_before_the_solver(self):
        import frame_solver_model as fsm
        import frame_solver_solve as fss
        import workbench_analysis_runner as war
        geo = war.load_geometry_file(bc.R1_GEOMETRY)
        with mock.patch.object(fsm, "from_definitions") as fd, mock.patch.object(fss, "solve_static") as ss:
            doc = war.run(SA1_FILE, geo, "SW")
        fd.assert_not_called()
        ss.assert_not_called()
        self.assertEqual(doc["status"], "REJECTED")
        self.assertIsNone(doc["results"])
        codes = {d["code"] for d in doc["diagnostics"]}
        self.assertIn("RN101", codes)
        self.assertTrue({"AM601", "AM602", "AM604", "AM608"} <= codes)
        self.assertFalse({"AM603", "AM606", "AM607"} & codes)


class ZZNoWrites(unittest.TestCase):
    def test_sources_and_protected_unchanged(self):
        self.assertEqual(snapshot(), BEFORE)
        gui = (DEV / "bridge_workbench.py").read_text(encoding="utf-8")
        self.assertNotIn("workbench_support_assumption", gui)


if __name__ == "__main__":
    unittest.main()
