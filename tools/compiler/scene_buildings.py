"""The outside of every building: OSM's 3D parts, dressed in the looks from looks.json."""

from __future__ import annotations

import math
import random

import numpy as np
from arms import polygons
from scene_mesh import MapFrame, Mesh, mix, rgb
from shapely.affinity import rotate
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

PARAPET_WIDTH = 0.5
PARAPET_HEIGHT = 0.7
# Roofs take a little of their walls' color, so buildings can be told apart from straight above.
ROOF_TINT = 0.3
# Slivers between parts that don't quite meet aren't worth a wall.
MIN_AREA = 3.0
VAULT_STRIPS = 14
BRIDGE_WIDTH = 4.2
BRIDGE_STOREY = 3.4
COLUMN_SPACING = 17.0
WHITE = (255, 255, 255)


def massing(properties: dict, storey: float, fallback_levels: int) -> tuple[float, float]:
    """Bottom and top in meters, from a height in meters, or levels, or a fallback."""
    top = properties.get("height") or (properties.get("levels") or fallback_levels) * storey
    bottom = properties.get("minHeight") or (properties.get("minLevel") or 0) * storey
    return (bottom, top) if top > bottom else (0.0, top)


def add_roof(mesh: Mesh, shape: Polygon, top: float, wall, roof, style: dict) -> None:
    """A flat roof behind a parapet."""
    inner = shape.buffer(-PARAPET_WIDTH, join_style="mitre")
    if inner.is_empty:
        mesh.flat(shape, top, roof, **style)
        return
    cap = mix(wall, WHITE, 0.35)
    mesh.flat(shape.difference(inner), top + PARAPET_HEIGHT, cap, **style)
    mesh.walls(shape, top, top + PARAPET_HEIGHT, cap, **style)
    mesh.walls(inner, top, top + PARAPET_HEIGHT, mix(wall, roof, 0.4), inward=True, **style)
    mesh.flat(inner, top, roof, **style)


def add_roof_units(mesh: Mesh, shape: Polygon, top: float, roof, seed: str, style: dict) -> None:
    """Air handlers and hatches. Decoration only, but a bare roof reads as unfinished."""
    room = shape.buffer(-4.0)
    if room.is_empty or shape.area < 350:
        return
    rng = random.Random(seed)
    longest = max(zip(shape.exterior.coords, shape.exterior.coords[1:]), key=lambda e: math.dist(*e))
    angle = math.atan2(longest[1][1] - longest[0][1], longest[1][0] - longest[0][0])
    x0, y0, x1, y1 = room.bounds
    placed: list = []
    for _ in range(60):
        if len(placed) >= min(7, int(shape.area / 450) + 1):
            break
        x, y = rng.uniform(x0, x1), rng.uniform(y0, y1)
        size = rng.choice(((5.5, 3.2), (3.2, 3.2), (7.0, 2.6), (2.4, 2.4)))
        spot = rotate(box(x - size[0] / 2, y - size[1] / 2, x + size[0] / 2, y + size[1] / 2), math.degrees(angle))
        if room.contains(spot) and all(spot.distance(p) > 2.5 for p in placed):
            placed.append(spot)
            mesh.box((x, y), size, angle, top, top + rng.uniform(1.3, 2.4), mix(roof, (90, 95, 105), 0.25), mix(roof, WHITE, 0.45), **style)


def add_vault(mesh: Mesh, shape: Polygon, bottom: float, spring: float, rise: float, color, look: dict, style: dict) -> None:
    """A barrel vault along the shape's long side: DC's glass roofs."""
    frame = shape.minimum_rotated_rectangle.exterior.coords
    edges = sorted(((math.dist(a, b), a, b) for a, b in zip(frame, frame[1:])), key=lambda e: -e[0])
    length, a, b = edges[0]
    along = np.array([(b[0] - a[0]) / length, (b[1] - a[1]) / length])
    across = np.array([-along[1], along[0]])
    offsets = [float(np.dot(p[:2], across)) for p in shape.exterior.coords]
    low, width = min(offsets), max(offsets) - min(offsets)
    height = lambda x, y: spring + rise * math.sqrt(max(0.0, 1 - ((float(np.dot((x, y), across)) - low) / width * 2 - 1) ** 2))
    middle = np.dot(shape.centroid.coords[0], along)
    # Even in angle, not width, so the curve is as smooth at the eaves as at the top.
    cuts = [low + width * (1 - math.cos(math.pi * i / VAULT_STRIPS)) / 2 for i in range(VAULT_STRIPS + 1)]
    corner = lambda s, t: tuple(across * s + along * t)
    pieces = []
    for s0, s1 in zip(cuts, cuts[1:]):
        strip = Polygon([corner(s0, middle - 500), corner(s1, middle - 500), corner(s1, middle + 500), corner(s0, middle + 500)])
        pieces += polygons(shape.intersection(strip))
    first = len(mesh.vertices)
    for piece in pieces:
        mesh.flat(piece, height, color, **style)
    # Glazing bars run along and across the vault, so uv follows it rather than the ground.
    for i in range(first, len(mesh.vertices)):
        position, normal, rgba, _, params = mesh.vertices[i]
        s = (float(np.dot(position[:2], across)) - low) / width
        mesh.vertices[i] = (position, normal, rgba, (float(np.dot(position[:2], along)) / look["bay"], math.acos(max(-1, min(1, 1 - 2 * s))) * 4), params)
    # The walls below follow the curve, so they need a corner wherever a strip meets the edge.
    ring = shape.exterior
    corners = [Point(c) for piece in pieces for c in piece.exterior.coords]
    around = sorted({round(ring.project(c), 2) for c in corners if ring.distance(c) < 0.01})
    wall = Polygon([ring.interpolate(d) for d in around])
    mesh.walls(wall, bottom, height, color, bay=look["bay"], storey=look["storey"], **style)


