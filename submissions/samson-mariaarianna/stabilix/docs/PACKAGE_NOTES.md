# Package notes — how this repository was assembled

## Source
- **Source archive:** `Stabilix Final.zip` (Desktop, 3 Dec 2026 08:47).
  - Its SHA-256 is recorded in `docs/PACKAGE_MANIFEST.json`, together with the checksum of every packaged file.
  - It was chosen because it is the **newest complete source**: it contains everything in the earlier `numsol final project` folder and `STABILIX_Final_Project_December_2026.zip`, plus later changes (see below).
- **`Stabilix App.zip`** contains the **compiled Windows build** (`STABILIX.exe`, PyInstaller `_internal/`, Python 3.15, uninstaller). It holds no editable source. It is not committed; attach it to a GitHub Release.
- The original archives and the original project folder were **not modified**.

## Changes in the source archive after the 2 Dec audit (made outside the packaging session)
25 files dated 3 Dec 2026, 00:46–06:52:
- **New:** `core/load_categories.py`, `rendering/fixed_viewport.py`, `load_category_analysis_report.csv`
- **Modified:**
  - Core: `core/load_system.py`, `core/dashboard_load_analysis.py`, `core/result_envelopes.py`
  - Editors: `editors/load_assignment.py`, `editors/envelope_workspace.py`, `editors/load_case_picker.py`, `editors/member_diagrams.py`, `editors/context_properties.py`, `editors/displacement_workspace.py`, `editors/poster_sources.py`, `editors/viewport_tools.py`
  - Rendering: `rendering/solid_bridge_view.py`, `rendering/presentation_layers.py`, `rendering/blueprint_grid.py`, `rendering/bridge_presentation.py`, `rendering/deformed_overlay.py`, `rendering/blender_viewport.py`
  - Root and settings: `bridge_dashboard_1.1.py`, `bridge_ribbon_ui.py`, `theme_manager.py`, `.bridge_assets/settings.ini`, `.bridge_assets/00b102fece13a71726424de9.json`

What was checked during packaging: all files parse, there are no broken internal imports, the app launches from this package without error, the load workspaces open without triggering a solve, the 36 isolated tests give the same result as before (35 pass, 1 known failure), and validation is PASS 913/913. **They were reviewed line by line afterwards:** see [OVERNIGHT_CHANGES_REVIEW.md](OVERNIGHT_CHANGES_REVIEW.md).

**`load_category_analysis_report.csv`** (one of the new files) was **excluded from the repository after review**. It records bridge load categories as "Solved" in runs made outside the packaging session (E1-affected; no numerical results). The original is preserved unchanged in `Stabilix Final.zip` (SHA-256 `cf9c2021cf7571e7c5011be720ee91b96f3ede382eb5374aad42d27fec027cd6`) and is listed in `.gitignore`.

## Compiled build provenance (`Stabilix App.zip`)
Evidence from the `STABILIX.exe` PyInstaller archive and its bundled `_internal/seed/` source copy, inspected in memory and not run:
- Built 3 Dec 2026, about 07:11–07:14, with Python 3.15 (`python315.dll`); entry point `launcher.py`.
- The bundled modules contain code that exists **only in the 3 Dec source**: `core.load_categories`, `rendering.fixed_viewport`, `_run_load_category`, "Interface palette". They also contain the 3 Dec force-legend regression, and lack the auto-run code removed on 3 Dec.
- **231 of 239 bundled seed files are byte-identical** to `Stabilix Final.zip`. This includes the solver kernel, adapter, structural model, section/material library, load system, load categories, combinations, benchmarks and the AISC/RISA data files.
- **7 files differ (branding/packaging only):**
  - `bridge_dashboard_1.1.py`: window title "STABILIX | Structural Engineering and Analysis", shorter About text, "last project" setting
  - `bridge_ribbon_ui.py`: icon instead of animation
  - `editors/calculation_report_export.py` and `rendering/drawing_sheet_pdf.py`: PDF creator "STABILIX 1.1"
  - `workbench_export.py`: portable Desktop path
  - `.bridge_assets/settings.ini`: blank Blender path
  - the poster `.a1poster`: a slightly different version
