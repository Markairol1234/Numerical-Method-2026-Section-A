# Golden Gate Bridge - Structural Software Final Project

Structural analysis software for the Golden Gate Bridge (2D and 3D models): direct-stiffness solver, load cases and combinations
(NSCP 2015 basis), AISC 360-10 member code check with detailed reports, exports, and a PyQt6 user interface with a realistic OpenGL
architectural view of the same geometry.

## Features
* **2D / 3D**: the same bridge as a plane frame (both cable/truss planes lumped, x2) or a space frame. Switch in the GUI toolbar or start with `--dim 2D`.
* **Solver**: linear direct stiffness (frames, trusses, member releases, rigid diaphragms, equal-DOF links), tension-stiffened cables/hangers, dead-load initial state, singular / unstable-model detection (raises an error, never returns results), equilibrium and conditioning checks, stale-result tracking.
* **Loads (GUI: Loads > Load cases, loads and combinations, Ctrl+L)**: nodal Fx Fy Fz Mx My Mz; member uniform, LINEAR (trapezoid), point, axial/transverse, global or local direction, projected; add / edit / delete. Member loads are converted to exact fixed-end (equivalent nodal) forces and the diagrams use the exact particular solution.
* **Load cases and combinations**: create / rename / delete / enable / disable cases, self-weight factor, category; user combinations with factors (`1.2*D, 1.6*L, 1.0*case:3`), W/E alternatives, generated REV4/ASCE 7-type combinations (flagged UNVERIFIED); solve everything or the selected case only; results for any case or combination.
* **Units (Units menu)**: Metric (kN, m, mm), Metric (N, mm), Imperial (kip, ft, in), Imperial (kip, in), Imperial (lb, in) or custom. The solver stays in m, kN, kPa; inputs, tables, results, diagrams, reports and exports are converted, and the code-check derivation text is regenerated.
* **Reports**: click a member (default pick mode) -> **Member Detail Report**: properties, applied loads, end forces and moments, extreme values with locations, member equilibrium check, code-check table and derivations (AISC 360-10), deflection ratio, 8 envelope diagrams; "Loading" selector = Envelope or any case/combination; Print / Save HTML / Add to Full Report. Select "Nodes" in the toolbar and click a node -> **Node Report** (loads, displacements, reactions). Reports solve automatically when no results exist.
* **Modal analysis and response spectrum (Analysis > Modal analysis and response spectrum, Ctrl+M)**: lumped mass from the member self-weight and selected load cases, natural frequencies / periods / mode shapes with mass participation (Explorer > Mode shapes; double-click a mode to display it), design spectrum + CQC response-spectrum cases RSX / RSY / RSZ (+ and - alternatives) that Solve combines in the E combinations, logged like the instructor's solver ("Modal analysis: n mode(s), f1 = ...", "RSA X: ... base shear ..."). The spectrum constants are UNVERIFIED against the approved NSCP 2015 copy.
* **Materials (Properties panel)**: every material of the Excel database (RISA_Materials_Library, 41 rows) can be applied to the selected member(s) or to their whole group; E, G, nu, alpha, unit weight, Fy and Fu come from the database row, results become stale, reports and the code check follow. Non-steel materials are analysed but not code-checked; rows without E (the wood rows) are listed but refused with a message.
* **Code check**: AISC 360-10 (adopted by NSCP 2015): E3/E7, D2, F2/F3/F6/F7/F8, G2/G4/G5/G6, H3, H1/H3-6.
* **Exports**: Excel (model, results), CSV, DXF, Flat File (export + import), Drawing Set (vector PDF), calculation report (HTML, PDF), sessions with results, backups. All tables follow the selected units.
* **Crash protection**: all slots are guarded; the solve runs in a background thread; errors show a message and are written to `diagnostics/gg_solver_diagnostic.log`; native crashes write `diagnostics/native_crash.log`. A failed solve keeps the model, the loads and the previous results.
* **Validation**: 282 checks (`gg_solver/benchmarks.py`): SS beam, cantilevers (point / UDL / trapezoid), triangular and trapezoidal loads, truss, L-frame, fixed-end forces, combinations, unit conversions and round trips, reports/diagrams vs closed form, robustness, the instructor's HSS28.000X0.750 example, exports.

## Folder structure
```
main.py                 entry point (GUI / --nogui / --selftest)
requirements.txt
gg_solver/              solver and engineering core (no Qt)
    model3d.py solver3d.py combos.py checks.py databases.py units.py nscp2015.py
    codecheck.py        AISC 360-10 code check
    bridge_model.py     corrected Golden Gate geometry, loads, viewer-model converter
    project.py          controller used by the GUI and by --nogui
    report.py export.py pdfwriter.py   reports and exports
    benchmarks.py examples.py          validation suite, demo building
ui/                     PyQt6 GUI: main_window.py structural_view.py dialogs.py viewer3d_gl.py (OpenGL)
bridge/geometry.py      corrected replacement of the original geometry.py (same entry-point names)
data/                   Excel standards: AISC shapes v16, RISA materials (metric/imperial), units
tests/                  test_validation.py (wrapper around the benchmark suite)
docs/                   solver_notes.md, validation/ (last validation report), reference/ (original geometry.py, REV4/REV5: not imported)
```

