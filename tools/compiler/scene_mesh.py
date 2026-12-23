"""Meshes for the 3D campus (scene.py): shapely polygons in, triangles out.

Everything is in the map plane the app draws in (MapPlane.swift): meters east and north
of the campus origin, with z up from the walking surface.
"""

from __future__ import annotations

import math

import numpy as np
import shapely
from arms import polygons
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient

EARTH_RADIUS = 6_378_137.0
# A wall turning by less than this at a corner is one curved wall, shaded smoothly and with
# its windows evenly spaced along the whole curve.
SMOOTH_DEGREES = 28.0
VERTEX = np.dtype([
    ("position", "<f4", 3),
    ("normal", "i1", 4),
    ("color", "u1", 4),
    ("uv", "<f4", 2),
    # look (index into the scene's looks), building (index, 255 for none), shade, spare
    ("params", "u1", 4),
])
assert VERTEX.itemsize == 32
NO_BUILDING = 255


class MapFrame:
    """Web Mercator about the origin, exactly as MapPlane.swift has it."""

    def __init__(self, origin: dict):
        self.lon0 = origin["longitude"]
        self.scale = EARTH_RADIUS * math.cos(math.radians(origin["latitude"]))
        self.y0 = self._mercator(origin["latitude"])

    @staticmethod
    def _mercator(latitude: float) -> float:
        return math.log(math.tan(math.pi / 4 + math.radians(latitude) / 2))

    def point(self, lonlat) -> tuple[float, float]:
        return (math.radians(lonlat[0] - self.lon0) * self.scale, (self._mercator(lonlat[1]) - self.y0) * self.scale)

    def line(self, coordinates) -> LineString:
        return LineString([self.point(c) for c in coordinates])

    def polygon(self, rings) -> Polygon:
        shape = Polygon([self.point(c) for c in rings[0]], [[self.point(c) for c in ring] for ring in rings[1:]])
        return shape if shape.is_valid else shape.buffer(0)


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, amount: float) -> tuple[int, int, int]:
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


