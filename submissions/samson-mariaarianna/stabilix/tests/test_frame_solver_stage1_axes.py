"""Path B, Stage 1 tests: independent local member axes (frame_solver_axes).

Written BEFORE frame_solver_axes.py exists (test-first). Coordinate axes only: no
stiffness, transformation, assembly or analysis. The benchmark library is used read-only
as the reference for the approved Y-up convention.

Tolerances (see STAGE1_LOCAL_AXES_DERIVATION): unit length, orthogonality and det = +1 to
1e-12 absolute; exact cardinal cases to 1e-15."""
from __future__ import annotations

import ast
import hashlib
import math
import os
import random
import re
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

import workbench_benchmark_library as bl  # noqa: E402
import frame_solver_model as fsm  # noqa: E402
import frame_solver_axes as fsa  # noqa: E402

AXES_FILE = ROOT / "frame_solver_axes.py"
TOL = 1e-12
EXACT = 1e-15
DEG = math.pi / 180.0
O = (0.0, 0.0, 0.0)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def det3(r):
    return dot(r[0], cross(r[1], r[2]))


def codes_of(exc):
    return {d.code for d in exc.diagnostics}


class Base(unittest.TestCase):
    def assertVec(self, a, b, tol=EXACT):
        self.assertEqual(len(a), 3)
        for p, q in zip(a, b):
            self.assertLessEqual(abs(p - q), tol, (a, b))

    def assertTriad(self, ax):
        for v in (ax.x, ax.y, ax.z):
            self.assertLessEqual(abs(dot(v, v) - 1.0), TOL)
        for a, b in ((ax.x, ax.y), (ax.y, ax.z), (ax.z, ax.x)):
            self.assertLessEqual(abs(dot(a, b)), TOL)
        self.assertVec(cross(ax.x, ax.y), ax.z, TOL)           # right-handed
        self.assertLessEqual(abs(det3(ax.dcm) - 1.0), TOL)
        self.assertEqual(ax.dcm, (ax.x, ax.y, ax.z))            # rows = local axes
        self.assertEqual(ax.diagnostics, ())

    def axes(self, end, beta=0.0, start=O, **kw):
        ax = fsa.member_axes(start, end, beta, **kw)
        self.assertTriad(ax)
        return ax


