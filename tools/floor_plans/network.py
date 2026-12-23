"""Joins every building's walking lines into one network: to its bridges and tunnels, to the
buildings it opens into, and to its own other halls.

Where a bridge ends or two buildings meet is already mapped, in data/campus/lines.geojson. The
halls come from the plans, so what's left is the few meters between the two. A line that stops
just short of another looks joined and isn't, so everything that should meet shares a vertex.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass

import networkx as nx
import numpy as np
from shapely.geometry import LineString, MultiLineString, Point
from shapely.ops import linemerge, nearest_points, unary_union

WALL_GAP = 1.5  # buildings this close can open into each other
SAME_HALL = 9.0  # halls of one building this close are joined; further apart, something is missing
THROUGH_WALLS = 3.5  # a join may cross this much that isn't hall before the mapped line is better
DOORWAY = 4.0  # two dead ends this close are two sides of a door
REACH = 1.1  # an end this close to another line was meant to meet it
KNOT = 8.0  # a loop no longer than this goes around nothing


@dataclass
class End:
    """Where a building's halls must reach: the end of a bridge, or an opening next door."""

    point: Point
    building: str
    name: str


def parts(shape) -> list[LineString]:
    return [p for p in getattr(shape, "geoms", [shape]) if p.geom_type == "LineString" and not p.is_empty]


def merged(lines) -> list[LineString]:
    joined = unary_union(lines)
    return parts(linemerge(joined) if joined.geom_type == "MultiLineString" else joined)


def neighbor_ends(codes, outlines: dict, mapped, ends: list[End]) -> list[End]:
    """Where a mapped corridor walked from one building straight into another. The two sides
    share one point."""
    found: list[End] = []
    for code in codes:
        for other, shape in outlines.items():
            if other == code or outlines[code].distance(shape) > WALL_GAP:
                continue
            crossing = mapped.intersection(outlines[code].boundary.intersection(shape.buffer(WALL_GAP)))
            for spot in getattr(crossing, "geoms", [crossing]):
                if spot.is_empty:
                    continue
                point = spot if spot.geom_type == "Point" else spot.representative_point()
                around = mapped.intersection(point.buffer(3))
                both = all(around.intersection(outlines[c]).length > 1 for c in (code, other))
                if not both or any(e.building == code and e.point.distance(point) < 3 for e in ends + found):
                    continue
                twin = (e.point for e in found if e.name == f"{other}|{code}" and e.point.distance(point) < 2)
                found.append(End(next(twin, point), code, f"{code}|{other}"))
    return found


