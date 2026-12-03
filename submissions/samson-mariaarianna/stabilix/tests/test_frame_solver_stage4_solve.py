"""Path B, Stage 4 tests: supports, linear static solution of K_ff u_f = F_f, reactions.

Written BEFORE frame_solver_solve.py exists (test-first). Nodal loads only; no member
loads, releases, end forces or mechanism identification.

Independent oracles (never the production solver): textbook closed forms derived by
hand for each example (PL/EA, TL/GJ, PL^3/3EI, PL^2/2EI, ML/EI, ML^2/2EI, propped
cantilever ML/4EI and 3M/2L, simply supported PL^3/48EI, an L-frame by superposition),
and equilibrium sums written in this file.
Tolerances: displacements and reactions 1e-10 relative (the Hermite element is exact for
nodal loads); zero values <= 1e-9 * load scale."""
from __future__ import annotations

import ast
import hashlib
import math
import os
import re
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402

import workbench_benchmark_library as bl  # noqa: E402
import frame_solver_model as fsm  # noqa: E402
import frame_solver_assembly as fas  # noqa: E402
import frame_solver_solve as fss  # noqa: E402

SOLVE_FILE = ROOT / "frame_solver_solve.py"
E, G = 200e9, 77e9
A, IS, IW, J = 0.01, 8.0e-6, 5.0e-6, 1.0e-5          # section "R": Iz = IS, Iy = IW
NO_REL = (False,) * 6
STEEL = fsm.FrameMaterial("S", E, G, None)
SEC = fsm.FrameSection("R", A, IS, IW, J)
COL = fsm.FrameSection("C", 0.012, 9.0e-6, 4.0e-6, 2.0e-6)


def flags(s):
    return tuple(c == "1" for c in s)


def make(nodes, members, supports=(), loads=(), cases=("LC1",), sections=(SEC, COL), materials=(STEEL,)):
    """members: (id, i, j, section, beta); supports: (node, '111111'); loads: (id, kind, dir, value, target[, case, system])."""
    lds = []
    for ld in loads:
        lid, kind, d, v, tgt = ld[:5]
        case = ld[5] if len(ld) > 5 else "LC1"
        system = ld[6] if len(ld) > 6 else "global"
        lds.append(fsm.FrameLoad(lid, case, kind, d, system, v, tgt, None))
    return fsm.FrameModel("t", "REV03_YUP", tuple(fsm.FrameNode(n, tuple(map(float, p))) for n, p in nodes),
                          tuple(materials), tuple(sections),
                          tuple(fsm.FrameMember(m, i, j, "S", s, float(b), NO_REL, NO_REL) for m, i, j, s, b in members),
                          tuple(fsm.FrameSupport(n, flags(f)) for n, f in supports),
                          tuple(fsm.FrameLoadCase(c) for c in cases), tuple(lds))


def cantilever(L=3.0, load=("P", "nodal", "FY", 1.0e4, 2), tip_support=None):
    sup = [(1, "111111")] + ([(2, tip_support)] if tip_support else [])
    return make([(1, (0, 0, 0)), (2, (L, 0, 0))], [(1, 1, 2, "R", 0.0)], sup, [load])


def node_vals(sol, nid, vec="u"):
    v = getattr(sol, vec)
    k = sol.node_ids.index(nid)
    return v[6 * k:6 * k + 6]


def eq_sums(model, sol):
    """Independent equilibrium: sum of forces and of moments about the origin of F + R."""
    xyz = {n.id: np.array(n.xyz) for n in model.nodes}
    total = np.asarray(sol.F) + np.asarray(sol.R)
    fs, ms = np.zeros(3), np.zeros(3)
    for k, nid in enumerate(sol.node_ids):
        f, m = total[6 * k:6 * k + 3], total[6 * k + 3:6 * k + 6]
        fs += f
        ms += np.cross(xyz[nid], f) + m
    return fs, ms


def codes_of(exc):
    return {d.code for d in exc.diagnostics}


class Base(unittest.TestCase):
    def close(self, got, want, rel=1e-10, msg=None):
        self.assertTrue(math.isclose(float(got), float(want), rel_tol=rel, abs_tol=0.0), (got, want, msg))

    def small(self, got, scale, msg=None):
        self.assertLessEqual(abs(float(got)), 1e-9 * scale, (got, msg))

    def balanced(self, model, sol, scale):
        fs, ms = eq_sums(model, sol)
        self.assertLessEqual(np.max(np.abs(fs)), 1e-9 * scale)
        self.assertLessEqual(np.max(np.abs(ms)), 1e-9 * scale * 10)

    def rejects(self, code, fn, *args, **kw):
        with self.assertRaises(fss.SolveError) as cm:
            fn(*args, **kw)
        self.assertIn(code, codes_of(cm.exception), cm.exception)
        return cm.exception


