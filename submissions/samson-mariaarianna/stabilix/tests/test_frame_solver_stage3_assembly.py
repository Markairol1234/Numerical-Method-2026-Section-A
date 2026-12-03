"""Path B, Stage 3 tests: local/global transformation and global stiffness assembly.

Written BEFORE frame_solver_assembly.py exists (test-first). Transformation and
assembly only: no supports, no boundary conditions, no solving, no loads, no releases.

Independent oracles in this file (never the production functions themselves):
- T built here with numpy.kron(I4, dcm); local components by direct dot products with
  the Stage 1 axis vectors;
- k_global by an explicit index-sum (einsum) of T[p,a] k[p,q] T[q,b];
- a separate test assembler using Boolean gather matrices, K = sum L^T k_g L;
- hand-written direction cosines and stiffness entries for cardinal members and the
  benchmarks; rigid-body motions built from kinematics (t, omega x (p - p0)).
Tolerances: matrices 1e-12 relative to max|K|; eigenvalues <= 1e-10 * lambda_max are zero."""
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

import numpy as np

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from test_workbench import SOLVER_MODULES, snapshot  # noqa: E402

import workbench_benchmark_library as bl  # noqa: E402
import frame_solver_model as fsm  # noqa: E402
import frame_solver_axes as fsa  # noqa: E402
import frame_solver_core as fsc  # noqa: E402
import frame_solver_assembly as fas  # noqa: E402

ASM_FILE = ROOT / "frame_solver_assembly.py"
NO_REL = (False,) * 6
STEEL = fsm.FrameMaterial("S", 200e9, 77e9, None)
ALU = fsm.FrameMaterial("AL", 70e9, 26e9, None)
SEC = fsm.FrameSection("R", 0.01, 8.0e-6, 5.0e-6, 1.0e-5)
SEC2 = fsm.FrameSection("T", 2.5e-3, 3.0e-5, 4.0e-7, 1.1e-7)
ROUND = fsm.FrameSection("O", 0.02, 6.0e-6, 6.0e-6, 1.2e-5)       # Iy = Iz


def make(nodes, members, materials=(STEEL, ALU), sections=(SEC, SEC2, ROUND), name="t"):
    """nodes: [(id, xyz)]; members: [(id, i, j, material, section, beta)]."""
    return fsm.FrameModel(name, "REV03_YUP", tuple(fsm.FrameNode(n, tuple(map(float, p))) for n, p in nodes),
                          tuple(materials), tuple(sections),
                          tuple(fsm.FrameMember(m, i, j, ma, s, float(b), NO_REL, NO_REL) for m, i, j, ma, s, b in members),
                          (), (), ())


def codes_of(exc):
    return {d.code for d in exc.diagnostics}


def kron_T(dcm):
    return np.kron(np.eye(4), np.asarray(dcm, float))


def k_local_for(model, m):
    """Stage 2 local stiffness from the model, mapping done here (Iz = I_strong, Iy = I_weak)."""
    xyz = {n.id: n.xyz for n in model.nodes}
    ax = fsa.member_axes(xyz[m.i], xyz[m.j], m.beta)
    mat = next(x for x in model.materials if x.id == m.material)
    sec = next(s for s in model.sections if s.id == m.section)
    return ax, fsc.local_stiffness(mat.E, mat.G, sec.A, sec.I_weak, sec.I_strong, sec.J, ax.length)


def ref_assemble(model):
    """Independent test assembler: K = sum_e L_e^T (T^T k T) L_e with Boolean L_e."""
    ids = sorted(n.id for n in model.nodes)
    idx = {nid: k for k, nid in enumerate(ids)}
    N = 6 * len(ids)
    K = np.zeros((N, N))
    parts = []
    for m in model.members:
        ax, kl = k_local_for(model, m)
        T = kron_T(ax.dcm)
        kg = np.einsum("pa,pq,qb->ab", T, kl, T)
        dofs = [6 * idx[m.i] + r for r in range(6)] + [6 * idx[m.j] + r for r in range(6)]
        Lb = np.zeros((12, N))
        for p, g in enumerate(dofs):
            Lb[p, g] = 1.0
        K += Lb.T @ kg @ Lb
        parts.append((m.id, dofs, T, kl))
    return K, parts


def rigid_motions(points):
    """Six global rigid-body vectors for nodes at `points` (sorted-ID order)."""
    out = []
    pts = [np.asarray(p, float) for p in points]
    p0 = pts[0]
    for k in range(3):
        t = np.zeros(3); t[k] = 1.0
        out.append(np.concatenate([np.concatenate([t, np.zeros(3)]) for _ in pts]))
    for k in range(3):
        w = np.zeros(3); w[k] = 1.0
        out.append(np.concatenate([np.concatenate([np.cross(w, p - p0), w]) for p in pts]))
    return np.array(out)


def n_zero_eigs(K):
    lam = np.linalg.eigvalsh(K)
    tol = 1e-10 * lam.max()
    assert not np.any(lam < -tol), lam
    return int(np.sum(np.abs(lam) <= tol))


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def frame3d():
    """Box frame 4 x 5 x 3 (Y up), non-sequential IDs, mixed properties and betas, one brace."""
    nodes = [(101, (0, 0, 0)), (7, (4, 0, 0)), (55, (4, 0, 3)), (3, (0, 0, 3)),
             (900, (0, 5, 0)), (12, (4, 5, 0)), (40, (4, 5, 3)), (8, (0, 5, 3))]
    members = [(1, 101, 900, "S", "R", 0.0), (2, 7, 12, "S", "R", math.pi / 2), (3, 55, 40, "S", "T", 0.3),
               (4, 3, 8, "AL", "R", -1.1), (5, 900, 12, "S", "T", 0.0), (6, 12, 40, "AL", "R", 0.25),
               (7, 40, 8, "S", "O", 0.0), (8, 8, 900, "S", "R", 2.0), (9, 101, 40, "AL", "T", 0.7)]
    return make(nodes, members)


