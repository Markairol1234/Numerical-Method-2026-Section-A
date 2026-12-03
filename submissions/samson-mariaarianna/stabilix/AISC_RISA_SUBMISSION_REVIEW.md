# AISC and RISA data files: submission review

*Inspection date: 3 December 2026. Inspection only: no package file was deleted, moved, renamed or modified. Tests that removed files were run on temporary copies outside the package.*

> **Not legal advice.** This review records what the files and published sources say. Where no permission was found, it does **not** assume one exists.

## Summary
- STABILIX **cannot start** without the AISC sections workbook or the RISA materials workbook. Both are loaded when the dashboard builds the bridge model.
- The solver engine, the small-model benchmarks (913/913) and the isolated tests **do not** need either file.
- **No license notice or redistribution permission** was found in the files or in the published sources reviewed.
- AISC data has also been **copied into other packaged files**: the saved demo model and the Blender cache. The compiled `.exe` bundles both libraries.
- **Recommendation:** do **not** put these files, or the files carrying their data, in a **public** repository. Submit the complete, working package to the professor **privately**, and publish a public repository without the restricted data plus instructions to obtain it. See section 6.

## 1. The files

| File in package | Size | SHA-256 | What it is |
|---|---|---|---|
| `member_sizes/aisc-shapes-database-v160-2.xlsx` | 2.03 MB | `d5e9a108…74d510` | **Genuine AISC Shapes Database v16.0** workbook: sheets `Readme` (dated August 2023) and `Database v16.0` (2,301 shapes × 166 columns). Contains an AISC **disclaimer** and documentation. **No copyright, license or redistribution statement** was found in any cell. |
| `materials/RISA_Materials_Library_Metric.xlsx` | 31 KB | `dd2c0d25…be41` | **Not a file distributed by RISA.** Created with openpyxl on 8 Sep 2026. Its README says it was **transcribed from "nine screenshots" of the RISA-3D Materials spreadsheet**, "for Python Solver Rev.2", and converted to metric. About 45 material rows (steel A36/A572/A992/A500, cold-formed, wood, concrete, masonry, aluminum, stainless). STABILIX loads 20 of them. No license notice. |
| `materials/RISA_Materials_Library_Imperial.xlsx` | 30 KB | `ca609f20…c6ca` | The same transcription in imperial units (not read by STABILIX). No license notice. |

**Related files (not AISC/RISA originals):**
- `units/Units_Imperial_Metric.xlsx`: a conversion workbook whose metadata names **"Mark Airol Escranda"** (the course instructor) as last modifier. **Not used by STABILIX at runtime.**
  - It and the "Python Solver Rev.2" note in the RISA workbooks suggest these data files were **course-provided resources**. **[TEAM TO CONFIRM with the instructor.]**
- `submission/demo_model/STABILIX_SydneyHarbourBridge_demo_model.json` (12.2 MB): contains **section properties for 1,003 AISC shapes** (A, Iy, Iz, J; only 8 are used by members) and **20 RISA-derived materials**. This is **derived data**.
- `.bridge_assets/00b102fece13a71726424de9.json`: a Blender display cache containing AISC section names.
- `Stabilix App.zip` (compiled build, not in the package): bundles both libraries, and also parsed standards text (`..PARSED/`).

## 2. What depends on them

| Code | File used | Purpose |
|---|---|---|
| `core/materials_sections_lib.py` (`load_materials`, `load_sections`, `available_sections`, `get_section_for_group`) | RISA metric + AISC | Reads E, G, density and Fy/Fu; reads A, Ix, Iy, J and dimensions (in → m) |
| `bridge_dashboard_1.1.py` `_load_bridge_into_model` (lines 274–275) | RISA metric + AISC | **Startup:** registers all materials and sections and assigns them to the 852 members by group |
| `core/model_checks.py` (`catalog_findings`) | both | Compares model properties with the catalogs (Validate Model) |
| `editors/context_properties.py` | both | Properties panel: material list, section dimensions |
| `rendering/solid_bridge_geometry.py`, `rendering/solid_bridge_view.py`, `rendering/structural_blender_export.py` | AISC | True W-shape solids, inspector dimensions, Blender export |
| `core/drawing_sheets.py` | AISC | Section data on drawing sheets |
| Development scripts (`extract_aisc*.py`, `inspect_*.py`, `debug_aisc.py`, `test_lib.py`) | AISC / RISA | One-off inspection scripts, not part of the application |

**Not dependent:** the solver kernel (`frame3d_analysis/`), the adapter, the small-model benchmarks (`core/solver_benchmarks.py` uses its own fixture properties), `tools/reproduce_benchmark.py`, and the poster files.

## 3. Behaviour if a file is absent (tested on temporary copies)

