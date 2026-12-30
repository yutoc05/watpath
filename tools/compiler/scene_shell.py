"""Where the outside of a building and its inside meet.

Path Map draws the very outsides that Street Map does, dimmed, and cuts each one off at the floor
that's showing. So a floor ends where its building does at that height, and a cut needs closing:
with a lid over whatever stands beside the floor, and walls under a hall that nothing outside
holds up.

The two come from different sources, up to 2 m apart. Where a floor is open to the one below, that
shows: a stair would come out through the wall, and the wall would stand in the stairwell. So
stairs are moved to where they're all inside, and other openings stop short of the walls.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely
from arms import grown, polygons
from plans import Plans, Stair
from scene_buildings import Block, Outside, dressed, opened
from scene_inside import OUTER_WALL, REST, UNDER_FLOOR, WALL, Storey
from scene_mesh import FACADE, MapFrame, Mesh
from shapely.geometry import LineString, Polygon
from shapely.geometry import box as rectangle
from shapely.ops import unary_union

# A floor may reach this much further than its building's walls, or stop this much short of them:
# the plans and the outsides come from different sources.
ROUGHLY = 0.5
# Halls stay even where they reach further. By less than this, they just stick out: walls under them
# would hide the building's own.
LEDGE = 1.2
# An underground floor may well reach further than the building over it.
UNDERGROUND = -1.0
# How much of a floor's halls the roof that counts for it is over. The rest may have a lower one.
MOST = 0.65
# How much wall there is at least between the outside and what's open to the floor below.
SHEATH = 0.3
# How far a stairwell may be moved to be inside its building, and how much smaller it may get, along
# each side. Smaller is worse than farther.
FARTHEST = 2.0
NARROWER = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
SMALLER = 1.2
OUT = 0.05  # square meters of a stair that may be in a wall or outside
ANYWHERE = rectangle(-1e5, -1e5, 1e5, 1e5)
ALONE = 20.0  # square meters: a bit of building this small, on its own, isn't one
GAP, SLOT = 35.0, 2.5  # and a hole in a floor this small, or this narrow, isn't a courtyard
AMID, LITTLE = 0.85, 2.0  # how much of what's around such a slot is floor, at least, and its area
HEADROOM = 0.8  # nor is a hole of any size with a roof this far over the floor, or more
BY_WAY = 0.6  # how much of a floor there is at least beside a line people walk along
UP = 0.2  # how far over a floor its building's walls are looked for


def whole(shape, width: float = ROUGHLY):
    """The shape without what's narrower than this."""
    shape = unary_union(polygons(shape))  # what's cut out of something may come with loose lines
    return shape.buffer(-width / 2, join_style="mitre").buffer(width / 2, join_style="mitre").intersection(shape)


def standing(outside: Outside, z: float):
    """All the ground its blocks stand over at this height."""
    return unary_union([block.solid(z).buffer(0.01, join_style="mitre") for block in outside.blocks])


