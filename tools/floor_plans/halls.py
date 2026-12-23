"""The halls of one floor, as shapes, and the lines people walk through them.

Which spaces are halls is a person's choice, made from the picture `trace_plans.py --spaces` draws.
Everything else, rooms above all, is left out. A floor is read in two steps, because where its
stairs are takes the floors above and below it too: `read` finds the halls and the flights drawn
on them, and `shape`, once stairs.py has matched those up, gives the halls their walls.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import cv2
import networkx as nx
import numpy as np
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import linemerge, unary_union
from skimage.morphology import skeletonize
from spaces import PLUS, Spaces
from stairs import Flight, between, flights, past_ends, with_ends
from tidy import PIXELS_PER_METER, brush, clean
from walls import outline

DOOR_SWING = 1.35  # how far a hall runs on across the doors that open into it
LANDING = 26  # square meters: a space this small around a flight beside a hall is its landing
WAY_IN = 6.0  # metres from the end of a stair to the hall it serves, at most
LANDING_WIDTH = 1.6  # how much further round than the shortest way still counts as the landing
SKELETON = 4  # pixels per meter, for the middle line
DOOR = (0.65, 2.7)  # a gap in a hall's wall this wide is a door
JAMB = 0.1  # how much of a gap the thickness of the lines on each side of it hides
WALL_REACH = (0.35, 0.65)  # how far in and out from a hall's edge its wall may be drawn
FAR_WALL = 1.3  # or how far out, where the edge was straightened across recesses
COLUMN = 0.22  # what stands in a hall and is thicker than this isn't lettering
PARTITION = 1.8  # nor is a wall this long
RUN = 1.4  # meters: a partition is made of straight runs at least this long
RUN_THICKNESS = (0.18, 0.45)
MOST_TURNING = 4.5 * np.pi  # radians
CURVED = 4.0  # meters: what's longer than this and mostly not in straight runs is a curved wall
ISLAND = 14.0  # square meters in the middle of a hall that are too small for a room
HOLLOW = 1.8  # times its own ink that a mark encloses, and it isn't a wall


@dataclass
class Choice:
    """Which spaces are halls. Everything is in picture pixels (spaces.PICTURE)."""

    at: list = field(default_factory=list)  # a point in each space to keep
    open: list = field(default_factory=list)  # outlines of hall the drawing leaves open to outdoors
    fill: list = field(default_factory=list)  # hall pinched off by a column or a recess
    drop: list = field(
        default_factory=list
    )  # rooms that open widely onto a hall, or whose own steps would pass for its stairs
    extra: list = field(default_factory=list)  # halls as they are, off another sheet: a neighbor's
    steps: list = field(default_factory=list)  # corners of a stair the drawing doesn't tell from walls, its way in first
    around: list = field(default_factory=list)  # open stairs in the middle of a hall, which lines go around
    curved: bool = False  # a hall follows a curve, not just the building's straight directions


@dataclass
class Read:
    """A floor's halls and every landing beside them, as pixels, and the flights drawn there."""

    halls: np.ndarray
    flights: list[Flight]


@dataclass
class Traced:
    halls: list[Polygon]
    lines: list[LineString]  # down the middle of them
    doors: list[LineString] = field(default_factory=list)  # gaps in their walls
    open: list[LineString] = field(default_factory=list)  # edges with no wall at all
    standing: list[Polygon] = field(default_factory=list)  # columns and partitions in them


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


def chosen(spaces: Spaces, choice: Choice) -> np.ndarray:
    """The spaces picked as halls, before their edges are made good."""
    solid = (spaces.walls > 0).astype(np.uint8)
    halls = np.isin(spaces.labels, [space_at(spaces, p) for p in choice.at]).astype(np.uint8)
    halls |= drawn(spaces, choice.open) & (spaces.labels == 0) & (1 - solid) & spaces.inside
    halls |= drawn(spaces, choice.fill) & (1 - solid) & spaces.inside
    return halls & (1 - drawn(spaces, choice.drop))


def to_the_walls(halls: np.ndarray, spaces: Spaces, choice: Choice) -> np.ndarray:
    """The halls carried on across what nobody claims, like the swing of a door."""
    unclaimed = (spaces.labels == 0) & (spaces.walls == 0) & (spaces.inside > 0) & (drawn(spaces, choice.drop) == 0)
    unclaimed = unclaimed.astype(np.uint8)
    for _ in range(int(DOOR_SWING * PIXELS_PER_METER)):
        halls = cv2.dilate(halls, PLUS) & (halls | unclaimed)
    return cv2.morphologyEx(halls, cv2.MORPH_CLOSE, disk(0.45)) & spaces.inside


