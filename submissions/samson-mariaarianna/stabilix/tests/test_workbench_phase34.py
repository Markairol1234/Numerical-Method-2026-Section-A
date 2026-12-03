"""Phase 3.4 tests: read-only source-data audit.

Synthetic edge cases use temporary folders (deleted after each test).  UI
tests audit a temporary COPY of the real source folder, so the real source
files are never written."""
from __future__ import annotations

import hashlib
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402
import workbench_source_audit as A  # noqa: E402

NODES_OK = ("node_id,x_m,y_m,z_m,geometry_status\n"
            "1,0.0,0.0,0.0,X\n2,10.0,0.0,0.0,X\n3,10.0,5.0,0.0,X\n")
MEMBERS_OK = ("member_id,start_node,end_node,group,section_id,material_id\n"
              "1,1,2,CHORD,UNASSIGNED,UNASSIGNED\n2,2,3,WEB,UNASSIGNED,UNASSIGNED\n")
META_OK = '{"units": "m"}'


class TmpSource:
    def __init__(self, nodes=NODES_OK, members=MEMBERS_OK, meta=META_OK):
        self._tmp = tempfile.TemporaryDirectory(prefix="p34_")
        self.dir = Path(self._tmp.name)
        for name, text in (("nodes.csv", nodes), ("members.csv", members), ("model_metadata.json", meta)):
            if text is None:
                continue
            p = self.dir / name
            if isinstance(text, bytes):
                p.write_bytes(text)
            else:
                p.write_text(text, encoding="utf-8")

    def hashes(self):
        return {n: hashlib.sha256((self.dir / n).read_bytes()).hexdigest()
                for n in ("nodes.csv", "members.csv", "model_metadata.json") if (self.dir / n).is_file()}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self._tmp.cleanup()


def find(r, check, **kw):
    return [f for f in r.findings if f.check == check and all(getattr(f, k) == v for k, v in kw.items())]


LOADED_OK_N = {1: (0.0, 0.0, 0.0), 2: (10.0, 0.0, 0.0), 3: (10.0, 5.0, 0.0)}
LOADED_OK_M = {1: (1, 2, "CHORD", "UNASSIGNED", "UNASSIGNED"), 2: (2, 3, "WEB", "UNASSIGNED", "UNASSIGNED")}


