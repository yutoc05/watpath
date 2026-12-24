"""Laurel Creek, sunk between its banks, and the bridges over it, the way creek.json has them.

The ground is painted in layers with no depth between them, so the water and its banks go
down first and everything level is laid around the gap (scene_ground.py)."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np
import shapely
from scene_mesh import MapFrame, Mesh, mix, rgb
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

# How far the water lies below the ground, and how much of the ground beside it slopes down to it.
DEPTH = 1.0
BANK = 1.4
# Around the edge of the water it's shallow, and paler.
SHALLOWS = 0.5
# A walk along the top of the bank keeps this much ground beside it.
VERGE = 0.4
# A bridge may be carried on this far past where OSM ends it, to reach the top of the bank.
REACH = 3.0
# Bushes grow along the top of the banks, about this far apart and from here to there back from them.
BUSH_SPACING = 2.6
BUSHES = (0.2, 2.4)
BUSH_SIZES = (0.55, 1.25)
# Nothing we plant ourselves grows closer than this to a bridge, so it can be seen.
CLEARING = 6.0
RAILS = ("bars", "pickets")
# Where it goes underground: a wall this thick and high, and how much of its width is the hole.
HEADWALL = (0.5, 0.35)
HOLE = 0.55
WHITE = (255, 255, 255)


@dataclass
class Bridge:
    osm_id: str
    line: LineString
    design: dict

    @property
    def deck(self) -> Polygon:
        return self.line.buffer(self.design["width"] / 2, cap_style="flat", join_style="mitre")


@dataclass
class Culvert:
    """Where a stream goes underground, or comes out: the line across it there, seen from the
    water with its left end first."""
    left: np.ndarray
    right: np.ndarray

    @property
    def beyond(self) -> Polygon:
        """The ground behind it, as far as any bank goes."""
        back = np.array([self.left[1] - self.right[1], self.right[0] - self.left[0]])
        back *= 3 * BANK / np.linalg.norm(back)
        wide = self.right - self.left
        return Polygon([self.left - wide, self.right + wide, self.right + wide + back * 2, self.left - wide + back * 2])


@dataclass
class Creek:
    streams: list[LineString] = field(default_factory=list)
    water: object = field(default_factory=Polygon)
    beds: object = field(default_factory=Polygon)
    bridges: list[Bridge] = field(default_factory=list)
    culverts: list[Culvert] = field(default_factory=list)


def validate(creek: dict, landscape: list[dict]) -> list[str]:
    """What's wrong with creek.json, if anything."""
    mapped = lambda kind: {f["properties"]["osmId"] for f in landscape if f["properties"]["kind"] == kind}
    problems = [f"no stream {osm_id} in OSM" for osm_id in (*creek["streams"], *creek["beds"]) if osm_id not in mapped("stream")]
    problems += [f"{osm_id} isn't drawn, so it has no culvert" for osm_id in (*creek["culverts"]["from"], *creek["culverts"]["into"]) if osm_id not in creek["streams"]]
    problems += [f"no bridge {osm_id} over a stream in OSM" for osm_id in creek["bridges"] if osm_id not in mapped("bridge")]
    problems += [f"the bridge {osm_id} has no design" for osm_id in sorted(mapped("bridge") - set(creek["bridges"]))]
    problems += [f"{osm_id} has unknown rails {design['rail']['kind']!r}" for osm_id, design in creek["bridges"].items() if design["rail"]["kind"] not in RAILS]
    return problems


def smoothed(line: LineString, times: int = 2) -> LineString:
    """The line with its corners rounded off, from the same start to the same end."""
    points = np.array(line.coords)
    for _ in range(times):
        near, far = points[:-1] * 0.75 + points[1:] * 0.25, points[:-1] * 0.25 + points[1:] * 0.75
        points = np.vstack([points[:1], np.stack([near, far], axis=1).reshape(-1, 2)[1:-1], points[-1:]])
    return LineString(points)


