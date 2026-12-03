"""Tests for the bridge (Z-up) <-> solver (REV03_YUP) frame conversion (2026-11-06,
written before the module).

Bridge source frame: X along the bridge, Y transverse, Z vertical up.
Solver frame REV03_YUP: right-handed, Y vertical up.
Conversion (solver = R . bridge):  Xs = Xb,  Ys = Zb,  Zs = -Yb   (det R = +1).
Synthetic values only; no analysis is run.  The module must not import any
frame_solver_* module, and the frozen solver files must be unchanged.
"""
from __future__ import annotations

import hashlib
import itertools
import math
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
DEV = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DEV))

import workbench_frame_conversion as fc  # noqa: E402

SAMPLES = [(0.0, 0.0, 0.0), (1.0, 2.0, 3.0), (-4.5, 0.25, 7.0), (503.0, -24.5, 134.0),
           (1e-12, -3e9, 0.5), (-0.0, 6.0, -2.0)]
CHECKPOINT = DEV / "_backups" / "2026-11-05_disp_v1_complete_checkpoint" / "MANIFEST.sha256"


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def det3(m):
    return dot(m[0], cross(m[1], m[2]))


class Matrix(unittest.TestCase):
    def test_matrix_and_frames(self):
        self.assertEqual(fc.BRIDGE_TO_SOLVER, ((1, 0, 0), (0, 0, 1), (0, -1, 0)))
        self.assertEqual(fc.SOLVER_TO_BRIDGE, ((1, 0, 0), (0, 0, -1), (0, 1, 0)))
        self.assertEqual(fc.SOLVER_FRAME, "REV03_YUP")
        self.assertEqual(fc.BRIDGE_FRAME, "BRIDGE_ZUP")

    def test_proper_rotation(self):
        for m in (fc.BRIDGE_TO_SOLVER, fc.SOLVER_TO_BRIDGE):
            self.assertEqual(det3(m), 1)                                    # right-handed, no mirror
        product = [[sum(fc.SOLVER_TO_BRIDGE[i][k] * fc.BRIDGE_TO_SOLVER[k][j] for k in range(3))
                    for j in range(3)] for i in range(3)]
        self.assertEqual(product, [[1, 0, 0], [0, 1, 0], [0, 0, 1]])        # inverse = transpose

    def test_functions_agree_with_the_matrix(self):
        for v in SAMPLES:
            expect = tuple(dot(row, v) for row in fc.BRIDGE_TO_SOLVER)
            self.assertEqual(fc.coords_to_solver(v), expect)


class Axes(unittest.TestCase):
    def test_origin_unchanged(self):
        self.assertEqual(fc.coords_to_solver((0.0, 0.0, 0.0)), (0.0, 0.0, 0.0))
        self.assertEqual(fc.coords_to_bridge((0.0, 0.0, 0.0)), (0.0, 0.0, 0.0))

    def test_each_axis(self):
        cases = {(1, 0, 0): (1, 0, 0), (-1, 0, 0): (-1, 0, 0),      # along the bridge: unchanged
                 (0, 1, 0): (0, 0, -1), (0, -1, 0): (0, 0, 1),      # transverse -> -/+ solver Z
                 (0, 0, 1): (0, 1, 0), (0, 0, -1): (0, -1, 0)}      # up -> solver +Y (vertical)
        for b, s in cases.items():
            self.assertEqual(fc.coords_to_solver(tuple(float(c) for c in b)), tuple(float(c) for c in s), b)
            self.assertEqual(fc.coords_to_bridge(tuple(float(c) for c in s)), tuple(float(c) for c in b), s)

    def test_gravity_points_down_in_both(self):
        self.assertEqual(fc.force_to_solver((0.0, 0.0, -9.81)), (0.0, -9.81, 0.0))

    def test_magnitude_preserved(self):
        for v in SAMPLES:                                   # fsum: exact, independent of order
            self.assertEqual(math.fsum(c * c for c in fc.coords_to_solver(v)), math.fsum(c * c for c in v))

    def test_right_handedness_preserved(self):
        e = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
        ex, ey, ez = (fc.coords_to_solver(v) for v in e)
        self.assertEqual(cross(ex, ey), ez)
        self.assertEqual(det3((ex, ey, ez)), 1.0)
        for a, b in itertools.product(SAMPLES[1:4], repeat=2):              # R(a x b) = Ra x Rb
            self.assertEqual(fc.coords_to_solver(cross(a, b)),
                             cross(fc.coords_to_solver(a), fc.coords_to_solver(b)))

    def test_round_trips_exact(self):
        for v in SAMPLES:
            for to_s, to_b in ((fc.coords_to_solver, fc.coords_to_bridge),
                               (fc.force_to_solver, fc.force_to_bridge),
                               (fc.moment_to_solver, fc.moment_to_bridge),
                               (fc.translation_to_solver, fc.translation_to_bridge),
                               (fc.rotation_to_solver, fc.rotation_to_bridge)):
                self.assertEqual(to_b(to_s(v)), v)
                self.assertEqual(to_s(to_b(v)), v)
        v6 = (1.0, -2.0, 3.0, 0.1, -0.2, 0.3)
        self.assertEqual(fc.nodal6_to_bridge(fc.nodal6_to_solver(v6)), v6)
        self.assertEqual(fc.nodal6_to_solver(fc.nodal6_to_bridge(v6)), v6)


