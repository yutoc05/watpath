"""A stair that follows a line instead of filling a box: around itself, or around a corner, where
it has a landing."""

from __future__ import annotations

import math

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

CORNER = math.radians(50)  # where a line turns more than this at once, there's a landing
BEND = 0.3  # meters to either side of a point that decide which way a curve runs there


def flights(points: list, width: float) -> list[np.ndarray]:
    """The line in pieces that end where the landings at its corners begin."""
    line = [np.array(p[:2], float) for p in points]
    found, piece = [], [line[0]]
    for before, corner, after in zip(line, line[1:], line[2:]):
        ways = [(b - a) / np.hypot(*(b - a)) for a, b in ((before, corner), (corner, after))]
        if math.acos(max(-1.0, min(1.0, float(ways[0] @ ways[1])))) < CORNER:
            piece.append(corner)
            continue
        found.append(np.array([*piece, corner - ways[0] * width / 2]))
        piece = [corner + ways[1] * width / 2]
    return [*found, np.array([*piece, line[-1]])]


def sections(line: np.ndarray, width: float, count: int) -> list[tuple[tuple, tuple]]:
    """A flight's left and right edge at `count` + 1 places evenly along it."""
    along = np.concatenate([[0], np.hypot(*np.diff(line, axis=0).T).cumsum()])
    at = lambda s: np.array([np.interp(s, along, line[:, k]) for k in (0, 1)])
    edges = []
    for s in np.linspace(0, along[-1], count + 1):
        way = at(min(s + BEND, along[-1])) - at(max(s - BEND, 0))
        left = np.array([-way[1], way[0]]) / np.hypot(*way) * width / 2
        edges.append((tuple(at(s) + left), tuple(at(s) - left)))
    return edges


def cells(points: list, width: float, count: int) -> list[Polygon]:
    """The strip cut into about `count` steps and landings, from its foot up. Each has its near left
    corner first, then near right, far right and far left."""
    pieces = flights(points, width)
    lengths = [float(np.hypot(*np.diff(piece, axis=0).T).sum()) for piece in pieces]
    found: list[Polygon] = []
    edge = None
    for piece, length in zip(pieces, lengths):
        edges = sections(piece, width, max(1, round((count - len(pieces) + 1) * length / sum(lengths))))
        if edge:
            (left, right), (next_left, next_right) = edge, edges[0]
            if math.dist(right, next_right) < math.dist(left, next_left):
                outer = np.array(left) + np.array(next_left) - np.array(right)
                found.append(Polygon([left, right, next_left, tuple(outer)]))
            else:
                outer = np.array(right) + np.array(next_right) - np.array(left)
                found.append(Polygon([left, right, tuple(outer), next_right]))
        found += [Polygon([left, right, far_right, far_left]) for (left, right), (far_left, far_right) in zip(edges, edges[1:])]
        edge = edges[-1]
    return found


def ends(points: list, width: float) -> tuple[tuple, tuple]:
    """The edges people step over at its foot and at its head."""
    pieces = flights(points, width)
    return sections(pieces[0], width, 1)[0], sections(pieces[-1], width, 1)[-1]


def outline(points: list, width: float) -> Polygon:
    """Everything the strip covers. What a spiral goes around is part of it."""
    whole = unary_union([cell.buffer(0.01, join_style="mitre") for cell in cells(points, width, 48) if cell.is_valid])
    if whole.geom_type != "Polygon":
        whole = max(whole.geoms, key=lambda part: part.area)
    return Polygon(whole.exterior).simplify(0.02)
