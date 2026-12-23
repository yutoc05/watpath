"""The outside of every building, put together from the blocks in exteriors.json."""

from __future__ import annotations

import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from arms import polygons
from scene_mesh import MapFrame, Mesh, mix, rgb
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

PARAPET_WIDTH = 0.5
PARAPET_HEIGHT = 0.7
# Roofs take a little of their walls' color, so buildings can be told apart from straight above.
ROOF_TINT = 0.2
# Slivers between blocks that don't quite meet aren't worth a wall.
MIN_AREA = 1.0
CURVE_STRIPS = 14
BRIDGE_WIDTH = 4.2
BRIDGE_STOREY = 3.4
# How far bridges run on into the buildings they join, whose lower storeys may be set back.
BRIDGE_OVERLAP = 3.6
COLUMN_SPACING = 17.0
# How far a panel stands out from its wall, and how far from it one may be written down.
PANEL_DEPTH = 0.25
PANEL_REACH = 1.6
WHITE = (255, 255, 255)
SOLAR = (52, 72, 104)

# How high a roof is across its width, both from 0 to 1, and where it bends.
SHAPES: dict[str, Callable[[float], float]] = {
    "slope": lambda s: s,
    "vault": lambda s: math.sqrt(max(0.0, 1 - (1 - s) ** 2)),
    "gable": lambda s: 1 - abs(2 * s - 1),
    "teeth": lambda s: 1 - abs(2 * (s % 1) - 1),
}
KINDS = ("panel", "ribs", "pipe", "skylights", "solar")


@dataclass
class Block:
    """One block of a building, in the map plane."""

    shape: object
    bottom: float
    top: float
    look: str
    wall: tuple
    roof: tuple
    spec: dict = field(default_factory=dict)


class Site:
    """A building's own frame, which its exterior is described in: meters along `bearing`
    from its corner, and meters to the left of that."""

    def __init__(self, exterior: dict, outline, parts: list[dict], frame: MapFrame):
        self.outline = outline
        self.parts = {p["properties"]["osmId"]: frame.polygon(p["geometry"]["coordinates"]) for p in parts}
        self.corner = np.array(frame.point(exterior["at"]))
        angle = math.radians(90 - exterior["bearing"])
        self.angle = angle
        self.u = np.array([math.cos(angle), math.sin(angle)])
        self.v = np.array([-self.u[1], self.u[0]])

    def point(self, u: float, v: float) -> tuple[float, float]:
        return tuple(self.corner + self.u * u + self.v * v)

    def direction(self, name: str) -> np.ndarray:
        return (1 if name[0] == "+" else -1) * (self.u if name[1] == "u" else self.v)

    def rectangle(self, u0, v0, u1, v1) -> Polygon:
        return Polygon([self.point(*p) for p in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))])

    def area(self, spec: dict):
        """The ground a block covers."""
        if "area" in spec:
            shape = self.rectangle(*spec["area"])
        elif "ring" in spec:
            shape = Polygon([self.point(*p) for p in spec["ring"]])
        elif "box" in spec:
            u, v, length, width, degrees = spec["box"]
            x, y = self.point(u, v)
            shape = affinity.rotate(box(x - length / 2, y - width / 2, x + length / 2, y + width / 2), math.degrees(self.angle) + degrees)
        elif "circle" in spec:
            u, v, radius = spec["circle"]
            sides = spec.get("sides", 32)
            around = (math.tau * (i + 0.5) / sides for i in range(sides))
            shape = Polygon([self.point(u + radius * math.cos(a), v + radius * math.sin(a)) for a in around])
        elif "part" in spec:
            shape = self.parts[spec["part"]]
        else:
            shape = self.outline
        if not spec.get("free"):
            shape = shape.intersection(self.outline)
        return shape.buffer(-spec["inset"], join_style="mitre") if "inset" in spec else shape


def massing(properties: dict, storey: float, fallback_levels: int) -> tuple[float, float]:
    """Bottom and top in meters, from OSM's height in meters, or its levels, or a fallback."""
    top = properties.get("height") or (properties.get("levels") or fallback_levels) * storey
    bottom = properties.get("minHeight") or (properties.get("minLevel") or 0) * storey
    return (bottom, top) if top > bottom else (0.0, top)


