<p align="center">
  <img src="docs/media/readme/hero.png" width="860" alt="WatPath. Every bridge. Every tunnel. An iPhone shows one corner of campus split down the middle: the Street Map in 3D on one side, the Path Map's corridors and bridges on the other.">
</p>

<p align="center">
  <b>The indoor map of the University of Waterloo, for iPhone.</b><br>
  See the corridors, bridges and tunnels inside 45 campus buildings, choose how much of a route you'd rather spend outside, and walk it before you go.
</p>

<p align="center">
  <a href="https://github.com/yutoc05/watpath/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/yutoc05/watpath/ci.yml?branch=main&label=CI&labelColor=1B1917" alt="CI"></a>
  <img src="https://img.shields.io/badge/iOS-26%2B-EAAB00?labelColor=000000&logo=apple&logoColor=white" alt="iOS 26 or later">
  <img src="https://img.shields.io/badge/Swift-6-EAAB00?labelColor=000000&logo=swift&logoColor=white" alt="Swift 6">
  <img src="https://img.shields.io/badge/maps-MapKit%20%C2%B7%20Metal-EAAB00?labelColor=000000" alt="MapKit and Metal">
  <img src="https://img.shields.io/badge/campus%20data-on%20device-EAAB00?labelColor=000000" alt="Campus data on the device">
</p>

<p align="center">
  <a href="docs/media/demo.mp4"><img src="docs/media/demo.gif" width="860" alt="A tour of WatPath: search, the Street and Path maps, directions from a pin inside the SLC, and walking the indoor route to DC"></a><br>
  <sub>A short tour, recorded in the Simulator. Click it for the <a href="docs/media/demo.mp4">full-quality video</a>.</sub>
</p>

## Waterloo, in January

Much of the main campus is joined up indoors. The SLC–MC bridge, the tunnel from Arts Lecture Hall to Tatham Centre and the bridge into E5 let you get between a lot of buildings without a coat. But you only learn they're there from someone who already knows, and map apps only know the way outside.

WatPath draws every one of them and routes you through them. The campus map and the router ship inside the app, so the Path Map and directions work with no signal, even in a basement corridor.

## Two maps, one camera

<p align="center">
  <img src="docs/media/readme/xray.gif" width="860" alt="Switching between the Street Map in 3D and the Path Map over the middle of campus, then turning the view">
</p>

The **Street Map** is a 3D illustration of campus over Apple Maps: every building in its own brick, glass or concrete, among its lawns, paths and trees, with its entrances marked as you come close. Tap a door or a building for its card, which ends with a story or two about the place.

The **Path Map** is the same campus cut open, with each building in a soft shade of its faculty's colors. Halls, bridges (gold) and tunnels (pale gray) are on show, stairs climb to the next floor, and the rooms you'd never walk through stay closed. Each building opens on the floor most people walk through. Zoom in and a small picker has the rest.

The two share one camera, so switching is like x-ray vision: a cut comes down through the buildings, and nothing else on screen moves.

## The whole network

<p align="center">
  <img src="docs/media/readme/network.png" width="860" alt="The Path Map of the whole campus: 45 buildings in soft shades of their faculties' colors, 14 bridges, 8 tunnels, 33 km of halls over every floor and 256 doors">
</p>

The map is compiled from OpenStreetMap and hand-curated lines. A hall is drawn only where its route is mapped, and a corridor never leaves its building: the compiler refuses one that does.

## Search that forgives typos

<p align="center">
  <img src="docs/media/readme/search.gif" width="860" alt="Searching for 'engineerign 5' finds Engineering 5 and opens its place card">
</p>

Search covers every building and entrance on campus. It ranks by prefix, word and edit distance, so "engineerign 5" still finds Engineering 5, and it knows the names people actually use: "Davis Centre" is DC, "Dana Porter" is DP, and E7 is PSE now. Anywhere off campus comes from Apple Maps. Before you type, it shows your recent places and the popular ones, and you can also drop a pin on either map.

## Directions that let you choose

<p align="center">
  <img src="docs/media/readme/directions.gif" width="860" alt="Directions to E5 from the Student Life Centre: three routes, each previewed on the map">
</p>

