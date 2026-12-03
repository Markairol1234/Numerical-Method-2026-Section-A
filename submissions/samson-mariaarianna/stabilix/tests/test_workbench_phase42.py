"""Phase 4.2 tests: analysis-model schema and validation (workbench_analysis_model).

Pure, deterministic validation of sourced definitions against read-only geometry.
No solver, no UI, no file writes.  The bridge must stay INCOMPLETE: none of its
engineering values exist in the source, and nothing may be invented."""
from __future__ import annotations

import ast
import copy
import json
import math
import re
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402

MODS_BEFORE = {m for m in SOLVER_MODULES if m in sys.modules}
import workbench_analysis_model as am  # noqa: E402

MODULE_FILE = HERE.parent / "workbench_analysis_model.py"
P = am.Provenance("Unit-test fixture (illustrative values, not a design source)",
                  "tests/test_workbench_phase42.py")
R, F, U = am.RESTRAINED, am.FREE, am.UNKNOWN
CONN = (am.CONNECTED,) * 6
GEO = am.GeometryRef(frozenset({1, 2, 3}), {1: (1, 2, 4.0), 2: (2, 3, 3.0)})


def sv(value, unit, prov=P):
    return am.SourcedValue(value, unit, prov)


def complete_model() -> am.AnalysisModel:
    """A fully defined two-member frame: validation must report COMPLETE."""
    return am.AnalysisModel(
        "fixture",
        materials=(am.Material("STEEL", sv(200, "GPa"), sv(77, "GPa"), sv(7850, "kg/m3")),),
        sections=(am.Section("S1", sv(0.01, "m2"), sv(2e-4, "m4"), sv(5e-5, "m4"), sv(1e-6, "m4")),),
        members=(am.MemberDefinition(1, "STEEL", "S1", sv(0, "deg"), CONN, CONN, P),
                 am.MemberDefinition(2, "STEEL", "S1", sv(90, "deg"), CONN, CONN, P)),
        supports=(am.SupportDefinition(1, (R,) * 6, P), am.SupportDefinition(3, (R, R, R, F, F, F), P)),
        load_cases=(am.LoadCase("LC1", "test case", "dead", P),),
        loads=(am.Load("L1", "LC1", am.NODAL, "FZ", sv(-10, "kN"), target=2),
               am.Load("L2", "LC1", am.UNIFORM, "Z", sv(-2, "kN/m"), target=1),
               am.Load("L3", "LC1", am.POINT, "Z", sv(-5, "kN"), target=2, position=sv(1500, "mm"))))


def report(model, geo=GEO):
    return am.validate(model, geo)


class Base(unittest.TestCase):
    def assertCode(self, model, code, severity=am.ERROR, geo=GEO):
        r = report(model, geo)
        hits = [d for d in r.diagnostics if d.code == code]
        self.assertTrue(hits, f"{code} not reported; got {r.codes()}")
        self.assertTrue(all(d.severity == severity for d in hits), [d.severity for d in hits])
        self.assertTrue(all(d.message for d in hits))
        return r, hits

    @staticmethod
    def with_material(**kw):
        m = complete_model()
        return replace(m, materials=(replace(m.materials[0], **kw),))

    @staticmethod
    def with_section(**kw):
        m = complete_model()
        return replace(m, sections=(replace(m.sections[0], **kw),))

    @staticmethod
    def with_member(index=0, **kw):
        m = complete_model()
        mem = list(m.members)
        mem[index] = replace(mem[index], **kw)
        return replace(m, members=tuple(mem))

    @staticmethod
    def with_load(index=0, **kw):
        m = complete_model()
        loads = list(m.loads)
        loads[index] = replace(loads[index], **kw)
        return replace(m, loads=tuple(loads))