# ---------------------------------------------------------------- basic orientation
class BasicOrientation(Base):
    def test_plus_x(self):
        ax = self.axes((6.0, 0.0, 0.0))
        self.assertVec(ax.x, (1, 0, 0)); self.assertVec(ax.y, (0, 1, 0)); self.assertVec(ax.z, (0, 0, 1))
        self.assertEqual((ax.reference, ax.length, ax.beta), ("Y", 6.0, 0.0))

    def test_plus_y_vertical(self):
        ax = self.axes((0.0, 3.0, 0.0))
        self.assertEqual(ax.reference, "Z")
        self.assertVec(ax.x, (0, 1, 0)); self.assertVec(ax.y, (0, 0, 1)); self.assertVec(ax.z, (1, 0, 0))

    def test_plus_z(self):
        ax = self.axes((0.0, 0.0, 3.0))
        self.assertEqual(ax.reference, "Y")
        self.assertVec(ax.x, (0, 0, 1)); self.assertVec(ax.y, (0, 1, 0)); self.assertVec(ax.z, (-1, 0, 0))

    def test_minus_x(self):
        ax = self.axes((-4.0, 0.0, 0.0))
        self.assertVec(ax.x, (-1, 0, 0)); self.assertVec(ax.y, (0, 1, 0)); self.assertVec(ax.z, (0, 0, -1))

    def test_minus_y_vertical(self):
        ax = self.axes((8.0, 0.0, 0.0), start=(8.0, 3.0, 0.0))
        self.assertEqual(ax.reference, "Z")
        self.assertVec(ax.x, (0, -1, 0)); self.assertVec(ax.y, (0, 0, 1)); self.assertVec(ax.z, (-1, 0, 0))

    def test_sloping_member_in_xy_plane(self):
        ax = self.axes((4.0, 3.0, 0.0))
        self.assertVec(ax.x, (0.8, 0.6, 0), 1e-15)
        self.assertVec(ax.y, (-0.6, 0.8, 0), 1e-15)
        self.assertVec(ax.z, (0, 0, 1), 1e-15)
        self.assertEqual(ax.length, 5.0)

    def test_arbitrary_3d_direction(self):
        start, end = (1.0, 2.0, 3.0), (4.0, -2.0, 9.0)
        ax = self.axes(end, 0.4, start=start)
        d = tuple(e - s for s, e in zip(start, end))
        L = math.sqrt(dot(d, d))
        self.assertAlmostEqual(ax.length, L, places=13)
        self.assertVec(ax.x, tuple(c / L for c in d), TOL)
        # at beta = 0 the y axis lies in the vertical plane of the member and points "up"
        y0 = fsa.member_axes(start, end, 0.0).y
        self.assertLessEqual(abs(dot(y0, cross(ax.x, (0, 1, 0)))), TOL)
        self.assertGreater(y0[1], 0.0)

    def test_deterministic(self):
        a = fsa.member_axes((1.0, 2.0, 3.0), (4.0, -2.0, 9.0), 0.4, member_id=7)
        b = fsa.member_axes((1.0, 2.0, 3.0), (4.0, -2.0, 9.0), 0.4, member_id=7)
        self.assertEqual(a, b)
        self.assertEqual(a.member_id, 7)

    def test_x_points_from_i_to_j(self):
        a = fsa.member_axes(O, (2.0, 1.0, -3.0), 0.0)
        b = fsa.member_axes((2.0, 1.0, -3.0), O, 0.0)
        self.assertVec(a.x, tuple(-c for c in b.x), EXACT)


# ---------------------------------------------------------------- near-vertical behaviour
class NearVertical(Base):
    @staticmethod
    def direction_with_dot(c):
        """A member whose direction has x . Y close to c (in the X-Y plane)."""
        return (math.sqrt(1.0 - c * c), c, 0.0)

    def test_just_below_threshold_uses_y(self):
        ax = self.axes(self.direction_with_dot(0.9499))
        self.assertEqual(ax.reference, "Y")
        self.assertLess(abs(dot(ax.x, (0, 1, 0))), 0.95)

    def test_just_above_threshold_uses_z(self):
        ax = self.axes(self.direction_with_dot(0.9501))
        self.assertEqual(ax.reference, "Z")

    def test_exactly_at_threshold(self):
        # exact 0.95 cannot survive normalisation rounding, so the selection rule itself is
        # tested with |x . Y| == 0.95 exactly (>= selects Z), then a member in either branch
        self.assertEqual(fsa.select_reference((0.0, 0.95, 0.0))[0], "Z")
        self.assertEqual(fsa.select_reference((0.0, -0.95, 0.0))[0], "Z")
        self.assertEqual(fsa.select_reference((0.0, math.nextafter(0.95, 0.0), 0.0))[0], "Y")
        self.assertEqual(fsa.REFERENCE_THRESHOLD, 0.95)
        ax = self.axes(self.direction_with_dot(0.95))
        self.assertEqual(ax.reference, "Z" if abs(ax.x[1]) >= 0.95 else "Y")

    def test_nearly_and_exactly_parallel_to_y(self):
        for end in ((1e-9, 1.0, 0.0), (0.0, 1.0, 1e-9), (1e-14, -1.0, 1e-14), (0.0, 5.0, 0.0), (0.0, -2.0, 0.0)):
            ax = self.axes(end)
            self.assertEqual(ax.reference, "Z", end)
            self.assertLessEqual(abs(dot(ax.y, ax.x)), TOL)

    def test_nearly_parallel_to_z_is_unproblematic(self):
        for end in ((1e-9, 0.0, 1.0), (0.0, 1e-9, -1.0)):
            ax = self.axes(end)
            self.assertEqual(ax.reference, "Y")
            self.assertVec(ax.y, (0, 1, 0), 1e-8)

    def test_projection_is_never_small_in_either_branch(self):
        rng = random.Random(4301)
        for _ in range(2000):
            d = tuple(rng.uniform(-1, 1) for _ in range(3))
            if dot(d, d) < 1e-6:
                continue
            ax = fsa.member_axes(O, d, rng.uniform(-math.pi, math.pi))
            self.assertTriad(ax)
            r = (0.0, 1.0, 0.0) if ax.reference == "Y" else (0.0, 0.0, 1.0)
            self.assertGreaterEqual(math.sqrt(1.0 - dot(r, ax.x) ** 2), math.sqrt(1 - 0.95 ** 2) - 1e-12)


