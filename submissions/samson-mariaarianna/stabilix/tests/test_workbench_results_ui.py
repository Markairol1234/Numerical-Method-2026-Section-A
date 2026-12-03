"""Window tests for nodal displacement results v1 (2026-11-05, written before the wiring).

Synthetic responses are built in this file (source "SOLVER"; no demo module,
no solver import).  Results appear in a separate RESULTS dock tabbed with the
Tables dock, only after a response is accepted; the shared selection, the
Selection panel and Results Status show them; everything else that is
unavailable stays unavailable.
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

DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]
SOLVER_MODULES = ("cube_solver_rev3_samson", "cube_6m_Rev2", "rev3_dashboard_solver",
                  "rev3_dashboard_v27", "frame3d_analysis", "prof_kernel", "prof_kernel_b",
                  "frame_adapter")
STILL_UNAVAILABLE = ("Results/Deformed Shape", "Results/Reactions", "Results/Member Forces",
                     "Results/Design Checks", "Analysis/Solve", "File/Report PDF")


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for p in DEV.glob("*.py"):
        out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def solver_like(node_ids, request_id="test-req", status="OK"):
    """Synthetic response + request context: node n moves by n micrometres
    (solver X), the last node moves most; nodes 7 and 9 are restrained."""
    nodes = []
    for n in node_ids:
        v = [n * 1e-6, -2 * n * 1e-6, 0.4e-6, n * 1e-7, 0.0, -n * 1e-7]
        if n == 7:
            v = [0.0] * 6
        if n == 9:
            v[1] = 0.0
        nodes.append({"node": n, "values": v})
    resp = {"protocol": "frame-solver/1", "kind": "response", "request_id": request_id,
            "status": status, "diagnostics": [],
            "results": {"displacements": {"order": ["UX", "UY", "UZ", "RX", "RY", "RZ"],
                                          "units": ["m", "m", "m", "rad", "rad", "rad"],
                                          "nodes": nodes}}}
    ctx = {"request_id": "test-req", "case_id": "LC-TEST",
           "supports": [{"node": 7, "restraints": [True] * 6},
                        {"node": 9, "restraints": [False, True, False, False, False, False]}]}
    return resp, ctx


class DisplacementResultsUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in sys.modules if m in SOLVER_MODULES or m.startswith("frame_solver")}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_results as wr
        cls.bw, cls.wr = bw, wr
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1500, 850)
        cls.ids = sorted(cls.w.data.node_rows)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.w.clear_displacement_results()
        self.w.select(None)

    def load(self, **kw):
        resp, ctx = solver_like(self.ids, **kw)
        return self.w.set_displacement_results(resp, ctx, self.wr.SOURCE_SOLVER)

    def rows(self):
        t = self.w.disp_table
        return [[t.item(r, c).text() for c in range(t.columnCount())] for r in range(t.rowCount())]

    # --- start-up state ------------------------------------------------------
    def test_startup_state_unchanged(self):
        from PyQt6.QtCore import Qt
        w = self.w
        self.assertTrue(w.results_dock.isHidden())
        self.assertEqual(w.dockWidgetArea(w.results_dock), Qt.DockWidgetArea.RightDockWidgetArea)
        self.assertIn(w.results_dock, w.tabifiedDockWidgets(w.tables_dock))
        self.assertEqual(w.tables_split.count(), 2)                  # Tables splitter preserved
        b = w.ribbon.buttons["Results/Displacements"]
        self.assertFalse(b.isEnabled())
        self.assertTrue(b.toolTip().startswith("Unavailable — "))
        self.assertIsNone(w.disp_result)
        w.select(("node", self.ids[0]))
        self.assertIn("No structural response results exist", w.props.toPlainText())

    # --- accepted result -----------------------------------------------------------
    def test_accepted_result_fills_table_and_summary(self):
        res = self.load()
        self.assertTrue(res.accepted, res.reasons)
        w = self.w
        self.assertFalse(w.results_dock.isHidden())
        self.assertEqual(w.results_dock.windowTitle(), "RESULTS")
        t = w.disp_table
        self.assertEqual(t.rowCount(), 319)
        heads = [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]
        self.assertEqual(heads, list(self.wr.COLUMNS))
        self.assertEqual(heads[0], "Node ID")
        self.assertTrue(all("solver" in h for h in heads[1:4] + heads[5:]))
        last = self.ids[-1]
        self.assertEqual(res.max_node, last)
        summary = w.results_panel.summary.text()
        self.assertIn("Accepted result", summary)
        self.assertIn(f"at node {last}", summary)
        self.assertIn("LC-TEST", summary)
        self.assertNotIn("DEMO", summary)
        self.assertTrue(w.results_panel.demo_banner.isHidden())
        for text in (summary, w.results_panel.caption.text(), w.results_dock.windowTitle()):
            self.assertNotIn("verified", text.lower())
            self.assertNotIn("vertical", text.lower())
        b = w.ribbon.buttons["Results/Displacements"]
        self.assertTrue(b.isEnabled())
        self.assertFalse(b.toolTip().startswith("Unavailable"))

    def test_cells_formatting_and_fixed(self):
        self.load()
        by_id = {int(r[0]): r for r in self.rows()}
        self.assertEqual(by_id[10][1:4], ["0.010", "-0.020", "4.0e-04"])      # 10 µm, -20 µm, 0.4 µm
        self.assertEqual(by_id[10][5:], ["0.0010", "0.0000", "-0.0010"])
        self.assertEqual(by_id[7][1:4] + by_id[7][5:], ["0 (fixed)"] * 6)
        self.assertEqual(by_id[9][2], "0 (fixed)")
        self.assertNotEqual(by_id[9][1], "0 (fixed)")
        self.assertFalse(any("-0.000" == c for r in self.rows() for c in r))

    def test_sorting_uses_stored_numbers(self):
        from PyQt6.QtCore import Qt
        self.load()
        t = self.w.disp_table
        t.sortItems(4, Qt.SortOrder.DescendingOrder)                        # |U|
        try:
            ids = [t.item(r, 0).data(self.bw.wt.ID_ROLE) for r in range(t.rowCount())]
            self.assertEqual(ids[0], self.ids[-1])
            mags = [self.w.disp_result.magnitude[i] for i in ids]
            self.assertEqual(mags, sorted(mags, reverse=True))
            t.sortItems(2, Qt.SortOrder.AscendingOrder)                     # UY (text "-0.638" etc.)
            uy = [self.w.disp_result.values[t.item(r, 0).data(self.bw.wt.ID_ROLE)][1]
                  for r in range(t.rowCount())]
            self.assertEqual(uy, sorted(uy))
        finally:
            t.sortItems(0, Qt.SortOrder.AscendingOrder)

    # --- shared selection ------------------------------------------------------------
    def test_row_click_selects_everywhere(self):
        self.load()
        w, t = self.w, self.w.disp_table
        row = t.row(w._disp_items[42])
        t.selectRow(row)
        self.assertEqual(w.selection, ("node", 42))
        self.assertEqual(self.bw.wt.row_id(w.node_table), 42)               # Node table followed
        self.assertTrue(w.sel_marker.visible)
        self.assertEqual(self.bw.wt.row_id(t), 42)

    def test_selection_elsewhere_highlights_displacement_row(self):
        self.load()
        w = self.w
        w.select(("node", 120), source="tree")
        self.assertEqual(self.bw.wt.row_id(w.disp_table), 120)
        w.select(("member", 1))
        self.assertIsNone(self.bw.wt.row_id(w.disp_table))
        w.select(None)
        self.assertIsNone(self.bw.wt.row_id(w.disp_table))

    def test_load_and_clear_keep_the_current_selection(self):
        w = self.w
        w.select(("node", 55))
        self.load()
        self.assertEqual(w.selection, ("node", 55))
        self.assertEqual(self.bw.wt.row_id(w.disp_table), 55)              # its row is shown
        self.assertIn("DISPLACEMENT", w.props.toPlainText())
        w.clear_displacement_results()
        self.assertEqual(w.selection, ("node", 55))
        self.assertEqual(self.bw.wt.row_id(w.node_table), 55)
        self.assertIn("NODE 55", w.props.toPlainText())

    def test_selection_panel_shows_six_components_and_magnitude(self):
        self.load()
        w = self.w
        w.select(("node", 9))
        text = w.props.toPlainText()
        self.assertIn("DISPLACEMENT — ACCEPTED RESULT", text)
        for label in ("UX (solver X) =", "UY (solver Y) =", "UZ (solver Z) =",
                      "RX (about solver X) =", "RY (about solver Y) =", "RZ (about solver Z) =",
                      "|U| ="):
            self.assertIn(label, text)
        self.assertIn("UY (solver Y) = 0 (fixed)", text)
        self.assertIn("0.009 mm", text)                                   # UX of node 9
        self.assertIn("LC-TEST", text)
        self.assertNotIn("No structural response results exist", text)
        self.assertNotIn("vertical", text.lower())
        w.select(("member", 1))                                           # members: unchanged in v1
        self.assertNotIn("DISPLACEMENT", w.props.toPlainText())

    def test_results_status_summary(self):
        with mock.patch.object(self.w, "_notify") as note:
            self.w.show_results_status()
        self.assertIn("No results exist", note.call_args.args[1])         # nothing loaded
        self.load()
        with mock.patch.object(self.w, "_notify") as note:
            self.w.show_results_status()
        text = note.call_args.args[1]
        self.assertIn("Accepted result", text)
        self.assertIn("not a structural verification", text)
        self.assertIn("Deformed shape", text)

    # --- rejected / invalid ----------------------------------------------------------------
    def test_rejected_and_invalid_show_nothing(self):
        n_before = self.w.diagnostics.count()
        cases = [dict(status="REJECTED"), dict(request_id="other-req")]
        for kw in cases:
            resp, ctx = solver_like(self.ids, **kw)
            if kw.get("status") == "REJECTED":
                resp["results"] = None
                resp["diagnostics"] = [{"code": "FS302", "location": "model",
                                        "message": "numerically singular"}]
            res = self.w.set_displacement_results(resp, ctx, self.wr.SOURCE_SOLVER)
            self.assertFalse(res.accepted)
            self.assertIsNone(self.w.disp_result)
            self.assertEqual(self.w.disp_table.rowCount(), 0)
            self.assertTrue(self.w.results_dock.isHidden())
            self.assertFalse(self.w.ribbon.buttons["Results/Displacements"].isEnabled())
            diag = [self.w.diagnostics.item(i).text() for i in range(n_before, self.w.diagnostics.count())]
            self.assertTrue(any("not shown" in d for d in diag), diag)
        resp, ctx = solver_like(self.ids)
        resp["results"]["displacements"]["nodes"].pop()                   # a node is missing
        res = self.w.set_displacement_results(resp, ctx, self.wr.SOURCE_SOLVER)
        self.assertFalse(res.accepted)
        self.assertTrue(any("missing" in r for r in res.reasons))
        self.w.select(("node", 5))
        self.assertNotIn("DISPLACEMENT", self.w.props.toPlainText())

    def test_rejected_replaces_previous_accepted(self):
        self.load()
        resp, ctx = solver_like(self.ids, status="ERROR")
        resp["results"] = None
        resp["diagnostics"] = [{"code": "FS306", "location": "solve", "message": "failure"}]
        self.w.set_displacement_results(resp, ctx, self.wr.SOURCE_SOLVER)
        self.assertIsNone(self.w.disp_result)                             # no stale values
        self.assertEqual(self.w.disp_table.rowCount(), 0)

    def test_clear_returns_to_startup(self):
        n_before = self.w.diagnostics.count()
        self.load()
        self.assertGreater(self.w.diagnostics.count(), n_before)
        self.w.clear_displacement_results()
        self.assertEqual(self.w.diagnostics.count(), n_before)
        self.assertTrue(self.w.results_dock.isHidden())
        self.assertEqual(self.w.disp_table.rowCount(), 0)
        b = self.w.ribbon.buttons["Results/Displacements"]
        self.assertFalse(b.isEnabled())
        self.assertTrue(b.toolTip().startswith("Unavailable — "))

    def test_displacements_command_shows_dock(self):
        self.load()
        self.w.results_dock.hide()
        self.w.ribbon.buttons["Results/Displacements"].click()
        self.assertFalse(self.w.results_dock.isHidden())

    # --- unchanged elsewhere -----------------------------------------------------------------
    def test_other_results_stay_unavailable_and_status_unchanged(self):
        self.load()
        b = self.w.ribbon.buttons
        for k in STILL_UNAVAILABLE:
            self.assertFalse(b[k].isEnabled(), k)
        self.assertFalse(self.w.workflow.buttons["Results"].isEnabled())
        self.assertEqual(self.w.status_badge.text(), "GEOMETRY ONLY — NOT ANALYSIS READY")
        self.assertEqual(self.w.windowTitle(), self.bw.APP_TITLE)

    def test_zz_no_solver_imports_and_no_writes(self):
        new = {m for m in sys.modules
               if m in SOLVER_MODULES or m.startswith("frame_solver")} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(snapshot(), self.before)


if __name__ == "__main__":
    unittest.main()