def read(spaces: Spaces, choice: Choice) -> Read:
    """The halls, and the stairs beside them."""
    halls = chosen(spaces, choice)
    dropped = drawn(spaces, choice.drop)
    by_hand = drawn(spaces, choice.steps)
    stairs = spaces.stairs & (1 - dropped) & (1 - by_hand)
    # People reach a stair across open floor, never through a room or another stair.
    rooms = (spaces.area >= LANDING)[spaces.labels] & (spaces.labels > 0)
    ground = (spaces.inside > 0) & (stairs == 0) & (dropped == 0) & (by_hand == 0) & ~rooms
    walls, square = (spaces.walls > 0).astype(np.uint8), np.ones((3, 3), np.uint8)
    solid = cv2.morphologyEx(cv2.morphologyEx(walls, cv2.MORPH_CLOSE, square), cv2.MORPH_OPEN, square)
    walkable, through_doors = (halls > 0) | (ground & (walls == 0)), (halls > 0) | (ground & (solid == 0))
    near = cv2.dilate(halls, disk(2.2)) > 0
    found, every = [], halls.copy()
    every_flight = flights(spaces, stairs) + [between(on_map(spaces, corners)) for corners in choice.steps]
    stairs |= by_hand
    for flight in every_flight:
        landing = way_in(flight, spaces, halls > 0, walkable)
        if landing is None:  # some sheets draw a door's swing just like a wall
            landing = way_in(flight, spaces, halls > 0, through_doors)
        if landing is not None:
            found.append(replace(flight, landing=landing))
            every[landing] = 1
        elif (steps_of(flight, spaces) & near).any():
            found.append(flight)
    every = to_the_walls(every, spaces, choice) & (1 - stairs)
    return Read(every, [with_ends(f, spaces, every) for f in found])


def steps_of(flight: Flight, spaces: Spaces) -> np.ndarray:
    return drawn(spaces, [[to_picture(spaces, p) for p in flight.box.exterior.coords]]) > 0


def spread(start: np.ndarray, over: np.ndarray) -> np.ndarray:
    """How many pixels each place is from `start`, walking only `over` some ground, up to WAY_IN."""
    steps = np.full(start.shape, np.inf)
    reached = (start & over).astype(np.uint8)
    steps[reached > 0] = 0
    ground = over.astype(np.uint8)
    for step in range(1, int(WAY_IN * PIXELS_PER_METER) + 1):
        further = cv2.dilate(reached, disk(0.1) if step % 2 else PLUS) & ground
        steps[(further > 0) & (reached == 0)] = step
        reached = further
    return steps


def way_in(flight: Flight, spaces: Spaces, halls: np.ndarray, walkable: np.ndarray) -> np.ndarray | None:
    """The floor between a flight's ends and the halls, or None if there's no short way across."""
    region, margin = steps_of(flight, spaces), int((WAY_IN + 1) * PIXELS_PER_METER)
    if not region.any():
        return None
    lines, columns = np.nonzero(region)
    crop = tuple(slice(max(int(at.min()) - margin, 0), int(at.max()) + margin + 1) for at in (lines, columns))
    floor, hall = walkable[crop], halls[crop]
    from_hall = spread(hall, floor)
    landing = np.zeros(hall.shape, bool)
    found = False
    for strip in past_ends(flight, spaces):
        from_stair = spread(strip[crop], floor)
        across = from_stair + from_hall
        shortest = across.min()
        if np.isfinite(shortest) and shortest <= WAY_IN * PIXELS_PER_METER:
            found = True
            landing |= across <= shortest + LANDING_WIDTH * PIXELS_PER_METER
    if not found:
        return None
    whole = np.zeros(halls.shape, bool)
    whole[crop] = landing
    return whole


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


