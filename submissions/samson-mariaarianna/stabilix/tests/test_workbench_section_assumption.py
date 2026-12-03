"""Section assumption SC1 (hypothetical sections) on R1 + C1 + SA1 + MA1 (2026-11-07).

Section properties are re-derived here by methods independent of the module:
closed-form plate formulas, raster integration on a grid, and (for every closed box) a
finite-difference Prandtl stress-function torsion solution.  No releases, loads or analysis.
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

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy import ndimage

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_analysis_model as am  # noqa: E402
import workbench_beta_convention as bc  # noqa: E402
import workbench_material_assumption as ma  # noqa: E402
import workbench_section_assumption as sc  # noqa: E402
import workbench_support_assumption as sa  # noqa: E402

SC1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1_SC1.definitions.json"
MA1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1_MA1.definitions.json"
SA1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1_C1_SA1.definitions.json"
C1_FILE = DEV / "definitions" / "sydney_harbour_bridge_R1.definitions.json"
GROUP_SECTION = {"ARCH_CHORD": "SC_ARCH_CHORD_LOWER", "ARCH_WEB": "SC_ARCH_VERTICAL",
                 "ARCH_DIAGONAL": "SC_ARCH_DIAGONAL", "ARCH_TRANSVERSE": "SC_ARCH_TRANSVERSE",
                 "ARCH_LATERAL": "SC_ARCH_LATERAL", "DECK_PLAN_BRACE": "SC_DECK_PLAN_BRACE",
                 "HANGER": "SC_HANGER", "SPANDREL_POST": "SC_SPANDREL_POST", "DECK_CHORD": "SC_DECK_TRUSS_CHORD",
                 "DECK_WEB": "SC_DECK_TRUSS_WEB", "FLOOR_BEAM": "SC_FLOOR_BEAM"}
UPPER = [m for m in range(483, 511)] + [m for m in range(625, 653)]
STRINGER = [m for m in range(29, 57)] + [m for m in range(57, 85)] + [m for m in range(85, 113)]
MEMBERS_PER_SECTION = {"SC_ARCH_CHORD_LOWER": 56, "SC_ARCH_CHORD_UPPER": 56, "SC_ARCH_DIAGONAL": 56,
                       "SC_ARCH_LATERAL": 56, "SC_ARCH_TRANSVERSE": 58, "SC_ARCH_VERTICAL": 58,
                       "SC_DECK_PLAN_BRACE": 28, "SC_DECK_STRINGER": 84, "SC_DECK_TRUSS_CHORD": 112,
                       "SC_DECK_TRUSS_WEB": 114, "SC_FLOOR_BEAM": 116, "SC_HANGER": 46, "SC_SPANDREL_POST": 12}
# values from the approved revised audit (rounded as reported there)
AUDIT = {"SC_ARCH_CHORD_LOWER": (0.47560, 0.18798, 0.079702, 0.15481),
         "SC_ARCH_CHORD_UPPER": (0.17946, 0.023151, 0.016650, 0.026402),
         "SC_ARCH_VERTICAL": (0.08750, 0.013081, 0.0092682, 0.016313),
         "SC_ARCH_DIAGONAL": (0.08750, 0.013081, 0.0092682, 0.016313),
         "SC_SPANDREL_POST": (0.10440, 0.015447, 0.010924, 0.019237),
         "SC_DECK_TRUSS_CHORD": (0.06750, 0.0062641, 0.0040016, 0.0073549),
         "SC_ARCH_TRANSVERSE": (0.04020, 0.0070859, 0.00052116, 6.3413e-6),
         "SC_ARCH_LATERAL": (0.024720, 0.0016900, 0.00030383, 2.6554e-6),
         "SC_DECK_PLAN_BRACE": (0.024720, 0.0016900, 0.00030383, 2.6554e-6),
         "SC_DECK_STRINGER": (0.070720, 0.029403, 0.0014405, 2.6464e-5),
         "SC_DECK_TRUSS_WEB": (0.021520, 0.0010195, 0.00021340, 2.3311e-6),
         "SC_FLOOR_BEAM": (0.19900, 0.32063, 0.0068304, 2.7066e-4),
         "SC_HANGER": (0.08100, 1.36687e-5, 1.36687e-5, 5.2953e-5)}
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
    global BEFORE, DOC, MA1, V, SECT
    BEFORE = snapshot()
    DOC = json.loads(SC1_FILE.read_text(encoding="utf-8"))
    MA1 = json.loads(MA1_FILE.read_text(encoding="utf-8"))
    V = sc.validate()
    SECT = {s["id"]: s for s in DOC["sections"]}


# ---------------------------------------------------------------- independent calculators
def cf_box(D, B, tf, tw, n):
    """Closed-form plate formulas (different code path from the module's composite sums)."""
    hw = D - 2 * tf
    A = 2 * B * tf + n * hw * tw
    Is = 2 * (B * tf ** 3 / 12 + B * tf * ((D - tf) / 2) ** 2) + n * tw * hw ** 3 / 12
    zs = [-(B - tw) / 2 + k * (B - tw) / (n - 1) for k in range(n)]
    Iw = 2 * tf * B ** 3 / 12 + sum(hw * tw ** 3 / 12 + hw * tw * z ** 2 for z in zs)
    return A, Is, Iw


def cf_i(D, B, tf, tw):
    hw = D - 2 * tf
    return 2 * B * tf + hw * tw, (B * D ** 3 - (B - tw) * hw ** 3) / 12, 2 * tf * B ** 3 / 12 + hw * tw ** 3 / 12


def raster(rects, h):
    y0, y1 = min(r[0] for r in rects), max(r[1] for r in rects)
    z0, z1 = min(r[2] for r in rects), max(r[3] for r in rects)
    ny, nz = int(round((y1 - y0) / h)) + 6, int(round((z1 - z0) / h)) + 6
    Y, Z = np.meshgrid(y0 - 3 * h + (np.arange(ny) + 0.5) * h, z0 - 3 * h + (np.arange(nz) + 0.5) * h, indexing="ij")
    m = np.zeros(Y.shape, bool)
    for a, b, c, d in rects:
        m |= (Y >= a) & (Y < b) & (Z >= c) & (Z < d)
    return Y, Z, m


def raster_props(rects, h):
    Y, Z, m = raster(rects, h)
    dA = h * h
    A = m.sum() * dA
    return A, ((Y ** 2)[m]).sum() * dA, ((Z ** 2)[m]).sum() * dA


def fd_torsion(rects, h):
    """Prandtl stress function, phi = 0 outside, one unknown constant per enclosed hole;
    stationarity of 4 sum(phi) dA - |grad phi|^2 -> J = 2 sum(phi) dA (G theta' = 1)."""
    _, _, mat = raster(rects, h)
    lab, nlab = ndimage.label(~mat)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]]))) - {0}
    dof = -np.ones(mat.shape, int)
    nd = int(mat.sum())
    dof[mat] = np.arange(nd)
    holes = [k for k in range(1, nlab + 1) if k not in border]
    for j, k in enumerate(holes):
        dof[lab == k] = nd + j
    n = nd + len(holes)
    w = np.zeros(n)
    np.add.at(w, dof[dof >= 0], 1.0)
    diag = np.zeros(n)
    rows, cols = [], []
    for axis in (0, 1):
        a = dof[:-1, :] if axis == 0 else dof[:, :-1]
        b = dof[1:, :] if axis == 0 else dof[:, 1:]
        a, b = a.ravel(), b.ravel()
        both = (a >= 0) & (b >= 0) & (a != b)
        np.add.at(diag, a[both], 1.0)
        np.add.at(diag, b[both], 1.0)
        rows += [a[both], b[both]]
        cols += [b[both], a[both]]
        np.add.at(diag, a[(a >= 0) & (b < 0)], 1.0)
        np.add.at(diag, b[(b >= 0) & (a < 0)], 1.0)
    r = np.concatenate(rows + [np.arange(n)])
    c = np.concatenate(cols + [np.arange(n)])
    v = np.concatenate([-np.ones(sum(len(x) for x in rows)), diag])
    phi = spla.spsolve(sp.coo_matrix((v, (r, c)), shape=(n, n)).tocsc(), 2 * h * h * w)
    return float(2 * h * h * (phi * w).sum()), len(holes)


