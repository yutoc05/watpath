"""The outside of every building, put together from the blocks in exteriors.json."""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np
from arms import polygons, snapped
from scene_mesh import MapFrame, Mesh, mix, rgb
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import linemerge, substring, unary_union

PARAPET_WIDTH = 0.5
PARAPET_HEIGHT = 0.7
# Roofs take a little of their walls' color, so buildings can be told apart from straight above.
ROOF_TINT = 0.2
# Slivers between blocks that don't quite meet aren't worth a wall. Anything thinner than this
# goes to the block beside it.
MIN_AREA = 1.0
GAP = 0.25  # slots between blocks narrower than this are closed
SLIVER = 0.9
CURVE_STRIPS = 14
# How finely a wall beside a roof that isn't flat follows it.
ROOF_BANDS = 7
BEHIND = 0.25  # how much of a wall between two blocks stays, right behind the outside
SHARED = 0.15  # how close the building next door is where the two share a wall
BELOW_ROOF = 0.15  # how far under a roof the whole end of a pipe that comes out of it is
HOOP = 1.05  # radius
# How far a panel stands out from its wall, and how far from it one may be written down.
PANEL_DEPTH = 0.25
BUTTRESS_ROOM = 1.2
PANEL_REACH = 1.6
# A wall can stand this far past what holds it up, and anything thinner than this can hang where
# it likes: it's a canopy or a roof's edge.
OVERSAIL = 0.8
THIN = 1.0
WHITE = (255, 255, 255)
SOLAR = (52, 72, 104)

# How high a roof is across its width, both from 0 to 1, and where it bends.
SHAPES: dict[str, Callable[[float], float]] = {
    "slope": lambda s: s,
    "vault": lambda s: math.sqrt(max(0.0, 1 - (1 - s) ** 2)),
    "gable": lambda s: 1 - abs(2 * s - 1),
    "teeth": lambda s: 1 - abs(2 * (s % 1) - 1),
}
SIDES = ("+u", "-u", "+v", "-v")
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
    base: float = 0.0  # where its storeys are counted from

    across: object = None  # the way a sloped or curved roof rises
    turn: float = 0.0  # degrees from east that a roof leaning in from every side does so along

    @property
    def peak(self) -> float:
        return self.top + self.spec.get("rise", 0.0)

    def solid(self, z: float):
        """What of it is as high as this, on its way up a roof that slopes, curves or leans in."""
        if not self.bottom <= z <= self.peak or self.shape.is_empty:
            return Polygon()
        if z <= self.top:
            return self.shape
        kind, climbed = self.spec["shape"], (z - self.top) / self.spec["rise"]
        if kind in ("hip", "dome"):
            to = math.sqrt(1 - climbed ** 2) if kind == "dome" else self.spec["to"]
            along, across = (to, to) if kind == "dome" else (1 + (t - 1) * climbed for t in (to if isinstance(to, list) else (to, to)))
            return unary_union([leaned(p, along, across, self.turn) for p in polygons(self.shape)])
        steps, count = np.linspace(0, 1, 101), self.spec.get("count", 1)
        high = [SHAPES[kind](float(s) * count) >= climbed for s in steps]
        along, strips = np.array([-self.across[1], self.across[0]]), []
        for part in polygons(self.shape):
            offsets = [float(np.dot(p[:2], self.across)) for p in part.exterior.coords]
            low, width = min(offsets), max(offsets) - min(offsets)
            middle = along * float(np.dot(part.centroid.coords[0], along))
            for i, up in enumerate(high):
                if up and (i == 0 or not high[i - 1]):
                    last = next((j for j in range(i, len(high)) if not high[j]), len(high)) - 1
                    # As far as the last step is no edge: the roof ends there.
                    a, b = (self.across * (low + width * float(steps[k])) for k in (i, last))
                    strips.append(part.intersection(Polygon([tuple(middle + p + along * far) for p, far in ((a, 500), (a, -500), (b, -500), (b, 500))])))
        return unary_union(strips)


def leaned(polygon: Polygon, along: float, across: float, degrees: float) -> Polygon:
    """The polygon drawn in toward its middle, by one share along a line and another across it."""
    middle = polygon.centroid
    return affinity.rotate(affinity.scale(affinity.rotate(polygon, -degrees, origin=middle), along, across, origin=middle), degrees, origin=middle)


