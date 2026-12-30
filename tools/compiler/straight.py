"""Straightens walking lines, as far as the floor they're on allows."""

from __future__ import annotations

from shapely.geometry import LineString
from shapely.ops import polygonize, unary_union

ROOM = 0.6  # meters: how far a line that's made straighter stays off the walls, where it was as far,
GRAZES = 1.0  # give or take this much of it
TOLERANCES = (4.0, 2.5, 1.6, 1.0, 0.6, 0.3)  # meters
BLOCK = 25.0  # square meters: a hall around something bigger than this is a hall of its own


def off(line: LineString, floor) -> float:
    """How much of a line isn't on the floor."""
    return line.difference(floor).length


def between(line: LineString, other: LineString, floor) -> float:
    """How much there is between two lines that isn't floor."""
    return sum(ground.difference(floor).area for ground in polygonize(unary_union([line, other])))


def straighter(line: list, floor) -> list:
    """The line with as few bends as get it from one end to the other, by the same halls."""
    whole = LineString(line)
    if len(line) < 3:
        return line
    roomy = floor.buffer(-ROOM)
    allowed, close = off(whole, floor) + 0.02, off(whole, roomy) + GRAZES
    tries = [LineString([line[0], line[-1]])] if line[0] != line[-1] else []
    tries += [whole.simplify(tolerance) for tolerance in TOLERANCES]
    for way in tries:
        if way.length > 0.5 and off(way, floor) <= allowed and off(way, roomy) <= close and between(whole, way, floor) < BLOCK:
            return [tuple(p) for p in way.coords]
    return line
