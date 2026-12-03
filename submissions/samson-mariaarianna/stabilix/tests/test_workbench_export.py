"""Tests for the Node / Member table CSV export (2026-11-04, written before the code).

The export writes exactly what the table displays (header labels, cell text,
current row order; coordinates are the 3-decimal display text), as UTF-8 with
a BOM.  Cancel writes nothing.  Paths inside the protected folders or the
project's _backups folder are refused.  The native Save dialog is patched;
files are only written to a temporary folder.
"""
from __future__ import annotations

import csv
import hashlib
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200",
                                "rev03_bridge_importer_dev", "rev03_solver_adapter_dev",
                                "rev03_verification", "Structural_Project_References")]
BACKUPS = DEV / "_backups"
SOLVER_MODULES = ("cube_solver_rev3_samson", "cube_6m_Rev2", "rev3_dashboard_solver",
                  "rev3_dashboard_v27", "frame3d_analysis", "prof_kernel", "prof_kernel_b",
                  "frame_adapter")
BOM = b"\xef\xbb\xbf"


def snapshot():
    out = {}
    for root in PROTECTED + [BACKUPS]:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def displayed(table):
    heads = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    rows = [[table.item(r, c).text() for c in range(table.columnCount())]
            for r in range(table.rowCount())]
    return heads, rows


class ExportModule(unittest.TestCase):
    """The pure functions (no window)."""

    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import workbench_export as wexp
        import workbench_tables as wt
        cls.wexp, cls.wt = wexp, wt

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def small_table(self, rows):
        from PyQt6.QtWidgets import QTableWidgetItem
        t = self.wt.make_table(("Name", "Note"))
        t.setRowCount(len(rows))
        for r, cells in enumerate(rows):
            for c, text in enumerate(cells):
                t.setItem(r, c, QTableWidgetItem(text))
        return t

    # --- content and encoding ------------------------------------------
    def test_special_characters_round_trip(self):
        rows = [["Pylon, NW", 'He said "x"'], ["line\nbreak", "Ø 500 – σ ✓"],
                ["", "  spaces  "], ["=1+1", "-24.500"]]
        t = self.small_table(rows)
        heads, got = self.wexp.table_snapshot(t)
        self.assertEqual(heads, ["Name", "Note"])
        self.assertEqual(got, rows)
        out = self.dir / "special.csv"
        n = self.wexp.write_csv(out, heads, got)
        self.assertEqual(n, len(rows))
        self.assertEqual(read_csv(out), [heads] + rows)     # values unchanged, not escaped

    def test_utf8_bom(self):
        out = self.dir / "bom.csv"
        self.wexp.write_csv(out, ["Ünïcode"], [["σ"]])
        raw = out.read_bytes()
        self.assertTrue(raw.startswith(BOM))
        self.assertFalse(raw[3:].startswith(BOM))            # exactly one BOM
        self.assertEqual(raw[3:].decode("utf-8").splitlines()[0], "Ünïcode")
        self.assertEqual(self.wexp.ENCODING, "utf-8-sig")

    def test_empty_cell_exported_as_empty_text(self):
        from PyQt6.QtWidgets import QTableWidgetItem
        t = self.wt.make_table(("A", "B"))
        t.setRowCount(1)
        t.setItem(0, 0, QTableWidgetItem("x"))               # (0, 1) has no item
        self.assertEqual(self.wexp.table_snapshot(t), (["A", "B"], [["x", ""]]))

    def test_existing_file_is_replaced(self):
        out = self.dir / "again.csv"
        out.write_text("old content", encoding="utf-8")
        self.wexp.write_csv(out, ["A"], [["new"]])
        self.assertEqual(read_csv(out), [["A"], ["new"]])

    # --- failure leaves nothing behind ---------------------------------
    def test_write_failure_leaves_no_file(self):
        out = self.dir / "fail.csv"
        with mock.patch.object(self.wexp.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.wexp.write_csv(out, ["A"], [["1"]])
        self.assertFalse(out.exists())
        self.assertEqual(list(self.dir.iterdir()), [])       # temporary file removed

    def test_write_failure_keeps_existing_target_unchanged(self):
        out = self.dir / "keep.csv"
        out.write_bytes(b"original")
        with mock.patch.object(self.wexp.os, "replace", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                self.wexp.write_csv(out, ["A"], [["1"]])
        self.assertEqual(out.read_bytes(), b"original")
        self.assertEqual([p.name for p in self.dir.iterdir()], ["keep.csv"])

    # --- path rules ------------------------------------------------------
    def test_protected_paths_refused(self):
        bad = [DESK / "rev03" / "x.csv",
               DESK / "rev03" / "sub" / "deeper" / "x.csv",
               Path(str(DESK / "REV03" / "X.CSV")),
               DESK / "rev03" / ".." / "rev03" / "x.csv",
               BACKUPS / "x.csv",
               BACKUPS / "2026-10-30_pathb_stage4_complete_checkpoint" / "x.csv"]
        bad += [p / "x.csv" for p in PROTECTED]
        for p in bad:
            problem = self.wexp.export_path_problem(p)
            self.assertIsNotNone(problem, str(p))
            self.assertIn("protected", problem.lower(), str(p))
            self.assertFalse(p.exists(), str(p))

    def test_case_insensitive_even_for_folders_not_yet_created(self):
        root = self.dir / "Protected_Root"                    # does not exist on disk
        for p in (self.dir / "protected_root" / "x.csv", self.dir / "PROTECTED_ROOT" / "x.csv"):
            self.assertIsNotNone(self.wexp.export_path_problem(p, protected=[root]), str(p))
        self.assertIsNone(self.wexp.export_path_problem(self.dir / "other" / "x.csv",
                                                        protected=[root]))

    def test_relative_path_into_protected_refused(self):
        import os
        rel = Path("..") / "rev03" / "x.csv"                  # from the project folder
        old = Path.cwd()
        os.chdir(str(DEV))
        try:
            self.assertIsNotNone(self.wexp.export_path_problem(rel))
        finally:
            os.chdir(str(old))

    def test_allowed_paths(self):
        for p in (self.dir / "nodes.csv", DESK / "rev03_exports" / "x.csv",
                  DESK / "rev03x.csv", DEV / "exports" / "x.csv"):
            self.assertIsNone(self.wexp.export_path_problem(p), str(p))
        self.assertTrue(self.wexp.PROTECTED_DIRS)
        self.assertIn(BACKUPS, [Path(p) for p in self.wexp.PROTECTED_DIRS])

    def test_extension_rules(self):
        self.assertIsNotNone(self.wexp.export_path_problem(self.dir / "x.txt"))
        self.assertIsNone(self.wexp.export_path_problem(self.dir / "x.CSV"))
        self.assertEqual(self.wexp.with_csv_suffix(str(self.dir / "x")), str(self.dir / "x.csv"))
        self.assertEqual(self.wexp.with_csv_suffix(str(self.dir / "x.csv")), str(self.dir / "x.csv"))
        self.assertEqual(self.wexp.with_csv_suffix(str(self.dir / "x.txt")), str(self.dir / "x.txt"))

    def test_empty_path_refused(self):
        self.assertIsNotNone(self.wexp.export_path_problem(""))

    def test_module_imports_only_stdlib(self):
        src = (DEV / "workbench_export.py").read_text(encoding="utf-8")
        mods = set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M))
        self.assertLessEqual(mods, {"__future__", "csv", "os", "tempfile", "pathlib", "typing"})


