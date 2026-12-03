"""Tests for the JSON definitions file loader (2026-11-06, written before the module).

The loader reads a `bridge-definitions/1` file, builds the existing (frozen)
workbench_analysis_model objects, expands group assignments to members and runs
the existing am.validate().  Unknown values stay unknown; nothing is invented.

Most tests use a small synthetic geometry with values labelled as TEST FIXTURES
(they are not engineering data).  The bridge tests use only the template, in
which every engineering value is null.
"""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import random
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_analysis_model as am  # noqa: E402
import workbench_definitions_file as wdf  # noqa: E402

CHECKPOINT = DEV / "_backups" / "2026-11-06_frame_conversion_complete_checkpoint" / "MANIFEST.sha256"
AM_SHA256 = "49399ab7ec03f40457df834d6d27a039bdbf456541504d8bf44952948ea8a4b9"   # test_frame_solver_stage0
FIXTURE = "TEST FIXTURE - synthetic value, not engineering data"

# synthetic geometry: 4 nodes, 5 members in 3 groups
GEO = am.GeometryRef(frozenset({1, 2, 3, 4}),
                     {1: (1, 2, 5.0), 2: (2, 3, 5.0), 3: (1, 3, 7.0), 4: (3, 4, 5.0), 5: (2, 4, 7.0)})
GROUPS = {1: "CHORD", 2: "CHORD", 3: "WEB", 4: "TIE", 5: "TIE"}


def prov(source=FIXTURE, **extra):
    return {"basis": "source", "source": source, **extra}


def val(value, unit, provenance="default"):
    return {"value": value, "unit": unit, "provenance": prov() if provenance == "default" else provenance}


def unknown():
    return {"value": None, "unit": None, "provenance": None}


CONNECTED = ["connected"] * 6


def group(name, material="M1", section="S1"):
    return {"group": name, "material": material, "section": section, "beta": val(0, "deg"),
            "release_i": list(CONNECTED), "release_j": list(CONNECTED), "provenance": prov()}


def complete_doc():
    """A COMPLETE synthetic definitions document (test fixture values only)."""
    return {
        "format": "bridge-definitions/1", "schema_version": am.SCHEMA_VERSION, "frame": "BRIDGE_ZUP",
        "name": "synthetic test frame",
        "materials": [{"id": "M1", "name": "test material", "E": val(100, "GPa"), "G": val(40, "GPa"),
                       "density": val(5000, "kg/m3")}],
        "sections": [{"id": "S1", "A": val(0.01, "m2"), "I_strong": val(2e-4, "m4"),
                      "I_weak": val(1e-4, "m4"), "J": val(5e-5, "m4")},
                     {"id": "S2", "A": val(100, "cm2"), "I_strong": val(3e4, "cm4"),
                      "I_weak": val(1e4, "cm4"), "J": val(1e4, "cm4")}],
        "group_assignments": [group("CHORD"), group("WEB", section="S2"), group("TIE")],
        "member_overrides": [],
        "supports": [{"node": 1, "restraints": ["restrained"] * 6, "provenance": prov()},
                     {"node": 4, "restraints": ["restrained"] * 3 + ["free"] * 3, "provenance": prov()}],
        "load_cases": [{"id": "LC1", "title": "test case", "category": "test", "provenance": prov()}],
        "loads": [{"id": "L1", "case": "LC1", "kind": "nodal", "direction": "FZ", "target": 2,
                   "value": val(-10, "kN")}],
    }


def load(doc, geometry=GEO, groups=GROUPS):
    return wdf.load_text(json.dumps(doc), geometry, groups)


def problem_codes(doc_or_text, geometry=GEO, groups=GROUPS):
    text = doc_or_text if isinstance(doc_or_text, str) else json.dumps(doc_or_text)
    with self_raises() as ctx:
        wdf.load_text(text, geometry, groups)
    return sorted({p.code for p in ctx.exception.problems}), ctx.exception


class self_raises:
    """assertRaises outside a TestCase (keeps problem_codes a plain helper)."""

    def __enter__(self):
        return self

    def __exit__(self, et, ev, tb):
        if et is None:
            raise AssertionError("DefinitionsFileError was not raised")
        if not issubclass(et, wdf.DefinitionsFileError):
            return False
        self.exception = ev
        return True


