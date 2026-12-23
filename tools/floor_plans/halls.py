"""The halls and stairs of one building, as shapes, and the lines people walk through them.

Which spaces are halls is a person's choice, made from the picture `trace_plans.py --spaces` draws.
Everything else, rooms above all, is left out.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import cv2
import networkx as nx
import numpy as np
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import linemerge, unary_union
from skimage.morphology import skeletonize
from spaces import PLUS, SMALLEST_FLIGHT, Spaces
from tidy import PIXELS_PER_METER, clean, flight, outline

DOOR_SWING = 1.35  # how far a hall runs on across the doors that open into it
LANDING = 26  # square meters: a space this small around a flight beside a hall is its landing
SKELETON = 4  # pixels per meter, for the middle line


@dataclass
class Choice:
    """Which spaces are halls. Everything is in picture pixels (spaces.PICTURE)."""

    at: list = field(default_factory=list)  # a point in each space to keep
    open: list = field(default_factory=list)  # outlines of hall the drawing leaves open to outdoors
    fill: list = field(default_factory=list)  # hall pinched off by a column or a recess
    drop: list = field(
        default_factory=list
    )  # rooms that open widely onto a hall, or whose own steps would pass for its stairs
    extra: list = field(default_factory=list)  # halls as they are, off another sheet: a neighbor's, or the next floor's
    around: list = field(default_factory=list)  # open stairs in the middle of a hall, which lines go around
    curved: bool = False  # a hall follows a curve, not just the building's straight directions


@dataclass
class Traced:
    halls: list[Polygon]
    stairs: list[Polygon]
    lines: list[LineString]


def disk(meters: float) -> np.ndarray:
    radius = max(1, round(meters * PIXELS_PER_METER))
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))


def space_at(spaces: Spaces, point) -> int:
    """The space at a picture point, or the one that has most of its surroundings."""
    column, row = (int(v / spaces.zoom) for v in point)
    if spaces.labels[row, column]:
        return int(spaces.labels[row, column])
    around = spaces.labels[max(0, row - 12) : row + 13, max(0, column - 12) : column + 13]
    around = around[around > 0]
    if not len(around):
        raise ValueError(f"no space at {tuple(round(v) for v in point)}")
    return int(np.bincount(around).argmax())


def drawn(spaces: Spaces, shapes: list) -> np.ndarray:
    """Outlines from the picture, as pixels."""
    image = np.zeros(spaces.labels.shape, np.uint8)
    for shape in shapes:
        cv2.fillPoly(image, [np.round(np.array(shape) / spaces.zoom).astype(np.int32)], 1)
    return image


def masks(spaces: Spaces, choice: Choice) -> tuple[np.ndarray, np.ndarray]:
    """The halls and the stairs beside them, as pixels."""
    labels = spaces.labels
    solid = (spaces.walls > 0).astype(np.uint8)
    unclaimed = ((labels == 0) & (solid == 0) & (spaces.inside > 0)).astype(np.uint8)
    dropped = drawn(spaces, choice.drop)
    halls = np.isin(labels, [space_at(spaces, p) for p in choice.at]).astype(np.uint8)
    halls |= drawn(spaces, choice.open) & (labels == 0) & (1 - solid) & spaces.inside
    halls |= drawn(spaces, choice.fill) & (1 - solid) & spaces.inside
    halls &= 1 - dropped
    unclaimed &= 1 - dropped

    _, flights = cv2.connectedComponents(spaces.stairs & (1 - dropped))
    beside = np.unique(flights[(cv2.dilate(halls, disk(2.2)) > 0) & (flights > 0)])
    stairs = np.isin(flights, beside).astype(np.uint8)
    for index in np.unique(labels[cv2.dilate(stairs, disk(0.5)) > 0]):
        if index and spaces.area[index] < LANDING:
            halls[(labels == index) & (dropped == 0)] = 1

    for _ in range(int(DOOR_SWING * PIXELS_PER_METER)):
        halls = cv2.dilate(halls, PLUS) & (halls | unclaimed)
    halls = cv2.morphologyEx(halls, cv2.MORPH_CLOSE, disk(0.45)) & spaces.inside
    bends = range(0, 90, 15) if choice.curved else ()
    return clean(halls, [*spaces.directions, *bends], spaces.inside), stairs & spaces.inside


def polygons(mask: np.ndarray, origin, smallest: float, smoothing: float = 0.22) -> list[Polygon]:
    contours, tree = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if tree is None:
        return []

    def ring(contour) -> list[tuple[float, float]]:
        points = cv2.approxPolyDP(contour, smoothing * PIXELS_PER_METER, True)[:, 0]
        return [(origin[0] + (x + 0.5) / PIXELS_PER_METER, origin[1] - (y + 0.5) / PIXELS_PER_METER) for x, y in points]

    found = []
    for index, contour in enumerate(contours):
        _, _, child, parent = tree[0][index]
        if parent >= 0 or cv2.contourArea(contour) / PIXELS_PER_METER**2 < smallest:
            continue
        holes = []
        while child >= 0:
            if cv2.contourArea(contours[child]) / PIXELS_PER_METER**2 > 1.2:
                holes.append(ring(contours[child]))
            child = tree[0][child][0]
        outer = ring(contour)
        if len(outer) > 2:
            shape = Polygon(outer, [h for h in holes if len(h) > 2]).buffer(0)
            found += [part for part in getattr(shape, "geoms", [shape]) if part.area > smallest]
    return found


def prune(graph: nx.Graph, width: np.ndarray) -> None:
    """Takes off the skeleton's spurs: branches no longer than the hall is wide."""
    for _ in range(6):
        spurs = []
        for leaf in [n for n in graph if graph.degree(n) == 1]:
            path, length = [leaf], 0.0
            while len(path) == 1 or graph.degree(path[-1]) == 2:
                onward = [n for n in graph[path[-1]] if len(path) < 2 or n != path[-2]]
                if not onward:
                    break
                length += graph[path[-1]][onward[0]]["length"]
                path.append(onward[0])
            if graph.degree(path[-1]) > 2 and length < max(3.2, 1.7 * width[path[-1]]):
                spurs += path[:-1]
        if not spurs:
            return
        graph.remove_nodes_from(spurs)