def end_at_walls(storey: Storey, outside: Outside, bridges=()) -> None:
    """Ends a floor where its building does. A plan also shows the lower roofs around a tower, and
    what a floor above hangs over, and those are taken away. Halls and stairs stay, wherever they
    are, and so does where `bridges`, (line, width) each, come in. Openings stop short of the walls
    under them."""
    if storey.voids and storey.below is not None and storey.z > 0.3:
        inside = enclosed(outside, storey.below, storey.z).buffer(-SHEATH, join_style="mitre")
        storey.voids = [part for void in storey.voids for part in polygons(void.intersection(inside)) if part.area > 1]
    if storey.z < UNDERGROUND:
        return
    level, planned = max(storey.z, 0), storey.outline
    beyond = whole(storey.outline.difference(standing(outside, level + WALL)))
    halls = unary_union([*storey.halls, *storey.rooms, *storey.flights, *(line.buffer(1) for line in storey.lanes if not storey.halls), *(s.shape for s in (*storey.up, *storey.down))])
    beyond = whole(beyond.difference(halls.buffer(OUTER_WALL, join_style="mitre")))
    if beyond.area > 1:
        storey.outline = unary_union([p for p in polygons(opened(storey.outline.difference(beyond))) if p.area > REST ** 2])
    # Its walls stand right on the building's own, which the plan may have a little to either side.
    walls = unary_union([standing(outside, level + UP), standing(outside, level + WALL)])
    walls = walls.buffer(ROUGHLY, join_style="mitre").buffer(-ROUGHLY, join_style="mitre")
    walls = unary_union([p for p in polygons(walls) if p.area > ALONE])  # and not on the posts under it
    ends = [LineString([at, at + (at - before) / np.linalg.norm(at - before) * 2 * LEDGE]).buffer(width / 2 + OUTER_WALL, cap_style="flat") for line, width in bridges for at, before in (map(np.array, line.coords[:2]), map(np.array, line.coords[:-3:-1]))]
    ways = [line.buffer(BY_WAY, cap_style="square", join_style="mitre") for line in storey.lanes]
    used = unary_union([*ways, *ends, *(s.shape.buffer(SHEATH, join_style="mitre") for s in (*storey.up, *storey.down))])
    past, short = (strips(shape) for shape in (storey.outline.difference(walls), walls.difference(storey.outline)))
    storey.outline = opened(unary_union([storey.outline, short.buffer(0.02, join_style="mitre").intersection(walls)]).difference(past.difference(used)))
    # A bit left on its own, with no way to it, would only be a block standing on the roof.
    parts = polygons(storey.outline)
    storey.outline = unary_union([p for p in parts if p.area > ALONE or p.intersects(used) or p.intersects(halls) or p.area == max(q.area for q in parts)])
    storey.outline = filled(storey.outline, planned, standing(outside, level + HEADROOM))


def filled(outline, planned, built):
    """The floor without small holes and narrow slots where the plan has none, nor larger ones with
    something `built` over them. Walls would stand in them that are only meant to be seen from outside."""
    wide = outline.buffer(SLOT / 2, join_style="mitre").buffer(-SLOT / 2, join_style="mitre")
    gaps = [Polygon(ring) for part in polygons(wide) for ring in part.interiors]
    more = unary_union([wide, *(gap for gap in gaps if gap.area < GAP or built.covers(gap.buffer(-0.1)))]).intersection(planned).difference(outline)
    # A slot is open at its ends at the most: more than that, and it's the corner of a building.
    amid = [p for p in polygons(opened(more)) if p.area > LITTLE and p.boundary.intersection(outline.buffer(0.05)).length > AMID * p.length]
    return unary_union([outline, *(p.buffer(0.02, join_style="mitre") for p in amid)])


def strips(shape):
    """What of the shape is only narrow."""
    return shape.difference(whole(shape, LEDGE).buffer(0.02, join_style="mitre"))


def enclosed(outside: Outside, low: float, high: float):
    """The ground that's inside the building all the way between two heights."""
    low = max(low, 0)
    levels = {low, high}
    for block in outside.blocks:
        levels |= {block.bottom, *np.linspace(block.top, block.peak, 5 if block.peak > block.top else 1)}
    levels = sorted(z for z in levels if low <= z <= high)
    ground = None
    for below, above in zip(levels, levels[1:]):
        # Not where a floor or a roof is as good as level with a block's edge.
        if above - below > 0.25:
            here = standing(outside, (below + above) / 2)
            ground = here if ground is None else ground.intersection(here)
    return Polygon() if ground is None else ground


@dataclass
class Box:
    """A stair's box on the map plane, and what has to hold it."""

    corners: np.ndarray  # as in scene_inside.Stair
    ground: object
    fixed: bool = False  # goes along a line, so it can't be made smaller

    @property
    def shape(self) -> Polygon:
        return Polygon(self.corners).buffer(0)

    def moved(self, by: np.ndarray, narrower: float, shorter: float) -> np.ndarray:
        """Its corners somewhere else, and closer together. Its foot stays where it's stepped onto."""
        if self.fixed:
            return self.corners + by
        a, b, c, d = self.corners
        side, on = (b - a) / np.linalg.norm(b - a) * narrower / 2, ((d - a) / np.linalg.norm(d - a)) * shorter
        return np.array([a + side, b - side, c - side - on, d + side - on]) + by


