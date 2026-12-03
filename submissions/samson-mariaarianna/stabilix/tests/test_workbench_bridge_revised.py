"""BRIDGE_REVISED classification and Revised Bridge Mode (2026-11-07).

Uses the EXISTING first-run R1 results files (read only; never regenerated) and copies of
them in a temporary folder for tampering.  No analysis is run; the solver is never imported.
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

R1_GEO = DEV / "geometry_revisions" / "sydney_harbour_bridge_R1.geometry.json"
R1_MAN = DEV / "geometry_revisions" / "sydney_harbour_bridge_R1.manifest.json"
RES_DIR = DEV / "analysis_results" / "2026-11-07_R1_LC1_SW_MEMBERS_first_run"
RUN1, RUN2 = RES_DIR / "run1.results.json", RES_DIR / "run2.results.json"
LABEL = "CONCEPTUAL REVISED BRIDGE MODEL (R1) — NOT VERIFIED AS-BUILT — NOT NSCP 2015 COMPLIANCE"
SYN_LABEL = "SYNTHETIC BENCHMARK RESULT — NOT A BRIDGE ANALYSIS"
SYN_WARNING = "SYNTHETIC BENCHMARK MODEL — NOT THE SYDNEY HARBOUR BRIDGE"
BRIDGE_ONLY = ("File/Reload Data", "Model/Data Integrity", "Model/Model Readiness",
               "Model/Definition Manager", "Help/Data & Limits")
SUPPORTS = [204, 232, 262, 290]
DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]
_TMP = None


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for pat in ("*.py", "geometry_revisions/*", "definitions/*", "benchmarks/synthetic/*",
                "analysis_results/*/*"):
        for p in DEV.glob(pat):
            if p.is_file():
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def setUpModule():
    global _TMP, BEFORE, SUMS
    BEFORE = snapshot()
    SUMS = {line.split(" *")[1].rsplit("/", 1)[-1]: line.split(" *")[0]
            for line in (RES_DIR / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines() if line}
    _TMP = tempfile.TemporaryDirectory()


def tearDownModule():
    _TMP.cleanup()


def run1_doc() -> dict:
    return json.loads(RUN1.read_text(encoding="utf-8"))


def write(doc, name) -> Path:
    p = Path(_TMP.name) / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def revised_geometry() -> "wrf.LoadedGeometry":
    d = core.load_revised_geometry(R1_GEO)
    return wrf.LoadedGeometry.revised(d.node_rows, d.member_rows, d.source_path, d.source_sha256)


def bridge_geometry() -> "wrf.LoadedGeometry":
    d = core.load_bridge()
    return wrf.LoadedGeometry.bridge(d.node_rows, d.member_rows, core.BRIDGE_DIR.name)


def benchmark_geometry(path=R1_GEO) -> "wrf.LoadedGeometry":
    """Exactly what bridge_workbench._loaded_geometry builds in Benchmark Model Mode."""
    d = core.load_geometry_file(path)
    nodes = {n: (r["x"], r["y"], r["z"]) for n, r in d.node_rows.items()}
    return wrf.LoadedGeometry(wrf.KIND_SYNTHETIC, nodes, d.source_path, d.source_sha256,
                              gd.from_rows(d.node_rows, d.member_rows))


# ======================================================================= 0. the registry
class Registry(unittest.TestCase):
    def test_r1_entry_full_values_match_manifest_file_and_regeneration(self):
        rev = wrf.APPROVED_REVISIONS["R1"]
        man = json.loads(R1_MAN.read_text(encoding="utf-8"))
        self.assertEqual(rev.file_sha256, man["revised"]["file_sha256"])
        self.assertEqual(rev.geometry_digest, man["revised"]["geometry_digest"])
        self.assertEqual(rev.base_digest, man["source"]["geometry_digest"])
        self.assertEqual(rev.base_identity, man["source"]["identity"])
        self.assertEqual(rev.file_name, man["revised"]["file"])
        self.assertEqual(list(rev.supports), [s["node"] for s in man["supports"]])
        self.assertEqual(list(rev.supports), SUPPORTS)
        for h in (rev.file_sha256, rev.geometry_digest, rev.base_digest):
            self.assertRegex(h, r"^[0-9a-f]{64}$")                       # full, never truncated
        self.assertEqual(rev.file_sha256, sha(R1_GEO))
        import workbench_geometry_revision as grev
        geo, _, geo_text, _ = grev.build()                               # fresh regeneration
        self.assertEqual(hashlib.sha256(geo_text.encode("utf-8")).hexdigest(), rev.file_sha256)
        nodes, members = grev.read_geometry(geo)
        self.assertEqual(gd.compute(nodes, {m: v[:2] for m, v in members.items()},
                                    {m: v[2] for m, v in members.items()}, "BRIDGE_ZUP"), rev.geometry_digest)
        self.assertEqual(rev.label, LABEL)

    def test_both_identities_required(self):
        rev = wrf.APPROVED_REVISIONS["R1"]
        self.assertIs(wrf.approved_revision(rev.file_sha256, rev.geometry_digest), rev)
        self.assertIsNone(wrf.approved_revision(rev.file_sha256, "0" * 64))
        self.assertIsNone(wrf.approved_revision("0" * 64, rev.geometry_digest))
        self.assertIsNone(wrf.approved_revision(rev.file_sha256, None))
        self.assertIsNone(wrf.approved_revision(rev.file_sha256.upper(), rev.geometry_digest))
        self.assertIsNone(wrf.approved_revision(rev.file_sha256, rev.base_digest))


# ======================================================================= 1. accepted in revised mode
class AcceptedInRevisedMode(unittest.TestCase):
    def test_run1_and_run2_accepted_as_bridge_revised(self):
        g = revised_geometry()
        self.assertEqual((g.kind, g.revision, len(g.nodes)), (wrf.KIND_BRIDGE_REVISED, "R1", 319))
        for p in (RUN1, RUN2):
            fr = wrf.load_file(p, g)
            self.assertTrue(fr.accepted, fr.reasons)
            self.assertEqual((fr.kind, fr.revision), (wrf.KIND_BRIDGE_REVISED, "R1"))
            self.assertTrue(fr.is_revised)
            self.assertFalse(fr.is_synthetic)
            self.assertEqual(wrf.kind_text(fr), LABEL)
            self.assertTrue(wrf.state_text(fr).startswith(LABEL))
            for text in (wrf.kind_text(fr), wrf.state_text(fr), wrf.summary_text(fr)):
                self.assertNotIn("SYNTHETIC", text)
                self.assertNotIn(wrf.KIND_LABEL[wrf.KIND_BRIDGE], text)
            self.assertEqual(fr.case_id, "SW_MEMBERS")
            self.assertEqual(len(fr.values), 319)
            self.assertEqual(fr.displacement.max_node, 73)
            self.assertAlmostEqual(fr.values[73][2], -0.287990, places=5)
            self.assertEqual(sorted(fr.reactions), SUPPORTS)
            self.assertAlmostEqual(sum(v[2] for v in fr.reactions.values()), 150405966.64, places=1)


# ======================================================================= 2./3. rejected elsewhere
class RejectedOutsideRevisedMode(unittest.TestCase):
    def test_rejected_in_original_bridge_mode(self):
        fr = wrf.load_file(RUN1, bridge_geometry())
        self.assertFalse(fr.accepted)
        self.assertEqual(fr.kind, wrf.KIND_BRIDGE_REVISED)
        self.assertIn(LABEL, fr.reasons[0])
        self.assertIn("not the original bridge-source geometry", fr.reasons[0])
        self.assertIn("--revised geometry_revisions/sydney_harbour_bridge_R1.geometry.json", fr.reasons[0])
        self.assertIsNone(fr.displacement)

    def test_rejected_in_benchmark_mode_with_revised_pointer(self):
        g = benchmark_geometry()
        self.assertEqual(g.kind, wrf.KIND_SYNTHETIC)                      # benchmark loader unchanged
        fr = wrf.load_file(RUN1, g)
        self.assertFalse(fr.accepted)
        self.assertIn("Benchmark Model Mode shows synthetic geometry only", fr.reasons[0])
        self.assertIn("--revised", fr.reasons[0])
        self.assertIn(LABEL, fr.reasons[0])


# ======================================================================= 4./5. tampered results
class TamperedResults(unittest.TestCase):
    def test_tampered_geometry_sha_not_promoted_and_rejected(self):
        doc = run1_doc()
        doc["inputs"]["geometry_sha256"] = "f" * 64
        p = write(doc, "tampered_sha.json")
        fr = wrf.load_file(p, revised_geometry())
        self.assertFalse(fr.accepted)
        self.assertEqual(fr.kind, wrf.KIND_SYNTHETIC)                    # not promoted
        self.assertIn("not an analysis of the approved revised geometry", fr.reasons[0])
        fr = wrf.load_file(p, benchmark_geometry())                      # and not on the R1 file either
        self.assertFalse(fr.accepted)
        self.assertIn("SHA-256 differs", fr.reasons[0])

    def test_tampered_geometry_digest_not_promoted_and_rejected(self):
        doc = run1_doc()
        doc["inputs"]["geometry_digest"] = wrf.APPROVED_REVISIONS["R1"].base_digest
        fr = wrf.load_file(write(doc, "tampered_digest.json"), revised_geometry())
        self.assertFalse(fr.accepted)
        self.assertEqual(fr.kind, wrf.KIND_SYNTHETIC)
        doc["inputs"]["geometry_digest"] = "0" * 64
        fr = wrf.load_file(write(doc, "tampered_digest0.json"), revised_geometry())
        self.assertFalse(fr.accepted)

    def test_tampered_values_still_rejected_in_revised_mode(self):
        doc = run1_doc()                                                # identity intact, values changed
        doc["results"]["displacements"]["73"][2] = -0.5
        fr = wrf.load_file(write(doc, "tampered_value.json"), revised_geometry())
        self.assertFalse(fr.accepted)
        self.assertEqual(fr.kind, wrf.KIND_BRIDGE_REVISED)
        doc = run1_doc()
        doc["status"], doc["accepted"] = "REJECTED", False
        fr = wrf.load_file(write(doc, "rejected.json"), revised_geometry())
        self.assertFalse(fr.accepted)


# ======================================================================= 6. modified / re-saved R1 geometry
class ModifiedGeometry(unittest.TestCase):
    def resaved(self, mutate=None, name="r1_resaved.geometry.json") -> Path:
        doc = json.loads(R1_GEO.read_text(encoding="utf-8"))
        if mutate:
            mutate(doc)
        p = Path(_TMP.name) / name
        p.write_text(json.dumps(doc, indent=1), encoding="utf-8")          # different bytes
        return p

    def test_resaved_same_digest_different_sha_refused(self):
        p = self.resaved()
        d = core.load_geometry_file(p)                                   # benchmark loader still reads it
        self.assertEqual(gd.from_rows(d.node_rows, d.member_rows), wrf.APPROVED_REVISIONS["R1"].geometry_digest)
        self.assertNotEqual(d.source_sha256, wrf.APPROVED_REVISIONS["R1"].file_sha256)
        with self.assertRaises(core.SourceDataError) as cm:
            core.load_revised_geometry(p)
        self.assertTrue(any("not an approved revised bridge geometry" in x for x in cm.exception.problems))
        self.assertTrue(any("--revised accepts only" in x for x in cm.exception.problems))
        with self.assertRaises(ValueError):
            wrf.LoadedGeometry.revised(d.node_rows, d.member_rows, p, d.source_sha256)
        fr = wrf.load_file(RUN1, benchmark_geometry(p))                  # R1 results not shown on it
        self.assertFalse(fr.accepted)

    def test_modified_coordinate_refused(self):
        p = self.resaved(lambda doc: doc["nodes"][0]["xyz"].__setitem__(2, doc["nodes"][0]["xyz"][2] + 0.001),
                         "r1_moved.geometry.json")
        with self.assertRaises(core.SourceDataError):
            core.load_revised_geometry(p)
        d = core.load_geometry_file(p)
        with self.assertRaises(ValueError):                              # even with the real file SHA
            wrf.LoadedGeometry.revised(d.node_rows, d.member_rows, p, wrf.APPROVED_REVISIONS["R1"].file_sha256)

    def test_unrelated_geometry_never_promoted(self):
        syn = DEV / "benchmarks" / "synthetic" / "bm02_cantilever.geometry.json"
        with self.assertRaises(core.SourceDataError):
            core.load_revised_geometry(syn)
        d = core.load_geometry_file(syn)
        with self.assertRaises(ValueError):
            wrf.LoadedGeometry.revised(d.node_rows, d.member_rows, syn, d.source_sha256)
        bridge = core.load_bridge()                                      # the original bridge either
        with self.assertRaises(ValueError):
            wrf.LoadedGeometry.revised(bridge.node_rows, bridge.member_rows, "bridge", "0" * 64)
        bad = Path(_TMP.name) / "not_json.geometry.json"
        bad.write_text("{", encoding="utf-8")
        with self.assertRaises(core.SourceDataError) as cm:
            core.load_revised_geometry(bad)
        self.assertTrue(any("--revised accepts only" in x for x in cm.exception.problems))


# ======================================================================= 7./8. other kinds unchanged
class OtherKindsUnchanged(unittest.TestCase):
    def test_classification_of_other_inputs(self):
        r = []
        self.assertEqual(wrf._classify({"geometry": "bridge source sydney_harbour_bridge",
                                        "geometry_sha256": None, "geometry_digest": "0" * 64}, r),
                         wrf.KIND_BRIDGE)
        self.assertEqual(wrf._classify({"geometry": "x.geometry.json", "geometry_sha256": "a" * 64,
                                        "geometry_digest": "b" * 64}, r), wrf.KIND_SYNTHETIC)
        rev = wrf.APPROVED_REVISIONS["R1"]
        self.assertEqual(wrf._classify({"geometry": "anything.json", "geometry_sha256": rev.file_sha256,
                                        "geometry_digest": rev.geometry_digest}, r), wrf.KIND_BRIDGE_REVISED)
        self.assertEqual(wrf._classify({"geometry": "bridge source sydney_harbour_bridge",   # bridge form
                                        "geometry_sha256": None, "geometry_digest": rev.geometry_digest}, r),
                         wrf.KIND_BRIDGE)
        self.assertEqual(r, [])
        self.assertEqual(wrf.KIND_LABEL[wrf.KIND_SYNTHETIC], SYN_LABEL)
        self.assertEqual(wrf.KIND_LABEL[wrf.KIND_BRIDGE], "Bridge-model analysis result")

    def test_benchmark_loader_and_bridge_loader_unchanged(self):
        d = core.load_geometry_file(R1_GEO)
        self.assertTrue(d.synthetic)
        self.assertIsNone(d.revision)
        self.assertEqual(d.supports, [])
        self.assertEqual(d.metadata["classification"], "SYNTHETIC BENCHMARK")
        b = core.load_bridge()
        self.assertFalse(b.synthetic)
        self.assertIsNone(b.revision)
        self.assertEqual((b.nodes, b.members, b.supports), (319, 852, SUPPORTS))
        self.assertTrue(core.diagnostics(b)[0][1].startswith("GEOMETRY ONLY"))
        self.assertEqual(bridge_geometry().kind, wrf.KIND_BRIDGE)

    def test_bridge_fixture_still_accepted_on_bridge(self):
        import test_workbench_results_file as T
        T.DATA = core.load_bridge()
        p = write(T.bridge_fixture(), "bridge_fixture.json")
        fr = wrf.load_file(p, bridge_geometry())
        self.assertTrue(fr.accepted, fr.reasons)
        self.assertEqual(fr.kind, wrf.KIND_BRIDGE)
        self.assertFalse(fr.is_revised)
        fr = wrf.load_file(p, revised_geometry())                        # bridge result not on R1
        self.assertFalse(fr.accepted)
        self.assertIn("bridge-model result", fr.reasons[0])


# ======================================================================= revised loader (no Qt)
class RevisedLoader(unittest.TestCase):
    def test_r1_data(self):
        d = core.load_revised_geometry(R1_GEO)
        self.assertEqual((d.revision, d.synthetic, d.nodes, d.members), ("R1", False, 319, 852))
        self.assertEqual(d.supports, SUPPORTS)
        self.assertEqual(d.scene.support_node_ids, SUPPORTS)
        self.assertEqual(d.source_sha256, wrf.APPROVED_REVISIONS["R1"].file_sha256)
        self.assertEqual(gd.from_rows(d.node_rows, d.member_rows), wrf.APPROVED_REVISIONS["R1"].geometry_digest)
        self.assertEqual(d.metadata["classification"], LABEL)
        geo = json.loads(R1_GEO.read_text(encoding="utf-8"))
        self.assertEqual({n["id"]: tuple(n["xyz"]) for n in geo["nodes"]},
                         {n: (r["x"], r["y"], r["z"]) for n, r in d.node_rows.items()})
        self.assertEqual({m["id"]: (m["i"], m["j"], m["group"]) for m in geo["members"]},
                         {m: (r["start"], r["end"], r["group"]) for m, r in d.member_rows.items()})
        diag = core.diagnostics(d)
        self.assertEqual(diag[0][0], "STATUS")
        self.assertTrue(diag[0][1].startswith(LABEL))
        self.assertFalse(any("SYNTHETIC" in t for _, t in diag))


# ======================================================================= 9. the window
class RevisedWindow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mods_before = {m for m in sys.modules if m.startswith("frame_solver")
                           or m in ("workbench_analysis_runner", "workbench_self_weight")}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_tables as wt
        cls.bw, cls.wt = bw, wt
        cls.w = bw.BridgeWorkbench(revised_path=R1_GEO)
        cls.w.resize(1400, 850)

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.w.clear_displacement_results()
        self.w.select(None)

    def diag(self):
        return [self.w.diagnostics.item(i).text() for i in range(self.w.diagnostics.count())]

    def test_identity_labels(self):
        w = self.w
        self.assertTrue(w.revised)
        self.assertFalse(w.benchmark)
        self.assertIn(LABEL, w.windowTitle())
        self.assertIn("Revised Bridge Mode", w.windowTitle())
        self.assertIn(LABEL, w.viewport_header.text())
        self.assertIn(str(R1_GEO), w.viewport_header.text())
        self.assertEqual(w.status_badge.text(), "CONCEPTUAL REVISED BRIDGE MODEL (R1)")
        self.assertIn("conceptual revised bridge model R1", w.status_model.text())
        self.assertIn("CONCEPTUAL REVISED BRIDGE (R1)", w.explorer_dock.windowTitle())
        self.assertIn("CONCEPTUAL REVISED BRIDGE (R1)", w.tables_dock.windowTitle())
        self.assertTrue(any(d.startswith("[STATUS]") and LABEL in d for d in self.diag()))
        for text in (w.windowTitle(), w.viewport_header.text(), w.status_badge.text()):
            self.assertNotIn("SYNTHETIC", text)
        for key in (None, ("node", 73), ("member", 853)):
            w.select(key)
            self.assertTrue(w.props.toPlainText().startswith(LABEL), key)

    def test_geometry_and_support_locations(self):
        w = self.w
        self.assertEqual((w.node_table.rowCount(), w.member_table.rowCount()), (319, 852))
        self.assertEqual(w.data.supports, SUPPORTS)
        self.assertEqual(w.data.scene.support_node_ids, SUPPORTS)
        self.assertEqual(len(w._node_index), 319)
        self.assertIn(853, w._member_index)                              # R1 member present
        self.assertNotIn(511, w._member_index)                           # retired member absent
        with mock.patch.object(w, "_notify") as note:
            w.show_support_locations()
        text = note.call_args.args[1]
        for n in SUPPORTS:
            self.assertIn(f"Node {n}:", text)
        with mock.patch.object(w, "_notify") as note:
            w.show_model_info()
        text = note.call_args.args[1]
        self.assertTrue(text.startswith(LABEL))
        for s in (wrf.APPROVED_REVISIONS["R1"].file_sha256, wrf.APPROVED_REVISIONS["R1"].geometry_digest,
                  "nodes 204, 232, 262, 290"):
            self.assertIn(s, text)
        self.assertNotIn("SYNTHETIC", text)

    def test_bridge_only_commands_disabled_and_refused(self):
        w = self.w
        for key in BRIDGE_ONLY:
            b = w.ribbon.buttons[key]
            self.assertFalse(b.isEnabled(), key)
            self.assertFalse(b.property("available"), key)
            self.assertTrue(b.toolTip().startswith("Unavailable in Revised Bridge Mode"), key)
        for call in (w.reload_data, w.show_data_integrity, w.show_model_readiness, w.show_definition_manager):
            with mock.patch.object(w, "_notify") as note:
                self.assertIsNone(call())
            self.assertIn(LABEL, note.call_args.args[1])
        self.assertIsNone(w.run_source_audit())
        for key in ("File/Model Info", "Results/Load Analysis Results", "Model/Summary"):
            self.assertTrue(w.ribbon.buttons[key].isEnabled(), key)

    def test_r1_results_load_and_are_labelled(self):
        w = self.w
        g = w._loaded_geometry()
        self.assertEqual((g.kind, g.revision), (wrf.KIND_BRIDGE_REVISED, "R1"))
        fr = w.load_analysis_results(RUN1)
        self.assertTrue(fr.accepted, fr.reasons)
        self.assertIs(w.file_result, fr)
        self.assertEqual(w.disp_table.rowCount(), 319)
        self.assertEqual(w.results_dock.windowTitle(), "RESULTS — CONCEPTUAL REVISED BRIDGE MODEL (R1)")
        p = w.results_panel
        self.assertFalse(p.kind_banner.isHidden())
        self.assertEqual(p.kind_banner.text(), LABEL)
        self.assertTrue(p.caption.text().startswith(LABEL))
        self.assertNotIn("SYNTHETIC", p.summary.text() + p.caption.text() + p.kind_banner.text())
        w.select(("node", 73))
        html = w.props.toPlainText()
        self.assertIn("DISPLACEMENT — CONCEPTUAL REVISED BRIDGE MODEL (R1)", html)
        self.assertNotIn("SYNTHETIC", html)
        with mock.patch.object(w, "_notify") as note:
            w.show_results_status()
        self.assertTrue(note.call_args.args[1].startswith(LABEL))
        self.assertTrue(any(LABEL in d for d in self.diag()))

    def test_other_results_rejected_in_revised_mode(self):
        w = self.w
        doc = run1_doc()
        doc["inputs"]["geometry_sha256"] = "f" * 64
        fr = w.load_analysis_results(write(doc, "w_tampered.json"))
        self.assertFalse(fr.accepted)
        self.assertIsNone(w.file_result)
        import test_workbench_results_file as T
        T.DATA = core.load_bridge()
        fr = w.load_analysis_results(write(T.bridge_fixture(), "w_bridge_fixture.json"))
        self.assertFalse(fr.accepted)
        self.assertIn("bridge-model result", fr.reasons[0])

    def test_zz_no_solver_imports(self):
        new = {m for m in sys.modules if m.startswith("frame_solver")
               or m in ("workbench_analysis_runner", "workbench_self_weight")} - self.mods_before
        self.assertEqual(new, set())


class OtherWindowsAndCommandLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        cls.bw = bw

    def test_benchmark_mode_with_r1_file_unchanged_and_rejects_r1_results(self):
        w = self.bw.BridgeWorkbench(R1_GEO)
        try:
            self.assertTrue(w.benchmark)
            self.assertFalse(w.revised)
            self.assertTrue(w.windowTitle().startswith(SYN_WARNING))
            self.assertEqual(w.status_badge.text(), SYN_WARNING)
            self.assertEqual(w._loaded_geometry().kind, wrf.KIND_SYNTHETIC)
            fr = w.load_analysis_results(RUN1)
            self.assertFalse(fr.accepted)
            self.assertIn("--revised", fr.reasons[0])
            self.assertIsNone(w.file_result)
        finally:
            w.close()

    def test_normal_bridge_window_unchanged_and_rejects_r1_results(self):
        w = self.bw.BridgeWorkbench()
        try:
            self.assertFalse(w.benchmark)
            self.assertFalse(w.revised)
            self.assertEqual(w.windowTitle(), self.bw.APP_TITLE)
            self.assertEqual(w.status_badge.text(), "GEOMETRY ONLY — NOT ANALYSIS READY")
            for key in BRIDGE_ONLY:
                self.assertTrue(w.ribbon.buttons[key].isEnabled(), key)
            fr = w.load_analysis_results(RUN1)
            self.assertFalse(fr.accepted)
            self.assertIn("--revised", fr.reasons[0])
        finally:
            w.close()

    def test_bad_revised_file_explained(self):
        p = DEV / "benchmarks" / "synthetic" / "bm02_cantilever.geometry.json"
        with self.assertRaises(self.bw.StartupSourceError) as cm:
            self.bw.BridgeWorkbench(revised_path=p)
        text = cm.exception.user_text()
        self.assertIn("revised bridge geometry was not accepted", text)
        self.assertIn("--revised accepts only", text)
        with self.assertRaises(ValueError):
            self.bw.BridgeWorkbench(R1_GEO, R1_GEO)

    def test_command_line(self):
        bw = self.bw
        app = mock.MagicMock()
        with mock.patch.object(bw, "BridgeWorkbench") as cls, mock.patch.object(bw, "QApplication") as qa:
            qa.instance.return_value = app
            app.exec.return_value = 0
            self.assertEqual(bw.main(["--revised", "r1.geometry.json"]), 0)
            cls.assert_called_once_with(revised_path="r1.geometry.json")
            cls.reset_mock()
            self.assertEqual(bw.main(["--benchmark", "x.geometry.json"]), 0)   # unchanged call
            cls.assert_called_once_with("x.geometry.json")
            cls.reset_mock()
            self.assertEqual(bw.main(["--benchmark", "a.json", "--revised", "b.json"]), 2)
            cls.assert_not_called()


# ======================================================================= imports, files, no writes
class ZZIsolationAndFiles(unittest.TestCase):
    def test_results_checker_imports_no_solver_and_no_qt(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import workbench_results_file; "
                "print(sorted(m for m in sys.modules if m.startswith(('PyQt', 'frame_solver', 'vispy')) "
                "or m in ('numpy', 'workbench_analysis_runner', 'workbench_self_weight')))")
        out = subprocess.run([sys.executable, "-B", "-c", code, str(DEV)], capture_output=True, text=True,
                             timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[]")

    def test_r1_results_files_byte_identical(self):
        for p in (RUN1, RUN2, RES_DIR / "run1.member_end_forces.postprocessed.csv"):
            self.assertEqual(sha(p), SUMS[p.name], p.name)
        self.assertEqual(RUN1.read_bytes(), RUN2.read_bytes())

    def test_no_writes(self):
        self.assertEqual(snapshot(), BEFORE)


if __name__ == "__main__":
    unittest.main()
