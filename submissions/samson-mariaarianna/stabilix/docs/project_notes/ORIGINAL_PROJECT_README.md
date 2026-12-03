# Sydney Harbour Bridge structural solver

Launch the live modeling and analysis dashboard from this folder on Windows with a working OpenGL driver. The dependencies below were tested with Python 3.15.

```powershell
python -m pip install -r requirements.txt
python bridge_dashboard_1.1.py
```

The live dashboard opens a conceptual model of the main arch span. Global X is longitudinal, Y transverse and Z up. The solver uses m, N, Pa, kg and rad internally. Members use local x from end i to end j and right-hand-rule rotations. The 3D Euler–Bernoulli frame uses six degrees of freedom at each joint. The deck stiffness comes from the modeled framing and connections, with no rigid-diaphragm constraint. Pin-ended members and load-specific tension-only behavior are available. The starting support and section assignments are provisional.

## User manual and live demonstration

1. Open **Model Information** and **Solver Scope**. Select a joint and a member. Inspect coordinates, section, material, axis angle and end releases. Review the six global restraints at each support. Save a live-model JSON using **File → Save Model** and reopen it using **Open Project**.
2. Open **Validate Model** and review the geometry, property and stiffness diagnostics. In **Load Cases and Combinations**, review active loads and sources. Define self-weight in one contributing case. For deck pressure, review the calculated tributary widths, transferred line loads and equivalent joint contributions before solving.
3. Select a static load case or combination and click **Calculate Structural Effects**. Open the results and compare the minimum and maximum envelopes across solved load sets. Use **Member Diagrams** for individual member components and local station values. Select a member in **Displacement, Deflection and Drift** to inspect signed chord-relative deflection extrema. The displaced viewport uses joint chords at the displayed scale.
4. Open **Building Response and Equilibrium** to inspect support reactions, global force and moment balance, joint residuals and reference-level cuts. Record the selected balance origin and reference levels. Compare actual joints for relative bridge movement. Edit a load and check that the prior results become stale, then reanalyze.
5. Run **Independent Solver Validation → Run full validation**. Review the analytical comparisons, equilibrium, invalid-model tests and refinement evidence. Enter the approved tolerance basis when available and export the validation evidence.
6. With the same current run selected, preview the **Automatic Calculation Report** and export the PDF and CSV archive. In **Coordinated Drawing Sheets**, preview the plan, elevations, section and schedules, then export the vector PDF. Open the solid **Model** view and demonstrate both presentations, rotation, panning, zooming and visibility.
7. Open **A1 Landscape Final Poster → Open Designer**. Refresh the linked renders, drawings, benchmark evidence and run-dependent figures. Enter the team names and conclusions, save the editable poster, and export the landscape A1 PDF and 300 dpi PNG.

## Bridge load cases

The project design site is Cavite City, Philippines. The Sydney Harbour Bridge supplies the reference geometry. The model retains eight roadway lanes, two railway tracks, the footway, and the cycleway. The assigned seismic modeling assumption is DPWH BSDS Ground Type III (soft ground). Alignment coordinates and geotechnical confirmation are pending. The seismic reference cases retain their normalization shear until a design spectrum and analysis procedure are established.

**Cases & combinations → Define / edit deck slab DC** applies slab weight using the entered thickness, unit weight and coverage. Choose the full deck or the eight roadway strips. The new load is transferred to the deck chords, included in `DEAD` as a permanent component, and converted to nodal mass for modal response. Use this input only for slab mass outside member self-weight. No slab thickness is assumed.

The built-in Sydney Harbour Bridge arch-span model opens with the following study cases. In **Load Cases and Combinations**, select a case to read its source and assumptions, then use **Calculate Structural Effects**. Each environmental direction and temperature sign is a separate alternative.