# ======================================================================= valid
class ValidDefinitions(unittest.TestCase):
    def test_complete_document_validates_complete(self):
        r = load(complete_doc())
        self.assertEqual(r.report.status, am.COMPLETE, r.report.to_dict())
        self.assertEqual(r.report.errors, [])
        self.assertEqual(r.report.missing, [])
        self.assertEqual(r.frame, "BRIDGE_ZUP")
        self.assertEqual(r.name, "synthetic test frame")

    def test_returns_existing_analysis_model_objects(self):
        m = load(complete_doc()).model
        self.assertIsInstance(m, am.AnalysisModel)
        self.assertIsInstance(m.materials[0], am.Material)
        self.assertIsInstance(m.sections[0], am.Section)
        self.assertTrue(all(isinstance(x, am.MemberDefinition) for x in m.members))
        self.assertIsInstance(m.supports[0], am.SupportDefinition)
        self.assertIsInstance(m.load_cases[0], am.LoadCase)
        self.assertIsInstance(m.loads[0], am.Load)
        self.assertIsInstance(m.materials[0].E, am.SourcedValue)
        self.assertIsInstance(m.materials[0].E.provenance, am.Provenance)

    def test_report_equals_direct_validate_call(self):
        r = load(complete_doc())
        self.assertEqual(r.report, am.validate(r.model, GEO))

    def test_units_preserved_not_converted(self):
        m = load(complete_doc()).model
        E = m.materials[0].E
        self.assertEqual((E.value, E.unit), (100, "GPa"))
        s2 = {s.id: s for s in m.sections}["S2"]
        self.assertEqual((s2.A.value, s2.A.unit, s2.J.unit), (100, "cm2", "cm4"))
        self.assertEqual((m.loads[0].value.value, m.loads[0].value.unit), (-10, "kN"))
        self.assertEqual(m.members[0].beta.unit, "deg")

    def test_sources_preserved(self):
        doc = complete_doc()
        doc["materials"][0]["E"]["provenance"] = prov("Doc A", reference="Table 2", note="checked")
        E = load(doc).model.materials[0].E
        self.assertEqual(E.provenance, am.Provenance("Doc A", "Table 2", "checked"))

    def test_value_note_and_names_preserved(self):
        doc = complete_doc()
        doc["materials"][0]["E"]["note"] = "nominal"
        doc["sections"][0]["name"] = "box"
        doc["supports"][0]["note"] = "abutment"
        m = load(doc).model
        self.assertEqual(m.materials[0].E.note, "nominal")
        self.assertEqual(m.materials[0].name, "test material")
        self.assertEqual(m.sections[0].name, "box")
        self.assertEqual(m.supports[0].note, "abutment")

    def test_approved_assumption_is_marked_and_listed(self):
        doc = complete_doc()
        doc["materials"][0]["density"]["provenance"] = {
            "basis": "assumption", "source": "typical steel density", "approved_by": "project owner",
            "note": "for first run"}
        r = load(doc)
        p = r.model.materials[0].density.provenance
        self.assertTrue(p.source.startswith("ASSUMPTION: "))
        self.assertIn("typical steel density", p.source)
        self.assertIn("approved by project owner", p.note)
        self.assertIn("for first run", p.note)
        self.assertEqual(r.assumptions, ("material M1 density",))
        self.assertEqual(r.report.status, am.COMPLETE)

    def test_no_assumptions_listed_when_all_sourced(self):
        self.assertEqual(load(complete_doc()).assumptions, ())

    def test_assumption_on_group_support_and_case_listed(self):
        doc = complete_doc()
        a = {"basis": "assumption", "source": "rigid joints", "approved_by": "owner"}
        doc["group_assignments"][1]["provenance"] = a
        doc["supports"][1]["provenance"] = a
        doc["load_cases"][0]["provenance"] = a
        self.assertEqual(load(doc).assumptions,
                         ("group WEB", "load case LC1", "support at node 4"))

    def test_self_weight_load_passes_through_unconverted(self):
        doc = complete_doc()
        doc["load_cases"].append({"id": "SW", "provenance": prov()})
        doc["loads"].append({"id": "SW-1", "case": "SW", "kind": "self_weight", "direction": "Z",
                             "value": val(-1, "1")})
        r = load(doc)
        sw = [ld for ld in r.model.loads if ld.id == "SW-1"][0]
        self.assertEqual((sw.kind, sw.direction, sw.value.value, sw.target), ("self_weight", "Z", -1, None))
        self.assertEqual(len(r.model.loads), 2)                 # no nodal loads generated
        self.assertEqual(r.report.status, am.COMPLETE)

    def test_self_weight_needs_density(self):
        doc = complete_doc()
        doc["materials"][0]["density"] = unknown()
        doc["load_cases"].append({"id": "SW", "provenance": prov()})
        doc["loads"].append({"id": "SW-1", "case": "SW", "kind": "self_weight", "direction": "Z",
                             "value": val(-1, "1")})
        r = load(doc)
        self.assertIn("AM610", r.report.codes())
        self.assertEqual(r.report.status, am.INCOMPLETE)

    def test_member_point_load_with_position(self):
        doc = complete_doc()
        doc["loads"].append({"id": "L2", "case": "LC1", "kind": "member_point", "direction": "y",
                             "system": "local", "target": 3, "value": val(5, "kN"),
                             "position": val(2.0, "m")})
        r = load(doc)
        ld = r.model.loads[1]
        self.assertEqual((ld.system, ld.target, ld.position.value), ("local", 3, 2.0))
        self.assertEqual(r.report.status, am.COMPLETE)

    def test_default_load_system_is_global(self):
        self.assertEqual(load(complete_doc()).model.loads[0].system, "global")

    def test_optional_top_level_text_accepted(self):
        doc = complete_doc()
        doc["description"] = "notes"
        doc["geometry_source"] = "somewhere"
        self.assertEqual(load(doc).report.status, am.COMPLETE)

    def test_load_file_matches_load_text(self):
        doc = complete_doc()
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "defs.json"
            p.write_text(json.dumps(doc), encoding="utf-8")
            a = wdf.load_file(p, GEO, GROUPS)
        b = load(doc)
        self.assertEqual(a.model, b.model)
        self.assertEqual(a.report, b.report)
        self.assertEqual(a.path, str(p))
        self.assertIsNone(b.path)

    def test_order_of_entries_does_not_change_result(self):
        doc = complete_doc()
        ref = load(doc)
        shuffled = copy.deepcopy(doc)
        rnd = random.Random(7)
        for key in ("sections", "group_assignments", "supports"):
            rnd.shuffle(shuffled[key])
        r = load(shuffled)
        self.assertEqual(r.model.members, ref.model.members)
        self.assertEqual(r.report, ref.report)

    def test_document_not_mutated(self):
        doc = complete_doc()
        before = copy.deepcopy(doc)
        load(doc)
        self.assertEqual(doc, before)