class Base(unittest.TestCase):
    def assertMatrixClose(self, a, b, rel=1e-12):
        a, b = np.asarray(a, float), np.asarray(b, float)
        self.assertEqual(a.shape, b.shape)
        scale = max(np.max(np.abs(a)), np.max(np.abs(b)), 1e-300)
        self.assertLessEqual(float(np.max(np.abs(a - b))) / scale, rel)

    def rejects(self, code, fn, *args, **kw):
        with self.assertRaises(fas.AssemblyError) as cm:
            fn(*args, **kw)
        self.assertIn(code, codes_of(cm.exception), cm.exception)
        return cm.exception


# ================================================================ A. transformation matrix
class TransformationMatrix(Base):
    CARDINAL = {  # end point from origin: hand-derived Stage 1 dcm rows (x, y, z), beta = 0
        "+X": ((1, 0, 0), ((1, 0, 0), (0, 1, 0), (0, 0, 1))),
        "+Y": ((0, 1, 0), ((0, 1, 0), (0, 0, 1), (1, 0, 0))),     # reference Z: y = Z, z = Y x Z = X
        "+Z": ((0, 0, 1), ((0, 0, 1), (0, 1, 0), (-1, 0, 0))),    # y = Y, z = Z x Y = -X
        "-X": ((-1, 0, 0), ((-1, 0, 0), (0, 1, 0), (0, 0, -1))),  # z = -X x Y = -Z
    }

    def test_cardinal_members(self):
        for name, (end, rows) in self.CARDINAL.items():
            ax = fsa.member_axes((0, 0, 0), end, 0.0)
            T = fas.transformation_matrix(ax.dcm)
            self.assertEqual(T.shape, (12, 12), name)
            self.assertEqual(T.dtype, np.float64)
            self.assertTrue(np.array_equal(T, kron_T(rows)), name)

    def test_four_blocks_and_zeros(self):
        ax = fsa.member_axes((1.0, 2.0, 3.0), (4.0, -1.0, 5.5), 0.7)
        T = fas.transformation_matrix(ax.dcm)
        lam = np.array(ax.dcm)
        mask = np.zeros((12, 12), bool)
        for b in range(4):
            self.assertTrue(np.array_equal(T[3 * b:3 * b + 3, 3 * b:3 * b + 3], lam), b)
            mask[3 * b:3 * b + 3, 3 * b:3 * b + 3] = True
        self.assertTrue(np.all(T[~mask] == 0.0))

    def test_nonzero_beta(self):
        T = fas.transformation_matrix(fsa.member_axes((0, 0, 0), (2, 0, 0), math.pi / 2).dcm)
        expect = ((1, 0, 0), (0, 0, 1), (0, -1, 0))                 # y = Z, z = X x Z = -Y
        self.assertMatrixClose(T[:3, :3], expect, 1e-15)
        for beta in (0.3, -1.2, 2.9):
            ax = fsa.member_axes((0, 1, 0), (3, 2, -1), beta)
            self.assertTrue(np.array_equal(fas.transformation_matrix(ax.dcm), kron_T(ax.dcm)))

    def test_orthogonality_determinant_transpose(self):
        for beta in (0.0, 0.7, -2.0):
            ax = fsa.member_axes((1.0, 2.0, 3.0), (4.0, -1.0, 5.5), beta)
            T = fas.transformation_matrix(ax.dcm)
            lam = T[:3, :3]
            self.assertMatrixClose(T.T @ T, np.eye(12), 1e-14)
            self.assertMatrixClose(T @ T.T, np.eye(12), 1e-14)
            self.assertAlmostEqual(float(np.dot(lam[0], np.cross(lam[1], lam[2]))), 1.0, places=13)  # right-handed
            self.assertAlmostEqual(float(np.linalg.det(T)), 1.0, places=12)
            self.assertMatrixClose(np.linalg.inv(T), T.T, 1e-13)

    def test_deterministic(self):
        ax = fsa.member_axes((1.0, 2.0, 3.0), (4.0, -1.0, 5.5), 0.7)
        self.assertTrue(np.array_equal(fas.transformation_matrix(ax.dcm), fas.transformation_matrix(ax.dcm)))

    def test_accepts_tuple_or_array(self):
        ax = fsa.member_axes((0, 0, 0), (1, 1, 1), 0.2)
        self.assertTrue(np.array_equal(fas.transformation_matrix(ax.dcm),
                                       fas.transformation_matrix(np.array(ax.dcm))))


