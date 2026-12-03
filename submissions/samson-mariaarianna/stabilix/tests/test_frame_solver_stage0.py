"""Path B, Stage 0 tests: frame_solver_protocol (frame-solver/1) and frame_solver_model.

Written BEFORE the modules (test-first). No structural calculation is performed or
tested here; no professor-derived code is imported or executed."""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import math
import os
import re
import struct
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402

import workbench_analysis_model as am  # noqa: E402
import workbench_benchmark_library as bl  # noqa: E402
import frame_solver_protocol as fsp  # noqa: E402
import frame_solver_model as fsm  # noqa: E402

PROTOCOL_FILE = ROOT / "frame_solver_protocol.py"
MODEL_FILE = ROOT / "frame_solver_model.py"
R, F, U = am.RESTRAINED, am.FREE, am.UNKNOWN
C, X = am.CONNECTED, am.RELEASED
P = am.Provenance("Stage 0 test fixture (illustrative)")


def codes_of(exc):
    return {d.code for d in exc.diagnostics}


def sv(v, unit):
    return am.SourcedValue(v, unit, P)


def fixture_definitions():
    """A small complete 2-member frame given as schema definitions + geometry."""
    model = am.AnalysisModel(
        "fixture",
        materials=(am.Material("STEEL", sv(200, "GPa"), sv(77, "GPa")),),
        sections=(am.Section("S1", sv(100, "cm2"), sv(8.0e-6, "m4"), sv(5.0e-6, "m4"), sv(1.0e-5, "m4")),),
        members=(am.MemberDefinition(1, "STEEL", "S1", sv(0, "deg"), (C,) * 6, (C,) * 6, P),
                 am.MemberDefinition(2, "STEEL", "S1", sv(90, "deg"), (C,) * 6, (C, C, C, C, C, X), P)),
        supports=(am.SupportDefinition(1, (R,) * 6, P), am.SupportDefinition(3, (F, R, R, R, R, F), P)),
        load_cases=(am.LoadCase("LC1", "test", "dead", P),),
        loads=(am.Load("L1", "LC1", am.NODAL, "FY", sv(-10, "kN"), target=2),
               am.Load("L2", "LC1", am.UNIFORM, "Y", sv(-2, "kN/m"), target=1),
               am.Load("L3", "LC1", am.POINT, "y", sv(-5, "kN"), target=2, position=sv(1500, "mm"),
                       system="local")))
    nodes = ((1, (0.0, 0.0, 0.0)), (2, (4.0, 0.0, 0.0)), (3, (4.0, 3.0, 0.0)))
    members = ((1, 1, 2), (2, 2, 3))
    return model, nodes, members


def valid_request():
    return fsp.build_request(fsm.to_protocol(fsm.from_benchmark(bl.get("BM04"))), "req-1")


def bits(x):
    return struct.pack(">d", x)


