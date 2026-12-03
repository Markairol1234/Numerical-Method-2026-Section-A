"""Material assumption MA1 (nominal steel) on R1 + C1 + SA1 (2026-11-07).

MA1 is an approved conceptual modelling assumption (nominal steel, ASI Table T2.2), not
verified properties of the real bridge steel.  No sections, loads or analysis.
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
import workbench_support_assumption as sa  # noqa: E402

MA1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1.definitions.json"
SA1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1.definitions.json"
C1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1.definitions.json"
GROUPS = ["ARCH_CHORD", "ARCH_DIAGONAL", "ARCH_LATERAL", "ARCH_TRANSVERSE", "ARCH_WEB", "DECK_CHORD",
          "DECK_PLAN_BRACE", "DECK_WEB", "FLOOR_BEAM", "HANGER", "SPANDREL_POST"]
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
    global BEFORE, DOC, SA1, V
    BEFORE = snapshot()
    DOC = json.loads(MA1_FILE.read_text(encoding="utf-8"))
    SA1 = json.loads(SA1_FILE.read_text(encoding="utf-8"))
    V = ma.validate()


class Generation(unittest.TestCase):
    def test_deterministic_and_matches_file(self):
        self.assertEqual(ma.text(), ma.text())
        self.assertEqual(ma.text(), MA1_FILE.read_text(encoding="utf-8"))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(ma.main(["verify"]), 0)
        self.assertIn("STEEL_NOMINAL': 852", out.getvalue())

    def test_write_never_overwrites_a_different_file(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "d.json"
            ma.write(p)
            self.assertEqual(p.read_bytes(), MA1_FILE.read_bytes())
            ma.write(p)
            p.write_text("{}", encoding="utf-8")
            with self.assertRaises(ma.MaterialError):
                ma.write(p)
            self.assertEqual(p.read_text(encoding="utf-8"), "{}")

    def test_refuses_a_changed_sa1_input(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "sa1.json"
            shutil.copy(SA1_FILE, p)
            p.write_text(p.read_text(encoding="utf-8").replace('"restrained"', '"free"', 1), encoding="utf-8")
            with mock.patch.object(ma, "IN_PATH", p):
                with self.assertRaises(ma.MaterialError):
                    ma.definitions()

    def test_earlier_stage_files_unchanged(self):
        self.assertEqual(sa.text(), SA1_FILE.read_text(encoding="utf-8"))
        self.assertEqual(bc.text(), C1_FILE.read_text(encoding="utf-8"))


class Material(unittest.TestCase):
    def test_values_units_and_nu(self):
        self.assertEqual(len(DOC["materials"]), 1)
        m = DOC["materials"][0]
        self.assertEqual(m["id"], "STEEL_NOMINAL")
        self.assertEqual((m["E"]["value"], m["E"]["unit"]), (200, "GPa"))
        self.assertEqual((m["G"]["value"], m["G"]["unit"]), (80, "GPa"))
        self.assertEqual((m["density"]["value"], m["density"]["unit"]), (7850, "kg/m3"))
        E = m["E"]["value"] * am.UNITS["stress"][m["E"]["unit"]]
        G = m["G"]["value"] * am.UNITS["stress"][m["G"]["unit"]]
        self.assertEqual((E, G), (200e9, 80e9))
        self.assertEqual(E / (2 * G) - 1, 0.25)

    def test_provenance(self):
        for key in ("E", "G", "density"):
            p = DOC["materials"][0][key]["provenance"]
            self.assertEqual(p["basis"], "assumption")
            self.assertIn("project owner", p["approved_by"])
            self.assertEqual(p["reference"], "ADR-0013_MATERIAL_ASSUMPTION_MA1")
            self.assertIn("Table T2.2", p["source"])
            self.assertIn("Australian Steel Institute", p["source"])
            self.assertIn("AS 4100 clause itself was not independently verified", p["source"])
            self.assertIn("NOT a verified property of the actual Sydney Harbour Bridge", p["note"])
        self.assertIn("Poisson's ratio 0.25", DOC["description"])
        self.assertIn("self-weight is not activated", DOC["description"])

    def test_all_groups_assigned_and_members(self):
        ga = {g["group"]: g for g in DOC["group_assignments"]}
        self.assertEqual(sorted(ga), GROUPS)
        for g in GROUPS:
            self.assertEqual(ga[g]["material"], "STEEL_NOMINAL")
            self.assertIsNone(ga[g]["section"])
            self.assertEqual(ga[g]["release_i"] + ga[g]["release_j"], ["unknown"] * 12)
            self.assertEqual(ga[g]["provenance"]["basis"], "assumption")
            self.assertEqual(ga[g]["provenance"]["reference"], "ADR-0013_MATERIAL_ASSUMPTION_MA1")
        self.assertEqual(V.member_materials, {"STEEL_NOMINAL": 852})

    def test_status_incomplete(self):
        self.assertTrue(V.ok, V.problems)
        self.assertEqual(V.report_status, am.INCOMPLETE)
        for code in ("AM602", "AM604", "AM608"):
            self.assertIn(code, V.report_codes)
        for code in ("AM501", "AM601", "AM603", "AM606", "AM607", "AM203", "AM204"):
            self.assertNotIn(code, V.report_codes)
        self.assertEqual((DOC["load_cases"], DOC["loads"]), ([], []))
        self.assertTrue(all(s[k]["value"] is None for s in DOC["sections"] for k in ("A", "I_strong", "I_weak", "J")))


class Preservation(unittest.TestCase):
    def test_c1_and_sa1_preserved(self):
        self.assertEqual(DOC["supports"], SA1["supports"])
        self.assertEqual(DOC["member_overrides"], SA1["member_overrides"])
        self.assertEqual([g["beta"] for g in DOC["group_assignments"]], [g["beta"] for g in SA1["group_assignments"]])
        b = bc.validate(MA1_FILE)
        self.assertTrue(b.ok)
        self.assertEqual(b.members_checked, 852)
        for k in ("format", "schema_version", "frame", "geometry_source", "sections", "load_cases", "loads"):
            self.assertEqual(DOC[k], SA1[k], k)


class InvalidInput(unittest.TestCase):
    def bad(self, mutate, fragment):
        doc = copy.deepcopy(DOC)
        mutate(doc)
        v = ma.validate_document(doc)
        self.assertFalse(v.ok)
        self.assertTrue(any(fragment in p for p in v.problems), v.problems)

    def mat(self, key, **kw):
        return lambda d: d["materials"][0][key].update(**kw)

    def test_unit_mixups(self):
        self.bad(self.mat("E", unit="MPa"), "unit 'MPa' must be exactly 'GPa'")
        self.bad(self.mat("E", unit="MPa"), "implied Poisson's ratio")          # 200 MPa vs 80 GPa
        self.bad(self.mat("G", unit="MPa"), "implied Poisson's ratio")
        self.bad(self.mat("E", value=200000, unit="MPa"), "must be exactly 'GPa'")  # equivalent but not approved
        self.bad(self.mat("density", value=7.85, unit="t/m3"), "must be exactly 'kg/m3'")
        self.bad(self.mat("density", unit="kg/m^3"), "must be exactly 'kg/m3'")

    def test_wrong_values(self):
        self.bad(self.mat("E", value=210), "approved value is 200")
        self.bad(self.mat("G", value=76.923), "implied Poisson's ratio")
        self.bad(self.mat("G", value=81), "approved value is 80")
        self.bad(self.mat("density", value=7800), "approved value is 7850")
        self.bad(self.mat("E", value="200"), "is not a number")
        self.bad(self.mat("E", value=True), "is not a number")
        self.bad(self.mat("E", value=None), "is not a number")

    def test_wrong_material_records(self):
        self.bad(lambda d: d["materials"][0].update(id="STEEL"), "STEEL_NOMINAL")
        self.bad(lambda d: d["materials"].append(copy.deepcopy(d["materials"][0])), "exactly one material")
        self.bad(lambda d: d["materials"][0].pop("G"), "G missing")
        self.bad(lambda d: d["materials"][0]["E"]["provenance"].pop("approved_by"), "provenance")
        self.bad(lambda d: d["materials"][0]["E"]["provenance"].update(source="AS 4100 cl 2.2.4"), "provenance")

    def test_wrong_assignments(self):
        self.bad(lambda d: d["group_assignments"][3].update(material=None), "expected STEEL_NOMINAL")
        self.bad(lambda d: d["group_assignments"][3].update(provenance=None), "assignment provenance")
        self.bad(lambda d: d["group_assignments"][3].update(section="SECTION_ARCH_WEB"), "section must not")
        self.bad(lambda d: d["member_overrides"][0].update(material="STEEL_NOMINAL"), "must not set material")
        self.bad(lambda d: d["group_assignments"].pop(), "all 11")

    def test_earlier_stages_and_scope_protected(self):
        self.bad(lambda d: d["supports"][0]["restraints"].__setitem__(3, "restrained"), "SA1 supports changed")
        self.bad(lambda d: d["member_overrides"][0]["beta"].update(value=0.0), "differs from the SA1 stage")
        self.bad(lambda d: d["group_assignments"][0]["beta"].update(value=45.0), "differs from the SA1 stage")
        self.bad(lambda d: d.update(load_cases=[{"id": "SW", "provenance": None}]), "no load case or load")
        self.bad(lambda d: d.update(loads=[{"id": "SW-1"}]), "no load case or load")


class Runner(unittest.TestCase):
    def test_rejected_before_the_solver(self):
        import frame_solver_model as fsm
        import frame_solver_solve as fss
        import workbench_analysis_runner as war
        geo = war.load_geometry_file(bc.R1_GEOMETRY)
        with mock.patch.object(fsm, "from_definitions") as fd, mock.patch.object(fss, "solve_static") as ss:
            doc = war.run(MA1_FILE, geo, "SW")
        fd.assert_not_called()
        ss.assert_not_called()
        self.assertEqual(doc["status"], "REJECTED")
        self.assertIsNone(doc["results"])
        self.assertEqual(doc["self_weight"], [])
        codes = {d["code"] for d in doc["diagnostics"]}
        self.assertIn("RN101", codes)
        self.assertTrue({"AM602", "AM604", "AM608"} <= codes)
        self.assertFalse({"AM601", "AM603", "AM606"} & codes)


class ZZNoWrites(unittest.TestCase):
    def test_sources_and_protected_unchanged(self):
        self.assertEqual(snapshot(), BEFORE)
        self.assertNotIn("workbench_material_assumption", (DEV / "bridge_workbench.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
