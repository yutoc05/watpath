"""Fits straight walls to a hall's outline.

An outline off a plan wobbles: doors stand open across it, columns and recesses bite into it, and
its pixels step. Its walls run in a few directions, so the outline is cut into the runs that such
walls explain best. Each run costs something, which is why a recess a door sits in isn't worth
the four corners it would take, and a real corner is.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union
from tidy import PIXELS_PER_METER

STEP = 0.25  # meters between the points an outline is followed by
RUN = 0.5  # what one more wall costs, in square meters off times meters along
TURNED = 0.9  # and on top, one that runs in none of the building's own directions
SKEWED = 1.6  # or halfway between them, which few do
UNDRAWN = 0.8  # and for each meter of it that the plan draws no such wall along
ALIKE = 10.0  # degrees between a wall and the lines drawn beside it
SMALL = 40.0  # meters: around anything smaller, a wall costs less
CURVE_RUN = 0.22  # along a curve, walls are short and turn freely
LONGEST = 140.0  # meters
CORNER_REACH = 1.2  # two walls that meet further than this from where they part are joined by a step


class Grain:
    """Which way the lines of a plan run, around any point of it."""

    def __init__(self, walls: np.ndarray, origin: tuple[float, float]):
        lines = (walls > 0).astype(np.float32)
        across, down = (cv2.Sobel(lines, cv2.CV_32F, *way, ksize=3) for way in ((1, 0), (0, 1)))
        blur = lambda image: cv2.GaussianBlur(image, (0, 0), 0.35 * PIXELS_PER_METER)
        xx, yy, xy = blur(across * across), blur(down * down), blur(across * -down)
        # Along a wall is square to the way it changes. Pictures run down, so `down` flips.
        self.angle = np.degrees(np.arctan2(2 * xy, xx - yy)) / 2 + 90
        self.clear = np.hypot(xx - yy, 2 * xy) > np.maximum(0.45 * (xx + yy), 0.02)
        self.origin = origin

    def along(self, points: np.ndarray, ways: np.ndarray) -> np.ndarray:
        """For each point and way, in degrees, whether a wall is drawn there that runs that way."""
        column, row = np.floor((points - self.origin) * [PIXELS_PER_METER, -PIXELS_PER_METER]).astype(int).T
        column, row = np.clip(column, 0, self.angle.shape[1] - 1), np.clip(row, 0, self.angle.shape[0] - 1)
        off = np.abs((self.angle[row, column][:, None] - ways + 90) % 180 - 90)
        return self.clear[row, column][:, None] & (off < ALIKE)


def followed(ring) -> np.ndarray:
    """A closed ring as points STEP apart, starting at a corner of the building's shape."""
    points = np.asarray(ring, float)[:, :2]
    if np.allclose(points[0], points[-1]):
        points = points[:-1]
    closed = np.vstack([points, points[:1]])
    along = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(closed, axis=0).T))])
    count = max(8, int(round(along[-1] / STEP)))
    at = np.linspace(0, along[-1], count, endpoint=False)
    return np.stack([np.interp(at, along, closed[:, k]) for k in (0, 1)], 1)


def headings(directions: list[float], curved: bool, around: float) -> tuple[np.ndarray, np.ndarray]:
    """Every way a wall may run, in degrees, and what choosing it costs on a ring this long."""
    own = [d + quarter for d in directions for quarter in (0, 90)]
    turned = [directions[0] + 7.5 * k for k in range(24)]
    turned = [t for t in turned if all(abs((t - o + 90) % 180 - 90) > 3 for o in own)]
    if curved:
        return np.array(own + turned), np.array([CURVE_RUN] * len(own) + [1.5 * CURVE_RUN] * len(turned))
    skew = [min(abs((t - o + 90) % 180 - 90 - s) for o in own for s in (-45, 45)) > 3 for t in turned]
    costs = [RUN] * len(own) + [RUN + (SKEWED if s else TURNED) for s in skew]
    return np.array(own + turned), np.array(costs) * min(1.0, max(0.3, around / SMALL))