# ---------------------------------------------------------------- beta rotation
class BetaRotation(Base):
    END = (4.0, 3.0, 0.0)                       # y0 = (-0.6, 0.8, 0), z0 = +Z

    def test_beta_zero(self):
        ax = self.axes(self.END, 0.0)
        self.assertVec(ax.y, (-0.6, 0.8, 0), 1e-15)

    def test_beta_plus_90_rotates_y_towards_z(self):
        a0, a = self.axes(self.END, 0.0), self.axes(self.END, 90 * DEG)
        self.assertVec(a.y, a0.z, 1e-15)
        self.assertVec(a.z, tuple(-c for c in a0.y), 1e-15)

    def test_beta_180(self):
        a0, a = self.axes(self.END, 0.0), self.axes(self.END, math.pi)
        self.assertVec(a.y, tuple(-c for c in a0.y), 1e-15)
        self.assertVec(a.z, tuple(-c for c in a0.z), 1e-15)

    def test_beta_minus_90(self):
        a0, a = self.axes(self.END, 0.0), self.axes(self.END, -90 * DEG)
        self.assertVec(a.y, tuple(-c for c in a0.z), 1e-15)
        self.assertVec(a.z, a0.y, 1e-15)

    def test_non_cardinal_beta_matches_the_derived_formula(self):
        b = 37 * DEG
        a0, a = self.axes(self.END, 0.0), self.axes(self.END, b)
        self.assertVec(a.y, tuple(math.cos(b) * p + math.sin(b) * q for p, q in zip(a0.y, a0.z)), 1e-15)
        self.assertVec(a.z, tuple(math.cos(b) * q - math.sin(b) * p for p, q in zip(a0.y, a0.z)), 1e-15)
        self.assertEqual(a.beta, b)

    def test_beta_leaves_x_unchanged_and_keeps_the_triad(self):
        for start, end in ((O, (2.0, -1.0, 5.0)), (O, (0.0, 4.0, 0.0)), ((1, 1, 1), (1.2, 3.0, 1.1))):
            x0 = fsa.member_axes(start, end, 0.0).x
            for b in (0.0, 0.3, -1.1, math.pi / 2, math.pi, 2.5 * math.pi, -7.0):
                ax = self.axes(end, b, start=start)
                self.assertEqual(ax.x, x0)
                self.assertTriad(ax)

    def test_rotate_about_x_helper(self):
        y, z = fsa.rotate_about_x((0.0, 1.0, 0.0), (0.0, 0.0, 1.0), 90 * DEG)
        self.assertVec(y, (0, 0, 1), 1e-15)
        self.assertVec(z, (0, -1, 0), 1e-15)

    def test_full_turn_returns_to_start(self):
        a0, a = self.axes(self.END, 0.0), self.axes(self.END, 2 * math.pi)
        self.assertVec(a.y, a0.y, 1e-15)
        self.assertVec(a.z, a0.z, 1e-15)


