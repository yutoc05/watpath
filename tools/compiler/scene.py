"""Builds scene.bin: the 3D campus, outside and in, ready to upload to the GPU.

Inside, every floor of every building is there at its real height, and the app draws the
ones it's showing. So the inside mesh's indices are in runs, and the directory says where
each floor, stair and bridge has its own. Below that floor it draws the outside again, cut off.

The file is a 16-byte header (magic, version, JSON length, zero), a JSON directory, then
raw little-endian buffers, each starting on a 16-byte boundary. SceneFile.swift reads it.
"""

from __future__ import annotations

import json
import struct
from collections import Counter
from dataclasses import dataclass

import numpy as np
import open_floor
import scene_beyond
import scene_bridges
import scene_buildings
import scene_creek
import scene_geese
import scene_ground
import scene_inside
import scene_shell
import scene_train
import surroundings
from issues import Issue
from plans import Floor, Plans
from scene_mesh import MapFrame, Mesh, rgb, toned
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

MAGIC = b"WPSC"
VERSION = 9
STYLES = ("plain", "punched", "ribbon", "curtain", "slits", "waves", "honeycomb", "fins", "seams", "sills", "patchwork", "strips", "piers", "scattered", "reveals")
PATTERNS = ("plain", "checker", "tiles", "planks", "terrazzo", "stripes")
# The interiors that aren't any one faculty's or college's, so the app marks them in gold.
SHARED = ("default", "university")
# Floor patterns follow the wall styles in the shader's numbering.
FLOOR_BASE = 16
# A path under anything lower than this, and higher than that, is blocked by it, unless it only
# grazes a corner.
HEADROOM = 2.4
KNEE = 0.6
GRAZE = 0.5
MIN_RUN = 3.0
MOST_OF_A_ROOF = 0.08
PLAIN_LOOK = {"style": 0, "wall": [255, 255, 255], "trim": [255, 255, 255], "glass": [255, 255, 255], "window": [0, 0]}


def validate(looks: dict, exteriors: dict, parts: list[dict], codes: set[str]) -> list[Issue]:
    issues = [Issue("error", f"exteriors.json: {problem}") for problem in scene_buildings.validate(exteriors, looks, parts, codes)]
    for name, look in looks["looks"].items():
        if look["style"] not in STYLES:
            issues.append(Issue("error", f"looks.json: {name} has unknown style {look['style']!r}"))
    for name, inside in looks["interiors"].items():
        if inside["pattern"] not in PATTERNS:
            issues.append(Issue("error", f"looks.json: interior {name} has unknown pattern {inside['pattern']!r}"))
        if "color" not in inside and name not in SHARED:
            issues.append(Issue("error", f"looks.json: interior {name} has no color for the app to mark its buildings with"))
    for code, dress in looks["buildings"].items():
        if code not in codes:
            issues.append(Issue("error", f"looks.json: unknown building {code}"))
        if dress.get("interior", "default") not in looks["interiors"]:
            issues.append(Issue("error", f"looks.json: {code} has unknown interior {dress['interior']!r}"))
    return issues


def toned_looks(looks: dict) -> dict:
    """The interiors' official colors, toned down to the vibrancy they're shown at."""
    tone = lambda value: toned(value, looks["vibrancy"]) if value.startswith("#") else value
    return {**looks, "interiors": {name: {k: tone(v) for k, v in inside.items()} for name, inside in looks["interiors"].items()}}


def look_table(looks: dict) -> tuple[list[dict], dict[str, int]]:
    """Every look and floor as the shader takes them, and where each one is."""
    table, index = [PLAIN_LOOK], {}
    for name, look in looks["looks"].items():
        index[name] = len(table)
        table.append({"style": STYLES.index(look["style"]), "window": look["window"], **{k: list(rgb(look[k])) for k in ("wall", "trim", "glass")}})
    floors = {**looks["interiors"], **looks["connections"]}
    for name, floor in floors.items():
        index[f"floor:{name}"] = len(table)
        colors = {"wall": list(rgb(floor["floor"])), "trim": list(rgb(floor["floor2"])), "glass": list(rgb(floor["wall"]))}
        table.append({"style": FLOOR_BASE + PATTERNS.index(floor["pattern"]), "window": [0, 0], **colors})
    return table, index