class Mesh:
    """An indexed triangle mesh being built up."""

    def __init__(self):
        self.vertices: list[tuple] = []
        self.indices: list[int] = []

    def vertex(self, position, normal, color, uv=(0.0, 0.0), look=0, building=NO_BUILDING, shade=255, alpha=255) -> int:
        self.vertices.append((
            tuple(position), (*(round(max(-1, min(1, n)) * 127) for n in normal), 0), (*color, alpha), tuple(uv),
            (look, building, shade, 0),
        ))
        return len(self.vertices) - 1

    def flat(self, shape, z, color, **style) -> None:
        """A level polygon seen from above. `z` may be a function of (x, y)."""
        for polygon in polygons(shape):
            if polygon.area < 0.01:
                continue
            seen: dict[tuple, int] = {}
            for triangle in shapely.constrained_delaunay_triangles(polygon).geoms:
                corners = list(orient(triangle).exterior.coords)[:3]
                height = [z(*c[:2]) if callable(z) else z for c in corners]
                normal = (0, 0, 1)
                if callable(z):
                    a, b, c = (np.array([*p[:2], h]) for p, h in zip(corners, height))
                    n = np.cross(b - a, c - a)
                    normal = tuple(n / (np.linalg.norm(n) or 1))
                for (x, y, *_), h in zip(corners, height):
                    key = (x, y, normal)
                    if key not in seen:
                        seen[key] = self.vertex((x, y, h), normal, color, (x, y), **style)
                    self.indices.append(seen[key])

    def walls(self, shape, bottom, top, color, bay=1.0, storey=1.0, base=0.0, inward=False, shade=(255, 255), **style) -> None:
        """Walls around every ring, facing out of the shape (or into it). uv counts window
        bays along the wall, always a whole number of them, and storeys up it from `base`."""
        for polygon in polygons(shape):
            polygon = orient(polygon)
            for ring in (polygon.exterior, *polygon.interiors):
                self._ring(np.array(ring.coords)[:-1, :2], bottom, top, color, bay, storey, base, inward, shade, style)

    def _ring(self, points, bottom, top, color, bay, storey, base, inward, shade, style) -> None:
        keep = np.linalg.norm(points - np.roll(points, 1, axis=0), axis=1) > 0.02
        points = points[keep]
        count = len(points)
        if count < 3:
            return
        steps = np.roll(points, -1, axis=0) - points
        lengths = np.linalg.norm(steps, axis=1)
        normals = np.stack([steps[:, 1], -steps[:, 0]], axis=1) / lengths[:, None]
        if inward:
            normals = -normals
        before = np.roll(normals, 1, axis=0)
        smooth = (normals * before).sum(axis=1) > math.cos(math.radians(SMOOTH_DEGREES))
        # Start at a real corner, so a curved run never wraps around the end of the ring.
        start = next((i for i in range(count) if not smooth[i]), 0)
        order = [(start + i) % count for i in range(count)]
        runs: list[list[int]] = []
        for i in order:
            if runs and smooth[i]:
                runs[-1].append(i)
            else:
                runs.append([i])
        height = (lambda p, limit: limit(*p) if callable(limit) else limit)
        for run in runs:
            total = sum(lengths[i] for i in run)
            bays = max(1, round(total / bay)) if total > bay * 0.6 else 0
            walked = 0.0
            for position, i in enumerate(run):
                j = (i + 1) % count
                u0, u1 = (bays * walked / total, bays * (walked + lengths[i]) / total) if bays else (0.0, 0.0)
                walked += lengths[i]
                n0 = normals[i] + before[i] if position > 0 else normals[i]
                n1 = normals[i] + normals[j] if position < len(run) - 1 else normals[i]
                corners = []
                for p, u, n in ((points[i], u0, n0), (points[j], u1, n1)):
                    n = n / np.linalg.norm(n)
                    for limit, dark in ((bottom, shade[0]), (top, shade[1])):
                        z = height(p, limit)
                        corners.append(self.vertex((p[0], p[1], z), (n[0], n[1], 0), color, (u, (z - base) / storey), shade=dark, **style))
                a, b, c, d = corners  # near-bottom, near-top, far-bottom, far-top
                self.indices += [a, c, d, a, d, b] if not inward else [a, d, c, a, b, d]

    def fade(self, shape, source, reach, z, color, alpha) -> None:
        """A level polygon that fades out over `reach` meters from `source`: a shadow in a corner."""
        for polygon in polygons(shape):
            if polygon.area < 0.01:
                continue
            seen: dict[tuple, int] = {}
            for triangle in shapely.constrained_delaunay_triangles(polygon).geoms:
                for x, y, *_ in list(orient(triangle).exterior.coords)[:3]:
                    if (x, y) not in seen:
                        strength = max(0.0, 1 - source.distance(shapely.Point(x, y)) / reach)
                        seen[x, y] = self.vertex((x, y, z), (0, 0, 1), color, alpha=round(alpha * strength))
                    self.indices.append(seen[x, y])

    def skirt(self, shape, width, z, color, alpha) -> None:
        """A soft dark edge on the ground around a shape: contact shadow without a texture."""
        for polygon in polygons(shape):
            polygon = orient(polygon)
            for ring in (polygon.exterior, *polygon.interiors):
                points = np.array(ring.coords)[:-1, :2]
                keep = np.linalg.norm(points - np.roll(points, 1, axis=0), axis=1) > 0.05
                points = points[keep]
                if len(points) < 3:
                    continue
                steps = np.roll(points, -1, axis=0) - points
                normals = np.stack([steps[:, 1], -steps[:, 0]], axis=1) / np.linalg.norm(steps, axis=1)[:, None]
                joined = normals + np.roll(normals, 1, axis=0)
                scale = np.clip((joined ** 2).sum(axis=1), 0.5, None)
                out = points + joined * (2 * width / scale)[:, None]
                first = len(self.vertices)
                for p, q in zip(points, out):
                    self.vertex((*p, z), (0, 0, 1), color, alpha=alpha)
                    self.vertex((*q, z), (0, 0, 1), color, alpha=0)
                for i in range(len(points)):
                    a, b = first + 2 * i, first + 2 * ((i + 1) % len(points))
                    self.indices += [a, a + 1, b + 1, a, b + 1, b]

    def box(self, center, size, angle, bottom, top, color, top_color=None, **style) -> None:
        c, s = math.cos(angle), math.sin(angle)
        w, d = size[0] / 2, size[1] / 2
        shape = Polygon([(center[0] + x * c - y * s, center[1] + x * s + y * c) for x, y in ((-w, -d), (w, -d), (w, d), (-w, d))])
        self.walls(shape, bottom, top, color, **style)
        self.flat(shape, top, top_color or color, **style)

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        return np.array(self.vertices, dtype=VERTEX), np.array(self.indices, dtype="<u4")