# ======================================================================= pure audit
class SourceAuditTests(unittest.TestCase):
    def test_clean_source_and_exact_comparison(self):
        with TmpSource() as t:
            r = A.audit_source(t.dir, LOADED_OK_N, LOADED_OK_M, t.hashes())
            self.assertEqual([f for f in r.findings if f.severity != "INFO"], [])
            self.assertFalse(r.stale)
            self.assertEqual(r.counts["node"]["in_both"], 3)
            self.assertTrue(find(r, "comparison_summary", file="nodes.csv"))
            self.assertIn("match exactly", find(r, "comparison_summary", file="members.csv")[0].message)

    def test_duplicate_ids_every_occurrence_with_lines(self):
        nodes = NODES_OK + "2,99.0,0.0,0.0,X\n4,1,1,1,X\n2,10.0,0.0,0.0,X\n"     # node 2 at lines 3, 5, 7
        members = MEMBERS_OK + "1,1,3,CHORD,UNASSIGNED,UNASSIGNED\n"              # member 1 at lines 2, 4
        with TmpSource(nodes, members) as t:
            r = A.audit_source(t.dir)
            d2 = find(r, "duplicate_node_id", record_id=2)
            self.assertEqual(sorted(f.line for f in d2), [3, 5, 7])
            self.assertTrue(all("lines [3, 5, 7]" in f.message and "conflicting" in f.message for f in d2))
            self.assertTrue(all("importer loads line 3 only" in f.message for f in d2))
            self.assertTrue(all("does not assume" in f.message for f in d2))
            d1 = find(r, "duplicate_member_id", record_id=1)
            self.assertEqual(sorted(f.line for f in d1), [2, 4])
            self.assertTrue(all(f.severity == "ERROR" and f.file == "members.csv" for f in d1))

    def test_identical_duplicate_is_described_as_identical(self):
        with TmpSource(NODES_OK + "3,10.0,5.0,0.0,X\n") as t:
            d = find(A.audit_source(t.dir), "duplicate_node_id", record_id=3)
            self.assertEqual(len(d), 2)
            self.assertIn("identical values", d[0].message)

    def test_missing_and_malformed_fields(self):
        nodes = ("node_id,x_m,y_m,z_m,geometry_status\n1,0,0,0,X\n,1,1,1,X\n2,,0,0,X\n"
                 "3,1,1\n4,1,1,1,X,EXTRA\n2.5,0,0,0,X\n")
        with TmpSource(nodes) as t:
            r = A.audit_source(t.dir)
            self.assertEqual(find(r, "missing_field", line=3)[0].kind, "node")       # empty node_id
            self.assertIn("x_m missing", find(r, "missing_field", line=4)[0].message)
            self.assertEqual({f.line for f in find(r, "malformed_row")}, {5, 6})       # short / long rows
            self.assertIn("not an integer ID", find(r, "invalid_id", line=7)[0].message)
        with TmpSource("node_id,x_m,y_m\n1,0,0\n") as t:
            r = A.audit_source(t.dir)
            self.assertIn("['z_m']", find(r, "missing_columns", file="nodes.csv")[0].message)
        with TmpSource(members="member_id,start_node,end_node\n1,1,2\n") as t:
            r = A.audit_source(t.dir)
            self.assertEqual(find(r, "member_optional_columns")[0].severity, "WARNING")
            self.assertFalse(find(r, "missing_columns"))       # legitimate schema, not an error

    def test_invalid_numbers_and_non_finite(self):
        nodes = NODES_OK + "4,abc,0,0,X\n5,nan,0,0,X\n6,0,inf,0,X\n7,0,0,-inf,X\n"
        with TmpSource(nodes) as t:
            r = A.audit_source(t.dir)
            self.assertEqual(find(r, "invalid_number")[0].record_id, 4)
            self.assertEqual(sorted(f.record_id for f in find(r, "non_finite_coordinate")), [5, 6, 7])
            self.assertEqual(find(r, "non_finite_coordinate", record_id=5)[0].line, 6)

    def test_missing_endpoint_self_loop_zero_length(self):
        nodes = NODES_OK + "4,10.0,5.0,0.0,X\n"                    # same point as node 3
        members = MEMBERS_OK + ("3,2,999,WEB,UNASSIGNED,UNASSIGNED\n4,1,1,WEB,UNASSIGNED,UNASSIGNED\n"
                                "5,3,4,WEB,UNASSIGNED,UNASSIGNED\n6,x,2,WEB,U,U\n")
        with TmpSource(nodes, members) as t:
            r = A.audit_source(t.dir)
            f = find(r, "unresolved_endpoint", record_id=3)[0]
            self.assertEqual((f.severity, f.line), ("ERROR", 4))
            self.assertIn("[999]", f.message)
            self.assertEqual(find(r, "self_loop", record_id=4)[0].line, 5)
            z = find(r, "zero_length", record_id=5)[0]
            self.assertEqual((z.severity, z.line), ("ERROR", 6))
            self.assertIn("1e-09", z.message)
            self.assertEqual(find(r, "invalid_id", line=7)[0].file, "members.csv")
            self.assertTrue(find(r, "coincident_nodes"))

    def test_empty_files(self):
        with TmpSource(nodes="", members="member_id,start_node,end_node,group,section_id,material_id\n") as t:
            r = A.audit_source(t.dir)
            self.assertEqual(find(r, "empty_file", file="nodes.csv")[0].severity, "ERROR")
            self.assertEqual(find(r, "no_records", file="members.csv")[0].severity, "ERROR")

    def test_missing_unreadable_encoding_malformed_csv(self):
        with TmpSource(members=None) as t:
            r = A.audit_source(t.dir, LOADED_OK_N, LOADED_OK_M)
            self.assertEqual(find(r, "file_missing", file="members.csv")[0].severity, "ERROR")
            self.assertTrue(find(r, "comparison_unavailable", file="members.csv"))
            self.assertEqual(r.files["members.csv"], "missing")
            self.assertEqual(r.counts["node"]["in_both"], 3)             # nodes still compared
        with TmpSource(nodes=None) as t:
            (t.dir / "nodes.csv").mkdir()                                 # cannot be opened as a file
            r = A.audit_source(t.dir)
            self.assertEqual(find(r, "file_unreadable", file="nodes.csv")[0].severity, "ERROR")
        with TmpSource(nodes=b"node_id,x_m,y_m,z_m\n1,0,0,\xff\xfe\n") as t:
            r = A.audit_source(t.dir)
            self.assertIn("not valid UTF-8", find(r, "file_unreadable", file="nodes.csv")[0].message)
        with TmpSource(nodes="node_id,x_m,y_m,z_m\n1,0,0," + "9" * 200000 + "\n") as t:
            r = A.audit_source(t.dir)
            self.assertTrue(find(r, "malformed_csv", file="nodes.csv"))
        r = A.audit_source(Path(tempfile.gettempdir()) / "does_not_exist_p34")
        self.assertTrue(find(r, "source_dir_missing"))
        self.assertFalse(r.files)                                         # no fallback to other files

    def test_source_vs_loaded_discrepancies(self):
        loaded_n = {1: (0.0, 0.0, 0.0), 2: (10.0, 0.0, 0.5), 9: (1.0, 1.0, 1.0)}   # 3 missing, 9 extra, 2 differs
        loaded_m = {1: (1, 2, "CHORD", "UNASSIGNED", "UNASSIGNED"), 7: (1, 9, None, None, None)}
        with TmpSource() as t:
            r = A.audit_source(t.dir, loaded_n, loaded_m)
            self.assertEqual(find(r, "source_id_not_loaded", kind="node")[0].record_id, 3)
            self.assertEqual(find(r, "loaded_id_not_in_source", kind="node")[0].record_id, 9)
            mm = find(r, "value_mismatch", kind="node")
            self.assertEqual((mm[0].record_id, mm[0].line), (2, 3))
            self.assertEqual(find(r, "source_id_not_loaded", kind="member")[0].record_id, 2)
            self.assertEqual(find(r, "loaded_id_not_in_source", kind="member")[0].record_id, 7)
            c = r.counts["node"]
            self.assertEqual((c["source_rows"], c["loaded"], c["in_both"], c["source_only"],
                              c["loaded_only"], c["value_mismatches"]), (3, 3, 2, 1, 1, 1))
            self.assertTrue(all(f.dataset == A.COMPARISON for f in find(r, "value_mismatch")))

    def test_counts_with_rejected_and_duplicate_rows(self):
        nodes = NODES_OK + "2,99,0,0,X\n4,bad,0,0,X\n"
        with TmpSource(nodes) as t:
            r = A.audit_source(t.dir, LOADED_OK_N, LOADED_OK_M)
            c = r.counts["node"]
            self.assertEqual((c["source_rows"], c["source_ids"], c["duplicate_ids"], c["rows_not_loaded"]),
                             (5, 4, 1, 2))
            self.assertEqual(find(r, "source_id_not_loaded", record_id=4)[0].severity, "WARNING")
            self.assertIn("lines [3, 5]", find(r, "duplicate_resolved_at_load", record_id=2)[0].message)

    def test_changed_since_load_and_refresh(self):
        with TmpSource() as t:
            h = t.hashes()
            self.assertFalse(A.audit_source(t.dir, LOADED_OK_N, LOADED_OK_M, h).stale)
            (t.dir / "nodes.csv").write_text(NODES_OK + "4,1,1,1,X\n", encoding="utf-8")
            r = A.audit_source(t.dir, LOADED_OK_N, LOADED_OK_M, h)        # re-read from disk
            self.assertTrue(r.stale)
            self.assertIn("stale loaded model", find(r, "source_changed_since_load")[0].message)
            self.assertEqual(find(r, "source_id_not_loaded", kind="node")[0].record_id, 4)


