"""What's around campus: a plain version of the city, in Apple's colors, from OSM.

Our campus is drawn over Apple's map, so Apple's gray buildings can't be put behind it or in front of
it: one behind sticks out, and one in front is cut off where our ground begins. So there are none of
Apple's near campus. A tile overlay takes the place of Apple's map there, which keeps Apple's labels,
and the buildings are ours, in the same scene as campus.

The app draws the ground (`land`) as those tiles. The buildings (`add_neighbors`) get lower toward the
edge of them, and the last stretch is flat. Nothing of Apple's past the edge is tall enough to reach
over it, so nothing there overlaps anything of ours."""

from __future__ import annotations

import math

import shapely
from scene_buildings import massing
from scene_mesh import MapFrame, Mesh, rgb
from shapely.geometry import Point, Polygon, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

# The farthest MapKit tilts is 75°, and there a building hides the ground this many times its height behind it.
REACH = math.tan(math.radians(75))
# Meters of flat ground inside the edge, enough for a building of 94 m, and how far in buildings reach their full height.
FLAT = 350.0
RISE = 250.0
# MapKit draws Apple's buildings from tiles of up to this zoom level, and leaves one out only if ours cover all of it.
ZOOM = 14
# Storeys here are taller than ours, to match how Apple stands them up. Most of what OSM has no height for is houses.
STOREY = 3.6
UNKNOWN_LEVELS = 2
# Sheds and the like only add clutter.
SMALLEST = 30.0
WIDTHS = {
    "motorway": 14.0, "motorway_link": 8.0, "trunk": 14.0, "trunk_link": 8.0, "primary": 17.0, "primary_link": 8.0, "secondary": 17.0, "secondary_link": 8.0,
    "tertiary": 11.0, "tertiary_link": 7.0, "service": 4.0,
}
STREET = 8.0
# A main street is this wide for every lane, and once more for its sides.
LANE = 3.4
# How far its edge shows on each side.
EDGE = 0.5
# The city is drawn in squares this many meters across, and only the ones in the picture.
CELL = 400.0
MAIN = {f"{name}{link}" for name in ("motorway", "trunk", "primary", "secondary") for link in ("", "_link")}
GREENS = ("field", "grass", "wood", "pitch", "water")


def tile_corner(x: float, y: float) -> tuple[float, float]:
    count = 1 << ZOOM
    return x / count * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / count))))


def on_tiles(lon: float, lat: float) -> tuple[float, float]:
    count = 1 << ZOOM
    return (lon + 180) / 360 * count, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * count


def zone(tiles: dict, frame: MapFrame) -> Polygon:
    """The ground the tiles cover, on the map plane."""
    west, north = frame.point(tile_corner(tiles["west"], tiles["north"]))
    east, south = frame.point(tile_corner(tiles["east"] + 1, tiles["south"] + 1))
    return box(west, south, east, north)


def validate(tiles: dict, patch: Polygon, frame: MapFrame) -> list[str]:
    around = zone(tiles, frame)
    if not around.contains(patch):
        return ["the tiles don't cover campus"]
    gap = patch.distance(around.exterior)
    return [f"the tiles end {gap:.0f} m from campus, and it takes {FLAT + RISE:.0f}"] if gap < FLAT + RISE else []


def cells(around: Polygon) -> list[Polygon]:
    west, south, east, north = around.bounds
    columns, rows = math.ceil((east - west) / CELL), math.ceil((north - south) / CELL)
    return [box(west + i * CELL, south + j * CELL, min(west + (i + 1) * CELL, east), min(south + (j + 1) * CELL, north)) for i in range(columns) for j in range(rows)]


def run(mesh: Mesh, start: int) -> dict:
    """What was added to the mesh since `start`, and the box it's in: west, south, east, north and top."""
    corners = [mesh.vertices[i][0] for i in set(mesh.indices[start:])]
    xs, ys, zs = zip(*corners)
    return {"start": start, "count": len(mesh.indices) - start, "box": [round(v, 1) for v in (min(xs) - 0.1, min(ys) - 0.1, max(xs) + 0.1, max(ys) + 0.1, max(zs))]}