- **The build also contains `launcher.py` and `stabilix_dashboard.py`**, which are not in the source archive.
- **Conclusion:** the exe was built from the 3 Dec source plus a small set of packaging/branding edits. Its exact source snapshot is **not included in this repository**. **Uncertainty:** the window title and About text in the exe differ from the source in this repository.
- **The exe also bundles `..PARSED/`** (parsed ASCE 7-02, AASHTO, DPWH/BSDS text) and the AISC/RISA data files. **Do not publish the exe publicly** until licensing is clarified.

## Third-party data licensing (to be clarified; keep the repository private)
- **AISC Shapes Database v16.0** (`member_sizes/aisc-shapes-database-v160-2.xlsx`):
  - AISC's v16.0 download page and its website terms state no redistribution permission.
  - Earlier AISC material describes **commercial and non-commercial single-user licenses**, with distribution allowed only inside a licensed application.
  - Treat redistribution as **restricted** until AISC confirms otherwise. Sources: [AISC v16.0 page](https://www.aisc.org/publications/steel-construction-manual-resources/16th-ed-steel-construction-manual/aisc-shapes-database-v16.0/), [AISC terms](https://www.aisc.org/about-us/terms--conditions/).
- **RISA materials library** (`materials/RISA_Materials_Library_*.xlsx`):
  - No specific terms were found. RISA's [EULA](https://risa.com/eula) covers its software and proprietary materials, and likely this library (inference).
  - Treat as **restricted** until RISA confirms.
- **The application requires both files at runtime.** If they cannot be redistributed, a public version would need users to obtain them separately. This is a team decision and has not been done.
- The original files were not modified or removed.

## Excluded from the repository (still present in the original archive)
| Excluded | Size | Reason |
|---|---|---|
| `_____1g/` (parsed NSCP 2015 text and page images) | 209 MB | Copyrighted standard; not used by the application |
| `..PARSED/` (parsed ASCE 7-02, AASHTO interim revisions, DPWH BSDS manual, DPWH order) | 2.3 MB | Copyrighted reference text; not used by the application |
| `_backups/` | 64 MB | Development backups |
| `_1.2_Icons/` | 6.2 MB, 7 848 files | Icon library not referenced by the code |
| `__pycache__/` folders, `*.bak` files | — | Generated or backup files |
| Five poster backup `.a1poster` files | 16.7 MB | Intermediate backups; final poster kept |
| Test logs and temporary text (`test_results*.txt`, `compile_errors.txt`, `_v11_out.txt`, `discover_full.txt`, `script_cmd.txt`, `tmp_env.txt`, …) | <1 MB | Logs from other machines / scratch output |
| `tempCodeRunnerFile.py`, `1Final Project/bridge_dashboard_1.1.py` | — | Editor scratch file; non-runnable code fragment |

## Relocated (no code references these files)
- `STABILIX_Final_Poster.pdf`, `STABILIX_Final_Poster_300dpi.png`, `STABILIX_Final_Poster.a1poster` → `submission/poster/`
- `Coordinated-Structural-Drawings.pdf` → `submission/drawings/`
- `README.md` (original) and the project notes `Blender-Structural-Integration.md`, `Connection-and-Bearing-Review.md`, `UI_COMMAND_AUDIT.md` → `docs/project_notes/`. Parts of the original README predate the STABILIX branding and the E1 finding.

## Added during packaging
- **Documentation:** `README.md`, `.gitignore`, and in `docs/`: `INSTALLATION.md`, `USER_MANUAL.md`, `VALIDATION_REPORT.md`, `CONTRIBUTION_STATEMENT.md` (template), `DELIVERABLES_CHECKLIST.md`, `PACKAGE_NOTES.md`, `OVERNIGHT_CHANGES_REVIEW.md`, `GITHUB_UPLOAD.md`, `PACKAGE_MANIFEST.json`.
- **Tool:** `tools/reproduce_benchmark.py`, which only calls the existing benchmark code.
- **Generated by the packaged application** (no bridge analysis): `submission/validation/solver_validation.json`, `submission/validation/benchmark_comparisons.csv`, `submission/demo_model/STABILIX_SydneyHarbourBridge_demo_model.json`.

## Historical material kept because the code references it
- `analysis_results/2026-11-07_R1_LC1_SW_MEMBERS_first_run/`: an early **self-weight-only** run from the older workbench pipeline. It is **not** a current or verified STABILIX bridge result, as its own README states.
- `workbench_*.py`, `frame_solver_*.py`, `bridge_workbench.py`, `definitions/`, `geometry_revisions/`, `benchmarks/synthetic/`: the earlier workbench pipeline.