# ======================================================================= group expansion
class GroupExpansion(unittest.TestCase):
    def test_every_member_gets_exactly_one_definition(self):
        m = load(complete_doc()).model
        self.assertEqual([md.member_id for md in m.members], [1, 2, 3, 4, 5])

    def test_group_values_copied_to_its_members(self):
        doc = complete_doc()
        doc["group_assignments"][2]["beta"] = val(90, "deg")
        doc["group_assignments"][2]["release_j"] = ["connected"] * 5 + ["released"]
        members = {md.member_id: md for md in load(doc).model.members}
        for mid in (1, 2):
            self.assertEqual((members[mid].material, members[mid].section), ("M1", "S1"))
            self.assertEqual(members[mid].beta.value, 0)
        self.assertEqual(members[3].section, "S2")
        for mid in (4, 5):
            self.assertEqual(members[mid].beta.value, 90)
            self.assertEqual(members[mid].release_j, ("connected",) * 5 + ("released",))
            self.assertIsInstance(members[mid].release_i, tuple)

    def test_member_note_names_its_group(self):
        doc = complete_doc()
        doc["group_assignments"][0]["note"] = "top chord"
        members = {md.member_id: md for md in load(doc).model.members}
        self.assertIn("group CHORD", members[1].note)
        self.assertIn("top chord", members[1].note)
        self.assertIn("group TIE", members[5].note)

    def test_group_provenance_copied(self):
        doc = complete_doc()
        doc["group_assignments"][0]["provenance"] = prov("Drawing 7")
        members = {md.member_id: md for md in load(doc).model.members}
        self.assertEqual(members[2].provenance.source, "Drawing 7")

    def test_member_groups_returned(self):
        self.assertEqual(load(complete_doc()).member_groups, GROUPS)

    def test_override_changes_only_that_member(self):
        doc = complete_doc()
        doc["member_overrides"] = [{"member": 2, "section": "S2", "beta": val(90, "deg"),
                                    "note": "end panel"}]
        r = load(doc)
        members = {md.member_id: md for md in r.model.members}
        self.assertEqual((members[2].section, members[2].beta.value), ("S2", 90))
        self.assertEqual((members[1].section, members[1].beta.value), ("S1", 0))
        self.assertEqual(members[2].material, "M1")                         # inherited
        self.assertIn("end panel", members[2].note)
        self.assertIn("group CHORD", members[2].note)
        self.assertEqual(r.report.status, am.COMPLETE)

    def test_override_inherits_or_replaces_provenance(self):
        doc = complete_doc()
        doc["group_assignments"][0]["provenance"] = prov("group source")
        doc["member_overrides"] = [{"member": 1, "section": "S2"},
                                   {"member": 2, "section": "S2", "provenance": prov("member source")}]
        members = {md.member_id: md for md in load(doc).model.members}
        self.assertEqual(members[1].provenance.source, "group source")
        self.assertEqual(members[2].provenance.source, "member source")

    def test_override_can_set_unknown(self):
        doc = complete_doc()
        doc["member_overrides"] = [{"member": 4, "section": None, "beta": unknown()}]
        r = load(doc)
        members = {md.member_id: md for md in r.model.members}
        self.assertIsNone(members[4].section)
        self.assertFalse(members[4].beta.known)
        self.assertEqual(r.report.status, am.INCOMPLETE)
        self.assertIn("AM602", r.report.codes())

    def test_override_of_member_not_in_geometry_rejected(self):
        doc = complete_doc()
        doc["member_overrides"] = [{"member": 99, "section": "S2"}]
        codes, _ = problem_codes(doc)
        self.assertEqual(codes, ["DF204"])

    def test_duplicate_override_rejected(self):
        doc = complete_doc()
        doc["member_overrides"] = [{"member": 2, "section": "S2"}, {"member": 2, "beta": unknown()}]
        codes, _ = problem_codes(doc)
        self.assertEqual(codes, ["DF205"])

    def test_unknown_group_rejected(self):
        doc = complete_doc()
        doc["group_assignments"].append(group("ARCH"))
        codes, _ = problem_codes(doc)
        self.assertEqual(codes, ["DF201"])

    def test_missing_group_rejected(self):
        doc = complete_doc()
        del doc["group_assignments"][2]
        codes, err = problem_codes(doc)
        self.assertEqual(codes, ["DF203"])
        self.assertIn("TIE", str(err))

    def test_duplicate_group_rejected(self):
        doc = complete_doc()
        doc["group_assignments"].append(group("WEB"))
        codes, _ = problem_codes(doc)
        self.assertEqual(codes, ["DF202"])

    def test_geometry_and_groups_must_agree(self):
        with self.assertRaises(ValueError):
            wdf.load_text(json.dumps(complete_doc()), GEO, {1: "CHORD"})


