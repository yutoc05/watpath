"""The walking graph the app routes on (build/CampusBundle/graph.json): the Path Map's
lines indoors, OSM's footpaths outdoors, joined at doors.

Everywhere indoors is on a floor, so two lines that cross on the map only meet if they're
on the same one. Floors meet at stairs, and at the bridges, tunnels and links between
buildings: a bridge leaves MC from floor 3 and reaches QNC on floor 2, and that's one
level walk. A two-storey bridge is two edges.

Where a building's plans are traced (plans.py), its stairs are too. Everywhere else only
one set of corridors is known, so every floor a connection reaches gets a copy of it, with
stairs between them wherever a connection comes in. Nobody knows where the real ones are,
but it's still a flight to climb, which is what the router charges for
(docs/adr/003-routing.md). Doors there open on every floor, since nobody knows which.

Where a corridor runs from one building into the next, each side gets its own node,
joined by a `link` edge with no length.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from arms import LocalFrame, outline
from floors import ordinal
from issues import Issue
from plans import Level, Plans
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union
from shapely.strtree import STRtree

# A stretch shorter than this, in meters, doesn't count as entering a building:
# corridors run along shared walls, and outlines aren't exact.
MIN_STRETCH = 2.0
# How far a corridor may be from an outline and still belong to that building.
OWNER_REACH = 5.0
# A door joins the footpaths along a straight line of at most this many meters...
DOOR_REACH = 60.0
# ...which may clip a building by this much: doors sit on outlines.
DOOR_CLIP = 1.0
# A stub from a door to a corridor may leave the building's outline by this much.
STUB_MARGIN = 1.0
# Doors to leave by. They're usually locked from outside, so nobody's sent in through one...
WAYS_OUT = {"exit", "stairwell"}
# ...and nobody's sent out through one that's further than this from its floor's halls: it leaves
# from rooms that aren't on the map.
HALL_REACH = 8.0
# Of a building's floors, a door opens on the nearest one: a meter off the ground counts
# as this many meters away.
OFF_THE_GROUND = 3.0
# A line this close to an outline reaches a building that has no lines of its own.
ANCHOR_REACH = 1.5
# Splitting an edge this close to its end just uses the end.
END_TOLERANCE = 0.05


Coordinate = tuple[float, float]  # (lon, lat)
# What tells two nodes at one point apart: a floor, the height of a bridge between
# buildings, or the ground.
Place = Level | float | None


def meters_per_degree(latitude: float) -> tuple[float, float]:
    """True ground distance per degree (east, north), from the WGS84 series."""
    phi = math.radians(latitude)
    east = 111_412.84 * math.cos(phi) - 93.5 * math.cos(3 * phi) + 0.118 * math.cos(5 * phi)
    north = 111_132.92 - 559.82 * math.cos(2 * phi) + 1.175 * math.cos(4 * phi) - 0.0023 * math.cos(6 * phi)
    return east, north


def true_length(points: list[Coordinate], latitude: float) -> float:
    east, north = meters_per_degree(latitude)
    return sum(math.hypot((b[0] - a[0]) * east, (b[1] - a[1]) * north) for a, b in zip(points, points[1:]))


@dataclass
class Node:
    point: Coordinate
    z: float = 0.0  # meters above the ground
    level: Level | None = None


@dataclass
class Edge:
    a: int
    b: int
    kind: str  # corridor, stairs, door (from a corridor to a door), bridge, tunnel, link or outdoor
    points: list[Coordinate]  # from a to b, ends included
    one_way: bool = False  # only from a to b
    heights: list[float] | None = None  # at each point, where it isn't an even slope from a to b


@dataclass
class Line:
    """Points to walk along, in one place all the way but for its `ends`."""

    points: list[Coordinate]
    kind: str
    place: Place
    ends: tuple[Place, Place] | None = None

    def places(self) -> list[Place]:
        first, last = self.ends or (self.place, self.place)
        return [first, *[self.place] * (len(self.points) - 2), last]


@dataclass
class Graph:
    frame: LocalFrame
    heights: dict[Level, float]
    nodes: list[Node] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    at: dict[tuple[Coordinate, Place], int] = field(default_factory=dict)

    def node(self, point: Coordinate, place: Place) -> int:
        """The one node at a point on a floor, on a bridge or on the ground."""
        if (point, place) not in self.at:
            level = place if isinstance(place, tuple) else None
            self.at[point, place] = len(self.nodes)
            self.nodes.append(Node(point, self.heights[level] if level else place or 0.0, level))
        return self.at[point, place]

    def meters(self, points: list[Coordinate]) -> LineString:
        return LineString([self.frame.to_meters(list(p[:2])) for p in points])

    def point_at(self, line: LineString, offset: float) -> Coordinate:
        where = line.interpolate(offset)
        return tuple(self.frame.to_lonlat((where.x, where.y)))

    def add_lines(self, lines: list[Line], stops: list[tuple[Coordinate, Place]] = ()) -> None:
        """Adds lines that meet only at vertices they share, cutting each one at them and at `stops`."""
        uses = Counter([vertex for line in lines for vertex in zip(line.points, line.places())] + list(stops) * 2)
        for line in lines:
            vertices = list(zip(line.points, line.places()))
            piece = [vertices[0]]
            for index, vertex in enumerate(vertices[1:], start=1):
                piece.append(vertex)
                if uses[vertex] > 1 or index == len(vertices) - 1:
                    self.edges.append(Edge(self.node(*piece[0]), self.node(*piece[-1]), line.kind, [p for p, _ in piece]))
                    piece = [vertex]

    def join(self, kind: str, a: tuple[Coordinate, Place], b: tuple[Coordinate, Place]) -> None:
        self.edges.append(Edge(self.node(*a), self.node(*b), kind, [a[0], b[0]]))

    def split(self, requests: list[tuple[int, float]]) -> list[int]:
        """Cuts edges at (edge index, offset in meters) and returns the node at each.
        Offsets are measured from `a` along the edge. Requests against one edge are
        handled together, so edge indices stay valid until this returns."""
        results = [-1] * len(requests)
        by_edge: dict[int, list[tuple[float, int]]] = defaultdict(list)
        for request, (edge_index, offset) in enumerate(requests):
            by_edge[edge_index].append((offset, request))

        for edge_index in sorted(by_edge):
            edge = self.edges[edge_index]
            line = self.meters(edge.points)
            place = self.nodes[edge.a].level  # what's split is a corridor or a footpath, so all in one place
            cuts: list[tuple[float, int]] = []  # offset, node
            for offset, request in sorted(by_edge[edge_index]):
                if offset <= END_TOLERANCE:
                    results[request] = edge.a
                elif offset >= line.length - END_TOLERANCE:
                    results[request] = edge.b
                elif cuts and offset - cuts[-1][0] <= END_TOLERANCE:
                    results[request] = cuts[-1][1]
                else:
                    results[request] = self.node(self.point_at(line, offset), place)
                    cuts.append((offset, results[request]))
            if not cuts:
                continue

            vertices = [line.project(Point(c)) for c in line.coords]
            remaining = list(zip(vertices[1:-1], edge.points[1:-1]))
            pieces, start_node, start_point = [], edge.a, edge.points[0]
            for offset, node in cuts:
                cut_point = self.nodes[node].point
                inner = [point for vertex, point in remaining if vertex < offset]
                remaining = [(vertex, point) for vertex, point in remaining if vertex >= offset]
                pieces.append((start_node, node, [start_point, *inner, cut_point]))
                start_node, start_point = node, cut_point
            pieces.append((start_node, edge.b, [start_point, *[point for _, point in remaining], edge.points[-1]]))

            edge.b, edge.points = pieces[0][1], pieces[0][2]
            for a, b, points in pieces[1:]:
                self.edges.append(Edge(a, b, edge.kind, points, edge.one_way))
        return results


def stretches(line: LineString, shapes: dict[str, object]) -> list[tuple[float, float, str | None]]:
    """Runs along `line`, as (start, end, building), in meters. Where two buildings
    overlap (EV3 over EV2), the smaller one has it: the larger still has the rest."""
    cuts = {0.0, line.length}
    for shape in shapes.values():
        crossing = line.intersection(shape.boundary)
        for piece in getattr(crossing, "geoms", [crossing]):
            if not piece.is_empty:
                cuts.update(line.project(Point(c)) for c in piece.coords)
    positions = sorted(cuts)

    runs: list[list] = []
    for start, end in zip(positions, positions[1:]):
        if end - start < 1e-6:
            continue
        middle = line.interpolate((start + end) / 2)
        inside = [code for code, shape in shapes.items() if shape.contains(middle)]
        previous = runs[-1][2] if runs else None
        owner = min(inside, key=lambda code: shapes[code].area) if inside else previous
        if runs and runs[-1][2] == owner:
            runs[-1][1] = end
        else:
            runs.append([start, end, owner])

    # Short runs join what's around them, shortest first.
    while len(runs) > 1:
        shortest = min(range(len(runs)), key=lambda i: runs[i][1] - runs[i][0])
        if runs[shortest][1] - runs[shortest][0] >= MIN_STRETCH:
            break
        neighbor = shortest - 1 if shortest > 0 else shortest + 1
        low, high = sorted((shortest, neighbor))
        runs[low:high + 1] = [[runs[low][0], runs[high][1], runs[neighbor][2]]]
        for index in range(len(runs) - 1, 0, -1):
            if runs[index][2] == runs[index - 1][2]:
                runs[index - 1:index + 1] = [[runs[index - 1][0], runs[index][1], runs[index][2]]]

    owner = next((run[2] for run in runs if run[2] is not None), None)
    if owner is None:  # the whole line is just outside: take the nearest building
        code, distance = min(((c, s.distance(line)) for c, s in shapes.items()), key=lambda item: item[1], default=(None, math.inf))
        owner = code if distance <= OWNER_REACH else None
    return [(run[0], run[1], run[2] if run[2] is not None else owner) for run in runs]


def cut_by_building(points: list[Coordinate], shapes: dict[str, object], graph: Graph) -> list[tuple[list[Coordinate], str | None]]:
    """A corridor as pieces with one building each."""
    line = graph.meters(points)
    runs = stretches(line, shapes)
    if len(runs) == 1:
        return [(points, runs[0][2])]
    offsets = [line.project(Point(c)) for c in line.coords]

    def at(position: float) -> Coordinate:
        """The vertex there, if there is one, so nothing moves."""
        near = (point for offset, point in zip(offsets, points) if abs(offset - position) <= END_TOLERANCE)
        return next(near, None) or graph.point_at(line, position)

    # Each cut is one point, so the pieces either side of it meet exactly.
    cuts = [at(runs[0][0]), *[at(run[1]) for run in runs]]
    return [
        ([cuts[i], *[p for offset, p in zip(offsets, points) if start + END_TOLERANCE < offset < end - END_TOLERANCE], cuts[i + 1]], owner)
        for i, (start, end, owner) in enumerate(runs)
    ]


def crossing_levels(connection: dict) -> list[list[Level | None]]:
    """The floor at each end of a connection, once for each way across it: a two-storey
    bridge has two. None is an end whose floor nobody knows."""
    ends = connection["ends"]
    count = max((len(end["floors"]) for end in ends), default=0)
    return [[(e["building"], e["floors"][i]) if i < len(e["floors"]) else None for e in ends] for i in range(count)]


def crossings(connections: list[dict], heights: dict[Level, float], shown: dict[str, str], plans: Plans) -> list[dict]:
    """Every way across every bridge and tunnel: which floors it joins, how high it is, and its
    paths. One that reaches a floor the plans leave out goes nowhere, so it isn't one."""
    found = []
    for connection in connections:
        if connection["kind"] == "link":
            continue
        codes = [end["building"] for end in connection["ends"]]
        own = []
        for levels in crossing_levels(connection) or [[None] * len(codes)]:
            levels = [level or (code, shown[code]) for level, code in zip(levels, codes)]
            if any(plans.of(code) and level not in plans.floors for level, code in zip(levels, codes)):
                continue
            own.append({
                "id": connection["id"], "kind": connection["kind"], "closed": connection["closed"], "levels": levels,
                "z": round(max(heights[level] for level in levels), 2), "ends": [(p["from"], p["to"]) for p in connection["paths"]],
                "paths": [[tuple(point) for point in p["points"]] for p in connection["paths"]],
                "widths": [p["width"] for p in connection["paths"]],
            })
        for crossing in own:
            crossing["lowest"] = crossing["z"] == min(c["z"] for c in own)
        found += own
    return found