class IndependentProperties(unittest.TestCase):
    def test_closed_form_formulas_match_composite(self):
        for sid, (kind, d, _) in sc.SECTION_DIMS.items():
            c = sc.compute(sid)
            if kind == "box":
                ref = cf_box(*d[:4], int(d[4]))
            elif kind == "I":
                ref = cf_i(*d)
            else:
                b, t, s = d
                ref = (2 * b * t, 2 * (b * t ** 3 / 12 + b * t * (s / 2) ** 2), 2 * t * b ** 3 / 12)
            for got, exp in zip((c["A"], c["I_strong"], c["I_weak"]), ref):
                self.assertAlmostEqual(got / exp, 1.0, places=12, msg=sid)

    def test_raster_integration(self):
        for sid, (kind, d, _) in sc.SECTION_DIMS.items():
            c = sc.compute(sid)
            tmin = min(d[2], d[3]) if kind in ("box", "I") else d[1]
            A, Is, Iw = raster_props(sc.rectangles(kind, d), tmin / 20)
            for got, exp in ((A, c["A"]), (Is, c["I_strong"]), (Iw, c["I_weak"])):
                self.assertLess(abs(got - exp) / exp, 0.03, sid)

    def test_box_torsion_by_finite_differences(self):
        for sid, (kind, d, _) in sc.SECTION_DIMS.items():
            if kind != "box":
                continue
            t = min(d[2], d[3])
            rects = sc.rectangles(kind, d)
            j1, holes = fd_torsion(rects, t / 5)
            j2, _ = fd_torsion(rects, t / 10)
            j = 2 * j2 - j1
            self.assertEqual(holes, int(d[4]) - 1, sid)
            self.assertLess(abs(j - sc.compute(sid)["J"]) / sc.compute(sid)["J"], 0.03, sid)

    def test_single_cell_bredt_and_multicell_beats_outer_cell(self):
        for sid, (kind, d, _) in sc.SECTION_DIMS.items():
            if kind != "box":
                continue
            D, B, tf, tw, n = d
            outer = 4 * ((B - tw) * (D - tf)) ** 2 / (2 * (B - tw) / tf + 2 * (D - tf) / tw)
            J = sc.compute(sid)["J"]
            if n == 2:
                self.assertAlmostEqual(J / outer, 1.0, places=12)
            else:
                self.assertGreater(J, outer * 1.04)                      # inner webs add 4-6 %

    def test_open_section_formula(self):
        for sid, (kind, d, _) in sc.SECTION_DIMS.items():
            if kind == "I":
                D, B, tf, tw = d
                exp = 2 * B * tf ** 3 / 3 * (1 - 0.63 * tf / B) + (D - 2 * tf) * tw ** 3 / 3
                self.assertAlmostEqual(sc.compute(sid)["J"] / exp, 1.0, places=12)

    def test_values_match_the_approved_audit(self):
        for sid, exp in AUDIT.items():
            got = tuple(SECT[sid][k]["value"] for k in ("A", "I_strong", "I_weak", "J"))
            for g, e in zip(got, exp):
                self.assertLess(abs(g - e) / e, 1e-4, (sid, g, e))
        self.assertEqual(sorted(SECT), sorted(AUDIT))

    def test_symmetry_positive_and_order(self):
        for sid in sc.SECTION_DIMS:
            kind, d, _ = sc.SECTION_DIMS[sid]
            A, Is, Iw, yc, zc, Iyz = sc.composite(sc.rectangles(kind, d))
            self.assertEqual((yc, zc, Iyz), (0.0, 0.0, 0.0), sid)
            vals = [SECT[sid][k]["value"] for k in ("A", "I_strong", "I_weak", "J")]
            self.assertTrue(all(v > 0 for v in vals), sid)
            self.assertGreaterEqual(vals[1], vals[2], sid)
            if kind == "box":
                self.assertGreater(d[0], d[1], f"{sid}: depth must exceed width in the C1 plane")
        self.assertLessEqual(sc.SECTION_DIMS["SC_ARCH_CHORD_UPPER"][1][1],
                             0.9 * sc.SECTION_DIMS["SC_ARCH_CHORD_UPPER"][1][0] + 1e-12)