class CompleteModel(Base):
    def test_complete_model_is_complete_but_not_analysis_ready(self):
        r = report(complete_model())
        self.assertEqual(r.status, am.COMPLETE, r.codes())
        self.assertEqual(r.diagnostics, ())
        self.assertIn("not mean the model is analysis-ready", r.disclaimer)
        for status in (am.INVALID, am.INCOMPLETE, am.COMPLETE):
            self.assertNotIn("READY", status)

    def test_unknown_values_are_explicit_not_defaults(self):
        v = am.SourcedValue.unknown("not in source")
        self.assertFalse(v.known)
        self.assertIsNone(v.value)
        self.assertEqual(am.Material("X").E, am.UNKNOWN_VALUE)
        self.assertEqual(am.MemberDefinition(1).release_i, (U,) * 6)
        self.assertEqual(am.SupportDefinition(5).restraints, (U,) * 6)


class Materials(Base):
    def test_valid_material(self):
        self.assertEqual(report(complete_model()).status, am.COMPLETE)

    def test_non_positive_modulus(self):
        self.assertCode(self.with_material(E=sv(-200, "GPa")), "AM202")
        self.assertCode(self.with_material(G=sv(0, "GPa")), "AM202")

    def test_non_finite_and_non_numeric(self):
        for bad in (math.nan, math.inf, "200", True):
            with self.subTest(bad):
                self.assertCode(self.with_material(E=sv(bad, "GPa")), "AM201")

    def test_invalid_units(self):
        for unit in ("Gpa", "kN", "", None, "MPa "):
            with self.subTest(unit):
                self.assertCode(self.with_material(E=sv(200, unit)), "AM203")
        self.assertCode(self.with_material(density=sv(7850, "kN/m3")), "AM203")

    def test_missing_provenance(self):
        self.assertCode(self.with_material(E=sv(200, "GPa", None)), "AM204")
        self.assertCode(self.with_material(G=sv(77, "GPa", am.Provenance("  "))), "AM204")

    def test_not_a_sourced_value(self):
        self.assertCode(self.with_material(E=200.0), "AM208")

    def test_implausible_poisson_ratio_is_a_warning(self):
        r, _ = self.assertCode(self.with_material(G=sv(200, "GPa")), "AM501", am.WARNING)
        self.assertEqual(r.status, am.COMPLETE)                 # warnings do not block
        # units are compared in SI: 200 GPa with 77 000 MPa is plausible
        self.assertNotIn("AM501", report(self.with_material(G=sv(77000, "MPa"))).codes())

    def test_unknown_property_of_used_material_is_missing(self):
        r, hits = self.assertCode(self.with_material(G=am.SourcedValue.unknown()), "AM610", am.MISSING)
        self.assertEqual(r.status, am.INCOMPLETE)
        self.assertIn("G", hits[0].message)

    def test_unused_material_is_a_warning(self):
        m = complete_model()
        m = replace(m, materials=m.materials + (am.Material("SPARE", sv(70, "GPa"), sv(26, "GPa")),))
        self.assertCode(m, "AM504", am.WARNING)


class Sections(Base):
    def test_valid_section(self):
        self.assertNotIn("AM2", "".join(report(complete_model()).codes()))

    def test_invalid_section_values(self):
        self.assertCode(self.with_section(A=sv(0, "m2")), "AM202")
        self.assertCode(self.with_section(J=sv(math.inf, "m4")), "AM201")
        self.assertCode(self.with_section(A=sv(0.01, "m3")), "AM203")
        self.assertCode(self.with_section(I_strong=sv(2e-4, "m4", None)), "AM204")

    def test_weak_axis_larger_than_strong_axis_warns(self):
        self.assertCode(self.with_section(I_weak=sv(3e-4, "m4")), "AM502", am.WARNING)
        self.assertNotIn("AM502", report(self.with_section(I_weak=sv(2e4, "cm4"))).codes())

    def test_unknown_property_of_used_section_is_missing(self):
        r, hits = self.assertCode(self.with_section(J=am.UNKNOWN_VALUE), "AM611", am.MISSING)
        self.assertIn("J", hits[0].message)
        self.assertEqual(r.status, am.INCOMPLETE)


