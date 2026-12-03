"""Analysis results files in the workbench (2026-11-06).

Synthetic files are produced by the real command-line runner, run as a SUBPROCESS so
this test process never imports the solver.  Bridge-kind files are TEST FIXTURES built
here (arbitrary displacements, one balanced load / reaction pair on the loaded bridge
coordinates): they exercise the checks and the display, and are not an engineering
analysis.  Nothing is written outside a temporary folder.
"""
from __future__ import annotations

import ast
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

sys.dont_write_bytecode = True

DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_core as core  # noqa: E402
import workbench_geometry_digest as gd  # noqa: E402
import workbench_results_file as wrf  # noqa: E402

DESK = Path(r"C:\Users\Maria Arianna\Desktop")
PROTECTED = [DESK / n for n in ("rev03", "rev03_BACKUP_2026-10-25_1200", "rev03_bridge_importer_dev",
                                "rev03_solver_adapter_dev", "rev03_verification",
                                "Structural_Project_References")]
SYN = DEV / "benchmarks" / "synthetic"
_TMP = None
FILES = {}
DATA = None


def snapshot():
    out = {}
    for root in PROTECTED:
        for p in root.rglob("*"):
            if p.is_file() and "hook_sessions" not in p.parts:
                out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    for pat in ("*.py", "benchmarks/synthetic/*.json"):
        for p in DEV.glob(pat):
            out[str(p)] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _run(name, case, out, extra=()):
    cmd = [sys.executable, "-B", str(DEV / "workbench_analysis_runner.py"),
           str(SYN / f"{name}.definitions.json"), "--geometry", str(SYN / f"{name}.geometry.json"),
           "--case", case, "--out", str(out), *extra]
    subprocess.run(cmd, cwd=str(DEV), capture_output=True, text=True, timeout=120)
    return out


def setUpModule():
    global _TMP, DATA
    _TMP = tempfile.TemporaryDirectory()
    t = Path(_TMP.name)
    FILES["bm02"] = _run("bm02_cantilever", "LC1", t / "bm02.json")
    FILES["sw"] = _run("self_weight", "SW", t / "sw.json",
                       ("--gravity", "9.81", "--gravity-unit", "m/s2", "--gravity-source", "test g"))
    FILES["rejected"] = _run("bm02_cantilever", "NO_SUCH_CASE", t / "rejected.json")
    DATA = core.load_bridge()


def tearDownModule():
    _TMP.cleanup()


def tmp(name) -> Path:
    return Path(_TMP.name) / name


def write(doc, name) -> Path:
    p = tmp(name)
    p.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    return p


def load_doc(key) -> dict:
    return json.loads(FILES[key].read_text(encoding="utf-8"))


def geo(name) -> wrf.LoadedGeometry:
    return wrf.LoadedGeometry.from_geometry_file(SYN / f"{name}.geometry.json")


def bridge_geo(node_rows=None, member_rows=None) -> wrf.LoadedGeometry:
    return wrf.LoadedGeometry.bridge(node_rows or DATA.node_rows, member_rows or DATA.member_rows,
                                     core.BRIDGE_DIR.name)


# ---------------------------------------------------------------- bridge-kind fixture
def _to_solver6(v):
    return [v[0], v[2], -v[1], v[3], v[5], -v[4]]


def _z(v):
    return [float(c) + 0.0 for c in v]


def bridge_fixture(load_node=None, support=None, diagnostics=()):
    """TEST FIXTURE (not an analysis): every bridge node, arbitrary small displacements,
    1 kN down at one node balanced by a reaction force and moment at a support node."""
    nodes = {n: (r["x"], r["y"], r["z"]) for n, r in DATA.node_rows.items()}
    ids = sorted(nodes)
    support = support or DATA.supports[0]
    load_node = load_node or next(n for n in ids if n not in DATA.supports and n > 100)
    disp = {}
    for k, n in enumerate(ids):
        disp[n] = [0.0] * 6 if n in DATA.supports else \
            _z([k * 1e-6, -k * 2e-6, -k * 3e-6, k * 1e-7, 0.0, -k * 1e-7])
    F = [0.0, 0.0, -1000.0]
    pa, pb = nodes[load_node], nodes[support]
    d = [pb[i] - pa[i] for i in range(3)]
    M = [d[1] * F[2] - d[2] * F[1], d[2] * F[0] - d[0] * F[2], d[0] * F[1] - d[1] * F[0]]
    reac = {n: [0.0] * 6 for n in ids}
    reac[support] = _z([-F[0], -F[1], -F[2]] + M)
    appl = {load_node: _z(F + [0.0, 0.0, 0.0])}
    a_tot, _ = wrf._totals(nodes, {n: tuple(v) for n, v in appl.items()})
    r_tot, _ = wrf._totals(nodes, {n: tuple(v) for n, v in reac.items()})
    mag = {n: math.sqrt(math.fsum(c * c for c in v[:3])) for n, v in disp.items()}
    mx = max(mag, key=lambda n: (mag[n], -n))
    return {
        "format": "bridge-analysis-results/2", "status": "ACCEPTED", "accepted": True,
        "disclaimer": "TEST FIXTURE — not an analysis.",
        "inputs": {"definitions": "fixture.definitions.json", "definitions_sha256": "0" * 64,
                   "geometry": f"bridge source {core.BRIDGE_DIR.name}", "geometry_sha256": None,
                   "geometry_digest": gd.from_rows(DATA.node_rows, DATA.member_rows),
                   "case": "LC-FIXTURE", "model_name": "fixture", "gravity": None,
                   "assumptions_in_definitions": []},
        "frames": {"results": "BRIDGE_ZUP", "solver": "REV03_YUP", "conversion": "see runner"},
        "units": {"translation": "m", "rotation": "rad", "force": "N", "moment": "N*m", "length": "m"},
        "displacement_order": ["UX", "UY", "UZ", "RX", "RY", "RZ"],
        "force_order": ["FX", "FY", "FZ", "MX", "MY", "MZ"],
        "diagnostics": list(diagnostics), "self_weight": [],
        "results": {
            "solver_status": "VERIFIED",
            "displacements": {str(n): disp[n] for n in ids},
            "reactions": {str(n): reac[n] for n in ids},
            "applied_loads": {str(n): v for n, v in appl.items()},
            "max_translation": {"node": mx, "value_m": mag[mx]},
            "equilibrium": {"solver_force_residual": 0.0, "solver_moment_residual": 0.0,
                            "bridge_force_residual": 0.0, "bridge_moment_residual": 0.0,
                            "tolerance": 1e-9, "applied_total_about_origin": a_tot,
                            "reaction_total_about_origin": r_tot},
            "solution": {"rcond": 0.01, "residual": 0.0, "free_dofs": 6 * len(ids) - 24,
                         "restrained_dofs": 24},
            "solver_frame": {"displacements": {str(n): _to_solver6(disp[n]) for n in ids},
                             "reactions": {str(n): _to_solver6(reac[n]) for n in ids}}}}