def middle_lines(mask: np.ndarray, origin, room, around: np.ndarray) -> list[LineString]:
    """Lines down the middle of the halls, as straight as `room`, the halls' shape, allows. They
    keep off the pixels in `around`."""
    shrink = PIXELS_PER_METER // SKELETON
    small = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, disk(0.8)) & (1 - around)
    small = np.pad(cv2.resize(small, None, fx=1 / shrink, fy=1 / shrink, interpolation=cv2.INTER_AREA), 2)
    spots = set(map(tuple, np.argwhere(skeletonize(small > 0))))
    graph = nx.Graph()
    for y, x in spots:
        for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
            beside = dy and dx and ((y + dy, x) in spots or (y, x + dx) in spots)
            if (y + dy, x + dx) in spots and not beside:
                graph.add_edge((y, x), (y + dy, x + dx), length=math.hypot(dy, dx) / SKELETON)
    prune(graph, cv2.distanceTransform(small, cv2.DIST_L2, 5) / SKELETON)
    if not graph.edges:
        return []
    place = lambda n: (origin[0] + (n[1] - 1.5) / SKELETON, origin[1] - (n[0] - 1.5) / SKELETON)
    merged = unary_union([LineString([place(a), place(b)]) for a, b in graph.edges])
    merged = linemerge(merged) if isinstance(merged, MultiLineString) else merged
    room = room.buffer(-0.3)

    def straightest(line: LineString) -> LineString:
        allowed = line.difference(room).length + 0.6
        tries = (line.simplify(tolerance) for tolerance in (2.2, 1.6, 1.1))
        return next((t for t in tries if t.difference(room).length < allowed), line.simplify(0.7))

    return [straightest(line) for line in getattr(merged, "geoms", [merged]) if line.length > 2]


def on_map(spaces: Spaces, points) -> list[tuple[float, float]]:
    """Picture pixels to map meters."""
    scale, (left, top) = PIXELS_PER_METER * spaces.zoom, spaces.origin
    return [(left + x / scale, top - y / scale) for x, y in points]


def trace(spaces: Spaces, choice: Choice) -> Traced:
    halls, stairs = masks(spaces, choice)
    rough = polygons(halls, spaces.origin, 4)
    around = drawn(spaces, choice.around)
    stairwells = [Polygon(on_map(spaces, shape)) for shape in choice.around]
    return Traced(
        [outline(shape, spaces.directions) for shape in rough] + [Polygon(on_map(spaces, e)) for e in choice.extra],
        [flight(shape, spaces.directions) for shape in polygons(stairs, spaces.origin, SMALLEST_FLIGHT, 0.3)],
        middle_lines(halls, spaces.origin, unary_union(rough).difference(unary_union(stairwells)), around),
    )