def along_edge(shape: Polygon, spaces: Spaces) -> tuple[list[LineString], list[LineString]]:
    """Where a hall's edge has a door in it, and where it has no wall at all."""
    walls = cv2.dilate((spaces.walls > 0).astype(np.uint8), np.ones((3, 3), np.uint8))
    height, width = walls.shape

    def wall_beside(points: np.ndarray, outward: np.ndarray, near: float, far: float) -> np.ndarray:
        found = np.zeros(len(points), bool)
        for reach in np.arange(-near, far + 0.01, 0.08):
            column, row = np.round(((points + outward * reach) - spaces.origin) * [PIXELS_PER_METER, -PIXELS_PER_METER]).astype(int).T
            inside = (column >= 0) & (row >= 0) & (column < width) & (row < height)
            found[inside] |= walls[row[inside], column[inside]] > 0
        return found

    doors, bare = [], []
    turned = orient(shape)
    for ring in (turned.exterior, *turned.interiors):
        known = len(doors)
        for a, b in zip(np.array(ring.coords)[:-1, :2], np.array(ring.coords)[1:, :2]):
            length = math.dist(a, b)
            if length < DOOR[0]:
                continue
            along = (b - a) / length
            outward = np.array([along[1], -along[0]])
            at = np.arange(0.05, length, 0.1)
            points = a + along * at[:, None]
            gap = (~wall_beside(points, outward, *WALL_REACH)).astype(np.uint8)
            gap = cv2.morphologyEx(np.pad(gap, 4)[None], cv2.MORPH_OPEN, np.ones((1, 4), np.uint8))
            gap = cv2.morphologyEx(gap, cv2.MORPH_CLOSE, np.ones((1, 3), np.uint8))[0, 4:-4]
            steps = np.flatnonzero(np.diff(np.concatenate([[0], gap, [0]])))
            for start, end in zip(steps[::2], steps[1::2]):
                line = LineString([a + along * max(at[start] - JAMB, 0), a + along * min(at[end - 1] + JAMB, length)])
                if line.length < DOOR[0]:
                    continue
                if line.length <= DOOR[1]:
                    doors.append(line)
                elif not wall_beside(points[start:end], outward, WALL_REACH[0], FAR_WALL).mean() > 0.5:
                    bare.append(line)
        # A closet has one door. Something small with gaps all around it is a lift, or an opening
        # in the floor, drawn in thin lines.
        if ring is not turned.exterior and Polygon(ring).area < ISLAND and sum(d.length for d in doors[known:]) > 0.35 * ring.length:
            del doors[known:]
    return doors, bare


def runs(own: np.ndarray, directions: list[float]) -> list[np.ndarray]:
    """The straight walls in a ragged mark, each as four corners in its pixels. Between them
    are the swings of doors, fixtures and lettering, which are left out."""
    pad = int(RUN * PIXELS_PER_METER)
    ink = cv2.copyMakeBorder(cv2.morphologyEx(own.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)), pad, pad, pad, pad, cv2.BORDER_CONSTANT)
    found = []
    for degrees in [d + quarter for d in directions for quarter in (0, 90)]:
        along = np.array([math.cos(math.radians(degrees)), -math.sin(math.radians(degrees))])
        across = np.array([-along[1], along[0]])
        count, labels = cv2.connectedComponents(cv2.morphologyEx(ink, cv2.MORPH_OPEN, brush(RUN, 0.02, degrees)))
        for index in range(1, count):
            spots = np.argwhere(labels == index)[:, ::-1] - pad
            t, s = spots @ along, spots @ across
            length = np.ptp(t) + 1
            thickness = np.clip(len(spots) / length / PIXELS_PER_METER, *RUN_THICKNESS) * PIXELS_PER_METER
            middle, low, high = np.median(s), t.min() - 1.5, t.max() + 1.5
            found.append(np.array([along * a + across * (middle + b * thickness / 2) for a, b in ((low, -1), (high, -1), (high, 1), (low, 1))]))
    return found


def turning(corners: np.ndarray) -> float:
    """How much a closed outline turns in all, in radians. Going around a curved wall takes
    little more than one turn; a row of doors left ajar zigzags."""
    steps = np.roll(corners, -1, axis=0) - corners
    angles = np.arctan2(steps[:, 1], steps[:, 0])
    return float(np.abs((np.diff(angles, append=angles[:1]) + np.pi) % (2 * np.pi) - np.pi).sum())


