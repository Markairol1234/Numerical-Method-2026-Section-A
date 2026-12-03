# Dashboard command inventory

The desktop dashboard uses the existing PyQt6 analysis and modeling panels and the two existing VisPy canvases. Startup reserves the central workspace for the analytical bridge. Tables, workflows, and docks open on request.

| Ribbon location | Available functions |
| --- | --- |
| File | Open a live JSON project, save JSON, refresh the model information, export the solid bridge as GLB, exit |
| Geometry | Model Explorer for node and member editing, live model information, undo and redo |
| Specification | Member and node properties, section and material assignments, supports and member releases |
| Loading | Load Assignment, Cases and Combinations, direct load editor |
| Analysis and Design / Run | Calculate Structural Effects, Run Modal |
| Analysis and Design / Results | Solver results, Member Diagrams, Displacement/Deflection/Drift, analysis dock and analysis summary |
| Analysis and Design / Checks | Validate Model, Building Response and Equilibrium |
| View / Models | Analytical and realistic models, structural groups, redraw, analytical connection symbols |
| View / Camera | Fit, Reset, standard directions, perspective, orthographic, analytical pan/zoom modes |
| View / Windows | Node and member tables, cascade, tiling, restore full model layout |
| View / Workspace | Float or dock the analytical canvas, fullscreen, optional workflow navigation |
| View / Appearance | Analytical background theme |
| Utilities and Help | Console, connection report, live display units, version and solver scope |

The solid view retains its appearance controls, force layers, member/node inspection, and Blender export workflow. Tool-specific controls stay in their existing panels. Docks can be hidden or floated. The active tool in a dock area takes precedence while tools in separate areas can be used together.

The ribbon consolidates Load Model under Open Project, Solve Model under Calculate Structural Effects, and Refresh Model under Reload Model. Compatibility actions and established shortcuts continue to address the existing functions. The inherited geometry-only project and analysis-summary dialogs now open the corresponding live controls.

The workspace fits each viewport on its first usable display. Layout resizing and panel changes preserve camera parameters. Fit, Reset and the standard-direction commands act on the selected viewport.
