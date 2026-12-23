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
import shapely
import strips
from arms import polygons
from scene_mesh import COVER, FACADE, STEP, MapFrame, Mesh, mix, rgb
from shapely import set_precision
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.ops import unary_union

WALL = 1.5            # how high the cut is, through walls and closed rooms alike
WALL_WIDTH = 0.32
OUTER_WALL = 0.5
LEAST_OUTER_WALL = 0.28  # where a plan shows the hall behind it
CORRIDOR_WIDTH = 3.2  # where no plan says
LINK_WIDTH = 2.2      # a way between two halls that a plan leaves open
DOOR_WIDTH = 2.2
DOOR_WIDTHS = (DOOR_WIDTH, 1.8, 1.4, 1.1)  # what fits between two corners may be less
DOOR_STRAYS = 3.5      # how far along the wall from where it's mapped a door may be drawn
BESIDE_DOOR = 1.5      # a hall within this of a door is right behind it
CORNER = 0.35          # how much wall stays between a door and the corner beside it
NOTCH = 0.6            # an outer wall steps in and out by more than this, or it's where two sources don't quite meet
DOOR_PROUD = 0.07     # how far a door stands out from its wall, so it's never lost in it
ENTRANCE_LENGTH = 15.0  # a longer way from door to corridor is a straight-line stand-in, not a hall
CONNECTION_WIDTH = 3.6
DECK = 0.6              # how thick a bridge is
COLUMN_SPACING = 17.0
OPENING_DEPTH = 1.6     # how far to each side of an outer wall an opening reaches
MAX_GAP = 12.0          # how far a mapped bridge may stop short of its building
SHADOW = 1.0
CRUMB = 0.8            # square meters
SLIVER = 0.4            # walls thinner than this are leftovers where shapes nearly meet
STEP_RISE = 0.28
LANDING = 1.4           # how deep the landing is where a stair turns
FLIGHT = 0.35           # how thick a flight is, under its steps
BESIDE_STAIR = 0.65     # floor beside a stair that's narrower than this is only where two drawings don't quite meet
WEDGE = 8.0             # square meters: less than this left between two ways in from doors is floor too
SHUT_IN = 16            # square meters of floor a stair may leave shut in behind it
JOG = 0.45              # a wall that steps aside by less than this carries on where it was
JOG_AT = 0.5            # and takes no longer than this to do it
SLIT = 0.6              # a gap beside a partition that's narrower than this isn't a way through
THIN_ROOM = 0.4         # a closed room narrower than this between its walls is just a thick wall
PASSAGE = 1.7           # how wide the way through a partition is, where people walk through it
OFF_WALL = 0.5          # how far a door may be drawn from the wall it's in
RAIL = 0.95
BY_OPENING = 0.6      # floor stops this close to an opening over the floor below only where two lines don't quite meet
LEDGE = 3.0             # square meters of floor by an opening that nobody walks on, and is part of it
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
    far right and left. One that turns comes back beside its own foot. One that goes around
    something is `along` a line, and `box` is its outline."""

    box: list[tuple[float, float]]
    turns: bool
    low: float
    high: float
    apart: bool = False  # its two floors show it differently, so each draws its own
    along: list[tuple[float, float]] = field(default_factory=list)
    width: float = 0.0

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
        """Each step and how high it is, from the foot up."""
        rise = self.high - self.low
        count = max(4, round(rise / STEP_RISE))
        if self.along:
            steps = strips.cells(self.along, self.width, count)
            return [(step, self.low + rise * (i + 1) / (len(steps) + 1)) for i, step in enumerate(steps)]
        if not self.turns:
            # The last step up is the floor itself.
            return [(self.part(0, 1, i / count, (i + 1) / count), self.low + rise * (i + 1) / (count + 1)) for i in range(count)]
        length = math.dist(self.at(0.5, 0), self.at(0.5, 1))
        half = max(2, count // 2)
        turn = 1 - min(LANDING / length, 0.45)
        middle = self.low + rise / 2
        up = [(self.part(0.52, 1, turn * i / half, turn * (i + 1) / half), self.low + rise / 2 * (i + 1) / (half + 1)) for i in range(half)]
        back = [(self.part(0, 0.48, turn * (1 - (i + 1) / half), turn * (1 - i / half)), middle + rise / 2 * (i + 1) / (half + 1)) for i in range(half)]
        return [*up, (self.part(0, 1, turn, 1), middle), *back]

    def underside(self, below: float, step: Polygon, top: float):
        """How high the bottom of a step is, at any point of it: a flight is a sloping slab, so
        that what's under it shows. `below` is how high the step before it is."""
        a, b, c, d = (np.array(p) for p in step.exterior.coords[:4])
        run = (c + d - a - b) / 2
        length = float(np.dot(run, run)) or 1.0
        climbs = self.climb(step)
        def height(x: float, y: float) -> float:
            along = float(np.dot(np.array([x, y]) - (a + b) / 2, run)) / length
            along = min(max(along if climbs > 0 else 1 - along if climbs < 0 else 1.0, 0.0), 1.0)
            return max(self.low, below + (top - below) * along - FLIGHT)
        return height

    def climb(self, step: Polygon) -> int:
        """1 where the step is climbed away from the foot, -1 where it's climbed back towards it,
        and 0 on a landing."""
        if not self.turns:
            return 1
        a, b, c, d = self.box
        middle = step.centroid
        left = LineString([a, d]).distance(middle)
        right = LineString([b, c]).distance(middle)
        return 0 if abs(left - right) < 0.02 * (left + right) else 1 if right < left else -1

    def end(self, far: bool) -> LineString:
        """The edge people step over at its foot, or at its far end."""
        if self.along:
            return LineString(strips.ends(self.along, self.width)[1 if far else 0])
        return LineString(self.box[2:] if far else self.box[:2])

    def threshold(self, up: bool) -> LineString:
        """The edge people step over to go `up` it from its lower floor, or down from its upper one."""
        if not self.turns:
            return self.end(not up)
        return LineString([self.at(0.5, 0), self.at(1, 0)] if up else [self.at(0, 0), self.at(0.5, 0)])

    def rails(self) -> list[LineString]:
        """The edges of the opening it leaves in the floor above that nobody steps over."""
        if self.along:
            rest = self.shape.exterior.difference(self.end(True).buffer(0.1))
            return list(getattr(rest, "geoms", [rest]))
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
    mouths: list[Polygon] = field(default_factory=list)  # what bridges and tunnels cover of those walls
    doors: list[LineString] = field(default_factory=list)
    bare: list[LineString] = field(default_factory=list)  # edges of halls with no wall
    standing: list[Polygon] = field(default_factory=list)
    voids: list[Polygon] = field(default_factory=list)  # openings over the floor below
    below: float | None = None  # how high that floor is
    hole: Polygon = field(default_factory=Polygon)  # those openings as they were built
    up: list[Stair] = field(default_factory=list)
    down: list[Stair] = field(default_factory=list)
    rooms: list[Polygon] = field(default_factory=list)
    flights: list[tuple[Polygon, list | None]] = field(default_factory=list)  # stairs to nobody knows which floor
    lifts: list[Polygon] = field(default_factory=list)

    @property
    def body(self):
        """What's inside its outer walls. A plan shows how far its halls go; anything else is kept
        clear of them."""
        return self.outline.buffer(-(LEAST_OUTER_WALL if self.traced else OUTER_WALL), join_style="mitre")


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


