"""Meshes for the 3D campus (scene.py): shapely polygons in, triangles out.

Everything is in the map plane the app draws in (MapPlane.swift): meters east and north
of the campus origin, with z up from the walking surface.
"""

from __future__ import annotations

import math

import numpy as np
import shapely
from arms import polygons
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.polygon import orient

# From linear sRGB to OKLab, by way of what the eye's cones see.
OKLAB_CONES = np.array([[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566], [0.0883024619, 0.2817188376, 0.6299787005]])
OKLAB = np.array([[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099], [0.0259040371, 0.7827717662, -0.8086757660]])

EARTH_RADIUS = 6_378_137.0
# A wall turning by less than this at a corner is one curved wall, shaded smoothly and with
# its windows evenly spaced along the whole curve.
SMOOTH_DEGREES = 28.0
VERTEX = np.dtype([
    ("position", "<f4", 3),
    ("normal", "i1", 4),
    ("color", "u1", 4),
    ("uv", "<f4", 2),
    # look (index into the scene's looks), building (index, 255 for none), shade, kind
    ("params", "u1", 4),
])
assert VERTEX.itemsize == 32
NO_BUILDING = 255
# What a vertex inside belongs to, where the shader treats it differently.
FACADE = 1  # the closed storeys below the floor shown
STEP = 2    # a step of a stair, with its height in uv
COVER = 3   # invisible, and hides what's under it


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

    def lonlat(self, point) -> list[float]:
        latitude = math.degrees(2 * math.atan(math.exp(point[1] / self.scale + self.y0)) - math.pi / 2)
        return [round(self.lon0 + math.degrees(point[0] / self.scale), 7), round(latitude, 7)]

    def line(self, coordinates) -> LineString:
        return LineString([self.point(c) for c in coordinates])

    def polygon(self, rings) -> Polygon:
        shape = Polygon([self.point(c) for c in rings[0]], [[self.point(c) for c in ring] for ring in rings[1:]])
        return shape if shape.is_valid else shape.buffer(0)


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))


def toned(color: str, vibrancy: float) -> str:
    """The same hue and lightness with only a share of the vibrancy, as OKLab measures it."""
    channels = np.array(rgb(color)) / 255
    light = np.where(channels <= 0.04045, channels / 12.92, ((channels + 0.055) / 1.055) ** 2.4)
    lab = OKLAB @ np.cbrt(OKLAB_CONES @ light) * (1, vibrancy, vibrancy)
    light = np.clip(np.linalg.inv(OKLAB_CONES) @ (np.linalg.inv(OKLAB) @ lab) ** 3, 0, 1)
    channels = np.where(light <= 0.0031308, light * 12.92, 1.055 * light ** (1 / 2.4) - 0.055)
    return "#" + "".join(f"{round(c * 255):02X}" for c in channels)


def mix(a, b, amount: float) -> tuple[int, int, int]:
    return tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


def showing(a: np.ndarray, b: np.ndarray, hidden) -> list[tuple[float, float]]:
    """The stretches of a wall outside `hidden`, as shares of the way along it. Hidden bits too
    short to matter, as where another wall only meets this one's corner, are left in."""
    length = float(np.linalg.norm(b - a))
    if hidden is None or hidden.is_empty:
        return [(0.0, 1.0)]
    wall = LineString([a, b])
    inside = wall.intersection(hidden)
    spans, start = [], 0.0
    for piece in sorted((sorted(wall.project(Point(p)) for p in (g.coords[0], g.coords[-1])) for g in getattr(inside, "geoms", [inside]) if g.geom_type == "LineString" and not g.is_empty)):
        if piece[1] - piece[0] < 0.1:
            continue
        if piece[0] - start > 0.003:
            spans.append((start / length, piece[0] / length))
        start = max(start, piece[1])
    if length - start > 0.003:
        spans.append((start / length, 1.0))
    return spans