# ================================================================ B. transformation invariants
class TransformationInvariants(Base):
    def setUp(self):
        self.ax = fsa.member_axes((1.0, 2.0, 3.0), (4.0, -1.0, 5.5), 0.7)
        self.T = fas.transformation_matrix(self.ax.dcm)
        self.kl = fsc.local_stiffness(200e9, 77e9, 0.01, 5e-6, 8e-6, 1e-5, self.ax.length)
        self.kg = fas.transform_stiffness(self.kl, self.T)

    def test_d_local_is_T_d_global(self):
        rng = np.random.default_rng(31)
        x, y, z = (np.array(v) for v in (self.ax.x, self.ax.y, self.ax.z))
        for _ in range(20):
            a, b, c, d = (rng.normal(size=3) for _ in range(4))     # translations / rotations at i, j
            dg = np.concatenate([a, b, c, d])
            expect = np.array([v @ e for v in (a, b, c, d) for e in (x, y, z)])
            self.assertMatrixClose(self.T @ dg, expect, 1e-14)
            self.assertMatrixClose(self.T.T @ (self.T @ dg), dg, 1e-14)

    def test_k_global_is_TtkT(self):
        self.assertMatrixClose(self.kg, np.einsum("pa,pq,qb->ab", self.T, self.kl, self.T), 1e-13)
        self.assertTrue(np.array_equal(self.kg, self.kg.T))
        self.assertEqual(self.kg.shape, (12, 12))

    def test_strain_energy_preserved(self):
        rng = np.random.default_rng(32)
        for _ in range(100):
            dg = rng.normal(size=12)
            u_g = dg @ self.kg @ dg
            u_l = (self.T @ dg) @ self.kl @ (self.T @ dg)
            self.assertTrue(math.isclose(u_g, u_l, rel_tol=1e-10, abs_tol=1e-6), (u_g, u_l))

    def test_positive_semidefinite_and_same_spectrum(self):
        lam_g, lam_l = np.linalg.eigvalsh(self.kg), np.linalg.eigvalsh(self.kl)
        self.assertEqual(n_zero_eigs(self.kg), 6)
        self.assertLessEqual(np.max(np.abs(lam_g - lam_l)) / lam_l.max(), 1e-12)

    def test_global_rigid_body_motions(self):
        pi, pj = (1.0, 2.0, 3.0), (4.0, -1.0, 5.5)
        R = rigid_motions([pi, pj])
        for r in R:
            self.assertLessEqual(np.max(np.abs(self.kg @ r)), 1e-10 * np.max(np.abs(self.kg)) * 10)
        self.assertEqual(np.linalg.matrix_rank(R), 6)

    def test_invariance_under_rotation_about_Y(self):
        pi, pj = np.array([1.0, 2.0, 3.0]), np.array([4.0, -1.0, 5.5])   # not near vertical
        for a in (0.4, 1.9, -2.7):
            Q = rot_y(a)
            ax2 = fsa.member_axes(tuple(Q @ pi), tuple(Q @ pj), 0.7)
            kg2 = fas.transform_stiffness(self.kl, fas.transformation_matrix(ax2.dcm))
            Qb = np.kron(np.eye(4), Q)
            self.assertMatrixClose(kg2, Qb @ self.kg @ Qb.T, 1e-12)

    def test_invariance_under_any_rotation_for_round_section(self):
        rng = np.random.default_rng(33)
        pi, pj = np.array([0.0, 0.0, 0.0]), np.array([2.0, 0.5, -1.0])
        kl = fsc.local_stiffness(200e9, 77e9, 0.02, 6e-6, 6e-6, 1.2e-5, float(np.linalg.norm(pj - pi)))
        kg = fas.transform_stiffness(kl, fas.transformation_matrix(fsa.member_axes(tuple(pi), tuple(pj), 0.0).dcm))
        for _ in range(10):
            Q, r = np.linalg.qr(rng.normal(size=(3, 3)))
            Q = Q @ np.diag(np.sign(np.diag(r)))
            if np.linalg.det(Q) < 0:
                Q[:, 0] *= -1
            ax2 = fsa.member_axes(tuple(Q @ pi), tuple(Q @ pj), float(rng.uniform(-3, 3)))
            kg2 = fas.transform_stiffness(kl, fas.transformation_matrix(ax2.dcm))
            Qb = np.kron(np.eye(4), Q)
            self.assertMatrixClose(kg2, Qb @ kg @ Qb.T, 1e-11)