class Members(Base):
    def test_member_not_in_geometry(self):
        m = complete_model()
        self.assertCode(replace(m, members=m.members + (am.MemberDefinition(99),)), "AM301")

    def test_undefined_material_and_section(self):
        self.assertCode(self.with_member(material="S355"), "AM302")
        self.assertCode(self.with_member(section="W14X90"), "AM303")

    def test_orientation_units_and_provenance(self):
        self.assertCode(self.with_member(beta=sv(0, "degrees")), "AM203")
        self.assertCode(self.with_member(beta=sv(math.nan, "deg")), "AM201")
        self.assertCode(self.with_member(beta=sv(0, "deg", None)), "AM204")

    def test_release_validation(self):
        self.assertCode(self.with_member(release_i=("pinned",) * 6), "AM401")
        self.assertCode(self.with_member(release_j=CONN[:5]), "AM401")
        rel = (am.CONNECTED, am.RELEASED) + CONN[2:]
        self.assertCode(self.with_member(release_i=rel), "AM406")
        tors = CONN[:3] + (am.RELEASED,) + CONN[4:]
        self.assertCode(self.with_member(release_i=tors, release_j=tors), "AM407")
        pin = CONN[:4] + (am.RELEASED, am.RELEASED)
        self.assertEqual(report(self.with_member(release_i=pin)).status, am.COMPLETE)

    def test_assignment_without_provenance(self):
        self.assertCode(self.with_member(provenance=None), "AM204")
        self.assertCode(self.with_member(provenance=am.Provenance("")), "AM204")

    def test_missing_member_definitions_are_reported_not_defaulted(self):
        m = complete_model()
        m = replace(m, members=m.members[:1])                 # member 2 has no definition
        r = report(m)
        self.assertEqual(r.status, am.INCOMPLETE)
        for code in ("AM601", "AM602", "AM603", "AM604"):
            d = [x for x in r.diagnostics if x.code == code]
            self.assertEqual(len(d), 1, code)
            self.assertEqual((d[0].severity, d[0].ids), (am.MISSING, (2,)))
        self.assertIn("1 of 2 members", d[0].message)

    def test_unknown_release_states_are_missing(self):
        r, hits = self.assertCode(self.with_member(release_j=(U,) + CONN[1:]), "AM604", am.MISSING)
        self.assertEqual(hits[0].ids, (1,))


class Supports(Base):
    def test_unknown_restraints_are_missing_not_assumed(self):
        m = complete_model()
        m = replace(m, supports=(am.SupportDefinition(1, (R, R, R, U, U, U), P),
                                 am.SupportDefinition(3)))
        r = report(m)
        self.assertEqual(r.status, am.INCOMPLETE)
        miss = {d.ids: d.message for d in r.diagnostics if d.code == "AM606"}
        self.assertIn("RX, RY, RZ", miss[(1,)])
        self.assertIn("UX, UY, UZ, RX, RY, RZ", miss[(3,)])
        self.assertTrue(all(d.severity == am.MISSING for d in r.diagnostics if d.code == "AM606"))

    def test_invalid_restraints_and_references(self):
        m = complete_model()
        self.assertCode(replace(m, supports=(am.SupportDefinition(1, ("fixed",) * 6, P),)), "AM402")
        self.assertCode(replace(m, supports=(am.SupportDefinition(1, (R,) * 5, P),)), "AM402")
        self.assertCode(replace(m, supports=(am.SupportDefinition(42, (R,) * 6, P),)), "AM304")
        self.assertCode(replace(m, supports=(am.SupportDefinition(1, (R,) * 6, None),)), "AM204")

    def test_no_supports_is_missing(self):
        r, _ = self.assertCode(replace(complete_model(), supports=()), "AM607", am.MISSING)
        self.assertEqual(r.status, am.INCOMPLETE)


class Identifiers(Base):
    def test_duplicates(self):
        m = complete_model()
        cases = {
            "AM101": replace(m, materials=m.materials * 2),
            "AM102": replace(m, sections=m.sections * 2),
            "AM103": replace(m, members=m.members + m.members[:1]),
            "AM104": replace(m, supports=m.supports + m.supports[:1]),
            "AM105": replace(m, load_cases=m.load_cases * 2),
            "AM106": replace(m, loads=m.loads + m.loads[:1]),
        }
        for code, model in cases.items():
            with self.subTest(code):
                self.assertCode(model, code)

    def test_invalid_identifiers(self):
        m = complete_model()
        self.assertCode(replace(m, materials=(replace(m.materials[0], id=""),)), "AM107")
        self.assertCode(replace(m, materials=(replace(m.materials[0], id=" STEEL"),)), "AM107")
        self.assertCode(self.with_member(member_id=True), "AM107")
        self.assertCode(replace(m, supports=(am.SupportDefinition("1", (R,) * 6, P),)), "AM107")


