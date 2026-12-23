#!/usr/bin/env python3
"""Traces every floor's halls, doors, stairs and walking lines from the university's floor plans.

    make plans                                  everything, into data/private/plans.geojson
    make plans ARGS="--spaces MC:3"             a picture of one plan's spaces, to choose halls from

The plans must never be published, so they stay in data/private, which git ignores, with the choices
made from them (halls.json) and what this writes. Needs a compiled campus (`make data`) for the
outlines the plans are fitted to.

halls.json has `together`, the buildings that share a sheet; `doors`, the floor a door opens on, by
id, where that isn't the one nearest the ground; and for each building its `floors`, by name, the
`main` one, which is shown first and fitted to the mapped outline (or the `fitted` one is), `with`,
neighbors its sheets also draw, and `stairs` the tracing gets wrong: the `floors` each joins, from
the lowest up, and its `box` (its foot's left and right, then its far right and left) and whether it
`turns`, or the line it goes `along` and its `width` in meters (stairs.Shown).
If it looks different from the upper floor, `above` has the same for that. `none` is the box of a
stair that isn't one, such as some steps within a floor.

A floor has its `sheet`; `scale`, `angle` and `on` (the floor to lay it over) where the fit needs a
hint; `crop` where the sheet has more than the floor on it; `stretch`, across and down the page,
where the building is mapped a little out of shape; `gaps` or `doorway` if it draws doors as gaps
(spaces.split); `cuts`, lines that close a gap; `ways`, lines through doors that the tracing alone
doesn't join, or into the next building; and the fields of halls.Choice. Points are in the pixels of
the --spaces picture, which every floor of a building shares.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, fields
from pathlib import Path

import cv2
import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE.parent / "compiler"))

import connections as connections_module
import halls as halls_module
import network as network_module
import strips
from floors import ordinal
from library import Floor, Library
from lines import attach_lines
from scene_mesh import MapFrame
from spaces import Spaces
from stairs import Shown, Stair, by_hand, stairs_between, walls_inside
from storeys import storey
from tidy import PIXELS_PER_METER

PLANS = REPO / "data/private/floor-plans"
OUTPUT = REPO / "data/private/plans.geojson"
REVIEW = REPO / "build/floor-plans"
COMMENT = "Traced from the University of Waterloo's floor plans."
WORKERS = 6
TILE = 960  # pixels across one floor in a review picture


class Campus:
    """The map the plans are laid on."""

    def __init__(self):
        read = lambda path: json.loads((REPO / path).read_text())
        campus = read("build/CampusBundle/campus.json")
        self.frame = MapFrame(campus["origin"])
        self.outlines = {
            b["code"]: unary_union([self.frame.polygon([p["outline"]]).buffer(0) for p in b["parts"]])
            for b in campus["buildings"]
        }
        # Where the plans show a door on another floor than the map says.
        settings = json.loads((PLANS / "halls.json").read_text())
        self.doors = settings.get("doors", {})
        self.lines = read("data/campus/lines.geojson")["features"]
        issues: list = []
        self.connections = connections_module.apply_overrides(
            connections_module.base_connections(read("data/osm/connections.geojson")["features"]),
            read("data/campus/connections.json"),
            set(self.outlines),
            issues,
        )
        attach_lines(self.connections, self.lines, issues)
        if issues:
            raise SystemExit("\n".join(f"{i.severity}: {i.message}" for i in issues))

    def points(self, coordinates) -> list[tuple[float, float]]:
        return [self.frame.point(p) for p in coordinates]

    def lonlat(self, point) -> list[float]:
        x, y = point[:2]
        latitude = math.degrees(2 * math.atan(math.exp(y / self.frame.scale + self.frame.y0)) - math.pi / 2)
        return [round(self.frame.lon0 + math.degrees(x / self.frame.scale), 7), round(latitude, 7)]

    def crossings(self) -> tuple[list[dict], list[dict]]:
        """Every bridge and tunnel, and every link, once for each pair of floors it joins."""
        bridges, links = [], []
        for connection in self.connections:
            if connection["closed"]:
                continue
            ends = connection["ends"]
            for index in range(max(len(end["floors"]) for end in ends)):
                level = lambda end: (ends[end]["building"], ends[end]["floors"][index]) if end is not None and index < len(ends[end]["floors"]) else None
                if connection["kind"] == "link":
                    links.append({"ends": (level(0), level(1))})
                for path in connection["paths"]:
                    points = self.points(path["points"])
                    bridges.append({"points": points, "ends": (level(path["from"]), level(path["to"])), "name": connection["name"]})
        return bridges, links


@dataclass
class Traced:
    """A building, as its plans draw it."""

    code: str
    floors: dict[str, halls_module.Traced]
    storeys: dict[str, list[Polygon]]
    stairs: list[Stair]
    ways: dict[str, list]  # on the map
    pictures: dict[str, Picture]


class Picture:
    """A plan to draw the result on, for checking by eye."""

    def __init__(self, floor: Floor, spaces: Spaces):
        image = np.full((*spaces.walls.shape, 3), 255, np.uint8)
        image[spaces.walls > 0] = 170
        zoom = TILE / max(image.shape[:2])
        image = cv2.resize(image, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_AREA)
        below, beside = TILE - image.shape[0], TILE - image.shape[1]
        self.image = cv2.copyMakeBorder(image, 0, below, 0, beside, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        self.origin, self.scale, self.title = spaces.origin, zoom * PIXELS_PER_METER, str(floor)

    def pixels(self, points) -> np.ndarray:
        return np.round((np.array(points)[:, :2] - self.origin) * [self.scale, -self.scale]).astype(np.int32)

    def drawn(self, name: str, traced: halls_module.Traced, storeys, stairs: list[Stair], lines: list[list]) -> np.ndarray:
        """Halls in green with red walls, pink doors and blue open edges; partitions in purple;
        stairs up in orange and down in blue; walking lines in black; the storey's edge in gray."""
        shaded = np.full_like(self.image, 255)
        for hall in traced.halls:
            cv2.fillPoly(shaded, [self.pixels(ring.coords) for ring in (hall.exterior, *hall.interiors)], (205, 240, 205))
        image = np.minimum(self.image, shaded)
        for shape in traced.standing:
            cv2.fillPoly(image, [self.pixels(shape.exterior.coords)], (200, 60, 120))
        draw = lambda points, color, width, loop=False: cv2.polylines(image, [self.pixels(points)], loop, color, width, cv2.LINE_AA)
        for shape in storeys:
            draw(shape.exterior.coords, (120, 120, 120), 1)
        for line in lines:
            draw(line, (0, 0, 0), 1)
        for stair in stairs:
            color = (0, 120, 255) if stair.lower == name else (255, 120, 0)
            draw(stair.box_on(name), color, 2, True)
            draw(stair.path, color, 2)
        for hall in traced.halls:
            for ring in (hall.exterior, *hall.interiors):
                draw(ring.coords, (0, 0, 220), 2)
        for shapes, color in ((traced.doors, (255, 0, 200)), (traced.open, (200, 200, 0))):
            for shape in shapes:
                draw(shape.coords, color, 4)
        return cv2.putText(image, self.title, (10, TILE - 14), 0, 1, (160, 0, 0), 2, cv2.LINE_AA)