def flowing(line: LineString, width) -> Polygon:
    """A stream along `line`, as wide as `width` says, or from one width to another on its way
    down, a little more here and a little less there."""
    start, end = width if isinstance(width, list) else (width, width)
    steps = max(2, round(line.length / 2))
    circles = []
    for i in range(steps + 1):
        spot = line.interpolate(i / steps, normalized=True)
        ripple = 0.09 * math.sin(spot.x * 0.21 + spot.y * 0.13) + 0.06 * math.sin(spot.x * 0.09 - spot.y * 0.31)
        circles.append(spot.buffer((start + (end - start) * i / steps) * (1 + ripple) / 2, quad_segs=4))
    return unary_union([MultiPoint([*a.exterior.coords, *b.exterior.coords]).convex_hull for a, b in zip(circles, circles[1:])])


def read(creek: dict, landscape: list[dict], frame: MapFrame) -> Creek:
    lines = {f["properties"]["osmId"]: frame.line(f["geometry"]["coordinates"]) for f in landscape if f["properties"]["kind"] in ("stream", "bridge")}
    streams = {osm_id: smoothed(lines[osm_id]) for osm_id in creek["streams"]}
    water = unary_union([flowing(line, creek["streams"][osm_id]) for osm_id, line in streams.items()])
    beds = unary_union([flowing(smoothed(lines[osm_id]), width) for osm_id, width in creek["beds"].items()])
    bridges = [Bridge(osm_id, lines[osm_id], design) for osm_id, design in creek["bridges"].items()]
    culverts = [culvert(streams[osm_id], widest(creek["streams"][osm_id], 0)) for osm_id in creek["culverts"]["from"]]
    culverts += [culvert(streams[osm_id].reverse(), widest(creek["streams"][osm_id], -1)) for osm_id in creek["culverts"]["into"]]
    return Creek(list(streams.values()), water, beds, bridges, culverts)


def widest(width, end: int) -> float:
    return width[end] if isinstance(width, list) else width


def culvert(line: LineString, width: float) -> Culvert:
    """The one that `line` leads away from."""
    start, ahead = np.array(line.coords[0]), np.array(line.interpolate(3).coords[0])
    along = (ahead - start) / np.linalg.norm(ahead - start)
    half = np.array([-along[1], along[0]]) * (width / 2 + BANK)
    return Culvert(start - half, start + half)


def crossed(creek: Creek, landscape: list[dict], frame: MapFrame) -> list[str]:
    """The ways that would walk into the water, having no bridge."""
    streams = unary_union(creek.streams)
    return [
        f["properties"]["osmId"] for f in landscape
        if f["properties"]["kind"] in ("path", "steps", "service", "road", "rail") and frame.line(f["geometry"]["coordinates"]).crosses(streams)
    ]


def banks(creek: Creek, ponds, paved, built) -> tuple[object, object]:
    """The water, ponds included, and the gap in the ground that it and its banks lie in. What's
    `paved` stays, other than where a bridge takes over from it. So does the ground under what's
    `built`, unless the creek runs right through, as it does under a walkway."""
    decks = unary_union([bridge.line.buffer(bridge.design["width"] / 2 + BANK, cap_style="flat") for bridge in creek.bridges])
    solid = unary_union([paved.difference(decks), built.difference(creek.water.buffer(BANK * 2)), *(culvert.beyond for culvert in creek.culverts)])
    # Where the creek runs into a pond, the bank turns the corner in a curve.
    wet = unary_union([creek.water, ponds]).buffer(BANK).buffer(-BANK)
    wet = wet.difference(solid.buffer(VERGE, join_style="mitre")).simplify(0.06)
    wet = unary_union([p for p in shapely.get_parts(wet) if p.area > 4])
    return wet, wet.buffer(BANK, quad_segs=4).difference(solid).simplify(0.06)