# ================================================================ A. partitioning
class Partitioning(Base):
    def test_mapping_of_flags_to_global_dofs(self):
        self.assertEqual(fss.RESTRAINT_ORDER, fas.GLOBAL_DOF_LABELS)
        sm = make([(40, (0, 0, 0)), (7, (2, 0, 0))], [(1, 40, 7, "R", 0)], [(40, "101011"), (7, "010000")],
                  [("P", "nodal", "FX", 1.0, 7)])
        p = fss.dof_partition(sm)
        # node 7 -> index 0 (DOFs 0-5), node 40 -> index 1 (DOFs 6-11)
        self.assertEqual(p.restrained, (1, 6, 8, 10, 11))
        self.assertEqual(p.restrained_labels, ((7, "UY"), (40, "UX"), (40, "UZ"), (40, "RY"), (40, "RZ")))
        self.assertEqual(p.free, (0, 2, 3, 4, 5, 7, 9))

    def test_ordering_is_deterministic_disjoint_and_complete(self):
        sm = make([(3, (0, 0, 0)), (1, (2, 0, 0)), (2, (2, 2, 0))], [(1, 3, 1, "R", 0), (2, 1, 2, "R", 0)],
                  [(2, "111000"), (3, "111111")], [("P", "nodal", "FZ", 1.0, 1)])
        a, b = fss.dof_partition(sm), fss.dof_partition(replace(sm, supports=tuple(reversed(sm.supports))))
        self.assertEqual((a.free, a.restrained), (b.free, b.restrained))
        self.assertEqual(sorted(a.free + a.restrained), list(range(18)))
        self.assertEqual(list(a.free), sorted(a.free))
        self.assertEqual(list(a.restrained), sorted(a.restrained))
        self.assertEqual(a.restrained, (6, 7, 8, 12, 13, 14, 15, 16, 17))

    def test_one_node_and_multiple_support_nodes(self):
        self.assertEqual(fss.dof_partition(cantilever()).restrained, tuple(range(6)))
        self.assertEqual(fss.dof_partition(cantilever(tip_support="011000")).restrained, (0, 1, 2, 3, 4, 5, 7, 8))

    def test_all_restrained(self):
        sm = cantilever(load=("P", "nodal", "FX", 5.0e3, 2), tip_support="111111")
        sol = fss.solve_static(sm, "LC1")
        self.assertEqual(sol.free_dofs, ())
        self.assertTrue(np.all(sol.u == 0.0))
        self.assertTrue(np.array_equal(sol.R, -sol.F))
        self.assertIsNone(sol.rcond)

    def test_all_free_is_rejected(self):
        sm = cantilever()
        self.rejects("FS102", fss.solve_static, replace(sm, supports=()), "LC1")
        self.rejects("FS102", fss.solve_static, replace(sm, supports=(fsm.FrameSupport(1, NO_REL),)), "LC1")
        K = fas.assemble_global_stiffness(sm).K
        self.rejects("FS302", fss.solve_partitioned, K, np.ones(12), ())       # rigid-body modes