# ================================================================ C. DOF mapping
class DofMapping(Base):
    def test_sequential_ids(self):
        sm = make([(1, (0, 0, 0)), (2, (1, 0, 0)), (3, (2, 0, 0))], [(1, 1, 2, "S", "R", 0), (2, 2, 3, "S", "R", 0)])
        self.assertEqual(fas.node_index_map(sm), {1: 0, 2: 1, 3: 2})
        self.assertEqual(fas.member_global_dofs(sm, 2), tuple(range(6, 18)))

    def test_non_sequential_and_negative_ids(self):
        sm = make([(40, (0, 0, 0)), (7, (1, 0, 0)), (1000, (2, 0, 0)), (-3, (0, 1, 0))],
                  [(5, 7, 1000, "S", "R", 0), (9, 40, -3, "S", "R", 0)])
        self.assertEqual(fas.node_index_map(sm), {-3: 0, 7: 1, 40: 2, 1000: 3})
        self.assertEqual(fas.member_global_dofs(sm, 5), tuple(range(6, 12)) + tuple(range(18, 24)))
        self.assertEqual(fas.member_global_dofs(sm, 9), tuple(range(12, 18)) + tuple(range(0, 6)))

    def test_string_ids(self):
        s = make([("N10", (0, 0, 0)), ("A", (3, 0, 0)), ("B2", (3, 2, 1))],
                 [("m1", "N10", "A", "S", "R", 0.0), ("m2", "A", "B2", "AL", "T", 0.4)])
        self.assertEqual(fas.node_index_map(s), {"A": 0, "B2": 1, "N10": 2})
        self.assertEqual(fas.member_global_dofs(s, "m1"), tuple(range(12, 18)) + tuple(range(0, 6)))
        i = make([(3, (0, 0, 0)), (1, (3, 0, 0)), (2, (3, 2, 1))],
                 [(1, 3, 1, "S", "R", 0.0), (2, 1, 2, "AL", "T", 0.4)])
        self.assertTrue(np.array_equal(fas.assemble_global_stiffness(s).K, fas.assemble_global_stiffness(i).K))

    def test_mapping_independent_of_declaration_order(self):
        sm = frame3d()
        rev = replace(sm, nodes=tuple(reversed(sm.nodes)), members=tuple(reversed(sm.members)))
        self.assertEqual(fas.node_index_map(sm), fas.node_index_map(rev))
        a, b = fas.assemble_global_stiffness(sm), fas.assemble_global_stiffness(rev)
        self.assertEqual(a.node_ids, b.node_ids)
        self.assertMatrixClose(a.K, b.K, 1e-15)

    def test_both_end_orders(self):
        for beta in (0.0, 0.6):
            f = make([(1, (0, 0, 0)), (2, (2, 1, -1))], [(1, 1, 2, "S", "R", beta)])
            r = make([(1, (0, 0, 0)), (2, (2, 1, -1))], [(1, 2, 1, "S", "R", -beta)])
            self.assertEqual(fas.member_global_dofs(r, 1), tuple(range(6, 12)) + tuple(range(0, 6)))
            self.assertMatrixClose(fas.assemble_global_stiffness(f).K, fas.assemble_global_stiffness(r).K, 1e-12)

    def test_shared_node(self):
        sm = make([(1, (0, 0, 0)), (2, (2, 0, 0)), (3, (2, 2, 0))], [(1, 1, 2, "S", "R", 0), (2, 2, 3, "S", "R", 0)])
        d1, d2 = set(fas.member_global_dofs(sm, 1)), set(fas.member_global_dofs(sm, 2))
        self.assertEqual(d1 & d2, set(range(6, 12)))

    def test_dof_labels(self):
        g = fas.assemble_global_stiffness(make([(5, (0, 0, 0)), (2, (1, 0, 0))], [(1, 5, 2, "S", "R", 0)]))
        self.assertEqual(fas.GLOBAL_DOF_LABELS, ("UX", "UY", "UZ", "RX", "RY", "RZ"))
        self.assertEqual(g.dof_labels[:7], ((2, "UX"), (2, "UY"), (2, "UZ"), (2, "RX"), (2, "RY"), (2, "RZ"), (5, "UX")))
        self.assertEqual(len(g.dof_labels), g.n_dofs)

    def test_invalid_mapping_inputs(self):
        base = [(1, (0, 0, 0)), (2, (1, 0, 0))]
        mem = [(1, 1, 2, "S", "R", 0)]
        self.rejects("FK101", fas.node_index_map, make(base + [(2, (5, 0, 0))], mem))
        for bad in ("2", 2.0, True, None):
            self.rejects("FK102", fas.node_index_map, make([(1, (0, 0, 0)), (bad, (1, 0, 0))], mem))
        self.rejects("FK106", fas.member_global_dofs, make(base, [(1, 1, 42, "S", "R", 0)]), 1)
        self.rejects("FK107", fas.member_global_dofs, make(base, [(1, 1, 1, "S", "R", 0)]), 1)
        self.rejects("FK109", fas.member_global_dofs, make(base, mem), 99)