def add_water(mesh: Mesh, wet, gap, colors: dict) -> None:
    water = rgb(colors["water"])
    mesh.flat(gap, -DEPTH, water)
    mesh.flat(wet.difference(wet.buffer(-SHALLOWS)), -DEPTH, mix(water, WHITE, 0.38))
    top, foot = rgb(colors["bank"]), rgb(colors["bankFoot"])
    for piece in shapely.get_parts(gap.difference(wet)):
        for triangle in shapely.constrained_delaunay_triangles(piece).geoms if piece.geom_type == "Polygon" else ():
            for corner in list(orient(triangle).exterior.coords)[:3]:
                low = wet.distance(Point(corner)) < 0.02
                mesh.indices.append(mesh.vertex((*corner[:2], -DEPTH if low else 0.0), (0, 0, 1), foot if low else top))


def around_bridges(creek: Creek):
    return unary_union([bridge.line for bridge in creek.bridges]).buffer(CLEARING)


def plant_bushes(creek: Creek, gap) -> list[tuple[Point, float]]:
    """Where bushes grow along the banks, and how big each one is."""
    rng = random.Random(3)
    crossing = around_bridges(creek)
    bushes = []
    for line in creek.streams:
        for i in range(int(line.length / BUSH_SPACING)):
            for side in (-1, 1):
                along = (i + rng.random()) * BUSH_SPACING
                here, ahead = (np.array(line.interpolate(d).coords[0]) for d in (along, along + 0.5))
                across = np.array([here[1] - ahead[1], ahead[0] - here[0]]) * side
                if not np.linalg.norm(across) > 0:
                    continue
                ray = LineString([here, here + across / np.linalg.norm(across) * 14])
                edge = ray.intersection(gap)
                spot = ray.interpolate(edge.length + rng.uniform(*BUSHES))
                if edge.geom_type == "LineString" and not crossing.contains(spot):
                    bushes.append((spot, rng.uniform(*BUSH_SIZES)))
    return bushes


def add_bridges(ground: Mesh, standing: Mesh, creek: Creek, gap) -> None:
    """Each bridge: its deck, level with the ground so walks run straight onto it, and what
    stands on its edges and shows below them."""
    for bridge in creek.bridges:
        bridge.line = spanning(bridge, gap)
        design, deck = bridge.design, bridge.deck
        color = rgb(design["deck"])
        ground.flat(deck, 0, color)
        if joints := design.get("joints"):
            count = max(1, round(bridge.line.length / joints["every"]))
            for i in range(1, count):
                near, far = ((i / count) * bridge.line.length + d for d in (-joints["wide"] / 2, joints["wide"] / 2))
                seam = LineString([bridge.line.interpolate(near), bridge.line.interpolate(far)])
                ground.flat(seam.buffer(design["width"] / 2, cap_style="flat"), 0, rgb(joints["color"]))
        edge = design["edge"]
        for side in (-1, 1):
            out = bridge.line.offset_curve(side * (design["width"] / 2 - edge["wide"] / 2))
            strip = out.buffer(edge["wide"] / 2, cap_style="flat", join_style="mitre")
            standing.walls(strip, 0, edge["up"], rgb(edge["wall"]))
            standing.flat(strip, edge["up"], mix(rgb(edge["wall"]), WHITE, 0.2))
            # Below the ground it only shows over the water. Anywhere else it would be drawn over the lawn.
            under = bridge.line.offset_curve(side * design["width"] / 2).intersection(gap)
            for piece in shapely.get_parts(under):
                add_side(standing, piece, side, -edge["down"], mix(rgb(edge["wall"]), (0, 0, 0), 0.12))
            add_rail(standing, out, side, design["rail"], edge["up"])