# ======================================================================= incomplete
class IncompleteDefinitions(unittest.TestCase):
    def all_unknown_doc(self):
        doc = complete_doc()
        doc["materials"][0].update(E=unknown(), G=unknown(), density=unknown())
        for s in doc["sections"]:
            s.update(A=unknown(), I_strong=unknown(), I_weak=unknown(), J=unknown())
        for g in doc["group_assignments"]:
            g.update(material=None, section=None, beta=unknown(), release_i=["unknown"] * 6,
                     release_j=["unknown"] * 6, provenance=None)
        for s in doc["supports"]:
            s.update(restraints=["unknown"] * 6, provenance=None)
        doc["load_cases"], doc["loads"] = [], []
        return doc

    def test_all_unknown_is_incomplete_not_invalid(self):
        r = load(self.all_unknown_doc())
        self.assertEqual(r.report.status, am.INCOMPLETE)
        self.assertEqual(r.report.errors, [])
        self.assertEqual({d.code for d in r.report.missing},
                         {"AM601", "AM602", "AM603", "AM604", "AM606", "AM608"})

    def test_unknown_values_stay_unknown(self):
        m = load(self.all_unknown_doc()).model
        values = [m.materials[0].E, m.materials[0].G, m.materials[0].density]
        values += [getattr(s, f) for s in m.sections for f in ("A", "I_strong", "I_weak", "J")]
        values += [md.beta for md in m.members]
        self.assertTrue(values)
        for v in values:
            self.assertIsInstance(v, am.SourcedValue)
            self.assertFalse(v.known)
            self.assertIsNone(v.value)
        for md in m.members:
            self.assertIsNone(md.material)
            self.assertIsNone(md.section)
            self.assertEqual(md.release_i + md.release_j, ("unknown",) * 12)
        for s in m.supports:
            self.assertEqual(s.restraints, ("unknown",) * 6)
        self.assertEqual((m.load_cases, m.loads), ((), ()))

    def test_unknown_material_property_is_missing(self):
        doc = complete_doc()
        doc["materials"][0]["G"] = unknown()
        r = load(doc)
        self.assertEqual(r.report.status, am.INCOMPLETE)
        d = [d for d in r.report.missing if d.code == "AM610"]
        self.assertEqual(len(d), 1)
        self.assertIn("G", d[0].message)

    def test_unknown_section_property_is_missing(self):
        doc = complete_doc()
        doc["sections"][0]["J"] = unknown()
        r = load(doc)
        self.assertIn("AM611", r.report.codes())
        self.assertEqual(r.report.status, am.INCOMPLETE)

    def test_unassigned_group_reports_its_members(self):
        doc = complete_doc()
        doc["group_assignments"][2].update(material=None)
        r = load(doc)
        d = [d for d in r.report.missing if d.code == "AM601"][0]
        self.assertEqual(d.ids, (4, 5))

    def test_unknown_restraint_is_missing(self):
        doc = complete_doc()
        doc["supports"][1]["restraints"][4] = "unknown"
        r = load(doc)
        d = [d for d in r.report.missing if d.code == "AM606"][0]
        self.assertIn("RY", d.message)
        self.assertEqual(r.report.status, am.INCOMPLETE)

    def test_no_supports_is_missing(self):
        doc = complete_doc()
        doc["supports"] = []
        self.assertIn("AM607", load(doc).report.codes())

    def test_no_load_cases_is_missing(self):
        doc = complete_doc()
        doc["load_cases"], doc["loads"] = [], []
        r = load(doc)
        self.assertIn("AM608", r.report.codes())
        self.assertEqual(r.report.status, am.INCOMPLETE)

    def test_empty_load_case_warns(self):
        doc = complete_doc()
        doc["loads"] = []
        r = load(doc)
        self.assertIn("AM503", r.report.codes())

    def test_unknown_value_keeps_given_unit(self):
        doc = complete_doc()
        doc["materials"][0]["E"] = {"value": None, "unit": "GPa", "provenance": None}
        E = load(doc).model.materials[0].E
        self.assertFalse(E.known)
        self.assertEqual(E.unit, "GPa")


