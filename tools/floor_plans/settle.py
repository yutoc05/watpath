"""Lines a floor up with the one below it, a piece at a time.

stack.py finds where a sheet lies to within a meter or so. Plans of one building can still be drawn
a few percent bigger than each other, or turned a little, and a stair has to come out where it went
in. So a floor first slides, whole, to where it matches best: rooms repeat, and one can be fitted a
room along from where it belongs. Then each piece of it is matched with the walls around the same
place below, and the one turn, growth and shift that most pieces agree on puts it right.
"""

from __future__ import annotations

import math
from dataclasses import replace

import cv2
import numpy as np
from sheet import Fit, Sheet

FINE = 10.0  # pixels per meter
PIECE, EVERY = 18.0, 6.0  # meters: how big the pieces are, and how far apart
REACH = 2.0  # meters a piece may move at a time: less than a room is wide, or it could match the next one
SLIDE = 5.0  # meters the whole floor may
ALIKE, CLEARLY = 0.35, 0.08  # how well a piece must match, and how much better than anywhere else
TOGETHER = 0.35  # meters: pieces that move this alike move as one
FEWEST = 6  # pieces, to go by
MOST_GROWN = 0.07  # past this the pieces have matched something else


class Ground:
    """The square of map a building's floors are compared on, as rows of pixels going north."""

    def __init__(self, building):
        self.building = building.buffer(2)
        pad = PIECE / 2 + REACH + 1
        left, low, right, top = self.building.bounds
        self.corner = np.array([left - pad, low - pad])
        self.size = (int((top - low + 2 * pad) * FINE), int((right - left + 2 * pad) * FINE))
        self.inside = np.zeros(self.size, np.uint8)
        for part in getattr(self.building, "geoms", [self.building]):
            cv2.fillPoly(self.inside, [np.round((np.array(part.exterior.coords)[:, :2] - self.corner) * FINE).astype(np.int32)], 1)

    def walls(self, sheet: Sheet, fitted: Fit) -> np.ndarray:
        """The building's own walls and windows, where a sheet has them, as soft marks. A sheet can
        draw the buildings next door a little out of place."""
        drawn = sheet.picture({"wall", "window", "flat"}, lambda points: (fitted(points) - self.corner) * FINE, self.size) * self.inside
        return cv2.GaussianBlur((drawn > 0).astype(np.float32), (0, 0), 0.2 * FINE)

    def slid(self, own: np.ndarray, below: np.ndarray) -> np.ndarray:
        """How far a whole floor should move to match the one below best, in meters."""
        reach = int(SLIDE * FINE)
        match = cv2.matchTemplate(cv2.copyMakeBorder(below, reach, reach, reach, reach, cv2.BORDER_CONSTANT), own, cv2.TM_CCORR_NORMED)
        x, y = cv2.minMaxLoc(match)[3]
        return np.array([x - reach, y - reach]) / FINE

    def pieces(self, own: np.ndarray, below: np.ndarray) -> np.ndarray:
        """Where each piece of a floor is, and how far it should move to lie on the floor below."""
        half, reach, step = int(PIECE / 2 * FINE), int(REACH * FINE), int(EVERY * FINE)
        found = []
        for row in range(half + reach, self.size[0] - half - reach, step):
            for column in range(half + reach, self.size[1] - half - reach, step):
                middle = self.corner + np.array([column, row]) / FINE
                piece = own[row - half : row + half, column - half : column + half]
                if (piece > 0.3).mean() < 0.05:
                    continue
                around = below[row - half - reach : row + half + reach, column - half - reach : column + half + reach]
                match = cv2.matchTemplate(around, piece, cv2.TM_CCOEFF_NORMED)
                _, best, _, (x, y) = cv2.minMaxLoc(match)
                cv2.circle(match, (x, y), int(1.2 * FINE), -1, -1)
                if best > ALIKE and best - match.max() > CLEARLY:
                    found.append((*middle, (x - reach) / FINE, (y - reach) / FINE))
        return np.array(found).reshape(-1, 4)


def settle(sheet: Sheet, fitted: Fit, below: np.ndarray, ground: Ground) -> tuple[Fit, np.ndarray]:
    """The fit put right by laying the floor over the one `below` a piece at a time, and its walls
    there. Pieces that move together say how the whole should turn, grow and move. A floor stays
    where it is if too few of them do, or if that wouldn't put more of its walls on those below."""
    own = ground.walls(sheet, fitted)

    def tried(better: Fit, gain: float) -> bool:
        nonlocal fitted, own
        walls = ground.walls(sheet, better)
        if alike(walls, below) < alike(own, below) + gain:
            return False
        fitted, own = better, walls
        return True

    tried(replace(fitted, shift=fitted.shift + ground.slid(own, below)), 0.01)
    for _ in range(3):  # each time from nearer
        change = together(ground.pieces(own, below))
        if change is None:
            break
        grown, shift = change
        turn = np.array([[grown.real, -grown.imag], [grown.imag, grown.real]])
        angle = (fitted.angle - math.degrees(np.angle(grown))) % 360
        if not tried(replace(fitted, matrix=turn @ fitted.matrix, shift=turn @ fitted.shift + shift, scale=fitted.scale * abs(grown), angle=angle), -0.005):
            break
    return fitted, own


def alike(own: np.ndarray, below: np.ndarray) -> float:
    """How much of two floors' walls are in the same places, from 0 to 1."""
    return float((own * below).sum() / math.sqrt(float((own**2).sum()) * float((below**2).sum()) or 1))


def together(moves: np.ndarray) -> tuple[complex, np.ndarray] | None:
    """The one turn, growth and shift most pieces agree on."""
    if len(moves) < FEWEST:
        return None
    at = moves[:, 0] + 1j * moves[:, 1]
    to = at + moves[:, 2] + 1j * moves[:, 3]
    middle = at.mean()
    solve = lambda some: np.linalg.lstsq(np.stack([at[some] - middle, np.ones(len(at[some]))], 1), to[some] - middle, rcond=None)[0]
    apart = lambda change: np.abs((at - middle) * change[0] + change[1] - (to - middle))
    best = np.zeros(len(at), bool)
    for i in range(len(at)):
        for j in range(i):
            if abs(at[i] - at[j]) > PIECE:
                agreed = apart(solve([i, j])) < TOGETHER
                if agreed.sum() > best.sum():
                    best = agreed
    if best.sum() < max(FEWEST, 0.6 * len(at)):
        return None
    grown, shift = solve(best)
    whole = middle + shift - grown * middle
    return (complex(grown), np.array([whole.real, whole.imag])) if abs(grown - 1) < MOST_GROWN else None
