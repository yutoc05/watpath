"""Finds which floors each flight of stairs joins, and how it climbs.

A plan draws a flight on both floors it joins, in the same place, and says nothing about which way
is up. What it does show is where the flight can be stepped onto. If that's the same end on both
floors, it turns back on itself at a landing halfway. If it's one end below and the other above,
it runs straight, as long as there's room to climb a whole storey that way.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import cv2
import numpy as np
import strips
from shapely.geometry import LineString, Point, Polygon
from spaces import Spaces
from tidy import PIXELS_PER_METER

RUN_ON = 2.4  # two flights in line, this close, are one stair with a landing in it
SIDE_BY_SIDE = 0.7  # and two beside each other
OVERLAP = 0.15  # and two that lie over each other by this share of the smaller one, which wind around a well
STEP_OFF = 0.4  # how far from a stair people have stepped off it
STRIP = 0.9  # how far past its end a flight is looked for on
OPEN_END = 0.3  # the share of that strip that has to be hall
WIDE = 1.9  # a stair that turns back on itself has two flights beside each other
LANDING_DEPTH = 1.5
STRAIGHT_RUN = 4.8  # a storey climbed in less than this, in one go, would be a ladder
BESIDE = (0.35, 0.9)  # how far beside a flight the wall it runs along may be: a straight one, or one that turns
INTO = 0.35  # or how far inside its box, which isn't exact
PAST = 2.6  # and how far past its far end, across the landing it turns on
WALLED = 0.6  # the share of a side that has to have a wall along it
THICK = 0.4  # meters: a line right behind the last tread that's thinner than this, on the picture, is just the last tread
IN_LINE = 1.1  # flights over each other whose sides are this close are in one stairwell
ONE_WELL = 0.35  # and so are two that turn, if they have this share of the smaller one in common
HALF_OF_ONE = 0.75  # or a straight one with this much of it inside one that turns
WELL_EDGE = 0.3  # meters: walls this close to a box's edge are around it, not in it
LINE_WIDTH = 0.15  # how thick a wall's line is on the picture
LEFT_OUT = 0.6  # a square meter of treads outside a stair's box is as bad as this many meters of wall in it
AGREE = 1.5  # stairs share a box if that crosses at most this many meters of wall more than one each does
SIDES = ("low", "high", "left", "right")
TIGHTER = 0.85  # a flight only runs askew to its building if that box is this much smaller than a straight one
SAME_PLACE = 0.35  # the share of the smaller one that two floors' drawings of one stair have in common
NEXT_TO = 3.5  # or how far apart their middles may be, where each floor only draws its own half


@dataclass(frozen=True)
class Flight:
    """One floor's drawing of a stair: a box along `heading`, in map meters."""

    heading: float  # degrees, the way it climbs or its opposite
    low: float  # its extent along that way
    high: float
    left: float  # and across it
    right: float
    ends: tuple[float, float] = (0.0, 0.0)  # how much of the floor just past each end is hall
    walls: tuple[float, float, float, float] = (math.inf,) * 4  # how far off they are: past each end, left and right
    landing: np.ndarray | None = field(default=None, compare=False, repr=False)  # the floor between it and the halls

    @property
    def axes(self) -> tuple[np.ndarray, np.ndarray]:
        turn = math.radians(self.heading)
        return np.array([math.cos(turn), math.sin(turn)]), np.array([-math.sin(turn), math.cos(turn)])

    def at(self, along: float, across: float) -> tuple[float, float]:
        u, v = self.axes
        return tuple(float(c) for c in u * along + v * across)

    @property
    def box(self) -> Polygon:
        corners = ((self.low, self.left), (self.high, self.left), (self.high, self.right), (self.low, self.right))
        return Polygon([self.at(*c) for c in corners])

    @property
    def width(self) -> float:
        return self.right - self.left