def runs(points: np.ndarray, ways: np.ndarray, costs: np.ndarray, against: np.ndarray) -> list[tuple[int, int, int]]:
    """The cheapest way to cut the loop into walls: (first point, last point, way) for each.
    `against` is what each point costs a wall that runs each way through it."""
    normals = np.stack([-np.sin(np.radians(ways)), np.cos(np.radians(ways))])
    # Begin at a corner that sticks out, where some wall surely ends.
    start = int(np.argmax(points @ (normals[:, 0] + np.array([normals[1, 0], -normals[0, 0]]))))
    points, against = np.roll(points, -start, axis=0), np.roll(against, -start, axis=0)
    loop = np.vstack([points, points[:1]])
    offsets = (loop - loop.mean(0)) @ normals
    zero = np.zeros((1, len(ways)))
    total = np.vstack([zero, np.cumsum(offsets, 0)])
    squares = np.vstack([zero, np.cumsum(offsets**2 + np.vstack([against, against[:1]]), 0)])
    count, reach = len(loop), int(LONGEST / STEP)
    best = np.full((count, len(ways)), np.inf)  # the cheapest cut up to a point, by the way of its last wall
    origin = np.zeros((count, len(ways)), int)
    previous = np.zeros((count, len(ways)), int)
    # What comes before a wall is cheapest over all other ways: a wall that just goes on is a step, and costs one.
    first = np.zeros((count, len(ways)))
    came = np.zeros((count, len(ways)), int)
    for j in range(1, count):
        i = np.arange(max(0, j - reach), j)
        many = (j - i + 1)[:, None]
        spread = squares[j + 1] - squares[i] - (total[j + 1] - total[i]) ** 2 / many
        cost = first[i] + STEP * np.maximum(spread, 0) + costs
        pick = np.argmin(cost, 0)
        best[j], origin[j] = cost[pick, np.arange(len(ways))], i[pick]
        previous[j] = came[i[pick], np.arange(len(ways))]
        order = np.argsort(best[j])
        lowest, second = order[0], order[1]
        first[j], came[j] = best[j, lowest], lowest
        again = best[j, lowest] + costs[lowest]
        first[j, lowest], came[j, lowest] = min((best[j, second], second), (again, lowest))
    found, j, way = [], count - 1, int(np.argmin(best[-1]))
    while j > 0:
        i = int(origin[j, way])
        found.append(((i + start) % len(points), (j + start) % len(points), way))
        j, way = i, int(previous[j, way])
    return found[::-1]


def straighten(ring, directions: list[float], curved: bool = False, grain: Grain | None = None) -> list[tuple[float, float]]:
    """The corners of the walls that fit a ring best."""
    points = followed(ring)
    ways, costs = headings(directions, curved, len(points) * STEP)
    against = np.zeros((len(points), len(ways)))
    if grain and not curved:
        # A wall at an angle to the rest has to be on the plan: it isn't just the shortest way around a corner.
        askew = np.array([min(abs((w - d + 45) % 90 - 45) for d in directions) > 3 for w in ways])
        against = np.where(askew & ~grain.along(points, ways), UNDRAWN, 0.0)
    walls = []
    for i, j, way in runs(points, ways, costs, against):
        own = points[i : j + 1] if j > i else np.vstack([points[i:], points[: j + 1]])
        normal = np.array([-math.sin(math.radians(ways[way])), math.cos(math.radians(ways[way]))])
        # The middle one, not the mean, so what bites into a wall doesn't bend it.
        inner = own[1:-1] if len(own) > 4 else own
        walls.append((normal, float(np.median(inner @ normal)), points[i]))
    corners = []
    for (normal, offset, _), (onward, beyond, turn) in zip([walls[-1], *walls], walls):
        cross = normal[0] * onward[1] - normal[1] * onward[0]
        if abs(cross) > 0.1:
            meet = np.array([offset * onward[1] - beyond * normal[1], normal[0] * beyond - onward[0] * offset]) / cross
            if math.dist(meet, turn) < CORNER_REACH / max(abs(cross), 0.3):
                corners.append(tuple(meet))
                continue
        corners += [tuple(turn - n * (n @ turn - o)) for n, o in ((normal, offset), (onward, beyond))]
    return corners


def outline(shape: Polygon, directions: list[float], curved: bool = False, grain: Grain | None = None) -> Polygon:
    """The hall with straight walls."""

    def tidied(ring) -> Polygon:
        before = Polygon(ring)
        corners = straighten(ring.coords, directions, curved, grain)
        after = Polygon(corners).buffer(0) if len(corners) > 2 else before
        return after if after.area > 0.6 * before.area else before

    result = tidied(shape.exterior)
    holes = [tidied(ring) for ring in shape.interiors]
    if holes:
        result = result.difference(unary_union(holes))
    return max(getattr(result, "geoms", [result]), key=lambda part: part.area)