def mouth(outline, line: LineString, end: Point):
    """What a bridge or tunnel covers of the outer walls where it comes in, which may be at a
    slant or around a corner. No wall stands on its floor."""
    deck = line.buffer(CONNECTION_WIDTH / 2, cap_style="flat", join_style="mitre")
    wall = outline.difference(outline.buffer(-OUTER_WALL, join_style="mitre"))
    return deck.intersection(wall).intersection(end.buffer(CONNECTION_WIDTH))


def doorway(outline, walk, door: Point, strays: float = DOOR_STRAYS) -> Polygon | None:
    """The gap in the outer wall at a door, right through to the floor behind it: in a straight
    stretch of wall clear of its corners, as near to where the door is mapped as that allows."""
    near = door.buffer(DOOR_STRAYS + 2 * OPENING_DEPTH)
    behind, inside = walk.intersection(near), outline.intersection(near)
    if behind.is_empty:
        return None
    shapely.prepare(inside)
    best = None
    for piece in polygons(outline.simplify(0.05)):
        for ring in (piece.exterior, *piece.interiors):
            for start, end in zip(ring.coords, ring.coords[1:]):
                a, b = np.array(start[:2]), np.array(end[:2])
                length = float(np.linalg.norm(b - a))
                if length < DOOR_WIDTHS[-1] + 2 * CORNER or LineString([a, b]).distance(door) > DOOR_STRAYS:
                    continue
                way = (b - a) / length
                inward = np.array([-way[1], way[0]])
                if not inside.contains(Point((a + b) / 2 + inward * 0.1)) and not inside.contains(Point(a + way * CORNER + inward * 0.1)):
                    inward = -inward
                spots = np.arange(CORNER, length - CORNER + 0.05, 0.1)
                spots = spots[np.abs(spots - float((np.array(door.coords[0][:2]) - a) @ way)) < DOOR_STRAYS + DOOR_WIDTH]
                if not len(spots):
                    continue
                feet = a + spots[:, None] * way
                rays = shapely.linestrings(np.stack([feet, feet + inward * OPENING_DEPTH], axis=1))
                deep = shapely.distance(shapely.points(feet), shapely.intersection(rays, behind))  # nan where there's no floor
                for width in DOOR_WIDTHS:
                    count = round(width / 0.1) + 1
                    for i in range(len(spots) - count + 1):
                        reach = deep[i:i + count]
                        if np.isnan(reach).any():
                            continue
                        middle = Point(a + way * (spots[i] + spots[i + count - 1]) / 2)
                        cost = middle.distance(door) + DOOR_WIDTH - width
                        if cost <= strays and (best is None or cost < best[0]):
                            left, right = a + way * spots[i], a + way * spots[i + count - 1]
                            best = (cost, Polygon([left - inward * 0.02, right - inward * 0.02, right + inward * (reach[-1] + 0.05), left + inward * (reach[0] + 0.05)]))
    return best and best[1]