def runs(mesh: Mesh):
    """Marks where each part of a mesh starts and ends in its indices."""
    start = len(mesh.indices)
    while True:
        end = len(mesh.indices)
        yield {"start": start, "count": end - start}
        start = end


def storeys_of(b: dict, outline, plans: Plans, heights: dict, sources: dict, frame: MapFrame) -> dict[str, scene_inside.Storey]:
    """A building's floors as far as anyone knows them: every traced one, or the one it's shown on."""
    code = b["code"]
    traced = plans.of(code)
    shapes = lambda found: [frame.polygon(rings).intersection(outline) for rings in found]
    lines = lambda found: [frame.line(points) for points in found]
    made = {}
    for name in traced or [b["shown"]]:
        floor = plans.floors.get((code, name), Floor())
        covers = unary_union([outline.buffer(0.01).intersection(frame.polygon(rings)) for rings in floor.storey]) if floor.storey else outline
        made[name] = scene_inside.Storey(
            code, b["index"], heights[code, name], covers, bool(traced), sources["looks"]["buildings"].get(code, {}).get("high", scene_inside.WALL),
            halls=shapes(floor.hall), lanes=lines(floor.corridor), doors=lines(floor.door), bare=lines(floor.open), voids=shapes(floor.void),
        )
    for stair in plans.stairs:
        if stair.code == code:
            below = {"box": stair.box, "turns": stair.turns, "along": stair.along, "width": stair.width}
            for storey, shown in ((made[stair.lower].up, below), (made[stair.upper].down, stair.above or below)):
                storey.append(scene_inside.Stair(
                    [frame.point(p) for p in shown["box"]], shown["turns"], heights[code, stair.lower], heights[code, stair.upper],
                    bool(stair.above), [frame.point(p) for p in shown.get("along", ())], shown.get("width", 0.0),
                ))
    for lower, storey in zip(made.values(), list(made.values())[1:]):
        storey.below = lower.z
    for storey_name, storey in made.items():
        if storey.traced:
            # Whatever the storey's edge was read as, its halls and stairs have walls around them. A
            # stair may stand just outside the mapped outline, and so may the floor in front of it.
            wall = scene_inside.OUTER_WALL
            halls = [frame.polygon(rings) for rings in plans.floors[code, storey_name].hall]
            around = unary_union(storey.halls).buffer(wall, join_style="mitre").intersection(outline)
            storey.outline = scene_inside.squared(unary_union([storey.outline, around]), [*storey.up, *storey.down], unary_union(halls))
            within = unary_union([outline, storey.outline])
            storey.halls = [hall.intersection(within) for hall in halls]
    if not traced:
        # Rooms fill a building in. Its halls are left out: a room's edge says nothing about the hall beside it.
        only = made[b["shown"]]
        for feature in sources["rooms"]:
            if feature["properties"].get("code") != code or feature["geometry"]["type"] != "Polygon":
                continue
            kind = feature["properties"]["kind"]
            shape = frame.polygon(feature["geometry"]["coordinates"]).intersection(outline)
            if kind == "stairs" and shape.area > 1.5:
                only.flights.append(shape)
            elif kind == "elevator" and shape.area > 1:
                only.lifts.append(shape)
            elif kind in scene_inside.CLOSED_KINDS:
                only.rooms.append(shape)
    return made


def settle(outlines: dict[str, Polygon], floors_of: dict[str, dict]) -> set[tuple[str, str]]:
    """Leaves no ground to two buildings at once. A floor that's walled in around stairs standing
    past its mapped outline takes that much from the floor next door, or their walls would be
    drawn in the same place. Returns the floors that gave some up."""
    gave = set()
    for code, storeys in floors_of.items():
        for storey in storeys.values():
            past = storey.outline.difference(outlines[code])
            for other, theirs in floors_of.items():
                if other == code or past.is_empty or not past.intersects(outlines[other]):
                    continue
                for name, floor in theirs.items():
                    if abs(floor.z - storey.z) < scene_inside.WALL and floor.outline.intersection(past).area > 0.01:
                        floor.outline = scene_buildings.opened(floor.outline.difference(past.buffer(-0.01)))
                        gave.add((other, name))
    return gave