@dataclass(frozen=True)
class Shown:
    """How a floor shows a stair. Seen from the side it's stepped onto below, `box` goes foot left,
    foot right, far right, far left. Seen from above, a stair that turns has its head there too.
    One that goes around something is `along` a line, up it, `width` meters wide, and `box` is
    its outline."""

    box: tuple[tuple[float, float], ...]
    turns: bool = False
    along: tuple[tuple[float, float], ...] = ()
    width: float = 0.0


@dataclass(frozen=True)
class Stair:
    """Two floors joined, as the lower one shows it (see Shown)."""

    lower: str
    upper: str
    box: tuple[tuple[float, float], ...]
    turns: bool  # back on itself, so its head is beside its foot
    path: tuple[tuple[float, float, float], ...]  # where people walk: x, y, and how far up, from 0 to 1
    along: tuple[tuple[float, float], ...] = ()
    width: float = 0.0
    above: Shown | None = None  # how the upper floor shows it, if differently

    def box_on(self, floor: str) -> tuple[tuple[float, float], ...]:
        return self.above.box if self.above and floor == self.upper else self.box

    def before(self, floor: str, depth: float, inset: float = 0.0) -> Polygon:
        """The floor people step onto it from, or off it to, `depth` deep, and as wide as it is
        but for an `inset` at each side."""
        on = self.above if self.above and floor == self.upper else self
        if on.along:
            (a, b), way = strips.ends(on.along, on.width)[floor == self.upper], on.along[::-1] if floor == self.upper else on.along
            off = np.subtract(way[0], way[1])
        else:
            foot, far = on.box[:2], on.box[2:]
            (a, b), (c, d) = (foot, far) if floor == self.lower or on.turns else (far, foot)
            off = np.add(a, b) - np.add(c, d)
        off = off / np.hypot(*off) * depth
        side = np.subtract(b, a) / math.dist(a, b) * inset
        a, b = np.add(a, side), np.subtract(b, side)
        return Polygon([tuple(a), tuple(b), tuple(b + off), tuple(a + off)])


def climbing_way(spaces: Spaces, mask: np.ndarray) -> float:
    """The way across a flight's treads, in degrees on the map, from the picture alone."""
    found = np.argwhere(mask)
    here = tuple(slice(max(low - 2, 0), high + 3) for low, high in zip(found.min(0), found.max(0)))
    lines = (spaces.labels[here] == 0).astype(np.float32)
    inner = cv2.erode(mask[here].astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    inner = inner if inner.sum() > 30 else mask[here] > 0
    across, down = (cv2.Sobel(lines, cv2.CV_32F, *way, ksize=3)[inner] for way in ((1, 0), (0, 1)))
    ways = [d + quarter for d in (*spaces.directions, spaces.directions[0] + 45) for quarter in (0, 90)]
    # Pictures run down the page, so the map's angles flip.
    change = lambda way: float(((across * math.cos(math.radians(way)) - down * math.sin(math.radians(way))) ** 2).sum())
    return max(ways, key=change)


def flights(spaces: Spaces, stairs: np.ndarray) -> list[Flight]:
    """The flights drawn on a floor, with the pieces of one stair put together."""
    count, labels = cv2.connectedComponents(cv2.morphologyEx(stairs, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)))
    ways: dict[int, dict[float, float]] = {}
    winding: set[int] = set()
    for row in spaces.rows:
        column, line = np.array(row.shape.representative_point().coords[0]) - spaces.origin
        at = labels[int(-line * PIXELS_PER_METER), int(column * PIXELS_PER_METER)]
        if at:
            ways.setdefault(int(at), {})[row.heading] = row.shape.area
            winding |= set() if row.straight else {int(at)}
    found = []
    for index in range(1, count):
        own = labels == index
        way = max(ways[index], key=ways[index].get) if index in ways else climbing_way(spaces, own)
        square = [d + quarter for d in spaces.directions for quarter in (0, 90)]
        nearest = min(square, key=lambda d: abs((way - d + 90) % 180 - 90))
        # A winding stair's treads point every way, so its box goes by the building.
        lines, columns = np.nonzero(own)
        points = np.stack([columns + 0.5, -lines - 0.5], 1) / PIXELS_PER_METER + spaces.origin
        straight, askew = around(points, nearest), around(points, way)
        near = abs((way - nearest + 90) % 180 - 90) < 12 or index in winding
        found.append(straight if near or askew.box.area > TIGHTER * straight.box.area else askew)
    merged = True
    while merged:
        merged = False
        for i, a in enumerate(found):
            j = next((j for j in range(i + 1, len(found)) if one_stair(a, found[j])), None)
            if j is not None:
                b = found.pop(j)
                big = max((a, b), key=lambda f: f.box.area)
                found[i] = around(np.array([*a.box.exterior.coords, *b.box.exterior.coords]), big.heading, stray=0)
                merged = True
                break
    return [f for f in found if f.width > 0.7 and f.high - f.low > 0.8]


