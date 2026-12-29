"""Everywhere a Canada goose could be in the 3D campus: corners of roofs to look out from, lawns
and ponds. The app picks a few of these places each time it's opened (Goose.swift)."""

from __future__ import annotations

import math
import random

import numpy as np
from arms import polygons
from scene_buildings import PARAPET_HEIGHT, PARAPET_WIDTH, Block, flat_roofs
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.strtree import STRtree

# A corner worth looking out from: how high it is, how far its walls run, and how sharp it is.
LOOKOUT = 6.0
WALLS = 5.0
ANGLES = (60, 125)
# From the middle of the goose to each of its feet. It stands with one on each side of a corner's parapet.
STANCE = 0.32
# Nothing as high as the goose stands this near it, or this far ahead of it.
ELBOW_ROOM, VIEW = 2.5, 30.0
# Right in front of it, for this far, is a drop at least this deep: it's at the edge of the
# building, not on something small on top.
DROP = (6.0, 5.0)
# It faces within this many degrees of the middle of campus.
TOWARD_CAMPUS = 65
PER_BUILDING = 3
# Lawns: the room a goose needs, how much of it is worth keeping, and one place in each square this wide.
ROOM = (2.4, 8.0)
LAWN_SPACING, POND_SPACING = 26.0, 24.0
TRIES = 14
# Kept clear of, and by how much.
APART = {"road": 1.5, "service": 1.0, "parking": 1.0, "plaza": 0.5, "path": 0.6, "steps": 0.6, "rail": 4.0, "court": 0.5, "sand": 0.5, "track": 0.5, "water": 0.5, "stones": 0.3, "gap": 0.8, "garden": 0.3, "wood": 0.0}
BUILT_CLEARANCE = 2.5
CROWNS = (2.6, 2.2, 1.4)  # how far each kind of tree reaches, at its usual size


def corners(shape) -> list[tuple[np.ndarray, np.ndarray, float]]:
    """The corners that stick out, each with the way it points and how far back from it to stand."""
    found = []
    for polygon in polygons(shape):
        points = [np.array(p) for p in orient(polygon.simplify(0.15)).exterior.coords[:-1]]
        for before, here, after in zip(points[-1:] + points[:-1], points, points[1:] + points[:1]):
            back, on = before - here, after - here
            lengths = np.linalg.norm(back), np.linalg.norm(on)
            if min(lengths) < WALLS:
                continue
            back, on = back / lengths[0], on / lengths[1]
            angle = math.degrees(math.acos(np.clip(back @ on, -1, 1)))
            if back[0] * on[1] - back[1] * on[0] < 0 and ANGLES[0] <= angle <= ANGLES[1]:
                inward = (back + on) / np.linalg.norm(back + on)
                half = math.radians(angle / 2)
                found.append((here, -inward, PARAPET_WIDTH / math.sin(half) + STANCE / math.tan(half)))
    return found


def perches(buildings: list[list[Block]], scenery: list[Block], middle: np.ndarray) -> list[list[float]]:
    """(x, y, z, heading) on the best corners of each building's flat roofs, looking out over
    campus with nothing in the way."""
    everything = [block for blocks in buildings for block in blocks] + scenery
    tree = STRtree([block.shape for block in everything])

    def is_free(shape, z: float) -> bool:
        """Whether nothing there is any higher than `z`."""
        near = (everything[i] for i in tree.query(shape))
        return not any(block.peak > z and block.shape.intersects(shape) for block in near)

    found = []
    for blocks in buildings:
        best = []
        for roof in flat_roofs(blocks):
            if roof.top < LOOKOUT:
                continue
            curb = roof.curb
            for corner, ahead, back in corners(roof.shape):
                place = corner - ahead * back
                spot, away = Point(place), middle - place
                z = roof.top + (PARAPET_HEIGHT if curb.distance(spot) < STANCE else 0)
                facing = ahead @ away / np.linalg.norm(away)
                if roof.above.distance(spot) < ELBOW_ROOM or facing < math.cos(math.radians(TOWARD_CAMPUS)):
                    continue
                before = LineString([corner + ahead * 0.7, corner + ahead * DROP[0]])
                if is_free(before, z - DROP[1]) and is_free(spot.buffer(ELBOW_ROOM), z + 0.3) and is_free(LineString([place, place + ahead * VIEW]), z + 0.3):
                    best.append((z + 4 * facing, [*place, z, math.atan2(ahead[1], ahead[0])]))
        found += [perch for _, perch in sorted(best, reverse=True)[:PER_BUILDING]]
    return [[round(float(v), 2) for v in perch] for perch in found]


def roomy(area, spacing: float, seed: int) -> list[list[float]]:
    """(x, y, room) all over an area: in each square, whichever of a few places has the most room around it."""
    rng = random.Random(seed)
    found = []
    for piece in polygons(area.buffer(-ROOM[0])):
        x0, y0, x1, y1 = piece.bounds
        for i in range(math.ceil((x1 - x0) / spacing)):
            for j in range(math.ceil((y1 - y0) / spacing)):
                tries = [Point(x0 + (i + rng.random()) * spacing, y0 + (j + rng.random()) * spacing) for _ in range(TRIES)]
                if spots := [spot for spot in tries if piece.contains(spot)]:
                    room, spot = max(((piece.boundary.distance(spot), spot) for spot in spots), key=lambda each: each[0])
                    found.append([round(spot.x, 2), round(spot.y, 2), round(min(room + ROOM[0], ROOM[1]), 2)])
    return found


def habitat(patch: Polygon, buildings: list[list[Block]], scenery: list[Block], ground: dict, trees: list[tuple], bridges, water: float) -> dict:
    """Everywhere for the app to choose from, with how low the ponds lie."""
    built = unary_union([block.shape for blocks in buildings for block in blocks if block.bottom < 3] + [block.shape for block in scenery])
    middle = np.array(unary_union([block.shape for blocks in buildings for block in blocks]).centroid.coords[0])
    crowns = unary_union([Point(x, y).buffer(CROWNS[int(kind)] * size, quad_segs=2) for x, y, size, kind in trees])
    taken = unary_union([built.buffer(BUILT_CLEARANCE), crowns, bridges, *(ground[kind].buffer(gap) for kind, gap in APART.items())])
    return {
        "perches": perches(buildings, scenery, middle),
        "lawns": roomy(patch.buffer(-4).difference(taken), LAWN_SPACING, 11),
        "ponds": roomy(ground["wet"].difference(unary_union([built.buffer(1), bridges])), POND_SPACING, 12),
        "water": water,
    }
