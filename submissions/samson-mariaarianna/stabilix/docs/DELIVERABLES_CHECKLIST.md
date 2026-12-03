# STABILIX — Final Submission Deliverables Checklist

Reference: *Structural Software Final Project Template*, page 23 "FINAL SUBMISSION".
Status legend: **COMPLETE** (file or capability exists and was checked) · **PARTIAL** · **MISSING / UNAVAILABLE** · **N/A / UNSAFE** (deliberately not produced or demonstrated).
Last checked: 3 December 2026, after the final review (overnight-change review, build provenance, licensing).

## 1. Runnable software, source/dependencies and saved demonstration model
| Item | Status | Evidence / location |
|---|---|---|
| Runnable software (source) | **COMPLETE** | `python bridge_dashboard_1.1.py` launched from this package: STABILIX title, 319 joints / 852 members / 4 supports, NOT ANALYZED, no errors |
| Source code | **COMPLETE** | All 249 source `.py` files from `Stabilix Final.zip` (two junk/fragment files excluded). 3 Dec changes reviewed: [OVERNIGHT_CHANGES_REVIEW.md](OVERNIGHT_CHANGES_REVIEW.md) |
| Dependencies | **PARTIAL** | `requirements.txt` kept **unchanged** (pins match the compiled build: Python 3.15, numpy 2.5.4). The packaging laptop runs slightly older versions successfully. See [INSTALLATION.md](INSTALLATION.md) |
| Compiled Windows build | **PARTIAL (on hold)** | `Stabilix App.zip`: engineering code identical to this repository; branding/packaging differ. It bundles parsed standards text and AISC/RISA data, so it is **not to be published until licensing is clarified** ([PACKAGE_NOTES.md](PACKAGE_NOTES.md)). Not launched |
| Saved demonstration model | **COMPLETE** | `submission/demo_model/STABILIX_SydneyHarbourBridge_demo_model.json`, written with the app's own Save Model routine. Reload verified: 319 / 852 / 4, identical geometry, sections and supports |

## 2. Calculation PDF, vector drawing-set PDF and A1 poster PDF/PNG
| Item | Status | Evidence / location |
|---|---|---|
| Calculation report PDF | **UNAVAILABLE** | **Unavailable for verified Sydney Harbour Bridge analysis.** The generator exists, but bridge results are withheld pending correction and independent verification of E1. Nothing generated or approximated; no bridge analysis was run. |
| Vector drawing-set PDF | **PARTIAL** | `submission/drawings/Coordinated-Structural-Drawings.pdf`: 48 vector sheets, title blocks, sheet numbers, scales. **Model-only, no analysis results** |
| A1 poster PDF | **COMPLETE** | `submission/poster/STABILIX_Final_Poster.pdf` (A1 landscape, vector), identical to the final version |
| A1 poster PNG | **COMPLETE** | `submission/poster/STABILIX_Final_Poster_300dpi.png` (9933 × 7016 px, 300 dpi) |
| Editable poster | **COMPLETE** | `submission/poster/STABILIX_Final_Poster.a1poster` |

## 3. Validation report, manual/install guide and contribution statement
| Item | Status | Evidence / location |
|---|---|---|
| Validation report | **COMPLETE (small models only)** | [VALIDATION_REPORT.md](VALIDATION_REPORT.md), `submission/validation/`. PASS 913/913, provisional tolerances, **not Sydney Harbour Bridge results** |
| User manual | **COMPLETE (draft for team review)** | [USER_MANUAL.md](USER_MANUAL.md), updated for the 3 Dec interface (3D Model tab, load categories, no auto-solve) |
| Installation guide | **COMPLETE (draft for team review)** | [INSTALLATION.md](INSTALLATION.md) |
| Contribution statement | **PARTIAL (template)** | [CONTRIBUTION_STATEMENT.md](CONTRIBUTION_STATEMENT.md). Individual contributions left for Job Otero and Maria Arianna Samson to confirm |
| README | **COMPLETE** | `README.md`. STABILIX described as a coined brand name; original project README preserved in `project_notes/` |

## 4. Open model, change a parameter/load, rerun and show updated results
| Item | Status | Evidence |
|---|---|---|
| Open model | **PARTIAL** | File → Open Project uses the loader verified on the demo model. The GUI dialog itself was not exercised |
| Change parameter and rerun (small benchmark) | **COMPLETE** | Validation panel load multiplier 1 → 2, Run selected: values doubled, PASS ([VALIDATION_REPORT.md §4](VALIDATION_REPORT.md)) |
| Change load and rerun on the bridge | **N/A / UNSAFE** | Would produce E1-affected bridge results, so it is deliberately not demonstrated |

## 5. Regenerate consistent exports and reproduce one benchmark; each member explains their work
| Item | Status | Evidence |
|---|---|---|
| Reproduce one benchmark | **COMPLETE** | In-app panel; `tools/reproduce_benchmark.py` (31/31 PASS); unit tests |
| Regenerate exports | **PARTIAL** | Poster and model-only drawings can be regenerated in-app; the calculation report is unavailable (above) |
| Each member explains their work | **PARTIAL** | Depends on the completed contribution statement |

## Decisions recorded in this review
- `requirements.txt` kept unchanged.
- `load_category_analysis_report.csv` **excluded** from the repository (bridge category run log made outside the packaging session). The original is preserved in `Stabilix Final.zip`.
- Repository to remain **private**; compiled build **not published**, until AISC/RISA licensing is clarified.
- Contribution statement kept as a template.
- STABILIX described as a coined brand name, with no claimed etymology.

## Still open
1. Individual contributions and AI-assistance disclosure wording.
2. AISC and RISA redistribution permission (contact AISC and RISA). Decide how a public version would obtain these files.
3. Team decision on the 3 Dec analysis-procedure changes: category envelopes include deactivated cases; Live excludes moving-vehicle sweeps; hard-coded expected counts ([OVERNIGHT_CHANGES_REVIEW.md](OVERNIGHT_CHANGES_REVIEW.md)).
4. Cosmetic regression: garbled force-legend separators in `rendering/solid_bridge_view.py`.
5. Whether the compiled build's title and About text should match the source ("STABILIX | Structural Engineering and Analysis" vs "STABILIX — Structural Analysis Software · Sydney Harbour Bridge (v1.1)").
6. Licence for the repository.
