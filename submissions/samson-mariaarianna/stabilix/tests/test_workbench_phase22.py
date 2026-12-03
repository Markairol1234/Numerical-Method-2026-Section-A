"""Phase 2.2 tests (layout only): bridge framing, Member-table width and
viewport header, Explorer / Selection balance and a draggable splitter."""
from __future__ import annotations

import sys
import unittest
import unittest.mock
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402


def projected(w):
    v = w.viewer
    p = v.lines.get_transform("visual", "canvas").map(w._frame_points)
    return p[:, :2] / p[:, 3:4]


class WorkbenchPhase22(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_tables as wt
        cls.bw, cls.wt = bw, wt
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    # --- Issue 1: framing ---------------------------------------------
    def test_initial_framing_fits_and_fills(self):
        w, v = self.w, self.w.viewer
        v.reset_camera()
        W, H = v.canvas.size
        px = projected(w)
        self.assertTrue(np.all(px >= 0) and np.all(px.max(0) <= (W, H)), "bridge clipped")
        lo, hi = px.min(0), px.max(0)
        fill = max((hi[0] - lo[0]) / W, (hi[1] - lo[1]) / H)
        self.assertGreater(fill, 0.80)                       # limiting direction filled
        self.assertLessEqual((hi[0] - lo[0]) / W, w.FILL_W + 0.01)
        self.assertLessEqual((hi[1] - lo[1]) / H, w.FILL_H + 0.01)
        self.assertLess(np.abs((lo + hi) / 2 - (W / 2, H / 2)).max(), 2.0)   # centred
        # the viewer's own default framing filled much less
        cam = v.view.camera
        d = w._viewer_camera
        cam.center, cam.scale_factor = d["center"], d["scale_factor"]
        lo0, hi0 = projected(w).min(0), projected(w).max(0)
        self.assertLess(max((hi0[0] - lo0[0]) / W, (hi0[1] - lo0[1]) / H), fill * 0.75)
        v.reset_camera()

    def test_framing_keeps_view_direction_and_geometry(self):
        w, v = self.w, self.w.viewer
        pos0, seg0 = v.sd.positions.copy(), v.sd.segments.copy()
        w.frame_bridge()
        cam, d = v.view.camera, w._viewer_camera
        self.assertEqual((cam.azimuth, cam.elevation, cam.fov), (d["azimuth"], d["elevation"], d["fov"]))
        self.assertEqual(v._camera_defaults["up"], d["up"])
        self.assertTrue(np.array_equal(v.sd.positions, pos0))
        self.assertTrue(np.array_equal(v.sd.segments, seg0))
        np.testing.assert_array_equal(np.asarray(v.lines.color)[:, :3], w._base_colors[:, :3])

    def test_reset_returns_to_fitted_framing(self):
        from vispy.util import keys
        w, v = self.w, self.w.viewer
        w.frame_bridge()
        fitted = (tuple(v.view.camera.center), v.view.camera.scale_factor)
        v.view.camera.scale_factor *= 0.3
        v.view.camera.azimuth += 40
        v.canvas.events.key_press(key=keys.Key("R"), text="r", modifiers=())
        self.assertEqual((tuple(v.view.camera.center), v.view.camera.scale_factor), fitted)

    def test_resize_refits_until_user_moves_camera(self):
        w, v = self.w, self.w.viewer
        cam = v.view.camera
        w._camera_touched = False
        v.canvas.size = (900, 500)
        self.app.processEvents()
        w._deferred_frame()
        px = projected(w)
        self.assertTrue(np.all(px >= 0) and np.all(px.max(0) <= (900, 500)))
        w._on_camera_touched()                               # user rotated / zoomed
        cam.azimuth += 25
        state = (tuple(cam.center), cam.scale_factor, cam.azimuth)
        v.canvas.size = (1000, 650)
        self.app.processEvents()
        w._deferred_frame()
        self.assertEqual((tuple(cam.center), cam.scale_factor, cam.azimuth), state)   # kept
        v.reset_camera()                                     # but R uses the new fit
        px = projected(w)
        self.assertTrue(np.all(px >= 0) and np.all(px.max(0) <= (1000, 650)))
        w._camera_touched = False

    def test_degenerate_canvas_is_ignored(self):
        w, v = self.w, self.w.viewer
        state = (tuple(v.view.camera.center), v.view.camera.scale_factor)
        with unittest.mock.patch.object(type(v.canvas), "size",
                                        new_callable=unittest.mock.PropertyMock,
                                        return_value=(10, 10)):
            self.assertIsNone(w.frame_bridge())
        self.assertEqual((tuple(v.view.camera.center), v.view.camera.scale_factor), state)

    # --- Issue 2: member table + header ---------------------------------
    def test_member_columns_use_natural_widths(self):
        mt, nat = self.w.member_table, self.w._member_natural
        self.assertEqual([mt.columnWidth(c) for c in range(5)], nat[:5])
        self.assertLess(max(nat[:3]), nat[3])                # ID/start/end compact, group wider
        self.assertEqual(mt.columnCount(), 6)                # no column hidden
        self.assertFalse(any(mt.isColumnHidden(c) for c in range(6)))

    def test_cell_text_not_elided(self):
        """Every value and header fits inside its column after padding/margins."""
        from PyQt6.QtGui import QFontMetrics
        for t in (self.w.node_table, self.w.member_table):
            fm = QFontMetrics(t.font())
            hf = t.horizontalHeader().font()
            hf.setBold(True)
            fmh = QFontMetrics(hf)
            for c in range(t.columnCount()):
                widest = max(fm.horizontalAdvance(t.item(r, c).text()) for r in range(t.rowCount()))
                head = fmh.horizontalAdvance(t.horizontalHeaderItem(c).text())
                self.assertGreaterEqual(t.columnWidth(c), max(widest, head) + self.wt.CELL_OVERHEAD + 4,
                                        (t.horizontalHeaderItem(c).text(), t.columnWidth(c), widest))

    def test_tables_dock_width_fits_all_columns_or_caps(self):
        w = self.w
        need = self.wt.table_width_for(w.member_table, w._member_natural)
        width = w.tables_dock_width()
        from PyQt6.QtWidgets import QApplication
        avail = QApplication.primaryScreen().availableGeometry().width()
        if need + 12 <= w.TABLES_MAX_SHARE * avail:
            self.assertGreaterEqual(width, need)
        with unittest.mock.patch.object(type(w), "TABLES_MAX_SHARE", 0.1):
            self.assertLessEqual(w.tables_dock_width(), int(0.1 * avail))   # cap -> scroll fallback
        from PyQt6.QtCore import Qt
        self.assertNotEqual(w.member_table.horizontalScrollBarPolicy(),
                            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def test_viewport_header_wraps_instead_of_clipping(self):
        from PyQt6.QtWidgets import QSizePolicy
        hd = self.w.viewport_header
        self.assertTrue(hd.wordWrap())
        self.assertEqual(hd.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Ignored)
        one = hd.fontMetrics().height()
        self.assertGreater(hd.heightForWidth(500), one * 1.5)          # narrow: 2+ lines
        self.assertIn("materials, sections, restraints and loads not assigned", hd.text())
        self.assertIn("GEOMETRY ONLY — NOT ANALYSIS READY", hd.text())

    # --- Issue 3: explorer / selection ----------------------------------
    def test_side_docks_own_bottom_corners(self):
        from PyQt6.QtCore import Qt
        w = self.w
        self.assertEqual(w.corner(Qt.Corner.BottomLeftCorner), Qt.DockWidgetArea.LeftDockWidgetArea)
        self.assertEqual(w.corner(Qt.Corner.BottomRightCorner), Qt.DockWidgetArea.RightDockWidgetArea)
        self.assertEqual(w.dockWidgetArea(w.diag_dock), Qt.DockWidgetArea.BottomDockWidgetArea)

    def test_explorer_split_balance_and_handle(self):
        sp = self.w.explorer_split
        self.assertFalse(sp.childrenCollapsible())
        self.assertGreaterEqual(sp.handleWidth(), 6)
        self.assertGreater(sp.sizes()[0], sp.sizes()[1])                # tree gets more
        self.assertGreaterEqual(sp.widget(1).minimumHeight(), 90)       # panel stays reachable
        self.assertEqual(sp.widget(1).maximumHeight(), 16777215)        # no fixed height
        self.assertEqual(self.w.tree.maximumHeight(), 16777215)

    def test_explorer_splitter_drags_both_ways(self):
        """Mouse events on the real handle of a shown window."""
        from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent
        w = self.w
        w.show()
        self.app.processEvents()
        sp = w.explorer_split
        h = sp.handle(1)

        def drag(dy):
            # global positions fixed at press time (the handle moves while dragging)
            start = h.rect().center()
            g0 = h.mapToGlobal(start)
            steps = [(QEvent.Type.MouseButtonPress, 0, Qt.MouseButton.LeftButton)]
            steps += [(QEvent.Type.MouseMove, dy * k // 4, Qt.MouseButton.LeftButton)
                      for k in range(1, 5)]
            steps += [(QEvent.Type.MouseButtonRelease, dy, Qt.MouseButton.NoButton)]
            for typ, off, btns in steps:
                gp = g0 + QPoint(0, off)
                ev = QMouseEvent(typ, QPointF(h.mapFromGlobal(gp)), QPointF(gp),
                                 Qt.MouseButton.LeftButton, btns, Qt.KeyboardModifier.NoModifier)
                self.app.sendEvent(h, ev)
                self.app.processEvents()
            return sp.sizes()

        s0 = sp.sizes()
        s1 = drag(-60)
        self.assertAlmostEqual(s1[0], s0[0] - 60, delta=2)               # up: panel grows
        self.assertAlmostEqual(s1[1], s0[1] + 60, delta=2)
        s2 = drag(+120)
        self.assertAlmostEqual(s2[0], s1[0] + 120, delta=2)              # down: tree grows
        self.assertAlmostEqual(s2[1], s1[1] - 120, delta=2)
        s3 = drag(-2000)                                                 # cannot squeeze the tree away
        self.assertGreaterEqual(s3[0], w.tree.minimumHeight())
        s4 = drag(+2000)                                                 # nor the selection panel
        self.assertGreaterEqual(s4[1], sp.widget(1).minimumHeight())
        sp.setSizes(s0)
        w.hide()

    def test_selection_still_synchronised(self):
        w = self.w
        w.select(("member", 470))
        rows = w.member_table.selectionModel().selectedRows(0)
        self.assertEqual(w.member_table.item(rows[0].row(), 0).data(self.wt.ID_ROLE), 470)
        self.assertIn("MEMBER 470", w.props.toPlainText())
        w.clear_selection()

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
