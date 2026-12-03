"""Release assumption RJ1 (all member ends rigid) on R1 + C1 + SA1 + MA1 + SC1 (2026-11-07).

RJ1 is an approved provisional modelling assumption; rigid connections are not verified
connection details of the real bridge.  No loads, no analysis.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import shutil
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
import workbench_material_assumption as ma  # noqa: E402
import workbench_release_assumption as rj  # noqa: E402
import workbench_section_assumption as sc  # noqa: E402
import workbench_support_assumption as sa  # noqa: E402

RJ1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1.definitions.json"
SC1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1.definitions.json"
EARLIER = {"C1": (bc, DEV / "definitions" / "sydney_harbour_bridge_R1.definitions.json"),
           "SA1": (sa, DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1.definitions.json"),
           "MA1": (ma, DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1.definitions.json"),
           "SC1": (sc, SC1_FILE)}
CONNECTED_6 = ["connected"] * 6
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
    global BEFORE, DOC, SC1, V
    BEFORE = snapshot()
    DOC = json.loads(RJ1_FILE.read_text(encoding="utf-8"))
    SC1 = json.loads(SC1_FILE.read_text(encoding="utf-8"))
    V = rj.validate()


class ReleaseStates(unittest.TestCase):
    def test_all_groups_all_components_connected(self):
        self.assertEqual(len(DOC["group_assignments"]), 11)
        for g in DOC["group_assignments"]:
            self.assertEqual(g["release_i"], CONNECTED_6, g["group"])
            self.assertEqual(g["release_j"], CONNECTED_6, g["group"])

    def test_all_852_members_connected_both_ends(self):
        self.assertTrue(V.ok, V.problems)
        self.assertEqual(dict(V.member_releases), {(tuple(CONNECTED_6), tuple(CONNECTED_6)): 852})
        for k, name in enumerate(am.END_FORCE_NAMES):                      # N, Vy, Vz, T, My, Mz
            self.assertEqual(name, ("N", "Vy", "Vz", "T", "My", "Mz")[k])

    def test_no_member_release_overrides(self):
        self.assertFalse(any("release_i" in o or "release_j" in o for o in DOC["member_overrides"]))

    def test_maps_to_no_solver_release(self):
        # frame_solver_model converts 'released' -> True; all-connected gives no released flag (no FS111)
        self.assertFalse(any(s == am.RELEASED for g in DOC["group_assignments"] for s in g["release_i"] + g["release_j"]))

    def test_status_only_loads_missing(self):
        self.assertEqual(V.report_status, am.INCOMPLETE)
        self.assertEqual(set(V.report_codes), {"AM608"})


class Provenance(unittest.TestCase):
    def test_assignment_provenance(self):
        for g in DOC["group_assignments"]:
            p = g["provenance"]
            self.assertEqual(p["basis"], "assumption")
            self.assertIn("project owner", p["approved_by"])
            self.assertEqual(p["reference"], "ADR-0015_RELEASE_ASSUMPTION_RJ1")
            self.assertIn("NOT verified connection details of the actual bridge", p["note"])
            self.assertIn("MA1", p["source"])
            self.assertIn("SC1", p["source"])

    def test_limitations_recorded(self):
        for text in ("Rigid connections are NOT verified", "artificial bending", "no transverse sway bracing",
                     "FS111", "provisional"):
            self.assertIn(text, DOC["description"])


class Preservation(unittest.TestCase):
    def test_previous_stages_unchanged_in_content(self):
        for key in ("sections", "materials", "supports", "member_overrides", "load_cases", "loads", "geometry_source",
                    "frame", "format", "schema_version"):
            self.assertEqual(DOC[key], SC1[key], key)
        for a, b in zip(DOC["group_assignments"], SC1["group_assignments"]):
            for key in ("group", "material", "section", "beta", "note"):
                self.assertEqual(a[key], b[key], (a["group"], key))
        self.assertEqual(sum(1 for o in DOC["member_overrides"] if "section" in o), 140)
        self.assertEqual(sum(1 for o in DOC["member_overrides"] if "beta" in o), 62)

    def test_c1_still_valid(self):
        b = bc.validate(RJ1_FILE)
        self.assertTrue(b.ok)
        self.assertEqual(b.members_checked, 852)

    def test_earlier_stage_files_regenerate_identically(self):
        for name, (mod, path) in EARLIER.items():
            self.assertEqual(mod.text(), path.read_text(encoding="utf-8"), name)


class Generation(unittest.TestCase):
    def test_deterministic_and_matches_file(self):
        self.assertEqual(rj.text(), rj.text())
        self.assertEqual(rj.text(), RJ1_FILE.read_text(encoding="utf-8"))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(rj.main(["verify"]), 0)
        self.assertIn("all connected", out.getvalue())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(rj.main(["bogus"]), 2)

    def test_write_never_overwrites_a_different_file(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "d.json"
            rj.write(p)
            self.assertEqual(p.read_bytes(), RJ1_FILE.read_bytes())
            rj.write(p)
            p.write_text("{}", encoding="utf-8")
            with self.assertRaises(rj.ReleaseError):
                rj.write(p)
            self.assertEqual(p.read_text(encoding="utf-8"), "{}")

    def test_refuses_a_changed_sc1_input(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "sc1.json"
            shutil.copy(SC1_FILE, p)
            p.write_text(p.read_text(encoding="utf-8").replace('"unit": "m2"', '"unit": "mm2"', 1), encoding="utf-8")
            with mock.patch.object(rj, "IN_PATH", p):
                with self.assertRaises(rj.ReleaseError):
                    rj.definitions()


class InvalidInput(unittest.TestCase):
    def bad(self, mutate, fragment):
        doc = copy.deepcopy(DOC)
        mutate(doc)
        v = rj.validate_document(doc)
        self.assertFalse(v.ok)
        self.assertTrue(any(fragment in p for p in v.problems), v.problems)

    def test_each_component_released_or_unknown(self):
        for end in ("release_i", "release_j"):
            for k in range(6):
                for state in ("released", "unknown", "fixed"):
                    def m(d, end=end, k=k, state=state):
                        d["group_assignments"][k % 11][end][k] = state
                    self.bad(m, "must be six 'connected'")
        self.bad(lambda d: d["group_assignments"][0].update(release_i=CONNECTED_6[:5]), "must be six 'connected'")

    def test_member_release_override(self):
        def add(d):
            next(o for o in d["member_overrides"] if o["member"] == 29)["release_j"] = \
                ["connected"] * 4 + ["released", "released"]
        self.bad(add, "member-specific release overrides")

    def test_provenance(self):
        self.bad(lambda d: d["group_assignments"][0].update(provenance=None), "assignment provenance")
        self.bad(lambda d: d["group_assignments"][0]["provenance"].pop("approved_by"), "assignment provenance")

    def test_earlier_stages_protected(self):
        self.bad(lambda d: d["sections"][0]["A"].update(value=1.0), "SC1 sections changed")
        self.bad(lambda d: d["materials"][0]["G"].update(value=81), "MA1 materials changed")
        self.bad(lambda d: d["supports"][2]["restraints"].__setitem__(0, "free"), "SA1 supports changed")
        self.bad(lambda d: d["member_overrides"].pop(), "member overrides changed")
        self.bad(lambda d: d["group_assignments"][0].update(section="SC_HANGER"), "differs from the SC1 stage")
        self.bad(lambda d: d["group_assignments"][0]["beta"].update(value=45.0), "differs from the SC1 stage")
        self.bad(lambda d: d.update(load_cases=[{"id": "SW", "provenance": None}]), "no load case or load")


class Runner(unittest.TestCase):
    def test_rejected_before_the_solver(self):
        import frame_solver_model as fsm
        import frame_solver_solve as fss
        import workbench_analysis_runner as war
        geo = war.load_geometry_file(bc.R1_GEOMETRY)
        with mock.patch.object(fsm, "from_definitions") as fd, mock.patch.object(fss, "solve_static") as ss:
            doc = war.run(RJ1_FILE, geo, "SW")
        fd.assert_not_called()
        ss.assert_not_called()
        self.assertEqual(doc["status"], "REJECTED")
        self.assertIsNone(doc["results"])
        self.assertEqual(doc["self_weight"], [])
        codes = {d["code"] for d in doc["diagnostics"]}
        self.assertIn("RN101", codes)
        self.assertIn("AM608", codes)
        self.assertFalse({"AM601", "AM602", "AM603", "AM604", "AM606"} & codes)


class ZZNoWrites(unittest.TestCase):
    def test_sources_and_protected_unchanged(self):
        self.assertEqual(snapshot(), BEFORE)
        self.assertNotIn("workbench_release_assumption", (DEV / "bridge_workbench.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
