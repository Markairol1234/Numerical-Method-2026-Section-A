# Structural Blender integration

## Use the realistic model inside the solver

Open the **solid 3D view ? Realistic Model ? Generate Realistic Model**. The solver detects the portable Blender 5.3 folder used by this project when it is in Downloads. For other locations, the file picker accepts the installed or portable blender.exe. Blender runs headlessly and the generated model appears in the same VisPy viewport. The solver does not need a Blender file or a separate application window.

- **Update 3D Model** checks for model changes and requests the affected Blender assets. The check also runs automatically after model edits while the feature is enabled.
- **Refresh Materials** refreshes the material translations. **Steel Finish** chooses a visual preset or the project finish.
- **Restore Original Model Appearance** returns to the standard VisPy geometry and material appearance. The cache is retained so the Blender view can be restored quickly.
- Use **Visibility** to toggle nodes, connections or supports. The **Architectural View** and **Structural View** controls share the same generated members.

The headless bridge uses indexed triangle and material data in an internal Z-up JSON format. This keeps solver IDs, metre coordinates and profile faces directly usable by VisPy. The renderer translates Principled base colors into display colors, approximates metallic and roughness with its existing lighting, and adds the existing procedural surface grain. Blender procedural shaders and Cycles lighting remain available in native Blender exports. The interactive camera, picking, and solver result layers stay in VisPy.

The application keeps its internal cache in the project directory under `.bridge_assets`. The cache stores generated assets by project ID, solver object ID and input signature. It also stores Blender's executable path, the selected steel finish and the view preferences. Asset generation submits only changed members, support symbols or material definitions. Loading the same project can reuse matching cached assets. If Blender fails, the affected members retain their standard solid rendering. Missing profile dimensions are reported while available profiles remain visible.

## Optional external exports

In the solver, open the solid 3D view and use **Export**.

- **Export structural JSON for Blender** writes an SI snapshot of the live project. Select and solve a static case or combination before exporting if you want analysis overlays. A missing, stale, or unsupported analysis leaves the results field empty.
- **Build Blender scene** generates an editable .blend. The dashboard asks for the installed blender.exe if it cannot find it on PATH.
- **Update Blender scene** synchronizes an existing .blend from the current solver model. Choose the existing file as the input, then choose the output file.
- **Render in Blender** generates a PNG of the current structural or architectural presentation. The native project can also be rendered separately in Blender.
- **Export GLB** remains available for mesh interchange.

## Run in Blender

From the project directory in PowerShell, set the path to your own installed Blender executable and run the generator with that installation's Python:

```powershell
$blenderExe = 'C:\Path\To\Blender\blender.exe'
& $blenderExe --background --factory-startup --python-exit-code 1 --python 'rendering\structural_blender_generator.py' -- 'bridge.structural.json' 'bridge.blend' --presentation structural
& $blenderExe --background --factory-startup --python-exit-code 1 --python 'rendering\structural_blender_generator.py' -- 'bridge.structural.json' 'bridge-updated.blend' --update 'bridge.blend'
& $blenderExe --background --factory-startup --python-exit-code 1 --python 'rendering\structural_blender_generator.py' -- 'bridge.structural.json' 'bridge.png' --presentation architectural --engine cycles --samples 48
```

The generator accepts `--presentation architectural|structural`, `--projection perspective|orthographic`, `--engine cycles|eevee`, `--samples`, `--steel-finish unpainted|painted|galvanized|weathering|stainless`, `--labels` and `--no-labels`. Use `--amplification 25 --show-analysis` to show the solved layers with a displayed deformation scale of 25. Fresh scenes begin with analysis hidden. On update, visibility, camera, rendering settings, stored amplification and finish are retained unless overridden with the applicable options. A newly generated scene uses Cycles by default. Check the local version with `& $blenderExe --version`.

The Outliner visibility controls let you toggle individual categories. Use the Material Properties editor to adjust base color, metallic response and roughness, and Blender's World, Camera and Light properties to adjust the background and framing. Save each presentation as its own .blend. To update a given presentation, use that .blend as the input to synchronization.

## Outliner and traceability

