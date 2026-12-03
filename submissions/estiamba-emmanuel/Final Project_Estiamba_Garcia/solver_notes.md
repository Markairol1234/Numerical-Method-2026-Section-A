# gg_solver - 3D structural solver for the Golden Gate Bridge final project

Builds on your **REV4** (Excel databases, load framework, NSCP combinations) and **REV5** (3D FEASolver, UI).
Run the validation suite any time:

    python -m gg_solver.benchmarks          # 165 checks, writes validation_report.csv / .md

## The Golden Gate model (2D or 3D)
```python
from gg_solver.bridge_model import build_bridge, add_bridge_cases, to_viewer_model
m = build_bridge("2D")          # or "3D": plane frame (both planes lumped) / space frame (two planes, 2 legs, 4 portal struts,
add_bridge_cases(m, wind=dict(V=50) if m.dimension == "3D" else None)      # floor beams, lateral bracing)
r = analyze(m, 3)               # case 3 = full-length live load; cables / hangers get tension stiffening automatically
m.set_dimension("3D")           # the SOLVER also switches: 2D removes UZ/RX/RY at every node (plane frame)
viewer.set_model(to_viewer_model(m), title="Golden Gate Bridge")      # same geometry in the architectural view
```
Dead-load cases are *initial-state* cases: the deck hangs on its hangers (bending released), displacements are reported as zero,
live / wind / temperature are analysed on top of that state with the continuous deck.

### Problems found in bridge/geometry.py (confirmed by running it; `audit_core_geometry()` reports them)
1. cable nodes on the approach ramps lie BELOW the deck (down to y = -26 m): this is why the viewer's cables ran down into the water;
2. three 'Tower' members join the LEFT tower to the RIGHT tower across the 1280 m span (struts join the two LEGS of one tower);
3. cable ends are not anchored (the anchorage deck node is skipped, the cable end node is free);
4. side spans have 4 panels (86 m) instead of ~15 m hangers; 5. deck at 67 m is the navigation clearance, the roadway at the
towers is 227 - 152 = 75 m; 6. cable sag 160 m touches the deck, the real sag is 144 m; 7. two nodes coincide (duplicate node).
`from_core_model(core_model)` converts a model built with your `core.solver` (mm -> m) if you still want to use it.

## Where the Excel files go
Any of these layouts works (first match wins): `$GG_DATA`, `./data`, REV4's `units/ materials/ member_size/`
sub-folders, or all four workbooks flat in one folder:
`Units_Imperial_Metric.xlsx`, `RISA_Materials_Library_Metric.xlsx`, `RISA_Materials_Library_Imperial.xlsx`,
`aisc-shapes-database-v160-2.xlsx`.

## Quick start
```python
from gg_solver import *
from gg_solver.databases import Catalog
from gg_solver import combos as C, nscp2015 as N, examples as X

cat = Catalog("Standard Metric")                    # or "Imperial"; everything is converted to m / kN / kPa
m   = X.build_demo_building(cat)                    # or build your own Model3D
for c in N.make_wind_cases(m, N.WindInput(V=50, exposure="B")):          m.add_case(c)   # NSCP wind  (UNVERIFIED constants)
for c in N.make_seismic_cases(m, N.SeismicInput(Z=0.4, soil="SD")):      m.add_case(c)   # NSCP seismic (UNVERIFIED)
res        = C.run_cases(m)                         # every basic case solved once
C.build_combinations(m)                             # REV4 NSCP LRFD / ASD / service combinations
cres, tab  = C.run_combinations(m, res)             # superposition, explicit factors in `tab`
env        = C.envelope(cres, "Mz"); print(C.governing(env))      # governing combo / member / station
m.save("model.json"); m = Model3D.load("model.json")              # save, reopen, edit, re-analyse
```

## Units, axes, signs (declared in every report)
m, kN, kPa, kN/m3, degC.  Global Y up (gravity -Y).  Local x' i->j, local axes as REV4/REV5 (+ beta).
N tension +, Mz/My sagging +, dM/dx = V.  Iz = AISC strong axis (Ix), Iy = weak axis.

