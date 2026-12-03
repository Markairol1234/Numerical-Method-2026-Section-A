"""Path B, Stage 2 tests: independent 12x12 Euler-Bernoulli 3D frame element stiffness.

Written BEFORE frame_solver_core.py exists (test-first). Element stiffness only: no
transformation, assembly, supports, loads, releases or analysis.

Independent oracles in this file (not the implementation's own equations):
- Gauss-Legendre quadrature of B^T D B with B rebuilt here from the shape functions
  (3- and 5-point rules, exact for these polynomial integrands);
- closed-form deformations: u = PL/EA, theta_x = TL/GJ, cantilever v = PL^3/3EIz,
  theta_z = +PL^2/2EIz, w = PL^3/3EIy, theta_y = -PL^2/2EIy;
- rigid-body vectors constructed from kinematics.
Tolerances: matrix agreement 1e-12 relative to max|k|; eigenvalues |lambda| <= 1e-10 *
lambda_max count as zero (round-off across entries spanning many orders of magnitude)."""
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

CORE_FILE = ROOT / "frame_solver_core.py"
PROPS = dict(E=200e9, G=77e9, A=0.01, Iy=5.0e-6, Iz=8.0e-6, J=1.0e-5, L=3.0)
AX, TO, BZ, BY = (0, 6), (3, 9), (1, 5, 7, 11), (2, 4, 8, 10)


def k_of(**kw):
    p = dict(PROPS, **kw)
    return fsc.local_stiffness(p["E"], p["G"], p["A"], p["Iy"], p["Iz"], p["J"], p["L"])


# ---------------------------------------------------------------- independent oracles
GAUSS = {3: ([-math.sqrt(3 / 5), 0.0, math.sqrt(3 / 5)], [5 / 9, 8 / 9, 5 / 9]),
         5: ([-0.9061798459386640, -0.5384693101056831, 0.0, 0.5384693101056831, 0.9061798459386640],
             [0.2369268850561891, 0.4786286704993665, 0.5688888888888889, 0.4786286704993665,
              0.2369268850561891])}


def b_rows(xi, L):
    """Generalised-strain rows for (axial, torsion, curvature x-y, curvature x-z) over the
    12 local DOFs, rebuilt here from the shape functions."""
    Ba = np.zeros(12); Ba[0], Ba[6] = -1 / L, 1 / L
    Bt = np.zeros(12); Bt[3], Bt[9] = -1 / L, 1 / L
    h1, h2, h3, h4 = (-6 + 12 * xi) / L ** 2, (-4 + 6 * xi) / L, (6 - 12 * xi) / L ** 2, (6 * xi - 2) / L
    Bz = np.zeros(12); Bz[1], Bz[5], Bz[7], Bz[11] = h1, h2, h3, h4           # theta_z = +v'
    By = np.zeros(12); By[2], By[4], By[8], By[10] = h1, -h2, h3, -h4         # theta_y = -w'
    return Ba, Bt, Bz, By


def k_by_quadrature(E, G, A, Iy, Iz, J, L, n=5):
    nodes, weights = GAUSS[n]
    k = np.zeros((12, 12))
    for t, wgt in zip(nodes, weights):
        xi = 0.5 * (t + 1.0)
        Ba, Bt, Bz, By = b_rows(xi, L)
        jac = 0.5 * L                                                         # dx = L/2 dt
        k += wgt * jac * (E * A * np.outer(Ba, Ba) + G * J * np.outer(Bt, Bt)
                          + E * Iz * np.outer(Bz, Bz) + E * Iy * np.outer(By, By))
    return k


def cantilever(k, load):
    """Fix node i (DOFs 0-5), apply a 6-vector load at node j, return the node-j DOFs."""
    return np.linalg.solve(k[6:, 6:], np.asarray(load, float))


def rigid_modes(L):
    modes = []
    for dof in (0, 1, 2):                                                     # translations
        r = np.zeros(12); r[dof] = r[dof + 6] = 1.0; modes.append(r)
    r = np.zeros(12); r[3] = r[9] = 1.0; modes.append(r)                      # rotation about x
    r = np.zeros(12); r[5] = r[11] = 1.0; r[7] = L; modes.append(r)           # about z: v = phi x
    r = np.zeros(12); r[4] = r[10] = 1.0; r[8] = -L; modes.append(r)          # about y: w = -phi x
    return np.array(modes)


