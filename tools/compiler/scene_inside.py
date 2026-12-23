"""The inside of every building, floor by floor, each cut open just above where you walk.

What you can walk through is carved out of a solid block: halls, atriums, stairs and
bridges have floors and walls, and everything else (classrooms, offices, labs) stays
closed. Four sources, best first:

1. data/private/plans.geojson: every floor's halls, doors and stairs from the university's floor
   plans, only on a computer that has them (plans.py).
2. data/campus/interiors.geojson: halls, stairs and elevators traced from published plans.
3. data/osm/rooms.geojson: the rooms OSM has, which is most of DC's first floor.
4. data/campus/lines.geojson: only where the corridors run, so their width is a guess.

The last three only know one floor of a building, the one it's shown on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from arms import polygons
from scene_mesh import COVER, FACADE, STEP, MapFrame, Mesh, mix, rgb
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
DOOR_PROUD = 0.07     # how far a door stands out from its wall, so it's never lost in it
ENTRANCE_LENGTH = 15.0  # a longer way from door to corridor is a straight-line stand-in, not a hall
CONNECTION_WIDTH = 3.6
DECK = 0.6              # how thick a bridge is
COLUMN_SPACING = 17.0
OPENING_DEPTH = 1.6     # how far to each side of an outer wall an opening reaches
MAX_GAP = 12.0          # how far a mapped bridge may stop short of its building
SHADOW = 1.0
SLIVER = 0.4            # walls thinner than this are leftovers where shapes nearly meet
STEP_RISE = 0.28
LANDING = 1.4           # how deep the landing is where a stair turns
RAIL = 0.95
STAIR_STEPS = 9
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
OPEN_KINDS = {"hall", "corridor", "area", "atrium", "lobby"}
CLOSED_KINDS = {"room", "toilet", "lecture", "conference", "equipment", "common"}
# Clutter in a traced hall, in meters: stubs of walls and slots in them no larger than this.
STUB_WIDTH, STUB_LENGTH = 0.75, 2.6
SLOT_WIDTH, SLOT_LENGTH = 0.8, 1.8


@dataclass
class Stair:
    """A stair between two floors, on the map plane. `box` is its foot's left and right, then its
    far right and left. One that turns comes back beside its own foot."""

    box: list[tuple[float, float]]
    turns: bool
    low: float
    high: float

    @property
    def shape(self) -> Polygon:
        return Polygon(self.box).buffer(0)

    def at(self, across: float, along: float) -> tuple[float, float]:
        """A point in the box, from 0 to 1 left to right and foot to far end."""
        a, b, c, d = (np.array(corner) for corner in self.box)
        return tuple((a + (b - a) * across) * (1 - along) + (d + (c - d) * across) * along)

    def part(self, left: float, right: float, near: float, far: float) -> Polygon:
        return Polygon([self.at(left, near), self.at(right, near), self.at(right, far), self.at(left, far)])

    def steps(self) -> list[tuple[Polygon, float]]:
        """Each step and how high it is."""
        length = math.dist(self.at(0.5, 0), self.at(0.5, 1))
        rise = self.high - self.low
        count = max(4, round(rise / STEP_RISE))
        if not self.turns:
            # The last step up is the floor itself.
            return [(self.part(0, 1, i / count, (i + 1) / count), self.low + rise * (i + 1) / (count + 1)) for i in range(count)]
        half = max(2, count // 2)
        turn = 1 - min(LANDING / length, 0.45)
        middle = self.low + rise / 2
        up = [(self.part(0.52, 1, turn * i / half, turn * (i + 1) / half), self.low + rise / 2 * (i + 1) / (half + 1)) for i in range(half)]
        back = [(self.part(0, 0.48, turn * (1 - (i + 1) / half), turn * (1 - i / half)), middle + rise / 2 * (i + 1) / (half + 1)) for i in range(half)]
        return [*up, (self.part(0, 1, turn, 1), middle), *back]

    def rails(self) -> list[LineString]:
        """The edges of the opening it leaves in the floor above that nobody steps over."""
        left, right, far_right, far_left = self.box
        sides = [LineString([left, far_left]), LineString([right, far_right])]
        if self.turns:
            return [*sides, LineString([far_left, far_right]), LineString([self.at(0.5, 0), right])]
        return [*sides, LineString([left, right])]


@dataclass
class Storey:
    """One floor of one building, ready to be built."""

    code: str
    index: int  # the building's, in the scene
    z: float
    outline: Polygon  # how much of the building it covers
    traced: bool
    halls: list = field(default_factory=list)
    lanes: list[LineString] = field(default_factory=list)  # where people walk
    ways: list[LineString] = field(default_factory=list)  # from its doors to its corridors
    entrances: list[Point] = field(default_factory=list)
    openings: list[Polygon] = field(default_factory=list)  # through the outer walls
    doors: list[LineString] = field(default_factory=list)
    bare: list[LineString] = field(default_factory=list)  # edges of halls with no wall
    standing: list[Polygon] = field(default_factory=list)
    up: list[Stair] = field(default_factory=list)
    down: list[Stair] = field(default_factory=list)
    rooms: list[Polygon] = field(default_factory=list)
    flights: list[tuple[Polygon, list | None]] = field(default_factory=list)  # stairs to nobody knows which floor
    lifts: list[Polygon] = field(default_factory=list)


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


def add_flight(mesh: Mesh, shape: Polygon, z: float, color, along=None) -> None:
    """A flight rising along the shape's long side, or along `along` if the plan says, as far as
    the cut: where it goes isn't known."""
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
        top = z + 0.08 + (WALL - 0.15) * (i + 1) / STAIR_STEPS
        mesh.flat(step, top, mix(color, WHITE, 0.12 + 0.3 * i / STAIR_STEPS))
        mesh.walls(step, z, top, mix(color, BLACK, 0.18))