def shown(hint: dict, place) -> Shown:
    """How halls.json says a floor shows a stair."""
    if "along" in hint:
        line = place(hint["along"])
        return Shown(tuple(strips.outline(line, hint["width"]).exterior.coords)[:-1], False, line, hint["width"])
    return Shown(place(hint["box"]), hint["turns"])


def trace_building(job: tuple[str, dict[str, Spaces], dict, object, list]) -> Traced:
    """All of a building's floors at once, since a stair is only one where two floors draw it."""
    code, spaces, settings, outline, by_eye = job
    own = {field.name for field in fields(halls_module.Choice)}
    names = sorted(spaces, key=ordinal)
    try:
        choices = {n: halls_module.Choice(**{k: v for k, v in settings[n].items() if k in own}) for n in names}
        found = {n: halls_module.read(spaces[n], choices[n]) for n in names}
        place = lambda points: tuple(halls_module.on_map(spaces[names[0]], points))
        pairs = [(lower, upper, stair) for stair in by_eye for lower, upper in zip(stair["floors"], stair["floors"][1:])]
        known = [
            by_hand(lower, upper, shown(stair, place), shown(stair["above"], place) if "above" in stair else None)
            for lower, upper, stair in pairs
            if "none" not in stair
        ]
        none = [(lower, Polygon(place(stair["none"]))) for lower, _, stair in pairs if "none" in stair]
        stairs = stairs_between([(n, found[n].flights) for n in names], lambda name, box: walls_inside(spaces[name], box), known, none)
        on = {n: [s for s in stairs if n in (s.lower, s.upper)] for n in names}
        shafts = {n: [Polygon(s.box_on(n)) for s in on[n]] for n in names}
        before = {n: [s.before(n, halls_module.BEFORE) for s in on[n]] for n in names}
        clear = {n: [s.before(n, halls_module.CLEAR, halls_module.BESIDE) for s in on[n]] for n in names}
        spaces = {n: halls_module.around_stairs(spaces[n], shafts[n] + before[n]) for n in names}
        traced = {n: halls_module.shape(spaces[n], choices[n], found[n], shafts[n], before[n], clear[n]) for n in names}
        for lower, upper in zip(names, names[1:]):
            traced[lower].standing = halls_module.not_overhead(traced[lower].standing, traced[upper].voids)
        return Traced(
            code,
            traced,
            {n: storey(spaces[n], outline, settings[n].get("whole", False), settings[n].get("roof", ())) for n in names},
            stairs,
            {n: [halls_module.on_map(spaces[n], way) for way in settings[n].get("ways", ())] for n in names},
            {n: Picture(Floor(code, n), spaces[n]) for n in names},
        )
    except ValueError as problem:
        raise ValueError(f"{code}: {problem}") from None


