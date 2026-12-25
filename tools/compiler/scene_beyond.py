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

from scene_buildings import massing
from scene_mesh import MapFrame, Mesh, rgb
from shapely.geometry import LineString, Polygon, box
from shapely.geometry.polygon import orient

# The farthest MapKit tilts is 75°, and there a building hides the ground this many times its height behind it.
REACH = math.tan(math.radians(75))
# Meters of flat ground inside the edge, enough for a building of 94 m, and how far in buildings reach their full height.
FLAT = 350.0
RISE = 250.0
# MapKit draws Apple's buildings from tiles of up to this zoom level, and leaves one out only if ours cover all of it.
ZOOM = 14
# Steps to a tile, about 11 cm each.
UNIT = 1 << 14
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
MAIN = {f"{name}{link}" for name in ("motorway", "trunk", "primary", "secondary") for link in ("", "_link")}
GREENS = ("grass", "wood", "pitch", "water")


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


def add_neighbors(mesh: Mesh, beyond: dict, patch: Polygon, frame: MapFrame) -> None:
    edge, color = zone(beyond["tiles"], frame).exterior, rgb(beyond["colors"]["roof"])
    around = Polygon(edge)
    for f in beyond["features"]:
        if f["properties"]["kind"] != "building":
            continue
        shape = frame.polygon(f["geometry"]["coordinates"]).simplify(0.4)
        if shape.area < SMALLEST or not around.contains(shape) or shape.intersects(patch):
            continue
        rise = min(max((shape.distance(edge) - FLAT) / RISE, 0), 1)
        top = massing(f["properties"], STOREY, UNKNOWN_LEVELS)[1] * rise
        if top < 1:
            continue
        for part in getattr(shape, "geoms", [shape]):
            mesh.flat(orient(part), top, color)
            mesh.walls(part, 0, top, color)


def width(street: dict) -> float:
    if street["class"] in MAIN and street.get("lanes"):
        return round(LANE * (street["lanes"] + 1), 1)
    return WIDTHS.get(street["class"], STREET)


def land(beyond: dict) -> dict:
    """The ground, for the app to draw as tiles: places count from the north-west corner, in UNITs."""
    tiles, colors = beyond["tiles"], beyond["colors"]

    def placed(points: list) -> list[tuple[float, float]]:
        spots = (on_tiles(*p[:2]) for p in points)
        return [((x - tiles["west"]) * UNIT, (y - tiles["north"]) * UNIT) for x, y in spots]

    def flattened(points) -> list[int]:
        return [round(v) for p in points for v in p]

    def polygons(kind: str) -> list[list[list[int]]]:
        shapes = [Polygon(placed(rings[0]), [placed(r) for r in rings[1:]]).simplify(4) for rings in (f["geometry"]["coordinates"] for f in beyond["features"] if f["properties"]["kind"] == kind)]
        return [[flattened(ring.coords[:-1]) for ring in (s.exterior, *s.interiors)] for s in shapes if s.geom_type == "Polygon" and not s.is_empty]

    streets: dict[tuple[bool, float], list[list[int]]] = {}
    for f in beyond["features"]:
        if f["properties"]["kind"] in ("road", "service"):
            line = LineString(placed(f["geometry"]["coordinates"])).simplify(3)
            streets.setdefault((f["properties"]["class"] in MAIN, width(f["properties"])), []).append(flattened(line.coords))
    return {
        "zoom": ZOOM, "unit": UNIT, **{side: tiles[side] for side in ("west", "north", "east", "south")},
        "land": colors["land"],
        "areas": [{"color": colors[kind], "polygons": polygons(kind)} for kind in GREENS] + [{"color": colors["roof"], "polygons": polygons("building")}],
        # Small streets first, for the main ones to go over.
        "streets": [
            [{"width": wide, "color": colors[name], "edge": colors[name + "Edge"], "lines": streets[main, wide]} for main, wide in sorted(streets) if main == is_main]
            for is_main, name in ((False, "street"), (True, "road"))
        ],
    }
