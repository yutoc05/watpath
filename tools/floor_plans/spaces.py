"""Splits a fitted floor plan into the spaces its walls and doors enclose."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from scipy import ndimage
from sheet import Fit, Sheet
from tidy import PIXELS_PER_METER, wall_directions

PAD = 3  # meters of picture around the building
PICTURE = 1000  # choices are given in pixels of a picture this wide or tall
PLUS = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], np.uint8)
LETTERING = 1.7  # a mark smaller than this that touches nothing is a room number
TREAD = (0.16, 0.46)  # how deep a step is
SMALLEST_FLIGHT = 1.6  # square meters, on a stair layer
SMALLEST_ROW = 2.5  # and where only a row of slots says it's a stair


@dataclass
class Spaces:
    labels: np.ndarray  # which space each pixel is in; 0 is a wall, a door or outdoors
    area: np.ndarray  # of each space, in square meters
    walls: np.ndarray
    stairs: np.ndarray
    inside: np.ndarray  # the building's mapped outline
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


def split(sheet: Sheet, fit: Fit, outline, cuts: list = (), doorway: float | None = None) -> Spaces:
    """`cuts` are lines, in picture pixels, that close a gap the drawing leaves. `doorway` is half
    the width of the widest doorway, on a sheet that draws doors as gaps with no swing."""
    left, bottom, right, top = outline.bounds
    origin = (left - PAD, top + PAD)
    size = (int((top - bottom + 2 * PAD) * PIXELS_PER_METER), int((right - left + 2 * PAD) * PIXELS_PER_METER))
    pixels = lambda points: (np.asarray(points) - origin) * [PIXELS_PER_METER, -PIXELS_PER_METER]
    draw = lambda *kinds: sheet.picture(set(kinds), lambda p: pixels(fit(p)), size)

    walls = draw("wall", "window", "flat")
    blocked = draw("wall", "window", "stair", "elevator", "flat", *(() if doorway else ("door",)))
    zoom = PICTURE / max(size)
    for a, b in cuts:
        cv2.line(blocked, *(tuple(int(v / zoom) for v in p) for p in (a, b)), 255, 3)
    _, marks, stats, _ = cv2.connectedComponentsWithStats(blocked, connectivity=8)
    lettering = np.maximum(stats[:, 2], stats[:, 3]) < LETTERING * PIXELS_PER_METER
    lettering[0] = False
    blocked[lettering[marks]] = 0

    inside = np.zeros(size, np.uint8)
    for part in getattr(outline, "geoms", [outline]):
        cv2.fillPoly(inside, [np.round(pixels(part.exterior.coords)).astype(np.int32)], 1)
    shell = draw("wall", "window", "door", "elevator", "flat")
    shell[blocked == 0] = 0
    free = ((blocked == 0) & (inside > 0) & (outdoors(shell, blocked) == 0)).astype(np.uint8)
    labels = cv2.connectedComponents(free, connectivity=4)[1]
    # Before any splitting, which slices narrow halls into what looks like steps.
    stairs = find_stairs(draw("stair"), labels, inside)
    if doorway:
        labels = split_at_doorways(free, doorway)
    area = np.bincount(labels.ravel()) / PIXELS_PER_METER**2

    segments = sheet.walls()
    on_map = np.stack([fit(segments[:, 0]), fit(segments[:, 1])], 1)
    return Spaces(labels, area, walls, stairs, inside, origin, wall_directions(on_map), fit.off)
