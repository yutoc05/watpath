# WatPath: Project Plan

*Status: version 1.0. Street Map, Path Map, search, routing and scrub navigation work, over a 3D campus with every building's own exterior and 165 floors traced from floor plans. Next is the door survey · Last updated 2026-12-29*

WatPath is an iPhone app for getting around the University of Waterloo main campus while staying indoors. It's closely modeled on *Toronto PATH Navigation* (Area 43 Labs). It has two map modes that share one camera, so switching between them feels like x-ray vision:

- **Street Map**: an illustrated 3D campus over Apple Maps, plus clickable building doors with photos.
- **Path Map**: the same campus cut open, one floor of each building at a time, showing the halls, stairs, bridges (gold) and tunnels (pale gray) you can walk through.

On top of the maps, the app finds several routes that trade speed against time outside. Navigation is a drag-to-scrub walkthrough of the chosen route.

---

## 1. Decisions

| Topic | Decision | Why |
|---|---|---|
| Device | iPhone 12 (A14, 4 GB RAM, 60 Hz) | It's the performance floor, so we budget for it. |
| Minimum iOS | **26.0** | Excludes almost nothing, and gives the Liquid Glass look of current Apple Maps. |
| Distribution | Free Apple ID ("Personal Team") | No paid account. The app expires 7 days after install, so it's re-signed weekly. There's no TestFlight. For interviews, use the phone itself plus a recorded demo video. |
| Language/UI | Swift 6 (strict concurrency), SwiftUI shell | Modern, and expected in interviews. |
| Street Map | MapKit with UIKit `MKMapView`, wrapped for SwiftUI | Needs frame-by-frame camera access and fine annotation control. |
| 3D campus | Our own Metal renderer over the map, with labels and routes in Core Animation ([ADR-005](adr/005-3d-campus.md)) | MapKit can't restyle or hide its own buildings, and its overlays can't keep up with fast moves. |
| Camera | MapKit owns gestures and the camera in both modes ([ADR-001](adr/001-camera-architecture.md)) | Its camera is modeled exactly (≤ 0.00003 pt RMS), so the x-ray switch costs nothing. |
| Data strategy | **Whole-campus skeleton first, then fill in detail** | Gives a working end-to-end app early. |
| Routing | One compiled graph with every floor in it ([ADR-003](adr/003-routing.md)) | Bridges join buildings at different floors, and it all has to work offline. |
| Backend | None. All data ships inside the app. | Nothing to host, and it works offline. |
| Out of scope | Live GPS follow-me navigation, Android, accounts, north campus, satellite campuses | Agreed scope. |

## 2. Campus scope

**In scope: 64 places**, in one piece of map: from Westmount Road in the west to Phillip Street in the east, and from University Avenue up to Columbia Street, with Columbia Lake Village to the west and CIF and OPT to the north. The line it ends at is `boundary` in `data/campus/campus.json`, and `leftOut` there is what's inside it but isn't part of student life: the corner of Phillip and Columbia Streets.

The 45 academic and shared buildings have their halls drawn on every floor. The other 19 can be found, tapped and routed to, but stay closed in Path Map: a residence's halls aren't anyone else's way through. The Field House counts as part of CIF, and the CIM block as part of DC.

