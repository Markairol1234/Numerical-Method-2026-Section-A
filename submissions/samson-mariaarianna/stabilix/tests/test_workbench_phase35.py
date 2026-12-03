"""Phase 3.5 tests: read-only Model Readiness Assessment.

Status rules are tested with synthetic facts and temporary source folders;
the real bridge source files are only read (UI tests audit a temp copy)."""
from __future__ import annotations

import itertools
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402
import workbench_readiness as R  # noqa: E402
import workbench_source_audit as A  # noqa: E402
from workbench_inspect import Finding, ModelInspector  # noqa: E402

NODES = [(1, 0.0, 0.0, 0.0), (2, 10.0, 0.0, 0.0), (3, 10.0, 5.0, 0.0)]
MEMBERS = [(1, 1, 2, "CHORD", "UNASSIGNED", "UNASSIGNED"), (2, 2, 3, "WEB", "UNASSIGNED", "UNASSIGNED")]
NODES_CSV = "node_id,x_m,y_m,z_m\n1,0.0,0.0,0.0\n2,10.0,0.0,0.0\n3,10.0,5.0,0.0\n"
MEMBERS_CSV = ("member_id,start_node,end_node,group,section_id,material_id\n"
               "1,1,2,CHORD,UNASSIGNED,UNASSIGNED\n2,2,3,WEB,UNASSIGNED,UNASSIGNED\n")


def clean_audit(tmp: Path, change_after=False, drop_members=False):
    (tmp / "nodes.csv").write_text(NODES_CSV, encoding="utf-8")
    (tmp / "members.csv").write_text(MEMBERS_CSV, encoding="utf-8")
    (tmp / "model_metadata.json").write_text('{"units": "m"}', encoding="utf-8")
    import hashlib
    hashes = {n: hashlib.sha256((tmp / n).read_bytes()).hexdigest()
              for n in ("nodes.csv", "members.csv", "model_metadata.json")}
    if change_after:
        (tmp / "nodes.csv").write_text(NODES_CSV + "4,1,1,1\n", encoding="utf-8")
    if drop_members:
        (tmp / "members.csv").unlink()
    loaded_n = {n[0]: n[1:] for n in NODES}
    loaded_m = {m[0]: (m[1], m[2], m[3], m[4], m[5]) for m in MEMBERS}
    return A.audit_source(tmp, loaded_n, loaded_m, hashes)


def facts(**kw):
    ins = ModelInspector(NODES, MEMBERS, "m", "test")
    base = dict(name="Test", source="tmp", node_count=3, member_count=2, groups=["CHORD", "WEB"],
                sections=["UNASSIGNED", "UNASSIGNED"], materials=["UNASSIGNED", "UNASSIGNED"],
                supports=[R.SupportFact(1, "TBD", False)], loads=None, length_unit="m",
                unit_basis="model_metadata.json 'units'", loaded_findings=ins.integrity(),
                source_audit=None, components=1, isolated=0)
    base.update(kw)
    return R.ModelFacts(**base)