def between(corners: list) -> Flight:
    """The flight with these corners, from the end people step onto it."""
    a, b, c, d = (np.array(corner) for corner in corners)
    along = (c + d) / 2 - (a + b) / 2
    return around(np.array([a, b, c, d]), math.degrees(math.atan2(along[1], along[0])), stray=0)


def around(points: np.ndarray, heading: float, stray: float = 1.5) -> Flight:
    """The box around some points. A few `stray` percent of them shouldn't stretch it."""
    u, v = Flight(heading, 0, 0, 0, 0).axes
    (low, high), (left, right) = (np.percentile(points @ axis, (stray, 100 - stray)) for axis in (u, v))
    return Flight(heading, float(low), float(high), float(left), float(right))


def turned_to(flight: Flight, heading: float) -> Flight:
    """The same flight, measured along nearly the same way as another."""
    again = around(np.array(flight.box.exterior.coords), heading, stray=0)
    onward = 1 if math.cos(math.radians(heading - flight.heading)) > 0 else -1
    return replace(again, ends=flight.ends[::onward], walls=(*flight.walls[:2][::onward], *flight.walls[2:][::onward]))


def one_stair(a: Flight, b: Flight) -> bool:
    if a.box.distance(b.box) > RUN_ON:
        return False
    if a.box.intersection(b.box).area > OVERLAP * min(a.box.area, b.box.area):
        return True
    if abs((a.heading - b.heading + 90) % 180 - 90) > 6:
        return a.box.distance(b.box) < 1.0 and max(a.box.area, b.box.area) < 8  # around a well, at right angles
    b = turned_to(b, a.heading)
    shared = lambda p, q, r, s: min(q, s) - max(p, r)
    along, across = shared(a.low, a.high, b.low, b.high), shared(a.left, a.right, b.left, b.right)
    alike = max(a.width, b.width) < 1.5 * min(a.width, b.width)
    in_line = across > 0.7 * min(a.width, b.width) and alike and along > -RUN_ON
    beside = along > 0.6 * min(a.high - a.low, b.high - b.low) and across > -SIDE_BY_SIDE
    return in_line or beside


def past_ends(flight: Flight, spaces: Spaces) -> list[np.ndarray]:
    """The pixels just past each end of a flight."""
    strips = []
    for near, far in ((flight.low - STRIP, flight.low - 0.1), (flight.high + 0.1, flight.high + STRIP)):
        inset = min(0.25, flight.width / 4)
        left, right = flight.left + inset, flight.right - inset
        corners = [flight.at(*c) for c in ((near, left), (far, left), (far, right), (near, right))]
        pixels = (np.array(corners) - spaces.origin) * [PIXELS_PER_METER, -PIXELS_PER_METER]
        strip = np.zeros(spaces.labels.shape, np.uint8)
        strips.append(cv2.fillPoly(strip, [np.round(pixels).astype(np.int32)], 1) > 0)
    return strips