class Site:
    """A building's own frame, which its exterior is described in: meters along `bearing`
    from its corner, and meters to the left of that."""

    def __init__(self, exterior: dict, outline, parts: list[dict], frame: MapFrame):
        self.outline = outline
        self.parts = {p["properties"]["osmId"]: frame.polygon(p["geometry"]["coordinates"]) for p in parts}
        self.corner = np.array(frame.point(exterior["at"]))
        angle = math.radians(90 - exterior["bearing"])
        self.angle = angle
        # Some buildings' walls are a few degrees off the line their frame follows.
        self.turn = exterior.get("turn", 0.0)
        self.u = np.array([math.cos(angle), math.sin(angle)])
        self.v = np.array([-self.u[1], self.u[0]])

    def point(self, u: float, v: float) -> tuple[float, float]:
        return tuple(self.corner + self.u * u + self.v * v)

    def coordinates(self, point: Point) -> tuple[float, float]:
        offset = np.array(point.coords[0]) - self.corner
        return float(offset @ self.u), float(offset @ self.v)

    def direction(self, toward: str | float) -> np.ndarray:
        """Along or against one of the frame's axes, or so many degrees from u toward v."""
        if not isinstance(toward, str):
            return self.u * math.cos(math.radians(toward)) + self.v * math.sin(math.radians(toward))
        return (1 if toward[0] == "+" else -1) * (self.u if toward[1] == "u" else self.v)

    def side(self, normal: np.ndarray) -> str:
        """The side of the building that a wall facing this way is on."""
        turned = math.radians(self.turn)
        u, v = float(normal @ self.u), float(normal @ self.v)
        u, v = u * math.cos(turned) + v * math.sin(turned), v * math.cos(turned) - u * math.sin(turned)
        return ("+" if u > 0 else "-") + "u" if abs(u) > abs(v) else ("+" if v > 0 else "-") + "v"

    def rectangle(self, u0, v0, u1, v1) -> Polygon:
        return Polygon([self.point(*p) for p in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))])

    def area(self, spec: dict):
        """The ground a block covers."""
        if "area" in spec:
            shape = affinity.rotate(self.rectangle(*spec["area"]), spec.get("turn", self.turn))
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


def frame_of(piece: Polygon) -> tuple[np.ndarray, float]:
    """A corner of an outline and the way its long side runs, as an angle from east."""
    corners = np.array(piece.minimum_rotated_rectangle.exterior.coords[:4])
    side = max(corners[1] - corners[0], corners[3] - corners[0], key=lambda s: math.hypot(*s))
    along = side / math.hypot(*side) * (1 if side[0] >= 0 else -1)
    across = np.array([-along[1], along[0]])
    points = np.array(piece.exterior.coords)[:, :2]
    return along * (points @ along).min() + across * (points @ across).min(), math.atan2(along[1], along[0])


def spread(exterior: dict, site: Site) -> dict:
    """The exterior with every block for `each` of some outlines written out once for each of them:
    houses that are alike are described once. Each has a frame of its own, u along its long side."""
    blocks = []
    for spec in exterior["blocks"]:
        for osm_id in spec.get("each", ()):
            corner, angle = frame_of(site.parts[osm_id])
            u, v = site.coordinates(Point(corner))
            turn = angle - site.angle
            place = lambda p: [u + p[0] * math.cos(turn) - p[1] * math.sin(turn), v + p[0] * math.sin(turn) + p[1] * math.cos(turn)]
            own = {k: value for k, value in spec.items() if k != "each"}
            if "area" in own:
                u0, v0, u1, v1 = own.pop("area")
                own["ring"] = [[u0, v0], [u1, v0], [u1, v1], [u0, v1]]
            if "ring" in own:
                own["ring"] = [place(p) for p in own["ring"]]
            else:
                own["part"] = osm_id
            if own.get("shape") == "hip":
                own["axis"] = math.degrees(turn)
            if "panel" in own:
                own["panel"] = [*place(own["panel"][:2]), *place(own["panel"][2:])]
            if "toward" in own:
                own["toward"] = math.degrees(turn) + {"+u": 0, "+v": 90, "-u": 180, "-v": 270}[own["toward"]]
            blocks.append(own)
        if "each" not in spec:
            blocks.append(spec)
    return {**exterior, "blocks": blocks}


def massing(properties: dict, storey: float, fallback_levels: int) -> tuple[float, float]:
    """Bottom and top in meters, from OSM's height in meters, or its levels, or a fallback."""
    top = properties.get("height") or (properties.get("levels") or fallback_levels) * storey
    bottom = properties.get("minHeight") or (properties.get("minLevel") or 0) * storey
    return (bottom, top) if top > bottom else (0.0, top)