# ======================================================================= rules
class ReadinessRuleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="p35_")
        self.tmp = Path(self._tmp.name)
        self.clean = clean_audit(self.tmp)

    def tearDown(self):
        self._tmp.cleanup()

    def cat(self, a, key):
        return a.get(key).status

    def test_counts_from_model_data(self):
        nodes = {i: SimpleNamespace(node_id=i, x=float(i), y=0.0, z=0.0) for i in range(1, 6)}
        members = {i: SimpleNamespace(member_id=i, start_node=i, end_node=i + 1, group=g,
                                      section_id="UNASSIGNED", material_id=None)
                   for i, g in zip(range(1, 5), ("A", "A", "B", "C"))}
        model = SimpleNamespace(nodes=nodes, members=members, support_locations=[], source_dir="synthetic",
                                issues=[])
        data = SimpleNamespace(model=model, metadata={"name": "Synthetic"}, conventions={"length_unit": "m"})
        ins = ModelInspector([(n.node_id, n.x, n.y, n.z) for n in nodes.values()],
                             [(m.member_id, m.start_node, m.end_node) for m in members.values()])
        f = R.facts_from_workbench(data, ins, None)
        self.assertEqual((f.name, f.node_count, f.member_count, list(f.groups)),
                         ("Synthetic", 5, 4, ["A", "B", "C"]))
        self.assertEqual((f.components, f.isolated), (1, 0))
        self.assertIsNone(f.loads)                                    # no load structure -> unknown

    def test_geometry_checks_passing(self):
        a = R.assess(facts(source_audit=self.clean))
        for k in ("source_audit", "loaded_integrity", "geometry"):
            self.assertEqual(self.cat(a, k), R.VERIFIED, k)
        self.assertIn("not an engineering check", a.get("source_audit").missing)

    def test_section_and_material_assignment(self):
        for key, field in (("sections", "sections"), ("materials", "materials")):
            self.assertEqual(self.cat(R.assess(facts(**{field: ["UNASSIGNED", None]})), key), R.INCOMPLETE)
            self.assertEqual(self.cat(R.assess(facts(**{field: ["W310", ""]})), key), R.INCOMPLETE)
            a = R.assess(facts(**{field: ["W310", "W200"]}))
            self.assertEqual(self.cat(a, key), R.NOT_ASSESSED)        # assigned text is not verified
            self.assertEqual(self.cat(R.assess(facts(**{field: []})), key), R.UNKNOWN)
            self.assertIn("0 of 2", R.assess(facts()).get(key).evidence)

    def test_supports(self):
        self.assertEqual(self.cat(R.assess(facts(supports=None)), "supports"), R.UNKNOWN)
        self.assertEqual(self.cat(R.assess(facts(supports=[])), "supports"), R.INCOMPLETE)
        a = R.assess(facts(supports=[R.SupportFact(1, "TBD", False), R.SupportFact(3, "TBD", False)]))
        self.assertEqual(self.cat(a, "supports"), R.INCOMPLETE)
        self.assertIn("restraint undefined at 2", a.get("supports").evidence)
        self.assertEqual(self.cat(R.assess(facts(supports=[R.SupportFact(1, "FIXED", True)])), "supports"),
                         R.NOT_ASSESSED)

    def test_loads(self):
        self.assertEqual(self.cat(R.assess(facts(loads=None)), "loads"), R.UNKNOWN)
        self.assertIn("not established", R.assess(facts()).get("loads").evidence)
        self.assertEqual(self.cat(R.assess(facts(loads=[])), "loads"), R.INCOMPLETE)
        self.assertEqual(self.cat(R.assess(facts(loads=["LC1"])), "loads"), R.NOT_ASSESSED)

    def test_units(self):
        self.assertEqual(self.cat(R.assess(facts(length_unit=None)), "units"), R.UNKNOWN)
        a = R.assess(facts())
        self.assertEqual(self.cat(a, "units"), R.INCOMPLETE)
        self.assertIn("no force or other units", a.get("units").evidence)

    def test_source_changed_since_loading(self):
        with tempfile.TemporaryDirectory(prefix="p35s_") as d:
            stale = clean_audit(Path(d), change_after=True)
        a = R.assess(facts(source_audit=stale))
        self.assertEqual(self.cat(a, "source_audit"), R.FAILED)
        self.assertTrue(any("may be stale" in w for w in a.warnings))
        self.assertEqual(a.overall, R.ISSUES)

    def test_source_audit_unavailable_or_failed(self):
        a = R.assess(facts(source_audit=None, source_error="disk unavailable"))
        self.assertEqual(self.cat(a, "source_audit"), R.UNKNOWN)
        self.assertIn("disk unavailable", a.get("source_audit").evidence)
        self.assertEqual(a.overall, R.EVIDENCE_MISSING)
        with tempfile.TemporaryDirectory(prefix="p35m_") as d:
            missing = clean_audit(Path(d), drop_members=True)
        a = R.assess(facts(source_audit=missing))
        self.assertEqual(self.cat(a, "source_audit"), R.FAILED)
        self.assertEqual(a.overall, R.ISSUES)

    def test_loaded_audit_unavailable_or_failed(self):
        a = R.assess(facts(source_audit=self.clean, loaded_findings=None, loaded_error="boom"))
        self.assertEqual(self.cat(a, "loaded_integrity"), R.UNKNOWN)
        self.assertEqual(self.cat(a, "geometry"), R.UNKNOWN)
        self.assertEqual(a.overall, R.EVIDENCE_MISSING)
        bad = [Finding("ERROR", "unresolved_endpoint", "member", 9, "member 9 end node 99 does not resolve")]
        a = R.assess(facts(source_audit=self.clean, loaded_findings=bad))
        self.assertEqual((self.cat(a, "loaded_integrity"), self.cat(a, "geometry")), (R.FAILED, R.FAILED))
        self.assertEqual(a.overall, R.ISSUES)
        broken = SimpleNamespace(integrity=lambda: (_ for _ in ()).throw(RuntimeError("bad data")))
        data = SimpleNamespace(model=SimpleNamespace(nodes={}, members={}, support_locations=[],
                                                     source_dir="x", issues=[]), metadata={}, conventions={})
        f = R.facts_from_workbench(data, broken, None)
        self.assertIsNone(f.loaded_findings)
        self.assertEqual(f.loaded_error, "bad data")

    def test_disconnected_geometry_fails(self):
        a = R.assess(facts(source_audit=self.clean, components=2, isolated=1))
        self.assertEqual(self.cat(a, "geometry"), R.FAILED)

    def test_overall_definitions_missing(self):
        a = R.assess(facts(source_audit=self.clean))
        self.assertEqual(a.overall, R.DEFINITIONS_MISSING)
        for t in ("Cross-section assignments", "Material properties", "Supports & restraints",
                  "Loads & load cases"):
            self.assertIn(t, a.overall_reason)

    def test_unknown_never_verified_and_no_ready_label(self):
        audits = [None, self.clean]
        for secs, sup, loads, unit, aud, lf in itertools.product(
                (["UNASSIGNED"] * 2, ["W1", "W2"], [None, "W2"], []),
                (None, [], [R.SupportFact(1, "TBD", False)], [R.SupportFact(1, "PIN", True)]),
                (None, [], ["LC"]), (None, "m"), audits, (None, [])):
            a = R.assess(facts(sections=secs, materials=secs, supports=sup, loads=loads, length_unit=unit,
                               source_audit=aud, loaded_findings=lf))
            for key in ("sections", "materials", "supports", "loads", "units", "analysis_model"):
                self.assertNotEqual(a.get(key).status, R.VERIFIED, key)  # definitions never "verified" here
            if aud is None:
                self.assertNotEqual(a.get("source_audit").status, R.VERIFIED)
            if lf is None:
                self.assertNotEqual(a.get("loaded_integrity").status, R.VERIFIED)
                self.assertNotEqual(a.get("geometry").status, R.VERIFIED)
            self.assertIn(a.overall, (R.ISSUES, R.EVIDENCE_MISSING, R.DEFINITIONS_MISSING, R.GEOMETRY_ONLY))
            self.assertNotRegex(a.overall.lower(), r"^(ready|analysis ready)")
        self.assertIn("not established", R.GEOMETRY_ONLY)
        self.assertNotIn("%", R.DISCLAIMER)


