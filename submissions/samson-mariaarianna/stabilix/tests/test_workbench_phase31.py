"""Phase 3.1 tests: Fit View, Reset View and the standard views.

Framing is checked on projected model points (all 319 nodes + axis triad)
against the actual canvas size; directions on projected +X / +Y / +Z.
The window is shown so canvas resizes update VisPy's transforms."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402

STANDARD = ("isometric", "front", "side", "top")


class WorkbenchPhase31(unittest.TestCase):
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
        cls.w.resize(1536, 864)
        cls.w.show()
        cls.settle()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    @classmethod
    def settle(cls, n=6):
        for _ in range(n):
            cls.app.processEvents()
            time.sleep(0.02)

    def setUp(self):
        self.w.clear_selection()
        self.w.reset_view()

    # helpers
    @property
    def cam(self):
        return self.w.viewer.view.camera

    def frame_px(self):
        return self.wcam.project(self.w.viewer, self.w._frame_points)

    def assert_fitted(self, tag=""):
        W, H = self.w.viewer.canvas.size
        px = self.frame_px()
        lo, hi = px.min(0), px.max(0)
        self.assertTrue(lo.min() >= 0 and hi[0] <= W and hi[1] <= H, f"clipped {tag} {lo} {hi} {W}x{H}")
        fw, fh = (hi[0] - lo[0]) / W, (hi[1] - lo[1]) / H
        self.assertGreater(max(fw / self.w.FILL_W, fh / self.w.FILL_H), 0.97, f"too small {tag} {fw:.2f} {fh:.2f}")
        self.assertLessEqual(fw, self.w.FILL_W + 0.01, tag)
        self.assertLessEqual(fh, self.w.FILL_H + 0.01, tag)
        self.assertLess(np.abs((lo + hi) / 2 - (W / 2, H / 2)).max(), 1.5, f"off-centre {tag}")

    def axes(self):
        return self.wcam.screen_axes(self.w.viewer, self.w.data.scene.center, 20.0)

    def depth_sign(self, axis):
        """+1 if the +axis direction points away from the camera."""
        c = np.asarray(self.w.data.scene.center, dtype=float)
        e = np.eye(3)["XYZ".index(axis)] * 20.0
        p = self.w.viewer.lines.get_transform("visual", "canvas").map(np.vstack([c, c + e]))
        return np.sign(p[1, 3] - p[0, 3])

    def state(self):
        return self.wcam.camera_state(self.cam)

    # --- axes and orientation -----------------------------------------
    def test_model_axes_from_source(self):
        conv = self.w.data.conventions
        self.assertIn("X along bridge", conv["axes"])
        self.assertIn("Y transverse", conv["axes"])
        self.assertEqual(conv["vertical_axis"], "Z")
        self.assertEqual(self.w._viewer_camera["up"], "+z")
        lo, hi = map(np.array, self.w.data.bounds)
        span = hi - lo
        self.assertGreater(span[0], span[2])        # longest = X (along the bridge)
        self.assertGreater(span[2], span[1])        # height Z exceeds width Y

    def test_front_view_axes(self):
        self.assertTrue(self.w.show_view("front"))
        a = self.axes()
        self.assertGreater(a["X"][0], 15)
        self.assertLess(abs(a["X"][1]), 0.5)        # X horizontal, to the right
        self.assertLess(a["Z"][1], -15)
        self.assertLess(abs(a["Z"][0]), 0.5)        # Z straight up
        self.assertLess(np.hypot(*a["Y"]), 0.2 * np.hypot(*a["X"]))   # Y is depth
        self.assertEqual(self.depth_sign("Y"), 1)   # looking along +Y

    def test_side_view_axes(self):
        self.assertTrue(self.w.show_view("side"))
        a = self.axes()
        self.assertGreater(a["Y"][0], 15)
        self.assertLess(abs(a["Y"][1]), 0.5)        # Y horizontal, to the right
        self.assertLess(a["Z"][1], -15)
        self.assertLess(abs(a["Z"][0]), 0.5)
        self.assertLess(np.hypot(*a["X"]), 0.2 * np.hypot(*a["Y"]))   # X is depth
        self.assertEqual(self.depth_sign("X"), -1)  # looking along -X

    def test_top_view_axes(self):
        self.assertTrue(self.w.show_view("top"))
        a = self.axes()
        self.assertGreater(a["X"][0], 15)
        self.assertLess(abs(a["X"][1]), 0.5)
        self.assertLess(a["Y"][1], -15)             # +Y up the screen
        self.assertLess(abs(a["Y"][0]), 0.5)
        self.assertLess(np.hypot(*a["Z"]), 0.2 * np.hypot(*a["X"]))
        self.assertEqual(self.depth_sign("Z"), -1)  # looking down -Z

    def test_isometric_view_axes(self):
        self.assertTrue(self.w.show_view("isometric"))
        a = self.axes()
        lens = {k: np.hypot(*v) for k, v in a.items()}
        self.assertGreater(min(lens.values()), 0.6 * max(lens.values()))   # all three visible
        self.assertLess(a["Z"][1], -10)
        self.assertLess(abs(a["Z"][0]), 0.15 * abs(a["Z"][1]))             # Z up
        self.assertGreater(a["X"][0], 0)                                    # X to the right
        for ax in "XY":
            self.assertEqual(self.depth_sign(ax), 1)                        # from -X,-Y side
        self.assertEqual(self.depth_sign("Z"), -1)                          # from above
        self.assertAlmostEqual(self.cam.elevation, 35.264, places=3)

    def test_no_roll_or_inversion(self):
        for name in STANDARD + ("default",):
            self.w.show_view(name)
            self.assertEqual(self.cam.up, "+z", name)
            a = self.axes()
            vert = a["Y"] if name == "top" else a["Z"]
            self.assertLess(vert[1], 0, f"{name}: vertical axis points down")
            self.assertLess(abs(vert[0]), max(0.5, 0.15 * abs(vert[1])), f"{name}: rolled")
            if name in self.wcam.VIEWS:
                v = self.wcam.VIEWS[name]
                self.assertEqual((self.cam.azimuth, self.cam.elevation), (v["azimuth"], v["elevation"]))

    # --- framing --------------------------------------------------------
    def test_every_view_frames_whole_model(self):
        for name in STANDARD:
            self.assertTrue(self.w.show_view(name), name)
            self.assert_fitted(name)
        self.w.reset_view()
        self.assert_fitted("default")

    def test_views_fit_at_other_viewport_sizes(self):
        from PyQt6.QtCore import Qt
        w = self.w
        try:
            for size, tables in (((1200, 760), 320), ((1536, 864), 640), ((1100, 700), 360)):
                w.resize(*size)
                w.resizeDocks([w.tables_dock], [tables], Qt.Orientation.Horizontal)
                self.settle(10)
                for name in STANDARD:
                    self.assertTrue(w.show_view(name), (size, name))
                    self.assert_fitted(f"{name} {size} tables={tables} canvas={w.viewer.canvas.size}")
        finally:
            w.resize(1536, 864)
            w.resizeDocks([w.tables_dock], [w.tables_dock_width()], Qt.Orientation.Horizontal)
            self.settle(10)

    def test_resize_refits_current_view_until_user_moves(self):
        from PyQt6.QtCore import Qt
        w = self.w
        try:
            w.show_view("top")
            w.resizeDocks([w.tables_dock], [700], Qt.Orientation.Horizontal)
            self.settle(10)
            self.assertEqual((self.cam.azimuth, self.cam.elevation), (0.0, 90.0))
            self.assert_fitted("top after dock resize")
            w._on_camera_touched()                       # user moves the camera
            self.cam.azimuth += 20
            before = self.state()
            w.resizeDocks([w.tables_dock], [400], Qt.Orientation.Horizontal)
            self.settle(10)
            self.assertEqual(self.state(), before)       # deliberate move not undone
            self.assertIn("adjusted", w.status_view.text())
        finally:
            w.resizeDocks([w.tables_dock], [w.tables_dock_width()], Qt.Orientation.Horizontal)
            self.settle(10)

    # --- Fit / Reset ----------------------------------------------------
    def test_fit_view_keeps_current_direction(self):
        w, cam = self.w, self.cam
        w._on_camera_touched()
        cam.azimuth, cam.elevation = 37.0, 12.0
        cam.scale_factor *= 4
        cam.center = tuple(np.array(cam.center) + (90, -40, 30))
        self.assertTrue(w.fit_view())
        self.assertEqual((cam.azimuth, cam.elevation), (37.0, 12.0))
        self.assert_fitted("fit custom")
        self.assertEqual(w.current_view, "custom")
        self.assertIn("Custom", w.status_view.text())
        w.show_view("side")
        cam.scale_factor *= 0.3                          # zoomed in, same direction
        self.assertTrue(w.fit_view())
        self.assertEqual(w.current_view, "side")
        self.assert_fitted("fit side")

    def test_reset_view_restores_default_orientation_and_framing(self):
        from vispy.util import keys
        w, cam = self.w, self.cam
        w.reset_view()
        ref = self.state()
        d = w._viewer_camera
        self.assertEqual((ref["azimuth"], ref["elevation"], ref["fov"]),
                         (d["azimuth"], d["elevation"], d["fov"]))
        for prep in (lambda: w.show_view("top"),
                     lambda: (setattr(cam, "azimuth", 75.0), setattr(cam, "scale_factor", 90.0)),
                     lambda: w.show_view("side")):
            prep()
            w.reset_view()
            np.testing.assert_allclose([*self.state()["center"], self.state()["scale_factor"]],
                                       [*ref["center"], ref["scale_factor"]], rtol=1e-9)
            self.assertEqual((cam.azimuth, cam.elevation), (d["azimuth"], d["elevation"]))
        w.show_view("front")
        w.viewer.canvas.events.key_press(key=keys.Key("R"), text="r", modifiers=())   # R == Reset
        self.assertEqual(self.state(), ref)
        w.show_view("top")
        w.ribbon.buttons["View/Reset View"].click()
        self.assertEqual(self.state(), ref)
        w.show_view("front")
        w.viewer.reset_camera()                          # viewer's own reset stays compatible
        self.assertEqual(self.state(), ref)
        self.assert_fitted("reset")

    def test_defaults_from_public_viewer_function(self):
        from bridge_viewer.scene_data import default_camera
        d = default_camera(self.w.data.scene)
        for k in ("azimuth", "elevation", "fov", "up"):
            self.assertEqual(self.w._viewer_camera[k], d[k])

    def test_repeated_view_changes_are_deterministic(self):
        first = {}
        for cycle in range(3):
            for name in STANDARD + ("default",):
                self.w.show_view(name)
                s = self.state()
                if cycle == 0:
                    first[name] = s
                else:
                    np.testing.assert_allclose([*s["center"], s["scale_factor"], s["azimuth"], s["elevation"]],
                                               [*first[name]["center"], first[name]["scale_factor"],
                                                first[name]["azimuth"], first[name]["elevation"]],
                                               rtol=1e-9, err_msg=name)

    # --- interaction / selection / idle ----------------------------------
    def test_rotate_zoom_pan_after_standard_views(self):
        from vispy.util import keys
        be = self.w.viewer.canvas._backend

        def drag(p0, p1, mods=()):
            be._vispy_mouse_press(pos=p0, button=1, buttons=[1], modifiers=mods)
            for k in range(1, 9):
                time.sleep(0.02)
                be._vispy_mouse_move(pos=(p0[0] + (p1[0] - p0[0]) * k / 8,
                                          p0[1] + (p1[1] - p0[1]) * k / 8), buttons=[1], modifiers=mods)
            be._vispy_mouse_release(pos=p1, button=1, buttons=[], modifiers=mods)

        for name in STANDARD:
            self.w.show_view(name)
            az, sf = self.cam.azimuth, self.cam.scale_factor
            drag((300, 200), (380, 200))
            self.assertNotEqual(self.cam.azimuth, az, name)               # rotate
            be._vispy_canvas.events.mouse_wheel(pos=(300, 200), delta=(0, 2), modifiers=())
            self.assertLess(self.cam.scale_factor, sf, name)               # zoom
            c = tuple(self.cam.center)
            drag((300, 200), (240, 200), mods=(keys.SHIFT,))
            self.assertNotEqual(tuple(self.cam.center), c, name)           # pan
            self.assertTrue(self.w._camera_touched)
            btn = self.w.ribbon.buttons[f"View/{self.wcam.VIEWS[name]['label']}"]
            self.assertFalse(btn.property("currentView"))

    def test_selection_and_highlight_unchanged_by_views(self):
        w = self.w
        w.select(("member", 470))
        cols = np.asarray(w.viewer.lines.color).copy()
        marker = w.sel_marker._data["a_position"].copy()
        for name in STANDARD:
            w.show_view(name)
        w.fit_view()
        w.reset_view()
        self.assertEqual(w.selection, ("member", 470))
        np.testing.assert_array_equal(np.asarray(w.viewer.lines.color), cols)
        np.testing.assert_array_equal(w.sel_marker._data["a_position"], marker)
        self.assertTrue(w.sel_marker.visible)
        rows = w.member_table.selectionModel().selectedRows(0)
        self.assertEqual(w.member_table.item(rows[0].row(), 0).data(self.wt.ID_ROLE), 470)
        self.assertIn("MEMBER 470", w.props.toPlainText())

    def test_no_camera_change_while_idle(self):
        self.w.show_view("front")
        s = self.state()
        t0 = time.time()
        while time.time() - t0 < 1.0:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertEqual(self.state(), s)

    def test_ribbon_controls_and_current_view_marker(self):
        b = self.w.ribbon.buttons
        for label in ("Fit View", "Reset View", "Isometric", "Front", "Side", "Top"):
            btn = b[f"View/{label}"]
            self.assertTrue(btn.isEnabled(), label)
            self.assertTrue(btn.toolTip(), label)
            self.assertFalse(btn.toolTip().startswith("Unavailable"), label)
        b["View/Side"].click()
        self.assertEqual(self.w.current_view, "side")
        for label in ("Isometric", "Front", "Side", "Top"):
            self.assertEqual(bool(b[f"View/{label}"].property("currentView")), label == "Side")
        self.assertEqual(self.w.status_view.text(), "View: Side · fitted")
        self.assertIn("along -X", b["View/Side"].toolTip())
        self.assertIn("along +Y", b["View/Front"].toolTip())
        self.assertIn("-Z", b["View/Top"].toolTip())

    def test_geometry_unchanged(self):
        sd = self.w.viewer.sd
        pos, seg = sd.positions.copy(), sd.segments.copy()
        for name in STANDARD:
            self.w.show_view(name)
        self.w.fit_view()
        self.assertTrue(np.array_equal(sd.positions, pos))
        self.assertTrue(np.array_equal(sd.segments, seg))
        self.assertEqual((self.w.data.nodes, self.w.data.members), (319, 852))
        self.assertIn("NOT ANALYSIS READY", self.w.status_badge.text())

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