class Mesh:
    """An indexed triangle mesh being built up."""

    def __init__(self):
        self.vertices: list[tuple] = []
        self.indices: list[int] = []

    def vertex(self, position, normal, color, uv=(0.0, 0.0), look=0, building=NO_BUILDING, shade=255, alpha=255, kind=0) -> int:
        self.vertices.append((
            tuple(position), (*(round(max(-1, min(1, n)) * 127) for n in normal), 0), (*color, alpha), tuple(uv),
            (look, building, shade, kind),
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

    def walls(self, shape, bottom, top, color, bay=1.0, storey=1.0, base=0.0, inward=False, shade=(255, 255), hidden=None, facing=None, **style) -> None:
        """Walls around every ring, facing out of the shape (or into it), but not where they're
        inside `hidden`. uv counts window bays along the wall, always a whole number of them,
        and storeys up it from `base`. `facing` can dress a wall by its normal, with a color, bay,
        storey and look of its own."""
        for polygon in polygons(shape):
            polygon = orient(polygon)
            for ring in (polygon.exterior, *polygon.interiors):
                self._ring(np.array(ring.coords)[:-1, :2], bottom, top, color, bay, storey, base, inward, shade, hidden, facing, style)

    def _ring(self, points, bottom, top, color, bay, storey, base, inward, shade, hidden, facing, style) -> None:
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
        style = dict(style)  # The caller's other rings start from the same look.
        plain = (color, bay, storey, style.get("look", 0))
        for run in runs:
            total = sum(lengths[i] for i in run)
            color, bay, storey, style["look"] = (facing and facing(normals[run[0]])) or plain
            bays = max(1, round(total / bay)) if total > bay * 0.6 else 0
            walked = 0.0
            for position, i in enumerate(run):
                j = (i + 1) % count
                u0, u1 = (bays * walked / total, bays * (walked + lengths[i]) / total) if bays else (0.0, 0.0)
                walked += lengths[i]
                n0 = normals[i] + before[i] if position > 0 else normals[i]
                n1 = normals[i] + normals[j] if position < len(run) - 1 else normals[i]
                if all(height(p, top) - height(p, bottom) < 0.001 for p in (points[i], points[j])):
                    continue
                for near, far in showing(points[i], points[j], hidden):
                    corners = []
                    for t in (near, far):
                        p, n = points[i] * (1 - t) + points[j] * t, n0 * (1 - t) + n1 * t
                        n = n / np.linalg.norm(n)
                        for limit, dark in ((bottom, shade[0]), (top, shade[1])):
                            z = height(p, limit)
                            corners.append(self.vertex((p[0], p[1], z), (n[0], n[1], 0), color, (u0 * (1 - t) + u1 * t, (z - base) / storey), shade=dark, **style))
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

    def lean(self, lower, upper, bottom, top, color, bay=1.0, storey=1.0, **style) -> None:
        """Walls that lean in from one outline to another with as many corners."""
        below, above = (np.array(orient(p).exterior.coords)[:-1, :2] for p in (lower, upper))
        for i in range(len(below)):
            j = (i + 1) % len(below)
            a, b, c, d = (np.array([*p, z]) for p, z in ((below[i], bottom), (below[j], bottom), (above[j], top), (above[i], top)))
            normal = np.cross(b - a, d - a)
            length = np.linalg.norm(normal)
            if length < 1e-6:
                continue
            width, up = np.linalg.norm(b - a), length / np.linalg.norm(b - a)
            indent = np.linalg.norm(c - d) / width
            corners = [self.vertex(p, normal / length, color, (u * width / bay, v * up / storey), **style)
                       for p, u, v in ((a, -0.5, 0), (b, 0.5, 0), (c, indent / 2, 1), (d, -indent / 2, 1))]
            self.indices += [corners[0], corners[1], corners[2], corners[0], corners[2], corners[3]]

    def tube(self, points, radius, color, sides=10, **style) -> None:
        """A round pipe through the points, with a cap on each end."""
        points = np.array(points, dtype=float)
        steps = np.diff(points, axis=0)
        steps /= np.linalg.norm(steps, axis=1)[:, None]
        rings = []
        side = None
        for i, point in enumerate(points):
            heading = steps[max(0, i - 1)] + steps[min(i, len(steps) - 1)]
            heading /= np.linalg.norm(heading)
            if side is None:
                side = np.cross(heading, (0, 0, 1) if abs(heading[2]) < 0.9 else (1, 0, 0))
            side = side - heading * np.dot(side, heading)
            side /= np.linalg.norm(side)
            other = np.cross(heading, side)
            # Around a bend the pipe is cut on a slant, so it needs to be wider there.
            wide = 1 / max(0.5, float(np.dot(heading, steps[min(i, len(steps) - 1)])))
            around = [math.tau * k / sides for k in range(sides)]
            normals = [side * math.cos(a) + other * math.sin(a) for a in around]
            rings.append([self.vertex(point + n * radius * wide, n, color, **style) for n in normals])
        for near, far in zip(rings, rings[1:]):
            for k in range(sides):
                a, b, c, d = near[k], near[(k + 1) % sides], far[(k + 1) % sides], far[k]
                self.indices += [a, b, c, a, c, d]
        for ring, normal, order in ((rings[0], -steps[0], -1), (rings[-1], steps[-1], 1)):
            cap = [self.vertex(self.vertices[i][0], normal, color, **style) for i in ring][::order]
            for k in range(1, sides - 1):
                self.indices += [cap[0], cap[k], cap[k + 1]]

    def buttress(self, foot, along, out, bottom, top, color, width=1.3, reach=(1.7, 3.3), **style) -> None:
        """An upright rib that leans out as it rises, like those around MC."""
        side = np.append(along * width / 2, 0)
        profile = [(-0.4, bottom), (reach[0], bottom), (reach[1], top), (-0.4, top)]
        left, right = ([np.array([*(foot + out * d), z]) + s for d, z in profile] for s in (-side, side))
        middle = sum(left + right) / 8
        for face in ([left[1], right[1], right[2], left[2]], left, right):
            normal = np.cross(face[1] - face[0], face[2] - face[0])
            if np.dot(normal, face[0] - middle) < 0:
                face, normal = face[::-1], -normal
            ids = [self.vertex(p, normal / np.linalg.norm(normal), color, **style) for p in face]
            self.indices += [ids[0], ids[1], ids[2], ids[0], ids[2], ids[3]]

    def box(self, center, size, angle, bottom, top, color, top_color=None, **style) -> None:
        c, s = math.cos(angle), math.sin(angle)
        w, d = size[0] / 2, size[1] / 2
        shape = Polygon([(center[0] + x * c - y * s, center[1] + x * s + y * c) for x, y in ((-w, -d), (w, -d), (w, d), (-w, d))])
        self.walls(shape, bottom, top, color, **style)
        self.flat(shape, top, top_color or color, **style)

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        return np.array(self.vertices, dtype=VERTEX), np.array(self.indices, dtype="<u4")