def layout(exterior: dict, site: Site, looks: dict) -> list[Block]:
    """The building's blocks. One that starts on the ground takes the place of whatever came
    before it there, so a court is just a low block."""
    blocks: list[Block] = []
    for spec in exterior["blocks"]:
        if any(kind in spec for kind in KINDS):
            continue
        name = spec.get("look", exterior["look"])
        own = exterior.get("wall", looks["looks"][exterior["look"]]["wall"])
        wall = spec.get("wall") or (own if name in (exterior["look"], "plain") else looks["looks"][name]["wall"])
        roof = spec.get("roof") or exterior.get("roof")
        color = rgb(roof) if roof else mix(rgb(looks["roof"]), rgb(wall), ROOF_TINT)
        block = Block(site.area(spec), spec.get("bottom", 0.0), spec["top"], name, rgb(wall), color, spec)
        if block.bottom == 0:
            for earlier in blocks:
                earlier.shape = earlier.shape.difference(block.shape)
        blocks.append(block)
    for block in blocks:
        block.shape = unary_union([p for p in polygons(block.shape) if p.area > MIN_AREA])
    return [b for b in blocks if not b.shape.is_empty]


def add_flat_roof(mesh: Mesh, shape, top: float, wall, roof, style: dict) -> None:
    """A flat roof behind a parapet."""
    for polygon in polygons(shape):
        inner = polygon.buffer(-PARAPET_WIDTH, join_style="mitre")
        if inner.is_empty:
            mesh.flat(polygon, top, roof, **style)
            continue
        cap = mix(mix(wall, roof, 0.6), WHITE, 0.35)
        mesh.flat(polygon.difference(inner), top + PARAPET_HEIGHT, cap, **style)
        mesh.walls(polygon, top, top + PARAPET_HEIGHT, cap, **style)
        mesh.walls(inner, top, top + PARAPET_HEIGHT, mix(wall, roof, 0.4), inward=True, **style)
        mesh.flat(inner, top, roof, **style)


def add_roof_units(mesh: Mesh, shape, top: float, roof, count: int, angle: float, style: dict) -> None:
    """Air handlers and hatches. Where they stand is decoration, not a survey."""
    room = shape.buffer(-2.5)
    if room.is_empty:
        return
    rng = random.Random(f"{shape.centroid.x:.0f},{shape.centroid.y:.0f}")
    x0, y0, x1, y1 = room.bounds
    placed: list = []
    for _ in range(200):
        if len(placed) >= count:
            break
        x, y = rng.uniform(x0, x1), rng.uniform(y0, y1)
        size = rng.choice(((5.5, 3.2), (3.2, 3.2), (7.0, 2.6), (2.4, 2.4)))
        spot = affinity.rotate(box(x - size[0] / 2, y - size[1] / 2, x + size[0] / 2, y + size[1] / 2), math.degrees(angle))
        if room.contains(spot) and all(spot.distance(p) > 2.5 for p in placed):
            placed.append(spot)
            mesh.box((x, y), size, angle, top, top + rng.uniform(1.3, 2.4), mix(roof, (90, 95, 105), 0.25), mix(roof, WHITE, 0.45), **style)