# ======================================================================= real bridge
class RealReadinessTests(unittest.TestCase):
    def test_real_bridge_assessment(self):
        import workbench_core as core
        d = core.load_bridge()
        ins = ModelInspector.from_bridge(d)
        n, m, h, folder = A.loaded_from_bridge(d)
        a = R.assess(R.facts_from_workbench(d, ins, A.audit_source(folder, n, m, h)))
        f = a.facts
        self.assertEqual((f.node_count, f.member_count, len(f.groups)), (len(d.node_rows), len(d.member_rows),
                                                                         len(d.groups)))
        self.assertEqual((f.node_count, f.member_count, len(f.groups)), (319, 852, 11))
        expect = {"source_audit": R.VERIFIED, "loaded_integrity": R.VERIFIED, "geometry": R.VERIFIED,
                  "sections": R.INCOMPLETE, "materials": R.INCOMPLETE, "supports": R.INCOMPLETE,
                  "loads": R.UNKNOWN, "units": R.INCOMPLETE, "analysis_model": R.NOT_ASSESSED}
        self.assertEqual({c.key: c.status for c in a.categories}, expect)
        self.assertEqual(a.overall, R.DEFINITIONS_MISSING)
        self.assertEqual(a.warnings, [])
        self.assertIn("[204, 232, 262, 290]", a.get("supports").evidence)


