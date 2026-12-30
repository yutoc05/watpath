"""What's open on a traced floor: its halls behind plain walls, and the ways into them from outdoors.

Everything the app sends people along has to look like somewhere they can go. So a wall that a
walking line goes through opens, halls keep clear of their lines, and each door is reached around
corners rather than through them.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

import numpy as np
import shapely
import smooth
import straight
from arms import polygons
from scene_inside import BESIDE_STAIR, LANDING, LINK_WIDTH, OUTER_WALL, Storey, behind_stairs, beside_stairs, doorway
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import nearest_points, unary_union

BETWEEN = 2.0      # meters: the thickest wall between two halls
WHOLE_WALL = 9.0   # square meters: one no bigger than this goes altogether where people walk through it
CLEAR_WAY = 1.1    # meters: how wide the way along any walking line is
PASSAGE = 9.0      # meters: the longest way from a door to a hall that a plan may leave out,
TURNING = 1.5      # where a corner is as bad as this much more of it
DOOR_WIDTH = 2.2
AROUND = 17.0      # square meters: as smooth.GIVEN, for the walls around a building
AT_BRIDGE = 1.7    # meters: how much of a wall stays as it is around a bridge
BY_OPENING = 3.0   # meters: how far from an opening through the outer wall a hall still changes to meet it
BESIDE = 3.0       # meters: how far from the other building the wall between two of them is looked for
AROUND_IT = 20.0   # meters: what's no further around than this is small enough to leave out
ROUNDED = 1.0      # meters: how far into an opening a plainer wall may stand
SMALL_VOID = 2.0   # square meters: an opening this small is only a crack beside something
SLID = 3.2         # meters: how far a door mapped at a corner is moved to stand in a wall
FLUSH = 0.6        # meters: two buildings this close share a wall
CLEARANCES = (0.7, 0.45, 0.25, 0.08)  # meters: how far from walls people walk, if there's room
NEAR = 30.0        # meters: how far to look for a walking line


def through(free, storey: Storey) -> list[Polygon]:
    """What has to open for people to walk from one hall to the next: the whole wall between two
    that meet end to end, and as wide a way as any hall through a longer one."""
    gaps = free.buffer(BETWEEN / 2, join_style="mitre").buffer(-BETWEEN / 2, join_style="mitre").difference(free)
    found, walls = [], [p for p in polygons(gaps) if p.area > 0.01]
    for line in (*storey.lanes, *storey.links):
        missing = line.intersection(storey.body).difference(free)
        for piece in getattr(missing, "geoms", [missing]):
            if piece.length < 0.02:
                continue
            for wall in walls:
                if (crossed := piece.intersection(wall)).length < 0.02:
                    continue
                found.append(wall if wall.area < WHOLE_WALL else wall.intersection(square_to(wall, crossed.centroid)))
                piece = piece.difference(wall.buffer(0.02))
            if piece.length > 0.02:
                found.append(piece.buffer(LINK_WIDTH / 2, cap_style="square", join_style="mitre"))
    return [f.buffer(0.02, join_style="mitre") for f in found]


def square_to(wall: Polygon, middle: Point) -> Polygon:
    """A square as wide as a way through, turned the way a wall runs."""
    a, b, c = (np.array(p) for p in wall.minimum_rotated_rectangle.exterior.coords[:3])
    way = max((b - a, c - b), key=np.linalg.norm)
    way = way / np.linalg.norm(way) * LINK_WIDTH / 2
    side, at = np.array([-way[1], way[0]]), np.array(middle.coords[0])
    return Polygon([tuple(at + way * s + side * t) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


def gathered(storey: Storey):
    """The floor's halls, stairs and openings, with whatever joins them, inside plain walls."""
    body, stairs = storey.body, [*storey.up, *storey.down]
    steps = unary_union([s.shape for s in stairs]) if stairs else Polygon()
    fronts = [s.threshold(up).buffer(LANDING, cap_style="flat") for up, some in ((True, storey.up), (False, storey.down)) for s in some]
    walked = unary_union([line.buffer(CLEAR_WAY / 2) for line in (*storey.lanes, *storey.links)])
    free = unary_union([*storey.halls, steps, *fronts, *storey.voids]).buffer(0.1, join_style="mitre").buffer(-0.1, join_style="mitre")
    free = unary_union([free, *through(free, storey)]).intersection(body).union(steps)
    shut_in = unary_union([*beside_stairs(free, stairs), *behind_stairs(free, storey)]).difference(walked)
    free = free.difference(shut_in).union(steps)
    # No new slit of floor beside a stair, where there's none now.
    beside = steps.buffer(BESIDE_STAIR, join_style="mitre").difference(unary_union([free, *fronts, walked]))
    outside = storey.outline.buffer(5).difference(body)
    openings = [void.buffer(-ROUNDED, join_style="mitre").intersection(free) for void in storey.voids]
    clear = [steps, walked, *(f.intersection(free) for f in fronts), *openings]
    storey.shut = [part.difference(steps) for part in (shut_in, beside)]
    return smooth.plain(free, clear, [outside.difference(steps), *storey.shut])


