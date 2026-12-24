"""The outside of every bridge, each put together the way bridges.json says it looks."""

from __future__ import annotations

import math

import numpy as np
from arms import polygons
from scene_buildings import WHITE, Block
from scene_mesh import Mesh, mix, rgb
from shapely import affinity, intersection_all
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import substring, unary_union

# How far past the edge of a building the wall that a bridge ends at may be, under an overhang say.
REACH = 8.0
# How far into that wall it goes, so there's no gap where they meet at an angle.
SINK = 0.3
# Glass is set back this far between the solid bands above and below it.
SET_BACK = 0.14
PROUD = 0.06
RIB = 0.9
# A bridge may brush past a building by this many square meters, but not run through one.
BRUSH = 1.5
LEGS = ("blade", "round", "posts", "taper", "steel")


def validate(bridges: dict, looks: dict, connections: list[dict]) -> list[str]:
    """What's wrong with bridges.json, if anything."""
    known = {c["id"]: c["name"] for c in connections if c["kind"] == "bridge"}
    problems = [f"unknown bridge {name}" for name in sorted(set(bridges) - set(known))]
    problems += [f"{known[name]} ({name}) has no design" for name in sorted(set(known) - set(bridges))]
    for name, design in bridges.items():
        if "within" in design:
            continue
        for part in (design, *design.get("with", ())):
            for piece in (*part["bands"], *part.get("windows", ())):
                if "look" in piece and piece["look"] not in looks["looks"]:
                    problems.append(f"{name} has unknown look {piece['look']!r}")
        if design.get("legs", {}).get("kind", "round") not in LEGS:
            problems.append(f"{name} has unknown legs {design['legs']['kind']!r}")
    return problems


def walls_across(blocks: list[Block], bottom: float, top: float):
    """Where there's building all the way from one height to the other."""
    heights = np.linspace(bottom + 0.15, top - 0.15, 5)
    return intersection_all([unary_union([b.solid(z).buffer(0.01) for b in blocks]) for z in heights])


def reached(line: LineString, walls) -> LineString:
    """The line carried on, at both ends, to the walls it meets, and a little past them."""
    points = [np.array(p[:2]) for p in line.coords]
    for end, before in ((0, 1), (-1, -2)):
        along = points[end] - points[before]
        along /= np.linalg.norm(along)
        steps = (s for s in np.arange(0, REACH, 0.1) if walls.contains(Point(points[end] + along * s)))
        # A corner of it may meet the wall later than its middle does.
        points[end] = points[end] + along * (next(steps, 0) + 2.5)
    return LineString(points)


def body(line: LineString, width: float, bottom: float, top: float, blocks: list[Block]) -> Polygon:
    """What a bridge covers: from wall to wall, whatever angles they're at."""
    near = [b for b in blocks if b.shape.distance(line) < REACH + 3]
    walls = walls_across(near, bottom, top)
    strip = reached(line, walls).buffer(width / 2, cap_style="flat", join_style="mitre")
    free = strip.difference(walls.buffer(-SINK, join_style="mitre"))
    free = free.buffer(-width / 4, join_style="mitre").buffer(width / 4, join_style="mitre").intersection(strip)
    shape = min(polygons(free), key=lambda p: p.distance(line.interpolate(0.5, normalized=True)))
    # Under a roof that curves up past it, it goes on as far as the curve does.
    through = [b.shape for b in near if b.bottom < top - 0.3 and b.peak > bottom + 0.3 and (b.across is None or b.peak < top)]
    clash = unary_union(through).difference(walls.buffer(0.05)).intersection(shape).area
    if clash > BRUSH:
        raise ValueError(f"runs through {clash:.0f} m² of a building, between {bottom:g} and {top:g} m up")
    return shape


def add_bridge(mesh: Mesh, line: LineString, design: dict, looks: dict, look_index: dict[str, int], blocks: list[Block]) -> None:
    """A whole bridge, however many floors it carries, along the part of its line that's outdoors."""
    for part in (design, *design.get("with", ())):
        aside = part.get("aside", 0)
        add_part(mesh, line.parallel_offset(aside) if aside else line, part, looks, look_index, blocks)
    if "legs" in design:
        add_legs(mesh, line, design["legs"], design["bottom"], design["width"], top=design["bottom"] + sum(b["up"] for b in design["bands"]))


