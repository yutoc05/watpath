"""Fits straight walls to a hall's outline.

An outline off a plan wobbles: doors stand open across it, columns and recesses bite into it, and
its pixels step. Its walls run in a few directions, so the outline is cut into the runs that such
walls explain best. Each run costs something, which is why a recess a door sits in isn't worth
the four corners it would take, and a real corner is.
"""

from __future__ import annotations

import math

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

STEP = 0.25  # meters between the points an outline is followed by
RUN = 0.5  # what one more wall costs, in square meters off times meters along
TURNED = 0.9  # and on top, one that runs in none of the building's own directions
SKEWED = 1.6  # or halfway between them, which few do
SMALL = 40.0  # meters: around anything smaller, a wall costs less
CURVE_RUN = 0.22  # along a curve, walls are short and turn freely
LONGEST = 140.0  # meters
CORNER_REACH = 1.2  # two walls that meet further than this from where they part are joined by a step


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


def runs(points: np.ndarray, ways: np.ndarray, costs: np.ndarray) -> list[tuple[int, int, int]]:
    """The cheapest way to cut the loop into walls: (first point, last point, way) for each."""
    normals = np.stack([-np.sin(np.radians(ways)), np.cos(np.radians(ways))])
    # Begin at a corner that sticks out, where some wall surely ends.
    start = int(np.argmax(points @ (normals[:, 0] + np.array([normals[1, 0], -normals[0, 0]]))))
    points = np.roll(points, -start, axis=0)
    loop = np.vstack([points, points[:1]])
    offsets = (loop - loop.mean(0)) @ normals
    zero = np.zeros((1, len(ways)))
    total = np.vstack([zero, np.cumsum(offsets, 0)])
    squares = np.vstack([zero, np.cumsum(offsets**2, 0)])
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


def straighten(ring, directions: list[float], curved: bool = False) -> list[tuple[float, float]]:
    """The corners of the walls that fit a ring best."""
    points = followed(ring)
    ways, costs = headings(directions, curved, len(points) * STEP)
    walls = []
    for i, j, way in runs(points, ways, costs):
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


def outline(shape: Polygon, directions: list[float], curved: bool = False) -> Polygon:
    """The hall with straight walls."""

    def tidied(ring) -> Polygon:
        before = Polygon(ring)
        corners = straighten(ring.coords, directions, curved)
        after = Polygon(corners).buffer(0) if len(corners) > 2 else before
        return after if after.area > 0.6 * before.area else before

    result = tidied(shape.exterior)
    holes = [tidied(ring) for ring in shape.interiors]
    if holes:
        result = result.difference(unary_union(holes))
    return max(getattr(result, "geoms", [result]), key=lambda part: part.area)