def add_shaped_block(mesh: Mesh, polygon: Polygon, block: Block, across: np.ndarray, look: dict, style: dict) -> None:
    """A block whose roof slopes or curves the same way all along it."""
    kind, rise = block.spec["shape"], block.spec["rise"]
    count = block.spec.get("count", 1)
    along = np.array([-across[1], across[0]])
    offsets = [float(np.dot(p[:2], across)) for p in polygon.exterior.coords]
    low, width = min(offsets), max(offsets) - min(offsets)
    share = lambda x, y: min(1.0, max(0.0, (float(np.dot((x, y), across)) - low) / width))
    height = lambda x, y: block.top + rise * SHAPES[kind](share(x, y) * count)
    if kind == "vault":
        # Even in angle, not width, so the curve is as smooth at the eaves as at the top.
        bends = [1 - math.cos(math.pi / 2 * i / CURVE_STRIPS) for i in range(CURVE_STRIPS + 1)]
    elif kind == "slope":
        bends = [0.0, 1.0]
    else:
        bends = [i / (2 * count) for i in range(2 * count + 1)]
    middle = float(np.dot(polygon.centroid.coords[0], along))
    corner = lambda s, t: tuple(across * s + along * t)
    pieces, climbed = [], 0.0
    for a, b in zip(bends, bends[1:]):
        s0, s1 = low + width * a, low + width * b
        strip = Polygon([corner(s0, middle - 500), corner(s1, middle - 500), corner(s1, middle + 500), corner(s0, middle + 500)])
        start = len(mesh.vertices)
        for piece in polygons(polygon.intersection(strip)):
            pieces.append(piece)
            mesh.flat(piece, height, block.wall, **style)
        # What's drawn on the roof runs along it and up it, rather than across the map.
        run = math.hypot((b - a) * width, rise * (SHAPES[kind](b * count - 1e-9) - SHAPES[kind](a * count)))
        for i in range(start, len(mesh.vertices)):
            position, normal, color, _, params = mesh.vertices[i]
            up = climbed + run * (float(np.dot(position[:2], across)) - s0) / (s1 - s0)
            mesh.vertices[i] = (position, normal, color, (float(np.dot(position[:2], along)) / look["bay"], up / look["storey"]), params)
        climbed += run
    # The walls below follow the roof, so they need a corner wherever it bends.
    ring = polygon.exterior
    corners = [Point(c) for piece in pieces for c in piece.exterior.coords]
    around = sorted({round(ring.project(c), 2) for c in corners if ring.distance(c) < 0.01})
    wall = Polygon([ring.interpolate(d) for d in around])
    mesh.walls(wall, block.bottom, height, block.wall, bay=look["bay"], storey=look["storey"], **style)


def add_hip(mesh: Mesh, polygon: Polygon, block: Block, look: dict, style: dict) -> None:
    """A roof that leans in from every side, to a flat top or a point."""
    top = block.top + block.spec["rise"]
    upper = affinity.scale(polygon, block.spec["to"], block.spec["to"], origin="centroid")
    mesh.lean(polygon, upper, block.top, top, block.wall, look["bay"], look["storey"], **style)
    mesh.flat(upper, top, block.roof, look=0, building=style["building"])


def add_dome(mesh: Mesh, polygon: Polygon, block: Block, style: dict) -> None:
    rings = [math.pi / 2 * i / 6 for i in range(7)]
    for a, b in zip(rings, rings[1:]):
        lower, upper = (affinity.scale(polygon, max(math.cos(t), 0.01), max(math.cos(t), 0.01), origin="centroid") for t in (a, b))
        mesh.lean(lower, upper, block.top + block.spec["rise"] * math.sin(a), block.top + block.spec["rise"] * math.sin(b), block.wall, 1, 1, **style)


def add_block(mesh: Mesh, block: Block, site: Site, look: dict, style: dict, plain: dict) -> float:
    kind = block.spec.get("shape", "flat")
    if kind not in SHAPES and block.top > block.bottom:
        mesh.walls(block.shape, block.bottom, block.top, block.wall, bay=look["bay"], storey=look["storey"], base=block.bottom, **style)
    if kind == "flat":
        return block.top
    for polygon in polygons(block.shape):
        if kind == "hip":
            add_hip(mesh, polygon, block, look, style)
        elif kind == "dome":
            add_dome(mesh, polygon, block, plain)
        else:
            add_shaped_block(mesh, polygon, block, site.direction(block.spec["toward"]), look, style)
            for at in block.spec.get("hoops", ()):
                add_hoop(mesh, polygon, block, site.direction(block.spec["toward"]), at, plain)
    return block.top + block.spec["rise"]


def add_hoop(mesh: Mesh, polygon: Polygon, block: Block, across: np.ndarray, at: float, style: dict) -> None:
    """One of the Davis Centre's fat pipes, up the wall and over the vault."""
    along = np.array([-across[1], across[0]])
    sides = [float(np.dot(p[:2], across)) for p in polygon.exterior.coords]
    ends = [float(np.dot(p[:2], along)) for p in polygon.exterior.coords]
    low, width = min(sides), max(sides) - min(sides)
    # `at` counts the way the building's own frame does, whichever way the vault faces.
    forward = block.spec["toward"] in ("-v", "+u")
    t = min(ends) + at if forward else max(ends) - at
    out = 0.5
    curve = [(low - out + (width + out) * (1 - math.cos(a)), block.top + (block.spec["rise"] + out) * math.sin(a)) for a in (math.pi / 2 * i / 12 for i in range(13))]
    path = [(low - out, block.bottom), *curve, (low + width + 3.4, curve[-1][1])]
    mesh.tube([(*(across * s + along * t), z) for s, z in path], 1.05, rgb(block.spec["hoop"]), **style)