# ---------------------------------------------------------------- protocol: valid messages
class ProtocolValid(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(fsp.PROTOCOL, "frame-solver/1")
        self.assertEqual(fsp.FRAME, "REV03_YUP")
        self.assertEqual(fsp.SI_UNITS["force"], "N")
        self.assertEqual(fsp.STATUSES, ("OK", "REJECTED", "ERROR"))

    def test_valid_request_round_trip(self):
        req = valid_request()
        self.assertEqual(fsp.validate_request(req), ())
        text = fsp.encode_request(req)
        self.assertIsInstance(text, str)
        self.assertEqual(fsp.decode_request(text), req)
        self.assertEqual(json.loads(text)["protocol"], "frame-solver/1")
        self.assertEqual(json.loads(text)["kind"], "request")

    def test_encoding_is_canonical(self):
        req = valid_request()
        reordered = dict(reversed(list(req.items())))
        self.assertEqual(fsp.encode_request(req), fsp.encode_request(reordered))

    def test_valid_responses(self):
        ok = fsp.build_response("req-1", "OK", results={})
        rej = fsp.build_response("req-1", "REJECTED", diagnostics=[fsp.Diagnostic("XX001", "model", "why")])
        err = fsp.build_response("req-1", "ERROR", diagnostics=[fsp.Diagnostic("XX002", "", "boom")],
                                 worker={"version": "0", "loaded_modules": ["json"]})
        for resp in (ok, rej, err):
            self.assertEqual(fsp.validate_response(resp), (), resp)
            self.assertEqual(fsp.decode_response(fsp.encode_response(resp)), resp)
        self.assertEqual(fsp.decode_response(fsp.encode_response(ok), expected_request_id="req-1"), ok)


# ---------------------------------------------------------------- protocol: exact numbers
class ExactNumbers(unittest.TestCase):
    VALUES = [0.1, 1 / 3, 2 / 3, 1e-300, 5e-324, 1.7976931348623157e308, -0.0, 0.08999999999999998,
              -6009.252125773316, 3333.3333333333335, math.pi, math.nextafter(1.0, 2.0), 123456789.12345679]

    def test_floats_round_trip_bit_exactly(self):
        sm = fsm.from_benchmark(bl.get("BM01"))
        d = fsm.to_protocol(sm)
        for k, v in enumerate(self.VALUES):
            d["nodes"][0]["xyz"] = [v, 0.0, 0.0]
            d["materials"][0]["E"] = abs(v) if v != 0 else 1.0
            back = fsp.decode_request(fsp.encode_request(fsp.build_request(d, f"r{k}")))
            self.assertEqual(bits(back["model"]["nodes"][0]["xyz"][0]), bits(v), v)

    def test_benchmark_models_round_trip_exactly(self):
        for b in bl.all_benchmarks():
            sm = fsm.from_benchmark(b)
            back = fsm.from_protocol(fsp.decode_request(fsp.encode_request(
                fsp.build_request(fsm.to_protocol(sm), b.id)))["model"])
            self.assertEqual(back, sm, b.id)

    def test_non_finite_numbers_are_never_encoded(self):
        d = fsm.to_protocol(fsm.from_benchmark(bl.get("BM01")))
        for bad in (math.nan, math.inf, -math.inf):
            d["nodes"][0]["xyz"] = [bad, 0.0, 0.0]
            with self.assertRaises(fsp.ProtocolError) as cm:
                fsp.encode_request(fsp.build_request(d, "r"))
            self.assertIn("FP109", codes_of(cm.exception))


# ---------------------------------------------------------------- protocol: malformed input
class Malformed(unittest.TestCase):
    def rejects(self, text, code, decode=None):
        with self.assertRaises(fsp.ProtocolError) as cm:
            (decode or fsp.decode_request)(text)
        self.assertIn(code, codes_of(cm.exception), text if isinstance(text, str) else type(text))

    def test_invalid_json(self):
        for text in ("", "{", "{'a': 1}", '{"a": 1,}', "[1, 2", "nul"):
            self.rejects(text, "FP101")

    def test_not_an_object(self):
        for text in ("[]", "null", "1", '"x"', "true"):
            self.rejects(text, "FP102")

    def test_non_finite_literals(self):
        for lit in ("NaN", "Infinity", "-Infinity"):
            text = fsp.encode_request(valid_request()).replace('"xyz": [0.0', f'"xyz": [{lit}', 1)
            self.rejects(text, "FP109")

    def test_duplicate_keys(self):
        self.rejects('{"protocol": "frame-solver/1", "protocol": "frame-solver/1"}', "FP108")

    def test_wrong_input_type_and_size(self):
        self.rejects(b"\xff\xfe\x00", "FP110")
        self.rejects(12, "FP110")
        self.rejects(" " * (fsp.MAX_MESSAGE_BYTES + 1), "FP110")

    def test_response_malformed(self):
        self.rejects("[", "FP101", fsp.decode_response)
        self.rejects("[]", "FP102", fsp.decode_response)


# ---------------------------------------------------------------- protocol: versions
class Versions(unittest.TestCase):
    def test_unsupported_or_missing_version(self):
        for version in ("frame-solver/2", "frame-solver/1.0", "frame-solver", "", 1, None):
            req = valid_request()
            req["protocol"] = version
            self.assertIn("FP103", {d.code for d in fsp.validate_request(req)}, version)
        req = valid_request()
        del req["protocol"]
        self.assertIn("FP103", {d.code for d in fsp.validate_request(req)})
        resp = fsp.build_response("r", "OK", results={})
        resp["protocol"] = "frame-solver/9"
        self.assertIn("FP103", {d.code for d in fsp.validate_response(resp)})


# ---------------------------------------------------------------- protocol: fields
class Fields(unittest.TestCase):
    def codes(self, req):
        return {d.code for d in fsp.validate_request(req)}

    def test_top_level_fields(self):
        for field in ("kind", "request_id", "model"):
            req = valid_request()
            del req[field]
            self.assertIn("FP106", self.codes(req), field)
        req = valid_request()
        req["extra"] = 1
        self.assertIn("FP105", self.codes(req))
        req = valid_request()
        req["kind"] = "response"
        self.assertIn("FP104", self.codes(req))
        for rid in ("", "  ", 7, None, "x" * 129):
            req = valid_request()
            req["request_id"] = rid
            self.assertIn("FP107", self.codes(req), rid)

    def test_model_fields_required_and_closed(self):
        for field in ("name", "frame", "units", "nodes", "materials", "sections", "members", "supports",
                      "load_cases", "loads"):
            req = valid_request()
            del req["model"][field]
            self.assertIn("FP202", self.codes(req), field)
        req = valid_request()
        req["model"]["notes"] = "x"
        self.assertIn("FP203", self.codes(req))
        req = valid_request()
        req["model"]["nodes"][0]["colour"] = "red"
        self.assertIn("FP203", self.codes(req))

    def test_types(self):
        mutations = [lambda m: m["nodes"][0].__setitem__("id", True),
                     lambda m: m["nodes"][0].__setitem__("id", "1"),
                     lambda m: m["nodes"][0].__setitem__("xyz", [0.0, 0.0]),
                     lambda m: m["nodes"][0].__setitem__("xyz", ["0", 0.0, 0.0]),
                     lambda m: m["materials"][0].__setitem__("E", "2e11"),
                     lambda m: m["members"][0].__setitem__("beta", None),
                     lambda m: m["nodes"].__setitem__(0, 5),
                     lambda m: m.__setitem__("nodes", {})]
        for k, mutate in enumerate(mutations):
            req = valid_request()
            mutate(req["model"])
            self.assertIn("FP201", self.codes(req), k)

    def test_restraint_and_release_arrays(self):
        for mutate in (lambda m: m["supports"][0].__setitem__("restraints", [True] * 5),
                       lambda m: m["supports"][0].__setitem__("restraints", [1, 1, 1, 1, 1, 1]),
                       lambda m: m["members"][1].__setitem__("release_j", [False] * 7),
                       lambda m: m["members"][1].__setitem__("release_i", ["no"] * 6)):
            req = valid_request()
            mutate(req["model"])
            self.assertIn("FP207", self.codes(req))

    def test_enumerations(self):
        for mutate in (lambda m: m["loads"][0].__setitem__("kind", "wind"),
                       lambda m: m["loads"][0].__setitem__("direction", "FW"),
                       lambda m: m["loads"][0].__setitem__("system", "polar")):
            req = valid_request()
            mutate(req["model"])
            self.assertIn("FP206", self.codes(req))

    def test_frame_and_units(self):
        req = valid_request()
        req["model"]["frame"] = "PROF_ZUP"
        self.assertIn("FP210", self.codes(req))
        req = valid_request()
        req["model"]["units"]["force"] = "kN"
        self.assertIn("FP210", self.codes(req))

    def test_physical_values_and_members(self):
        for field in ("E", "G"):
            req = valid_request()
            req["model"]["materials"][0][field] = 0.0
            self.assertIn("FP208", self.codes(req), field)
        for field in ("A", "I_strong", "I_weak", "J"):
            req = valid_request()
            req["model"]["sections"][0][field] = -1.0
            self.assertIn("FP208", self.codes(req), field)
        req = valid_request()
        req["model"]["members"][0]["j"] = req["model"]["members"][0]["i"]
        self.assertIn("FP209", self.codes(req))
        req = valid_request()
        req["model"]["nodes"][1]["xyz"] = list(req["model"]["nodes"][0]["xyz"])     # zero length
        self.assertIn("FP209", self.codes(req))

    def test_response_fields(self):
        resp = fsp.build_response("r", "OK", results={})
        resp["status"] = "DONE"
        self.assertIn("FP301", {d.code for d in fsp.validate_response(resp)})
        resp = fsp.build_response("r", "OK", results={})
        resp["results"] = {"stiffness": {}}
        self.assertIn("FP302", {d.code for d in fsp.validate_response(resp)})
        resp = fsp.build_response("r", "OK", results={})
        resp["results"] = None
        self.assertIn("FP302", {d.code for d in fsp.validate_response(resp)})
        resp = fsp.build_response("r", "REJECTED", diagnostics=[fsp.Diagnostic("A1", "", "x")])
        resp["diagnostics"] = []
        self.assertIn("FP303", {d.code for d in fsp.validate_response(resp)})
        resp = fsp.build_response("r", "REJECTED", diagnostics=[fsp.Diagnostic("A1", "", "x")])
        resp["diagnostics"] = [{"code": 1}]
        self.assertIn("FP303", {d.code for d in fsp.validate_response(resp)})
        text = fsp.encode_response(fsp.build_response("r", "OK", results={}))
        with self.assertRaises(fsp.ProtocolError) as cm:
            fsp.decode_response(text, expected_request_id="other")
        self.assertIn("FP107", codes_of(cm.exception))


# ---------------------------------------------------------------- protocol: references
class References(unittest.TestCase):
    def codes(self, req):
        return {d.code for d in fsp.validate_request(req)}

    def test_node_and_member_references(self):
        for mutate in (lambda m: m["members"][0].__setitem__("i", 99),
                       lambda m: m["supports"][0].__setitem__("node", 99),
                       lambda m: m["loads"][0].__setitem__("target", 99),
                       lambda m: m["loads"][0].__setitem__("case", "LC9")):
            req = valid_request()
            mutate(req["model"])
            self.assertIn("FP205", self.codes(req))

    def test_member_load_target_must_be_a_member(self):
        req = fsp.build_request(fsm.to_protocol(fsm.from_benchmark(bl.get("BM01"))), "r")
        req["model"]["loads"][0]["target"] = 99
        self.assertIn("FP205", self.codes(req))

    def test_material_and_section_references(self):
        for field in ("material", "section"):
            req = valid_request()
            req["model"]["members"][0][field] = "NOPE"
            self.assertIn("FP205", self.codes(req), field)

    def test_duplicates(self):
        for key in ("nodes", "members", "materials", "sections", "load_cases", "loads", "supports"):
            req = valid_request()
            req["model"][key].append(copy.deepcopy(req["model"][key][0]))
            self.assertIn("FP204", self.codes(req), key)

    def test_point_load_position(self):
        sm = fsm.from_definitions("fixture", *fixture_definitions())
        req = fsp.build_request(fsm.to_protocol(sm), "r")
        pt = [l for l in req["model"]["loads"] if l["kind"] == "member_point"][0]
        pt["position"] = 99.0
        self.assertIn("FP208", self.codes(req))
        pt["position"] = None
        self.assertIn("FP201", self.codes(req))


# ---------------------------------------------------------------- model conversion
class Conversion(unittest.TestCase):
    def test_definitions_convert_to_si(self):
        sm = fsm.from_definitions("fixture", *fixture_definitions())
        self.assertEqual(sm.frame, "REV03_YUP")
        mat = sm.materials[0]
        self.assertEqual((mat.E, mat.G, mat.density), (200e9, 77e9, None))     # density stays unknown
        sec = sm.sections[0]
        self.assertTrue(math.isclose(sec.A, 0.01, rel_tol=1e-15))
        self.assertEqual(sm.members[1].beta, math.pi / 2)
        self.assertEqual(sm.members[1].release_j, (False,) * 5 + (True,))
        self.assertEqual(sm.supports[1].restraints, (False, True, True, True, True, False))
        loads = {l.id: l for l in sm.loads}
        self.assertEqual((loads["L1"].value, loads["L1"].direction, loads["L1"].kind), (-10000.0, "FY", "nodal"))
        self.assertEqual(loads["L2"].value, -2000.0)
        self.assertEqual((loads["L3"].position, loads["L3"].system), (1.5, "local"))
        self.assertEqual(fsp.validate_request(fsp.build_request(fsm.to_protocol(sm), "r")), ())

    def test_unknown_values_are_rejected_not_defaulted(self):
        model, nodes, members = fixture_definitions()
        cases = [
            (replace(model, materials=(replace(model.materials[0], E=am.UNKNOWN_VALUE),)), "FM301"),
            (replace(model, sections=(replace(model.sections[0], J=am.UNKNOWN_VALUE),)), "FM302"),
            (replace(model, members=(replace(model.members[0], beta=am.UNKNOWN_VALUE),) + model.members[1:]), "FM303"),
            (replace(model, members=(replace(model.members[0], release_i=(C, C, C, U, C, C)),) + model.members[1:]), "FM304"),
            (replace(model, supports=(replace(model.supports[0], restraints=(R, R, R, U, R, R)),) + model.supports[1:]), "FM305"),
        ]
        for m, code in cases:
            with self.assertRaises(fsm.ConversionError) as cm:
                fsm.from_definitions("x", m, nodes, members)
            self.assertIn(code, codes_of(cm.exception))

    def test_incomplete_and_unsupported_definitions(self):
        model, nodes, members = fixture_definitions()
        with self.assertRaises(fsm.ConversionError) as cm:
            fsm.from_definitions("x", replace(model, members=model.members[:1]), nodes, members)
        self.assertIn("FM205", codes_of(cm.exception))
        sw = am.Load("SW", "LC1", am.SELF_WEIGHT, "Y", sv(1, "1"))
        m2 = replace(model, materials=(replace(model.materials[0], density=sv(7850, "kg/m3")),),
                     loads=model.loads + (sw,))
        with self.assertRaises(fsm.ConversionError) as cm:
            fsm.from_definitions("x", m2, nodes, members)
        self.assertIn("FM306", codes_of(cm.exception))
        with self.assertRaises(fsm.ConversionError) as cm:
            fsm.from_definitions("x", replace(model, loads=(replace(model.loads[0], value=am.UNKNOWN_VALUE),)),
                                 nodes, members)
        self.assertIn("FM307", codes_of(cm.exception))
        with self.assertRaises(fsm.ConversionError) as cm:
            fsm.from_definitions("x", replace(model, supports=()), nodes, members)
        self.assertIn("FM100", codes_of(cm.exception))                     # schema INCOMPLETE (AM607)

    def test_invalid_geometry(self):
        model, nodes, members = fixture_definitions()
        for nds, mbs, code in (
                (nodes, ((1, 1, 2), (2, 2, 9)), "FM203"),
                (((1, (0.0, 0.0, 0.0)), (2, (0.0, 0.0, 0.0)), (3, (4.0, 3.0, 0.0))), members, "FM204"),
                (nodes + ((1, (9.0, 9.0, 9.0)),), members, "FM202"),
                (((1, (0.0, math.nan, 0.0)),) + nodes[1:], members, "FM201"),
                (nodes, members + ((3, 1, 3),), "FM205")):
            with self.assertRaises(fsm.ConversionError) as cm:
                fsm.from_definitions("x", model, nds, mbs)
            self.assertIn(code, codes_of(cm.exception), code)
        extra = replace(model, members=model.members + (replace(model.members[0], member_id=7),))
        with self.assertRaises(fsm.ConversionError) as cm:
            fsm.from_definitions("x", extra, nodes, members)
        self.assertIn("FM206", codes_of(cm.exception))

    def test_invalid_material_and_section_references(self):
        model, nodes, members = fixture_definitions()
        for kw in ({"material": "NOPE"}, {"section": "NOPE"}):
            bad = replace(model, members=(replace(model.members[0], **kw),) + model.members[1:])
            with self.assertRaises(fsm.ConversionError) as cm:
                fsm.from_definitions("x", bad, nodes, members)
            self.assertTrue({"FM207", "FM100"} <= codes_of(cm.exception), kw)

    def test_point_load_outside_member(self):
        model, nodes, members = fixture_definitions()
        loads = tuple(replace(l, position=sv(9, "m")) if l.id == "L3" else l for l in model.loads)
        with self.assertRaises(fsm.ConversionError) as cm:
            fsm.from_definitions("x", replace(model, loads=loads), nodes, members)
        self.assertTrue({"FM308", "FM100"} & codes_of(cm.exception))

    def test_frame_must_be_yup(self):
        with self.assertRaises(fsm.ConversionError) as cm:
            fsm.from_benchmark(replace(bl.get("BM01"), frame="PROF_ZUP"))
        self.assertIn("FM102", codes_of(cm.exception))


class BenchmarkConversion(unittest.TestCase):
    EXPECT = {"BM01": (2, 1, 2, 1), "BM02": (2, 1, 2, 1), "BM03": (3, 3, 3, 1), "BM04": (5, 4, 5, 1),
              "BM05": (2, 1, 1, 1), "BM06": (3, 2, 3, 2), "BM07": (2, 1, 2, 1)}

    def test_all_seven_convert(self):
        for b in bl.all_benchmarks():
            sm = fsm.from_benchmark(b)
            self.assertEqual((len(sm.nodes), len(sm.members), len(sm.supports), len(sm.loads)),
                             self.EXPECT[b.id], b.id)
            self.assertEqual(sm.name, b.id)
            self.assertEqual(sm.frame, "REV03_YUP")
            self.assertTrue(all(m.density is None for m in sm.materials), b.id)    # unknown kept unknown
            self.assertEqual(fsp.validate_request(fsp.build_request(fsm.to_protocol(sm), b.id)), ())

    def test_converted_values_follow_the_records(self):
        b1 = fsm.from_benchmark(bl.get("BM01"))
        self.assertEqual((b1.materials[0].E, b1.sections[0].I_strong), (200e9, 8.0e-6))
        self.assertEqual((b1.loads[0].kind, b1.loads[0].direction, b1.loads[0].value, b1.loads[0].system),
                         ("member_uniform", "Y", -10000.0, "global"))
        self.assertEqual(b1.nodes[1].xyz, (6.0, 0.0, 0.0))
        b3 = fsm.from_benchmark(bl.get("BM03"))
        self.assertEqual(b3.members[0].release_i, (False, False, False, True, True, True))
        self.assertEqual(b3.members[0].release_j, (False, False, False, False, True, True))
        self.assertEqual({s.node: s.restraints for s in b3.supports}[3], (False, False, True, True, True, True))
        b4 = fsm.from_benchmark(bl.get("BM04"))
        self.assertEqual(b4.members[3].beta, math.pi / 2)
        self.assertEqual(b4.members[1].release_j, (False,) * 5 + (True,))
        b5 = fsm.from_benchmark(bl.get("BM05"))
        self.assertEqual((b5.sections[0].I_weak, b5.loads[0].direction), (5.0e-6, "FX"))
        self.assertEqual(b5.supports[0].restraints, (True,) * 6)

    def test_only_valid_benchmarks_convert(self):
        bad_ideal = replace(bl.get("BM01"), modelling_restraints=())             # INCONSISTENT
        bad_ref = replace(bl.get("BM01"), expected=tuple(replace(r, value=1.0) if r.id == "B01_UY_MID" else r
                                                         for r in bl.get("BM01").expected))   # BROKEN
        bad_status = replace(bl.get("BM01"), id="bench-1")                        # INVALID
        for b in (bad_ideal, bad_ref, bad_status):
            with self.assertRaises(fsm.ConversionError) as cm:
                fsm.from_benchmark(b)
            self.assertIn("FM101", codes_of(cm.exception))

    def test_no_structural_results_are_produced(self):
        sm = fsm.from_benchmark(bl.get("BM01"))
        self.assertFalse(any(hasattr(sm, a) for a in ("displacements", "reactions", "stiffness", "results")))


# ---------------------------------------------------------------- source records untouched
class SourceUntouched(unittest.TestCase):
    def test_benchmarks_and_register_unchanged_by_conversion(self):
        before = bl.all_benchmarks()
        register = copy.deepcopy(bl.APPROVED_REFERENCES)
        for b in before:
            fsm.to_protocol(fsm.from_benchmark(b))
        self.assertEqual(bl.all_benchmarks(), before)
        self.assertEqual(bl.APPROVED_REFERENCES, register)
        from test_workbench_phase43d import REGISTER_SHA256, sha
        self.assertEqual(sha(bl.APPROVED_REFERENCES), REGISTER_SHA256)

    def test_schema_and_library_files_unchanged(self):
        h = lambda p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()
        self.assertEqual(h("workbench_analysis_model.py"),
                         "49399ab7ec03f40457df834d6d27a039bdbf456541504d8bf44952948ea8a4b9")
        self.assertEqual(h("workbench_benchmark_library.py"),
                         "c2e05b5c570f666d553b40ccfb2d7391ff8377387b4a41fe81025e5a0350e0c3")

    def test_solver_models_are_immutable(self):
        sm = fsm.from_benchmark(bl.get("BM01"))
        with self.assertRaises(Exception):
            sm.name = "x"
        with self.assertRaises(Exception):
            sm.nodes[0].xyz = (1.0, 1.0, 1.0)


# ---------------------------------------------------------------- isolation and scope
class Isolation(unittest.TestCase):
    @staticmethod
    def imports(path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        out = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                out |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                out.add((n.module or "").split(".")[0])
        return out, tree

    def test_protocol_uses_standard_library_only(self):
        imported, _ = self.imports(PROTOCOL_FILE)
        self.assertLessEqual(imported, {"__future__", "json", "math", "dataclasses", "typing"})

    def test_model_imports(self):
        imported, _ = self.imports(MODEL_FILE)
        self.assertLessEqual(imported, {"__future__", "math", "dataclasses", "typing", "workbench_analysis_model",
                                        "workbench_benchmark_library", "frame_solver_protocol"})

    def test_no_structural_calculation_code(self):
        for path in (PROTOCOL_FILE, MODEL_FILE):
            _, tree = self.imports(path)
            names = {n.name.lower() for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
            for word in ("stiff", "assembl", "solve", "reaction", "transform", "displacement"):
                self.assertFalse([n for n in names if word in n], (path.name, word))
            text = path.read_text(encoding="utf-8")
            for forbidden in ("rev2_kernel", "prof_kernel", "frame_adapter", "frame3d_analysis", "cube_6m_Rev2",
                              "numpy", "eval(", "exec(", "subprocess"):
                self.assertNotIn(forbidden, text, (path.name, forbidden))

    def test_clean_process_conversion_loads_no_numpy_or_solver(self):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '.')\n"
                "import frame_solver_protocol as fsp, frame_solver_model as fsm, workbench_benchmark_library as bl\n"
                "n = 0\n"
                "for b in bl.all_benchmarks():\n"
                "    fsp.decode_request(fsp.encode_request(fsp.build_request(fsm.to_protocol(fsm.from_benchmark(b)), b.id)))\n"
                "    n += 1\n"
                f"bad = sorted(m for m in {SOLVER_MODULES!r} + ('numpy', 'PyQt6', 'scipy', 'rev2_kernel', "
                "'prof_kernel', 'prof_kernel_b', 'frame_adapter') if m in sys.modules)\n"
                "print(n, bad)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True,
                             timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "7 []")

    def test_every_diagnostic_code_has_a_test(self):
        here = Path(__file__).read_text(encoding="utf-8")
        for path, prefix in ((PROTOCOL_FILE, "FP"), (MODEL_FILE, "FM")):
            codes = set(re.findall(rf'"({prefix}\d{{3}})"', path.read_text(encoding="utf-8")))
            self.assertTrue(codes, path.name)
            self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [], path.name)


class ZZProtected(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = snapshot()
        cls.mods = {m for m in SOLVER_MODULES if m in sys.modules}

    def test_zz_no_protected_writes_and_no_new_solver_modules(self):
        self.assertEqual(snapshot(), self.snap)
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
