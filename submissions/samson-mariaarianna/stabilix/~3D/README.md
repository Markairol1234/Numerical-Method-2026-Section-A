# Refined iconic structural stick models

All 12 models have been rebuilt with landmark-specific geometry. Original supplied files are retained separately in ../originals.

Open collection_preview.png for an overview; each folder contains a 3D DXF, node/member/support CSVs, preview, metadata and validation.

## Changes

- **Sydney Harbour Bridge:** Photo revision: deeper side-deck truss and stepped granite pylon outlines with arched recesses; retained the previously referenced main arch envelope.
- **Hell Gate Bridge:** Photo revision: deep deck truss, stepped masonry portal outlines, arched recesses and railway electrification gantries (visual-only).
- **Bayonne Bridge:** Photo revision: braced end spandrels and clearer arch/deck hierarchy in the raised-roadway configuration. Temporary construction scaffold and the old lower roadway are excluded.
- **Golden Gate Bridge:** Photo revision: four deep tower struts, tapered box-leg outlines and tower extensions above cable saddles.
- **Akashi Kaikyo Bridge:** Photo revision: four large tower X-bracing bays, tapered legs, saddle extensions and alternating deck-truss diagonals.
- **Brooklyn Bridge:** Photo revision: three masonry pier centerlines and twin Gothic openings replace generic four-legged portals; inner main-cable pair moved toward the central pier; masonry cornice outlines added.
- **Forth Bridge:** Photo revision: coarse crossed main braces, finer deck posts, curved lower arms, broad splayed tower feet and four bearing locations at each main tower.
- **Quebec Bridge:** Photo revision: lower chords now descend to the main piers, truss peaks reduced relative to the deck, curved suspended-span top chord and differentiated primary/secondary web framing.
- **Howrah Bridge:** Photo revision: roadway lowered below the main lower chords, added deck hangers, intermediate truss ties and denser primary web framing; softened the central profile.
- **Millau Viaduct:** Photo revision: narrow near-parallel split pier shafts, tapered concrete outlines and a smooth box-girder representation replacing exposed side truss diagonals.
- **Eiffel Tower:** Photo revision: larger main shaft bracing bays, deep first/second-floor lattice fascia, bracing above the lower opening and a distinct summit pavilion.
- **Tokyo Tower:** Photo revision: substantial lower face X-bracing and horizontal tiers, boxed main observatory, separate stepped antenna mast, and approximate orange/white height bands.

## Use and limitations

These are improved visual and topological approximations, not as-built finite-element analysis models. Source-backed dimensions are separated from assumptions in each metadata file. Minor members, exact panel positions and sections require record drawings. Cables are line geometry, not prestressed tension-only elements. Concrete and masonry are schematic. No loads, materials, releases or stiffness checks are supplied. Support locations have restraints TBD. All checks are graph/geometric checks. Crossed members do not connect unless their node IDs coincide.

Architectural outlines are on the VISUAL_ONLY layer and in visual_context.csv, excluded from the structural incidence CSVs. The Bayonne geometry represents the raised-roadway configuration. Long approach viaducts are omitted except the modeled side/anchor spans. Millau alignment is straight and level; its terrain is not modeled.

## Regenerate

Install numpy, matplotlib, networkx and ezdxf; run `python photo_refine.py`. Outputs use metres. Node/member IDs have been regenerated and do not map to the original IDs.


See PHOTO_REVIEW.md for photograph-based observations and limitations.
