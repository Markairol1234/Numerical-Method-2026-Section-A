"""Phase 3.3 tests: read-only model inspection and connectivity.

Edge cases use small synthetic datasets (the bridge source files are never
touched).  UI tests run on a shown workbench and drive the real widgets
(panel links via QTextBrowser.anchorClicked, ribbon buttons, table cells)."""
from __future__ import annotations

import copy
import math
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402
from workbench_inspect import UNKNOWN_UNITS, ModelInspector  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402

NODES = [(1, 0.0, 0.0, 0.0), (2, 3.0, 4.0, 12.0), (3, 10.0, 0.0, 0.0), (4, 0.0, 10.0, 0.0),
         (5, 50.0, 50.0, 50.0)]                       # node 5 has no members
MEMBERS = [(10, 1, 2, "CHORD", "UNASSIGNED", "UNASSIGNED"), (11, 2, 3, "CHORD", None, None),
           (12, 2, 4, "WEB", "W310x97", "S355")]


def codes(findings):
    return [(f.severity, f.check, f.record_id) for f in findings]


# ======================================================================= pure
class InspectorUnitTests(unittest.TestCase):
    def test_connectivity_multiple_members(self):
        i = ModelInspector(NODES, MEMBERS, "m", "test")
        self.assertEqual(i.connectivity(2), [10, 11, 12])
        self.assertEqual(i.connectivity(1), [10])
        self.assertEqual(i.node_info(2)["members"], [10, 11, 12])

    def test_node_without_members_and_unknown_node(self):
        i = ModelInspector(NODES, MEMBERS)
        self.assertEqual(i.connectivity(5), [])
        self.assertEqual(i.node_info(5)["members"], [])
        self.assertIsNone(i.connectivity(999))
        self.assertIsNone(i.node_info(999))

    def test_endpoints_and_euclidean_length(self):
        i = ModelInspector(NODES, MEMBERS, "m", "test")
        info = i.member_info(10)
        self.assertEqual((info["start"]["id"], info["end"]["id"]), (1, 2))
        self.assertEqual(info["start"]["coords"], (0.0, 0.0, 0.0))
        self.assertEqual(info["end"]["coords"], (3.0, 4.0, 12.0))
        self.assertEqual(info["length"], 13.0)              # sqrt(9 + 16 + 144)
        self.assertEqual(info["group"], "CHORD")
        # unrounded source values are used
        nodes = [(1, 0.123456789, -1.987654321, 2.5), (2, 7.000000001, 3.3333333333, -4.25)]
        j = ModelInspector(nodes, [(1, 1, 2)])
        expect = math.sqrt(sum((b - a) ** 2 for a, b in zip(nodes[0][1:], nodes[1][1:])))
        self.assertEqual(j.member_info(1)["length"], expect)

    def test_units_labels(self):
        self.assertEqual(ModelInspector(NODES, MEMBERS).units_label, UNKNOWN_UNITS)
        self.assertEqual(ModelInspector(NODES, MEMBERS, "UNKNOWN").units_label, UNKNOWN_UNITS)
        self.assertEqual(ModelInspector(NODES, MEMBERS).unit_symbol, "(units unknown)")
        lab = ModelInspector(NODES, MEMBERS, "m", "model_metadata.json 'units'").units_label
        self.assertEqual(lab, "m (source-defined: model_metadata.json 'units')")

    def test_section_material_status_kept_truthfully(self):
        i = ModelInspector(NODES, MEMBERS)
        self.assertEqual((i.member_info(10)["section"], i.member_info(10)["material"]),
                         ("UNASSIGNED", "UNASSIGNED"))
        self.assertEqual((i.member_info(11)["section"], i.member_info(11)["material"]),
                         ("UNASSIGNED", "UNASSIGNED"))            # None in source -> UNASSIGNED
        self.assertEqual((i.member_info(12)["section"], i.member_info(12)["material"]),
                         ("W310x97", "S355"))                      # source text kept verbatim
        short = ModelInspector(NODES, [(1, 1, 2)])
        self.assertEqual(short.member_info(1)["section"], "UNASSIGNED")

    def test_missing_endpoint_reference(self):
        i = ModelInspector(NODES, MEMBERS + [(20, 1, 999)])
        info = i.member_info(20)
        self.assertEqual(info["start"]["status"], "ok")
        self.assertEqual(info["end"]["status"], "missing")
        self.assertIsNone(info["length"])
        self.assertIn("999", info["length_status"])
        self.assertIn(("ERROR", "unresolved_endpoint", 20), codes(i.integrity()))
        self.assertIn(20, i.connectivity(1))                          # resolvable end still linked

    def test_duplicate_ids(self):
        nodes = NODES + [(2, 99.0, 99.0, 99.0)]
        members = MEMBERS + [(11, 1, 3)]
        i = ModelInspector(nodes, members)
        f = codes(i.integrity())
        self.assertIn(("ERROR", "duplicate_node_id", 2), f)
        self.assertIn(("ERROR", "duplicate_member_id", 11), f)
        self.assertEqual(i.node_info(2)["coords"], (3.0, 4.0, 12.0))  # first record used
        self.assertEqual(i.member_info(11)["end"]["id"], 3)
        self.assertEqual(i.connectivity(3), [11])                     # duplicate not double-counted

    def test_non_finite_coordinates(self):
        nodes = NODES + [(7, float("nan"), 0.0, 0.0), (8, 0.0, float("inf"), 0.0), (9, "abc", 0, 0)]
        members = MEMBERS + [(40, 1, 7), (41, 8, 2), (42, 9, 1)]
        i = ModelInspector(nodes, members)
        f = codes(i.integrity())
        for nid in (7, 8, 9):
            self.assertIn(("ERROR", "non_finite_node", nid), f)
            self.assertFalse(i.node_info(nid)["finite"])
        for mid in (40, 41, 42):
            self.assertIn(("ERROR", "non_finite_endpoint", mid), f)
            self.assertIsNone(i.member_info(mid)["length"])

    def test_zero_length_members(self):
        nodes = NODES + [(6, 3.0, 4.0, 12.0)]                         # same point as node 2
        i = ModelInspector(nodes, MEMBERS + [(30, 2, 6), (31, 1, 1)])
        f = codes(i.integrity())
        self.assertIn(("ERROR", "zero_length", 30), f)                # importer's established rule
        self.assertIn(("ERROR", "zero_length", 31), f)                # self-loop
        self.assertEqual(i.member_info(30)["length"], 0.0)
        self.assertEqual(i.member_info(30)["length_status"], "zero length")

    def test_empty_and_malformed_data(self):
        e = ModelInspector([], [])
        self.assertEqual(codes(e.integrity()), [("WARNING", "empty_nodes", None),
                                                ("WARNING", "empty_members", None)])
        self.assertEqual((e.node_ids(), e.member_ids()), ([], []))
        n = ModelInspector(None, None)
        self.assertEqual(len(n.integrity()), 2)
        bad = ModelInspector([(1, 0.0, 0.0), "x", (2.5, 0, 0, 0), (3, 1.0, 2.0, 3.0)],
                             [(1,), None, ("a", 1, 2), (5, 3, 3)])
        f = codes(bad.integrity())
        self.assertEqual(sum(1 for c in f if c[1] == "malformed_node_record"), 3)
        self.assertEqual(sum(1 for c in f if c[1] == "malformed_member_record"), 3)
        self.assertEqual(bad.node_ids(), [3])
        self.assertIn(("ERROR", "zero_length", 5), f)
        odd = ModelInspector(5, 7)                                    # not iterable at all
        self.assertTrue(any(c[1] == "malformed_node_record" for c in codes(odd.integrity())))

    def test_clean_data_has_no_findings(self):
        self.assertEqual(ModelInspector(NODES, MEMBERS).integrity(), [])

    def test_source_records_not_mutated_and_cache_refresh(self):
        nodes, members = copy.deepcopy(NODES), copy.deepcopy(MEMBERS)
        i = ModelInspector(nodes, members)
        i.integrity(), i.member_info(10), i.connectivity(2)
        self.assertEqual((nodes, members), (NODES, MEMBERS))
        members.append((13, 5, 1))                                    # source changes
        self.assertEqual(i.connectivity(5), [])                       # cached
        i.refresh()
        self.assertEqual(i.connectivity(5), [13])                     # rebuilt


