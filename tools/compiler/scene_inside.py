"""The inside of every building, cut open just above the walking surface.

What you can walk through is carved out of a solid block: halls, atriums, stairs and
bridges have floors and walls, and everything else (classrooms, offices, labs) stays
closed. Four sources, best first:

1. data/private/plans.geojson: halls and stairs from the university's floor plans, only on a
   computer that has them (plans.py).
2. data/campus/interiors.geojson: halls, stairs and elevators traced from published plans.
3. data/osm/rooms.geojson: the rooms OSM has, which is most of DC's first floor.
4. data/campus/lines.geojson: only where the corridors run, so their width is a guess.
"""

from __future__ import annotations

import math

import numpy as np
from arms import polygons
from scene_mesh import MapFrame, Mesh, mix, rgb
from shapely import set_precision
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import unary_union

WALL = 1.5            # how high the cut is
FILL = 1.32           # closed rooms sit just below the walls around them
WALL_WIDTH = 0.32
OUTER_WALL = 0.5
CORRIDOR_WIDTH = 3.2  # where no plan says
LINK_WIDTH = 2.2      # a way between two halls that a plan leaves open
DOOR_WIDTH = 2.2
ENTRANCE_LENGTH = 15.0  # a longer way from door to corridor is a straight-line stand-in, not a hall
CONNECTION_WIDTH = 3.6
OPENING_DEPTH = 1.6     # how far to each side of an outer wall an opening reaches
MAX_GAP = 12.0          # how far a mapped bridge may stop short of its building
SHADOW = 1.0
SLIVER = 0.4            # walls thinner than this are leftovers where shapes nearly meet
STAIR_STEPS = 9
WHITE = (255, 255, 255)
OPEN_KINDS = {"hall", "corridor", "area", "atrium", "lobby"}
CLOSED_KINDS = {"room", "toilet", "lecture", "conference", "equipment", "common"}


def closed(shape):
    """Fills gaps too thin to be anything but where two sources don't quite meet."""
    return shape.buffer(0.6, join_style="mitre").buffer(-0.6, join_style="mitre")