def with_ends(flight: Flight, spaces: Spaces, floor: np.ndarray) -> Flight:
    """The flight, knowing how much of the floor past each of its ends is hall."""
    shares = (float(floor[strip].mean()) if strip.any() else 0.0 for strip in past_ends(flight, spaces))
    return replace(flight, ends=tuple(shares))


def with_walls(flight: Flight, spaces: Spaces) -> Flight:
    """The flight, knowing where the walls of its stairwell are. Treads are drawn short of them,
    and sometimes in only half of the well."""
    walls = cv2.dilate((spaces.walls > 0).astype(np.uint8), np.ones((3, 3), np.uint8)) & (spaces.stairs == 0)
    height, width = walls.shape

    def walled(a: tuple[float, float], b: tuple[float, float]) -> bool:
        """Whether there's a wall most of the way between two points on the flight's own axes."""
        points = np.array([flight.at(*(np.array(a) + (np.array(b) - a) * t)) for t in np.linspace(0.08, 0.92, 24)])
        column, row = np.floor((points - spaces.origin) * [PIXELS_PER_METER, -PIXELS_PER_METER]).astype(int).T
        inside = (column >= 0) & (row >= 0) & (column < width) & (row < height)
        return float((walls[row[inside], column[inside]] > 0).sum()) / len(points) >= WALLED

    def first(side, near: float, far: float) -> float:
        there = [(float(d), walled(*side(d))) for d in np.arange(near, far, 0.04)]
        starts = [d for i, (d, hit) in enumerate(there) if hit and (i == 0 or not there[i - 1][1])]
        ends = [next((e for e, hit in there if e > d and not hit), far) for d in starts]
        # What's right beside the treads may be their own edge. The wall is what comes next, if anything does.
        solid = [d for d, end in zip(starts, ends) if d > 0.3 or end - d > THICK]
        return (solid or starts or [math.inf])[0]

    low, high, left, right = flight.low, flight.high, flight.left, flight.right
    into = min(INTO, flight.width / 4)
    return replace(
        flight,
        walls=(
            first(lambda d: ((low - d, left), (low - d, right)), 0, PAST),
            first(lambda d: ((high + d, left), (high + d, right)), 0, PAST),
            first(lambda d: ((low, left - d), (high, left - d)), -into, BESIDE[1]),
            first(lambda d: ((low, right + d), (high, right + d)), -into, BESIDE[1]),
        ),
    )


@dataclass(frozen=True)
class Joined:
    """Two floors' drawings of one stair, put together."""

    lower: str
    upper: str
    flight: Flight  # as far as it's drawn, then as far as its stairwell goes
    drawn: tuple[Flight, ...]
    onward: int  # 1 if it climbs along the flight's heading first, -1 if against it
    sure: float  # how much the halls around it say so
    turns: bool

    def stair(self) -> Stair:
        whole, onward = self.flight, self.onward
        foot_at, far_at = (whole.low, whole.high)[::onward]
        left, right = (whole.right, whole.left)[::onward]
        box = tuple(whole.at(*p) for p in ((foot_at, left), (foot_at, right), (far_at, right), (far_at, left)))
        step_off = foot_at - onward * STEP_OFF
        middle = lambda share: left + (right - left) * share
        if self.turns:
            landing = far_at - onward * 0.7
            path = [(step_off, middle(0.75), 0), (foot_at, middle(0.75), 0), (landing, middle(0.75), 0.5), (landing, middle(0.25), 0.5), (foot_at, middle(0.25), 1), (step_off, middle(0.25), 1)]
        else:
            path = [(step_off, middle(0.5), 0), (foot_at, middle(0.5), 0), (far_at, middle(0.5), 1), (far_at + onward * STEP_OFF, middle(0.5), 1)]
        return Stair(self.lower, self.upper, box, self.turns, tuple((*whole.at(along, across), up) for along, across, up in path))