WARN_DIAG = {"stage": "validation", "code": "AM504", "severity": "WARNING",
             "location": "member 1", "message": "fixture warning"}


# ================================================================= checker (no Qt)
class Accepted(unittest.TestCase):
    def test_runner_files_exist_and_are_accepted_by_the_runner(self):
        self.assertEqual(load_doc("bm02")["status"], "ACCEPTED")
        self.assertEqual(load_doc("sw")["status"], "ACCEPTED")
        self.assertEqual(load_doc("rejected")["status"], "REJECTED")

    def test_synthetic_file_accepted_against_its_own_geometry(self):
        fr = wrf.load_file(FILES["bm02"], geo("bm02_cantilever"))
        self.assertTrue(fr.accepted, fr.reasons)
        self.assertEqual(fr.kind, wrf.KIND_SYNTHETIC)
        self.assertTrue(fr.is_synthetic)
        self.assertEqual(fr.case_id, "LC1")
        self.assertEqual(fr.status, "ACCEPTED")
        doc = load_doc("bm02")
        for k, v in doc["results"]["displacements"].items():
            self.assertEqual(fr.values[int(k)], tuple(v))               # values unchanged
        self.assertEqual(fr.displacement.max_node, 2)
        self.assertAlmostEqual(fr.displacement.max_u, 0.05625, places=12)
        self.assertEqual(fr.sha256, hashlib.sha256(FILES["bm02"].read_bytes()).hexdigest())
        self.assertFalse(fr.displacement.is_demo)

    def test_self_weight_file_with_gravity_and_self_weight_entry(self):
        fr = wrf.load_file(FILES["sw"], geo("self_weight"))
        self.assertTrue(fr.accepted, fr.reasons)
        self.assertEqual(fr.gravity["value"], 9.81)
        self.assertEqual(len(fr.self_weight), 1)

    def test_bridge_fixture_accepted(self):
        fr = wrf.evaluate(bridge_fixture(), bridge_geo(), "x.json", "0" * 64)
        self.assertTrue(fr.accepted, fr.reasons)
        self.assertEqual(fr.kind, wrf.KIND_BRIDGE)
        self.assertFalse(fr.is_synthetic)
        self.assertEqual(len(fr.values), 319)
        self.assertNotIn("SYNTHETIC", wrf.summary_text(fr))
        self.assertIn("LC-FIXTURE", wrf.summary_text(fr))
        self.assertIn("ACCEPTED", wrf.summary_text(fr))
        self.assertIn("|U|max", wrf.summary_text(fr))

    def test_warning_diagnostics_kept(self):
        fr = wrf.evaluate(bridge_fixture(diagnostics=[WARN_DIAG]), bridge_geo())
        self.assertTrue(fr.accepted, fr.reasons)
        self.assertEqual(wrf.diagnostics_lines(fr), ["WARNING AM504 [validation] member 1: fixture warning"])
        self.assertIn("1 warning", wrf.state_text(fr))


