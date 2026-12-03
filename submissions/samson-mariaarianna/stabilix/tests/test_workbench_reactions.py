"""Support-reaction display for accepted BRIDGE_REVISED results (2026-11-07).

Uses the EXISTING first-run R1 results (read only; nothing is solved or regenerated) and temporary
tampered copies.  Convention under test (approved, Option A): forces applied BY the supports TO the
bridge; arrow head at the support node, tail at node - scale * force.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))
sys.path.insert(0, str(DEV / "tests"))

import workbench_core as core  # noqa: E402
import workbench_reactions as wrx  # noqa: E402
import workbench_results_file as wrf  # noqa: E402

R1_GEO = DEV / "geometry_revisions" / "sydney_harbour_bridge_R1.geometry.json"
RES_DIR = DEV / "analysis_results" / "2026-11-07_R1_LC1_SW_MEMBERS_first_run"
RUN1, RUN2 = RES_DIR / "run1.results.json", RES_DIR / "run2.results.json"
SUPPORTS = (204, 232, 262, 290)
LABEL = "CONCEPTUAL REVISED BRIDGE MODEL (R1) — NOT VERIFIED AS-BUILT — NOT NSCP 2015 COMPLIANCE"
DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]
_TMP = None


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts and "__pycache__" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for pat in ("*.py", "geometry_revisions/*", "definitions/*", "benchmarks/synthetic/*",
                "analysis_results/*/*"):
        for p in DEV.glob(pat):
            if p.is_file():
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def setUpModule():
    global _TMP, BEFORE, DATA, FR, DOC
    BEFORE = snapshot()
    _TMP = tempfile.TemporaryDirectory()
    DATA = core.load_revised_geometry(R1_GEO)
    FR = wrf.load_file(RUN1, wrf.LoadedGeometry.revised(DATA.node_rows, DATA.member_rows,
                                                        DATA.source_path, DATA.source_sha256))
    assert FR.accepted and FR.is_revised
    DOC = json.loads(RUN1.read_text(encoding="utf-8"))


def tearDownModule():
    _TMP.cleanup()


def write(doc, name) -> Path:
    p = Path(_TMP.name) / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def pos():
    sd = DATA.scene
    return {n: sd.positions[sd.node_ids.index(n)] for n in SUPPORTS}


# ======================================================================= numerical (no Qt)
class Numerics(unittest.TestCase):
    def test_01_values_match_file_after_unit_conversion(self):
        rows, tot = wrx.table(FR.reactions, SUPPORTS)
        file_r = DOC["results"]["reactions"]
        self.assertEqual([r[0] for r in rows], ["204", "232", "262", "290", "Total"])
        for label, cells in rows[:4]:
            v = file_r[label]
            for k, col in ((0, 0), (1, 1), (2, 2)):
                self.assertEqual(cells[col][1], v[k])                       # stored SI value unchanged
                self.assertEqual(cells[col][0], f"{v[k] / 1e3:,.1f}")       # kN text
            self.assertAlmostEqual(cells[3][1], math.sqrt(sum(c * c for c in v[:3])), places=6)
            for k, col in ((3, 4), (4, 5), (5, 6)):
                self.assertEqual(cells[col][1], v[k])
                self.assertEqual(cells[col][0], "≈ 0")                      # |M| ~ 1e-9 N*m
        self.assertEqual(rows[0][1][2][0], "38,180.3")
        self.assertEqual(rows[1][1][2][0], "37,022.7")
        self.assertEqual(rows[0][1][0][0], "43,354.3")
        self.assertEqual(wrx.fmt_knm(12_345.0), "12.345")                   # non-zero moments in kN*m
        self.assertEqual(wrx.fmt_knm(-0.0009), "≈ 0")

    def test_02_03_support_set_and_records_validated(self):
        r = dict(FR.reactions)
        cases = []
        m = dict(r); del m[232]; cases.append((m, "no reaction for support"))
        e = dict(r); e[73] = (0.0,) * 6; cases.append((e, "not supports"))
        for c in (math.nan, math.inf):
            f = dict(r); f[204] = (0.0, 0.0, c, 0.0, 0.0, 0.0); cases.append((f, "not finite"))
        s = dict(r); s[204] = r[204][:5]; cases.append((s, "expected 6"))
        cases.append((list(r.items()) + [(204, r[204])], "more than one"))
        cases.append(([(n, v) for n, v in r.items() if n != 204] + [("204", r[204])], "non-integer"))
        cases.append(([(n, v) for n, v in r.items() if n != 204] + [(True, r[204])], "non-integer"))
        for rec, text in cases:
            for fn in (lambda: wrx.check_reactions(rec, SUPPORTS), lambda: wrx.table(rec, SUPPORTS),
                       lambda: wrx.arrows(rec, SUPPORTS, pos(), 0.5)):
                with self.assertRaises(wrx.ReactionError) as cm:
                    fn()
                self.assertIn(text, str(cm.exception))
        with self.assertRaises(wrx.ReactionError):
            wrx.check_reactions(r, SUPPORTS, frame="REV03_YUP")
        with self.assertRaises(wrx.ReactionError):
            wrx.check_reactions(r, (204, 204, 262, 290))
        self.assertEqual(list(wrx.check_reactions(r, SUPPORTS)), list(SUPPORTS))

    def test_04_05_06_07_directions_heads_and_lengths(self):
        p = pos()
        for s in (0.1, 0.25, 0.5, 1.0, 3.0):
            arr = wrx.arrows(FR.reactions, SUPPORTS, p, s)
            self.assertEqual(len(arr), 8)                                   # 4 supports x 2 components
            for a in arr:
                self.assertTrue(np.array_equal(a.head, p[a.node]), (s, a.node))   # head AT the node
                f = np.array(a.force_n)
                d = np.array(a.head) - np.array(a.tail)                     # tail -> head direction
                self.assertTrue(np.allclose(d, s * f / 1e6, rtol=0, atol=1e-9))
                self.assertAlmostEqual(np.linalg.norm(d), s * np.linalg.norm(f) / 1e6, places=9)
                if a.component == "vertical":
                    self.assertEqual(tuple(f[:2]), (0.0, 0.0))
                    self.assertGreater(f[2], 0)
                    self.assertGreater(a.head[2], a.tail[2])               # positive FZ points up
                else:
                    self.assertEqual(f[2], 0.0)
                    fx, fy = FR.reactions[a.node][:2]
                    self.assertEqual(np.sign(a.head[0] - a.tail[0]), np.sign(fx))
                    self.assertEqual(np.sign(a.head[1] - a.tail[1]), np.sign(fy))
        a1 = {(a.node, a.component): a for a in wrx.arrows(FR.reactions, SUPPORTS, p, 1.0)}
        a2 = {(a.node, a.component): a for a in wrx.arrows(FR.reactions, SUPPORTS, p, 2.0)}
        for k in a1:                                                        # one common scale: lengths x2
            l1 = np.linalg.norm(np.subtract(a1[k].head, a1[k].tail))
            l2 = np.linalg.norm(np.subtract(a2[k].head, a2[k].tail))
            self.assertAlmostEqual(l2, 2 * l1, places=9)
        v204 = a1[(204, "vertical")]
        self.assertAlmostEqual(v204.tail[2], 16.0 - 38.180321900011994, places=9)
        self.assertEqual(wrx.arrow_rows(list(a1.values()), "vertical").shape, (4, 6))

    def test_08_scales(self):
        self.assertEqual(wrx.arrows(FR.reactions, SUPPORTS, pos(), 0), [])  # zero: nothing drawn
        self.assertIn("ARROWS NOT DRAWN", wrx.scale_label(0))
        for s in (-0.5, math.nan, math.inf, -math.inf, True, None, "0.5"):
            with self.assertRaises(wrx.ReactionError, msg=repr(s)):
                wrx.arrows(FR.reactions, SUPPORTS, pos(), s)
            with self.assertRaises(wrx.ReactionError, msg=repr(s)):
                wrx.scale_label(s)
        self.assertEqual(wrx.SCALES_M_PER_MN, (0.1, 0.25, 0.5, 1.0))
        self.assertEqual(wrx.DEFAULT_SCALE, 0.5)

    def test_09_totals_and_balance(self):
        rows, tot = wrx.table(FR.reactions, SUPPORTS)
        self.assertAlmostEqual(tot[2], 150405966.6411, places=3)
        self.assertLess(abs(tot[0]), 1e-5)
        self.assertLess(abs(tot[1]), 1e-5)
        self.assertEqual(rows[-1][0], "Total")
        self.assertEqual(rows[-1][1][2][0], "150,406.0")
        b = wrx.balance(FR.reactions, SUPPORTS, FR.equilibrium["applied_total_about_origin"])
        self.assertAlmostEqual(b["applied_total"][2], -150405966.6410695, places=3)
        self.assertLess(max(abs(c) for c in b["residual"]), 1e-3)
        self.assertLess(b["relative"], 1e-12)
        t = wrx.balance_text(b)
        self.assertIn("-150,405.97 kN", t)
        self.assertIn("150,405.97 kN", t)
        with self.assertRaises(wrx.ReactionError):
            wrx.balance(FR.reactions, SUPPORTS, [0.0, math.nan, 0.0])

    def test_10_inputs_untouched(self):
        sd = DATA.scene
        before = (copy.deepcopy(FR.reactions), sd.positions.tobytes(), sd.support_positions.tobytes(),
                  list(DATA.supports))
        for s in wrx.SCALES_M_PER_MN:
            wrx.arrows(FR.reactions, SUPPORTS, pos(), s)
            wrx.table(FR.reactions, SUPPORTS)
        self.assertEqual((FR.reactions, sd.positions.tobytes(), sd.support_positions.tobytes(),
                          list(DATA.supports)), before)

    def test_15_labels(self):
        for s in (0.1, 0.25, 0.5, 1.0):
            t = wrx.scale_label(s)
            self.assertIn(f"ARROW LENGTHS SCALED FOR DISPLAY — 1 MN = {s:g} m", t)
            self.assertIn("BY each support TO the bridge", t)
            self.assertIn("computed reactions", t)
        self.assertEqual(wrx.scale_label(0.5).split(" · ")[0], "ARROW LENGTHS SCALED FOR DISPLAY — 1 MN = 0.5 m")
        self.assertEqual(wrx.node_label(204, FR.reactions[204]), "Node 204 · R = 57.77 MN")
        for txt in (wrx.scale_label(0.5), wrx.node_label(204, FR.reactions[204])):
            self.assertNotIn("pinned", txt.lower())
        # supports sharing an x position get staggered (non-overlapping) label positions
        arr = wrx.arrows(FR.reactions, SUPPORTS, pos(), 0.5)
        lp = dict(zip(SUPPORTS, wrx.label_positions(arr, SUPPORTS, pos())))
        self.assertEqual(lp[204][:2], (0.0, -18.62))
        tail = {a.node: a.tail[2] for a in arr if a.component == "vertical"}
        self.assertAlmostEqual(lp[204][2], tail[204] - 2.0, places=9)        # first at its x: 2 m below
        self.assertAlmostEqual(lp[262][2], tail[262] - 22.0, places=9)       # second: staggered 20 m more
        self.assertEqual(wrx.label_anchors(SUPPORTS, pos()), ["left", "right", "left", "right"])  # text inward
        self.assertNotEqual(lp[204][2], lp[262][2])
        self.assertNotEqual(lp[232][2], lp[290][2])
        self.assertEqual(wrx.fmt_kn(-1e-3), "0.0")                          # no "-0.0"
        rows, _ = wrx.table(FR.reactions, SUPPORTS)
        self.assertNotIn("-0.0", [c[0] for c in rows[-1][1]])


# ======================================================================= the window
class RevisedWindowReactions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mods_before = {m for m in sys.modules if m.startswith("frame_solver")
                           or m in ("workbench_analysis_runner", "workbench_self_weight")}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        cls.bw = bw
        cls.w = bw.BridgeWorkbench(revised_path=R1_GEO)
        cls.w.resize(1400, 850)
        cls.initial_scale = cls.w.reaction_scale_box.currentData()        # the default at start-up

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.w.clear_displacement_results()
        self.w.show_all_groups()
        self.w.select(None)
        self.w.reaction_scale_box.setCurrentIndex(wrx.SCALES_M_PER_MN.index(wrx.DEFAULT_SCALE))

    def btn(self):
        return self.w.ribbon.buttons["Results/Reactions"]

    def test_default_scale_at_start_up(self):
        self.assertEqual(self.initial_scale, 0.5)

    def loaded(self):
        fr = self.w.load_analysis_results(RUN1)
        self.assertTrue(fr.accepted, fr.reasons)
        return fr

    def test_activation_default_table_and_labels(self):
        w = self.w
        self.assertFalse(self.btn().isEnabled())
        self.assertTrue(self.btn().toolTip().startswith("Unavailable — "))
        self.assertIsNone(w.show_reactions())
        self.loaded()
        self.assertTrue(self.btn().isEnabled())
        self.assertFalse(w.display.reactions_active)
        self.btn().click()
        self.assertEqual(w.reaction_scale, 0.5)
        self.assertEqual(w.reaction_scale_box.currentData(), 0.5)
        self.assertTrue(w.reactions_label.text().startswith("ARROW LENGTHS SCALED FOR DISPLAY — 1 MN = 0.5 m"))
        self.assertIn(LABEL, w.reactions_label.toolTip())
        self.assertFalse(w.reactions_bar.isHidden())
        p = w.results_panel
        self.assertTrue(p.reactions_shown)
        self.assertEqual(p.reactions_table.rowCount(), 5)
        self.assertEqual([p.reactions_table.item(r, 0).text() for r in range(5)],
                         ["204", "232", "262", "290", "Total"])
        self.assertEqual(p.reactions_table.item(0, 3).text(), "38,180.3")
        self.assertEqual(p.reactions_table.item(0, 3).data(self.bw.wt.SORT_ROLE),
                         DOC["results"]["reactions"]["204"][2])             # computed value, not scaled
        self.assertEqual(p.reactions_table.item(0, 5).text(), "≈ 0")
        self.assertIn("computed values", p.reactions_title.text())
        self.assertIn(LABEL, p.reactions_title.text())
        self.assertIn("150,405.97 kN", p.reactions_note.text())
        self.assertIn("BY each support TO the bridge", p.reactions_note.text())
        self.assertNotIn("pinned", (p.reactions_note.text() + w.reactions_label.text()).lower())
        self.assertEqual(w.display.reaction_labels_drawn(),
                         ["Node 204 · R = 57.77 MN", "Node 232 · R = 55.71 MN", "Node 262 · R = 55.71 MN",
                          "Node 290 · R = 57.77 MN"])
        self.btn().click()                                                  # toggle off
        self.assertIsNone(w.reaction_scale)
        self.assertFalse(w.display.reactions_active)
        self.assertFalse(p.reactions_shown)

    def test_drawn_arrows_and_scale_control(self):
        w = self.w
        self.loaded()
        w.show_reactions()
        sd = w.data.scene
        for i, s in enumerate(wrx.SCALES_M_PER_MN):
            w.reaction_scale_box.setCurrentIndex(i)
            self.assertEqual(w.reaction_scale, s)
            arr = wrx.arrows(w.file_result.reactions, SUPPORTS,
                             {n: sd.positions[sd.node_ids.index(n)] for n in SUPPORTS}, s)
            for c in ("vertical", "horizontal"):
                self.assertTrue(np.array_equal(w.display.reaction_draw_buffer(c), wrx.arrow_rows(arr, c)), (s, c))
            vis = w.display.reaction_visuals
            self.assertTrue(vis["vertical"].visible and vis["horizontal"].visible
                            and vis["labels_left"].visible and vis["labels_right"].visible)
            self.assertEqual(list(vis["labels_left"].text), ["Node 204 · R = 57.77 MN", "Node 262 · R = 55.71 MN"])
            self.assertEqual(list(vis["labels_right"].text), ["Node 232 · R = 55.71 MN", "Node 290 · R = 57.77 MN"])
            self.assertIn(f"1 MN = {s:g} m", w.reactions_label.text())
        self.assertIsNone(w.set_reaction_scale(-1))                         # invalid: nothing drawn
        self.assertFalse(w.display.reactions_active)
        self.assertFalse(w.results_panel.reactions_shown)

    def test_10_window_keeps_originals(self):
        w = self.w
        sd = w.data.scene
        fr = self.loaded()
        before = (copy.deepcopy(fr.reactions), sd.positions.tobytes(), sd.support_positions.tobytes(),
                  list(w.data.supports), w._base_colors.tobytes())
        for s in wrx.SCALES_M_PER_MN:
            w.show_reactions(s) if w.reaction_scale is None else w.set_reaction_scale(s)
        w.clear_displacement_results()
        self.assertEqual((fr.reactions, sd.positions.tobytes(), sd.support_positions.tobytes(),
                          list(w.data.supports), w._base_colors.tobytes()), before)
        self.assertTrue(w.viewer.supports.visible)                         # support markers still drawn

    def test_11_group_visibility_follows_support_markers(self):
        w = self.w
        self.loaded()
        w.show_reactions()
        for g in w.display.groups:                                         # supports lose all members
            w.set_group_visible(g, False)
        self.assertFalse(w.viewer.supports.visible)
        self.assertEqual(len(w.display.reaction_draw_buffer("vertical")), 0)
        self.assertEqual(w.display.reaction_labels_drawn(), [])
        self.assertFalse(w.display.reaction_visuals["vertical"].visible)
        self.assertFalse(w.display.reaction_visuals["labels_left"].visible)
        self.assertFalse(w.display.reaction_visuals["labels_right"].visible)
        w.show_all_groups()
        self.assertTrue(w.viewer.supports.visible)
        self.assertEqual(len(w.display.reaction_draw_buffer("vertical")), 4)
        self.assertEqual(len(w.display.reaction_labels_drawn()), 4)
        self.assertTrue(w.display.reaction_visuals["horizontal"].visible)

    def test_12_clearing_new_file_and_rejected_file(self):
        w = self.w
        self.loaded()
        w.show_reactions()
        w.ribbon.buttons["Results/Clear Analysis Results"].click()
        self.assertFalse(w.display.reactions_active)
        self.assertTrue(all(not v.visible for v in w.display.reaction_visuals.values()))
        self.assertFalse(w.results_panel.reactions_shown)
        self.assertEqual(w.results_panel.reactions_table.rowCount(), 0)
        self.assertTrue(w.reactions_bar.isHidden())
        self.assertFalse(self.btn().isEnabled())
        self.loaded()
        w.show_reactions()
        self.assertTrue(w.load_analysis_results(RUN2).accepted)           # another file
        self.assertFalse(w.display.reactions_active)
        self.assertFalse(w.results_panel.reactions_shown)
        self.assertTrue(self.btn().isEnabled())
        w.show_reactions()
        doc = json.loads(RUN1.read_text(encoding="utf-8"))
        doc["results"]["reactions"]["204"][2] = 1.0                        # tampered: rejected
        self.assertFalse(w.load_analysis_results(write(doc, "bad_reaction.json")).accepted)
        self.assertFalse(w.display.reactions_active)
        self.assertFalse(w.results_panel.reactions_shown)
        self.assertFalse(self.btn().isEnabled())
        self.assertIsNone(w.show_reactions())

    def test_invalid_reaction_set_is_refused_without_drawing(self):
        w = self.w
        fr = self.loaded()
        bad = dict(fr.reactions)
        del bad[290]                                                       # bypasses the checker on purpose
        import dataclasses
        w.file_result = dataclasses.replace(fr, reactions=bad)             # FileResult is frozen: a copy
        self.assertIsNone(w.show_reactions())
        self.assertFalse(w.display.reactions_active)
        self.assertFalse(w.results_panel.reactions_shown)
        diag = [w.diagnostics.item(i).text() for i in range(w.diagnostics.count())]
        self.assertTrue(any("Support reactions not shown" in d and "290" in d for d in diag))

    def test_13_other_results_cannot_enable(self):
        w = self.w
        w.load_demo_displacements()
        self.assertFalse(self.btn().isEnabled())
        self.assertFalse(w.reactions_eligible())
        self.assertIsNone(w.show_reactions())
        w.clear_displacement_results()
        for kind in (wrf.KIND_SYNTHETIC, wrf.KIND_BRIDGE):
            w.file_result = wrf.FileResult(True, kind=kind, displacement=FR.displacement, reactions=FR.reactions)
            self.assertFalse(w.reactions_eligible(), kind)
            self.assertIsNone(w.show_reactions())
        w.file_result = wrf.FileResult(False, ("rejected",), kind=wrf.KIND_BRIDGE_REVISED, revision="R1")
        self.assertFalse(w.reactions_eligible())
        w.file_result = None
        self.assertFalse(w.display.reactions_active)

    def test_14_with_deformed_shape(self):
        w = self.w
        self.loaded()
        w.show_reactions()
        w.show_deformed_shape()
        self.assertTrue(w.display.reactions_active and w.display.deformed_active)
        rows = w.display.reaction_draw_buffer("vertical").copy()
        w.set_deformed_scale(200)                                          # arrows stay on the supports
        self.assertTrue(np.array_equal(w.display.reaction_draw_buffer("vertical"), rows))
        w.hide_deformed_shape()
        self.assertTrue(w.display.reactions_active)
        self.assertFalse(w.display.deformed_active)
        w.show_deformed_shape()
        w.hide_reactions()
        self.assertFalse(w.display.reactions_active)
        self.assertTrue(w.display.deformed_active)
        w.show_reactions()
        w.ribbon.buttons["Results/Clear Analysis Results"].click()
        self.assertFalse(w.display.reactions_active or w.display.deformed_active)

    def test_status_text_and_revised_labels(self):
        w = self.w
        self.loaded()
        w.show_reactions()
        self.assertIn(LABEL, w.windowTitle())
        self.assertEqual(w.results_panel.kind_banner.text(), LABEL)
        with mock.patch.object(w, "_notify") as note:
            w.show_results_status()
        text = note.call_args.args[1]
        self.assertIn("Support reactions: available", text)
        self.assertIn("arrow lengths are scaled for display", text)
        self.assertIn("Member forces and design checks are not displayed", text)
        self.assertFalse(w.ribbon.buttons["Results/Member Forces"].isEnabled())

    def test_zz_no_solver_imports(self):
        new = {m for m in sys.modules if m.startswith("frame_solver")
               or m in ("workbench_analysis_runner", "workbench_self_weight")} - self.mods_before
        self.assertEqual(new, set())


# ======================================================================= other modes unchanged
class OtherModesUnchanged(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        cls.bw = bw

    def check_unavailable(self, w):
        b = w.ribbon.buttons["Results/Reactions"]
        self.assertFalse(b.isEnabled())
        self.assertTrue(b.toolTip().startswith("Unavailable — "))
        self.assertTrue(w.reactions_bar.isHidden())
        self.assertIsNone(w.show_reactions())
        self.assertFalse(w.display.reactions_active)
        self.assertIsNone(w.display.reaction_visuals)
        self.assertFalse(w.results_panel.reactions_shown)

    def test_16_bridge_mode(self):
        w = self.bw.BridgeWorkbench()
        try:
            self.assertEqual(w.windowTitle(), self.bw.APP_TITLE)
            self.check_unavailable(w)
            self.assertFalse(w.load_analysis_results(RUN1).accepted)
            import test_workbench_results_file as T
            T.DATA = core.load_bridge()
            fr = w.load_analysis_results(write(T.bridge_fixture(), "bridge_fixture.json"))
            self.assertTrue(fr.accepted, fr.reasons)                       # accepted BRIDGE result
            self.check_unavailable(w)
        finally:
            w.close()

    def test_16_benchmark_mode(self):
        for path in (DEV / "benchmarks" / "synthetic" / "round_trip.geometry.json", R1_GEO):
            w = self.bw.BridgeWorkbench(path)
            try:
                self.assertTrue(w.benchmark)
                self.check_unavailable(w)
                if path == R1_GEO:
                    self.assertFalse(w.load_analysis_results(RUN1).accepted)
                    self.check_unavailable(w)
            finally:
                w.close()


class ZZIsolation(unittest.TestCase):
    def test_17_checker_and_reactions_module_import_no_qt_or_solver(self):
        for mod in ("workbench_results_file", "workbench_reactions"):
            code = (f"import sys; sys.path.insert(0, sys.argv[1]); import {mod}; "
                    "print(sorted(m for m in sys.modules if m.startswith(('PyQt', 'frame_solver', 'vispy')) "
                    "or m in ('workbench_analysis_runner', 'workbench_self_weight')))")
            out = subprocess.run([sys.executable, "-B", "-c", code, str(DEV)], capture_output=True,
                                 text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(out.stdout.strip(), "[]", mod)

    def test_results_files_unchanged_and_no_writes(self):
        sums = {l.split(" *")[1].rsplit("/", 1)[-1]: l.split(" *")[0]
                for l in (RES_DIR / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines() if l}
        for name, h in sums.items():
            self.assertEqual(hashlib.sha256((RES_DIR / name).read_bytes()).hexdigest(), h, name)
        self.assertEqual(snapshot(), BEFORE)


if __name__ == "__main__":
    unittest.main()