def colors(code: str, looks: dict) -> tuple[str, dict]:
    name = looks["buildings"].get(code, {}).get("interior", "default")
    return name, looks["interiors"].get(name, looks["interiors"]["default"])


def add_stair(mesh: Mesh, stair: Stair, code: str, index: int, looks: dict) -> None:
    """Every step down to the floor below. Which ones are drawn depends on the floor shown, so
    each vertex says how high its step is (STEP, in Campus.msl)."""
    color = rgb(colors(code, looks)[1]["stairs"])
    for step, top in stair.steps():
        style = {"building": index, "kind": STEP}
        first = len(mesh.vertices)
        mesh.flat(step, top, mix(color, WHITE, 0.32), **style)
        mesh.walls(step, stair.low, top, mix(color, BLACK, 0.12), **style)
        for i in range(first, len(mesh.vertices)):
            position, normal, rgba, _, params = mesh.vertices[i]
            mesh.vertices[i] = (position, normal, rgba, (top, 0.0), params)


def carve(storey: Storey) -> Polygon:
    """Everywhere on the floor you can walk, stairs included."""
    outline = storey.outline
    body = outline.buffer(-OUTER_WALL, join_style="mitre")
    stairs = [s.shape for s in (*storey.up, *storey.down)]
    lanes = [line.intersection(outline) for line in storey.lanes]
    if storey.halls:
        # The plan says how wide its halls are. Only what joins them still has to be carved.
        known = unary_union([*storey.halls, *stairs, *(s for s, _ in storey.flights)]).buffer(0.2)
        lanes = [piece for lane in lanes for piece in getattr(lane.difference(known), "geoms", [lane.difference(known)]) if piece.length > 0.1]
    width = LINK_WIDTH if storey.halls else CORRIDOR_WIDTH
    lanes = [lane.buffer(width / 2, cap_style="square", join_style="mitre") for lane in lanes]
    entries = [opening(outline, d, DOOR_WIDTH) for d in storey.entrances]
    ways = [w.buffer(DOOR_WIDTH / 2, cap_style="square", join_style="mitre") for w in storey.ways if w.length <= ENTRANCE_LENGTH]
    # Traced halls have walls as thin as real ones between them, which closing gaps would lose.
    walk = unary_union([*storey.halls, *lanes, *stairs])
    walk = walk if storey.traced else closed(walk)
    # A room beside a corridor whose width is only a guess keeps its own walls.
    if storey.rooms and not storey.halls:
        walk = unary_union([walk.difference(unary_union(storey.rooms).buffer(-0.05)), *(line.buffer(1.1) for line in storey.lanes)])
    walk = unary_union([walk, *ways])
    through = unary_union([*storey.openings, *(e for e in entries if e.distance(walk) < 1.5)])
    walk = unary_union([walk.intersection(body), through.intersection(outline), *stairs])
    return unary_union([p for p in polygons(walk) if p.area > 2]).buffer(0)