class ForcesAndMoments(unittest.TestCase):
    def test_force_components(self):
        self.assertEqual(fc.force_to_solver((10.0, 20.0, -30.0)), (10.0, -30.0, -20.0))

    def test_moment_is_r_cross_f_in_both_frames(self):
        for r, f in itertools.product(SAMPLES[1:4], [(0.0, 0.0, -1000.0), (250.0, -40.0, 5.0)]):
            m_bridge = cross(r, f)
            m_solver = cross(fc.coords_to_solver(r), fc.force_to_solver(f))
            self.assertEqual(fc.moment_to_solver(m_bridge), m_solver)

    def test_torque_about_vertical(self):
        self.assertEqual(fc.moment_to_solver((0.0, 0.0, 5.0)), (0.0, 5.0, 0.0))    # MZ_b -> MY_s


class TranslationsAndRotations(unittest.TestCase):
    def test_small_rotation_displacement_consistent(self):
        theta, r = (0.001, -0.002, 0.003), (12.0, -3.0, 40.0)
        u_bridge = cross(theta, r)                                         # u = theta x r
        u_solver = cross(fc.rotation_to_solver(theta), fc.coords_to_solver(r))
        self.assertEqual(fc.translation_to_solver(u_bridge), u_solver)

    def test_rotation_about_bridge_axes(self):
        self.assertEqual(fc.rotation_to_solver((0.0, 0.01, 0.0)), (0.0, 0.0, -0.01))
        self.assertEqual(fc.rotation_to_solver((0.0, 0.0, 0.01)), (0.0, 0.01, 0.0))


class SixComponent(unittest.TestCase):
    def test_parts_convert_like_their_quantities(self):
        v6 = (1.0, 2.0, 3.0, 4.0, 5.0, 6.0)
        s6 = fc.nodal6_to_solver(v6)
        self.assertEqual(s6[:3], fc.force_to_solver(v6[:3]))
        self.assertEqual(s6[3:], fc.moment_to_solver(v6[3:]))
        self.assertEqual(s6, (1.0, 3.0, -2.0, 4.0, 6.0, -5.0))
        self.assertEqual(fc.nodal6_to_bridge(s6), v6)

    def test_reaction_style_vector_keeps_physical_meaning(self):
        # a vertical support reaction with a moment about the bridge axis (X)
        bridge = (0.0, 0.0, 5.0e5, 1.2e4, 0.0, 0.0)
        self.assertEqual(fc.nodal6_to_solver(bridge), (0.0, 5.0e5, 0.0, 1.2e4, 0.0, 0.0))

    def test_restraint_flags_permute_without_sign(self):
        vertical_only = (False, False, True, False, False, False)          # UZ_b restrained
        self.assertEqual(fc.restraints_to_solver(vertical_only), (False, True, False, False, False, False))
        flags = (True, False, True, False, True, False)
        self.assertEqual(fc.restraints_to_solver(flags), (True, True, False, False, False, True))
        for f in itertools.product((False, True), repeat=6):
            self.assertEqual(fc.restraints_to_bridge(fc.restraints_to_solver(f)), f)