class Building:
    def __init__(self, code: str, outline, halls, lines: list[LineString], mapped: list[LineString]):
        self.code, self.outline, self.halls, self.lines = code, outline, halls, list(lines)
        self.mapped = [m.intersection(outline.buffer(0.6)) for m in mapped if m.intersects(outline)]
        self.floor = halls.buffer(0.6)
        self.notes: list[str] = []

    def connect_halls(self, ends: list[End]) -> None:
        """Joins the building's separate halls, nearest first. One that's far from the rest is
        kept only if a bridge or a neighbour is there to reach it."""
        while True:
            groups = merged(self.lines)
            graph = nx.Graph()
            graph.add_nodes_from(range(len(groups)))
            graph.add_edges_from(
                (i, j) for i in range(len(groups)) for j in range(i) if groups[i].distance(groups[j]) < 0.01
            )
            halls = [MultiLineString([groups[i] for i in found]) for found in nx.connected_components(graph)]
            if len(halls) < 2:
                return
            halls.sort(key=lambda hall: -hall.length)
            main, rest = halls[0], halls[1:]
            nearest = min(rest, key=main.distance)
            if main.distance(nearest) <= SAME_HALL:
                self.lines.append(LineString(nearest_points(main, nearest)))
                continue
            reached = [h for h in rest if any(e.building == self.code and h.distance(e.point) < 12 for e in ends)]
            self.lines = [line for line in groups if any(hall.distance(line) < 0.01 for hall in [main, *reached])]
            lost = sum(h.length for h in rest if h not in reached)
            if lost:
                self.notes.append(f"{self.code}: left out {lost:.0f} m of hall that nothing leads to")
            return

    def off_floor(self, line: LineString) -> float:
        return line.difference(self.floor).length

    def shortest_join(self, point: Point, lines) -> LineString:
        """The best straight way from a point to the halls: short, and mostly on their floor."""
        nearest = LineString([point, nearest_points(lines, point)[0]])
        if nearest.length <= 3:
            return nearest
        tries = [nearest]
        for line in parts(lines):
            tries += [LineString([point, line.interpolate(at)]) for at in np.arange(0, line.length + 0.01, 1.0)]
        return min((t for t in tries if t.length > 0), key=lambda t: t.length + 6 * self.off_floor(t))

    def mapped_way(self, point: Point) -> LineString | None:
        """The mapped corridor from a point to where it first enters a traced hall."""
        key = lambda p: (round(p[0], 2), round(p[1], 2))
        graph = nx.Graph()
        for line in parts(unary_union(parts(unary_union(self.mapped)))):
            for piece in parts(line.difference(self.halls)):
                for a, b in zip(piece.coords, piece.coords[1:]):
                    graph.add_edge(key(a), key(b), length=math.dist(a, b))
        here = (point.x, point.y)
        start = min(graph, key=lambda n: math.dist(n, here), default=None)
        if start is None or math.dist(start, here) > 2:
            return None
        far, ways = nx.single_source_dijkstra(graph, start, weight="length")
        arrivals = [n for n in far if self.halls.distance(Point(n)) < 0.05]
        if not arrivals:
            return None
        way = [here, *(p for p in ways[min(arrivals, key=far.get)] if math.dist(p, here) > 0.05)]
        return LineString(way) if len(way) > 1 else None

    def attach(self, end: End) -> None:
        lines = unary_union(self.lines)
        if lines.distance(end.point) < 0.05:
            return
        join = self.shortest_join(end.point, lines)
        if self.off_floor(join) > THROUGH_WALLS and (way := self.mapped_way(end.point)) is not None:
            self.lines.append(way)
            arrival = Point(way.coords[-1])
            if lines.distance(arrival) < 0.05:
                return
            join = self.shortest_join(arrival, lines)
        self.lines.append(join)
        if self.off_floor(join) > THROUGH_WALLS:
            self.notes.append(
                f"{self.code}: the way to {end.name} crosses {self.off_floor(join):.1f} m that isn't hall"
            )

    def tips(self) -> list[Point]:
        uses = Counter(p for line in parts(unary_union(self.lines)) for p in (line.coords[0], line.coords[-1]))
        return [Point(p) for p, count in uses.items() if count == 1]

    def pass_doors(self) -> None:
        """A hall that ends at a door goes on beyond it."""
        tips = self.tips()
        for index, a in enumerate(tips):
            self.lines += [LineString([a, b]) for b in tips[:index] if 0.05 < a.distance(b) < DOORWAY]


def passage(way: list, lines) -> LineString:
    """A way through a door that no other line goes through, carried on to the lines at both ends."""
    first, last = (nearest_points(lines, Point(end))[0].coords[0] for end in (way[0], way[-1]))
    return LineString([first, *way, last])


def weld(lines: list[list], fixed: list[list]) -> list[list]:
    """Gives lines that nearly meet a vertex they share. `fixed` lines, the bridges, don't move."""
    rounded = lambda p: tuple(np.round(p, 3))
    lines, fixed = ([[rounded(p) for p in line] for line in group] for group in (lines, fixed))

    def hold(index: int, spot: tuple) -> None:
        """Puts `spot` on a line. A vertex that's nearly there moves to it, wherever it's used."""
        line = lines[index]
        near = min(line, key=lambda p: math.dist(p, spot))
        if math.dist(near, spot) < 0.5:
            lines[:] = [[spot if p == near else p for p in other] for other in lines]
            return
        side = min(range(len(line) - 1), key=lambda k: LineString(line[k : k + 2]).distance(Point(spot)))
        line.insert(side + 1, spot)

    for spot in sorted({end for line in fixed for end in (line[0], line[-1])}):
        if any(spot in line for line in lines):
            continue
        index = min(range(len(lines)), key=lambda i: LineString(lines[i]).distance(Point(spot)))
        if LineString(lines[index]).distance(Point(spot)) < REACH:
            hold(index, spot)
    for _ in range(4):
        moved = False
        for index in range(len(lines)):
            for side in (0, -1):
                end = lines[index][side]
                if sum(end in line for line in lines) > 1 or any(end in line for line in fixed):
                    continue
                others = [(LineString(o).distance(Point(end)), i) for i, o in enumerate(lines + fixed) if i != index]
                gap, other = min(others, default=(math.inf, 0))
                if gap > REACH:
                    continue
                spot = min((lines + fixed)[other], key=lambda p: math.dist(p, end))
                if other < len(lines) and math.dist(spot, end) > REACH:
                    spot = rounded(nearest_points(LineString(lines[other]), Point(end))[0].coords[0])
                    hold(other, spot)
                lines[index][side] = spot
                moved = True
        lines = [[p for k, p in enumerate(line) if k == 0 or p != line[k - 1]] for line in lines]
        lines = [line for line in lines if len(line) > 1]
        if not moved:
            break
    return lines