def codes_of(exc):
    return {d.code for d in exc.diagnostics}


class Base(unittest.TestCase):
    def assertMatrixClose(self, a, b, rel=1e-12):
        scale = max(np.max(np.abs(a)), np.max(np.abs(b)), 1e-300)
        self.assertLessEqual(float(np.max(np.abs(a - b))) / scale, rel)


# ---------------------------------------------------------------- basic properties
class BasicProperties(Base):
    def test_shape_dtype_symmetry_finiteness(self):
        k = k_of()
        self.assertIsInstance(k, np.ndarray)
        self.assertEqual(k.shape, (12, 12))
        self.assertEqual(k.dtype, np.float64)
        self.assertTrue(np.all(np.isfinite(k)))
        self.assertTrue(np.array_equal(k, k.T))                       # exactly symmetric

    def test_deterministic(self):
        self.assertTrue(np.array_equal(k_of(), k_of()))

    def test_dof_order_constant(self):
        self.assertEqual(fsc.DOF_ORDER, ("u_i", "v_i", "w_i", "theta_x_i", "theta_y_i", "theta_z_i",
                                         "u_j", "v_j", "w_j", "theta_x_j", "theta_y_j", "theta_z_j"))
        self.assertEqual((fsc.AXIAL_DOFS, fsc.TORSION_DOFS, fsc.BENDING_Z_DOFS, fsc.BENDING_Y_DOFS),
                         (AX, TO, BZ, BY))

    def test_si_units_and_scaling_of_each_block(self):
        k1, k2 = k_of(L=3.0), k_of(L=6.0)
        self.assertAlmostEqual(k2[0, 0] / k1[0, 0], 1 / 2)            # EA/L      [N/m]
        self.assertAlmostEqual(k2[3, 3] / k1[3, 3], 1 / 2)            # GJ/L      [N*m/rad]
        self.assertAlmostEqual(k2[1, 1] / k1[1, 1], 1 / 8)            # 12EI/L^3  [N/m]
        self.assertAlmostEqual(k2[1, 5] / k1[1, 5], 1 / 4)            # 6EI/L^2   [N/rad]
        self.assertAlmostEqual(k2[5, 5] / k1[5, 5], 1 / 2)            # 4EI/L     [N*m/rad]
        self.assertAlmostEqual(k_of()[0, 0], 200e9 * 0.01 / 3.0)      # value in N/m

    def test_linear_scaling_with_each_property(self):
        base = k_of()
        for name, block in (("A", AX), ("J", TO), ("Iz", BZ), ("Iy", BY)):
            k2 = k_of(**{name: PROPS[name] * 3.0})
            idx = np.ix_(block, block)
            self.assertMatrixClose(k2[idx], 3.0 * base[idx])
            others = [b for b in (AX, TO, BZ, BY) if b != block]
            for ob in others:
                self.assertTrue(np.array_equal(k2[np.ix_(ob, ob)], base[np.ix_(ob, ob)]), name)
        kE = k_of(E=400e9)
        for block in (AX, BZ, BY):
            self.assertMatrixClose(kE[np.ix_(block, block)], 2 * base[np.ix_(block, block)])
        self.assertTrue(np.array_equal(kE[np.ix_(TO, TO)], base[np.ix_(TO, TO)]))
        kG = k_of(G=154e9)
        self.assertMatrixClose(kG[np.ix_(TO, TO)], 2 * base[np.ix_(TO, TO)])


