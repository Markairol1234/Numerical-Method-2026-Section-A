"""Phase 3.9 fix tests: atomic File > Reload Data guard (findings R1-R5).

The workbench under test is loaded from a TEMPORARY COPY of the source folder
(core.load_bridge is redirected for this test class only); each test edits that
copy, never the original files.  A changed source must be refused before
anything in the session changes; an equivalent source must still reload."""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402

import workbench_core as core  # noqa: E402

SRC = core.BRIDGE_DIR
ORIG_LOAD = core.load_bridge


def rewrite_csv(path: Path, fn):
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    path.write_text("\n".join(fn(lines)) + "\n", encoding="utf-8")


def edit_row(first_field, col, value):
    def fn(lines):
        out = []
        for line in lines:
            f = line.split(",")
            if f[0] == first_field:
                f[col] = value(f[col]) if callable(value) else value
                line = ",".join(f)
            out.append(line)
        return out
    return fn


class ReloadGuardBase(unittest.TestCase):
    @classmethod
    def settle(cls, n=6):
        for _ in range(n):
            cls.app.processEvents()
            time.sleep(0.02)


class ReloadGuardChangedSource(ReloadGuardBase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        cls.tmp = tempfile.TemporaryDirectory(prefix="wb39_")
        cls.src = Path(cls.tmp.name) / "src"
        shutil.copytree(SRC, cls.src)
        cls.patch = mock.patch.object(core, "load_bridge",
                                      side_effect=lambda *a, **k: ORIG_LOAD(cls.src))
        cls.patch.start()
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_camera as wcam
        cls.bw, cls.wcam = bw, wcam
        cls.w = bw.BridgeWorkbench()
        cls.w.setGeometry(60, 60, 1250, 760)
        cls.w.show()
        cls.settle()

    @classmethod
    def tearDownClass(cls):
        w = cls.w
        w.audit_source_dir = None
        for d in (w.integrity_dialog, w.readiness_dialog, w.definitions_dialog):
            if d is not None:
                d.close()
        w.close()
        cls.patch.stop()
        cls.tmp.cleanup()

    def setUp(self):
        shutil.rmtree(self.src)                          # pristine copy for every test
        shutil.copytree(SRC, self.src)
        w = self.w
        w.audit_source_dir = None
        with mock.patch.object(w, "_notify") as note:
            self.assertTrue(w.reload_data())             # equivalent -> applied
        note.assert_not_called()
        w.restore_display()
        w.tree_filter.clear()
        w.clear_selection()

    # --- helpers ---------------------------------------------------------
    def tree_items(self):
        from PyQt6.QtWidgets import QTreeWidgetItemIterator
        out, it = [], QTreeWidgetItemIterator(self.w.tree)
        while it.value():
            out.append(it.value())
            it += 1
        return out

    def table_ids(self, t):
        return [t.item(r, 0).text() for r in range(t.rowCount())]

    def diag_texts(self):
        return [self.w.diagnostics.item(i).text() for i in range(self.w.diagnostics.count())]

    def state(self):
        import numpy as np
        w = self.w
        hh = w.member_table.horizontalHeader()
        return {
            "data": id(w.data), "inspector": id(w.inspector), "selection": w.selection,
            "filter": w.tree_filter.text(),
            "tree": [(i.text(0), i.isHidden()) for i in self.tree_items()],
            "tree_items": id(w._tree_items), "node_items": id(w._node_items),
            "member_items": id(w._member_items),
            "node_rows": self.table_ids(w.node_table), "member_rows": self.table_ids(w.member_table),
            "selected_rows": [i.row() for i in w.member_table.selectionModel().selectedRows(0)],
            "sort": (hh.sortIndicatorSection(), hh.sortIndicatorOrder()),
            "hidden": set(w.display.hidden), "triad": w.display.triad_visible,
            "camera": self.wcam.camera_state(w.viewer.view.camera), "view": w.current_view,
            "member_index": dict(w._member_index), "node_index": dict(w._node_index),
            "lines": np.asarray(w.viewer.lines.pos).tobytes(),
            "marker": w.sel_marker.visible,
            "panel": w.props.toPlainText(), "status_counts": w.status_counts.text(),
            "legend": w.legend.text(),
            "diagnostics": [t for t in self.diag_texts() if "Reload Data refused" not in t],
            "integrity": (w.integrity_summary.text(), [w.integrity_tabs.tabText(i) for i in range(3)],
                          w.audit_status.text()),
            "readiness": (w.readiness_overview.text(), w.readiness_overall.text()),
            "definitions": [w.def_summary.item(r, c).text() for r in range(w.def_summary.rowCount())
                            for c in range(w.def_summary.columnCount()) if w.def_summary.item(r, c)],
            "windows": (w.integrity_dialog.isVisible(), w.readiness_dialog.isVisible(),
                        w.definitions_dialog.isVisible()),
        }

    def busy_session(self):
        """A non-default session state, with every inspection window open."""
        from PyQt6.QtCore import Qt
        w = self.w
        w.view_cube.buttons["side"].click()
        w.member_table.sortItems(3, Qt.SortOrder.DescendingOrder)
        w.display_group.items()["DECK_WEB"].setCheckState(Qt.CheckState.Unchecked)
        w.set_triad_visible(False)
        w.tree_filter.setText("HANGER")
        w.show_data_integrity()
        w.show_model_readiness()
        w.show_definition_manager()
        w.select(("member", 536))
        self.settle()

    def refused(self, edit):
        """Apply `edit` to the source copy, reload, and return (result, reasons
        message text, notify mock)."""
        edit(self.src)
        with mock.patch.object(self.w, "_notify") as note:
            result = self.w.reload_data()
        return result, note

    # --- scenarios -------------------------------------------------------
    SCENARIOS = {
        "node coordinate": (lambda d: rewrite_csv(d / "nodes.csv", edit_row("38", 3, lambda z: str(float(z) + 40))),
                            "node coordinates changed: 38"),
        "member removed": (lambda d: rewrite_csv(d / "members.csv",
                                                 lambda ls: [l for l in ls if not l.startswith("536,")]),
                           "members removed: 536"),
        "node added": (lambda d: rewrite_csv(d / "nodes.csv",
                                             lambda ls: ls + ["9001,250.0,0.0,200.0,CONCEPTUAL_INTERPOLATION"]),
                       "nodes added: 9001"),
        "member added": (lambda d: rewrite_csv(d / "members.csv",
                                               lambda ls: ls + ["9001,212,39,HANGER,UNASSIGNED,UNASSIGNED"]),
                         "members added: 9001"),
        "connectivity": (lambda d: rewrite_csv(d / "members.csv", edit_row("536", 2, "39")),
                         "member connectivity changed: 536"),
        "group": (lambda d: rewrite_csv(d / "members.csv", edit_row("536", 3, "ARCH_WEB")),
                  "member group changed: 536"),
        "section text": (lambda d: rewrite_csv(d / "members.csv", edit_row("536", 4, "S1")),
                         "member section / material text changed: 536"),
        "support restraint": (lambda d: rewrite_csv(d / "supports.csv", edit_row("204", 1, "PINNED")),
                              "support locations or restraint text changed"),
        "metadata": (lambda d: (d / "model_metadata.json").write_text(json.dumps(
            dict(json.loads((d / "model_metadata.json").read_text(encoding="utf-8-sig")),
                 name="Sydney Harbour Bridge (edited)"), indent=2), encoding="utf-8"),
            "model metadata changed"),
    }

    # 2-5: every controlled change is refused, with the specific reason
    def test_changed_sources_are_refused_with_reason(self):
        for name, (edit, reason) in self.SCENARIOS.items():
            with self.subTest(name):
                shutil.rmtree(self.src)
                shutil.copytree(SRC, self.src)
                data_before = self.w.data
                result, note = self.refused(edit)
                self.assertFalse(result)
                self.assertIs(self.w.data, data_before)
                note.assert_called_once()
                self.assertIn(f"• {reason}", note.call_args.args[1])

    # 6: refusal changes nothing in the session
    def test_refusal_leaves_whole_session_unchanged(self):
        self.busy_session()
        for name, (edit, _) in self.SCENARIOS.items():
            with self.subTest(name):
                shutil.rmtree(self.src)
                shutil.copytree(SRC, self.src)
                before = self.state()
                self.assertEqual(before["selection"], ("member", 536))
                result, _ = self.refused(edit)
                self.assertFalse(result)
                self.assertEqual(self.state(), before)
        for d in (self.w.integrity_dialog, self.w.readiness_dialog, self.w.definitions_dialog):
            d.close()

    # 7: an ID added on disk never enters the model, so selecting it cannot fail
    def test_added_ids_never_enter_the_model(self):
        from PyQt6.QtCore import QUrl
        w = self.w
        self.refused(self.SCENARIOS["node added"][0])
        self.refused(self.SCENARIOS["member added"][0])
        for kind, rows, items, index in (("node", w.data.node_rows, w._node_items, w._node_index),
                                         ("member", w.data.member_rows, w._member_items, w._member_index)):
            self.assertNotIn(9001, rows)
            self.assertNotIn(9001, items)
            self.assertNotIn(9001, index)
            self.assertNotIn((kind, 9001), w._tree_items)
        w.select(("member", 470))
        self.assertFalse(w.select(("member", 9001)))      # refused as unknown, no exception
        self.assertIsNone(w.selection)
        w.props.anchorClicked.emit(QUrl("node:9001"))     # link path: also just ignored
        self.assertIsNone(w.selection)
        self.assertNotIn("Node 9001", [i.text(0) for i in self.tree_items()])

    # 8: after a refused removal the 3D marker still marks the right member
    def test_existing_member_still_highlights_correct_member(self):
        import numpy as np
        w = self.w
        self.refused(self.SCENARIOS["member removed"][0])
        seen = []
        orig = w.sel_marker.set_data
        with mock.patch.object(w.sel_marker, "set_data",
                               side_effect=lambda pos, *a, **k: (seen.append(np.asarray(pos, float)),
                                                                 orig(pos, *a, **k))):
            for mid in (536, 537, 600, 850):
                w.select(("member", mid))
                r = w.data.member_rows[mid]
                exp = np.array([[w.data.node_rows[n][c] for c in "xyz"] for n in (r["start"], r["end"])])
                np.testing.assert_allclose(seen[-1], exp, atol=1e-4)
                self.assertTrue(w.props.toPlainText().startswith(f"MEMBER {mid}"))
                k = w._member_index[mid]
                self.assertEqual(w.data.scene.member_ids[k], mid)

    # 9: clear, persistent message
    def test_refusal_message_and_persistent_notice(self):
        w = self.w
        result, note = self.refused(self.SCENARIOS["node coordinate"][0])
        title, text = note.call_args.args
        self.assertEqual(title, "Reload Data — not applied")
        for phrase in ("source files changed", "keeps its previously loaded model",
                       "Restart the workbench to load the changed files", "no structural analysis was performed"):
            self.assertIn(phrase, text)
        for wrong in ("corrupt", "invalid", "analysis ready", "verified"):
            self.assertNotIn(wrong, text.lower().replace("not applied", ""))
        rows = [t for t in self.diag_texts() if "Reload Data refused" in t]
        self.assertEqual(len(rows), 1)
        self.assertTrue(self.diag_texts()[1].startswith("[WARNING] Reload Data refused"))
        self.assertIn("restart the workbench", rows[0])
        self.assertEqual(w._reload_item.toolTip(), rows[0])
        w.select(("member", 470)); w.clear_selection()   # still there after other actions
        self.assertEqual(len([t for t in self.diag_texts() if "Reload Data refused" in t]), 1)
        self.refused(self.SCENARIOS["member removed"][0])   # second refusal: same row, updated
        rows = [t for t in self.diag_texts() if "Reload Data refused" in t]
        self.assertEqual(len(rows), 1)
        self.assertIn("members removed: 536", rows[0])
        self.assertIn("Reload Data refused", w.ribbon.buttons["File/Reload Data"].toolTip()
                      .replace("the reload is refused", "Reload Data refused"))
        # files restored -> an equivalent reload is applied and the notice goes away
        shutil.rmtree(self.src)
        shutil.copytree(SRC, self.src)
        with mock.patch.object(w, "_notify") as n2:
            self.assertTrue(w.reload_data())
        n2.assert_not_called()
        self.assertFalse(any("Reload Data refused" in t for t in self.diag_texts()))

    # unreadable source: refused without an exception
    def test_unreadable_source_refused_without_exception(self):
        w = self.w
        data_before = w.data
        result, note = self.refused(lambda d: (d / "nodes.csv").unlink())
        self.assertFalse(result)
        self.assertIs(w.data, data_before)
        note.assert_called_once()
        self.assertEqual((w.node_table.rowCount(), w.member_table.rowCount()), (319, 852))

    # 1 (A): equivalent source still reloads, existing behaviour kept
    def test_equivalent_reload_applied_with_existing_behaviour(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.tree_filter.setText("HANGER")
        w.display_group.items()["ARCH_WEB"].setCheckState(Qt.CheckState.Unchecked)
        w.select(("member", 536))
        cam = self.wcam.camera_state(w.viewer.view.camera)
        old = w.data
        with mock.patch.object(w, "_notify") as note:
            self.assertTrue(w.reload_data())
        note.assert_not_called()
        self.assertIsNot(w.data, old)                      # fresh, equivalent data applied
        self.assertEqual(self.bw.reload_differences(old, w.data), [])
        self.assertIsNone(w.selection)                     # documented: selection cleared
        self.assertEqual(w.tree_filter.text(), "HANGER")   # Phase 3.8 F2
        visible = [i for i in self.tree_items() if not i.isHidden()]
        self.assertLess(len(visible), len(self.tree_items()))
        self.assertEqual(w.display.hidden, {"ARCH_WEB"})
        self.assertEqual(self.wcam.camera_state(w.viewer.view.camera), cam)
        self.assertIn("Bridge files re-read", w.statusBar().currentMessage())

    def test_byte_only_change_is_equivalent(self):
        """Line endings changed: file bytes and hashes differ, every loaded
        value is the same, so the reload is applied (no needless refusal)."""
        p = self.src / "nodes.csv"
        raw = p.read_bytes()
        p.write_bytes(raw.replace(b"\r\n", b"\n") if b"\r\n" in raw else raw.replace(b"\n", b"\r\n"))
        old = self.w.data
        with mock.patch.object(self.w, "_notify") as note:
            self.assertTrue(self.w.reload_data())
        note.assert_not_called()
        self.assertNotEqual(old.model.source_hashes_before, self.w.data.model.source_hashes_before)

    # D: Phase 3.8 behaviour still intact
    def test_phase38_fixes_intact(self):
        w = self.w
        w.show_model_readiness()
        broken = Path(self.tmp.name) / "broken"
        if broken.exists():
            shutil.rmtree(broken)
        shutil.copytree(SRC, broken)
        with (broken / "members.csv").open("a", encoding="utf-8") as fh:
            fh.write("9001,1,99999,X,UNASSIGNED,UNASSIGNED\n")
        w.audit_source_dir = broken
        w.show_data_integrity()                            # F1: open readiness refreshed
        t = w.readiness_table
        status = [t.item(r, 1).text() for r in range(t.rowCount())
                  if t.item(r, 0).text() == "Source-data audit"][0]
        self.assertEqual(status, "FAILED")
        w.audit_source_dir = None
        w.integrity_dialog.close(); w.readiness_dialog.close()
        loads = [w.tree.topLevelItem(i) for i in range(w.tree.topLevelItemCount())
                 if w.tree.topLevelItem(i).text(0) == "Loads"][0]
        self.assertTrue(loads.child(0).text(0).startswith("Unknown"))   # F3
        from PyQt6.QtWidgets import QDialog
        for _ in range(2):
            w.show_data_integrity(); w.show_model_readiness(); w.show_definition_manager()
        names = sorted(d.objectName() for d in w.findChildren(QDialog)
                       if d.objectName() in ("integrityDialog", "readinessDialog", "definitionsDialog"))
        self.assertEqual(names, ["definitionsDialog", "integrityDialog", "readinessDialog"])
        for d in (w.integrity_dialog, w.readiness_dialog, w.definitions_dialog):
            d.close()
        w.tree.setCurrentItem(w._tree_items[("member", 455)])          # selection sync
        rows = w.member_table.selectionModel().selectedRows(0)
        self.assertEqual(w.member_table.item(rows[0].row(), 0).text(), "455")
        self.assertTrue(w.props.toPlainText().startswith("MEMBER 455"))

    def test_zz_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


class ReloadGuardRealSource(ReloadGuardBase):
    """The real, unchanged source files still reload without any notice."""

    def test_real_source_reload_applied(self):
        from PyQt6.QtWidgets import QApplication
        type(self).app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        w = bw.BridgeWorkbench()
        w.show()
        self.settle()
        try:
            with mock.patch.object(w, "_notify") as note:
                self.assertTrue(w.reload_data())
            note.assert_not_called()
            self.assertFalse(any("Reload Data refused" in w.diagnostics.item(i).text()
                                 for i in range(w.diagnostics.count())))
            self.assertEqual((w.data.nodes, w.data.members), (319, 852))
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