def extent(shape) -> float:
    """How long a shape is, whichever way it lies."""
    ring = shape.minimum_rotated_rectangle
    if ring.geom_type != "Polygon":
        return ring.length
    a, b, c = ring.exterior.coords[:3]
    return max(math.dist(a, b), math.dist(b, c))


def thin_ends(shape, width: float, length: float) -> list[Polygon]:
    """The bits of a shape narrower than `width` and shorter than `length` that lead nowhere:
    they touch the rest of it in one place, or not at all."""
    bulk = shape.buffer(-width / 2, join_style="mitre").buffer(width / 2 + 0.02, join_style="mitre")
    ends = []
    for piece in polygons(shape.difference(bulk)):
        if piece.area < 0.02 or extent(piece) > length:
            continue
        contact = piece.buffer(0.04).intersection(bulk)
        if len(polygons(contact)) <= 1:
            ends.append(piece)
    return ends


def tidied(walk, outline, body):
    """The hall without what only clutters it: stubs of partitions standing out into it, and
    slots in its walls too narrow to step into. Walls between two spaces are never touched."""
    stubs = thin_ends(outline.difference(walk), STUB_WIDTH, STUB_LENGTH)
    walk = unary_union([walk, *(s.buffer(0.03, join_style="mitre") for s in stubs)]).intersection(unary_union([walk, body]))
    slots = thin_ends(walk, SLOT_WIDTH, SLOT_LENGTH)
    return walk.difference(unary_union([s.buffer(0.03, join_style="mitre") for s in slots])).buffer(0)