class Rejected(unittest.TestCase):
    def check(self, doc, *fragments, geometry=None):
        fr = wrf.evaluate(doc, geometry or bridge_geo())
        self.assertFalse(fr.accepted)
        self.assertIsNone(fr.displacement)
        self.assertEqual(fr.values, {})
        text = " | ".join(fr.reasons)
        for f in fragments:
            self.assertIn(f, text)
        return fr

    def test_rejected_status_file(self):
        fr = wrf.load_file(FILES["rejected"], geo("bm02_cantilever"))
        self.assertFalse(fr.accepted)
        self.assertEqual(fr.status, "REJECTED")
        self.assertIn("status is REJECTED", fr.reasons[0])
        self.assertIn("RN201", fr.reasons[0])                           # the file's own reason
        self.assertEqual(fr.kind, wrf.KIND_SYNTHETIC)                    # still identified

    def test_error_status(self):
        doc = bridge_fixture()
        doc.update(status="ERROR", accepted=False, results=None,
                   diagnostics=[{"stage": "solve", "code": "RN901", "severity": "ERROR",
                                 "location": "solver", "message": "unexpected"}])
        self.check(doc, "status is ERROR", "RN901")

    def test_rejected_even_if_results_present(self):
        doc = bridge_fixture()
        doc.update(status="REJECTED", accepted=False)
        self.check(doc, "status is REJECTED")

    def test_status_and_accepted_must_agree(self):
        doc = bridge_fixture()
        doc["accepted"] = False
        self.check(doc, "inconsistent")
        doc = bridge_fixture()
        doc["accepted"] = "true"
        self.check(doc, "inconsistent")
        doc = bridge_fixture()
        doc.update(status="REJECTED", accepted=True)
        self.check(doc, "inconsistent")
        doc = bridge_fixture()
        doc["status"] = "OK"
        self.check(doc, "unknown status")

    def test_accepted_file_with_error_diagnostic(self):
        d = dict(WARN_DIAG, severity="ERROR")
        self.check(bridge_fixture(diagnostics=[d]), "must not contain ERROR")

    def test_bad_diagnostics_shape(self):
        doc = bridge_fixture()
        doc["diagnostics"] = [{"code": "X"}]
        self.check(doc, "diagnostics must be")

    def test_malformed_json_and_unreadable_files(self):
        g = bridge_geo()
        for name, raw, frag in (("bad.json", b'{"format": ', "malformed JSON"),
                                ("empty.json", b"", "malformed JSON"),
                                ("nan.json", b'{"a": NaN}', "non-finite"),
                                ("inf.json", b'{"a": Infinity}', "non-finite"),
                                ("dup.json", b'{"a": 1, "a": 2}', "duplicate key"),
                                ("latin1.json", '{"a": "\u00e9"}'.encode("latin-1"), "not UTF-8"),
                                ("list.json", b"[]", "not a JSON object")):
            p = tmp(name)
            p.write_bytes(raw)
            fr = wrf.load_file(p, g)
            self.assertFalse(fr.accepted, name)
            self.assertIn(frag, " ".join(fr.reasons), name)
        fr = wrf.load_file(tmp("does_not_exist.json"), g)
        self.assertIn("cannot read", fr.reasons[0])

    def test_wrong_protocol_version(self):
        for v in ("bridge-analysis-results/3", "frame-solver/1", None):
            doc = bridge_fixture()
            doc["format"] = v
            self.check(doc, "unsupported format/version")
        doc = bridge_fixture()
        del doc["format"]
        self.check(doc, "unsupported format/version")

    def test_unknown_or_missing_top_level_fields(self):
        doc = bridge_fixture()
        doc["extra"] = 1
        self.check(doc, "unsupported field 'extra'")
        doc = bridge_fixture()
        del doc["units"]
        self.check(doc, "missing field 'units'")
        doc = bridge_fixture()
        doc["results"]["member_forces"] = {}
        self.check(doc, "unsupported field 'member_forces'")

    def test_wrong_coordinate_frame(self):
        doc = bridge_fixture()
        doc["frames"]["results"] = "REV03_YUP"
        self.check(doc, "results frame must be 'BRIDGE_ZUP'")
        doc = bridge_fixture()
        doc["frames"]["solver"] = "OTHER"
        self.check(doc, "solver frame")
        doc = bridge_fixture()
        doc["frames"] = "BRIDGE_ZUP"
        self.check(doc, "results frame")

    def test_unit_incompatibility(self):
        for key, unit in (("translation", "mm"), ("rotation", "deg"), ("force", "kN"),
                          ("moment", "kN*m"), ("length", "ft")):
            doc = bridge_fixture()
            doc["units"][key] = unit
            self.check(doc, "units must be exactly")
        doc = bridge_fixture()
        doc["displacement_order"] = ["UX", "UZ", "UY", "RX", "RY", "RZ"]
        self.check(doc, "displacement_order")
        doc = bridge_fixture()
        doc["force_order"] = ["FX", "FY", "FZ"]
        self.check(doc, "force_order")

    def test_missing_and_extra_node_ids(self):
        doc = bridge_fixture()
        n = sorted(DATA.node_rows)[5]
        del doc["results"]["displacements"][str(n)]
        self.check(doc, "missing from the displacements", str(n))
        doc = bridge_fixture()
        doc["results"]["displacements"]["999999"] = [0.0] * 6
        self.check(doc, "not in the loaded geometry", "999999")
        doc = bridge_fixture()
        doc["results"]["reactions"]["999999"] = [0.0] * 6
        self.check(doc, "reactions for nodes not in the loaded geometry")
        doc = bridge_fixture()
        doc["results"]["displacements"]["01"] = doc["results"]["displacements"].pop("1")
        self.check(doc, "node keys must be whole numbers")

    def test_non_finite_and_unsupported_values(self):
        n = str(sorted(DATA.node_rows)[10])
        for bad in (float("nan"), float("inf"), "0.001", True, None):
            doc = bridge_fixture()
            doc["results"]["displacements"][n][2] = bad
            fr = wrf.evaluate(doc, bridge_geo())
            self.assertFalse(fr.accepted, bad)
            self.assertIn("6 finite numbers", " ".join(fr.reasons))
        doc = bridge_fixture()
        doc["results"]["displacements"][n] = [0.0] * 5
        self.check(doc, "6 finite numbers")
        p = tmp("huge.json")                                            # 1e999 parses as inf
        text = json.dumps(bridge_fixture())
        key = f'"{n}": ['
        k = text.index(key) + len(key)
        p.write_text(text[:k] + "1e999" + text[text.index(",", k):], encoding="utf-8")
        fr = wrf.load_file(p, bridge_geo())
        self.assertFalse(fr.accepted)
        self.assertIn("6 finite numbers", " ".join(fr.reasons))
        doc = bridge_fixture()
        doc["results"]["equilibrium"]["tolerance"] = float("inf")
        self.check(doc, "tolerance")
        doc = bridge_fixture()
        doc["inputs"]["gravity"] = {"value": float("nan"), "unit": "m/s2", "source": "x", "reference": None}
        self.check(doc, "inputs.gravity")

    def test_solver_status_equilibrium_and_solution(self):
        doc = bridge_fixture()
        doc["results"]["solver_status"] = "UNVERIFIED"
        self.check(doc, "solver_status")
        doc = bridge_fixture()
        doc["results"]["equilibrium"]["bridge_moment_residual"] = 1e-3
        self.check(doc, "not within the tolerance")
        doc = bridge_fixture()
        doc["results"]["solution"]["free_dofs"] += 1
        self.check(doc, "DOF counts")
        doc = bridge_fixture()
        doc["results"]["solution"]["rcond"] = 0.0
        self.check(doc, "rcond")

    def test_solver_frame_copy_must_match(self):
        doc = bridge_fixture()
        n = str(sorted(DATA.node_rows)[20])
        v = doc["results"]["solver_frame"]["displacements"][n]
        v[1], v[2] = v[2], v[1]                                         # unconverted copy
        self.check(doc, "do not convert to the bridge-frame values")

    def test_max_translation_must_match(self):
        doc = bridge_fixture()
        doc["results"]["max_translation"]["value_m"] *= 2
        self.check(doc, "max_translation")
        doc = bridge_fixture()
        doc["results"]["max_translation"]["node"] = sorted(DATA.node_rows)[0]
        self.check(doc, "max_translation")

    def test_geometry_mismatch(self):
        doc = bridge_fixture()
        doc["inputs"]["geometry"] = "bridge source other_bridge"
        self.check(doc, "geometry mismatch")
        rows = copy.deepcopy(DATA.node_rows)                            # same IDs, moved nodes
        for r in rows.values():
            r["x"] += 1.0
        self.check(bridge_fixture(), "geometry mismatch", "coordinates", geometry=bridge_geo(rows))
        doc = load_doc("bm02")                                          # synthetic: SHA must match
        g = geo("bm02_cantilever")
        other = wrf.LoadedGeometry(g.kind, g.nodes, g.source, "f" * 64, g.digest)
        self.check(doc, "geometry mismatch", "SHA-256", geometry=other)
        doc = bridge_fixture()                                          # loads no longer balance
        s = str(DATA.supports[0])
        doc["results"]["reactions"][s][2] *= 2
        doc["results"]["solver_frame"]["reactions"][s][1] *= 2
        nodes = {n: (r["x"], r["y"], r["z"]) for n, r in DATA.node_rows.items()}
        r_tot, _ = wrf._totals(nodes, {int(n): tuple(v) for n, v in doc["results"]["reactions"].items()})
        doc["results"]["equilibrium"]["reaction_total_about_origin"] = r_tot
        self.check(doc, "do not balance")

    def test_unidentifiable_geometry(self):
        doc = bridge_fixture()
        doc["inputs"]["geometry"] = "somewhere"
        self.check(doc, "do not identify")