| Case | Applied to the model | Basis and items for project confirmation |
| --- | --- | --- |
| DEAD | Member weight from assigned density and cross-section area, applied once in global −Z. | NSCP 2015 §§204.1–204.2 and ASCE 7-02 §§3.1–3.2 provide the permanent-weight basis. Check the assigned steel sections, bearings and actual permanent weights. |
| SDL | The existing 1.050 kPa wearing-course allowance transfers from all eight modeled roadway lanes to adjacent top deck chords. Four assumed 60E1 steel rails at 60.21 kg/m each are also transferred at their rail centerlines and included in the generated seismic mass. | Recorded bridge-plan precedent for the surfacing allowance. The 60E1 section mass comes from the rail manufacturer's published profile. Account separately for unmodeled slab, ballast or track support, barriers, services and other fixed elements. |
| LIVE | Eight centered 3.000 m strips carry 9.340 kN/m each in the lane-only case. The Moving Load workspace includes 117 individual-lane and simultaneous HL-93 sweeps using two truck spacings and one tandem configuration. Axle transfer preserves total force and transverse moment about the deck center. Separate footway and cycleway cases apply 3.60 kPa over their respective full-span strips. | DPWH plan 25A00300 documents nominal vehicle, lane and pedestrian inputs. The cycleway adopts the footway pressure as a uniform occupancy assumption. Intermediate truck spacings, varied vehicle positions, partial-span loading and special patterns remain outside these cases. Rail loading is described below. |
| WIND | Recomputes exposed member projections from each side for separate +Y and −Y transverse steel-frame cases using the recorded nominal pressures. | NSCP §207D and ASCE 7-02 §6.5 provide pressure and force concepts. Confirm site wind, bridge coefficients, wind on traffic, uplift and aeroelastic response before adopting design loads. |
| TEMP | Uniform +15 °C heating and −15 °C cooling remain separate initial axial strain cases. The documented project assumption is 30 °C at installation and a 15–45 °C effective range. | The assumed range encompasses the published 20–45 °C steel range in a Philippine bridge design precedent. ASCE 7-02 §1.3.3 describes self-straining effects. Confirm site-specific effective temperatures, gradients and longitudinal bearing restraint. |
| SEISMIC | Four separate 1,000 kN normalization cases in ±X and ±Y distribute force by modeled member mass plus active wearing-course and steel rail mass. | NSCP §208 is background. ASCE 7-02 §9.14.1.1 excludes vehicular and railroad bridges from its nonbuilding seismic provisions. An adopted bridge method, site spectrum, seismic mass inventory and bearing behavior are needed for design. These reference shears are excluded from combinations. |

Local references are `_____1g/NSCP_2015_parsed/chapters/04_chapter_2.md` and `..PARSED/asce.7.2002_parsed.txt`. Exact project load magnitudes and applicability depend on the approved jurisdiction and bridge design basis.

### DPWH gravity combinations

The bridge uses `DEAD` and `SDL_RAIL` as DC for modeled member weight and permanent steel rails, and `SDL` as DW for roadway surfacing. When an older saved model includes generated rail weight in `SDL`, the solver moves it to `SDL_RAIL`. Existing user combinations that previously factored the total SDL retain the same rail factor. The nominal combined SDL remains 16,398.72 kN in the starting geometry.