def layout(exterior: dict, site: Site, looks: dict) -> list[Block]:
    """The building's blocks, no two in the same place. Each takes the place of whatever came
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
        bottom = spec.get("bottom", 0.0)
        block = Block(site.area(spec), bottom, spec["top"], name, rgb(wall), color, spec, bottom, site.direction(spec["toward"]) if "toward" in spec else None, math.degrees(site.angle) + spec.get("axis", 0.0))
        if block.bottom > 0:
            # Something on a roof that runs into a taller part stops at its wall.
            taller = unary_union([b.shape for b in blocks if "shape" not in b.spec and b.bottom < block.peak < b.peak and block.bottom < b.top])
            if 0 < block.shape.intersection(taller).area < 0.9 * block.shape.area:
                block.shape = block.shape.difference(taller)
        blocks = [piece for earlier in blocks for piece in make_room(earlier, block)] + [block]
    share_slivers(blocks)
    for block in blocks:
        block.shape = snapped(unary_union([p for p in polygons(opened(block.shape)) if p.area > MIN_AREA]))
    blocks = [b for b in blocks if not b.shape.is_empty]
    close_gaps(blocks)
    return blocks


def make_room(earlier: Block, block: Block) -> list[Block]:
    """What's left of a block once a later one has taken its place."""
    if block.spec.get("court"):
        # Open to the sky, so nothing is left above it either.
        return [replace(earlier, shape=earlier.shape.difference(block.shape))]
    if block.spec.get("open") and earlier.bottom < block.bottom:
        # Nothing described before it is left underneath. Whatever does stand there comes after it.
        return [replace(earlier, shape=earlier.shape.difference(block.shape))]
    if earlier.peak <= block.bottom or earlier.bottom >= block.peak or earlier.shape.intersection(block.shape).area < 0.01:
        return [earlier]
    if block.bottom > 0 and block.bottom >= earlier.bottom and "shape" in earlier.spec:
        return [earlier]  # a tower can stand in the middle of a sloping roof
    pieces = [replace(earlier, shape=earlier.shape.difference(block.shape))]
    if block.bottom > earlier.bottom:
        shared = earlier.shape.intersection(block.shape)
        pieces.append(replace(earlier, shape=shared, top=block.bottom))
        if earlier.top > block.peak:
            pieces.append(replace(earlier, shape=shared, bottom=block.peak))
    return pieces


def hanging(blocks: list[Block]) -> list[tuple[Block, object]]:
    """The parts of blocks that nothing holds up, and that weren't described as `open` underneath."""
    found = []
    for block in blocks:
        if block.bottom < 0.5 or block.spec.get("open") or block.top - block.bottom < THIN:
            continue
        under = unary_union([b.shape.buffer(0.05) for b in blocks if b is not block and b.bottom < block.bottom <= b.peak + 0.05])
        air = block.shape.difference(under)
        found += [(block, piece) for piece in polygons(opened(air.buffer(-OVERSAIL, join_style="mitre")).buffer(OVERSAIL, join_style="mitre")) if piece.area > MIN_AREA]
    return found


def close_gaps(blocks: list[Block]) -> None:
    """Fills slots between blocks whose edges don't quite meet, which would show as dark lines down
    the building. The lower block reaches the other: a sloping roof would change if it did."""
    wide = GAP / 2
    for block in sorted((b for b in blocks if "shape" not in b.spec), key=lambda b: b.top):
        beside = [b.shape for b in blocks if b is not block and b.bottom < block.top - 0.05 and b.peak > block.bottom + 0.05 and b.shape.distance(block.shape) < GAP]
        if not beside:
            continue
        others = unary_union(beside)
        both = unary_union([block.shape, others])
        gaps = both.buffer(wide, join_style="mitre").buffer(-wide, join_style="mitre").difference(both)
        slots = [p for p in polygons(gaps) if p.area > 0.002 and all(p.buffer(0.01).intersection(side.boundary).length > 0.1 for side in (block.shape, others))]
        if slots:
            grown = unary_union([block.shape, *(p.buffer(0.005, join_style="mitre") for p in slots)]).difference(others)
            block.shape = unary_union([p for p in polygons(snapped(grown)) if p.area > MIN_AREA])


def share_slivers(blocks: list[Block]) -> None:
    """Gives strips too thin to be anything, left where a block's edge and the building's don't
    quite agree, to the block along their other side."""
    for block in blocks:
        bulk = block.shape.buffer(-SLIVER / 2, join_style="mitre").buffer(SLIVER / 2 + 0.02, join_style="mitre")
        for strip in polygons(block.shape.difference(bulk)):
            beside = [b for b in blocks if b is not block and b.bottom <= block.bottom and b.top > block.bottom and b.shape.distance(strip) < 0.02]
            if strip.area < 0.005 or not beside:
                continue
            widest = max(beside, key=lambda b: b.shape.buffer(0.05).intersection(strip).area)
            grown = strip.buffer(0.02, join_style="mitre")
            given = grown.intersection(unary_union([strip, widest.shape.buffer(0.03)]))
            block.shape = block.shape.difference(given).buffer(0)
            widest.shape = widest.shape.union(given).buffer(0)


