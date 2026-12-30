"""Makes a floor's walking lines plainer, once they're all joined: no stubs into corners that
lead nowhere, no wobbles, and no run of tiny pieces where a few lines meet. People see these lines
when they're shown the way, so they go as straight as the halls allow.
"""

from __future__ import annotations

from collections import Counter

import networkx as nx
import numpy as np
from shapely.geometry import LineString, Point, Polygon
from straight import off, straighter

NOWHERE = 7.0  # meters: a dead end no longer than this leads nowhere, if there's no door at it
AT_DOOR = 4.5  # meters: this far from a door, it leads to it
KEPT_OFF = 1.0  # meters: how far a dead end stops short of the wall at the end of its hall,
TRIMMED = 3.0  # and how much of it that may take
CLOSE = 1.6  # meters: two places where lines meet that are this close are one
LOOP = 15.0  # meters: a loop back to where it began that's no longer than this only goes around a stair
AROUND_NOTHING = 80.0  # square meters: two ways around an open bit of floor no bigger than this are one,
MUCH_THE_SAME = 1.4  # if the other is no longer than this much of it
HOOK = 5.0  # meters: a dead end doesn't turn back on itself for its last stretch, up to this long
TWIN = 1.8  # meters: two lines between the same places that are never further apart than this are one


def plainer(lines: list[list], floor, held: set[tuple], doors: list[Point]) -> list[list]:
    """The lines over the open `floor`, still joined where they were. The points in `held`, the ends
    of stairs and bridges, stay where they are, and what leads to one of the `doors` stays."""
    lines = [[tuple(p) for p in line] for line in lines]
    before = None
    while before != (before := lines):
        count = None
        while count != (count := len(lines)):
            lines = without_stubs(chains(lines, held), held, doors)
            lines = drawn_together(chains(lines, held), floor, held)
            lines = without_twins(chains(lines, held), floor)
        lines = [straighter(line, floor) for line in chains(lines, held)]
    return [stopped_short(line, floor) if side else line for line, side in with_loose_ends(lines, held)]


def ends_used(lines: list[list]) -> Counter:
    return Counter(end for line in lines for end in (line[0], line[-1]))


def chains(lines: list[list], held: set[tuple]) -> list[list]:
    """The lines run together wherever just two of them meet."""
    graph = nx.MultiGraph()
    for index, line in enumerate(lines):
        graph.add_edge(line[0], line[-1], key=index)
    through = lambda p: graph.degree(p) == 2 and p not in held
    left, found = dict(enumerate(lines)), []
    starts = [p for p in graph if not through(p)] + list(graph)
    for start in starts:
        for _, _, key in sorted(graph.edges(start, keys=True), key=lambda e: e[2]):
            if key not in left:
                continue
            line = left.pop(key)
            line = list(line) if line[0] == start else list(line[::-1])
            while through(line[-1]) and line[-1] != start:
                onward = [k for _, _, k in graph.edges(line[-1], keys=True) if k in left]
                if not onward:
                    break
                more = left.pop(onward[0])
                line += (more if more[0] == line[-1] else more[::-1])[1:]
            found.append(line)
    return found


def without_stubs(lines: list[list], held: set[tuple], doors: list[Point]) -> list[list]:
    uses = ends_used(lines)
    loose = lambda p: uses[p] == 1 and p not in held

    def leads_nowhere(line: list) -> bool:
        tips = [end for end in (line[0], line[-1]) if loose(end)]
        if len(tips) != 1 or LineString(line).length > NOWHERE or max(uses[line[0]], uses[line[-1]]) < 2:
            return False
        return all(door.distance(Point(tips[0])) > AT_DOOR for door in doors)

    # Two stubs at one junction are the two sides of a room, not nothing: the shorter goes first.
    found = sorted((LineString(line).length, index) for index, line in enumerate(lines) if leads_nowhere(line))
    gone, touched = set(), set()
    for _, index in found:
        inner = next(end for end in (lines[index][0], lines[index][-1]) if not loose(end))
        if inner not in touched:
            gone.add(index)
            touched.add(inner)
    return [line for index, line in enumerate(lines) if index not in gone]