# ======================================================================= real files (read-only)
class RealSourceAuditTests(unittest.TestCase):
    def test_real_source_matches_loaded_model(self):
        import workbench_core as core
        d = core.load_bridge()
        nodes, members, hashes, folder = A.loaded_from_bridge(d)
        self.assertEqual(Path(folder), core.BRIDGE_DIR.resolve())
        before = {n: hashlib.sha256((Path(folder) / n).read_bytes()).hexdigest()
                  for n in ("nodes.csv", "members.csv", "model_metadata.json")}
        r = A.audit_source(folder, nodes, members, hashes)
        self.assertEqual(r.files, {"nodes.csv": "read", "members.csv": "read", "model_metadata.json": "read"})
        self.assertEqual([f for f in r.findings if f.severity != "INFO"], [])
        self.assertFalse(r.stale)
        for kind, n in (("node", 319), ("member", 852)):
            c = r.counts[kind]
            self.assertEqual((c["source_rows"], c["loaded"], c["in_both"], c["duplicate_ids"],
                              c["value_mismatches"], c["rows_not_loaded"]), (n, n, n, 0, 0, 0))
        after = {n: hashlib.sha256((Path(folder) / n).read_bytes()).hexdigest() for n in before}
        self.assertEqual(before, after)


# ======================================================================= UI
class WorkbenchPhase34(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_camera as wcam
        import workbench_tables as wt
        cls.wcam, cls.wt = wcam, wt
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)
        cls.w.show()
        for _ in range(5):
            cls.app.processEvents()
            time.sleep(0.02)
        cls.real_dir = Path(cls.w.data.model.source_dir)

    @classmethod
    def tearDownClass(cls):
        if cls.w.integrity_dialog is not None:
            cls.w.integrity_dialog.close()
        cls.w.close()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="p34ui_")
        self.copy = Path(self._tmp.name) / "src"
        shutil.copytree(self.real_dir, self.copy)              # read the real files, write only the copy
        self.w.audit_source_dir = self.copy
        self.w.restore_display()
        self.w.clear_selection()

    def tearDown(self):
        self.w.audit_source_dir = None
        if self.w.integrity_dialog is not None:
            self.w.integrity_dialog.close()
        self._tmp.cleanup()

    def table_rows(self, t):
        return [[t.item(r, c).text() for c in range(t.columnCount())] for r in range(t.rowCount())]

    def state(self):
        w = self.w
        hh = w.member_table.horizontalHeader()
        return (self.wcam.camera_state(w.viewer.view.camera), w.selection, set(w.display.hidden),
                w.display.triad_visible, (hh.sortIndicatorSection(), hh.sortIndicatorOrder()),
                [w.member_table.item(r, 0).data(self.wt.ID_ROLE) for r in range(5)], w.current_view)

    def test_dialog_tabs_separate_datasets_real_copy(self):
        w = self.w
        w.ribbon.buttons["Model/Data Integrity"].click()
        tabs = w.integrity_tabs
        self.assertEqual([tabs.tabText(i).split(" (")[0] for i in range(tabs.count())],
                         ["Loaded model", "Source files", "Source vs loaded"])
        self.assertIs(tabs.widget(0), w.integrity_table)                  # Phase 3.3 table kept
        self.assertEqual(tabs.tabText(1), "Source files (0 E · 0 W)")
        src = self.table_rows(w.source_table)
        self.assertTrue(any(r[1] == "file_read" and r[2] == "nodes.csv" for r in src))
        self.assertIn("319 IDs in both", " ".join(r[5] for r in self.table_rows(w.comparison_table)))
        self.assertIn("value mismatches 0", w.comparison_counts.text())
        self.assertIn("files unchanged since load", w.audit_status.text())
        self.assertIn("loaded model is not reloaded", w.audit_status.text())
        note = w.integrity_dialog.findChildren(type(w.integrity_summary), "integrityNote")
        self.assertTrue(any("not a structural validation" in n.text() for n in note))

    def test_duplicates_in_source_copy_with_lines_and_selection(self):
        w = self.w
        with (self.copy / "nodes.csv").open("a", encoding="utf-8") as fh:
            fh.write("204,1.0,2.0,3.0,DUPLICATE_TEST\n")                   # line 321
        w.show_data_integrity()
        rows = self.table_rows(w.source_table)
        dup = [r for r in rows if r[1] == "duplicate_node_id"]
        self.assertEqual(sorted(int(r[3]) for r in dup), [205, 321])        # header is line 1
        self.assertTrue(all(r[4] == "node 204" and r[2] == "nodes.csv" for r in dup))
        self.assertIn("Source files (2 E", w.integrity_tabs.tabText(1))
        self.assertIn("changed since the model was loaded",
                      " ".join(r[5] for r in self.table_rows(w.comparison_table)))
        before_sel = w.selection
        r = [i for i, x in enumerate(rows) if x[1] == "duplicate_node_id"][0]
        w.source_table.cellDoubleClicked.emit(r, 5)                         # linked to loaded node 204
        self.assertEqual(w.selection, ("node", 204))
        self.assertNotEqual(before_sel, w.selection)

    def test_unlinkable_finding_has_no_target(self):
        from PyQt6.QtCore import Qt
        w = self.w
        with (self.copy / "members.csv").open("a", encoding="utf-8") as fh:
            fh.write("9001,1,99999,X,UNASSIGNED,UNASSIGNED\n")
        w.select(("member", 470))
        w.show_data_integrity()
        rows = self.table_rows(w.source_table)
        r = [i for i, x in enumerate(rows) if x[1] == "unresolved_endpoint"][0]
        self.assertIsNone(w.source_table.item(r, 4).data(Qt.ItemDataRole.UserRole))
        w.source_table.cellDoubleClicked.emit(r, 5)
        self.assertEqual(w.selection, ("member", 470))                      # nothing invented
        comp = self.table_rows(w.comparison_table)
        self.assertTrue(any(x[1] == "source_id_not_loaded" and x[4] == "member 9001" for x in comp))

    def test_missing_source_file_and_rerun_without_reload(self):
        w = self.w
        w.show_data_integrity()
        model_obj, inspector_obj = w.data.model, w.inspector
        (self.copy / "members.csv").unlink()
        w.audit_rerun.click()                                               # re-run from disk
        rows = self.table_rows(w.source_table)
        self.assertTrue(any(r[1] == "file_missing" and r[2] == "members.csv" and r[0] == "ERROR" for r in rows))
        self.assertIn("members.csv: missing", w.audit_status.text())
        self.assertIn("source not available", w.comparison_counts.text())
        self.assertIs(w.data.model, model_obj)                              # not reloaded
        self.assertIs(w.inspector, inspector_obj)
        self.assertEqual(len(w.data.member_rows), 852)
        shutil.copy2(self.real_dir / "members.csv", self.copy / "members.csv")
        w.audit_rerun.click()
        self.assertEqual(w.integrity_tabs.tabText(1), "Source files (0 E · 0 W)")
        w.audit_source_dir = Path(self._tmp.name) / "nowhere"               # folder missing
        w.audit_rerun.click()
        self.assertTrue(any(r[1] == "source_dir_missing" for r in self.table_rows(w.source_table)))

    def test_audit_preserves_display_and_selection_state(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.select(("member", 536))
        w.view_cube.buttons["iso_back_left"].click()
        w.display_group.items()["HANGER"].setCheckState(Qt.CheckState.Unchecked)
        w.set_triad_visible(False)
        w.member_table.sortItems(3, Qt.SortOrder.DescendingOrder)
        before = self.state()
        w.show_data_integrity()
        w.audit_rerun.click()
        w.integrity_tabs.setCurrentIndex(2)
        self.assertEqual(self.state(), before)
        self.assertFalse(w.sel_marker.visible)                              # hidden group stays hidden
        w.member_table.sortItems(0, Qt.SortOrder.AscendingOrder)

    def test_loaded_model_checks_unchanged(self):
        w = self.w
        w.show_data_integrity()
        self.assertIn("319 nodes · 852 members checked", w.integrity_summary.text())
        rows = self.table_rows(w.integrity_table)
        self.assertTrue(all(r[0] == "INFO" and r[3] == "importer" for r in rows))
        self.assertIn("0 errors, 0 warnings", w._integrity_item.text())

    def test_regression_phase31_to_33(self):
        from PyQt6.QtCore import Qt, QUrl
        w = self.w
        for name in [n for row in self.wcam.VIEW_GRID for n in row]:
            w.view_cube.buttons[name].click()
            self.assertEqual(w.current_view, name)
        w.ribbon.buttons["View/Fit View"].click()
        w.ribbon.buttons["View/Reset View"].click()
        self.assertEqual(w.current_view, "default")
        w.display_group.items()["DECK_WEB"].setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(len(w.viewer.lines.pos), 2 * (852 - 114))
        w.ribbon.buttons["View/Restore Display"].click()
        np.testing.assert_array_equal(np.asarray(w.viewer.lines.pos), w.data.scene.segments)
        w.select(("node", 204))
        w.props.anchorClicked.emit(QUrl("member:511"))
        self.assertEqual(w.selection, ("member", 511))
        self.assertIn("Geometric length:", w.props.toPlainText())
        self.assertIn("NOT ANALYSIS READY", w.status_badge.text())

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