# ---------------------------------------------------------------- the four contributions
class Contributions(Base):
    def test_axial_block(self):
        k = k_of()
        ea_l = 200e9 * 0.01 / 3.0
        self.assertTrue(np.allclose(k[np.ix_(AX, AX)], ea_l * np.array([[1, -1], [-1, 1]]), rtol=1e-15, atol=0))

    def test_torsion_block(self):
        k = k_of()
        gj_l = 77e9 * 1.0e-5 / 3.0
        self.assertTrue(np.allclose(k[np.ix_(TO, TO)], gj_l * np.array([[1, -1], [-1, 1]]), rtol=1e-15, atol=0))

    def test_bending_z_block_positive_coupling_signs(self):
        L, c = 3.0, 200e9 * 8.0e-6 / 27.0
        expect = c * np.array([[12, 6 * L, -12, 6 * L], [6 * L, 4 * L * L, -6 * L, 2 * L * L],
                               [-12, -6 * L, 12, -6 * L], [6 * L, 2 * L * L, -6 * L, 4 * L * L]])
        self.assertMatrixClose(k_of()[np.ix_(BZ, BZ)], expect, 1e-15)

    def test_bending_y_block_reversed_coupling_signs(self):
        L, c = 3.0, 200e9 * 5.0e-6 / 27.0
        expect = c * np.array([[12, -6 * L, -12, -6 * L], [-6 * L, 4 * L * L, 6 * L, 2 * L * L],
                               [-12, 6 * L, 12, 6 * L], [-6 * L, 2 * L * L, 6 * L, 4 * L * L]])
        self.assertMatrixClose(k_of()[np.ix_(BY, BY)], expect, 1e-15)

    def test_no_coupling_between_independent_actions(self):
        k = k_of()
        groups = [AX, TO, BZ, BY]
        mask = np.zeros((12, 12), bool)
        for g in groups:
            mask[np.ix_(g, g)] = True
        self.assertTrue(np.all(k[~mask] == 0.0))                      # exactly zero elsewhere

    def test_unequal_inertias_are_kept_apart(self):
        k = k_of(Iy=1.0e-8, Iz=1.0e-3)
        self.assertAlmostEqual(k[1, 1] / k[2, 2], 1.0e-3 / 1.0e-8, delta=1e-6)
        tip_v = cantilever(k, [0, 1e3, 0, 0, 0, 0])[1]
        tip_w = cantilever(k, [0, 0, 1e3, 0, 0, 0])[2]
        self.assertAlmostEqual(tip_v, 1e3 * 27 / (3 * 200e9 * 1.0e-3), delta=1e-15)
        self.assertAlmostEqual(tip_w, 1e3 * 27 / (3 * 200e9 * 1.0e-8), delta=1e-9)


# ---------------------------------------------------------------- independent analytical checks
class AnalyticalChecks(Base):
    def test_axial_deformation(self):
        P = 5.0e4
        d = cantilever(k_of(), [P, 0, 0, 0, 0, 0])
        self.assertAlmostEqual(d[0], P * 3.0 / (200e9 * 0.01), delta=1e-18)
        self.assertTrue(np.all(np.abs(d[1:]) < 1e-18))

    def test_torsional_twist(self):
        T = 2.0e3
        d = cantilever(k_of(), [0, 0, 0, T, 0, 0])
        self.assertAlmostEqual(d[3], T * 3.0 / (77e9 * 1.0e-5), delta=1e-15)

    def test_strong_axis_cantilever(self):
        P, L, EI = 1.0e4, 3.0, 200e9 * 8.0e-6
        d = cantilever(k_of(), [0, P, 0, 0, 0, 0])
        self.assertTrue(math.isclose(d[1], P * L ** 3 / (3 * EI), rel_tol=1e-12))
        self.assertTrue(math.isclose(d[5], +P * L ** 2 / (2 * EI), rel_tol=1e-12))     # theta_z = +v'
        self.assertEqual((d[2], d[4]), (0.0, 0.0))

    def test_weak_axis_cantilever_and_theta_y_sign(self):
        P, L, EI = 1.0e4, 3.0, 200e9 * 5.0e-6
        d = cantilever(k_of(), [0, 0, P, 0, 0, 0])
        self.assertTrue(math.isclose(d[2], P * L ** 3 / (3 * EI), rel_tol=1e-12))
        self.assertTrue(math.isclose(d[4], -P * L ** 2 / (2 * EI), rel_tol=1e-12))     # theta_y = -w'
        self.assertEqual((d[1], d[5]), (0.0, 0.0))

    def test_tip_moments(self):
        M, L = 1.0e3, 3.0
        dz = cantilever(k_of(), [0, 0, 0, 0, 0, M])                # M_z: v = ML^2/2EIz, theta_z = ML/EIz
        self.assertTrue(math.isclose(dz[1], M * L * L / (2 * 200e9 * 8e-6), rel_tol=1e-12))
        self.assertTrue(math.isclose(dz[5], M * L / (200e9 * 8e-6), rel_tol=1e-12))
        dy = cantilever(k_of(), [0, 0, 0, 0, M, 0])                # M_y: theta_y = ML/EIy, w = -ML^2/2EIy
        self.assertTrue(math.isclose(dy[4], M * L / (200e9 * 5e-6), rel_tol=1e-12))
        self.assertTrue(math.isclose(dy[2], -M * L * L / (2 * 200e9 * 5e-6), rel_tol=1e-12))

    def test_benchmark_cantilevers_with_record_properties(self):
        """BM02, BM07 (strong axis, local y = +Y) and BM05 (weak axis, local z = -X): the
        element alone reproduces the registered tip values; inputs read from the records."""
        for bid, rid in (("BM02", "B02_UY_TIP"), ("BM07", "B07_UY_TIP")):
            sm = fsm.from_benchmark(bl.get(bid))
            k = fsc.member_local_stiffness(sm, 1)
            P = sm.loads[0].value                                    # FY (global) = local v
            d = cantilever(k, [0, P, 0, 0, 0, 0])
            self.assertTrue(math.isclose(d[1], bl.get(bid).result(rid).value, rel_tol=1e-12), bid)
        sm5 = fsm.from_benchmark(bl.get("BM05"))
        ax = fsa.axes_for_member(sm5, 1)
        F_global = np.array([sm5.loads[0].value, 0.0, 0.0])          # FX
        f_local = np.array(ax.dcm) @ F_global
        d = cantilever(fsc.member_local_stiffness(sm5, 1), [*f_local, 0, 0, 0])
        u_global = np.array(ax.dcm).T @ d[:3]
        self.assertTrue(math.isclose(u_global[0], bl.get("BM05").result("B05_UX_TIP").value, rel_tol=1e-12))