def squared(outline, stairs: list[Stair], halls):
    """The storey with its stairs walled in. One may stand outside the mapped outline, with some
    of the floor in front of it, and what stands out there is squared off."""
    added = []
    for stair in stairs:
        walls = stair.shape.buffer(OUTER_WALL, join_style="mitre")
        added.append(walls)
        landing = halls.intersection(stair.shape.buffer(LANDING, join_style="mitre")).buffer(OUTER_WALL, join_style="mitre")
        outside = unary_union([walls, landing]).difference(outline)
        added.append(landing)
        if stair.along:
            continue
        a, b = np.array(stair.box[0]), np.array(stair.box[1])
        way = (b - a) / np.linalg.norm(b - a)
        for group in polygons(outside.buffer(0.3)):
            part = outside.intersection(group)
            if part.area < 0.02:
                continue
            points = shapely.get_coordinates(part)
            u, v = points @ way, points @ np.array([-way[1], way[0]])
            corners = [(x * way[0] - y * way[1], x * way[1] + y * way[0]) for x, y in ((u.min(), v.min()), (u.max(), v.min()), (u.max(), v.max()), (u.min(), v.max()))]
            block = Polygon(corners)
            if block.difference(outline).area < 2 * part.area + 1.5:
                added.append(block)
    whole = unary_union([outline, *added])
    # Notches and fins too narrow to be anything but where those don't quite meet.
    whole = whole.buffer(NOTCH / 2, join_style="mitre").buffer(-NOTCH, join_style="mitre").buffer(NOTCH / 2, join_style="mitre")
    return unary_union([p for p in polygons(whole) if p.area > 2]).buffer(0)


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