# ================================================================ B. analytical solutions
class Analytical(Base):
    L = 3.0

    def solve(self, sm):
        sol = fss.solve_static(sm, "LC1")
        self.assertEqual(sol.status, "VERIFIED")
        return sol

    def test_axial_bar_with_tip_guides(self):
        P = 5.0e4
        sm = cantilever(load=("P", "nodal", "FX", P, 2), tip_support="011111")
        sol = self.solve(sm)
        self.close(node_vals(sol, 2)[0], P * self.L / (E * A))
        self.close(node_vals(sol, 1, "R")[0], -P)
        for k in range(1, 6):
            self.small(node_vals(sol, 2, "R")[k], P)
        self.balanced(sm, sol, P)

    def test_cantilever_axial(self):
        P = -3.0e4
        sm = cantilever(load=("P", "nodal", "FX", P, 2))
        sol = self.solve(sm)
        u2 = node_vals(sol, 2)
        self.close(u2[0], P * self.L / (E * A))
        self.assertLessEqual(np.max(np.abs(u2[1:])), 1e-18)
        self.close(node_vals(sol, 1, "R")[0], -P)
        self.balanced(sm, sol, abs(P))

    def test_cantilever_transverse_y_uses_Iz(self):
        P, L = 1.0e4, self.L
        sm = cantilever(load=("P", "nodal", "FY", P, 2))
        sol = self.solve(sm)
        u2, R1 = node_vals(sol, 2), node_vals(sol, 1, "R")
        self.close(u2[1], P * L ** 3 / (3 * E * IS))
        self.close(u2[5], +P * L ** 2 / (2 * E * IS))              # theta_z = +dv/dx
        self.close(R1[1], -P)
        self.close(R1[5], -P * L)                                   # fixed-end moment PL
        self.balanced(sm, sol, P * L)

    def test_cantilever_transverse_z_uses_Iy(self):
        P, L = 1.0e4, self.L
        sm = cantilever(load=("P", "nodal", "FZ", P, 2))
        sol = self.solve(sm)
        u2, R1 = node_vals(sol, 2), node_vals(sol, 1, "R")
        self.close(u2[2], P * L ** 3 / (3 * E * IW))
        self.close(u2[4], -P * L ** 2 / (2 * E * IW))              # theta_y = -dw/dx
        self.close(R1[2], -P)
        self.close(R1[4], +P * L)                                   # -(L x P)_y = +PL
        self.balanced(sm, sol, P * L)

    def test_cantilever_tip_moments(self):
        M, L = 2.0e3, self.L
        sol = self.solve(cantilever(load=("M", "nodal", "MZ", M, 2)))
        self.close(node_vals(sol, 2)[5], M * L / (E * IS))
        self.close(node_vals(sol, 2)[1], M * L ** 2 / (2 * E * IS))
        self.close(node_vals(sol, 1, "R")[5], -M)
        self.small(node_vals(sol, 1, "R")[1], M)
        sol = self.solve(cantilever(load=("M", "nodal", "MY", M, 2)))
        self.close(node_vals(sol, 2)[4], M * L / (E * IW))
        self.close(node_vals(sol, 2)[2], -M * L ** 2 / (2 * E * IW))
        self.close(node_vals(sol, 1, "R")[4], -M)

    def test_cantilever_torsion(self):
        T, L = 1.5e3, self.L
        sm = cantilever(load=("T", "nodal", "MX", T, 2))
        sol = self.solve(sm)
        self.close(node_vals(sol, 2)[3], T * L / (G * J))
        self.close(node_vals(sol, 1, "R")[3], -T)
        self.balanced(sm, sol, T)

    def test_vertical_column(self):
        P, L = 1.0e4, 4.0
        base = [(1, (0, 0, 0)), (2, (0, L, 0))]
        sm = make(base, [(1, 1, 2, "R", 0.0)], [(1, "111111")], [("P", "nodal", "FX", P, 2)])
        sol = self.solve(sm)
        # local x = Y, y = Z, z = X: in-plane sway along X bends about local y (Iy = I_weak)
        self.close(node_vals(sol, 2)[0], P * L ** 3 / (3 * E * IW))
        self.close(node_vals(sol, 2)[5], -P * L ** 2 / (2 * E * IW))
        self.close(node_vals(sol, 1, "R")[0], -P)
        self.close(node_vals(sol, 1, "R")[5], +P * L)
        sol = self.solve(make(base, [(1, 1, 2, "R", 0.0)], [(1, "111111")], [("P", "nodal", "FZ", P, 2)]))
        self.close(node_vals(sol, 2)[2], P * L ** 3 / (3 * E * IS))                    # local y = Z -> Iz

    def test_propped_cantilever_end_moment(self):
        M, L = 4.0e3, 5.0
        sm = make([(1, (0, 0, 0)), (2, (L, 0, 0))], [(1, 1, 2, "R", 0.0)], [(1, "111111"), (2, "010000")],
                  [("M", "nodal", "MZ", M, 2)])
        sol = self.solve(sm)
        self.close(node_vals(sol, 2)[5], M * L / (4 * E * IS))
        self.assertEqual(node_vals(sol, 2)[1], 0.0)
        self.close(node_vals(sol, 2, "R")[1], -3 * M / (2 * L))
        self.close(node_vals(sol, 1, "R")[1], +3 * M / (2 * L))
        self.close(node_vals(sol, 1, "R")[5], M / 2)                                   # carry-over
        self.balanced(sm, sol, M)

    def test_simply_supported_midpoint_load(self):
        P, L = 2.0e4, 6.0
        sm = make([(1, (0, 0, 0)), (2, (L / 2, 0, 0)), (3, (L, 0, 0))], [(1, 1, 2, "R", 0), (2, 2, 3, "R", 0)],
                  [(1, "111100"), (3, "011000")], [("P", "nodal", "FY", -P, 2)])
        sol = self.solve(sm)
        self.close(node_vals(sol, 2)[1], -P * L ** 3 / (48 * E * IS))
        self.close(node_vals(sol, 1)[5], -P * L ** 2 / (16 * E * IS))
        self.close(node_vals(sol, 3)[5], +P * L ** 2 / (16 * E * IS))
        self.close(node_vals(sol, 1, "R")[1], P / 2)
        self.close(node_vals(sol, 3, "R")[1], P / 2)
        self.small(node_vals(sol, 1, "R")[0], P)
        self.balanced(sm, sol, P * L)

    def test_two_member_L_frame(self):
        """Column 10 -> 20 along +Y (section C, in-plane bending about local y: I_weak),
        beam 20 -> 30 along +X (section R, in-plane bending about local z: I_strong),
        load -P in Y at 30. Hand superposition: column under axial -P and end moment
        Mz = -P*Lb; beam as a cantilever from 20."""
        P, H, Lb = 1.0e4, 4.0, 3.0
        EIc, EAc, EIb = E * 4.0e-6, E * 0.012, E * IS
        sm = make([(10, (0, 0, 0)), (20, (0, H, 0)), (30, (Lb, H, 0))],
                  [(1, 10, 20, "C", 0.0), (2, 20, 30, "R", 0.0)], [(10, "111111")], [("P", "nodal", "FY", -P, 30)])
        sol = self.solve(sm)
        u20, u30, R10 = node_vals(sol, 20), node_vals(sol, 30), node_vals(sol, 10, "R")
        ux = P * Lb * H ** 2 / (2 * EIc)
        th20 = -P * Lb * H / EIc
        v20 = -P * H / EAc
        self.close(u20[0], ux)
        self.close(u30[0], ux)
        self.close(u20[1], v20)
        self.close(u20[5], th20)
        self.close(u30[5], th20 - P * Lb ** 2 / (2 * EIb))
        self.close(u30[1], v20 + th20 * Lb - P * Lb ** 3 / (3 * EIb))
        for k in (2, 3, 4):
            self.assertLessEqual(abs(u30[k]), 1e-15)
        self.small(R10[0], P)
        self.close(R10[1], P)
        self.close(R10[5], P * Lb)
        self.balanced(sm, sol, P * (H + Lb))