def on_wall(line: LineString, blocks: list[Block], bottom: float, top: float) -> LineString:
    """The line moved onto the wall it was meant for, if there's one close by at its height."""
    middle = line.interpolate(0.5, normalized=True)
    walls = [ring for b in blocks if b.bottom < top and b.top > bottom for p in polygons(b.shape) for ring in (p.exterior, *p.interiors)]
    near = [ring for ring in walls if ring.distance(middle) < PANEL_REACH]
    if not near:
        return line
    ring = min(near, key=lambda ring: ring.distance(middle))
    a, b = np.array(line.coords[0]), np.array(line.coords[-1])
    foot = np.array(ring.interpolate(ring.project(middle)).coords[0])
    across = np.array([-(b - a)[1], (b - a)[0]]) / np.linalg.norm(b - a)
    shift = across * float(np.dot(foot - np.array(middle.coords[0]), across))
    return LineString([a + shift, b + shift])


def add_detail(mesh: Mesh, spec: dict, site: Site, blocks: list[Block], exterior: dict, looks: dict, look_index: dict[str, int], index: int) -> None:
    """Whatever isn't a block: panels, buttresses, pipes, skylights and solar panels."""
    plain = {"look": 0, "building": index}
    name = spec.get("look", exterior["look"])
    look = looks["looks"][name]
    wall = rgb(spec.get("wall") or (look["wall"] if "look" in spec else exterior.get("wall", look["wall"])))
    if "panel" in spec:
        u0, v0, u1, v1 = spec["panel"]
        line = LineString([site.point(u0, v0), site.point(u1, v1)])
        shape = on_wall(line, blocks, spec["bottom"], spec["top"]).buffer(PANEL_DEPTH, cap_style="flat")
        mesh.walls(shape, spec["bottom"], spec["top"], wall, bay=look["bay"], storey=look["storey"], base=spec["bottom"], look=look_index[name], building=index)
        mesh.flat(shape, spec["top"], mix(wall, WHITE, 0.3), **plain)
    elif "ribs" in spec:
        u0, v0, u1, v1 = spec["ribs"]
        line = on_wall(LineString([site.point(u0, v0), site.point(u1, v1)]), blocks, spec["bottom"], spec["top"])
        a, b = (np.array(p) for p in line.coords)
        length = float(np.linalg.norm(b - a))
        along = (b - a) / length
        out = np.array([along[1], -along[0]])
        if np.dot(out, a - np.array(site.outline.centroid.coords[0])) < 0:
            out = -out
        count = round(length / spec["every"])
        for i in range(count + 1):
            mesh.buttress(a + along * length * i / count, along, out, spec["bottom"], spec["top"], wall, **plain)
    elif "pipe" in spec:
        mesh.tube([(*site.point(u, v), z) for u, v, z in spec["pipe"]], spec["radius"], wall, **plain)
    elif "skylights" in spec:
        u0, v0, u1, v1 = spec["skylights"]
        angle = site.angle + math.atan2(v1 - v0, u1 - u0) * (spec["size"][0] > spec["size"][1])
        for i in range(spec["count"]):
            t = i / max(1, spec["count"] - 1)
            mesh.box(site.point(u0 + (u1 - u0) * t, v0 + (v1 - v0) * t), spec["size"], angle, spec["z"], spec["z"] + spec["height"], mix(wall, (90, 95, 105), 0.2), wall, **plain)
    elif "solar" in spec:
        u0, v0, u1, v1 = spec["solar"]
        rows, columns = max(1, round((v1 - v0) / 2.6)), max(1, round((u1 - u0) / 3.2))
        du, dv = (u1 - u0) / columns, (v1 - v0) / rows
        for i in range(columns):
            for j in range(rows):
                u, v = u0 + i * du, v0 + j * dv
                shape = site.rectangle(u + 0.15, v + 0.25, u + du - 0.15, v + dv - 0.25)
                mesh.walls(shape, spec["z"] + 0.5, spec["z"] + 0.8, mix(SOLAR, WHITE, 0.5), **plain)
                mesh.flat(shape, spec["z"] + 0.8, SOLAR, **plain)