# ======================================================================= real model
class InspectorRealModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import workbench_core as core
        cls.data = core.load_bridge()
        cls.i = ModelInspector.from_bridge(cls.data)

    def test_connectivity_matches_member_endpoints(self):
        expect = {n: [] for n in self.data.node_rows}
        for mid, r in self.data.member_rows.items():
            for n in {r["start"], r["end"]}:
                expect[n].append(mid)
        for nid, mids in expect.items():
            self.assertEqual(self.i.connectivity(nid), sorted(mids), nid)
        self.assertEqual(self.i.connectivity(204), [455, 511, 512, 513, 739, 740])

    def test_lengths_match_source_coordinates(self):
        for mid, r in self.data.member_rows.items():
            a, b = self.data.node_rows[r["start"]], self.data.node_rows[r["end"]]
            L = math.sqrt((b["x"] - a["x"]) ** 2 + (b["y"] - a["y"]) ** 2 + (b["z"] - a["z"]) ** 2)
            self.assertAlmostEqual(self.i.member_info(mid)["length"], L, places=12)
            self.assertAlmostEqual(self.i.member_info(mid)["length"], r["length"], places=9)

    def test_real_integrity_and_units(self):
        f = self.i.integrity()
        self.assertFalse([x for x in f if x.source == "inspection"])  # clean source data
        self.assertTrue(all(x.severity == "INFO" for x in f if x.source == "importer"))
        self.assertEqual((len(self.i.node_ids()), len(self.i.member_ids())), (319, 852))
        self.assertEqual(self.i.units_label, "m (source-defined: model_metadata.json 'units')")
        self.assertEqual({self.i.member_info(m)["section"] for m in self.i.member_ids()}, {"UNASSIGNED"})