def add_building(mesh: Mesh, code: str, index: int, outline, parts: list[dict], levels: int, looks: dict, look_index: dict[str, int], frame: MapFrame) -> float:
    """Adds one building's outside and returns how tall it is."""
    dress = looks["buildings"].get(code, {})
    main = dress.get("look", "brick")
    storey = looks["looks"][main]["storey"]
    groups: dict[tuple, list] = {}
    covered = []
    for part in parts:
        p = part["properties"]
        shape = frame.polygon(part["geometry"]["coordinates"]).intersection(outline)
        if shape.area < MIN_AREA:
            continue
        look = dress.get("round") if p.get("roof") == "round" and "round" in dress else dress.get("glass", main) if p.get("material") == "glass" else main
        bottom, top = massing(p, storey, levels)
        groups.setdefault((round(bottom, 2), round(top, 2), look, p.get("roof") == "round"), []).append(shape)
        covered.append(shape)
    rest = outline.difference(unary_union(covered).buffer(0.05)) if covered else outline
    rest = unary_union([p for p in polygons(rest) if p.buffer(-0.8).area > MIN_AREA])
    if not rest.is_empty:
        groups.setdefault((0.0, round(storey * (1 if covered else levels), 2), main, False), []).append(rest)

    tallest = 0.0
    for (bottom, top, look_name, is_round), shapes in sorted(groups.items(), key=lambda g: g[0][:3]):
        look = looks["looks"][look_name]
        wall = rgb(look["wall"])
        roof = mix(rgb(look.get("roof", looks["roof"])), wall, ROOF_TINT)
        style = {"look": look_index[look_name], "building": index}
        plain = {"look": 0, "building": index}
        tallest = max(tallest, top)
        for shape in polygons(unary_union(shapes).buffer(0.01)):
            if is_round:
                add_vault(mesh, shape, bottom, top * 0.62, top * 0.5, wall, look, style)
                tallest = max(tallest, top * 1.12)
                continue
            mesh.walls(shape, bottom, top, wall, bay=look["bay"], storey=look["storey"], **style)
            add_roof(mesh, shape, top, wall, roof, plain)
            add_roof_units(mesh, shape, top + 0.02, roof, f"{code}{top}{shape.centroid.x:.0f}", plain)
    return tallest


def add_bridge(mesh: Mesh, line: LineString, floors: float, storeys: int, look: dict, look_id: int) -> None:
    """A glass tube on concrete columns, level with the floor it leaves from."""
    bottom = floors * 3.9
    top = bottom + BRIDGE_STOREY * storeys
    shape = line.buffer(BRIDGE_WIDTH / 2, cap_style="flat", join_style="mitre")
    glass, frame_color = rgb(look["wall"]), rgb(look["trim"])
    mesh.walls(shape, bottom - 0.7, bottom, frame_color)
    mesh.walls(shape, bottom, top, glass, bay=look["bay"], storey=BRIDGE_STOREY, base=bottom, look=look_id)
    mesh.walls(shape, top, top + 0.45, frame_color)
    mesh.flat(shape, top + 0.45, mix(frame_color, WHITE, 0.5))
    columns = int(line.length // COLUMN_SPACING)
    for i in range(1, columns + 1):
        p = line.interpolate(i * line.length / (columns + 1))
        mesh.walls(p.buffer(0.55, quad_segs=3), 0, bottom - 0.7, mix(frame_color, WHITE, 0.35), shade=(170, 255))