def way_inside(boxes: list[Box]) -> tuple[np.ndarray, float, float] | None:
    """The least that brings the boxes of a stairwell inside, all in the same way: how far they
    move, and how much narrower and shorter they get. None if nothing does."""
    first = boxes[0].corners
    along = (first[1] - first[0]) / np.linalg.norm(first[1] - first[0])
    steps = np.arange(-FARTHEST, FARTHEST + 0.05, 0.1)
    moves = np.array([(x, y) for x in steps for y in steps if math.hypot(x, y) <= FARTHEST])
    moves = moves[np.argsort(np.hypot(*moves.T), kind="stable")]
    moves = moves[:, :1] * along + moves[:, 1:] * np.array([-along[1], along[0]])
    grounds = [box.ground.buffer(-SHEATH, join_style="mitre") for box in boxes]
    shapely.prepare(grounds)
    best = None
    for narrower in NARROWER if not any(box.fixed for box in boxes) else (0.0,):
        for shorter in NARROWER if not any(box.fixed for box in boxes) else (0.0,):
            cost = SMALLER * (narrower + shorter)
            fits = np.ones(len(moves), bool)
            for box, ground in zip(boxes, grounds):
                corners = box.moved(np.zeros(2), narrower, shorter)
                fits &= shapely.covers(ground, shapely.polygons(corners[None] + moves[:, None]))
            if fits.any():
                move = moves[np.argmax(fits)]
                cost += float(np.linalg.norm(move))
                if best is None or cost < best[0] - 1e-6:
                    best = (cost, move, narrower, shorter)
    return best and best[1:]


def bring_in_stairs(plans: Plans, heights: dict, outsides: dict[str, Outside], frame: MapFrame) -> list[str]:
    """Moves every stairwell that comes out through its building's walls, or stands right in them, to
    where it's inside, with the paths up it. Returns those that nothing brings in."""
    wells: list[tuple[str, list[tuple[Stair, dict | None, Box]]]] = []
    for stair in plans.stairs:
        low, high = heights[stair.code, stair.lower], heights[stair.code, stair.upper]
        if stair.code not in outsides:
            continue
        # One that's all underground only goes along with those above it.
        ground = enclosed(outsides[stair.code], low, high) if high > 0.3 else ANYWHERE
        for shown in (None, stair.above) if stair.above else (None,):
            corners = shown["box"] if shown else stair.box
            placed = Box(np.array([frame.point(p) for p in corners]), ground, bool(shown.get("along") if shown else stair.along))
            for code, well in wells:
                if code == stair.code and any(placed.shape.intersection(other.shape).area > 0.4 * min(placed.shape.area, other.shape.area) for *_, other in well):
                    well.append((stair, shown, placed))
                    break
            else:
                wells.append((stair.code, [(stair, shown, placed)]))
    lost, ends = [], {}
    for code, well in wells:
        boxes = [each for *_, each in well]
        past = lambda by: any(each.shape.difference(each.ground.buffer(-by, join_style="mitre")).area > OUT for each in boxes)
        if not past(SHEATH):
            continue
        way = way_inside(boxes)
        if way is None:
            if past(0):
                lost.append(f"{code}'s stairs {', '.join(sorted({f'{s.lower}–{s.upper}' for s, *_ in well}))}")
            continue
        for stair, shown, old in well:
            put(stair, shown, old, old.moved(*way), frame, ends)
    for level, floor in plans.floors.items():
        floor.corridor = [[ends.get((level, tuple(p[:2])), p) for p in line] for line in floor.corridor]
    return lost


