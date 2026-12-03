"""Phase 3.7 tests: confirmed usability fixes.

1 Explorer labels reachable (tooltip + horizontal scroll), 2 Diagnostics
rows reachable (tooltip + horizontal scroll), 3 Model tab grouping,
4 About text, 5 navy native caption on secondary windows.  Plus state
preservation and regression.  Window shown at a restored size."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402


class WorkbenchPhase37(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_camera as wcam
        import workbench_tables as wt
        cls.bw, cls.wcam, cls.wt = bw, wcam, wt
        cls.w = bw.BridgeWorkbench()
        cls.w.setGeometry(60, 60, 1250, 760)
        cls.w.show()
        cls.settle()

    @classmethod
    def tearDownClass(cls):
        for d in (cls.w.integrity_dialog, cls.w.readiness_dialog, cls.w.definitions_dialog):
            if d is not None:
                d.close()
        cls.w.close()

    @classmethod
    def settle(cls, n=8):
        for _ in range(n):
            cls.app.processEvents()
            time.sleep(0.02)

    def setUp(self):
        self.w.restore_display()
        self.w.clear_selection()
        self.w.tree_filter.clear()

    def items(self):
        from PyQt6.QtWidgets import QTreeWidgetItemIterator
        out, it = [], QTreeWidgetItemIterator(self.w.tree)
        while it.value():
            out.append(it.value())
            it += 1
        return out

    # --- 1 explorer ------------------------------------------------------
    def test_explorer_labels_reachable(self):
        t = self.w.tree
        items = self.items()
        self.assertTrue(items)
        self.assertTrue(all(i.toolTip(0) == i.text(0) for i in items))
        long_label = [i for i in items if i.text(0).startswith("Support locations")][0]
        long_label.setExpanded(True)
        self.settle()
        fm = t.fontMetrics()
        widest = max(fm.horizontalAdvance(i.text(0)) for i in items if not i.isHidden())
        self.assertGreater(widest, t.viewport().width())     # the case that used to clip
        self.assertGreater(t.horizontalScrollBar().maximum(), 0)          # now scrollable
        self.assertGreaterEqual(t.columnWidth(0), fm.horizontalAdvance(long_label.text(0)))
        self.w._populate_tree()                              # also after a rebuild (Reload)
        self.assertTrue(all(i.toolTip(0) == i.text(0) for i in self.items()))

    def test_explorer_still_filters_and_selects(self):
        w = self.w
        w.tree_filter.setText("HANGER")
        self.assertTrue(any(not i.isHidden() and i.text(0).startswith("HANGER") for i in self.items()))
        w.tree.setCurrentItem(w._tree_items[("member", 536)])
        self.assertEqual(w.selection, ("member", 536))

    # --- 2 diagnostics ---------------------------------------------------
    def test_diagnostics_rows_reachable(self):
        lst = self.w.diagnostics
        fm = lst.fontMetrics()
        texts = [lst.item(i).text() for i in range(lst.count())]
        self.assertTrue(all(lst.item(i).toolTip() == texts[i] for i in range(lst.count())))
        for i in range(lst.count()):
            self.assertGreaterEqual(lst.item(i).sizeHint().width(), fm.horizontalAdvance(texts[i]))
            self.assertEqual(lst.item(i).sizeHint().height(), 18)          # still compact
        self.assertGreater(max(fm.horizontalAdvance(t) for t in texts), lst.viewport().width())
        self.assertGreater(lst.horizontalScrollBar().maximum(), 0)        # now scrollable
        self.assertIn("[STATUS] GEOMETRY ONLY — NOT ANALYSIS READY", texts[0])
        self.assertEqual(self.w._integrity_item.toolTip(), self.w._integrity_item.text())

    # --- 3 ribbon grouping -----------------------------------------------
    def test_model_tab_groups(self):
        from PyQt6.QtWidgets import QLabel, QToolButton
        page = self.w.ribbon.widget(1).layout()
        groups = {}
        for i in range(page.count()):
            g = page.itemAt(i).widget()
            if g is None:
                continue
            cap = [l.text() for l in g.findChildren(QLabel) if l.objectName() == "ribbonGroupTitle"][0]
            groups[cap] = [b.text() for b in g.findChildren(QToolButton)]
        self.assertEqual(groups["Geometry"], ["Summary", "Supports", "Geometry Check"])
        self.assertEqual(groups["Inspection"], ["Data Integrity", "Model Readiness", "Definition Manager"])
        self.assertEqual(groups["Properties"], ["Materials", "Sections", "Restraints", "Releases", "Loads"])
        b = self.w.ribbon.buttons
        for k in ("Model/Data Integrity", "Model/Model Readiness", "Model/Definition Manager"):
            self.assertTrue(b[k].isEnabled() and b[k].property("available"), k)
        for k in ("Model/Materials", "Model/Sections", "Model/Loads"):
            self.assertFalse(b[k].isEnabled(), k)

    # --- 4 about ---------------------------------------------------------
    def test_about_text_current(self):
        with mock.patch.object(self.w, "_notify") as note:
            self.w.show_about()
        text = note.call_args.args[1]
        self.assertNotIn("Phase 2.1", text)
        self.assertIn("no structural solver is integrated", text)
        self.assertIn("GEOMETRY ONLY — NOT ANALYSIS READY", text)

    # --- 5 title bars ----------------------------------------------------
    @unittest.skipUnless(sys.platform == "win32", "Windows native caption only")
    def test_secondary_windows_get_navy_caption(self):
        w = self.w
        if not w.title_bar_result:
            self.skipTest("DWM caption attributes not available")
        w.show_data_integrity()
        w.show_model_readiness()
        w.show_definition_manager()
        ok = {"dark_mode": 0, "caption": 0, "text": 0}
        for name in ("integrityDialog", "readinessDialog", "definitionsDialog"):
            self.assertEqual(w.window_title_results.get(name), ok, name)
        from PyQt6.QtWidgets import QMessageBox
        with mock.patch.object(QMessageBox, "exec", return_value=0):
            w.show_model_info()                              # real _notify, no modal block
        boxes = [k for k in w.window_title_results if k == "Model Information"]
        self.assertEqual(boxes, ["Model Information"])
        self.assertEqual(w.window_title_results["Model Information"], ok)
        for d in (w.integrity_dialog, w.readiness_dialog, w.definitions_dialog):
            self.assertFalse(d.windowFlags() & self.bw.Qt.WindowType.FramelessWindowHint)
            d.close()

    def test_no_duplicate_windows(self):
        from PyQt6.QtWidgets import QDialog
        w = self.w
        for _ in range(2):
            w.show_data_integrity()
            w.show_model_readiness()
            w.show_definition_manager()
        dialogs = [d for d in w.findChildren(QDialog)
                   if d.objectName() in ("integrityDialog", "readinessDialog", "definitionsDialog")]
        self.assertEqual(sorted(d.objectName() for d in dialogs),
                         ["definitionsDialog", "integrityDialog", "readinessDialog"])
        for d in dialogs:
            d.close()

    # --- state preservation + regression ---------------------------------
    def test_state_preserved_by_changes(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.select(("member", 470))
        w.view_cube.buttons["side"].click()
        w.display_group.items()["DECK_WEB"].setCheckState(Qt.CheckState.Unchecked)
        w.set_triad_visible(False)
        w.member_table.sortItems(3, Qt.SortOrder.AscendingOrder)
        hh = w.member_table.horizontalHeader()

        def state():
            return (self.wcam.camera_state(w.viewer.view.camera), w.selection, set(w.display.hidden),
                    w.display.triad_visible, (hh.sortIndicatorSection(), hh.sortIndicatorOrder()),
                    w.current_view)
        before = state()
        w.diagnostics.horizontalScrollBar().setValue(w.diagnostics.horizontalScrollBar().maximum())
        w.tree.horizontalScrollBar().setValue(w.tree.horizontalScrollBar().maximum())
        w.show_definition_manager()
        w.definitions_dialog.close()
        with mock.patch.object(w, "_notify"):
            w.show_about()
        self.assertEqual(state(), before)
        w.member_table.sortItems(0, Qt.SortOrder.AscendingOrder)

    def test_regression_phase31_to_36(self):
        from PyQt6.QtCore import Qt, QUrl
        import numpy as np
        w = self.w
        for name in [n for row in self.wcam.VIEW_GRID for n in row]:
            w.view_cube.buttons[name].click()
            self.assertEqual(w.current_view, name)
        w.ribbon.buttons["View/Fit View"].click()
        w.ribbon.buttons["View/Reset View"].click()
        self.assertEqual(w.current_view, "default")
        w.display_group.items()["ARCH_CHORD"].setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(len(w.viewer.lines.pos), 2 * (852 - 112))
        w.ribbon.buttons["View/Show Axis Triad"].click()
        w.ribbon.buttons["View/Restore Display"].click()
        self.assertTrue(w.display.triad_visible)
        np.testing.assert_array_equal(np.asarray(w.viewer.lines.pos), w.data.scene.segments)
        w.select(("node", 204))
        w.props.anchorClicked.emit(QUrl("member:513"))
        self.assertEqual(w.selection, ("member", 513))
        rows = w.member_table.selectionModel().selectedRows(0)
        self.assertEqual(w.member_table.item(rows[0].row(), 0).data(self.wt.ID_ROLE), 513)
        w.ribbon.buttons["Model/Data Integrity"].click()
        self.assertEqual(w.integrity_tabs.tabText(1), "Source files (0 E · 0 W)")
        w.integrity_dialog.close()
        w.ribbon.buttons["Model/Model Readiness"].click()
        self.assertEqual(w.readiness.overall, "Incomplete — required model definitions are missing")
        w.readiness_dialog.close()
        w.ribbon.buttons["Model/Definition Manager"].click()
        self.assertEqual(w.def_summary.item(0, 2).text(), "0 / 852 (0%)")
        w.definitions_dialog.close()
        self.assertIn("NOT ANALYSIS READY", w.status_badge.text())

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