# ---------------------------------------------------------------- numerical integration
class NumericalIntegration(Base):
    def test_closed_form_equals_quadrature(self):
        rng = random.Random(4320)
        cases = [PROPS, dict(PROPS, L=0.25), dict(PROPS, L=47.0), dict(PROPS, Iy=1e-9, Iz=3e-3),
                 dict(E=70e9, G=26e9, A=2.5e-3, Iy=4e-7, Iz=9e-6, J=1.1e-7, L=1.7)]
        cases += [dict(E=rng.uniform(1e9, 3e11), G=rng.uniform(1e9, 1e11), A=rng.uniform(1e-4, 1.0),
                       Iy=rng.uniform(1e-8, 1e-2), Iz=rng.uniform(1e-8, 1e-2), J=rng.uniform(1e-8, 1e-2),
                       L=rng.uniform(0.1, 100.0)) for _ in range(20)]
        for p in cases:
            k = fsc.local_stiffness(p["E"], p["G"], p["A"], p["Iy"], p["Iz"], p["J"], p["L"])
            for n in (3, 5):
                self.assertMatrixClose(k, k_by_quadrature(**p, n=n), 1e-12)

    def test_quadrature_rules_are_exact_for_polynomials(self):
        for n, (t, w) in GAUSS.items():
            for deg in range(0, 2 * n):
                exact = (1 - (-1) ** (deg + 1)) / (deg + 1)
                self.assertAlmostEqual(sum(wi * ti ** deg for ti, wi in zip(t, w)), exact, places=13)


# ---------------------------------------------------------------- rigid-body modes and spectrum
class Spectrum(Base):
    def test_rigid_body_vectors_produce_no_force(self):
        for p in (PROPS, dict(PROPS, L=0.3), dict(PROPS, L=80.0, Iy=1e-8)):
            k = k_of(**p)
            for r in rigid_modes(p["L"]):
                self.assertLessEqual(np.max(np.abs(k @ r)), 1e-12 * np.max(np.abs(k)) * max(1.0, p["L"]))

    def test_six_zero_and_six_positive_eigenvalues(self):
        for p in (PROPS, dict(PROPS, L=0.3), dict(PROPS, Iy=1e-8, Iz=1e-2)):
            lam = np.linalg.eigvalsh(k_of(**p))
            tol = 1e-10 * lam.max()
            self.assertEqual(int(np.sum(np.abs(lam) <= tol)), 6, lam)
            self.assertEqual(int(np.sum(lam > tol)), 6, lam)
            self.assertFalse(np.any(lam < -tol))

    def test_known_deformational_eigenvalues(self):
        lam = np.linalg.eigvalsh(k_of())
        for value in (2 * 200e9 * 0.01 / 3.0, 2 * 77e9 * 1e-5 / 3.0):          # 2EA/L, 2GJ/L
            self.assertTrue(np.any(np.isclose(lam, value, rtol=1e-12)), value)

    def test_rigid_space_is_the_null_space(self):
        k = k_of()
        R = rigid_modes(3.0)
        self.assertEqual(np.linalg.matrix_rank(R), 6)
        w, v = np.linalg.eigh(k)
        null = v[:, np.abs(w) <= 1e-10 * w.max()]
        # each null vector lies in span(R)
        coef, *_ = np.linalg.lstsq(R.T, null, rcond=None)
        self.assertLessEqual(np.max(np.abs(R.T @ coef - null)), 1e-10)

    def test_positive_strain_energy_for_deformation(self):
        rng = np.random.default_rng(4321)
        k = k_of()
        R = rigid_modes(3.0)
        Q, _ = np.linalg.qr(R.T)
        for _ in range(200):
            d = rng.normal(size=12)
            d -= Q @ (Q.T @ d)                                       # remove rigid-body content
            self.assertGreater(0.5 * d @ k @ d, 0.0)