@dataclass
class Roof:
    """A flat roof, over every block of a building that's this high and looks the same on top."""

    top: float
    shape: object
    above: object  # the taller parts that stand on it
    under: list[Block]

    @property
    def curb(self):
        """Where its parapet runs: along its edges, but not where a taller part stands on it."""
        shape = self.shape.difference(self.above)
        inner = shape.buffer(-PARAPET_WIDTH, join_style="mitre")
        if not self.under[0].spec.get("parapet", True) or inner.is_empty:
            return Polygon()
        # No parapet around something too small to have one.
        curb = unary_union([p.difference(inner) for p in polygons(shape) if p.intersects(inner)])
        curb = curb.difference(self.above.buffer(PARAPET_WIDTH + 0.05, join_style="mitre"))
        return unary_union([p for p in polygons(curb) if p.area > PARAPET_WIDTH ** 2])


def flat_roofs(blocks: list[Block]) -> list[Roof]:
    alike: dict[tuple, list[Block]] = {}
    for block in blocks:
        if "shape" not in block.spec:
            alike.setdefault((block.top, block.roof, block.spec.get("parapet", True)), []).append(block)
    roofs = []
    # Blocks of one height share a roof, so no parapet runs between them.
    for (top, *_), under in alike.items():
        shape = unary_union([b.shape.buffer(0.03, join_style="mitre") for b in under]).buffer(-0.03, join_style="mitre")
        above = unary_union([b.shape for b in blocks if b.bottom < top + PARAPET_HEIGHT and b.peak > top + 0.05])
        roofs.append(Roof(top, shape, above, under))
    return roofs


def add_roof(mesh: Mesh, roof: Roof, style: dict) -> None:
    curb, wall, color = roof.curb, roof.under[0].wall, roof.under[0].roof
    cap = mix(mix(wall, color, 0.6), WHITE, 0.35)
    mesh.flat(roof.shape.difference(roof.above).difference(curb), roof.top, color, **style)
    mesh.walls(curb, roof.top, roof.top + PARAPET_HEIGHT, cap, **style)
    mesh.flat(curb, roof.top + PARAPET_HEIGHT, cap, **style)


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


def add_shaped_block(mesh: Mesh, polygon: Polygon, block: Block, across: np.ndarray, look: dict, style: dict, blocks: list[Block] = ()) -> None:
    """A block whose roof slopes or curves the same way all along it."""
    kind, rise = block.spec["shape"], block.spec["rise"]
    count = block.spec.get("count", 1)
    along = np.array([-across[1], across[0]])
    offsets = [float(np.dot(p[:2], across)) for p in polygon.exterior.coords]
    eaves, width = min(offsets), max(offsets) - min(offsets)
    share = lambda x, y: min(1.0, max(0.0, (float(np.dot((x, y), across)) - eaves) / width))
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
        s0, s1 = eaves + width * a, eaves + width * b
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
    wall = [ring.interpolate(d).coords[0] for d in around]
    for low, high, hidden, _ in exposed(block, blocks):
        # And wherever it passes the top of a band.
        corners = []
        for a, b in zip(wall, [*wall[1:], wall[0]]):
            start, end = height(*a), height(*b)
            passed = sorted((z - start) / (end - start) for z in (low, high) if min(start, end) + 0.01 < z < max(start, end) - 0.01)
            corners += [a, *(tuple(np.array(a) + (np.array(b) - a) * t) for t in passed)]
        limits = (lambda x, y, z=z: min(height(x, y), z) for z in (low, high))
        mesh.walls(Polygon(corners), *limits, block.wall, bay=look["bay"], storey=look["storey"], hidden=hidden, **style)


def add_hip(mesh: Mesh, polygon: Polygon, block: Block, look: dict, style: dict, blocks: list[Block] = ()) -> None:
    """A roof that leans in from every side, to a flat top, a ridge or a point."""
    top, to = block.top + block.spec["rise"], block.spec["to"]
    along, across = to if isinstance(to, list) else (to, to)
    # Shrunk along the building's own frame, so that a ridge runs along it.
    upper = leaned(polygon, along, across, block.turn)
    mesh.lean(polygon, upper, block.top, top, block.wall, look["bay"], look["storey"], **style)
    through = unary_union([b.solid(top + 0.05) for b in blocks if b is not block and b.bottom <= top])
    mesh.flat(upper.difference(through), top, block.roof, look=0, building=style["building"])


