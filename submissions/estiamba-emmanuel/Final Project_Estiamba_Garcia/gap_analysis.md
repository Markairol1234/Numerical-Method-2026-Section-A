# Gap analysis (functionality-completion phase)

## Reference solver (professor's Cube Solver, `docs/reference/REV_5.py`) - audited, not assumed complete
| Item | Finding |
|---|---|
| `FEASolver` | 12x12 element stiffness, ONE material and ONE section for the whole model, 8-node cube geometry: not reusable for the bridge. Replaced by `gg_solver/solver3d.py` (per-member material/section, releases, 2D/3D, geometric stiffness). |
| Loads / Cases / Combos panels | Useful workflow (add nodal load, case list, combination list, solve selected). Ported as `ui/load_editor.py` + `Project` API. |
| Unit toggle (`_toggle_units`) | Only switches a label and the catalogue; NO value conversion. Replaced by `gg_solver/unitsys.py` (display conversion everywhere, solver stays SI). |
| Deformed shape drawing | Concept ported (`StructuralView` deflected / diagram modes from real member results). |

## Our project before this phase
* **Working**: 3D/2D solver, nodal/UDL/point/temperature/self-weight loads, releases, supports, reactions, member end forces, N/V/M/T diagrams, deflections, stability and equilibrium checks, combinations/envelopes, AISC 360-10 check, exports, 165 validation checks.
* **Missing**: linearly varying member loads; case enable/disable; load/case/combination editing (GUI + API); display unit system (metric/imperial); loading selector in reports; automatic solve for reports; member-load list, end-force table and equilibrium check in the member report.
* **Broken**: (1) clicking a member opened a NODE report (node pick tolerance 9 px beats the member pick on a dense bridge); (2) reports said "No results yet" because Solve failed first; (3) Solve ran inside a Qt slot on the GUI thread with no exception guard: PyQt6 terminates the process on any uncaught exception in a slot or paintEvent; (4) a combination that named a disabled/deleted case raised a bare KeyError (found and fixed in this phase); (5) report deflection diagrams of lumped (2D) members were divided by the lumping factor (fixed).
* **Exact cause of the Solve crash**: NOT reproduced in the sandbox (no Qt there). Verified: the solve itself runs (3D: 5.9 s, 320 MB), all repaint modes run, the auto-generated results are valid. The mechanism that closes a PyQt6 window is an exception escaping a slot/paint handler; every such path is now guarded and logged. If the window still closes on your machine, `diagnostics/native_crash.log` (native crash) or `diagnostics/gg_solver_diagnostic.log` (Python traceback) will contain the cause: please send them.

## Modules changed
`gg_solver/`: solver3d.py (linear loads), model3d.py (enabled flag, linear load field), combos.py, project.py (safe solve, load/case/combination API, units), unitsys.py (new), loads_io.py (new), report.py (rewritten member/node reports), export.py (unit-aware tables), codecheck.py (unit-aware derivations), benchmarks.py (B19-B24).
`ui/`: diagnostics.py, workers.py, load_editor.py (new); main_window.py, structural_view.py, dialogs.py (changed).
