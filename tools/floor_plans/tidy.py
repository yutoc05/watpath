"""Clears a hall's pixels of what isn't its shape.

On a plan, doors swing into halls and out of them, columns stand in the way, and lettering
crosses everything. This fills and cuts all that; walls.py then fits straight walls to the rest.
"""

from __future__ import annotations

import math

import cv2
import numpy as np

PIXELS_PER_METER = 12
DOOR = 2.05  # a pocket off the side of a hall narrower than this is a doorway, even a double one
SLIM = (5.0, 1.15)  # a hall narrower than that still holds a brush this long and wide, which facing doorways don't
NOTCH = 1.3  # what juts into a hall by less than this is an open door or a column
SMALLEST_HALL = 6.0  # square meters


def wall_directions(segments: np.ndarray) -> list[float]:
    """The ways a building's walls run, in degrees from 0 to 90, longest first, at most four."""
    steps = segments[:, 1] - segments[:, 0]
    lengths = np.hypot(steps[:, 0], steps[:, 1])
    angles = np.degrees(np.arctan2(steps[:, 1], steps[:, 0])) % 90
    angles, lengths = angles[lengths > 0.8], lengths[lengths > 0.8]
    total = np.bincount((angles * 2).astype(int) % 180, weights=lengths, minlength=180)
    total = total + np.roll(total, 1) + np.roll(total, -1)
    found: list[float] = []
    for index in np.argsort(-total):
        guess = index / 2 + 0.25
        if total[index] < 0.12 * total.max() or len(found) == 4:
            break
        if all(min(abs(guess - f), 90 - abs(guess - f)) > 7 for f in found):
            off = (angles - guess + 45) % 90 - 45
            near = np.abs(off) < 1.5
            found.append(float((guess + np.average(off[near], weights=lengths[near])) % 90))
    return found


def brush(long: float, wide: float, degrees: float) -> np.ndarray:
    """A rectangle of pixels, sized in meters and turned. Pictures run down, so the angle flips."""
    u, v = long * PIXELS_PER_METER / 2, wide * PIXELS_PER_METER / 2
    side = int(math.ceil(math.hypot(u, v))) * 2 + 1
    c, s = math.cos(-math.radians(degrees)), math.sin(-math.radians(degrees))
    corners = np.array([[-u, -v], [u, -v], [u, v], [-u, v]]) @ np.array([[c, s], [-s, c]]) + side // 2
    return cv2.fillPoly(np.zeros((side, side), np.uint8), [np.round(corners * 16).astype(np.int32)], 1, shift=4)


def pieces(mask: np.ndarray):
    """Each connected piece: where it is, its own pixels there, its area and its length."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        here = (slice(y, y + h), slice(x, x + w))
        own = labels[here] == index
        spots = np.argwhere(own)[:, ::-1].astype(np.float32)
        length = max(cv2.minAreaRect(spots)[1]) if len(spots) > 2 else 1
        yield here, own, area / PIXELS_PER_METER**2, length / PIXELS_PER_METER


def clean(mask: np.ndarray, directions: list[float], inside: np.ndarray) -> np.ndarray:
    """Fills what juts into the halls and cuts off what only a door opens into."""
    pad = 30
    padded = cv2.copyMakeBorder(mask, pad, pad, pad, pad, cv2.BORDER_CONSTANT)
    closed = np.minimum.reduce([cv2.morphologyEx(padded, cv2.MORPH_CLOSE, brush(NOTCH, NOTCH, d)) for d in directions])
    halls = mask.copy()
    for here, own, area, length in pieces(closed[pad:-pad, pad:-pad] & (1 - mask)):
        # Anything longer is a wall between two halls.
        if length < 2.2 and area < 3:
            halls[here][own] = 1
    halls &= inside
    brushes = [brush(DOOR, DOOR, d) for d in directions] + [
        brush(*SLIM, d + turn) for d in directions for turn in (0, 90)
    ]
    kept = np.maximum.reduce([cv2.morphologyEx(halls, cv2.MORPH_OPEN, b) for b in brushes])
    for here, own, area, _ in pieces(kept):
        if area < SMALLEST_HALL:
            kept[here][own] = 0
    return kept