class LoadCases(Base):
    def test_valid_loads(self):
        self.assertEqual(report(complete_model()).status, am.COMPLETE)

    def test_no_load_cases_means_unknown_not_zero(self):
        r, hits = self.assertCode(replace(complete_model(), load_cases=(), loads=()), "AM608", am.MISSING)
        self.assertIn("unknown (not zero)", hits[0].message)
        self.assertEqual(r.status, am.INCOMPLETE)

    def test_empty_load_case_warns(self):
        m = complete_model()
        m = replace(m, load_cases=m.load_cases + (am.LoadCase("LC2", "empty", "live", P),))
        _, hits = self.assertCode(m, "AM503", am.WARNING)
        self.assertIn("not evidence that the load is zero", hits[0].message)

    def test_load_case_and_load_references(self):
        self.assertCode(self.with_load(case="LC9"), "AM306")
        self.assertCode(self.with_load(0, target=77), "AM305")
        self.assertCode(self.with_load(1, target=77), "AM305")
        m = complete_model()
        self.assertCode(replace(m, load_cases=(replace(m.load_cases[0], provenance=None),)), "AM204")

    def test_load_types_directions_and_systems(self):
        self.assertCode(self.with_load(kind="pressure"), "AM403")
        self.assertCode(self.with_load(0, direction="FW"), "AM404")
        self.assertCode(self.with_load(1, direction="z"), "AM404")          # local axis, global system
        self.assertCode(self.with_load(1, system="local", direction="Z"), "AM404")
        self.assertCode(self.with_load(1, system="member"), "AM405")
        self.assertEqual(report(self.with_load(1, system="local", direction="z")).status, am.COMPLETE)

    def test_load_value_units_and_numbers(self):
        self.assertCode(self.with_load(0, direction="MY", value=sv(5, "kN")), "AM203")
        self.assertEqual(report(self.with_load(0, direction="MY", value=sv(5, "kN*m"))).status, am.COMPLETE)
        self.assertCode(self.with_load(1, value=sv(-2, "kN")), "AM203")
        self.assertCode(self.with_load(0, value=sv(math.nan, "kN")), "AM201")
        self.assertCode(self.with_load(0, value=sv(-10, "kN", None)), "AM204")
        self.assertCode(self.with_load(0, value=am.UNKNOWN_VALUE), "AM209")

    def test_point_load_position(self):
        self.assertCode(self.with_load(2, position=sv(3500, "mm")), "AM307")      # member 2 is 3 m
        self.assertCode(self.with_load(2, position=sv(-0.1, "m")), "AM307")
        self.assertEqual(report(self.with_load(2, position=sv(3, "m"))).status, am.COMPLETE)
        self.assertCode(self.with_load(2, position=am.UNKNOWN_VALUE), "AM209")

    def test_self_weight_needs_density(self):
        m = complete_model()
        sw = am.Load("L4", "LC1", am.SELF_WEIGHT, "Z", sv(-1, "1"))
        self.assertEqual(report(replace(m, loads=m.loads + (sw,))).status, am.COMPLETE)
        m2 = replace(m, loads=m.loads + (sw,),
                     materials=(replace(m.materials[0], density=am.UNKNOWN_VALUE),))
        _, hits = self.assertCode(m2, "AM610", am.MISSING)
        self.assertIn("density", hits[0].message)
        self.assertCode(replace(m, loads=m.loads + (replace(sw, direction="z"),)), "AM404")
        self.assertCode(replace(m, loads=m.loads + (replace(sw, value=sv(-1, "kN")),)), "AM203")