| Scenario | Application launch | Benchmark tool | 35 isolated tests |
|---|---|---|---|
| AISC workbook absent | **Fails at startup**: `FileNotFoundError` (…/member_sizes/aisc-shapes-database-v160-2.xlsx) while building the bridge model | PASS 31/31 | 35/35 OK |
| RISA workbooks absent | **Fails at startup**: `FileNotFoundError` (…/materials/RISA_Materials_Library_Metric.xlsx) | PASS 31/31 | 35/35 OK |

Because the window never opens, **every interactive feature** is unavailable without either file: model view, Model Explorer, properties, loads, validation panel, drawings, poster editor. Only the command-line benchmark tool and the unit tests keep working.

## 4. Essential or optional?
**Essential for the application as delivered.** The dashboard has no fallback, so the files are loaded unconditionally at startup. They are **not essential to the numerical engine**: the bridge model actually uses only **8 AISC W-shapes** and **2 materials** (A992, A36 Gr.36), and the solver and benchmarks run without the files.

## 5. Can they be redistributed in a public GitHub repository?
**No documented permission was found, so assume no.**

- **AISC Shapes Database v16.0**
  - The file itself has no license or permission notice, only a disclaimer.
  - AISC's [v16.0 download page](https://WWW.AISC.ORG/publications/steel-construction-manual-resources/16th-ed-steel-construction-manual/aisc-shapes-database-v16.0/) gives no redistribution terms.
  - AISC's [website terms](https://www.aisc.org/aisc/about-aisc/terms-conditions/) give only a limited license to view and print site content, and otherwise prohibit copying or distributing it. They do not specifically address the database file.
  - Older database readmes, available only as third-party copies ([v13.2 readme](https://www.scribd.com/document/54706323/AISC-Shapes-Database-Readme-13-2), [v13.0 readme](https://dokumen.tips/documents/aisc-shapes-database-versions-130-and-130h.html)), describe **commercial** and **non-commercial single-user** licenses. The v13.0 readme says the content must not be reproduced without the publisher's written permission. An unofficial copy of an AISC commercial agreement ([Scribd](https://www.scribd.com/document/695489760/COMMERCIAL-LICENSE-AGREEMENT)) allows distribution only inside a licensed application.
  - **Conclusion:** public redistribution of the workbook, or of a derived table such as the 1,003-shape list inside the demo model, is **not documented as permitted**.
- **RISA materials workbooks**
  - These are a **transcription of RISA-3D's materials screen**, not a RISA file. No permission notice was found.
  - RISA's [EULA](https://risa.com/eula) covers its software and proprietary materials; that it extends to this library is an inference, as no specific terms were found.
  - Many of the values are standard ASTM grade properties, but the compilation and its "RISA" labelling come from RISA's product.
  - **Conclusion:** treat as **restricted** until RISA or the instructor confirms.
- **Course context:** if the instructor supplied these files, that may allow **classroom** use. It would not by itself allow **public** redistribution.
- **Public history warning:** anything already pushed to a public repository stays in its git history even after deletion. If these files were ever committed publicly, history clean-up would be needed **[TEAM TO CHECK the existing repository]**.

## 6. Safest way to submit the complete, functional software

**Recommended approach (two channels):**
1. **Complete, working package → professor, privately.** Use the course submission system (LMS upload), a private repository with the professor as a collaborator, or an access-restricted drive link.
   - Include the AISC/RISA files, the demo model and the compiled build as they are.
   - Ask the instructor in writing to confirm that this private submission is acceptable, and whether he supplied the files. **[TEAM TO CONFIRM]**
2. **Public GitHub repository → without the restricted data.** *(Not done: this would be a change requiring your approval.)*
   - Do not commit `member_sizes/aisc-shapes-database-v160-2.xlsx`, `materials/RISA_Materials_Library_*.xlsx`, `submission/demo_model/…json` (it embeds the AISC table) or `.bridge_assets/00b102….json`.
   - Do not attach `Stabilix App.zip` as a public Release.
   - Add a "Data files" section to the README: download the AISC Shapes Database v16.0 from aisc.org (under AISC's terms) and save it as `member_sizes/aisc-shapes-database-v160-2.xlsx`; obtain the materials workbook from the course or instructor and save it under `materials/`.
   - The public repository then holds the full source and documentation. The application runs once a user supplies the data files legitimately.

**Longer-term options (need code/data changes and your approval):**
- Replace the RISA transcription with the team's **own materials table**, citing the governing specifications (for example E = 200 GPa for structural steel; ASTM A992 / A36 yield and tensile strengths).
- Make the dashboard start without the AISC workbook (for example, store only the properties of the 8 sections the model uses, or degrade gracefully), **after** confirming that use of AISC-derived values is permitted.
- Contact **AISC** (licensing/copyright) and **RISA** for written permission if public redistribution is wanted.

**What should not be done:** keep the files in the public repository on the assumption that permission exists, or rename or obscure them.
