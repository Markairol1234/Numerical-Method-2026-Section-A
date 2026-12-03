"""Phase 1 tests for bridge_workbench.py (window built, not shown).

Layout and embedding only: ribbon + workflow bar, one OpenGL canvas,
original geometry (319 nodes / 852 members) unchanged, camera behaviour
(rotate / zoom / pan through VisPy's real event path, R reset), vertical
splitter with two independent table panels, collapsible docks, honest
command states, no solver imports, no writes in protected folders, and
the fallback dashboard files untouched.
"""
from __future__ import annotations

import hashlib
import sys
import time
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
FALLBACK = [DEV / "bridge_dashboard.py", DEV / "tests" / "test_bridge_dashboard.py"]
SOLVER_MODULES = ("cube_solver_rev3_samson", "cube_6m_Rev2", "rev3_dashboard_solver",
                  "rev3_dashboard_v27", "frame3d_analysis", "prof_kernel", "prof_kernel_b",
                  "frame_adapter")


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for p in FALLBACK:
        out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


class WorkbenchPhase1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        cls.bw = bw
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1500, 850)
        cls.after = snapshot()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    # --- structure -----------------------------------------------------
    def test_ribbon_tabs_and_workflow_bar(self):
        from workbench_ribbon import RIBBON_TABS, WORKFLOW_STEPS
        r = self.w.ribbon
        self.assertEqual([r.tabText(i) for i in range(r.count())],
                         ["File", "Model", "View", "Select", "Display", "Analysis",
                          "Results", "Help"])
        self.assertEqual(tuple(self.w.workflow.buttons), WORKFLOW_STEPS)
        self.assertEqual(list(WORKFLOW_STEPS), ["Bridge Model", "Geometry", "Sections",
                                                "Materials", "Supports", "Loads",
                                                "Analysis", "Results"])
        top = self.w.menuWidget().layout()
        self.assertIs(top.itemAt(0).widget(), r)                 # ribbon first
        self.assertIs(top.itemAt(1).widget(), self.w.workflow)   # workflow bar below
        self.assertLessEqual(r.height(), 110)                    # compact

    def test_single_opengl_canvas_embedded(self):
        from PyQt6.QtWidgets import QWidget
        canvases = [x for x in self.w.findChildren(QWidget)
                    if "CanvasBackend" in type(x).__name__]
        self.assertEqual(len(canvases), 1)
        self.assertIs(canvases[0], self.w.viewer.canvas.native)
        self.assertIsNone(self.w.viewer.window.centralWidget())
        self.assertIs(canvases[0].window(), self.w)

    def test_geometry_preserved(self):
        d, sd = self.w.data, self.w.viewer.sd
        self.assertEqual((d.nodes, d.members), (319, 852))
        self.assertEqual(len(sd.member_ids), 852)
        self.assertEqual(sd.segments.shape, (1704, 3))
        self.assertEqual(sd.excluded_member_ids, [])
        for k, nid in enumerate(sd.node_ids):            # coordinates exactly as imported
            n = d.model.nodes[nid]
            self.assertEqual(tuple(sd.positions[k]), (n.x, n.y, n.z))
        for k, mid in enumerate(sd.member_ids):          # connectivity unchanged
            m = d.model.members[mid]
            self.assertEqual(sd.member_nodes[k], (m.start_node, m.end_node))

    def test_right_panels_vertical_splitter_independent(self):
        from PyQt6.QtCore import Qt
        sp = self.w.tables_split
        self.assertEqual(sp.orientation(), Qt.Orientation.Vertical)
        self.assertEqual(sp.count(), 2)
        self.assertIs(sp.widget(0), self.w.node_panel)
        self.assertIs(sp.widget(1), self.w.member_panel)
        self.assertIs(self.w.tables_dock.widget(), sp)
        self.assertEqual(self.w.dockWidgetArea(self.w.tables_dock),
                         Qt.DockWidgetArea.RightDockWidgetArea)
        texts = [p.findChildren(type(self.w.status_badge))[0].text()
                 for p in (self.w.node_panel, self.w.member_panel)]
        self.assertEqual(texts, ["NODE TABLE", "MEMBER TABLE"])

    def test_docks_collapsible(self):
        from PyQt6.QtCore import Qt
        w = self.w
        self.assertEqual(w.dockWidgetArea(w.explorer_dock), Qt.DockWidgetArea.LeftDockWidgetArea)
        self.assertEqual(w.dockWidgetArea(w.diag_dock), Qt.DockWidgetArea.BottomDockWidgetArea)
        for name, dock in (("explorer", w.explorer_dock), ("tables", w.tables_dock),
                           ("diagnostics", w.diag_dock)):
            vis = dock.isVisibleTo(w)
            w.toggle_dock(name)
            self.assertEqual(dock.isVisibleTo(w), not vis, name)
            w.toggle_dock(name)
            self.assertEqual(dock.isVisibleTo(w), vis, name)

    def test_status_bar(self):
        w = self.w
        self.assertEqual(w.status_badge.text(), "GEOMETRY ONLY — NOT ANALYSIS READY")
        self.assertIn("319 nodes", w.status_counts.text())
        self.assertIn("852 members", w.status_counts.text())
        self.assertIn("m (length only)", w.status_units.text())
        self.assertIn("NOT ANALYSIS READY", w.windowTitle())

    # --- honesty -------------------------------------------------------
    def test_unavailable_commands_disabled(self):
        b = self.w.ribbon.buttons
        must_be_disabled = ["Analysis/Solve", "Analysis/Validate", "Analysis/Load Cases",
                            "Analysis/Combinations", "Results/Displacements",
                            "Results/Reactions", "Results/Member Forces",
                            "Results/Deformed Shape", "Results/Design Checks",
                            "Model/Materials", "Model/Sections", "Model/Restraints",
                            "Model/Releases", "Model/Loads", "File/Save Project",
                            "File/Report PDF"]
        for k in must_be_disabled:
            self.assertFalse(b[k].isEnabled(), k)
            self.assertTrue(b[k].toolTip().startswith("Unavailable — "), k)
        for k, btn in b.items():                     # every enabled button is wired
            if btn.isEnabled():
                self.assertTrue(btn.property("available"), k)
        wf = self.w.workflow.buttons
        self.assertEqual([s for s, x in wf.items() if x.isEnabled()], ["Bridge Model", "Geometry"])
        for s in ("Sections", "Materials", "Supports", "Loads", "Analysis", "Results"):
            self.assertTrue(wf[s].toolTip().startswith("Unavailable — "), s)

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, self.after)

    def test_info_commands_do_not_fabricate(self):
        with mock.patch.object(self.w, "_notify") as note:
            self.w.show_results_status()
            self.w.show_analysis_scope()
            self.w.show_support_locations()
        texts = " ".join(c.args[1] for c in note.call_args_list)
        self.assertIn("No results exist", texts)
        self.assertIn("restraint TBD", texts)
        self.assertNotRegex(texts, r"\d+(\.\d+)?\s*(kN|kPa|MPa)\b")

    # --- camera behaviour ---------------------------------------------
    def test_camera_rotate_zoom_pan_and_reset(self):
        from vispy.util import keys
        v = self.w.viewer
        be, cam = v.canvas._backend, v.view.camera
        v.reset_camera()
        az0, sc0, c0 = cam.azimuth, cam.scale_factor, tuple(cam.center)

        def drag(p0, p1, mods=()):
            be._vispy_mouse_press(pos=p0, button=1, buttons=[1], modifiers=mods)
            for k in range(1, 9):
                time.sleep(0.02)      # VisPy drops moves < 10 ms apart
                be._vispy_mouse_move(pos=(p0[0] + (p1[0] - p0[0]) * k / 8,
                                          p0[1] + (p1[1] - p0[1]) * k / 8),
                                     buttons=[1], modifiers=mods)
            be._vispy_mouse_release(pos=p1, button=1, buttons=[], modifiers=mods)

        drag((300, 300), (450, 280))
        self.assertNotEqual(cam.azimuth, az0)                       # rotate
        be._vispy_canvas.events.mouse_wheel(pos=(300, 300), delta=(0, 3), modifiers=())
        self.assertLess(cam.scale_factor, sc0)                      # zoom
        drag((300, 300), (200, 300), mods=(keys.SHIFT,))
        self.assertNotEqual(tuple(cam.center), c0)                  # pan
        v.canvas.events.key_press(key=keys.Key("R"), text="r", modifiers=())
        self.assertEqual((cam.azimuth, cam.scale_factor, tuple(cam.center)), (az0, sc0, c0))
        positions_before = v.sd.positions.copy()
        self.assertTrue((v.sd.positions == positions_before).all())

    def test_keys_n_m_l(self):
        from vispy.util import keys
        v, w = self.w.viewer, self.w
        n0, m0 = v.node_labels.visible, v.member_labels.visible
        v.canvas.events.key_press(key=keys.Key("N"), text="n", modifiers=())
        v.canvas.events.key_press(key=keys.Key("M"), text="m", modifiers=())
        self.assertEqual((v.node_labels.visible, v.member_labels.visible), (not n0, not m0))
        l0 = w.legend.isVisibleTo(w)
        v.canvas.events.key_press(key=keys.Key("L"), text="l", modifiers=())
        self.assertEqual(w.legend.isVisibleTo(w), not l0)
        self.assertTrue(all(not t.visible for t in v._overlay))   # in-canvas legend stays hidden
        v.canvas.events.key_press(key=keys.Key("L"), text="l", modifiers=())
        v.canvas.events.key_press(key=keys.Key("N"), text="n", modifiers=())
        v.canvas.events.key_press(key=keys.Key("M"), text="m", modifiers=())


if __name__ == "__main__":
    unittest.main(verbosity=2)
