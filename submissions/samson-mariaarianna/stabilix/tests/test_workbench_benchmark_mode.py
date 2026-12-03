"""Benchmark Model Mode (2026-11-06): synthetic bridge-geometry/1 models in the workbench.

Synthetic results are produced by the real runner in a SUBPROCESS (this process never
imports the solver).  The bridge-kind results file is the labelled test fixture from
test_workbench_results_file (not an analysis).
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))
sys.path.insert(0, str(DEV / "tests"))

import workbench_core as core  # noqa: E402
import workbench_geometry_digest as gd  # noqa: E402
import workbench_results_file as wrf  # noqa: E402

SYN = DEV / "benchmarks" / "synthetic"
DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]
WARNING = "SYNTHETIC BENCHMARK MODEL — NOT THE SYDNEY HARBOUR BRIDGE"
BRIDGE_ONLY = ("File/Reload Data", "Model/Data Integrity", "Model/Model Readiness",
               "Model/Definition Manager", "Help/Data & Limits")
_TMP = None
FILES = {}


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for pat in ("*.py", "benchmarks/synthetic/*.json", "definitions/*.json"):
        for p in DEV.glob(pat):
            out[str(p)] = (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
    return out


def _run(name, case, out, extra=()):
    subprocess.run([sys.executable, "-B", str(DEV / "workbench_analysis_runner.py"),
                    str(SYN / f"{name}.definitions.json"), "--geometry", str(SYN / f"{name}.geometry.json"),
                    "--case", case, "--out", str(out), *extra],
                   cwd=str(DEV), capture_output=True, text=True, timeout=120)
    return out


def setUpModule():
    global _TMP
    _TMP = tempfile.TemporaryDirectory()
    t = Path(_TMP.name)
    FILES["round_trip"] = _run("round_trip", "LC1", t / "round_trip.json")
    FILES["bm02"] = _run("bm02_cantilever", "LC1", t / "bm02.json")
    FILES["sw"] = _run("self_weight", "SW", t / "sw.json",
                       ("--gravity", "9.81", "--gravity-unit", "m/s2", "--gravity-source", "test g"))


def tearDownModule():
    _TMP.cleanup()


def write(doc, name) -> Path:
    p = Path(_TMP.name) / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def doc_of(key) -> dict:
    return json.loads(FILES[key].read_text(encoding="utf-8"))


def geometry_json(name) -> dict:
    return json.loads((SYN / f"{name}.geometry.json").read_text(encoding="utf-8"))


# ================================================================= core loader (no Qt)
class GeometryLoading(unittest.TestCase):
    def test_counts_connectivity_and_coordinates(self):
        for name in ("bm02_cantilever", "self_weight", "round_trip", "multi_3d"):
            src = geometry_json(name)
            d = core.load_geometry_file(SYN / f"{name}.geometry.json")
            self.assertTrue(d.synthetic)
            self.assertEqual(d.nodes, len(src["nodes"]))
            self.assertEqual(d.members, len(src["members"]))
            self.assertEqual({n["id"]: tuple(n["xyz"]) for n in src["nodes"]},
                             {n: (r["x"], r["y"], r["z"]) for n, r in d.node_rows.items()})
            self.assertEqual({m["id"]: (m["i"], m["j"], m["group"]) for m in src["members"]},
                             {m: (r["start"], r["end"], r["group"]) for m, r in d.member_rows.items()})
            self.assertEqual(d.supports, [])
            self.assertEqual(d.metadata["name"], src["name"])
            self.assertEqual(d.metadata["classification"], "SYNTHETIC BENCHMARK")
            self.assertEqual(d.source_sha256,
                             hashlib.sha256((SYN / f"{name}.geometry.json").read_bytes()).hexdigest())
            self.assertEqual(d.model.summary["connected_components"], 1)
            self.assertEqual(d.model.summary["isolated_nodes"], 0)
            self.assertEqual(d.scene.member_ids, sorted(m["id"] for m in src["members"]))
            self.assertTrue(all(r["section_id"] == "UNASSIGNED" for r in d.member_rows.values()))
            self.assertEqual(d.conventions["vertical_axis"], "Z")

    def test_lengths_and_bounds(self):
        d = core.load_geometry_file(SYN / "round_trip.geometry.json")
        src = geometry_json("round_trip")
        xyz = {n["id"]: n["xyz"] for n in src["nodes"]}
        import math
        for m in src["members"]:
            self.assertAlmostEqual(d.member_rows[m["id"]]["length"], math.dist(xyz[m["i"]], xyz[m["j"]]), 12)
        self.assertEqual(d.bounds, ([min(p[k] for p in xyz.values()) for k in range(3)],
                                    [max(p[k] for p in xyz.values()) for k in range(3)]))

    def test_digest_matches_the_runner_side(self):
        d = core.load_geometry_file(SYN / "round_trip.geometry.json")
        self.assertEqual(gd.from_rows(d.node_rows, d.member_rows), doc_of("round_trip")["inputs"]["geometry_digest"])

    def test_invalid_files_rejected(self):
        base = geometry_json("round_trip")

        def bad(mutate, fragment):
            doc = copy.deepcopy(base)
            mutate(doc)
            p = write(doc, "bad_geometry.json")
            with self.assertRaises(core.SourceDataError) as cm:
                core.load_geometry_file(p)
            self.assertIn(fragment, " ".join(cm.exception.problems))

        bad(lambda d: d.update(frame="REV03_YUP"), "frame must be")
        bad(lambda d: d.update(units={"length": "mm"}), "units must be")
        bad(lambda d: d.update(format="bridge-geometry/2"), "format must be")
        bad(lambda d: d.update(extra=1), "unknown key")
        bad(lambda d: d.pop("members"), "missing required key 'members'")
        bad(lambda d: d["members"][0].update(j=99), "missing node")
        bad(lambda d: d["nodes"].append(dict(d["nodes"][0])), "duplicate node id")
        bad(lambda d: d["members"].append(dict(d["members"][0])), "duplicate member id")
        bad(lambda d: d["members"][0].update(j=d["members"][0]["i"]), "zero length")
        bad(lambda d: d["nodes"][0].update(xyz=[0, 0]), "nodes[0]")
        bad(lambda d: d["members"][0].update(group=""), "members[0]")
        bad(lambda d: d.update(members=[]), "no members")
        for name, raw, frag in (("nan.json", b'{"a": NaN}', "UTF-8 JSON"), ("x.json", b"{", "UTF-8 JSON"),
                                ("list.json", b"[]", "not a JSON object")):
            p = Path(_TMP.name) / name
            p.write_bytes(raw)
            with self.assertRaises(core.SourceDataError) as cm:
                core.load_geometry_file(p)
            self.assertIn(frag, " ".join(cm.exception.problems))
        with self.assertRaises(core.SourceDataError):
            core.load_geometry_file(Path(_TMP.name) / "missing.json")

    def test_bridge_loader_unchanged(self):
        d = core.load_bridge()
        self.assertFalse(d.synthetic)
        self.assertIsNone(d.source_path)
        self.assertEqual((d.nodes, d.members, len(d.supports)), (319, 852, 4))
        self.assertTrue(core.diagnostics(d)[0][1].startswith("GEOMETRY ONLY"))


# ================================================================= the protected viewer
class SmallModelViewer(unittest.TestCase):
    """Probe first: the existing viewer draws tiny models with no supports."""

    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_viewer_draws_small_models(self):
        from bridge_viewer.viewer import GeometryViewer
        for name, n, m in (("bm02_cantilever", 2, 1), ("self_weight", 3, 2), ("round_trip", 4, 3)):
            sd = core.load_geometry_file(SYN / f"{name}.geometry.json").scene
            self.assertEqual((len(sd.node_ids), len(sd.member_ids), len(sd.support_node_ids)), (n, m, 0))
            v = GeometryViewer(sd, size=(400, 300), show=False)
            try:
                img = v.canvas.render()
                self.assertGreater(int((img[..., :3] < 200).any(axis=-1).sum()), 50, name)
                self.assertEqual(sd.segments.shape, (2 * m, 3))
            finally:
                v.close()


# ================================================================= the window
class BenchmarkWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in sys.modules if m.startswith("frame_solver")
                           or m in ("workbench_analysis_runner", "workbench_self_weight")}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_tables as wt
        cls.bw, cls.wt = bw, wt
        cls.path = SYN / "round_trip.geometry.json"
        cls.w = bw.BridgeWorkbench(cls.path)
        cls.w.resize(1400, 850)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.w.clear_displacement_results()
        self.w.select(None)

    def diag(self):
        return [self.w.diagnostics.item(i).text() for i in range(self.w.diagnostics.count())]

    # --- model and 3D
    def test_model_tables_tree_and_3d(self):
        w = self.w
        self.assertTrue(w.benchmark)
        self.assertEqual(w.node_table.rowCount(), 4)
        self.assertEqual(w.member_table.rowCount(), 3)
        self.assertTrue(w.tree.topLevelItem(0).text(0).startswith("Nodes (4)"))
        self.assertEqual(w.data.scene.segments.shape, (6, 3))
        self.assertEqual(len(w._node_index), 4)
        w.select(("member", 2))
        self.assertEqual(self.wt.row_id(w.member_table), 2)
        w.select(("node", 3))
        self.assertTrue(w.sel_marker.visible)

    # --- labels
    def test_warning_on_every_surface(self):
        w = self.w
        self.assertTrue(w.windowTitle().startswith(WARNING))
        self.assertIn(WARNING, w.viewport_header.text())
        self.assertIn(str(self.path), w.viewport_header.text())
        self.assertEqual(w.status_badge.text(), WARNING)
        self.assertIn("synthetic benchmark", w.status_model.text())
        self.assertIn("SYNTHETIC BENCHMARK", w.explorer_dock.windowTitle())
        self.assertIn("SYNTHETIC BENCHMARK", w.tables_dock.windowTitle())
        self.assertTrue(any(d.startswith("[STATUS]") and WARNING in d for d in self.diag()))
        for key in (None, ("node", 1), ("member", 1)):
            w.select(key)
            self.assertTrue(w.props.toPlainText().startswith(WARNING), key)
        with mock.patch.object(w, "_notify") as note:
            w.show_model_info()
        text = note.call_args.args[1]
        self.assertTrue(text.startswith(WARNING))
        self.assertIn(str(self.path), text)
        self.assertIn(w._loaded_geometry().digest, text)
        self.assertNotIn("Coverage", text)

    # --- disabled bridge-only commands
    def test_bridge_only_commands_disabled_and_refused(self):
        w = self.w
        for key in BRIDGE_ONLY:
            b = w.ribbon.buttons[key]
            self.assertFalse(b.isEnabled(), key)
            self.assertFalse(b.property("available"), key)
            self.assertTrue(b.toolTip().startswith("Unavailable in Benchmark Model Mode"), key)
        for call in (w.reload_data, w.show_data_integrity, w.show_model_readiness, w.show_definition_manager):
            with mock.patch.object(w, "_notify") as note:
                self.assertIsNone(call())
            self.assertIn(WARNING, note.call_args.args[1])
        self.assertIsNone(w.run_source_audit())
        self.assertIsNone(w.integrity_dialog)
        self.assertIsNone(w.readiness_dialog)
        self.assertIsNone(w.definitions_dialog)
        for key in ("File/Model Info", "Results/Load Analysis Results", "Model/Summary"):
            self.assertTrue(w.ribbon.buttons[key].isEnabled(), key)

    # --- results
    def test_loaded_geometry_digest(self):
        g = self.w._loaded_geometry()
        self.assertEqual(g.kind, wrf.KIND_SYNTHETIC)
        self.assertEqual(g.sha256, hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual(g.digest, doc_of("round_trip")["inputs"]["geometry_digest"])

    def test_matching_synthetic_results_displayed(self):
        w = self.w
        fr = w.load_analysis_results(FILES["round_trip"])
        self.assertTrue(fr.accepted, fr.reasons)
        p = w.results_panel
        self.assertEqual(w.disp_table.rowCount(), 4)
        self.assertEqual(w.results_dock.windowTitle(), "RESULTS — SYNTHETIC BENCHMARK")
        self.assertFalse(p.kind_banner.isHidden())
        self.assertIn("NOT A BRIDGE ANALYSIS", p.summary.text())
        self.assertIn("LC1", p.summary.text())
        doc = doc_of("round_trip")
        for k, v in doc["results"]["displacements"].items():
            self.assertEqual(fr.values[int(k)], tuple(v))
        self.assertTrue(any("SYNTHETIC BENCHMARK RESULT" in d for d in self.diag()))

    def test_mismatched_synthetic_results_rejected(self):
        w = self.w
        for key in ("bm02", "sw"):                                       # other synthetic geometries
            fr = w.load_analysis_results(FILES[key])
            self.assertFalse(fr.accepted)
            self.assertIn("geometry digest differs", fr.reasons[0])
            self.assertIsNone(w.file_result)
            self.assertEqual(w.disp_table.rowCount(), 0)
        doc = doc_of("round_trip")                                       # tampered digest
        doc["inputs"]["geometry_digest"] = "0" * 64
        fr = w.load_analysis_results(write(doc, "tampered.json"))
        self.assertFalse(fr.accepted)
        self.assertIn("geometry digest differs", fr.reasons[0])
        doc = doc_of("round_trip")                                       # version 1
        doc["format"] = "bridge-analysis-results/1"
        del doc["inputs"]["geometry_digest"]
        fr = w.load_analysis_results(write(doc, "v1.json"))
        self.assertFalse(fr.accepted)
        self.assertIn("regenerate", fr.reasons[0])

    def test_bridge_results_rejected(self):
        import test_workbench_results_file as T
        T.DATA = core.load_bridge()
        fr = self.w.load_analysis_results(write(T.bridge_fixture(), "bridge_fixture.json"))
        self.assertFalse(fr.accepted)
        self.assertIn("bridge-model result", fr.reasons[0])
        self.assertIsNone(self.w.file_result)
        self.assertTrue(self.w.results_dock.isHidden())

    def test_node_selection_synchronization(self):
        w, t, wt = self.w, self.w.disp_table, self.wt
        w.select(("node", 2))
        w.load_analysis_results(FILES["round_trip"])
        self.assertEqual(wt.row_id(t), 2)
        t.selectRow(t.row(w._disp_items[4]))                             # results -> everywhere
        self.assertEqual(w.selection, ("node", 4))
        self.assertEqual(wt.row_id(w.node_table), 4)
        self.assertEqual(w.tree.selectedItems()[0].data(0, wt.ID_ROLE), ("node", 4))
        self.assertTrue(w.sel_marker.visible)
        self.assertIn("DISPLACEMENT — SYNTHETIC BENCHMARK", w.props.toPlainText())
        w.node_table.selectRow(w.node_table.row(w._node_items[3]))       # Nodes table -> results
        self.assertEqual(wt.row_id(t), 3)
        w.select(("node", 1), source="tree")                             # explorer -> results
        self.assertEqual(wt.row_id(t), 1)
        w.select(("member", 1))
        self.assertIsNone(wt.row_id(t))

    def test_clear_keeps_benchmark_labels(self):
        w = self.w
        w.load_analysis_results(FILES["round_trip"])
        w.ribbon.buttons["Results/Clear Analysis Results"].click()
        self.assertIsNone(w.file_result)
        self.assertEqual(w.status_badge.text(), WARNING)
        self.assertTrue(w.windowTitle().startswith(WARNING))

    def test_zz_no_solver_imports_and_no_writes(self):
        new = {m for m in sys.modules if m.startswith("frame_solver")
               or m in ("workbench_analysis_runner", "workbench_self_weight")} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(snapshot(), self.before)


class StartupAndBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        cls.bw = bw

    def test_bad_benchmark_file_explained(self):
        p = write({"format": "bridge-geometry/1"}, "incomplete_geometry.json")
        with self.assertRaises(self.bw.StartupSourceError) as cm:
            self.bw.BridgeWorkbench(p)
        text = cm.exception.user_text()
        self.assertIn("benchmark geometry file could not be read", text)
        self.assertIn(str(p.resolve()), text)
        self.assertNotIn("nodes.csv", text)

    def test_command_line_argument(self):
        bw = self.bw
        app = mock.MagicMock()
        with mock.patch.object(bw, "BridgeWorkbench") as cls, \
                mock.patch.object(bw, "QApplication") as qa:
            qa.instance.return_value = app
            app.exec.return_value = 0
            self.assertEqual(bw.main(["--benchmark", "x.geometry.json"]), 0)
            cls.assert_called_once_with("x.geometry.json")
            cls.reset_mock()
            bw.main([])
            cls.assert_called_once_with(None)

    def test_normal_bridge_startup_unchanged(self):
        w = self.bw.BridgeWorkbench()
        try:
            self.assertFalse(w.benchmark)
            self.assertEqual(w.windowTitle(), self.bw.APP_TITLE)
            self.assertEqual(w.status_badge.text(), "GEOMETRY ONLY — NOT ANALYSIS READY")
            self.assertNotIn("SYNTHETIC", w.viewport_header.text())
            self.assertEqual(w.explorer_dock.windowTitle(), "MODEL EXPLORER")
            self.assertEqual(w.tables_dock.windowTitle(), "TABLES")
            for key in BRIDGE_ONLY:
                self.assertTrue(w.ribbon.buttons[key].isEnabled(), key)
            w.select(("node", 204))
            self.assertNotIn("SYNTHETIC", w.props.toPlainText())
            self.assertEqual(w._loaded_geometry().kind, wrf.KIND_BRIDGE)
            fr = w.load_analysis_results(FILES["round_trip"])               # synthetic still refused
            self.assertFalse(fr.accepted)
            self.assertIn("SYNTHETIC", fr.reasons[0])
        finally:
            w.close()


if __name__ == "__main__":
    unittest.main()
