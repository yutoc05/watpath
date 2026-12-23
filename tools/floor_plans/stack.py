"""Lays a building's other floors over the one already fitted to the map.

A tower's upper floors look nothing like the outline on the ground, but stairwells, shafts and outer
walls run straight up through a building, so each sheet is placed where its walls land on the walls
of the floor below or above it.
"""

from __future__ import annotations

import math

import cv2
import numpy as np
from scipy import fft
from scipy.optimize import minimize
from scipy.spatial import cKDTree
from sheet import FLIP, METERS_PER_POINT, Fit, Sheet, headings, rotation

COARSE = 2.0  # pixels per meter for the first look
SCALES = (1.0, 0.5, 2.0, 0.75, 4 / 3, 2 / 3, 1.5)  # against the fitted sheet's; drawings use round scales
EVERY_SCALE = tuple(np.geomspace(0.45, 2.2, 100))  # for a sheet printed at a scale of its own
GOOD = 0.42  # agreement below this isn't trusted without trying every scale
NEAR = 0.45  # meters: walls this close are the same wall


def wall_points(sheet: Sheet, spacing: float) -> np.ndarray:
    """Points along every wall longer than a door is wide, in page points."""
    segments = sheet.walls()
    steps = segments[:, 1] - segments[:, 0]
    lengths = np.hypot(steps[:, 0], steps[:, 1])
    points = [a + step * np.linspace(0, 1, max(2, int(n / spacing) + 1))[:, None] for a, step, n in zip(segments[:, 0], steps, lengths) if n > spacing]
    return np.concatenate(points) if points else np.zeros((0, 2))


def picture(points: np.ndarray, corner: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    image = np.zeros(size, np.float32)
    cells = np.floor((points - corner) * COARSE).astype(int)
    keep = (cells >= 0).all(1) & (cells[:, 0] < size[1]) & (cells[:, 1] < size[0])
    image[cells[keep, 1], cells[keep, 0]] = 1
    return cv2.GaussianBlur(image, (0, 0), 1.0)


def stack(
    sheet: Sheet, below: np.ndarray, reference: Fit, scale: float | None = None, angle: float | None = None
) -> tuple[Fit, float]:
    """Where `sheet` lies, given `below`: points on the walls of a fitted floor, in map meters.
    Also returns how well the two agree, from 0 to 1. A floor too small to say, like a penthouse,
    can be given its `scale` and `angle`."""
    best = None
    for ratios in ([scale / reference.scale],) if scale else (SCALES, EVERY_SCALE):
        found = place(sheet, below, reference, ratios, angle)
        if found and (best is None or found[1] > best[1]):
            best = found
        if best and best[1] > GOOD:
            break
    if best is None:
        raise ValueError("the sheet is nothing like the floor it should lie on")
    return best


def place(sheet: Sheet, below: np.ndarray, reference: Fit, ratios, angle: float | None) -> tuple[Fit, float] | None:
    span = below.max(0) - below.min(0)
    points = wall_points(sheet, 0.4 / (reference.scale * METERS_PER_POINT))
    if angle is None:
        want = headings(directions(below))
        have = headings([s.points for s in sheet.strokes if s.kind in ("wall", "window", "flat")])
        angles = {round((-w - h + quarter) % 360, 1) for w in want for h in have for quarter in (0, 90, 180, 270)}
    else:
        angles = {angle}
    corner = below.min(0) - 5
    found = []
    for ratio in ratios:
        scale = reference.scale * ratio
        reach = np.hypot(*(np.ptp(points, 0) * scale * METERS_PER_POINT))
        if reach < 0.15 * np.hypot(*span) or reach > 5 * np.hypot(*span):
            continue
        size = tuple(fft.next_fast_len(int((s + reach + 10) * COARSE)) for s in (span[1], span[0]))
        floor = picture(below, corner, size)
        waves = fft.rfft2(floor - floor.mean())
        for turn in angles:
            placed = points @ (FLIP @ rotation(turn) * scale * METERS_PER_POINT).T
            low = placed.min(0)
            own = picture(placed, low, size)
            match = fft.irfft2(waves * np.conj(fft.rfft2(own)), size) / math.sqrt(float((own**2).sum()))
            for _ in range(2):
                row, column = np.unravel_index(match.argmax(), size)
                moved = np.array(
                    [
                        column - size[1] if column > span[0] * COARSE + 20 else column,
                        row - size[0] if row > span[1] * COARSE + 20 else row,
                    ],
                    float,
                )
                found.append((float(match[row, column]), turn, scale, corner + moved / COARSE - low))
                match[max(0, row - 6) : row + 7, max(0, column - 6) : column + 7] = 0
    found.sort(key=lambda f: -f[0])

    tree = cKDTree(below)
    sample = points[:: max(1, len(points) // 6000)]
    middle = sample.mean(0)
    matrix_of = lambda guess: FLIP @ rotation(guess[0]) * guess[1] * METERS_PER_POINT

    def off(guess, cap: float, about: np.ndarray) -> float:
        if abs(guess[1] / about[1] - 1) > 0.02 or abs(guess[0] - about[0]) > 2:
            return 9.0
        placed = (sample - middle) @ matrix_of(guess).T + guess[2:]
        return float(np.minimum(tree.query(placed, distance_upper_bound=cap)[0], cap).mean())

    best = None
    for _, turn, scale, shift in found[:8]:
        guess = start = np.array([turn, scale, *(matrix_of((turn, scale)) @ middle + shift)])
        for cap, steps in ((1.5, (0.6, 0.008 * scale, 0.6, 0.6)), (0.6, (0.2, 0.003 * scale, 0.2, 0.2))):
            options = {"initial_simplex": [guess, *(guess + np.diag(steps))], "maxiter": 260, "xatol": 1e-3, "fatol": 1e-5}
            guess = minimize(off, guess, (cap, start), method="Nelder-Mead", options=options).x
        matrix = matrix_of(guess)
        fitted = Fit(matrix, guess[2:] - matrix @ middle, float(guess[1]), float(guess[0] % 360), off(guess, 0.6, start))
        agreement = agree(fitted(points), below, tree)
        if best is None or agreement > best[1]:
            best = (fitted, agreement)
    return best


def agree(own: np.ndarray, below: np.ndarray, tree: cKDTree) -> float:
    """How much of each floor's walls run along the other's. Both count, or a sheet shrunk to a dot
    on one thick wall would agree perfectly."""
    mine = float((tree.query(own, distance_upper_bound=NEAR)[0] < NEAR).mean())
    theirs = float((cKDTree(own).query(below, distance_upper_bound=NEAR)[0] < NEAR).mean())
    return math.sqrt(mine * theirs)


def directions(points: np.ndarray) -> list[np.ndarray]:
    """Consecutive wall points as short runs, for reading off which way walls go."""
    steps = np.diff(points, axis=0)
    near = np.hypot(steps[:, 0], steps[:, 1]) < 1.0
    return [points[i : i + 2] for i in np.nonzero(near)[0][:: max(1, near.sum() // 20000)]]