# ======================================================================= invalid values
class InvalidValues(unittest.TestCase):
    def assertCode(self, doc, code):
        r = load(doc)
        self.assertEqual(r.report.status, am.INVALID)
        self.assertIn(code, [d.code for d in r.report.errors], r.report.to_dict())

    def test_invalid_stress_unit(self):
        doc = complete_doc()
        doc["materials"][0]["E"]["unit"] = "GPA"
        self.assertCode(doc, "AM203")

    def test_invalid_density_unit(self):
        doc = complete_doc()
        doc["materials"][0]["density"]["unit"] = "kg/m^3"
        self.assertCode(doc, "AM203")

    def test_invalid_area_unit(self):
        doc = complete_doc()
        doc["sections"][0]["A"]["unit"] = "m^2"
        self.assertCode(doc, "AM203")

    def test_invalid_inertia_unit(self):
        doc = complete_doc()
        doc["sections"][0]["I_weak"]["unit"] = "m2"          # an area unit, not inertia
        self.assertCode(doc, "AM203")

    def test_missing_unit_on_known_value(self):
        doc = complete_doc()
        doc["sections"][0]["J"]["unit"] = None
        self.assertCode(doc, "AM203")

    def test_invalid_angle_unit(self):
        doc = complete_doc()
        doc["group_assignments"][0]["beta"]["unit"] = "degrees"
        self.assertCode(doc, "AM203")

    def test_invalid_load_unit(self):
        doc = complete_doc()
        doc["loads"][0]["value"]["unit"] = "kN*m"            # a moment unit on a force direction
        self.assertCode(doc, "AM203")

    def test_known_value_without_provenance(self):
        doc = complete_doc()
        doc["materials"][0]["E"]["provenance"] = None
        self.assertCode(doc, "AM204")

    def test_group_assignment_without_provenance(self):
        doc = complete_doc()
        doc["group_assignments"][0]["provenance"] = None
        self.assertCode(doc, "AM204")

    def test_restraint_without_provenance(self):
        doc = complete_doc()
        doc["supports"][0]["provenance"] = None
        self.assertCode(doc, "AM204")

    def test_non_positive_value(self):
        doc = complete_doc()
        doc["materials"][0]["E"]["value"] = -100
        self.assertCode(doc, "AM202")

    def test_invalid_restraint_state(self):
        doc = complete_doc()
        doc["supports"][0]["restraints"][0] = "fixed"
        self.assertCode(doc, "AM402")

    def test_wrong_restraint_count(self):
        doc = complete_doc()
        doc["supports"][0]["restraints"] = ["restrained"] * 5
        self.assertCode(doc, "AM402")

    def test_invalid_release_state(self):
        doc = complete_doc()
        doc["group_assignments"][0]["release_i"][5] = "pinned"
        self.assertCode(doc, "AM401")

    def test_empty_release_list_reaches_validation(self):
        doc = complete_doc()
        doc["group_assignments"][0]["release_i"] = []          # not silently replaced by "unknown"
        self.assertCode(doc, "AM401")

    def test_invalid_load_kind(self):
        doc = complete_doc()
        doc["loads"][0]["kind"] = "gravity"
        self.assertCode(doc, "AM403")


