# STABILIX: Structural Analysis Software for the Sydney Harbour Bridge

*A Linear-Elastic 3D Direct-Stiffness Structural Analysis Platform*
**Engineering Structures. Solved.**

Final project for Structural Software, BSCE-3D, Technological University of the Philippines – Manila
Instructor: Engr. Mark Airol Escranda · December 2026
Team: **Job Otero** and **Maria Arianna Samson**

> **Project status: academic review only. Not for construction.**
> - The solver is verified on **small benchmark models**: **913/913 comparisons pass** within *provisional* tolerances.
>   These are **not** Sydney Harbour Bridge results.
> - **Sydney Harbour Bridge numerical results are withheld.** They will stay withheld until a known member-orientation
>   (section-axis) issue is corrected and independently verified. See [Known limitations](#known-limitations).

---

## What STABILIX is

*STABILIX* is a coined brand name for this software.

STABILIX is a Python desktop application for three-dimensional frame analysis using the direct-stiffness method:

**[K]{d} = {F}**, with six degrees of freedom per joint (UX, UY, UZ, RX, RY, RZ).

It uses a 12 × 12 Euler–Bernoulli member stiffness matrix with axial and torsional terms, static condensation for member end releases, and sparse global assembly and solution (SciPy). Support reactions, member end forces and global equilibrium are recovered after each solve.

The project model is a conceptual idealization of the **Sydney Harbour Bridge main arch span**: **319 joints, 852 members, 4 supports**, 1,914 degrees of freedom. Global X runs along the span, Y across it and Z up. Units are SI (m, N, Pa, kg, rad).

### Capabilities and evidence

| Status | Capability |
|---|---|
| Verified | App start-up; model load (319 / 852 / 4, status *NOT ANALYZED*); 3D analytical view and camera commands; architectural and structural solid views; Model Explorer selection and properties; Solver Scope and Model Information |
| Verified (small models) | 3D frame solver: **PASS 913/913**. Covers reactions, internal forces, displacements, equilibrium, 10 invalid-model tests and mesh refinement on beam, cantilever and portal benchmarks. See [docs/VALIDATION_REPORT.md](docs/VALIDATION_REPORT.md). |
| Verified | Model checks (duplicate or disconnected joints, zero-length members, invalid properties, mechanisms); member end releases |
| Verified | Model-only vector drawing set (48 sheets); A1 poster editor with vector PDF and 300 dpi PNG export |
| Partially verified | Material (RISA) and section (AISC v16) libraries: they load correctly, but strong/weak axis mapping is wrong for the bridge (see E1) |
| Partially verified | Load cases and combinations workspace: opens and organizes cases; generated loads and factors are not yet validated |
| Implemented, not validated | Moving loads (HL-93, LRT rail, fatigue truck), wind, temperature, seismic response spectrum (CQC), envelopes, member diagrams, calculation report export |
| Not available | Verified bridge results · member capacity design (demand/capacity ratios) · code-compliance certification · deck slab (default model) · realistic bearings · nonlinear, buckling or P-Δ analysis |

## Quick start (from source, Windows)

```powershell
git clone <your-repository-url>
cd <repository-folder>
python -m pip install -r requirements.txt
python bridge_dashboard_1.1.py
```

Startup takes about 12–27 s. The status bar should then read **"319 nodes / 852 members · NOT ANALYZED"**.
See [docs/INSTALLATION.md](docs/INSTALLATION.md) for the tested environments, and the note on `requirements.txt` versions.

**Reproduce one benchmark without the GUI:**

```powershell
python tools/reproduce_benchmark.py --case "Cantilever beam" --scenario "Tip force"
```

**Compiled Windows build:** a packaged `STABILIX.exe` (PyInstaller, Python 3.15) exists separately. It is larger than GitHub's per-file limit. It was built from the 3 December source plus small branding/packaging edits (for example, its window title reads "STABILIX | Structural Engineering and Analysis"). It also bundles third-party reference text and data whose redistribution is unconfirmed, so **do not publish it publicly yet**. See [docs/PACKAGE_NOTES.md](docs/PACKAGE_NOTES.md).

## Final-submission deliverables

| Deliverable | Location |
|---|---|
| Source code and dependencies | this repository · [`requirements.txt`](requirements.txt) |
| Saved demonstration model | [`submission/demo_model/`](submission/demo_model/) |
| A1 poster (PDF, 300 dpi PNG, editable `.a1poster`) | [`submission/poster/`](submission/poster/) |
| Vector drawing set (model-only) | [`submission/drawings/`](submission/drawings/) |
| Validation report and benchmark export | [`docs/VALIDATION_REPORT.md`](docs/VALIDATION_REPORT.md), [`submission/validation/`](submission/validation/) |
| User manual and installation guide | [`docs/USER_MANUAL.md`](docs/USER_MANUAL.md), [`docs/INSTALLATION.md`](docs/INSTALLATION.md) |
| Contribution statement | [`docs/CONTRIBUTION_STATEMENT.md`](docs/CONTRIBUTION_STATEMENT.md) (team to complete) |
| Calculation report PDF | **Unavailable**: no verified Sydney Harbour Bridge analysis exists (results withheld pending the E1 correction), so no calculation report is provided (see [docs/DELIVERABLES_CHECKLIST.md](docs/DELIVERABLES_CHECKLIST.md)) |

## Repository layout

```
bridge_dashboard_1.1.py      Application entry point (STABILIX dashboard)
bridge_ribbon_ui.py          Ribbon interface
core/                        Structural model, load system, checks, benchmarks, reports
analysis/                    Adapter between the live model and the solver kernel
frame3d_analysis/            Direct-stiffness solver kernel (frame3d_analysis_1.1.py)
editors/                     Workspaces: properties, loads, validation, report, drawings, poster
rendering/                   3D viewports, solid bridge views, drawing PDF, poster renderer
bridge_importer/, bridge_viewer/, sydney_harbour_bridge/, ~3D/   Bridge reference geometry and viewer
materials/, member_sizes/, units/                                  RISA materials, AISC shapes, unit tables
tests/                       Unit tests (see docs/VALIDATION_REPORT.md)
tools/reproduce_benchmark.py Command-line benchmark reproduction
submission/                  Final deliverables (poster, drawings, validation export, demo model)
docs/                        Manuals, validation report, checklist, project notes
workbench_*.py, frame_solver_*.py, bridge_workbench.py   Earlier geometry/solver workbench pipeline (kept for history)
```

## Known limitations

1. **E1, member orientation (section-axis) issue.** The section library stores the AISC strong-axis inertia in the local axis the solver uses for horizontal bending, and every member has a 0° roll angle. As a result, horizontal deck and arch members bend vertically about their *weak* axis. The W36X925 arch chord, for example, is about 15× too flexible in that plane. **All bridge displacements, forces and periods are therefore unreliable and withheld.** The benchmarks did not detect this because they use equal Iy and Iz.
2. Sections are **provisional AISC rolled shapes**, not the bridge's built-up members.
3. The default model has **no deck slab** in the dead load and **four provisional pinned supports** (no expansion bearings).
4. Load cases and combinations are **not fully aligned** with NSCP 2015 Vol. I and AASHTO LRFD 10th Ed. (2024). For example, the wind and Fatigue I factors follow older references.
5. There is **no member capacity design** module, and no code-compliance claim is made.
6. The analysis is linear-elastic, small-displacement Euler–Bernoulli only: no shear deformation, buckling or second-order effects.
7. One known failing unit test: `tests/test_force_ribbons.py`, an outdated import that the application does not use.

Standards hierarchy adopted for the project: NSCP 2015 Vol. I (7th Ed.) · AASHTO LRFD 10th Ed. (2024) · ASCE 7-02 (supplementary guidance only).

## Data sources

- Section properties: AISC Shapes Database v16.0 (`member_sizes/`).
- Materials: RISA materials library (`materials/`).
- Bridge geometry: conceptual reference geometry in `sydney_harbour_bridge/` and `~3D/`.

**Keep this repository private.** No published permission to redistribute the AISC Shapes Database or the RISA materials library has been found, and both files are required at runtime. Licensing must be clarified before any public release. See [docs/PACKAGE_NOTES.md](docs/PACKAGE_NOTES.md).

The source changes of 3 December 2026 were reviewed line by line. See [docs/OVERNIGHT_CHANGES_REVIEW.md](docs/OVERNIGHT_CHANGES_REVIEW.md).

## License

Not yet specified **[TEAM TO CONFIRM]**.