def add_culverts(standing: Mesh, creek: Creek, color) -> None:
    """A concrete wall across the end of the water, with a dark hole in it."""
    thick, high = HEADWALL
    dark = mix(color, (18, 26, 38), 0.86)
    for culvert in creek.culverts:
        wide = culvert.right - culvert.left
        back = np.array([-wide[1], wide[0]]) / np.linalg.norm(wide) * thick
        top = Polygon([culvert.left, culvert.right, culvert.right + back, culvert.left + back])
        standing.walls(top, 0, high, color)
        standing.flat(top, high, mix(color, WHITE, 0.25))
        add_side(standing, LineString([culvert.left, culvert.right]), -1, -DEPTH, mix(color, (0, 0, 0), 0.1))
        out = -back / thick * 0.03
        edge = (1 - HOLE) / 2
        add_side(standing, LineString([culvert.left + wide * edge + out, culvert.right - wide * edge + out]), -1, -DEPTH, dark, top=-0.12)


def spanning(bridge: Bridge, gap) -> LineString:
    """The bridge's line, carried on at both ends to the top of the bank."""
    points = [np.array(p) for p in bridge.line.coords]
    for end, before in ((0, 1), (-1, -2)):
        along = (points[end] - points[before]) / np.linalg.norm(points[end] - points[before])
        half = np.array([-along[1], along[0]]) * bridge.design["width"] / 2
        for step in np.arange(0, REACH, 0.2):
            foot = points[end] + along * step
            if not LineString([foot - half, foot + half]).intersects(gap):
                points[end] = foot
                break
        else:
            raise ValueError(f"creek.json: {bridge.osm_id} ends in the water")
    return LineString(points)


def add_side(mesh: Mesh, line: LineString, side: int, bottom: float, color, top: float = 0.0) -> None:
    """A wall below the ground that shows from one side: the left of the line, or the right with
    -1. The ground would hide the other side, but it hides nothing that's drawn after it."""
    for a, b in zip(line.coords, line.coords[1:]):
        a, b = (a, b) if side < 0 else (b, a)
        length = math.dist(a, b)
        normal = ((b[1] - a[1]) / length, (a[0] - b[0]) / length, 0)
        corners = [mesh.vertex((*p, z), normal, color) for p, z in ((a, bottom), (b, bottom), (b, top), (a, top))]
        mesh.indices += [corners[i] for i in (0, 1, 2, 0, 2, 3)]


def add_rail(mesh: Mesh, line: LineString, side: int, rail: dict, bottom: float) -> None:
    """A rail along one edge of a bridge. Its posts may lean out over the water."""
    height, lean, steel = rail["height"], rail.get("lean", 0.0), rgb(rail["posts"])
    # Positive is to the left of the line.
    leant = lambda share: line.offset_curve(side * lean * share) if lean else line
    at = lambda share, spot, z: (*leant(share).interpolate(spot, normalized=True).coords[0], z)
    posts = max(2, round(line.length / rail["every"]) + 1)
    for i in range(posts):
        spot = min(max(i / (posts - 1), 0.01), 0.99)
        mesh.tube([at(0, spot, bottom), at(1, spot, bottom + height)], rail.get("post", 0.06), steel, sides=5)
    if rail["kind"] == "bars":
        for i in range(rail["bars"]):
            share = (i + 1) / (rail["bars"] + 1) if "top" in rail else (i + 1) / rail["bars"]
            run = leant(share).coords
            mesh.tube([(x, y, bottom + height * share) for x, y in run], rail.get("bar", 0.035), steel, sides=4)
    else:
        count = round(line.length / 0.2)
        for i in range(1, count):
            mesh.tube([at(0, i / count, bottom + 0.1), at(1, i / count, bottom + height)], 0.022, steel, sides=3)
    if top := rail.get("top"):
        cap = leant(1).buffer(top["wide"] / 2, cap_style="flat", join_style="mitre")
        mesh.walls(cap, bottom + height, bottom + height + top["thick"], rgb(top["wall"]))
        mesh.flat(cap, bottom + height + top["thick"], mix(rgb(top["wall"]), WHITE, 0.15))