# ================================================================ C. reactions
class Reactions(Base):
    def test_free_dof_reactions_are_round_off(self):
        sm = make([(1, (0, 0, 0)), (2, (2, 1, 0)), (3, (4, 1, 2))], [(1, 1, 2, "R", 0.3), (2, 2, 3, "C", -0.4)],
                  [(1, "111111"), (3, "111000")],
                  [("a", "nodal", "FX", 3e3, 2), ("b", "nodal", "MY", -2e3, 2), ("c", "nodal", "FZ", 5e3, 3)])
        sol = fss.solve_static(sm, "LC1")
        self.assertLessEqual(np.max(np.abs(sol.R[list(sol.free_dofs)])), 1e-9 * 5e3)
        self.assertEqual(sol.R.shape, (18,))
        self.assertEqual(set(sol.reactions), {1, 3})
        self.balanced(sm, sol, 5e3 * 5)

    def test_load_at_restrained_dof(self):
        sm = make([(1, (0, 0, 0)), (2, (3, 0, 0))], [(1, 1, 2, "R", 0)], [(1, "111111")],
                  [("a", "nodal", "FX", 7e3, 1), ("b", "nodal", "MZ", 1e3, 1), ("c", "nodal", "FY", 1e4, 2)])
        sol = fss.solve_static(sm, "LC1")
        R1 = node_vals(sol, 1, "R")
        self.close(R1[0], -7e3)
        self.close(R1[5], -1e3 - 1e4 * 3.0)
        self.close(node_vals(sol, 2)[1], 1e4 * 27 / (3 * E * IS))          # unaffected by support loads
        self.balanced(sm, sol, 4e4)

    def test_reactions_dict_matches_vector(self):
        sm = cantilever(tip_support="011000")
        sol = fss.solve_static(sm, "LC1")
        for nid, vals in sol.reactions.items():
            self.assertEqual(tuple(vals), tuple(node_vals(sol, nid, "R")))
        self.assertEqual(sol.displacements[2], tuple(node_vals(sol, 2)))

    def test_superposition_of_loads_on_same_dof(self):
        a = fss.solve_static(cantilever(load=("P", "nodal", "FY", 3e3, 2)), "LC1")
        sm = make([(1, (0, 0, 0)), (2, (3, 0, 0))], [(1, 1, 2, "R", 0)], [(1, "111111")],
                  [("p1", "nodal", "FY", 1e3, 2), ("p2", "nodal", "FY", 2e3, 2)])
        b = fss.solve_static(sm, "LC1")
        self.assertTrue(np.allclose(a.u, b.u, rtol=1e-14, atol=0))


