"""What stands around the buildings on the map, from surroundings.json: a chimney, a row of shops,
two buildings still going up. Drawn like the campus's own, so nothing looks unfinished beside
them, but nobody can tap them, search for them or be sent to them."""

from __future__ import annotations

import scene_buildings
from scene_buildings import Block, Site
from scene_mesh import NO_BUILDING, MapFrame, Mesh
from shapely.geometry import Polygon
from shapely.ops import unary_union

# Smaller than this, what's left beside our own buildings isn't worth drawing.
MIN_AREA = 12.0
# Kept off the walls of our own buildings, which would be in the same place.
GAP = 0.3
STOREY = 3.3


def rerouted(features: list[dict], ways: dict[str, list | None]) -> list[dict]:
    """The mapped ways as they run now that building work has moved some and taken others away."""
    kept = []
    for feature in features:
        osm_id = feature["properties"].get("osmId")
        if osm_id not in ways:
            kept.append(feature)
        elif ways[osm_id]:
            kept.append({**feature, "geometry": {"type": "LineString", "coordinates": ways[osm_id]}})
    return kept


def validate(surroundings: dict, features: list[dict], looks: dict) -> list[str]:
    known = {f["properties"]["osmId"] for f in features}
    problems = []
    for design in surroundings["structures"]:
        name = design.get("note", "a structure without a note")
        problems += scene_buildings.mistakes(name, design, looks, set())
        problems += [f"{name}: no building {osm_id} in OSM" for osm_id in design.get("osm", ()) if osm_id not in known]
        if ("osm" in design) == ("outline" in design):
            problems.append(f"{name}: needs either OSM buildings or an outline")
    ids = [osm_id for design in surroundings["structures"] for osm_id in design.get("osm", ())]
    return problems + [f"{osm_id} is described twice" for osm_id in sorted({i for i in ids if ids.count(i) > 1})]


def mapped(features: list[dict], patch, built, spans, frame: MapFrame) -> dict[str, tuple[object, dict]]:
    """OSM's other buildings on the campus, by id. It maps some bridges as buildings of their
    own, which would cover the ones drawn over their `spans`."""
    found = {}
    for feature in features:
        shape = frame.polygon(feature["geometry"]["coordinates"]).difference(built.buffer(GAP))
        if patch.contains(shape.centroid) and shape.area > MIN_AREA and shape.intersection(spans).area < shape.area / 2:
            found[feature["properties"]["osmId"]] = (shape, feature)
    return found


def plain(feature: dict, looks: dict) -> dict:
    """What nobody has described yet: a pale block, as high as OSM says."""
    bottom, top = scene_buildings.massing(feature["properties"], STOREY, 2)
    block = {"top": top, **({"bottom": bottom, "open": True} if bottom else {})}
    return {"look": "plain", **looks["surroundings"], "overhead": bottom > 0, "at": feature["geometry"]["coordinates"][0][0], "bearing": 90, "blocks": [block]}


def add_surroundings(standing: Mesh, overhead: Mesh, surroundings: dict, found: dict, built, looks: dict, look_index: dict[str, int], frame: MapFrame) -> tuple[list[Block], dict[str, list], list[str]]:
    """Draws them all. Returns their blocks, the paving around them by kind, and which of OSM's
    buildings nobody has described. Path Map keeps the footprints of what's `standing`. What
    crosses `overhead` would cover the halls and paths under it there, so it goes with the
    outsides of our own buildings."""
    left, designs = dict(found), []
    for design in surroundings["structures"]:
        if "outline" in design:
            site = Site(design, Polygon(), [], frame)
            designs.append((design, Polygon([site.point(*p) for p in design["outline"]]).difference(built.buffer(GAP))))
        elif shapes := [left.pop(osm_id)[0] for osm_id in design["osm"] if osm_id in left]:
            designs.append((design, unary_union(shapes)))
    designs += [(plain(feature, looks), shape) for shape, feature in left.values()]
    blocks: list[Block] = []
    paving: dict[str, list] = {}
    for design, outline in designs:
        site = Site(design, outline, [], frame)
        for spec in design.get("ground", ()):
            paving.setdefault(spec["kind"], []).append(site.area({**spec, "free": True}).difference(built))
        mesh = overhead if design.get("overhead") else standing
        try:
            blocks += scene_buildings.add_building(mesh, NO_BUILDING, outline, [], design, looks, look_index, frame)[1]
        except ValueError as problem:
            raise ValueError(f"surroundings.json: {design.get('note')}: {problem}") from None
    return blocks, paving, sorted(left)
