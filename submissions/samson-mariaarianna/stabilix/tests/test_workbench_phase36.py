"""Phase 3.6 tests: read-only Model Definition Manager (inventory).

Edge cases use synthetic records; the real bridge files are only read."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402
import workbench_definitions as D  # noqa: E402
from workbench_readiness import INCOMPLETE, NOT_ASSESSED, UNKNOWN, VERIFIED  # noqa: E402


def sup(nid, raw="TBD", status="CONCEPTUAL_SUPPORT_LOCATION_ONLY", defined=False):
    return SimpleNamespace(node_id=nid, restraint_raw=raw, status_raw=status, restraint_defined=defined)


# ======================================================================= pure inventory
class AssignmentInventoryTests(unittest.TestCase):
    def test_counts_groups_and_ids(self):
        recs = [(1, "CHORD", "UNASSIGNED"), (2, "CHORD", None), (3, "WEB", "W310x97"), (4, "WEB", ""),
                (5, None, "TBD"), (6, "WEB", " W200 ")]
        a = D.assignment_inventory("section", recs)
        self.assertEqual((a.total, a.assigned, a.unassigned), (6, 2, 4))
        self.assertAlmostEqual(a.coverage, 2 / 6)
        self.assertEqual(a.missing_by_group, {"CHORD": [1, 2], "WEB": [4], "UNGROUPED": [5]})
        self.assertEqual(a.assigned_ids, [3, 6])
        self.assertEqual(a.distinct_values, ["W200", "W310x97"])
        self.assertEqual(a.status, INCOMPLETE)
        self.assertIn("2 of 6 members", a.evidence)

    def test_names_only_are_not_verified(self):
        for kind in ("section", "material"):
            a = D.assignment_inventory(kind, [(1, "A", "S355"), (2, "A", "S355")])
            self.assertEqual(a.status, NOT_ASSESSED)              # never VERIFIED from a name
            self.assertIn(f"a name is not a verified {kind} definition", a.evidence)
            self.assertIn("property", a.cannot_establish)
        mat = D.assignment_inventory("material", [(1, "A", "ASTM A36")])
        self.assertIn("elastic modulus", mat.missing)             # properties still required
        self.assertNotIn("200", mat.evidence + mat.missing)       # no invented values

    def test_empty_and_malformed(self):
        e = D.assignment_inventory("section", [])
        self.assertEqual((e.status, e.coverage, e.total), (UNKNOWN, None, 0))
        self.assertEqual(D.assignment_inventory("material", None).status, UNKNOWN)
        m = D.assignment_inventory("section", [(1, "A", "UNASSIGNED"), "junk", (2,), ("x", "A", "W1"),
                                               (True, "A", "W1")])
        self.assertEqual((m.total, len(m.malformed)), (1, 4))
        self.assertIn("4 malformed record(s) not counted", m.evidence)


class SupportInventoryTests(unittest.TestCase):
    COORDS = {204: (0.0, -18.62, 16.0), 232: (503.0, -18.62, 16.0)}

    def test_reported_locations_not_verified(self):
        s = D.support_inventory([sup(204), sup(232)], self.COORDS, {"support_locations": 2})
        self.assertEqual(s.status, INCOMPLETE)
        self.assertEqual([e.node_id for e in s.entries], [204, 232])
        self.assertEqual(s.entries[0].coords, (0.0, -18.62, 16.0))
        self.assertEqual(s.entries[0].restraint_status, "Not defined (TBD)")
        self.assertIn("not a verified support", s.entries[0].evidence)
        self.assertIn("validation.json reports support_locations = 2", s.evidence)
        for e in s.entries:                                       # nothing inferred
            self.assertNotRegex(e.restraint_status.lower(), r"pin|fix|roller")

    def test_defined_text_and_edge_cases(self):
        s = D.support_inventory([sup(204, raw="FIXED", defined=True)], self.COORDS)
        self.assertEqual(s.status, NOT_ASSESSED)
        self.assertEqual(s.entries[0].restraint_status, "Text present, not interpreted")
        self.assertEqual(D.support_inventory(None, {}).status, UNKNOWN)
        self.assertEqual(D.support_inventory([], {}).status, INCOMPLETE)
        miss = D.support_inventory([sup(999)], self.COORDS)
        self.assertIsNone(miss.entries[0].coords)
        self.assertIn("node not found", miss.entries[0].evidence)
        plain = D.support_inventory([sup(204, status=None)], self.COORDS)
        self.assertIn("reported support location (not verified)", plain.entries[0].evidence)
        for st in (s.status, miss.status, plain.status):
            self.assertNotEqual(st, VERIFIED)


class LoadInventoryTests(unittest.TestCase):
    def test_no_load_schema_is_unknown_not_none(self):
        model = SimpleNamespace(nodes={}, members={})
        L = D.load_inventory(model, {"name": "x", "photo": "Downloaded public image"})
        self.assertEqual(L.status, UNKNOWN)
        self.assertIn("no load structure", L.in_model)
        self.assertIn("contains no load", L.in_metadata)          # 'Downloaded' is not a load mention
        self.assertIn("does NOT mean the structure has no loads", L.not_established)
        self.assertEqual(len(L.checklist), 6)
        self.assertTrue(all(row[2] == "Not established" for row in L.checklist))
        self.assertEqual([r[0] for r in L.checklist][:2], ["Load types and magnitudes",
                                                           "Load directions and coordinate system"])

    def test_metadata_mentions_and_schema_present(self):
        L = D.load_inventory(SimpleNamespace(), {"notes": {"load_cases": "LC1 dead"}, "x": "live loads"})
        self.assertIn("/notes/load_cases", L.in_metadata)
        self.assertIn("text only; not load definitions", L.in_metadata)
        self.assertEqual(L.status, UNKNOWN)
        self.assertIn("unavailable", D.load_inventory(SimpleNamespace(), None).in_metadata)
        with_loads = D.load_inventory(SimpleNamespace(loads=["LC1"]), {})
        self.assertEqual(with_loads.status, NOT_ASSESSED)
        self.assertEqual(D.metadata_mentions({"a": "steel section W310"}, "section"), ["/a = steel section W310"])


# ======================================================================= real bridge (read-only)
class RealInventoryTests(unittest.TestCase):
    def test_real_inventory_matches_loaded_records(self):
        import workbench_core as core
        d = core.load_bridge()
        inv = D.build_inventory(d)
        rows = d.member_rows
        for a, field in ((inv.sections, "section_id"), (inv.materials, "material_id")):
            expect_assigned = [m for m, r in rows.items() if D._assigned(r[field])]
            self.assertEqual((a.total, a.assigned), (len(rows), len(expect_assigned)))
            self.assertEqual((a.total, a.assigned, a.unassigned), (852, 0, 852))
            self.assertEqual(sum(len(v) for v in a.missing_by_group.values()), 852)
            self.assertEqual({g: len(v) for g, v in a.missing_by_group.items()}, d.groups)
            for g, ids in a.missing_by_group.items():
                self.assertEqual(ids, sorted(m for m, r in rows.items() if r["group"] == g))
            self.assertEqual(a.status, INCOMPLETE)
        s = inv.supports
        self.assertEqual([e.node_id for e in s.entries], [x.node_id for x in d.model.support_locations])
        self.assertEqual([e.node_id for e in s.entries], [204, 232, 262, 290])
        for e in s.entries:
            n = d.node_rows[e.node_id]
            self.assertEqual(e.coords, (n["x"], n["y"], n["z"]))
            self.assertEqual(e.restraint_status, "Not defined (TBD)")
        self.assertEqual(s.status, INCOMPLETE)
        self.assertEqual(inv.loads.status, UNKNOWN)
        self.assertEqual([r[1] for r in inv.summary], [INCOMPLETE, INCOMPLETE, INCOMPLETE, UNKNOWN])


# ======================================================================= UI
class WorkbenchPhase36(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_camera as wcam
        import workbench_tables as wt
        cls.wcam, cls.wt = wcam, wt
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1536, 864)
        cls.w.show()
        for _ in range(5):
            cls.app.processEvents()
            time.sleep(0.02)

    @classmethod
    def tearDownClass(cls):
        for d in (cls.w.definitions_dialog, cls.w.readiness_dialog, cls.w.integrity_dialog):
            if d is not None:
                d.close()
        cls.w.close()

    def setUp(self):
        self.w.restore_display()
        self.w.clear_selection()

    def state(self):
        w = self.w
        hh = w.member_table.horizontalHeader()
        return (self.wcam.camera_state(w.viewer.view.camera), w.selection, set(w.display.hidden),
                w.display.triad_visible, (hh.sortIndicatorSection(), hh.sortIndicatorOrder()),
                [w.member_table.item(r, 0).data(self.wt.ID_ROLE) for r in range(5)], w.current_view)

    def leaf(self, key, group, mid):
        tree = self.w.def_trees[key]
        for i in range(tree.topLevelItemCount()):
            top = tree.topLevelItem(i)
            if top.text(0).startswith(group + " "):
                for j in range(top.childCount()):
                    if top.child(j).text(0) == f"Member {mid}":
                        return top.child(j)
        raise AssertionError((group, mid))

    def test_manager_window_real_bridge(self):
        w = self.w
        btn = w.ribbon.buttons["Model/Definition Manager"]
        self.assertTrue(btn.isEnabled() and btn.property("available"))
        btn.click()
        self.assertTrue(w.definitions_dialog.isVisible())
        t = w.def_summary
        self.assertEqual([[t.item(r, c).text() for c in range(3)] for r in range(t.rowCount())],
                         [["Cross-sections", "Incomplete", "0 / 852 (0%)"],
                          ["Materials", "Incomplete", "0 / 852 (0%)"],
                          ["Supports & restraints", "Incomplete", "0 / 4 restraints with text"],
                          ["Loads & load cases", "Unknown", "not measurable (no load schema)"]])
        self.assertIn("0 of 852 assigned (0%)", w.def_text["sections"].text())
        self.assertIn("0 of 852 assigned (0%)", w.def_text["materials"].text())
        tree = w.def_trees["sections"]
        tops = {tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())}
        self.assertEqual(len(tops), 11)
        self.assertIn("HANGER — 46 member(s) without a section", tops)
        st = w.def_support_table
        self.assertEqual([st.item(r, 0).text() for r in range(st.rowCount())], ["204", "232", "262", "290"])
        self.assertEqual(st.item(0, 4).text(), "Not defined (TBD)")
        self.assertIn("not a verified support", st.item(0, 5).text())
        self.assertIn("Unknown", w.def_text["loads"].text())
        self.assertIn("does NOT mean the structure has no loads", w.def_text["loads"].text())
        self.assertEqual(w.def_load_table.rowCount(), 6)
        self.assertEqual([w.def_tabs.tabBar().tabText(i).replace("&&", "&") for i in range(4)],
                         ["Cross-sections", "Materials", "Supports & restraints", "Loads & load cases"])
        self.app.processEvents()
        w._resize_definition_rows()
        s = w.def_summary                                         # all 4 summary rows visible
        self.assertGreaterEqual(s.viewport().height(), sum(s.rowHeight(r) for r in range(4)))
        from PyQt6.QtWidgets import QLabel
        notes = [x.text() for x in w.definitions_dialog.findChildren(QLabel)]
        self.assertTrue(any("No section, material, support or load definition is created" in t
                            and "Model Readiness remains the authoritative" in t for t in notes))

    def test_select_member_from_inventory_syncs(self):
        w = self.w
        w.show_definition_manager()
        it = self.leaf("materials", "DECK_CHORD", 5)
        w.def_trees["materials"].itemDoubleClicked.emit(it, 0)
        self.assertEqual(w.selection, ("member", 5))
        rows = w.member_table.selectionModel().selectedRows(0)
        self.assertEqual(w.member_table.item(rows[0].row(), 0).data(self.wt.ID_ROLE), 5)
        self.assertTrue(w.props.toPlainText().startswith("MEMBER 5"))
        self.assertTrue(w.sel_marker.visible)
        w.def_trees["sections"].itemDoubleClicked.emit(w.def_trees["sections"].topLevelItem(0), 0)
        self.assertEqual(w.selection, ("member", 5))                  # group rows select nothing
        w.def_support_table.cellDoubleClicked.emit(1, 0)
        self.assertEqual(w.selection, ("node", 232))

    def test_hidden_group_member_stays_hidden(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.display_group.items()["HANGER"].setCheckState(Qt.CheckState.Unchecked)
        w.show_definition_manager()
        w.def_trees["sections"].itemDoubleClicked.emit(self.leaf("sections", "HANGER", 536), 0)
        self.assertEqual(w.selection, ("member", 536))
        self.assertEqual(w.display.hidden, {"HANGER"})
        self.assertFalse(w.sel_marker.visible)
        self.assertIn("Hidden in the 3D view", w.props.toPlainText())

    def test_state_preserved_and_no_model_change(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.select(("node", 204))
        w.view_cube.buttons["top"].click()
        w.display_group.items()["ARCH_WEB"].setCheckState(Qt.CheckState.Unchecked)
        w.set_triad_visible(False)
        w.member_table.sortItems(2, Qt.SortOrder.DescendingOrder)
        before, model = self.state(), w.data.model
        rows_before = {k: dict(v) for k, v in w.data.member_rows.items()}
        w.show_definition_manager()
        w.def_refresh.click()
        for i in range(4):
            w.def_tabs.setCurrentIndex(i)
        self.assertEqual(self.state(), before)
        self.assertIs(w.data.model, model)
        self.assertEqual(w.data.member_rows, rows_before)
        self.assertTrue(all(m.section_id == "UNASSIGNED" for m in model.members.values()))
        w.member_table.sortItems(0, Qt.SortOrder.AscendingOrder)

    def test_regression_phase31_to_35(self):
        from PyQt6.QtCore import Qt, QUrl
        import numpy as np
        w = self.w
        for name in [n for row in self.wcam.VIEW_GRID for n in row]:
            w.view_cube.buttons[name].click()
            self.assertEqual(w.current_view, name)
        w.ribbon.buttons["View/Reset View"].click()
        w.display_group.items()["FLOOR_BEAM"].setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(len(w.viewer.lines.pos), 2 * (852 - 116))
        w.ribbon.buttons["View/Restore Display"].click()
        np.testing.assert_array_equal(np.asarray(w.viewer.lines.pos), w.data.scene.segments)
        w.select(("node", 204))
        w.props.anchorClicked.emit(QUrl("member:740"))
        self.assertEqual(w.selection, ("member", 740))
        w.show_data_integrity()
        self.assertEqual(w.integrity_tabs.tabText(1), "Source files (0 E · 0 W)")
        w.integrity_dialog.close()
        w.show_model_readiness()
        self.assertEqual(w.readiness.overall, "Incomplete — required model definitions are missing")
        w.readiness_dialog.close()
        self.assertIn("NOT ANALYSIS READY", w.status_badge.text())

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