# ================================================================ D. numerical behaviour
class Numerical(Base):
    def test_well_conditioned(self):
        sol = fss.solve_static(cantilever(), "LC1")
        self.assertGreater(sol.rcond, fss.RCOND_WARN)
        self.assertEqual(sol.warnings, ())
        self.assertLessEqual(sol.residual, 1e-14)
        self.assertLessEqual(max(sol.equilibrium), fss.EQUILIBRIUM_TOL)

    def test_singular_matrix(self):
        e = self.rejects("FS302", fss.solve_partitioned, np.array([[1.0, 1.0], [1.0, 1.0]]), np.array([1.0, 0.0]), ())
        self.assertIn("2 x 2", str(e))

    def test_mechanism_is_rejected_without_solving(self):
        with mock.patch.object(fss, "_dense_solve", wraps=fss._dense_solve) as spy:
            # pinned base (translations only): free rotation of the whole member
            self.rejects("FS302", fss.solve_static,
                         replace(cantilever(), supports=(fsm.FrameSupport(1, flags("111000")),)), "LC1")
            # simply supported without a torsional restraint: free twist about X
            sm = make([(1, (0, 0, 0)), (2, (3, 0, 0)), (3, (6, 0, 0))], [(1, 1, 2, "R", 0), (2, 2, 3, "R", 0)],
                      [(1, "111000"), (3, "011000")], [("P", "nodal", "FY", -1e4, 2)])
            self.rejects("FS302", fss.solve_static, sm, "LC1")
            self.assertEqual(spy.call_count, 0)

    def test_nearly_singular(self):
        K = np.array([[1.0, 1.0], [1.0, 1.0 + 1e-14]])
        self.rejects("FS302", fss.solve_partitioned, K, np.array([1.0, 2.0]), ())

    def test_poorly_conditioned_is_solved_with_warning(self):
        d = 1e-10
        K = np.array([[1.0, 1.0 - d], [1.0 - d, 1.0]])
        s = fss.solve_partitioned(K, np.array([1.0, 1.0]), ())
        self.assertIn("FS401", {w.code for w in s.warnings})
        # forward error is bounded by about cond * eps = 2e10 * 2.2e-16 = 4e-6 (backward error stays tiny)
        self.assertTrue(np.allclose(s.u, [1 / (2 - d)] * 2, rtol=1e-5, atol=0))
        self.assertLess(s.rcond, fss.RCOND_WARN)
        self.assertLessEqual(s.residual, fss.RESIDUAL_TOL)

    def test_indefinite_and_zero_stiffness(self):
        self.rejects("FS301", fss.solve_partitioned, np.array([[1.0, 2.0], [2.0, 1.0]]), np.ones(2), ())
        self.rejects("FS301", fss.solve_partitioned, np.diag([1.0, 0.0]), np.ones(2), ())
        sm = cantilever()
        lonely = replace(sm, nodes=sm.nodes + (fsm.FrameNode(9, (5.0, 5.0, 5.0)),))
        e = self.rejects("FS301", fss.solve_static, lonely, "LC1")
        self.assertIn("node 9", str(e))

    def test_zero_size_free_system(self):
        s = fss.solve_partitioned(np.eye(3) * 5.0, np.array([1.0, 2.0, 3.0]), (0, 1, 2))
        self.assertEqual(s.free, ())
        self.assertTrue(np.array_equal(s.u, np.zeros(3)))
        self.assertTrue(np.array_equal(s.R, -np.array([1.0, 2.0, 3.0])))

    def test_non_finite_inputs(self):
        K = np.eye(2)
        for bad in (math.nan, math.inf):
            Kb = K.copy(); Kb[0, 0] = bad
            self.rejects("FS202", fss.solve_partitioned, Kb, np.ones(2), ())
            self.rejects("FS202", fss.solve_partitioned, K, np.array([1.0, bad]), ())

    def test_non_finite_solution(self):
        self.rejects("FS303", fss.solve_partitioned, np.array([[1e-10]]), np.array([1e300]), ())

    def test_residual_tolerance(self):
        K = np.array([[4.0, 1.0], [1.0, 3.0]]); F = np.array([1.0, 2.0])
        u = np.array([1.0 / 11.0, 7.0 / 11.0])
        self.assertLessEqual(fss.check_residual(K, u, F), 1e-15)
        self.rejects("FS304", fss.check_residual, K, u * (1 + 1e-6), F)
        self.assertLessEqual(fss.solve_partitioned(K, F, ()).residual, 1e-15)

    def test_solver_failure_is_distinct(self):
        with mock.patch.object(fss, "_dense_solve", side_effect=np.linalg.LinAlgError("injected")):
            e = self.rejects("FS306", fss.solve_partitioned, np.eye(2), np.ones(2), ())
        self.assertNotIn("FS302", codes_of(e))

    def test_equilibrium_check(self):
        sm = cantilever()
        sol = fss.solve_static(sm, "LC1")
        pts = [next(n.xyz for n in sm.nodes if n.id == nid) for nid in sol.node_ids]
        fss.check_equilibrium(pts, sol.F, sol.R)
        R = sol.R.copy(); R[5] += 10.0                                     # wrong moment reaction
        self.rejects("FS305", fss.check_equilibrium, pts, sol.F, R)
        R = sol.R.copy(); R[1] *= 0.999
        self.rejects("FS305", fss.check_equilibrium, pts, sol.F, R)