Every place card has **Directions**. It starts from where you are, and you can change either end: search for it, pick a recent place, or drop a pin on the map. In the Path Map, a pin slides to the nearest spot you can walk. You get up to four routes, each named for what it trades: Fastest, Balanced, Less outside and Most indoor. Each shows its time, its distance, how much of it is indoors, the buildings it passes through and the floors it climbs. Tap one to see it on the map.

<p align="center">
  <img src="docs/media/readme/route-choices.png" width="860" alt="The three routes from SLC to E5: Fastest, 7 minutes and 20% inside; Balanced, 8 minutes and 45%; Most indoor, 11 minutes and 100%">
</p>

Every floor is its own part of the graph, joined by stairs, so a route knows where it climbs and counts the time it takes. Each route it offers is the best one for some trade between minutes and minutes outside, so no route on the list is beaten on both.

## Walk the route with your thumb

<p align="center">
  <img src="docs/media/readme/navigation.gif" width="860" alt="Navigating from SLC to E5: dragging along the route indoors, looking around, then the Street Map fading in for the stretch outside">
</p>

Start a route and the map flies to its beginning, where a Canada goose waits on a dotted line. Drag down to walk forward and up to go back, and flick to cover ground. The camera turns through every corner by itself. Drag sideways to look around and it swings back when you let go, and pinch to zoom from 90 to 600 m. Where the route takes the stairs, the building opens at the next floor, and where it goes outside for 12 m or more, the buildings close up around you, and open again at the next door.

<p align="center">
  <img src="docs/media/readme/navigation-guide.png" width="860" alt="Navigation, annotated: the goose-to-flag progress bar, the dotted route, the arrival time, and the Street Map outdoors">
</p>

Indoors, GPS is often 10 to 30 m out and can't tell one floor from another, so the walk is yours to drive rather than a blue dot to chase.

## Under the hood

<p align="center">
  <img src="docs/media/readme/pipeline.png" width="860" alt="From map data to the app: OpenStreetMap and hand-curated lines, a Python compiler, one campus bundle and walking graph, and the Swift package and app">
</p>

- **One camera, measured.** MapKit owns the camera in both modes. A model fitted to MapKit's own projection predicts where every point lands on screen with an RMS error of 0.00003 pt on an iPhone 12, so the campus sits exactly over Apple's map, and keeps up with it to 0.4 pt while panning ([ADR-001](docs/adr/001-camera-architecture.md)).
- **A campus drawn from scratch.** A Metal renderer draws the 3D campus from MapKit's camera, in step with the labels and routes over it. The meshes are compiled from map data, and windows, bricks and floor tiles are drawn in the shader, so a wall is two triangles however many windows it has ([ADR-005](docs/adr/005-3d-campus.md)).
- **Routing that knows about floors.** Dijkstra over one graph: the halls of every floor, the stairs and bridges between them, and OpenStreetMap footpaths, joined at the doors. A sweep over how much a minute outside is worth finds the routes worth offering ([ADR-003](docs/adr/003-routing.md)).
- **Navigation that lets MapKit rest.** All motion lives in a rig of plain values with its own tests. While the Path Map covers the screen, MapKit is hidden and left alone, and it wakes 60 m before a stretch outside. That turned hitches of up to 383 ms into a few single dropped frames ([ADR-004](docs/adr/004-navigation.md)).

<p align="center">
  <img src="docs/media/readme/performance.png" width="860" alt="Measured on an iPhone 12: camera error 0.00003 pt, 0.4 pt between the 3D campus and Apple's map in a fast pan, 8.7 ms of GPU time a frame, 1 ms of the app's own work a frame">
</p>

## Running it yourself

You'll need Xcode 27 (iOS 26 SDK or newer), [XcodeGen](https://github.com/yonaskolb/XcodeGen) (`brew install xcodegen`), and Python 3.12+ with [uv](https://docs.astral.sh/uv/) for the data tools.

```sh
make project       # generate WatPath.xcodeproj from project.yml
make data          # compile data/ into build/CampusBundle
make plans         # trace the halls again, if you have the floor plans in data/private
make sim           # build and run in the Simulator
make test          # Python and Swift unit tests
make uitest        # UI flow tests in the Simulator
make demo          # record the tour and cut docs/media/demo.mp4 and demo.gif
make readme-media  # record the feature clips and draw this README's images
```

