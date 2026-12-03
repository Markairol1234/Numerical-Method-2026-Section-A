"""Tests for the geometry-only bridge dashboard (window built, never shown).

Checks: bridge counts, GEOMETRY ONLY / NOT ANALYSIS READY warnings, Solve and
Validate disabled (no subprocess), no solver modules imported, no cube text
or force units shown, and NO file-writing side effects in protected folders.
"""
from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

PROTECTED = [Path(r"C:\Users\Maria Arianna\Desktop\rev03"),
             Path(r"C:\Users\Maria Arianna\Desktop\rev03_BACKUP_2026-10-25_1200"),
             Path(r"C:\Users\Maria Arianna\Desktop\rev03_bridge_importer_dev"),
             Path(r"C:\Users\Maria Arianna\Desktop\rev03_solver_adapter_dev"),
             Path(r"C:\Users\Maria Arianna\Desktop\Structural_Project_References")]
HOOK_COUNTER = "e9fda161-2cca-4070-80b2-0efb351a727c.nudges"   # documented exception
SOLVER_MODULES = ("cube_solver_rev3_samson", "cube_6m_Rev2", "rev3_dashboard_solver",
                  "frame3d_analysis", "prof_kernel", "prof_kernel_b", "frame_adapter")


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and p.name != HOOK_COUNTER:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class BridgeDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_dashboard as bd
        cls.bd = bd
        cls.w = bd.BridgeDashboard()          # constructed, not shown
        cls.after = snapshot()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def visible_texts(self):
        from PyQt6.QtGui import QAction
        from PyQt6.QtWidgets import QLabel
        texts = [self.w.windowTitle()]
        texts += [l.text() for l in self.w.findChildren(QLabel)]
        texts += [a.text() for a in self.w.findChildren(QAction)]
        texts += [self.w.unit_combo.itemText(i) for i in range(self.w.unit_combo.count())]
        texts += [self.w.visualization_combo.itemText(i)
                  for i in range(self.w.visualization_combo.count())]
        return texts

    def test_bridge_counts(self):
        d = self.w.model_data
        self.assertEqual((d["nodes"], d["members"]), (319, 852))
        self.assertEqual(len(d["node_records"]), 319)
        self.assertEqual(len(d["member_records"]), 852)
        self.assertEqual(d["supports"], [204, 232, 262, 290])
        self.assertIn("319 Nodes", self.w.model_card_value.text())
        self.assertIn("852 Members", self.w.model_card_value.text())
        self.assertEqual(self.w.model_tree.topLevelItem(0).text(0), "Nodes (319)")
        self.assertTrue(self.w.model_tree.topLevelItem(1).text(0).startswith("Members (852)"))

    def test_geometry_only_warnings(self):
        self.assertIn("GEOMETRY ONLY", self.w.windowTitle())
        self.assertIn("NOT ANALYSIS READY", self.w.windowTitle())
        banner = self.w.banner.text()
        for word in ("GEOMETRY ONLY", "NOT ANALYSIS READY", "Materials", "sections",
                     "support restraints", "loads", "NOT assigned", "arch span only"):
            self.assertIn(word, banner)
        self.assertIn("NOT ANALYSIS READY", self.w.scope_card_value.text())
        self.assertIn("UNASSIGNED", self.w.material_card_value.text())
        self.assertIn("No loads defined", self.w.load_count_card_value.text())
        self.assertEqual(self.w.model_data["status"], "GEOMETRY_ONLY_NOT_ANALYSIS_READY")

    def test_no_invented_properties(self):
        d = self.w.model_data
        self.assertTrue(all(r["section_id"] == "UNASSIGNED" for r in d["member_records"].values()))
        self.assertTrue(all(r["material_id"] == "UNASSIGNED" for r in d["member_records"].values()))
        texts = " ".join(self.visible_texts())
        self.assertNotIn("Pinned", texts)
        self.assertNotIn("kN", texts)
        self.assertNotIn("kip", texts)
        for t in self.visible_texts():
            self.assertNotIn("CUBE", t.upper(), t)

    def test_no_solver_modules_imported(self):
        loaded = [m for m in SOLVER_MODULES if m in sys.modules]
        self.assertEqual(loaded, [])
        self.assertIsNone(getattr(self.w, "model_for_3d", None))

    def test_no_file_writes_in_protected_folders(self):
        self.assertEqual(set(self.after) - set(self.before), set(), "new files appeared")
        changed = [p for p in self.before if self.after.get(p) != self.before[p]]
        self.assertEqual(changed, [], "files changed")

    def test_solve_and_validate_disabled(self):
        # Every action AND push button mentioning solve/validate (menu, toolbar
        # "▶  Solve", right-panel "▶  SOLVE MODEL") must be disabled.
        # (First version only matched text starting with "Solve" and missed
        #  the toolbar and push buttons; found in the real-window check.)
        import re
        from PyQt6.QtGui import QAction
        from PyQt6.QtWidgets import QPushButton
        word = re.compile(r"\b(solve|validate)\b", re.IGNORECASE)
        controls = {}
        for a in self.w.findChildren(QAction):
            if word.search(a.text()):
                controls[f"action {a.text()!r}"] = a.isEnabled()
        for b in self.w.findChildren(QPushButton):
            if word.search(b.text()) or "view results" in b.text().lower():
                controls[f"button {b.text()!r}"] = b.isEnabled()
        self.assertEqual(len(controls), 7, controls)   # 2 menu + 2 toolbar + 3 buttons
        self.assertFalse(any(controls.values()), controls)
        # Information items stay usable (first broad match disabled "Solver Scope").
        info = {a.text(): a.isEnabled() for a in self.w.findChildren(QAction)
                if a.text() in ("Solver Scope", "About", "Model Information",
                                "Analysis Results", "3D Model", "Show Console")}
        self.assertEqual(len(info), 6, info)
        self.assertTrue(all(info.values()), info)
        import rev3_dashboard_v27 as v27
        with mock.patch.object(v27.subprocess, "run") as run, \
                mock.patch.object(self.w, "_notify") as note:
            self.w.solve_model()
            self.w.validate_model()
            run.assert_not_called()
            self.assertEqual(note.call_count, 2)
        self.assertIn("DISABLED", self.w.solver_status.text())
        self.assertIn("DISABLED", self.w.validation_value.text())
        self.assertEqual([m for m in SOLVER_MODULES if m in sys.modules], [])

    def test_bridge_viewer_embedded_in_dashboard(self):
        native = self.w.bridge_viewer.canvas.native
        self.assertIs(native.window(), self.w)
        self.assertTrue(self.w.view_3d_button.isChecked())
        self.assertFalse(self.w.viewport_3d.isVisibleTo(self.w))
        self.assertEqual(len(self.w.bridge_viewer.sd.member_ids), 852)

    def test_selection_text_has_no_invented_data(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QTreeWidgetItem
        item = QTreeWidgetItem(["x"])
        item.setData(0, Qt.ItemDataRole.UserRole, "support:204")
        self.w.on_model_tree_item_clicked(item)
        self.assertIn("Restraint: TBD", self.w.selection_value.text())
        item.setData(0, Qt.ItemDataRole.UserRole, "member:1")
        self.w.on_model_tree_item_clicked(item)
        self.assertIn("UNASSIGNED", self.w.selection_value.text())


class Stage2LayoutTests(unittest.TestCase):
    """UI-only stage 2: legend/help outside the canvas, explorer filter and
    highlight, right-side tabs, diagnostics dock.  Status/warnings unchanged."""

    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_dashboard as bd
        cls.bd = bd
        cls.w = bd.BridgeDashboard()
        cls.after = snapshot()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def test_canvas_overlay_hidden_and_qt_legend_help_present(self):
        v = self.w.bridge_viewer
        self.assertTrue(all(not t.visible for t in v._overlay))
        legend = self.w.legend_label.text()
        for g in v.sd.group_colors:
            self.assertIn(g, legend)
        self.assertEqual(len(v.sd.group_colors), 11)
        self.assertIn("rotate", self.w.help_label.text())
        self.assertTrue(self.w.help_label.wordWrap())

    def test_tree_filter(self):
        self.w.tree_filter.setText("HANGER")
        tree = self.w.model_tree
        members = tree.topLevelItem(1)
        visible_groups = [members.child(k).text(0) for k in range(members.childCount())
                          if not members.child(k).isHidden()]
        self.assertEqual(visible_groups, ["HANGER (46)"])
        self.assertTrue(tree.topLevelItem(0).isHidden())     # Nodes hidden
        self.w.tree_filter.setText("")
        self.assertFalse(tree.topLevelItem(0).isHidden())

    def test_member_and_node_highlight(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QTreeWidgetItem
        item = QTreeWidgetItem(["x"])
        item.setData(0, Qt.ItemDataRole.UserRole, "member:521")
        self.w.on_model_tree_item_clicked(item)
        self.assertEqual(self.w.highlighted, ("member", 521))
        self.assertFalse(self.w._selection_marker.visible)
        item.setData(0, Qt.ItemDataRole.UserRole, "node:204")
        self.w.on_model_tree_item_clicked(item)
        self.assertEqual(self.w.highlighted, ("node", 204))
        self.assertTrue(self.w._selection_marker.visible)
        # geometry itself unchanged by highlighting
        self.assertEqual(self.w.bridge_viewer.sd.segments.shape, (1704, 3))

    def test_right_tabs_are_placeholders_without_data(self):
        tabs = self.w.right_tabs
        names = [tabs.tabText(i) for i in range(tabs.count())]
        self.assertEqual(names, ["Model", "Load Cases", "Combinations", "Results"])
        for i in (1, 2, 3):
            text = tabs.widget(i).text()
            self.assertTrue("none defined" in text or "none." in text, text)
            self.assertNotRegex(text, r"\d+(\.\d+)?\s*(kN|kPa|MPa|mm)\b")
        self.assertIn("not verified", tabs.widget(2).text())
        # existing cards survived the move into the Model tab
        self.assertIs(self.w.model_card_value.window(), self.w)
        self.assertIn("852 Members", self.w.model_card_value.text())

    def test_diagnostics_dock(self):
        lst = self.w.diagnostics_list
        lines = [lst.item(i).text() for i in range(lst.count())]
        joined = "\n".join(lines)
        for needed in ("GEOMETRY ONLY", "Sections UNASSIGNED for 852 of 852",
                       "Materials UNASSIGNED for 852 of 852", "Support restraints TBD at 4",
                       "No load cases", "releases not specified", "arch span only",
                       "disabled", "support_restraints_undefined"):
            self.assertIn(needed, joined)
        self.assertTrue(self.w.diagnostics_dock.isVisibleTo(self.w))

    def test_still_no_writes_and_controls_disabled(self):
        self.assertEqual(self.before, self.after)
        from PyQt6.QtWidgets import QPushButton
        btns = [b for b in self.w.findChildren(QPushButton)
                if "SOLVE MODEL" in b.text() or "VALIDATE MODEL" in b.text()
                or "VIEW RESULTS" in b.text()]
        self.assertEqual(len(btns), 3)
        self.assertFalse(any(b.isEnabled() for b in btns))


if __name__ == "__main__":
    unittest.main(verbosity=2)
