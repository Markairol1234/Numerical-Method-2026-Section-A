"""Environmental GUI studies and solver handoff using mechanical benchmarks."""
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog

from core.load_system import GRAVITY
from core.structural_model import FIXED, StructuralModel


class EnvironmentalWorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QApplication.instance() is None:
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        cls.app = QApplication.instance() or QApplication([])
        path = Path(__file__).resolve().parents[1] / "bridge_dashboard_1.1.py"
        cls.make_window = staticmethod(runpy.run_path(str(path))["BridgeDashboard11"])

    def setUp(self):
        self.window = self.make_window()
        self.addCleanup(self.window.close)
        self.window.show()
        self.window.load_assignment_dock.show()
        self.panel = self.window.load_assignment

    def test_bridge_directional_loads_and_geometry(self):
        model = self.window.model
        geometry = model.to_dict()
        wind, seismic = self.panel.environmental
        member = next(m for m in model.members.values()
                      if abs(model.nodes[m.node_j].x - model.nodes[m.node_i].x) > 1)
        self.populate(wind, case="Bridge wind benchmark", reference="Mechanical benchmark",
                      basis="Synthetic benchmark inputs", direction=90, basic_speed=20, speed=20,
                      density=1.2, gust=1, exposure="Fixture", terrain="Synthetic", enclosure="Open")
        wind.members.setPlainText(f"{member.id}, 0.5, 1, 1")
        self.assertTrue(wind.calculate(), wind.status.text())
        wind.solve()
        result = self.finish()
        self.assertAlmostEqual(result.reactions.reshape(-1, 6)[:, 1].sum(),
                               -wind.records[member.id][3], places=5)
        self.populate(seismic, case="Bridge seismic benchmark", reference="Mechanical benchmark",
                      basis="Synthetic benchmark inputs", direction=0, period=1,
                      period_basis="Prescribed", coefficient=.1,
                      classification="Analytical frame", hazard="Synthetic", offset=0)
        self.assertTrue(seismic.calculate(), seismic.status.text())
        seismic.solve()
        result = self.finish()
        self.assertAlmostEqual(result.reactions.reshape(-1, 6)[:, 0].sum()
                               / sum(row[2] for row in seismic.records.values()), -1, places=7)
        current = model.to_dict()
        for key in ("nodes", "members", "materials", "sections", "supports"):
            self.assertEqual(geometry[key], current[key])

    def fixture(self):
        model = StructuralModel()
        model.add_material("steel", 200e9, 80e9, 7850)
        model.add_section("test section", .01, 1e-5, 1e-5, 2e-5)
        model.add_node(1, 0, 0, 0)
        model.add_node(2, 2, 0, 0)
        model.add_member(1, 1, 2, material="steel", section="test section")
        model.set_support(1, FIXED)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            model.save_json(str(path))
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                self.window.ribbon.commands["Load Model"].trigger()

    def populate(self, workspace, **values):
        self.panel.tabs.setCurrentWidget(workspace.page)
        for key, value in values.items():
            workspace.fields[key].setText(str(value))

    def finish(self):
        deadline = time.monotonic() + 30
        while self.window.analysis_runner.is_busy() and time.monotonic() < deadline:
            QTest.qWait(30)
        self.assertFalse(self.window.analysis_runner.is_busy())
        self.assertIsNotNone(self.panel.result, self.panel.status.text())
        return self.panel.result

    def test_wind_projection_preview_reapplication_and_solve(self):
        self.fixture()
        wind = self.panel.environmental[0]
        self.assertFalse(wind.calculate())
        self.populate(wind, case="Wind test", reference="Mechanical benchmark", basis="Nominal test only",
                      direction=90, basic_speed=18, speed=20, density=1.2, gust=1.5, exposure="Fixture",
                      terrain="Adopted speed for fixture", enclosure="Open; net coefficient supplied")
        wind.members.setPlainText("1, 0.5, 1.5, 2")
        self.assertFalse(wind.calculate())
        wind.members.setPlainText("1, 0.5, 1, 2")
        self.assertTrue(wind.calculate(), wind.status.text())
        np.testing.assert_allclose(wind.records[1], (1, 1, 720, 720, 360))
        self.assertEqual(wind.table.horizontalHeaderItem(3).text(), "Force (kN)")
        self.assertEqual(wind.table.item(0, 3).text(), "+0.720")
        self.assertIsNotNone(self.panel.transfer_outline)
        self.assertIn("UNVERIFIED", wind.report.toPlainText())
        self.assertEqual(wind.apply(), "WIND_TEST")
        self.assertEqual(wind.apply(), "WIND_TEST")
        self.assertEqual(len(self.panel.system.assignments), 1)
        wind.solve()
        result = self.finish()
        self.assertAlmostEqual(result.reactions[6 * result.index[1] + 1], -720)
        self.window.structural_viewport.select_member(1)
        self.assertIn("Member 1", self.panel.inspector.toPlainText())
        self.assertIn("Applied line load", self.panel.inspector.toPlainText())
        self.assertIsNotNone(self.panel.result_geometry)
        self.window.model.move_node(2, 3, 0, 0)
        self.panel.calculate.click()
        self.assertIn("Recalculate and apply", self.panel.status.text())

    def test_seismic_weight_distribution_torsion_and_solve(self):
        self.fixture()
        _, seismic = self.panel.environmental
        self.populate(seismic, case="Seismic test", reference="Mechanical benchmark", basis="Nominal test only",
                      direction=0, period=.4, period_basis="Prescribed benchmark period",
                      coefficient=.2, classification="Fixed cantilever", hazard="Prescribed fixture coefficient",
                      offset=.5)
        seismic.members.setPlainText("2, 43")
        self.assertTrue(seismic.calculate(), seismic.status.text())
        result_shear = .2 * 200 * GRAVITY
        self.assertAlmostEqual(sum(row[2] for row in seismic.records.values()), result_shear)
        self.assertAlmostEqual(sum(row[3] for row in seismic.records.values()), -result_shear/2)
        self.assertIn("Base shear", seismic.report.toPlainText())
        seismic.solve()
        result = self.finish()
        start = 6 * result.index[1]
        self.assertAlmostEqual(result.reactions[start], -result_shear)
        self.assertAlmostEqual(result.reactions[start+5], result_shear/2)
        self.window.structural_viewport.select_node(1)
        self.assertIn("Node 1", self.panel.inspector.toPlainText())
        with TemporaryDirectory() as directory:
            path = Path(directory) / "saved.json"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                self.window.ribbon.commands["Save Model"].trigger()
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                self.window.ribbon.commands["Load Model"].trigger()
        seismic.fields["period"].clear()
        seismic.reopen()
        self.assertEqual(seismic.fields["period"].text(), "0.4")
        self.assertIn("Base shear", seismic.report.toPlainText())



if __name__ == "__main__":
    unittest.main()