class DirectionLabels(unittest.TestCase):
    def test_nodal_directions(self):
        cases = {("FX", 1.0): ("FX", 1.0), ("FY", 1.0): ("FZ", -1.0), ("FZ", -1.0): ("FY", -1.0),
                 ("MX", 2.0): ("MX", 2.0), ("MY", 2.0): ("MZ", -2.0), ("MZ", 2.0): ("MY", 2.0)}
        for (d, v), expect in cases.items():
            self.assertEqual(fc.nodal_direction_to_solver(d, v), expect)
            self.assertEqual(fc.nodal_direction_to_bridge(*expect), (d, v))

    def test_global_axis_labels(self):
        self.assertEqual(fc.global_axis_to_solver("Z", -5000.0), ("Y", -5000.0))
        self.assertEqual(fc.global_axis_to_solver("Y", 3.0), ("Z", -3.0))
        self.assertEqual(fc.global_axis_to_solver("X", 3.0), ("X", 3.0))
        for axis in "XYZ":
            self.assertEqual(fc.global_axis_to_bridge(*fc.global_axis_to_solver(axis, 7.0)), (axis, 7.0))

    def test_labels_agree_with_vectors(self):
        for k, d in enumerate(("FX", "FY", "FZ")):
            v = [0.0, 0.0, 0.0]
            v[k] = 4.0
            sd, sv = fc.nodal_direction_to_solver(d, 4.0)
            s = fc.force_to_solver(tuple(v))
            self.assertEqual(s[("FX", "FY", "FZ").index(sd)], sv)

    def test_unknown_labels_rejected(self):
        for bad in ("fx", "FW", "", None):
            with self.assertRaises(ValueError):
                fc.nodal_direction_to_solver(bad, 1.0)
        with self.assertRaises(ValueError):
            fc.global_axis_to_solver("x", 1.0)                             # local axes are not converted


class InputChecks(unittest.TestCase):
    def test_bad_vectors_rejected(self):
        for bad in ((1.0, 2.0), (1.0, 2.0, 3.0, 4.0), (1.0, math.nan, 0.0), (math.inf, 0.0, 0.0),
                    (True, 0.0, 0.0), ("1", 0.0, 0.0), None, 5.0):
            with self.assertRaises(ValueError):
                fc.coords_to_solver(bad)
        with self.assertRaises(ValueError):
            fc.nodal6_to_solver((1.0, 2.0, 3.0))
        with self.assertRaises(ValueError):
            fc.restraints_to_solver((1, 0, 0, 0, 0, 0))
        with self.assertRaises(ValueError):
            fc.nodal_direction_to_solver("FX", math.nan)

    def test_integers_accepted_and_returned_as_float(self):
        self.assertEqual(fc.coords_to_solver((1, 2, 3)), (1.0, 3.0, -2.0))
        self.assertTrue(all(isinstance(c, float) for c in fc.coords_to_solver((1, 2, 3))))


class BridgeGeometry(unittest.TestCase):
    """Read-only use of the loaded bridge geometry; no analysis."""

    @classmethod
    def setUpClass(cls):
        import workbench_core as core
        cls.data = core.load_bridge()

    def test_vertical_extent_becomes_solver_y(self):
        d = self.data
        self.assertEqual(d.conventions["vertical_axis"], "Z")
        conv = {n: fc.coords_to_solver((r["x"], r["y"], r["z"])) for n, r in d.node_rows.items()}
        zb = [r["z"] for r in d.node_rows.values()]
        ys = [c[1] for c in conv.values()]
        self.assertEqual((min(ys), max(ys)), (min(zb), max(zb)))
        self.assertEqual(max(ys), d.metadata["reference_facts"]["crown_above_water_m"])
        self.assertEqual(min(ys), min(conv[n][1] for n in d.supports))     # supports lowest
        for n, r in d.node_rows.items():                                   # exact round trip
            self.assertEqual(fc.coords_to_bridge(conv[n]), (r["x"], r["y"], r["z"]))

    def test_member_lengths_unchanged(self):
        d = self.data
        for r in list(d.member_rows.values())[:200]:
            a, b = d.node_rows[r["start"]], d.node_rows[r["end"]]
            pa, pb = (fc.coords_to_solver((p["x"], p["y"], p["z"])) for p in (a, b))
            self.assertTrue(math.isclose(math.dist(pa, pb), r["length"], rel_tol=1e-14), r)


class Isolation(unittest.TestCase):
    def test_standard_library_only(self):
        src = (DEV / "workbench_frame_conversion.py").read_text(encoding="utf-8")
        mods = set(re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M))
        self.assertLessEqual(mods, {"__future__", "math", "typing"})

    def test_frozen_solver_modules_unchanged(self):
        """Benchmark results depend only on these files; they must stay byte-identical."""
        recorded = {}
        for line in CHECKPOINT.read_text(encoding="utf-8").splitlines():
            h, rel = line.split(" *", 1)
            recorded[rel] = h
        solver = sorted(r for r in recorded if r.startswith("frame_solver_"))
        self.assertEqual(len(solver), 6)
        for rel in solver + ["workbench_benchmark_library.py"]:
            self.assertEqual(hashlib.sha256((DEV / rel).read_bytes()).hexdigest(), recorded[rel], rel)


if __name__ == "__main__":
    unittest.main()