### On an iPhone, with a free Apple ID

1. Run `make project` and open `WatPath.xcodeproj`.
2. In the WatPath target, go to **Signing & Capabilities** and pick your Personal Team.
3. Copy `Config/Local.xcconfig.example` to `Config/Local.xcconfig` and put your team ID
   in it, so regenerating the project keeps it.
4. Run `make device`. On the first launch, trust the developer certificate on the phone:
   **Settings → General → VPN & Device Management**.

> [!IMPORTANT]
> Free provisioning runs out after 7 days. Run `make device` again to re-sign.

## Repository map

| Path | Contents |
|---|---|
| `App/` | The iOS app: SwiftUI shell, the map in both modes, and the overlay of labels, doors and routes |
| `Packages/WatPathKit/` | Platform-independent modules: `CampusGeo` (map projection, camera model, geometry), `CampusModel` (bundle types), `CampusSearch` (offline search, recents), `Routing` (walking graph, route search, directions flow, navigation), and `CampusScene` (the 3D campus and its Metal renderer) |
| `AppUITests/` | UI flow tests, and the scripted tours behind the demo and the clips above |
| `data/` | Map source data: hand-curated `campus/` and generated `osm/` |
| `tools/` | OSM importers, map and 3D scene compiler, `floor_plans/` for tracing halls from floor plans, `scene_preview/` for drawing the scene on a Mac, `pan_lag/` for measuring how well it keeps up with Apple's map, build and run scripts, and `demo/`, which records the tours and makes the video, clips and images |
| `design/` | The app icon, and in `readme/` the pages this README's images are drawn from |
| `docs/` | Plan, decision records, generated coverage report, survey checklist, and `media/` |

## Stack

| Layer | |
|---|---|
| App | Swift 6 with strict concurrency, SwiftUI, MapKit, Metal, Core Animation |
| Core logic | A Swift package, on Foundation alone apart from the renderer, tested with Swift Testing on macOS and Linux |
| Map data | Python, shapely, OpenCV and pytest, run with uv |
| UI tests and media | XCUITest, `simctl`, ffmpeg, headless Chrome |
| CI | GitHub Actions |

## What's next

- [x] Street Map, search and place cards
- [x] Path Map and the x-ray switch
- [x] Floor-aware routing and the route list
- [x] Scrub navigation
- [x] App icon, colors and the demo
- [x] The 3D campus, outside and in
- [x] Every floor and stair traced from floor plans, with a floor picker
- [ ] Check every door and connection on site
- [ ] Haptics and finishing animations
- [ ] Empty, error and permission states, and onboarding
- [ ] An accessibility audit and a performance pass
- [ ] The links through M4, when it opens in 2027

## Further reading

- [docs/PLAN.md](docs/PLAN.md): the plan, the scope and every decision so far
- [ADR-001](docs/adr/001-camera-architecture.md): the shared camera
- [ADR-003](docs/adr/003-routing.md): how routes are found
- [ADR-004](docs/adr/004-navigation.md): how navigation moves
- [ADR-005](docs/adr/005-3d-campus.md): how the 3D campus is drawn
- [docs/coverage.md](docs/coverage.md): what's mapped, building by building
- [docs/survey.md](docs/survey.md): the checklist for checking it on site

## Map data

Building shapes, entrances, footpaths, grounds and most indoor rooms come from [OpenStreetMap](https://www.openstreetmap.org/copyright), © OpenStreetMap contributors, under the ODbL. Halls, doors and stairs are traced from the University of Waterloo's floor plans, with Plant Operations' permission. The plans themselves aren't included.

The photos of entrances are from [Wikimedia Commons](https://commons.wikimedia.org) and [Mapillary](https://www.mapillary.com), cropped, with a few dark ones lightened. Each keeps its own open licence, listed with who took it in [`data/photos/credits.json`](data/photos/credits.json).

The stories on the place cards are retold in our own words, mostly from the university's own histories. Each links to its source, listed in [`data/campus/facts.json`](data/campus/facts.json).