def standing_on(outlines: dict, storeys: dict[str, dict[str, scene_inside.Storey]]) -> dict[str, tuple[str, object]]:
    """Buildings built over another one, by code: which one, and the ground they share. OSM maps
    both all the way down, as EV3 is over EV2."""
    codes, over = list(outlines), {}
    for i, a in enumerate(codes):
        for b in codes[i + 1:]:
            shared = outlines[a].intersection(outlines[b])
            if shared.area > 5:
                low, high = sorted((a, b), key=lambda code: max(s.z for s in storeys[code].values()))
                over[high] = (low, shared.buffer(0.01, join_style="mitre"))
    return over


def roofs(parts: list[dict], blocks: list, height: float, frame: MapFrame) -> list[float]:
    """How high each of a building's parts stands, since a place may be a tower and the low halls around
    it. What only pokes up from a corner of one doesn't count."""
    if len(parts) == 1:
        return [round(height, 2)]
    found = []
    for part in parts:
        shape = frame.polygon([part["outline"], *part["holes"]])
        tops = [block.peak for block in blocks if block.shape.intersection(shape).area > MOST_OF_A_ROOF * shape.area]
        found.append(round(max(tops, default=height), 2))
    return found


def run_through(landscape: list[dict], blocks: list[scene_buildings.Block], frame: MapFrame) -> list[tuple[str, float, scene_buildings.Block]]:
    """Mapped roads and paths that go in one side of something on the ground and out of another,
    as (id, how far, what it goes through). People walk there, so whatever's above must be open
    underneath. One that ends inside leads to a door or a garage."""
    low = [b for b in blocks if b.bottom < HEADROOM and b.peak > KNEE]
    solid = unary_union([b.shape for b in low]).buffer(-GRAZE)
    found = []
    for feature in landscape:
        if feature["geometry"]["type"] != "LineString" or feature["properties"]["kind"] in ("stream", "bridge"):
            continue
        way = frame.line(feature["geometry"]["coordinates"])
        inside = way.intersection(solid)
        for piece in getattr(inside, "geoms", [inside]):
            if piece.length > MIN_RUN and not {way.coords[0], way.coords[-1]} & {piece.coords[0], piece.coords[-1]}:
                middle = piece.interpolate(0.5, normalized=True)
                found.append((feature["properties"]["osmId"], piece.length, min(low, key=lambda b: b.shape.distance(middle))))
    return found


@dataclass
class Layout:
    """Every floor of every building where it stands on the map, before any of it is drawn."""

    frame: MapFrame
    outlines: dict[str, object]
    walls: dict[str, object]  # the same with plain walls where two buildings meet, for their insides
    built: object  # all of the outlines
    crossings: list[dict]
    storeys: dict[str, dict[str, scene_inside.Storey]]
    over: dict[str, tuple[str, object]]  # what's built over another building, and the ground they share
    beside: dict[str, list[str]]  # the floors of those that stop where the other begins
    outsides: dict[str, scene_buildings.Outside]

    def way_in(self, coordinate: list[float], code: str, name: str) -> list[list[float]] | None:
        """How people get from the halls of a floor to a door, which then has a way through its walls."""
        storey = self.storeys[code][name]
        way = open_floor.way_in(Point(self.frame.point(coordinate)), storey)
        if way is None:
            return None
        points = [self.frame.lonlat(p) for p in way.points]
        storey.ways.append(self.frame.line(points))
        storey.passages.append(way.passage)
        return points


def without_hairs(outline):
    """The outline without what's thinner than a hair: where a bridge's arm was cut off, one may stay,
    and make a building seem to touch the one across."""
    whole = outline.buffer(-0.01, join_style="mitre").buffer(0.01, join_style="mitre")
    return whole if outline.difference(whole.buffer(0.02)).length > 1 else outline


