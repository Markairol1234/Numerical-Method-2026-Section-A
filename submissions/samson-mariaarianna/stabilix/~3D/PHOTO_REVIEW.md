# Photo-informed revisions

12 downloaded reference photographs were inspected. The preceding Improved_12_Models version is preserved unchanged.

## Sydney Harbour Bridge

Photo revision: deeper side-deck truss and stepped granite pylon outlines with arched recesses; retained the previously referenced main arch envelope.

Observed: Stepped granite pylons, recessed arched openings and a substantial trussed deck are clearly visible. Oblique view does not establish a new arch curve.

[Photo source](https://destinationhistorypod.com/episodes/harbourbridge) — Destination: History; image attribution on source page

## Hell Gate Bridge

Photo revision: deep deck truss, stepped masonry portal outlines, arched recesses and railway electrification gantries (visual-only).

Observed: Deep end arch web, tall masonry portal with arched openings and projecting cornice; overhead railway gantries.

[Photo source](https://www.alpsroads.net/roads/ny/hell_gate/) — Alps Roads / New York Roads

## Bayonne Bridge

Photo revision: braced end spandrels and clearer arch/deck hierarchy in the raised-roadway configuration. Temporary construction scaffold and the old lower roadway are excluded.

Observed: Construction-era photo shows the raised deck, dense arch web and tall end spandrel framing. Lower old roadway, scaffolding and temporary works are excluded.

[Photo source](https://www.enr.com/articles/43816-overseeing-the-engineering-feat-of-raising-a-roadway) — Engineering News-Record; source-page credit applies

## Golden Gate Bridge

Photo revision: four deep tower struts, tapered box-leg outlines and tower extensions above cable saddles.

Observed: Four deep transverse tower struts above the roadway; tapered tower uprights and short projections above cable saddles.

[Photo source](https://unsplash.com/photos/golden-gate-bridge-san-francisco-california-Mg9452EQsE0) — saira / Unsplash

## Akashi Kaikyo Bridge

Photo revision: four large tower X-bracing bays, tapered legs, saddle extensions and alternating deck-truss diagonals.

Observed: Four large crossed-bracing bays above the roadway, large lower cross-brace, triangulated deep deck and tapering tower legs.

[Photo source](https://www.kansai.co.jp/kp-stream/insights/1/) — Kansai Paint / KP Stream

## Brooklyn Bridge

Photo revision: three masonry pier centerlines and twin Gothic openings replace generic four-legged portals; inner main-cable pair moved toward the central pier; masonry cornice outlines added.

Observed: Three masonry shafts frame two pointed Gothic openings. Four main cables have a close central pair, plus prominent sloping stays.

[Photo source](https://www.roadsanddestinations.com/walking-across-brooklyn-bridge/) — Roads and Destinations

## Forth Bridge

Photo revision: coarse crossed main braces, finer deck posts, curved lower arms, broad splayed tower feet and four bearing locations at each main tower.

Observed: Large crossed primary braces, smaller deck-support posts, curved lower compression chord; photo shows one outer arm.

[Photo source](https://www.theforthbridges.org/visit-the-forth-bridges/cruise-visitors/) — The Forth Bridges / Transport Scotland

## Quebec Bridge

Photo revision: lower chords now descend to the main piers, truss peaks reduced relative to the deck, curved suspended-span top chord and differentiated primary/secondary web framing.

Observed: Lower chords dip to pier bearings. Central suspended span has a rounded top chord; main truss peaks stand over piers.

[Photo source](https://www.patrimoine-culturel.gouv.qc.ca/detail.do?id=105319&methode=consulter&type=bien) — Quebec cultural heritage register

## Howrah Bridge

Photo revision: roadway lowered below the main lower chords, added deck hangers, intermediate truss ties and denser primary web framing; softened the central profile.

Observed: Roadway is below the main lower chord, on hangers. Main side truss has large diagonals and intermediate horizontal ties.

[Photo source](https://commons.wikimedia.org/wiki/File:Howrah_Bridge,_Kolkota.jpg) — Wikimedia Commons; consult file page for author/license

## Millau Viaduct

Photo revision: narrow near-parallel split pier shafts, tapered concrete outlines and a smooth box-girder representation replacing exposed side truss diagonals.

Observed: Concrete pier is tapered and splits into nearly parallel upper shafts with a narrow vertical opening; it is not a wide V. Smooth box deck.

[Photo source](https://www.tourisme-aveyron.com/nl/ontdekken/viaduct-van-millau/ontdek-viaduct-van-millau) — Aveyron Tourism

## Eiffel Tower

Photo revision: larger main shaft bracing bays, deep first/second-floor lattice fascia, bracing above the lower opening and a distinct summit pavilion.

Observed: Deep lattice belts below the main platforms, pronounced first-floor arch spandrels, larger shaft bracing bays and a summit pavilion below the antenna.

[Photo source](https://www.expedia.it/stories/tour-eiffel-a-parigi-15-cose-da-sapere-tra-dritte-e-curiosita/) — Expedia / travel-assets; consult source-page credit

## Tokyo Tower

Photo revision: substantial lower face X-bracing and horizontal tiers, boxed main observatory, separate stepped antenna mast, and approximate orange/white height bands.

Observed: Broadly cross-braced lower tower; orange/white bands, boxed main deck and a narrow cylindrical stepped antenna above the top deck.

[Photo source](https://commons.wikimedia.org/wiki/File:TaroTokyo20110213-TokyoTower-01min.jpg) — Wikimedia Commons; consult file page for author/license

## Method and limits

Manual visual interpretation of photographs, not automated photogrammetry or a surveyed reconstruction. Existing reference spans and heights set scale; other coordinates are estimates. Oblique views do not uniquely determine 3D geometry. Source image captions were not used as dimensional evidence. The Bayonne photo is construction-era: temporary works and the old deck are excluded. Exact member sections, connection rigidity and hidden framing remain unverified.

Photos are stored in ../Photo_References for local reference and excluded from the distributable model ZIP. Rights remain with their creators. Source URLs and credits are included in photo_sources.json.

Rebuild: `python photo_refine.py`, then `python verify_and_compare.py`. The base generator alone creates the earlier geometry, so use photo_refine.py for this revision.