# ================================================================ D/E. assembly
class Assembly(Base):
    def compare_with_reference(self, sm):
        g = fas.assemble_global_stiffness(sm)
        K_ref, parts = ref_assemble(sm)
        self.assertEqual(g.K.shape, (6 * len(sm.nodes),) * 2)
        self.assertEqual(g.n_dofs, 6 * len(sm.nodes))
        self.assertMatrixClose(g.K, K_ref, 1e-12)
        self.assertTrue(np.array_equal(g.K, g.K.T))
        self.assertTrue(np.all(np.isfinite(g.K)))
        for mid, dofs, _T, _kl in parts:
            self.assertEqual(g.member_dofs[mid], tuple(dofs))
        return g, parts

    def test_single_member(self):
        sm = make([(1, (0, 0, 0)), (2, (1.5, 2.0, -0.5))], [(1, 1, 2, "S", "R", 0.4)])
        g, _ = self.compare_with_reference(sm)
        c = fas.member_global_stiffness(sm, 1)
        self.assertTrue(np.array_equal(g.K, c.k_global))
        self.assertEqual(g.storage, "dense")

    def test_single_member_placement_when_i_has_higher_index(self):
        sm = make([(9, (0, 0, 0)), (2, (2, 0, 0))], [(1, 9, 2, "S", "R", 0)])
        g = fas.assemble_global_stiffness(sm)
        kl = fsc.local_stiffness(200e9, 77e9, 0.01, 5e-6, 8e-6, 1e-5, 2.0)
        # node 9 -> index 1 (DOFs 6-11), node 2 -> index 0 (DOFs 0-5); T = I
        self.assertMatrixClose(g.K[6:12, 6:12], kl[:6, :6], 1e-15)
        self.assertMatrixClose(g.K[0:6, 0:6], kl[6:, 6:], 1e-15)
        self.assertMatrixClose(g.K[6:12, 0:6], kl[:6, 6:], 1e-15)

    def test_vertical_member_hand_entries(self):
        L, E = 4.0, 200e9
        g = fas.assemble_global_stiffness(make([(1, (0, 0, 0)), (2, (0, L, 0))], [(1, 1, 2, "S", "R", 0)]))
        K = g.K
        # local x = Y, y = Z, z = X: axial -> UY, v (Iz) -> UZ, w (Iy) -> UX
        self.assertTrue(math.isclose(K[7, 7], E * 0.01 / L, rel_tol=1e-14))
        self.assertTrue(math.isclose(K[8, 8], 12 * E * 8e-6 / L ** 3, rel_tol=1e-14))
        self.assertTrue(math.isclose(K[6, 6], 12 * E * 5e-6 / L ** 3, rel_tol=1e-14))
        self.assertTrue(math.isclose(K[10, 10], 77e9 * 1e-5 / L, rel_tol=1e-14))     # torsion about Y = RY

    def test_two_members_shared_node_additive(self):
        sm = make([(1, (0, 0, 0)), (2, (3, 0, 0)), (3, (3, 2, 1))], [(1, 1, 2, "S", "R", 0), (2, 2, 3, "AL", "T", 0.5)])
        g, parts = self.compare_with_reference(sm)
        k1 = fas.member_global_stiffness(sm, 1).k_global
        k2 = fas.member_global_stiffness(sm, 2).k_global
        self.assertMatrixClose(g.K[6:12, 6:12], k1[6:, 6:] + k2[:6, :6], 1e-14)
        self.assertTrue(np.all(g.K[0:6, 12:18] == 0.0))                      # nodes 1 and 3 not connected
        self.assertGreater(abs(g.K[6, 6]), abs(k1[6, 6]))

    def test_multi_member_3d_frame(self):
        sm = frame3d()
        g, _ = self.compare_with_reference(sm)
        self.assertEqual(g.node_ids, (3, 7, 8, 12, 40, 55, 101, 900))
        self.assertEqual(n_zero_eigs(g.K), 6)
        xyz = {n.id: n.xyz for n in sm.nodes}
        for r in rigid_motions([xyz[n] for n in g.node_ids]):
            self.assertLessEqual(np.max(np.abs(g.K @ r)), 1e-10 * np.max(np.abs(g.K)) * 10)
        self.assertEqual(len(g.components), 1)
        self.assertEqual(g.unconnected_nodes, ())

    def test_different_properties_are_used(self):
        a = frame3d()
        b = replace(a, materials=(STEEL, replace(ALU, E=140e9)))
        self.assertFalse(np.array_equal(fas.assemble_global_stiffness(a).K, fas.assemble_global_stiffness(b).K))
        self.compare_with_reference(b)

    def test_disconnected_components_and_unconnected_node(self):
        sm = make([(1, (0, 0, 0)), (2, (2, 0, 0)), (10, (0, 5, 0)), (11, (1, 6, 2)), (20, (9, 9, 9))],
                  [(1, 1, 2, "S", "R", 0), (2, 10, 11, "AL", "T", 0.3)])
        g, _ = self.compare_with_reference(sm)
        self.assertEqual(g.components, ((1, 2), (10, 11)))
        self.assertEqual(g.unconnected_nodes, (20,))
        self.assertTrue(np.all(g.K[24:30, :] == 0.0) and np.all(g.K[:, 24:30] == 0.0))
        self.assertTrue(np.all(g.K[0:12, 12:24] == 0.0))
        self.assertEqual(n_zero_eigs(g.K), 6 + 6 + 6)

    def test_deterministic(self):
        a, b = fas.assemble_global_stiffness(frame3d()), fas.assemble_global_stiffness(frame3d())
        self.assertTrue(np.array_equal(a.K, b.K))
        self.assertEqual((a.node_ids, a.member_dofs, a.dof_labels), (b.node_ids, b.member_dofs, b.dof_labels))

    def test_energy_equals_sum_of_element_energies(self):
        sm = frame3d()
        g = fas.assemble_global_stiffness(sm)
        _K, parts = ref_assemble(sm)
        rng = np.random.default_rng(34)
        for _ in range(50):
            D = rng.normal(size=g.n_dofs)
            total = sum((T @ D[dofs]) @ kl @ (T @ D[dofs]) for _m, dofs, T, kl in parts)
            self.assertTrue(math.isclose(D @ g.K @ D, total, rel_tol=1e-10))

    def test_contribution_metadata(self):
        sm = frame3d()
        c = fas.member_global_stiffness(sm, 9)
        ax, kl = k_local_for(sm, sm.members[8])
        self.assertEqual((c.member_id, c.i, c.j), (9, 101, 40))
        self.assertMatrixClose(c.dcm, ax.dcm, 0)
        self.assertTrue(np.array_equal(c.T, kron_T(ax.dcm)))
        self.assertMatrixClose(c.k_local, kl, 0)
        self.assertEqual(c.dofs, fas.member_global_dofs(sm, 9))

    def test_supports_and_releases_are_not_applied(self):
        g = fas.assemble_global_stiffness(fsm.from_benchmark(bl.get("BM02")))     # fixed cantilever
        self.assertEqual(n_zero_eigs(g.K), 6)                                      # free-free: no supports
        self.assertEqual(g.members_with_releases, ())