## Requirements
* Python 3.10 or newer (developed and tested with Python 3.12.3).
* `pip install -r requirements.txt` : numpy, scipy, openpyxl, PyQt6, PyOpenGL. The solver, code check, reports and exports need only numpy, scipy and openpyxl; PyQt6 / PyOpenGL are for the GUI. PDFs are written by `gg_solver/pdfwriter.py` (no extra library).
* The Excel files are read from `./data` (override with the `GG_DATA` environment variable).

## Run (from the project root, after extracting the ZIP)
Windows PowerShell: a folder name with a space must be quoted, e.g. `cd "GoldenGateBridge_FinalProject 2"` (without quotes PowerShell stops with "A positional parameter cannot be found"; the following commands would then run in the WRONG folder). Easiest: rename the folder to one without spaces. Extract each new ZIP into a NEW empty folder, and run `python main.py --version` first: it prints the version and the folder it runs from, so an old copy cannot be mistaken for the new one (an old copy answers "unrecognized arguments").
```
python main.py                          # GUI, 3D model
python main.py --dim 2D                 # GUI, start with the 2D model
python main.py --nogui --out results    # headless: build, solve all cases/combinations, code check, write every export into ./results
python main.py --nogui --dim 2D --out results2d
python main.py --selftest               # validation suite (282 checks); writes validation_report.csv/.md into the current folder
python tests/test_validation.py         # same suite as a pass/fail test (pytest also works: python -m pytest tests)
python main.py --guitest                # needs PyQt6: offscreen GUI smoke test (solve thread, all view modes, reports + diagrams, load editor, units, exports)
```

## What was actually tested
In the packaging environment (no display, no GPU, no PyQt6): `python main.py --selftest` (282/282), `--nogui` for the 3D and 2D bridge, `tests/test_validation.py`, the GUI logic (main window handlers, load editor, pick modes, unit switching, every view mode's paint code, worker success/failure paths) against a *stub* PyQt6 that checks names and logic but not real widget behaviour.
**Not tested on real hardware by the author**: the real Qt widgets, dialogs, printing, and the OpenGL architectural view. A previous release was run on a real Windows PC by the user and closed on Solve; the guards above are the fix attempted for that (see `docs/gap_analysis.md`): if it still happens, send `diagnostics/*.log`.

## If something fails on your computer
Every error is shown in a message box and written to `diagnostics/gg_solver_diagnostic.log` (Python tracebacks) and `diagnostics/native_crash.log` (native crashes). `python main.py --guitest` repeats a whole user session offscreen and prints which step failed. `python main.py --selftest` includes a source check for names that are used but never imported (the bug that stopped the reports from opening was exactly that).

## Known limitations
* Modal analysis: lumped translational mass (no rotational inertia), no accidental torsion, no 100%+30% orthogonal combination, no P-delta; bridge seismic provisions are not in NSCP.
* Excel database: the imperial workbook row SS1 holds metric-sized numbers (the program reads the metric workbook); wood rows have no E/G; masonry and RIGID rows have no density (weightless).
* Linear small-displacement analysis about the dead-load shape; no tension-only cable nonlinearity; the solver warns (LARGE_DISPLACEMENT) when displacement exceeds 1% of the model size.
* Editing: loads, cases and combinations are fully editable. There is no geometry/section editor (not part of the project requirements); the bridge geometry is built from `BridgeParams` in `gg_solver/bridge_model.py`. The 2D bridge cannot be edited per member because it lumps both planes.
* Drawing sheets are analysis-model drawings, not construction detailing. The A1 poster is not part of this package.
* Architectural-only elements (sky, water, clouds, Fort Point, traffic, lamps, camber) are visualization, not analysis.

## Structural assumptions and code-check simplifications
* Bridge member sizes (fabricated `FB_BOX depth X width X thickness`, metres, plus catalogue shapes) are ASSUMED conceptual sections, not surveyed data. Dead, superimposed-dead (170 kN/m) and live (56 kN/m) loads and wind drag coefficients are assumptions.
* AISC 360-10 check uses K = 1.0 and unbraced length = member length, no B1/B2 second-order amplification, tension rupture with Ae = Ag, no connection design, no F4 (non-compact I-shape webs), no channels/angles/tees (reported as "not checked").
* Cables/hangers are checked for tension strength and slack only. The 2D equivalent deck truss is checked through chord forces N/2 -/+ M/d (web members not checked). Members shown as "not checked" are listed, never silently skipped.
* **NSCP 2015 constants and the bridge-specific loading still require verification.** No primary copy of NSCP 2015 was available: wind and seismic constants were cross-checked against secondary sources only and are flagged UNVERIFIED in `gg_solver/nscp2015.py` (`CODE_REGISTER`). NSCP is a building code and has no suspension-bridge provisions; bridge wind and live-load procedures need the instructor's approval. Validation tolerances are proposed and need instructor approval.
