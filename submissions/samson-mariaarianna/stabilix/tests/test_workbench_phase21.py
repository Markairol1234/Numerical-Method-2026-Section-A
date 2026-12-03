"""Phase 2.1 tests (UI polish): column sizing, selection panel layout,
styling tokens.  Behaviour is covered by the Phase 1 / Phase 2 tests."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402


class WorkbenchPhase21(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_tables as wt
        cls.bw, cls.wt = bw, wt
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.w.clear_selection()

    def test_columns_fit_headers_and_values(self):
        from PyQt6.QtGui import QFontMetrics
        for t in (self.w.node_table, self.w.member_table):
            fm = QFontMetrics(t.font())
            for c in range(t.columnCount() - 1):           # last column stretches
                head = t.horizontalHeaderItem(c).text()
                widest = max(fm.horizontalAdvance(t.item(r, c).text())
                             for r in range(t.rowCount()))
                self.assertGreaterEqual(t.columnWidth(c), max(widest, fm.horizontalAdvance(head)),
                                        (head, t.columnWidth(c)))
        mt = self.w.member_table
        ident = sum(mt.columnWidth(c) for c in range(3))  # ID / start / end compact
        self.assertLess(ident, mt.columnWidth(3) * 2.5)
        self.assertGreater(mt.columnWidth(3), mt.columnWidth(0))   # group gets room

    def test_numeric_alignment(self):
        from PyQt6.QtCore import Qt
        right = Qt.AlignmentFlag.AlignRight
        nt, mt = self.w.node_table, self.w.member_table
        for c in range(4):
            self.assertTrue(nt.item(0, c).textAlignment() & right.value)
            self.assertTrue(int(nt.horizontalHeaderItem(c).textAlignment()) & right.value)
        for c in range(3):
            self.assertTrue(int(mt.horizontalHeaderItem(c).textAlignment()) & right.value)
        self.assertFalse(int(mt.horizontalHeaderItem(3).textAlignment()) & right.value)

    def test_reload_keeps_user_column_widths_and_data(self):
        w = self.w
        w.member_table.setColumnWidth(3, 211)
        w.node_table.setColumnWidth(1, 97)
        w.reload_data()
        self.assertEqual(w.member_table.columnWidth(3), 211)
        self.assertEqual(w.node_table.columnWidth(1), 97)
        self.assertEqual((w.node_table.rowCount(), w.member_table.rowCount()), (319, 852))
        self.assertTrue(w.member_table.horizontalScrollBarPolicy() !=
                        __import__("PyQt6.QtCore", fromlist=["Qt"]).Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def test_selection_panel_sections(self):
        w = self.w
        w.select(("member", 470))
        html, text = w.props.toHtml(), w.props.toPlainText()
        for sec in ("CONNECTIVITY", "GEOMETRY", "PROPERTIES", "RESULTS"):
            self.assertIn(sec, text)
        m = w.data.member_rows[470]
        for line in (f"Start node: {m['start']}", f"End node: {m['end']}", f"Group: {m['group']}",
                     "PROPERTIES (NOT VERIFIED)", "Section: UNASSIGNED", "Material: UNASSIGNED",
                     "displacements"):
            self.assertIn(line, text)
        self.assertNotRegex(text, r"\d+(\.\d+)?\s*(kN|kPa|MPa|GPa)\b")
        w.select(("node", 204))
        text = w.props.toPlainText()
        for sec in ("COORDINATES", "CONNECTIVITY", "SUPPORT", "RESULTS"):
            self.assertIn(sec, text)
        self.assertIn("No structural response results exist", text)
        w.select(("node", 2))
        self.assertNotIn("SUPPORT", w.props.toPlainText())
        w.clear_selection()
        self.assertIn("Select a node or member", w.props.toPlainText())
        self.assertIn("<style>", self.wt.describe_html(w.data, None))

    def test_clear_button_follows_selection(self):
        w = self.w
        self.assertFalse(w.clear_sel_button.isEnabled())
        w.select(("member", 2))
        self.assertTrue(w.clear_sel_button.isEnabled())
        w.clear_sel_button.click()
        self.assertIsNone(w.selection)
        self.assertFalse(w.clear_sel_button.isEnabled())
        self.assertEqual(w.member_table.selectionModel().selectedRows(), [])

    def test_steel_blue_ui_selection_and_magenta_3d(self):
        css = self.w.styleSheet()
        self.assertIn(f"background: {self.bw.ACCENT}; color: #ffffff", css)
        self.assertIn("item:selected:!active", css)          # synced tables stay visible
        self.assertNotIn("#c026d3", css)                       # old magenta UI selection gone
        self.assertEqual(self.wt.HIGHLIGHT, (1.0, 0.0, 1.0, 1.0))   # 3D highlight unchanged
        self.w.select(("member", 5))
        k = self.w.data.scene.member_ids.index(5)
        np.testing.assert_allclose(np.asarray(self.w.viewer.lines.color)[2 * k], self.wt.HIGHLIGHT)
        self.w.clear_selection()
        np.testing.assert_array_equal(np.asarray(self.w.viewer.lines.color),
                                      self.w.data.scene.segment_colors())   # group colours kept

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