def walled(storey: Storey, next_door, tips: list[Point]):
    """The storey's outline with plain outer walls: around all that's open on it, still flush with
    the buildings `next_door`, and just as it was where the `tips` of bridges meet it."""
    outline = storey.outline
    at_tips = unary_union([tip.buffer(AT_BRIDGE) for tip in tips])
    stairs = [s.shape.buffer(OUTER_WALL, join_style="mitre") for s in (*storey.up, *storey.down)]
    halls = unary_union([*storey.halls, *storey.voids]).buffer(OUTER_WALL, join_style="mitre")
    keep = unary_union([halls, *stairs, at_tips, next_door.buffer(FLUSH)]).intersection(outline)
    return smooth.plain(outline, keep, [next_door.difference(outline), at_tips.difference(outline)], given=AROUND)


def share_plain_walls(walls: dict, storeys_of: dict[str, dict[str, Storey]], apart: set[frozenset], tips: list[Point]) -> None:
    """Makes the walls between two buildings plain, for both of them at once: what one gives, the
    other takes. `apart` are pairs that stand over one another instead."""
    at_tips = unary_union([tip.buffer(AT_BRIDGE) for tip in tips])
    codes = list(walls)
    for index, a in enumerate(codes):
        for b in codes[index + 1:]:
            if frozenset((a, b)) in apart or walls[a].distance(walls[b]) > FLUSH:
                continue
            ours, theirs = (within(storeys_of[code].values()) for code in (a, b))
            both = unary_union([walls[a], walls[b]]).buffer(FLUSH, join_style="mitre").buffer(-FLUSH, join_style="mitre")
            around = both.envelope.buffer(10).difference(both)
            clear = [ours.intersection(walls[a]), walls[a].difference(walls[b].buffer(BESIDE)), at_tips.intersection(walls[a])]
            made = smooth.plain(walls[a], clear, [theirs, around, at_tips.difference(walls[a])])
            gained = made.difference(walls[a])
            lost = unary_union([p for p in polygons(walls[a].difference(made)) if p.boundary.intersection(walls[b].buffer(0.05)).length > 0.3 * p.length])
            for code, more, less in ((a, gained, lost), (b, lost, gained)):
                walls[code] = traded(walls[code], more, less)
                for storey in storeys_of[code].values():
                    storey.outline = traded(storey.outline, more, less)


def within(storeys) -> Polygon:
    """What's open on any of these floors, and the walls around it."""
    return unary_union([shape for s in storeys for shape in (*s.halls, *s.voids, *(stair.shape for stair in (*s.up, *s.down)))]).buffer(OUTER_WALL, join_style="mitre")


def traded(shape, more, less):
    """The shape without what's in `less`, and with as much of `more` as stands against it."""
    beside = [p for p in polygons(more) if p.boundary.intersection(shape.buffer(0.02)).length > 0.3 * p.length]
    if not beside and less.is_empty:
        return shape
    made = unary_union([shape, *(p.buffer(0.01, join_style="mitre") for p in beside)]).difference(less)
    return unary_union([p for p in polygons(made) if p.area > 0.5])


def without_specks(free, storey: Storey):
    """The open floor without the odd small thing standing in it, other than what holds up a stair."""
    steps = unary_union([s.shape for s in (*storey.up, *storey.down)])
    specks = []
    for part in polygons(free):
        for hole in (Polygon(ring) for ring in part.interiors):
            boxy = smooth.square(hole)
            beside = not steps.is_empty and hole.distance(steps) < 0.3
            holds = beside and (boxy or hole.area >= smooth.ISLAND)
            if hole.area < (smooth.ISLAND if boxy else smooth.ODD_ISLAND) and not holds and hole.length < AROUND_IT and not any(hole.intersects(v) for v in storey.voids):
                specks.append(hole.buffer(0.01, join_style="mitre"))
    return unary_union([free, *specks]) if specks else free


