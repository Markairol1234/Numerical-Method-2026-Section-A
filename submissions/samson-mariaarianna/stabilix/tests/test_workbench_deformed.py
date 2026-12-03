"""Deformed-shape overlay for accepted BRIDGE_REVISED results (2026-11-07).

Uses the EXISTING first-run R1 results (read only; nothing is solved or regenerated) and
temporary tampered copies.  Display arrays are checked numerically; the protected viewer is
not modified.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import random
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
import workbench_deformed as wdef  # noqa: E402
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
    global _TMP, BEFORE, DATA, FR
    BEFORE = snapshot()
    _TMP = tempfile.TemporaryDirectory()
    DATA = core.load_revised_geometry(R1_GEO)
    FR = wrf.load_file(RUN1, wrf.LoadedGeometry.revised(DATA.node_rows, DATA.member_rows,
                                                        DATA.source_path, DATA.source_sha256))
    assert FR.accepted and FR.is_revised


def tearDownModule():
    _TMP.cleanup()


def write(doc, name) -> Path:
    p = Path(_TMP.name) / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def run1_doc():
    return json.loads(RUN1.read_text(encoding="utf-8"))


def positions(scale, values=None):
    sd = DATA.scene
    return wdef.deformed_positions(sd.node_ids, sd.positions, FR.values if values is None else values, scale)


# ======================================================================= numerical (no Qt)
class Numerics(unittest.TestCase):
    def test_01_scale_zero_returns_original_coordinates(self):
        p = positions(0)
        self.assertTrue(np.array_equal(p, DATA.scene.positions))
        self.assertIsNot(p, DATA.scene.positions)

    def test_02_scale_one_applies_exact_values(self):
        p = positions(1)
        sd = DATA.scene
        for k, n in enumerate(sd.node_ids):
            u = FR.values[n]
            for a in range(3):
                self.assertEqual(p[k, a], sd.positions[k, a] + u[a], (n, a))
        k73 = sd.node_ids.index(73)
        self.assertAlmostEqual(p[k73, 2], 52.0 - 0.2879909298370104, places=12)

    def test_03_linear_in_scale(self):
        sd = DATA.scene
        u = np.array([FR.values[n][:3] for n in sd.node_ids])
        for s in (1, 10, 50, 100, 200, 2.5):                             # offset = s x displacement
            off = positions(s) - sd.positions                            # (subtracting ~500 m coordinates
            self.assertTrue(np.allclose(off, s * u, rtol=0, atol=1e-9), s)  # leaves ~1e-13 m rounding)
        self.assertTrue(np.array_equal(positions(100), sd.positions + 100.0 * u))   # exact formula

    def test_04_matching_by_node_id_not_order(self):
        sd = DATA.scene
        ref = positions(100)
        items = list(FR.values.items())
        random.Random(7).shuffle(items)
        self.assertTrue(np.array_equal(positions(100, dict(items)), ref))   # shuffled mapping
        self.assertTrue(np.array_equal(positions(100, items), ref))         # shuffled pairs
        perm = list(range(len(sd.node_ids)))
        random.Random(3).shuffle(perm)                                      # shuffled geometry order
        ids = [sd.node_ids[i] for i in perm]
        p = wdef.deformed_positions(ids, sd.positions[perm], FR.values, 100)
        self.assertTrue(np.array_equal(p, ref[perm]))

    def test_05_missing_extra_duplicate_nonfinite_records_rejected(self):
        v = dict(FR.values)
        bad = []
        m = dict(v); del m[73]; bad.append((m, "no displacement"))
        e = dict(v); e[9999] = (0.0,) * 6; bad.append((e, "not in the geometry"))
        for c in (math.nan, math.inf, -math.inf):
            f = dict(v); f[73] = (0.0, 0.0, c, 0.0, 0.0, 0.0); bad.append((f, "not finite"))
        bad.append((list(v.items()) + [(73, v[73])], "more than one"))
        s = dict(v); s[73] = ("a",) * 6; bad.append((s, "not a list of numbers"))
        w = dict(v); w[73] = (0.0, 0.0); bad.append((w, "expected 6"))
        bad.append(([(n, x) for n, x in v.items() if n != 1] + [(True, v[1])], "non-integer node ID"))
        bad.append(([(n, x) for n, x in v.items() if n != 1] + [("1", v[1])], "non-integer node ID"))
        for values, text in bad:
            with self.assertRaises(wdef.DeformedShapeError) as cm:
                positions(100, values)
            self.assertIn(text, str(cm.exception))

    def test_06_invalid_scales_rejected(self):
        for s in (-1, -0.001, math.nan, math.inf, -math.inf, True, None, "100"):
            with self.assertRaises(wdef.DeformedShapeError, msg=repr(s)):
                positions(s)
        self.assertEqual(wdef.check_scale(np.float64(50)), 50.0)

    def test_07_original_arrays_untouched(self):
        sd = DATA.scene
        before = (sd.positions.tobytes(), sd.segments.tobytes(), copy.deepcopy(DATA.node_rows),
                  copy.deepcopy(FR.values))
        for s in wdef.SCALES + (3.5,):
            wdef.deformed_segments(sd.node_ids, positions(s), sd.member_nodes)
        self.assertEqual((sd.positions.tobytes(), sd.segments.tobytes(), DATA.node_rows, FR.values), before)

    def test_08_supports_fixed_at_every_scale(self):
        sd = DATA.scene
        for s in wdef.SCALES:
            p = positions(s)
            for n in SUPPORTS:
                k = sd.node_ids.index(n)
                self.assertTrue(np.array_equal(p[k], sd.positions[k]), (s, n))

    def test_09_all_852_segments_use_displaced_endpoints(self):
        sd = DATA.scene
        p = positions(100)
        segs = wdef.deformed_segments(sd.node_ids, p, sd.member_nodes)
        self.assertEqual(segs.shape, (1704, 3))
        self.assertEqual(len(sd.member_ids), 852)
        idx = {n: k for k, n in enumerate(sd.node_ids)}
        for m, (a, b) in enumerate(sd.member_nodes):
            self.assertTrue(np.array_equal(segs[2 * m], p[idx[a]]), m)
            self.assertTrue(np.array_equal(segs[2 * m + 1], p[idx[b]]), m)
        self.assertTrue(np.array_equal(wdef.deformed_segments(sd.node_ids, positions(0), sd.member_nodes),
                                       sd.segments))
        with self.assertRaises(wdef.DeformedShapeError):
            wdef.deformed_segments(sd.node_ids, p, [(1, 99999)])

    def test_14_labels_distinguish_true_and_amplified(self):
        node, umax = wdef.max_translation(FR.values)
        self.assertEqual(node, 73)
        self.assertAlmostEqual(umax, 0.287991, places=6)
        t0, t1 = wdef.scale_label(0, node, umax), wdef.scale_label(1, node, umax)
        self.assertIn("UNDEFORMED GEOMETRY", t0)
        self.assertIn("TRUE SCALE", t1)
        for t in (t0, t1):
            self.assertNotIn("AMPLIFIED", t)
        for s in (10, 50, 100, 200):
            t = wdef.scale_label(s, node, umax)
            self.assertIn(f"AMPLIFIED FOR DISPLAY — Displacements × {s}", t)
            self.assertIn("not physical movement", t)
            self.assertNotIn("TRUE SCALE", t)
        for s in wdef.SCALES:
            self.assertIn("true maximum displacement 288.0 mm at node 73", wdef.scale_label(s, node, umax))
        self.assertEqual(wdef.SCALES, (0, 1, 10, 50, 100, 200))
        self.assertEqual(wdef.DEFAULT_SCALE, 100)


# ======================================================================= the window
class RevisedWindowDeformed(unittest.TestCase):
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

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.w.clear_displacement_results()
        self.w.show_all_groups()
        self.w.select(None)

    def btn(self):
        return self.w.ribbon.buttons["Results/Deformed Shape"]

    def loaded(self):
        fr = self.w.load_analysis_results(RUN1)
        self.assertTrue(fr.accepted, fr.reasons)
        return fr

    def test_activation_and_default(self):
        w = self.w
        self.assertFalse(self.btn().isEnabled())
        self.assertTrue(self.btn().toolTip().startswith("Unavailable — "))
        self.assertIsNone(w.show_deformed_shape())                       # nothing loaded
        self.loaded()
        self.assertTrue(self.btn().isEnabled())
        self.assertTrue(self.btn().property("available"))
        self.assertFalse(w.display.deformed_active)                      # not shown until asked
        self.btn().click()
        self.assertEqual(w.deformed_scale, 100.0)
        self.assertTrue(w.display.deformed_active)
        self.assertTrue(w.display.deformed_line.visible)
        self.assertFalse(w.deformed_bar.isHidden())
        self.assertEqual(w.deformed_scale_box.currentData(), 100)
        self.assertIn("AMPLIFIED FOR DISPLAY — Displacements × 100", w.deformed_label.text())
        self.assertIn("288.0 mm at node 73", w.deformed_label.text())
        self.assertEqual([w.deformed_scale_box.itemData(i) for i in range(w.deformed_scale_box.count())],
                         list(wdef.SCALES))
        self.btn().click()                                               # toggle off
        self.assertIsNone(w.deformed_scale)
        self.assertFalse(w.display.deformed_line.visible)

    def test_overlay_values_scale_control_and_colours(self):
        w = self.w
        self.loaded()
        w.show_deformed_shape()
        sd = w.data.scene
        for i, s in enumerate(wdef.SCALES):
            w.deformed_scale_box.setCurrentIndex(i)                      # the control drives the overlay
            self.assertEqual(w.deformed_scale, float(s))
            expect = wdef.deformed_segments(sd.node_ids, wdef.deformed_positions(
                sd.node_ids, sd.positions, w.file_result.values, s), sd.member_nodes)
            self.assertTrue(np.array_equal(w.display.deformed_draw_buffer(), expect), s)
            self.assertTrue(np.allclose(w.display.deformed_line.pos, expect), s)
        self.assertIn("UNDEFORMED", (w.set_deformed_scale(0), w.deformed_label.text())[1])
        self.assertIn("TRUE SCALE", (w.set_deformed_scale(1), w.deformed_label.text())[1])
        cols = w._line_colors()                                           # original in light grey
        self.assertTrue(np.allclose(cols, wdef.ORIGINAL_COLOR))
        self.assertIn("original geometry (light grey)", w.legend.text())
        self.assertIn("deformed shape", w.legend.text())
        w.hide_deformed_shape()
        self.assertIs(w._line_colors(), w._base_colors)                    # group colours return
        self.assertNotIn("original geometry (light grey)", w.legend.text())

    def test_camera_not_refitted_and_selection_stays_original(self):
        w = self.w
        self.loaded()
        cam = w.viewer.view.camera
        before = (tuple(cam.center), cam.scale_factor, cam.azimuth, cam.elevation)
        w.select(("node", 73))
        marker_before = np.array(w.sel_marker._data["a_position"]).copy()
        for s in (100, 200, 0, 50):
            w.set_deformed_scale(s) if w.deformed_scale is not None else w.show_deformed_shape(s)
            self.assertEqual((tuple(cam.center), cam.scale_factor, cam.azimuth, cam.elevation), before)
            self.assertTrue(np.array_equal(np.array(w.sel_marker._data["a_position"]), marker_before))
        k73 = w.data.scene.node_ids.index(73)
        self.assertTrue(np.allclose(marker_before[0], w.data.scene.positions[k73]))

    def test_07_window_keeps_original_arrays(self):
        w = self.w
        sd = w.data.scene
        before = (sd.positions.tobytes(), sd.segments.tobytes(), copy.deepcopy(w.data.node_rows),
                  w._base_colors.tobytes())
        self.loaded()
        for s in wdef.SCALES:
            w.show_deformed_shape(s) if w.deformed_scale is None else w.set_deformed_scale(s)
        w.set_group_visible("HANGER", False)
        w.clear_displacement_results()
        self.assertEqual((sd.positions.tobytes(), sd.segments.tobytes(), w.data.node_rows,
                          w._base_colors.tobytes()), before)

    def test_10_group_visibility_applies_to_overlay(self):
        w = self.w
        self.loaded()
        w.show_deformed_shape(100)
        n_hanger = w.data.scene.member_groups.count("HANGER")
        w.set_group_visible("HANGER", False)
        buf = w.display.deformed_draw_buffer()
        self.assertEqual(len(buf), 2 * (852 - n_hanger))
        self.assertEqual(len(w.display.deformed_line.pos), len(buf))
        self.assertEqual(len(w.viewer.lines.pos), len(buf))               # original follows the same mask
        mm = np.repeat(w.display.member_mask(), 2)
        self.assertTrue(np.array_equal(buf, w.display._deformed_segments[mm]))
        w.show_all_groups()
        self.assertEqual(len(w.display.deformed_draw_buffer()), 1704)
        self.assertEqual(len(w.display.deformed_line.pos), 1704)
        for g in w.display.groups:                                         # everything hidden
            w.set_group_visible(g, False)
        self.assertFalse(w.display.deformed_line.visible)
        w.show_all_groups()
        self.assertTrue(w.display.deformed_line.visible)

    def test_11_clearing_and_new_file_remove_overlay(self):
        w = self.w
        self.loaded()
        w.show_deformed_shape()
        w.ribbon.buttons["Results/Clear Analysis Results"].click()
        self.assertFalse(w.display.deformed_active)
        self.assertFalse(w.display.deformed_line.visible)
        self.assertTrue(w.deformed_bar.isHidden())
        self.assertFalse(self.btn().isEnabled())
        self.loaded()
        w.show_deformed_shape()
        fr = w.load_analysis_results(RUN2)                                # another (accepted) file
        self.assertTrue(fr.accepted)
        self.assertFalse(w.display.deformed_active)
        self.assertTrue(w.deformed_bar.isHidden())
        self.assertTrue(self.btn().isEnabled())

    def test_12_rejected_results_never_show_overlay(self):
        w = self.w
        self.loaded()
        w.show_deformed_shape()
        doc = run1_doc()
        doc["results"]["displacements"]["73"][2] = -5.0                   # identity intact, values changed
        fr = w.load_analysis_results(write(doc, "tampered_value.json"))
        self.assertFalse(fr.accepted)
        self.assertFalse(w.display.deformed_active)
        self.assertFalse(self.btn().isEnabled())
        self.assertIsNone(w.show_deformed_shape())
        self.assertIsNone(w.set_deformed_scale(100))
        doc = run1_doc()
        doc["inputs"]["geometry_sha256"] = "f" * 64                      # not promoted, rejected
        self.assertFalse(w.load_analysis_results(write(doc, "tampered_sha.json")).accepted)
        self.assertFalse(self.btn().isEnabled())
        self.assertFalse(w.display.deformed_active)

    def test_13_demo_and_other_results_cannot_enable(self):
        w = self.w
        w.load_demo_displacements()                                       # solver-frame demo data
        self.assertIsNotNone(w.disp_result)
        self.assertFalse(self.btn().isEnabled())
        self.assertFalse(w.deformed_eligible())
        self.assertIsNone(w.show_deformed_shape())
        self.assertFalse(w.display.deformed_active)
        w.clear_displacement_results()
        for kind in (wrf.KIND_SYNTHETIC, wrf.KIND_BRIDGE):               # accepted but not revised
            w.file_result = wrf.FileResult(True, kind=kind, displacement=FR.displacement)
            self.assertFalse(w.deformed_eligible(), kind)
            self.assertIsNone(w.show_deformed_shape())
        w.file_result = wrf.FileResult(False, ("rejected",), kind=wrf.KIND_BRIDGE_REVISED, revision="R1")
        self.assertFalse(w.deformed_eligible())
        w.file_result = None
        self.assertFalse(w.display.deformed_active)

    def test_revised_labels_preserved_and_status_text(self):
        w = self.w
        self.loaded()
        w.show_deformed_shape()
        self.assertIn(LABEL, w.windowTitle())
        self.assertIn(LABEL, w.viewport_header.text())
        self.assertEqual(w.results_panel.kind_banner.text(), LABEL)
        self.assertIn(LABEL, w.deformed_label.toolTip())
        with mock.patch.object(w, "_notify") as note:
            w.show_results_status()
        text = note.call_args.args[1]
        self.assertTrue(text.startswith(LABEL))
        self.assertIn("Deformed shape: available", text)
        self.assertIn("AMPLIFIED FOR DISPLAY", text)
        # 2026-11-07: support reactions were authorised for this case (Revised Mode, R1 loaded)
        self.assertIn("Member forces and design checks are not displayed", text)
        self.assertIn("Support reactions: available", text)
        self.assertTrue(w.ribbon.buttons["Results/Reactions"].isEnabled())
        for k in ("Results/Member Forces", "Results/Design Checks"):
            self.assertFalse(w.ribbon.buttons[k].isEnabled(), k)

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
        b = w.ribbon.buttons["Results/Deformed Shape"]
        self.assertFalse(b.isEnabled())
        self.assertTrue(b.toolTip().startswith("Unavailable — "))
        self.assertTrue(w.deformed_bar.isHidden())
        self.assertIsNone(w.show_deformed_shape())
        self.assertFalse(w.display.deformed_active)
        self.assertIsNone(w.display.deformed_line)

    def test_15_bridge_mode(self):
        w = self.bw.BridgeWorkbench()
        try:
            self.assertEqual(w.windowTitle(), self.bw.APP_TITLE)
            self.check_unavailable(w)
            self.assertFalse(w.load_analysis_results(RUN1).accepted)
            self.check_unavailable(w)
            import test_workbench_results_file as T
            T.DATA = core.load_bridge()
            fr = w.load_analysis_results(write(T.bridge_fixture(), "bridge_fixture.json"))
            self.assertTrue(fr.accepted, fr.reasons)                    # accepted BRIDGE result
            self.check_unavailable(w)
            self.assertIs(w._line_colors(), w._base_colors)
        finally:
            w.close()

    def test_15_benchmark_mode(self):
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
    def test_16_checker_and_deformed_module_import_no_qt_or_solver(self):
        for mod in ("workbench_results_file", "workbench_deformed"):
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
