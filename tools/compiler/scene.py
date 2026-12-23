"""Builds scene.bin: the 3D campus, outside and in, ready to upload to the GPU.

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
from scene_mesh import MapFrame, Mesh, rgb
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

MAGIC = b"WPSC"
VERSION = 1
STYLES = ("plain", "punched", "ribbon", "curtain", "slits", "facets", "honeycomb", "fins")
PATTERNS = ("plain", "checker", "tiles", "planks", "terrazzo", "stripes")
# Floor patterns follow the wall styles in the shader's numbering.
FLOOR_BASE = 16
PLAIN_LOOK = {"style": 0, "wall": [255, 255, 255], "trim": [255, 255, 255], "glass": [255, 255, 255], "window": [0, 0]}
SURROUNDINGS_LEVELS = 2


def validate(looks: dict, codes: set[str], interiors: list[dict]) -> list[Issue]:
    issues = []
    for name, look in looks["looks"].items():
        if look["style"] not in STYLES:
            issues.append(Issue("error", f"looks.json: {name} has unknown style {look['style']!r}"))
    for name, inside in looks["interiors"].items():
        if inside["pattern"] not in PATTERNS:
            issues.append(Issue("error", f"looks.json: interior {name} has unknown pattern {inside['pattern']!r}"))
    for code, dress in looks["buildings"].items():
        if code not in codes:
            issues.append(Issue("error", f"looks.json: unknown building {code}"))
        for key in ("look", "glass", "round"):
            if key in dress and dress[key] not in looks["looks"]:
                issues.append(Issue("error", f"looks.json: {code} has unknown {key} {dress[key]!r}"))
        if dress.get("interior", "default") not in looks["interiors"]:
            issues.append(Issue("error", f"looks.json: {code} has unknown interior {dress['interior']!r}"))
    for code in sorted(codes - set(looks["buildings"])):
        issues.append(Issue("warning", f"looks.json: {code} has no look, using plain brick"))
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


def bridge_height(connection: dict, buildings: dict[str, dict]) -> tuple[float, int]:
    """Which storey a bridge leaves on, counting from the ground, and how many it has."""
    end = next((e for e in connection["ends"] if e["floors"]), None)
    if end is None:
        return 1, 1
    numbered = [f for f in end["floors"] if f.isdigit()]
    return (int(numbered[0]) - 1 if numbered else 1), max(1, len(end["floors"]))


def build_scene(campus: dict, buildings: list[dict], doors: list[dict], connections: list[dict], corridors: list, entries: list[tuple[str, list]], sources: dict) -> tuple[bytes, dict]:
    frame = MapFrame(campus["origin"])
    looks = sources["looks"]
    table, look_index = look_table(looks)
    outlines = {b["code"]: unary_union([frame.polygon([p["outline"], *p["holes"]]) for p in b["parts"]]) for b in buildings}
    built = unary_union(list(outlines.values()))
    patch = scene_ground.campus_patch(list(outlines.values()))
    by_code = {b["code"]: b for b in buildings}
    of = lambda features, code: [f for f in features if f["properties"].get("code") == code]

    connection_lines = [(c, [scene_inside.reaching(frame.line(p["points"]), built) for p in c["paths"]]) for c in connections if c["kind"] != "link"]
    # OSM maps some bridges as buildings of their own, which would cover the ones drawn here.
    crossings = unary_union([path.buffer(scene_inside.CONNECTION_WIDTH / 2) for _, paths in connection_lines for path in paths])
    ground, outside, around, inside = Mesh(), Mesh(), Mesh(), Mesh()
    others = []
    for feature in sources["surroundings"]:
        shape = frame.polygon(feature["geometry"]["coordinates"]).difference(built.buffer(0.3))
        if patch.contains(shape.centroid) and shape.area > 12 and shape.intersection(crossings).area < shape.area / 2:
            others.append((shape, feature["properties"]))
    ground_shapes = scene_ground.add_ground(ground, patch, sources["landscape"], [*outlines.values(), *(s for s, _ in others)], frame, looks["ground"])
    pale, pale_roof = rgb(looks["surroundings"]["wall"]), rgb(looks["surroundings"]["roof"])
    for shape, properties in others:
        bottom, top = scene_buildings.massing(properties, 3.3, SURROUNDINGS_LEVELS)
        around.walls(shape, bottom, top, pale, shade=(215, 255))
        around.flat(shape, top, pale_roof)

    lines = [frame.line(c) for c in corridors]
    directory, sourcing, walkable = [], {}, []
    for index, b in enumerate(buildings):
        code, outline = b["code"], outlines[b["code"]]
        above = sum(f["name"].isdigit() for f in b["floors"]) or 1
        height = scene_buildings.add_building(outside, code, index, outline, of(sources["parts"], code), above, looks, look_index, frame)
        own_doors = [Point(frame.point(d["coordinate"])) for d in doors if d["building"] == code]
        openings = []
        for connection, paths in connection_lines:
            if code in connection["buildings"]:
                for path in paths:
                    openings += [scene_inside.opening(outline, Point(end), scene_inside.CONNECTION_WIDTH) for end in (path.coords[0], path.coords[-1]) if outline.distance(Point(end)) < 1.0]
        # Where a corridor runs on into the building next door, the wall between them opens.
        for line in lines:
            crossing = line.intersection(outline.boundary)
            openings += [scene_inside.opening(outline, p, scene_inside.CORRIDOR_WIDTH) for p in getattr(crossing, "geoms", [crossing]) if p.geom_type == "Point"]
        mine = [line for line in lines if line.intersection(outline).length > 0.5]
        halls = [frame.line(points) for owner, points in entries if owner == code]
        surveyed = of(sources["plans"], code)
        traced, rooms = (surveyed, []) if surveyed else (of(sources["interiors"], code), of(sources["rooms"], code))
        result = scene_inside.add_inside(inside, code, index, outline, mine, halls, traced, rooms, own_doors, openings, looks, look_index, frame)
        sourcing[code] = result["source"]
        walkable.append(result["walk"])
        directory.append({"code": code, "height": round(height, 2)})
    for connection, paths in connection_lines:
        for path in paths:
            scene_inside.add_connection(inside, connection["kind"], path, built, looks, look_index)
            if connection["kind"] == "bridge":
                storey, count = bridge_height(connection, by_code)
                tube = path.difference(built)
                for piece in getattr(tube, "geoms", [tube]):
                    if piece.length > 1:
                        scene_buildings.add_bridge(outside, LineString(piece), storey, count, {**looks["connections"]["bridge"], "bay": 2.4}, look_index["curtain"])
    scene_inside.add_furniture(inside, sources["interiors"], looks, frame)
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

    header = {"meshes": {}, "looks": table, "buildings": directory, "patch": [[round(x, 2), round(y, 2)] for x, y in patch.exterior.coords]}
    for name, mesh in meshes.items():
        vertices, indices = mesh.arrays()
        header["meshes"][name] = {"vertices": add(vertices.tobytes()), "indices": add(indices.tobytes()), "vertexCount": len(vertices), "indexCount": len(indices)}
    header["trees"] = {**add(np.array(trees, dtype="<f4").tobytes()), "count": len(trees)}
    text = json.dumps(header, separators=(",", ":")).encode()
    text += b" " * (-(16 + len(text)) % 16)
    data = MAGIC + struct.pack("<III", VERSION, len(text), 0) + text + b"".join(blobs)
    stats = {"triangles": {n: len(m.indices) // 3 for n, m in meshes.items()}, "trees": len(trees), "bytes": len(data), "sources": sourcing}
    return data, stats
