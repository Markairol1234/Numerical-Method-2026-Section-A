"""Phase 3.8 fix tests (F1, F2, F3 from the Phase 3.8 audit).

F1  an open Model Readiness window is rebuilt when Data Integrity runs a newer
    source audit (it must not keep showing an older VERIFIED as current).
F2  File > Reload Data re-applies the Explorer filter to the rebuilt tree.
F3  load status is worded as unknown / not represented, never "none defined".

The failing audit reads a modified temporary COPY of the source folder; the
original source files are never written."""
from __future__ import annotations

import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402

OLD_LOAD_WORDING = ("None defined", "No load cases or load combinations defined")


class WorkbenchPhase38Fixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_camera as wcam
        import workbench_core as core
        cls.bw, cls.wcam, cls.core = bw, wcam, core
        cls.w = bw.BridgeWorkbench()
        cls.w.setGeometry(60, 60, 1250, 760)
        cls.w.show()
        cls.settle()

    @classmethod
    def tearDownClass(cls):
        cls.w.audit_source_dir = None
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
        self.w.audit_source_dir = None
        self.w.restore_display()
        self.w.clear_selection()
        self.w.tree_filter.clear()

    # --- helpers ---------------------------------------------------------
    def tree_items(self):
        from PyQt6.QtWidgets import QTreeWidgetItemIterator
        out, it = [], QTreeWidgetItemIterator(self.w.tree)
        while it.value():
            out.append(it.value())
            it += 1
        return out

    def readiness_row(self, title):
        t = self.w.readiness_table
        for r in range(t.rowCount()):
            if t.item(r, 0).text() == title:
                return t.item(r, 1).text(), t.item(r, 2).text()
        self.fail(f"no readiness row {title!r}")

    def broken_copy(self):
        """Temporary copy of the source folder with one member row whose end
        node does not exist (the original files are only read)."""
        tmp = tempfile.TemporaryDirectory(prefix="wb38_")
        self.addCleanup(tmp.cleanup)
        copy = Path(tmp.name) / "src"
        shutil.copytree(Path(self.w.data.model.source_dir), copy)
        with (copy / "members.csv").open("a", encoding="utf-8") as fh:
            fh.write("9001,1,99999,X,UNASSIGNED,UNASSIGNED\n")
        return copy

    def view_state(self):
        hh = self.w.member_table.horizontalHeader()
        return (self.wcam.camera_state(self.w.viewer.view.camera), self.w.selection,
                set(self.w.display.hidden), self.w.display.triad_visible,
                (hh.sortIndicatorSection(), hh.sortIndicatorOrder()), self.w.current_view)

    # --- F1 --------------------------------------------------------------
    def test_f1_open_readiness_refreshed_by_newer_failed_audit(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QDialog
        w = self.w
        w.select(("member", 470))
        w.display_group.items()["DECK_WEB"].setCheckState(Qt.CheckState.Unchecked)
        w.show_model_readiness()
        self.settle()
        self.assertEqual(self.readiness_row("Source-data audit")[0], "VERIFIED")   # initial
        self.assertIn("Source audit <b", w.readiness_overview.text())
        self.assertIn(">VERIFIED</b> · Loaded-model", w.readiness_overview.text())
        before_state = self.view_state()

        w.audit_source_dir = self.broken_copy()          # runtime attribute only
        w.show_data_integrity()                          # newer audit (fails)
        self.settle()
        import workbench_source_audit as audit
        self.assertGreater(w.source_audit.severity_counts(audit.SOURCE)["ERROR"], 0)
        self.assertTrue(w.integrity_tabs.tabText(1).startswith("Source files (1 E"))
        self.assertTrue(w.readiness_dialog.isVisible())
        status, evidence = self.readiness_row("Source-data audit")
        self.assertEqual(status, "FAILED")               # refreshed, not stale
        self.assertIn(w.source_audit.finished_at, evidence)  # from the newest audit
        self.assertIn(">FAILED</b> · Loaded-model", w.readiness_overview.text())
        self.assertNotIn(">VERIFIED</b> · Loaded-model", w.readiness_overview.text())
        self.assertEqual(w.readiness.get("source_audit").status, "FAILED")
        self.assertEqual(self.view_state(), before_state)   # nothing unrelated changed

        # the Data Integrity button path refreshes it too (back to the real files)
        w.audit_source_dir = None
        w.audit_rerun.click()
        self.settle()
        self.assertEqual(self.readiness_row("Source-data audit")[0], "VERIFIED")
        # single-window reuse is unchanged
        dialogs = [d for d in w.findChildren(QDialog)
                   if d.objectName() in ("integrityDialog", "readinessDialog")]
        self.assertEqual(sorted(d.objectName() for d in dialogs),
                         ["integrityDialog", "readinessDialog"])
        w.integrity_dialog.close()
        w.readiness_dialog.close()

    def test_f1_reassess_button_still_rereads_disk(self):
        w = self.w
        w.show_model_readiness()
        self.assertEqual(self.readiness_row("Source-data audit")[0], "VERIFIED")
        w.audit_source_dir = self.broken_copy()
        w.readiness_rerun.click()                        # must re-run the audit itself
        self.assertEqual(self.readiness_row("Source-data audit")[0], "FAILED")
        w.audit_source_dir = None
        w.readiness_rerun.click()
        self.assertEqual(self.readiness_row("Source-data audit")[0], "VERIFIED")
        w.readiness_dialog.close()

    def test_f1_closed_readiness_reassesses_on_open(self):
        w = self.w
        w.show_model_readiness()
        w.readiness_dialog.close()
        w.audit_source_dir = self.broken_copy()
        w.show_data_integrity()
        w.integrity_dialog.close()
        w.show_model_readiness()                         # reopening re-runs the audit
        self.assertEqual(self.readiness_row("Source-data audit")[0], "FAILED")
        w.audit_source_dir = None
        w.readiness_dialog.close()

    # --- F2 --------------------------------------------------------------
    def test_f2_reload_keeps_and_reapplies_filter(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.tree_filter.setText("HANGER")
        expected = [(i.text(0), i.isHidden()) for i in self.tree_items()]
        w.display_group.items()["ARCH_WEB"].setCheckState(Qt.CheckState.Unchecked)
        cam = self.wcam.camera_state(w.viewer.view.camera)
        w.select(("member", 536))
        w.reload_data()
        self.assertEqual(w.tree_filter.text(), "HANGER")
        items = self.tree_items()
        visible = [i for i in items if not i.isHidden()]
        self.assertLess(len(visible), len(items))        # not everything shown
        self.assertEqual([(i.text(0), i.isHidden()) for i in items], expected)

        def related(item):                               # item, an ancestor or a descendant
            p = item
            while p is not None:
                if "hanger" in p.text(0).lower():
                    return True
                p = p.parent()
            return any(related(item.child(k)) for k in range(item.childCount()))
        self.assertTrue(all(related(i) for i in visible))
        self.assertTrue(any(i.text(0).startswith("HANGER") for i in visible))
        # unchanged behaviour: selection cleared, display and camera kept
        self.assertIsNone(w.selection)
        self.assertEqual(w.display.hidden, {"ARCH_WEB"})
        self.assertEqual(self.wcam.camera_state(w.viewer.view.camera), cam)
        w.tree_filter.clear()
        self.assertTrue(all(not i.isHidden() for i in self.tree_items()))

    def test_f2_reload_with_empty_filter_shows_all(self):
        self.w.reload_data()
        self.assertTrue(all(not i.isHidden() for i in self.tree_items()))

    # --- F3 --------------------------------------------------------------
    def test_f3_core_wording(self):
        spec = dict(self.core.tree_spec(self.w.data))
        self.assertEqual(spec["Loads"],
                         ["Unknown — not represented in the loaded model (no load data structure)"])
        loads = [t for s, t in self.core.diagnostics(self.w.data) if "load" in t.lower()
                 and t.startswith("Loads")]
        self.assertEqual(len(loads), 1)
        self.assertIn("UNKNOWN", loads[0])
        self.assertIn("not verified absent", loads[0])
        self.assertIn("force units not defined", loads[0])

    def test_f3_ui_wording_consistent(self):
        w = self.w
        top = [w.tree.topLevelItem(i) for i in range(w.tree.topLevelItemCount())
               if w.tree.topLevelItem(i).text(0) == "Loads"][0]
        child = [top.child(i).text(0) for i in range(top.childCount())]
        self.assertEqual(len(child), 1)
        self.assertTrue(child[0].startswith("Unknown"))
        self.assertEqual(top.child(0).toolTip(0), child[0])
        diag = [w.diagnostics.item(i).text() for i in range(w.diagnostics.count())]
        self.assertTrue(any(t.startswith("[WARNING] Loads UNKNOWN") for t in diag))
        shown = " ".join([i.text(0) for i in self.tree_items()] + diag)
        for old in OLD_LOAD_WORDING:
            self.assertNotIn(old, shown)
        for phrase in ("zero load", "no loads", "loads: none"):
            self.assertNotIn(phrase, shown.lower())
        # Readiness and Definition Manager say the same thing
        w.show_model_readiness()
        self.assertEqual(self.readiness_row("Loads & load cases")[0], "UNKNOWN")
        w.readiness_dialog.close()
        w.show_definition_manager()
        self.assertEqual(w.def_summary.item(3, 1).text(), "Unknown")
        self.assertIn("Unknown", w.def_text["loads"].text())
        w.definitions_dialog.close()
        # after Reload the new wording is kept
        w.reload_data()
        self.assertNotIn("None defined", " ".join(i.text(0) for i in self.tree_items()))

    def test_f3_other_terminology_unchanged(self):
        spec = dict(self.core.tree_spec(self.w.data))
        self.assertEqual(spec["Materials / Sections"], ["Materials: UNASSIGNED — not verified",
                                                        "Sections: UNASSIGNED — not verified"])
        diag = [t for _, t in self.core.diagnostics(self.w.data)]
        self.assertIn("Sections UNASSIGNED for 852 of 852 members", diag)
        self.assertIn("Materials UNASSIGNED for 852 of 852 members", diag)
        self.assertIn("Support restraints TBD at 4 locations (nodes 204, 232, 262, 290)", diag)

    # --- safety ----------------------------------------------------------
    def test_zz_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