def untie(lines: list[list], fixed: list[list]) -> list[list]:
    """Draws tiny loops, left where several ends met at one door, into a point. `fixed` lines,
    the bridges, don't move."""
    held = {tuple(np.round(p, 3)) for line in fixed for p in (line[0], line[-1])}  # as `weld` rounds them
    lines = [[tuple(p) for p in line] for line in lines]
    while True:
        graph = nx.Graph()
        for line in lines:
            graph.add_weighted_edges_from((a, b, math.dist(a, b)) for a, b in zip(line, line[1:]))
        loops = (loop_through(graph, *edge) for edge in sorted(graph.edges(data="weight")))
        loop = next((sorted(found) for found in loops if found and len(found & held) < 3), None)
        if loop is None:
            return lines
        spot = next((p for p in loop if p in held), tuple(np.round(np.mean(loop, axis=0), 3)))
        lines = [[spot if p in loop and p not in held else p for p in line] for line in lines]
        lines = [[p for k, p in enumerate(line) if k == 0 or p != line[k - 1]] for line in lines]
        lines = list({min(tuple(line), tuple(line[::-1])): line for line in lines if len(line) > 1}.values())


def loop_through(graph: nx.Graph, a: tuple, b: tuple, length: float) -> set[tuple] | None:
    """The points of the tiny loop a segment is part of, if it is."""
    if length > KNOT / 2:
        return None
    others = nx.restricted_view(graph, [], [(a, b)])
    far, ways = nx.single_source_dijkstra(others, a, cutoff=KNOT - length)
    return set(ways[b]) if b in far else None


def straight_in(line: list, built) -> list:
    """A bridge may be mapped as ending just outside the wall. Go straight in before turning."""
    line = list(line)
    for side, at in ((0, 1), (-1, len(line) - 1)):
        end = Point(line[side])
        if 0 < built.distance(end) < 1:
            wall = nearest_points(built, end)[0]
            reach = 1 + 0.4 / wall.distance(end)
            line.insert(at, (end.x + (wall.x - end.x) * reach, end.y + (wall.y - end.y) * reach))
    return line


def network(
    traced: dict, outlines: dict, mapped: list[LineString], bridges: list[dict], ways: dict[str, list]
) -> tuple[list[list], list[str]]:
    """All the walking lines, as lists of points, and what's worth a look. `traced` has each
    building's halls and lines; `bridges` have `points` and the buildings `ends` are in; `ways`
    has each building's lines through doors that nothing else goes through."""
    buildings = {
        code: Building(code, outlines[code], unary_union(t.halls), t.lines, mapped)
        for code, t in sorted(traced.items())
        if t.lines
    }
    ends = [
        End(Point(bridge["points"][side]), code, bridge["name"])
        for bridge in bridges
        for side, code in zip((0, -1), bridge["ends"])
        if code in buildings
    ]
    ends += neighbor_ends(list(buildings), outlines, unary_union(mapped), ends)
    onward = []  # ways into the next building
    for code, building in buildings.items():
        for way in ways.get(code, ()):
            if building.outline.buffer(0.5).contains(LineString(way)):
                building.lines.append(passage(way, unary_union(building.lines)))
            else:
                onward.append(way)
                ends += [
                    End(Point(p), c, "a way")
                    for p in (way[0], way[-1])
                    for c in buildings
                    if outlines[c].contains(Point(p))
                ]
        building.connect_halls(ends)
    for end in ends:
        buildings[end.building].attach(end)
    for building in buildings.values():
        building.pass_doors()
    walked = unary_union([line for b in buildings.values() for line in b.lines])

    # Buildings with no plan keep the corridors they're mapped with.
    planned = unary_union([outlines[code] for code in buildings]).buffer(0.01)
    kept = [piece for line in mapped for piece in parts(line.difference(planned)) if piece.length > 0.3]
    everything = unary_union([walked, *kept, *(passage(way, walked) for way in onward)])

    # Nothing walks outside, except in the first few meters of a bridge, where outlines are rough.
    built = unary_union(list(outlines.values()))
    paths = [bridge["points"] for bridge in bridges]
    allowed = unary_union([built, *(Point(p).buffer(5) for path in paths for p in (path[0], path[-1]))]).buffer(0.1)
    lines = []
    for line in parts(everything):
        if line.difference(allowed).length > 0.15:
            lines += [list(piece.coords) for piece in parts(line.intersection(allowed)) if piece.length > 0.3]
        else:
            lines.append(list(line.coords))
    return [straight_in(line, built) for line in weld(untie(weld(lines, paths), paths), paths)], [
        note for b in buildings.values() for note in b.notes
    ]