class Hanger(unittest.TestCase):
    def test_ha_values_exact(self):
        s = SECT["SC_HANGER"]
        self.assertEqual((s["A"]["value"], s["I_strong"]["value"], s["I_weak"]["value"], s["J"]["value"]),
                         (0.08100, 1.36687e-5, 1.36687e-5, 5.2953e-5))
        for k in ("A", "I_strong", "I_weak", "J"):
            self.assertEqual(s[k]["unit"], "m2" if k == "A" else "m4")

    def test_derivation_agrees_within_rounding(self):
        d = sc.hanger_derivation()
        for k, v in sc.HANGER_HA.items():
            self.assertLess(abs(d[k] - v) / v, 1e-5, k)

    def test_surrogate_labelled(self):
        s = SECT["SC_HANGER"]
        for k in ("I_strong", "I_weak", "J"):
            self.assertIn("NUMERICAL SURROGATE, not a verified physical property", s[k]["provenance"]["note"])
        self.assertIn("best-founded", s["A"]["provenance"]["note"])
        self.assertIn("numerical surrogates", DOC["description"])


class Assignments(unittest.TestCase):
    def test_groups(self):
        self.assertEqual({g["group"]: g["section"] for g in DOC["group_assignments"]}, GROUP_SECTION)

    def test_overrides_exact_and_from_geometry(self):
        nodes, members, _ = bc.r1_geometry()
        sec_over = {o["member"]: o["section"] for o in DOC["member_overrides"] if "section" in o}
        self.assertEqual(sorted(m for m, s in sec_over.items() if s == "SC_ARCH_CHORD_UPPER"), UPPER)
        self.assertEqual(sorted(m for m, s in sec_over.items() if s == "SC_DECK_STRINGER"), STRINGER)
        self.assertEqual((len(UPPER), len(STRINGER), len(sec_over)), (56, 84, 140))
        low = lambda x: 16 + 99.7 * 4 * x / 503 * (1 - x / 503)  # noqa: E731
        self.assertEqual(UPPER, sorted(m for m, (i, j, g) in members.items()
                                       if g == "ARCH_CHORD" and abs(nodes[i][2] - low(nodes[i][0])) > 1e-3))
        self.assertEqual(STRINGER, sorted(m for m, (i, j, g) in members.items()
                                          if g == "DECK_CHORD" and abs(nodes[i][1]) < 24.5))

    def test_every_member_exactly_one_section(self):
        self.assertTrue(V.ok, V.problems)
        self.assertEqual(dict(V.member_sections), MEMBERS_PER_SECTION)
        self.assertEqual(sum(V.member_sections.values()), 852)
        members = [o["member"] for o in DOC["member_overrides"]]
        self.assertEqual(len(members), len(set(members)))                 # one override entry per member

    def test_status(self):
        self.assertEqual(V.report_status, am.INCOMPLETE)
        self.assertEqual(set(V.report_codes), {"AM604", "AM608"})

    def test_c1_sa1_ma1_preserved(self):
        b = bc.validate(SC1_FILE)
        self.assertTrue(b.ok)
        self.assertEqual(b.members_checked, 852)
        self.assertEqual(DOC["supports"], MA1["supports"])
        self.assertEqual(DOC["materials"], MA1["materials"])
        self.assertEqual([g["material"] for g in DOC["group_assignments"]], ["STEEL_NOMINAL"] * 11)
        self.assertEqual([g["beta"] for g in DOC["group_assignments"]], [g["beta"] for g in MA1["group_assignments"]])
        self.assertEqual([o for o in DOC["member_overrides"] if "beta" in o], MA1["member_overrides"])
        self.assertEqual((DOC["load_cases"], DOC["loads"]), ([], []))

    def test_earlier_stage_files_unchanged(self):
        self.assertEqual(ma.text(), MA1_FILE.read_text(encoding="utf-8"))
        self.assertEqual(sa.text(), SA1_FILE.read_text(encoding="utf-8"))
        self.assertEqual(bc.text(), C1_FILE.read_text(encoding="utf-8"))


