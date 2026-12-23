"""Splits a fitted floor plan into the spaces its walls and doors enclose."""

from __future__ import annotations

import copy
from dataclasses import dataclass

import cv2
import numpy as np
from scipy import ndimage
from sheet import METERS_PER_POINT, Fit, Sheet
from tidy import PIXELS_PER_METER, wall_directions
from treads import Row, rows

PAD = 3  # meters of picture around the building
PICTURE = 1000  # choices are given in pixels of a picture this wide or tall
PLUS = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], np.uint8)
LETTERING = 1.7  # a mark smaller than this that touches nothing is a room number
LONG = 0.9  # meters: no stroke of a letter is this long
TREAD = (0.16, 0.46)  # how deep a step is
SMALLEST_FLIGHT = 1.6  # square meters, on a stair layer
SMALLEST_ROW = 2.5  # and where only a row of slots says it's a stair


@dataclass
class Spaces:
    labels: np.ndarray  # which space each pixel is in; 0 is a wall, a door or outdoors
    area: np.ndarray  # of each space, in square meters
    walls: np.ndarray
    stairs: np.ndarray
    rows: list[Row]  # the treads drawn on them
    inside: np.ndarray  # the building's mapped outline
    lines: np.ndarray  # the walls that are drawn with long lines: no letter is
    origin: tuple[float, float]  # the picture's top left corner, in map meters
    directions: list[float]
    off: float

    @property
    def zoom(self) -> float:
        return PICTURE / max(self.labels.shape)


def box(meters: float) -> np.ndarray:
    side = int(meters * PIXELS_PER_METER) * 2 + 1
    return np.ones((side, side), np.uint8)


def outdoors(shell: np.ndarray, blocked: np.ndarray) -> np.ndarray:
    """What runs on past the building's own walls without passing a door."""
    sealed = cv2.morphologyEx(shell, cv2.MORPH_CLOSE, box(1.1))
    _, labels = cv2.connectedComponents((sealed == 0).astype(np.uint8), connectivity=4)
    rim = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    reached = np.isin(labels, rim[rim > 0]).astype(np.uint8)
    return cv2.dilate(reached, box(1.1)) & (blocked == 0)


def split_at_doorways(free: np.ndarray, radius: float) -> np.ndarray:
    """Labels spaces that part wherever an opening is only as wide as a door, for the sheets
    that draw doorways as gaps."""
    distance = cv2.distanceTransform(free, cv2.DIST_L2, 5)
    _, cores = cv2.connectedComponents((distance > radius * PIXELS_PER_METER).astype(np.uint8), connectivity=4)
    grown = cores.astype(np.float32)
    for _ in range(int((radius + 0.08) * PIXELS_PER_METER)):
        grown = np.where((grown == 0) & (free > 0), cv2.dilate(grown, PLUS), grown)
    return grown.astype(np.int32)


