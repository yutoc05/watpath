"""Builds scene.bin: the 3D campus, outside and in, ready to upload to the GPU.

Inside, every floor of every building is there at its real height, and the app draws the
ones it's showing. So the inside mesh's indices are in runs, and the directory says where
each floor, stair and bridge has its own.

The file is a 16-byte header (magic, version, JSON length, zero), a JSON directory, then
raw little-endian buffers, each starting on a 16-byte boundary. SceneFile.swift reads it.
"""

from __future__ import annotations

import json
import struct

import numpy as np
import scene_buildings
import scene_ground
import scene_inside
from issues import Issue
from plans import Floor, Plans
from scene_mesh import MapFrame, Mesh, rgb
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

MAGIC = b"WPSC"
VERSION = 2
STYLES = ("plain", "punched", "ribbon", "curtain", "slits", "waves", "honeycomb", "fins", "seams", "zigzag")
PATTERNS = ("plain", "checker", "tiles", "planks", "terrazzo", "stripes")
# Floor patterns follow the wall styles in the shader's numbering.
FLOOR_BASE = 16
PLAIN_LOOK = {"style": 0, "wall": [255, 255, 255], "trim": [255, 255, 255], "glass": [255, 255, 255], "window": [0, 0]}
SURROUNDINGS_LEVELS = 2


def validate(looks: dict, exteriors: dict, parts: list[dict], codes: set[str], interiors: list[dict]) -> list[Issue]:
    issues = [Issue("error", f"exteriors.json: {problem}") for problem in scene_buildings.validate(exteriors, looks, parts, codes)]
    for name, look in looks["looks"].items():
        if look["style"] not in STYLES:
            issues.append(Issue("error", f"looks.json: {name} has unknown style {look['style']!r}"))
    for name, inside in looks["interiors"].items():
        if inside["pattern"] not in PATTERNS:
            issues.append(Issue("error", f"looks.json: interior {name} has unknown pattern {inside['pattern']!r}"))
    for code, dress in looks["buildings"].items():
        if code not in codes:
            issues.append(Issue("error", f"looks.json: unknown building {code}"))
        if dress.get("interior", "default") not in looks["interiors"]:
            issues.append(Issue("error", f"looks.json: {code} has unknown interior {dress['interior']!r}"))
    for feature in interiors:
        if feature["properties"].get("code") not in codes:
            issues.append(Issue("error", f"interiors.geojson: unknown building {feature['properties'].get('code')!r}"))
    return issues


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
            code, b["index"], heights[code, name], covers, bool(traced),
            halls=shapes(floor.hall), lanes=lines(floor.corridor), doors=lines(floor.door), bare=lines(floor.open), standing=shapes(floor.standing),
        )
    for stair in plans.stairs:
        if stair.code == code:
            shape = scene_inside.Stair([frame.point(p) for p in stair.box], stair.turns, heights[code, stair.lower], heights[code, stair.upper])
            made[stair.lower].up.append(shape)
            made[stair.upper].down.append(shape)
    for storey in made.values():
        if storey.traced:
            # Whatever the storey's edge was read as, its halls and stairs have walls around them. A
            # stair tower may stand just outside the mapped outline.
            wall = scene_inside.OUTER_WALL
            halls = unary_union(storey.halls).buffer(wall, join_style="mitre").intersection(outline)
            towers = [s.shape.buffer(wall, join_style="mitre") for s in (*storey.up, *storey.down)]
            storey.outline = unary_union([storey.outline, halls, *towers]).buffer(0)
    if not traced:
        only = made[b["shown"]]
        own = lambda found: [f for f in found if f["properties"].get("code") == code and f["geometry"]["type"] == "Polygon"]
        interiors = own(sources["interiors"])
        for feature in interiors or own(sources["rooms"]):
            p = feature["properties"]
            shape = frame.polygon(feature["geometry"]["coordinates"]).intersection(outline)
            if p["kind"] in scene_inside.OPEN_KINDS:
                only.halls.append(shape)
            elif p["kind"] == "stairs" and shape.area > 1.5:
                only.flights.append((shape, p.get("up") and [frame.point(c) for c in p["up"]]))
            elif p["kind"] == "elevator" and shape.area > 1:
                only.lifts.append(shape)
            elif p["kind"] in scene_inside.CLOSED_KINDS:
                only.rooms.append(shape)
        if not interiors:
            # Rooms fill a building in, but a room's edge says nothing about the hall beside it.
            only.lanes, only.halls = only.lanes, []
    return made


