# STABILIX — User Manual

*STABILIX: Structural Analysis Software for the Sydney Harbour Bridge — v1.1 (December 2026)*

> **Read first.** STABILIX is for academic review, not construction. The solver is verified on small benchmark models (913/913). **Sydney Harbour Bridge numerical results are withheld** pending correction and verification of a known member-orientation (section-axis) issue. Section 8 lists the commands that run a bridge analysis.

## 1. Starting the program
Run `python bridge_dashboard_1.1.py` from the repository folder (or `STABILIX.exe` from the compiled build). After 12–27 s the main window opens with:
- the **ribbon** (File, Geometry, View, Specification, Loading, Analysis and Design, Utilities, Appearance, A1 Landscape Final Poster),
- the **3D Model** tab showing the analytical bridge model (the **Model** tab shows the solid architectural/structural views; **Material Take-Off** opens from the button at the top right of the tabs),
- the **status bar**: `319 nodes / 852 members · NOT ANALYZED`.

*NOT ANALYZED* means no results exist for the current model. STABILIX never displays results that do not belong to the current model and load set.

## 2. Coordinate system and units
Global X is along the span, Y is transverse and Z is up. Units are SI: m, N, Pa, kg, rad. Each member's local x axis runs from end i to end j, and the roll angle β rotates local y and z about local x. Rotations follow the right-hand rule. **Utilities/Help → Solver Scope** summarises the formulation and the current status.

## 3. Navigating the 3D model
| Action | How |
|---|---|
| Standard views | **View** ribbon: Isometric, Top (plan XY), Front (elevation XZ), Side (YZ), Fit Camera, Reset Camera. The 3D Model toolbar also has ISO / XY / XZ / YZ buttons. |
| Orbit / pan / zoom | Middle-drag (or left-drag) to orbit · right-drag or Shift-drag to pan · mouse wheel to zoom toward the cursor |
| Show joints and labels | View → Show Nodes, Node Ids, Member Ids |
| Architectural vs structural presentation | View → Architectural View / Structural View (or Realistic 3D Model / Analytical Model). Architectural components (deck surface, pylons) are display-only and add no stiffness, mass or load. |
| Navigation help | Utilities/Help → Navigation help |

## 4. Inspecting the model
- **Model Explorer** (Geometry): a tree of nodes, members (grouped) and supports. **Click** an item to select it.
- **Member** (for example Member 455): the selection panel shows end nodes, material, section and β. The **Properties** panel shows the label (e.g. `ARCH_CHORD-455`), length, member type, material type and end releases.
- **Joint** (for example Node 204): coordinates, connected members, restraints.
- **Support**: the six restraint flags UX UY UZ RX RY RZ. The default supports are pinned (translations fixed, rotations free).
- **Specification** ribbon: Member Properties, Node Properties, Support Conditions.
- **Model Information** (Utilities/Help): joint, member and support counts and the reference geometry folder.

> The Properties panel is editable. **Apply Changes** modifies the live model in memory; nothing is saved unless you use **File → Save Model**.

## 5. Materials and sections
Materials come from the RISA metric library (`materials/`). The default model uses A992 and A36. Sections come from the AISC Shapes Database v16.0 (`member_sizes/`) and are assigned by member group. The default bridge uses 8 W-shapes. These assignments are **provisional**, and the strong/weak axis mapping is affected by issue E1 (see the README).

## 6. Loads, cases and combinations
**Loading → Load Assignment / Load Cases and Combinations / Loads** opens the load workspaces. Basic load cases (DEAD, SDL, LIVE, WIND, TEMP, SEISMIC and related patterns) are kept separate from factored combinations. Opening these workspaces does **not** start an analysis. Load magnitudes, sources and combination factors can be browsed. Their alignment with NSCP 2015 / AASHTO LRFD 10th Ed. is **not yet complete**.

## 7. Independent Solver Validation (safe to run)
**Analysis and Design → Checks → Independent Solver Validation** opens the validation panel.
1. Click **Run full validation**. Expected summary: `PASS | 913 comparisons · 913 passed · 0 failed · 0 warnings · 0 not verified | Provisional`. The scope note under it states that these are small benchmark models, not Sydney Harbour Bridge results.
2. Tabs: **Comparisons** (reference vs solver, absolute and relative error, limit, status), **Equilibrium**, **Invalid models**, **Refinement**, **Configuration**.
3. **Change a parameter and rerun:** choose a case and scenario (e.g. *Simply supported beam / Uniform span*), change **Load multiplier** (e.g. 1 → 2), then click **Run selected**. Reference and solver values update together (they double) and remain PASS.
4. **Export report** saves the run as JSON (the same format as `submission/validation/solver_validation.json`).
5. **Tolerances** shows the provisional limits. Do not mark them "Instructor approved" unless the instructor has approved them.

## 8. Analysis commands — bridge model (use with care)
The following commands **solve the Sydney Harbour Bridge model**. Their results are affected by issue E1 and are **not verified**. Do not present them as bridge results:

Analyze Static / Run Analysis · ▶ Solve · Calculate Structural Effects · Run Modal · Run all cases · Envelope "Run selected load sets" · Seismic "Run X/Y modal response" · Wind first-period calculation · Validate Model (factorizes the bridge stiffness matrix).

**Load categories:** the load-set selector lists categories (Dead, SDL, Live, Wind, Temp, Seismic). Choosing a category and pressing **Calculate** solves **every case in that category**, including cases you have deactivated. The Live category does not include the moving-vehicle sweeps.

In this version, changing the selected load set **does not** start a solve. It only shows existing results or a "Calculate to …" prompt.

## 9. Saving and opening models
- **File → Save Model** writes the live model to JSON.
- **File → Open Project** loads a JSON model; **Reload Model** restores the default bridge.
- A saved demonstration model is provided: `submission/demo_model/STABILIX_SydneyHarbourBridge_demo_model.json`. It holds 319 joints, 852 members and 4 supports, with the default sections and loads.

## 10. Reports, drawings and poster
- **Analysis and Design → Reports → Coordinated Drawing Sheets**: vector drawing sheets generated from the model. The delivered set (`submission/drawings/`) is **model-only — no analysis results**.
- **Automatic Calculation Report**: the report generator exists, but it needs a current analysis run. It is **unavailable for a verified Sydney Harbour Bridge analysis**: bridge results are withheld (E1), and no calculation PDF is delivered.
- **A1 Landscape Final Poster → Open Designer**: the built-in A1 poster editor. It opens a blank template; use **Open** to load `submission/poster/STABILIX_Final_Poster.a1poster`. Exports are A1 landscape vector PDF and PNG (300 dpi).

## 11. Command-line benchmark reproduction
```powershell
python tools/reproduce_benchmark.py --case "Portal frame" --scenario "Asymmetric gravity and sway" --multiplier 1
```

## 12. If something goes wrong
Close and relaunch STABILIX. Nothing is saved automatically.