def add_neighbors(mesh: Mesh, beyond: dict, patch: Polygon, frame: MapFrame) -> list[dict]:
    """The buildings, a cell of the city after another, so the app can skip what's out of the picture."""
    around, color = zone(beyond["tiles"], frame), rgb(beyond["colors"]["roof"])
    edge = around.exterior
    west, south, *_ = around.bounds
    standing: dict[tuple[int, int], list] = {}
    for f in beyond["features"]:
        if f["properties"]["kind"] != "building":
            continue
        shape = frame.polygon(f["geometry"]["coordinates"]).simplify(0.4)
        if shape.area < SMALLEST or not around.contains(shape) or shape.intersects(patch):
            continue
        rise = min(max((shape.distance(edge) - FLAT) / RISE, 0), 1)
        top = massing(f["properties"], STOREY, UNKNOWN_LEVELS)[1] * rise
        if top >= 1:
            standing.setdefault((int((shape.centroid.x - west) // CELL), int((shape.centroid.y - south) // CELL)), []).append((shape, top))
    runs = []
    for cell in sorted(standing):
        start = len(mesh.indices)
        for shape, top in standing[cell]:
            for part in getattr(shape, "geoms", [shape]):
                mesh.flat(orient(part), top, color)
                mesh.walls(part, 0, top, color)
        runs.append(run(mesh, start))
    return runs


def width(street: dict) -> float:
    if street["class"] in MAIN and street.get("lanes"):
        return round(LANE * (street["lanes"] + 1), 1)
    return WIDTHS.get(street["class"], STREET)


def add_land(mesh: Mesh, beyond: dict, patch: Polygon, frame: MapFrame) -> list[dict]:
    """The ground, layer over layer, a cell at a time. Campus paints its own over the middle."""
    # A little under campus, so nothing shows between the two.
    around, colors = zone(beyond["tiles"], frame).difference(patch.buffer(-1)), beyond["colors"]
    layers = []
    for kind, color in (*((kind, kind) for kind in GREENS), ("building", "roof")):
        shapes = [frame.polygon(f["geometry"]["coordinates"]).buffer(0).simplify(0.4) for f in beyond["features"] if f["properties"]["kind"] == kind]
        layers.append((unary_union(shapes).intersection(around), rgb(colors[color])))
    streets = [(f["properties"], frame.line(f["geometry"]["coordinates"]).simplify(0.3)) for f in beyond["features"] if f["properties"]["kind"] in ("road", "service")]
    # Small streets first, for the main ones to go over. Every street's edge goes under all of its kind.
    for is_main, name in ((False, "street"), (True, "road")):
        for extra, color in ((EDGE, name + "Edge"), (0, name)):
            ways = [line.buffer(width(street) / 2 + extra, quad_segs=3) for street, line in streets if (street["class"] in MAIN) == is_main]
            layers.append((unary_union(ways).intersection(around), rgb(colors[color])))
    # The bare land is all one, and first, so there's never a gap between two cells.
    mesh.flat(around, 0, rgb(colors["land"]))
    runs = [run(mesh, 0)]
    for cell in cells(around):
        start = len(mesh.indices)
        for shape, color in layers:
            mesh.flat(shape.intersection(cell), 0, color)
        if len(mesh.indices) > start:
            runs.append(run(mesh, start))
    return runs


SHORT = {
    "Street": "St", "Avenue": "Ave", "Road": "Rd", "Drive": "Dr", "Crescent": "Cres", "Place": "Pl", "Court": "Crt", "Boulevard": "Blvd", "Bouldevard": "Blvd",
    "Lane": "Ln", "Circle": "Cir", "West": "W", "East": "E", "North": "N", "South": "S",
}
# How far away each kind of name can be read, in meters from the camera, and which goes first where there isn't room.
READ_FROM = {"main": 6500.0, "stop": 3500.0, "park": 3000.0, "water": 3000.0, "street": 1500.0}
# A name shows only from where the next one is this many times nearer to it than the camera is, and one that says the same, this many.
APART, REPEATED = 14.0, 7.0
NEAREST = 350.0
# Of a park or a lake, in square meters, and in letters.
SMALLEST_NAMED = 4000.0
LONGEST_NAME = 24


def shortened(name: str) -> str:
    first, *rest = name.split()
    return " ".join([first, *(SHORT.get(word, word) for word in rest)])


def spread(count: int) -> list[int]:
    """0 to count - 1, starting from the middle, each one far from those before it."""
    order, spans = [], [(0, count)]
    while spans:
        a, b = spans.pop(0)
        if a < b:
            middle = (a + b) // 2
            order.append(middle)
            spans += [(a, middle), (middle + 1, b)]
    return order


def add_names(beyond: dict, patch: Polygon, frame: MapFrame) -> list[dict]:
    """Where to write the names of streets, parks, lakes and stops, and from how far each shows:
    [x, y] and the direction it runs in, which is [0, 0] for a name that stays level."""
    # Apple's own show through toward the edge.
    room = zone(beyond["tiles"], frame).buffer(-FLAT * 0.6, join_style="mitre").difference(patch.buffer(10))
    lines: dict[tuple[str, str], list] = {}
    areas: dict[tuple[str, str], object] = {}
    for f in beyond["features"]:
        kind, name = f["properties"]["kind"], f["properties"].get("name")
        if not name:
            continue
        if kind == "road":
            lines.setdefault(("main" if f["properties"]["class"] in MAIN else "street", shortened(name).upper()), []).append(frame.line(f["geometry"]["coordinates"]))
        else:
            shape = frame.polygon(f["geometry"]["coordinates"]).buffer(0)
            key = ("water" if kind == "water" else "park", name)
            if len(name) <= LONGEST_NAME and shape.area > max(SMALLEST_NAMED, areas[key].area if key in areas else 0):
                areas[key] = shape
    wanted = [("stop", stop["name"], [(*frame.point(stop["at"]), 0, 0)]) for stop in beyond["stops"]]
    for (kind, name), shape in areas.items():
        spot = shapely.maximum_inscribed_circle(shape, tolerance=5).coords[0]
        wanted.append((kind, name, [(*spot, 0, 0)]))
    for (kind, name), pieces in lines.items():
        whole = shapely.line_merge(unary_union(pieces)).intersection(room)
        spots = []
        for piece in sorted(getattr(whole, "geoms", [whole]), key=lambda g: -g.length):
            count = int(piece.length // 60)
            for i in spread(count):
                at = (i + 0.5) * piece.length / count
                (x, y), a, b = piece.interpolate(at).coords[0], piece.interpolate(at - 18), piece.interpolate(at + 18)
                run = math.hypot(b.x - a.x, b.y - a.y)
                # Not where it bends.
                if run > 33:
                    spots.append((x, y, (b.x - a.x) / run, (b.y - a.y) / run))
        wanted.append((kind, name, spots))
    order = list(READ_FROM)
    placed: list[dict] = []
    for kind, name, spots in sorted(wanted, key=lambda w: (order.index(w[0]), -len(w[2]), w[1])):
        for x, y, dx, dy in spots:
            # A stop is where it is, even right beside campus.
            if kind != "stop" and not room.contains(Point(x, y)):
                continue
            reach = READ_FROM[kind]
            for other in placed:
                away = math.hypot(other["at"][0] - x, other["at"][1] - y)
                reach = min(reach, away * (REPEATED if other["text"] == name else APART))
            if reach >= NEAREST:
                placed.append({"text": name, "kind": kind, "at": [round(x, 1), round(y, 1), round(dx, 3), round(dy, 3)], "reach": round(reach)})
    return placed
