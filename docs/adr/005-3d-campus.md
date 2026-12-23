# ADR-005: One 3D campus, whole or cut open

*Status: Accepted · 2026-12-22 · Supersedes [ADR-002](002-flat-path-map.md)*

## Context

The flat Path Map was accurate and dull: footprints and thin lines gave nobody a reason to
open WatPath over the map they already have. The Street Map was plain Apple Maps. The goal
now is a campus that's fun to look at, outside and in, that still never sends anyone the
wrong way.

## Decision

- **One 3D scene, two states.** In Street mode it's an illustrated campus laid over Apple's
  map: brick, glass and concrete buildings, lawns, paths and trees. In Path mode a cut comes
  down through the buildings and leaves their halls, stairs and bridges open, with the
  ground dark around them. The camera is MapKit's in both ([ADR-001](001-camera-architecture.md)).
- **Drawn by our own Metal renderer** (`CampusScene`). MapKit can't restyle its buildings or
  switch them off on a tilted map, so the scene covers them with an opaque patch of campus
  that fades out at its edges.
- **Only the ways through a building are open.** Classrooms, offices and labs stay solid.
- **Everything you can stand on is at height 0.** Routes, pins, taps and navigation still work
  on one plane. Bridges hang at their real height outside, and come down to the plane inside.
- **Meshes are compiled, detail is shaded.** `make data` bakes `scene.bin`. Windows, brick
  courses and floor tiles are drawn in the shader, so a wall is two triangles however many
  windows it has.

## Where the shapes come from

| | Source |
|---|---|
| Building shapes and heights | OpenStreetMap's 3D parts for 27 buildings, outlines and floor counts for the rest |
| Lawns, paths, water, trees | OpenStreetMap |
| Colors and wall styles | `data/campus/looks.json`, by eye from photos. `confirmed: false` marks the ones nobody has checked |
| Halls and stairs in all 38 buildings, on a computer that has UW's floor plans | `data/private/plans.geojson`, traced by `tools/floor_plans`. Never in git |
| Without those plans: E5 and PSE | `data/campus/interiors.geojson`, traced from the architects' published Level 3 plan, to about 2 m |
| Without those plans: DC | OpenStreetMap's indoor rooms |
| Without those plans: everywhere else | `lines.geojson`. Where they run is mapped, but their 3.2 m width is assumed |

`docs/coverage.md` lists the source for each building, without the plans. An entrance hall is
cut from a door to the nearest corridor only if they're within 15 m. Past that the route's line
is a stand-in, and the building stays closed.

## Halls from the university's floor plans

UW's floor plans are behind a sign-in, and nobody has said they may be published, or that what's
traced from them may be. So the two are kept apart: the tool is in git, and the plans, the
choices made from them and the traced shapes are in `data/private`, which isn't.

- `make data` uses the traced halls when they're there, and says so. **Never ship that bundle**
  without Plant Operations' permission. `make data-public` builds from what's in git, as CI does,
  and only it writes `docs/coverage.md`. The demo and the README's clips are recorded from it too.
- **`make plans` traces them.** It reads a plan's line work, fits it to the building's mapped
  outline, and splits it into the spaces its walls and doors enclose. A person picks which spaces
  are halls (`make plans ARGS="--spaces MC"` draws a picture to pick from). The rest is worked out:
  straight walls, flights of stairs, and walking lines that join up with the bridges. Where a door
  is too tangled to work out, the way through it is marked by hand too.
- **One floor per building**, the one its bridges meet, like the rest of the map. PAC is the
  exception: the hall between its two east lobbies is a floor below the others.
- **Good to a meter or two**, and 2.3 m at worst. That's how closely the plans' outer walls follow
  the mapped outlines, on average, building by building.
- **A flight's direction isn't read from the plan.** It rises along its long side.
- **The plans change the routes as well as the picture.** Corridors go from 3.1 km to 8.8 km,
  and every building has some. PAC joins SLC indoors, and LHI joins BMH and EXP.

## Details that matter

- **The layer order changes with the mode.** Apple's logo and legal link must show whenever its
  map does, so the scene sits inside the map view, just under them. Once the buildings are
  fully open it covers everything, and moves above the map so navigation can hide MapKit
  ([ADR-004](004-navigation.md)).
- **Labels and doors are in a separate view** over the scene, `CampusOverlayView`. The Metal
  layer presents with Core Animation's transaction, so the two can't drift apart.
- **Whatever hides the walker dissolves**, so navigation can pass under a bridge.
- **Shadows are drawn once**, since nothing in the scene moves, and a frame that would look
  like the last one isn't drawn at all.
- **Shaders compile at launch** from source in the package, off the main thread, so building
  the app doesn't need Xcode's Metal toolchain.
- **A tap follows the line of sight** down through the buildings (`BuildingPicker`), because the
  ground under a tower's roof is some way behind the tower.

## Not yet measured

The frame rate, memory and launch time on an iPhone 12. ADR-002's and ADR-004's figures are
from the flat map. If it's too slow, the first things to try are 2× MSAA and a smaller
shadow map.