def plain_voids(storey: Storey) -> list[Polygon]:
    """The storey's openings with plain edges too, as far as the floor around them is walked on."""
    if not storey.voids:
        return []
    stairs = [*storey.up, *storey.down]
    fronts = [s.threshold(up).buffer(LANDING, cap_style="flat") for up, some in ((True, storey.up), (False, storey.down)) for s in some]
    walked = [line.buffer(CLEAR_WAY / 2) for line in (*storey.lanes, *storey.links)]
    beyond = storey.outline.buffer(5).difference(storey.free)
    made = smooth.plain(unary_union(storey.voids).intersection(storey.free), Polygon(), [beyond, *(s.shape for s in stairs), *fronts, *walked])
    return [part for part in polygons(made) if part.area > SMALL_VOID]


def straightened(storey: Storey) -> list[LineString]:
    """The storey's walking lines, no longer going around walls that aren't there any more. They
    still end where they did, since that's where they meet."""
    stairs = [s.shape for s in (*storey.up, *storey.down)]
    floor = storey.free.difference(unary_union([*stairs, *storey.voids]))
    return [LineString(straight.straighter(list(line.coords), floor)) for line in storey.lanes]


@dataclass
class Way:
    """How a door is reached: along `points`, from a walking line to the door, through a `passage`
    in the walls."""

    points: list[tuple[float, float]]
    passage: Polygon


def way_in(door: Point, storey: Storey) -> Way | None:
    """The way from the halls to a door, or None if only rooms lead to it. A door that opens into
    a stairwell is reached past the foot of its stairs."""
    stairs = unary_union([s.shape for s in (*storey.up, *storey.down)])
    voids = unary_union(storey.voids)
    for floor in (storey.free.difference(unary_union([stairs, voids])), storey.free.difference(voids)):
        if gap := doorway(storey.outline, floor, door):
            left, right, beyond, behind = (np.array(p) for p in gap.exterior.coords[:4])
            passage, points = gap, [tuple((beyond + behind) / 2), tuple((left + right) / 2)]
        elif points := cut_through(door, storey, floor):
            passage = LineString(points).buffer(DOOR_WIDTH / 2, cap_style="flat", join_style="mitre")
        else:
            continue
        if walked := stroll(points[0], unary_union([floor, passage.intersection(storey.outline)]), storey.lanes):
            return Way([*walked[::-1], *points[1:]], passage)
    return None


def on_walls(door: Point, outline):
    """Where a door may stand, as (its foot, the way along its wall, how far it's moved for that):
    clear of the corners of every straight wall near it, or right where it's mapped."""
    room, stands = DOOR_WIDTH / 2 + 0.3, []
    at = np.array(door.coords[0][:2])
    for piece in polygons(outline.simplify(0.05)):
        for ring in (piece.exterior, *piece.interiors):
            for a, b in zip(np.array(ring.coords)[:, :2], np.array(ring.coords)[1:, :2]):
                length = float(np.linalg.norm(b - a))
                if length >= 2 * room:
                    along = (b - a) / length
                    foot = a + along * min(max(float((at - a) @ along), room), length - room)
                    if (moved := math.dist(foot, at)) <= SLID:
                        stands.append((foot, along, moved))
    if not stands:
        boundary = outline.boundary
        spot = boundary.project(door)
        a, b = (np.array(boundary.interpolate(max(0.0, min(spot + d, boundary.length))).coords[0]) for d in (-0.2, 0.2))
        stands.append((np.array(boundary.interpolate(spot).coords[0]), (b - a) / (np.linalg.norm(b - a) or 1), 0.0))
    return stands


def cut_through(door: Point, storey: Storey, floor) -> list[tuple[float, float]] | None:
    """The shortest way square to the walls from the halls to a door, where the plan shows none."""

    def reach(start, way, most: float) -> float | None:
        """How far from a point the halls are, straight on."""
        met = LineString([start, start + way * most]).intersection(floor)
        return None if met.is_empty else Point(start).distance(met)

    tries = []
    for foot, along, moved in on_walls(door, storey.outline):
        inward = np.array([-along[1], along[0]])
        if not storey.outline.contains(Point(foot + inward * 0.3)):
            inward = -inward
        if (deep := reach(foot, inward, PASSAGE)) is not None:
            tries.append((deep + moved, [foot, foot + inward * (deep + 0.3)]))
        for deep in np.arange(DOOR_WIDTH / 2 + OUTER_WALL, PASSAGE, 0.5):
            corner = foot + inward * deep
            for way in (along, -along):
                if (far := reach(corner, way, PASSAGE - deep)) is not None:
                    tries.append((deep + far + TURNING + moved, [foot, corner, corner + way * (far + 0.3)]))
    # Never through a stair, unless that's the floor it leads to.
    stairs = unary_union([s.shape for s in (*storey.up, *storey.down)]).difference(floor.buffer(0.01))
    for _, points in sorted(tries, key=lambda t: t[0]):
        line = LineString(points)
        if line.difference(storey.outline.buffer(0.05)).length < 0.05 and not line.intersects(stairs):
            return [tuple(p) for p in points[::-1]]
    return None