def add_stair(mesh: Mesh, stair: Stair, code: str, index: int, looks: dict, up: bool = False) -> None:
    """Every step down to the floor below. Which ones are drawn depends on the floor shown, so
    each vertex says how high its step is (STEP, in Campus.msl). Only seen from its foot, going
    `up`, a stair that turns ends at its landing."""
    color = rgb(colors(code, looks)[1]["stairs"])
    before = stair.low
    for count, (step, top) in enumerate(stair.steps()):
        if up and stair.climb(step) < 0:
            break
        style = {"building": index, "kind": STEP}
        first = len(mesh.vertices)
        # Every other one is a little darker: from the top of a flight there are no risers to tell them apart.
        mesh.flat(step, top, mix(color, WHITE, 0.36 if count % 2 else 0.26), **style)
        mesh.walls(step, stair.underside(before, step, top), top, mix(color, BLACK, 0.12), **style)
        before = top
        # The floor below sees a stair that turns only as far as its landing, not a few steps past it.
        shown_from = max(top, stair.high + WALL) if stair.climb(step) < 0 else top
        for i in range(first, len(mesh.vertices)):
            position, normal, rgba, _, params = mesh.vertices[i]
            mesh.vertices[i] = (position, normal, rgba, (shown_from, 0.0), params)


def entrances(storey: Storey) -> list[tuple[LineString | None, Point]]:
    """Each way in from a door, as far as it's on this floor, and where that is in its outer wall.
    A way is a straight line, so it may cut a corner of the building, and then it isn't floor."""
    found, ends = [], {way.coords[-1]: way for way in storey.ways}
    for door in storey.entrances:
        way = ends.get(door.coords[0])
        inside = way.intersection(storey.outline.buffer(0.3, join_style="mitre")) if way else LineString()
        whole = inside.geom_type == "LineString" and not inside.is_empty and inside.coords[0] == way.coords[0]
        if not whole:
            found.append((None, door))
        else:
            found.append((inside if inside.length <= ENTRANCE_LENGTH else None, Point(inside.coords[-1])))
    return found


def carve(storey: Storey) -> Polygon:
    """Everywhere on the floor you can walk, stairs included."""
    outline = storey.outline
    stairs = [s.shape for s in (*storey.up, *storey.down)]
    lanes = [line.intersection(outline) for line in storey.lanes]
    if storey.halls:
        # The plan says how wide its halls are. Only what joins them still has to be carved.
        known = unary_union([*storey.halls, *stairs, *(s for s, _ in storey.flights)]).buffer(0.2)
        lanes = [piece for lane in lanes for piece in getattr(lane.difference(known), "geoms", [lane.difference(known)]) if piece.length > 0.1]
    width = LINK_WIDTH if storey.halls else CORRIDOR_WIDTH
    lanes = [lane.buffer(width / 2, cap_style="square", join_style="mitre") for lane in lanes]
    # Traced halls have walls as thin as real ones between them, which closing gaps would lose.
    walk = unary_union([*storey.halls, *lanes, *stairs])
    walk = walk if storey.traced else closed(walk)
    # A room beside a corridor whose width is only a guess keeps its own walls.
    if storey.rooms and not storey.halls:
        walk = unary_union([walk.difference(unary_union(storey.rooms).buffer(-0.05)), *(line.buffer(1.1) for line in storey.lanes)])
    # A door in a wall with a hall right behind it needs no way of its own.
    beside = walk.intersection(storey.body).difference(unary_union(stairs))
    ways = [way for way, door in entrances(storey) if way and not doorway(outline, beside, door, BESIDE_DOOR)]
    ways = unary_union([w.buffer(DOOR_WIDTH / 2, cap_style="square", join_style="mitre") for w in ways])
    walk = unary_union([walk, ways])
    left = outline.buffer(-OUTER_WALL, join_style="mitre").difference(walk).buffer(-SLIVER / 2, join_style="mitre").buffer(SLIVER / 2, join_style="mitre")
    wedges = [p for p in polygons(left) if p.area < WEDGE and p.buffer(0.1).intersection(ways).area > 0.05]
    walk = unary_union([walk, *(p.buffer(SLIVER / 2, join_style="mitre") for p in wedges)]).intersection(outline)
    walk = unary_union([walk.intersection(storey.body), unary_union(storey.openings).intersection(outline), *stairs])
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