def v1(doc) -> dict:
    """The same document as a version-1 file (no geometry digest)."""
    doc = copy.deepcopy(doc)
    doc["format"] = "bridge-analysis-results/1"
    del doc["inputs"]["geometry_digest"]
    return doc


class GeometryIdentity(unittest.TestCase):
    """2026-11-06 format 2: the geometry digest must equal the loaded geometry's."""

    def mismatch(self, node_rows=None, member_rows=None):
        fr = wrf.evaluate(bridge_fixture(), bridge_geo(node_rows, member_rows))
        self.assertFalse(fr.accepted)
        self.assertIn("geometry digest differs", fr.reasons[0])
        self.assertIsNone(fr.displacement)
        return fr

    def rows(self):
        return copy.deepcopy(DATA.node_rows), copy.deepcopy(DATA.member_rows)

    def test_runner_files_carry_the_loaded_geometry_digest(self):
        for key, name in (("bm02", "bm02_cantilever"), ("sw", "self_weight"), ("rejected", "bm02_cantilever")):
            doc = load_doc(key)
            self.assertEqual(doc["format"], "bridge-analysis-results/2")
            self.assertEqual(doc["inputs"]["geometry_digest"], geo(name).digest, key)

    def test_moved_unloaded_node_rejected(self):
        doc = bridge_fixture()
        busy = ({int(k) for k in doc["results"]["applied_loads"]}
                | {int(k) for k, v in doc["results"]["reactions"].items() if any(v)})
        nodes, _ = self.rows()
        free = next(n for n in sorted(nodes) if n not in busy)
        nodes[free]["z"] += 50.0
        self.mismatch(node_rows=nodes)                  # passed the totals check before format 2

    def test_changed_coordinate_rejected(self):
        nodes, _ = self.rows()
        n = sorted(nodes)[100]
        nodes[n]["x"] = nodes[n]["x"] + 1e-9
        self.mismatch(node_rows=nodes)

    def test_changed_connectivity_rejected(self):
        _, members = self.rows()
        m = sorted(members)[10]
        members[m]["end"] = next(n for n in sorted(DATA.node_rows)
                                 if n not in (members[m]["start"], members[m]["end"]))
        self.mismatch(member_rows=members)
        _, members = self.rows()                         # reversed direction
        members[m]["start"], members[m]["end"] = members[m]["end"], members[m]["start"]
        self.mismatch(member_rows=members)

    def test_changed_member_id_rejected(self):
        _, members = self.rows()
        m = sorted(members)[5]
        members[max(members) + 1] = members.pop(m)
        self.mismatch(member_rows=members)

    def test_changed_member_group_rejected(self):
        _, members = self.rows()
        m = sorted(members)[5]
        members[m]["group"] = "HANGER" if members[m]["group"] != "HANGER" else "DECK_WEB"
        self.mismatch(member_rows=members)

    def test_digest_from_a_different_frame_rejected(self):
        doc = bridge_fixture()
        doc["inputs"]["geometry_digest"] = gd.from_rows(DATA.node_rows, DATA.member_rows, "REV03_YUP")
        fr = wrf.evaluate(doc, bridge_geo())
        self.assertFalse(fr.accepted)
        self.assertIn("geometry digest differs", fr.reasons[0])

    def test_reordered_rows_still_accepted(self):
        nodes = dict(reversed(list(DATA.node_rows.items())))
        members = dict(reversed(list(DATA.member_rows.items())))
        fr = wrf.evaluate(bridge_fixture(), bridge_geo(nodes, members))
        self.assertTrue(fr.accepted, fr.reasons)

    def test_missing_or_malformed_digest_rejected(self):
        doc = bridge_fixture()
        del doc["inputs"]["geometry_digest"]
        fr = wrf.evaluate(doc, bridge_geo())
        self.assertFalse(fr.accepted)
        self.assertIn("missing field 'geometry_digest'", " ".join(fr.reasons))
        good = bridge_fixture()["inputs"]["geometry_digest"]
        for bad in (None, "", "abc", good.upper(), good[:-1], good + "0", 5, ["x"]):
            doc = bridge_fixture()
            doc["inputs"]["geometry_digest"] = bad
            fr = wrf.evaluate(doc, bridge_geo())
            self.assertFalse(fr.accepted, bad)
            self.assertIn("must be a SHA-256", fr.reasons[0], bad)

    def test_loaded_geometry_without_digest_rejected(self):
        g = bridge_geo()
        fr = wrf.evaluate(bridge_fixture(), wrf.LoadedGeometry(g.kind, g.nodes, g.source))
        self.assertFalse(fr.accepted)
        self.assertIn("no valid digest", fr.reasons[0])

    def test_version_1_rejected_with_regeneration_message(self):
        for doc in (v1(bridge_fixture()), v1(load_doc("bm02"))):
            fr = wrf.evaluate(doc, bridge_geo())
            self.assertFalse(fr.accepted)
            self.assertEqual(len(fr.reasons), 1)
            self.assertIn("bridge-analysis-results/1", fr.reasons[0])
            self.assertIn("no geometry digest", fr.reasons[0])
            self.assertIn("regenerate", fr.reasons[0])
            self.assertIn("workbench_analysis_runner.py", fr.reasons[0])
        fr = wrf.evaluate(v1(load_doc("bm02")), geo("bm02_cantilever"))   # even on its own geometry
        self.assertFalse(fr.accepted)
        doc = v1(bridge_fixture())                         # a v1 file with a digest is still v1
        doc["inputs"]["geometry_digest"] = bridge_fixture()["inputs"]["geometry_digest"]
        self.assertFalse(wrf.evaluate(doc, bridge_geo()).accepted)

    def test_synthetic_digest_and_sha_both_required(self):
        g = geo("bm02_cantilever")
        self.assertTrue(wrf.load_file(FILES["bm02"], g).accepted)
        doc = load_doc("bm02")                             # digest altered, file SHA still matching
        doc["inputs"]["geometry_digest"] = "0" * 64
        fr = wrf.evaluate(doc, g)
        self.assertFalse(fr.accepted)
        self.assertIn("geometry digest differs", fr.reasons[0])
        same_digest_other_sha = wrf.LoadedGeometry(g.kind, g.nodes, g.source, "f" * 64, g.digest)
        fr = wrf.evaluate(load_doc("bm02"), same_digest_other_sha)
        self.assertFalse(fr.accepted)
        self.assertIn("SHA-256", fr.reasons[0])

    def test_synthetic_geometry_file_digest_matches_runner_parse(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import workbench_analysis_runner as w; "
                "import workbench_geometry_digest as gd; g = w.load_geometry_file(sys.argv[2]); "
                "print(gd.compute(g.nodes, g.members, g.groups))")
        out = subprocess.run([sys.executable, "-B", "-c", code, str(DEV), str(SYN / "round_trip.geometry.json")],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(out.stdout.strip(), geo("round_trip").digest, out.stderr)


class SyntheticIdentification(unittest.TestCase):
    def test_synthetic_never_accepted_on_the_bridge(self):
        for key in ("bm02", "sw"):
            fr = wrf.load_file(FILES[key], bridge_geo())
            self.assertFalse(fr.accepted)
            self.assertEqual(fr.kind, wrf.KIND_SYNTHETIC)
            self.assertIn("SYNTHETIC", fr.reasons[0])
            self.assertIn("not a bridge analysis", fr.reasons[0])

    def test_bridge_result_not_accepted_on_a_geometry_file(self):
        fr = wrf.evaluate(bridge_fixture(), geo("bm02_cantilever"))
        self.assertFalse(fr.accepted)
        self.assertIn("bridge-model result", fr.reasons[0])

    def test_labels(self):
        fr = wrf.load_file(FILES["bm02"], geo("bm02_cantilever"))
        for text in (wrf.state_text(fr), wrf.summary_text(fr), wrf.kind_text(fr)):
            self.assertIn("SYNTHETIC BENCHMARK RESULT — NOT A BRIDGE ANALYSIS", text)
        self.assertIn(str(FILES["bm02"]), wrf.source_text(fr))


class Isolation(unittest.TestCase):
    def test_checker_imports_stdlib_and_results_only(self):
        tree = ast.parse((DEV / "workbench_results_file.py").read_text(encoding="utf-8"))
        mods = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertLessEqual(mods, {"__future__", "hashlib", "json", "math", "re", "dataclasses",
                                    "pathlib", "typing", "workbench_results",
                                    "workbench_geometry_digest"})          # stdlib only, tested

    def test_view_imports_no_solver_or_runner(self):
        tree = ast.parse((DEV / "workbench_results_file_view.py").read_text(encoding="utf-8"))
        mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        mods |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse({m for m in mods if m.startswith("frame_solver")
                          or m in ("workbench_analysis_runner", "workbench_synthetic_benchmarks",
                                   "workbench_self_weight")})

    def test_constants_match_the_runner_source(self):
        src = (DEV / "workbench_analysis_runner.py").read_text(encoding="utf-8")
        self.assertIn(f'RESULTS_FORMAT = "{wrf.FORMAT}"', src)
        self.assertIn('DISP_ORDER = ("UX", "UY", "UZ", "RX", "RY", "RZ")', src)
        self.assertIn('FORCE_ORDER = ("FX", "FY", "FZ", "MX", "MY", "MZ")', src)
        self.assertIn('"units": {"translation": "m", "rotation": "rad", "force": "N", '
                      '"moment": "N*m", "length": "m"}', src)
        self.assertIn('f"bridge source {wc.BRIDGE_DIR.name}"', src)
        self.assertEqual(load_doc("bm02")["units"], wrf.UNITS)


# ================================================================= window
class WindowResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = snapshot()
        cls.mods_before = {m for m in sys.modules if m.startswith("frame_solver")
                           or m in ("workbench_analysis_runner", "workbench_self_weight")}
        from PyQt6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        import bridge_workbench as bw
        import workbench_results as wr
        import workbench_tables as wt
        cls.bw, cls.wr, cls.wt = bw, wr, wt
        cls.w = bw.BridgeWorkbench()
        cls.w.resize(1500, 850)
        cls.ids = sorted(cls.w.data.node_rows)
        cls.good = write(bridge_fixture(diagnostics=[WARN_DIAG]), "bridge_ok.json")

    @classmethod
    def tearDownClass(cls):
        cls.w.close()

    def setUp(self):
        self.w.clear_displacement_results()
        self.w.select(None)

    def heads(self):
        t = self.w.disp_table
        return [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())]

    def test_command_present(self):
        b = self.w.ribbon.buttons
        for k in ("Results/Load Analysis Results", "Results/Clear Analysis Results"):
            self.assertTrue(b[k].isEnabled(), k)
            self.assertTrue(b[k].property("available"), k)

    def test_valid_file_displayed(self):
        w = self.w
        fr = w.load_analysis_results(self.good)
        self.assertTrue(fr.accepted, fr.reasons)
        p = w.results_panel
        self.assertIs(w.file_result, fr)
        self.assertIsNone(w.disp_result)
        self.assertFalse(w.results_dock.isHidden())
        self.assertEqual(w.results_dock.windowTitle(), "RESULTS — ANALYSIS FILE")
        self.assertEqual(w.disp_table.rowCount(), 319)
        self.assertEqual(self.heads(), list(wrf.COLUMNS))
        s = p.summary.text()
        for frag in ("LC-FIXTURE", "ACCEPTED", "|U|max", "1 warning", "bridge frame BRIDGE_ZUP"):
            self.assertIn(frag, s)
        self.assertNotIn("SYNTHETIC", s)
        self.assertNotIn("DEMO", s)
        self.assertTrue(p.kind_banner.isHidden())
        self.assertTrue(p.demo_banner.isHidden())
        self.assertIn(str(self.good), p.source_label.text())
        self.assertFalse(p.source_label.isHidden())
        self.assertIn("AM504", p.diag_label.text())
        diag = [w.diagnostics.item(i).text() for i in range(w.diagnostics.count())]
        self.assertTrue(any("AM504" in d for d in diag))
        self.assertTrue(any(str(self.good) in d for d in diag))
        self.assertTrue(w.ribbon.buttons["Results/Displacements"].isEnabled())
        # values shown are the file's values (mm), node by node
        t = w.disp_table
        n = self.ids[50]
        row = t.row(w._disp_items[n])
        v = fr.values[n]
        self.assertEqual(t.item(row, 3).text(), self.wr.fmt_mm(v[2]))
        self.assertEqual(t.item(row, 3).data(self.wt.SORT_ROLE), v[2])
        # unchanged elsewhere
        self.assertEqual(w.windowTitle(), self.bw.APP_TITLE)
        self.assertFalse(w.workflow.buttons["Results"].isEnabled())
        for k in ("Results/Deformed Shape", "Results/Reactions", "Analysis/Solve"):
            self.assertFalse(w.ribbon.buttons[k].isEnabled(), k)

    def test_rejected_files_show_nothing_and_clear_previous(self):
        w = self.w
        w.load_analysis_results(self.good)
        for path in (FILES["rejected"], FILES["bm02"], write({"format": "x"}, "fmt.json")):
            fr = w.load_analysis_results(path)
            self.assertFalse(fr.accepted)
            self.assertIsNone(w.file_result)
            self.assertEqual(w.disp_table.rowCount(), 0)
            self.assertTrue(w.results_dock.isHidden())
            self.assertFalse(w.ribbon.buttons["Results/Displacements"].isEnabled())
            diag = [w.diagnostics.item(i).text() for i in range(w.diagnostics.count())]
            self.assertTrue(any("not shown" in d for d in diag))
        diag = " ".join(w.diagnostics.item(i).text() for i in range(w.diagnostics.count()))
        self.assertIn("unsupported format/version", diag)                 # only the last file's rows
        self.assertNotIn("status is REJECTED", diag)
        w.select(("node", self.ids[3]))
        self.assertNotIn("DISPLACEMENT", w.props.toPlainText())

    def test_synthetic_file_rejected_with_identification(self):
        fr = self.w.load_analysis_results(FILES["bm02"])
        self.assertFalse(fr.accepted)
        self.assertTrue(fr.is_synthetic)
        diag = [self.w.diagnostics.item(i).text() for i in range(self.w.diagnostics.count())]
        self.assertTrue(any("SYNTHETIC" in d and "not a bridge analysis" in d for d in diag), diag)

    def test_version_1_file_rejected_in_window(self):
        w = self.w
        p = write(v1(bridge_fixture()), "v1.json")
        from PyQt6.QtWidgets import QFileDialog
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(str(p), "")), \
                mock.patch.object(w, "_notify") as note:
            fr = w.load_analysis_results_dialog()
        self.assertFalse(fr.accepted)
        self.assertIsNone(w.file_result)
        self.assertEqual(w.disp_table.rowCount(), 0)
        self.assertIn("regenerate", note.call_args.args[1])
        diag = " ".join(w.diagnostics.item(i).text() for i in range(w.diagnostics.count()))
        self.assertIn("regenerate", diag)

    def test_window_geometry_has_the_bridge_digest(self):
        g = self.w._loaded_geometry()
        self.assertEqual(g.digest, gd.from_rows(self.w.data.node_rows, self.w.data.member_rows))

    def test_dialog_cancel_and_rejection_message(self):
        w = self.w
        from PyQt6.QtWidgets import QFileDialog
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            self.assertIsNone(w.load_analysis_results_dialog())
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(str(FILES["rejected"]), "")), \
                mock.patch.object(w, "_notify") as note:
            fr = w.load_analysis_results_dialog()
        self.assertFalse(fr.accepted)
        self.assertIn("status is REJECTED", note.call_args.args[1])
        self.assertIn("SYNTHETIC", note.call_args.args[1])
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.good), "")), \
                mock.patch.object(w, "_notify") as note:
            fr = w.load_analysis_results_dialog()
        self.assertTrue(fr.accepted)
        note.assert_not_called()

    def test_clear_results(self):
        w = self.w
        n_diag = w.diagnostics.count()
        w.select(("node", self.ids[7]))
        w.load_analysis_results(self.good)
        self.assertGreater(w.diagnostics.count(), n_diag)
        w.ribbon.buttons["Results/Clear Analysis Results"].click()
        self.assertIsNone(w.file_result)
        self.assertEqual(w.disp_table.rowCount(), 0)
        self.assertTrue(w.results_dock.isHidden())
        self.assertEqual(w.results_dock.windowTitle(), "RESULTS")
        self.assertEqual(w.diagnostics.count(), n_diag)
        self.assertEqual(self.heads(), list(self.wr.COLUMNS))             # back to the original
        self.assertTrue(w.results_panel.source_label.isHidden())
        self.assertTrue(w.results_panel.diag_label.isHidden())
        self.assertFalse(w.ribbon.buttons["Results/Displacements"].isEnabled())
        self.assertEqual(w.selection, ("node", self.ids[7]))               # selection kept
        self.assertNotIn("DISPLACEMENT", w.props.toPlainText())
        w.load_analysis_results(self.good)                                 # demo group's Clear too
        w.ribbon.buttons["Results/Clear Results"].click()
        self.assertIsNone(w.file_result)

    def test_demo_still_works_and_replaces_file_results(self):
        w = self.w
        w.load_analysis_results(self.good)
        w.load_demo_displacements()
        self.assertIsNone(w.file_result)
        self.assertTrue(w.disp_result.is_demo)
        self.assertEqual(self.heads(), list(self.wr.COLUMNS))
        p = w.results_panel
        self.assertFalse(p.demo_banner.isHidden())
        self.assertTrue(p.kind_banner.isHidden())
        self.assertTrue(p.source_label.isHidden())
        self.assertEqual(w.results_dock.windowTitle(), "RESULTS — DEMO DATA")
        w.load_analysis_results(self.good)                                 # and back
        self.assertIsNone(w.disp_result)
        self.assertTrue(p.demo_banner.isHidden())
        self.assertNotIn(self.wr.DEMO_LABEL, p.summary.text())
        self.assertNotIn(self.wr.DEMO_LABEL, p.caption.text())

    def test_node_selection_synchronization(self):
        w, t, wt = self.w, self.w.disp_table, self.wt
        w.select(("node", 55))
        w.load_analysis_results(self.good)
        self.assertEqual(wt.row_id(t), 55)                                 # current selection shown
        t.selectRow(t.row(w._disp_items[42]))                              # results row -> everywhere
        self.assertEqual(w.selection, ("node", 42))
        self.assertEqual(wt.row_id(w.node_table), 42)
        self.assertTrue(w.sel_marker.visible)
        tree_sel = w.tree.selectedItems()
        self.assertEqual(tree_sel[0].data(0, wt.ID_ROLE), ("node", 42))
        w.select(("node", 120), source="tree")                             # elsewhere -> results row
        self.assertEqual(wt.row_id(t), 120)
        w.node_table.selectRow(w.node_table.row(w._node_items[130]))
        self.assertEqual(wt.row_id(t), 130)
        w.select(("member", 1))
        self.assertIsNone(wt.row_id(t))
        w.select(None)
        self.assertIsNone(wt.row_id(t))

    def test_selection_panel(self):
        w = self.w
        w.load_analysis_results(self.good)
        n = self.ids[60]
        w.select(("node", n))
        text = w.props.toPlainText()
        self.assertIn("DISPLACEMENT — ANALYSIS RESULT FILE", text)
        for label in ("UX (bridge X) =", "UZ (bridge Z) =", "RZ (about bridge Z) =", "|U| =", "LC-FIXTURE"):
            self.assertIn(label, text)
        self.assertIn(self.wr.fmt_mm(w.file_result.values[n][2]) + " mm", text)
        self.assertNotIn("No structural response results exist", text)
        self.assertNotIn("solver X", text)
        w.select(("member", 1))
        self.assertNotIn("DISPLACEMENT", w.props.toPlainText())

    def test_results_status(self):
        w = self.w
        w.load_analysis_results(self.good)
        with mock.patch.object(w, "_notify") as note:
            w.show_results_status()
        text = note.call_args.args[1]
        for frag in ("LC-FIXTURE", str(self.good), "not a design check", "AM504"):
            self.assertIn(frag, text)

    def test_synthetic_display_in_panel(self):
        """A synthetic result shown in the panel (against its own geometry) is labelled."""
        import workbench_results_file_view as wrfv
        p = wrfv.AnalysisResultsPanel()
        fr = wrf.load_file(FILES["bm02"], geo("bm02_cantilever"))
        p.set_file_result(fr)
        label = wrf.KIND_LABEL[wrf.KIND_SYNTHETIC]
        self.assertFalse(p.kind_banner.isHidden())
        self.assertEqual(p.kind_banner.text(), label)
        self.assertIn(label, p.summary.text())
        self.assertIn(label, p.caption.text())
        self.assertIn(label, wrfv.panel_html(fr, 2))
        self.assertEqual(p.table.rowCount(), 2)
        with self.assertRaises(ValueError):
            p.set_file_result(wrf.load_file(FILES["rejected"], geo("bm02_cantilever")))
        p.clear()
        self.assertTrue(p.kind_banner.isHidden())
        p.deleteLater()

    def test_zz_no_solver_imports_and_no_writes(self):
        new = {m for m in sys.modules if m.startswith("frame_solver")
               or m in ("workbench_analysis_runner", "workbench_self_weight")} - self.mods_before
        self.assertEqual(new, set())
        self.assertEqual(snapshot(), self.before)


if __name__ == "__main__":
    unittest.main()