# ---------------------------------------------------------------- model-level use
class ModelLevel(Base):
    def test_all_benchmark_members(self):
        n = 0
        for b in bl.all_benchmarks():
            sm = fsm.from_benchmark(b)
            for m in sm.members:
                k = fsc.member_local_stiffness(sm, m.id)
                self.assertEqual(k.shape, (12, 12))
                self.assertTrue(np.all(np.isfinite(k)) and np.array_equal(k, k.T))
                props = fsc.member_properties(sm, m.id)
                self.assertEqual((props.Iz, props.Iy), (props.I_strong, props.I_weak))
                self.assertTrue(math.isclose(props.L, fsa.axes_for_member(sm, m.id).length, rel_tol=0))
                n += 1
        self.assertEqual(n, 13)

    def test_property_mapping_is_explicit(self):
        sm = fsm.from_benchmark(bl.get("BM05"))
        p = fsc.member_properties(sm, 1)
        self.assertEqual((p.E, p.G, p.A, p.Iy, p.Iz, p.J, p.L), (200e9, 77e9, 0.01, 5.0e-6, 8.0e-6, 1.0e-5, 3.0))


# ---------------------------------------------------------------- error handling
class Errors(Base):
    def rejects(self, code, fn, *args, **kw):
        with self.assertRaises(fsc.StiffnessError) as cm:
            fn(*args, **kw)
        self.assertIn(code, codes_of(cm.exception))

    def test_non_positive_properties_and_zero_length(self):
        for name in ("E", "G", "A", "Iy", "Iz", "J", "L"):
            for bad in (0.0, -1.0):
                self.rejects("FC201", k_of, **{name: bad})

    def test_non_finite_and_missing_properties(self):
        for name in ("E", "G", "A", "Iy", "Iz", "J", "L"):
            for bad in (math.nan, math.inf, -math.inf, None, "1.0", True):
                self.rejects("FC202", k_of, **{name: bad})

    def test_non_finite_matrix_output(self):
        self.rejects("FC301", k_of, E=1e300, L=1e-5)

    def model(self):
        return fsm.from_benchmark(bl.get("BM01"))

    def test_missing_member(self):
        self.rejects("FC101", fsc.member_local_stiffness, self.model(), 99)

    def test_invalid_node_references_and_geometry(self):
        sm = self.model()
        self.rejects("FC102", fsc.member_local_stiffness, replace(sm, members=(replace(sm.members[0], j=42),)), 1)
        self.rejects("FC102", fsc.member_local_stiffness, replace(sm, members=(replace(sm.members[0], j=1),)), 1)
        same = replace(sm, nodes=(sm.nodes[0], replace(sm.nodes[1], xyz=sm.nodes[0].xyz)))
        self.rejects("FC102", fsc.member_local_stiffness, same, 1)

    def test_missing_material_or_section(self):
        sm = self.model()
        self.rejects("FC103", fsc.member_local_stiffness, replace(sm, materials=()), 1)
        self.rejects("FC103", fsc.member_local_stiffness, replace(sm, sections=()), 1)

    def test_invalid_model_properties(self):
        sm = self.model()
        self.rejects("FC201", fsc.member_local_stiffness,
                     replace(sm, materials=(replace(sm.materials[0], E=-1.0),)), 1)
        self.rejects("FC202", fsc.member_local_stiffness,
                     replace(sm, sections=(replace(sm.sections[0], J=math.nan),)), 1)