def add_storey(mesh: Mesh, storey: Storey, looks: dict, look_index: dict[str, int]) -> str:
    """One floor, cut open. Returns what it was made from."""
    name, inside = colors(storey.code, looks)
    floor, wall, fill, stair_color = (rgb(inside[k]) for k in ("floor", "wall", "room", "stairs"))
    floor_style = {"look": look_index[f"floor:{name}"], "building": storey.index}
    plain = {"look": 0, "building": storey.index}
    outline, z = storey.outline, storey.z
    body = outline.buffer(-OUTER_WALL, join_style="mitre")
    walk = tidied(carve(storey), outline, body) if storey.traced else carve(storey)
    shafts = unary_union([*(s for s, _ in storey.flights), *storey.lifts]) if storey.flights or storey.lifts else Polygon()
    wells = unary_union([s.shape for s in storey.down]) if storey.down else Polygon()

    solid = outline.difference(walk).difference(shafts)
    solid = solid.buffer(-SLIVER / 4, join_style="mitre").buffer(SLIVER / 4, join_style="mitre").intersection(solid)
    # To the millimeter: corners left nearly on top of each other would break the walls' offset.
    walk = set_precision(outline.difference(solid).difference(shafts), 0.001)
    # The walls are a rim on the solid: along the outside, and along everything you can walk through.
    rim = unary_union([outline.difference(body), walk.buffer(WALL_WIDTH, join_style="mitre"), shafts.buffer(WALL_WIDTH * 0.7, join_style="mitre")]).intersection(solid)
    rooms_fill = solid.difference(rim)

    mesh.flat(walk.difference(wells), z, floor, **floor_style)
    # A soft shadow at the foot of the walls, and only there: not across a doorway.
    for near, far in ((0, 0.45 * SHADOW), (0.45 * SHADOW, SHADOW)):
        band = walk.intersection(solid.buffer(far, join_style="mitre")).difference(solid.buffer(near, join_style="mitre")).difference(wells)
        mesh.fade(band, solid, SHADOW, z + 0.03, (20, 18, 30), 120)
    mesh.flat(rooms_fill, z + FILL, fill, **plain)
    mesh.flat(rim, z + WALL, mix(wall, WHITE, 0.72), **plain)
    mesh.walls(solid, z, z + WALL, wall, shade=(150, 255), **plain)

    add_doors(mesh, storey, rim, looks, plain)
    for shape in storey.standing:
        shape = shape.intersection(walk).difference(wells)
        mesh.walls(shape, z, z + WALL, wall, shade=(150, 255), **plain)
        mesh.flat(shape, z + WALL, mix(wall, WHITE, 0.72), **plain)
    for stair in storey.down:
        # Looking down the opening: its sides, and the floor it lands on.
        well = stair.shape
        mesh.walls(well, stair.low, z, mix(wall, WHITE, 0.2), inward=True, shade=(80, 235), **plain)
        mesh.flat(well, stair.low, mix(floor, BLACK, 0.35), **plain)
        taken = unary_union([s.shape.buffer(0.2) for s in storey.up]) if storey.up else Polygon()
        for rail in stair.rails():
            free = rail.intersection(walk.buffer(-0.12, join_style="mitre")).difference(taken)
            bar = free.buffer(0.06, cap_style="flat")
            mesh.walls(bar, z, z + RAIL, mix(stair_color, WHITE, 0.55), **plain)
            mesh.flat(bar, z + RAIL, mix(stair_color, WHITE, 0.8), **plain)
    for shape, along in storey.flights:
        for piece in polygons(shape):
            add_flight(mesh, piece, z, stair_color, along)
    for shape in storey.lifts:
        mesh.flat(shape, z + 0.02, mix(rgb(looks["elevator"]), BLACK, 0.35), **plain)
        car = shape.buffer(-0.3, join_style="mitre")
        mesh.walls(car, z, z + 1.15, rgb(looks["elevator"]), shade=(170, 255), **plain)
        mesh.flat(car, z + 1.15, mix(rgb(looks["elevator"]), WHITE, 0.4), **plain)
    return "plan" if storey.halls else "rooms" if len(storey.rooms) > 20 else "lines" if storey.lanes else "none"


def add_doors(mesh: Mesh, storey: Storey, rim, looks: dict, style: dict) -> None:
    """Doors, and glass where a hall has an edge but no wall. Each shows on the wall's face and
    again on its cut top, so doors can be found from straight above."""
    for lines, name in ((storey.bare, "partition"), (storey.doors, "door")):
        color = rgb(looks[name])
        if not lines:
            continue
        # A door whose wall was only a stub went with it.
        edges = unary_union(lines).intersection(rim.buffer(0.15))
        on_top = edges.buffer(WALL_WIDTH + 0.05, cap_style="flat", join_style="mitre").intersection(rim)
        mesh.flat(on_top, storey.z + WALL + 0.02, mix(color, WHITE, 0.25), **style)
        face = edges.buffer(DOOR_PROUD, cap_style="flat", join_style="mitre")
        mesh.walls(face, storey.z, storey.z + WALL, color, shade=(190, 255), **style)
        mesh.flat(face, storey.z + WALL + 0.02, mix(color, WHITE, 0.25), **style)


