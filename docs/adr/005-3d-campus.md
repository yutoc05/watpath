# ADR-005: One 3D campus, whole or cut open

*Status: Accepted · 2026-12-22 · Real floors and new exteriors 2026-12-23 · Surroundings, a wider campus and trains 2026-12-24 · Geese 2026-12-29 · The same outsides in both maps 2026-12-30 · Supersedes [ADR-002](002-flat-path-map.md)*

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
  switch them off on a tilted map, so the scene covers them with an opaque patch of campus.
  The patch ends at a line drawn by hand (`boundary` in `campus.json`), mostly along the far side of a
  road, and just stops there. What's inside it but isn't part of student life is left out as well
  (`leftOut`), and looks like the rest of the city. The patch used to fade out some distance from the buildings, which left lots
  and roads half in one style and half in the other, with a pale border around everything.
- **Only the ways through a building are open.** Classrooms, offices and labs stay solid. So do whole
  residences, colleges and a few services: they have names and routes to their doors, and no halls.
- **Every floor is at its own height.** Stairs climb from one to the next, and a bridge leaves
  each building level with the floor it joins. A building shows one floor at a time: it's cut
  open just above it, the floors above are gone, and what's below looks as it does in the
  Street Map, only darker.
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
| Exteriors | `data/campus/exteriors.json`: every building as blocks, roofs and details in its own frame, by eye from photos and aerial views. Always within OpenStreetMap's outline, unless a block says otherwise. A place made of many like buildings, such as a village of townhouses, is described once for all of them (`each`) |
| Bridges | `data/campus/bridges.json`: each one's bands of wall and glass, roof and legs, the same way. Where they run comes from `connections.json` |
| The other buildings around them | `data/campus/surroundings.json`, the same way, on OpenStreetMap's outlines. Whatever isn't on the map brings its own |
| Lawns, paths, water, trees | OpenStreetMap, less the few paths and parking lots that building work has taken away. Where it has few trees or no lots, they're added by eye (`grounds`, also in `surroundings.json`) |
| Laurel Creek and its bridges | `data/campus/creek.json`: which of OpenStreetMap's streams are drawn and how wide, and what each bridge over them looks like, by eye. Where they run comes from OpenStreetMap |
| The city around campus | OpenStreetMap. `data/campus/beyond.json` has Apple's colors, the ION stops, and the map tiles it covers |
| Where geese can be | Worked out by `scene_geese.py`, from the roofs, the lawns and the water |
| Train tracks | OpenStreetMap, by the ways listed in `data/campus/train.json` |
| Materials and colors | `data/campus/looks.json`, the same way. The insides are in the colors of the faculty each building belongs to, toned down, from the [University's brand guide](https://uwaterloo.ca/brand/how-express-our-brand/colour) |
| Floor heights | Worked out by `heights.py`: storeys of 4.2 m, bent as little as it takes to make every bridge and tunnel level and put ground floors near the ground. Then the floors no bridge joins are fitted under the roofs in `exteriors.json` |
| Halls, doors and stairs, on 165 floors in 45 buildings | `data/campus/plans.geojson`, traced from UW's floor plans by `tools/floor_plans` |
| A building with no plan, if one is added | OpenStreetMap's indoor rooms, and the corridors in `lines.geojson`, at an assumed width of 3.2 m |

`docs/coverage.md` lists the source for each building. An entrance hall is cut from a door to the
nearest corridor only if they're within 15 m. Past that the route's line is a stand-in, and the
building stays closed.

## Halls from the university's floor plans

UW's floor plans are behind a sign-in. Plant Operations lets this project use them as long as the
documents themselves aren't made public. So the tool and what it traces are in git, and the plans
stay in `data/private`, which git ignores. The choices made from them (`halls.json`) stay there too,
as they're no use without the plans.

- **`make plans` traces them.** It reads a plan's line work, fits one floor to the building's
  mapped outline and lays the others over it by their walls (`stack.py`). Sheets of one building can
  differ by a few percent, so each floor is then lined up with the next, a piece at a time
  (`settle.py`), and split into the spaces its walls and doors enclose. A person picks which spaces
  are halls (`make plans ARGS="--spaces MC"` draws a picture to pick from). The rest is worked out:
  straight walls, columns, doors, stairs, and walking lines that join up with the bridges. Where a
  door is too tangled to work out, the way through it is marked by hand too, and so is the way into
  the next building where the map has it in the wrong place.
- **A plan that fits its building badly may have the wrong neighbor's walls in it.** Sheets draw the
  buildings next door too. The printed scale, the site key and the neighbor's own plans say where a
  floor really goes. STC is mapped a little out of shape, so its plans are stretched to match, 5%
  one way and 10% the other. E5's third floor, the one shown first, is shorter than the building,
  so its first floor is the one fitted to the outline.
- **Stairs are found, not marked.** A flight is a row of treads (`treads.py`). Two floors that draw
  one in the same place are joined by it, and which ends open onto a hall says whether it runs
  straight or turns back at a landing (`stairs.py`). A stair fills the stairwell drawn around it, and
  stairs over each other share one. A flight only one floor draws leads nowhere anyone can say, so
  it isn't a stair.
- **About a quarter are put right by hand:** ones that wind, turn a corner, or come out on another
  side than they're entered from. So are three dozen that aren't stairs between floors at all, like a
  few steps within one.
- **Openings over the floor below** are marked by hand too. They show that floor, with a rail
  around them.
- **How far a floor reaches is read from outside in**, so a sheet that draws an outer wall as a thin
  line of windows, or leaves a wide gap in it, loses the rooms behind it. Those floors are marked by
  hand as filling the building (`whole`), or have the lost `rooms` drawn in.
- **Two lines that pass close by in open floor are joined** (`shortcuts.py`), or a route would go all
  the way around. Nobody squeezes through a gap under half a meter, such as between a stair and the
  wall beside it.
- **The plans also say what the map can't:** which floor a door opens on where the ground slopes,
  which is in `plans.geojson` too, and which buildings touch rather than have a bridge
  between them, which is in `connections.json`.
- **Good to a meter or two**, and 2.3 m at worst. That's how closely the plans' outer walls follow
  the mapped outlines, on average, building by building.
- **The plans change the routes as well as the picture.** Corridors go from 3.1 km on 38 floors to
  35.2 km on 148, and with East Campus to 33 km on 165, once lines that only repeat others are left out,
  joined by 431 stairs. PAC joins SLC indoors, and LHI
  joins BMH and EXP.
- **Without a plan, a building shows one floor**, with a known set of corridors and no stairs to
  other floors.

## Details that matter

- **The layer order changes with the mode.** Apple's logo and legal link must show whenever its
  map does, so the scene sits inside the map view, just under them. Once the buildings are
  fully open it covers everything, and moves above the map so navigation can hide MapKit
  ([ADR-004](004-navigation.md)).
- **The city around campus is ours too.** The campus is a layer over Apple's map, so Apple's gray
  buildings can't be put behind it or in front of it: one behind stuck out past our ground, and one in
  front was cut off where our ground began. So for 5.3 by 3.5 km, the ground, the buildings and the
  names on it are in the same scene as campus, all from OpenStreetMap in Apple's colors, and cover
  Apple's map.
  - *All of it is loaded at launch*, and drawn whole in every frame, so nothing is missing however fast
    the camera moves. It's in squares of 400 m, and only the ones in the picture are drawn: about 3% of
    it from 500 m away.
  - *At the edge it fades into Apple's map over 350 m*, where its buildings are flat. They rise over the
    250 m before that. Apple's buildings past the edge would have to be over 90 m tall to reach
    across, so nothing is cut off there either. Metal blends the colors as light, and MapKit's
    layer is blended as stored, so the fade works out how much light is left, or its middle glows.
  - *Zoomed out, the buildings sink by 6.5 km and the ground fades by 7.5 km*, since Apple draws no
    buildings from there.
  - *Names are pictures in one texture* (`NameAtlas`), always as large on the screen, and turned the
    way their street runs. How near the camera has to be for each to show is worked out by `make data`,
    from how far it is to the next one, so they stay out of each other's way, and fade in and out in place.
    Shops aren't named.
  - Two other ways were tried first. Masking where Apple's buildings could show, and drawing the
    streets behind them there, put two versions of the same streets along a line that moved with the
    camera, and the city behind a tower seemed to warp. A MapKit tile overlay removed Apple's buildings
    and lined up, but MapKit draws overlays in tiles as they're needed, so moving fast showed its
    empty grid. Pictures taken after the camera stopped looked right; only video showed it.
- **Water lies a meter below the lawns.** The ground is painted flat, in layers that hide nothing, so
  a creek under it would show through. Instead, the lawn has a gap where the water and its banks
  are, and both are painted first. A bridge's deck comes last. The sides of a bridge or a culvert
  are drawn only where they face the water, since the ground wouldn't hide the backs of them. The
  compiler stops if a path runs into the creek with no bridge.
- **Buildings leave room for the paths under them.** An overhang is described as one (`open`), with
  whatever stands under it after it. The compiler rejects a block on the ground with a mapped path
  or road through it. It also rejects one that hangs in the air without saying so, and one that never
  shows because it's covered, off the outline or too small.
- **What isn't ours is drawn just as carefully, and is only scenery** (`surroundings.py`): the
  smokestack, the shops at the plaza, the student towers across the road. It has no name, and can't be tapped, searched
  for or routed to. The Path Map keeps its footprint, except where it crosses over halls or paths.
  The compiler lists any building nobody has described, and draws it as a pale block.
- **The campus is drawn as it is now, and slightly ahead.** The newest aerial photos are from August
  2025, and some views are years older, so exteriors were also checked against the university's news.
  Math 4 and the eye institute's wing of Optometry open in 2027. They're drawn finished, from the
  published designs.
- **No two outside surfaces are in the same place**, because they flicker as the camera moves. Blocks
  that overlap are cut along each other, scraps too thin to be anything go to the block beside
  them, roofs at one height are one roof, and panels follow the wall behind them. What a cut leaves
  of a panel is cleaned of edges with no width, which would be walls in the plane of the new one, and
  a panel's hidden back isn't drawn, as it would lie on the wall next door. The inside of an outer
  wall is in the same place as its outside, so the inside is pushed back a hair as it's drawn.
  Pulling the outside forward instead brought walls seen edge-on through the roofs over them.
- **Nor can anyone see in between them.** Blocks are measured by eye, so their edges miss each other by
  a little. The lower one is stretched to close a gap under 25 cm, and a wall goes on for as long
  behind the block that hides it.
- **Shapes are put on a grid of a tenth of a millimeter before they're joined** (`snapped` in
  `arms.py`). Joining two that agree along an edge to all but the last digit can lose one of them.
