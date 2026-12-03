"""Phase 3.1A tests: the 3 x 3 view-cube grid in the View tab.

Buttons are clicked through Qt; the resulting camera is checked against the
projected model axes and depth, and framing against projected model points.
The window is shown so canvas transforms are current."""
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


class WorkbenchPhase31A(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_camera as wcam
        import workbench_tables as wt
        import workbench_theme as theme
        import workbench_viewcube as vc
        cls.bw, cls.wcam, cls.wt, cls.theme, cls.vc = bw, wcam, wt, theme, vc
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)
        cls.w.show()
        cls.w.ribbon.setCurrentIndex(2)            # View tab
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

    @property
    def cam(self):
        return self.w.viewer.view.camera

    @property
    def cube(self):
        return self.w.view_cube.buttons

    def names(self):
        return [n for row in self.wcam.VIEW_GRID for n in row]

    def toward_camera(self):
        """Measured unit vector toward the camera: -d(depth)/d(axis) per model axis."""
        c = np.asarray(self.w.data.scene.center, dtype=float)
        tr = self.w.viewer.lines.get_transform("visual", "canvas")
        p = tr.map(np.vstack([c, c + np.eye(3) * 10.0]))
        return -(p[1:, 3] - p[0, 3]) / 10.0

    def assert_fitted(self, tag):
        W, H = self.w.viewer.canvas.size
        px = self.wcam.project(self.w.viewer, self.w._frame_points)
        lo, hi = px.min(0), px.max(0)
        self.assertTrue(lo.min() >= 0 and hi[0] <= W and hi[1] <= H, f"clipped {tag}")
        fill = max((hi[0] - lo[0]) / (W * self.w.FILL_W), (hi[1] - lo[1]) / (H * self.w.FILL_H))
        self.assertGreater(fill, 0.97, tag)
        self.assertLess(np.abs((lo + hi) / 2 - (W / 2, H / 2)).max(), 1.5, tag)

    # --- structure ------------------------------------------------------
    def test_grid_layout_tooltips_and_icons(self):
        self.assertEqual(len(self.wcam.VIEW_GRID), 3)
        self.assertTrue(all(len(r) == 3 for r in self.wcam.VIEW_GRID))
        self.assertEqual(len(set(self.names())), 9)
        for name in ("isometric", "front", "side", "top"):          # required set present
            self.assertIn(name, self.names())
        grid = self.w.view_cube.layout().itemAt(0).layout()
        for r, row in enumerate(self.wcam.VIEW_GRID):
            for c, name in enumerate(row):
                b = self.cube[name]
                self.assertIs(grid.itemAtPosition(r, c).widget(), b)
                self.assertTrue(b.isEnabled())
                self.assertFalse(b.icon().isNull())
                tip = b.toolTip()
                self.assertTrue(tip.startswith(self.wcam.VIEWS[name]["label"]), name)
                self.assertRegex(tip, r"(looking|from the)", name)
                self.assertEqual(b.text(), "")                        # icon-only
        page = self.w.ribbon.widget(2).layout()
        self.assertIs(page.itemAt(2).widget(), self.w.view_cube)     # after Camera / Standard Views
        self.assertEqual(self.w.view_cube.findChildren(type(self.w.status_view))[-1].text(),
                         "View Orientation")

    def test_icons_are_distinct_and_match_camera(self):
        imgs = {}
        for name in self.names():
            img = self.vc.draw_cube(self.vc.seen_faces(name), self.vc.ICON, 2.0).toImage()
            imgs[name] = bytes(img.constBits().asarray(img.sizeInBytes()))
        self.assertEqual(len(set(imgs.values())), 9)                  # nine different drawings
        for name in self.names():                                     # faces = what the camera sees
            v = self.wcam.VIEWS[name]
            d = self.wcam.camera_direction(v["azimuth"], v["elevation"])
            seen = self.vc.seen_faces(name)
            self.assertTrue(seen, name)
            for f in seen:
                self.assertGreater(float(self.vc.FACES[f] @ d), 0.3, (name, f))
        self.assertEqual(self.vc.seen_faces("front"), ("-y",))
        self.assertEqual(self.vc.seen_faces("side"), ("+x",))
        self.assertEqual(self.vc.seen_faces("side_opposite"), ("-x",))
        self.assertEqual(self.vc.seen_faces("top"), ("+z",))
        self.assertEqual(self.vc.seen_faces("bottom"), ("-z",))
        self.assertEqual(set(self.vc.seen_faces("isometric")), {"-x", "-y", "+z"})

    def test_buttons_fit_inside_ribbon(self):
        from PyQt6.QtCore import QPoint
        r = self.w.ribbon
        self.assertLessEqual(r.height(), 110)                         # Phase 1 limit kept
        for name, b in self.cube.items():
            y = b.mapTo(r, QPoint(0, 0)).y()
            self.assertGreaterEqual(y, 0, name)
            self.assertLessEqual(y + b.height(), r.height(), name)
            self.assertGreaterEqual(b.iconSize().width(), 16)
        g = self.w.view_cube
        self.assertGreaterEqual(g.height(), g.minimumSizeHint().height())  # caption not squeezed

    def test_labelled_view_buttons_have_visible_icons(self):
        """Phase 3.1 used Qt arrow / maximise glyphs that drew near-invisible on
        the white ribbon; the labelled buttons now carry visible artwork."""
        from PyQt6.QtCore import QSize
        sig = tuple(int(self.theme.SIGNAL[i:i + 2], 16) for i in (1, 3, 5))
        for label in ("Fit View", "Isometric", "Front", "Side", "Top"):
            img = self.w.ribbon.buttons[f"View/{label}"].icon().pixmap(QSize(20, 20)).toImage()
            blue = sum(1 for x in range(img.width()) for y in range(img.height())
                       if img.pixelColor(x, y).alpha() > 200 and
                       all(abs(a - b) < 30 for a, b in zip(img.pixelColor(x, y).getRgb()[:3], sig)))
            opaque = sum(1 for x in range(img.width()) for y in range(img.height())
                         if img.pixelColor(x, y).alpha() > 200)
            self.assertGreater(opaque, 60, label)
            self.assertGreater(blue, 8, label)

    # --- behaviour -------------------------------------------------------
    def test_each_button_sets_its_view_and_direction(self):
        for name in self.names():
            self.cube[name].click()
            v = self.wcam.VIEWS[name]
            self.assertEqual(self.w.current_view, name)
            self.assertEqual((self.cam.azimuth, self.cam.elevation), (v["azimuth"], v["elevation"]))
            measured = self.toward_camera()
            np.testing.assert_allclose(measured, self.wcam.camera_direction(v["azimuth"], v["elevation"]),
                                       atol=1e-6, err_msg=name)
            self.assert_fitted(name)
            self.assertEqual(self.cam.up, "+z")

    def test_extra_views_screen_axes(self):
        c, ax = self.w.data.scene.center, lambda: self.wcam.screen_axes(self.w.viewer, c, 20.0)
        self.cube["side_opposite"].click()
        a = ax()
        self.assertLess(a["Y"][0], -15)                                # Y to the left
        self.assertLess(a["Z"][1], -15)
        self.assertLess(abs(a["Z"][0]), 0.5)                           # Z straight up
        self.cube["bottom"].click()
        a = ax()
        self.assertGreater(a["X"][0], 15)
        self.assertLess(abs(a["X"][1]), 0.5)                           # X to the right, level
        self.assertGreater(a["Y"][1], 15)                              # Y down (mirror of Top)
        for name in ("iso_front_right", "iso_back_left", "iso_back_right"):
            self.cube[name].click()
            a = ax()
            self.assertLess(a["Z"][1], -10, name)
            self.assertLess(abs(a["Z"][0]), 0.15 * abs(a["Z"][1]), name)   # Z up, not rolled

    def test_active_indicator_and_status(self):
        labelled = {"isometric": "Isometric", "front": "Front", "side": "Side", "top": "Top"}
        for name in self.names():
            self.cube[name].click()
            for other, b in self.cube.items():
                self.assertEqual(bool(b.property("currentView")), other == name, (name, other))
            for key, label in labelled.items():                       # labelled buttons agree
                self.assertEqual(bool(self.w.ribbon.buttons[f"View/{label}"].property("currentView")),
                                 key == name)
            self.assertEqual(self.w.status_view.text(),
                             f"View: {self.wcam.VIEWS[name]['label']} · fitted")
        self.w.ribbon.buttons["View/Front"].click()                   # labelled -> cube marker
        self.assertTrue(self.cube["front"].property("currentView"))

    def test_manual_move_clears_indicator(self):
        from vispy.util import keys
        be = self.w.viewer.canvas._backend

        def drag(p0, p1, mods=()):
            be._vispy_mouse_press(pos=p0, button=1, buttons=[1], modifiers=mods)
            for k in range(1, 9):
                time.sleep(0.02)
                be._vispy_mouse_move(pos=(p0[0] + (p1[0] - p0[0]) * k / 8,
                                          p0[1] + (p1[1] - p0[1]) * k / 8), buttons=[1], modifiers=mods)
            be._vispy_mouse_release(pos=p1, button=1, buttons=[], modifiers=mods)

        for name in ("bottom", "iso_back_right"):
            self.cube[name].click()
            az, sf = self.cam.azimuth, self.cam.scale_factor
            drag((300, 200), (380, 200))
            self.assertNotEqual(self.cam.azimuth, az)                   # rotate
            be._vispy_canvas.events.mouse_wheel(pos=(300, 200), delta=(0, 2), modifiers=())
            self.assertLess(self.cam.scale_factor, sf)                   # zoom
            c = tuple(self.cam.center)
            drag((300, 200), (240, 200), mods=(keys.SHIFT,))
            self.assertNotEqual(tuple(self.cam.center), c)               # pan
            self.assertFalse(self.cube[name].property("currentView"))
            self.assertIn("adjusted", self.w.status_view.text())

    def test_fit_reset_and_r_unchanged(self):
        from vispy.util import keys
        w = self.w
        w.reset_view()
        ref = self.wcam.camera_state(self.cam)
        self.cube["iso_back_left"].click()
        self.cam.scale_factor *= 0.4                                  # zoom in, same direction
        self.assertTrue(w.fit_view())
        self.assertEqual(w.current_view, "iso_back_left")             # Fit keeps the direction
        self.assertTrue(self.cube["iso_back_left"].property("currentView"))
        self.assert_fitted("fit after cube view")
        w.ribbon.buttons["View/Reset View"].click()
        self.assertEqual(self.wcam.camera_state(self.cam), ref)
        self.cube["bottom"].click()
        w.viewer.canvas.events.key_press(key=keys.Key("R"), text="r", modifiers=())
        self.assertEqual(self.wcam.camera_state(self.cam), ref)
        self.assertEqual(w.current_view, "default")
        self.assertFalse(any(b.property("currentView") for b in self.cube.values()))

    def test_dock_resize_refits_cube_view(self):
        from PyQt6.QtCore import Qt
        w = self.w
        try:
            self.cube["side_opposite"].click()
            w.resizeDocks([w.tables_dock], [700], Qt.Orientation.Horizontal)
            self.settle(10)
            self.assertEqual(w.current_view, "side_opposite")
            self.assert_fitted("opposite side after dock resize")
        finally:
            w.resizeDocks([w.tables_dock], [w.tables_dock_width()], Qt.Orientation.Horizontal)
            self.settle(10)

    def test_selection_unchanged_and_idle_stable(self):
        w = self.w
        w.select(("node", 204))
        marker = w.sel_marker._data["a_position"].copy()
        for name in self.names():
            self.cube[name].click()
        self.assertEqual(w.selection, ("node", 204))
        np.testing.assert_array_equal(w.sel_marker._data["a_position"], marker)
        rows = w.node_table.selectionModel().selectedRows(0)
        self.assertEqual(w.node_table.item(rows[0].row(), 0).data(self.wt.ID_ROLE), 204)
        s = self.wcam.camera_state(self.cam)
        t0 = time.time()
        while time.time() - t0 < 0.8:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertEqual(self.wcam.camera_state(self.cam), s)

    def test_theme_and_viewport_preserved(self):
        v = self.w.viewer
        self.assertEqual(tuple(v.canvas.bgcolor.rgba), (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(self.w.styleSheet(), self.theme.STYLE)
        self.assertEqual(self.theme.NAVY, "#17263C")
        np.testing.assert_array_equal(np.asarray(v.lines.color), self.w.data.scene.segment_colors())
        self.assertIn("NOT ANALYSIS READY", self.w.status_badge.text())
        sd = v.sd
        self.assertEqual((len(sd.node_ids), len(sd.member_ids)), (319, 852))

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