def in_its_well(whole: Flight, drawn: tuple[Flight, ...], onward: int, turns: bool) -> Flight:
    """The flight filling its stairwell: as wide as it, and if it turns, up to the wall behind its
    landing. Floors may draw a wall in slightly different places, and the middle one counts."""

    def to_wall(side: int, name: str, outward: int, reach: float) -> float | None:
        at = getattr(whole, name)
        near = sorted(off for f in drawn if -INTO <= (off := f.walls[side] + outward * (getattr(f, name) - at)) <= reach)
        return at + outward * near[(len(near) - 1) // 2] if near else None

    left, right = to_wall(2, "left", -1, BESIDE[turns]), to_wall(3, "right", 1, BESIDE[turns])
    whole = replace(whole, left=whole.left if left is None else left, right=whole.right if right is None else right)
    if not turns:
        return whole
    # The landing, which the plan draws no treads on.
    side, name = (1, "high") if onward > 0 else (0, "low")
    wall = to_wall(side, name, onward, PAST)
    return replace(whole, **{name: getattr(whole, name) + onward * LANDING_DEPTH * 0.6 if wall is None else wall})


def walls_inside(spaces: Spaces, box: Polygon) -> float:
    """How many meters of wall a floor draws inside a box, not counting what's drawn on its treads."""
    inner = box.buffer(-WELL_EDGE, join_style="mitre")
    if inner.is_empty:
        return 0.0
    corners = (np.array(inner.exterior.coords)[:-1] - spaces.origin) * [PIXELS_PER_METER, -PIXELS_PER_METER]
    low = np.clip(np.floor(corners.min(axis=0)).astype(int) - 2, 0, None)
    high = np.ceil(corners.max(axis=0)).astype(int) + 3
    here = (slice(low[1], high[1]), slice(low[0], high[0]))
    walls = (spaces.walls[here] > 0).astype(np.uint8)
    if not walls.size:
        return 0.0
    within = cv2.fillPoly(np.zeros_like(walls), [np.round(corners - low).astype(np.int32)], 1)
    treads = cv2.dilate((spaces.stairs[here] > 0).astype(np.uint8), np.ones((3, 3), np.uint8))
    return float((walls & within & (1 - treads)).sum()) / PIXELS_PER_METER**2 / LINE_WIDTH


def in_one_well(joined: list[Joined], walls: Callable[[str, Polygon], float]) -> list[Joined]:
    """The stairs filling their stairwells, with those over each other in exactly the same place
    and turning the same way, unless their floors draw the stairwell in different places."""
    wells: list[tuple[float, list[Joined], list[int]]] = []
    for i, stair in enumerate(joined):
        alone, alone_off = settled([stair], walls)
        ways = []
        for place, (off, well, members) in enumerate(wells):
            if well[-1].upper == stair.lower and shares_well(joined[members[-1]], stair):
                together, together_off = settled([*(joined[m] for m in members), stair], walls)
                if together_off <= off + alone_off + AGREE:
                    ways.append((together_off - off, place, together, together_off))
        if ways:
            _, place, together, off = min(ways, key=lambda way: way[:2])
            wells[place] = (off, together, [*wells[place][2], i])
        else:
            wells.append((alone_off, alone, [i]))
    placed = {i: stair for _, well, members in wells for i, stair in zip(members, well)}
    return [placed[i] for i in range(len(joined))]


def settled(well: list[Joined], walls: Callable[[str, Polygon], float]) -> tuple[list[Joined], float]:
    """Stairs over each other, all with the box that fits best, and how badly it does. Some floors
    draw only half of a stair, so of all their boxes it's the one that crosses the least wall and
    leaves the fewest treads out."""
    first = max(well, key=lambda stair: (stair.turns, stair.flight.box.area))
    heading, turns = first.flight.heading, first.turns
    alike = [facing(stair, heading) for stair in well if stair.turns == turns]
    says = sum(stair.onward * stair.sure for stair in alike)
    onward = first.onward if says == 0 else 1 if says > 0 else -1
    tries = [(stair.flight, tuple(turned_to(f, heading) for f in stair.drawn)) for stair in alike]
    in_line = [t for t in tries if all(abs(getattr(t[0], side) - getattr(first.flight, side)) < IN_LINE for side in SIDES)]
    middle = Flight(heading, *(float(np.median([getattr(flight, side) for flight, _ in in_line])) for side in SIDES))
    tries = [(middle, tuple(f for _, drawn in in_line for f in drawn)), *tries]
    if turns:
        tries += [(f, (f,)) for _, drawn in tries[1:] for f in drawn if f.width > WIDE]
    floors = sorted({name for stair in well for name in (stair.lower, stair.upper)})
    treads = [f.box for stair in well for f in stair.drawn]

    def misfit(flight: Flight) -> float:
        left_out = sum(t.difference(flight.box).area for t in treads)
        return sum(walls(name, flight.box) for name in floors) + LEFT_OUT * left_out

    best = min((in_its_well(flight, drawn, onward, turns) for flight, drawn in tries), key=misfit)
    return [replace(stair, flight=best, onward=onward, turns=turns) for stair in well], misfit(best)


def facing(stair: Joined, heading: float) -> Joined:
    """The same stair, measured along a heading that's nearly its own or the opposite."""
    same = math.cos(math.radians(heading - stair.flight.heading)) > 0
    return replace(stair, flight=turned_to(stair.flight, heading), onward=stair.onward if same else -stair.onward)


def shares_well(a: Joined, b: Joined) -> bool:
    """Whether two stairs, one over the other, go up through one stairwell."""
    if lined_up(a, b):
        return True
    if not (a.turns or b.turns) or abs((a.flight.heading - b.flight.heading + 90) % 180 - 90) > 6:
        return False
    smaller, bigger = sorted((a, b), key=lambda stair: stair.flight.box.area)
    shared = smaller.flight.box.intersection(bigger.flight.box).area / smaller.flight.box.area
    # A straight flight is half of one that turns if it's inside it.
    return shared > (ONE_WELL if a.turns and b.turns else HALF_OF_ONE if bigger.turns else 1)


def lined_up(a: Joined, b: Joined) -> bool:
    if a.turns != b.turns or abs((a.flight.heading - b.flight.heading + 90) % 180 - 90) > 6:
        return False
    b = facing(b, a.flight.heading)
    if not a.turns and a.onward != b.onward:
        return False
    return all(abs(getattr(a.flight, side) - getattr(b.flight, side)) < IN_LINE for side in SIDES)


def join(lower: tuple[str, Flight], upper: tuple[str, Flight]) -> Joined | None:
    """The stair two floors' drawings show, or nothing if neither says where to step onto it."""
    (below, a), (above, b) = lower, upper
    # The bigger drawing has the whole stair: the other is cut where the floor cuts it.
    whole = max((a, b), key=lambda f: f.box.area)
    if a.box.intersection(b.box).area < SAME_PLACE * min(a.box.area, b.box.area):
        if a.box.distance(b.box) > 0.8 or a.box.centroid.distance(b.box.centroid) > NEXT_TO:
            return None
        whole = replace(around(np.array([*a.box.exterior.coords, *b.box.exterior.coords]), whole.heading, stray=0), ends=whole.ends)
    a, b = (turned_to(f, whole.heading) for f in (a, b))
    foot, head = (list(f.ends) for f in (a, b))
    # An end that opens onto a hall below but not above is the foot, and the other way around.
    low_is_foot = foot[0] + head[1] >= foot[1] + head[0]
    first, last = (0, 1) if low_is_foot else (1, 0)
    near = max((0, 1), key=lambda end: foot[end] + head[end])
    one_way_in = foot[1 - near] < OPEN_END and head[1 - near] < OPEN_END
    turns = whole.width > WIDE and (one_way_in or whole.high - whole.low < STRAIGHT_RUN)
    start = near if turns else first
    onward = 1 if start == 0 else -1
    sure = abs(foot[0] + head[0] - foot[1] - head[1]) if turns else abs(foot[0] + head[1] - foot[1] - head[0])
    return Joined(below, above, whole, (a, b), onward, sure, turns)


def by_hand(lower: str, upper: str, below: Shown, above: Shown | None = None) -> Stair:
    """The stair a floor shows like this. One that comes out on another side than it's entered
    from, or that the two sheets don't draw in the same place, looks different from `above`."""
    way = climbed(below)
    if above:
        way = [*(p for p in way if p[2] <= 0.5), *(p for p in climbed(above) if p[2] >= 0.5)]
    return Stair(lower, upper, below.box, below.turns, tuple(way), below.along, below.width, above)


def climbed(shown: Shown) -> list[tuple[float, float, float]]:
    """Where people walk up it: x, y, and how far up, with a point halfway."""
    if shown.along:
        line = LineString(shown.along)
        stops = sorted({0.0, 0.5, *(line.project(Point(p), normalized=True) for p in shown.along), 1.0})
        way = [(*line.interpolate(share, normalized=True).coords[0], share) for share in stops]
        (a, b), (d, c) = (np.array([p[:2] for p in end]) for end in (way[:2], way[:-3:-1]))
        off = lambda end, before: end + (end - before) / np.hypot(*(end - before)) * STEP_OFF
        return [(*off(a, b), 0.0), *way, (*off(d, c), 1.0)]
    left, right, far_right, far_left = (np.array(p, float) for p in shown.box)
    length = float(np.hypot(*(far_left + far_right - left - right))) / 2
    at = lambda across, along: tuple((left + (right - left) * across) * (1 - along / length) + (far_left + (far_right - far_left) * across) * along / length)
    if shown.turns:
        landing = length - 0.7
        stops = [(0.75, -STEP_OFF, 0.0), (0.75, 0, 0.0), (0.75, landing, 0.5), (0.25, landing, 0.5), (0.25, 0, 1.0), (0.25, -STEP_OFF, 1.0)]
    else:
        stops = [(0.5, -STEP_OFF, 0.0), (0.5, 0, 0.0), (0.5, length / 2, 0.5), (0.5, length, 1.0), (0.5, length + STEP_OFF, 1.0)]
    return [(*at(across, along), up) for across, along, up in stops]


def stairs_between(
    floors: list[tuple[str, list[Flight]]],
    walls: Callable[[str, Polygon], float] = lambda floor, box: 0.0,
    known: list[Stair] = (),
    none: list[tuple[str, Polygon]] = (),
) -> list[Stair]:
    """Every stair in a building, from its floors in order, lowest first. `walls` says how many
    meters of wall a floor has inside a box. What's found where one is `known`, or in a place
    known to have `none` up from a floor, gives way to it."""
    settled_places = [*((k.lower, Polygon(box)) for k in known for box in (k.box, k.box_on(k.upper))), *none]
    found: list[Joined] = []
    for (below, lower), (above, upper) in zip(floors, floors[1:]):
        fits = lambda a, b: (a.box.intersection(b.box).area, -a.box.centroid.distance(b.box.centroid))
        pairs = sorted(((*fits(a, b), i, j) for i, a in enumerate(lower) for j, b in enumerate(upper)), reverse=True)
        used: set[tuple[int, int]] = set()
        for *_, i, j in pairs:
            if any(i == p or j == q for p, q in used):
                continue
            stair = join((below, lower[i]), (above, upper[j]))
            if stair:
                used.add((i, j))
                found.append(stair)
    found = [
        joined
        for joined in found
        if not any(
            lower == joined.lower and joined.flight.box.intersection(place).area > OVERLAP * joined.flight.box.area
            for lower, place in settled_places
        )
    ]
    return [*known, *(stair.stair() for stair in in_one_well(found, walls))]