- **Nor do two buildings' floors take the same ground.** A floor that's walled in around stairs
  standing past its outline takes that much from the floor next door (`settle` in `scene.py`).
- **A bridge ends at the walls it meets** (`scene_bridges.py`), whatever angle they're at, or where a
  curved roof is as high as it is. The compiler rejects one that runs through a building, or has no
  design. In the Path Map its floor is pale gold, and its sides take the color they have outside.
- **A building is the same one in both maps.** The Path Map draws the very outside the Street Map
  does, dimmed, and cuts it off at the floor that's showing. It used to draw plain walls of its own
  around each floor's outline, so QNC lost its honeycomb and DP its skirt of a roof. Where the two
  don't meet, `scene_shell.py` closes the gap:
  - *A floor ends where its building does at that height.* A plan also draws the lower roofs around a
    tower, and tracing took their edge for a wall: DP's upper floors came out twice as big as the tower.
  - *Halls and stairs stay, wherever they are.* One that reaches past the building stands on more of
    the wall it's beside. By less than 1.2 m it just sticks out, as a wall under it would hide the real one.
  - *What stands beside a floor gets a lid*, in the color of its roof. Beside a floor on the ground, like
    TC's basement, it's as high as the walls inside are.
  - *An overhang stays open underneath*, on its columns or piers, like MC's upper floors.