class Determinism(Base):
    def invalid_model(self):
        m = complete_model()
        return replace(m, materials=m.materials * 2,
                       members=(replace(m.members[0], material="NOPE", beta=sv(0, "x")),),
                       supports=(am.SupportDefinition(3), am.SupportDefinition(1, (R, R, R, U, U, U), P)),
                       loads=m.loads + (am.Load("L9", "LCX", am.NODAL, "FQ", sv(1, "kN"), target=8),))

    def test_same_input_same_report(self):
        a, b = report(self.invalid_model()), report(self.invalid_model())
        self.assertEqual(a, b)
        self.assertEqual(json.dumps(a.to_dict(), sort_keys=True), json.dumps(b.to_dict(), sort_keys=True))

    def test_input_order_does_not_matter(self):
        m = self.invalid_model()
        rev = replace(m, materials=m.materials[::-1], sections=m.sections[::-1],
                      members=m.members[::-1], supports=m.supports[::-1],
                      load_cases=m.load_cases[::-1], loads=m.loads[::-1])
        self.assertEqual(report(m).diagnostics, report(rev).diagnostics)

    def test_report_is_sorted_and_status_follows_severity(self):
        r = report(self.invalid_model())
        self.assertEqual(list(r.diagnostics), sorted(r.diagnostics, key=am.Diagnostic.sort_key))
        self.assertEqual(r.status, am.INVALID)
        self.assertEqual(sum(r.summary().values()), len(r.diagnostics))


class BridgeSafeguards(Base):
    @classmethod
    def setUpClass(cls):
        import workbench_core as core
        cls.data = core.load_bridge()                    # read-only import of the real source
        cls.before = copy.deepcopy((cls.data.node_rows, cls.data.member_rows,
                                    [(s.node_id, s.restraint_raw, s.status_raw)
                                     for s in cls.data.model.support_locations]))
        cls.model = am.bridge_analysis_definitions(cls.data)
        cls.report = am.validate(cls.model, am.geometry_from_bridge(cls.data))

    def test_bridge_stays_incomplete_with_specific_reasons(self):
        r = self.report
        self.assertEqual(r.status, am.INCOMPLETE)
        self.assertEqual(r.errors, [])                   # nothing invalid; just unknown
        by_code = {}
        for d in r.missing:
            by_code.setdefault(d.code, []).append(d)
        for code in ("AM601", "AM602", "AM603", "AM604"):
            self.assertEqual(len(by_code[code]), 1, code)
            self.assertEqual(len(by_code[code][0].ids), 852, code)
            self.assertIn("852 of 852 members", by_code[code][0].message)
        self.assertEqual(sorted(d.ids[0] for d in by_code["AM606"]), [204, 232, 262, 290])
        self.assertTrue(all("UX, UY, UZ, RX, RY, RZ" in d.message for d in by_code["AM606"]))
        self.assertIn("AM608", by_code)                  # loads unknown, not zero
        self.assertNotIn("AM607", by_code)               # support locations exist ...
        self.assertNotEqual(r.status, am.COMPLETE)       # ... but no restraint is known

    def test_nothing_is_invented(self):
        m = self.model
        self.assertEqual((m.materials, m.sections, m.load_cases, m.loads), ((), (), (), ()))
        self.assertEqual(len(m.members), 852)
        self.assertTrue(all(md.material is None and md.section is None and not md.beta.known
                            and md.release_i == (U,) * 6 and md.release_j == (U,) * 6
                            and md.provenance is None for md in m.members))
        self.assertEqual([(s.node_id, s.restraints) for s in m.supports],
                         [(n, (U,) * 6) for n in (204, 232, 262, 290)])
        self.assertIn("'TBD' not interpreted", m.supports[0].note)

    def test_source_restraint_text_and_labels_are_never_interpreted(self):
        fake = SimpleNamespace(
            node_rows={1: {"x": 0, "y": 0, "z": 0}, 2: {"x": 1, "y": 0, "z": 0}},
            member_rows={1: {"start": 1, "end": 2, "group": "G", "section_id": "W14X90",
                             "material_id": "A36", "length": 1.0}},
            model=SimpleNamespace(support_locations=[SimpleNamespace(node_id=1, restraint_raw="PINNED")]),
            metadata={"name": "fake"})
        m = am.bridge_analysis_definitions(fake)
        self.assertEqual(m.supports[0].restraints, (U,) * 6)        # "PINNED" not assumed
        self.assertIsNone(m.members[0].material)                     # a label is not a reference
        self.assertIn("W14X90", m.members[0].note)
        r = am.validate(m, am.geometry_from_bridge(fake))
        self.assertEqual(r.status, am.INCOMPLETE)
        self.assertEqual(r.errors, [])

    def test_existing_readiness_still_incomplete(self):
        import workbench_readiness as readiness
        import workbench_source_audit as audit
        from workbench_inspect import ModelInspector
        nodes, members, hashes, recorded = audit.loaded_from_bridge(self.data)
        res = audit.audit_source(recorded, nodes, members, hashes)
        a = readiness.assess(readiness.facts_from_workbench(self.data, ModelInspector.from_bridge(self.data), res))
        self.assertEqual(a.overall, readiness.DEFINITIONS_MISSING)
        st = {c.key: c.status for c in a.categories}
        self.assertEqual((st["sections"], st["materials"], st["supports"], st["loads"]),
                         (readiness.INCOMPLETE, readiness.INCOMPLETE, readiness.INCOMPLETE, readiness.UNKNOWN))

    def test_source_geometry_untouched(self):
        after = (self.data.node_rows, self.data.member_rows,
                 [(s.node_id, s.restraint_raw, s.status_raw) for s in self.data.model.support_locations])
        self.assertEqual(after, self.before)