# ---------------------------------------------------------------- scope, isolation, integrity
class Scope(unittest.TestCase):
    def tree(self):
        return ast.parse(CORE_FILE.read_text(encoding="utf-8"))

    def test_imports(self):
        imported = set()
        for n in ast.walk(self.tree()):
            if isinstance(n, ast.Import):
                imported |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                imported.add((n.module or "").split(".")[0])
        self.assertLessEqual(imported, {"__future__", "math", "dataclasses", "typing", "numpy",
                                        "frame_solver_protocol", "frame_solver_model", "frame_solver_axes"})

    def test_no_later_stage_functionality(self):
        names = {n.name.lower() for n in ast.walk(self.tree()) if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        for word in ("transform", "assembl", "solve", "reaction", "load", "release", "condens", "global",
                     "support", "force", "stabil"):
            self.assertFalse([n for n in names if word in n], word)
        text = CORE_FILE.read_text(encoding="utf-8")
        for forbidden in ("linalg", "rev2_kernel", "prof_kernel", "frame_adapter", "frame3d_analysis",
                          "cube_6m_Rev2", "element_stiffness_local", "workbench_benchmark_library",
                          "eval(", "exec(", "subprocess"):
            self.assertNotIn(forbidden, text, forbidden)

    def test_derivation_documented(self):
        doc = ast.get_docstring(self.tree())
        for phrase in ("strain energy", "theta_y = -dw/dx", "theta_z = +dv/dx", "Hermite", "12", "EIz",
                       "EIy", "(0, 6)", "(3, 9)", "(1, 5, 7, 11)", "(2, 4, 8, 10)"):
            self.assertIn(phrase, doc, phrase)

    def test_every_code_has_a_test(self):
        codes = set(re.findall(r'"(FC\d{3})"', CORE_FILE.read_text(encoding="utf-8")))
        here = Path(__file__).read_text(encoding="utf-8")
        self.assertTrue(codes)
        self.assertEqual(sorted(c for c in codes if f'"{c}"' not in here), [])

    def test_clean_process_loads_no_professor_code(self):
        code = ("import sys; sys.dont_write_bytecode = True; sys.path.insert(0, '.')\n"
                "import frame_solver_core as fsc, frame_solver_model as fsm, workbench_benchmark_library as bl\n"
                "n = sum(1 for b in bl.all_benchmarks() for m in fsm.from_benchmark(b).members "
                "if fsc.member_local_stiffness(fsm.from_benchmark(b), m.id).shape == (12, 12))\n"
                f"bad = sorted(m for m in {SOLVER_MODULES!r} + ('scipy', 'PyQt6', 'rev2_kernel', 'prof_kernel', "
                "'prof_kernel_b', 'frame_adapter') if m in sys.modules)\n"
                "print(n, bad)\n")
        out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True,
                             timeout=120, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "13 []")

    def test_stage0_and_stage1_files_unchanged(self):
        pins = {"frame_solver_protocol.py": "3a526a301545265a2134f06a564ea790e6c701207dc574c2de6df175a21368f5",
                "frame_solver_model.py": "c02c71b4ac342fc89c23928a68907f814e7491e0612775eec0a8415b0eefcfeb",
                "frame_solver_axes.py": "b883b92082f123f8e41f4a56f753eaaa08cebd8bbd3f9f8f30ef154a11d8a072",
                "tests/test_frame_solver_stage0.py": "15d1e067639f80817e5c7994a48c876e13335a8b60008f1df7971620a32f6932",
                "tests/test_frame_solver_stage1_axes.py": "6edf4feb614208be34bbe01e45fced8d5691eeb6b2796aa64a3641bf137b0de9"}
        for rel, h in pins.items():
            self.assertEqual(hashlib.sha256((ROOT / rel).read_bytes()).hexdigest(), h, rel)

    def test_benchmarks_and_pins_unchanged(self):
        before = bl.all_benchmarks()
        for b in before:
            sm = fsm.from_benchmark(b)
            for m in sm.members:
                fsc.member_local_stiffness(sm, m.id)
        self.assertEqual(bl.all_benchmarks(), before)
        from test_workbench_phase43d import REGISTER_SHA256, sha
        self.assertEqual(sha(bl.APPROVED_REFERENCES), REGISTER_SHA256)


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
