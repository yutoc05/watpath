"""Finds which floors each flight of stairs joins, and how it climbs.

A plan draws a flight on both floors it joins, in the same place, and says nothing about which way
is up. What it does show is where the flight can be stepped onto. If that's the same end on both
floors, it turns back on itself at a landing halfway. If it's one end below and the other above,
it runs straight, as long as there's room to climb a whole storey that way.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import cv2
import numpy as np
from shapely.geometry import Polygon
from spaces import Spaces
from tidy import PIXELS_PER_METER

RUN_ON = 2.4  # two flights in line, this close, are one stair with a landing in it
SIDE_BY_SIDE = 0.7  # and two beside each other
STRIP = 0.9  # how far past its end a flight is looked for on
OPEN_END = 0.3  # the share of that strip that has to be hall
WIDE = 1.9  # a stair that turns back on itself has two flights beside each other
LANDING_DEPTH = 1.5
STRAIGHT_RUN = 4.8  # a storey climbed in less than this, in one go, would be a ladder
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
class Stair:
    """Two floors joined. Seen from its foot, `box` goes foot left, foot right, far right, far left."""

    lower: str
    upper: str
    box: tuple[tuple[float, float], ...]
    turns: bool  # back on itself, so its head is beside its foot
    path: tuple[tuple[float, float, float], ...]  # where people walk: x, y, and how far up, from 0 to 1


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
        way = nearest if abs((way - nearest + 90) % 180 - 90) < 12 or index in winding else way
        lines, columns = np.nonzero(own)
        points = np.stack([columns + 0.5, -lines - 0.5], 1) / PIXELS_PER_METER + spaces.origin
        found.append(around(points, way))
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
    ends = flight.ends if math.cos(math.radians(heading - flight.heading)) > 0 else flight.ends[::-1]
    return replace(again, ends=ends)


def one_stair(a: Flight, b: Flight) -> bool:
    if a.box.distance(b.box) > RUN_ON:
        return False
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


def join(lower: tuple[str, Flight], upper: tuple[str, Flight]) -> Stair | None:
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
    at = (whole.low, whole.high)
    foot_at, far_at = at[start], at[1 - start]
    onward = 1 if far_at > foot_at else -1
    if turns:
        far_at += onward * LANDING_DEPTH * 0.6  # the landing, which the plan draws no treads on
    left, right = (whole.right, whole.left) if onward > 0 else (whole.left, whole.right)
    box = tuple(whole.at(*p) for p in ((foot_at, left), (foot_at, right), (far_at, right), (far_at, left)))
    step_off = foot_at - onward * 0.4
    middle = lambda share: left + (right - left) * share
    if turns:
        landing = far_at - onward * 0.7
        path = [(step_off, middle(0.75), 0), (foot_at, middle(0.75), 0), (landing, middle(0.75), 0.5), (landing, middle(0.25), 0.5), (foot_at, middle(0.25), 1), (step_off, middle(0.25), 1)]
    else:
        path = [(step_off, middle(0.5), 0), (foot_at, middle(0.5), 0), (far_at, middle(0.5), 1), (far_at + onward * 0.4, middle(0.5), 1)]
    return Stair(below, above, box, turns, tuple((*whole.at(along, across), up) for along, across, up in path))


def stairs_between(floors: list[tuple[str, list[Flight]]]) -> list[Stair]:
    """Every stair in a building, from its floors in order, lowest first."""
    found = []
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
    return found