def add_part(mesh: Mesh, line: LineString, part: dict, looks: dict, look_index: dict[str, int], blocks: list[Block]) -> None:
    width, z = part["width"], part["bottom"]
    top = z + sum(band["up"] for band in part["bands"])
    shape = body(line, width, z, top, blocks)
    inner = shape.buffer(-SET_BACK, join_style="mitre")

    def clad(around, piece: dict, bottom: float) -> None:
        if "look" not in piece:
            return mesh.walls(around, bottom, bottom + piece["up"], rgb(piece["wall"]))
        look = looks["looks"][piece["look"]]
        mesh.walls(around, bottom, bottom + piece["up"], rgb(piece.get("wall", look["wall"])), bay=piece.get("bay", look["bay"]), storey=piece.get("storey", piece["up"]), base=bottom, look=look_index[piece["look"]])

    for band in part["bands"]:
        glass = "look" in band
        clad(inner if glass else shape, band, z)
        z += band["up"]
        if not glass:
            mesh.flat(shape.difference(inner), z, mix(rgb(band["wall"]), WHITE, 0.25))
    for window in part.get("windows", ()):
        near, far = (d if d >= 0 else line.length + d for d in (window["from"], window["to"]))
        around = substring(line, max(near, 0), min(far, line.length)).buffer(width / 2 + PROUD, cap_style="flat", join_style="mitre")
        clad(around, window, part["bottom"] + window["above"])
        mesh.flat(around.difference(shape), part["bottom"] + window["above"] + window["up"], rgb(window["wall"]))

    roof = part["roof"]
    cover = shape.buffer(roof.get("over", 0), join_style="mitre")
    edge = rgb(roof.get("edge", roof["wall"]))
    mesh.walls(cover, top, top + roof["up"], edge)
    start = len(mesh.vertices)
    mesh.flat(cover, top + roof["up"], rgb(roof["wall"]), **({"look": look_index["ribbed"]} if roof.get("ribbed") else {}))
    if roof.get("ribbed"):
        for i in range(start, len(mesh.vertices)):
            position, normal, color, _, params = mesh.vertices[i]
            mesh.vertices[i] = (position, normal, color, (line.project(Point(position[:2])) / RIB, 0.0), params)


def add_legs(mesh: Mesh, line: LineString, legs: dict, up_to: float, width: float, top: float | None = None) -> None:
    """What a bridge stands on, at shares of the way along it."""
    color, kind = rgb(legs["wall"]), legs["kind"]
    shaded = {"shade": (185, 255)}
    for share in legs["at"]:
        foot = np.array(line.interpolate(share, normalized=True).coords[0])
        ahead = np.array(line.interpolate(min(share * line.length + 0.5, line.length)).coords[0])
        behind = np.array(line.interpolate(max(share * line.length - 0.5, 0)).coords[0])
        along = (ahead - behind) / np.linalg.norm(ahead - behind)
        side, turn = np.array([-along[1], along[0]]), math.degrees(math.atan2(along[1], along[0]))

        def slab(long: float, wide: float) -> Polygon:
            flat = box(-long / 2, -wide / 2, long / 2, wide / 2)
            return affinity.translate(affinity.rotate(flat, turn, origin=(0, 0)), *foot)

        if kind == "blade":
            mesh.walls(slab(0.55, width * 0.8), 0, up_to, color, **shaded)
        elif kind == "round":
            mesh.walls(Point(foot).buffer(0.5, quad_segs=3), 0, up_to, color, **shaded)
        elif kind == "posts":
            for way in (-1, 1):
                mesh.walls(Point(foot + side * way * (width / 2 - 0.45)).buffer(0.24, quad_segs=3), 0, up_to, color, **shaded)
        elif kind == "taper":
            mesh.lean(slab(0.7, width * 0.34), slab(1.9, width * 0.86), 0, up_to, color)
        elif kind == "steel" and top is not None:
            # A frame around the glass: a post on each side, and a brace up to it from the ground.
            for way in (-1, 1):
                post = foot + side * way * (width / 2 + 0.25)
                mesh.tube([(*post, 0.0), (*post, top)], 0.2, color, sides=6)
                mesh.tube([(*(post + along * 2.6), 0.0), (*post, up_to - 0.2)], 0.16, color, sides=6)
