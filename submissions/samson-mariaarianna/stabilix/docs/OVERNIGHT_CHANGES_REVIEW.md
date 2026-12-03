# Review of the 3 December 2026 source changes (00:46–06:52)

**What was compared:** `Stabilix Final.zip` (3 Dec) against the 2 Dec source, which is identical to `STABILIX_Final_Project_December_2026.zip`.
**Method:** line-by-line unified diffs of all 25 changed or added files, 3 December 2026. No code was modified.

## Summary
- **Unchanged:** the solver kernel (`frame3d_analysis/frame3d_analysis_1.1.py`), the solver adapter, the structural model, the material/section library (issue E1 is exactly as before), load combinations (`core/bridge_combinations.py`), load generation (`core/roadway_sdl.py`, `core/environmental_loads.py`), the benchmarks and the validation tolerances.
- **Engineering-relevant changes (analysis procedure, not numerics):**
  1. Load-category runs now **include deactivated load cases**: they are temporarily activated in a working copy for that run.
  2. The **Live category no longer includes moving-vehicle (HL-93) sweeps**.
  3. A new preflight checks **hard-coded expected assignment counts** for this bridge model.
  4. The **automatic re-solve when the selected load set changes was removed**. This is a safety improvement.
- **One regression:** the force-legend separators in `rendering/solid_bridge_view.py` are garbled again ("?").

## File-by-file findings

| File | Change | Engineering impact |
|---|---|---|
| `core/load_system.py` | Removed `active_case_ids()` | None by itself. No remaining callers (checked). |
| `core/dashboard_load_analysis.py` | `prepare(..., activated=())` and `permanent_case_factors(..., activated)` temporarily set listed cases active **in the working copy** before a run | **Yes, procedure.** Lets a run include cases the user has deactivated. Load magnitudes and factors (1.0 for permanent sums) are unchanged. The live model is not modified. |
| `core/result_envelopes.py` | Passes `activated` through `direction_summary` | Follows from the above. |
| `core/load_categories.py` (new) | `compile_category()`: builds the case list for a category, **including inactive cases**; checks each case's assignment count against **hard-coded expected counts** (only when the model has 319 joints / 852 members); validates load direction, magnitude, unit, targets, duplicates and thermal strains; adds a combined "permanent" run for Dead/SDL | **Yes, procedure and preflight.** The hard-coded counts tie validation to this specific model state. |
| `editors/envelope_workspace.py` | Category runs use `compile_category`; **Live no longer adds moving-vehicle sweeps**; inactive cases are solved, but their results are kept only for the category envelope; results are cached by model fingerprint; result-source selector; diagrams shown only when "Show result diagram" is ticked | **Yes, procedure.** It changes which load sets make up a category envelope. All bridge results remain E1-affected and withheld. |
| `editors/load_assignment.py` | Category buttons removed; categories appear in the load-set selector; **automatic re-solve on selection change removed**; result overlays drawn only on request | **Safety improvement.** Changing the selection no longer starts a bridge solve. |
| `editors/member_diagrams.py` | Removed the queued auto-run after vehicle sampling | Safety improvement. |
| `editors/load_case_picker.py` | Category entries shown in the picker menu | UI only. |
| `bridge_dashboard_1.1.py` | Fixed classic viewport region; new `_run_load_category()` entry point; Run Modal blocked while another run is busy, with status messages; no automatic deformed/reaction/axial overlays after a solve; grid toggle also applies to the solid view | UI/orchestration. No solver change. |
| `bridge_ribbon_ui.py` | Viewport layout lock; **"3D View" tab renamed "3D Model"**; Material Take-Off and Workflows became tool windows; Architectural View / Structural View ribbon commands; "Interface palette" picker; node/member tables as tool windows | UI only. |
| `rendering/fixed_viewport.py` (new) | Locks the VisPy canvases to a fixed region; floats tool docks | UI only. |
| `rendering/presentation_layers.py` | View mode is now a signal-based property; deck surface can follow displaced floor-beam positions; grid-aware background | Display only (uses existing results). |
| `rendering/bridge_presentation.py` | Deck mesh and detail warping from joint displacements (`deck_warp`) | Display only. |
| `rendering/solid_bridge_view.py` | Grid floor; inspector moved to a tool window; result provenance labels. **Regression: the force-legend line reintroduced garbled "?" separators.** | Display only. **Cosmetic regression** (visible only with force results). |
| `rendering/deformed_overlay.py` | Fewer layers hidden during deformed display | Display only. |
| `rendering/blueprint_grid.py` | Grid colours and fading | Display only. |
| `rendering/blender_viewport.py` | Saves and restores the new view-mode property | Display preference only. |
| `editors/viewport_tools.py` | Category results shown from one representative solved source, with provenance label | Display only (selection of which solved pattern to draw). |
| `editors/poster_sources.py`, `editors/displacement_workspace.py`, `editors/context_properties.py` | Adapted to the new view-mode API or dock behaviour | UI only. |
| `theme_manager.py` | Optional interface colour palettes (`APPEARANCES`) | UI only. |
| `.bridge_assets/settings.ini` | Display preferences (finish, node/support/ID toggles; mode=0 Architectural) | None. |
| `.bridge_assets/00b102fece13a71726424de9.json` | Regenerated Blender display-asset cache | None. |
| `load_category_analysis_report.csv` (new) | Records Dead/SDL/Live/Wind/Temp/Seismic bridge categories as "Solved", with assignment counts; no numerical results | Shows that bridge load categories were solved **outside the packaging session**. Those runs are E1-affected. **Excluded from the repository pending team review.** |

## Checks run on the changed source (packaged copy)
All files parse; no broken internal imports; the app launches from the package; load workspaces open without solving; 36 isolated tests (35 pass, 1 known failure); validation PASS 913/913. No bridge analysis was run during the review.

## Recommendations (not applied — team decision)
1. Decide whether category envelopes should include deactivated cases, and whether Live should again include the moving-vehicle sweeps. Document the chosen behaviour.
2. Replace the hard-coded expected assignment counts with counts derived from the load definitions, or document them as model-specific checks.
3. Re-apply the "·" / "±" separators in the `rendering/solid_bridge_view.py` force legend.