def put(stair: Stair, shown: dict | None, old: Box, corners: np.ndarray, frame: MapFrame, ends: dict) -> None:
    """Puts one stair in its new box. `ends` gets where the lines to it end from now on."""
    a, b, _, d = old.corners
    into = np.linalg.inv(np.stack([b - a, d - a], axis=1))
    na, nb, _, nd = corners[:4]
    over = np.stack([nb - na, nd - na], axis=1)
    place = lambda p: frame.lonlat(tuple(na + over @ (into @ (np.array(frame.point(p[:2])) - a))))
    if old.fixed:
        by = corners[0] - old.corners[0]
        place = lambda p: frame.lonlat(tuple(np.array(frame.point(p[:2])) + by))
    new = [frame.lonlat(tuple(p)) for p in corners]
    if shown:
        shown.update(box=new, **({"along": [place(p) for p in shown["along"]]} if shown.get("along") else {}))
        return
    stair.box, stair.along = new, [place(p) for p in stair.along]
    path = [[*place(p), p[2]] for p in stair.path]
    for end, name in ((0, stair.lower), (-1, stair.upper)):
        ends[(stair.code, name), tuple(stair.path[end][:2])] = path[end][:2]
    stair.path = path


def roof_over(halls, blocks: list[Block]) -> float | None:
    """How high the roof over most of these halls is, at the least."""
    left, wanted = halls, halls.area * (1 - MOST)
    for block in sorted(blocks, key=lambda b: -b.peak):
        left = left.difference(block.shape)
        if left.area <= wanted:
            return (block.top + block.peak) / 2
    return None


def add_cut(mesh: Mesh, storey: Storey, outside: Outside, elsewhere, looks: dict, look_index: dict[str, int]) -> None:
    """Closes a building where it's cut off for a floor, all around that floor. What's `elsewhere`
    is drawn already, or belongs to another building. At ground level, where there's nothing of the
    outside left, what stands beside the floor is as high as its walls are."""
    around = unary_union([storey.outline, elsewhere]).buffer(0.05, join_style="mitre")
    style = {"building": storey.index, "kind": FACADE}
    if storey.z < 0.3:
        top = max(storey.z, 0) + WALL
        for block in outside.blocks:
            if block.bottom < 0.5:
                rest = beside(block.shape, around)
                add_walls(mesh, rest, 0, min(block.top, top), block, outside, looks, look_index, style)
                mesh.flat(rest, min(block.top, top) - UNDER_FLOOR, block.roof, **style)
        return
    level = storey.z - UNDER_FLOOR
    section = outside.section(level)
    for shape, color in section:
        mesh.flat(shape.difference(around), level, color, **style)
    held = unary_union([shape for shape, _ in section])
    # Whatever starts right over the floor hangs out there from outside too.
    overhangs = [block.shape for block in outside.blocks if level <= block.bottom <= storey.z + WALL]
    hanging = whole(storey.outline.difference(unary_union([held, elsewhere, *overhangs])), LEDGE)
    through = [block for block in outside.blocks if block.bottom < level < block.peak]
    for piece in polygons(hanging):
        # More of the wall it's beside, down to what's under it.
        block = min(through or outside.blocks, key=lambda b: b.shape.distance(piece))
        for lower in sorted((b for b in outside.blocks if b.peak <= level), key=lambda b: -b.peak):
            standing_on = whole(piece.intersection(lower.shape))
            add_walls(mesh, standing_on, lower.top, level, block, outside, looks, look_index, style, held)
            piece = piece.difference(standing_on.buffer(0.01, join_style="mitre"))
        add_walls(mesh, whole(piece), 0, level, block, outside, looks, look_index, style, held)


def beside(shape, around):
    """What's left of a block beside a floor, without the strips along it."""
    return unary_union([p for p in polygons(whole(shape.difference(around), REST)) if p.area > REST ** 2])


def add_walls(mesh: Mesh, shape, bottom: float, top: float, block: Block, outside: Outside, looks: dict, look_index: dict[str, int], style: dict, hidden=None) -> None:
    """More of a block's own walls."""
    if shape.is_empty or top < bottom + UNDER_FLOOR:
        return
    look = looks["looks"][block.look]
    facing = dressed(block, outside.exterior, outside.site, looks, look_index)
    mesh.walls(shape, bottom, top, block.wall, bay=look["bay"], storey=look["storey"], base=block.base, hidden=hidden and grown(hidden, 0.02), facing=facing, look=look_index[block.look], **style)