Strength I uses upper DC/DW factors of 1.25/1.50 or lower permanent-action factors of 0.90/0.65, with a unit load modifier assumed. The available traffic patterns use 1.75. Service I uses unit factors for the included actions. Each of the 117 HL-93 configurations has a Strength I and Service I combination. The lane UDL is already included in the moving configuration. Separate patterns cover the nominal eight-lane UDL, each active-transport strip, and the Strength I responses to road braking. Overall load modifiers, concurrent highway and rail traffic, site-specific environmental cases, and governing placements still require project verification. [DPWH plan](https://www.dpwh.gov.ph/DPWH/sites/default/files/webform/civil_works/advertisement/25a00300_plans.pdf#page=3) · [DPWH guide](https://www.dpwh.gov.ph/DPWH/sites/default/files/BSDS%20Design%20Standard%20Guide%20Manual.pdf#page=121)

The moving cases include 48 single-lane patterns, 66 two- through four-lane patterns within each assumed carriageway, and three opposing eight-lane patterns. They place identical vehicles abreast on each loaded carriageway. In the opposing cases, the axle groups share a longitudinal footprint while facing in opposite directions. Multiple-presence factors of 1.20, 1.00, 0.85 and 0.65 scale both axle and lane loads for one, two, three and four or more loaded lanes. The 33% allowance applies to axles only. Independent longitudinal positions, mixed vehicle types, partial-span UDL and other lane subsets spanning both carriageways remain outside these patterns. [FHWA multiple-presence factors](https://www.fhwa.dot.gov/bridge/pubs/nhi15047.pdf#page=91)

### Highway Fatigue I

The solver also has 16 separate fatigue truck sweeps, one per lane and direction, with a corresponding DPWH Fatigue I combination for each. Each sweep uses the metric 35/145/145 kN truck, 4.30 m front spacing and fixed 9.10 m rear spacing, with 15% axle impact. Each Fatigue I combination multiplies the truck effects by 1.50. The cases contain no lane UDL, multiple-presence amplification or permanent actions. Detail categories, stress ranges at the same section, traffic cycles and resistance checks are separate from the moving-load demand. [DPWH Fatigue I factor](https://www.dpwh.gov.ph/DPWH/sites/default/files/webform/civil_works/advertisement/25a00300_rebid_plans.pdf#page=3) · [FHWA fatigue truck](https://www.fhwa.dot.gov/bridge/pubs/nhi15047.pdf#page=218)

### DPWH Level 1 seismic spectrum

Open **Seismic Load → DPWH Level 1 Spectrum** to calculate and export Level 1 response-spectrum ordinates in g. The dialog reads the assumed Type III ground from the Cavite City model and starts at 5% damping. Enter the mapped Level 2 one-second coefficient `S1` if available. Leaving it blank explicitly uses the upper zone multiplier `c_z = 1.00`, pending a mapped value. Additional periods can be entered directly, including periods from the modal solver. The dialog reports standard and adjusted ordinates separately.

The Type III short-period branch applies the printed 0.34 g floor before the zone and damping modifiers. This produces a step to the tabulated 0.306 g plateau at 0.34 s. Confirm that reading against the adopted specification before design use. The spectrum is an input to modal response-spectrum analysis. This dialog neither computes nor applies design earthquake forces, and the Level 2 design spectrum remains pending. [DPWH BSDS 2019 Interim Revisions](https://www.dpwh.gov.ph/DPWH/sites/default/files/Interim%20Revisions%20for%20LRFD%20Bridge%20Seismic%20Design%20Specifications.pdf#page=21)

Open **Seismic Load → DPWH Level 2 Spectrum** for the 5%-damped elastic Level 2 spectrum. Enter mapped rock PGA, Ss and S1 in g, and record the map or adopted hazard source. The calculator interpolates DPWH site factors for the selected ground type and calculates the ramp, plateau and long-period branches. It exports the inputs, site factors, corner periods and spectral ordinates to CSV. No Cavite hazard values are prefilled. NSCP 2015 §208 provides the seismic context, while DPWH BSDS §§3.5.3 and 3.6.2 supply the bridge spectrum. [DPWH site factors](https://www.dpwh.gov.ph/DPWH/sites/default/files/BSDS%20Design%20Standard%20Guide%20Manual.pdf#page=26) · [DPWH spectrum procedure](https://www.dpwh.gov.ph/DPWH/sites/default/files/BSDS%20Design%20Standard%20Guide%20Manual.pdf#page=80)

In the Level 2 dialog, **Run X/Y modal response** uses the entered spectrum with consistent member mass plus lumped mass from the active generated wearing-course and rail SDL. It uses 5% equal damping and Complete Quadratic Combination (CQC) to combine modes for each horizontal direction independently. The CSV includes modal periods and effective masses, base forces, joint translations and local member-end actions. These are component peak magnitudes that can occur at different times. Review convergence with additional modes, the permanent mass inventory and bearing assumptions. [DPWH multimode spectrum guidance](https://www.dpwh.gov.ph/DPWH/sites/default/files/BSDS%20Design%20Standard%20Guide%20Manual.pdf#page=94)

The **Extreme Event I** response patterns run `1.0 DC + 1.0 DW` with optional `0.5 LIVE` using the existing nominal eight-lane UDL. Each exported component bounds the signed static response with both signs of the larger of `X + 0.30Y` and `0.30X + Y`. The export records the governing primary axis per component. The UDL is one traffic pattern. These are elastic response bounds for the selected gravity and seismic basis. [DPWH Extreme Event I pattern](https://www.dpwh.gov.ph/DPWH/sites/default/files/webform/civil_works/advertisement/25a00300_plans.pdf#page=3)

### Supplemental wind cases

`WIND_WL_POS_Y` and `WIND_WL_NEG_Y` transfer 0.10 klf of perpendicular wind on roadway traffic to the deck centerline, with the equivalent couple for its 1.8288 m application height. `WIND_UPLIFT_POS_Y` and `WIND_UPLIFT_NEG_Y` distribute the published nominal 0.020 ksf over the 49 m modeled deck width and place the resulting upward line load at the corresponding windward quarter point. Uplift is a reference pattern to pair with perpendicular wind on the structure. Combinations containing both deck uplift and wind on live load are rejected. Site-specific wind speed, angle of attack and long-span aerodynamic checks remain necessary for design. [FHWA wind loading](https://www.fhwa.dot.gov/bridge/pubs/nhi15047.pdf#page=124)

The **Wind Load** workspace can calculate `Kz` from NSCP 2015 Tables 207D.3-1 and 207A.9-1. Enter the selected exposure class (B, C or D), global Z datum, Kd, Kzt, wind speed and the member force inputs. The calculator uses each member's midpoint height above the datum, with a 4.57 m minimum height. The datum can be left blank to supply Kz per member. NSCP §207D.1.2 limits the directional method for unusual response, so this pressure option does not establish long-span aerodynamic applicability.

The nominal wind-on-structure family includes 16 skew cases at 15°, 30°, 45° and 60° from transverse, with both longitudinal and both transverse signs. Each uses the pair of pressures from the FHWA table on the modeled exposed side elevation and applies the two force components together. The solver excludes uplift from combinations with skew WS. These are 100 mph base-pressure patterns. [FHWA skew pressure table](https://www.fhwa.dot.gov/bridge/pubs/nhi15047.pdf#page=123)

Reference Strength III patterns use 1.40 WS with the upper and lower permanent factors, including uplift for the perpendicular cases. Reference Strength V and Service I patterns pair perpendicular WS with wind on traffic and the nominal eight-lane UDL. These use FHWA's published AASHTO example factors and remain marked as reference patterns pending the project wind basis and concurrent traffic model. [FHWA combination factors](https://www.fhwa.dot.gov/bridge/lrfd/us_ds1.cfm)

### Temperature combination patterns

Uniform heating and cooling have separate force and movement combinations. The force checks use the upper DPWH permanent factors plus `0.50 TU`. The movement checks use unit permanent factors plus `1.20 TU`. The TU factors follow the FHWA AASHTO steel-girder example, and their project applicability is recorded as pending. Thermal gradients and the installation and bearing assumptions remain separate. [FHWA temperature factor example](https://www.fhwa.dot.gov/bridge/lrfd/us_ds8.cfm)

### Rail live load

The Moving Load workspace includes 12 rail cases using the Philippine LRT Line 2 design train as the passenger-rail basis. Each axle carries 163 kN. The four-car train uses the static axle layout in Figure 3.5-1. The six-car alternative repeats the four-axle pattern at a 23.30 m car pitch. Each train is analyzed on track 1, track 2 and both tracks in either direction. The nominal gravity load is 2,608 kN per four-car train or 3,912 kN per six-car train. Axle forces are transferred at the track center to the adjacent top deck chords with force and transverse moment preserved. [JICA LRT Line 2 design load and static axle layout](https://openjicareport.jica.go.jp/pdf/1000023378_01.pdf#page=148)

The two-track cases position the trains abreast and moving in the same direction. Each of the 12 vertical cases also has normal and emergency braking variants. They apply longitudinal force to the deck simultaneously with the axle loads, at 15% or 30% of the corresponding unamplified axle force per JICA §3.5.1.1. The sign is the direction in which the train travels.

There are 32 separate rail rolling cases. They transfer 10% of the unamplified axle weight from one rail to the other across the 1.435 m track gauge, giving 60/40 wheel shares. The case label lists the heavier rail for each loaded track by global Y direction. Double-track cases include both common and opposing roll directions. The cases maintain the same net gravity load as the vertical cases and do not include braking. Rail dynamic amplification, fatigue and independently positioned trains remain separate checks. [JICA rolling loads](https://openjicareport.jica.go.jp/pdf/1000023378_01.pdf#page=148) · [JICA rail gauge](https://openjicareport.jica.go.jp/pdf/1000023378_01.pdf#page=160)

**Moving Load → New LRT derailment case** creates a global superstructure case for a derailed train at a project-supplied transverse offset, with an unamplified stationary train on the other track at the entered front-axle station. It uses 1.30 times the derailed axle loads. Repeat for the adopted offset sides and stationary train positions. Local deck-slab derailment uses a separate 2.0 wheel-load factor in the reference and requires a deck model that represents local wheel transfer. [JICA derailment loading](https://openjicareport.jica.go.jp/pdf/1000023378_01.pdf#page=149)

**Moving Load → New concurrent road + rail case** sweeps a selected HL-93 pattern while holding a nominal train on one or both tracks. Specify the front-axle station to test a concurrent occupancy. These are individual load patterns without automatically applied combination factors. The global governing envelope requires the adopted train occupancy and independent position rules.

### Road braking

`BR_ROAD_POS_X` and `BR_ROAD_NEG_X` assume that lanes 1–4 and 5–8 form the two opposing carriageways. Each case applies the governing nominal BR force to its carriageway over the full modeled loaded length, with a 0.65 multiple-presence factor for four lanes and no impact amplification. Equivalent joint forces and couples retain the 1.8288 m application height above the top deck chords. Verify the assumed traffic directions, loaded length and concurrent vertical load pattern before using these cases in design combinations. [FHWA highway bridge braking provisions](https://www.fhwa.dot.gov/bridge/pubs/nhi15047.pdf#page=117)

## Professor’s template coverage

| Pages | Integrated workflow and project-dependent items |
| --- | --- |
| 7–8 | Live editor, JSON round trip, solver scope and SI units, report and export tools, and the demonstration workflow above. |
| 9–10 | Model checks, result invalidation, self-weight exclusions, nodal and member loads, deck pressure and tributary transfer. Verify the adopted gravity and traffic load inventory for the final model. |
| 11–12 | Directional wind and equivalent-static seismic input workflows, including seismic eccentricity, separate cases and factored combinations, and envelopes with governing identifiers and stations. Record the verification source in each combination after confirming the adopted factors. Code applicability and site inputs require instructor approval. The workspace includes parsed NSCP 2015 reference material whose approval status is unconfirmed. |
| 13–15 | Local member actions, force diagrams, joint and global equilibrium, reactions, nodal translations and rotations, chord-relative member bending, bridge-level shear cuts and relative joint movement. Building floor/roof drift checks are inapplicable to the arch-span model. Bridge serviceability criteria and displacement adjustments require an adopted project basis. |
| 16–17 | Benchmarks for a simply supported beam, cantilever and portal frame with independent references, near-zero tolerances and numerical checks. Reports include run identity, load calculations, results, warnings and validation evidence. Instructor approval of the tolerance basis is pending. Member capacity needs a verified design module. |
| 18–20 | Vector bridge deck plan, elevations, sections and schedules, plus architectural and structural views tied to the analytical model. Decorative elements are display geometry. The poster designer links to the model and current results. The coordinated final report, drawings and poster depend on the selected final model, approved inputs, and team details. |

The existing `Coordinated-Structural-Drawings.pdf` is a 48-sheet model-only issue. A submission issue with analysis sheets requires a current run selection in the drawing workspace.

## Historical geometry dashboard

The original geometry-only dashboard below uses a different launcher. Use the live dashboard above for analysis and submission exports.

Development build, 2026-10-25. **GEOMETRY ONLY — NOT ANALYSIS READY.**

## What it is
`bridge_dashboard.py` subclasses the existing REV03 dashboard (`rev03\rev3_dashboard_v27.py`, **unchanged**) and shows the Sydney Harbour Bridge geometry instead of the cube:
- The model is loaded read-only through `rev03_bridge_importer_dev\bridge_importer`: 319 nodes, 852 members, 11 groups, 4 support locations.
- The 3D view is the tested `bridge_viewer` canvas, embedded in the dashboard's viewport slot.
- A red banner, the cards, the status bar and the window title state **GEOMETRY ONLY — NOT ANALYSIS READY**, and that materials, sections, support restraints and loads are **not assigned or verified**.
- Coverage is shown as: conceptual arch span only (x 0–503 m); approach spans not modelled; pylons visual-only.
- Source and classification are under **Model → Model Information**.
- **Solve / Validate / View Results are disabled.** The REV03 solver, Rev. 2 model, professor solver and adapter are **never imported**, so the cube start-up file writes do not happen.

Nothing in `rev03`, its backup, the importer/viewer, the adapter or the reference data is modified.

## Launch (PowerShell)
```
cd "C:\Users\Maria Arianna\Desktop\rev03_bridge_dashboard_dev"
python bridge_dashboard.py
```
- `python bridge_dashboard.py --auto-close 10` closes the window after 10 s (used for checks).
- 3D controls: left-drag rotate; wheel or right-drag zoom; Shift + left-drag pan; R reset; N/M node/member IDs; L legend. The "Reference preview" toggle shows the source `preview_3d.png`.

## Tests
```
python -m unittest discover -s tests -v
```
8 tests:
- bridge counts
- geometry-only warnings
- no invented properties, cube text or force units
- **no solver modules imported**
- **no file writes** in protected folders (SHA-256 before/after)
- all 7 Solve/Validate/View-Results controls disabled, with information items still enabled
- viewer embedded
- selection text

## Stage 2 — UI layout (2026-10-25, UI only)
- **Layout:** opens maximized; the centre workspace gets the spare width.
- **3D viewport:** the member-group legend and help line are Qt widgets **below** the viewport (no overlap, no clipping); the viewer's in-canvas overlay is hidden. Camera framing is tightened for the wide viewport (display only).
- **Explorer:** filter box; a draggable divider between the tree and the selection panel; selection text can be copied. Selecting a member dims the rest and highlights it in magenta; selecting a node shows a marker.
- **Right side:** tabs for **Model** (the existing cards and disabled buttons), **Load Cases**, **Combinations** and **Results**. The last three are placeholders stating what is missing; no values are shown.
- **Bottom:** a **Diagnostics / Warnings** dock listing the status, unassigned sections and materials (852/852), support restraints TBD, no loads or combinations, releases not specified, coverage, units/axis basis, solver disabled, and the importer's own issues.
- **Backups** of the stage-1 files: `_backups\2026-10-25_stage1\`.

## Known limitations
- **Depends on v27 internals:** attribute and method names and label text. If v27 changes, rerun the tests.
- **Very short members** (for example the 2.15 m hangers) are highlighted but hard to see at the default zoom; there is no zoom-to-selection.
- **"Fit" and "Reset"** both return to the default camera; the bridge sits slightly low in the frame.
- **Private viewer attributes:** stage 2 uses the viewer's internal names (`_overlay`, `_camera_defaults`, `lines`, `view`) without changing the viewer files. A viewer change could break this; the tests check it.
- **Hidden REV03 viewport:** the original REV03 VisPy viewport is still created by v27's `build_ui`, but it is hidden and unused.
- **Paths** to `rev03` and the importer dev folder are fixed in `bridge_dashboard.py`.
