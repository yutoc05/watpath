"""Turns a hall's ragged pixels into the shape its walls make.

On a plan, doors swing into halls and out of them, columns stand in the way, and lettering
crosses everything. The 3D map wants none of that: a hall is its walls, straight, in the few
directions the building is built in.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

PIXELS_PER_METER = 12
DOOR = 2.05  # a pocket off the side of a hall narrower than this is a doorway, even a double one
SLIM = (5.0, 1.15)  # a hall narrower than that still holds a brush this long and wide, which facing doorways don't
NOTCH = 1.3  # what juts into a hall by less than this is an open door or a column
JOG = 0.55  # steps in a wall smaller than this are ironed out
SMALLEST_HALL = 6.0  # square meters


def wall_directions(segments: np.ndarray) -> list[float]:
    """The ways a building's walls run, in degrees from 0 to 90, longest first, at most four."""
    steps = segments[:, 1] - segments[:, 0]
    lengths = np.hypot(steps[:, 0], steps[:, 1])
    angles = np.degrees(np.arctan2(steps[:, 1], steps[:, 0])) % 90
    angles, lengths = angles[lengths > 0.8], lengths[lengths > 0.8]
    total = np.bincount((angles * 2).astype(int) % 180, weights=lengths, minlength=180)
    total = total + np.roll(total, 1) + np.roll(total, -1)
    found: list[float] = []
    for index in np.argsort(-total):
        guess = index / 2 + 0.25
        if total[index] < 0.12 * total.max() or len(found) == 4:
            break
        if all(min(abs(guess - f), 90 - abs(guess - f)) > 7 for f in found):
            off = (angles - guess + 45) % 90 - 45
            near = np.abs(off) < 1.5
            found.append(float((guess + np.average(off[near], weights=lengths[near])) % 90))
    return found


def brush(long: float, wide: float, degrees: float) -> np.ndarray:
    """A rectangle of pixels, sized in meters and turned. Pictures run down, so the angle flips."""
    u, v = long * PIXELS_PER_METER / 2, wide * PIXELS_PER_METER / 2
    side = int(math.ceil(math.hypot(u, v))) * 2 + 1
    c, s = math.cos(-math.radians(degrees)), math.sin(-math.radians(degrees))
    corners = np.array([[-u, -v], [u, -v], [u, v], [-u, v]]) @ np.array([[c, s], [-s, c]]) + side // 2
    return cv2.fillPoly(np.zeros((side, side), np.uint8), [np.round(corners * 16).astype(np.int32)], 1, shift=4)