def add_dome(mesh: Mesh, polygon: Polygon, block: Block, style: dict) -> None:
    rings = [math.pi / 2 * i / 6 for i in range(7)]
    for a, b in zip(rings, rings[1:]):
        lower, upper = (affinity.scale(polygon, max(math.cos(t), 0.01), max(math.cos(t), 0.01), origin="centroid") for t in (a, b))
        mesh.lean(lower, upper, block.top + block.spec["rise"] * math.sin(a), block.top + block.spec["rise"] * math.sin(b), block.wall, 1, 1, **style)


def exposed(block: Block, blocks: list[Block], next_door: list[Block] = ()) -> list[tuple[float, float, object, object]]:
    """A block's walls from the bottom up, in bands of (bottom, top, what hides them, what they share
    with the building next door). Where other blocks stand against it there's no wall. Nobody could
    see one there from outside, but in Path Map it would stand in the middle of the building's halls."""
    near = lambda found, reach: [b for b in found if b is not block and b.bottom < block.peak and b.peak > block.bottom and b.shape.distance(block.shape) < reach]
    beside, others = near(blocks, 0.02), near(next_door, SHARED)
    levels = {block.bottom, block.top, block.peak}
    for b in (*beside, *others):
        levels |= {b.bottom, *(b.top + (b.peak - b.top) * i / ROOF_BANDS for i in range(ROOF_BANDS + 1))}
    levels = sorted(z for z in levels if block.bottom <= z <= block.peak)
    bands: list[tuple[float, float, object, object]] = []
    edge, covered = block.shape.boundary, None
    solid = lambda found, low, high, by: unary_union([b.solid(high - 0.01).buffer(by, join_style="mitre") for b in found if b.bottom < low + 0.01])
    for low, high in zip(levels, levels[1:]):
        if high - low < 0.02:
            continue
        # A roof only gets narrower on its way up, so what's solid at the top of a band is all through it.
        hidden, shared = solid(beside, low, high, 0.02), solid(others, low, high, SHARED)
        # Two blocks may meet a centimeter apart. What's right behind the outside stays, so no light comes through.
        edges = [p.boundary.buffer(BEHIND) for p in polygons(unary_union([hidden, block.solid(high - 0.01)]))]
        hidden = hidden.difference(unary_union(edges))
        along = edge.intersection(hidden), edge.intersection(shared)
        if bands and all(a.symmetric_difference(b).length < 0.05 for a, b in zip(along, covered)):
            bands[-1] = (bands[-1][0], high, hidden, shared)
        else:
            bands.append((low, high, hidden, shared))
        covered = along
    return bands


def dressed(block: Block, exterior: dict, site: Site, looks: dict, look_index: dict[str, int]):
    """What the walls on each side of a block wear, if some have a look or color of their own.
    The building's sides count for the blocks that wear its look."""
    faces = {}
    sides = {**(exterior.get("faces", {}) if "look" not in block.spec else {}), **block.spec.get("faces", {})}
    for side, own in sides.items():
        own = {"look": own} if isinstance(own, str) else own
        name = own.get("look", block.look)
        look = looks["looks"][name]
        # A blank wall is as the block's other walls are, only without the windows.
        color = rgb(own["wall"]) if "wall" in own else block.wall if name in (block.look, "plain") else rgb(look["wall"])
        faces[side] = (color, look["bay"], look["storey"], look_index[name])
    return (lambda normal: faces.get(site.side(normal))) if faces else None


def add_block(mesh: Mesh, block: Block, site: Site, look: dict, style: dict, plain: dict, blocks: list[Block] = (), facing=None, next_door: list[Block] = (), inner=None) -> float:
    kind = block.spec.get("shape", "flat")
    if kind not in SHAPES and block.top > block.bottom:
        for low, high, hidden, shared in exposed(block, blocks, next_door):
            limits = low, min(high, block.top)
            mesh.walls(block.shape, *limits, block.wall, bay=look["bay"], storey=look["storey"], base=block.base, hidden=unary_union([hidden, shared]), facing=facing, **style)
            if not shared.is_empty:
                # No outside, so no windows. It only shows in Path Map, where the building next door is cut lower.
                elsewhere = unary_union([block.shape.buffer(1).difference(shared), hidden])
                mesh.walls(block.shape, *limits, mix(block.wall, inner or block.wall, 0.5), hidden=elsewhere, **plain)
    if kind == "flat":
        return block.top
    for polygon in polygons(block.shape):
        if kind == "hip":
            add_hip(mesh, polygon, block, look, style, blocks)
        elif kind == "dome":
            add_dome(mesh, polygon, block, plain)
        else:
            add_shaped_block(mesh, polygon, block, site.direction(block.spec["toward"]), look, style, blocks)
            for at in block.spec.get("hoops", ()):
                add_hoop(mesh, polygon, block, site.direction(block.spec["toward"]), at, plain, blocks)
    return block.top + block.spec["rise"]