# ================================================================ E. benchmarks (read-only)
class Benchmarks(Base):
    def g(self, bid):
        sm = fsm.from_benchmark(bl.get(bid))
        g = fas.assemble_global_stiffness(sm)
        K_ref, _ = ref_assemble(sm)
        self.assertMatrixClose(g.K, K_ref, 1e-12)
        return sm, g

    def test_bm01_bm02_bm07_along_x(self):
        for bid, L, I in (("BM01", 6.0, 8e-6), ("BM02", 3.0, 8e-6), ("BM07", 6.0, 1e-4)):
            sm, g = self.g(bid)
            self.assertEqual(g.node_ids, (1, 2))
            self.assertEqual(g.member_dofs[1], tuple(range(12)))
            self.assertTrue(np.array_equal(fas.member_global_stiffness(sm, 1).T, np.eye(12)))
            self.assertMatrixClose(g.K, fsc.member_local_stiffness(sm, 1), 1e-15)
            self.assertTrue(math.isclose(g.K[7, 7], 12 * 200e9 * I / L ** 3, rel_tol=1e-14), bid)   # UY: Iz

    def test_bm03_geometry_only(self):
        sm, g = self.g("BM03")
        self.assertEqual(g.n_dofs, 18)
        self.assertEqual(g.members_with_releases, (1, 2, 3))     # truss releases NOT applied (Stage 6)
        c = fas.member_global_stiffness(sm, 2)
        self.assertMatrixClose(c.dcm[0], (2 / math.sqrt(13), 3 / math.sqrt(13), 0.0), 1e-15)
        self.assertEqual(n_zero_eigs(g.K), 6)

    def test_bm04_connectivity_and_vertical_leg(self):
        sm, g = self.g("BM04")
        self.assertEqual(g.node_ids, (1, 2, 3, 4, 5))
        self.assertEqual(g.member_dofs[2], tuple(range(6, 18)))
        shared = set(g.member_dofs[1]) & set(g.member_dofs[2])
        self.assertEqual(shared, set(range(6, 12)))
        c = fas.member_global_stiffness(sm, 4)                 # (8,3) -> (8,0), beta = 90 deg, reference Z
        self.assertMatrixClose(c.dcm, ((0, -1, 0), (-1, 0, 0), (0, 0, -1)), 1e-15)
        self.assertEqual(g.members_with_releases, (2,))
        self.assertEqual(n_zero_eigs(g.K), 6)

    def test_bm05_vertical_cantilever_orientation(self):
        sm, g = self.g("BM05")
        L, E = 3.0, 200e9
        self.assertMatrixClose(fas.member_global_stiffness(sm, 1).dcm, ((0, 0, 1), (0, 1, 0), (-1, 0, 0)), 0)
        self.assertTrue(math.isclose(g.K[6, 6], 12 * E * 5e-6 / L ** 3, rel_tol=1e-14))     # UX: local z, Iy
        self.assertTrue(math.isclose(g.K[7, 7], 12 * E * 8e-6 / L ** 3, rel_tol=1e-14))     # UY: local y, Iz
        self.assertTrue(math.isclose(g.K[8, 8], E * 0.01 / L, rel_tol=1e-14))               # UZ: axial

    def test_bm06_shared_node(self):
        sm, g = self.g("BM06")
        L, EI, EA = 3.0, 200e9 * 1e-4, 200e9 * 0.01
        self.assertTrue(math.isclose(g.K[6, 6], 2 * EA / L, rel_tol=1e-14))
        self.assertTrue(math.isclose(g.K[7, 7], 2 * 12 * EI / L ** 3, rel_tol=1e-14))
        self.assertTrue(math.isclose(g.K[11, 11], 2 * 4 * EI / L, rel_tol=1e-14))
        self.assertTrue(np.all(g.K[0:6, 12:18] == 0.0))

    def test_all_benchmarks(self):
        before = bl.all_benchmarks()
        for b in before:
            sm, g = self.g(b.id)
            self.assertEqual(n_zero_eigs(g.K), 6, b.id)
            self.assertEqual(len(g.components), 1)
        self.assertEqual(bl.all_benchmarks(), before)
        from test_workbench_phase43d import REGISTER_SHA256, sha
        self.assertEqual(sha(bl.APPROVED_REFERENCES), REGISTER_SHA256)