# ======================================================================= UI
class WorkbenchPhase33(unittest.TestCase):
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
        if cls.w.integrity_dialog is not None:
            cls.w.integrity_dialog.close()
        cls.w.close()

    @classmethod
    def settle(cls, n=5):
        for _ in range(n):
            cls.app.processEvents()
            time.sleep(0.02)

    def setUp(self):
        self.w.inspector = ModelInspector.from_bridge(self.w.data)
        self.w.restore_display()
        self.w.clear_selection()
        self.w.reset_view()

    def click_link(self, href):
        from PyQt6.QtCore import QUrl
        self.w.props.anchorClicked.emit(QUrl(href))                   # what a click emits

    def text(self):
        return self.w.props.toPlainText()

    def state(self):
        return (self.wcam.camera_state(self.w.viewer.view.camera), set(self.w.display.hidden),
                self.w.display.triad_visible)

    def table_id(self, table):
        rows = table.selectionModel().selectedRows(0)
        return table.item(rows[0].row(), 0).data(self.wt.ID_ROLE) if rows else None

    def test_node_connectivity_panel(self):
        self.w.select(("node", 204))
        t = self.text()
        self.assertIn("Connected members (6): 455, 511, 512, 513, 739, 740", t)
        self.assertIn("X = 0.000000 m", t)
        self.assertIn("CONNECTIVITY (FROM MEMBER ENDPOINTS)", t)
        html = self.w.props.toHtml()
        for m in (455, 511, 512, 513, 739, 740):
            self.assertIn(f'href="member:{m}"', html)

    def test_click_connected_member_syncs_selection(self):
        w = self.w
        w.select(("node", 204))
        cam = self.state()
        with mock.patch.object(w, "select", wraps=w.select) as sel:
            self.click_link("member:511")
            self.assertEqual(sel.call_count, 1)                      # no recursive loop
        self.assertEqual(w.selection, ("member", 511))
        self.assertEqual(self.table_id(w.member_table), 511)
        self.assertEqual(self.table_id(w.node_table), None)
        self.assertEqual(w.tree.selectedItems()[0].data(0, self.wt.ID_ROLE), ("member", 511))
        self.assertTrue(self.text().startswith("MEMBER 511"))
        self.assertTrue(w.sel_marker.visible)
        self.click_link("node:204")                                  # endpoint link back
        self.assertEqual(w.selection, ("node", 204))
        self.assertEqual(self.table_id(w.node_table), 204)
        self.assertEqual(self.state(), cam)                          # camera / display untouched
        self.click_link("bogus:1")                                   # ignored safely
        self.click_link("member:abc")
        self.assertEqual(w.selection, ("node", 204))

    def test_member_endpoint_panel(self):
        self.w.select(("member", 536))
        t = self.text()
        self.assertIn("Start node: 212", t)
        self.assertIn("End node: 38", t)
        self.assertIn("Group: HANGER", t)
        self.assertIn("ENDPOINTS (SOURCE COORDINATES)", t)
        self.assertIn("Start 212: X 143.714, Y -18.620, Z 97.388", t)
        self.assertIn("End 38: X 143.714, Y -18.620, Z 52.000", t)
        self.assertIn("GEOMETRY (COMPUTED FROM ENDPOINTS)", t)
        self.assertIn("Geometric length: 45.388 m", t)
        self.assertIn("units: m (source-defined: model_metadata.json 'units')", t)
        self.assertIn("Section: UNASSIGNED", t)
        self.assertIn("Material: UNASSIGNED", t)
        self.assertNotRegex(t, r"\d+(\.\d+)?\s*(kN|kPa|MPa|GPa)\b")

    def test_empty_connectivity_state_in_panel(self):
        d = self.w.data
        nodes = [(n, r["x"], r["y"], r["z"]) for n, r in d.node_rows.items()]
        members = [(m, r["start"], r["end"], r["group"], r["section_id"], r["material_id"])
                   for m, r in d.member_rows.items() if 204 not in (r["start"], r["end"])]
        self.w.inspector = ModelInspector(nodes, members, "m", "test copy")
        self.w.select(("node", 204))
        self.assertIn("Connected members (0): none — no member references this node", self.text())

    def test_missing_endpoint_and_unknown_units_in_panel(self):
        d = self.w.data
        nodes = [(n, r["x"], r["y"], r["z"]) for n, r in d.node_rows.items()]
        members = [(m, r["start"], 99999 if m == 536 else r["end"], r["group"], r["section_id"],
                    r["material_id"]) for m, r in d.member_rows.items()]
        self.w.inspector = ModelInspector(nodes, members)            # no units in this copy
        self.w.select(("member", 536))
        t = self.text()
        self.assertIn("End 99999: node 99999 not found in the node data", t)
        self.assertIn("Geometric length: not computed: node 99999 not found", t)
        self.assertIn("units: units unknown (not stated in the source data)", t)
        self.assertEqual(d.member_rows[536]["end"], 38)              # real data untouched

    def test_hidden_group_member_via_link_stays_hidden(self):
        w = self.w
        w.display_group.items()["HANGER"].setCheckState(Qt.CheckState.Unchecked)
        w.select(("node", 212))                                      # shared node (arch + hanger)
        self.assertTrue(w.sel_marker.visible)
        before = self.state()
        self.click_link("member:536")
        self.assertEqual(w.selection, ("member", 536))
        self.assertEqual(w.display.hidden, {"HANGER"})               # not shown automatically
        self.assertFalse(w.sel_marker.visible)
        self.assertIn("Hidden in the 3D view: group HANGER is hidden", self.text())
        self.assertIn("Geometric length: 45.388 m", self.text())
        self.assertEqual(self.state(), before)

    def test_camera_and_display_preserved_while_inspecting(self):
        w = self.w
        w.view_cube.buttons["iso_back_right"].click()
        w.display_group.items()["DECK_WEB"].setCheckState(Qt.CheckState.Unchecked)
        w.set_triad_visible(False)
        before = self.state()
        for key in (("node", 1), ("member", 1), ("node", 204), ("member", 852)):
            w.select(key)
        self.click_link("member:455")
        w.show_data_integrity()
        self.assertEqual(self.state(), before)
        self.assertEqual(w.current_view, "iso_back_right")

    def test_data_integrity_report_real_model(self):
        w = self.w
        btn = w.ribbon.buttons["Model/Data Integrity"]
        self.assertTrue(btn.isEnabled() and btn.property("available"))
        btn.click()
        d = w.integrity_dialog
        self.assertTrue(d.isVisible())
        self.assertIn("319 nodes · 852 members checked", w.integrity_summary.text())
        self.assertIn("0 errors, 0 warnings", w.integrity_summary.text())
        t = w.integrity_table
        rows = [[t.item(r, c).text() for c in range(5)] for r in range(t.rowCount())]
        self.assertTrue(all(r[0] == "INFO" and r[3] == "importer" for r in rows))
        note = d.findChild(type(w.integrity_summary), "integrityNote").text()
        self.assertIn("not a structural validation", note)
        self.assertIn("GEOMETRY ONLY — NOT ANALYSIS READY", note)
        self.assertIn("0 errors, 0 warnings", w._integrity_item.text())
        d.close()

    def test_data_integrity_findings_identify_and_select_records(self):
        w = self.w
        d = w.data
        nodes = [(n, r["x"], r["y"], r["z"]) for n, r in d.node_rows.items()]
        nodes.append((204, 1.0, 2.0, 3.0))                           # duplicate node ID
        members = [(m, r["start"], 99999 if m == 536 else r["end"], r["group"]) for m, r in d.member_rows.items()]
        w.inspector = ModelInspector(nodes, members, "m", "test copy")
        w.show_data_integrity()
        t = w.integrity_table
        rows = {(t.item(r, 1).text(), t.item(r, 2).text()): r for r in range(t.rowCount())}
        self.assertIn(("duplicate_node_id", "node 204"), rows)
        self.assertIn(("unresolved_endpoint", "member 536"), rows)
        self.assertEqual(t.item(rows[("unresolved_endpoint", "member 536")], 0).text(), "ERROR")
        self.assertIn("2 errors", w.integrity_summary.text())
        t.cellDoubleClicked.emit(rows[("unresolved_endpoint", "member 536")], 4)
        self.assertEqual(w.selection, ("member", 536))
        self.assertEqual(self.table_id(w.member_table), 536)
        w.integrity_dialog.close()

    def test_regression_display_and_orientation(self):
        from PyQt6.QtCore import Qt
        w = self.w
        w.select(("member", 470))
        for name in [n for row in self.wcam.VIEW_GRID for n in row]:
            w.view_cube.buttons[name].click()
            v = self.wcam.VIEWS[name]
            self.assertEqual((w.viewer.view.camera.azimuth, w.viewer.view.camera.elevation),
                             (v["azimuth"], v["elevation"]))
        w.display_group.items()["ARCH_CHORD"].setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(len(w.viewer.lines.pos), 2 * (852 - 112))
        w.ribbon.buttons["View/Show Axis Triad"].click()
        self.assertFalse(w.display.triad_visible)
        w.ribbon.buttons["View/Restore Display"].click()
        self.assertEqual((w.display.hidden, w.display.triad_visible), (set(), True))
        np.testing.assert_array_equal(np.asarray(w.viewer.lines.pos), w.data.scene.segments)
        self.assertEqual(w.selection, ("member", 470))
        self.assertIn("NOT ANALYSIS READY", w.status_badge.text())
        self.assertEqual((len(w.data.scene.node_ids), len(w.data.scene.member_ids)), (319, 852))

    def test_no_solver_imports_and_no_writes(self):
        new = {m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(self.before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
