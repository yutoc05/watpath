"""Takes walking lines around walls. The middle of a hall is found before anyone knows what stands
in it, and lines are joined up straight, so some go through a partition or cut a corner. Where open
floor leads past, they take it. Where nothing does, the wall has a door the plan doesn't show.
"""

from __future__ import annotations

import math

import cv2
import networkx as nx
import numpy as np
from shapely.geometry import LineString, Point, box
from shapely.ops import nearest_points, substring, unary_union
from shapely.strtree import STRtree
from skimage.graph import route_through_array

FINE = 6  # pixels per meter
ROOM = 6.0  # meters around a line to look for a way past
RUN_UP = 1.5  # meters before and after a wall where a line may leave its way
NEAR = 0.45  # meters: closer to a wall than this is worth a few steps to avoid
BESIDE = 0.25  # meters: where lines meet, they're at least this far from a wall,
STEP_ASIDE = 1.6  # if there's room for that this close
THROUGH, OUTSIDE = 60.0, 25.0  # how many meters a meter through a wall, or off the floor, is as bad as
THICK = 0.12  # meters of wall: less than this is only a corner
AROUND = 90.0  # meters: the longest way around a wall that shows it has no door
STUB = 2.5  # meters: a shorter end of a line leads nowhere
LONGEST = 14.0  # meters more than this isn't a way past but another way
ACROSS = 9.0  # meters of open floor that anyone would cross rather than walk
LONG_WAY = (4.0, 8.0)  # this many times as far, and this many meters more
TOUCHING = 0.05  # meters: lines this close are meant to meet
SQUEEZE = 0.5  # meters: nobody walks through a gap narrower than this


def without_dead_ends(lines: list[list], walls: list) -> list[list]:
    """The lines with a gap wherever one goes through a wall and there's another way around: then
    the plan has no door there because there is none."""
    if not walls:
        return lines
    walls = unary_union(walls)
    ways = nx.MultiGraph()
    for index, line in enumerate(lines):
        ways.add_edge(line[0], line[-1], key=index, length=LineString(line).length)
    result = []
    for index, line in enumerate(lines):
        shape = LineString(line)
        through = shape.intersection(walls)
        parts = [p for p in getattr(through, "geoms", [through]) if p.length > THICK]
        if not parts:
            result.append(line)
            continue
        ways.remove_edge(line[0], line[-1], key=index)
        try:
            around = nx.shortest_path_length(ways, line[0], line[-1], weight="length")
        except nx.NetworkXNoPath:
            around = math.inf
        if around > shape.length + AROUND:
            ways.add_edge(line[0], line[-1], key=index, length=shape.length)
            result.append(line)
            continue
        spots = sorted(shape.project(p.interpolate(k, normalized=True)) for p in parts for k in (0, 1))
        for low, high in ((0, spots[0] - BESIDE), (spots[-1] + BESIDE, shape.length)):
            if high - low > STUB:
                result.append([tuple(np.round(p, 3)) for p in substring(shape, low, high).coords])
    return result


def with_shortcuts(lines: list[list], halls, walls: list, stairs, voids: list) -> list[list]:
    """The lines, and a short one wherever two of them pass close by in open floor with only a long
    way around between them. Two that touch get a point they share."""
    floor = halls.buffer(0.05).difference(unary_union([stairs, *voids, *(wall.buffer(0.02) for wall in walls)]))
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


def past_walls(lines: list[list], halls, walls: list, stairs, held: set[tuple]) -> list[list]:
    """The lines of one floor, still meeting where they met. `walls` stand in the `halls`, and
    nobody walks through the `stairs`. The points in `held` stay where they are."""
    if not walls:
        return lines
    walls = unary_union(walls)
    floor = halls.buffer(0.05).difference(stairs.buffer(-0.2))
    found = []
    for line in out_of_walls(lines, halls, walls, stairs, held):
        shape = LineString(line)
        for start, end in stretches(shape, walls, floor):
            # What's before and after stays as it is, so later stretches still are where they were.
            better = way_past(substring(shape, start, end), walls, floor)
            if better is not None:
                shape = spliced(shape, start, end, better)
        found.append([tuple(p) for p in shape.coords])
    return found