def beside_stairs(walk, stairs: list[Stair]) -> list[Polygon]:
    """Strips of floor between a stair and the wall it runs along, which only show that the two
    were drawn apart."""
    if not stairs:
        return []
    free = walk.difference(unary_union([s.shape for s in stairs]).buffer(0.01, join_style="mitre"))
    half = BESIDE_STAIR / 2
    wide = free.buffer(-half, join_style="mitre").buffer(half + 0.02, join_style="mitre")
    found = []
    for piece in polygons(free.difference(wide)):
        near = piece.buffer(0.05, join_style="mitre")
        for stair in stairs:
            if stair.along:
                continue
            left, right, far_right, far_left = stair.box
            along = max(near.intersection(LineString(side)).length for side in ((left, far_left), (right, far_right), (far_left, far_right)))
            if along > 0.3 and near.intersection(LineString([left, right])).length < 0.3:
                found.append(piece.buffer(0.03, join_style="mitre"))
                break
    return found


def behind_stairs(walk, storey: Storey) -> list[Polygon]:
    """Floor that's shut in by a stair, such as what's under its landing. Nobody gets there, and
    left open it looks like a room with no way in."""
    stairs = [*storey.up, *storey.down]
    if not stairs:
        return []
    steps, lanes = unary_union([s.shape for s in stairs]), unary_union(storey.lanes)
    ways_on = unary_union([*(s.end(False) for s in storey.up), *(s.end(not s.turns) for s in storey.down)])
    return [
        piece.buffer(0.02, join_style="mitre")
        for piece in polygons(walk.difference(steps.buffer(0.01, join_style="mitre")))
        if piece.area < SHUT_IN and piece.distance(steps) < 0.05
        and piece.buffer(0.05).intersection(ways_on).length < 0.4 and piece.intersection(lanes).length < 0.3
    ]


def lined_up(walk, stairs: list[Stair]):
    """The hall with the small steps taken out of its walls, which are only where two drawings
    of one wall don't quite meet. Stairs stay where they are, and the walls come to them."""
    sides = unary_union([s.shape.exterior for s in stairs]).buffer(0.03) if stairs else Polygon()

    def straightened(ring) -> list:
        points = [np.array(p[:2]) for p in ring.simplify(0.015).coords[:-1]]
        for _ in range(len(points)):
            count = len(points)
            if count < 6:
                break
            best = None
            for i in range(count):
                a, b, c, d = (points[(i + k) % count] for k in range(4))
                before, step, after = b - a, c - b, d - c
                sizes = [float(np.linalg.norm(v)) for v in (before, step, after)]
                if sizes[1] > JOG_AT or min(sizes) < 1e-6 or float(before @ after) < 0.99 * sizes[0] * sizes[2]:
                    continue
                way = before / sizes[0]
                aside = abs(float(way[0] * step[1] - way[1] * step[0]))
                if aside > JOG or min(sizes[0], sizes[2]) < sizes[1]:
                    continue
                if best is None or sizes[1] < best[0]:
                    best = (sizes[1], i)
            if best is None:
                break
            i = best[1]
            z, a, b, c, d, e = (points[(i + k) % count] for k in range(-1, 5))
            held = [LineString([p, q]).intersection(sides).length > 0.3 for p, q in ((a, b), (c, d))]
            first_moves = held[1] and not held[0] or held[0] == held[1] and np.linalg.norm(b - a) < np.linalg.norm(d - c)
            # The one that moves slides along the wall at its other end.
            onto, way, end, beyond = (c, d - c, a, z) if first_moves else (b, b - a, d, e)
            slide = end - beyond
            square = float(way[0] * slide[1] - way[1] * slide[0])
            if abs(square) < 0.3 * np.linalg.norm(way) * np.linalg.norm(slide):
                moved = onto + way * float((end - onto) @ way) / float(way @ way)
            else:
                gone = onto - end
                moved = end + slide * float(way[0] * gone[1] - way[1] * gone[0]) / square
            keep = {(i + k) % count for k in ((0,) if first_moves else (3,))}
            drop = {(i + k) % count for k in (1, 2)}
            points = [moved if k in keep else p for k, p in enumerate(points) if k not in drop]
            points = [p for k, p in enumerate(points) if np.linalg.norm(p - points[k - 1]) > 1e-3]
        return points

    done = []
    for piece in polygons(walk):
        rings = [straightened(ring) for ring in (piece.exterior, *piece.interiors)]
        shape = Polygon(rings[0], [r for r in rings[1:] if len(r) > 2]).buffer(0)
        # If that moved anything further than a small step, two walls crossed.
        moved = shape.symmetric_difference(piece).difference(piece.boundary.buffer(1.5 * JOG))
        done.append(shape if moved.area < 0.5 else piece)
    return unary_union(done)