def bridge_lines(crossings: list[dict]) -> list[Line]:
    lines = []
    for crossing in crossings:
        if not crossing["closed"]:
            for points, ends in zip(crossing["paths"], crossing["ends"]):
                places = tuple(crossing["levels"][end] if end is not None else crossing["z"] for end in ends)
                lines.append(Line(points, crossing["kind"], crossing["z"], places))
    return lines


def join_links(graph: Graph, connections: list[dict], shown: dict[str, str], plans: Plans, issues: list[Issue]) -> None:
    """Joins buildings that adjoin wherever a corridor of each meets the other's at the wall."""
    pairs: dict[frozenset, list[dict[str, str]]] = {}
    for connection in connections:
        if connection["kind"] == "link":
            ways = pairs.setdefault(frozenset(connection["buildings"]), [])
            ways += [dict(way) for way in crossing_levels(connection) if None not in way]
    there: dict[Coordinate, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for point, place in graph.at:
        if isinstance(place, tuple):
            there[point][place[0]].add(place[1])

    for point in sorted(there):
        codes = sorted(there[point])
        for index, a in enumerate(codes):
            for b in codes[index + 1:]:
                ways = pairs.get(frozenset((a, b)))
                if not ways:
                    if any(plans.of(code) for code in (a, b)):
                        continue
                    if ways is None:
                        issues.append(Issue("warning", f"graph: lines join {a} and {b}, which no connection links"))
                    ways = [{a: shown[a], b: shown[b]}]
                for way in ways:
                    if all(way[code] in there[point][code] for code in (a, b)):
                        graph.join("link", (point, (a, way[a])), (point, (b, way[b])))


def add_stairs(graph: Graph, plans: Plans, issues: list[Issue]) -> None:
    """The stairs the plans have, and in every other building one on the spot wherever a
    connection comes in."""
    for stair in plans.stairs:
        low, high = graph.heights[stair.code, stair.lower], graph.heights[stair.code, stair.upper]
        points, ends = [tuple(p[:2]) for p in stair.path], stair.ends()
        for point, level in ends:
            if (point, level) not in graph.at:
                issues.append(Issue("warning", f"graph: no corridor meets {stair.code}'s stairs {stair.lower}–{stair.upper} on floor {level[1]}"))
        graph.edges.append(Edge(graph.node(*ends[0]), graph.node(*ends[1]), "stairs", points, heights=[low + (high - low) * p[2] for p in stair.path]))
    entered = {
        (graph.nodes[node].point, graph.nodes[node].level[0])
        for edge in graph.edges if edge.kind in ("bridge", "tunnel", "link")
        for node in (edge.a, edge.b) if graph.nodes[node].level
    }
    floors: dict[tuple[Coordinate, str], set[str]] = defaultdict(set)
    for point, place in graph.at:
        if isinstance(place, tuple) and not plans.of(place[0]) and (point, place[0]) in entered:
            floors[point, place[0]].add(place[1])
    for (point, code), names in sorted(floors.items()):
        names = sorted(names, key=ordinal)
        for below, above in zip(names, names[1:]):
            graph.join("stairs", (point, (code, below)), (point, (code, above)))


def nearest_on(edge_index: int, line: LineString, point: Point) -> tuple[float, int, float]:
    offset = line.project(point)
    return (line.interpolate(offset).distance(point), edge_index, offset)


def indoor_join(door: dict, candidates: list[tuple[int, LineString]], shape, graph: Graph) -> tuple[int, float] | None:
    """Where a straight line from the door reaches one of its building's corridors
    without leaving the building: the nearest such point on any corridor, or at any bend,
    on the floor nearest the ground if several are about as near."""
    origin = Point(graph.frame.to_meters(door["coordinate"]))
    lines = dict(candidates)
    points = [nearest_on(index, line, origin) for index, line in candidates]
    for index, line in candidates:
        for offset in (line.project(Point(c)) for c in line.coords):
            points.append((line.interpolate(offset).distance(origin), index, offset))
    room = shape.buffer(STUB_MARGIN)
    off = lambda index: OFF_THE_GROUND * abs(graph.nodes[graph.edges[index].a].z)
    for _, distance, index, offset in sorted((distance + off(index), distance, index, offset) for distance, index, offset in points):
        if distance < 0.01 or LineString([origin, lines[index].interpolate(offset)]).within(room):
            return index, offset
    return None


def outdoor_join(door: dict, lines: list[LineString], tree: STRtree, walls, graph: Graph) -> tuple[int, float] | None:
    """Where a straight line from the door reaches a footpath, without crossing `walls`
    if there are any."""
    origin = Point(graph.frame.to_meters(door["coordinate"]))
    nearby = tree.query(origin.buffer(DOOR_REACH))
    for distance, index, offset in sorted(nearest_on(int(i), lines[int(i)], origin) for i in nearby):
        if distance > DOOR_REACH:
            break
        stub = LineString([origin, lines[index].interpolate(offset)])
        if distance < 0.01 or walls is None or stub.intersection(walls).length <= DOOR_CLIP:
            return index, offset
    return None


def keep_largest_component(graph: Graph, kinds: set[str] | None = None) -> set[int]:
    """Drops what can't reach the rest, like neighbourhood streets that fall inside the
    import's bounding box, and returns the nodes that stay. With `kinds`, it only looks
    at edges of those kinds, and leaves the others alone."""
    parent = list(range(len(graph.nodes)))

    def root(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    considered = [edge for edge in graph.edges if kinds is None or edge.kind in kinds]
    for edge in considered:
        parent[root(edge.a)] = root(edge.b)
    sizes = Counter(root(edge.a) for edge in considered)
    largest = max(sorted(sizes), key=lambda r: sizes[r])
    graph.edges = [edge for edge in graph.edges if (kinds is not None and edge.kind not in kinds) or root(edge.a) == largest]
    return {node for node in range(len(graph.nodes)) if root(node) == largest}


def build_graph(
    buildings: list[dict],
    doors: list[dict],
    connections: list[dict],
    bridges: list[dict],
    corridors: list[list],
    plans: Plans,
    heights: dict[Level, float],
    footpaths: list[dict],
    frame: LocalFrame,
    latitude: float,
    issues: list[Issue],
    way_in: Callable[[list[float], str, str], list | None],
) -> tuple[dict, dict]:
    """The graph as the app reads it, and notes on it for docs/coverage.md. `corridors` are
    the flat ones, for buildings the plans don't have, and `bridges` come from `crossings`. On a
    floor that's traced, `way_in` says how people get from its halls to a door, if they do."""
    shapes = {b["code"]: outline(b, frame) for b in buildings}
    shown = {b["code"]: b["shown"] for b in buildings}
    # Where only one floor can be seen, that's where every floor's lines are drawn.
    graph = Graph(frame, {(code, name): z if plans.of(code) else heights[code, shown[code]] for (code, name), z in heights.items()})
    used = {code: {name} for code, name in shown.items()}
    for connection in connections:
        for end in connection["ends"]:
            used[end["building"]] |= set(end["floors"])

    lines = [Line([tuple(p) for p in points], "corridor", level) for level, floor in sorted(plans.floors.items()) for points in floor.corridor]
    for corridor in corridors:
        for points, owner in cut_by_building([tuple(p) for p in corridor], shapes, graph):
            if owner is None:
                issues.append(Issue("warning", f"graph: a corridor at {list(points[0])} is in no building"))
            elif not plans.of(owner):
                lines += [Line(points, "corridor", (owner, name)) for name in sorted(used[owner])]
    landings = [end for stair in plans.stairs for end in stair.ends()]
    graph.add_lines(lines + bridge_lines(bridges), landings)
    join_links(graph, connections, shown, plans, issues)
    add_stairs(graph, plans, issues)
    graph.add_lines([Line([tuple(p) for p in f["geometry"]["coordinates"]], "outdoor", None) for f in footpaths])

    keep_largest_component(graph, kinds={"outdoor"})

    # Everything that splits an edge goes in one list, since splitting renumbers nothing.
    through: dict[str, list[tuple[int, LineString]]] = defaultdict(list)  # corridors in each building
    outdoor: list[int] = []
    copies: dict[tuple, list[int]] = defaultdict(list)  # the same corridor on every floor
    copy_of = lambda index: (graph.nodes[graph.edges[index].a].level[0], tuple(graph.edges[index].points))
    for index, edge in enumerate(graph.edges):
        if edge.kind == "corridor":
            line, (owner, name) = graph.meters(edge.points), graph.nodes[edge.a].level
            if not plans.of(owner):
                copies[copy_of(index)].append(index)
                if name != shown[owner]:
                    continue
            for code, shape in shapes.items():
                if code == owner or (not plans.of(code) and not plans.of(owner) and line.intersection(shape).length >= MIN_STRETCH):
                    through[code].append((index, line))
        elif edge.kind == "outdoor":
            outdoor.append(index)
    outdoor_lines = [graph.meters(graph.edges[i].points) for i in outdoor]
    tree = STRtree(outdoor_lines)
    walls = unary_union(list(shapes.values())).buffer(-0.5)
    halls = {level: unary_union([Polygon([frame.to_meters(p) for p in rings[0]]).buffer(0) for rings in floor.hall]) for level, floor in plans.floors.items()}

    requests: list[tuple[int, float]] = []

    def on_every_floor(index: int, offset: float) -> list[int]:
        """Asks for a node at a spot on a corridor, and on each copy of it."""
        first = len(requests)
        requests.extend((copy, offset) for copy in copies.get(copy_of(index), [index]))
        return list(range(first, len(requests)))

    inward: dict[str, list[int]] = {}
    outward: dict[str, int] = {}
    no_way_in, no_way_out = [], []
    ways: dict[str, list] = {}  # the corners on the way to a door from inside,
    outside: dict[str, list] = {}  # and from outdoors
    for door in doors:
        mapped = door.pop("porch", door["coordinate"])
        if door["building"] in through:
            candidates = through[door["building"]]
            own = (door["building"], door["level"] if door["verified"] and door["level"] else plans.doors.get(door["id"]))
            if own in plans.floors:
                candidates = [(i, line) for i, line in candidates if graph.nodes[graph.edges[i].a].level == own]
            join = indoor_join(door, candidates, shapes[door["building"]], graph)
            if join is not None and door["kind"] in WAYS_OUT:
                hall = halls.get(graph.nodes[graph.edges[join[0]].a].level)
                if hall is not None and hall.distance(Point(frame.to_meters(door["coordinate"]))) > HALL_REACH:
                    join = None
            if join is not None and (level := graph.nodes[graph.edges[join[0]].a].level) in plans.floors:
                way = way_in(door["coordinate"], *level)
                if way is None:
                    join = None
                else:
                    # A door is where its wall is open for it, which may be a step from where it's mapped.
                    ways[door["id"]], door["coordinate"] = way[1:-1], way[-1]
                    start = Point(frame.to_meters(way[0]))
                    _, *join = min(nearest_on(i, line, start) for i, line in candidates if graph.nodes[graph.edges[i].a].level == level)
            if join is None:
                no_way_in.append(door["id"])
            else:
                inward[door["id"]] = on_every_floor(*join)
        join = outdoor_join(door, outdoor_lines, tree, walls, graph)
        if join is None and door["coordinate"] != mapped and (join := outdoor_join({**door, "coordinate": mapped}, outdoor_lines, tree, walls, graph)):
            outside[door["id"]] = [tuple(mapped)]
        if join is None:
            no_way_out.append(door["id"])
            # A door with no way in or out is still a place to go, so it joins the
            # nearest footpath even if that means crossing a corner of the building.
            if door["id"] not in inward:
                join = outdoor_join(door, outdoor_lines, tree, None, graph)
        if join is not None:
            outward[door["id"]] = len(requests)
            requests.append((outdoor[join[0]], join[1]))

    hearts: dict[str, list[int]] = {}
    fallbacks: dict[str, int] = {}
    for building in buildings:
        code = building["code"]
        target = Point(frame.to_meters(building["label"])) if "label" in building else shapes[code].centroid
        if code in through:
            # In the middle of the floor the app opens on.
            on_show = [(i, line) for i, line in through[code] if graph.nodes[graph.edges[i].a].level == (code, shown[code])]
            _, index, offset = min(nearest_on(i, line, target) for i, line in on_show or through[code])
            hearts[code] = on_every_floor(index, offset)
        elif not any(d["building"] == code for d in doors):
            _, index, offset = min(nearest_on(i, line, target) for i, line in enumerate(outdoor_lines))
            fallbacks[code] = len(requests)
            requests.append((outdoor[index], offset))

    nodes = graph.split(requests)

    door_nodes: dict[str, int] = {}
    for door in doors:
        point = tuple(door["coordinate"])
        targets = [nodes[request] for request in inward.get(door["id"], [])]
        # Without a hall to join, what the plan says still stands.
        level = graph.nodes[targets[0]].level if targets else (door["building"], plans.doors.get(door["id"]))
        door["floor"] = level[1] if level in plans.floors else None
        node = door_nodes[door["id"]] = len(graph.nodes)
        # On the ground, whatever the floor it opens on: the map's ground is flat, and the real one isn't.
        graph.nodes.append(Node(point))
        for target in targets:
            # Read from inside out, so a way out lets people out but not in.
            graph.edges.append(Edge(target, node, "door", [graph.nodes[target].point, *map(tuple, ways.get(door["id"], ())), point], door["kind"] in WAYS_OUT))
        if door["id"] in outward:
            target = nodes[outward[door["id"]]]
            graph.edges.append(Edge(node, target, "outdoor", [point, *outside.get(door["id"], ()), graph.nodes[target].point]))

    kept = keep_largest_component(graph)
    lost = Counter(node.level for index, node in enumerate(graph.nodes) if node.level and index not in kept)
    for (code, name), count in sorted(lost.items()):
        issues.append(Issue("warning", f"graph: {count} points of {code} floor {name} can't be reached"))
    anchors = {}
    for building in buildings:
        code = building["code"]
        if code in hearts:
            anchors[code] = [nodes[request] for request in hearts[code]]
            continue
        places = [door_nodes[d["id"]] for d in doors if d["building"] == code]
        # Lines that reach a building with none of its own, like the SLC corridor at PAC.
        near = shapes[code].buffer(ANCHOR_REACH)
        for edge in graph.edges:
            if edge.kind in ("corridor", "door"):
                places += [n for n in (edge.a, edge.b) if near.contains(Point(frame.to_meters(list(graph.nodes[n].point))))]
        if code in fallbacks:
            places.append(nodes[fallbacks[code]])
        anchors[code] = sorted(set(places))

    door_map = {door_id: node for door_id, node in door_nodes.items() if node in kept}
    cut_off = sorted(set(door_nodes) - set(door_map))
    anchors = {code: [n for n in places if n in kept] for code, places in anchors.items()}
    for code, places in anchors.items():
        if not places:
            issues.append(Issue("warning", f"graph: {code} can't be reached"))

    used = sorted(kept)
    renumber = {old: new for new, old in enumerate(used)}
    levels = sorted({graph.nodes[old].level for old in used} - {None}, key=lambda level: (level[0], ordinal(level[1])))
    edges = []
    for edge in graph.edges:
        record: dict = {"a": renumber[edge.a], "b": renumber[edge.b], "kind": edge.kind, "length": round(true_length(edge.points, latitude), 2)}
        if len(edge.points) > 2:
            heights_between = edge.heights or slope(edge, graph)
            record["points"] = [[*p, round(z, 2)] for p, z in zip(edge.points[1:-1], heights_between[1:-1])]
        if edge.kind == "stairs":
            record["storeys"] = abs(ordinal(graph.nodes[edge.a].level[1]) - ordinal(graph.nodes[edge.b].level[1]))
        if edge.one_way:
            record["oneWay"] = True
        edges.append(record)
    compiled = {
        "levels": [{"building": code, "floor": name} for code, name in levels],
        # Where each is, how high, and which level it's on, or -1 for outdoors.
        "nodes": [[*node.point, round(node.z, 2), levels.index(node.level) if node.level else -1] for node in (graph.nodes[old] for old in used)],
        "edges": edges,
        "doors": {door_id: renumber[node] for door_id, node in sorted(door_map.items())},
        "buildings": {
            code: {"anchors": [renumber[n] for n in places], "hasLines": code in through}
            for code, places in sorted(anchors.items())
        },
    }
    notes = {
        "noWayIn": sorted(no_way_in),
        "noWayOut": sorted(no_way_out),
        "cutOff": cut_off,
        "noLines": sorted(set(shapes) - set(through)),
    }
    return compiled, notes


def slope(edge: Edge, graph: Graph) -> list[float]:
    """Heights along an edge that climbs evenly from one end to the other."""
    line = graph.meters(edge.points)
    a, b = graph.nodes[edge.a].z, graph.nodes[edge.b].z
    return [a + (b - a) * line.project(Point(c)) / (line.length or 1) for c in line.coords]