# ================================================================ E. errors
class Errors(Base):
    def test_FS101_model_invalid_for_assembly(self):
        e = self.rejects("FS101", fss.solve_static, replace(cantilever(), materials=()), "LC1")
        self.assertIn("FK108", codes_of(e))

    def test_FS103_support_node_missing(self):
        self.rejects("FS103", fss.solve_static, replace(cantilever(), supports=(fsm.FrameSupport(1, flags("111111")),
                                                                                fsm.FrameSupport(99, flags("100000")))), "LC1")

    def test_FS104_invalid_restraint_arrays(self):
        for bad in ((True,) * 5, (True,) * 7, (True, True, True, True, True, None), (1, 1, 1, 1, 1, 1), None):
            self.rejects("FS104", fss.solve_static, replace(cantilever(), supports=(fsm.FrameSupport(1, bad),)), "LC1")

    def test_FS105_duplicate_support(self):
        sm = cantilever()
        self.rejects("FS105", fss.solve_static, replace(sm, supports=sm.supports + (fsm.FrameSupport(1, flags("100000")),)), "LC1")

    def test_FS106_missing_load_case(self):
        self.rejects("FS106", fss.solve_static, cantilever(), "LC9")
        self.rejects("FS106", fss.solve_static, replace(cantilever(), load_cases=(), loads=()), "LC1")

    def test_FS107_load_with_undefined_case(self):
        sm = make([(1, (0, 0, 0)), (2, (3, 0, 0))], [(1, 1, 2, "R", 0)], [(1, "111111")],
                  [("a", "nodal", "FY", 1.0, 2), ("b", "nodal", "FY", 1.0, 2, "LCX")])
        self.rejects("FS107", fss.solve_static, sm, "LC1")

    def test_FS108_load_on_missing_node(self):
        self.rejects("FS108", fss.solve_static, cantilever(load=("P", "nodal", "FY", 1.0, 42)), "LC1")

    def test_FS109_unsupported_load_kinds(self):
        for kind in ("member_uniform", "member_point", "self_weight"):
            self.rejects("FS109", fss.solve_static, cantilever(load=("P", kind, "Y", 1.0, 1)), "LC1")
        self.rejects("FS109", fss.solve_static, fsm.from_benchmark(bl.get("BM01")), "LC1")
        self.rejects("FS109", fss.solve_static, fsm.from_benchmark(bl.get("BM06")), "LC1")

    def test_FS110_invalid_nodal_loads(self):
        self.rejects("FS110", fss.solve_static, cantilever(load=("P", "nodal", "FQ", 1.0, 2)), "LC1")
        self.rejects("FS110", fss.solve_static, cantilever(load=("P", "nodal", "FY", 1.0, 2, "LC1", "local")), "LC1")
        for bad in (math.nan, math.inf, None, "1.0", True):
            self.rejects("FS110", fss.solve_static, cantilever(load=("P", "nodal", "FY", bad, 2)), "LC1")

    def test_FS111_releases_not_supported(self):
        self.rejects("FS111", fss.solve_static, fsm.from_benchmark(bl.get("BM03")), "LC1")
        self.rejects("FS111", fss.solve_static, fsm.from_benchmark(bl.get("BM04")), "LC1")

    def test_FS112_case_without_loads(self):
        sm = cantilever()
        self.rejects("FS112", fss.solve_static, replace(sm, load_cases=sm.load_cases + (fsm.FrameLoadCase("LC2"),)), "LC2")

    def test_FS113_duplicate_load_or_case_ids(self):
        sm = cantilever()
        self.rejects("FS113", fss.solve_static, replace(sm, loads=sm.loads * 2), "LC1")
        self.rejects("FS113", fss.solve_static, replace(sm, load_cases=sm.load_cases * 2), "LC1")

    def test_FS201_incompatible_dimensions(self):
        self.rejects("FS201", fss.solve_partitioned, np.ones((2, 3)), np.ones(2), ())
        self.rejects("FS201", fss.solve_partitioned, np.eye(3), np.ones(2), ())
        self.rejects("FS201", fss.solve_partitioned, [["a", 1], [1, 1]], np.ones(2), ())
        sm = cantilever()
        other = fas.assemble_global_stiffness(make([(1, (0, 0, 0)), (2, (3, 0, 0)), (3, (6, 0, 0))],
                                                   [(1, 1, 2, "R", 0), (2, 2, 3, "R", 0)]))
        self.rejects("FS201", fss.solve_static, sm, "LC1", assembled=other)

    def test_FS203_non_symmetric(self):
        K = np.array([[2.0, 1.0], [1.0001, 2.0]])
        self.rejects("FS203", fss.solve_partitioned, K, np.ones(2), ())

    def test_FS204_invalid_dof_mapping(self):
        for bad in ((0, 0), (5,), (-1,), (0.0,), (True,)):
            self.rejects("FS204", fss.solve_partitioned, np.eye(3), np.ones(3), bad)
        sm = cantilever()
        g = fas.assemble_global_stiffness(sm)
        shifted = replace(sm, nodes=(sm.nodes[0], replace(sm.nodes[1], id=5)), supports=sm.supports,
                          loads=(replace(sm.loads[0], target=5),), members=(replace(sm.members[0], j=5),))
        self.rejects("FS204", fss.solve_static, shifted, "LC1", assembled=g)

    def test_supplied_assembly_is_used_when_consistent(self):
        sm = cantilever()
        g = fas.assemble_global_stiffness(sm)
        self.assertTrue(np.array_equal(fss.solve_static(sm, "LC1", assembled=g).u, fss.solve_static(sm, "LC1").u))

    def test_all_problems_reported_together(self):
        sm = cantilever(load=("P", "nodal", "FQ", 1.0, 42))
        with self.assertRaises(fss.SolveError) as cm:
            fss.solve_static(replace(sm, supports=sm.supports + (fsm.FrameSupport(77, flags("1" * 6)),)), "LC1")
        self.assertLessEqual({"FS103", "FS108", "FS110"}, codes_of(cm.exception))