class Separation(Base):
    @classmethod
    def setUpClass(cls):
        # baseline per class, like the other suites: other test modules in the same
        # process may legitimately load modules (e.g. the fallback dashboard's tests)
        cls.mods_before = {m for m in SOLVER_MODULES if m in sys.modules}
        cls.snap_before = snapshot()

    def tree(self):
        return ast.parse(MODULE_FILE.read_text(encoding="utf-8"))

    def test_module_imports_no_solver_and_no_ui(self):
        imported = set()
        for node in ast.walk(self.tree()):
            if isinstance(node, ast.Import):
                imported |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertLessEqual(imported, {"__future__", "math", "dataclasses", "typing", "workbench_readiness"})
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before, set())

    def test_clean_process_loads_no_solver(self):
        """In a fresh interpreter: import the schema, build and validate the bridge
        definitions, then list any solver or Qt module that got loaded."""
        import os
        import subprocess
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '.')\n"
                "import workbench_core as core, workbench_analysis_model as am\n"
                "d = core.load_bridge()\n"
                "r = am.validate(am.bridge_analysis_definitions(d), am.geometry_from_bridge(d))\n"
                f"bad = sorted(m for m in {SOLVER_MODULES!r} + ('PyQt6',) if m in sys.modules)\n"
                "print(r.status, bad)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(HERE.parent), capture_output=True,
                             text=True, timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "INCOMPLETE []")

    def test_module_writes_no_files(self):
        calls = {n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                 for n in ast.walk(self.tree()) if isinstance(n, ast.Call)}
        for forbidden in ("open", "write", "write_text", "write_bytes", "to_csv", "dump", "mkdir",
                          "unlink", "exec", "eval", "__import__", "import_module"):
            self.assertNotIn(forbidden, calls)

    def test_definitions_are_immutable(self):
        m = complete_model()
        with self.assertRaises(Exception):
            m.name = "changed"                               # frozen dataclass
        self.assertIsInstance(m.members, tuple)

    def test_every_validation_code_has_a_test(self):
        codes = set(re.findall(r'"(AM\d{3})"', MODULE_FILE.read_text(encoding="utf-8")))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertGreaterEqual(len(codes), 30)
        untested = sorted(c for c in codes if f'"{c}"' not in here)
        self.assertEqual(untested, [])

    def test_zz_no_solver_imports_and_no_project_writes(self):
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods_before, set())
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - MODS_BEFORE
                         - {"rev3_dashboard_v27"}, set())     # v27: loaded only by the fallback's tests
        self.assertEqual(self.snap_before, snapshot())


if __name__ == "__main__":
    unittest.main(verbosity=2)
