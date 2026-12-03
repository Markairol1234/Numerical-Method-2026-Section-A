"""Phase 2.3 tests (theme rendering; colour roles updated for Phase 2.4).

Colours are checked on rendered pixels of the shown window (QWidget.grab),
not only by searching the stylesheet text."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402


def rgb(hex_color):
    return tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))


def lum(c):
    r, g, b = (x / 255 for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


class WorkbenchPhase23(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_tables as wt
        import workbench_theme as theme
        cls.bw, cls.wt, cls.theme = bw, wt, theme
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)
        cls.w.show()
        for _ in range(5):
            cls.app.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def shot(self, widget):
        """Composited image of the widget as it appears in the window (a bare
        widget.grab() leaves transparent backgrounds black)."""
        from PyQt6.QtCore import QPoint, QRect
        top = self.w.centralWidget().window()
        return top.grab(QRect(widget.mapTo(top, QPoint(0, 0)), widget.size())).toImage()

    def px(self, widget, x, y):
        img = self.shot(widget)
        d = img.devicePixelRatio()
        c = img.pixelColor(int(x * d), int(y * d))
        return (c.red(), c.green(), c.blue())

    def near(self, got, hex_color, tol=6):
        exp = rgb(hex_color)
        self.assertTrue(all(abs(a - b) <= tol for a, b in zip(got, exp)), (got, hex_color))

    # --- palette -------------------------------------------------------
    def test_approved_palette(self):
        t = self.theme
        # Phase 2.4: the literal Light Steel Blue palette check was superseded by
        # the Midnight Steel palette (asserted in test_workbench_phase24.py).
        self.assertIs(self.bw.ACCENT, t.ACCENT)            # one source of truth
        self.assertEqual(self.w.styleSheet(), t.STYLE)
        for dark in ("#2b3036", "#3a4048"):                 # Phase 2.1 graphite gone
            self.assertNotIn(dark.lower(), t.STYLE.lower())

    # --- rendered surfaces --------------------------------------------
    def test_ribbon_colours_follow_theme(self):
        r = self.w.ribbon
        self.near(self.px(r, r.width() - 30, 6), self.theme.RIBBON_TABS_BG)        # tab strip
        self.near(self.px(r, r.width() - 30, r.height() - 15), self.theme.RIBBON_CMD_BG)  # command area
        for tab in range(r.count()):                       # same at startup on every tab
            r.setCurrentIndex(tab)
            self.app.processEvents()
            self.near(self.px(r, r.width() - 30, r.height() - 15), self.theme.RIBBON_CMD_BG)
        r.setCurrentIndex(0)

    def test_dock_and_section_headers_are_light(self):
        w = self.w
        for dock in (w.explorer_dock, w.tables_dock, w.diag_dock):
            c = self.px(dock, dock.width() // 2, 6)
            self.near(c, self.theme.HEADER)
            self.assertGreater(lum(c), 0.85, dock.windowTitle())
            self.near(self.px(dock, 1, 6), self.theme.ACCENT, tol=10)     # accent line
        for panel in (w.node_panel, w.member_panel):
            head = [c for c in panel.children() if getattr(c, "objectName", lambda: "")() == "panelHeader"][0]
            self.near(self.px(head, head.width() // 2, 3), self.theme.HEADER)
        sel_head = w.clear_sel_button.parentWidget()
        self.assertEqual(sel_head.objectName(), "panelHeader")
        self.near(self.px(sel_head, sel_head.width() // 2, 3), self.theme.HEADER)

    def test_workflow_active_step_distinct_and_disabled_steps_grey(self):
        wf = self.w.workflow
        self.near(self.px(wf, wf.width() - 20, 10), self.theme.WORKFLOW_BG)
        geo = wf.buttons["Geometry"]
        self.assertTrue(geo.isChecked())
        self.near(self.px(geo, 3, geo.height() // 2), self.theme.STEP_ACTIVE_BG)
        self.near(self.px(geo, geo.width() // 2, geo.height() - 1), self.theme.STEP_ACTIVE_LINE, tol=10)
        idle = wf.buttons["Bridge Model"]
        self.near(self.px(idle, 3, idle.height() // 2), self.theme.WORKFLOW_BG)
        # disabled steps: lighter text than the enabled idle step
        def darkest(btn):
            img = self.shot(btn)
            return min(lum((img.pixelColor(x, y).red(), img.pixelColor(x, y).green(),
                            img.pixelColor(x, y).blue()))
                       for x in range(0, img.width(), 2) for y in range(0, img.height(), 2))
        self.assertFalse(wf.buttons["Analysis"].isEnabled())
        self.assertGreater(darkest(wf.buttons["Analysis"]), darkest(idle) + 0.25)

    def test_disabled_ribbon_commands_visibly_disabled(self):
        b = self.w.ribbon.buttons
        self.w.ribbon.setCurrentIndex(5)                    # Analysis tab
        self.app.processEvents()

        def darkest_text(btn):
            img = self.shot(btn)
            h = img.height()
            return min(lum((img.pixelColor(x, y).red(), img.pixelColor(x, y).green(),
                            img.pixelColor(x, y).blue()))
                       for x in range(img.width()) for y in range(int(h * 0.6), h))  # label row
        self.assertFalse(b["Analysis/Solve"].isEnabled())
        self.assertTrue(b["Analysis/Analysis Scope"].isEnabled())
        self.assertGreater(darkest_text(b["Analysis/Solve"]),
                           darkest_text(b["Analysis/Analysis Scope"]) + 0.25)
        self.w.ribbon.setCurrentIndex(0)

    def test_status_bar_and_badge_red(self):
        sb, badge = self.w.statusBar(), self.w.status_badge
        self.near(self.px(sb, int(sb.width() * 0.8), sb.height() - 4), self.theme.STATUS_BG)
        c = self.px(badge, 2, badge.height() // 2)
        self.near(c, self.theme.ALERT)
        self.assertGreater(c[0], c[2] + 80)                # clearly red, not blue
        self.assertIn("NOT ANALYSIS READY", badge.text())
        self.assertIn("GEOMETRY ONLY / NOT ANALYSIS READY", self.w.windowTitle())

    def test_tables_white_headers_light_selection_steel_blue_when_unfocused(self):
        w, t = self.w, self.w.member_table
        w.select(("member", 3))
        w.tree.setFocus()                                   # table not focused
        self.app.processEvents()
        r = t.row(w._member_items[3])
        rect = t.visualItemRect(t.item(r, 3))
        vp = t.viewport()
        self.near(self.px(vp, rect.right() - 4, rect.center().y()), self.theme.ACCENT)
        other = 0 if r != 0 else 1
        orect = t.visualItemRect(t.item(other, 3))
        c = self.px(vp, orect.right() - 4, orect.center().y())
        self.assertTrue(c in (rgb(self.theme.WHITE), rgb(self.theme.ROW_ALT)), c)
        hh = t.horizontalHeader()
        self.near(self.px(hh, hh.sectionPosition(3) + 3, 3), self.theme.HEADER)
        w.clear_selection()

    def test_viewport_white_and_3d_colours_unchanged(self):
        import numpy as np
        v = self.w.viewer
        self.assertEqual(tuple(v.canvas.bgcolor.rgba), (1.0, 1.0, 1.0, 1.0))
        self.assertEqual(self.wt.HIGHLIGHT, (1.0, 0.0, 1.0, 1.0))   # magenta selection
        np.testing.assert_array_equal(np.asarray(v.lines.color), self.w.data.scene.segment_colors())
        self.w.select(("member", 9))
        k = self.w.data.scene.member_ids.index(9)
        np.testing.assert_allclose(np.asarray(v.lines.color)[2 * k], self.wt.HIGHLIGHT)
        self.w.clear_selection()

    def test_warnings_stay_orange_and_red(self):
        diag = self.w.diagnostics
        seen = {}
        for i in range(diag.count()):
            it = diag.item(i)
            sev = it.text().split("]")[0].strip("[")
            seen.setdefault(sev, it.foreground().color().name().upper())
        self.assertEqual(seen["STATUS"], self.theme.ALERT)
        self.assertEqual(seen["WARNING"], self.theme.WARN)
        for sev in ("STATUS", "WARNING"):
            r, g, b = rgb(seen[sev])
            self.assertGreater(r, b + 60, sev)              # warm, not steel blue
        self.assertIn("NOT ANALYSIS READY", self.w.viewport_header.text())

    @unittest.skipUnless(sys.platform == "win32", "Windows title bar only")
    def test_native_title_bar_request_accepted(self):
        res = self.w.title_bar_result
        if not res:
            self.skipTest("DWM title-bar attributes not available")
        self.assertEqual(res, {"dark_mode": 0, "caption": 0, "text": 0})
        self.assertFalse(self.w.windowFlags() & self.bw.Qt.WindowType.FramelessWindowHint)

    def test_behaviour_unchanged_after_theme(self):
        w = self.w
        w.tree.setCurrentItem(w._tree_items[("node", 204)])
        self.assertEqual(w.selection, ("node", 204))
        rows = w.node_table.selectionModel().selectedRows(0)
        self.assertEqual(w.node_table.item(rows[0].row(), 0).data(self.wt.ID_ROLE), 204)
        w.clear_selection()
        self.assertEqual((w.node_table.rowCount(), w.member_table.rowCount()), (319, 852))

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
