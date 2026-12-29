"""The ground: an illustrated campus, laid over the plain map around it and cut off clean where
it ends."""

from __future__ import annotations

import random

import scene_creek
from arms import polygons
from scene_mesh import MapFrame, Mesh, rgb
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep

WIDTHS = {
    "secondary": 13.0, "secondary_link": 8.0, "tertiary": 10.0, "tertiary_link": 7.0, "residential": 8.0,
    "unclassified": 8.0, "service": 5.0, "footway": 2.6, "path": 2.2, "cycleway": 3.2, "pedestrian": 4.5, "steps": 3.0,
}
RAIL_WIDTH = 2.9
RAILS = (0.72, 0.17)  # from the middle of the track, and how wide each one is drawn
# Bottom to top. Each is drawn over the last, with no depth between them.
ORDER = ("grass", "garden", "wood", "stones", "water", "pitch", "track", "court", "sand", "parking", "plaza", "path", "steps", "service", "road", "rail")
# Kept clear of the water and its banks.
PAVED = ("parking", "plaza", "path", "steps", "service", "road", "rail", "pitch", "track", "court")
WOOD_SPACING = 8.5
TREE_CLEARANCE = 1.6
# A pool smaller than this is a fountain or a basin, level with the paving around it.
POND = 100.0
# What pitches for these sports are made of, where it isn't grass.
SURFACES = {"basketball": "court", "tennis": "court", "skateboard": "court", "beachvolleyball": "sand", "volleyball": "sand"}


def add_ground(mesh: Mesh, patch: Polygon, landscape: list[dict], paving: dict[str, list], creek: scene_creek.Creek, outlines: list, frame: MapFrame, colors: dict) -> dict:
    """Adds every kind of ground, mapped or `paving` of our own, and returns the shapes, for
    planting trees around. A lawn of our own isn't drawn: it keeps the paving off the grass. Water
    (`wet`) lies below the rest, in a `gap` in it."""
    lawns = unary_union(paving.get("lawn", []))
    shapes = {kind: list(own) for kind, own in paving.items()}
    for feature in landscape:
        kind, geometry = feature["properties"]["kind"], feature["geometry"]
        if kind == "pitch":
            kind = SURFACES.get((feature["properties"].get("sport") or "").split(";")[0], kind)
        if geometry["type"] == "Polygon":
            shapes.setdefault(kind, []).append(frame.polygon(geometry["coordinates"]))
        elif geometry["type"] == "LineString" and len(geometry["coordinates"]) > 1 and kind not in ("stream", "bridge"):
            width = RAIL_WIDTH if kind == "rail" else WIDTHS[feature["properties"]["class"]]
            shapes.setdefault(kind, []).append(frame.line(geometry["coordinates"]).buffer(width / 2, quad_segs=3))
    built = unary_union(outlines)
    ponds = [shape for shape in shapes.get("water", ()) if shape.area > POND]
    shapes["water"] = [shape for shape in shapes.get("water", ()) if shape.area <= POND]
    shapes["stones"] = [creek.beds]
    paved = unary_union([shape for kind in PAVED for shape in shapes.get(kind, ())])
    wet, gap = (shape.intersection(patch) for shape in scene_creek.banks(creek, unary_union(ponds), paved, built))
    scene_creek.add_water(mesh, wet, gap, colors)
    level = patch.difference(gap)
    mesh.flat(level, 0, rgb(colors["base"]))
    merged = {"gap": gap, "wet": wet}
    for kind in ORDER:
        shape = unary_union(shapes.get(kind, [])).intersection(level).simplify(0.08)
        if kind in ("parking", "plaza"):
            shape = shape.difference(lawns)
        merged[kind] = shape
        if kind in ("path", "road", "service", "pitch", "court", "sand", "water", "stones"):  # a kerb, a touchline, a bank
            mesh.flat(shape.buffer(0.45, quad_segs=2).intersection(level), 0, rgb(colors[f"{kind}Edge"]))
        mesh.flat(shape, 0, rgb(colors[kind]))
        if kind == "rail":
            tracks = [frame.line(f["geometry"]["coordinates"]) for f in landscape if f["properties"]["kind"] == "rail"]
            rails = [track.offset_curve(side * RAILS[0]).buffer(RAILS[1] / 2, cap_style="flat") for track in tracks for side in (-1, 1)]
            mesh.flat(unary_union(rails).intersection(patch), 0, rgb(colors["railEdge"]))
        if inset := {"pitch": 2.0, "court": 0.9, "sand": 1.8}.get(kind):  # its lines
            for pitch in polygons(shape):
                inner = pitch.buffer(-inset, join_style="mitre")
                mesh.flat(inner.difference(inner.buffer(-0.35, join_style="mitre")), 0, rgb(colors["pitchEdge"]))
    mesh.skirt(built, 3.2, 0, (38, 44, 66), 105)
    return merged


def plant_trees(landscape: list[dict], planted: list[tuple[Point, bool]], ground: dict, patch: Polygon, built, creek: scene_creek.Creek, frame: MapFrame) -> list[tuple[float, float, float, float]]:
    """(x, y, size, kind + a random fraction) for each tree: every one OSM has, those `planted`
    where it has none, enough to fill the woods, which it maps only as areas, and bushes along
    the creek. The kinds are round, conifer and bush, and all of one come before the next."""
    clear = prep(patch.buffer(-2).difference(unary_union([built.buffer(TREE_CLEARANCE), *(ground[k] for k in ("road", "service", "parking", "water", "rail", "gap"))])))
    trees = []
    for feature in landscape:
        if feature["properties"]["kind"] != "tree":
            continue
        x, y = frame.point(feature["geometry"]["coordinates"])
        rng = random.Random(feature["properties"]["osmId"])
        if clear.contains(Point(x, y)):
            conifer = feature["properties"].get("conifer") or rng.random() < 0.14
            trees.append((x, y, rng.uniform(0.8, 1.25), (1 if conifer else 0) + rng.random() * 0.99))
    rng = random.Random(7)
    paths = prep(ground["path"].buffer(1.0))
    for spot, conifer in planted:
        if clear.contains(spot) and not paths.contains(spot):
            trees.append((spot.x, spot.y, rng.uniform(0.8, 1.25), (1 if conifer else 0) + rng.random() * 0.99))
    trees += [(spot.x, spot.y, size, 2 + rng.random() * 0.99) for spot, size in scene_creek.plant_bushes(creek, ground["gap"]) if clear.contains(spot) and not paths.contains(spot)]
    crossing = scene_creek.around_bridges(creek)
    for wood in polygons(ground["wood"]):
        x0, y0, x1, y1 = wood.bounds
        inside = prep(wood)
        for i in range(int((x1 - x0) / WOOD_SPACING) + 1):
            for j in range(int((y1 - y0) / WOOD_SPACING) + 1):
                p = Point(x0 + (i + rng.random()) * WOOD_SPACING, y0 + (j + rng.random()) * WOOD_SPACING)
                if inside.contains(p) and clear.contains(p) and not paths.contains(p) and not crossing.contains(p):
                    trees.append((p.x, p.y, rng.uniform(0.85, 1.35), (1 if rng.random() < 0.3 else 0) + rng.random() * 0.99))
    return sorted(trees, key=lambda tree: int(tree[3]))

