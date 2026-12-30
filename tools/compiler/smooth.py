"""Takes the raggedness out of a floor's walls.

A hall traced from a plan has every column, recess and door jamb in its edge. They're true, and
nobody finds their way by them, so its walls are made as plain as they can be: small steps, notches
and stubs go, cheapest first, by moving a wall onto the one beside it. What people walk along always
stays open, and no wall between two spaces is lost.
"""

from __future__ import annotations

import math

import numpy as np
from arms import polygons
from shapely.geometry import Polygon
from shapely.ops import unary_union

STEP = 2.4       # meters: the deepest step taken out of a wall
NOTCH = 4.2      # meters: the widest notch or stub, however deep,
SHALLOW = 2.0    # meters: and how deep a wider one may be
GIVEN = 14.0     # square meters: the most floor one change gives or takes,
NOOK = 18.0      # or a notch that's too narrow to be more than a dead end
SLIGHT = 1.3     # meters: a step no deeper than this goes, however long the wall behind it is
CORNER = 2.4     # meters: a corner cut off by less than this is a corner
LONG = 1.0       # meters: a shorter wall is no guide to where the next one should go,
AHEAD = 9        # and this many corners further on isn't the same bit of wall any more
SHARP = 0.5      # the cosine of the sharpest corner made, unless there was a sharper one
SLOP = 0.03      # meters: two walls that miss each other by this much meet
PARALLEL = 0.12  # how far two walls may turn from each other, as a sine
WALL = 0.4       # meters: at least this much stays between two spaces
ODD_ISLAND = 22.0  # square meters: and so is one this small that's no box
ISLAND = 6.0     # square meters: something smaller standing in a hall is left out


def plain(shape, clear, shut, step: float = STEP, given: float = GIVEN):
    """The shape with plainer edges. What's in `clear` stays in it, and what's in `shut` stays out."""
    now = unary_union(shape)
    clear, shut = unary_union(clear), unary_union(shut)
    small = [Polygon(ring) for part in polygons(now) for ring in part.interiors]
    small = [hole for hole in small if hole.area < min(ISLAND if square(hole) else ODD_ISLAND, given)]
    now = unary_union([now, *(hole.buffer(0.01, join_style="mitre") for hole in small if not touches(hole, shut))])
    done = []
    parts = polygons(now)
    for index, part in enumerate(parts):
        others = unary_union(parts[:index] + parts[index + 1:])
        done.append(Plainer(part, others, clear, shut, step, given).run())
        parts[index] = done[-1]
    return unary_union(done)


def square(shape: Polygon) -> bool:
    return shape.area > 0.8 * shape.minimum_rotated_rectangle.area


def touches(a, b) -> bool:
    return a.intersection(b).area > 0.02


def cross(a, b) -> float:
    return float(a[0] * b[1] - a[1] * b[0])


def meeting(p, along, q, way, reach: float):
    """Where the line through p meets the one through q, unless that's further than `reach` from p."""
    turn = cross(along, way)
    if abs(turn) < 1e-9:
        return None
    spot = p + along * (cross(q - p, way) / turn)
    return spot if math.dist(spot, p) <= reach else None


def sharpest(line: list) -> float:
    """How far back on itself a line turns at its worst, as a cosine: 1 is right back."""
    turns = [(a - b, c - b) for a, b, c in zip(line, line[1:], line[2:])]
    return max((float(u @ v) / ((math.hypot(*u) * math.hypot(*v)) or 1) for u, v in turns), default=-1.0)


def without_repeats(points: list) -> list:
    """A ring without corners that turn nowhere."""
    while len(points) > 3:
        for i, here in enumerate(points):
            before, after = here - points[i - 1], points[(i + 1) % len(points)] - here
            a, b = math.hypot(*before), math.hypot(*after)
            if a < 0.005 or b < 0.005 or abs(cross(before, after)) < 0.004 * a * b:
                del points[i]
                break
        else:
            break
    return points