def add_body(mesh: Mesh, index: int, shape, above, bottom: float, top: float, exterior: dict, looks: dict, look_index: dict[str, int]) -> None:
    """A storey below the one shown, still closed: its walls by night, and whatever roof the
    smaller storey above leaves bare."""
    if top <= max(bottom, 0) + 0.05:
        return
    name = exterior["look"]
    look = looks["looks"][name]
    mesh.walls(shape, max(bottom, 0), top, rgb(exterior.get("wall", look["wall"])), bay=look["bay"], storey=top - bottom, base=bottom, look=look_index[name], building=index, kind=FACADE)
    mesh.flat(shape.difference(above.buffer(-0.05, join_style="mitre")), top - 0.02, rgb(exterior.get("roof", looks["roof"])), building=index, kind=FACADE)


def add_cover(mesh: Mesh, storey: Storey, built) -> None:
    """The ground beside a stair that goes down into it. It's invisible, and only hides the
    steps, which would otherwise show through the ground outside the building."""
    level = min(storey.z, 0)
    deep = [stair.shape.buffer(level - stair.low + 3, join_style="mitre") for stair in storey.down if stair.low < level - 0.3]
    mesh.flat(unary_union(deep).difference(built.buffer(0.02)), level, (0, 0, 0), alpha=0, building=storey.index, kind=COVER)


def add_connection(mesh: Mesh, kind: str, line, z: float, built, looks: dict, look_index: dict[str, int]) -> None:
    """A bridge or tunnel cut open like the buildings it joins, at the height it crosses."""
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
    mesh.flat(deck, z + 0.01, rgb(look["floor"]), look=look_index[f"floor:{kind}"])
    mesh.walls(shell, z, z + WALL, rgb(look["wall"]), shade=(170, 255))
    mesh.flat(shell, z + WALL, mix(rgb(look["wall"]), WHITE, 0.5))
    if kind == "bridge" and z > DECK + 0.5:
        whole = unary_union([deck, shell]).buffer(0.01)
        trim = rgb(look["trim"])
        mesh.walls(whole, z - DECK, z, trim)
        span = line.difference(built)
        for piece in getattr(span, "geoms", [span]):
            count = int(piece.length // COLUMN_SPACING)
            for i in range(1, count + 1):
                mesh.walls(piece.interpolate(i * piece.length / (count + 1)).buffer(0.55, quad_segs=3), 0, z - DECK, mix(trim, WHITE, 0.2), shade=(150, 255))


def add_furniture(mesh: Mesh, features: list[dict], z: float, looks: dict, frame: MapFrame) -> None:
    """Tables, benches and plants, only where someone has placed them in interiors.geojson."""
    for feature in features:
        p = feature["properties"]
        if feature["geometry"]["type"] != "Point":
            continue
        x, y = frame.point(feature["geometry"]["coordinates"])
        angle = math.radians(p.get("angle", 0))
        if p["kind"] == "table":
            top = Point(x, y).buffer(0.75, quad_segs=3)
            mesh.walls(top, z + 0.62, z + 0.74, rgb(looks["furniture"]["table"]))
            mesh.flat(top, z + 0.74, mix(rgb(looks["furniture"]["table"]), WHITE, 0.3))
            for i in range(4):
                a = angle + i * math.pi / 2
                mesh.box((x + 1.15 * math.cos(a), y + 1.15 * math.sin(a)), (0.45, 0.45), a, z, z + 0.45, rgb(looks["furniture"]["chair"]))
        elif p["kind"] == "bench":
            mesh.box((x, y), (2.2, 0.7), angle, z, z + 0.45, rgb(looks["furniture"]["bench"]), mix(rgb(looks["furniture"]["bench"]), WHITE, 0.25))
        elif p["kind"] == "plant":
            mesh.walls(Point(x, y).buffer(0.4, quad_segs=2), z, z + 0.5, rgb(looks["furniture"]["pot"]))
            for r, up in ((0.75, 0.5), (0.6, 0.95), (0.35, 1.35)):
                leaf = Point(x, y).buffer(r, quad_segs=2)
                mesh.walls(leaf, z + up, z + up + 0.4, rgb(looks["furniture"]["leaf"]), shade=(190, 255))
                mesh.flat(leaf, z + up + 0.4, mix(rgb(looks["furniture"]["leaf"]), WHITE, 0.2))
