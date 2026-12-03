# STABILIX — Contribution Statement (DRAFT — to be completed by the team)

**Project:** STABILIX: Structural Analysis Software for the Sydney Harbour Bridge
**Team:** Job Otero · Maria Arianna Samson — BSCE-3D, Technological University of the Philippines – Manila
**Instructor:** Engr. Mark Airol Escranda · December 2026

> **Status: DRAFT.** Individual contributions have **not** been filled in. Each member must state their own work truthfully, since the final submission requires each member to explain it. Replace every **[TEAM TO CONFIRM]** before submitting.

## 1. Work areas in the delivered project
Assign each area to the member(s) who did the work.

| # | Work area (as found in the repository) | Main files | Contributor(s) |
|---|---|---|---|
| 1 | Bridge reference geometry, importer and viewer | `sydney_harbour_bridge/`, `bridge_importer/`, `bridge_viewer/`, `~3D/` | [TEAM TO CONFIRM] |
| 2 | Direct-stiffness solver kernel and adapter (releases, stability screening, tension-only active set, modal) | `frame3d_analysis/frame3d_analysis_1.1.py`, `analysis/frame3d_adapter.py` | [TEAM TO CONFIRM] |
| 3 | Structural model, materials and sections libraries | `core/structural_model.py`, `core/materials_sections_lib.py` | [TEAM TO CONFIRM] |
| 4 | Load system, cases, combinations, moving loads, environmental loads | `core/load_system.py`, `core/bridge_combinations.py`, `core/roadway_sdl.py`, `core/environmental_loads.py`, `editors/load_assignment.py` | [TEAM TO CONFIRM] |
| 5 | Model checks and independent solver validation | `core/model_checks.py`, `core/solver_benchmarks.py`, `core/benchmark_references.py`, `editors/solver_validation_workspace.py` | [TEAM TO CONFIRM] |
| 6 | Dashboard, ribbon interface and 3D viewports | `bridge_dashboard_1.1.py`, `bridge_ribbon_ui.py`, `rendering/` | [TEAM TO CONFIRM] |
| 7 | Results workspaces (diagrams, displacement, envelopes, equilibrium) | `editors/` | [TEAM TO CONFIRM] |
| 8 | Calculation report, drawing sheets, A1 poster editor | `core/calculation_report.py`, `core/drawing_sheets.py`, `rendering/drawing_sheet_pdf.py`, `editors/poster_workspace.py` | [TEAM TO CONFIRM] |
| 9 | Tests | `tests/` | [TEAM TO CONFIRM] |
| 10 | Poster content, presentation and documentation | `submission/`, `docs/` | [TEAM TO CONFIRM] |
| 11 | Compiled Windows build (`STABILIX.exe`) | release asset | [TEAM TO CONFIRM] |

## 2. Individual statements
**Job Otero:** [TEAM TO CONFIRM — describe your work in your own words]

**Maria Arianna Samson:** [TEAM TO CONFIRM — describe your work in your own words]

## 3. External code, data and tools
- Course-provided starting solver script (`frame3d_analysis.py`, single-file direct-stiffness starting point) — [TEAM TO CONFIRM origin and how it was extended]
- AISC Shapes Database v16.0; RISA materials library; open-source Python libraries (NumPy, SciPy, PyQt6, VisPy, QtAwesome, openpyxl).

## 4. AI assistance disclosure [TEAM TO CONFIRM wording and whether required]
An AI coding assistant (Claude Code) was used in the final sessions (2–3 December 2026). Its work in those sessions was:
- read-only audits of the project against the professor's template;
- a one-line startup import fix (`editors/envelope_workspace.py`);
- text-only interface changes: STABILIX title and About text, Solver Scope status note, validation scope note, garbled separator characters, and validation table column sizing;
- STABILIX branding, layout redesign and export of the A1 poster;
- this submission package and its documentation drafts.

No solver algorithm, structural model, section, load, combination or tolerance was changed in those sessions. The team should state any other AI assistance used earlier in the project.

---
Signed: ______________________ (Job Otero)    ______________________ (Maria Arianna Samson)    Date: __________
