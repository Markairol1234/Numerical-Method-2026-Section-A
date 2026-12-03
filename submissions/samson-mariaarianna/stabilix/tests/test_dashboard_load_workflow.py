"""End-to-end Qt checks with a two-metre elastic cantilever."""
import json
import numpy as np
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QPlainTextEdit, QLineEdit, QPushButton

from core.structural_model import FIXED, StructuralModel
from editors.load_assignment import AssignmentDialog, choice_index


class LoadWorkflowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if QApplication.instance() is None:
            QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        cls.app = QApplication.instance() or QApplication([])
        source = Path(__file__).resolve().parents[1] / "bridge_dashboard_1.1.py"
        cls.make_window = staticmethod(runpy.run_path(str(source))["BridgeDashboard11"])

    def setUp(self):
        self.window = self.make_window()
        self.window.show()
        self.panel = self.window.load_assignment
        self.addCleanup(self.window.close)

    def wait_for_solver(self):
        timeout = time.monotonic() + 12
        while self.window.analysis_runner.is_busy() and time.monotonic() < timeout:
            QTest.qWait(40)
        self.assertFalse(self.window.analysis_runner.is_busy(), self.panel.status.text())
        self.assertIsNotNone(self.panel.result, self.panel.status.text())

    def test_bridge_self_weight(self):
        self.window.ribbon.commands["Load Assignment"].trigger()
        self.assertTrue(self.window.load_assignment_dock.isVisible())
        self.panel.calculate.click()
        self.wait_for_solver()
        expected = self.panel.system.total_self_weight(exclude_manual=False)["total_N"]
        self.assertAlmostEqual(
            self.panel.result.reactions.reshape(-1, 6)[:, 2].sum(), expected,
            delta=expected * 1e-6,
        )
        self.assertGreater(expected, 0)
        panel = self.panel
        from editors.result_display import RESULT_FONT_PT, display_value, result_number
        from editors.result_mapping import MEMBER, NODE
        self.assertEqual(panel.result_table.font().pointSize(), RESULT_FONT_PT)
        result = panel.result
        for mid, plot in panel.force_profiles.items():
            np.testing.assert_allclose(plot[0][1][0], -result.end_forces[mid][:6], atol=1e-5)
            np.testing.assert_allclose(plot[-1][1][-1], result.end_forces[mid][6:], atol=1e-5)
        for label, component, units in MEMBER[:6]:
            panel.result_type.setCurrentText(label)
            self.assertEqual(panel.result_table.rowCount(), len(result.end_forces))
            self.assertIsNotNone(panel.result_geometry)
            keys = {int(panel.result_table.item(row, 0).text()) for row in range(panel.result_table.rowCount())}
            self.assertEqual(keys, set(result.end_forces))
            for row in range(panel.result_table.rowCount()):
                mid = int(panel.result_table.item(row, 0).text())
                actions = np.concatenate([data[:, component] for _, data in panel.force_profiles[mid]])
                rendered = panel.result_table.item(row, 2).text().split(" / ")
                self.assertEqual(rendered, [result_number(display_value(actions.min(), units), signed=True),
                                            result_number(display_value(actions.max(), units), signed=True)])
            self.assertEqual(len(panel.force_profiles), len(result.end_forces))
            values = [actions[:, component] for member in panel.force_profiles.values() for _, actions in member]
            self.assertGreater(max(map(np.max, values)), min(map(np.min, values)))
            if component == 1:
                self.assertLess(min(map(np.min, values)), 0)
                self.assertGreater(max(map(np.max, values)), 0)
        for label, kind, component, units in NODE:
            panel.result_type.setCurrentText(label)
            applicable = {nid for nid, index in result.index.items() if kind == "displacement" or
                          (any(result.fixed[6*index:6*index+6]) if component is None else result.fixed[6*index+component])}
            self.assertEqual(panel.result_table.rowCount(), len(applicable))
            if component is not None and component >= 0:
                vector = result.U if kind == "displacement" else result.reactions
                for row in range(panel.result_table.rowCount()):
                    nid = int(panel.result_table.item(row, 0).text())
                    self.assertIn(nid, applicable)
                    expected_value = vector[6*result.index[nid]+component]
                    displayed = panel.result_table.item(row, 2).text()
                    self.assertEqual(displayed, result_number(display_value(expected_value, units), signed=True))
        panel.result_type.setCurrentText("Support reactions (FX, FY, FZ, MX, MY, MZ)")
        self.assertEqual(len(panel.label_rows), len(self.window.model.supports))
        self.assertIsNotNone(panel.contour)
        self.assertTrue(self.window.structural_viewport._reaction_line.visible)
        panel.system.combinations.append({"name": "Doubled bridge test", "source": "Linear benchmark",
                                          "factors": {"DEAD": 2.}})
        panel.edited()
        panel.selection.setCurrentIndex(choice_index(panel.selection, ("combo", "Doubled bridge test")))
        panel.calculate.click()
        self.wait_for_solver()
        np.testing.assert_allclose(panel.result.reactions, 2*result.reactions)
        self.assertEqual(len(panel.label_rows), len(self.window.model.supports))

    def test_load_edit_case_combination_inspection_and_round_trip(self):
        fixture = StructuralModel()
        fixture.add_node(1, 0, 0, 0)
        fixture.add_node(2, 2, 0, 0)
        fixture.add_material("steel", 200e9, 80e9, 7850)
        fixture.add_section("test section", 0.01, 1e-5, 1e-5, 2e-5)
        fixture.add_member(1, 1, 2, material="steel", section="test section")
        fixture.set_support(1, FIXED)
        with TemporaryDirectory() as directory:
            file = Path(directory) / "cantilever.json"
            fixture.save_json(str(file))
            self.open_model(file)
            self.window.ribbon.commands["Load Assignment"].trigger()
            panel = self.panel
            panel.selection.setCurrentIndex(choice_index(panel.selection, ("case", "LIVE")))
            panel.case.setCurrentIndex(panel.case.findData("LIVE"))
            panel.pick_node(2)

            def fill_assignment(dialog):
                self.assertIsInstance(dialog, AssignmentDialog)
                dialog.label.setText("Tip force")
                dialog.source.setText("Hand calculation benchmark")
                self.assertEqual(dialog.units.currentText(), "kN")
                dialog.magnitude.setValue(1)
                dialog.validate()

            self.run_editor("Add", fill_assignment)
            panel.calculate.click()
            self.wait_for_solver()
            expected = -1000 * 2**3 / (3 * 200e9 * 1e-5)
            tip = 6 * panel.result.index[2] + 2
            self.assertAlmostEqual(panel.result.U[tip], expected, places=10)
            vp = self.window.structural_viewport
            vp.select_member(1)
            self.assertEqual(panel.result_type.itemText(4), "Bending moment Z (Mz)")
            self.assertIn("Member 1", panel.inspector.toPlainText())
            vp.select_node(1)
            self.assertIn("FZ=+1.000", panel.inspector.toPlainText())
            panel.result_type.setCurrentText("Support reactions (FX, FY, FZ, MX, MY, MZ)")
            self.assertEqual(panel.result_table.rowCount(), 1)
            panel.result_type.setCurrentText("Support reaction (MY)")
            reaction = panel.result.reactions[6 * panel.result.index[1] + 4]
            self.assertAlmostEqual(float(panel.result_table.item(0, 2).text()), reaction / 1000)
            reaction_segments = vp._reaction_line.pos
            first = reaction_segments[1] - reaction_segments[0]
            second = reaction_segments[3] - reaction_segments[2]
            self.assertAlmostEqual(first[1], 0.)
            self.assertAlmostEqual(second[1], 0.)
            self.assertGreater(np.cross(first, second)[1] * reaction, 0.)
            panel.labels.setChecked(True)
            self.assertIsNotNone(panel.contour)

            def fill_combo(dialog):
                self.assertIsInstance(dialog, QDialog)
                dialog.findChild(QPlainTextEdit, "combination_applicability").setPlainText("Linear benchmark")
                dialog.findChild(QLineEdit, "combination_name").setText("Double live")
                dialog.findChild(QLineEdit, "combination_source").setText("Hand calculation case, factor 2")
                dialog.findChild(QLineEdit, "combination_verification").setText("Checked against fixture")
                dialog.findChild(QLineEdit, "combination_factor_LIVE").setText("2")
                next(b for b in dialog.findChildren(QPushButton) if b.text() == "OK").click()

            self.run_editor("New combination", fill_combo)
            self.assertIn("Checked against fixture", panel.case_info.toPlainText())
            self.assertIsNone(panel.result)
            panel.calculate.click()
            self.wait_for_solver()
            panel.selection.setCurrentIndex(choice_index(panel.selection, ("combo", "Double live")))
            panel.calculate.click()
            self.wait_for_solver()
            self.assertAlmostEqual(panel.result.U[tip], 2 * expected, places=10)
            panel.selection.setCurrentIndex(choice_index(panel.selection, ("case", "LIVE")))
            self.assertAlmostEqual(panel.result.U[tip], expected, places=10)

            panel.assignments.selectRow(0)
            panel.toggle_load()
            self.assertIsNone(panel.result)
            self.assertEqual(panel.result_table.rowCount(), 0)
            panel.assignments.selectRow(0)
            panel.toggle_load()

            def change_magnitude(dialog):
                dialog.magnitude.setValue(2)
                dialog.validate()

            panel.assignments.selectRow(0)
            self.run_editor("Edit", change_magnitude)
            panel.calculate.click()
            self.wait_for_solver()

            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
                self.window.ribbon.commands["Save Model"].trigger()
            saved = json.loads(file.read_text())
            self.assertEqual(len(saved["dashboard_loads"]["assignments"]), 1)
            self.assertAlmostEqual(panel.result.U[tip], 2 * expected, places=10)
            self.open_model(file)
            self.assertEqual(len(panel.system.assignments), 1)
            self.assertIsNone(panel.result)
            panel.calculate.click()
            self.wait_for_solver()

    def test_area_load_transfers_once_and_rejects_partial_members(self):
        fixture = StructuralModel()
        fixture.add_material("steel", 200e9, 80e9, 7850)
        fixture.add_section("test floor beam", .02, 2e-4, 2e-4, 2e-4)
        for index, x in enumerate((0, 5, 10), start=1):
            fixture.add_node(2*index-1, x, 0, 0)
            fixture.add_node(2*index, x, 4, 0)
            fixture.set_support(2*index-1, FIXED)
            fixture.add_member(index, 2*index-1, 2*index, material="steel",
                               section="test floor beam", group="FLOOR_BEAM")
        with TemporaryDirectory() as directory:
            file = Path(directory) / "deck.json"
            fixture.save_json(str(file))
            self.open_model(file)
        panel = self.panel
        self.window.ribbon.commands["Load Assignment"].trigger()
        panel.case.setCurrentIndex(panel.case.findData("SDL"))
        panel.selection.setCurrentIndex(choice_index(panel.selection, ("case", "SDL")))

        def fill_pressure(dialog):
            dialog.kind.setCurrentText("Deck pressure")
            dialog.label.setText("Benchmark pressure")
            dialog.source.setText("Rectangular deck hand calculation")
            self.assertEqual(dialog.units.currentText(), "kPa")
            dialog.magnitude.setValue(10)
            dialog.region.setText("0, 10, 0, 4, 0")
            dialog.validate()

        self.run_editor("Add", fill_pressure)
        panel.assignments.selectRow(0)
        panel.show_transfer()
        self.assertIn("400.0 kN", panel.details.toPlainText())
        for _ in range(2):
            panel.calculate.click()
            self.wait_for_solver()
            self.assertEqual(len(panel.snapshot.uniform_loads), 3)
            self.assertFalse(panel.snapshot.nodal_loads)
            self.assertAlmostEqual(panel.result.reactions.reshape(-1, 6)[:, 2].sum(), 400_000)
        panel.system.assignments[0].meta["region"]["y1"] = 3
        panel.edited()
        panel.calculate.click()
        self.assertIsNone(panel.result)
        self.assertIn("Partial-span", panel.status.text())

    def run_editor(self, label, edit):
        def execute(dialog):
            edit(dialog)
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            return dialog.result()
        with patch.object(QDialog, "exec", execute):
            tab = self.panel.tabs.widget(1 if label == 'New combination' else 0)
            next(b for b in tab.findChildren(QPushButton) if b.text() == label).click()

    def test_governing_case_vehicle_combination_and_exact_locations(self):
        model = StructuralModel()
        model.add_node(1, 0, 0, 0)
        model.add_node(2, 2, 0, 0)
        model.add_material("steel", 200e9, 80e9, 7850)
        model.add_section("test section", 0.01, 1e-5, 1e-5, 2e-5)
        model.add_member(1, 1, 2, material="steel", section="test section")
        model.set_support(1, FIXED)
        with TemporaryDirectory() as directory:
            file = Path(directory) / "envelope.json"
            model.save_json(str(file))
            self.open_model(file)
        panel = self.panel
        original = panel.system.add_assignment("LIVE", "nodal", "Upward test force",
                                               "Beam benchmark", 1, "kN", (0, 0, 1), target=2)
        panel.system.vehicles.append({"name": "Axle", "path": [1], "axles": [(0., 1.)],
                                      "reverse": False, "start": 0., "end": 2., "step": 1.})
        panel.system.combinations.append({"name": "Factored axle", "source": "Beam benchmark",
                                          "type": "strength", "applicability": "Linear test",
                                          "factors": {"LIVE": -1.}, "vehicle": "Axle",
                                          "vehicle_factor": 2.})
        panel.system.combinations.append({"name": "Inactive test", "source": "Beam benchmark",
                                          "type": "serviceability", "active": False,
                                          "factors": {"LIVE": 10.}})
        panel.edited()
        panel.selection.setCurrentIndex(choice_index(panel.selection, ("case", "LIVE")))
        env = panel.envelopes
        panel.tabs.setCurrentWidget(env.page)
        for i in range(env.cases.count()):
            item = env.cases.item(i)
            source = item.data(Qt.ItemDataRole.UserRole)
            self.assertNotEqual(source, ("combo", "Inactive test"))
            if source in (("case", "LIVE"), ("combo", "Factored axle")):
                item.setCheckState(Qt.CheckState.Checked)
        next(b for b in env.page.findChildren(QPushButton) if b.text() == "Run selected load sets").click()
        deadline = time.monotonic() + 20
        while self.window.analysis_runner.is_busy() and time.monotonic() < deadline:
            QTest.qWait(25)
        self.assertFalse(self.window.analysis_runner.is_busy())
        self.assertEqual(len(env.records), 2, env.status.text())
        from core.calculation_report import current_record

        for source in env.records:
            record = panel.result_sets[source]
            self.assertIs(current_record(model=self.window.model, key=source,
                                         run=panel.report_runs[source], record=record,
                                         stamp=panel.result_stamps[source]), record)
        env.metric.setCurrentText("Translational displacement (UZ)")
        lo, hi = env.values[2]
        expected = 1000 * 2**3 / (3 * 200e9 * 1e-5)
        self.assertAlmostEqual(lo.value, -3 * expected)
        self.assertAlmostEqual(hi.value, expected)
        self.assertEqual(lo.source, ("combo", "Factored axle"))
        self.assertEqual(hi.source, ("case", "LIVE"))
        self.assertEqual(lo.position, (2., 0., 0.))
        self.assertEqual(lo.vehicle_station, 2.)
        self.window.structural_viewport.select_node(2)
        self.assertIn("combination Factored axle", env.detail.toPlainText())
        self.assertIn("front axle 2.000 m", env.detail.toPlainText())
        env.metric.setCurrentText("Bending moment Y (My)")
        pair = env.values[1]
        controlling = max(pair, key=lambda result: abs(result.value))
        self.assertAlmostEqual(abs(controlling.value), 6000)
        self.assertEqual(controlling.position, 0.)
        self.assertEqual(controlling.vehicle_station, 2.)
        env.metric.setCurrentText("Support reaction (FZ)")
        self.assertEqual(set(env.values), {1})
        lo, hi = env.values[1]
        self.assertAlmostEqual(lo.value, -1000)
        self.assertAlmostEqual(hi.value, 3000)
        self.assertEqual(lo.source, ("case", "LIVE"))
        self.assertEqual(hi.source, ("combo", "Factored axle"))
        self.assertEqual(hi.position, (0., 0., 0.))
        self.assertIsNotNone(hi.vehicle_station)
        self.assertEqual(original.si_magnitude(), 1000)
        self.assertEqual(original.direction, (0, 0, 1))
        panel.tabs.setCurrentIndex(0)
        panel.tabs.setCurrentIndex(2)
        self.assertIsNotNone(panel.result)
        self.assertAlmostEqual(panel.result.U[6 * panel.result.index[2] + 2], expected)
        self.window.model.move_node(2, 3, 0, 0)
        self.assertFalse(env.records)
        self.assertEqual(env.table.rowCount(), 0)

    def open_model(self, file):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(file), "")):
            self.window.ribbon.commands["Load Model"].trigger()


if __name__ == "__main__":
    unittest.main()

