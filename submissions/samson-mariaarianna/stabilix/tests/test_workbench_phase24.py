"""Phase 2.4 tests (Midnight Steel + White Canvas): palette, contrast, and
rendered pixels of the shown window."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def hexof(c):
    return "#%02X%02X%02X" % c


class WorkbenchPhase24(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_tables as wt
        import workbench_theme as theme
        cls.bw, cls.wt, cls.t = bw, wt, theme
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)
        cls.w.show()
        for _ in range(5):
            cls.app.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def shot(self, widget):
        from PyQt6.QtCore import QPoint, QRect
        return self.w.grab(QRect(widget.mapTo(self.w, QPoint(0, 0)), widget.size())).toImage()

    def px(self, widget, x, y):
        img = self.shot(widget)
        d = img.devicePixelRatio()
        c = img.pixelColor(int(x * d), int(y * d))
        return (c.red(), c.green(), c.blue())

    def near(self, got, h, tol=6):
        self.assertTrue(all(abs(a - b) <= tol for a, b in zip(got, rgb(h))), (got, h))

    # --- palette and contrast -----------------------------------------
    def test_approved_palette(self):
        t = self.t
        self.assertEqual((t.NAVY, t.STEEL, t.SIGNAL, t.COOL, t.WHITE, t.TEXT, t.MUTED, t.BORDER),
                         ("#17263C", "#294766", "#3D8BBA", "#E8EDF3", "#FFFFFF", "#263445",
                          "#64748B", "#D5DAE2"))
        self.assertEqual(self.w.styleSheet(), t.STYLE)
        for old in ("#EAF1F8", "#D5E3F1", "#527DA8"):      # Phase 2.3 colours gone
            self.assertNotIn(old, t.STYLE)
            self.assertNotIn(old, t.PANEL_CSS)

    def test_text_contrast_meets_wcag_aa(self):
        t = self.t
        pairs = {"selected row": (t.SELECT_FG, t.SELECT_BG),
                 "active tab": (t.WHITE, t.NAVY), "inactive tab": (t.ON_NAVY, t.NAVY),
                 "status text": (t.ON_NAVY, t.STATUS_BG),
                 "active step": (t.NAVY, t.STEP_ACTIVE_BG), "idle step": (t.TEXT, t.WORKFLOW_BG),
                 "dock title": (t.NAVY, t.HEADER), "panel count": (t.STEEL, t.HEADER),
                 "table header": (t.NAVY, t.HEADER), "body text": (t.TEXT, t.WHITE),
                 "secondary text": (t.MUTED, t.WHITE),
                 "warning on panel": (t.WARN, t.PANEL_BG), "alert on panel": (t.ALERT, t.PANEL_BG),
                 "badge": ("#FFFFFF", t.ALERT), "viewport warning": (t.ALERT, t.WHITE)}
        for name, (fg, bg) in pairs.items():
            self.assertGreaterEqual(t.contrast(fg, bg), 4.5, name)
        # selection must not use signal blue (white on it is only 3.75:1)
        self.assertLess(t.contrast("#FFFFFF", t.SIGNAL), 4.5)
        self.assertNotEqual(t.SELECT_BG, t.SIGNAL)
        # disabled text is visibly dimmer than enabled text, but still visible
        self.assertLess(t.contrast(t.DISABLED, t.WHITE), t.contrast(t.TEXT, t.WHITE) / 2)
        self.assertGreater(t.contrast(t.DISABLED, t.WORKFLOW_BG), 2.0)

    # --- rendered surfaces --------------------------------------------
    def test_ribbon_midnight_with_signal_underline(self):
        r = self.w.ribbon
        bar = r.tabBar()
        self.near(self.px(r, r.width() - 30, 6), self.t.NAVY)                    # strip
        self.near(self.px(r, r.width() - 30, r.height() - 15), self.t.WHITE)     # commands
        act = bar.tabRect(r.currentIndex())
        self.near(self.px(bar, act.center().x(), act.bottom() - 1), self.t.SIGNAL, tol=10)
        other = bar.tabRect((r.currentIndex() + 1) % r.count())
        self.near(self.px(bar, other.center().x(), other.bottom() - 1), self.t.NAVY)
        # active tab label is light on navy: find bright pixels inside the tab
        img = self.shot(bar)
        d = img.devicePixelRatio()
        bright = sum(1 for x in range(int(act.left() * d), int(act.right() * d))
                     for y in range(int(act.top() * d), int((act.bottom() - 4) * d))
                     if img.pixelColor(x, y).lightness() > 200)
        self.assertGreater(bright, 10)

    def test_workflow_light_active_step_prominent(self):
        wf = self.w.workflow
        self.near(self.px(wf, wf.width() - 20, 10), self.t.COOL)
        geo = wf.buttons["Geometry"]
        self.near(self.px(geo, geo.width() // 2, 2), self.t.WHITE)
        self.near(self.px(geo, geo.width() // 2, geo.height() - 1), self.t.SIGNAL, tol=10)
        self.assertFalse(wf.buttons["Results"].isEnabled())
        self.assertFalse(wf.buttons["Analysis"].isEnabled())

    def test_side_panels_cool_gray_data_widgets_white(self):
        w = self.w
        exp = w.explorer_dock.widget()
        self.near(self.px(exp, 1, exp.height() // 2), self.t.COOL)               # panel margin
        self.near(self.px(w.node_panel, 1, w.node_panel.height() // 2), self.t.COOL)
        self.near(self.px(w.member_panel, 1, w.member_panel.height() // 2), self.t.COOL)
        vp = w.tree.viewport()
        self.near(self.px(vp, vp.width() - 6, vp.height() - 6), self.t.WHITE)   # tree white
        dv = w.diagnostics.viewport()
        self.near(self.px(dv, dv.width() - 6, dv.height() - 4), self.t.COOL)    # diagnostics neutral
        t = w.node_table
        c = self.px(t.viewport(), t.viewport().width() - 4, 2)
        self.assertIn(hexof(c), (self.t.WHITE, self.t.ROW_ALT))

    def test_dock_close_buttons_visible(self):
        """The close glyph must stand out from its chip (Phase 2.4 first build
        drew it light-on-white, i.e. invisible)."""
        from PyQt6.QtWidgets import QAbstractButton
        for dock in (self.w.explorer_dock, self.w.tables_dock, self.w.diag_dock):
            btn = dock.findChild(QAbstractButton, "qt_dockwidget_closebutton")
            self.assertIsNotNone(btn)
            img = self.shot(btn)
            px = [img.pixelColor(x, y) for x in range(img.width()) for y in range(img.height())]
            chip = sum(1 for c in px if abs(c.red() - 0x29) < 12 and abs(c.blue() - 0x66) < 12)
            glyph = sum(1 for c in px if c.lightness() > 170)
            self.assertGreater(chip, len(px) * 0.3, dock.windowTitle())
            self.assertGreater(glyph, 4, dock.windowTitle())

    def test_selected_row_rendered_contrast(self):
        w, t = self.w, self.w.member_table
        w.select(("member", 4))
        w.tree.setFocus()
        self.app.processEvents()
        rect = t.visualItemRect(t.item(t.row(w._member_items[4]), 3))
        c = self.px(t.viewport(), rect.right() - 3, rect.center().y())
        self.near(c, self.t.SELECT_BG)
        self.assertGreaterEqual(self.t.contrast("#FFFFFF", hexof(c)), 4.5)
        w.clear_selection()

    def test_status_bar_navy_badge_red(self):
        sb, badge = self.w.statusBar(), self.w.status_badge
        self.near(self.px(sb, int(sb.width() * 0.8), sb.height() // 2), self.t.NAVY)
        c = self.px(badge, 2, badge.height() // 2)
        self.near(c, self.t.ALERT)
        self.assertGreater(c[0], c[2] + 80)
        self.assertEqual(badge.text(), "GEOMETRY ONLY — NOT ANALYSIS READY")

    def test_viewport_white_magenta_and_group_colours_unchanged(self):
        import numpy as np
        v = self.w.viewer
        self.assertEqual(tuple(v.canvas.bgcolor.rgba), (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(self.wt.HIGHLIGHT, (1.0, 0.0, 1.0, 1.0))
        np.testing.assert_array_equal(np.asarray(v.lines.color), self.w.data.scene.segment_colors())
        self.near(self.px(self.w.viewport_header, 3, 3), self.t.WHITE)
        self.near(self.px(self.w.legend, self.w.legend.width() - 4, 3), self.t.WHITE)

    @unittest.skipUnless(sys.platform == "win32", "Windows title bar only")
    def test_title_bar_midnight_request(self):
        res = self.w.title_bar_result
        if not res:
            self.skipTest("DWM title-bar attributes not available")
        self.assertEqual(res, {"dark_mode": 0, "caption": 0, "text": 0})
        self.assertEqual(self.t.CAPTION_BG, self.t.NAVY)
        self.assertGreaterEqual(self.t.contrast(self.t.CAPTION_TEXT, self.t.CAPTION_BG), 4.5)

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
