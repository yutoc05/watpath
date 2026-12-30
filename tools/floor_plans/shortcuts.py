"""Joins walking lines across open floor. Lines run down the middles of halls, so two can pass close
by in one open space with only a long way around between them, where anyone would just cross over.
"""

from __future__ import annotations

import math

import networkx as nx
import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

ACROSS = 9.0  # meters of open floor that anyone would cross rather than walk
LONG_WAY = (4.0, 8.0)  # this many times as far, and this many meters more
TOUCHING = 0.05  # meters: lines this close are meant to meet
SQUEEZE = 0.5  # meters: nobody walks through a gap narrower than this


def with_shortcuts(lines: list[list], halls, stairs, voids: list) -> list[list]:
    """The lines, and a short one wherever two of them pass close by in open floor with only a long
    way around between them. Two that touch get a point they share."""
    floor = halls.buffer(0.05).difference(unary_union([stairs, *voids]))
    floor = floor.buffer(-SQUEEZE / 2).buffer(SQUEEZE / 2 + 0.02)
    lines = [list(line) for line in lines]
    while (found := shortcut(lines, floor)) is not None:
        start, index, after, spot = found
        if spot not in lines[index][after : after + 2]:
            lines[index].insert(after + 1, spot)
        if spot != start:
            lines.append([start, spot])
    return lines


def shortcut(lines: list[list], floor) -> tuple[tuple, int, int, tuple] | None:
    """The shortest one missing: where it starts, and the line, the step along it and the spot
    where it ends."""
    pieces = [(index, k) for index, line in enumerate(lines) for k in range(len(line) - 1)]
    shapes = [LineString(lines[index][k : k + 2]) for index, k in pieces]
    tree, ways = STRtree(shapes), nx.Graph()
    for shape in shapes:
        ways.add_edge(*shape.coords, length=shape.length)
    times, more = LONG_WAY
    found = []
    for start in ways:
        here = Point(start)
        far = None
        for piece in tree.query(here, "dwithin", ACROSS):
            shape = shapes[piece]
            spot = nearest_points(shape, here)[0]
            gap = here.distance(spot)
            touching = gap < TOUCHING
            if start in shape.coords or (found and gap >= found[0][0]) or not (touching or floor.contains(LineString([here, spot]))):
                continue
            if far is None:
                far = nx.single_source_dijkstra_path_length(ways, start, cutoff=times * ACROSS + more, weight="length")
            around = min(far.get(end, math.inf) + spot.distance(Point(end)) for end in shape.coords)
            if around > (2 * TOUCHING if touching else times * gap + more):
                found = [(gap, start, *pieces[piece], start if touching else tuple(np.round(spot.coords[0], 3)))]
    return found[0][1:] if found else None
