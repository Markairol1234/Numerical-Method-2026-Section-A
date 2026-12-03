"""Phase 4.1 tests: start-up error handling (Phase 4.0 finding D1).

An unreadable or incomplete source folder must produce a clear start-up error
naming the problem (not an unexplained KeyError), leave no window behind, and
exit with code 1.  Other exceptions must not be hidden.  Every broken source is
a TEMPORARY COPY; the original files are only read."""
from __future__ import annotations

import os
import shutil
import subprocess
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


class StartupErrors(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        cls.bw = bw

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="wb41_")
        self.addCleanup(self.tmp.cleanup)
        self.src = Path(self.tmp.name) / "src"
        shutil.copytree(SRC, self.src)

    # --- helpers ---------------------------------------------------------
    def redirect(self, folder=None):
        folder = folder or self.src
        return mock.patch.object(core, "load_bridge", side_effect=lambda *a, **k: ORIG_LOAD(folder))

    def workbench_windows(self):
        from PyQt6.QtWidgets import QApplication
        return [w for w in QApplication.topLevelWidgets()
                if isinstance(w, self.bw.BridgeWorkbench) and w.isVisible()]

    def run_main_failing(self):
        """Run the real entry point against the broken copy; return (exit code,
        message box shown, stderr text)."""
        from PyQt6.QtWidgets import QApplication, QMessageBox
        boxes, err = [], []
        real_box = self.bw.startup_error_box

        def capture(e):
            box = real_box(e)
            boxes.append(box)
            return box
        before = len(self.workbench_windows())
        with self.redirect(), \
                mock.patch.object(self.bw, "startup_error_box", side_effect=capture), \
                mock.patch.object(QMessageBox, "exec", return_value=0), \
                mock.patch.object(QApplication, "exec") as loop, \
                mock.patch.object(sys, "stderr", new=mock.MagicMock(write=lambda s: err.append(s))):
            code = self.bw.main([])
        loop.assert_not_called()                             # the event loop never started
        self.assertEqual(len(self.workbench_windows()), before)   # no window left behind
        self.assertEqual(len(boxes), 1)
        return code, boxes[0], "".join(err)

    def assert_clear_message(self, box, *needles):
        from PyQt6.QtWidgets import QMessageBox
        text = box.text()
        self.assertEqual(box.windowTitle(), "Workbench could not start")
        self.assertEqual(box.icon(), QMessageBox.Icon.Critical)
        self.assertIn("could not be read, so the workbench did not start", text)
        self.assertIn("Source folder:", text)
        for n in needles:
            self.assertIn(n, text)
        self.assertNotIn("KeyError", text)
        self.assertNotIn("node_count", text)
        for wrong in ("analysis result:", "analysis ready", "structurally", "verified"):
            self.assertNotIn(wrong, text.lower().replace("not a structural or analysis result", ""))
        self.assertIn("not a structural or analysis result", text)
        self.assertTrue(box.detailedText())                  # traceback kept for troubleshooting

    # --- core boundary ---------------------------------------------------
    def test_core_raises_named_error_for_missing_required_file(self):
        (self.src / "nodes.csv").unlink()
        with self.assertRaises(core.SourceDataError) as cm:
            ORIG_LOAD(self.src)
        self.assertEqual(cm.exception.problems, ["nodes.csv not found"])
        self.assertEqual(Path(cm.exception.folder), self.src.resolve())

    # --- entry point: failures -------------------------------------------
    def test_missing_nodes_csv(self):
        (self.src / "nodes.csv").unlink()
        code, box, err = self.run_main_failing()
        self.assertEqual(code, 1)
        self.assert_clear_message(box, "• nodes.csv not found", str(self.src.resolve()))
        self.assertIn("Workbench start-up failed", err)
        self.assertIn("SourceDataError", err)                # diagnostics kept on stderr

    def test_missing_members_csv(self):
        (self.src / "members.csv").unlink()
        code, box, _ = self.run_main_failing()
        self.assertEqual(code, 1)
        self.assert_clear_message(box, "• members.csv not found")

    def test_missing_required_column(self):
        p = self.src / "nodes.csv"
        lines = p.read_text(encoding="utf-8-sig").splitlines()
        lines[0] = lines[0].replace("x_m", "x_metres")
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, box, _ = self.run_main_failing()
        self.assertEqual(code, 1)
        self.assert_clear_message(box, "nodes.csv missing columns", "x_m")

    def test_undecodable_file(self):
        (self.src / "members.csv").write_bytes(b"\xff\xfe\x00\x81member_id\n")
        code, box, _ = self.run_main_failing()
        self.assertEqual(code, 1)
        self.assert_clear_message(box, "not readable UTF-8 text")

    def test_missing_source_folder(self):
        shutil.rmtree(self.src)
        code, box, _ = self.run_main_failing()
        self.assertEqual(code, 1)
        # the importer names the missing folder by its resolved path
        self.assert_clear_message(box, f"• model folder not found: {self.src.resolve()}")

    def test_failed_constructor_creates_no_window(self):
        from PyQt6.QtWidgets import QApplication
        (self.src / "nodes.csv").unlink()
        tops = set(map(id, QApplication.topLevelWidgets()))
        with self.redirect():
            with self.assertRaises(self.bw.StartupSourceError) as cm:
                self.bw.BridgeWorkbench()
        self.assertIsInstance(cm.exception.cause, core.SourceDataError)
        new = [w for w in QApplication.topLevelWidgets() if id(w) not in tops]
        self.assertEqual(new, [])                            # nothing was built

    # --- other errors are not hidden ------------------------------------
    def test_programming_errors_are_not_converted(self):
        for exc in (KeyError("node_count"), TypeError("bug"), AttributeError("bug")):
            with self.subTest(type(exc).__name__):
                with mock.patch.object(core, "load_bridge", side_effect=exc):
                    with self.assertRaises(type(exc)):
                        self.bw.main([])

    # --- valid source ----------------------------------------------------
    def test_valid_source_starts_normally_in_process(self):
        from PyQt6.QtWidgets import QApplication
        with self.redirect(), mock.patch.object(QApplication, "exec", return_value=0) as loop, \
                mock.patch.object(self.bw, "startup_error_box") as box:
            code = self.bw.main([])
        self.assertEqual(code, 0)
        loop.assert_called_once()
        box.assert_not_called()
        wins = self.workbench_windows()
        self.assertEqual(len(wins), 1)
        w = wins[0]
        try:
            self.assertEqual((w.data.nodes, w.data.members, len(w.data.groups)), (319, 852, 11))
            self.assertEqual(w.windowTitle(), self.bw.APP_TITLE)
        finally:
            w.close()

    def test_valid_source_real_entry_point(self):
        """The real script on the real (unchanged) source exits normally."""
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        r = subprocess.run([sys.executable, str(HERE.parent / "bridge_workbench.py"), "--auto-close", "1.5"],
                           cwd=self.tmp.name, env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("start-up failed", r.stderr)

    # --- reload path benefits, unchanged otherwise -----------------------
    def test_reload_refusal_names_missing_file(self):
        with self.redirect():
            w = self.bw.BridgeWorkbench()
            try:
                (self.src / "nodes.csv").unlink()
                data = w.data
                with mock.patch.object(w, "_notify") as note:
                    self.assertFalse(w.reload_data())
                self.assertIs(w.data, data)
                self.assertIn("nodes.csv not found", note.call_args.args[1])
            finally:
                w.close()

    def test_zz_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