| Group | Buildings |
|---|---|
| Core (38), halls drawn | EXP (Health Expansion), AL (Arts Lecture Hall), B1, B2 (Biology 1/2), BMH (B.C. Matthews Hall), C2 (Chemistry 2), CIF (Columbia Icefield, with the Feridun Hamdullahpur Field House), CPH (Carl A. Pollock Hall), DC (William G. Davis Computer Research Centre), DWE (Douglas Wright Engineering), E2, E3, E5, E6 (Engineering 2/3/5/6), PSE (Pearl Sullivan Engineering, formerly E7), EIT (Environmental & Information Technology), ERC (Energy Research Centre), ESC (Earth Sciences & Chemistry), EV1, EV2, EV3 (Environment 1/2/3), HH (Hagey Hall), LHI (Lyle S. Hallman Institute), DP (Dana Porter Library), M3 (Mathematics 3), MC (Mathematics & Computer), ML (Modern Languages), NH (Needles Hall), OPT (Optometry & Vision Science), PAC (Physical Activities Complex), PAS (Psychology, Anthropology & Sociology), PHY (Physics), QNC (Quantum Nano Centre), RCH (J.R. Coutts Engineering Lecture Hall), SCH (South Campus Hall), SLC (Student Life Centre), STC (Science Teaching Complex), TC (Tatham Centre) |
| East Campus (7), halls drawn | EC1–EC5 (East Campus 1–5), ECH (East Campus Hall), AVR (the AVRIL autonomous vehicle lab) |
| Residences (10), closed | V1 (Student Village 1), REV (Ron Eydt Village), MKV (William Lyon Mackenzie King Village), TH (Tutors' Houses), MHR (Minota Hagey Residence), UWP (University of Waterloo Place), CMH (Claudette Millar Hall), NEWRES (the new residence by CPH), CLN, CLV (Columbia Lake Village North and South) |
| University colleges (5), closed | STJ, SJ2 (St. Jerome's), REN (Renison), CGR (Conrad Grebel), UTD (United College) |
| Services (3), closed | FED (Federation Hall), GH (Graduate House), HS (Health Services) |
| Transit (1) | ION (University of Waterloo Station) |

**Drawn, but with no name and nothing to tap:** Icon, Society 145, the WCRI and Rez-One buildings, the shops of University Plaza and the plaza east of Phillip Street, GSC, CSB, COM, the University Club, the bus station, and whatever else stands inside the boundary.

**Out of scope:** the north campus other than CIF and OPT, and the satellite campuses.

**Known campus changes:**
- The DC–MC and MC–M3 bridges were demolished in December 2024 for M4. M4 opens in 2027 and will restore those links. Until then, M4 is excluded and the links are absent.
- The new residence at 155 University Avenue West opens in 2027, with a bridge to CPH. It's drawn finished. NEWRES is our own code for it, until the university gives it one.
- E7 was renamed PSE in November 2025, so search treats "E7" as an alias.

The inventory lives in `data/campus/inventory.json`, so adding a building later is a data change, not a code change.

## 3. Features

### 3.1 Street Map
- [x] Full-screen Apple map with the 3D campus over it: every building with its own shape and materials, with lawns, paths, water and trees ([ADR-005](adr/005-3d-campus.md)). It ends in a clean line, mostly along the roads around campus, and every road and parking lot is all on one side of it. The city around it is plain, in Apple's colors, with its streets named, and is all there however fast the map moves. Pan, pinch-zoom, rotate and two-finger tilt, all native.
- [x] The map opens tilted by 45°, so buildings stand up from it.
- [x] ION trains run through campus and stop at the station, one each way every three minutes. They're for fun, and keep to no real timetable. One stands still at the station with Reduce Motion or Low Power Mode on.
- [x] Laurel Creek runs through campus between its banks, with every bridge over it drawn the way it really looks.
- [x] The map moves to a picked place at once, and a finger on it takes over at any point on the way.
- [x] Canada geese, somewhere else every time the app is opened: one looking out over campus from the corner of a roof, and a few small flocks on lawns and ponds, with one goose among them that has only one leg.
- [x] Compass (only appears when rotated), 2D/3D toggle, locate-me (blue dot, follow, heading). When location isn't allowed, that button says so and offers Settings.
- [x] Door markers, only where they're useful: within 300 to 400 m of the camera, and only those it can see, so none shows through a building. One look for every way in, a white door on black, and gold for the one that's picked. The doors of a selected building show from further off. Doors that only lead out aren't marked: they're on their building's card, and marked once picked there.
- [x] Tapping a door opens a place card with its name, building, floor, whether it's step-free, and photos with their credits. Whatever isn't known is left out.
- [x] Tapping a building opens its place card: name, code, aliases, every floor, its entrances, the doors that are only exits, and "Did you know?", a few things about it that most students haven't heard. Each fact links to the page it's from. A place nobody has written anything reliable about has none.
- [x] Dragging a card down shrinks it to its smallest size but never closes it. That's what its X is for.

### 3.2 Path Map
- [x] **The same 3D campus, cut open** ([ADR-005](adr/005-3d-campus.md)): a cut comes down through the buildings and leaves their halls, stairs and bridges on show, at their real heights. Below the cut a building looks just as it does in the Street Map, only darker. Everything that isn't on the way anywhere, like classrooms, stays closed.
- [x] **Floors.** Each building is cut open at one floor, at first the one most people walk through. Zooming in on a building or selecting it brings up a small picker with the rest of its floors. Stairs rise past the cut to the floor above, and go down through the one below.
- [x] Halls have floors and walls in a soft shade of their building's faculty color. Bridges are gold and tunnels pale gray, outside buildings only.
  - **A hall exists only where a route is mapped**, in `plans.geojson`, traced from UW's floor plans. A building with no plan would show OSM's indoor rooms and the corridors in `lines.geojson` instead, on one floor. A connection with no mapped route isn't drawn. `docs/coverage.md` lists those, and where each building's inside comes from.
  - Widths are real in every building, to a step or so. Without a plan, a corridor is assumed to be 3.2 m wide.
  - **Walls are plain.** Columns, recesses, jambs and bits of partition are left out, since nobody finds their way by them, and no wall stands across a way people walk.
  - Corridors stay inside buildings: the compiler rejects one that doesn't. Every corridor leads to a bridge, a tunnel, a door or an adjoining building.
  - Where OSM drew a bridge as a thin arm of a building's outline (E3's E5 bridge, SLC's MC bridge and others), the arm is cut out, so a bridge is only drawn once.
  - A bridge's sides are the color they are in Street Map, where each one is drawn the way it really looks and ends at the walls it meets.
  - Where two buildings touch (B1–ESC, CPH–DWE), their halls run straight on into each other, with no bridge between them.
- [x] Halls and stairs traced from UW's floor plans in all 45 buildings that have their halls drawn (`make plans`).
- [x] The floor(s) a bridge or tunnel meets are labeled at its two ends.
- [x] The same gestures and controls as Street Map. One exception: one-finger pans are ours, 1:1 with the finger and with no glide on release, since MapKit's fling momentum can't be switched off.
- [x] Door markers never take touches: a drag that starts on one moves the map, and the map's tap handler hit-tests them. They give way to labels, floor numbers and each other.
- [x] A building label (code, plus the full name when zoomed in) that stays upright and readable and avoids overlapping other labels.
- [ ] Line fixes as they're checked on site.

### 3.3 Mode switch
- [x] One tap switches modes with a cross-fade of ≤ 250 ms. **The camera does not move.**

### 3.4 Search (both modes)
- [x] A top search bar. Results come from our own index (buildings with aliases like "Dana Porter" → DP, "E7" → PSE and "Davis Centre" → DC, and doors), merged with Apple's `MKLocalSearchCompleter` results for anything else within about 15 km.
- [x] A room number finds its building ("MC 4045"), without saying which floor it's on, since the plans' room numbers haven't been read. So does what's inside a building, like the gym or co-op (`within` in the inventory).
- [x] Ranking tolerates typos (prefix, token and edit-distance scoring).
- [x] **Popular Locations** (curated) and **Recent** places (saved on the phone, newest first, de-duplicated).
- [x] The keyboard drops the moment you leave the search, by any route, rather than after the panel slides away.
- [x] **Choose on map**: a pin fixed at screen center, a live lat/long readout, and a confirm button, with the Street/Path toggle and the floor picker still there. In Street Map the pin goes anywhere. In Path Map it's indoors, on the floor that's showing: let go of it out in the black and it slides to the nearest walkable point.

### 3.5 Directions
- [x] Every place card has a **Directions** button. It turns the search bar into two fields, the start and the destination, the way Google Maps does.
- [x] The start is **your location** if you're on or near campus, and the routes come up right away. Anywhere else, it's left to choose.
- [x] Tapping a field searches for that stop. Before you type, the start offers **Your location**, **Choose on map** and **Recent**, and the destination offers **Choose on map** and **Recent**. A pin starts on the place it's replacing.
- [x] A button swaps the two. Going back from a search or a pin leaves the routes as they were.
- [x] A route list of up to 4 genuinely different routes. Each shows: total minutes, total distance, % inside (as a small bar), inside length, outside length, the buildings it passes through, floors to change, and a label (Fastest / Balanced / Less outside / Most indoor, or Best route when there's only one).
- [x] Selecting a route previews it on both maps, with the camera framing the whole route and buildings open at the floors it uses. Door markers step aside while a route is on show.
- [x] The routes scroll inside the card under a fixed header, so the map stays in view.
- [x] The Street/Path toggle, the floor picker and the map's buttons stay below the two fields, and move back up when directions end.
- [x] A **Start** button on each route.

### 3.6 Navigation (scrub mode)
- [x] Start flies to the route start on the Path Map, with the route drawn as a dotted gold line, a Canada goose standing on it, and a red flag at its end.
- [x] A vertical drag anywhere scrubs along the route: drag **down = forward**, drag **up = back**, with flick momentum. The camera follows the route through turns. The user never has to move the camera by hand, and can't: the map's own gestures are off.
- [x] A horizontal drag turns the camera around the goose, and a pinch zooms, with the goose staying put on screen. A drag does one or the other, settled by which way it first moves. Lifting the finger swings the camera back to straight ahead, carrying on first if the turn was flicked.
- [x] Top progress bar: a goose moves toward a red flag.
- [x] Bottom ETA card: arrival time, minutes and distance remaining, an End button. At the end of the route it says you've arrived, until you scrub back.
- [x] Buildings change floors as the goose takes the stairs, and the route is drawn at the height it's walked.
- [x] Buildings close up for outdoor stretches of 12 m or more, and open again after. Whatever stands between the camera and the goose dissolves.
- [ ] Holds 60 fps on iPhone 12. The 3D campus is close: 3–4% of refreshes come a frame late while the map moves ([ADR-005](adr/005-3d-campus.md)).

### 3.7 Look and demo
- [x] The app icon is a hallway that turns three corners, which makes a W, and ends in the head of a Canada goose, in white and the University's gold on black. Its source is `design/app-icon.svg`. It was picked on 2026-12-29. The wordmark is in Quicksand.
- [x] The University of Waterloo's [own colors](https://uwaterloo.ca/brand/how-express-our-brand/colour). Gold and black mark the way: the picked route, the main buttons, the progress bar, doors, bridges and stairs. Each building's floors on the Path Map are in its faculty's or college's colors, toned down to a quarter of their vibrancy (`vibrancy` in `looks.json`) so the route stands out, and so are its icons in lists, its floor picker and its label while navigating. What the whole university shares is gold and gray, tunnels are pale gray, and the pin, the End button and your location keep the colors iOS gives them.
- [x] One recorded tour (`make demo`). A UI test (`AppUITests/DemoTour.swift`) finds a room in E5, looks around the building and walks there from the SLC while the Simulator records. `tools/demo/make_video.py` trims the waits and adds a flight over campus, captions and the icon at the end. Debug builds draw a circle under each finger when launched with `-showTouches`, so the recording shows the gestures.
- [x] The README's pictures (`make readme-media`), in `docs/media/readme`. The wide ones are drawn by the app's own renderer, through `tools/scene_preview`, and the phones are cut from the tour. The routes from SLC to E5 come from the real router (`RoutingTests/ReadmeRoutes`), so rerunning it keeps them true.

## 4. Architecture

```
┌──────────────────────────── SwiftUI app shell ────────────────────────────┐
│ Search · Mode switch · Map controls · Sheets (search/place/routes)        │
│ AppModel (@Observable) · DirectionsFlow (state machine)                   │
└───────────────┬────────────────────────────────────────┬──────────────────┘
                │                                        │
     CampusMapController (UIKit)                     Search · Routing
  ┌─────────────┴───────────────────┐                    │
  │ CampusOverlayView (labels,      │◀── camera model ───┤ (camera each frame)
  │   doors, routes; no touches)    │                    │
  │ CampusSceneView (3D campus,     │                    │
  │   Metal; no touches)            │                    │
  │ MKMapView (owns gestures and    │                    │
  │   the camera in both modes)     │                    │
  └─────────────────────────────────┘                    │
              ▲                                          ▲
              └──── CampusModel (loads CampusBundle) ────┘
                              ▲
           tools/compiler (Python) builds the bundle from data/ (GeoJSON)
```

**Coordinates:**
- **Source data:** WGS84 lat/long in GeoJSON.
- **`MapPlane`:** MapKit's own projection, a local Web Mercator plane centered near MC and scaled to meters there. True east/north meters would drift about 2 m from MapKit's drawing at the edge of campus.
- **Route lengths** are true meters, computed by the compiler. On campus they differ from plane distances by at most about 0.2%.
- **Floors** are named **per building**, as signed: MC's floor 3 meets QNC's floor 2, and C2's basement meets MC's floor 1. Each connection end names its building and floor(s). Heights are worked out from those (`heights.py`): a bridge is level, so the floors it joins are at one height, and the rest fit under their roofs.

**Modules** (one local package, `Packages/WatPathKit`):

| Module | Contents |
|---|---|
| `CampusGeo` | `MapPlane`, MapKit camera model, `LineProjection`, polygon geometry. Runs on Linux, so CI is cheap. |
| `CampusModel` | Data types and bundle decoding. Runs on Linux. |
| `CampusSearch` | Local index and typo-tolerant ranking. |
| `Routing` | Walking graph, search, snapping, route lists, `DirectionsFlow`, and navigation's `NavigationRig`. Runs on Linux, heavily tested. |
| `CampusScene` | The 3D campus: `scene.bin`, its camera, which floors are open (`Cutaway`), tap picking and the Metal renderer. All but the renderer runs on Linux. |
| App target | SwiftUI features, `CampusMapController`, `CampusSceneView`, `CampusOverlayView`. |

**`DirectionsFlow`** is an explicit, unit-tested state machine. It's generic over the place type, so it runs without a screen:

```
idle → choosingStops → findingRoutes → routes | noRoutes

from any of those, to change either stop:
    → searching(stop) ⇄ pickingOnMap(stop) → findingRoutes

routes → navigating ⇄ arrived
```

**Performance budget (iPhone 12):**

| Metric | Target |
|---|---|
| Frame rate | 60 fps during pan and zoom in Path mode, and during scrubbing |
| Launch | ≤ 1.5 s from cold launch to an interactive map |
| Memory | ≤ 400 MB |
| App size | ≤ ~80 MB. Photos are 1600 px wide at most, about 200 KB each. |

Measure on the phone, with Instruments' Animation Hitches as well as app timers: neither the GPU's cost nor the render server's shows up in the app. Keep recordings few, and let each one finish saving, which can take over a minute: they leave data on the phone, and filled its storage twice.

## 5. Data

### 5.1 Sources
- **OpenStreetMap:** building outlines and 3D parts, entrances, bridges and tunnels, indoor rooms, and the ground and trees. License is ODbL. The app shows "© OpenStreetMap contributors", and `data/` is licensed ODbL, apart from the photos.
- **Plant Operations' floor-plan index** (uwaterloo.ca/plant-operations/floor-plans): the public list of each building's floors, recorded as `floors` in the inventory. EXP isn't listed, and has BMH's floors.
- **UW floor plans:** 149 sheets, downloaded with a student sign-in. Plant Operations lets this project use them as long as the documents themselves aren't made public, so they stay in `data/private/` (gitignored). What's traced from them is in `plans.geojson`.
- **Entrances:** which floor each opens on comes from the floor plans, and whether it's step-free from the university's accessibility pages, OpenStreetMap and the plans. Every mapped entrance is checked against the plans, and every outside door on the plans against the map, in the buildings that have one: `doors.json` adds the doors OpenStreetMap lacks, moves the ones it has in the wrong spot, and hides the ones that aren't there. Doors of a single room, loading docks and gym fire exits are left out.
- **Photos of entrances:** Wikimedia Commons and Mapillary, only under open licences, each credited in `data/photos/credits.json` and on its card. The compiler stops at a photo with no credit.
- **On-site survey:** verify every door and connection, and photograph the entrances that have no picture yet.

### 5.2 Files

Hand-authored and generated files are kept apart, so re-importing from OSM never overwrites hand edits:

```
data/
  campus/campus.json        # map origin, the boundary the 3D campus ends at, and what's left out inside it
  campus/inventory.json     # in-scope buildings: code, names, aliases, what's inside, priority, OSM match, floors, label
  campus/popular.json       # curated Popular Locations
  campus/facts.json         # what the cards tell about a building, and the page each fact is from
  campus/doors.json         # hand edits to doors, plus doors OSM lacks
  campus/connections.json   # hand edits to bridges/tunnels/links, plus ones OSM lacks
  campus/lines.geojson      # where bridges and tunnels run, how wide they are, and whether that's from OSM or the floor plans
  campus/plans.geojson      # GENERATED by tools/floor_plans: halls, doors, stairs and walking lines on every floor
  campus/exteriors.json     # the outside of every building, as blocks, roofs and details
  campus/bridges.json       # the outside of every bridge
  campus/surroundings.json  # the other buildings around them, lots and trees OSM lacks, and paths that building work has moved
  campus/outlines.geojson   # outlines OSM has wrong, corrected
  campus/creek.json         # how wide Laurel Creek is, and the bridges over it
  campus/beyond.json        # Apple's colors, the ION stops, and the map tiles covered, for the city around campus
  campus/train.json         # which rails the trains run on, and where they stop
  campus/looks.json         # the 3D campus's materials and colors
  osm/buildings.geojson     # GENERATED by tools/osm_import: building outlines and level counts
  osm/entrances.geojson     # GENERATED: public entrances on in-scope outlines
  osm/connections.geojson   # GENERATED: bridges, tunnels and links reaching two or more in-scope buildings
  osm/footpaths.geojson     # GENERATED: outdoor ways open to pedestrians
  osm/beyond.geojson        # GENERATED: buildings, streets and parks around campus
  osm/parts.geojson, surroundings.geojson, landscape.geojson, rooms.geojson  # GENERATED by import_scene.py, for the 3D campus
  photos/<door-id>/         # door photos, cropped to 16:9, and credits.json beside them: who took each, and its licence
  private/floor-plans/      # gitignored: UW's plans, and halls.json, which says what's a hall on each
```

### 5.3 Map compiler (`tools/compiler`, Python + pytest)

`make data` compiles `data/` into `build/CampusBundle`. It validates the inventory, applies hand edits to doors and connections, names each door after the hall it's on, attaches `lines.geojson` to connections (`lines.py`), rejects any corridor that leaves the buildings, assigns floors and their heights (`floors.py`, `heights.py`), cuts bridge arms out of building outlines (`arms.py`: parts narrower than 6 m, found by morphological opening, that a bridge runs along), finds the dividers between buildings that touch (`dividers.py`), makes the walls inside plain and opens them wherever people walk (`open_floor.py`, `smooth.py`), and builds the walking graph (`graph.py`), which goes in its own file, `graph.json`, so it doesn't slow launch. Last, it builds the 3D campus (`scene.py`), closing each building where a floor cuts it off (`scene_shell.py`), and the city around it (`scene_beyond.py`) into `scene.bin`. `tools/scene_preview` draws any view of that to a PNG on a Mac (`--size 900x470` for a wide one).

It also writes two generated docs: `docs/coverage.md`, each building's progress and what routing can't reach yet, and `docs/survey.md`, the checklist of every unverified door and connection, with map links.

The output is deterministic. The Xcode build only *checks* that the bundle's source hash matches `data/`, and fails with a "run `make data`" message if not. Xcode never runs Python.

### 5.4 Detail tiers

| Tier | Contents | Goal |
|---|---|---|
| **0: Shells** | Outline, floors, label | All 64, done |
| **1: Connectivity** | Every public door verified on foot, every bridge and tunnel | All 64, on site |
| **Later** | A photo of every door, named places, room numbers as destinations | Ongoing |

**Survey routine, per building:** check it on the phone, walk it, record doors and connections in `data/campus/`, take one wide photo of each door from outside, then `make data`.

## 6. Routing

The decisions, and why, are in [ADR-003](adr/003-routing.md).

- **Graph:** built by the compiler (`graph.py`) into `graph.json`, about 6,200 nodes and 8,000 edges, on 165 floors.
  - **Indoors:** the floor plans' walking lines, or `lines.geojson` in a building without a plan. Lines share exact vertices, so they split cleanly at every junction, and only on the same floor.
  - **Between floors:** stairs, where the plans have them. Without plans, stairs right where a connection comes in upstairs.
  - **Outdoors:** footpaths imported from OSM, keeping only the largest connected network.
  - **Doors:** on a floor with a plan, each is reached from the nearest walking line around corners, over floor the Path Map shows open. If only rooms lead to a door, its way in is left out. Elsewhere, and outdoors, a door joins the nearest corridor or footpath in a straight line, if that stays inside the building and out of others. Exits and stairwell doors may be locked from outside, so they let people out but not in, and none is used if it's far from every hall on its floor: it leaves from rooms the map doesn't show.
  - **Between buildings:** where a corridor crosses into the next building, each side gets its own node, joined by a zero-length link between the floors that meet.
  - **Arrival:** a building with lines has one arrival point, the nearest point on them to its middle. A building without lines is reached at any of its doors.
  - Nodes carry a height, and indoors a building and floor. Edges carry true length (m), kind (`corridor`, `stairs`, `door`, `bridge`, `tunnel`, `link`, `outdoor`), and for stairs, how many storeys. Closed connections are left out.
- **Floors:** every floor has its own nodes, so stairs are edges like any other and the search is plain Dijkstra. A pin is on the floor its building is open at.
- **Time model (`TimeModel`):** walking at 1.3 m/s, 15 s per storey, 5 s per door. All constants live in that one file.
- **Multiple routes:**
  1. Run Dijkstra with cost = `t_inside + λ·t_outside`, for λ ∈ {1, 1.25, 1.5, 2, 3, 5, 10, 50}.
  2. Drop routes more than 1.6× the fastest (or 2 minutes longer, on short walks).
  3. Remove routes beaten on both total time and outside length (keep the Pareto front).
  4. Keep the fastest and the most indoor, and any other that shares under 80% of its length with those or spares at least 30 m outside.
  5. Label them. One route is "Best route".
- **Endpoints:** a pin joins the nearest edge through temporary attachments to that edge's ends, so the graph itself never changes. A pin in a building with no lines joins that building's doors. Farther than 300 m from anything walkable, a place is off the map.
- **Metrics:** totals of distance, time, inside and outside length are summed along the walk, including the stretch from a pin to the graph. % inside = inside / total distance.
- **Tests:** small hand-built graphs with known answers, and checks on the real campus that re-run on every data change: every building reaches every other, every door is reachable, no listed route is beaten on both measures, the first route is truly the fastest, and the routes along the main spine stay indoors.

## 7. Navigation

The decisions, and why, are in [ADR-004](adr/004-navigation.md). All of this but the drawing is plain values in `Routing` (`NavigationRig`), tested without a screen. Every constant lives in `NavigationTuning`.

- **The route:** `RouteTrack` turns a distance s along the route into a spot on the map, its height, and the floor each building should be open at. The dotted line follows the route exactly. The camera follows a rounded copy (a centripetal Catmull-Rom spline through points 6 m apart), read by step and not by length, so the two can't drift apart.
- **The dots** are placed every 3.5 m along the route and projected each frame, so they stay put as the camera moves. A dash pattern would slide along the line.
- **Drag input:** Δs = Δy·k, where k is the ground the finger drags past the walker times a gain of 1.5, with drag down moving forward. Flicks coast and slow down as a `UIScrollView` does, up to 150 m/s, and a finger coming down catches them. s is clamped to [0, L].
- **Camera aim:** the walker stays 60% of the way down the screen. The camera faces the direction of `P̃(s+8 m) − P̃(s−4 m)`, eased with a critically damped spring (6 rad/s), so corners never snap. A user's turn sits on top of that, on a slower spring (4 rad/s) that takes over from the finger's speed when it lifts.
- **Camera position:** pitch 70° and distance 130 m. MapKit's long lens flattens perspective, so that looks less steep than it sounds. A pinch moves the camera between 90 m, near MapKit's closest ([ADR-001](adr/001-camera-architecture.md)), and 600 m, past which MapKit flattens steep pitches by itself.
- **Progress and ETA:** progress = s/L. Each stretch of the route knows how long it takes, including its doors and stairs, so time remaining comes from the time model at s. Arrival = now + time remaining.
- **Where the walker is:** a small label under the progress bar says the building and floor, the floors a stair joins, the bridge or tunnel, or "Outside" (`RoutePlace`). Flights in a row are one climb, and anywhere the route only is for under 4 m, like a landing, isn't named.
- **Outdoor stretches:** the buildings close up again, with Apple Maps around them. That's free because the camera is shared. MapKit sleeps while nobody can see it, and wakes 60 m before a stretch.
- **Tests:** the track, motion, spring, flight and rig each have unit tests, and the flow has UI tests. Real walks check that the camera never falls behind the walker.

## 8. Repository and practices

```
watpath/
  project.yml            # XcodeGen: the project is reviewable YAML, no hand-edited .pbxproj
  Config/                # xcconfig; Local.xcconfig (gitignored) holds your signing team
  App/                   # app target
  AppUITests/            # UI flow tests
  Packages/WatPathKit/   # CampusGeo, CampusModel, CampusSearch, Routing, CampusScene
  data/                  # source data (ODbL); data/private/ gitignored
  tools/compiler/        # Python map compiler + tests
  tools/osm_import/      # OSM importer + tests
  tools/floor_plans/     # traces halls from floor plans + tests
  tools/pan_lag/         # measures how far the campus trails Apple's map in a recording
  tools/demo/            # records the tour, cuts the demo video and makes the README's pictures
  design/                # app icon source
  docs/                  # this plan, decision records, generated coverage and survey, media
  Makefile               # make project · data · plans · test · uitest · sim · device · demo · readme-media
```

- **Tests:** Swift Testing for packages, XCUITest for the main flows, pytest for the tools.
- **CI (GitHub Actions):** the Linux-compatible packages, the tools and the data. macOS runners have limited free minutes on private repos.
- **Logging:** `os.Logger`, with categories per subsystem.
- **Accessibility:** VoiceOver labels on every control, Dynamic Type, Reduce Motion (cross-fades replace camera flights).
- **Decision records:** one short ADR per major decision.

## 9. Phases

| Phase | Deliverables | Exit criteria |
|---|---|---|
| **Street Map** ✅ | Map and controls, door markers, place cards, search, Popular, Recents, choose-on-map | Every building searchable, every known door tappable |
| **Path Map** ✅ | Compiler, Path Map, lines, floor numbers, labels | Switch modes anywhere on campus without the camera moving |
| **Routing** ✅ | Footpaths, graph, `Routing` package and tests, DirectionsFlow, both origin flows, route list | Any door or building to any other gives plausible, distinct routes with correct metrics |
| **Survey** | Tier 1 for all 64 (`docs/survey.md`), then line fixes. Runs alongside the rest, on site | Every door and connection verified |
| **Navigation** ✅ | Scrub gesture and momentum, camera rig, dotted route, progress bar, ETA card, arrival | 60 fps scrub along a route through 3 or more buildings: **app complete end-to-end** |
| **3D campus** | ✅ Every exterior, every floor, stairs, the floor picker, and navigation that changes floors. Measured on the phone. Still to do: the last late frames | 60 fps on iPhone 12 |
| **Polish** | ✅ App icon, colors, demo video, large text, and what shows when there's nothing to find, no route or no location. Still to do: haptics, onboarding, a full accessibility audit | No known crashes; meets the performance budget; demo video recorded |

## 10. Risks

| Risk | Likelihood | Mitigation |
|---|---|---|
| A MapKit update changes its camera | Medium | `MapKitFidelityTests` pins the model against recorded MapKit output |
| Indoor location is inaccurate (Wi-Fi, ~10–30 m, no floor) | Certain | Show an accuracy halo, and never guess the floor; navigation is scrub-based anyway |
| Campus changes (M4 in 2027, construction closures) | Certain | Data versioned in git; a `closed` flag on connections; recompile |
| UW's plan documents get published | Low | They stay in `data/private/`, which git ignores |
| 7-day free signing expiry | Certain | Weekly re-sign; demo video as backup for interviews |
| Looking like a copy of the original | Low | Own name, branding and icon; no UW logos |