def drawn_together(lines: list[list], floor, held: set[tuple]) -> list[list]:
    """The lines with one place to meet instead of two that are nearly there."""
    uses = ends_used(lines)
    for index, line in enumerate(lines):
        a, b = line[0], line[-1]
        if a == b:
            if LineString(line).length < LOOP:
                return lines[:index] + lines[index + 1:]
            continue
        if min(uses[a], uses[b]) < 3 - (a in held) - (b in held) or LineString(line).length > CLOSE or {a, b} <= held:
            continue
        spot = a if a in held else b if b in held else tuple(np.round((np.array(a) + b) / 2, 3))
        moved = lambda other: [spot if k in (0, len(other) - 1) and p in (a, b) else p for k, p in enumerate(other)]
        rest = lines[:index] + lines[index + 1:]
        after = [moved(other) for other in rest]
        if sum(off(LineString(o), floor) for o in after if len(set(o)) > 1) < sum(off(LineString(o), floor) for o in rest) + 0.1:
            after = [other for other in after if len(set(other)) > 1]
            return list({min(tuple(o), tuple(o[::-1])): o for o in after}.values())
    return lines


def without_twins(lines: list[list], floor) -> list[list]:
    """The lines without those that go the same way as another, a step beside it."""
    between: dict[frozenset, list[list]] = {}
    for line in sorted(lines, key=lambda line: (round(off(LineString(line), floor), 1), LineString(line).length)):
        same = between.setdefault(frozenset((line[0], line[-1])), [])
        if line[0] == line[-1] or all(LineString(line).hausdorff_distance(LineString(other)) > TWIN for other in same):
            same.append(line)
    return around_something([line for same in between.values() for line in same], floor)


def around_something(lines: list[list], floor) -> list[list]:
    """The lines without those that only go around the other side of open floor."""
    graph = nx.MultiGraph()
    for index, line in enumerate(lines):
        graph.add_edge(line[0], line[-1], key=index, length=LineString(line).length)
    for index in sorted(range(len(lines)), key=lambda index: -LineString(lines[index]).length):
        line = lines[index]
        a, b, length = line[0], line[-1], LineString(line).length
        graph.remove_edge(a, b, key=index)
        if a != b and nx.has_path(graph, a, b) and nx.shortest_path_length(graph, a, b, weight="length") <= MUCH_THE_SAME * length:
            other, spots = [a], nx.shortest_path(graph, a, b, weight="length")
            for here, there in zip(spots, spots[1:]):
                key = min(graph[here][there], key=lambda k: graph[here][there][k]["length"])
                other += (lines[key] if lines[key][0] == here else lines[key][::-1])[1:]
            ground = Polygon([*line, *other[::-1]]).buffer(0)
            if ground.area < AROUND_NOTHING and ground.difference(floor).area < 0.3:
                continue
        graph.add_edge(a, b, key=index, length=length)
    return [lines[key] for _, _, key in sorted(graph.edges(keys=True), key=lambda e: e[2])]


def turns_back(a, b, c) -> bool:
    before, after = np.subtract(b, a), np.subtract(c, b)
    return np.linalg.norm(after) < HOOK and before @ after < -0.1 * np.linalg.norm(before) * np.linalg.norm(after)


def with_loose_ends(lines: list[list], held: set[tuple]) -> list[tuple[list, bool]]:
    """Each line, turned so that its loose end comes last, and whether it has one."""
    uses = ends_used(lines)
    loose = lambda p: uses[p] == 1 and p not in held
    return [(line[::-1], True) if loose(line[0]) and not loose(line[-1]) else (line, loose(line[-1])) for line in lines]


def stopped_short(line: list, floor) -> list:
    """The line without the last bit of it, if that's up against the wall its hall ends at, or turns
    back the way it came."""
    while len(line) > 2 and turns_back(*line[-3:]):
        line = line[:-1]
    whole = LineString(line)
    backs = np.arange(0, min(TRIMMED, whole.length / 2), 0.25)
    room = [floor.boundary.distance(spot) if floor.contains(spot) else 0.0 for spot in (whole.interpolate(whole.length - back) for back in backs)]
    # As much room as the hall has, or enough of it.
    back = next((back for back, clear in zip(backs, room) if clear >= min(KEPT_OFF, 0.9 * max(room))), 0) if room else 0
    if back == 0:
        return line
    kept = [p for p in line[:-1] if whole.project(Point(p)) < whole.length - back - 0.1]
    return [*kept, tuple(np.round(whole.interpolate(whole.length - back).coords[0], 3))]