# ================================================================ benchmarks (read-only, partial checks)
class Benchmarks(Base):
    def check(self, bid, pairs):
        b = bl.get(bid)
        sm = fsm.from_benchmark(b)
        sol = fss.solve_static(sm, "LC1")
        for rid, node, vec, k in pairs:
            got, want = node_vals(sol, node, vec)[k], b.result(rid).value
            if want == 0.0:
                self.small(got, 1e4, rid)
            else:
                self.close(got, want, 1e-9, rid)
        self.balanced(sm, sol, 1e5)
        return sol

    def test_bm02(self):
        self.check("BM02", [("B02_UY_TIP", 2, "u", 1), ("B02_R1_FY", 1, "R", 1), ("B02_R1_FX", 1, "R", 0),
                            ("B02_R1_MZ", 1, "R", 5)])

    def test_bm05(self):
        self.check("BM05", [("B05_UX_TIP", 2, "u", 0), ("B05_UY_TIP", 2, "u", 1), ("B05_UZ_TIP", 2, "u", 2),
                            ("B05_R1_FX", 1, "R", 0), ("B05_R1_FY", 1, "R", 1), ("B05_R1_FZ", 1, "R", 2),
                            ("B05_R1_MX", 1, "R", 3), ("B05_R1_MY", 1, "R", 4), ("B05_R1_MZ", 1, "R", 5)])

    def test_bm07(self):
        self.check("BM07", [("B07_UY_TIP", 2, "u", 1), ("B07_RZ_TIP", 2, "u", 5), ("B07_R1_FY", 1, "R", 1),
                            ("B07_R1_MZ", 1, "R", 5)])

    def test_benchmarks_unchanged(self):
        before = bl.all_benchmarks()
        for bid in ("BM02", "BM05", "BM07"):
            fss.solve_static(fsm.from_benchmark(bl.get(bid)), "LC1")
        self.assertEqual(bl.all_benchmarks(), before)
        from test_workbench_phase43d import REGISTER_SHA256, sha
        self.assertEqual(sha(bl.APPROVED_REFERENCES), REGISTER_SHA256)