# ======================================================================= references
class MissingReferences(unittest.TestCase):
    def assertCode(self, doc, code, count=None):
        r = load(doc)
        self.assertEqual(r.report.status, am.INVALID)
        found = [d for d in r.report.errors if d.code == code]
        self.assertTrue(found, r.report.to_dict())
        if count is not None:
            self.assertEqual(len(found), count)

    def test_undefined_material(self):
        doc = complete_doc()
        doc["group_assignments"][0]["material"] = "M9"
        self.assertCode(doc, "AM302", count=2)               # both CHORD members

    def test_undefined_section(self):
        doc = complete_doc()
        doc["group_assignments"][1]["section"] = "S9"
        self.assertCode(doc, "AM303", count=1)

    def test_undefined_section_in_override(self):
        doc = complete_doc()
        doc["member_overrides"] = [{"member": 5, "section": "S9"}]
        self.assertCode(doc, "AM303", count=1)

    def test_undefined_load_case(self):
        doc = complete_doc()
        doc["loads"][0]["case"] = "LC9"
        self.assertCode(doc, "AM306")

    def test_support_on_missing_node(self):
        doc = complete_doc()
        doc["supports"][0]["node"] = 99
        self.assertCode(doc, "AM304")

    def test_nodal_load_on_missing_node(self):
        doc = complete_doc()
        doc["loads"][0]["target"] = 99
        self.assertCode(doc, "AM305")

    def test_member_load_on_missing_member(self):
        doc = complete_doc()
        doc["loads"][0].update(kind="member_uniform", direction="Z", target=99,
                               value=val(-2, "kN/m"))
        self.assertCode(doc, "AM305")


# ======================================================================= duplicates
class DuplicateIds(unittest.TestCase):
    def assertCode(self, doc, code):
        r = load(doc)
        self.assertEqual(r.report.status, am.INVALID)
        self.assertIn(code, [d.code for d in r.report.errors])

    def test_duplicate_material(self):
        doc = complete_doc()
        doc["materials"].append(copy.deepcopy(doc["materials"][0]))
        self.assertCode(doc, "AM101")

    def test_duplicate_section(self):
        doc = complete_doc()
        doc["sections"].append(copy.deepcopy(doc["sections"][0]))
        self.assertCode(doc, "AM102")

    def test_duplicate_support(self):
        doc = complete_doc()
        doc["supports"].append(copy.deepcopy(doc["supports"][0]))
        self.assertCode(doc, "AM104")

    def test_duplicate_load_case(self):
        doc = complete_doc()
        doc["load_cases"].append(copy.deepcopy(doc["load_cases"][0]))
        self.assertCode(doc, "AM105")

    def test_duplicate_load(self):
        doc = complete_doc()
        doc["loads"].append(copy.deepcopy(doc["loads"][0]))
        self.assertCode(doc, "AM106")

    def test_invalid_identifier(self):
        doc = complete_doc()
        doc["materials"][0]["id"] = " M1"
        self.assertCode(doc, "AM107")