def build_scene(
    campus: dict,
    buildings: list[dict],
    doors: list[dict],
    crossings: list[dict],
    corridors: list,
    entries: list[tuple[str, str, list]],
    plans: Plans,
    heights: dict,
    sources: dict,
) -> tuple[bytes, dict]:
    """`crossings` are the bridges and tunnels, once for each floor they cross on, with the
    `levels` they join; `entries` the ways from doors to corridors, each on its floor."""
    frame = MapFrame(campus["origin"])
    looks = sources["looks"]
    table, look_index = look_table(looks)
    outlines = {b["code"]: unary_union([frame.polygon([p["outline"], *p["holes"]]) for p in b["parts"]]) for b in buildings}
    built = unary_union(list(outlines.values()))
    patch = scene_ground.campus_patch(list(outlines.values()))
    of = lambda features, code: [f for f in features if f["properties"].get("code") == code]

    for crossing in crossings:
        crossing["lines"] = [scene_inside.reaching(frame.line(points), built) for points in crossing["paths"]]
    # OSM maps some bridges as buildings of their own, which would cover the ones drawn here.
    spans = unary_union([line.buffer(scene_inside.CONNECTION_WIDTH / 2) for c in crossings for line in c["lines"]])
    ground, outside, around, inside = Mesh(), Mesh(), Mesh(), Mesh()
    others = []
    for feature in sources["surroundings"]:
        shape = frame.polygon(feature["geometry"]["coordinates"]).difference(built.buffer(0.3))
        if patch.contains(shape.centroid) and shape.area > 12 and shape.intersection(spans).area < shape.area / 2:
            others.append((shape, feature["properties"]))
    ground_shapes = scene_ground.add_ground(ground, patch, sources["landscape"], [*outlines.values(), *(s for s, _ in others)], frame, looks["ground"])
    pale, pale_roof = rgb(looks["surroundings"]["wall"]), rgb(looks["surroundings"]["roof"])
    for shape, properties in others:
        bottom, top = scene_buildings.massing(properties, 3.3, SURROUNDINGS_LEVELS)
        around.walls(shape, bottom, top, pale, shade=(215, 255))
        around.flat(shape, top, pale_roof)

    flat_lines = [frame.line(c) for c in corridors]
    directory, sourcing = [], {}
    run = runs(inside)
    next(run)
    for index, b in enumerate(buildings):
        code, outline = b["code"], outlines[b["code"]]
        exterior = sources["exteriors"][code]
        height = scene_buildings.add_building(outside, index, outline, of(sources["parts"], code), exterior, looks, look_index, frame)
        storeys = storeys_of({**b, "index": index}, outline, plans, heights, sources, frame)
        names = list(storeys)
        for name, storey in storeys.items():
            if not storey.traced:
                storey.lanes = [line for line in flat_lines if line.intersection(outline).length > 0.5]
            storey.ways = [frame.line(points) for owner, floor, points in entries if (owner, floor) == (code, name)]
            storey.entrances = [Point(way.coords[-1]) for way in storey.ways]
            if not storey.traced:
                storey.entrances += [Point(frame.point(d["coordinate"])) for d in doors if d["building"] == code]
            ends = [Point(end) for c in crossings if (code, name) in c["levels"] or (not storey.traced and code in dict(c["levels"])) for line in c["lines"] for end in (line.coords[0], line.coords[-1])]
            storey.openings = [scene_inside.opening(outline, end, scene_inside.CONNECTION_WIDTH) for end in ends if outline.distance(end) < 1.0]
            # Where a corridor runs on into the building next door, the wall between them opens.
            for line in storey.lanes:
                crossing = line.intersection(outline.boundary)
                spots = [p for p in getattr(crossing, "geoms", [crossing]) if p.geom_type == "Point"]
                storey.openings += [scene_inside.opening(outline, p, scene_inside.CORRIDOR_WIDTH) for p in spots]

        # The closed storeys come first, lowest first, so those under any floor are one run.
        bodies = []
        first = storeys[names[0]]
        scene_inside.add_body(inside, index, first.outline, first.outline, 0, first.z, exterior, looks, look_index)
        bodies.append(len(inside.indices))
        for name, higher in zip(names, names[1:]):
            scene_inside.add_body(inside, index, storeys[name].outline, storeys[higher].outline, storeys[name].z, storeys[higher].z, exterior, looks, look_index)
            bodies.append(len(inside.indices))
        body = next(run)
        floors = []
        for order, (name, storey) in enumerate(storeys.items()):
            sourcing[code] = scene_inside.add_storey(inside, storey, looks, look_index)
            if name == b["shown"]:
                scene_inside.add_furniture(inside, of(sources["interiors"], code), storey.z, looks, frame)
            scene_inside.add_cover(inside, storey, built)
            floors.append({"name": name, "z": storey.z, "own": next(run), "under": {"start": body["start"], "count": bodies[order] - body["start"]}})
        stairs = []
        for name, storey in storeys.items():
            for stair in storey.up:
                scene_inside.add_stair(inside, stair, code, index, looks)
            if storey.up:
                stairs.append({"from": names.index(name), **next(run)})
        directory.append({"code": code, "height": round(height, 2), "shown": names.index(b["shown"]), "floors": floors, "stairs": stairs})

    numbers = {b["code"]: i for i, b in enumerate(directory)}
    bridges = []
    for crossing in crossings:
        for line in crossing["lines"]:
            scene_inside.add_connection(inside, crossing["kind"], line, crossing["z"], built, looks, look_index)
            tube = line.difference(built)
            if crossing["kind"] == "bridge":
                for piece in getattr(tube, "geoms", [tube]):
                    if piece.length > 1:
                        scene_buildings.add_bridge(outside, LineString(piece), crossing["z"], crossing["lowest"], {**looks["connections"]["bridge"], "bay": 2.4}, look_index["curtain"])
        ends = []
        for code, name in crossing["levels"]:
            known = [f["name"] for f in directory[numbers[code]]["floors"]]
            if name in known:
                ends.append({"building": numbers[code], "floor": known.index(name)})
        bridges.append({"id": crossing["id"], "z": crossing["z"], "ends": ends, **next(run)})
    trees = scene_ground.plant_trees(sources["landscape"], ground_shapes, patch, unary_union([built, *(s for s, _ in others)]), frame)

    meshes = {"ground": ground, "outside": outside, "surroundings": around, "inside": inside}
    blobs: list[bytes] = []
    offset = 0
    def add(data: bytes) -> dict:
        nonlocal offset
        padded = data + b"\0" * (-len(data) % 16)
        blobs.append(padded)
        start, offset = offset, offset + len(padded)
        return {"offset": start, "length": len(data)}

    header = {"meshes": {}, "looks": table, "buildings": directory, "bridges": bridges, "patch": [[round(x, 2), round(y, 2)] for x, y in patch.exterior.coords]}
    for name, mesh in meshes.items():
        vertices, indices = mesh.arrays()
        header["meshes"][name] = {"vertices": add(vertices.tobytes()), "indices": add(indices.tobytes()), "vertexCount": len(vertices), "indexCount": len(indices)}
    header["trees"] = {**add(np.array(trees, dtype="<f4").tobytes()), "count": len(trees)}
    text = json.dumps(header, separators=(",", ":")).encode()
    text += b" " * (-(16 + len(text)) % 16)
    data = MAGIC + struct.pack("<III", VERSION, len(text), 0) + text + b"".join(blobs)
    stats = {"triangles": {n: len(m.indices) // 3 for n, m in meshes.items()}, "trees": len(trees), "bytes": len(data), "sources": sourcing}
    return data, stats
