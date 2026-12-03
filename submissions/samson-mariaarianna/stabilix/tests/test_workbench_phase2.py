"""Phase 2 tests for bridge_workbench.py: Node / Member tables and
synchronized selection (explorer <-> tables <-> 3D highlight <-> properties).

Selections are driven through the widgets' own signal paths
(QTableWidget.selectRow, QTreeWidget.setCurrentItem), not by calling the
handlers directly.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402


class WorkbenchPhase2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_tables as wt
        cls.wt = wt
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1500, 850)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        from PyQt6.QtCore import Qt
        self.w.tree_filter.clear()
        self.w.clear_selection()
        self.w.node_table.sortItems(0, Qt.SortOrder.AscendingOrder)
        self.w.member_table.sortItems(0, Qt.SortOrder.AscendingOrder)

    # helpers
    def headers(self, t):
        return [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]

    def row_of(self, t, oid):
        for r in range(t.rowCount()):
            if t.item(r, 0).data(self.wt.ID_ROLE) == oid:
                return r
        raise AssertionError(oid)

    def selected_ids(self, t):
        return [t.item(i.row(), 0).data(self.wt.ID_ROLE)
                for i in t.selectionModel().selectedRows(0)]

    def tree_key(self):
        it = self.w.tree.currentItem()
        sel = self.w.tree.selectedItems()
        return sel[0].data(0, self.wt.ID_ROLE) if sel and it is sel[0] else None

    # --- tables --------------------------------------------------------
    def test_node_table_all_rows_from_source(self):
        t, d = self.w.node_table, self.w.data
        self.assertEqual(self.headers(t), ["Node ID", "X (m)", "Y (m)", "Z (m)"])
        self.assertTrue(t.horizontalHeader().isVisibleTo(t))
        self.assertEqual(t.rowCount(), 319)
        seen = set()
        for r in range(t.rowCount()):
            nid = t.item(r, 0).data(self.wt.ID_ROLE)
            n = d.node_rows[nid]
            seen.add(nid)
            self.assertEqual(t.item(r, 0).text(), str(nid))
            for c, a in ((1, "x"), (2, "y"), (3, "z")):
                self.assertEqual(t.item(r, c).text(), f"{n[a]:.3f}")
                self.assertEqual(t.item(r, c).data(self.wt.SORT_ROLE), n[a])
        self.assertEqual(seen, set(d.node_rows))
        self.assertEqual(seen, set(d.model.nodes))

    def test_member_table_all_rows_from_source(self):
        t, d = self.w.member_table, self.w.data
        self.assertEqual(self.headers(t), ["Member ID", "Start Node", "End Node",
                                           "Member Group", "Section", "Material"])
        self.assertEqual(t.rowCount(), 852)
        seen = set()
        for r in range(t.rowCount()):
            mid = t.item(r, 0).data(self.wt.ID_ROLE)
            m = d.model.members[mid]
            seen.add(mid)
            self.assertEqual([t.item(r, c).text() for c in range(6)],
                             [str(mid), str(m.start_node), str(m.end_node), m.group,
                              m.section_id, m.material_id])
        self.assertEqual(seen, set(d.model.members))
        # sections / materials are shown exactly as the source states them
        self.assertEqual({t.item(r, 4).text() for r in range(852)}, {"UNASSIGNED"})
        self.assertEqual({t.item(r, 5).text() for r in range(852)}, {"UNASSIGNED"})

    def test_tables_read_only_single_row_selection(self):
        from PyQt6.QtWidgets import QAbstractItemView as V
        for t in (self.w.node_table, self.w.member_table):
            self.assertEqual(t.editTriggers(), V.EditTrigger.NoEditTriggers)
            self.assertEqual(t.selectionBehavior(), V.SelectionBehavior.SelectRows)
            self.assertEqual(t.selectionMode(), V.SelectionMode.SingleSelection)
            self.assertTrue(t.isSortingEnabled())

    def test_sorting_is_numeric_and_keeps_id_mapping(self):
        from PyQt6.QtCore import Qt
        t, d = self.w.node_table, self.w.data
        t.sortItems(0, Qt.SortOrder.DescendingOrder)
        self.assertEqual([t.item(r, 0).text() for r in range(3)], ["319", "318", "317"])
        t.sortItems(3, Qt.SortOrder.DescendingOrder)                 # by Z
        zs = [t.item(r, 3).data(self.wt.SORT_ROLE) for r in range(t.rowCount())]
        self.assertEqual(zs, sorted(zs, reverse=True))
        for r in range(t.rowCount()):                                # row still = same node
            nid = t.item(r, 0).data(self.wt.ID_ROLE)
            self.assertEqual(t.item(r, 3).text(), f"{d.node_rows[nid]['z']:.3f}")
        mt = self.w.member_table
        mt.sortItems(3, Qt.SortOrder.AscendingOrder)                 # by group (text)
        for r in range(mt.rowCount()):
            mid = mt.item(r, 0).data(self.wt.ID_ROLE)
            self.assertEqual(mt.item(r, 1).text(), str(d.member_rows[mid]["start"]))
            self.assertEqual(mt.item(r, 3).text(), d.member_rows[mid]["group"])

    def test_splitter_kept_and_tables_independent(self):
        from PyQt6.QtCore import Qt
        sp = self.w.tables_split
        self.assertEqual(sp.orientation(), Qt.Orientation.Vertical)
        self.assertIs(self.w.node_table.parentWidget().parentWidget(), sp)
        self.assertIsNot(self.w.node_table.verticalScrollBar(),
                         self.w.member_table.verticalScrollBar())
        for t in (self.w.node_table, self.w.member_table):
            self.assertNotEqual(t.verticalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.assertFalse(sp.childrenCollapsible())

    # --- synchronized selection ---------------------------------------
    def test_select_from_node_table(self):
        w, t = self.w, self.w.node_table
        t.selectRow(self.row_of(t, 204))                   # real signal path
        self.assertEqual(w.selection, ("node", 204))
        self.assertEqual(self.tree_key(), ("node", 204))
        self.assertEqual(self.selected_ids(w.member_table), [])
        self.assertIn("NODE 204", w.props.toPlainText())
        self.assertIn("restraint TBD", w.props.toPlainText())
        self.assertTrue(w.sel_marker.visible)
        k = w.data.scene.node_ids.index(204)
        np.testing.assert_allclose(w.sel_marker._data["a_position"][0], w.data.scene.positions[k])

    def test_select_from_member_table_highlights_member(self):
        w, t = self.w, self.w.member_table
        t.selectRow(self.row_of(t, 5))
        self.assertEqual(w.selection, ("member", 5))
        self.assertEqual(self.tree_key(), ("member", 5))
        self.assertEqual(self.selected_ids(w.node_table), [])
        k = w.data.scene.member_ids.index(5)
        cols = np.asarray(w.viewer.lines.color)
        np.testing.assert_allclose(cols[2 * k:2 * k + 2], [self.wt.HIGHLIGHT] * 2)
        others = np.delete(cols, [2 * k, 2 * k + 1], axis=0)
        self.assertTrue(np.all(others[:, 3] == self.wt.DIM_ALPHA))
        m = w.data.member_rows[5]
        self.assertIn(f"Start node: {m['start']}", w.props.toPlainText())
        self.assertIn("Section: UNASSIGNED", w.props.toPlainText())

    def test_select_from_tree_updates_tables(self):
        w = self.w
        w.tree.setCurrentItem(w._tree_items[("member", 700)])
        self.assertEqual(w.selection, ("member", 700))
        self.assertEqual(self.selected_ids(w.member_table), [700])
        w.tree.setCurrentItem(w._tree_items[("node", 12)])
        self.assertEqual(w.selection, ("node", 12))
        self.assertEqual(self.selected_ids(w.node_table), [12])
        self.assertEqual(self.selected_ids(w.member_table), [])
        # support leaves map to their node
        sup = [it for k, it in w._tree_items.items() if k == ("node", 232)][0]
        self.assertEqual(sup.data(0, self.wt.ID_ROLE), ("node", 232))

    def test_selection_after_sorting_selects_correct_row(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.node_table.sortItems(1, Qt.SortOrder.DescendingOrder)
        w.member_table.sortItems(3, Qt.SortOrder.DescendingOrder)
        w.select(("node", 37))
        self.assertEqual(self.selected_ids(w.node_table), [37])
        w.select(("member", 400))
        self.assertEqual(self.selected_ids(w.member_table), [400])
        r = w.member_table.currentRow()
        self.assertEqual(w.member_table.item(r, 0).text(), "400")

    def test_invalid_and_empty_selections_clear(self):
        w = self.w
        for bad in (("node", 9999), ("member", 0), ("beam", 1), ("member", "5"),
                    ("node", True), "node:5", 42, None):
            w.select(("node", 10))
            self.assertFalse(w.select(bad), bad)
            self.assertIsNone(w.selection, bad)
            self.assertEqual(self.selected_ids(w.node_table), [], bad)
            self.assertFalse(w.sel_marker.visible, bad)
            self.assertIn("No selection", w.props.toPlainText())
        # clicking a non-object explorer row (a group header) clears it too
        w.select(("member", 3))
        w.tree.setCurrentItem(w.tree.topLevelItem(1))
        self.assertIsNone(w.selection)
        self.assertEqual(self.selected_ids(w.member_table), [])
        # emptying a table selection clears
        w.select(("member", 3))
        w.member_table.clearSelection()
        self.assertIsNone(w.selection)

    def test_no_recursive_signals(self):
        w = self.w
        with mock.patch.object(w, "select", wraps=w.select) as sel:
            w.node_table.selectRow(self.row_of(w.node_table, 50))
            self.assertEqual(sel.call_count, 1)
            w.tree.setCurrentItem(w._tree_items[("member", 20)])
            self.assertEqual(sel.call_count, 2)
            w.member_table.selectRow(self.row_of(w.member_table, 21))
            self.assertEqual(sel.call_count, 3)
        self.assertFalse(w._syncing)
        self.assertEqual(w.selection, ("member", 21))

    def test_highlight_does_not_rebuild_geometry(self):
        w, sd = self.w, self.w.viewer.sd
        pos0, seg0 = sd.positions.copy(), sd.segments.copy()
        with mock.patch.object(w.viewer.lines, "set_data",
                               wraps=w.viewer.lines.set_data) as sdata:
            w.select(("member", 9))
            w.select(("member", 10))
            w.select(("node", 4))           # restores colours once
            w.select(("node", 5))           # no line update needed
            w.clear_selection()
        self.assertEqual(sdata.call_count, 3)
        for c in sdata.call_args_list:
            self.assertEqual(set(c.kwargs), {"color"})          # colours only
            self.assertEqual(c.args, ())
        np.testing.assert_array_equal(np.asarray(w.viewer.lines.color), w._base_colors)
        self.assertTrue(np.array_equal(sd.positions, pos0))
        self.assertTrue(np.array_equal(sd.segments, seg0))

    def test_filtered_out_tree_item_does_not_break_selection(self):
        w = self.w
        w.tree_filter.setText("HANGER")
        w.select(("node", 1))                                  # hidden in the tree
        self.assertEqual(w.selection, ("node", 1))
        self.assertEqual(self.selected_ids(w.node_table), [1])
        self.assertEqual(w.tree.selectedItems(), [])

    def test_clear_selection_command_and_escape_key(self):
        from vispy.util import keys
        w = self.w
        self.assertTrue(w.ribbon.buttons["Select/Clear Selection"].isEnabled())
        w.select(("member", 1))
        w.ribbon.buttons["Select/Clear Selection"].click()
        self.assertIsNone(w.selection)
        w.select(("node", 2))
        w.viewer.canvas.events.key_press(key=keys.Key("Escape"), text="", modifiers=())
        self.assertIsNone(w.selection)

    def test_properties_do_not_fabricate(self):
        w = self.w
        texts = []
        for key in (("node", 204), ("node", 1), ("member", 1), ("member", 852)):
            w.select(key)
            texts.append(w.props.toPlainText())
        joined = "\n".join(texts)
        self.assertNotRegex(joined, r"\d+(\.\d+)?\s*(kN|kPa|MPa|GPa|kg|mm2|mm4)\b")
        self.assertIn("No forces, stresses or results exist", joined)
        n204 = w.data.node_rows[204]
        self.assertIn(f"X = {n204['x']:.6f} m", texts[0])
        self.assertNotIn("Support LOCATION", texts[1])
        self.assertTrue(re.search(r"Geometric length: [\d.]+ m", texts[2]))

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