class Plainer:
    def __init__(self, part: Polygon, others, clear, shut, step: float, given: float):
        self.others, self.clear, self.shut = others, clear, shut
        self.step, self.given = step, given
        self.rings = [without_repeats([np.array(p[:2]) for p in ring.coords[:-1]]) for ring in (part.exterior, *part.interiors)]
        self.refused: set[tuple] = set()
        self.now = part

    def run(self) -> Polygon:
        for _ in range(4000):
            found = sorted(((cost, number, k, options) for number, ring in enumerate(self.rings) for k, (cost, options) in enumerate(self.changes(ring))), key=lambda c: c[:3])
            if not any(self.change(number, options) for _, number, _, options in found):
                break
        return self.now

    def changes(self, ring: list):
        """Every way to make a ring plainer: what it costs, the stretch of the ring it replaces, and the
        ground between the two."""
        count = len(ring)
        if count < 5:
            return
        yield from self.carried_on(ring)
        yield from self.squared(ring)
        for i in range(count):
            a, b, c, d = (ring[(i + k) % count] for k in range(4))
            before, step, after = b - a, c - b, d - c
            sizes = [math.hypot(*v) for v in (before, step, after)]
            turn = cross(before, after) / (sizes[0] * sizes[2])
            if abs(turn) > PARALLEL:
                if sizes[1] < CORNER and (corner := meeting(b, before, c, after, 2 * CORNER)) is not None:
                    if float((corner - b) @ before) > 0 and float((corner - c) @ after) < 0:
                        yield abs(cross(corner - b, c - b)) / 2, (i, 4, [a, corner, d], [b, corner, c])
                continue
            deep = abs(cross(before, step)) / sizes[0]
            if float(before @ after) > 0:
                z, e = ring[i - 1], ring[(i + 4) % count]
                for moved, size in ((True, sizes[0]), (False, sizes[2])):
                    if deep > self.step or (deep > SLIGHT and deep * size > self.given) or count < 6:
                        continue
                    if moved and (onto := meeting(a, a - z, c, after, 2 * deep + SLIGHT)) is not None:
                        yield deep * size, (i - 1, 5, [z, onto, d], [a, b, c, onto])
                    elif not moved and (onto := meeting(d, d - e, b, before, 2 * deep + SLIGHT)) is not None:
                        yield deep * size, (i, 5, [a, onto, e], [b, c, d, onto])
            else:
                shorter = min(sizes[0], sizes[2])
                if deep * shorter > (min(NOOK, 2 * self.given) if deep < NOTCH else self.given) or (deep > NOTCH and shorter > min(SHALLOW, self.step)):
                    continue
                if sizes[0] <= sizes[2]:
                    foot = c + after * float((a - c) @ after) / sizes[2] ** 2
                    yield deep * shorter, (i, 4, [a, foot, d], [a, b, c, foot])
                else:
                    foot = a + before * float((d - a) @ before) / sizes[0] ** 2
                    yield deep * shorter, (i, 4, [a, foot, d], [foot, b, c, d])

    def squared(self, ring: list):
        """Each thorn cut back to where it has a square end."""
        count = len(ring)
        for i in range(count):
            a, b, c, d = (ring[(i + k) % count] for k in range(4))
            for tip, near, far, forward in ((b, a, c, True), (c, d, b, False)):
                # `far` is the end of the thorn's shorter side, and `near` that of its longer one.
                long, short = near - tip, far - tip
                size = math.hypot(*long)
                if math.hypot(*short) > size or float(long @ short) <= SHARP * size * math.hypot(*short):
                    continue
                foot = tip + long * float(long @ short) / size**2
                area = abs(cross(foot - tip, short)) / 2
                if area <= self.given:
                    yield area, (i, 3, [a, foot, c], [b, c, foot]) if forward else (i + 1, 3, [b, foot, d], [c, foot, b])

    def carried_on(self, ring: list):
        """Each wall going straight on to where it meets its ring again, past whatever is in between."""
        count = len(ring)
        for way in (1, -1):
            for i in range(count):
                at = lambda k: ring[(i + way * k) % count]
                a, b = at(0), at(1)
                along = b - a
                length = math.hypot(*along)
                if length < LONG:
                    continue
                deep, passed = 0.0, [b]
                for m in range(2, min(AHEAD, count - 2)):
                    c, d = at(m), at(m + 1)
                    passed.append(c)
                    deep = max(deep, abs(cross(along, c - b)) / length)
                    if deep > self.step:
                        break
                    turn = cross(along, d - c)
                    if abs(turn) < 1e-9:
                        continue
                    far, share = cross(c - b, d - c) / turn, cross(c - b, along) / turn
                    if far < 0 or not -SLOP <= share * math.dist(c, d) <= math.dist(c, d) + SLOP:
                        continue
                    onto = b + along * far
                    corners = [*passed, onto]
                    area = abs(sum(cross(p, q) for p, q in zip(corners, corners[1:] + corners[:1]))) / 2
                    if area <= self.given:
                        new, start = ([a, onto, d], i) if way > 0 else ([d, onto, a], i - m - 1)
                        yield area, (start, m + 2, new, corners)
                    break

    def change(self, number: int, options) -> bool:
        ring = self.rings[number]
        start, length, new, corners = options
        old = [ring[(start + k) % len(ring)] for k in range(length)]
        key = tuple(round(float(v), 2) for p in (*old, *new) for v in p)
        if key in self.refused:
            return False
        self.refused.add(key)
        between = Polygon(corners)
        if not between.is_valid and between.area > 1e-4:
            # A wall that slides past the next one turns itself inside out.
            return False
        rest = [ring[(start + length + k) % len(ring)] for k in range(len(ring) - length)]
        after = without_repeats([np.array(p) for p in (*new, *rest)])
        if len(after) < 4 or sharpest(new) > max(SHARP, sharpest(old)) or not self.allowed(between):
            return False
        rings = [after if k == number else r for k, r in enumerate(self.rings)]
        made = Polygon(rings[0], rings[1:])
        if not made.is_valid or abs(made.area - self.now.area) > between.area + 0.05:
            return False
        self.rings, self.now = rings, made
        return True

    def allowed(self, between: Polygon) -> bool:
        if between.area < 1e-4:
            return True
        inside = self.now.intersection(between).area
        if inside > between.area - 0.02:
            return not touches(between, self.clear)
        if inside > 0.02 or touches(between, self.shut):
            return False
        # Something else to walk on right behind it, and it would be the wall between them that goes.
        near = between.buffer(WALL, join_style="mitre")
        beyond = unary_union([self.now.intersection(near), self.others.intersection(near)])
        return all(piece.distance(between) < 0.01 for piece in polygons(beyond) if piece.area > 0.001)