def beside_crossing(levels: list[tuple[str, str]], outlines: dict, storeys: dict):
    """What stands beside a bridge or tunnel at the height it crosses. A floor it meets may be set back
    from its building's outline, and a bridge that runs along it needs its side there."""
    met = {code: storeys[code][name].outline for code, name in levels if name in storeys[code]}
    return unary_union([met.get(code, outline) for code, outline in outlines.items()])


def put_together(campus: dict, buildings: list[dict], sources: dict) -> dict[str, scene_buildings.Outside]:
    """The outside of every building, by code."""
    frame, found = MapFrame(campus["origin"]), {}
    for code, outline in outlines_of(buildings, frame).items():
        found[code] = outside_of(code, outline, buildings, sources, frame)
    return found


def outlines_of(buildings: list[dict], frame: MapFrame) -> dict[str, object]:
    return {b["code"]: without_hairs(unary_union([frame.polygon([p["outline"], *p["holes"]]) for p in b["parts"]])) for b in buildings}


def outside_of(code: str, outline, buildings: list[dict], sources: dict, frame: MapFrame) -> scene_buildings.Outside:
    parts = [f for f in sources["parts"] if f["properties"].get("code") == code]
    parts += [{"properties": {"osmId": p["osmId"]}, "geometry": {"coordinates": [p["outline"], *p["holes"]]}} for b in buildings if b["code"] == code for p in b["parts"]]
    try:
        return scene_buildings.put_together(outline, parts, sources["exteriors"][code], sources["looks"], frame)
    except ValueError as problem:
        raise ValueError(f"exteriors.json: {code}: {problem}") from None


def roofs_over(outsides: dict[str, scene_buildings.Outside], plans: Plans, origin: dict) -> dict[tuple[str, str], float]:
    """How high the roof over every traced floor's halls is, by floor."""
    frame, found = MapFrame(origin), {}
    for (code, name), floor in plans.floors.items():
        halls = unary_union([frame.polygon(rings) for rings in floor.hall])
        if code in outsides and not halls.is_empty and (roof := scene_shell.roof_over(halls, outsides[code].blocks)) is not None:
            found[code, name] = roof
    return found