def pieces(mask: np.ndarray):
    """Each connected piece: where it is, its own pixels there, its area and its length."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        here = (slice(y, y + h), slice(x, x + w))
        own = labels[here] == index
        spots = np.argwhere(own)[:, ::-1].astype(np.float32)
        length = max(cv2.minAreaRect(spots)[1]) if len(spots) > 2 else 1
        yield here, own, area / PIXELS_PER_METER**2, length / PIXELS_PER_METER


def clean(mask: np.ndarray, directions: list[float], inside: np.ndarray) -> np.ndarray:
    """Fills what juts into the halls and cuts off what only a door opens into."""
    pad = 30
    padded = cv2.copyMakeBorder(mask, pad, pad, pad, pad, cv2.BORDER_CONSTANT)
    closed = np.minimum.reduce([cv2.morphologyEx(padded, cv2.MORPH_CLOSE, brush(NOTCH, NOTCH, d)) for d in directions])
    halls = mask.copy()
    for here, own, area, length in pieces(closed[pad:-pad, pad:-pad] & (1 - mask)):
        # Anything longer is a wall between two halls.
        if length < 2.2 and area < 3:
            halls[here][own] = 1
    halls &= inside
    brushes = [brush(DOOR, DOOR, d) for d in directions] + [
        brush(*SLIM, d + turn) for d in directions for turn in (0, 90)
    ]
    kept = np.maximum.reduce([cv2.morphologyEx(halls, cv2.MORPH_OPEN, b) for b in brushes])
    for here, own, area, _ in pieces(kept):
        if area < SMALLEST_HALL:
            kept[here][own] = 0
    return kept


class Wall:
    """One side of a ring: its normal, how far along the normal it lies, its length and middle."""

    def __init__(self, normal, offset, length, middle):
        self.normal, self.offset, self.length, self.middle = normal, offset, length, middle

    @classmethod
    def between(cls, a: np.ndarray, b: np.ndarray, directions: list[float]) -> Wall:
        length = float(np.hypot(*(b - a)))
        heading = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
        off = min(((heading - d + 45) % 90 - 45 for d in directions), key=abs)
        # Short sides are mostly noise, so they give way further.
        if abs(off) < (9 if length > 1.5 else 25):
            heading -= off
        along = np.array([math.cos(math.radians(heading)), math.sin(math.radians(heading))])
        normal, middle = np.array([-along[1], along[0]]), (a + b) / 2
        return cls(normal, float(normal @ middle), length, middle)

    @property
    def along(self) -> np.ndarray:
        return np.array([self.normal[1], -self.normal[0]])

    def continues(self, other: Wall) -> bool:
        return bool(self.normal @ other.normal > 0.995 and abs(self.offset - self.normal @ other.middle) < JOG)

    def joined(self, other: Wall) -> Wall:
        if other.length > self.length:
            return other.joined(self)
        length = self.length + other.length
        offset = (self.offset * self.length + self.normal @ other.middle * other.length) / length
        return Wall(self.normal, offset, length, (self.middle * self.length + other.middle * other.length) / length)


def merge_walls(walls: list[Wall]) -> list[Wall]:
    """Joins stretches of one wall, across the small jogs between them."""
    merged = True
    while merged and len(walls) > 4:
        merged = False
        for i in range(len(walls)):
            walls = walls[i:] + walls[:i]
            first, second, third = walls[:3]
            if first.continues(second):
                walls, merged = [first.joined(second), *walls[2:]], True
            elif second.length < JOG and len(walls) > 5 and first.continues(third):
                walls, merged = [first.joined(third), *walls[3:]], True
            if merged:
                break
            walls = walls[-i:] + walls[:-i] if i else walls
    return walls


def straighten(ring, directions: list[float]) -> list[tuple[float, float]]:
    """The ring with its sides turned to the building's directions and its small jogs gone."""
    points = [np.array(p[:2], float) for p in ring][:-1]
    sides = [(a, b) for a, b in zip(points, points[1:] + points[:1]) if np.hypot(*(b - a)) > 1e-6]
    walls = merge_walls([Wall.between(a, b, directions) for a, b in sides])
    corners = []
    for before, wall in zip([walls[-1], *walls], walls):
        cross = before.normal[0] * wall.normal[1] - before.normal[1] * wall.normal[0]
        if abs(cross) > 0.17:
            corners.append(
                (
                    (before.offset * wall.normal[1] - wall.offset * before.normal[1]) / cross,
                    (before.normal[0] * wall.offset - wall.normal[0] * before.offset) / cross,
                )
            )
            continue
        # Nearly parallel, so they never meet: step from the end of one to the start of the next.
        for side, end in ((before, 0.5), (wall, -0.5)):
            spot = side.middle + side.along * side.length * end
            corners.append(tuple(spot - side.normal * (side.normal @ spot - side.offset)))
    return corners


def outline(shape: Polygon, directions: list[float]) -> Polygon:
    """The hall with straight walls, or as it was wherever that would move it too far."""

    def tidied(ring, most: float) -> Polygon:
        before = Polygon(ring)
        corners = straighten(ring.coords, directions) if len(ring.coords) > 4 else []
        after = Polygon(corners).buffer(0) if len(corners) > 2 else before
        return after if after.symmetric_difference(before).area < most else before

    size = Polygon(shape.exterior).area
    result = tidied(shape.exterior, max(3, 0.09 * size))
    holes = [tidied(ring, max(2.5, 0.25 * Polygon(ring).area)) for ring in shape.interiors]
    if holes:
        result = result.difference(unary_union(holes))
    return max(getattr(result, "geoms", [result]), key=lambda part: part.area)


def flight(shape: Polygon, directions: list[float]) -> Polygon:
    """A flight of stairs as the rectangle it fills, if it fills one."""
    points, best = np.array(shape.exterior.coords), None
    for degrees in directions:
        along = np.array([math.cos(math.radians(degrees)), math.sin(math.radians(degrees))])
        across = np.array([-along[1], along[0]])
        x, y = points @ along, points @ across
        corners = [
            along * i + across * j
            for i, j in ((x.min(), y.min()), (x.max(), y.min()), (x.max(), y.max()), (x.min(), y.max()))
        ]
        box = Polygon(corners)
        if best is None or box.area < best.area:
            best = box
    return best if best is not None and shape.area > 0.62 * best.area else shape.simplify(0.3)
