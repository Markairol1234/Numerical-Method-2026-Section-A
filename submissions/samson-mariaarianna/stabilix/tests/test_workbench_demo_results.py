"""Tests for the TEMPORARY demo displacements (2026-11-05, written before the module).

Results > Demo > Load Demo Displacements shows synthetic values so the results
UI can be inspected.  They go through the same checks as solver output, are
labelled "DEMO DATA — NOT AN ENGINEERING ANALYSIS" on every surface, never
claim to be solver output, change no model definitions, and import no solver.
Delete this file together with workbench_demo_results.py when the demo is removed.
"""
from __future__ import annotations

import dataclasses
import hashlib
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]
LABEL = "DEMO DATA — NOT AN ENGINEERING ANALYSIS"
SUPPORT_LOCATIONS = [204, 232, 262, 290]


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for p in DEV.glob("*.py"):
        out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class DemoData(unittest.TestCase):
    """The pure demo builder."""

    @classmethod
    def setUpClass(cls):
        import workbench_demo_results as demo
        import workbench_results as wr
        cls.demo, cls.wr = demo, wr
        cls.ids = list(range(1, 320))

    def build(self):
        return self.demo.build_demo(self.ids, SUPPORT_LOCATIONS)

    def test_passes_the_same_checks(self):
        resp, ctx = self.build()
        res = self.wr.evaluate(resp, ctx, self.ids, self.wr.SOURCE_DEMO)
        self.assertTrue(res.accepted, res.reasons)
        self.assertEqual(len(res.values), 319)
        self.assertEqual(ctx["case_id"], "DEMO")
        self.assertTrue(ctx["request_id"].startswith("demo-"))

    def test_deterministic(self):
        self.assertEqual(self.build(), self.build())

    def test_demo_restraints_are_not_the_bridge_support_locations(self):
        _, ctx = self.build()
        nodes = [s["node"] for s in ctx["supports"]]
        self.assertTrue(nodes)
        self.assertFalse(set(nodes) & set(SUPPORT_LOCATIONS))
        self.assertEqual(nodes, list(self.demo.demo_restrained_nodes(self.ids, SUPPORT_LOCATIONS)))

    def test_values_cover_formatting_cases(self):
        resp, ctx = self.build()
        res = self.wr.evaluate(resp, ctx, self.ids, self.wr.SOURCE_DEMO)
        texts = [self.wr.component_text(res, n, k) for n in res.values for k in range(6)]
        self.assertIn(self.wr.FIXED_TEXT, texts)
        self.assertTrue(any("e-" in t for t in texts))                  # a tiny non-zero value
        self.assertTrue(any(t.startswith("-") for t in texts))
        self.assertGreater(res.max_u, 0.0)

    def test_builder_never_claims_solver_source(self):
        src = (DEV / "workbench_demo_results.py").read_text(encoding="utf-8")
        self.assertNotIn("SOURCE_SOLVER", src)
        self.assertNotIn('"SOLVER"', src)

    def test_standard_library_only(self):
        src = (DEV / "workbench_demo_results.py").read_text(encoding="utf-8")
        mods = set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M))
        self.assertLessEqual(mods, {"__future__", "typing"})


class DemoInWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in sys.modules if m.startswith("frame_solver")}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        cls.bw = bw
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1500, 850)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.w.clear_displacement_results()

    def test_demo_group_present_and_wired(self):
        b = self.w.ribbon.buttons
        for k in ("Results/Load Demo Displacements", "Results/Clear Results"):
            self.assertTrue(b[k].isEnabled(), k)
            self.assertTrue(b[k].property("available"), k)
        self.assertIn(LABEL, b["Results/Load Demo Displacements"].toolTip())

    def test_label_on_every_surface_then_removed(self):
        w = self.w
        n_diag = w.diagnostics.count()
        w.ribbon.buttons["Results/Load Demo Displacements"].click()
        self.assertIn("not an engineering analysis", w.statusBar().currentMessage())
        res = w.disp_result
        self.assertIsNotNone(res)
        self.assertTrue(res.is_demo)
        self.assertEqual(res.source, "DEMO")
        p = w.results_panel
        self.assertEqual(w.results_dock.windowTitle(), "RESULTS — DEMO DATA")
        self.assertFalse(p.demo_banner.isHidden())
        self.assertEqual(p.demo_banner.text(), LABEL)
        self.assertIn(LABEL, p.summary.text())
        self.assertIn(LABEL, p.caption.text())
        w.select(("node", 100))
        self.assertIn(LABEL, w.props.toPlainText())
        with mock.patch.object(w, "_notify") as note:
            w.show_results_status()
        self.assertTrue(note.call_args.args[1].startswith(LABEL))
        diag = [w.diagnostics.item(i).text() for i in range(n_diag, w.diagnostics.count())]
        self.assertTrue(any(LABEL in d for d in diag), diag)
        self.assertIn("demo", w.ribbon.buttons["Results/Displacements"].toolTip().lower())
        for text in (p.summary.text(), w.props.toPlainText()):          # "Accepted" never alone
            if "Accepted result" in text:
                self.assertIn(LABEL, text)
        # unchanged surfaces
        self.assertEqual(w.windowTitle(), self.bw.APP_TITLE)
        self.assertEqual(w.status_badge.text(), "GEOMETRY ONLY — NOT ANALYSIS READY")
        w.ribbon.buttons["Results/Clear Results"].click()
        self.assertIsNone(w.disp_result)
        self.assertTrue(p.demo_banner.isHidden())
        self.assertEqual(w.results_dock.windowTitle(), "RESULTS")
        self.assertNotIn(LABEL, w.props.toPlainText())
        self.assertEqual(w.diagnostics.count(), n_diag)

    def test_model_definitions_unchanged(self):
        w = self.w
        model_before = dataclasses.asdict(w.data.model)
        supports_before = list(w.data.supports)
        readiness_before = (w.definitions, w.readiness)
        w.select(("node", SUPPORT_LOCATIONS[0]))
        panel_before = w.props.toPlainText()
        w.load_demo_displacements()
        self.assertEqual(dataclasses.asdict(w.data.model), model_before)
        self.assertEqual(list(w.data.supports), supports_before)
        self.assertEqual((w.definitions, w.readiness), readiness_before)
        text = w.props.toPlainText()
        self.assertIn("restraint TBD (not assigned)", text)              # real support still TBD
        w.clear_displacement_results()
        self.assertEqual(w.props.toPlainText(), panel_before)

    def test_zz_no_solver_imports_and_no_writes(self):
        self.w.load_demo_displacements()
        new = {m for m in sys.modules if m.startswith("frame_solver")} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(snapshot(), self.before)


class DemoSwitch(unittest.TestCase):
    def test_demo_disabled_removes_the_group(self):
        from PyQt6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        with mock.patch.object(bw, "DEMO_ENABLED", False):
            w = bw.BridgeWorkbench()
        try:
            self.assertNotIn("Results/Load Demo Displacements", w.ribbon.buttons)
            self.assertNotIn("Results/Clear Results", w.ribbon.buttons)
            self.assertFalse(w.ribbon.buttons["Results/Displacements"].isEnabled())
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
