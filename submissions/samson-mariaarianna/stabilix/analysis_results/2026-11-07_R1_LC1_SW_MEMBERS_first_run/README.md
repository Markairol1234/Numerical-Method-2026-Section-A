# CONCEPTUAL SYDNEY HARBOUR BRIDGE MODEL — R1–LC1 — NOT VERIFIED AS-BUILT ANALYSIS — NOT NSCP 2015 COMPLIANCE CERTIFICATION

First conceptual linear-static run, 2026-11-07, authorised by the project owner. Executed by Claude (REPORTED; not USER-CONFIRMED).

The model uses hypothetical sections (SC1) and assumed material (MA1), supports (SA1) and rigid connections (RJ1) on conceptual geometry R1.
Load case SW_MEMBERS (LC1) is only the modelled member self-weight, NOT the actual complete bridge dead load.

| File | Content |
|---|---|
| `run1.results.json` | Runner output (bridge-analysis-results/2), status ACCEPTED |
| `run2.results.json` | Identical repeat run; byte-identical to run 1 |
| `run1.member_end_forces.postprocessed.csv` | Member end forces post-processed by Claude from run 1 displacements (k_local·T·u); NOT solver output |

Command (both runs; only `--out` differed):

    python -B workbench_analysis_runner.py definitions/sydney_harbour_bridge_R1_C1_SA1_MA1_SC1_RJ1_LC1.definitions.json --geometry geometry_revisions/sydney_harbour_bridge_R1.geometry.json --case SW_MEMBERS --gravity 9.80665 --gravity-unit m/s2 --gravity-source "standard gravity (CGPM 1901 / ISO 80000-3)" --out <file>

Inputs: definitions SHA-256 b217f188…d1c5; geometry SHA-256 173ba5d4…24fc; R1 geometry digest d60da885…7d30.

Note: the workbench classifies results from a geometry file as SYNTHETIC, and BRIDGE_REVISED classification is not implemented, so these results are not intended for display in the workbench yet.
