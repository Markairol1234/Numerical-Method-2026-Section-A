"""Tests for the command-line analysis runner and the synthetic end-to-end benchmarks (2026-11-06).

Synthetic and frozen-library inputs only; the Sydney Harbour Bridge is only checked to be
REJECTED (its definitions are incomplete) and is never solved.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import io
import json
import math
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import frame_solver_model as fsm  # noqa: E402
import frame_solver_solve as fss  # noqa: E402
import workbench_analysis_model as am  # noqa: E402
import workbench_analysis_runner as war  # noqa: E402
import workbench_frame_conversion as wfc  # noqa: E402
import workbench_geometry_digest as gd  # noqa: E402
import workbench_synthetic_benchmarks as wsb  # noqa: E402

CHECKPOINT = DEV / "_backups" / "2026-11-06_self_weight_complete_checkpoint" / "MANIFEST.sha256"
G_SYN = am.SourcedValue(9.81, "m/s2", am.Provenance("synthetic benchmark g"))


def run_case(case_id, definitions=None, gravity="case", geometry=None):
    """Run a synthetic case, optionally with modified definitions (written to a temp file)."""
    case = wsb.get(case_id)
    geo = geometry or war.load_geometry_file(case.geometry_path)
    g = wsb._gravity(case) if gravity == "case" else gravity
    if definitions is None:
        return war.run(case.definitions_path, geo, case.case_id, g)
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "defs.json"
        p.write_text(json.dumps(definitions), encoding="utf-8")
        return war.run(p, geo, case.case_id, g)


def defs(case_id):
    return copy.deepcopy(wsb.get(case_id).definitions)


def codes(doc, stage=None):
    return sorted({d["code"] for d in doc["diagnostics"] if d["severity"] in ("ERROR", "MISSING")
                   and (stage is None or d["stage"] == stage)})


# ======================================================================= end-to-end benchmarks
class EndToEnd(unittest.TestCase):
    def check(self, case_id, minimum):
        doc, rows = wsb.verify_case(wsb.get(case_id))
        self.assertEqual(doc["status"], war.ACCEPTED, doc["diagnostics"])
        self.assertTrue(doc["accepted"])
        self.assertGreaterEqual(len(rows), minimum)
        failed = [(r.expected, r.got) for r in rows if not r.passed]
        self.assertEqual(failed, [])
        return doc

    def test_bm02_cantilever(self):
        self.check("BM02_CANTILEVER", 4)

    def test_bm05_3d(self):
        self.check("BM05_3D", 9)

    def test_bm07_cantilever(self):
        self.check("BM07_CANTILEVER", 5)

    def test_multi_direction_3d(self):
        self.check("MULTI_3D", 12)

    def test_self_weight(self):
        doc = self.check("SELF_WEIGHT", 7)
        self.assertEqual(len(doc["self_weight"]), 1)

    def test_round_trip(self):
        self.check("ROUND_TRIP", 36)

    def test_verify_all(self):
        ok, lines = wsb.verify()
        self.assertTrue(ok, "\n".join(lines))
        self.assertEqual(lines[-1], "ALL CASES MATCH")

    def test_library_references_are_used_unchanged(self):
        import workbench_benchmark_library as bl
        c = wsb.get("BM02_CANTILEVER")
        tip = [e for e in c.expected if e.node == 2 and e.quantity == wsb.DISP][0]
        self.assertEqual((tip.component, tip.value), ("UZ", bl.get("BM02").result("B02_UY_TIP").value))
        r = [e for e in c.expected if e.component == "MY"][0]          # solver MZ -> bridge -MY
        self.assertEqual(r.value, -bl.get("BM02").result("B02_R1_MZ").value)

    def test_hand_mapping_matches_converter(self):
        """The hand-written axis map used for references agrees with the converter."""
        v = (1.0, 2.0, 3.0, 4.0, 5.0, 6.0)
        self.assertEqual(wsb.solver6_to_bridge_by_hand(v), wfc.nodal6_to_bridge(v))

    def test_round_trip_detects_unpermuted_restraints(self):
        with mock.patch.object(wfc, "restraints_to_solver", lambda f: tuple(f)):
            _, rows = wsb.verify_case(wsb.get("ROUND_TRIP"))
        self.assertTrue([r for r in rows if not r.passed])

    def test_round_trip_detects_wrong_load_conversion(self):
        real = wfc.nodal_direction_to_solver
        with mock.patch.object(wfc, "nodal_direction_to_solver",
                               lambda d, v: (real(d, v)[0], abs(real(d, v)[1]))):
            _, rows = wsb.verify_case(wsb.get("ROUND_TRIP"))
        self.assertTrue([r for r in rows if not r.passed])

    def test_case_files_match_generator(self):
        for path, text in wsb.files().items():
            self.assertEqual(path.read_text(encoding="utf-8"), text, path.name)
        self.assertEqual(len(wsb.files()), 13)

    def test_case_files_are_documented_and_not_bridge_data(self):
        man = json.loads((wsb.CASES_DIR / "cases.json").read_text(encoding="utf-8"))
        self.assertIn("NOT Sydney Harbour Bridge data", man["description"])
        for c in man["cases"]:
            self.assertTrue(c["description"] and c["equations"] and c["reference"])
        for case in wsb.all_cases():
            text = json.dumps(case.definitions)
            self.assertNotIn("Sydney", text)
            self.assertTrue("SYNTHETIC BENCHMARK" in text or "workbench_benchmark_library" in text
                            or "Phase 4.3" in text)


# ======================================================================= rejection of bad definitions
class RejectedDefinitions(unittest.TestCase):
    def assertRejected(self, doc, stage, code=None):
        self.assertEqual(doc["status"], war.REJECTED)
        self.assertFalse(doc["accepted"])
        self.assertIsNone(doc["results"])
        found = codes(doc, stage)
        self.assertTrue(found, doc["diagnostics"])
        if code:
            self.assertIn(code, found)

    def test_incomplete_definitions_rejected_without_solving(self):
        d = defs("MULTI_3D")
        d["materials"][0]["E"] = {"value": None, "unit": None, "provenance": None}
        with mock.patch.object(fsm, "from_definitions") as fd, mock.patch.object(fss, "solve_static") as ss:
            doc = run_case("MULTI_3D", d)
        fd.assert_not_called()
        ss.assert_not_called()
        self.assertRejected(doc, "validation", "RN101")
        self.assertIn("AM610", codes(doc, "validation"))

    def test_unknown_restraint_rejected(self):
        d = defs("MULTI_3D")
        d["supports"][0]["restraints"][5] = "unknown"
        self.assertRejected(run_case("MULTI_3D", d), "validation", "AM606")

    def test_invalid_unit_rejected(self):
        d = defs("MULTI_3D")
        d["sections"][0]["A"]["unit"] = "m^2"
        self.assertRejected(run_case("MULTI_3D", d), "validation", "AM203")

    def test_missing_reference_rejected(self):
        d = defs("MULTI_3D")
        d["group_assignments"][0]["section"] = "NOPE"
        self.assertRejected(run_case("MULTI_3D", d), "validation", "AM303")

    def test_malformed_definitions_file_rejected(self):
        case = wsb.get("MULTI_3D")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.json"
            p.write_text("{", encoding="utf-8")
            doc = war.run(p, war.load_geometry_file(case.geometry_path), "LC1")
        self.assertRejected(doc, "definitions", "DF101")

    def test_missing_definitions_file_rejected(self):
        case = wsb.get("MULTI_3D")
        doc = war.run(Path(tempfile.gettempdir()) / "no_such_definitions_file.json",
                      war.load_geometry_file(case.geometry_path), "LC1")
        self.assertRejected(doc, "definitions", "DF100")

    def test_unknown_case_rejected(self):
        case = wsb.get("MULTI_3D")
        doc = war.run(case.definitions_path, war.load_geometry_file(case.geometry_path), "LC9")
        self.assertRejected(doc, "loads", "RN201")

    def test_member_load_rejected_not_dropped(self):
        d = defs("MULTI_3D")
        d["loads"].append({"id": "UDL", "case": "LC1", "kind": "member_uniform", "direction": "Z", "target": 1,
                           "value": {"value": -1, "unit": "kN/m", "provenance": d["loads"][0]["value"]["provenance"]}})
        doc = run_case("MULTI_3D", d)
        self.assertRejected(doc, "loads", "RN203")
        self.assertIn("UDL", doc["diagnostics"][-1]["message"])

    def test_bridge_template_rejected_and_never_solved(self):
        geo = war.bridge_geometry()
        with mock.patch.object(fsm, "from_definitions") as fd, mock.patch.object(fss, "solve_static") as ss:
            doc = war.run(DEV / "definitions" / "sydney_harbour_bridge.template.json", geo, "SW")
        fd.assert_not_called()
        ss.assert_not_called()
        self.assertRejected(doc, "validation", "RN101")
        self.assertIn("AM601", codes(doc, "validation"))
        self.assertEqual(len(geo.members), 852)
        # 2026-11-06 (format 2): the digest of the bridge geometry actually used is recorded
        import workbench_core as wc
        data = wc.load_bridge()
        self.assertEqual(doc["inputs"]["geometry_digest"], gd.from_rows(data.node_rows, data.member_rows))
        self.assertIsNone(doc["inputs"]["geometry_sha256"])


# ======================================================================= conversions inside the pipeline
class Conversions(unittest.TestCase):
    def capture(self, case_id, d=None):
        seen = {}
        real = fsm.from_definitions

        def spy(name, model, nodes, members, *a, **k):
            seen.update(model=model, nodes=dict(nodes), members=list(members))
            return real(name, model, nodes, members, *a, **k)
        with mock.patch.object(fsm, "from_definitions", spy):
            doc = run_case(case_id, d)
        return doc, seen

    def test_coordinates_converted_to_solver_frame(self):
        doc, seen = self.capture("ROUND_TRIP")
        self.assertEqual(seen["nodes"], wsb.RT_SOLVER_NODES)           # hand-written solver coordinates
        self.assertEqual(seen["members"], list(wsb.RT_MEMBERS))

    def test_supports_reordered_to_solver_axes(self):
        doc, seen = self.capture("ROUND_TRIP")
        sup = {s.node_id: s.restraints for s in seen["model"].supports}
        self.assertEqual(sup[4], tuple("restrained" if f else "free" for f in wsb.RT_SOLVER_SUPPORT_4))
        self.assertEqual(sup[1], ("restrained",) * 6)

    def test_nodal_loads_converted_to_solver_axes(self):
        doc, seen = self.capture("ROUND_TRIP")
        got = sorted((ld.target, ld.direction, ld.value.value) for ld in seen["model"].loads)
        self.assertEqual(got, sorted(wsb.RT_SOLVER_LOADS))
        self.assertTrue(all(ld.value.unit in ("kN", "kN*m") for ld in seen["model"].loads))

    def test_only_the_selected_case_reaches_the_solver(self):
        d = defs("MULTI_3D")
        d["load_cases"].append({"id": "LC2", "provenance": d["load_cases"][0]["provenance"]})
        d["loads"].append({**copy.deepcopy(d["loads"][0]), "id": "OTHER", "case": "LC2"})
        doc, seen = self.capture("MULTI_3D", d)
        self.assertEqual([c.id for c in seen["model"].load_cases], ["LC1"])
        self.assertNotIn("OTHER", [ld.id for ld in seen["model"].loads])
        self.assertEqual(doc["status"], war.ACCEPTED)

    def test_member_properties_pass_through_unchanged(self):
        doc, seen = self.capture("ROUND_TRIP")
        betas = {md.member_id: (md.beta.value, md.beta.unit) for md in seen["model"].members}
        self.assertEqual(betas, {1: (0, "deg"), 2: (30, "deg"), 3: (0, "deg")})

    def test_results_converted_back_to_bridge_frame(self):
        doc = run_case("ROUND_TRIP")
        res = doc["results"]
        for table in ("displacements", "reactions"):
            self.assertEqual(set(res[table]), set(res["solver_frame"][table]))
            for n, v in res["solver_frame"][table].items():
                for got, want in zip(res[table][n], wsb.solver6_to_bridge_by_hand(v)):
                    self.assertEqual(got, want)

    def test_vertical_gravity_result_is_bridge_z(self):
        res = run_case("SELF_WEIGHT")["results"]
        ux, uy, uz = res["displacements"]["3"][:3]
        self.assertLess(uz, 0.0)
        self.assertEqual((ux, uy), (0.0, 0.0))
        self.assertGreater(res["reactions"]["1"][2], 0.0)              # support pushes up (bridge +Z)


# ======================================================================= self-weight in the pipeline
class SelfWeightInPipeline(unittest.TestCase):
    def test_generated_loads_applied(self):
        doc = run_case("SELF_WEIGHT")
        sw_ = doc["self_weight"][0]
        w = 7850 * 0.01 * 9.81
        self.assertAlmostEqual(sw_["total_weight_N"], w * 6, places=9)
        self.assertEqual(sw_["nodes_loaded"], 3)
        applied = doc["results"]["applied_loads"]
        self.assertAlmostEqual(applied["1"][2], -w * 1.5, places=9)
        self.assertAlmostEqual(applied["2"][2], -w * 3.0, places=9)
        self.assertAlmostEqual(applied["3"][2], -w * 1.5, places=9)
        tot = doc["results"]["equilibrium"]["applied_total_about_origin"]
        self.assertAlmostEqual(tot[2], -w * 6, places=9)
        self.assertTrue(any("lumped" in a for a in sw_["assumptions"]))

    def test_missing_gravity_rejected(self):
        doc = run_case("SELF_WEIGHT", gravity=None)
        self.assertEqual(doc["status"], war.REJECTED)
        self.assertIsNone(doc["results"])
        self.assertEqual(codes(doc, "self_weight"), ["SW201"])

    def test_bad_gravity_unit_rejected(self):
        doc = run_case("SELF_WEIGHT", gravity=am.SourcedValue(9.81, "g", am.Provenance("x")))
        self.assertEqual(codes(doc, "self_weight"), ["SW202"])

    def test_missing_density_rejected(self):
        d = defs("SELF_WEIGHT")
        d["materials"][0]["density"] = {"value": None, "unit": None, "provenance": None}
        doc = run_case("SELF_WEIGHT", d)
        self.assertEqual(doc["status"], war.REJECTED)
        self.assertIn("AM610", codes(doc, "validation"))

    def test_gravity_on_case_without_self_weight_is_flagged(self):
        doc = run_case("MULTI_3D", gravity=G_SYN)
        self.assertEqual(doc["status"], war.ACCEPTED)
        self.assertIn("RN901", [d["code"] for d in doc["diagnostics"] if d["severity"] == "WARNING"])

    def test_self_weight_combined_with_nodal_load(self):
        d = defs("SELF_WEIGHT")
        p = d["loads"][0]["value"]["provenance"]
        d["loads"].append({"id": "TIP", "case": "SW", "kind": "nodal", "direction": "FZ", "target": 3,
                           "value": {"value": -1, "unit": "kN", "provenance": p}})
        doc = run_case("SELF_WEIGHT", d)
        self.assertEqual(doc["status"], war.ACCEPTED)
        w = 7850 * 0.01 * 9.81
        self.assertAlmostEqual(doc["results"]["reactions"]["1"][2], w * 6 + 1000.0, places=6)


# ======================================================================= solver failures
class SolverFailures(unittest.TestCase):
    def test_mechanism_reported_without_results(self):
        d = defs("MULTI_3D")
        d["supports"][0]["restraints"] = ["restrained"] * 3 + ["free"] * 3      # pinned cantilever
        doc = run_case("MULTI_3D", d)
        self.assertEqual(doc["status"], war.REJECTED)
        self.assertIsNone(doc["results"])
        self.assertTrue(set(codes(doc, "solve")) & {"FS301", "FS302"}, doc["diagnostics"])

    def test_no_restrained_dof_reported(self):
        d = defs("MULTI_3D")
        d["supports"][0]["restraints"] = ["free"] * 6
        doc = run_case("MULTI_3D", d)
        self.assertIn("FS102", codes(doc, "solve"))
        self.assertIsNone(doc["results"])

    def test_releases_rejected_by_solver(self):
        d = defs("MULTI_3D")
        d["group_assignments"][0]["release_j"] = ["connected"] * 5 + ["released"]
        doc = run_case("MULTI_3D", d)
        self.assertIn("FS111", codes(doc, "solve"))
        self.assertIsNone(doc["results"])

    def test_unexpected_solver_exception_is_error(self):
        with mock.patch.object(fss, "solve_static", side_effect=RuntimeError("boom")):
            doc = run_case("MULTI_3D")
        self.assertEqual(doc["status"], war.ERROR)
        self.assertFalse(doc["accepted"])
        self.assertIsNone(doc["results"])

    def test_unverified_solution_not_accepted(self):
        real = fss.solve_static

        def unverified(fm, case):
            s = real(fm, case)
            object.__setattr__(s, "status", "UNVERIFIED")
            return s
        with mock.patch.object(fss, "solve_static", unverified):
            doc = run_case("MULTI_3D")
        self.assertEqual(doc["status"], war.REJECTED)
        self.assertFalse(doc["accepted"])

    def test_model_conversion_failure_reported(self):
        with mock.patch.object(fsm, "from_definitions",
                               side_effect=fsm.ConversionError([fsm.fsp.Diagnostic("FM999", "x", "forced")])):
            doc = run_case("MULTI_3D")
        self.assertEqual(codes(doc, "model"), ["FM999"])
        self.assertIsNone(doc["results"])


# ======================================================================= equilibrium
class Equilibrium(unittest.TestCase):
    def test_equilibrium_preserved_in_bridge_frame(self):
        for cid in ("MULTI_3D", "SELF_WEIGHT", "ROUND_TRIP"):
            eq = run_case(cid)["results"]["equilibrium"]
            self.assertLessEqual(eq["bridge_force_residual"], eq["tolerance"])
            self.assertLessEqual(eq["bridge_moment_residual"], eq["tolerance"])
            self.assertTrue(math.isclose(eq["bridge_force_residual"], eq["solver_force_residual"],
                                         rel_tol=1e-6, abs_tol=1e-15), cid)
            total = [a + r for a, r in zip(eq["applied_total_about_origin"], eq["reaction_total_about_origin"])]
            scale = max(abs(c) for c in eq["applied_total_about_origin"])
            self.assertLess(max(abs(c) for c in total), 1e-9 * scale, cid)

    def test_imbalance_in_bridge_frame_rejects(self):
        real, calls = fss.equilibrium_residual, []

        def second_call_bad(*a):              # 1st call: the solver's own check; 2nd: the runner's
            calls.append(1)
            return real(*a) if len(calls) == 1 else (1.0, 0.0)
        with mock.patch.object(fss, "equilibrium_residual", second_call_bad):
            doc = run_case("MULTI_3D")
        self.assertEqual(len(calls), 2)
        self.assertEqual(doc["status"], war.REJECTED)
        self.assertIn("RN302", codes(doc, "results"))


# ======================================================================= output and command line
class OutputAndCli(unittest.TestCase):
    def cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = war.main(list(args))
        return code, out.getvalue()

    def test_results_document_structure(self):
        doc = run_case("MULTI_3D")
        self.assertEqual(doc["format"], "bridge-analysis-results/2")
        geo = war.load_geometry_file(wsb.get("MULTI_3D").geometry_path)
        self.assertEqual(doc["inputs"]["geometry_digest"],
                         gd.compute(geo.nodes, geo.members, geo.groups, "BRIDGE_ZUP"))
        self.assertEqual(doc["frames"]["results"], "BRIDGE_ZUP")
        self.assertEqual(doc["displacement_order"], ["UX", "UY", "UZ", "RX", "RY", "RZ"])
        self.assertEqual(doc["units"]["force"], "N")
        self.assertEqual(doc["inputs"]["definitions_sha256"],
                         hashlib.sha256(wsb.get("MULTI_3D").definitions_path.read_bytes()).hexdigest())
        text = war.results_text(doc)
        self.assertEqual(json.loads(text), json.loads(json.dumps(doc)))
        self.assertNotIn("NaN", text)

    def test_geometry_digest_follows_the_analysed_geometry(self):
        """Computed from the geometry object used, not from its file name or hash."""
        c = wsb.get("BM02_CANTILEVER")
        geo = war.load_geometry_file(c.geometry_path)
        d1 = war.run(c.definitions_path, geo, c.case_id)["inputs"]["geometry_digest"]
        self.assertTrue(gd.is_digest(d1))
        moved = war.Geometry(geo.name, {**geo.nodes, 2: (geo.nodes[2][0] + 1e-9,) + geo.nodes[2][1:]},
                             geo.members, geo.groups, geo.source, geo.sha256)   # same name and hash
        d2 = war.run(c.definitions_path, moved, c.case_id)["inputs"]["geometry_digest"]
        self.assertNotEqual(d1, d2)

    def test_digest_present_on_rejected_runs(self):
        c = wsb.get("BM02_CANTILEVER")
        doc = war.run(c.definitions_path, war.load_geometry_file(c.geometry_path), "NO_SUCH_CASE")
        self.assertEqual(doc["status"], war.REJECTED)
        self.assertTrue(gd.is_digest(doc["inputs"]["geometry_digest"]))

    def test_cli_accepted_and_written(self):
        c = wsb.get("MULTI_3D")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "r.json"
            code, text = self.cli(str(c.definitions_path), "--geometry", str(c.geometry_path),
                                  "--case", "LC1", "--out", str(out))
            self.assertEqual(code, 0, text)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["status"], war.ACCEPTED)
            self.assertIn("ACCEPTED", text)
            code, text = self.cli(str(c.definitions_path), "--geometry", str(c.geometry_path),
                                  "--case", "LC1", "--out", str(out))
            self.assertEqual(code, 2)
            self.assertIn("already exists", text)
            code, _ = self.cli(str(c.definitions_path), "--geometry", str(c.geometry_path),
                               "--case", "LC1", "--out", str(out), "--overwrite")
            self.assertEqual(code, 0)
            self.assertEqual([p.name for p in Path(td).iterdir()], ["r.json"])        # no temp file left

    def test_cli_self_weight_with_gravity(self):
        c = wsb.get("SELF_WEIGHT")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "r.json"
            code, text = self.cli(str(c.definitions_path), "--geometry", str(c.geometry_path), "--case", "SW",
                                  "--gravity", "9.81", "--gravity-unit", "m/s2", "--gravity-source", "test",
                                  "--out", str(out))
            self.assertEqual(code, 0, text)
            code, text = self.cli(str(c.definitions_path), "--geometry", str(c.geometry_path), "--case", "SW",
                                  "--gravity", "9.81", "--out", str(Path(td) / "x.json"))
            self.assertEqual(code, 2)
            self.assertIn("--gravity-unit", text)

    def test_cli_rejected_run_still_writes_report(self):
        c = wsb.get("SELF_WEIGHT")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "r.json"
            code, _ = self.cli(str(c.definitions_path), "--geometry", str(c.geometry_path), "--case", "SW",
                               "--out", str(out))
            self.assertEqual(code, 1)
            d = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual((d["status"], d["results"]), (war.REJECTED, None))

    def test_cli_usage_and_geometry_errors(self):
        self.assertEqual(self.cli()[0], 2)
        with tempfile.TemporaryDirectory() as td:
            g = Path(td) / "g.json"
            g.write_text("[]", encoding="utf-8")
            code, text = self.cli("d.json", "--geometry", str(g), "--case", "LC1", "--out", str(Path(td) / "r.json"))
        self.assertEqual(code, 2)
        self.assertIn("GE", text)


# ======================================================================= geometry reader
class GeometryReader(unittest.TestCase):
    def doc(self):
        return copy.deepcopy(wsb.get("ROUND_TRIP").geometry)

    def problems(self, d):
        with self.assertRaises(war.GeometryError) as ctx:
            war.parse_geometry(json.dumps(d))
        return sorted({c for c, _, _ in ctx.exception.problems})

    def test_valid(self):
        g = war.parse_geometry(json.dumps(self.doc()))
        self.assertEqual(g.nodes, wsb.RT_BRIDGE_NODES)
        self.assertEqual(g.members, {m: (i, j) for m, i, j in wsb.RT_MEMBERS})
        self.assertEqual(set(g.groups.values()), {"MEMBERS"})

    def test_errors(self):
        cases = [
            (lambda d: d.update(frame="REV03_YUP"), "GE105"),
            (lambda d: d.update(units={"length": "mm"}), "GE105"),
            (lambda d: d.update(extra=1), "GE104"),
            (lambda d: d.pop("members"), "GE103"),
            (lambda d: d["nodes"].append(copy.deepcopy(d["nodes"][0])), "GE106"),
            (lambda d: d["members"][0].update(j=99), "GE107"),
            (lambda d: d["members"][0].update(j=d["members"][0]["i"]), "GE107"),
            (lambda d: d["nodes"][1].update(xyz=[1, 2]), "GE102"),
            (lambda d: d["nodes"][1].update(xyz=[1, True, 2]), "GE102"),
            (lambda d: d["members"][0].update(group=""), "GE102"),
        ]
        for change, code in cases:
            d = self.doc()
            change(d)
            self.assertIn(code, self.problems(d), code)

    def test_nan_rejected(self):
        text = json.dumps(self.doc()).replace("4.0", "NaN", 1)
        with self.assertRaises(war.GeometryError):
            war.parse_geometry(text)


# ======================================================================= isolation and protection
def _project_imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            out.add((n.module or "").split(".")[0])
    return out


class Isolation(unittest.TestCase):
    def test_gui_does_not_reach_solver_or_runner(self):
        """Transitive project imports of the GUI entry points contain no solver and no runner."""
        seen, todo = set(), ["bridge_workbench", "bridge_dashboard"]
        while todo:
            m = todo.pop()
            if m in seen:
                continue
            seen.add(m)
            f = DEV / f"{m}.py"
            if f.exists():
                todo += [x for x in _project_imports(f) if (DEV / f"{x}.py").exists()]
        self.assertFalse([m for m in seen if m.startswith("frame_solver")], seen)
        self.assertNotIn("workbench_analysis_runner", seen)
        self.assertNotIn("workbench_synthetic_benchmarks", seen)

    def test_only_tools_import_the_runner(self):
        users = [p.name for p in DEV.glob("*.py") if "workbench_analysis_runner" in _project_imports(p)]
        self.assertEqual(sorted(users), ["workbench_synthetic_benchmarks.py"])

    def test_protected_files_unchanged(self):
        recorded = {}
        for line in CHECKPOINT.read_text(encoding="utf-8").splitlines():
            h, rel = line.split(" *", 1)
            recorded[rel] = h
        keep = sorted(r for r in recorded if r.startswith("frame_solver_")) + [
            "workbench_analysis_model.py", "workbench_definitions_file.py", "workbench_frame_conversion.py",
            "workbench_self_weight.py", "workbench_benchmark_library.py",
            "definitions/sydney_harbour_bridge.template.json",
            # 2026-11-06 results-file milestone: bridge_workbench.py now changes by design (Load
            # Analysis Results); the reused results modules must stay as they were.
            "workbench_results.py", "workbench_results_view.py"]
        self.assertEqual(len(keep), 14)
        for rel in keep:
            self.assertEqual(hashlib.sha256((DEV / rel).read_bytes()).hexdigest(), recorded[rel], rel)


if __name__ == "__main__":
    unittest.main()