class Generation(unittest.TestCase):
    def test_deterministic_and_matches_file(self):
        self.assertEqual(sc.text(), sc.text())
        self.assertEqual(sc.text(), SC1_FILE.read_text(encoding="utf-8"))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(sc.main(["verify"]), 0)
        self.assertIn("INCOMPLETE", out.getvalue())

    def test_write_never_overwrites_a_different_file(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "d.json"
            sc.write(p)
            self.assertEqual(p.read_bytes(), SC1_FILE.read_bytes())
            sc.write(p)
            p.write_text("{}", encoding="utf-8")
            with self.assertRaises(sc.SectionError):
                sc.write(p)
            self.assertEqual(p.read_text(encoding="utf-8"), "{}")

    def test_refuses_a_changed_ma1_input(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "ma1.json"
            shutil.copy(MA1_FILE, p)
            p.write_text(p.read_text(encoding="utf-8").replace('"value": 200,', '"value": 210,', 1), encoding="utf-8")
            with mock.patch.object(sc, "IN_PATH", p):
                with self.assertRaises(sc.SectionError):
                    sc.definitions()

    def test_overlapping_or_degenerate_plates_rejected(self):
        with self.assertRaises(sc.SectionError):
            sc.composite([(0, 1, 0, 1), (0.5, 1.5, 0.5, 1.5)])
        with self.assertRaises(sc.SectionError):
            sc.composite([(0, 0, 0, 1)])


class InvalidInput(unittest.TestCase):
    def bad(self, mutate, fragment):
        doc = copy.deepcopy(DOC)
        mutate(doc)
        v = sc.validate_document(doc)
        self.assertFalse(v.ok)
        self.assertTrue(any(fragment in p for p in v.problems), v.problems)

    def sec(self, sid):
        return lambda d: next(s for s in d["sections"] if s["id"] == sid)

    def test_invalid_properties(self):
        for value, frag in ((0.0, "must be positive"), (-0.1, "must be positive"), (float("nan"), "finite"),
                            (float("inf"), "finite"), ("0.4756", "not a finite number"), (True, "not a finite number"),
                            (None, "not a finite number"), (0.4757, "differs from the approved")):
            self.bad(lambda d, v=value: self.sec("SC_ARCH_CHORD_LOWER")(d)["A"].update(value=v), frag)
        self.bad(lambda d: self.sec("SC_HANGER")(d)["J"].update(value=5.29527e-5), "differs from the approved")

    def test_units(self):
        self.bad(lambda d: self.sec("SC_FLOOR_BEAM")(d)["A"].update(unit="mm2"), "must be exactly 'm2'")
        self.bad(lambda d: self.sec("SC_FLOOR_BEAM")(d)["I_strong"].update(unit="cm4"), "must be exactly 'm4'")

    def test_order_and_records(self):
        def swap(d):
            s = self.sec("SC_DECK_STRINGER")(d)
            s["I_strong"]["value"], s["I_weak"]["value"] = s["I_weak"]["value"], s["I_strong"]["value"]
        self.bad(swap, "I_strong < I_weak")
        self.bad(lambda d: self.sec("SC_DECK_STRINGER")(d).pop("J"), "J missing")
        self.bad(lambda d: d["sections"].pop(), "exactly the 13")
        self.bad(lambda d: d["sections"].append(dict(copy.deepcopy(d["sections"][0]), id="SC_EXTRA")), "exactly the 13")

    def test_provenance(self):
        self.bad(lambda d: self.sec("SC_ARCH_VERTICAL")(d)["A"]["provenance"].pop("approved_by"), "provenance")
        self.bad(lambda d: self.sec("SC_HANGER")(d)["J"]["provenance"].update(note="NOT a verified section"),
                 "numerical surrogate")
        self.bad(lambda d: d["group_assignments"][0].update(provenance=None), "assignment provenance")

    def test_assignments(self):
        self.bad(lambda d: d["group_assignments"][0].update(section="SC_FLOOR_BEAM"), "expected")
        self.bad(lambda d: d["group_assignments"][0].update(material=None), "MA1 material changed")
        self.bad(lambda d: d["member_overrides"].append({"member": 1, "section": "SC_DECK_STRINGER"}), "140 approved")
        self.bad(lambda d: d.update(member_overrides=[o for o in d["member_overrides"] if o["member"] != 483]),
                 "140 approved")
        self.bad(lambda d: next(o for o in d["member_overrides"] if o["member"] == 29).update(section="SC_FLOOR_BEAM"),
                 "140 approved")
        self.bad(lambda d: next(o for o in d["member_overrides"] if o["member"] == 29).update(material="X"),
                 "must not set material")

    def test_earlier_stages_and_scope(self):
        self.bad(lambda d: d["supports"][0]["restraints"].__setitem__(4, "restrained"), "SA1 supports changed")
        self.bad(lambda d: d["materials"][0]["E"].update(value=210), "MA1 materials changed")
        self.bad(lambda d: next(o for o in d["member_overrides"] if "beta" in o)["beta"].update(value=0.0),
                 "C1 beta overrides changed")
        self.bad(lambda d: d.update(load_cases=[{"id": "SW", "provenance": None}]), "no load case or load")


class Runner(unittest.TestCase):
    def test_rejected_before_the_solver(self):
        import frame_solver_model as fsm
        import frame_solver_solve as fss
        import workbench_analysis_runner as war
        geo = war.load_geometry_file(bc.R1_GEOMETRY)
        with mock.patch.object(fsm, "from_definitions") as fd, mock.patch.object(fss, "solve_static") as ss:
            doc = war.run(SC1_FILE, geo, "SW")
        fd.assert_not_called()
        ss.assert_not_called()
        self.assertEqual(doc["status"], "REJECTED")
        self.assertIsNone(doc["results"])
        codes = {d["code"] for d in doc["diagnostics"]}
        self.assertIn("RN101", codes)
        self.assertTrue({"AM604", "AM608"} <= codes)
        self.assertFalse({"AM601", "AM602", "AM603", "AM606"} & codes)


class ZZNoWrites(unittest.TestCase):
    def test_sources_and_protected_unchanged(self):
        self.assertEqual(snapshot(), BEFORE)
        self.assertNotIn("workbench_section_assumption", (DEV / "bridge_workbench.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
