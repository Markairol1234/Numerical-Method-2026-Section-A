# Solver validation report

Reference values are closed-form (independent of the solver). Tolerances are proposed and need instructor approval.

| Benchmark | Quantity | Computed | Reference | Abs err | Rel err | Result |
|---|---|---|---|---|---|---|
| B1 SS beam UDL (1 el) | reaction RA [kN] | 36 | 36 | 0.00e+00 | 0.0e+00 | PASS |
| B1 SS beam UDL (1 el) | reaction RB [kN] | 36 | 36 | 0.00e+00 | 0.0e+00 | PASS |
| B1 SS beam UDL (1 el) | max moment [kN*m] | 54 | 54 | 0.00e+00 | 0.0e+00 | PASS |
| B1 SS beam UDL (1 el) | mid-span deflection [m] | -0.010125 | -0.010125 | 5.20e-18 | 5.1e-16 | PASS |
| B1 SS beam UDL (1 el) | end rotation rz(A) [rad] | -0.0054 | -0.0054 | 2.60e-18 | 4.8e-16 | PASS |
| B1 SS beam UDL (1 el) | global equilibrium (rel) | 0 | 0 | 0.00e+00 | nan | PASS |
| B1 SS beam UDL (4 el) | reaction RA [kN] | 36 | 36 | 1.14e-13 | 3.2e-15 | PASS |
| B1 SS beam UDL (4 el) | reaction RB [kN] | 36 | 36 | 0.00e+00 | 0.0e+00 | PASS |
| B1 SS beam UDL (4 el) | max moment [kN*m] | 54 | 54 | 2.27e-13 | 4.2e-15 | PASS |
| B1 SS beam UDL (4 el) | mid-span deflection [m] | -0.010125 | -0.010125 | 3.99e-17 | 3.9e-15 | PASS |
| B1 SS beam UDL (4 el) | end rotation rz(A) [rad] | -0.0054 | -0.0054 | 2.26e-17 | 4.2e-15 | PASS |
| B1 SS beam UDL (4 el) | global equilibrium (rel) | 1.57898e-15 | 0 | 1.58e-15 | nan | PASS |
| B2 cantilever | tip deflection uy [m] (P + w) | -0.0186667 | -0.0186667 | 3.47e-18 | 1.9e-16 | PASS |
| B2 cantilever | tip rotation rz [rad] | -0.00666667 | -0.00666667 | 8.67e-19 | 1.3e-16 | PASS |
| B2 cantilever | tip deflection uz [m] (P/2, weak=strong) | -0.00533333 | -0.00533333 | 0.00e+00 | 0.0e+00 | PASS |
| B2 cantilever | tip twist rx [rad] | 0.00156 | 0.00156 | 0.00e+00 | 0.0e+00 | PASS |
| B2 cantilever | reaction Ry [kN] | 30 | 30 | 7.11e-15 | 2.4e-16 | PASS |
| B2 cantilever | reaction Mz [kN*m] | 80 | 80 | 0.00e+00 | 0.0e+00 | PASS |
| B2 cantilever | reaction My [kN*m] | -20 | -20 | 0.00e+00 | 0.0e+00 | PASS |
| B2 cantilever | max sagging moment at root, Mz [kN*m] | -80 | -80 | 0.00e+00 | 0.0e+00 | PASS |
| B2 REV5 self-test | PL^3/3EI | 0.00106667 | 0.00106667 | 0.00e+00 | 0.0e+00 | PASS |
| B3 portal frame (slope-deflection) | sway at beam level [m] | 0.00355556 | 0.00355556 | 2.21e-10 | 6.2e-08 | PASS |
| B3 portal frame (slope-deflection) | joint rotation rz [rad] | -0.000444445 | -0.000444444 | 6.89e-11 | 1.6e-07 | PASS |
| B3 portal frame (slope-deflection) | base moment |Mz| at node 1 [kN*m] | 22.2222 | 22.2222 | 9.66e-07 | 4.3e-08 | PASS |
| B3 portal frame (slope-deflection) | base shear each column [kN] | 10 | 10 | 3.11e-07 | 3.1e-08 | PASS |
| B3 portal frame (slope-deflection) | overturning moment balance (rel) | 1.36412e-10 | 0 | 1.36e-10 | nan | PASS |
| B4 two-bar truss | bar force N [kN] (compression) | -31.25 | -31.25 | 7.11e-15 | 2.3e-16 | PASS |
| B4 two-bar truss | apex vertical displacement [m] | -9.76563e-05 | -9.76562e-05 | 2.71e-20 | 2.8e-16 | PASS |
| B4 two-bar truss | bar moments are zero | 6.93889e-17 | 0 | 6.94e-17 | nan | PASS |
| B4 two-bar truss | reaction Ry each support [kN] | 25 | 25 | 7.11e-15 | 2.8e-16 | PASS |
| B5 propped cantilever (moment release) | prop reaction RB [kN] | 22.5 | 22.5 | 0.00e+00 | 0.0e+00 | PASS |
| B5 propped cantilever (moment release) | fixed reaction RA [kN] | 37.5 | 37.5 | 7.11e-15 | 1.9e-16 | PASS |
| B5 propped cantilever (moment release) | fixed-end moment MA [kN*m] | 45 | 45 | 1.42e-14 | 3.2e-16 | PASS |
| B5 propped cantilever (moment release) | moment at released end [kN*m] | 0 | 0 | 0.00e+00 | nan | PASS |
| B5 propped cantilever (moment release) | max span moment [kN*m] | 25.3125 | 25.3125 | 1.42e-14 | 5.6e-16 | PASS |
| B6 temperature (both ends fixed) | axial force N [kN] | -960 | -960 | 0.00e+00 | 0.0e+00 | PASS |
| B6 temperature (cantilever) | free expansion ux [m] | 0.0024 | 0.0024 | 4.34e-19 | 1.8e-16 | PASS |
| B6 temperature (cantilever) | axial force [kN] | -1.13687e-13 | 0 | 1.14e-13 | nan | PASS |
| B7 rigid diaphragm | floor translation ux [m] | 0.0106667 | 0.0106667 | 0.00e+00 | 0.0e+00 | PASS |
| B7 rigid diaphragm | corner 11 ux equals master | 0.0106667 | 0.0106667 | 0.00e+00 | 0.0e+00 | PASS |
| B7 rigid diaphragm | corner 12 ux equals master | 0.0106667 | 0.0106667 | 0.00e+00 | 0.0e+00 | PASS |
| B7 rigid diaphragm | corner 13 ux equals master | 0.0106667 | 0.0106667 | 0.00e+00 | 0.0e+00 | PASS |
| B7 rigid diaphragm | corner 14 ux equals master | 0.0106667 | 0.0106667 | 0.00e+00 | 0.0e+00 | PASS |
| B7 rigid diaphragm | floor rotation ry = 0 (load through centre) | 0 | 0 | 0.00e+00 | nan | PASS |
| B7 rigid diaphragm | floor twist ry under torque [rad] | 0.000797954 | 0.000797954 | 7.59e-19 | 9.5e-16 | PASS |
| B7 rigid diaphragm | corner uz = -ry*dx (rigid rotation) | -0.00239386 | -0.00239386 | 0.00e+00 | 0.0e+00 | PASS |
| B7 rigid diaphragm | base shear sum = H | -40 | -40 | 0.00e+00 | 0.0e+00 | PASS |
| B8 refinement (3 elements) | deflection under load [m] | 0.00533333 | 0.00533333 | 1.73e-18 | 3.3e-16 | PASS |
| B8 refinement (6 elements) | deflection under load [m] | 0.00533333 | 0.00533333 | 2.43e-17 | 4.6e-15 | PASS |
| B8 refinement (12 elements) | deflection under load [m] | 0.00533333 | 0.00533333 | 7.27e-16 | 1.4e-13 | PASS |
| B8 member point load | deflection under load via particular solution [m] | 0.00533333 | 0.00533333 | 0.00e+00 | 0.0e+00 | PASS |
| B8 member point load | max moment [kN*m] | 40 | 40 | 0.00e+00 | 0.0e+00 | PASS |
| B9 taut string | without geometric stiffness the string is detected as a mechanism | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B9 taut string (geometric stiffness) | mid deflection = P*L/(4H) [m] | 0.05 | 0.05 | 0.00e+00 | 0.0e+00 | PASS |
| B9 taut string (geometric stiffness) | transverse end force of each half = P/2 [kN] | 2.5 | 2.5 | 8.88e-16 | 3.6e-16 | PASS |
| B9 taut string (geometric stiffness) | total string tension ~ H (=N0 + dN) [kN] | 500 | 500 | 0.00e+00 | 0.0e+00 | PASS |
| B10 general space frame (all load types, releases, beta) | force equilibrium residual (rel) | 3.36373e-15 | 0 | 3.36e-15 | nan | PASS |
| B10 general space frame (all load types, releases, beta) | moment equilibrium residual (rel, about (1,2,3)) | 2.14269e-15 | 0 | 2.14e-15 | nan | PASS |
| B10 general space frame (all load types, releases, beta) | residual at free DOFs [kN] | 4.51195e-13 | 0 | 4.51e-13 | nan | PASS |
| B10 general space frame (all load types, releases, beta) | released end moment (member 9, i-end My) | -1.05471e-15 | 0 | 1.05e-15 | nan | PASS |
| B10 general space frame (all load types, releases, beta) | self-weight resultant [kN] | 75.4684 | 75.4684 | 0.00e+00 | 0.0e+00 | PASS |
| B11 global vs local member loads | tip displacement uy equal | -0.0175157 | -0.0175157 | 0.00e+00 | 0.0e+00 | PASS |
| B11 global vs local member loads | tip displacement ux equal | 0.013104 | 0.013104 | 0.00e+00 | 0.0e+00 | PASS |
| B11 global vs local member loads | root moment equal | 70 | 70 | 0.00e+00 | 0.0e+00 | PASS |
| B11 projected load | vertical reaction = w * horizontal projection [kN] | 28 | 28 | 1.03e-13 | 3.7e-15 | PASS |
| B12 superposition | max |u| differs from direct solve | 6.93889e-18 | 0 | 6.94e-18 | nan | PASS |
| B12 superposition | moments differ from direct solve | 1.56319e-13 | 0 | 1.56e-13 | nan | PASS |
| B12 stale-result detection | result is fresh after analysis | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B12 stale-result detection | result is STALE after a model change | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B13 invalid models | no supports | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B13 invalid models | only 3 restraints (rigid-body motion) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B13 invalid models | zero-length member / duplicate node | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B13 invalid models | invalid material (E<0) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B13 invalid models | point load outside the member | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B13 invalid models | hinged chain = mechanism (instability) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B13 invalid models | disconnected node is reported as a warning | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B14 databases | Excel databases located and loaded | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B14 units | in -> mm (workbook) | 25.4 | 25.4 | 0.00e+00 | 0.0e+00 | PASS |
| B14 units | lbf -> N (workbook) | 4.44822 | 4.44822 | 0.00e+00 | 0.0e+00 | PASS |
| B14 units | kip -> kN (workbook) | 4.44822 | 4.44822 | 0.00e+00 | 0.0e+00 | PASS |
| B14 units | ksi -> MPa (workbook) | 6.89476 | 6.89476 | 8.88e-16 | 1.3e-16 | PASS |
| B14 units | kip/ft -> kN/m (workbook) | 14.5939 | 14.5939 | 0.00e+00 | 0.0e+00 | PASS |
| B14 units | psf -> kPa (workbook) | 0.0478803 | 0.0478803 | 0.00e+00 | 0.0e+00 | PASS |
| B14 units | k/ft3 -> kN/m3 (workbook) | 157.087 | 157.087 | 0.00e+00 | 0.0e+00 | PASS |
| B14 units | kip*ft -> kN*m (workbook) | 1.35582 | 1.35582 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W44X408 | A metric block vs imperial block [m2] | 0.0774192 | 0.0774192 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W44X408 | Ix metric vs imperial [m4] | 0.0161082 | 0.0161082 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W44X408 | Iy metric vs imperial [m4] | 0.000632672 | 0.000632672 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W14X90 | A metric block vs imperial block [m2] | 0.0170967 | 0.0170967 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W14X90 | Ix metric vs imperial [m4] | 0.000415815 | 0.000415815 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W14X90 | Iy metric vs imperial [m4] | 0.000150676 | 0.000150676 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W12X26 | A metric block vs imperial block [m2] | 0.00493547 | 0.00493547 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W12X26 | Ix metric vs imperial [m4] | 8.49112e-05 | 8.49112e-05 | 0.00e+00 | 0.0e+00 | PASS |
| B14 AISC W12X26 | Iy metric vs imperial [m4] | 7.2008e-06 | 7.2008e-06 | 0.00e+00 | 0.0e+00 | PASS |
| B14 material A992 | E metric vs imperial [kPa] | 1.99948e+08 | 1.99948e+08 | 3.85e+01 | 1.9e-07 | PASS |
| B14 material A992 | G = E/2(1+nu) | 7.6904e+07 | 7.69031e+07 | 9.23e+02 | 1.2e-05 | PASS |
| B14 material A992 | unit weight metric vs imperial | 76.97 | 76.9729 | 2.86e-03 | 3.7e-05 | PASS |
| B14 material A36 Gr.36 | E metric vs imperial [kPa] | 1.99948e+08 | 1.99948e+08 | 3.85e+01 | 1.9e-07 | PASS |
| B14 material A36 Gr.36 | G = E/2(1+nu) | 7.6904e+07 | 7.69031e+07 | 9.23e+02 | 1.2e-05 | PASS |
| B14 material A36 Gr.36 | unit weight metric vs imperial | 76.97 | 76.9729 | 2.86e-03 | 3.7e-05 | PASS |
| B14 AISC W44X408 | A*gamma(steel) ~ catalogue weight per length [kN/m] | 5.95896 | 5.95431 | 4.64e-03 | 7.8e-04 | PASS |
| B15 NSCP wind (formula check, constants UNVERIFIED) | Kz at z=20 m, exposure C | 1.15819 | 1.15819 | 0.00e+00 | 0.0e+00 | PASS |
| B15 NSCP wind (formula check, constants UNVERIFIED) | qz at 20 m [kPa] | 1.50869 | 1.50869 | 0.00e+00 | 0.0e+00 | PASS |
| B15 NSCP wind (formula check, constants UNVERIFIED) | Kz below 4.572 m equals Kz(4.572 m) | 0.57472 | 0.57472 | 0.00e+00 | 0.0e+00 | PASS |
| B15 NSCP wind (formula check, constants UNVERIFIED) | top-level wind force [kN] | 21.1267 | 21.1267 | 1.07e-14 | 5.0e-16 | PASS |
| B15 NSCP wind (formula check, constants UNVERIFIED) | base shear = sum of level forces | 96.2343 | 96.2343 | 0.00e+00 | 0.0e+00 | PASS |
| B15 NSCP seismic (formula check, constants UNVERIFIED) | period T = Ct*hn^0.75 [s] | 0.549965 | 0.549965 | 0.00e+00 | 0.0e+00 | PASS |
| B15 NSCP seismic (formula check, constants UNVERIFIED) | design base shear V [kN] | 262.95 | 262.95 | 0.00e+00 | 0.0e+00 | PASS |
| B15 NSCP seismic (formula check, constants UNVERIFIED) | sum of story forces = V | 262.95 | 262.95 | 0.00e+00 | 0.0e+00 | PASS |
| B15 NSCP seismic (formula check, constants UNVERIFIED) | top story shear = top force | 128.374 | 128.374 | 0.00e+00 | 0.0e+00 | PASS |
| B15 NSCP seismic (formula check, constants UNVERIFIED) | seismic weight W = self-weight + dead member loads [kN] | 2031.89 | 2031.89 | 2.27e-13 | 1.1e-16 | PASS |
| B15 building analysis | wind +X: sum of base reactions Rx = -base shear [kN] | -96.2343 | -96.2343 | 4.12e-13 | 4.3e-15 | PASS |
| B15 building analysis | wind +X: no floor rotation (symmetry) | 6.08155e-19 | 0 | 6.08e-19 | nan | PASS |
| B15 building analysis | wind +X: top-level displacement = sum of inter-story | 0.00850102 | 0.00850102 | 0.00e+00 | 0.0e+00 | PASS |
| B15 building analysis | every case solved with zero warnings | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B15 building analysis | max equilibrium residual over all cases (rel) | 4.1505e-15 | 0 | 4.15e-15 | nan | PASS |
| B15 building analysis | combinations were generated with explicit factors | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B15 building analysis | all combinations flagged UNVERIFIED until checked | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B15 building analysis | envelope governing |Mz| equals brute force [kN*m] | 150.537 | 150.537 | 0.00e+00 | 0.0e+00 | PASS |
| B15 building analysis | save -> reopen -> reanalyse gives identical displacements | 0 | 0 | 0.00e+00 | nan | PASS |
| B15 building analysis | results are marked stale after a model change | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 2D | model checks: no errors | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 2D | SDL: sum of vertical reactions = w*length [kN] | 334220 | 334220 | 5.82e-10 | 1.7e-15 | PASS |
| B16 bridge 2D | SDL: interior hanger force = w*panel [kN] | 2590.48 | 2590.48 | 9.41e-11 | 3.6e-14 | PASS |
| B16 bridge 2D | SDL: panel moment = w*dx^2/8 [kN*m] | 4934.24 | 4934.24 | 7.48e-09 | 1.5e-12 | PASS |
| B16 bridge 2D | dead-load state: displacements are zero | 0 | 0 | 0.00e+00 | nan | PASS |
| B16 bridge 2D | SDL: left/right tower-base reactions Ry [kN] | 236909 | 236545 | 3.64e+02 | 1.5e-03 | PASS |
| B16 bridge 2D | live: equilibrium residual (force, rel) | 8.8011e-14 | 0 | 8.80e-14 | nan | PASS |
| B16 bridge 2D | stiffness well conditioned (scaled cond < 1e9) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 2D | viewer model: tower top y [mm] | 227000 | 227000 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 2D | viewer model passes the geometry audit that geometry.py fails | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 2D | save -> reopen -> reanalyse (links, N0, dead-state flags kept) | 0 | 0 | 0.00e+00 | nan | PASS |
| B16 bridge 3D | model checks: no errors | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 3D | SDL: sum of vertical reactions = w*length [kN] | 334220 | 334220 | 1.41e-08 | 4.2e-14 | PASS |
| B16 bridge 3D | SDL: interior hanger force = w*panel [kN] | 1295.24 | 1295.24 | 1.64e-08 | 1.3e-11 | PASS |
| B16 bridge 3D | SDL: panel moment = w*dx^2/8 [kN*m] | 2467.12 | 2467.12 | 2.54e-08 | 1.0e-11 | PASS |
| B16 bridge 3D | dead-load state: displacements are zero | 0 | 0 | 0.00e+00 | nan | PASS |
| B16 bridge 3D | SDL: left/right tower-base reactions Ry [kN] | 118455 | 118272 | 1.82e+02 | 1.5e-03 | PASS |
| B16 bridge 3D | live: equilibrium residual (force, rel) | 1.01888e-13 | 0 | 1.02e-13 | nan | PASS |
| B16 bridge 3D | stiffness well conditioned (scaled cond < 1e9) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 3D | viewer model: tower top y [mm] | 227000 | 227000 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 3D | viewer model passes the geometry audit that geometry.py fails | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 3D | wind: LARGE_DISPLACEMENT warning is issued exactly when max |u| > 1% of the model size | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 3D | wind is transverse: deck moves in z, not in y | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B16 bridge 2D vs 3D | mid-span deflection under full live load: 3D vs 2D [m] | -1.51394 | -1.51411 | 1.73e-04 | 1.1e-04 | PASS |
| B17 AISC check HSS28x0.750 (instructor's printed example) | Ag [mm2] | 38580.6 | 38581 | 4.32e-01 | 1.1e-05 | PASS |
| B17 AISC check HSS28x0.750 (instructor's printed example) | Fe [MPa] | 218.921 | 218.9 | 2.13e-02 | 9.7e-05 | PASS |
| B17 AISC check HSS28x0.750 (instructor's printed example) | Fcr [MPa] | 178.386 | 178.4 | 1.44e-02 | 8.1e-05 | PASS |
| B17 AISC check HSS28x0.750 (instructor's printed example) | Pc = phi Pn [kN] | 6193.99 | 6193.81 | 1.85e-01 | 3.0e-05 | PASS |
| B17 AISC check HSS28x0.750 (instructor's printed example) | Mc = phi Mn [kN m] (F8 compact) | 2645.86 | 2645.86 | 3.53e-04 | 1.3e-07 | PASS |
| B17 AISC check HSS28x0.750 (instructor's printed example) | Vc = phi Vn [kN] (G5) | 3593.78 | 3593.78 | 9.08e-05 | 2.5e-08 | PASS |
| B17 AISC check HSS28x0.750 (instructor's printed example) | Tc = phi Tn [kN m] (H3) | 2430.12 | 2430.12 | 3.78e-04 | 1.6e-07 | PASS |
| B17 AISC check HSS28x0.750 (instructor's printed example) | interaction unity (axial 2000 kN + 300 kN m) vs H1-1a/b by hand | 0.42368 | 0.42368 | 1.11e-16 | 2.6e-16 | PASS |
| B18 project, exports and reports (2D bridge) | all members code-checked or explicitly 'not checked' (no silent skips) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | design unity of supported members is finite | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | flat-file round trip: max |du| between original and re-imported model [m] | 0 | 0 | 0.00e+00 | nan | PASS |
| B18 project, exports and reports (2D bridge) | JSON round trip: max |du| | 0 | 0 | 0.00e+00 | nan | PASS |
| B18 project, exports and reports (2D bridge) | session reload keeps results and they are not stale | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | editing the model marks reloaded results stale | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | DXF contains one LINE per member | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | drawing-set PDF is a well-formed 6-sheet file | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | results workbook has Displacements, Reactions, MemberForces, CodeCheck sheets | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | CSV export writes one file per result table | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | member report contains code-check table, derivation steps and 8 diagrams | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B18 project, exports and reports (2D bridge) | calculation report states assumptions, load cases, combinations and unverified-code warning | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B19 analytical beams / truss / frame | SS beam UDL: reaction wL/2 [kN] | 30 | 30 | 3.55e-15 | 1.2e-16 | PASS |
| B19 analytical beams / truss / frame | SS beam UDL: Mmax = wL^2/8 [kN m] (diagram at midspan) | 45 | 45 | 1.42e-14 | 3.2e-16 | PASS |
| B19 analytical beams / truss / frame | SS beam UDL: Vmax = wL/2 [kN] (diagram at x=0) | 30 | 30 | 3.55e-15 | 1.2e-16 | PASS |
| B19 analytical beams / truss / frame | SS beam UDL: deflection 5wL^4/(384EI) [m] (diagram at midspan) | 0.00105469 | 0.00105469 | 4.34e-19 | 4.1e-16 | PASS |
| B19 analytical beams / truss / frame | cantilever point load: tip deflection PL^3/(3EI) [m] | 0.01125 | 0.01125 | 5.20e-18 | 4.6e-16 | PASS |
| B19 analytical beams / truss / frame | cantilever point load: fixed-end moment PL [kN m] | 150 | 150 | 5.68e-14 | 3.8e-16 | PASS |
| B19 analytical beams / truss / frame | cantilever point load: tip rotation PL^2/(2EI) [rad] | 0.0028125 | 0.0028125 | 2.60e-18 | 9.3e-16 | PASS |
| B19 analytical beams / truss / frame | cantilever UDL: tip deflection wL^4/(8EI) [m] | 0.010125 | 0.010125 | 0.00e+00 | 0.0e+00 | PASS |
| B19 analytical beams / truss / frame | cantilever UDL: fixed-end moment wL^2/2 [kN m] | 180 | 180 | 1.42e-13 | 7.9e-16 | PASS |
| B19 analytical beams / truss / frame | cantilever UDL: fixed-end shear wL [kN] | 60 | 60 | 2.84e-14 | 4.7e-16 | PASS |
| B19 analytical beams / truss / frame | truss: reaction P/2 [kN] | 5 | 5 | 0.00e+00 | 0.0e+00 | PASS |
| B19 analytical beams / truss / frame | truss: inclined bar force -(P/2)/sin(theta) [kN] (compression) | -8.33333 | -8.33333 | 0.00e+00 | 0.0e+00 | PASS |
| B19 analytical beams / truss / frame | truss: chord force +(P/2)/tan(theta) [kN] (tension) | 6.66667 | 6.66667 | 8.88e-16 | 1.3e-16 | PASS |
| B19 analytical beams / truss / frame | L-frame: vertical tip deflection (unit-load method) [m] | 0.00705625 | 0.00705625 | 1.01e-16 | 1.4e-14 | PASS |
| B19 analytical beams / truss / frame | L-frame: horizontal tip displacement P Lb h^2/(2EI) [m] | 0.00375 | 0.00375 | 1.16e-16 | 3.1e-14 | PASS |
| B20 unit systems | 1 kip = 4.4482216152605 kN | 4.44822 | 4.44822 | 0.00e+00 | 0.0e+00 | PASS |
| B20 unit systems | 1 ft = 0.3048 m | 0.3048 | 0.3048 | 5.55e-17 | 1.8e-16 | PASS |
| B20 unit systems | 1 in = 25.4 mm (small length) [m] | 0.0254 | 0.0254 | 0.00e+00 | 0.0e+00 | PASS |
| B20 unit systems | 1 kip*ft = 1.3558179483 kN m | 1.35582 | 1.35582 | 2.22e-16 | 1.6e-16 | PASS |
| B20 unit systems | 1 ksi = 6894.757293 kPa | 6894.76 | 6894.76 | 3.62e-10 | 5.3e-14 | PASS |
| B20 unit systems | 1 kip/ft = 14.5939029 kN/m | 14.5939 | 14.5939 | 6.37e-12 | 4.4e-13 | PASS |
| B20 unit systems | 345 MPa displayed in ksi | 50.038 | 50.0382 | 1.80e-04 | 3.6e-06 | PASS |
| B20 unit systems | round trip display -> solver for every preset and quantity (max rel. error) | 1.45519e-16 | 0 | 1.46e-16 | nan | PASS |
| B20 unit systems | reactions table in kip converted back to kN equals the metric table (max rel. error) | 0 | 0 | 0.00e+00 | nan | PASS |
| B20 unit systems | switching units does not mark the solved model stale or change it | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B21 load cases and combinations | W cases act as ALTERNATIVES: 1 + 2 + 1 = 4 combinations | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B21 load cases and combinations | 1.2D+1.6L: UY tip equals 1.2*D + 1.6*L of the separate cases | -0.0162711 | -0.0162711 | 0.00e+00 | 0.0e+00 | PASS |
| B21 load cases and combinations | 1.2D+1.6L: fixed-end Mz equals 1.2*D + 1.6*L of the separate cases | 225.264 | 225.264 | 0.00e+00 | 0.0e+00 | PASS |
| B21 load cases and combinations | user combination 0.5*case2 + 2.0*case3: UX tip | 2.4e-05 | 2.4e-05 | 0.00e+00 | 0.0e+00 | PASS |
| B21 load cases and combinations | dead case: fixed-end reaction = self-weight gamma*A*L [kN] | 9.24 | 9.24 | 1.78e-15 | 1.9e-16 | PASS |
| B21 load cases and combinations | disabled case is neither solved nor used (and does not crash combinations that name it) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B21 load cases and combinations | code combinations carry the UNVERIFIED flag | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B22 member load equivalent nodal forces | UDL: end shear wL/2 | 36 | 36 | 0.00e+00 | 0.0e+00 | PASS |
| B22 member load equivalent nodal forces | UDL: end moments wL^2/12 | 36 | 36 | 1.42e-14 | 3.9e-16 | PASS |
| B22 member load equivalent nodal forces | triangular 0 -> w: left shear 3wL/20 | 10.8 | 10.8 | 5.33e-15 | 4.9e-16 | PASS |
| B22 member load equivalent nodal forces | triangular 0 -> w: right shear 7wL/20 | 25.2 | 25.2 | 3.55e-15 | 1.4e-16 | PASS |
| B22 member load equivalent nodal forces | triangular 0 -> w: left moment wL^2/30 | 14.4 | 14.4 | 7.11e-15 | 4.9e-16 | PASS |
| B22 member load equivalent nodal forces | triangular 0 -> w: right moment wL^2/20 | 21.6 | 21.6 | 1.07e-14 | 4.9e-16 | PASS |
| B22 member load equivalent nodal forces | point load: left shear P b^2 (3a+b)/L^3 | 22.2222 | 22.2222 | 0.00e+00 | 0.0e+00 | PASS |
| B22 member load equivalent nodal forces | point load: left moment P a b^2/L^2 | 26.6667 | 26.6667 | 0.00e+00 | 0.0e+00 | PASS |
| B22 member load equivalent nodal forces | axial point load: left reaction P b/L | 26.6667 | 26.6667 | 0.00e+00 | 0.0e+00 | PASS |
| B22 member load equivalent nodal forces | axial uniform load qx: end forces qL/2 | 9 | 9 | 0.00e+00 | 0.0e+00 | PASS |
| B22 member load equivalent nodal forces | partial trapezoid 3 -> 9 on 25%-75%: total vertical force = area | 18 | 18 | 0.00e+00 | 0.0e+00 | PASS |
| B22 member load equivalent nodal forces | triangular on SS beam: R_left = wL/6 | 12 | 12 | 5.33e-15 | 4.4e-16 | PASS |
| B22 member load equivalent nodal forces | triangular on SS beam: M(x) = wLx/6 - w x^3/(6L), max error [kN m] | 3.55271e-14 | 0 | 3.55e-14 | nan | PASS |
| B22 member load equivalent nodal forces | triangular on SS beam: deflection w x (7L^4 - 10L^2x^2 + 3x^4)/(360 E I L), max error [m] | 3.25261e-19 | 0 | 3.25e-19 | nan | PASS |
| B22 member load equivalent nodal forces | cantilever trapezoid: fixed-end moment L^2 (w1 + 2 w2)/6 | 108 | 108 | 0.00e+00 | 0.0e+00 | PASS |
| B22 member load equivalent nodal forces | cantilever trapezoid: tip deflection | 0.00567 | 0.00567 | 8.67e-19 | 1.5e-16 | PASS |
| B23 reports and diagrams | member report contains loads, end forces, extreme values, equilibrium check and 8 diagrams | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B23 reports and diagrams | diagram label shows Mmax = wL^2/8 = 45.0 at x = 3.00 m | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B23 reports and diagrams | equilibrium check passes for every end-force component | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B23 reports and diagrams | imperial report: Mmax = 33.2 kip*ft at x = 9.84 ft | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B23 reports and diagrams | imperial report contains no metric unit text | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B23 reports and diagrams | envelope report works for the same member | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B23 reports and diagrams | node report lists displacements and support data | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B23 reports and diagrams | reports before any solve say so instead of failing | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B24 robustness and load editing | mechanism (double hinge) is detected and raised as ModelError | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B24 robustness and load editing | model without supports raises ModelError (no result is produced) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B24 robustness and load editing | load typed through the GUI helper reproduces PL^3/(3EI) | 0.01125 | 0.01125 | 5.20e-18 | 4.6e-16 | PASS |
| B24 robustness and load editing | editing a load marks results stale | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B24 robustness and load editing | edited load: tip deflection doubles | 0.0225 | 0.0225 | 1.04e-17 | 4.6e-16 | PASS |
| B24 robustness and load editing | deleted load: tip deflection is zero | 0 | 0 | 0.00e+00 | nan | PASS |
| B24 robustness and load editing | failed solve raises, keeps the previous results and the entered loads | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B24 robustness and load editing | invalid input rejected: unknown node | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B24 robustness and load editing | invalid input rejected: non-numeric value | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B24 robustness and load editing | invalid input rejected: bad member extent | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B24 robustness and load editing | diagnostics.safe swallows slot exceptions and writes a traceback to the log | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B25 source integrity | no undefined names in any source file (gg_solver, ui, bridge, tests, main.py) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B25 source integrity | PyQt6 is not installed here: UI modules were checked statically only (run main.py --guitest where PyQt6 is installed) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | tip-mass cantilever: bending frequency (1/2pi) sqrt(3EI/(m L^3)) [Hz] | 2.20532 | 2.20532 | 3.38e-14 | 1.5e-14 | PASS |
| B26 modal analysis and response spectrum | tip-mass cantilever: axial frequency (1/2pi) sqrt(EA/(m L)) [Hz] | 31.831 | 31.831 | 7.11e-15 | 2.2e-16 | PASS |
| B26 modal analysis and response spectrum | participation factor of the bending mode = sqrt(m) | 4.47214 | 4.47214 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | effective mass ratio of the bending mode (Y) = 1 | 1 | 1 | 2.22e-16 | 2.2e-16 | PASS |
| B26 modal analysis and response spectrum | 2-storey shear frame: first frequency [rad/s] | 27.639 | 27.6393 | 2.82e-04 | 1.0e-05 | PASS |
| B26 modal analysis and response spectrum | 2-storey shear frame: second frequency [rad/s] | 72.3605 | 72.3607 | 2.28e-04 | 3.2e-06 | PASS |
| B26 modal analysis and response spectrum | 2-storey shear frame: mode-shape ratio u2/u1 of mode 1 = (1+sqrt5)/2 | 1.61805 | 1.61803 | 1.39e-05 | 8.6e-06 | PASS |
| B26 modal analysis and response spectrum | all modes of the frame: sum of effective masses X = total mass | 60 | 60 | 3.55e-14 | 5.9e-16 | PASS |
| B26 modal analysis and response spectrum | all modes of the frame: sum of effective masses Y = total mass | 60 | 60 | 3.55e-14 | 5.9e-16 | PASS |
| B26 modal analysis and response spectrum | spectrum: Sa/g(0) = Ca | 0.44 | 0.44 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | spectrum: Sa/g(T0) = 2.5 Ca | 1.1 | 1.1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | spectrum: Sa/g(Ts) = 2.5 Ca = Cv/Ts | 1.1 | 1.1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | spectrum: Sa/g(3 s) = Cv/T | 0.213333 | 0.213333 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | CQC: rho_ii = 1 | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | CQC: rho for equal frequencies = 1 | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | CQC: rho(beta = 2, 5% damping) = 8 z^2 (1+b) b^1.5 / ((1-b^2)^2 + 4 z^2 b (1+b)^2) = 0.0184865 (hand calculation) | 0.0184865 | 0.0184865 | 4.82e-08 | 2.6e-06 | PASS |
| B26 modal analysis and response spectrum | CQC: rho is symmetric for equal damping | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | RSA of the SDOF: modal base shear = m Sa g [kN] | 215.746 | 215.746 | 2.84e-14 | 1.3e-16 | PASS |
| B26 modal analysis and response spectrum | RSA: sum of support reactions of the unit mode x amplitude = base shear [kN] | 215.746 | 215.746 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | RSA: CQC base shear of two modes (Y direction: only the bending mode participates) | 215.746 | 215.746 | 2.84e-14 | 1.3e-16 | PASS |
| B26 modal analysis and response spectrum | RSA: tip displacement = Sa g / w^2 [m] | 0.0561839 | 0.0561839 | 6.94e-18 | 1.2e-16 | PASS |
| B26 modal analysis and response spectrum | RSA: '-' case is the exact negative of the '+' case (tip uy) | -0.0561839 | -0.0561839 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | RSA: minimum base shear scales the direction UP to the target [kN] | 431.493 | 431.493 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | bridge 2D: sparse shift-invert eigen-solver agrees with the dense path (max rel. frequency difference) | 1.93428e-11 | 0 | 1.93e-11 | nan | PASS |
| B26 modal analysis and response spectrum | bridge 2D: sum of support reactions = w^2 Gamma, all modes, X and Y (max rel. difference) | 4.46959e-10 | 0 | 4.47e-10 | nan | PASS |
| B26 modal analysis and response spectrum | bridge 2D: frequencies positive and ascending, cumulative mass ratios between 0 and 1 | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | response-spectrum cases RSX/RSY (+ and -) were created and solved by Solve | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | E combinations contain the response-spectrum alternatives (+ and -) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | combination with RSX(+) and RSX(-) differ only in the sign of the spectrum part | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | code check runs on the combinations that contain response-spectrum results | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B26 modal analysis and response spectrum | mechanism (double hinge) is refused by the modal analysis with ModelError | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | the Excel database lists its materials (41 expected in RISA_Materials_Library) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | database rows without an elastic modulus are listed but refused with a clear message (no crash) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | every usable database material converts to solver units with positive E, G, nu; unit weight is 0 only where the row has no density | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | metric and imperial workbooks agree for every material except the row(s) listed (DATA finding: imperial 'SS1' holds metric-sized numbers; the app reads the metric workbook) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | assigning a material marks the results stale | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | A36 -> 3003-H14: tip deflection ratio = E(A36)/E(new) | 2.87129 | 2.87129 | 6.00e-14 | 2.1e-14 | PASS |
| B27 materials from the Excel database | the old material was removed from the model and the member records the new one | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | dead case: vertical reaction = unit weight (Excel) x A x L [kN] | 2.78814 | 2.78814 | 3.73e-14 | 1.3e-14 | PASS |
| B27 materials from the Excel database | tension member: unity(A36)/unity(A572 Gr.50) = min(0.9Fy, 0.75Fu)(A572)/min(0.9Fy, 0.75Fu)(A36), database values | 1.34267 | 1.34267 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | concrete member: analysed, but no AISC 360 code check (explicit note) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | member report shows the selected material, its category and database source | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | multi-member and whole-group assignment | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | the bridge analysis changes when the tower material changes | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B27 materials from the Excel database | units: the material panel/report converts E to ksi (metric/imperial setting respected) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B28 diagram layout | text rows are at least 9.5 px apart (title / max value / max combination / min value / min combination) | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B28 diagram layout | no text baseline lies inside the plot area | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |
| B28 diagram layout | long combination names are shortened to the card width | 1 | 1 | 0.00e+00 | 0.0e+00 | PASS |

**282/282 checks passed.**