def picture_of_spaces(spaces: Spaces) -> np.ndarray:
    """Each space in its own color with a grid of picture pixels over it, to read points off."""
    colors = np.random.default_rng(3).integers(150, 250, (len(spaces.area), 3)).astype(np.uint8)
    colors[0] = 255
    image = colors[spaces.labels]
    image[(spaces.labels == 0) & (spaces.inside > 0)] = 225
    image[spaces.stairs > 0] = (60, 120, 255)
    image[spaces.walls > 0] = 60
    image = cv2.resize(image, None, fx=spaces.zoom, fy=spaces.zoom, interpolation=cv2.INTER_AREA)
    for at in range(100, 1000, 100):
        cv2.line(image, (at, 0), (at, image.shape[0]), (200, 0, 200), 1)
        cv2.line(image, (0, at), (image.shape[1], at), (200, 0, 200), 1)
        cv2.putText(image, str(at), (at + 2, 12), 0, 0.4, (200, 0, 200), 1, cv2.LINE_AA)
        cv2.putText(image, str(at), (2, at - 2), 0, 0.4, (200, 0, 200), 1, cv2.LINE_AA)
    return image


def features(campus: Campus, buildings: list[Traced], lines: dict[tuple[str, str], list[list]], mains: dict[str, str]) -> list[dict]:
    """plans.geojson's features, without the scraps of hall that no line reaches."""
    # Lines that end on a bridge end exactly where the map has it.
    exact = {
        tuple(np.round(campus.frame.point(p), 3)): p
        for f in campus.lines
        if f["properties"]["kind"] != "corridor"
        for p in f["geometry"]["coordinates"]
    }
    place = lambda p: exact.get(tuple(np.round(p[:2], 3))) or campus.lonlat(p)
    found = []

    def add(kind: str, shape: str, coordinates, code: str, **properties) -> None:
        geometry = {"type": shape, "coordinates": coordinates}
        found.append({"type": "Feature", "properties": {"kind": kind, "code": code, **properties}, "geometry": geometry})

    rings = lambda polygon: [[campus.lonlat(p) for p in ring.coords] for ring in (polygon.exterior, *polygon.interiors)]
    for building in buildings:
        code = building.code
        for name, traced in building.floors.items():
            own = lines.get((code, name), [])
            walked = unary_union([LineString(line) for line in own])
            halls = [h for h in traced.halls if h.distance(walked) < 0.3]
            whole = unary_union(halls).buffer(0.1)
            main = {"main": True} if mains[code] == name else {}
            for shape in building.storeys[name]:
                add("storey", "Polygon", rings(shape), code, floor=name, **main)
            for shape in halls:
                add("hall", "Polygon", rings(shape), code, floor=name)
            for shape in traced.standing:
                if whole.intersects(shape):
                    add("standing", "Polygon", rings(shape), code, floor=name)
            for shape in traced.voids:
                if whole.distance(shape) < 1:
                    add("void", "Polygon", rings(shape), code, floor=name)
            for kind, edges in (("door", traced.doors), ("open", traced.open)):
                for edge in edges:
                    if whole.distance(edge) < 0.1:
                        add(kind, "LineString", [campus.lonlat(p) for p in edge.coords], code, floor=name)
            for line in own:
                points = [place(p) for p in line]
                points = [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
                if len(points) > 1:
                    add("corridor", "LineString", points, code, floor=name)
        for stair in building.stairs:
            box = [campus.lonlat(p) for p in stair.box]
            path = [[*campus.lonlat(np.round(p[:2], 3)), round(p[2], 3)] for p in stair.path]  # rounded as the lines are
            ends = {"from": stair.lower, "to": stair.upper, "turns": stair.turns}
            line = lambda s: {"along": [campus.lonlat(p) for p in s.along], "width": s.width} if s.along else {}
            above = {"above": {"box": [campus.lonlat(p) for p in stair.above.box], "turns": stair.above.turns, **line(stair.above)}} if stair.above else {}
            add("stairs", "Polygon", [[*box, box[0]]], code, **ends, path=path, **line(stair), **above)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--spaces", metavar="CODE:FLOOR", help="only draw this floor's spaces, to choose halls from")
    chosen = parser.parse_args().spaces
    if not (PLANS / "halls.json").exists():
        print(f"No {(PLANS / 'halls.json').relative_to(REPO)}: the floor plans aren't on this computer.", file=sys.stderr)
        return 1
    campus = Campus()
    library = Library(PLANS, REVIEW / "cache", campus.outlines)
    floors = library.floors()
    if chosen:
        floors = [f for f in floors if f"{f.code}:{f.name}" == chosen]
        if not floors:
            print(f"halls.json has no {chosen}.", file=sys.stderr)
            return 1

    with ProcessPoolExecutor(WORKERS) as pool:
        spaces = library.load(pool, floors)
        if chosen:
            picture = REVIEW / f"spaces-{chosen.replace(':', '-')}.png"
            cv2.imwrite(str(picture), picture_of_spaces(spaces[floors[0]]))
            print(picture.relative_to(REPO))
            return 0
        jobs = [
            (code, {f.name: spaces[f] for f in floors if f.code == code}, own["floors"], campus.outlines[code], own.get("stairs", []))
            for code, own in library.settings.items()
        ]
        buildings = list(pool.map(trace_building, jobs))

    bridges, links = campus.crossings()
    stairs = [
        {
            "points": [p[:2] for p in stair.path],
            "boxes": tuple(Polygon(stair.box_on(floor)) for floor in (stair.lower, stair.upper)),
            "ends": ((b.code, stair.lower), (b.code, stair.upper)),
            "name": f"{network_module.STAIR} between {stair.lower} and {stair.upper}",
        }
        for b in buildings
        for stair in b.stairs
    ]
    traced = {(b.code, name): floor for b in buildings for name, floor in b.floors.items()}
    ways = {(b.code, name): found for b in buildings for name, found in b.ways.items()}
    mapped = [LineString(campus.points(f["geometry"]["coordinates"])) for f in campus.lines if f["properties"]["kind"] == "corridor"]
    lines, notes = network_module.network(traced, campus.outlines, mapped, bridges, links, stairs, ways)

    mains = {code: own["main"] for code, own in library.settings.items()}
    found = features(campus, buildings, lines, mains)
    OUTPUT.write_text(json.dumps({"type": "FeatureCollection", "comment": COMMENT, "doors": campus.doors, "features": found}, separators=(",", ":")))
    for b in buildings:
        tiles = [
            b.pictures[name].drawn(name, floor, b.storeys[name], [s for s in b.stairs if name in (s.lower, s.upper)], lines.get((b.code, name), []))
            for name, floor in b.floors.items()
        ]
        tiles += [np.full_like(tiles[0], 255)] * (len(tiles) % 2)
        cv2.imwrite(str(REVIEW / f"{b.code}.png"), np.vstack([np.hstack(tiles[i : i + 2]) for i in range(0, len(tiles), 2)]))
    print("\n".join(notes))
    kinds = {kind: sum(f["properties"]["kind"] == kind for f in found) for kind in ("corridor", "hall", "stairs", "door")}
    print(
        f"{len(buildings)} buildings, {len(floors)} floors: {kinds['corridor']} walking lines, {kinds['hall']} halls, "
        f"{kinds['stairs']} stairs and {kinds['door']} doors, into {OUTPUT.relative_to(REPO)}"
    )
    print(f"Check them in {REVIEW.relative_to(REPO)}/CODE.png, then run `make data`.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