def with_passages(storey: Storey):
    """The open floor with the ways to its doors as part of it, and plain walls around those too."""
    if not storey.passages:
        return with_openings(without_specks(storey.free, storey), storey)
    walked = [line.buffer(CLEAR_WAY / 2) for line in (*storey.lanes, *storey.links, *storey.ways)]
    steps = [s.shape for s in (*storey.up, *storey.down)]
    free = unary_union([storey.free, *(p.buffer(0.01, join_style="mitre") for p in storey.passages)]).intersection(storey.outline)
    free = smooth.plain(free, [*walked, *steps, *storey.passages], [storey.outline.buffer(5).difference(unary_union([storey.body, *storey.passages])), *storey.shut])
    return with_openings(without_specks(free, storey), storey)


def with_openings(free, storey: Storey):
    """The open floor with the openings to bridges, tunnels and the buildings next door as part of it, so
    no nib of wall is left where a hall and an opening nearly line up. Only what's near one changes."""
    openings = [o.intersection(storey.outline) for o in storey.openings]
    if not openings:
        return free
    near = unary_union(openings).buffer(BY_OPENING, join_style="mitre")
    walked = [line.buffer(CLEAR_WAY / 2) for line in (*storey.lanes, *storey.links, *storey.ways)]
    clear = [*openings, *walked, *storey.passages, *(s.shape for s in (*storey.up, *storey.down)), free.difference(near)]
    open_ = unary_union([storey.body, *openings, *storey.passages])
    shut = [storey.outline.buffer(5).difference(open_), *storey.shut, storey.outline.difference(free).difference(near)]
    return smooth.plain(unary_union([free, *openings]), clear, shut)


def stroll(start: tuple[float, float], floor, lanes: list[LineString]) -> list[tuple[float, float]] | None:
    """The shortest way over the floor from a point to any walking line, as far off the walls as
    there's room for."""
    here = Point(start)
    around = floor.intersection(here.buffer(NEAR))
    lines = unary_union([line.intersection(here.buffer(NEAR)) for line in lanes])
    if lines.is_empty:
        return None
    for clearance in CLEARANCES:
        room = around.buffer(-clearance, join_style="mitre")
        if room.is_empty or room.distance(here) > max(1.6, 2 * clearance):
            continue
        if way := shortest(nearest_points(room, here)[0].coords[0], room, lines.intersection(room)):
            return [start, *(p for p in way if math.dist(p, start) > 0.05)]
    return None


def shortest(start: tuple[float, float], room, lines) -> list[tuple[float, float]] | None:
    """The shortest way inside a shape from a point to any of the lines, corner by corner."""
    if lines.is_empty:
        return None
    room = room.buffer(0.01, join_style="mitre")
    shapely.prepare(room)
    corners = np.unique(np.round(shapely.get_coordinates(room.simplify(0.05)), 3), axis=0)
    # Corners lie on the edge, so a way past one runs along it.
    walkable = lambda a, many: shapely.covers(room.buffer(0.02), shapely.linestrings(np.stack([np.broadcast_to(a, many.shape), many], axis=1)))
    known, before, done = {start: 0.0}, {}, set()
    queue, best = [(0.0, start)], (math.inf, None)
    while queue:
        far, spot = heapq.heappop(queue)
        if spot in done or far >= best[0]:
            continue
        done.add(spot)
        parts = np.array([nearest_points(part, Point(spot))[0].coords[0] for part in getattr(lines, "geoms", [lines])])
        for goal in parts[walkable(np.array(spot), parts)]:
            if (total := far + math.dist(spot, goal)) < best[0]:
                best = (total, (spot, tuple(goal)))
        for corner in map(tuple, corners[walkable(np.array(spot), corners)]):
            total = far + math.dist(spot, corner)
            if corner not in done and total < known.get(corner, math.inf):
                known[corner], before[corner] = total, spot
                heapq.heappush(queue, (total, corner))
    if best[1] is None:
        return None
    way = [best[1][1], best[1][0]]
    while way[-1] in before:
        way.append(before[way[-1]])
    return way[::-1]
