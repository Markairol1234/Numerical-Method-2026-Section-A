# Changes in r7 (2026.12.02)

## Missing function taken from the instructor's screenshots: modal analysis + response-spectrum analysis
Evidence in the screenshots (Warnings and diagnostics panel / Explorer): "Mass from load cases SDL x 1: 15,067.4 t lumped at 529 nodes", "Modal analysis: 300 mode(s), f1 = 0.2104 Hz",
"RSA X: 300 mode(s), CQC, damping 5%, 95.3% of the mass, unscaled base shear 191932.51 kN", "response spectra changed: Solve again to update the SX/SY/SZ combinations", Explorer item "Mode Shapes".
Implemented in `gg_solver/dynamics.py` (+ `project.py`, `ui/modal_dialog.py`, `ui/workers.py`, report/export tables). Assumptions and what is NOT included: see the module docstring.

## Text overlap fixed
Report diagram cards: the title, the maximum label and its combination name were drawn in the same band (title y=14, combination label y=17). The card now has four reserved bands
(title / max labels / plot / min labels), long combination names are shortened to the card width, and the images are laid out at a fixed logical size. Dialog labels wrap; tables stretch.
Verified geometrically (B28); NOT rendered by Qt in the sandbox.

## Materials from the Excel database
`Project.material_list / material_props / assign_material`, Properties-panel selector, code check follows the material (B27).

## Data findings in the Excel files
imperial workbook row SS1 has metric-sized numbers; 12 wood rows have no E/G; masonry and RIGID rows have no density.