class ExportCommands(unittest.TestCase):
    """The two File-tab commands in the running window (dialog patched)."""

    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in sys.modules
                           if m in SOLVER_MODULES or m.startswith("frame_solver")}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        cls.bw = bw
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1500, 850)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def run_export(self, kind, path):
        with mock.patch.object(self.bw.QFileDialog, "getSaveFileName",
                               return_value=(str(path), "CSV files (*.csv)")) as dlg, \
                mock.patch.object(self.w, "_notify") as note:
            result = self.w.export_table_csv(kind)
        return result, dlg, note

    # --- buttons ----------------------------------------------------------
    def test_buttons_enabled_wired_with_tooltips(self):
        b = self.w.ribbon.buttons
        for key in ("File/Nodes CSV", "File/Members CSV"):
            self.assertTrue(b[key].isEnabled(), key)
            self.assertTrue(b[key].property("available"), key)
            tip = b[key].toolTip()
            self.assertFalse(tip.startswith("Unavailable"), key)
            self.assertIn("displayed", tip, key)
            self.assertIn("row order", tip, key)
            self.assertIn("UTF-8", tip, key)
        self.assertIn("3 decimals", b["File/Nodes CSV"].toolTip())

    def test_placeholders_still_disabled(self):
        b = self.w.ribbon.buttons
        for k in ("File/Save Project", "File/Report PDF", "Analysis/Solve", "Results/Reactions"):
            self.assertFalse(b[k].isEnabled(), k)

    # --- content ------------------------------------------------------------
    def test_node_export_matches_display_and_source(self):
        out = self.dir / "nodes.csv"
        result, dlg, note = self.run_export("nodes", out)
        self.assertEqual(result, str(out))
        rows = read_csv(out)
        self.assertEqual(rows[0], ["Node ID", "X (m)", "Y (m)", "Z (m)"])
        self.assertEqual(len(rows) - 1, 319)
        self.assertEqual(rows, [displayed(self.w.node_table)[0]] + displayed(self.w.node_table)[1])
        data = self.w.data                                   # independent: 3-decimal text
        for r in rows[1:]:
            n = data.node_rows[int(r[0])]
            self.assertEqual(r[1:], [f"{n['x']:.3f}", f"{n['y']:.3f}", f"{n['z']:.3f}"])
        self.assertTrue(out.read_bytes().startswith(BOM))
        self.assertIn("319", note.call_args.args[1])

    def test_member_export_matches_display(self):
        out = self.dir / "members.csv"
        self.run_export("members", out)
        rows = read_csv(out)
        heads, body = displayed(self.w.member_table)
        self.assertEqual(rows[0], ["Member ID", "Start Node", "End Node", "Member Group",
                                   "Section", "Material"])
        self.assertEqual(rows, [heads] + body)
        self.assertEqual(len(body), 852)

    def test_export_follows_user_sort(self):
        from PyQt6.QtCore import Qt
        t = self.w.node_table
        t.sortItems(3, Qt.SortOrder.DescendingOrder)          # user clicks "Z (m)" twice
        try:
            out = self.dir / "sorted.csv"
            self.run_export("nodes", out)
            rows = read_csv(out)[1:]
            self.assertEqual(rows, displayed(t)[1])
            z = [float(r[3]) for r in rows]
            self.assertEqual(z, sorted(z, reverse=True))
            self.assertNotEqual([int(r[0]) for r in rows], sorted(int(r[0]) for r in rows))
        finally:
            t.sortItems(0, Qt.SortOrder.AscendingOrder)

    def test_missing_suffix_added(self):
        result, _, _ = self.run_export("nodes", self.dir / "no_suffix")
        self.assertEqual(result, str(self.dir / "no_suffix.csv"))
        self.assertTrue((self.dir / "no_suffix.csv").exists())

    def test_dialog_defaults(self):
        _, dlg, _ = self.run_export("members", self.dir / "m.csv")
        args = dlg.call_args.args
        self.assertIs(args[0], self.w)
        self.assertTrue(args[2].endswith("bridge_members.csv"))
        self.assertIn("*.csv", args[3])

    # --- cancel and refusal -----------------------------------------------
    def test_cancel_writes_nothing(self):
        with mock.patch.object(self.bw.QFileDialog, "getSaveFileName", return_value=("", "")), \
                mock.patch.object(self.w, "_notify") as note, \
                mock.patch("workbench_export.write_csv") as write:
            self.assertIsNone(self.w.export_table_csv("nodes"))
        write.assert_not_called()
        note.assert_not_called()
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_protected_destination_refused(self):
        for target in (DESK / "rev03" / "__export_test__.csv",
                       BACKUPS / "__export_test__.csv"):
            with mock.patch("workbench_export.write_csv") as write:
                result, _, note = self.run_export("members", target)
            self.assertIsNone(result)
            write.assert_not_called()
            self.assertFalse(target.exists())
            self.assertIn("refused", note.call_args.args[0].lower())
            self.assertIn("Nothing was written", note.call_args.args[1])

    def test_write_error_reported(self):
        out = self.dir / "err.csv"
        with mock.patch("workbench_export.write_csv", side_effect=OSError("disk full")):
            result, _, note = self.run_export("nodes", out)
        self.assertIsNone(result)
        self.assertIn("failed", note.call_args.args[0].lower())
        self.assertIn("disk full", note.call_args.args[1])
        self.assertFalse(out.exists())

    # --- isolation (runs last: name sorts after the others) ---------------------
    def test_zz_no_solver_imports_and_no_protected_writes(self):
        new = {m for m in sys.modules
               if m in SOLVER_MODULES or m.startswith("frame_solver")} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(snapshot(), self.before)


if __name__ == "__main__":
    unittest.main()
