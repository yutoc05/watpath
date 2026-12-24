"""The ground: an illustrated campus with soft edges, laid over the plain map around it."""

from __future__ import annotations

import random

from arms import polygons
from scene_mesh import MapFrame, Mesh, rgb
from shapely.geometry import Point, Polygon
from shapely.ops import unary_union
from shapely.prepared import prep

# The campus patch reaches this far past the buildings on the map...
MARGIN = 55.0
# ...with gaps and notches narrower than twice this filled in...
CLOSING = 130.0
# ...and fades out over this many meters.
FADE = 30.0
WIDTHS = {
    "secondary": 13.0, "secondary_link": 8.0, "tertiary": 10.0, "tertiary_link": 7.0, "residential": 8.0,
    "unclassified": 8.0, "service": 5.0, "footway": 2.6, "path": 2.2, "cycleway": 3.2, "pedestrian": 4.5, "steps": 3.0,
}
RAIL_WIDTH = 2.6
# Bottom to top. Each is drawn over the last, with no depth between them.
ORDER = ("grass", "garden", "wood", "water", "pitch", "track", "parking", "plaza", "path", "steps", "service", "road", "rail")
WOOD_SPACING = 8.5
TREE_CLEARANCE = 1.6


def campus_patch(outlines: list) -> Polygon:
    near = unary_union([o.buffer(MARGIN) for o in outlines])
    closed = near.buffer(CLOSING).buffer(-CLOSING)
    whole = max(polygons(closed), key=lambda p: p.area)
    return Polygon(whole.exterior).simplify(2.0).buffer(25).buffer(-25).simplify(0.5)


def add_ground(mesh: Mesh, patch: Polygon, landscape: list[dict], paving: dict[str, list], outlines: list, frame: MapFrame, colors: dict) -> dict:
    """Adds every kind of ground, mapped or `paving` of our own, and returns the shapes, for
    planting trees around."""
    mesh.flat(patch, 0, rgb(colors["base"]))
    shapes = {kind: list(own) for kind, own in paving.items()}
    for feature in landscape:
        kind, geometry = feature["properties"]["kind"], feature["geometry"]
        if geometry["type"] == "Polygon":
            shapes.setdefault(kind, []).append(frame.polygon(geometry["coordinates"]))
        elif geometry["type"] == "LineString" and len(geometry["coordinates"]) > 1:
            width = RAIL_WIDTH if kind == "rail" else WIDTHS[feature["properties"]["class"]]
            shapes.setdefault(kind, []).append(frame.line(geometry["coordinates"]).buffer(width / 2, quad_segs=3))
    built = unary_union(outlines)
    merged = {}
    for kind in ORDER:
        shape = unary_union(shapes.get(kind, [])).intersection(patch).simplify(0.08)
        merged[kind] = shape
        if kind in ("path", "road", "service", "pitch", "water"):  # a kerb, a touchline, a bank
            mesh.flat(shape.buffer(0.45, quad_segs=2).intersection(patch), 0, rgb(colors[f"{kind}Edge"]))
        mesh.flat(shape, 0, rgb(colors[kind]))
        if kind == "pitch":
            for pitch in polygons(shape):
                inner = pitch.buffer(-2.0, join_style="mitre")
                mesh.flat(inner.difference(inner.buffer(-0.35, join_style="mitre")), 0, rgb(colors["pitchEdge"]))
    mesh.skirt(built, 3.2, 0, (38, 44, 66), 105)
    # The edge of the patch: the same green, going clear.
    mesh.skirt(patch, FADE, 0, rgb(colors["base"]), 255)
    return merged


def plant_trees(landscape: list[dict], ground: dict, patch: Polygon, built, frame: MapFrame) -> list[tuple[float, float, float, float]]:
    """(x, y, size, kind + a random fraction) for each tree: every one OSM has, and enough to
    fill the woods, which it maps only as areas."""
    clear = prep(patch.buffer(-2).difference(unary_union([built.buffer(TREE_CLEARANCE), *(ground[k] for k in ("road", "service", "parking", "water", "rail"))])))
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
    for wood in polygons(ground["wood"]):
        x0, y0, x1, y1 = wood.bounds
        inside = prep(wood)
        for i in range(int((x1 - x0) / WOOD_SPACING) + 1):
            for j in range(int((y1 - y0) / WOOD_SPACING) + 1):
                p = Point(x0 + (i + rng.random()) * WOOD_SPACING, y0 + (j + rng.random()) * WOOD_SPACING)
                if inside.contains(p) and clear.contains(p) and not paths.contains(p):
                    trees.append((p.x, p.y, rng.uniform(0.85, 1.35), (1 if rng.random() < 0.3 else 0) + rng.random() * 0.99))
    return trees