def opening_below(storey: Storey, walk):
    """The openings over the floor below, right up to the floor beside them, and the stairs that
    go down through them."""
    if storey.below is None or not storey.voids:
        return Polygon()
    hole = unary_union(storey.voids).intersection(storey.body)
    both = unary_union([hole, walk])
    gaps = both.buffer(BY_OPENING, join_style="mitre").buffer(-BY_OPENING, join_style="mitre").difference(both)
    hole = unary_union([hole, gaps.intersection(hole.buffer(2 * BY_OPENING + 0.05, join_style="mitre"))])
    hole = unary_union([hole, *(s.shape for s in storey.down if s.shape.buffer(0.1).intersection(hole).area > 0.3)])
    lanes = unary_union(storey.lanes)
    ledges = [p for p in polygons(walk.difference(hole)) if p.area < LEDGE and p.distance(hole) < 0.05 and not p.intersects(lanes)]
    return unary_union([hole, *ledges]).buffer(0.01, join_style="mitre")


def add_opening(mesh: Mesh, storey: Storey, hole, walk, wall, floor, rail, floor_style: dict, plain: dict) -> None:
    """An opening, down to the floor below, with a rail along it wherever nobody steps onto a stair."""
    mesh.walls(hole, storey.below, storey.z, mix(wall, WHITE, 0.2), inward=True, shade=(80, 235), **plain)
    mesh.flat(hole, storey.below, mix(floor, BLACK, 0.35), **floor_style)
    steps = [s.threshold(up).buffer(0.2) for up, stairs in ((True, storey.up), (False, storey.down)) for s in stairs]
    steps += [s.shape for s in storey.up]  # nor under a stair that climbs over it
    edge = unary_union([p.boundary for p in polygons(hole)]).intersection(walk.buffer(0.05, join_style="mitre"))
    bar = edge.difference(unary_union(steps)).buffer(0.06, cap_style="flat", join_style="mitre")
    mesh.walls(bar, storey.z, storey.z + RAIL, mix(rail, WHITE, 0.55), **plain)
    mesh.flat(bar, storey.z + RAIL, mix(rail, WHITE, 0.8), **plain)