# ================================================================ F. errors
class Errors(Base):
    def setUp(self):
        self.ax = fsa.member_axes((0, 0, 0), (1, 2, 3), 0.3)
        self.T = fas.transformation_matrix(self.ax.dcm)
        self.kl = fsc.local_stiffness(200e9, 77e9, 0.01, 5e-6, 8e-6, 1e-5, self.ax.length)

    def test_FT101_bad_dcm_shape(self):
        for bad in (None, [[1, 0, 0], [0, 1, 0]], np.eye(4), [["a", 0, 0], [0, 1, 0], [0, 0, 1]], [[True, 0, 0], [0, 1, 0], [0, 0, 1]]):
            self.rejects("FT101", fas.transformation_matrix, bad)

    def test_FT102_non_finite_dcm(self):
        for v in (math.nan, math.inf):
            d = np.eye(3); d[1, 2] = v
            self.rejects("FT102", fas.transformation_matrix, d)

    def test_FT103_not_a_proper_rotation(self):
        self.rejects("FT103", fas.transformation_matrix, np.diag([1.0, 1.0, -1.0]))      # reflection
        self.rejects("FT103", fas.transformation_matrix, 2.0 * np.eye(3))
        self.rejects("FT103", fas.transformation_matrix, [[1, 0, 0], [0.1, 1, 0], [0, 0, 1]])

    def test_FT201_bad_local_stiffness_shape(self):
        for bad in (None, np.zeros((11, 12)), np.zeros((12, 12, 1)), [["x"] * 12] * 12):
            self.rejects("FT201", fas.transform_stiffness, bad, self.T)

    def test_FT202_non_finite_local_stiffness(self):
        k = self.kl.copy(); k[3, 3] = math.nan
        self.rejects("FT202", fas.transform_stiffness, k, self.T)
        k = self.kl.copy(); k[0, 6] = k[6, 0] = math.inf
        self.rejects("FT202", fas.transform_stiffness, k, self.T)

    def test_FT203_non_symmetric_local_stiffness(self):
        k = self.kl.copy(); k[0, 1] += 1.0e3
        self.rejects("FT203", fas.transform_stiffness, k, self.T)

    def test_FT204_bad_transformation_shape(self):
        for bad in (None, np.eye(11), np.zeros((12, 11)), [["x"] * 12] * 12):
            self.rejects("FT204", fas.transform_stiffness, self.kl, bad)

    def test_FT205_invalid_transformation(self):
        T = self.T.copy(); T[0, 0] = math.nan
        self.rejects("FT205", fas.transform_stiffness, self.kl, T)
        self.rejects("FT205", fas.transform_stiffness, self.kl, 2.0 * np.eye(12))

    def test_FT301_non_finite_transformed_matrix(self):
        c = s = math.sqrt(0.5)
        T = kron_T([[c, s, 0], [-s, c, 0], [0, 0, 1]])
        self.rejects("FT301", fas.transform_stiffness, np.full((12, 12), 1.7e308), T)

    def model(self):
        return make([(1, (0, 0, 0)), (2, (2, 0, 0)), (3, (2, 2, 0))], [(1, 1, 2, "S", "R", 0), (2, 2, 3, "S", "R", 0)])

    def test_FK101_duplicate_node(self):
        sm = self.model()
        self.rejects("FK101", fas.assemble_global_stiffness, replace(sm, nodes=sm.nodes + (fsm.FrameNode(2, (7.0, 0.0, 0.0)),)))

    def test_FK102_unsupported_or_mixed_node_ids(self):
        sm = self.model()
        self.rejects("FK102", fas.assemble_global_stiffness, replace(sm, nodes=sm.nodes + (fsm.FrameNode("4", (7.0, 0.0, 0.0)),)))

    def test_FK103_invalid_coordinates(self):
        sm = self.model()
        for bad in ((math.nan, 0.0, 0.0), (0.0, math.inf, 0.0), (1.0, 2.0), None, ("1", 0.0, 0.0), (True, 0.0, 0.0)):
            self.rejects("FK103", fas.assemble_global_stiffness, replace(sm, nodes=sm.nodes + (fsm.FrameNode(9, bad),)))

    def test_FK104_duplicate_member(self):
        sm = self.model()
        dup = replace(sm.members[1], id=1)
        self.rejects("FK104", fas.assemble_global_stiffness, replace(sm, members=(sm.members[0], dup)))

    def test_FK105_conflicting_material_or_section_ids(self):
        sm = self.model()
        self.rejects("FK105", fas.assemble_global_stiffness, replace(sm, materials=sm.materials + (replace(STEEL, E=1e9),)))
        self.rejects("FK105", fas.assemble_global_stiffness, replace(sm, sections=sm.sections + (replace(SEC, A=1.0),)))

    def test_FK106_missing_node(self):
        sm = self.model()
        self.rejects("FK106", fas.assemble_global_stiffness, replace(sm, members=(replace(sm.members[0], j=77),)))

    def test_FK107_invalid_connectivity(self):
        sm = self.model()
        self.rejects("FK107", fas.assemble_global_stiffness, replace(sm, members=(replace(sm.members[0], j=1),)))

    def test_FK108_missing_material_or_section(self):
        sm = self.model()
        self.rejects("FK108", fas.assemble_global_stiffness, replace(sm, members=(replace(sm.members[0], material="NONE"),)))
        self.rejects("FK108", fas.assemble_global_stiffness, replace(sm, sections=(SEC2,)))
        self.rejects("FK108", fas.member_global_stiffness, replace(sm, materials=()), 1)

    def test_FK109_missing_member(self):
        self.rejects("FK109", fas.member_global_stiffness, self.model(), 5)
        self.rejects("FK109", fas.member_global_dofs, self.model(), 5)

    def test_FK110_incomplete_model(self):
        sm = self.model()
        self.rejects("FK110", fas.assemble_global_stiffness, replace(sm, members=()))
        self.rejects("FK110", fas.assemble_global_stiffness, replace(sm, nodes=(), members=()))
        self.rejects("FK110", fas.node_index_map, replace(sm, nodes=()))

    def test_FK201_member_stiffness_cannot_be_formed(self):
        sm = self.model()
        e = self.rejects("FK201", fas.assemble_global_stiffness, replace(sm, materials=(replace(STEEL, E=None), ALU)))
        self.assertIn("FC202", codes_of(e))                    # Stage 2 diagnostic attached
        same = replace(sm, nodes=(sm.nodes[0], replace(sm.nodes[1], xyz=sm.nodes[0].xyz), sm.nodes[2]))
        e = self.rejects("FK201", fas.assemble_global_stiffness, same)
        self.assertIn("FA202", codes_of(e))                    # Stage 1 diagnostic attached
        e = self.rejects("FK201", fas.assemble_global_stiffness, replace(sm, sections=(replace(SEC, J=math.nan), SEC2)))
        self.assertIn("FC202", codes_of(e))

    def test_FK301_non_finite_global_matrix(self):
        mat = fsm.FrameMaterial("BIG", 1e308, 1.0, None)
        sec = fsm.FrameSection("U", 1.0, 1e-12, 1e-12, 1.0)
        sm = make([(1, (0, 0, 0)), (2, (1, 0, 0)), (3, (2, 0, 0))],
                  [(1, 1, 2, "BIG", "U", 0), (2, 2, 3, "BIG", "U", 0)], materials=(mat,), sections=(sec,))
        self.assertTrue(np.all(np.isfinite(fas.member_global_stiffness(sm, 1).k_global)))
        self.rejects("FK301", fas.assemble_global_stiffness, sm)

    def test_all_problems_reported_together(self):
        sm = self.model()
        bad = replace(sm, members=(replace(sm.members[0], j=77), replace(sm.members[1], section="NONE")))
        with self.assertRaises(fas.AssemblyError) as cm:
            fas.assemble_global_stiffness(bad)
        self.assertLessEqual({"FK106", "FK108"}, codes_of(cm.exception))


