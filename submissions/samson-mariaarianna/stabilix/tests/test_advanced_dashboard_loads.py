"""Moving axle and thermal-strain verification against elastic benchmarks."""
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QFormLayout, QLineEdit, QPushButton

from core.dashboard_load_analysis import restore_loads
from core.structural_model import FIXED, StructuralModel
from core.vehicle_analysis import axle_positions, travel_path


class VehicleStationTests(unittest.TestCase):
    def test_axle_at_end_of_accumulated_diagonal_spans(self):
        model = StructuralModel()
        for key in range(1, 5):
            model.add_node(key, key, key, 0)
        for key in range(1, 4):
            model.add_member(key, key, key + 1)
        for reverse, expected in ((False, (3, np.sqrt(2), (4, 4, 0))), (True, (1, 0., (1, 1, 0)))):
            path, ends = travel_path(model, [1, 2, 3], reverse)
            (member, station, force, position), = axle_positions(model, path, ends, [(0., 1.)], ends[-1])
            self.assertEqual((member, station, position), expected)
            self.assertEqual(force, 1000.)


class AdvancedLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QApplication.instance() is None:
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        cls.app = QApplication.instance() or QApplication([])
        file = Path(__file__).resolve().parents[1] / "bridge_dashboard_1.1.py"
        cls.make_window = staticmethod(runpy.run_path(str(file))["BridgeDashboard11"])

    def setUp(self):
        self.window = self.make_window()
        self.window.show()
        self.addCleanup(self.window.close)
        self.panel = self.window.load_assignment
        self.tools = self.panel.special

    def finish(self):
        deadline = time.monotonic() + 30
        while self.window.analysis_runner.is_busy() and time.monotonic() < deadline:
            QTest.qWait(25)
        self.assertFalse(self.window.analysis_runner.is_busy(), self.panel.status.text())

    def import_fixture(self, path, model):
        model.save_json(str(path))
        self.open_file(path)

    def open_file(self, path):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.window.ribbon.commands["Load Model"].trigger()

    def button(self, name):
        return next(button for button in self.panel.findChildren(QPushButton) if button.text() == name)

    def run_editor(self, button, values):
        def fill(dialog):
            form = dialog.layout()
            fields = [item.widget() for row in range(form.rowCount())
                      if (item := form.itemAt(row, QFormLayout.ItemRole.FieldRole)) is not None
                      and isinstance(item.widget(), QLineEdit)]
            self.assertEqual(len(values), len(fields))
            for field, value in zip(fields, values):
                field.setText(value)
            next(b for b in dialog.findChildren(QPushButton) if b.text() == "OK").click()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            return dialog.result()
        with patch.object(QDialog, "exec", fill):
            self.button(button).click()

    def fixture(self):
        model = StructuralModel()
        model.add_node(1, 0, 0, 0)
        model.add_node(2, 2, 0, 0)
        model.add_material("benchmark steel", 200e9, 80e9, 7850)
        model.materials["benchmark steel"].alpha = 12e-6
        model.add_section("benchmark section", .01, 1e-5, 1e-5, 2e-5)
        model.add_member(1, 1, 2, material="benchmark steel", section="benchmark section")
        model.set_support(1, FIXED)
        return model

    def test_vehicle_positions_envelopes_and_persistence(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "vehicle.json"
            self.import_fixture(path, self.fixture())
            self.window.load_assignment_dock.show()
            values = ("Test axles", "1", "0, 1", "0", "2", "1")
            self.run_editor("New vehicle", values)
            self.assertEqual(len(self.panel.system.vehicles), 1)
            updated = ("Test axles", "1", "0, 1; 1, 2", "0", "3", "1")
            self.run_editor("Edit vehicle", updated)
            self.button("Run moving load").click()
            self.finish()
            result = self.tools.envelope
            self.assertIsNotNone(result, self.panel.status.text())
            self.assertEqual(result.stations, [0., 1., 2., 3.])
            self.assertEqual([row[:3] for row in result.positions[2]], [(1, 2., 1000.), (1, 1., 2000.)])
            self.assertEqual(result.positions[3][0][:3], (1, 2., 2000.))
            expected = 2000 * 2**3 / (3 * 200e9 * 1e-5)
            self.assertEqual(result.nodes[2][3][0], 3)
            self.assertAlmostEqual(result.nodes[2][1][0], expected, places=10)
            self.assertAlmostEqual(result.nodes[1][1][9], 3000)
            self.assertAlmostEqual(np.max(np.abs([result.members[1][0][4], result.members[1][1][4]])), 4000)
            self.tools.station.setValue(2)
            self.assertIsNotNone(self.tools.axle_markers)
            self.window.structural_viewport.select_member(1)
            self.assertIn("Member 1", self.tools.detail.toPlainText())
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                self.window.ribbon.commands["Save Model"].trigger()
            self.open_file(path)
            self.assertEqual(self.panel.system.vehicles[0]["axles"], [[0., 1.], [1., 2.]])
            self.assertIsNone(self.tools.envelope)

    def test_reversed_axles_on_bridge_without_geometry_change(self):
        model = self.window.model
        before = {mid: (m.node_i, m.node_j) for mid, m in model.members.items()}
        coordinates = {nid: node.coords() for nid, node in model.nodes.items()}
        first = next(m for m in model.members.values() if m.group == "DECK_CHORD")
        second = next(m for m in model.members.values() if m.id != first.id
                      and m.group == first.group and first.node_j in (m.node_i, m.node_j))
        ids = [first.id, second.id]
        path, ends = travel_path(model, ids, reverse=True)
        self.assertEqual(path[0][0], second.id)
        end = ends[-1]
        self.panel.system.vehicles.append(dict(name="Bridge benchmark", path=ids,
                                              axles=[(0., 1.)], reverse=True,
                                              start=0, end=end, step=end/2))
        self.panel.edited()
        self.tools.run_vehicle()
        self.finish()
        result = self.tools.envelope
        self.assertIsNotNone(result, self.panel.status.text())
        self.assertEqual(result.positions[0][0], next(axle_positions(model, path, ends, [(0., 1.)], 0)))
        self.assertEqual(len(result.members), len(before))
        self.assertEqual(before, {mid: (m.node_i, m.node_j) for mid, m in model.members.items()})
        self.assertEqual(coordinates, {nid: node.coords() for nid, node in model.nodes.items()})

    def test_uniform_temperature_free_and_restrained(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "thermal.json"
            self.import_fixture(path, self.fixture())
            self.window.load_assignment_dock.show()
            values = ("Warm member", "50", "", "", "1")
            self.run_editor("Add thermal strain", values)
            self.assertEqual(len(self.panel.system.thermal), 1)
            self.assertEqual(self.tools.thermal.currentData(), 0)
            self.button("Calculate thermal case").click()
            self.assertTrue(self.window.analysis_runner.is_busy(), self.panel.status.text())
            self.finish()
            self.assertIsNotNone(self.panel.result, self.panel.status.text())
            self.assertAlmostEqual(self.panel.snapshot.thermal_strains[1], .0006)
            j = self.panel.result.index[2] * 6
            self.assertAlmostEqual(self.panel.result.U[j], .0012)
            self.assertAlmostEqual(self.panel.result.end_forces[1][6], 0., places=6)
            self.window.structural_viewport.select_member(1)
            self.assertIn("Free length change", self.panel.inspector.toPlainText())
            self.window.model.set_support(2, (1,0,0,0,0,0))
            self.assertIsNone(self.panel.result)
            self.tools.run_thermal()
            self.finish()
            self.assertIsNotNone(self.panel.result, self.panel.status.text())
            self.assertAlmostEqual(self.panel.result.U[j], 0)
            self.assertAlmostEqual(self.panel.result.end_forces[1][6], -1_200_000)
            self.assertAlmostEqual(abs(self.panel.result.reactions[j]), 1_200_000)
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                self.window.ribbon.commands["Save Model"].trigger()
            self.assertEqual(json.loads(path.read_text())["dashboard_loads"]["thermal"][0]["targets"], "1")
            self.open_file(path)
            self.assertEqual(self.panel.system.thermal[0]["delta"], 50)

    def test_removed_cases_never_return_on_project_load(self):
        model = self.fixture()
        system = restore_loads(model, None)
        removed = ("TRACTION", "CONSTRUCTION", "TRAFFIC", "PEDESTRIAN", "CUSTOM", "BRAKING")
        data = system.to_dict()
        for key in removed:
            data["cases"][key] = dict(id=key, name="Other bridge loads" if key == "CUSTOM" else key,
                                      category=key)
            data["assignments"].append({"case_id": key})
        data["thermal"] = [{"case_id": "BRAKING"}]
        data["combinations"] = [
            {"name": "Legacy", "factors": {"DEAD": 1., "TRACTION": 1.}},
            {"name": "Legacy braking", "factors": {"DEAD": 1., "BRAKING": 1.}},
        ]
        model.dashboard_loads = data
        with TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            path.write_text(json.dumps(dict(model.to_dict(), dashboard_loads=data)), encoding="utf-8")
            self.open_file(path)
            self.assertTrue(set(removed).isdisjoint(self.panel.system.cases))
            self.assertFalse(self.panel.system.assignments)
            self.assertFalse(self.panel.system.thermal)
            self.assertFalse(self.panel.system.combinations)
            self.assertIn("Retired cases", self.panel.status.text())
            self.assertIsNone(self.panel.result)
            self.assertNotIn("BRAKING", json.dumps(self.window.model.to_dict()))