# ---------------------------------------------------------------- direction cosine matrix
class DirectionCosines(Base):
    def test_dcm_maps_global_to_local(self):
        ax = self.axes((2.0, -1.0, 5.0), 0.7)
        lam = ax.dcm
        for v_global in ((1.0, 0.0, 0.0), (0.3, -2.0, 4.0)):
            v_local = tuple(dot(row, v_global) for row in lam)
            back = tuple(sum(lam[r][c] * v_local[r] for r in range(3)) for c in range(3))   # Lambda^T
            self.assertVec(back, v_global, TOL)
        self.assertVec(tuple(dot(row, ax.x) for row in lam), (1, 0, 0), TOL)

    def test_dcm_is_orthogonal(self):
        lam = self.axes((2.0, -1.0, 5.0), 0.7).dcm
        for i in range(3):
            for j in range(3):
                self.assertLessEqual(abs(dot(lam[i], lam[j]) - (1.0 if i == j else 0.0)), TOL)
                col_i = tuple(lam[k][i] for k in range(3))
                col_j = tuple(lam[k][j] for k in range(3))
                self.assertLessEqual(abs(dot(col_i, col_j) - (1.0 if i == j else 0.0)), TOL)

    def test_check_axes_detects_non_orthonormal_or_left_handed(self):
        self.assertEqual(fsa.check_axes((1, 0, 0), (0, 1, 0), (0, 0, 1)), ())
        for bad in (((1, 0, 0), (0, 1, 0), (0, 0, -1)),          # left-handed
                    ((1, 0, 0), (0, 2, 0), (0, 0, 2)),           # not unit
                    ((1, 0, 0), (0.1, 1, 0), (0, 0, 1))):        # not orthogonal
            self.assertIn("FA301", {d.code for d in fsa.check_axes(*bad)})


# ---------------------------------------------------------------- error handling
class Errors(Base):
    def rejects(self, code, fn, *args, **kw):
        with self.assertRaises(fsa.AxesError) as cm:
            fn(*args, **kw)
        self.assertIn(code, codes_of(cm.exception))
        return cm.exception

    def test_zero_length(self):
        self.rejects("FA202", fsa.member_axes, (1.0, 2.0, 3.0), (1.0, 2.0, 3.0), 0.0)

    def test_supplied_length(self):
        for bad in (-1.0, 0.0, math.nan, math.inf, 4.0):
            self.rejects("FA205", fsa.member_axes, O, (5.0, 0.0, 0.0), 0.0, length=bad)
        self.assertEqual(fsa.member_axes(O, (5.0, 0.0, 0.0), 0.0, length=5.0).length, 5.0)

    def test_non_finite_coordinates(self):
        for p in ((math.nan, 0.0, 0.0), (0.0, math.inf, 0.0), (0.0, 0.0, -math.inf)):
            self.rejects("FA201", fsa.member_axes, O, p, 0.0)
            self.rejects("FA201", fsa.member_axes, p, (1.0, 1.0, 1.0), 0.0)
        for p in ((1.0, 2.0), "abc", (True, 0.0, 0.0), None):
            self.rejects("FA201", fsa.member_axes, O, p, 0.0)

    def test_non_finite_beta(self):
        for b in (math.nan, math.inf, -math.inf, "0", None, True):
            self.rejects("FA203", fsa.member_axes, O, (1.0, 0.0, 0.0), b)

    def test_degenerate_projection(self):
        self.rejects("FA204", fsa.project_reference, (0.0, 1.0, 0.0), (0.0, 1.0, 0.0))
        self.rejects("FA204", fsa.project_reference, (0.0, 0.0, -1.0), (0.0, 0.0, 1.0))
        y0 = fsa.project_reference((0.8, 0.6, 0.0), (0.0, 1.0, 0.0))
        self.assertVec(y0, (-0.6, 0.8, 0.0), 1e-15)

    def model_with(self, **kw):
        return replace(fsm.from_benchmark(bl.get("BM01")), **kw)

    def test_missing_member(self):
        self.rejects("FA101", fsa.axes_for_member, fsm.from_benchmark(bl.get("BM01")), 99)

    def test_missing_node(self):
        sm = fsm.from_benchmark(bl.get("BM01"))
        bad = self.model_with(members=(replace(sm.members[0], j=42),))
        self.rejects("FA102", fsa.axes_for_member, bad, 1)

    def test_invalid_connectivity(self):
        sm = fsm.from_benchmark(bl.get("BM01"))
        self.rejects("FA103", fsa.axes_for_member, self.model_with(members=(replace(sm.members[0], j=1),)), 1)
        self.rejects("FA103", fsa.axes_for_member, self.model_with(members=(replace(sm.members[0], i="1"),)), 1)

    def test_model_level_coordinate_and_beta_errors(self):
        sm = fsm.from_benchmark(bl.get("BM01"))
        nan_node = self.model_with(nodes=(replace(sm.nodes[0], xyz=(math.nan, 0.0, 0.0)), sm.nodes[1]))
        self.rejects("FA201", fsa.axes_for_member, nan_node, 1)
        same = self.model_with(nodes=(sm.nodes[0], replace(sm.nodes[1], xyz=sm.nodes[0].xyz)))
        self.rejects("FA202", fsa.axes_for_member, same, 1)
        inf_beta = self.model_with(members=(replace(sm.members[0], beta=math.inf),))
        self.rejects("FA203", fsa.axes_for_member, inf_beta, 1)

    def test_errors_carry_member_id(self):
        exc = self.rejects("FA202", fsa.member_axes, O, O, 0.0, member_id=12)
        self.assertTrue(all("12" in d.location for d in exc.diagnostics))