## What was missing in REV4/REV5 and is now implemented
| REV4 / REV5 item | status in gg_solver |
|---|---|
| Unit / Material / MemberSize databases (Excel) | `databases.py` - same sheets and columns, tolerant file lookup, converted to solver units |
| Single section + single material for the whole model | per-member material / section / beta angle |
| Member distributed + point loads (REV4: displayed only) | solved as consistent fixed-end forces, partial extents, global / local / projected |
| Temperature loads (REV4: displayed only) | solved (EAαΔT fixed-end forces), per member or all |
| Diaphragm (REV4: equations generated, not enforced) | enforced by master-slave elimination; verified against hand calculation |
| Self-weight lumped to nodes (REV5) | consistent member self-weight from catalogue A and unit weight |
| Releases / hinges | any local DOF, static condensation |
| Load cases, NSCP combinations (REV4 lists) | `combos.py`: same lists, W/E alternatives expanded, explicit factors, envelopes with governing combination |
| validate_load_cases | `combos.load_summary()` + `checks.check_model()` |
| REV5 self-test (PL^3/3EI) | benchmark B2 |
| NSCP 2015 | `nscp2015.py` - wind (Sec.207) and seismic (Sec.208) generators, **every constant flagged UNVERIFIED** in `CODE_REGISTER` |
| REV5 UI (ribbon, panels) | NOT yet wired to the new solver - next step |
| 2D / 3D switch | `Model3D.set_dimension('2D'|'3D')`, also in the bridge builder |

## PDF requirement coverage (status)
| PDF page | requirement | status |
|---|---|---|
| 7-8 | model editor, declared formulation, units, save/reopen/edit/re-analyse | solver side done (`FORMULATION`, JSON, 2D/3D); editor UI pending |
| 9 | supports, releases, model checks, instability / conditioning warnings, stale results | done (`checks.py`, stability report, `Result.is_stale`) |
| 10 | self-weight, SDL, live, point / line loads, units & direction | done; **tributary-area display and area-load -> member transfer pending** |
| 11 | wind and seismic procedures, site inputs, unverified items | procedures implemented for buildings; constants UNVERIFIED; bridge applicability open |
| 12 | cases vs combinations, envelopes, governing IDs | done |
| 13 | member forces, diagrams, stations, joint balance | forces / stations done; **diagram drawing pending** |
| 14-15 | displacements, drift, base shear, overturning, equilibrium | displacements, drift, reactions, global equilibrium done |
| 16 | independent validation (beam, cantilever, portal + invalid models + refinement) | done: `benchmarks.py`, 145 checks (incl. the bridge in 2D and 3D) |
| 17-20 | calculation report PDF, drawing sheets, A1 poster | pending |
| 19 | architectural / structural views | viewer exists; structural-view hookup to this model pending |

## Honest limitations
* Linear, small-displacement, Euler-Bernoulli frame analysis (no shear deformation, warping, P-Delta).  Optional geometric
  (tension-stiffening) stiffness exists for prestressed members; tension-only cable iteration is NOT implemented yet.
* A suspension bridge is strongly geometrically nonlinear.  The linear model is valid only about a declared dead-load state;
  this must be stated in the report (the PDF asks for the declared idealization and limitations).
* NSCP: the wind (ASCE 7-10 type) and seismic (UBC-97 type static force) equations and the main constants were cross-checked against
  secondary sources (course notes, IISEE summary); the PRIMARY NSCP 2015 text was not available, so every item stays `verified=False`.
* Bridge wind / seismic: NSCP covers buildings. Bridge wind uses the NSCP velocity-pressure equation with ASSUMED drag coefficients
  (all flagged); bridge seismic is not applied yet.
* Bridge section labels are placeholders from geometry.py (much smaller than the real built-up members): stresses and the 3D wind
  deflection (LARGE_DISPLACEMENT warning) are demonstration-level until real properties are entered.
* (older note) NSCP wind / seismic constants were entered from knowledge of ASCE 7-10 / UBC-97-type procedures, not from your instructor's
  NSCP 2015 copy.  Check them item by item (`nscp2015.register_table()`), then set `verified=True`.
* AISC metric tables are rounded to 3 significant figures; the imperial block converted with the workbook factors is more
  precise (B14 compares both).