def close_gaps(walls: np.ndarray, directions: list[float], widest: float) -> np.ndarray:
    """The openings in line with a wall on both sides, up to `widest` meters across, for sheets
    that draw doorways as gaps. Across a hall the same reach runs on for longer than a wall is
    thick, which is how a doorway is told from a hall."""
    height, width = walls.shape
    side = int(np.hypot(height, width)) + 4
    closed = np.zeros_like(walls)
    reach = np.ones((1, int(widest * PIXELS_PER_METER) | 1), np.uint8)
    thick = np.ones((int(0.75 * PIXELS_PER_METER) | 1, 1), np.uint8)
    for degrees in [d + quarter for d in directions for quarter in (0, 90)]:
        turn = cv2.getRotationMatrix2D((width / 2, height / 2), -degrees, 1)  # lays walls at this heading level
        turn[:, 2] += (side - width) / 2, (side - height) / 2
        level = (cv2.warpAffine(walls, turn, (side, side), flags=cv2.INTER_LINEAR) > 90).astype(np.uint8)
        filled = cv2.morphologyEx(level, cv2.MORPH_CLOSE, reach) & (level == 0)
        gaps = filled & (cv2.morphologyEx(filled, cv2.MORPH_OPEN, thick) == 0)
        back = cv2.warpAffine(gaps * 255, turn, (width, height), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        closed |= (back > 90).astype(np.uint8)
    return closed


def columns(marks: np.ndarray, stats: np.ndarray, among: np.ndarray) -> np.ndarray:
    """Which of the small marks are columns, not room numbers: solid ones, and empty squares."""
    found = np.zeros(marks.shape, bool)
    for index in np.nonzero(among)[0]:
        x, y, w, h, area = stats[index]
        if area < 6 or max(w, h) < 0.25 * PIXELS_PER_METER:
            continue
        own = marks[y : y + h, x : x + w] == index
        _, sides, _ = cv2.minAreaRect(np.argwhere(own)[:, ::-1].astype(np.float32))
        thin, long = sorted(side + 1 for side in sides)
        hull = cv2.contourArea(cv2.convexHull(np.argwhere(own)[:, ::-1].astype(np.int32))) + long + thin
        solid = area > 0.7 * thin * long and thin > 0.24 * PIXELS_PER_METER
        square = thin > 0.35 * PIXELS_PER_METER and thin > 0.86 * long and hull > 0.9 * thin * long
        if solid or square:
            found[y : y + h, x : x + w] |= own
    return found


def find_stairs(strokes: np.ndarray, labels: np.ndarray, inside: np.ndarray) -> np.ndarray:
    """Flights: close lines on a stair layer, or a row of slots as deep as a step."""
    treads = np.zeros(labels.shape, np.uint8)
    boxes = ndimage.find_objects(labels)
    area = np.bincount(labels.ravel()) / PIXELS_PER_METER**2
    for index in np.nonzero((area > 0.1) & (area < 1.6))[0]:
        if index == 0:
            continue
        here = boxes[index - 1]
        own = labels[here] == index
        spots = np.argwhere(own)[:, ::-1].astype(np.float32)
        depth, width = sorted(side + 1 for side in cv2.minAreaRect(spots)[1])
        step = TREAD[0] * PIXELS_PER_METER < depth < TREAD[1] * PIXELS_PER_METER
        # A step is about three pixels deep, so its shape and size are only roughly right.
        if step and width > 0.65 * PIXELS_PER_METER and len(spots) > 0.6 * depth * width:
            treads[here][own] = 1
    flights = cv2.morphologyEx(strokes, cv2.MORPH_CLOSE, box(0.22))
    slots = cv2.morphologyEx(cv2.dilate(treads, np.ones((3, 3), np.uint8)), cv2.MORPH_CLOSE, box(0.35))
    # Seats, ducts and hollow walls make small rows of slots too, so only a stair layer's small flights count.
    return (sized(flights, SMALLEST_FLIGHT, inside) | sized(slots, SMALLEST_ROW, inside)).astype(np.uint8)


def sized(mask: np.ndarray, smallest: float, inside: np.ndarray) -> np.ndarray:
    """The solid parts of a mask that are as big as a flight of stairs."""
    solid = (cv2.morphologyEx(mask, cv2.MORPH_OPEN, box(0.4)) > 0).astype(np.uint8) * inside
    count, found, stats, _ = cv2.connectedComponentsWithStats(solid)
    sizes = stats[:, 4] / PIXELS_PER_METER**2
    return np.isin(found, [i for i in range(1, count) if smallest < sizes[i] < 70])


def long_strokes(sheet: Sheet, fit: Fit) -> Sheet:
    """The sheet with only the strokes that are longer than any part of a letter."""
    points = LONG / (fit.scale * METERS_PER_POINT)
    kept = copy.copy(sheet)
    kept.strokes = [s for s in sheet.strokes if np.hypot(*np.ptp(np.array(s.points, float), axis=0)) > points]
    return kept


def split(
    sheet: Sheet, fit: Fit, outline, cuts: list = (), doorway: float | None = None, gaps: float | None = None
) -> Spaces:
    """`cuts` are lines, in picture pixels, that close a gap the drawing leaves. For a sheet that
    draws doors as gaps with no swing, `gaps` is the width of the widest one, closed in line with
    its wall, and `doorway` is half of it, to part spaces wherever they are that narrow."""
    left, bottom, right, top = outline.bounds
    origin = (left - PAD, top + PAD)
    size = (int((top - bottom + 2 * PAD) * PIXELS_PER_METER), int((right - left + 2 * PAD) * PIXELS_PER_METER))
    pixels = lambda points: (np.asarray(points) - origin) * [PIXELS_PER_METER, -PIXELS_PER_METER]
    draw = lambda *kinds: sheet.picture(set(kinds), lambda p: pixels(fit(p)), size)

    walls = draw("wall", "window", "flat")
    lines = long_strokes(sheet, fit).picture({"wall", "window", "flat"}, lambda p: pixels(fit(p)), size)
    blocked = draw("wall", "window", "stair", "elevator", "flat", *(() if doorway else ("door",)))
    zoom = PICTURE / max(size)
    for a, b in cuts:
        cv2.line(blocked, *(tuple(int(v / zoom) for v in p) for p in (a, b)), 255, 3)
    _, marks, stats, _ = cv2.connectedComponentsWithStats(blocked, connectivity=8)
    lettering = np.maximum(stats[:, 2], stats[:, 3]) < LETTERING * PIXELS_PER_METER
    lettering[0] = False
    letters = lettering[marks]
    blocked[letters] = 0
    walls[letters & ~columns(marks, stats, lettering)] = 0

    inside = np.zeros(size, np.uint8)
    for part in getattr(outline, "geoms", [outline]):
        cv2.fillPoly(inside, [np.round(pixels(part.exterior.coords)).astype(np.int32)], 1)
    shell = draw("wall", "window", "door", "elevator", "flat")
    shell[letters] = 0
    segments = sheet.walls()
    directions = wall_directions(np.stack([fit(segments[:, 0]), fit(segments[:, 1])], 1))
    if gaps:
        blocked[close_gaps(blocked, directions, gaps) > 0] = 255
        shell |= blocked
    free = ((blocked == 0) & (inside > 0) & (outdoors(shell, blocked) == 0)).astype(np.uint8)
    labels = cv2.connectedComponents(free, connectivity=4)[1]
    # Before any splitting, which slices narrow halls into what looks like steps.
    stairs = find_stairs(draw("stair"), labels, inside)
    treads = [row for row in rows(sheet, fit) if row.shape.intersection(outline).area > 0.7 * row.shape.area]
    for row in treads:
        cv2.fillPoly(stairs, [np.round(pixels(row.shape.exterior.coords)).astype(np.int32)], 1)
    stairs &= inside
    if doorway:
        labels = split_at_doorways(free, doorway)
    area = np.bincount(labels.ravel()) / PIXELS_PER_METER**2

    return Spaces(labels, area, walls, stairs, treads, inside, lines, origin, directions, fit.off)