# ---------------------------------------------------------------- benchmark convention checks
class BenchmarkConvention(Base):
    def test_every_benchmark_member_matches_the_library_convention(self):
        n = 0
        for b in bl.all_benchmarks():
            sm = fsm.from_benchmark(b)
            for ax in fsa.axes_for_model(sm):
                self.assertTriad(ax)
                xyz, betas = b.node_xyz(), {m.member_id: m.beta.value for m in b.model.members}
                i, j = [(i, j) for mid, i, j in b.members if mid == ax.member_id][0]
                lx, ly, lz = bl.local_axes(xyz[i], xyz[j], betas[ax.member_id])
                self.assertVec(ax.x, lx, 1e-15); self.assertVec(ax.y, ly, 1e-15); self.assertVec(ax.z, lz, 1e-15)
                n += 1
        self.assertEqual(n, 13)

    def test_documented_orientations(self):
        def ax(bid, mid):
            return [a for a in fsa.axes_for_model(fsm.from_benchmark(bl.get(bid))) if a.member_id == mid][0]
        b5 = ax("BM05", 1)                                   # documented: x = +Z, y = +Y, z = -X
        self.assertVec(b5.x, (0, 0, 1)); self.assertVec(b5.y, (0, 1, 0)); self.assertVec(b5.z, (-1, 0, 0))
        self.assertEqual(b5.reference, "Y")
        b4m4 = ax("BM04", 4)                                 # x = -Y, beta = pi/2: y = -X, z = -Z
        self.assertEqual(b4m4.reference, "Z")
        self.assertVec(b4m4.y, (-1, 0, 0), 1e-15); self.assertVec(b4m4.z, (0, 0, -1), 1e-15)
        b4m1 = ax("BM04", 1)                                 # y = (-0.6, 0.8, 0), z = +Z
        self.assertVec(b4m1.y, (-0.6, 0.8, 0), 1e-15); self.assertVec(b4m1.z, (0, 0, 1), 1e-15)
        for bid in ("BM01", "BM02", "BM06", "BM07"):         # horizontal along +X: z = +Z
            for a in fsa.axes_for_model(fsm.from_benchmark(bl.get(bid))):
                self.assertVec(a.z, (0, 0, 1), 1e-15)

    def test_random_members_match_the_library_convention(self):
        rng = random.Random(4302)
        for _ in range(500):
            s = tuple(rng.uniform(-5, 5) for _ in range(3))
            e = tuple(rng.uniform(-5, 5) for _ in range(3))
            b = rng.uniform(-4, 4)
            if math.dist(s, e) < 1e-3:
                continue
            ours = fsa.member_axes(s, e, b)
            lib = bl.local_axes(s, e, b)
            for p, q in zip((ours.x, ours.y, ours.z), lib):
                self.assertVec(p, q, 1e-12)

    def test_benchmarks_and_pins_unchanged(self):
        before = bl.all_benchmarks()
        for b in before:
            fsa.axes_for_model(fsm.from_benchmark(b))
        self.assertEqual(bl.all_benchmarks(), before)
        from test_workbench_phase43d import REGISTER_SHA256, sha
        self.assertEqual(sha(bl.APPROVED_REFERENCES), REGISTER_SHA256)


