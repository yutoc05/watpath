"""Reads a floor plan's line work and fits it to the building's mapped outline.

The plans are CAD drawings saved as PDFs. Most keep their layers, so a wall, a door and a flight
of stairs can be told apart by name; a few were flattened and are just lines. None says where on
Earth it is, so each is turned, scaled and moved until its outer walls run along the outline.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from scipy import fft
from scipy.optimize import minimize
from scipy.spatial import cKDTree
from shapely import get_coordinates, segmentize

METERS_PER_POINT = 0.0254 / 72  # on a sheet at 1:1; times the drawing's scale
FLIP = np.array([[1, 0], [0, -1]])  # pages run down, the map runs up
# Layers with nothing to walk between: site plans, title blocks, lettering, areas.
IGNORED = re.compile(
    r"SITE|KEY|MAINBUILD|HATCH|SIDEWALK|STEPS|RETAIN|DRIVE|ROAD|RAIL|FENCE|BRIDGEDECK|WATER|TITLE|BOA?RDER"
    r"|SCALE|ROOM|TXT|TEXT|SYMBOL|GROS|^X-|AREA|SPACE|TAG|^0$"
)
KINDS = (
    ("stair", re.compile(r"STAIR|STRS\d*$")),
    ("elevator", re.compile("ELEV")),
    ("door", re.compile("DOOR|A-DR|A-WD")),
    ("window", re.compile("WINDOW|GLAZ|A-GL|CURTAIN|MULLION")),
    ("wall", re.compile("WALL|SOLID|A-WL|COLUMN|COL|MASON|CONC|STUD|GYP|JAMB")),
)
COARSE_SCALE = 384  # what the silhouette is drawn at before any scale is tried


@dataclass
class Stroke:
    kind: str  # one of KINDS, "other", or "flat" on a sheet with no layers
    filled: bool
    points: list[tuple[float, float]]


@dataclass
class Fit:
    """Where a sheet lies: `matrix @ page point + shift`, in map meters."""

    matrix: np.ndarray
    shift: np.ndarray
    scale: float
    angle: float  # degrees
    off: float  # mean distance between the plan's outer walls and the outline, in meters

    def __call__(self, points) -> np.ndarray:
        return np.asarray(points) @ self.matrix.T + self.shift


def layer_kind(layer: str) -> str | None:
    # An attached drawing's layers are named "drawing|layer": the building next door, for context.
    if "|" in layer:
        return None
    name = layer.upper()
    if IGNORED.search(name):
        return None
    return next((kind for kind, pattern in KINDS if pattern.search(name)), "other")


def flatten(item: tuple, turn) -> list[tuple[float, float]]:
    """One drawing command as a run of points."""
    at = lambda point: tuple(pymupdf.Point(point) * turn)
    command = item[0]
    if command == "l":
        return [at(item[1]), at(item[2])]
    if command == "c":
        a, b, c, d = (np.array(at(p)) for p in item[1:5])
        t = np.linspace(0, 1, 7)[:, None]
        return [tuple(p) for p in (1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t**2 * c + t**3 * d]
    shape = item[1]
    if command == "re":
        return [at(p) for p in (shape.tl, shape.tr, shape.br, shape.bl, shape.tl)]
    return [at(p) for p in (shape.ul, shape.ur, shape.lr, shape.ll, shape.ul)]


class Sheet:
    def __init__(self, path: Path, crop: list[float] | None = None):
        """`crop` is the part of the page to read, as shares of its width and height: left, top,
        right, bottom. It leaves out a site map that would pass for a building."""
        page = pymupdf.open(path)[0]
        turn, paper = page.rotation_matrix, page.mediabox
        self.size = (page.rect.width, page.rect.height)
        self.strokes: list[Stroke] = []
        for drawing in page.get_drawings():
            layer, frame, filled = drawing.get("layer") or "", drawing["rect"], "f" in drawing["type"]
            kind = layer_kind(layer) if layer else "flat"
            if kind is None:
                continue
            # Page borders: nothing in a building is nearly as big as the paper.
            if kind == "flat" and (frame.width > 0.75 * paper.width or frame.height > 0.75 * paper.height):
                continue
            if (
                not filled
                and len(drawing["items"]) <= 8
                and frame.width * frame.height > 0.22 * paper.width * paper.height
            ):
                continue
            runs = [flatten(item, turn) for item in drawing["items"]]
            if filled:
                self.strokes.append(Stroke(kind, True, [p for run in runs for p in run]))
                continue
            wall = re.search("WALL|SOLID", layer.upper())
            for run in runs:
                if wall or len(run) > 2 or math.dist(*run) <= 0.33 * max(self.size):
                    self.strokes.append(Stroke(kind, False, run))
        if crop:
            low, high = np.array(crop[:2]) * self.size, np.array(crop[2:]) * self.size
            inside = lambda points: bool((np.array(points) >= low).all() and (np.array(points) <= high).all())
            self.strokes = [s for s in self.strokes if inside(s.points)]

    def picture(self, kinds: set[str], place, size: tuple[int, int]) -> np.ndarray:
        """The strokes of these kinds as pixels. `place` takes page points to pixels."""
        image = np.zeros(size, np.uint8)
        for stroke in self.strokes:
            if stroke.kind not in kinds:
                continue
            points = np.round(place(np.array(stroke.points, float)) * 16).astype(np.int32)
            if stroke.filled and len(points) > 2:
                cv2.fillPoly(image, [points], 255, shift=4)
            cv2.polylines(image, [points], False, 255, 1, shift=4)
        return image

    def walls(self) -> np.ndarray:
        """Every wall's straight segments, as page points: (count, 2, 2)."""
        runs = [np.array(s.points) for s in self.strokes if s.kind in ("wall", "flat") and len(s.points) > 1]
        return np.concatenate([np.stack([r[:-1], r[1:]], 1) for r in runs]) if runs else np.zeros((0, 2, 2))

    def silhouette(self, pixels_per_meter: float) -> np.ndarray:
        """The building's filled outline as drawn, at COARSE_SCALE."""
        scale = COARSE_SCALE * METERS_PER_POINT * pixels_per_meter
        size = int(self.size[1] * scale) + 4, int(self.size[0] * scale) + 4
        walls = self.picture({"wall", "window", "door", "flat"}, lambda p: p * scale, size)
        reach = int(pixels_per_meter * 1.6) * 2 + 1
        shut = cv2.morphologyEx(walls, cv2.MORPH_CLOSE, np.ones((reach, reach), np.uint8))
        count, labels, stats, _ = cv2.connectedComponentsWithStats(shut)
        if count < 2:
            raise ValueError("nothing on the sheet looks like a building")
        biggest = (labels == 1 + np.argmax(stats[1:, 4])).astype(np.uint8)
        contours, _ = cv2.findContours(biggest, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        return cv2.drawContours(np.zeros_like(biggest), contours, -1, 1, -1)


def headings(runs: list) -> list[float]:
    """The one or two directions, modulo 90 degrees, that most of a drawing's length runs in."""
    length = np.zeros(180)
    for run in runs:
        steps = np.diff(np.asarray(run, float), axis=0)
        angles = (np.degrees(np.arctan2(steps[:, 1], steps[:, 0])) % 90 * 2).round().astype(int) % 180
        np.add.at(length, angles, np.hypot(steps[:, 0], steps[:, 1]))
    length = sum(np.roll(length, k) for k in (-1, 0, 1))
    first, rest = int(length.argmax()), length.copy()
    for k in range(-16, 17):
        rest[(first + k) % 180] = 0
    return [first / 2] + ([int(rest.argmax()) / 2] if rest.max() > 0.3 * length.max() else [])


def rotation(degrees: float) -> np.ndarray:
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.array([[c, -s], [s, c]])


def coarse_fits(sheet: Sheet, target, scales: list[float], angles: list[float], base: np.ndarray) -> list[tuple]:
    """(overlap, angle, scale, matrix, shift) for every way of laying the filled outline over
    the mapped one, best first. Each correlation tries every position at once."""
    pad = 30
    left, _, _, top = target.bounds
    mapped = fill(target, 1, pad)
    ys, xs = np.nonzero(base)
    crop = base[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    corner = np.array([xs.min(), ys.min()]) / (COARSE_SCALE * METERS_PER_POINT * 2)
    found = []
    for scale in scales:
        zoom = scale / COARSE_SCALE / 2
        w, h = crop.shape[1] * zoom, crop.shape[0] * zoom
        n = int(math.hypot(w, h)) + 6
        if n > 4 * max(mapped.shape):
            continue
        size = tuple(fft.next_fast_len(int(side + n)) for side in mapped.shape)
        mapped_waves = fft.rfft2(mapped.astype(np.float32), size)
        for angle in angles:
            turn = rotation(angle)
            offset = n / 2 - turn @ np.array([w / 2, h / 2])
            turned = cv2.warpAffine(crop, np.column_stack([turn * zoom, offset]), (n, n), flags=cv2.INTER_AREA)
            overlaps = fft.irfft2(mapped_waves * np.conj(fft.rfft2(turned.astype(np.float32), size)), size)
            row, column = np.unravel_index(overlaps.argmax(), size)
            overlap = float(overlaps[row, column])
            moved = np.array(
                [
                    column - size[1] if column > mapped.shape[1] else column,
                    row - size[0] if row > mapped.shape[0] else row,
                ],
                float,
            )
            matrix = FLIP @ turn * scale * METERS_PER_POINT
            shift = FLIP @ (offset + moved) + [left - pad, top + pad] - matrix @ corner
            union = float(mapped.sum()) + float(turned.sum()) - overlap
            found.append((overlap / union, angle, scale, matrix, shift))
    return sorted(found, key=lambda f: -f[0])


def fill(shape, pixels_per_meter: float, pad: float) -> np.ndarray:
    left, bottom, right, top = shape.bounds
    size = int((top - bottom + 2 * pad) * pixels_per_meter), int((right - left + 2 * pad) * pixels_per_meter)
    image = np.zeros(size, np.uint8)
    for part in getattr(shape, "geoms", [shape]):
        pixels = (np.array(part.exterior.coords) - [left - pad, top + pad]) * [pixels_per_meter, -pixels_per_meter]
        cv2.fillPoly(image, [np.round(pixels).astype(np.int32)], 1)
    return image


def fit(sheet: Sheet, target, scale: float | None = None, angle: float | None = None) -> Fit:
    """Lays a sheet over `target`, the outline of everything drawn on it, in map meters.

    First by overlap, over the directions both have walls in; then by how closely the outer walls
    and the outline follow each other. A building's floors must agree, so once a few have been
    fitted, the `scale` and `angle` they share can be given to the rest.
    """
    rings = [np.array(g.exterior.coords) for g in getattr(target, "geoms", [target])]
    if angle is None:
        want = headings([ring * [1, -1] for ring in rings])
        have = headings([s.points for s in sheet.strokes if s.kind in ("wall", "window", "flat")])
        angles = sorted({(w - h + quarter) % 360 for w in want for h in have for quarter in (0, 90, 180, 270)})
    else:
        angles = [angle]
    scales = [scale] if scale else list(np.geomspace(170, 800, 32))
    base = sheet.silhouette(2)

    rim = max(cv2.findContours(base, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=len)[:, 0][::2]
    rim = rim / (COARSE_SCALE * METERS_PER_POINT * 2)
    outline = get_coordinates(segmentize(target.boundary, 1.0))
    outline_tree, rim_tree, middle = cKDTree(outline), cKDTree(rim), rim.mean(0)

    def place(guess) -> tuple[np.ndarray, np.ndarray]:
        matrix = FLIP @ rotation(math.degrees(guess[0])) * guess[1] * METERS_PER_POINT
        return matrix, np.array(guess[2:]) - matrix @ middle

    def distance(guess) -> float:
        if scale and abs(guess[1] / scale - 1) > 0.012:
            return 9.0
        if angle is not None and abs(math.degrees(guess[0]) - angle) > 2:
            return 9.0
        matrix, shift = place(guess)
        to_rim = rim_tree.query(np.linalg.solve(matrix, (outline - shift).T).T)[0] * guess[1] * METERS_PER_POINT
        to_outline = outline_tree.query(rim @ matrix.T + shift)[0]
        # Capped, so that a wing one of them lacks doesn't drag the rest out of place.
        return float(np.minimum(to_rim, 4).mean() + np.minimum(to_outline, 4).mean()) / 2

    best = None
    for _, turned, scaled, matrix, shift in coarse_fits(sheet, target, scales, angles, base)[:6]:
        start = np.array([math.radians(turned), scaled, *(matrix @ middle + shift)])
        steps = np.diag([0.02, scaled * (0.008 if scale else 0.04), 3, 3])
        options = {"initial_simplex": [start, *(start + steps)], "maxiter": 350, "xatol": 1e-3, "fatol": 1e-4}
        result = minimize(distance, start, method="Nelder-Mead", options=options)
        if best is None or result.fun < best.fun:
            best = result
    matrix, shift = place(best.x)
    return Fit(matrix, shift, float(best.x[1]), math.degrees(best.x[0]), float(best.fun))