def add_hoop(mesh: Mesh, polygon: Polygon, block: Block, across: np.ndarray, at: float, style: dict, blocks: list[Block] = ()) -> None:
    """One of the Davis Centre's fat pipes, up the wall and over the vault. Where another part of the
    building stands against the vault, it comes out of that."""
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
    path = out_of([(*(across * s + along * t), z) for s, z in path], [b for b in blocks if b is not block], HOOP)
    mesh.tube(path, HOOP, rgb(block.spec["hoop"]), **style)


def out_of(path: list[tuple], blocks: list[Block], radius: float) -> list[tuple]:
    """A pipe's path without the stretch at its start that's even partly inside a block. Out of a roof
    it comes from just far enough below that its end, which leans as the pipe does, doesn't show."""
    fine = [tuple(np.array(a) + (np.array(b) - a) * i / 20) for a, b in zip(path, path[1:]) for i in range(20)]
    around = lambda p: [b for b in blocks if b.bottom <= p[2] + 0.01 and b.solid(max(p[2], b.bottom + 0.01)).distance(Point(p[:2])) < radius]
    start = next((i for i, p in enumerate(fine) if not around(p)), 0)
    if start == 0:
        return path
    first = start - 1
    if any(b.shape.covers(Point(fine[start][:2])) for b in around(fine[first])):
        lean = math.dist(fine[first][:2], fine[start][:2]) / math.dist(fine[first], fine[start])
        first = next((i for i in range(first, 0, -1) if fine[start][2] - fine[i][2] > radius * lean + BELOW_ROOF), 0)
    return [fine[first], *path[first // 20 + 1:]]


def on_wall(line: LineString, blocks: list[Block], bottom: float, top: float) -> LineString:
    """The line moved, straight, onto the wall it was meant for if there's one close by."""
    middle = line.interpolate(0.5, normalized=True)
    near = [ring for ring in walls_at(blocks, bottom, top, middle) if ring.distance(middle) < PANEL_REACH]
    if not near:
        return line
    ring = min(near, key=lambda ring: ring.distance(middle))
    a, b = np.array(line.coords[0]), np.array(line.coords[-1])
    foot = np.array(ring.interpolate(ring.project(middle)).coords[0])
    across = np.array([-(b - a)[1], (b - a)[0]]) / np.linalg.norm(b - a)
    shift = across * float(np.dot(foot - np.array(middle.coords[0]), across))
    return LineString([a + shift, b + shift])


def walls_at(blocks: list[Block], bottom: float, top: float, near) -> list:
    """The outlines of what stands between two heights: halfway up, or wherever there's a wall
    beside `near`."""
    for share in (0.5, 0.25, 0.75, 0.05):
        z = bottom + (top - bottom) * share
        standing = unary_union([b.shape.buffer(0.01, join_style="mitre") for b in blocks if b.bottom < z < b.top]).buffer(-0.01, join_style="mitre")
        rings = [ring for p in polygons(standing) for ring in (p.exterior, *p.interiors)]
        if any(ring.distance(near) < PANEL_REACH for ring in rings):
            return rings
    return []


def clad(line: LineString, blocks: list[Block], bottom: float, top: float, reach: float = PANEL_REACH) -> list[LineString]:
    """The stretches of wall along a panel's line, around their corners. A panel never runs past
    the end of its wall."""
    a, b = np.array(line.coords[0]), np.array(line.coords[-1])
    along = (b - a) / np.linalg.norm(b - a)
    band = line.buffer(reach, cap_style="flat")
    found = []
    for ring in walls_at(blocks, bottom, top, line.interpolate(0.5, normalized=True)):
        inside = ring.intersection(band)
        pieces = linemerge([g for g in getattr(inside, "geoms", [inside]) if g.geom_type == "LineString"]) if not inside.is_empty else inside
        for piece in getattr(pieces, "geoms", [pieces]):
            points = [np.array(p) for p in piece.coords] if piece.geom_type == "LineString" else []
            # Walls that only cross the band, or turn away at its ends, aren't part of it.
            while len(points) > 1 and abs(np.dot(points[1] - points[0], along)) < 0.6 * np.linalg.norm(points[1] - points[0]):
                points.pop(0)
            while len(points) > 1 and abs(np.dot(points[-1] - points[-2], along)) < 0.6 * np.linalg.norm(points[-1] - points[-2]):
                points.pop()
            if len(points) > 1 and abs(np.dot(points[-1] - points[0], along)) > 0.5:
                # Just short of the corners, so its ends don't lie in the next wall's face.
                whole = LineString(points)
                found.append(substring(whole, 0.06, whole.length - 0.06))
    return found


def panels(exterior: dict, site: Site, blocks: list[Block], looks: dict) -> list[Block]:
    """The panels as thin blocks on their walls, later ones in place of earlier ones."""
    placed: list[Block] = []
    for spec in exterior["blocks"]:
        if "panel" not in spec:
            continue
        name = spec.get("look", exterior["look"])
        look = looks["looks"][name]
        wall = rgb(spec.get("wall") or (look["wall"] if "look" in spec else exterior.get("wall", look["wall"])))
        u0, v0, u1, v1 = spec["panel"]
        line = LineString([site.point(u0, v0), site.point(u1, v1)])
        lines = [line] if spec.get("free") else clad(line, blocks, spec["bottom"], spec["top"], spec.get("reach", PANEL_REACH))
        shape = unary_union([l.buffer(PANEL_DEPTH, cap_style="flat", join_style="mitre") for l in lines])
        if not spec.get("free"):
            # Only the outside of the wall, so its ends don't lie in the walls around the corner.
            middle = (spec["bottom"] + spec["top"]) / 2
            shape = shape.difference(unary_union([b.shape for b in blocks if b.bottom < middle < b.top]).buffer(-0.02, join_style="mitre"))
        if shape.is_empty:
            raise ValueError(f"no wall near panel {spec['panel']}")
        panel = Block(shape, spec["bottom"], spec["top"], name, wall, mix(wall, WHITE, 0.1), spec, spec["bottom"])
        placed = [piece for earlier in placed for piece in make_room(earlier, panel)] + [panel]
    for panel in placed:
        panel.shape = opened(panel.shape)
    return [p for p in placed if not p.shape.is_empty]


def opened(shape):
    """The shape without the spikes that cutting one shape out of another can leave. They have no
    width, but they'd be drawn as walls, and fight for the same place with whatever was cut out."""
    return shape.buffer(-0.02, join_style="mitre").buffer(0.02, join_style="mitre")


def add_detail(mesh: Mesh, spec: dict, site: Site, blocks: list[Block], exterior: dict, looks: dict, look_index: dict[str, int], index: int, ways=Polygon()) -> None:
    """Whatever isn't a block or a panel: buttresses, pipes, skylights and solar panels.
    Buttresses leave room for the `ways` across bridges."""
    plain = {"look": 0, "building": index}
    name = spec.get("look", exterior["look"])
    look = looks["looks"][name]
    wall = rgb(spec.get("wall") or (look["wall"] if "look" in spec else exterior.get("wall", look["wall"])))
    if "ribs" in spec:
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
            foot = a + along * length * i / count
            if ways.is_empty or ways.distance(Point(foot)) > BUTTRESS_ROOM:
                mesh.buttress(foot, along, out, spec["bottom"], spec["top"], wall, **plain)
    elif "pipe" in spec:
        mesh.tube([(*site.point(u, v), z) for u, v, z in spec["pipe"]], spec["radius"], wall, **plain)
    elif "skylights" in spec:
        u0, v0, u1, v1 = spec["skylights"]
        # Long ones lie along their row, and the rest are square to the building.
        angle = site.angle + (math.atan2(v1 - v0, u1 - u0) if spec["size"][0] > spec["size"][1] else math.radians(site.turn))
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


@dataclass
class Outside:
    """One building's outside, put together but not drawn."""

    exterior: dict
    site: Site
    blocks: list[Block]
    panels: list[Block]

    def section(self, z: float) -> list[tuple[object, tuple]]:
        """What a level cut through it goes through: shapes that don't overlap, each with the color
        of the roof over it."""
        found, taken = [], Polygon()
        through = [(block.solid(z), block.roof) for block in sorted(self.blocks, key=lambda b: -b.peak) if block.bottom < z]
        through += [(roof.curb, roof.under[0].roof) for roof in flat_roofs(self.blocks) if roof.top <= z < roof.top + PARAPET_HEIGHT]
        through += [(panel.shape, panel.roof) for panel in self.panels if panel.bottom < z < panel.top]
        for shape, color in through:
            shape = shape.difference(taken)
            if not shape.is_empty:
                found.append((shape, color))
                taken = unary_union([taken, shape.buffer(0.01, join_style="mitre")])
        return found


def put_together(outline, parts: list[dict], exterior: dict, looks: dict, frame: MapFrame) -> Outside:
    site = Site(exterior, outline, parts, frame)
    exterior = spread(exterior, site)
    blocks = layout(exterior, site, looks)
    drawn = {id(block.spec) for block in blocks}
    for spec in exterior["blocks"]:
        if not any(kind in spec for kind in KINDS) and id(spec) not in drawn:
            raise ValueError(f"nothing shows of {json.dumps(spec)}: it's outside the building, too small, or covered by later blocks")
    for block, piece in hanging(blocks):
        u, v = site.coordinates(piece.representative_point())
        raise ValueError(f"a block from {block.bottom} m up hangs in the air over {piece.area:.0f} m² around ({u:.0f}, {v:.0f}): build under it, or mark it open")
    return Outside(exterior, site, blocks, panels(exterior, site, blocks, looks))


def add_building(mesh: Mesh, index: int, outline, parts: list[dict], exterior: dict, looks: dict, look_index: dict[str, int], frame: MapFrame, ways=Polygon()) -> tuple[float, list[Block]]:
    """Adds one building's outside and returns how tall it is, and its blocks."""
    outside = put_together(outline, parts, exterior, looks, frame)
    return add_outside(mesh, index, outside, looks, look_index, ways), outside.blocks


def add_outside(mesh: Mesh, index: int, outside: Outside, looks: dict, look_index: dict[str, int], ways=Polygon(), next_door: list[Block] = (), inner=None) -> float:
    """Draws a building's outside, and returns how tall it is. Its walls are `inner` where the blocks
    of the building `next_door` stand against them."""
    exterior, site, blocks = outside.exterior, outside.site, outside.blocks
    plain = {"look": 0, "building": index}
    tallest = 0.0
    for block in blocks:
        style = {"look": look_index[block.look], "building": index}
        tallest = max(tallest, add_block(mesh, block, site, looks["looks"][block.look], style, plain, blocks, dressed(block, exterior, site, looks, look_index), next_door, inner))
    for roof in flat_roofs(blocks):
        add_roof(mesh, roof, plain)
        for block in roof.under:
            if block.spec.get("units"):
                add_roof_units(mesh, block.shape.difference(roof.above), roof.top, block.roof, block.spec["units"], site.angle + math.radians(site.turn), plain)
    for panel in outside.panels:
        look = looks["looks"][panel.look]
        # Its back is just inside the wall, where it could only show through the building next door.
        behind = unary_union([b.shape for b in (*blocks, *next_door) if b.bottom <= panel.bottom + 0.5 and b.top + PARAPET_HEIGHT >= panel.top])
        mesh.walls(panel.shape, panel.bottom, panel.top, panel.wall, bay=look["bay"], storey=look["storey"], base=panel.base, hidden=behind, look=look_index[panel.look], building=index)
        mesh.flat(panel.shape, panel.top, panel.roof, **plain)
    for spec in exterior["blocks"]:
        if "panel" not in spec and any(kind in spec for kind in KINDS):
            add_detail(mesh, spec, site, blocks, exterior, looks, look_index, index, ways)
    return tallest


def mistakes(name: str, exterior: dict, looks: dict, parts: set[str]) -> list[str]:
    """What's wrong with one building's exterior, if anything."""
    problems = []
    for spec in [exterior, *exterior["blocks"]]:
        if "look" in spec and spec["look"] not in looks["looks"]:
            problems.append(f"{name} has unknown look {spec['look']!r}")
        for side, own in spec.get("faces", {}).items():
            if side not in SIDES:
                problems.append(f"{name} has no side {side!r}")
            own = own if isinstance(own, str) else own.get("look")
            if own and own not in looks["looks"]:
                problems.append(f"{name} has unknown look {own!r}")
        for osm_id in [*([spec["part"]] if "part" in spec else []), *spec.get("each", ())]:
            if osm_id not in parts:
                problems.append(f"{name} has no OSM part {osm_id}")
        if "ring" in spec and not Polygon(spec["ring"]).is_valid:
            problems.append(f"{name} has a ring that crosses itself, from {spec['ring'][0]}")
        if spec.get("shape", "hip") not in (*SHAPES, "hip", "dome"):
            problems.append(f"{name} has unknown shape {spec['shape']!r}")
    return problems


def validate(exteriors: dict, looks: dict, parts: list[dict], codes: set[str]) -> list[str]:
    """What's wrong with exteriors.json, if anything."""
    problems = [f"unknown building {code}" for code in sorted(set(exteriors) - codes)]
    problems += [f"{code} has no exterior" for code in sorted(codes - set(exteriors))]
    for code, exterior in exteriors.items():
        problems += mistakes(code, exterior, looks, {p["properties"]["osmId"] for p in parts if p["properties"]["code"] == code})
    return problems