# ======================================================================= file structure
class FileStructure(unittest.TestCase):
    def codes(self, doc_or_text):
        return problem_codes(doc_or_text)[0]

    def test_not_json(self):
        self.assertEqual(self.codes("{not json"), ["DF101"])

    def test_duplicate_json_key(self):
        text = json.dumps(complete_doc())[:-1] + ', "name": "again"}'
        self.assertEqual(self.codes(text), ["DF101"])

    def test_nan_and_infinity_rejected(self):
        for token in ("NaN", "Infinity", "-Infinity"):
            text = json.dumps(complete_doc()).replace('"value": 100', f'"value": {token}', 1)
            self.assertIn(token, text)
            self.assertEqual(self.codes(text), ["DF101"], token)

    def test_top_level_must_be_object(self):
        self.assertEqual(self.codes("[]"), ["DF102"])

    def test_missing_required_key(self):
        for key in ("format", "frame", "materials", "group_assignments", "member_overrides", "loads"):
            doc = complete_doc()
            del doc[key]
            self.assertIn("DF103", self.codes(doc), key)

    def test_unknown_key_rejected(self):
        doc = complete_doc()
        doc["materials"][0]["Ex"] = val(1, "GPa")
        self.assertEqual(self.codes(doc), ["DF104"])
        doc = complete_doc()
        doc["extra"] = 1
        self.assertEqual(self.codes(doc), ["DF104"])

    def test_wrong_format_version_or_frame(self):
        for key, bad in (("format", "bridge-definitions/2"), ("schema_version", "4.1.0"),
                         ("frame", "REV03_YUP")):
            doc = complete_doc()
            doc[key] = bad
            self.assertEqual(self.codes(doc), ["DF105"], key)

    def test_wrong_types(self):
        cases = [
            lambda d: d["materials"][0]["E"].update(value="200"),        # number as text
            lambda d: d["materials"][0]["E"].update(value=True),         # bool is not a number
            lambda d: d["materials"][0].update(E=200),                   # bare number, no unit object
            lambda d: d["materials"][0].update(id=1),
            lambda d: d["group_assignments"][0].update(release_i="connected"),
            lambda d: d["group_assignments"][0].update(material=7),
            lambda d: d["supports"][0].update(node="1"),
            lambda d: d["supports"][0].update(node=True),
            lambda d: d["loads"][0].update(target=2.0),
            lambda d: d.update(materials={}),
            lambda d: d.update(name=""),
        ]
        for i, change in enumerate(cases):
            doc = complete_doc()
            change(doc)
            self.assertEqual(self.codes(doc), ["DF102"], i)

    def test_provenance_rules(self):
        cases = [
            {"basis": "guess", "source": "x"},
            {"basis": "source", "source": ""},
            {"basis": "source", "source": "   "},
            {"basis": "assumption", "source": "x"},                       # no approval
            {"basis": "assumption", "source": "x", "approved_by": ""},
            {"source": "x"},                                              # basis missing
        ]
        for p in cases:
            doc = complete_doc()
            doc["materials"][0]["E"]["provenance"] = p
            codes = self.codes(doc)
            self.assertTrue(set(codes) <= {"DF106", "DF103"} and codes, (p, codes))

    def test_all_problems_reported_together(self):
        doc = complete_doc()
        doc["frame"] = "XYZ"
        doc["materials"][0]["E"]["unit"] = 5
        doc["group_assignments"].append(group("ARCH"))
        codes, err = problem_codes(doc)
        self.assertEqual(codes, ["DF102", "DF105", "DF201"])
        self.assertEqual(len(err.problems), 3)
        for p in err.problems:
            self.assertTrue(p.location and p.message)

    def test_unreadable_file(self):
        with tempfile.TemporaryDirectory() as d:
            missing = Path(d) / "none.json"
            with self.assertRaises(wdf.DefinitionsFileError) as ctx:
                wdf.load_file(missing, GEO, GROUPS)
            self.assertEqual(ctx.exception.problems[0].code, "DF100")
            bad = Path(d) / "bad.json"
            bad.write_bytes(b"\xff\xfe\x00")
            with self.assertRaises(wdf.DefinitionsFileError) as ctx:
                wdf.load_file(bad, GEO, GROUPS)
            self.assertEqual(ctx.exception.problems[0].code, "DF100")


# ======================================================================= bridge template
class BridgeTemplate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import workbench_core as wc
        cls.data = wc.load_bridge()
        cls.rows_before = copy.deepcopy(cls.data.member_rows)
        cls.result = wdf.load_for_bridge(wdf.TEMPLATE_PATH, cls.data)
        cls.doc = json.loads(wdf.TEMPLATE_PATH.read_text(encoding="utf-8"))

    def test_template_file_matches_generator(self):
        self.assertEqual(wdf.TEMPLATE_PATH.read_text(encoding="utf-8"), wdf.template_text(self.data))

    def test_template_is_incomplete_without_errors(self):
        r = self.result.report
        self.assertEqual(r.status, am.INCOMPLETE)
        self.assertEqual(r.errors, [])
        self.assertEqual({d.code for d in r.missing}, {"AM601", "AM602", "AM603", "AM604", "AM606", "AM608"})
        self.assertEqual({d.code for d in r.warnings}, {"AM504"})       # placeholders not yet used

    def test_all_eleven_groups_listed_once(self):
        names = [g["group"] for g in self.doc["group_assignments"]]
        self.assertEqual(len(names), 11)
        self.assertEqual(sorted(names), sorted(set(self.data.groups)))
        self.assertEqual(names, sorted(names))

    def test_expands_to_all_852_members(self):
        m = self.result.model
        self.assertEqual(len(m.members), 852)
        self.assertEqual([md.member_id for md in m.members], sorted(self.data.member_rows))
        d = [d for d in self.result.report.missing if d.code == "AM601"][0]
        self.assertEqual(len(d.ids), 852)
        for md in m.members:
            self.assertIn(f"group {self.data.member_rows[md.member_id]['group']}", md.note)

    def test_group_notes_give_member_counts(self):
        for g in self.doc["group_assignments"]:
            self.assertIn(f"{self.data.groups[g['group']]} members", g["note"])

    def test_four_supports_with_unknown_restraints(self):
        sup = self.result.model.supports
        self.assertEqual([s.node_id for s in sup], [204, 232, 262, 290])
        for s in sup:
            self.assertEqual(s.restraints, ("unknown",) * 6)
            self.assertIsNone(s.provenance)
            self.assertIn("TBD", s.note)
        self.assertEqual(len([d for d in self.result.report.missing if d.code == "AM606"]), 4)

    def test_every_engineering_value_is_null(self):
        values, provs = [], []

        def walk(o):
            if isinstance(o, dict):
                if "value" in o:
                    values.append(o["value"])
                if "provenance" in o:
                    provs.append(o["provenance"])
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(self.doc)
        self.assertGreater(len(values), 50)
        self.assertTrue(all(v is None for v in values))
        self.assertTrue(all(p is None for p in provs))
        for g in self.doc["group_assignments"]:
            self.assertIsNone(g["material"])
            self.assertIsNone(g["section"])
            self.assertEqual(g["release_i"] + g["release_j"], ["unknown"] * 12)

    def test_no_load_cases_or_overrides(self):
        self.assertEqual((self.doc["load_cases"], self.doc["loads"], self.doc["member_overrides"]),
                         ([], [], []))
        self.assertEqual(self.result.assumptions, ())

    def test_template_frame_and_format(self):
        self.assertEqual((self.doc["format"], self.doc["frame"], self.doc["schema_version"]),
                         ("bridge-definitions/1", "BRIDGE_ZUP", am.SCHEMA_VERSION))
        self.assertEqual(self.result.frame, "BRIDGE_ZUP")

    def test_template_is_plain_ascii_json(self):
        raw = wdf.TEMPLATE_PATH.read_bytes()
        raw.decode("ascii")
        self.assertNotIn(b"\r\n", raw)
        self.assertTrue(raw.endswith(b"\n"))

    def test_source_geometry_not_modified(self):
        self.assertEqual(self.data.member_rows, self.rows_before)

    def test_bridge_member_groups(self):
        self.assertEqual(self.result.member_groups,
                         {mid: r["group"] for mid, r in self.data.member_rows.items()})


