<p align="center"><img src="docs/media/readme/icon.svg" width="88" alt=""></p>

<h1 align="center">WatPath</h1>

<p align="center">A 3D map of the University of Waterloo with the roofs off.<br>For iPhone.</p>

<p align="center">
  <a href="docs/media/demo.mp4">Watch the tour</a> &nbsp;·&nbsp;
  <a href="https://github.com/yutoc05/watpath/releases/tag/v1.0">Version 1.0</a> &nbsp;·&nbsp;
  <a href="#how-its-built">How it's built</a> &nbsp;·&nbsp;
  <a href="#run-it">Run it</a>
</p>

<p><img src="docs/media/readme/hero.webp" width="100%" alt="The middle of campus from the air. On the left, whole buildings among lawns, trees and Laurel Creek. On the right, the same campus cut open to its halls, stairs and bridges, each building in its faculty's color."></p>

You can walk from the Student Life Centre to Engineering 5 through ten buildings without putting a coat on, if someone has shown you the way. Much of Waterloo's main campus is joined up like that, by 14 bridges and 8 tunnels, and the usual map apps send you out into the snow.

WatPath is a model of the whole campus that opens up to show you how to get through it, with directions that know which floor each bridge leaves from.

## Look inside

<p><img src="docs/media/readme/floors.webp" width="100%" alt="The Quantum-Nano Centre seen from outside. The walls come down to its first floor, then each floor up to the fifth is shown in turn, and the building closes again."></p>

The Street Map is campus from the outside, in its own brick, glass and concrete. Switch to the Path Map and the camera stays where it is while the walls come down.

Forty-five buildings open up, on 165 floors between them. Halls and stairs are on show, and the rooms you'd never walk through stay solid. A picker on the left changes floors.

## Find a room, pick a route, walk it

<table>
<tr>
<td width="33%"><img src="docs/media/readme/search.webp" alt="Typing e5 3101 into search finds Engineering 5. Its card has its floors, its doors and a story about the Sedra Student Design Centre."></td>
<td width="33%"><img src="docs/media/readme/choose.webp" alt="Directions from the Student Life Centre to Engineering 5. Three routes are listed, and tapping each one highlights it on the map."></td>
<td width="33%"><img src="docs/media/readme/walk.webp" alt="Dragging along a route: a goose crosses the bridge from SLC to MC, takes the stairs down, goes outside past the Davis Centre and arrives in Engineering 5."></td>
</tr>
<tr>
<td valign="top">Search takes a room number from your timetable, a building's old name, or just “gym”, and doesn't mind typos. Most place cards end with a story from campus history.</td>
<td valign="top">Up to four routes, from the quickest to the one that's least outside. Each shows its time, its distance, and the buildings and floors it goes through.</td>
<td valign="top">Drag down to walk and sideways to look around. The camera takes the corners. Buildings open at the floor you're on, and close when you step outside.</td>
</tr>
</table>

GPS can't tell one floor from another, so navigation doesn't rely on it: you move yourself along the route, on the way there or the night before. The campus map, search and routes are all stored in the app and work with no signal.

## Look closer

<table>
<tr>
<td width="33%"><img src="docs/media/readme/lookout.webp" alt="A Canada goose on the corner of Dana Porter Library's roof, looking out over the Biology greenhouses."></td>
<td width="33%"><img src="docs/media/readme/flock.webp" alt="Four geese on a lawn. The one in front has one leg."></td>
<td width="33%"><img src="docs/media/readme/train.webp" alt="An ION train comes out from under the bridge to Engineering 5 and pulls into the station."></td>
</tr>
<tr>
<td valign="top">One goose keeps watch from a different roof each time you open the app.</td>
<td valign="top">The rest are down on the grass, and one of them is the infamous one-legged goose.</td>
<td valign="top">The ION runs on its own tracks, and stops at its station.</td>
</tr>
</table>

## How it's built

Swift 6, SwiftUI, MapKit and Metal, with no third-party code in the app. Python tools turn map data and floor plans into the campus it draws.

### One scene over Apple's map

MapKit can't restyle its buildings, let alone cut them open, so WatPath draws its own over the top. The scene is about 720,000 triangles, compiled from map data. Windows, bricks and floor tiles are worked out in the shader, so a wall is two triangles however many windows it has. The streets around campus are in it too, and all of it loads at launch, so a fast pan never catches up with an empty tile. [How it's drawn →](docs/adr/005-3d-campus.md)

Everything has to land exactly where Apple's map does. MapKit doesn't document its camera, so WatPath's is fitted to 3,672 points measured from it, and agrees with MapKit to 0.00003 pt on an iPhone 12. That still left the campus sliding by up to 25 pt in a fast pan, because MapKit reports a new camera two frames before it shows one. Drawing two frames behind brought that under 1 pt. [How it was measured →](docs/adr/001-camera-architecture.md)

### From floor plan to hallway

A tracer reads the line work in the university's floor plans, fits each floor to the building's mapped outline, finds stairs by their rows of treads, and straightens the walls. A person chooses which spaces are halls.

What comes out is checked before it ships. The compiler stops if a hall leaves its building, if a route crosses something solid, or if a path meets the creek with no bridge.

### Routes worth choosing between

<p><img src="docs/media/readme/routes.webp" width="100%" alt="Three routes from the Student Life Centre to Engineering 5 over the Path Map: 7 minutes and 20% inside, 8 minutes and 45% inside, and 11 minutes and all inside. Dashes show where they're outside."></p>

Every floor is its own part of one walking graph, joined to the next by stairs that cost time to climb. The router searches it again and again, making a minute outside count for more each time, then drops any route that another beats on both time and shelter. From the SLC to E5, that leaves these three. Dashes are outside. [How routes are found →](docs/adr/003-routing.md)

### A camera on your thumb

A drag moves you along the route, and the camera follows a rounded copy of it, so corners don't jerk. While the Path Map covers the screen, MapKit is put to sleep, which leaves the GPU to the campus. It wakes 60 m before the route goes outside. [How navigation moves →](docs/adr/004-navigation.md)

## Run it

You'll need Xcode 27, [XcodeGen](https://github.com/yonaskolb/XcodeGen) and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/yutoc05/watpath
cd watpath
make sim       # compile the campus and open the app in the Simulator
make device    # or on a connected iPhone
make test      # the Python and Swift tests
```

`make device` works with a free Apple ID. Copy `Config/Local.xcconfig.example` to `Config/Local.xcconfig` and put your team ID in it. The first time, trust the certificate on the phone in **Settings → General → VPN & Device Management**. Apps signed this way stop opening after 7 days, until you run it again.

Where things are:

- [`App/`](App): the iOS app
- [`Packages/WatPathKit/`](Packages/WatPathKit): geometry, search, routing and the renderer, as a Swift package
- [`data/`](data): the campus itself, from doors and floors to brick colors and stories
- [`tools/`](tools): importers, the floor plan tracer, the compiler, and what made the pictures on this page
- [`docs/`](docs): [the plan](docs/PLAN.md), decision records, and [what's mapped](docs/coverage.md)

## Credits

Building shapes, doors, paths and streets are from [OpenStreetMap](https://www.openstreetmap.org/copyright), © OpenStreetMap contributors, under the ODbL. Halls, doors and stairs are traced from the University of Waterloo's floor plans with Plant Operations' permission, and the plans themselves aren't included.

Entrance photos are from Wikimedia Commons and Mapillary, under the open licences listed in [`credits.json`](data/photos/credits.json). The stories are retold from the sources in [`facts.json`](data/campus/facts.json).

WatPath is an independent student project, not an official University of Waterloo app.