# ======================================================================= UI
class WorkbenchPhase35(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {mm for mm in SOLVER_MODULES if mm in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_camera as wcam
        import workbench_tables as wt
        cls.wcam, cls.wt = wcam, wt
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)
        cls.w.show()
        for _ in range(5):
            cls.app.processEvents()
            time.sleep(0.02)
        cls.real_dir = Path(cls.w.data.model.source_dir)

    @classmethod
    def tearDownClass(cls):
        for d in (cls.w.readiness_dialog, cls.w.integrity_dialog):
            if d is not None:
                d.close()
        cls.w.close()

    def setUp(self):
        self.w.audit_source_dir = None
        self.w.restore_display()
        self.w.clear_selection()

    def rows(self):
        t = self.w.readiness_table
        return {t.item(r, 0).text(): t.item(r, 1).text() for r in range(t.rowCount())}

    def state(self):
        w = self.w
        hh = w.member_table.horizontalHeader()
        return (self.wcam.camera_state(w.viewer.view.camera), w.selection, set(w.display.hidden),
                w.display.triad_visible, (hh.sortIndicatorSection(), hh.sortIndicatorOrder()),
                [w.member_table.item(r, 0).data(self.wt.ID_ROLE) for r in range(5)], w.current_view)

    def test_readiness_window_real_bridge(self):
        w = self.w
        btn = w.ribbon.buttons["Model/Model Readiness"]
        self.assertTrue(btn.isEnabled() and btn.property("available"))
        btn.click()
        self.assertTrue(w.readiness_dialog.isVisible())
        ov = w.readiness_overview.text()
        self.assertIn("Nodes 319 · Members 852 · Member groups 11", ov)
        self.assertIn("Sydney Harbour Bridge", ov)
        self.assertIn(R.DEFINITIONS_MISSING.upper(), w.readiness_overall.text())
        self.assertIn("NOT established", w.readiness_overall.text())
        self.assertEqual(self.rows(), {"Source-data audit": "VERIFIED", "Loaded-model integrity": "VERIFIED",
                                       "Geometry & connectivity": "VERIFIED",
                                       "Cross-section assignments": "INCOMPLETE",
                                       "Material properties": "INCOMPLETE", "Supports & restraints": "INCOMPLETE",
                                       "Loads & load cases": "UNKNOWN", "Consistent units": "INCOMPLETE",
                                       "Structural model & analysis method": "NOT ASSESSED"})
        self.assertFalse(w.readiness_warning.isVisible())
        notes = [x.text() for x in w.readiness_dialog.findChildren(type(w.readiness_overview), "integrityNote")]
        self.assertTrue(any("NOT engineering verification" in t for t in notes))
        # agrees with the existing audits
        self.assertEqual(w.source_audit.severity_counts("Source file")["ERROR"], 0)
        self.assertEqual(w.inspector.counts()["ERROR"], 0)
        w.readiness_dialog.close()

    def test_stale_source_warning_and_reassess_without_reload(self):
        w = self.w
        with tempfile.TemporaryDirectory(prefix="p35ui_") as d:
            copy = Path(d) / "src"
            shutil.copytree(self.real_dir, copy)
            w.audit_source_dir = copy
            w.show_model_readiness()
            self.assertEqual(self.rows()["Source-data audit"], "VERIFIED")
            with (copy / "nodes.csv").open("a", encoding="utf-8") as fh:
                fh.write("9999,1.0,2.0,3.0,TEST\n")
            model_obj = w.data.model
            w.readiness_rerun.click()                                 # re-assess from disk
            self.assertEqual(self.rows()["Source-data audit"], "FAILED")
            self.assertTrue(w.readiness_warning.isVisible())
            self.assertIn("may be stale", w.readiness_warning.text())
            self.assertIn(R.ISSUES.upper(), w.readiness_overall.text())
            self.assertIs(w.data.model, model_obj)
            (copy / "members.csv").unlink()
            w.readiness_rerun.click()
            self.assertEqual(self.rows()["Source-data audit"], "FAILED")
            w.audit_source_dir = Path(d) / "nowhere"
            w.readiness_rerun.click()
            self.assertEqual(self.rows()["Source-data audit"], "FAILED")
            w.readiness_dialog.close()
        w.audit_source_dir = None

    def test_assessment_preserves_state(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.select(("member", 536))
        w.view_cube.buttons["side_opposite"].click()
        w.display_group.items()["FLOOR_BEAM"].setCheckState(Qt.CheckState.Unchecked)
        w.set_triad_visible(False)
        w.member_table.sortItems(1, Qt.SortOrder.DescendingOrder)
        before = self.state()
        w.show_model_readiness()
        w.readiness_rerun.click()
        self.assertEqual(self.state(), before)
        w.readiness_dialog.close()
        w.member_table.sortItems(0, Qt.SortOrder.AscendingOrder)

    def test_regression_phase31_to_34(self):
        from PyQt6.QtCore import Qt, QUrl
        import numpy as np
        w = self.w
        for name in [n for row in self.wcam.VIEW_GRID for n in row]:
            w.view_cube.buttons[name].click()
            self.assertEqual(w.current_view, name)
        w.ribbon.buttons["View/Reset View"].click()
        w.display_group.items()["HANGER"].setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(len(w.viewer.lines.pos), 2 * (852 - 46))
        w.ribbon.buttons["View/Restore Display"].click()
        np.testing.assert_array_equal(np.asarray(w.viewer.lines.pos), w.data.scene.segments)
        w.select(("node", 204))
        w.props.anchorClicked.emit(QUrl("member:455"))
        self.assertEqual(w.selection, ("member", 455))
        w.show_data_integrity()
        self.assertEqual(w.integrity_tabs.tabText(1), "Source files (0 E · 0 W)")
        w.integrity_dialog.close()
        self.assertIn("NOT ANALYSIS READY", w.status_badge.text())

    def test_no_solver_imports_and_no_writes(self):
        new = {mm for mm in SOLVER_MODULES if mm in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