def out_of_walls(lines: list[list], halls, walls, stairs, held: set[tuple]) -> list[list]:
    """The lines with every end that's in a wall, or up against one, moved to the floor beside it."""
    close, open_floor = walls.buffer(BESIDE), None
    moved = {}
    for end in {p for line in lines for p in (line[0], line[-1])} - held:
        if not close.contains(Point(end)):
            continue
        if open_floor is None:
            open_floor = halls.buffer(-BESIDE).difference(stairs.buffer(BESIDE)).difference(walls.buffer(BESIDE + 0.05))
        spot = nearest_points(open_floor, Point(end))[0] if not open_floor.is_empty else None
        if spot is not None and spot.distance(Point(end)) < STEP_ASIDE:
            moved[end] = (round(spot.x, 3), round(spot.y, 3))
    shifted = [[moved.get(line[0], line[0]), *line[1:-1], moved.get(line[-1], line[-1])] for line in lines]
    return [line for line in shifted if len(set(line)) > 1]


def trouble(line: LineString, walls, floor) -> float:
    return THROUGH * line.intersection(walls).length + OUTSIDE * line.difference(floor).length


def stretches(line: LineString, walls, floor) -> list[tuple[float, float]]:
    """Where along a line it needs a way past something, the last first."""
    spans = []
    for bad in (line.intersection(walls), line.difference(floor)):
        for piece in getattr(bad, "geoms", [bad]):
            if piece.geom_type == "LineString" and piece.length > 0.05:
                at = sorted(line.project(piece.interpolate(k, normalized=True)) for k in (0, 1))
                spans.append((max(at[0] - RUN_UP, 0), min(at[1] + RUN_UP, line.length)))
    merged: list[tuple[float, float]] = []
    for low, high in sorted(spans):
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(high, merged[-1][1]))
        else:
            merged.append((low, high))
    return merged[::-1]


def spliced(line: LineString, start: float, end: float, better: LineString) -> LineString:
    before = [p for p in substring(line, 0, start).coords][:-1] if start > 0.01 else []
    after = [p for p in substring(line, end, line.length).coords][1:] if end < line.length - 0.01 else []
    return LineString([*before, *better.coords, *after])


def way_past(line: LineString, walls, floor) -> LineString | None:
    """The shortest way between a line's ends that keeps to open floor, if it's any better."""
    left, low, right, high = line.buffer(ROOM).bounds
    size = (int((high - low) * FINE) + 1, int((right - left) * FINE) + 1)
    here = box(left, low, right, high)
    pixel = lambda p: (int((high - p[1]) * FINE), int((p[0] - left) * FINE))

    def drawn(shape) -> np.ndarray:
        image = np.zeros(size, np.uint8)
        for part in getattr(shape, "geoms", [shape]):
            if part.geom_type == "Polygon" and not part.is_empty:
                rings = [np.round((np.array(r.coords)[:, :2] - (left, high)) * (FINE, -FINE)).astype(np.int32) for r in (part.exterior, *part.interiors)]
                cv2.fillPoly(image, rings, 1)
        return image

    standing, open_floor = drawn(walls.intersection(here)), drawn(floor.intersection(here))
    free = (open_floor & (1 - standing)).astype(np.uint8)
    clear = cv2.distanceTransform(np.pad(free, 1), cv2.DIST_L2, 5)[1:-1, 1:-1] / FINE
    cost = np.where(standing > 0, THROUGH, np.where(open_floor == 0, OUTSIDE, 1 + 2 * np.clip(1 - clear / NEAR, 0, 1)))
    a, b = line.coords[0], line.coords[-1]
    steps, _ = route_through_array(cost, pixel(a), pixel(b), fully_connected=True, geometric=True)
    middle = [(left + (x + 0.5) / FINE, high - (y + 0.5) / FINE) for y, x in steps[1:-1]]
    way = LineString([a, *middle, b])
    least = trouble(way, walls, floor)
    if least > 0.5 * trouble(line, walls, floor) or way.length > line.length + LONGEST:
        return None
    tries = [way.simplify(tolerance) for tolerance in (1.2, 0.8, 0.5, 0.3, 0.2)]
    return next((t for t in tries if trouble(t, walls, floor) <= least + 0.6), min(tries, key=lambda t: trouble(t, walls, floor)))
