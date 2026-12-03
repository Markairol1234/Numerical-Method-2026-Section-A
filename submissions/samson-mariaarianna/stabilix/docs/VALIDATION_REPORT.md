# STABILIX — Independent Solver Validation Report

**Scope: small independent benchmark models only. These are not Sydney Harbour Bridge results.**
Tolerance status: **Provisional** (not instructor-approved).

| Item | Value |
|---|---|
| Run | Full validation, in-app "Independent Solver Validation" panel, packaged application, 3 December 2026 |
| Solver file | `frame3d_analysis/frame3d_analysis_1.1.py`, SHA-256 `7e70b63865e19e9547272920725ae8d0b2944db2aa547a8e163ccf1a30360001` |
| Overall result | **PASS — 913 checks: 913 passed, 0 failed, 0 warnings, 0 not verified** |
| Raw export | [`submission/validation/solver_validation.json`](../submission/validation/solver_validation.json) (app export format) · [`benchmark_comparisons.csv`](../submission/validation/benchmark_comparisons.csv) (270 rows) |

## 1. What was tested
The 913 checks consist of:
- **270 benchmark comparisons**: 222 reaction/force/displacement comparisons plus 48 global-equilibrium checks, over 8 scenarios.
- **10 invalid-model tests**: the solver must refuse defective models.
- **633 mesh-refinement checks**: results with 2, 4 and 8 elements per member.

### Benchmark fixtures (identical section and material in every case)
E = 200 GPa · G = 80 GPa · A = 0.015 m² · Iy = Iz = 8×10⁻⁵ m⁴ · J = 3×10⁻⁵ m⁴ · span 6 m · portal height 4 m.
Assumptions: small-displacement linear elasticity, Euler–Bernoulli bending, axial extension included, no shear deformation or self-weight.

| Case | Scenario | Loading (multiplier 1) | Rows (equilibrium) | Max abs. error | Max rel. error | Result |
|---|---|---|---|---|---|---|
| Simply supported beam | Midspan point | 12 000 N at midspan | 31 (6) | 8.7×10⁻¹¹ | 3.6×10⁻¹³ % | PASS |
| Simply supported beam | Uniform span | 3 000 N/m over span | 31 (6) | 2.9×10⁻¹¹ | 4.9×10⁻¹³ % | PASS |
| Simply supported beam | Eccentric point | 12 000 N at 0.35 L | 32 (6) | 9.6×10⁻⁹ | 3.8×10⁻¹¹ % | PASS |
| Cantilever beam | Tip force | 12 000 N at free end | 26 (6) | 1.2×10⁻¹⁰ | 4.9×10⁻¹³ % | PASS |
| Cantilever beam | Uniform cantilever | 3 000 N/m | 26 (6) | 5.8×10⁻¹¹ | 4.3×10⁻¹³ % | PASS |
| Cantilever beam | Tip moment | 12 000 N·m at free end | 26 (6) | 8.7×10⁻¹¹ | 7.3×10⁻¹³ % | PASS |
| Portal frame | Symmetric gravity | 14 000 N at each top corner | 49 (6) | 1.5×10⁻¹¹ | 6.5×10⁻¹⁴ % | PASS |
| Portal frame | Asymmetric gravity and sway | 14 000 / 9 000 N + 6 000 N lateral | 49 (6) | 3.5×10⁻¹⁰ | 1.2×10⁻¹¹ % | PASS |

Errors are in each row's own unit (N, N·m, m or rad).

### Invalid-model tests (all PASS: the defect was detected)
No supports · Missing restraint · Missing endpoint · Zero length · Missing material · Missing section · Nonpositive stiffness · Loaded released DOF · Disconnected unrestrained component · Singular assembly.

## 2. Independent references
- **Beams and cantilevers:** closed-form Euler–Bernoulli solutions (statics for reactions; piecewise deflection equations; peak locations) in `core/benchmark_references.py`.
- **Portal frames:** a separately written planar frame flexibility/stiffness calculation in `core/benchmark_references.py` (`portal_reference`), independent of the 3D solver kernel.
- **Equilibrium:** ΣF and ΣM about the global origin, computed from applied loads and solved reactions.

## 3. Acceptance criteria (provisional)
For each comparison: `limit = absolute + relative × |reference|`.
- **absolute:** 1×10⁻⁴ N or N·m (forces and moments); 1×10⁻⁸ m or rad (displacements and rotations)
- **relative:** 1×10⁻⁶

Where the reference is zero, only the absolute limit applies. Observed errors are at floating-point round-off level: the Euler–Bernoulli element is exact for these load cases. The tolerances are labelled **provisional** pending instructor approval.

## 4. Change-a-parameter check (template requirement)
*Simply supported beam / Uniform span*, run at load multipliers 1 and 2 in the packaged application:

| Quantity | ×1 reference / solver | ×2 reference / solver | Status |
|---|---|---|---|
| I support FZ | 9 000 / 9 000 N | 18 000 / 18 000 N | PASS |
| Peak UZ at x = 3 m | −0.00316406 / −0.00316406 m | −0.00632812 / −0.00632812 m | PASS |
| Peak bending MY | 13 500 / 13 500 N·m | 27 000 / 27 000 N·m | PASS |

Solver values scale exactly by 2.000, as linear analysis requires.

## 5. Reproduction
- **GUI:** Analysis and Design → Checks → Independent Solver Validation → **Run full validation**.
- **Command line:** `python tools/reproduce_benchmark.py --case "Cantilever beam" --scenario "Tip force"`
- **Unit tests:**
  ```powershell
  python -m unittest tests.test_independent_solver_validation tests.test_member_deflection tests.test_member_joint_balance tests.test_bsds_spectrum tests.test_model_checks tests.test_connection_behavior tests.test_structural_response tests.test_bridge_load_basis tests.test_response_spectrum tests.test_bridge_displacement tests.test_a1_poster tests.test_force_ribbons
  ```
  Result on 3 December 2026: **36 tests run, 35 pass, 1 known import error** (`test_force_ribbons`, an outdated test of an unused helper).
- The four dashboard tests that solve the full bridge (`test_advanced_dashboard_loads`, `test_dashboard_load_workflow`, `test_environmental_load_workflow`, `test_member_diagrams`) were **intentionally not run**.

## 6. What this does NOT validate
- **It does not validate the Sydney Harbour Bridge model**: its sections, orientation, supports, loads, slab or results.
- All fixtures use **Iy = Iz** and β = 0, so they cannot detect section-axis or orientation errors. This is why issue **E1** (strong-axis inertia mapped to the wrong local axis for the bridge's W-shapes) was not caught.
- Not covered: torsion-dominated 3D frames, unequal-inertia sections, rotated members, thermal loads, modal and response-spectrum analysis, moving loads and tension-only behaviour.

## 7. Next verification steps
1. Correct the section-axis mapping and member orientation (E1).
2. Add benchmarks with Iy ≠ Iz, non-zero β, 3D torsion, thermal load and modal frequencies.
3. Re-run the full validation, then bridge-level independent checks: self-weight versus hand calculation, global equilibrium, and a simplified arch model.
4. Obtain instructor approval of the tolerances.