- **Nothing of the outside shows indoors, and no stair comes out through a wall.** The plans and the
  exteriors come from different sources, up to 2 m apart. That shows wherever a floor is open to the
  one below, as DC's atrium is: windows meant for the street stood in it, and its stairs ran through
  the glass. So:
  - *An outside wall is drawn only where it's outdoors*, not where another block of its building stands
    against it. One against the building next door is plain, since an opening next door can show it.
  - *A stairwell that isn't inside its building moves there*, up to 2 m, with the paths to it. The
    flights over one another move as one. Only if that's not enough does it get narrower or shorter.
  - *Openings stop 30 cm short of the walls* of the floors they go through.
  - *A narrow slot or small hole in a floor is filled*, unless the plan has it too. A plan's floor is
    whole where a sloping roof comes down beside it, and the cut left a slot there, with windows in it.
  - *There's floor or there's wall beside an opening*, not a ledge too narrow to stand on with a rail
    along it. A rail keeps people off an edge, so none stands against a wall.
- **The inside is plainer than the building.** Traced as they are, halls have every column, recess, jamb
  and bit of partition in their edges, and it looks ragged. None of it helps anyone find their way. So
  `smooth.py` takes small steps, notches and stubs out of a wall, cheapest first, by moving it onto the
  wall beside it, for up to 14 m² at a time. What people walk along stays open, stairs keep their
  sides, and no wall between two spaces is lost. It costs a meter or two of accuracy here and
  there, and took out two corners in three. The walls two buildings share are made plain for both at once,
  outside as well as in. An opening keeps its middle, so no wall is moved over one.