def add_building(mesh: Mesh, index: int, outline, parts: list[dict], exterior: dict, looks: dict, look_index: dict[str, int], frame: MapFrame) -> float:
    """Adds one building's outside and returns how tall it is."""
    site = Site(exterior, outline, parts, frame)
    plain = {"look": 0, "building": index}
    blocks = layout(exterior, site, looks)
    tallest = 0.0
    roofs: dict[tuple, list[Block]] = {}
    for block in blocks:
        style = {"look": look_index[block.look], "building": index}
        tallest = max(tallest, add_block(mesh, block, site, looks["looks"][block.look], style, plain))
        if "shape" not in block.spec:
            roofs.setdefault((block.top, block.roof, block.spec.get("parapet", True)), []).append(block)
    # Blocks of one height share a roof, so no parapet runs between them.
    for (top, roof, has_parapet), under in roofs.items():
        shape = unary_union([b.shape.buffer(0.01, join_style="mitre") for b in under])
        if has_parapet:
            add_flat_roof(mesh, shape, top, under[0].wall, roof, plain)
        else:
            mesh.flat(shape, top, roof, **plain)
        for block in under:
            if block.spec.get("units"):
                add_roof_units(mesh, block.shape, top, roof, block.spec["units"], site.angle, plain)
    for spec in exterior["blocks"]:
        if any(kind in spec for kind in KINDS):
            add_detail(mesh, spec, site, blocks, exterior, looks, look_index, index)
    return tallest


def validate(exteriors: dict, looks: dict, parts: list[dict], codes: set[str]) -> list[str]:
    """What's wrong with exteriors.json, if anything."""
    problems = [f"unknown building {code}" for code in sorted(set(exteriors) - codes)]
    problems += [f"{code} has no exterior" for code in sorted(codes - set(exteriors))]
    known = {(p["properties"]["code"], p["properties"]["osmId"]) for p in parts}
    for code, exterior in exteriors.items():
        for spec in [exterior, *exterior["blocks"]]:
            if "look" in spec and spec["look"] not in looks["looks"]:
                problems.append(f"{code} has unknown look {spec['look']!r}")
            if "part" in spec and (code, spec["part"]) not in known:
                problems.append(f"{code} has no OSM part {spec['part']}")
            if spec.get("shape", "hip") not in (*SHAPES, "hip", "dome"):
                problems.append(f"{code} has unknown shape {spec['shape']!r}")
    return problems


def add_bridge(mesh: Mesh, line: LineString, z: float, lowest: bool, look: dict, look_id: int) -> None:
    """One storey of a glass tube, level with the floor it leaves from. The lowest stands on
    concrete columns."""
    top = z + BRIDGE_STOREY
    first, last = np.array(line.coords[0]), np.array(line.coords[-1])
    before, after = first - np.array(line.coords[1]), last - np.array(line.coords[-2])
    ends = first + before / np.linalg.norm(before) * BRIDGE_OVERLAP, last + after / np.linalg.norm(after) * BRIDGE_OVERLAP
    shape = LineString([ends[0], *line.coords[1:-1], ends[1]]).buffer(BRIDGE_WIDTH / 2, cap_style="flat", join_style="mitre")
    glass, frame_color = rgb(look["wall"]), rgb(look["trim"])
    mesh.walls(shape, z - 0.7, z, frame_color)
    mesh.walls(shape, z, top, glass, bay=look["bay"], storey=BRIDGE_STOREY, base=z, look=look_id)
    mesh.walls(shape, top, top + 0.45, frame_color)
    mesh.flat(shape, top + 0.45, mix(frame_color, WHITE, 0.5))
    if not lowest:
        return
    columns = int(line.length // COLUMN_SPACING)
    for i in range(1, columns + 1):
        p = line.interpolate(i * line.length / (columns + 1))
        mesh.walls(p.buffer(0.55, quad_segs=3), 0, z - 0.7, mix(frame_color, WHITE, 0.35), shade=(170, 255))