def lay_out(campus: dict, buildings: list[dict], crossings: list[dict], plans: Plans, heights: dict, sources: dict, outsides: dict[str, scene_buildings.Outside]) -> Layout:
    frame = MapFrame(campus["origin"])
    outlines = outlines_of(buildings, frame)
    built = unary_union(list(outlines.values()))
    for crossing in crossings:
        crossing["lines"] = [scene_inside.reaching(frame.line(points), built) for points in crossing["paths"]]
    floors_of = {b["code"]: storeys_of({**b, "index": index}, outlines[b["code"]], plans, heights, sources, frame) for index, b in enumerate(buildings)}
    over, standing = standing_on(outlines, floors_of), {}
    # What two buildings share is one plain wall, on all of their floors and in both of their outsides.
    walls = dict(outlines)
    ends_of_bridges = [Point(end) for c in crossings for line in c["lines"] for end in (line.coords[0], line.coords[-1])]
    open_floor.share_plain_walls(walls, floors_of, {frozenset((high, low)) for high, (low, _) in over.items()}, ends_of_bridges)
    for code, wall in walls.items():
        if wall.symmetric_difference(outlines[code]).area > 0.1:
            outsides[code] = outside_of(code, wall, buildings, sources, frame)
    for code, storeys in floors_of.items():
        for name, storey in storeys.items():
            bridges = [(line, width) for c in crossings if (code, name) in c["levels"] for line, width in zip(c["lines"], c["widths"])]
            scene_shell.end_at_walls(storey, outsides[code], bridges)
    gave = settle(walls, floors_of)
    # Where a line of one building ends right at a line of another, people walk from one into the other.
    ends = Counter((end, code) for code, storeys in floors_of.items() for storey in storeys.values() for end in {p for line in storey.lanes for p in (line.coords[0], line.coords[-1])})
    shared = {end for end, uses in Counter(end for end, _ in ends).items() if uses > 1}
    for code, storeys in floors_of.items():
        outline = walls[code]
        # Its lowest floors stop where the building it stands on begins.
        below, ground = over.get(code, (None, Polygon()))
        beside = standing[code] = [name for name in storeys if below and storeys[name].z < max(s.z for s in floors_of[below].values()) + 1]
        for name in beside:
            storeys[name].outline = storeys[name].outline.difference(ground)
        next_door = unary_union([o for other, o in walls.items() if other != code])
        for name, storey in storeys.items():
            meets = [c for c in crossings if (code, name) in c["levels"] or (not storey.traced and code in dict(c["levels"]))]
            tips = [(line, width, Point(end)) for c in meets for line, width in zip(c["lines"], c["widths"]) for end in (line.coords[0], line.coords[-1])]
            tips = [(line, width, end) for line, width, end in tips if outline.distance(end) < 1.0]
            if storey.traced:
                storey.outline = open_floor.walled(storey, next_door, [end for *_, end in tips])
            halls = unary_union([*storey.halls, *(s.shape for s in (*storey.up, *storey.down))])
            storey.openings = [scene_inside.opening(outline, end, width, halls) for _, width, end in tips]
            storey.mouths = [scene_inside.mouth(outline, line, width, end) for line, width, end in tips]
            storey.links = [line for c in meets for line in c["lines"] if line.intersects(storey.outline)]
            # Where a corridor runs on into the building next door, the wall between them opens.
            edge = storey.outline if name in beside or (code, name) in gave else outline
            for line in storey.lanes:
                crossing = line.intersection(edge.boundary)
                spots = [p for p in getattr(crossing, "geoms", [crossing]) if p.geom_type == "Point"]
                spots += [Point(p) for p in (line.coords[0], line.coords[-1]) if p in shared and edge.boundary.distance(Point(p)) < scene_inside.OPENING_DEPTH]
                spots = [p for p in spots if p.distance(next_door) < scene_inside.OPENING_DEPTH]
                storey.openings += [scene_inside.opening(edge, p, scene_inside.CORRIDOR_WIDTH, halls) for p in spots]
            if storey.traced:
                storey.free = open_floor.gathered(storey)
                storey.voids = open_floor.plain_voids(storey)
                storey.lanes = open_floor.straightened(storey)
                plans.floors[code, name].corridor = [[frame.lonlat(p) for p in line.coords] for line in storey.lanes]
    # What's built over a building covers it from outside.
    for code, (below, _) in over.items():
        outsides[below] = outside_of(below, walls[below].difference(walls[code]), buildings, sources, frame)
    return Layout(frame, outlines, walls, built, crossings, floors_of, over, standing, outsides)