def way_through(shape: Polygon, lane: LineString) -> Polygon:
    """The gap in a partition where people walk through it, square to it."""
    a, b, c = (np.array(p) for p in shape.minimum_rotated_rectangle.exterior.coords[:3])
    way = max((b - a, c - b), key=np.linalg.norm)
    way = way / np.linalg.norm(way)
    middle = np.array(lane.intersection(shape).centroid.coords[0])
    side = np.array([-way[1], way[0]])
    return Polygon([tuple(middle + way * s * PASSAGE / 2 + side * t * PASSAGE) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def partitions(storey: Storey, walk, solid, taken) -> tuple:
    """What stands in the hall, open where people walk through it, and the slits left between it
    and the walls. Nothing stands on the stairs in `taken`."""
    pieces = []
    for shape in storey.standing:
        across = [lane for lane in storey.lanes if lane.intersects(shape)]
        if across:
            shape = shape.difference(unary_union([way_through(shape, lane) for lane in across]))
        pieces += [p for p in polygons(shape.intersection(walk).difference(taken)) if not across or extent(p) > SLIT]
    if not pieces:
        return Polygon(), Polygon()
    pieces = unary_union(pieces)
    near = pieces.buffer(SLIT, join_style="mitre")
    around = unary_union([pieces, solid.intersection(near)])
    slits = around.buffer(SLIT / 2, join_style="mitre").buffer(-SLIT / 2 - 0.001, join_style="mitre").difference(around)
    touching = pieces.buffer(0.02, join_style="mitre")
    slits = [s.buffer(0.02, join_style="mitre") for s in polygons(slits.intersection(walk).difference(taken)) if s.area > 0.002 and s.intersects(touching)]
    return pieces, unary_union(slits).difference(taken) if slits else Polygon()


def on_walls(lines: list[LineString], walk) -> list[LineString]:
    """Each door on the wall it's in, which may have been drawn a little to one side of it."""
    edges = unary_union([p.boundary for p in polygons(walk)])
    found = []
    for line in lines:
        (ax, ay), (bx, by) = line.coords[0][:2], line.coords[-1][:2]
        way = np.array([bx - ax, by - ay])
        length = float(np.linalg.norm(way)) or 1.0
        way /= length
        beside = []
        near = edges.intersection(line.buffer(OFF_WALL, cap_style="flat"))
        for part in getattr(near, "geoms", [near]):
            if part.geom_type != "LineString":
                continue
            for p, q in zip(part.coords, part.coords[1:]):
                run = np.array(q[:2]) - np.array(p[:2])
                size = float(np.linalg.norm(run))
                if size > 0.25 and abs(float(run @ way)) > 0.94 * size:
                    beside.append(LineString([p, q]))
        nearest = min((edge.distance(line) for edge in beside), default=0)
        found += [edge for edge in beside if edge.distance(line) < nearest + 0.12]
    return found


def add_storey(mesh: Mesh, storey: Storey, looks: dict, look_index: dict[str, int]) -> str:
    """One floor, cut open. Returns what it was made from."""
    name, inside = colors(storey.code, looks)
    floor, wall, fill, stair_color = (rgb(inside[k]) for k in ("floor", "wall", "room", "stairs"))
    floor_style = {"look": look_index[f"floor:{name}"], "building": storey.index}
    plain = {"look": 0, "building": storey.index}
    outline, body, z = storey.outline, storey.body, storey.z
    walk = tidied(carve(storey), outline, body) if storey.traced else carve(storey)
    stairs = [*storey.up, *storey.down]
    steps = unary_union([s.shape for s in stairs]) if stairs else Polygon()
    if storey.traced:
        walk = walk.difference(unary_union(beside_stairs(walk, stairs)))
        walk = lined_up(unary_union([walk, steps]), stairs).intersection(unary_union([walk, body])).union(steps)
        walk = walk.difference(unary_union(behind_stairs(walk, storey))).union(steps)
    doorways = unary_union([gap.intersection(outline) for gap in (doorway(outline, walk.difference(steps), door) for _, door in entrances(storey)) if gap])
    if not doorways.is_empty:
        # Crumbs of the wall it goes through aren't left standing beside it.
        walk = unary_union([walk, doorways])
        walk = unary_union([walk, *(p.buffer(0.02, join_style="mitre") for p in polygons(outline.difference(walk)) if p.area < CRUMB and p.distance(doorways) < 0.5)]).intersection(outline)
    walk = unary_union([walk, *storey.mouths])
    shafts = unary_union([*(s for s, _ in storey.flights), *storey.lifts]) if storey.flights or storey.lifts else Polygon()
    hole = storey.hole = opening_below(storey, walk)
    wells = unary_union([hole, *(s.shape for s in storey.down)])

    # To the millimeter: corners left nearly on top of each other would break what follows.
    solid = set_precision(outline.difference(walk).difference(shafts).difference(hole), 0.001)
    solid = solid.buffer(-SLIVER / 4, join_style="mitre").buffer(SLIVER / 4, join_style="mitre").intersection(solid)
    walk = set_precision(outline.difference(solid).difference(shafts).difference(hole), 0.001)
    walk = unary_union([p for p in polygons(walk) if not p.buffer(-SLIVER).is_empty])
    # The walls are a rim on the solid: along the outside, and along everything you can walk through.
    def edges():
        return unary_union([outline.difference(outline.buffer(-OUTER_WALL, join_style="mitre")), unary_union([walk, hole]).buffer(WALL_WIDTH, join_style="mitre"), shafts.buffer(WALL_WIDTH * 0.7, join_style="mitre")]).intersection(solid)

    rim, standing = edges(), Polygon()
    pieces, slits = partitions(storey, walk, solid, steps)
    if not pieces.is_empty:
        solid = unary_union([solid, pieces, slits]).buffer(0)
        walk = set_precision(walk.difference(unary_union([pieces, slits])), 0.001)
        rim, standing = edges(), unary_union([pieces, slits])
    beside = unary_union(beside_stairs(walk, stairs)).difference(steps) if storey.traced else Polygon()
    if not beside.is_empty:
        solid, walk = unary_union([solid, beside]).buffer(0), walk.difference(beside)
        rim = edges()
    rooms = solid.difference(rim)
    rooms = rooms.buffer(-THIN_ROOM / 2, join_style="mitre").buffer(THIN_ROOM / 2 + 0.01, join_style="mitre").intersection(rooms)
    # Nor does a column have a room in it, however thick.
    rooms = unary_union([p for p in polygons(rooms) if p.area > CRUMB or p.intersection(standing).area < p.area / 2])
    rim = solid.difference(rooms)

    mesh.flat(walk.difference(wells), z, floor, **floor_style)
    # A soft shadow at the foot of the walls, and only there: not across a doorway.
    # A hair inside the walls, so that no two edges lie on each other: GEOS can fail where they do.
    clear = walk.difference(wells).buffer(-0.005, join_style="mitre")
    for near, far in ((0, 0.45 * SHADOW), (0.45 * SHADOW, SHADOW)):
        band = clear.intersection(solid.buffer(far, join_style="mitre").buffer(0)).difference(solid.buffer(near, join_style="mitre").buffer(0))
        mesh.fade(band, solid, SHADOW, z + 0.03, (20, 18, 30), 120)
    mesh.flat(rooms, z + WALL, fill, **plain)
    mesh.flat(rim, z + WALL, mix(wall, WHITE, 0.72), **plain)
    mesh.walls(solid, z, z + WALL, wall, shade=(150, 255), **plain)

    add_doors(mesh, storey, walk, rim, looks, plain)
    if not hole.is_empty:
        add_opening(mesh, storey, hole, walk, wall, floor, stair_color, floor_style, plain)
    for stair in storey.down:
        if stair.shape.within(hole):
            continue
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


def add_doors(mesh: Mesh, storey: Storey, walk, rim, looks: dict, style: dict) -> None:
    """Doors, and glass where a hall has an edge but no wall. Each shows on the wall's face and
    again on its cut top, so doors can be found from straight above."""
    for lines, name in ((storey.bare, "partition"), (storey.doors, "door")):
        color = rgb(looks[name])
        lines = on_walls(lines, walk) if storey.traced else lines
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


def add_cover(mesh: Mesh, storey: Storey, seen) -> None:
    """The ground beside a stair that goes down into it. It's invisible, and only hides the
    steps, which would otherwise show through the ground around the floor. What's `seen` below
    ground anyway, like a tunnel, stays that way."""
    level = min(storey.z, 0)
    deep = [stair.shape.buffer(level - stair.low + 3, join_style="mitre") for stair in storey.down if stair.low < level - 0.3]
    if storey.voids and storey.below is not None and storey.below < level - 0.3:
        deep += [shape.buffer(level - storey.below + 3, join_style="mitre") for shape in storey.voids]
    # A floor above the ground may reach further than those under it.
    own = [storey.outline] if storey.z < 0.3 else [*(s.shape for s in storey.down), storey.hole]
    mesh.flat(unary_union(deep).difference(unary_union([seen, *own]).buffer(0.02)), level, (0, 0, 0), alpha=0, building=storey.index, kind=COVER)


def add_connection(mesh: Mesh, kind: str, line, z: float, built, looks: dict, look_index: dict[str, int]) -> None:
    """A bridge or tunnel cut open like the buildings it joins, at the height it crosses."""
    look = looks["connections"][kind]
    deck = line.buffer(CONNECTION_WIDTH / 2, cap_style="flat", join_style="mitre").difference(built.buffer(-0.6))
    if deck.is_empty:
        return
    shell = deck.buffer(0.35, cap_style="flat", join_style="mitre").difference(built).difference(deck)
    # Only its sides: the ends open into the buildings.
    ends = MultiLineString([line]) if isinstance(line, LineString) else line
    for part in ends.geoms:
        for end in (part.coords[0], part.coords[-1]):
            shell = shell.difference(Point(end).buffer(CONNECTION_WIDTH / 2 - 0.1))
    # It goes on just under the floor of the building, which may stop short of the mapped wall.
    mesh.flat(deck, z - 0.03, rgb(look["floor"]), look=look_index[f"floor:{kind}"])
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
