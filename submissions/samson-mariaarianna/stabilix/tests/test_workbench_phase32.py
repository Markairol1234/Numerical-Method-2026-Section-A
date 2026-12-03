"""Phase 3.2 tests: member-group visibility, axis triad, Restore Display.

Visibility is checked three ways: the viewer's draw buffers (what is sent to
the GPU), pixels of a real render of the shown canvas (canvas.render()), and
the unchanged source arrays."""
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

PURE_RED = np.array([255, 0, 0])          # triad X axis / label only


def pkey(p):
    """Point key robust to the float32 draw buffers (source is float64)."""
    return tuple(np.round(np.asarray(p, dtype=np.float32).astype(float), 3))


class WorkbenchPhase32(unittest.TestCase):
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
        cls.bw, cls.wcam, cls.wt, cls.theme = bw, wcam, wt, theme
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)
        cls.w.show()
        cls.w.ribbon.setCurrentIndex(2)
        cls.settle()
        sd = cls.w.data.scene
        cls.src = {"positions": sd.positions.copy(), "segments": sd.segments.copy(),
                   "member_nodes": list(sd.member_nodes), "member_groups": list(sd.member_groups),
                   "member_rows": {k: dict(v) for k, v in cls.w.data.member_rows.items()},
                   "node_rows": {k: dict(v) for k, v in cls.w.data.node_rows.items()}}
        cls.rgb = {g: np.round(np.array(c[:3]) * 255).astype(int) for g, c in sd.group_colors.items()}

    @classmethod
    def tearDownClass(cls):
        cls.w.restore_display()
        cls.w.close()

    @classmethod
    def settle(cls, n=6):
        for _ in range(n):
            cls.app.processEvents()
            time.sleep(0.02)

    def setUp(self):
        self.w.restore_display()
        self.w.clear_selection()
        self.w.reset_view()

    # helpers
    @property
    def v(self):
        return self.w.viewer

    def item(self, group):
        return self.w.display_group.items()[group]

    def click_group(self, group, visible):
        from PyQt6.QtCore import Qt
        self.item(group).setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)

    def pixels(self, rgb, tol=12):
        img = self.v.canvas.render()
        return int((np.abs(img[..., :3].astype(int) - rgb).max(-1) <= tol).sum())

    def drawn_segments(self):
        return np.asarray(self.v.lines.pos) if self.v.lines.visible else np.zeros((0, 3))

    def drawn_nodes(self):
        return self.v.nodes._data["a_position"] if self.v.nodes.visible else np.zeros((0, 3))

    def members_of(self, group):
        sd = self.w.data.scene
        return [k for k, g in enumerate(sd.member_groups) if g == group]

    def camera(self):
        return self.wcam.camera_state(self.v.view.camera)

    def assert_source_unchanged(self):
        sd, d = self.w.data.scene, self.w.data
        self.assertTrue(np.array_equal(sd.positions, self.src["positions"]))
        self.assertTrue(np.array_equal(sd.segments, self.src["segments"]))
        self.assertEqual(list(sd.member_nodes), self.src["member_nodes"])
        self.assertEqual(list(sd.member_groups), self.src["member_groups"])
        self.assertEqual(d.member_rows, self.src["member_rows"])
        self.assertEqual(d.node_rows, self.src["node_rows"])
        self.assertEqual((self.w.node_table.rowCount(), self.w.member_table.rowCount()), (319, 852))

    # --- member groups ---------------------------------------------------
    def test_group_list_shows_all_rows_without_scrolling(self):
        from PyQt6.QtCore import QPoint
        btn = self.w.display_group.groups_button
        menu = btn.menu()
        menu.popup(btn.mapToGlobal(QPoint(0, btn.height())))       # open the real drop-down
        self.settle()
        try:
            lst = self.w.display_group.group_list
            self.assertGreaterEqual(lst.height(), lst.sizeHintForRow(0) * lst.count())
            self.assertEqual(lst.verticalScrollBar().maximum(), 0)
            last = lst.visualItemRect(lst.item(lst.count() - 1))
            self.assertLessEqual(last.bottom(), lst.viewport().height())
        finally:
            menu.hide()

    def test_hidden_note_near_top_of_selection_panel(self):
        sd = self.w.data.scene
        mid = sd.member_ids[self.members_of("HANGER")[0]]
        self.w.select(("member", mid))
        self.click_group("HANGER", False)
        lines = self.w.props.toPlainText().splitlines()
        self.assertEqual(lines[0], f"MEMBER {mid}")
        self.assertEqual(lines[1], "DISPLAY")
        self.assertTrue(lines[2].startswith("Hidden in the 3D view"))

    def test_all_source_groups_listed(self):
        d = self.w.data
        items = self.w.display_group.items()
        self.assertEqual(list(items), list(d.scene.group_colors))
        self.assertEqual(set(items), set(d.groups))
        self.assertEqual(len(items), 11)
        for g, it in items.items():
            self.assertEqual(it.text(), f"{g}  ({d.groups[g]})")
            self.assertTrue(it.flags() & it.flags().__class__.ItemIsUserCheckable)
        self.assertEqual(self.w.ribbon.buttons["View/Member Groups"].text(), "Member Groups")

    def test_hide_and_show_one_group_rendered(self):
        g = "HANGER"
        seg0 = self.drawn_segments().copy()
        px0 = self.pixels(self.rgb[g])
        self.assertGreater(px0, 500)
        self.click_group(g, False)                                   # real list signal path
        self.assertEqual(self.w.display.hidden, {g})
        self.assertEqual(self.pixels(self.rgb[g]), 0)                # gone from the render
        drawn = self.drawn_segments()
        self.assertEqual(len(drawn), len(seg0) - 2 * len(self.members_of(g)))
        segs = self.w.data.scene.segments
        drawn_pairs = {(pkey(drawn[i]), pkey(drawn[i + 1])) for i in range(0, len(drawn), 2)}
        for k in self.members_of(g):                              # no hanger drawn
            self.assertNotIn((pkey(segs[2 * k]), pkey(segs[2 * k + 1])), drawn_pairs)
        visible = [k for k in range(852) if k not in set(self.members_of(g))]
        for k in visible:                                         # every other member drawn
            self.assertIn((pkey(segs[2 * k]), pkey(segs[2 * k + 1])), drawn_pairs)
        self.assertIn("1 hidden", self.w.ribbon.buttons["View/Member Groups"].text())
        self.assertIn("HANGER&nbsp;(46) hidden", self.w.legend.text())
        self.click_group(g, True)
        self.assertEqual(self.pixels(self.rgb[g]), px0)
        np.testing.assert_array_equal(self.drawn_segments(), seg0)
        np.testing.assert_array_equal(np.asarray(self.v.lines.color), self.w.data.scene.segment_colors())
        self.assert_source_unchanged()

    def test_each_group_independently(self):
        sd = self.w.data.scene
        for g in sd.group_colors:
            self.click_group(g, False)
            self.assertEqual(self.w.display.hidden, {g}, g)
            self.assertEqual(len(self.drawn_segments()), 2 * (852 - len(self.members_of(g))), g)
            self.click_group(g, True)
            self.assertEqual(len(self.drawn_segments()), 1704, g)

    def test_multiple_hidden_then_show_all(self):
        groups = ("HANGER", "ARCH_DIAGONAL", "FLOOR_BEAM")
        for g in groups:
            self.click_group(g, False)
        self.assertEqual(self.w.display.hidden, set(groups))
        n_hidden = sum(len(self.members_of(g)) for g in groups)
        self.assertEqual(len(self.drawn_segments()), 2 * (852 - n_hidden))
        for g in groups:
            self.assertEqual(self.pixels(self.rgb[g]), 0, g)
        self.assertGreater(self.pixels(self.rgb["ARCH_CHORD"]), 100)    # others still drawn
        self.assertIn("3 hidden", self.w.ribbon.buttons["View/Member Groups"].text())
        self.w.display_group.show_all_button.click()
        self.assertEqual(self.w.display.hidden, set())
        np.testing.assert_array_equal(self.drawn_segments(), self.w.data.scene.segments)
        for g in groups:
            self.assertGreater(self.pixels(self.rgb[g]), 50, g)
        from PyQt6.QtCore import Qt
        self.assertTrue(all(it.checkState() == Qt.CheckState.Checked
                            for it in self.w.display_group.items().values()))
        self.assert_source_unchanged()

    def test_hide_all_groups(self):
        for g in self.w.data.scene.group_colors:
            self.click_group(g, False)
        self.assertFalse(self.v.lines.visible)
        self.assertFalse(self.v.nodes.visible)
        self.assertFalse(self.v.supports.visible)
        self.w.show_all_groups()
        self.assertTrue(self.v.lines.visible and self.v.nodes.visible and self.v.supports.visible)
        self.assertEqual(len(self.drawn_nodes()), 319)

    def test_shared_nodes_stay_visible(self):
        sd, disp = self.w.data.scene, self.w.display
        g = "HANGER"
        self.click_group(g, False)
        drawn = {pkey(p) for p in self.drawn_nodes()}
        shared = only_hidden = 0
        for i, nid in enumerate(sd.node_ids):
            groups = {sd.member_groups[k] for k in disp._incident[i]}
            pos = pkey(sd.positions[i])
            if groups - {g}:                                  # still has a visible member
                self.assertIn(pos, drawn, nid)
                shared += g in groups
            elif groups:                                      # only hidden members
                self.assertNotIn(pos, drawn, nid)
                only_hidden += 1
        self.assertGreater(shared, 0)                         # the rule was really exercised
        self.assertEqual(len(drawn), int(disp.node_mask().sum()))
        # support markers follow their node
        self.assertEqual(len(self.v.supports._data["a_position"]),
                         sum(1 for s in sd.support_node_ids if disp.node_visible(disp._node_index[s])))

    def test_labels_follow_visibility(self):
        self.v.node_labels.visible = self.v.member_labels.visible = True
        try:
            self.click_group("HANGER", False)
            self.assertEqual(len(self.v.member_labels.text), 852 - 46)
            self.assertNotIn(str(self.w.data.scene.member_ids[self.members_of("HANGER")[0]]),
                             self.v.member_labels.text)
            self.assertEqual(len(self.v.node_labels.text), int(self.w.display.node_mask().sum()))
            self.w.show_all_groups()
            self.assertEqual(len(self.v.member_labels.text), 852)
            self.assertEqual(len(self.v.node_labels.text), 319)
        finally:
            self.v.node_labels.visible = self.v.member_labels.visible = False

    def test_camera_unchanged_by_display_changes(self):
        self.w.show_view("iso_back_right")
        self.v.view.camera.scale_factor *= 0.8
        cam = self.camera()
        self.click_group("DECK_WEB", False)
        self.click_group("ARCH_WEB", False)
        self.w.set_triad_visible(False)
        self.w.restore_display()
        self.settle()
        self.assertEqual(self.camera(), cam)

    # --- selection ---------------------------------------------------------
    def test_selected_member_in_hidden_group(self):
        w, sd = self.w, self.w.data.scene
        mid = sd.member_ids[self.members_of("HANGER")[3]]
        w.select(("member", mid))
        magenta = np.array([255, 0, 255])
        self.assertGreater(self.pixels(magenta, 20), 0)
        self.click_group("HANGER", False)
        # selection kept everywhere
        self.assertEqual(w.selection, ("member", mid))
        rows = w.member_table.selectionModel().selectedRows(0)
        self.assertEqual(w.member_table.item(rows[0].row(), 0).data(self.wt.ID_ROLE), mid)
        self.assertEqual(w.tree.selectedItems()[0].data(0, self.wt.ID_ROLE), ("member", mid))
        text = w.props.toPlainText()
        self.assertIn(f"MEMBER {mid}", text)
        self.assertIn("Hidden in the 3D view: group HANGER is hidden", text)
        # nothing of it drawn: no magenta, no dimming, no marker
        cols = np.asarray(self.v.lines.color)
        self.assertFalse(np.any(np.all(np.isclose(cols, self.wt.HIGHLIGHT), axis=1)))
        self.assertTrue(np.all(cols[:, 3] == 1.0))
        self.assertFalse(w.sel_marker.visible)
        self.assertEqual(self.pixels(magenta, 20), 0)
        # shown again: highlight returns
        self.click_group("HANGER", True)
        self.assertTrue(w.sel_marker.visible)
        k = self.members_of("HANGER")[3]
        np.testing.assert_allclose(np.asarray(self.v.lines.color)[2 * k], self.wt.HIGHLIGHT)
        self.assertNotIn("Hidden in the 3D view", w.props.toPlainText())
        self.assertGreater(self.pixels(magenta, 20), 0)

    def test_selecting_hidden_member_from_table_does_not_draw_it(self):
        w, sd = self.w, self.w.data.scene
        self.click_group("HANGER", False)
        mid = sd.member_ids[self.members_of("HANGER")[0]]
        t = w.member_table
        t.selectRow(t.row(w._member_items[mid]))                 # deliberate table selection
        self.assertEqual(w.selection, ("member", mid))
        self.assertFalse(w.sel_marker.visible)
        self.assertEqual(self.pixels(np.array([255, 0, 255]), 20), 0)
        self.assertEqual(len(self.drawn_segments()), 2 * (852 - 46))
        self.assertIn("Hidden in the 3D view", w.props.toPlainText())

    def test_selected_node_hidden_only_when_all_members_hidden(self):
        w, sd, disp = self.w, self.w.data.scene, self.w.display
        # a node whose members are all hangers vs. one shared with a visible group
        only, shared = None, None
        for i, nid in enumerate(sd.node_ids):
            gs = {sd.member_groups[k] for k in disp._incident[i]}
            if gs == {"HANGER"} and only is None:
                only = nid
            if "HANGER" in gs and len(gs) > 1 and shared is None:
                shared = nid
        self.assertIsNotNone(shared)
        self.click_group("HANGER", False)
        w.select(("node", shared))
        self.assertTrue(w.sel_marker.visible)
        self.assertNotIn("Hidden in the 3D view", w.props.toPlainText())
        if only is not None:
            w.select(("node", only))
            self.assertFalse(w.sel_marker.visible)
            self.assertIn("all of its members are in hidden groups", w.props.toPlainText())

    # --- axis triad --------------------------------------------------------
    def test_axis_triad_toggle(self):
        w, disp = self.w, self.w.display
        self.assertTrue(disp.triad_available)
        btn = w.ribbon.buttons["View/Show Axis Triad"]
        self.assertTrue(btn.isChecked() and disp.triad_visible)
        red0, seg0, nodes0 = self.pixels(PURE_RED), len(self.drawn_segments()), len(self.drawn_nodes())
        self.assertGreater(red0, 30)
        others = [self.v.lines, self.v.nodes, self.v.supports]
        overlay_state = [t.visible for t in self.v._overlay]
        legend_hidden = w.legend.isHidden()
        cam = self.camera()
        btn.click()                                              # real toggle
        self.assertFalse(btn.isChecked())
        self.assertFalse(any(x.visible for x in disp.triad))     # all four triad visuals
        self.assertEqual(self.pixels(PURE_RED), 0)
        self.assertTrue(all(x.visible for x in others))           # bridge still drawn
        self.assertEqual((len(self.drawn_segments()), len(self.drawn_nodes())), (seg0, nodes0))
        self.assertGreater(self.pixels(self.rgb["ARCH_CHORD"]), 100)
        self.assertEqual([t.visible for t in self.v._overlay], overlay_state)
        self.assertEqual(w.legend.isHidden(), legend_hidden)
        self.assertEqual(self.v.view.camera.up, "+z")
        self.assertEqual(self.camera(), cam)
        btn.click()
        self.assertTrue(btn.isChecked() and disp.triad_visible)
        self.assertEqual(self.pixels(PURE_RED), red0)
        # the button always mirrors the visuals
        w.set_triad_visible(False)
        self.assertFalse(btn.isChecked())

    def test_triad_identified_from_viewer_data(self):
        from bridge_viewer.scene_data import axis_triad
        pts, length = axis_triad(self.w.data.scene)
        line, x, y, z = self.w.display.triad
        np.testing.assert_allclose(line.pos, pts)
        self.assertEqual((x.text, y.text, z.text), ("X", "Y", "Z"))
        self.assertNotIn(line, (self.v.lines,))
        self.assertNotIn(x, (self.v.node_labels, self.v.member_labels))

    # --- restore display ---------------------------------------------------
    def test_restore_display(self):
        w = self.w
        w.select(("member", 470))
        w.show_view("side")
        w.member_table.sortItems(3)
        sel_rows = [i.row() for i in w.member_table.selectionModel().selectedRows(0)]
        for g in ("ARCH_CHORD", "HANGER"):
            self.click_group(g, False)
        w.ribbon.buttons["View/Show Axis Triad"].click()
        cam = self.camera()
        btn = w.ribbon.buttons["View/Restore Display"]
        for _ in range(2):                                        # idempotent
            btn.click()
            self.assertEqual(w.display.hidden, set())
            self.assertTrue(w.display.triad_visible)
            self.assertTrue(w.ribbon.buttons["View/Show Axis Triad"].isChecked())
            np.testing.assert_array_equal(self.drawn_segments(), w.data.scene.segments)
            self.assertEqual(len(self.drawn_nodes()), 319)
            self.assertEqual(self.camera(), cam)                  # not Reset View
            self.assertEqual(w.current_view, "side")
            self.assertEqual(w.selection, ("member", 470))
            self.assertEqual([i.row() for i in w.member_table.selectionModel().selectedRows(0)],
                             sel_rows)
            self.assertTrue(w.sel_marker.visible)
            self.assertEqual(w.ribbon.buttons["View/Member Groups"].text(), "Member Groups")
        np.testing.assert_array_equal(self.v.view.camera.center, cam["center"])
        self.assert_source_unchanged()
        w.member_table.sortItems(0)

    # --- regression --------------------------------------------------------
    def test_camera_commands_work_with_hidden_groups(self):
        from vispy.util import keys
        w = self.w
        self.click_group("DECK_CHORD", False)
        w.view_cube.buttons["top"].click()
        self.assertEqual((self.v.view.camera.azimuth, self.v.view.camera.elevation), (0.0, 90.0))
        w.ribbon.buttons["View/Fit View"].click()
        self.assertEqual(w.current_view, "top")
        w.viewer.canvas.events.key_press(key=keys.Key("R"), text="r", modifiers=())
        self.assertEqual(w.current_view, "default")
        self.assertEqual(w.display.hidden, {"DECK_CHORD"})        # camera commands keep display
        be = self.v.canvas._backend
        az = self.v.view.camera.azimuth
        be._vispy_mouse_press(pos=(300, 200), button=1, buttons=[1], modifiers=())
        for k in range(1, 9):
            time.sleep(0.02)
            be._vispy_mouse_move(pos=(300 + 10 * k, 200), buttons=[1], modifiers=())
        be._vispy_mouse_release(pos=(380, 200), button=1, buttons=[], modifiers=())
        self.assertNotEqual(self.v.view.camera.azimuth, az)

    def test_ribbon_controls_theme_and_layout(self):
        from PyQt6.QtCore import QPoint
        r, w = self.w.ribbon, self.w
        self.assertLessEqual(r.height(), 110)
        page = r.widget(2).layout()
        self.assertIs(page.itemAt(2).widget(), w.view_cube)
        self.assertIs(page.itemAt(3).widget(), w.display_group)
        for label in ("Member Groups", "Show Axis Triad", "Restore Display"):
            b = r.buttons[f"View/{label}"]
            self.assertTrue(b.isEnabled() and b.toolTip() and b.property("available"), label)
            y = b.mapTo(r, QPoint(0, 0)).y()
            self.assertLessEqual(y + b.height(), r.height(), label)
        self.assertIn("does not change the camera", r.buttons["View/Restore Display"].toolTip().lower())
        self.assertEqual(w.styleSheet(), self.theme.STYLE)
        self.assertEqual(tuple(self.v.canvas.bgcolor.rgba), (1.0, 1.0, 1.0, 1.0))
        self.assertIn("NOT ANALYSIS READY", w.status_badge.text())

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