def build_scene(
    campus: dict,
    buildings: list[dict],
    doors: list[dict],
    layout: Layout,
    corridors: list,
    entries: list[tuple[str, str, list]],
    plans: Plans,
    sources: dict,
) -> tuple[bytes, dict]:
    """`entries` are the ways from doors to corridors, each on its floor, in buildings with no plan."""
    frame, outlines, built, crossings = layout.frame, layout.outlines, layout.built, layout.crossings
    looks = sources["looks"]
    table, look_index = look_table(looks)
    patch = frame.polygon([campus["boundary"], *campus.get("leftOut", ())])

    # OSM maps some bridges as buildings of their own, which would cover the ones drawn here.
    spans = unary_union([line.buffer(width / 2) for c in crossings for line, width in zip(c["lines"], c["widths"])])
    ways = unary_union([line.buffer(sources["bridges"].get(c["id"], {}).get("width", 0) / 2) for c in crossings if c["kind"] == "bridge" for line in c["lines"]])
    tunnels = unary_union([scene_inside.strip(line, width + 0.8) for c in crossings if c["z"] < -0.3 for line, width in zip(c["lines"], c["widths"])])
    ground, outside, around, inside = Mesh(), Mesh(), Mesh(), Mesh()
    found = surroundings.mapped(sources["surroundings"], patch, built, spans, frame)
    others, paving, undescribed = surroundings.add_surroundings(around, outside, sources["scenery"], found, built, looks, look_index, frame)
    ours, planted = surroundings.add_grounds(sources["scenery"]["grounds"], frame)
    for kind, shapes in ours.items():
        paving.setdefault(kind, []).extend(shapes)

    flat_lines = [frame.line(c) for c in corridors]
    directory, sourcing, blocks, apart = [], {}, [], []
    run, body = runs(inside), runs(outside)
    next(run), next(body)
    floors_of = layout.storeys
    for index, b in enumerate(buildings):
        code, outline = b["code"], outlines[b["code"]]
        own, next_door = layout.outsides[code].blocks, [block for other, o in layout.outsides.items() if other != code for block in o.blocks]
        inner = rgb(scene_inside.colors(code, looks)[1]["wall"])
        height = scene_buildings.add_outside(outside, index, layout.outsides[code], looks, look_index, ways, next_door, inner)
        from_outside = next(body)
        blocks += own
        apart.append(own)
        storeys = floors_of[code]
        names = list(storeys)
        _, shared = layout.over.get(code, (None, Polygon()))
        beside = layout.beside[code]
        next_door = unary_union([o for other, o in layout.walls.items() if other != code])
        for name, storey in storeys.items():
            if storey.traced:
                storey.free = open_floor.with_passages(storey)
            else:
                storey.lanes = [line for line in flat_lines if line.intersection(outline).length > 0.5]
                storey.ways = [frame.line(points) for owner, floor, points in entries if (owner, floor) == (code, name)]
                storey.entrances = [Point(way.coords[-1]) for way in storey.ways] + [Point(frame.point(d["coordinate"])) for d in doors if d["building"] == code]

        floors = []
        for name, storey in storeys.items():
            sourcing[code] = scene_inside.add_storey(inside, storey, looks, look_index)
            scene_inside.add_cover(inside, storey, unary_union([next_door, tunnels]))
            passing = [scene_inside.strip(line, width) for c in crossings if abs(c["z"] - storey.z) < 0.5 for line, width in zip(c["lines"], c["widths"])]
            # A building over another is only its own from where that one ends.
            others_ground = unary_union([next_door, shared]) if name in beside else next_door.difference(shared)
            scene_shell.add_cut(inside, storey, layout.outsides[code], unary_union([others_ground, *passing]), looks, look_index)
            for stair in (*storey.up, *storey.down):
                if stair.apart:
                    scene_inside.add_stair(inside, stair, index, looks, up=stair in storey.up)
            floors.append({"name": name, "z": storey.z, "own": next(run)})
        stairs = []
        for name, storey in storeys.items():
            shared = [stair for stair in storey.up if not stair.apart]
            for stair in shared:
                scene_inside.add_stair(inside, stair, index, looks)
            if shared:
                stairs.append({"from": names.index(name), **next(run)})
        directory.append({"code": code, "height": round(height, 2), "roofs": roofs(b["parts"], own, height, frame), "shown": names.index(b["shown"]), "outside": from_outside, "floors": floors, "stairs": stairs})

    for osm_id, length, block in run_through(sources["landscape"], [*blocks, *others], frame):
        raise ValueError(f"{osm_id} runs {length:.0f} m through a block that stands on the ground: {json.dumps(block.spec)}")

    # Buildings darken the ground they stand on, but not what's only underneath them.
    standing = unary_union([b.shape for b in blocks if b.bottom < 0.5])
    raised = unary_union([b.shape for b in blocks if b.bottom >= 0.5]).difference(standing)
    beside = [b.shape for b in others if b.bottom < 0.5]
    creek = scene_creek.read(sources["creek"], sources["landscape"], frame)
    if waded := scene_creek.crossed(creek, sources["landscape"], frame):
        raise ValueError(f"creek.json: no bridge for {', '.join(waded)}")
    ground_shapes = scene_ground.add_ground(ground, patch, sources["landscape"], paving, creek, [scene_buildings.opened(built.difference(raised)), *beside], frame, looks["ground"])

    scene_creek.add_bridges(ground, around, creek, ground_shapes["gap"])
    scene_creek.add_culverts(around, creek, rgb(looks["ground"]["culvert"]))

    numbers = {b["code"]: i for i, b in enumerate(directory)}
    bridges = []
    for crossing in crossings:
        design = sources["bridges"].get(crossing["id"], {})
        beside = beside_crossing(crossing["levels"], outlines, layout.storeys)
        scene_inside.add_connection(inside, crossing["kind"], crossing["lines"], crossing["widths"], crossing["z"], beside, looks, look_index, design)
        for line, width in zip(crossing["lines"], crossing["widths"]):
            outdoors = line.difference(built)
            for piece in getattr(outdoors, "geoms", [outdoors]):
                if piece.length < 1 or crossing["kind"] != "bridge" or not crossing["lowest"]:
                    continue
                if "bands" in design:
                    try:
                        scene_bridges.add_bridge(outside, LineString(piece), design, looks, look_index, blocks)
                    except ValueError as problem:
                        raise ValueError(f"bridges.json: {crossing['id']} {problem}") from None
                if "legs" in design and crossing["z"] > scene_inside.DECK + 0.5:
                    scene_bridges.add_legs(inside, LineString(piece), design["legs"], crossing["z"] - scene_inside.DECK, width)
        ends = []
        for code, name in crossing["levels"]:
            known = [f["name"] for f in directory[numbers[code]]["floors"]]
            if name in known:
                ends.append({"building": numbers[code], "floor": known.index(name)})
        bridges.append({"id": crossing["id"], "z": crossing["z"], "ends": ends, **next(run)})
    trees = scene_ground.plant_trees(sources["landscape"], planted, ground_shapes, patch, unary_union([built, *(b.shape for b in others)]), creek, frame)

    if problems := scene_beyond.validate(sources["beyond"]["tiles"], patch, frame):
        raise ValueError(f"beyond.json: {problems[0]}")
    land, neighbors = Mesh(), Mesh()
    city = {"land": scene_beyond.add_land(land, sources["beyond"], patch, frame), "neighbors": scene_beyond.add_neighbors(neighbors, sources["beyond"], patch, frame)}

    meshes = {"ground": ground, "outside": outside, "surroundings": around, "inside": inside, "land": land, "neighbors": neighbors}
    blobs: list[bytes] = []
    offset = 0
    def add(data: bytes) -> dict:
        nonlocal offset
        padded = data + b"\0" * (-len(data) % 16)
        blobs.append(padded)
        start, offset = offset, offset + len(padded)
        return {"offset": start, "length": len(data)}

    header = {"meshes": {}, "looks": table, "buildings": directory, "bridges": bridges, "patch": [[round(x, 2), round(y, 2)] for x, y in patch.exterior.coords]}
    # Shadows have to reach as high as the scenery does, towers across the road included.
    header["highest"] = round(max([b["height"] for b in directory] + [b.peak for b in others] + [0]), 2)
    header["zone"] = [round(v, 2) for v in scene_beyond.zone(sources["beyond"]["tiles"], frame).bounds]
    header["city"] = city
    header["names"] = scene_beyond.add_names(sources["beyond"], patch, frame)
    header["geese"] = scene_geese.habitat(patch, apart, others, ground_shapes, trees, scene_creek.around_bridges(creek), -scene_creek.DEPTH)
    header["tracks"] = scene_train.tracks(sources["train"], sources["landscape"], patch, frame)
    for name, mesh in meshes.items():
        vertices, indices = mesh.arrays()
        header["meshes"][name] = {"vertices": add(vertices.tobytes()), "indices": add(indices.tobytes()), "vertexCount": len(vertices), "indexCount": len(indices)}
    header["trees"] = {**add(np.array(trees, dtype="<f4").tobytes()), "kinds": [sum(int(kind) == each for *_, kind in trees) for each in range(3)]}
    text = json.dumps(header, separators=(",", ":")).encode()
    text += b" " * (-(16 + len(text)) % 16)
    data = MAGIC + struct.pack("<III", VERSION, len(text), 0) + text + b"".join(blobs)
    stats = {"triangles": {n: len(m.indices) // 3 for n, m in meshes.items()}, "trees": len(trees), "bytes": len(data), "sources": sourcing, "undescribed": undescribed}
    return data, stats
