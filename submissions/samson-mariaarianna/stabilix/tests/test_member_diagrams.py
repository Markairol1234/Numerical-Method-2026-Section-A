"""Exercise the diagram workspace through actual static and moving solves."""
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog

from core.structural_model import FIXED, StructuralModel
from editors.load_assignment import choice_index


class MemberDiagramTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QApplication.instance() is None:
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        cls.app = QApplication.instance() or QApplication([])
        source = Path(__file__).resolve().parents[1] / "bridge_dashboard_1.1.py"
        cls.make_window = staticmethod(runpy.run_path(str(source))["BridgeDashboard11"])

    def setUp(self):
        self.window = self.make_window()
        self.addCleanup(self.window.close)
        self.window.resize(1440, 850)
        self.window.show()
        self.panel = self.window.load_assignment
        self.diagrams = self.panel.diagrams

    def wait_for(self, condition):
        deadline = monotonic() + 35
        while not condition() and monotonic() < deadline:
            QTest.qWait(30)
        self.assertTrue(condition(), f"{self.panel.status.text()} / {self.diagrams.status.text()}")

    def rows(self, table):
        return [[table.item(row, col).text() for col in range(table.columnCount())]
                for row in range(table.rowCount())]

    def load_fixture(self):
        model = StructuralModel()
        for key, point in {1: (0, 0, 0), 2: (4, 0, 0), 3: (0, 3, 0), 4: (2, 3, 0)}.items():
            model.add_node(key, *point)
        model.add_material("steel", 200e9, 80e9, 7850)
        model.add_section("beam", .01, 1e-5, 1e-5, 2e-5)
        model.add_member(10, 1, 2, material="steel", section="beam")
        model.add_member(20, 3, 4, material="steel", section="beam")
        model.set_support(1, (1, 1, 1, 1, 0, 0))
        model.set_support(2, (0, 1, 1, 0, 0, 0))
        model.set_support(3, FIXED)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "diagram benchmark.json"
            model.save_json(str(path))
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                self.window.ribbon.commands["Load Model"].trigger()

    def test_uniform_beam_combination_and_vehicle_jump(self):
        self.load_fixture()
        panel, diagrams = self.panel, self.diagrams
        panel.system.add_assignment("LIVE", "member_uniform", "Uniform load", "Diagram benchmark",
                                    1, "kN/m", (0, 0, -1), target=10)
        panel.system.add_assignment("LIVE", "nodal", "Independent tip load", "Diagram benchmark",
                                    1, "kN", (0, 1, 0), target=4)
        panel.system.combinations.append({"name": "Double LIVE", "source": "Diagram benchmark",
                                          "type": "strength", "factors": {"LIVE": 2.}})
        panel.system.combinations.append({"name": "Reverse LIVE", "source": "Diagram benchmark",
                                          "type": "strength", "factors": {"LIVE": -1.}})
        panel.system.vehicles.append({"name": "Beam axle", "path": [10], "axles": [(0., 1.)],
                                      "reverse": False, "start": 0., "end": 4., "step": 2.})
        panel.edited()
        live = ("case", "LIVE")
        combo = ("combo", "Double LIVE")
        reverse = ("combo", "Reverse LIVE")
        moving = ("moving", "Beam axle")
        panel.selection.setCurrentIndex(choice_index(panel.selection, live))
        self.window.ribbon.commands["Member Diagrams"].trigger()
        self.assertIs(panel.tabs.currentWidget(), diagrams.page)
        panel.calculate.click()
        self.wait_for(lambda: live in panel.result_sets and diagrams.result is panel.result)
        self.assertIs(panel.tabs.currentWidget(), diagrams.page)
        diagrams.component.setCurrentText("Bending moment Y (My)")
        self.window.structural_viewport.select_member(10)
        ends = self.rows(diagrams.ends)
        np.testing.assert_allclose([[float(value) for value in row[1:]] for row in ends],
                                   panel.result.end_forces[10].reshape(2, 6) / 1000, atol=.0005)
        plotted = diagrams.plot.diagram[2][0]
        for x, section in plotted:
            self.assertAlmostEqual(section, -2*x + .5*x*x, places=8)
        station_rows = self.rows(diagrams.stations)
        self.assertEqual(len(station_rows), len(plotted))
        np.testing.assert_allclose([float(row[6]) for row in station_rows], [y for _, y in plotted], atol=.0005)
        self.assertEqual(self.rows(diagrams.peaks)[4][1:3], ["-2.000", "2.000"])

        diagrams.all_members.setChecked(True)
        self.assertEqual(set(diagrams.bridge_profiles), {10, 20})
        for component in range(diagrams.component.count()):
            diagrams.component.setCurrentIndex(component)
            self.assertEqual(diagrams.plot.diagram[4], diagrams.component.currentText())
        diagrams.component.setCurrentText("Shear force Z (Vz)")
        self.assertIsNotNone(panel.result_geometry)
        self.assertEqual(self.rows(diagrams.peaks)[2][1:5], ["-2.000", "0.000 I+", "+2.000", "4.000 J-"])
        self.window.structural_viewport.select_member(20)
        self.assertEqual(diagrams.member.currentData(), 20)
        self.assertEqual(self.rows(diagrams.peaks)[1][2:4], ["0.000 I+", "+1.000"])
        panel.pick_member(999)
        self.assertIsNone(diagrams.plot.diagram)
        self.assertEqual(diagrams.stations.rowCount(), 0)

        self.window.structural_viewport.select_node(1)
        self.assertEqual(diagrams.tabs.currentIndex(), 1)
        self.assertIn("within tolerance", diagrams.balance_status.text())
        joint = {row[0]: row[1:] for row in self.rows(diagrams.balance_table)}
        self.assertEqual(float(joint["Support reaction"][2]), 2.)
        self.assertEqual(float(joint["Member 10 I"][2]), -2.)
        np.testing.assert_allclose([float(value) for value in joint["Residual"]], 0, atol=1e-9)

        panel.selection.setCurrentIndex(choice_index(panel.selection, combo))
        self.wait_for(lambda: combo in panel.result_sets and diagrams.result is panel.result)
        self.assertIs(panel.tabs.currentWidget(), diagrams.page)
        self.window.structural_viewport.select_member(10)
        self.assertEqual(self.rows(diagrams.peaks)[4][1:3], ["-4.000", "2.000"])
        panel.selection.setCurrentIndex(choice_index(panel.selection, live))
        self.assertEqual(self.rows(diagrams.peaks)[4][1:3], ["-2.000", "2.000"])

        panel.selection.setCurrentIndex(choice_index(panel.selection, moving))
        self.wait_for(lambda: moving in panel.result_sets and diagrams.sample == 0)
        diagrams.station.setValue(2)
        self.wait_for(lambda: diagrams.sample == 1)
        self.assertIn("2.000 m", diagrams.status.text())
        self.assertEqual(diagrams.plot.diagram[5][0][1:3], (2., 2.))
        jump = [row[1:2] + row[4:5] for row in self.rows(diagrams.stations) if row[0] == "2.000"]
        self.assertEqual(jump, [["Left", "-0.500"], ["Right", "+0.500"]])
        self.assertEqual(self.rows(diagrams.peaks)[4][1:3], ["-1.000", "2.000 Left"])
        panel.tabs.setCurrentIndex(3)
        self.assertFalse(diagrams.owns_overlay)
        diagrams.open()
        self.assertTrue(diagrams.owns_overlay)

        diagrams.station.setValue(1)
        diagrams.solve_vehicle_station()
        self.assertTrue(diagrams.solving_sample)
        panel.selection.setCurrentIndex(choice_index(panel.selection, reverse))
        self.wait_for(lambda: reverse in panel.result_sets and diagrams.result is panel.result)
        self.assertEqual(self.rows(diagrams.peaks)[4][3:5], ["+2.000", "2.000"])

    def test_every_solved_bridge_member_has_its_own_overlay_profile(self):
        panel, diagrams = self.panel, self.diagrams
        revision = self.window.model.revision
        self.window.ribbon.commands["Member Diagrams"].trigger()
        panel.calculate.click()
        self.wait_for(lambda: diagrams.result is not None)
        diagrams.all_members.setChecked(True)
        self.assertEqual(set(diagrams.bridge_profiles), set(panel.result.end_forces))
        self.assertGreater(len(diagrams.bridge_profiles), 1)
        self.assertIsNotNone(panel.result_geometry)
        self.assertEqual(self.window.model.revision, revision)
        for key, profile in diagrams.bridge_profiles.items():
            actions = panel.result.end_forces[key]
            np.testing.assert_allclose(profile[0][1][0], -actions[:6], atol=1e-5)
            np.testing.assert_allclose(profile[-1][1][-1], actions[6:], atol=1e-5)
