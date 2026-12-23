# ADR-005: One 3D campus, whole or cut open

*Status: Accepted · 2026-12-22 · Real floors and new exteriors 2026-12-23 · Supersedes [ADR-002](002-flat-path-map.md)*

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
- **Every floor is at its own height.** Stairs climb from one to the next, and a bridge leaves
  each building level with the floor it joins. A building shows one floor at a time: it's cut
  open just above it, the floors above are gone, and the ones below are closed and dark.
- **Each building opens on one floor**, the one most people walk through: the one its bridges
  and tunnels use most, or whatever `shown` says in the inventory. Zoom in on a building and a
  small picker offers its others. Selecting a door opens the floor it's on, and a route opens
  every building along it where it passes through.
- **Both maps open tilted by 45°**, since floors and exteriors are only worth having if you can
  see them. The 2D button lays the map flat.
- **Meshes are compiled, detail is shaded.** `make data` bakes `scene.bin`. Windows, brick
  courses and floor tiles are drawn in the shader, so a wall is two triangles however many
  windows it has.

## Where the shapes come from

| | Source |
|---|---|
| Exteriors | `data/campus/exteriors.json`: every building as blocks, roofs and details in its own frame, by eye from photos and aerial views. Always within OpenStreetMap's outline, unless a block says otherwise |
| Lawns, paths, water, trees | OpenStreetMap |
| Materials and colors | `data/campus/looks.json`, the same way |
| Floor heights | Worked out by `heights.py`: storeys of 4.2 m, bent as little as it takes to make every bridge and tunnel level and put ground floors near the ground |
| Halls and stairs, on 148 floors in all 38 buildings, on a computer that has UW's floor plans | `data/private/plans.geojson`, traced by `tools/floor_plans`. Never in git |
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
- **`make plans` traces them.** It reads a plan's line work, fits one floor to the building's
  mapped outline and lays the others over it by their walls (`stack.py`), and splits each into the
  spaces its walls and doors enclose. A person picks which spaces are halls
  (`make plans ARGS="--spaces MC"` draws a picture to pick from). The rest is worked out: straight
  walls, columns, doors, stairs, and walking lines that join up with the bridges. Where a door is
  too tangled to work out, the way through it is marked by hand too.
- **Stairs are found, not marked.** A flight is a row of treads (`treads.py`). Two floors that draw
  one in the same place are joined by it, and which ends open onto a hall says whether it runs
  straight or turns back at a landing (`stairs.py`). A flight only one floor draws leads nowhere
  anyone can say, so it isn't a stair.
- **Good to a meter or two**, and 2.3 m at worst. That's how closely the plans' outer walls follow
  the mapped outlines, on average, building by building.
- **The plans change the routes as well as the picture.** Corridors go from 3.1 km on 38 floors to
  33.6 km on 148, joined by 416 stairs, and every building has some. PAC joins SLC indoors, and LHI
  joins BMH and EXP.
- **Without them, a building shows one floor**, with a known set of corridors and no stairs to
  other floors.

## Details that matter

- **The layer order changes with the mode.** Apple's logo and legal link must show whenever its
  map does, so the scene sits inside the map view, just under them. Once the buildings are
  fully open it covers everything, and moves above the map so navigation can hide MapKit
  ([ADR-004](004-navigation.md)).
- **Labels and doors are in a separate view** over the scene, `CampusOverlayView`. The Metal
  layer presents with Core Animation's transaction, so the two can't drift apart.
- **Whatever hides the walker dissolves**, so navigation can pass under a bridge.
- **Every floor is in one mesh, in runs.** `scene.bin` says which indices are each floor, stair and
  bridge, so changing floors only changes which runs are drawn. The storeys under a floor are one
  run too, which the shader cuts off at the right height.
- **Stairs rise 1.7 m past the cut**, so they read as leading somewhere.
- **The ground is drawn without depth**, so a floor below it shows as a sunken model. Where its
  stairs go deeper still, an invisible cover beside the building hides them.
- **Nothing drawn has holes unless it might need them.** An Apple GPU skips whatever ends up
  hidden, but not behind anything that blends or can throw pixels away. So the inside is drawn in
  layers: the covers, then solid walls and floors, then the soft shade at the foot of the walls.
  Only what's between the camera and the walker, or a floor still arriving, takes the slower way.
- **Buildings out of the picture aren't drawn.** Close up, that's most of them.
- **Shadows are drawn again only when a floor changes**, and a frame that would look like the last
  one isn't drawn at all.
- **Shaders compile at launch** from source in the package, off the main thread, so building
  the app doesn't need Xcode's Metal toolchain.
- **A tap follows the line of sight** down through the buildings (`BuildingPicker`), because the
  ground under a tower's roof is some way behind the tower.

## Checking it

`tools/scene_preview` draws any view of the scene to a PNG on a Mac, in a moment. Looking at the
whole campus hides most mistakes in a trace. Every floor was checked at 95 m, about as close as
MapKit lets anyone zoom, and every exterior beside an aerial view of the real building.

## On an iPhone 12

GPU time per frame, from the command buffers of a Release build, before and after the solid layers,
leaving out what's out of the picture, four shadow samples in place of nine, and 16-bit shadow maps:

| | Before, median / 95th percentile | After |
|---|---|---|
| Panning the Street Map | 10.9 / 18.4 ms | 8.7 / 15.1 ms |
| Panning the Path Map | 12.1 / 29.7 ms | 10.0 / 14.9 ms |
| Zooming and turning the Path Map | 14.1 / 38.6 ms | 12.0 / 22.0 ms |
| Changing floors | 16.1 / 28.1 ms | 11.9 / 22.5 ms |
| Navigating | 14.8 / 42.9 ms | 13.3 / 19.6 ms |

- **3–4% of refreshes come a frame late** while panning the Street Map or zooming the Path Map, by
  45 ms at worst. XCTest's hitch metric reported none, before or after, so don't rely on it here.
- **Memory** is 393 MB with every floor traced, down from about 450 MB. That's just inside the
  400 MB budget.
- **The app's own work** is about 1 ms a frame, and 2 ms at the 95th percentile.

These are from runs of under a minute. Launch time, and how it holds up once the phone is warm,
haven't been measured. ADR-002's and ADR-004's figures are from the flat map. If it's too slow, the
first things to try are 2× MSAA and a smaller shadow map.
