"""Load assumption LC1 (member self-weight, model validation only) on R1 + C1 + SA1 + MA1 + SC1 + RJ1 (2026-11-07).

The solver is never executed here: the runner is stopped at solver-model construction by a
test marker, and solve_static is mocked and asserted not called.  The self-weight total is
recomputed independently from the definitions file and the R1 geometry.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_analysis_model as am  # noqa: E402
import workbench_beta_convention as bc  # noqa: E402
import workbench_definitions_file as wdf  # noqa: E402
import workbench_load_assumption as lc  # noqa: E402
import workbench_material_assumption as ma  # noqa: E402
import workbench_release_assumption as rj  # noqa: E402
import workbench_section_assumption as sc  # noqa: E402
import workbench_self_weight as sw  # noqa: E402
import workbench_support_assumption as sa  # noqa: E402

LC1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1_LC1.definitions.json"
RJ1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1.definitions.json"
EARLIER = {"C1": (bc, DEV / "definitions" / "sydney_harbour_bridge_R1.definitions.json"),
           "SA1": (sa, DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1.definitions.json"),
           "MA1": (ma, DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1.definitions.json"),
           "SC1": (sc, DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1.definitions.json"),
           "RJ1": (rj, RJ1_FILE)}
G = 9.80665
DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for pat in ("*.py", "geometry_revisions/*", "definitions/*", "benchmarks/synthetic/*"):
        for p in DEV.glob(pat):
            out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def setUpModule():
    global BEFORE, DOC, RJ1, V, NODES, MEMBERS
    BEFORE = snapshot()
    DOC = json.loads(LC1_FILE.read_text(encoding="utf-8"))
    RJ1 = json.loads(RJ1_FILE.read_text(encoding="utf-8"))
    V = lc.validate()
    NODES, MEMBERS, _ = bc.r1_geometry()


def gravity():
    return am.SourcedValue(G, "m/s2", am.Provenance("standard gravity (CGPM 1901 / ISO 80000-3)"))


def loaded_model():
    ref = am.GeometryRef(frozenset(NODES), {m: (i, j, math.dist(NODES[i], NODES[j])) for m, (i, j, _) in MEMBERS.items()})
    return wdf.load_file(LC1_FILE, ref, {m: g for m, (_, _, g) in MEMBERS.items()})


class LoadDefinition(unittest.TestCase):
    def test_exactly_one_case_and_one_load(self):
        self.assertEqual(len(DOC["load_cases"]), 1)
        c = DOC["load_cases"][0]
        self.assertEqual((c["id"], c["category"]), ("SW_MEMBERS", "dead"))
        self.assertEqual(len(DOC["loads"]), 1)
        ld = DOC["loads"][0]
        self.assertEqual((ld["id"], ld["case"], ld["kind"], ld["direction"]), ("SW_MEMBERS-1", "SW_MEMBERS", "self_weight", "Z"))
        self.assertEqual((ld["value"]["value"], ld["value"]["unit"]), (-1, "1"))
        self.assertEqual(set(ld), {"id", "case", "kind", "direction", "value"})

    def test_provenance(self):
        for p in (DOC["load_cases"][0]["provenance"], DOC["loads"][0]["value"]["provenance"]):
            self.assertEqual(p["basis"], "assumption")
            self.assertIn("project owner", p["approved_by"])
            self.assertEqual(p["reference"], "ADR-0016_LOAD_ASSUMPTION_LC1")
            for ref in ("MA1", "SC1 hypothetical section areas", "R1 member lengths", "9.80665",
                        "standard gravity (CGPM 1901 / ISO 80000-3)"):
                self.assertIn(ref, p["source"])
        self.assertIn("NOT the actual bridge dead load", DOC["load_cases"][0]["provenance"]["note"])
        for text in ("hypothetical SC1 member sections only", "deck slab, roadway, rails, parapets",
                     "half at each member end", "model-validation load case", "NSCP"):
            self.assertIn(text, DOC["description"])

    def test_complete_with_no_diagnostics(self):
        self.assertTrue(V.ok, V.problems)
        self.assertEqual(V.report_status, am.COMPLETE)
        self.assertEqual(dict(V.report_codes), {})
        rep = loaded_model().report
        self.assertEqual((rep.status, len(rep.diagnostics)), (am.COMPLETE, 0))

    def test_no_gravity_field_stored_in_definitions(self):
        def keys(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    yield k
                    yield from keys(v)
            elif isinstance(o, list):
                for v in o:
                    yield from keys(v)
        self.assertFalse([k for k in keys(DOC) if "gravity" in k.lower()])   # no data field anywhere
        self.assertEqual(DOC["loads"][0]["value"]["value"], -1)              # the load is a factor only
        self.assertEqual(lc.APPROVED_GRAVITY["value"], 9.80665)              # documented run-time value


class IndependentSelfWeight(unittest.TestCase):
    """Recompute rho * A * L * g from the file and the geometry (own code), then compare."""

    @classmethod
    def setUpClass(cls):
        sec = {s["id"]: s["A"]["value"] * am.UNITS["area"][s["A"]["unit"]] for s in DOC["sections"]}
        gsec = {g["group"]: g["section"] for g in DOC["group_assignments"]}
        over = {o["member"]: o["section"] for o in DOC["member_overrides"] if "section" in o}
        m = DOC["materials"][0]["density"]
        rho = m["value"] * am.UNITS["density"][m["unit"]]
        cls.mass, mx, my = 0.0, 0.0, 0.0
        for mid, (i, j, g) in MEMBERS.items():
            w = rho * sec[over.get(mid, gsec[g])] * math.dist(NODES[i], NODES[j])
            cls.mass += w
            mx += w * (NODES[i][0] + NODES[j][0]) / 2
            my += w * (NODES[i][1] + NODES[j][1]) / 2
        cls.xc, cls.yc = mx / cls.mass, my / cls.mass
        cls.W = cls.mass * G

    def test_expected_audit_values(self):
        self.assertAlmostEqual(self.mass / 1000, 15337, delta=1.0)          # tonnes
        self.assertAlmostEqual(self.W / 1e6, 150.406, delta=0.001)          # MN
        self.assertAlmostEqual(self.xc, 251.5, places=6)
        self.assertAlmostEqual(self.yc, 0.0, places=6)

    def test_runner_self_weight_conversion_agrees(self):
        res = sw.compute(loaded_model().model, NODES, {m: (i, j) for m, (i, j, _) in MEMBERS.items()},
                         "SW_MEMBERS-1", gravity())
        self.assertAlmostEqual(res.total_weight / self.W, 1.0, places=12)
        fx, fy, fz = res.total_nodal_solver
        self.assertAlmostEqual(fy / -self.W, 1.0, places=12)               # bridge -Z = solver -Y
        self.assertEqual((fx, fz), (0.0, 0.0))
        self.assertTrue(all(v[0] == 0.0 and v[2] == 0.0 and v[1] <= 0.0 for v in res.nodal_forces_solver.values()))
        self.assertTrue(all(v[0] == 0.0 and v[1] == 0.0 and v[2] <= 0.0 for v in res.nodal_forces_bridge.values()))
        Fz = sum(v[2] for v in res.nodal_forces_bridge.values())
        xb = sum(NODES[n][0] * v[2] for n, v in res.nodal_forces_bridge.items()) / Fz
        yb = sum(NODES[n][1] * v[2] for n, v in res.nodal_forces_bridge.items()) / Fz
        self.assertAlmostEqual(xb, 251.5, places=6)                         # lumping keeps the centroid
        self.assertAlmostEqual(yb, 0.0, places=6)
        self.assertEqual(res.case_id, "SW_MEMBERS")
        self.assertEqual(res.member_count, 852)
        self.assertEqual(res.warnings, ())

    def test_no_default_gravity(self):
        with self.assertRaises(sw.SelfWeightError) as cm:
            sw.compute(loaded_model().model, NODES, {m: (i, j) for m, (i, j, _) in MEMBERS.items()}, "SW_MEMBERS-1", None)
        self.assertIn("SW201", {p.code for p in cm.exception.problems})


class RunnerWithoutSolving(unittest.TestCase):
    def run_stopped(self, gravity_value):
        import frame_solver_model as fsm
        import frame_solver_protocol as fsp
        import frame_solver_solve as fss
        import workbench_analysis_runner as war
        geo = war.load_geometry_file(bc.R1_GEOMETRY)
        stop = fsm.ConversionError([fsp.Diagnostic("TEST_STOP", "test", "stopped before building the solver model")])
        with mock.patch.object(fsm, "from_definitions", side_effect=stop) as fd, \
                mock.patch.object(fss, "solve_static") as ss:
            doc = war.run(LC1_FILE, geo, "SW_MEMBERS", gravity_value)
        ss.assert_not_called()
        return doc, fd

    def test_runner_accepts_structurally_and_reaches_model_building(self):
        doc, fd = self.run_stopped(gravity())
        fd.assert_called_once()
        errors = [d for d in doc["diagnostics"] if d["severity"] in ("ERROR", "MISSING")]
        self.assertEqual([(d["stage"], d["code"]) for d in errors], [("model", "TEST_STOP")])
        self.assertNotIn("RN101", {d["code"] for d in doc["diagnostics"]})
        self.assertEqual(len(doc["self_weight"]), 1)
        self.assertAlmostEqual(doc["self_weight"][0]["total_weight_N"] / 1e6, 150.406, delta=0.001)
        self.assertEqual(doc["self_weight"][0]["gravity_m_s2"], G)
        self.assertEqual(doc["inputs"]["gravity"]["source"], "standard gravity (CGPM 1901 / ISO 80000-3)")
        self.assertIsNone(doc["results"])

    def test_runner_rejects_without_gravity(self):
        doc, fd = self.run_stopped(None)
        fd.assert_not_called()
        self.assertEqual(doc["status"], "REJECTED")
        self.assertIn("SW201", {d["code"] for d in doc["diagnostics"]})


class SolverConversionFP201(unittest.TestCase):
    """Regression for FP201 (2026-11-07): the 207-character model name was rejected by the solver protocol.
    Conversion only: assembly and the displacement solver are replaced by failing stubs and never called."""

    def solver_inputs(self):
        import workbench_analysis_runner as war
        import workbench_frame_conversion as wfc
        geo = war.load_geometry_file(bc.R1_GEOMETRY)
        loaded = wdf.load_file(LC1_FILE, geo.ref(), geo.groups)
        model = loaded.model
        case = model.load_cases[0]
        res = sw.compute(model, geo.nodes, geo.members, lc.LOAD_ID, gravity())
        supports = tuple(am.SupportDefinition(s.node_id, war._flags_to_states(wfc.restraints_to_solver(
            tuple(r == am.RESTRAINED for r in s.restraints))), s.provenance, s.note) for s in model.supports)
        solver_model = am.AnalysisModel(model.name, model.materials, model.sections, model.members, supports,
                                        (case,), tuple(res.loads))
        nodes_s = [(nid, wfc.coords_to_solver(geo.nodes[nid])) for nid in sorted(geo.nodes)]
        members_s = [(mid, i, j) for mid, (i, j) in sorted(geo.members.items())]
        return model, solver_model, nodes_s, members_s

    def no_assembly_or_solve(self):
        import frame_solver_assembly as fas
        import frame_solver_solve as fss
        boom = AssertionError("assembly / solve must not be called")
        return (mock.patch.object(fas, "assemble_global_stiffness", side_effect=boom),
                mock.patch.object(fss, "solve_static", side_effect=boom),
                mock.patch.object(fss, "solve_partitioned", side_effect=boom))

    def test_name_within_solver_limit(self):
        import frame_solver_protocol as fsp
        self.assertEqual(DOC["name"], "Sydney Harbour Bridge Conceptual R1 LC1")
        self.assertLessEqual(len(DOC["name"]), fsp.MAX_ID_LENGTH)
        self.assertEqual(fsp.MAX_ID_LENGTH, lc.SOLVER_NAME_LIMIT)
        self.assertTrue(fsp._is_text(DOC["name"]))

    def test_stage_list_kept_in_description(self):
        self.assertTrue(DOC["description"].startswith(lc.STAGES_TEXT))
        for stage in ("R1", "C1", "SA1", "MA1", "SC1", "RJ1", "LC1"):
            self.assertIn(stage, lc.STAGES_TEXT)

    def test_from_definitions_converts_without_assembly_or_solve(self):
        import frame_solver_model as fsm
        model, solver_model, nodes_s, members_s = self.solver_inputs()
        a, s, p = self.no_assembly_or_solve()
        with a as fa, s as fs, p as fp:
            fm = fsm.from_definitions(model.name, solver_model, nodes_s, members_s)
        fa.assert_not_called(); fs.assert_not_called(); fp.assert_not_called()
        self.assertIsInstance(fm, fsm.FrameModel)
        self.assertEqual(fm.name, lc.MODEL_NAME)
        self.assertEqual((len(fm.nodes), len(fm.members), len(fm.supports), len(fm.loads)), (319, 852, 4, 319))

    def test_runner_conversion_reaches_the_solver_call(self):
        import frame_solver_model as fsm
        import frame_solver_protocol as fsp
        import frame_solver_solve as fss
        import workbench_analysis_runner as war
        geo = war.load_geometry_file(bc.R1_GEOMETRY)
        stop = fss.SolveError([fsp.Diagnostic("TEST_STOP", "test", "stopped before solving")])
        a, _, p = self.no_assembly_or_solve()
        with a as fa, p as fp, mock.patch.object(fss, "solve_static", side_effect=stop) as fs:
            doc = war.run(LC1_FILE, geo, lc.CASE_ID, gravity())
        fa.assert_not_called(); fp.assert_not_called()
        fs.assert_called_once()                      # conversion succeeded; the (stubbed) solve was reached
        self.assertIsInstance(fs.call_args.args[0], fsm.FrameModel)
        codes = {d["code"] for d in doc["diagnostics"]}
        self.assertNotIn("FP201", codes)
        self.assertIn("TEST_STOP", codes)
        self.assertIsNone(doc["results"])

    def test_superseded_long_name_is_rejected_by_conversion(self):
        import frame_solver_model as fsm
        model, solver_model, nodes_s, members_s = self.solver_inputs()
        with self.assertRaises(fsm.ConversionError) as cm:
            fsm.from_definitions("x" * 207, solver_model, nodes_s, members_s)
        self.assertIn("FP201", {d.code for d in cm.exception.diagnostics})

    def test_validator_rejects_an_overlong_name(self):
        doc = copy.deepcopy(DOC)
        doc["name"] = "x" * 129
        self.assertTrue(any("FP201" in p for p in lc.validate_document(doc).problems))


class Preservation(unittest.TestCase):
    def test_only_lc1_fields_changed(self):
        a, b = copy.deepcopy(DOC), copy.deepcopy(RJ1)
        for d in (a, b):
            for k in ("name", "description", "load_cases", "loads"):
                d.pop(k)
        self.assertEqual(a, b)
        self.assertEqual((RJ1["load_cases"], RJ1["loads"]), ([], []))

    def test_earlier_stage_files_regenerate_identically(self):
        for name, (mod, path) in EARLIER.items():
            self.assertEqual(mod.text(), path.read_text(encoding="utf-8"), name)


class Generation(unittest.TestCase):
    def test_deterministic_and_matches_file(self):
        self.assertEqual(lc.text(), lc.text())
        self.assertEqual(lc.text(), LC1_FILE.read_text(encoding="utf-8"))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(lc.main(["verify"]), 0)
            self.assertEqual(lc.main([]), 2)
        self.assertIn("COMPLETE", out.getvalue())

    def test_write_never_overwrites_a_different_file(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "d.json"
            lc.write(p)
            self.assertEqual(p.read_bytes(), LC1_FILE.read_bytes())
            lc.write(p)
            p.write_text("{}", encoding="utf-8")
            with self.assertRaises(lc.LoadError):
                lc.write(p)
            self.assertEqual(p.read_text(encoding="utf-8"), "{}")

    def test_refuses_a_changed_rj1_input(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "rj1.json"
            shutil.copy(RJ1_FILE, p)
            p.write_text(p.read_text(encoding="utf-8").replace('"connected"', '"released"', 1), encoding="utf-8")
            with mock.patch.object(lc, "IN_PATH", p):
                with self.assertRaises(lc.LoadError):
                    lc.definitions()


class InvalidInput(unittest.TestCase):
    def bad(self, mutate, fragment):
        doc = copy.deepcopy(DOC)
        mutate(doc)
        v = lc.validate_document(doc)
        self.assertFalse(v.ok)
        self.assertTrue(any(fragment in p for p in v.problems), v.problems)

    def ld(self, **kw):
        return lambda d: d["loads"][0].update(**kw)

    def test_direction(self):
        for direction in ("X", "Y", "z", "-Z", ""):
            self.bad(self.ld(direction=direction), "direction")

    def test_factor_and_unit(self):
        for value in (-2, 1, 0, -0.5, True, "-1", None):
            self.bad(lambda d, v=value: d["loads"][0]["value"].update(value=v), "factor")
        for unit in ("N", "kN", "m/s2", ""):
            self.bad(lambda d, u=unit: d["loads"][0]["value"].update(unit=u), "factor unit")

    def test_provenance(self):
        self.bad(lambda d: d["loads"][0]["value"]["provenance"].pop("approved_by"), "provenance")
        self.bad(lambda d: d["load_cases"][0].update(provenance=None), "exactly one load case")
        self.bad(lambda d: d["load_cases"][0].update(category="live"), "exactly one load case")

    def test_additional_or_unsupported_loads(self):
        self.bad(lambda d: d["loads"].append({"id": "N1", "case": "SW_MEMBERS", "kind": "nodal", "direction": "FZ",
                                              "target": 30, "value": {"value": -1000, "unit": "N", "provenance": None}}),
                 "exactly one load")
        self.bad(lambda d: d["loads"].append(copy.deepcopy(d["loads"][0])), "exactly one load")
        self.bad(self.ld(kind="member_uniform"), "kind")
        self.bad(self.ld(target=30), "unsupported fields")
        self.bad(lambda d: d["load_cases"].append(dict(copy.deepcopy(d["load_cases"][0]), id="DECK")),
                 "exactly one load case")
        self.bad(lambda d: d.update(loads=[]), "exactly one load")

    def test_earlier_stages_protected(self):
        self.bad(lambda d: d["sections"][0]["J"].update(value=1.0), "differs from the RJ1 stage")
        self.bad(lambda d: d["group_assignments"][0]["release_i"].__setitem__(5, "released"), "differs from the RJ1 stage")
        self.bad(lambda d: d["supports"][0]["restraints"].__setitem__(5, "restrained"), "differs from the RJ1 stage")
        self.bad(lambda d: d["materials"][0]["density"].update(value=7800), "differs from the RJ1 stage")


class ZZNoWrites(unittest.TestCase):
    def test_sources_and_protected_unchanged(self):
        self.assertEqual(snapshot(), BEFORE)
        self.assertNotIn("workbench_load_assumption", (DEV / "bridge_workbench.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