# ================================================================ scope, isolation, integrity
class Scope(unittest.TestCase):
    def text(self):
        return SOLVE_FILE.read_text(encoding="utf-8")

    def tree(self):
        return ast.parse(self.text())

    def test_imports(self):
        imported = set()
        for n in ast.walk(self.tree()):
            if isinstance(n, ast.Import):
                imported |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                imported.add((n.module or "").split(".")[0])
        self.assertLessEqual(imported, {"__future__", "math", "dataclasses", "typing", "numpy",
                                        "frame_solver_protocol", "frame_solver_model", "frame_solver_assembly"})

    def test_no_stage5_or_later_functionality(self):
        names = {n.name.lower() for n in ast.walk(self.tree()) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        for word in ("uniform", "fixed_end", "member_load", "condens", "interior", "end_force", "modal",
                     "dynamic", "worker", "client", "self_weight", "mode_shape", "mechanism"):
            self.assertFalse([n for n in names if word in n], word)
        text = self.text()
        for forbidden in ("linalg.inv", "pinv", "lstsq", "scipy", "rev2_kernel", "prof_kernel", "frame_adapter",
                          "frame3d_analysis", "cube_6m_Rev2", "workbench_benchmark_library", "eval(", "exec(",
                          "subprocess", "PyQt", "local_stiffness(", "np.kron", "transform_stiffness(",
                          "transformation_matrix("):
            self.assertNotIn(forbidden, text, forbidden)
        self.assertIn("fas.assemble_global_stiffness", text)

    def test_derivation_documented(self):
        doc = ast.get_docstring(self.tree())
        for phrase in ("K_ff @ u_f = F_f", "R = K @ u - F", "eigvalsh", "no inverse", "1000 * n_f * eps", "1e-10",
                       "1e-9", "1e-8", "frame_solver_assembly", "Stage 7", "prescribed", "supports apply"):
            self.assertIn(phrase, doc, phrase)

    def test_every_code_has_a_test(self):
        codes = set(re.findall(r'"(FS\d{3})"', self.text()))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertGreaterEqual(len(codes), 20)
        self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [])

    def test_clean_process_loads_no_professor_code(self):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '.')\n"
                "import frame_solver_solve as fss, frame_solver_model as fsm, workbench_benchmark_library as bl\n"
                "s = fss.solve_static(fsm.from_benchmark(bl.get('BM02')), 'LC1')\n"
                f"bad = sorted(m for m in {SOLVER_MODULES!r} + ('scipy', 'PyQt6', 'rev2_kernel', 'prof_kernel', "
                "'prof_kernel_b', 'frame_adapter') if m in sys.modules)\n"
                "print(round(float(s.u[7]), 8), bad)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True,
                             timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "-0.05625 []")

    def test_earlier_stage_files_unchanged(self):
        pins = {"frame_solver_protocol.py": "3a526a301545265a2134f06a564ea790e6c701207dc574c2de6df175a21368f5",
                "frame_solver_model.py": "c02c71b4ac342fc89c23928a68907f814e7491e0612775eec0a8415b0eefcfeb",
                "frame_solver_axes.py": "b883b92082f123f8e41f4a56f753eaaa08cebd8bbd3f9f8f30ef154a11d8a072",
                "frame_solver_core.py": "76cb4151d8e6ce2c6f5e2ee3de2b18c3823de6a01a239eb58664e8960a96a23c",
                "frame_solver_assembly.py": "36527816a91fd90ac1cbf3337e81645d14599662aea9d8a5e487fef331cd3174",
                "tests/test_frame_solver_stage0.py": "15d1e067639f80817e5c7994a48c876e13335a8b60008f1df7971620a32f6932",
                "tests/test_frame_solver_stage1_axes.py": "6edf4feb614208be34bbe01e45fced8d5691eeb6b2796aa64a3641bf137b0de9",
                "tests/test_frame_solver_stage2_stiffness.py": "be1cd74f74f8ad59573c2e03543f4b4f64c1ac2a0f1372a454cd6539fd2ee8ba",
                "tests/test_frame_solver_stage3_assembly.py": "3670476a0fc915fb836df65d5394929043b37748be8798d2e4252923c2199b20"}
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