- **STRUCTURAL BRIDGE / STRUCTURAL MODEL** groups original members by model group. Each member is independently selectable, with metadata for its solver member ID, endpoint IDs, material and section, local basis, releases and profile source. Matching unit-length profiles share Blender mesh data. The object transform sets the exact analytical span and orientation.
- **NODES AND CONNECTIONS** contains node indicators, optional member and section labels, and connection symbols. The joint grouping is derived from the incident ends and their effective releases. Mixed ends retain individual flags in metadata. Connection symbols are illustrative and can be hidden independently.
- **SUPPORTS** groups the actual support nodes by restraint type. The symbols reuse the solver's graphical bearing conventions and are anchored to the restrained nodes. Custom properties contain all six global DOF flags.
- **ARCHITECTURAL ELEMENTS** contains the dashboard deck finish, road markings, walkways and railings. These elements are identified as visual-only. Both presentations use the same original structural meshes.
- **ANALYSIS VISUALIZATION** contains deformed geometry, separate axial, shear, moment and torsion components, and support force and moment reactions. The collection stores the source selection, run ID and display scale. Each result object carries source values in SI. The displacement mesh moves by the interpolated **display translation** of the two solver endpoints; the endpoint displacement is exactly the actual solver translation times the visualization scale. The force diagrams use the exported solver-evaluated stations and signed ordinates.

Synchronization keys use the project ID and solver entity IDs. Coordinates, section profiles, assignments and support symbols refresh from the new snapshot. Unchanged objects and shared profiles are reused. The generator manages its own objects and preserves unrelated Blender objects. Give unrelated solver projects distinct `project_metadata.id` values before synchronizing them into one Blender file.

## JSON contract

The schema ID is `bridge-structural-blender/1`. Coordinates are right-handed global XYZ with Z up, matching Blender. Units are metres, newtons, newton-metres, radians, pascals and kg/m³. ID dictionary keys are strings to preserve JSON compatibility.

| Field | Contents |
| --- | --- |
| `project`, `units`, `axes` | Project ID, name, revision, UTC export timestamp, units and basis |
| `nodes` | XYZ, connected member ends and release data, support presence |
| `members` | End IDs, group, assignments, β rotation in degrees, modeled and effective releases, length and solver unit basis rows (local x, y, z in global coordinates) |
| `materials` | Modeled E, G, density and thermal expansion, available RISA catalog category, Poisson ratio and strengths, and optional finish |
| `sections` | Modeled A, Iy, Iz and J, available AISC dimensions in metres, rectangular components or tube radii, source description and a unit-length local profile mesh |
| `supports` | Global UX, UY, UZ, RX, RY, RZ flags, type, orientation and node-relative illustration mesh |
| `load_definitions` | Dashboard case and combination definitions, legacy load assignments and solver cases |
| `architecture` | Existing visual-only meshes or line segments for deck presentation |
| `results` | Current static selection and run ID, global nodal displacements, restrained reactions, and segmented member-local force profiles. Action columns are N, Vy, Vz, T, My, Mz. |
| `palette` | Current dashboard colors for result families |

The profile mesh has local axial positions from 0 to 1 and dimensional local y/z coordinates in metres. Profile generation reuses the existing section catalog and extrusion. Catalog notes identify where flange taper, fillets or corner radii are omitted. The current analytical section record stores A, Iy, Iz and J for custom sections. Those properties do not determine a unique physical profile. For an assigned section with missing detailed geometry, the generator reports the section and affected IDs and stops by default. Use `--missing centerline` or accept the dashboard prompt to permit a labeled analytical centerline guide in Blender.

## Verification

Solver-side verification used the live project and a successful DEAD self-weight solve. The export contained **319 nodes, 852 members and 4 support nodes**. All assigned profiles had detailed geometry. Every member's exported mesh, transformed using its exported local basis and length, matched the live solid mesh. Material and section assignments, release data, restraint flags, nodal translations, support reactions and force-profile station arrays are carried directly from the source. The model fingerprint was unchanged by export.

Three automated interchange tests cover rotated profile geometry and releases, missing profile data, and rejection of broken node references and reflected axes:

```powershell
python -m unittest discover -s tests -p test_structural_blender_export.py
```

The headless VisPy integration was tested with the portable Windows x64 build of Blender 5.3.0. The live bridge generated 852 members and four support meshes. Imported triangle faces matched the standard meshes, and vertex differences were within Blender's single-precision coordinate tolerance. A section edit submitted just one member. Finish refresh and the original-appearance control were tested. In the dashboard, selection, orbit, pan, zoom, the ISO cube action, node indicators and force, reaction, contour and deflection overlays remained functional after a successful DEAD solve. The saved project reopened with cached geometry and node visibility restored, without starting Blender again. The optional native .blend and PNG export paths were outside this verification.