- **No wall stands across a way people walk.** Where a walking line goes through a wall, the plan has
  a door it doesn't show, so the wall opens (`open_floor.py`). Nor is anything drawn that
  stands by itself inside a hall, long walls included. Walking lines are plainer too (`plainer.py`):
  no stubs into corners, and one way around open floor instead of two. The compiler stops if a line
  still runs through something solid, or if the tops of the walls would lie over a hall.
- **A door stands in a straight stretch of wall**, clear of its corners, which can be a step from
  where it's mapped. Where it's deep under the building, `porch` in `doors.json` says where the way
  to it goes in under cover.
- **A bridge goes with the storeys cut off below it.** Otherwise it would hang over the floor shown.
  Its floor numbers go too, and a route's dots there. Where two buildings touch there's no bridge to
  see, so no floor numbers either.
- **Changing floors is one movement.** Halfway up, the next floor closes over together with the outer
  walls it stands on. Then its own walls and stairs rise, and the floor below goes.
- **Labels and doors are in a separate view** over the scene, `CampusOverlayView`. The Metal
  layer presents with Core Animation's transaction, so the two can't drift apart. A flat marker can't
  be hidden by the scene, so `BuildingPicker.hides` works out whether a building stands between it
  and the camera.
- **Whatever hides the walker dissolves**, so navigation can pass under a bridge.
- **Every floor is in one mesh, in runs.** `scene.bin` says which indices are each floor, stair and
  bridge, so changing floors only changes which runs are drawn. Each building has a run of the
  outside's mesh too. The GPU cuts its triangles at the floor's height (`clip_distance`), which
  leaves a clean edge and, unlike throwing pixels away, lets it go on skipping whatever is hidden.
- **Stairs rise 1.7 m past the cut**, so they read as leading somewhere.
- **The ground is drawn without depth**, so a floor below it shows as a sunken model. Where its
  stairs go deeper still, an invisible cover beside the building hides them.
- **Nothing drawn has holes unless it might need them.** An Apple GPU skips whatever ends up
  hidden, but not behind anything that blends or can throw pixels away. So the inside is drawn in
  layers: the covers, then solid walls and floors, then the soft shade at the foot of the walls.
  Only what's between the camera and the walker, or a floor still arriving, takes the slower way.
- **Buildings out of the picture aren't drawn.** Close up, that's most of them.
- **Shadows are drawn again only when a floor changes**, and a frame that would look like the last
  one isn't drawn at all. The shadow map is turned to lie along the campus, which is long and narrow
  from the sun, so a texel is about 0.3 m on a map 2.7 km across. It reaches as high as the
  tallest scenery, 80 m, and the inside has a smaller map of its own.
- **Trains aren't part of `scene.bin`**, only their tracks are. `TrainLine` works out where each one is
  from the clock alone, and it has a mesh of three kinds of car that bend with the track, painted in
  the shader. With a train in view the scene is drawn at most 30 times a second, and less from far
  away, where one takes longer to move by a pixel. With none in view and nothing else moving, nothing is drawn. Trains have a soft
  shade of their own rather than a place in the shadow map, which would have to be drawn every frame.
- **Geese are picked when the app opens.** `scene.bin` has every place one could be: about 100 corners
  of roofs with a clear view toward the middle of campus, and over a thousand spots on lawns and ponds
  with nothing in the way. Each time the app is opened, `Geese` picks one corner and nine flocks at
  least 130 m apart, so there's rarely more than one in view. They're about twice as big as real ones, and the
  one on the roof more, or nobody would see them from up here. Like the trains, they have a mesh of
  their own, and a shade worked out in the shader. They stand still, so they cost no extra frames.
- **A place with a tower and low halls has a height for each part**, so a tap or a label doesn't take a
  courtyard house for part of the tower.
- **Shaders compile at launch** from source in the package, off the main thread, so building
  the app doesn't need Xcode's Metal toolchain.
- **A tap follows the line of sight** down through the buildings (`BuildingPicker`), because the
  ground under a tower's roof is some way behind the tower.

## Checking it

`tools/scene_preview` draws any view of the scene to a PNG on a Mac, in a moment. Looking at the
whole campus hides most mistakes in a trace. Every floor was checked at 95 m, about as close as
MapKit lets anyone zoom, and every exterior from four sides, beside an aerial view of the real building.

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