# ================================================================ scope, isolation, integrity
class Scope(unittest.TestCase):
    def text(self):
        return ASM_FILE.read_text(encoding="utf-8")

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
                                        "frame_solver_protocol", "frame_solver_model", "frame_solver_axes",
                                        "frame_solver_core"})

    def test_no_stage4_or_later_functionality(self):
        names = {n.name.lower() for n in ast.walk(self.tree()) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        for word in ("support", "restrain", "bound", "partition", "solve", "reaction", "load", "condens",
                     "stabil", "mechanism", "force", "worker", "client", "recover", "interior"):
            self.assertFalse([n for n in names if word in n], word)
        text = self.text()
        for forbidden in ("linalg", "rev2_kernel", "prof_kernel", "frame_adapter", "frame3d_analysis",
                          "cube_6m_Rev2", "element_stiffness_local", "workbench_benchmark_library",
                          "eval(", "exec(", "subprocess", "PyQt"):
            self.assertNotIn(forbidden, text, forbidden)

    def test_reuses_stage1_and_stage2_without_copying(self):
        text = self.text()
        for call in ("fsa.axes_for_member", "fsa.check_axes", "fsc.member_local_stiffness"):
            self.assertIn(call, text)
        for copied in ("REFERENCE_THRESHOLD", "0.95", "12 * EI", "6 * EI", "math.cos", "math.sin",
                       "select_reference", "project_reference", "rotate_about_x"):
            self.assertNotIn(copied, text, copied)

    def test_derivation_documented(self):
        doc = ast.get_docstring(self.tree())
        for phrase in ("d_local = T @ d_global", "k_global = T.T @ k_local @ T", "strain energy", "rows",
                       "global components", "6*n + [0, 1, 2, 3, 4, 5]", "dense", "proper rotation",
                       "frame_solver_core", "test_no_later_stage_functionality", "+=", "releases"):
            self.assertIn(phrase, doc, phrase)

    def test_every_code_has_a_test(self):
        codes = set(re.findall(r'"(F[TK]\d{3})"', self.text()))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertGreaterEqual(len(codes), 20)
        self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [])

    def test_clean_process_loads_no_professor_code(self):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '.')\n"
                "import frame_solver_assembly as fas, frame_solver_model as fsm, workbench_benchmark_library as bl\n"
                "n = [fas.assemble_global_stiffness(fsm.from_benchmark(b)).n_dofs for b in bl.all_benchmarks()]\n"
                f"bad = sorted(m for m in {SOLVER_MODULES!r} + ('scipy', 'PyQt6', 'rev2_kernel', 'prof_kernel', "
                "'prof_kernel_b', 'frame_adapter') if m in sys.modules)\n"
                "print(n, bad)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True,
                             timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[12, 12, 18, 30, 12, 18, 12] []")

    def test_earlier_stage_files_unchanged(self):
        pins = {"frame_solver_protocol.py": "3a526a301545265a2134f06a564ea790e6c701207dc574c2de6df175a21368f5",
                "frame_solver_model.py": "c02c71b4ac342fc89c23928a68907f814e7491e0612775eec0a8415b0eefcfeb",
                "frame_solver_axes.py": "b883b92082f123f8e41f4a56f753eaaa08cebd8bbd3f9f8f30ef154a11d8a072",
                "frame_solver_core.py": "76cb4151d8e6ce2c6f5e2ee3de2b18c3823de6a01a239eb58664e8960a96a23c",
                "tests/test_frame_solver_stage0.py": "15d1e067639f80817e5c7994a48c876e13335a8b60008f1df7971620a32f6932",
                "tests/test_frame_solver_stage1_axes.py": "6edf4feb614208be34bbe01e45fced8d5691eeb6b2796aa64a3641bf137b0de9",
                "tests/test_frame_solver_stage2_stiffness.py": "be1cd74f74f8ad59573c2e03543f4b4f64c1ac2a0f1372a454cd6539fd2ee8ba"}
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
