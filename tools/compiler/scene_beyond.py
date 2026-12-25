"""What shows past the edge of the map, where Apple's buildings would stick out from behind ours.

Our campus covers Apple's map, and with it Apple's plain gray version of every building on it.
Seen from low down, though, a tall one near the edge reaches past where our ground ends, and MapKit
can't be told to leave it out. So the renderer masks whatever Apple's version of our buildings could
cover (`covers`), and there, behind everything of ours, draws what's really beyond: the streets
(`backdrop`) and the buildings along them (`neighbors`), in Apple's colors, from OSM."""

from __future__ import annotations

import math

import shapely
from scene_buildings import massing
from scene_mesh import MapFrame, Mesh, rgb
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

# The farthest MapKit tilts is 75°, and there a building hides the ground this many times its height behind it.
REACH = math.tan(math.radians(75))
# The top of the screen looks lower still, and sees plain land this far out.
HORIZON = 1500.0
# Apple's footprints are a little off from OSM's, and so are its heights.
SIDE_SLACK = 2.5
TOP_SLACK = (1.05, 3.0)
# Storeys here are taller than ours, to match how Apple stands them up. Most of what OSM has no height for is houses.
STOREY = 3.6
UNKNOWN_LEVELS = 2
WIDTHS = {"secondary": 17.0, "secondary_link": 8.0, "tertiary": 11.0, "tertiary_link": 7.0, "service": 4.0}
STREET = 8.0
MAIN = ("secondary", "secondary_link")
EDGE = 0.5
GREENS = ("grass", "wood", "pitch", "water")
WHITE = (255, 255, 255)


def validate(beyond: dict, known: set[str]) -> list[str]:
    """`known` is every building's code and every other building's OSM id."""
    return [f"no building {name}" for name in beyond["taller"] if name not in known] + [
        f"{name} can't be {times} times as tall" for name, times in beyond["taller"].items() if not times > 0
    ]


def covering(standing: list[tuple[str, object, float]], taller: dict[str, float], patch: Polygon) -> list[tuple[object, float]]:
    """The space Apple's version of each building may take up, as a shape and a height, for those
    near enough to the edge to be seen over it. `standing` has a name, a shape and a height each."""
    found = []
    for name, shape, height in standing:
        top = height * max(taller.get(name, 1.0), TOP_SLACK[0]) + TOP_SLACK[1]
        if not shape.is_empty and shape.distance(patch.exterior) < top * REACH:
            found.append((shape.buffer(SIDE_SLACK, join_style="mitre").simplify(0.6).intersection(patch), top))
    return found


def add_covers(mesh: Mesh, covering: list[tuple[object, float]]) -> None:
    for shape, top in covering:
        mesh.flat(shape, top, WHITE)
        mesh.walls(shape, 0, top, WHITE)


def add_beyond(backdrop: Mesh, neighbors: Mesh, covering: list[tuple[object, float]], features: list[dict], patch: Polygon, colors: dict, frame: MapFrame) -> None:
    """Draws only as far out as the tallest thing in the way can hide."""
    if not covering:
        return
    seen = unary_union([shape.buffer(top * REACH, quad_segs=6) for shape, top in covering]).difference(patch)
    backdrop.flat(patch.convex_hull.buffer(HORIZON, quad_segs=4).difference(patch), 0, rgb(colors["land"]))
    near = shapely.prepared.prep(seen)
    of = lambda *kinds: [f for f in features if f["properties"]["kind"] in kinds]
    for kind in GREENS:
        shapes = [frame.polygon(f["geometry"]["coordinates"]) for f in of(kind)]
        backdrop.flat(unary_union([s for s in shapes if near.intersects(s)]).intersection(seen), 0, rgb(colors[kind]))

    lines = [(f["properties"]["class"], frame.line(f["geometry"]["coordinates"])) for f in of("road", "service")]
    lines = [(kind, line) for kind, line in lines if near.intersects(line)]
    def ways(is_main: bool, extra: float):
        return unary_union([line.buffer(WIDTHS.get(kind, STREET) / 2 + extra, quad_segs=3) for kind, line in lines if (kind in MAIN) == is_main]).intersection(seen)
    for extra, edge in ((EDGE, "Edge"), (0, "")):
        for is_main, name in ((False, "street"), (True, "road")):
            backdrop.flat(ways(is_main, extra), 0, rgb(colors[name + edge]))

    for f in of("building"):
        shape = frame.polygon(f["geometry"]["coordinates"]).simplify(0.3)
        if not near.intersects(shape) or patch.contains(shape.centroid):
            continue
        top = massing(f["properties"], STOREY, UNKNOWN_LEVELS)[1]
        for part in getattr(shape, "geoms", [shape]):
            neighbors.flat(orient(part), top, rgb(colors["roof"]))
            neighbors.walls(part, 0, top, rgb(colors["roof"]))