def opening(outline, point: Point, width: float) -> Polygon:
    """A gap through the outer wall nearest a point, square to that wall."""
    boundary = outline.boundary
    at = boundary.project(point)
    a, b = boundary.interpolate(max(at - 0.2, 0)), boundary.interpolate(min(at + 0.2, boundary.length))
    along = np.array([b.x - a.x, b.y - a.y])
    along /= np.linalg.norm(along) or 1
    middle, across = np.array(boundary.interpolate(at).coords[0]), np.array([-along[1], along[0]])
    return Polygon([tuple(middle + along * s * width / 2 + across * t * OPENING_DEPTH) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def reaching(path: LineString, built) -> LineString:
    """The path, carried on to the buildings it joins where the map stops it short of them."""
    points = [tuple(p[:2]) for p in path.coords]
    for end, before, place in ((0, 1, 0), (-1, -2, len(points) + 1)):
        tip = Point(points[end])
        if built.distance(tip) == 0:
            continue
        step = np.array(points[end]) - np.array(points[before])
        step /= np.linalg.norm(step)
        hit = LineString([points[end], tuple(np.array(points[end]) + step * MAX_GAP)]).intersection(built)
        if not hit.is_empty:
            points.insert(place, tuple(np.array(points[end]) + step * (tip.distance(hit) + 0.5)))
    return LineString(points)


def add_stairs(mesh: Mesh, shape: Polygon, color, along=None) -> None:
    """A flight rising along the shape's long side, or along `along` if the plan says."""
    frame = shape.minimum_rotated_rectangle.exterior.coords
    edges = sorted(((math.dist(a, b), a, b) for a, b in zip(frame, frame[1:])), key=lambda e: -e[0])
    _, a, b = edges[0]
    if along is not None:
        a, b = along
    direction = np.array([b[0] - a[0], b[1] - a[1]])
    direction /= np.linalg.norm(direction)
    side = np.array([-direction[1], direction[0]])
    reach = [float(np.dot(p[:2], direction)) for p in shape.exterior.coords]
    low, length = min(reach), max(reach) - min(reach)
    middle = float(np.dot(shape.centroid.coords[0], side))
    for i in range(STAIR_STEPS):
        t0, t1 = low + length * i / STAIR_STEPS, low + length * (i + 1) / STAIR_STEPS
        corners = [tuple(direction * t + side * (middle + s)) for t, s in ((t0, -200), (t1, -200), (t1, 200), (t0, 200))]
        step = shape.intersection(Polygon(corners))
        top = 0.08 + (WALL - 0.15) * (i + 1) / STAIR_STEPS
        mesh.flat(step, top, mix(color, WHITE, 0.12 + 0.3 * i / STAIR_STEPS))
        mesh.walls(step, 0, top, mix(color, (0, 0, 0), 0.18))


def add_inside(mesh: Mesh, code: str, index: int, outline, corridors: list[LineString], halls: list[LineString], traced: list[dict], rooms: list[dict],
               doors: list[Point], openings: list, looks: dict, look_index: dict[str, int], frame: MapFrame) -> dict:
    """Adds one building cut open. `halls` are the ways from its doors to its corridors that
    routes take. Returns how it was sourced, and where it can be walked."""
    dress = looks["buildings"].get(code, {})
    inside = looks["interiors"].get(dress.get("interior", "default"), looks["interiors"]["default"])
    floor, wall = rgb(inside["floor"]), rgb(inside["wall"])
    fill, stair_color = rgb(inside["room"]), rgb(inside["stairs"])
    floor_style = {"look": look_index[f"floor:{dress.get('interior', 'default')}"], "building": index}
    plain = {"look": 0, "building": index}
    body = outline.buffer(-OUTER_WALL, join_style="mitre")

    shapes: dict[str, list] = {}
    partitions = []
    for feature in [*rooms, *traced]:
        p, geometry = feature["properties"], feature["geometry"]
        if geometry["type"] != "Polygon":
            continue
        shape = frame.polygon(geometry["coordinates"]).intersection(outline)
        kind = p["kind"]
        if kind in OPEN_KINDS:
            shapes.setdefault("open", []).append(shape)
        elif kind in ("stairs", "elevator"):
            shapes.setdefault(kind, []).append((shape, p))
        elif kind in CLOSED_KINDS:
            partitions.append(shape)
    has_plan = bool(traced)
    lanes = [line.intersection(outline) for line in corridors]
    if has_plan:
        # The plan says how wide its halls are. Only what joins them still has to be carved.
        known = unary_union([*shapes.get("open", []), *(s for s, _ in shapes.get("stairs", []))]).buffer(0.2)
        lanes = [piece for lane in lanes for piece in getattr(lane.difference(known), "geoms", [lane.difference(known)]) if piece.length > 0.1]
    width = LINK_WIDTH if has_plan else CORRIDOR_WIDTH
    lanes = [lane.buffer(width / 2, cap_style="square", join_style="mitre") for lane in lanes]
    entries = [opening(outline, d, DOOR_WIDTH) for d in doors]
    ways = [h.buffer(DOOR_WIDTH / 2, cap_style="square", join_style="mitre") for h in halls if h.length <= ENTRANCE_LENGTH]
    walk = closed(unary_union([*shapes.get("open", []), *lanes]))
    # A room beside a corridor whose width is only a guess keeps its own walls.
    if partitions and not has_plan:
        walk = unary_union([walk.difference(unary_union(partitions).buffer(-0.05)), *(l.buffer(1.1) for l in corridors)])
    walk = unary_union([walk, *ways])
    through = unary_union([*openings, *(e for e in entries if e.distance(walk) < 1.5)])
    walk = unary_union([walk.intersection(body), through.intersection(outline)])
    walk = unary_union([p for p in polygons(walk) if p.area > 2]).buffer(0)

    stairs = [(s, p) for s, p in shapes.get("stairs", []) if s.area > 1.5]
    lifts = [(s, p) for s, p in shapes.get("elevator", []) if s.area > 1]
    shafts = unary_union([s for s, _ in stairs + lifts]) if stairs or lifts else Polygon()

    solid = outline.difference(walk).difference(shafts)
    solid = solid.buffer(-SLIVER / 2, join_style="mitre").buffer(SLIVER / 2, join_style="mitre").intersection(solid)
    # To the millimeter: corners left nearly on top of each other would break the walls' offset.
    walk = set_precision(outline.difference(solid).difference(shafts), 0.001)
    # The walls are a rim on the solid: along the outside, and along everything you can walk through.
    rim = unary_union([outline.difference(body), walk.buffer(WALL_WIDTH, join_style="mitre"), shafts.buffer(WALL_WIDTH * 0.7, join_style="mitre")]).intersection(solid)
    rooms_fill = solid.difference(rim)

    mesh.flat(walk, 0, floor, **floor_style)
    # A soft shadow at the foot of the walls, and only there: not across a doorway.
    for near, far in ((0, 0.45 * SHADOW), (0.45 * SHADOW, SHADOW)):
        band = walk.intersection(solid.buffer(far, join_style="mitre")).difference(solid.buffer(near, join_style="mitre"))
        mesh.fade(band, solid, SHADOW, 0.03, (20, 18, 30), 120)
    mesh.flat(rooms_fill, FILL, fill, **plain)
    cap = mix(wall, WHITE, 0.72)
    mesh.flat(rim, WALL, cap, **plain)
    mesh.walls(solid, 0, WALL, wall, shade=(150, 255), **plain)
    for shape, p in stairs:
        for piece in polygons(shape):
            add_stairs(mesh, piece, stair_color, p.get("up") and [frame.point(c) for c in p["up"]])
    for shape, _ in lifts:
        mesh.flat(shape, 0.02, mix(rgb(looks["elevator"]), (0, 0, 0), 0.35), **plain)
        car = shape.buffer(-0.3, join_style="mitre")
        mesh.walls(car, 0, 1.15, rgb(looks["elevator"]), shade=(170, 255), **plain)
        mesh.flat(car, 1.15, mix(rgb(looks["elevator"]), WHITE, 0.4), **plain)
    return {
        "source": "plan" if has_plan else "rooms" if len(rooms) > 20 else "lines" if corridors else "none",
        "walk": walk,
    }


def add_connection(mesh: Mesh, kind: str, line, built, looks: dict, look_index: dict[str, int]) -> None:
    """A bridge or tunnel cut open like the buildings it joins."""
    look = looks["connections"][kind]
    deck = line.buffer(CONNECTION_WIDTH / 2, cap_style="flat", join_style="mitre").difference(built.buffer(-0.05))
    if deck.is_empty:
        return
    shell = deck.buffer(0.35, cap_style="flat", join_style="mitre").difference(built).difference(deck)
    # Only its sides: the ends open into the buildings.
    ends = MultiLineString([line]) if isinstance(line, LineString) else line
    for part in ends.geoms:
        for end in (part.coords[0], part.coords[-1]):
            shell = shell.difference(Point(end).buffer(CONNECTION_WIDTH / 2 - 0.1))
    mesh.flat(deck, 0.01, rgb(look["floor"]), look=look_index[f"floor:{kind}"])
    mesh.walls(shell, 0, WALL, rgb(look["wall"]), shade=(170, 255))
    mesh.flat(shell, WALL, mix(rgb(look["wall"]), WHITE, 0.5))


def add_furniture(mesh: Mesh, features: list[dict], looks: dict, frame: MapFrame) -> None:
    """Tables, benches and plants, only where someone has placed them in interiors.geojson."""
    for feature in features:
        p = feature["properties"]
        if feature["geometry"]["type"] != "Point":
            continue
        x, y = frame.point(feature["geometry"]["coordinates"])
        angle = math.radians(p.get("angle", 0))
        if p["kind"] == "table":
            top = Point(x, y).buffer(0.75, quad_segs=3)
            mesh.walls(top, 0.62, 0.74, rgb(looks["furniture"]["table"]))
            mesh.flat(top, 0.74, mix(rgb(looks["furniture"]["table"]), WHITE, 0.3))
            for i in range(4):
                a = angle + i * math.pi / 2
                mesh.box((x + 1.15 * math.cos(a), y + 1.15 * math.sin(a)), (0.45, 0.45), a, 0, 0.45, rgb(looks["furniture"]["chair"]))
        elif p["kind"] == "bench":
            mesh.box((x, y), (2.2, 0.7), angle, 0, 0.45, rgb(looks["furniture"]["bench"]), mix(rgb(looks["furniture"]["bench"]), WHITE, 0.25))
        elif p["kind"] == "plant":
            mesh.walls(Point(x, y).buffer(0.4, quad_segs=2), 0, 0.5, rgb(looks["furniture"]["pot"]))
            for r, z in ((0.75, 0.5), (0.6, 0.95), (0.35, 1.35)):
                leaf = Point(x, y).buffer(r, quad_segs=2)
                mesh.walls(leaf, z, z + 0.4, rgb(looks["furniture"]["leaf"]), shade=(190, 255))
                mesh.flat(leaf, z + 0.4, mix(rgb(looks["furniture"]["leaf"]), WHITE, 0.2))