def standing(shape: Polygon, spaces: Spaces, shafts, filled: np.ndarray) -> list[Polygon]:
    """The columns and partitions that stand in a hall, away from its walls."""
    room = np.zeros(spaces.labels.shape, np.uint8)
    place = lambda ring: [np.round((np.array(ring.coords)[:, :2] - spaces.origin) * [PIXELS_PER_METER, -PIXELS_PER_METER]).astype(np.int32)]
    cv2.fillPoly(room, place(shape.exterior), 1)
    for ring in shape.interiors:
        cv2.fillPoly(room, place(ring), 0)
    for shaft in shafts:
        cv2.fillPoly(room, place(shaft.exterior), 0)
    apart = cv2.distanceTransform(room, cv2.DIST_L2, 5) / PIXELS_PER_METER
    walls = ((spaces.walls > 0) & (filled == 0)).astype(np.uint8)  # what's filled in by hand is all floor
    solid = cv2.morphologyEx(walls, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(solid & (apart > 0.12).astype(np.uint8))
    found = []
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        if area < 0.05 * PIXELS_PER_METER**2:
            continue
        here = (slice(y, y + h), slice(x, x + w))
        own = labels[here] == index
        if apart[here][own].max() < 0.45:
            continue
        (_, _), sides, _ = box = cv2.minAreaRect(np.argwhere(own)[:, ::-1].astype(np.float32))
        thin, long = sorted((side + 1) / PIXELS_PER_METER for side in sides)
        full = area / PIXELS_PER_METER**2 / (thin * long)
        if full > 0.7 and (thin > COLUMN or long > PARTITION):
            outlines = [cv2.boxPoints((box[0], tuple(max(side + 1, 2) for side in sides), box[2]))]
        elif long > PARTITION:
            contour = max(cv2.findContours(own.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
            around = cv2.contourArea(contour)
            if around > HOLLOW * area and around < 0.8 * (thin * long) * PIXELS_PER_METER**2:
                continue  # lines around nothing: tables and chairs, or the cross over an opening in the floor
            outlines = runs(own, spaces.directions)
            straight = sum(np.linalg.norm(o[1] - o[0]) for o in outlines) / PIXELS_PER_METER
            if long > CURVED and straight < 0.6 * long:
                curve = cv2.approxPolyDP(contour, 2.4, True)[:, 0]
                outlines = [curve] if turning(curve) < MOST_TURNING else []
        else:
            continue
        left, top = spaces.origin
        pieces = [
            Polygon([(left + (x + cx + 0.5) / PIXELS_PER_METER, top - (y + cy + 0.5) / PIXELS_PER_METER) for cx, cy in corners]).buffer(0)
            for corners in outlines
            if len(corners) > 2
        ]
        piece = unary_union(pieces)
        found += [p for p in getattr(piece, "geoms", [piece]) if p.area > 0.04]
    return found


def shape(spaces: Spaces, choice: Choice, found: Read, shafts: list[Polygon]) -> Traced:
    """The halls with straight walls and room for the stairs in `shafts`."""
    well = drawn(spaces, [[to_picture(spaces, p) for p in shaft.exterior.coords] for shaft in shafts])
    # A landing belongs to the hall if its stair turned out to be one.
    real = [f for f in found.flights if any(f.box.intersection(shaft).area > 0.3 * f.box.area for shaft in shafts)]
    halls = chosen(spaces, choice)
    for flight in real:
        if flight.landing is not None:
            halls[flight.landing] = 1
    halls = to_the_walls(halls, spaces, choice) & found.halls
    # A stair and its hall meet: no gap, and no rail, is left between them.
    joined = cv2.morphologyEx(halls | well, cv2.MORPH_CLOSE, disk(0.45))
    whole = clean(halls | well | (joined & cv2.dilate(well, disk(0.7))), spaces.directions, spaces.inside)
    rough = polygons(whole, spaces.origin, 4)
    walled = [outline(piece, spaces.directions, choice.curved) for piece in rough]
    blocked = drawn(spaces, choice.around) | well
    islands = [Polygon(on_map(spaces, piece)) for piece in choice.around] + shafts
    result = Traced(walled, middle_lines(whole, spaces.origin, unary_union(rough).difference(unary_union(islands)), blocked))
    for hall in walled:
        doors, bare = along_edge(hall, spaces)
        # Where a hall ends at the side of a stair there's a wall or a rail, never a door.
        beside = unary_union(shafts).buffer(0.35) if shafts else Polygon()
        result.doors += [d for d in doors if d.intersection(beside).length < d.length / 2]
        result.open += [b for b in bare if b.intersection(beside).length < b.length / 2]
        result.standing += standing(hall, spaces, shafts, drawn(spaces, choice.fill))
    result.halls += [Polygon(on_map(spaces, e)) for e in choice.extra]
    return result


def to_picture(spaces: Spaces, point) -> tuple[float, float]:
    scale, (left, top) = PIXELS_PER_METER * spaces.zoom, spaces.origin
    return ((point[0] - left) * scale, (top - point[1]) * scale)