# ---------------------------------------------------------------- scope, isolation, provenance
class Scope(unittest.TestCase):
    def tree(self):
        return ast.parse(AXES_FILE.read_text(encoding="utf-8"))

    def test_imports(self):
        imported = set()
        for n in ast.walk(self.tree()):
            if isinstance(n, ast.Import):
                imported |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                imported.add((n.module or "").split(".")[0])
        self.assertLessEqual(imported, {"__future__", "math", "dataclasses", "typing", "frame_solver_protocol",
                                        "frame_solver_model"})

    def test_no_structural_calculation_or_professor_code(self):
        names = {n.name.lower() for n in ast.walk(self.tree()) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        for word in ("stiff", "assembl", "solve", "reaction", "displacement", "load", "force", "transformation"):
            self.assertFalse([n for n in names if word in n], word)
        text = AXES_FILE.read_text(encoding="utf-8")
        for forbidden in ("rev2_kernel", "prof_kernel", "frame_adapter", "frame3d_analysis", "cube_6m_Rev2",
                          "calculate_local_axes", "bl.local_axes", "workbench_benchmark_library", "numpy",
                          "eval(", "exec(", "subprocess"):
            self.assertNotIn(forbidden, text, forbidden)

    def test_derivation_documented_in_module(self):
        doc = ast.get_docstring(self.tree())
        for phrase in ("project", "x cross y", "0.95", "cos", "sin", "row", "global -> local", "right-hand"):
            self.assertIn(phrase, doc.lower() if phrase.islower() else doc, phrase)

    def test_clean_process(self):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '.')\n"
                "import frame_solver_axes as fsa, frame_solver_model as fsm, workbench_benchmark_library as bl\n"
                "n = sum(len(fsa.axes_for_model(fsm.from_benchmark(b))) for b in bl.all_benchmarks())\n"
                f"bad = sorted(m for m in {SOLVER_MODULES!r} + ('numpy', 'scipy', 'PyQt6', 'rev2_kernel', "
                "'prof_kernel', 'prof_kernel_b', 'frame_adapter') if m in sys.modules)\n"
                "print(n, bad)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True,
                             timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "13 []")

    def test_every_code_has_a_test(self):
        codes = set(re.findall(r'"(FA\d{3})"', AXES_FILE.read_text(encoding="utf-8")))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertTrue(codes)
        self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [])

    def test_stage0_files_unchanged(self):
        pins = {"frame_solver_protocol.py": "3a526a301545265a2134f06a564ea790e6c701207dc574c2de6df175a21368f5",
                "frame_solver_model.py": "c02c71b4ac342fc89c23928a68907f814e7491e0612775eec0a8415b0eefcfeb",
                "tests/test_frame_solver_stage0.py": "15d1e067639f80817e5c7994a48c876e13335a8b60008f1df7971620a32f6932"}
        for rel, h in pins.items():
            self.assertEqual(hashlib.sha256((ROOT / rel).read_bytes()).hexdigest(), h, rel)


class ZZProtected(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = snapshot()
        cls.mods = {m for m in SOLVER_MODULES if m in sys.modules}

    def test_zz_no_protected_writes(self):
        self.assertEqual(snapshot(), self.snap)
        self.assertEqual({m for m in SOLVER_MODULES if m in sys.modules} - self.mods, set())


if __name__ == "__main__":
    unittest.main(verbosity=2)