# ======================================================================= command line
class CommandLine(unittest.TestCase):
    def run_main(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = wdf.main(list(argv))
        return code, out.getvalue()

    def test_check_template(self):
        code, out = self.run_main("check", str(wdf.TEMPLATE_PATH))
        self.assertEqual(code, 1)
        self.assertIn("INCOMPLETE", out)
        self.assertIn("AM601", out)
        self.assertIn("852", out)

    def test_template_command_writes_new_file_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "new.json"
            code, _ = self.run_main("template", str(p))
            self.assertEqual(code, 0)
            self.assertEqual(p.read_text(encoding="utf-8"), wdf.TEMPLATE_PATH.read_text(encoding="utf-8"))
            p.write_text("keep", encoding="utf-8")
            code, out = self.run_main("template", str(p))
            self.assertEqual(code, 2)
            self.assertIn("exists", out)
            self.assertEqual(p.read_text(encoding="utf-8"), "keep")

    def test_check_reports_file_problems(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "bad.json"
            p.write_text("{", encoding="utf-8")
            code, out = self.run_main("check", str(p))
        self.assertEqual(code, 2)
        self.assertIn("DF101", out)

    def test_usage(self):
        code, out = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("usage", out.lower())


# ======================================================================= isolation
class Isolation(unittest.TestCase):
    def test_imports(self):
        import ast
        tree = ast.parse((DEV / "workbench_definitions_file.py").read_text(encoding="utf-8"))
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
        self.assertLessEqual(mods, {"__future__", "argparse", "json", "math", "sys", "dataclasses",
                                    "pathlib", "typing", "workbench_analysis_model",
                                    "workbench_frame_conversion", "workbench_core"})
        self.assertFalse([m for m in mods if m.startswith("frame_solver")])

    def test_loading_does_not_import_solver(self):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, r'%s');"
                "import workbench_core as wc, workbench_definitions_file as w;"
                "w.load_for_bridge(w.TEMPLATE_PATH, wc.load_bridge());"
                "print(sorted(m for m in sys.modules if m.startswith('frame_solver')))" % DEV)
        out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                             timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[]")

    def test_frozen_files_unchanged(self):
        sha = lambda p: hashlib.sha256((DEV / p).read_bytes()).hexdigest()  # noqa: E731
        self.assertEqual(sha("workbench_analysis_model.py"), AM_SHA256)
        recorded = {}
        for line in CHECKPOINT.read_text(encoding="utf-8").splitlines():
            h, rel = line.split(" *", 1)
            recorded[rel] = h
        frozen = sorted(r for r in recorded if r.startswith("frame_solver_"))
        self.assertEqual(len(frozen), 6)
        # 2026-11-06 Benchmark Model Mode: workbench_core.py now changes by design (approved
        # synthetic-geometry loader); its bridge path is covered by test_workbench_benchmark_mode.
        for rel in frozen + ["workbench_benchmark_library.py", "workbench_frame_conversion.py",
                             "workbench_definitions.py"]:
            self.assertEqual(sha(rel), recorded[rel], rel)


if __name__ == "__main__":
    unittest.main()
