#!/usr/bin/env python3
"""Import what the 3D campus is built from, beyond the outlines import_osm.py brings in.

Writes, all generated and one feature per line:
- data/osm/parts.geojson      every building's 3D parts: height in levels, colors, materials
- data/osm/surroundings.geojson  other buildings near campus, which surroundings.json describes
- data/osm/landscape.geojson  lawns, woods, water, streams, roads, paths, parking, pitches, trees
- data/osm/rooms.geojson      mapped rooms, halls and stairs inside in-scope buildings
- data/osm/beyond.geojson     streets, water, greens and buildings just past the edge of the map

Map data © OpenStreetMap contributors, ODbL.

Usage:
    python3 tools/osm_import/import_scene.py            # fetch from Overpass
    python3 tools/osm_import/import_scene.py --offline  # reuse the cached response
"""

from __future__ import annotations

import argparse
import json
import sys

from import_osm import (
    INVENTORY_PATH,
    REPO,
    Edge,
    build_features,
    contains,
    corrected,
    element_polygons,
    geometry_points,
    overpass_elements,
    parse_int,
    rounded,
    write_feature_collection,
)

CACHE_PATH = REPO / "build/cache/overpass-scene.json"
OUTPUT_DIR = REPO / "data/osm"

# OSM tag → the kind of ground the scene draws. First match wins.
AREAS = (
    ("natural", {"water": "water", "wood": "wood", "scrub": "wood", "grassland": "grass", "grass": "grass", "wetland": "grass"}),
    ("leisure", {"pitch": "pitch", "garden": "garden", "park": "grass", "playground": "garden", "track": "track"}),
    ("landuse", {"grass": "grass", "flowerbed": "garden", "forest": "wood", "recreation_ground": "grass"}),
    ("amenity", {"parking": "parking", "fountain": "water"}),
)
ROADS = {
    "secondary": "road", "secondary_link": "road", "tertiary": "road", "tertiary_link": "road",
    "residential": "road", "unclassified": "road", "service": "service",
    "footway": "path", "path": "path", "cycleway": "path", "pedestrian": "path", "steps": "steps",
}
RAILS = {"rail", "light_rail"}
STREAMS = {"stream", "river"}
ROOMS = {"room", "corridor", "area"}
# How far past the edge of the map scene_beyond.py may need to see, in meters.
BEYOND_METERS = 300.0


def scene_queries(box: tuple[float, float, float, float]) -> list[str]:
    area = "({},{},{},{})".format(*box)
    both = lambda key: f'way["{key}"]{area};relation["{key}"]{area};'
    way = lambda key: f'way["{key}"]{area};'
    parts = (
        both("building"),
        way("building:part") + way("indoor"),
        both("landuse") + both("leisure"),
        both("natural") + f'way["amenity"~"^(parking|fountain)$"]{area};',
        way("highway"),
        way("railway") + way("waterway") + f'node["natural"="tree"]{area};',
    )
    return [f"[out:json][timeout:90];({part});out geom;" for part in parts]


def middle(ring: list) -> tuple[float, float]:
    points = ring[:-1]
    return sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)


def feature(properties: dict, kind: str, coordinates) -> dict:
    return {
        "type": "Feature",
        "properties": {k: v for k, v in properties.items() if v is not None},
        "geometry": {"type": kind, "coordinates": coordinates},
    }


def parse_height(value: str | None) -> float | None:
    try:
        return float(value.split()[0]) if value else None
    except ValueError:
        return None


def massing(tags: dict) -> dict:
    """How tall a building or part is and what it looks like, as far as OSM says."""
    return {
        "levels": parse_int(tags.get("building:levels")),
        "minLevel": parse_int(tags.get("building:min_level")),
        "height": parse_height(tags.get("height")),
        "minHeight": parse_height(tags.get("min_height")),
        "roof": tags.get("roof:shape"),
        "color": tags.get("building:colour") or tags.get("colour"),
        "roofColor": tags.get("roof:colour"),
        "material": tags.get("building:material"),
    }


def inside_any(ring: list, outlines: list[dict]) -> str | None:
    """The in-scope building most of `ring`'s corners and its middle fall in."""
    probes = [middle(ring), *ring[:-1]]
    counts: dict[str, int] = {}
    for f in outlines:
        rings = f["geometry"]["coordinates"]
        counts[f["properties"]["code"]] = counts.get(f["properties"]["code"], 0) + sum(contains(rings[0], p) for p in probes)
    code = max(counts, key=lambda c: counts[c], default=None)
    return code if code and counts[code] * 2 >= len(probes) else None


def build_parts(elements: list[dict], outlines: list[dict]) -> list[dict]:
    parts = []
    for el in elements:
        tags = el.get("tags", {})
        if tags.get("building:part", "no") == "no" or el["type"] not in ("way", "relation"):
            continue
        for polygon in element_polygons(el):
            code = inside_any(polygon[0], outlines)
            if code:
                parts.append(feature({"code": code, "osmId": f'{el["type"]}/{el["id"]}', **massing(tags)}, "Polygon", [rounded(r) for r in polygon]))
    return sorted(parts, key=lambda f: (f["properties"]["code"], f["properties"]["osmId"]))


def build_surroundings(elements: list[dict], outlines: list[dict], edge: Edge) -> list[dict]:
    """Buildings that aren't ours. Roofs over nothing and bridges aren't blocks."""
    own = {f["properties"]["osmId"] for f in outlines}
    found = []
    for el in elements:
        tags = el.get("tags", {})
        osm_id = f'{el["type"]}/{el["id"]}'
        if tags.get("building", "no") in ("no", "bridge", "roof") or tags.get("type") == "building" or osm_id in own:
            continue
        for polygon in element_polygons(el):
            if contains(edge.ring, middle(polygon[0])) and inside_any(polygon[0], outlines) is None:
                found.append(feature({"osmId": osm_id, **massing(tags)}, "Polygon", [rounded(r) for r in polygon]))
    return sorted(found, key=lambda f: f["properties"]["osmId"])


def crosses(one: list, other: list) -> bool:
    """Whether two lines cross each other anywhere."""
    def side(a, b, p) -> float:
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])
    return any(
        side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0
        for a, b in zip(one, one[1:]) for c, d in zip(other, other[1:])
    )


def build_landscape(elements: list[dict], edge: Edge) -> list[dict]:
    """The ground. Of the bridges, only those outdoors over a stream are part of it: the ones
    between buildings are connections."""
    found = []
    streams = [geometry_points(el["geometry"]) for el in elements if el["type"] == "way" and el.get("tags", {}).get("waterway") in STREAMS and not el["tags"].get("tunnel")]
    for el in elements:
        tags, osm_id = el.get("tags", {}), f'{el["type"]}/{el["id"]}'
        if el["type"] == "node":
            if tags.get("natural") == "tree" and contains(edge.ring, (el["lon"], el["lat"])):
                conifer = tags.get("leaf_type") == "needleleaved"
                found.append(feature({"kind": "tree", "osmId": osm_id, "conifer": conifer or None}, "Point", rounded([(el["lon"], el["lat"])])[0]))
            continue
        if tags.get("indoor") in ("yes", "room", "corridor", "area") or "building" in tags or "building:part" in tags:
            continue
        if el["type"] == "way" and not edge.reaches(geometry_points(el.get("geometry", []))):
            continue
        highway = tags.get("highway")
        if highway in ROADS and el["type"] == "way" and tags.get("area") != "yes":
            points = geometry_points(el["geometry"])
            if tags.get("bridge"):
                if not tags.get("covered") and any(crosses(points, stream) for stream in streams):
                    found.append(feature({"kind": "bridge", "osmId": osm_id, "class": highway}, "LineString", rounded(points)))
            elif not tags.get("tunnel"):
                found.append(feature({"kind": ROADS[highway], "osmId": osm_id, "class": highway}, "LineString", rounded(points)))
            continue
        if tags.get("waterway"):
            if tags["waterway"] in STREAMS and not tags.get("tunnel"):
                found.append(feature({"kind": "stream", "osmId": osm_id, "name": tags.get("name")}, "LineString", rounded(geometry_points(el["geometry"]))))
            continue
        if tags.get("railway") in RAILS and el["type"] == "way":
            found.append(feature({"kind": "rail", "osmId": osm_id}, "LineString", rounded(geometry_points(el["geometry"]))))
            continue
        kind = "plaza" if highway in ("pedestrian", "footway") else next((kinds[tags[key]] for key, kinds in AREAS if tags.get(key) in kinds), None)
        if kind:
            sport = tags.get("sport") if kind == "pitch" else None
            for polygon in element_polygons(el):
                if not edge.reaches(polygon[0]):
                    continue
                found.append(feature({"kind": kind, "osmId": osm_id, "sport": sport}, "Polygon", [rounded(r) for r in polygon]))
    return sorted(found, key=lambda f: (f["properties"]["kind"], f["properties"]["osmId"]))


def build_beyond(elements: list[dict], edge: Edge) -> list[dict]:
    """What's just past the edge of the map, as plainly as a street map has it."""
    found = []
    for el in elements:
        tags, osm_id = el.get("tags", {}), f'{el["type"]}/{el["id"]}'
        if el["type"] not in ("way", "relation") or tags.get("tunnel") or tags.get("indoor"):
            continue
        highway = tags.get("highway")
        if ROADS.get(highway) in ("road", "service") and el["type"] == "way":
            points = geometry_points(el["geometry"])
            if edge.reaches(points, BEYOND_METERS) and not all(contains(edge.ring, p) for p in points):
                found.append(feature({"kind": ROADS[highway], "osmId": osm_id, "class": highway}, "LineString", rounded(points)))
            continue
        is_building = tags.get("building", "no") not in ("no", "roof", "bridge") and tags.get("type") != "building"
        kind = "building" if is_building else next((kinds[tags[key]] for key, kinds in AREAS if tags.get(key) in kinds), None)
        if kind not in ("building", "water", "wood", "grass", "pitch"):
            continue
        size = {"levels": parse_int(tags.get("building:levels")), "height": parse_height(tags.get("height"))} if is_building else {}
        for polygon in element_polygons(el):
            if edge.reaches(polygon[0], BEYOND_METERS) and not all(contains(edge.ring, p) for p in polygon[0]):
                found.append(feature({"kind": kind, "osmId": osm_id, **size}, "Polygon", [rounded(r) for r in polygon]))
    return sorted(found, key=lambda f: (f["properties"]["kind"], f["properties"]["osmId"]))


def build_rooms(elements: list[dict], outlines: list[dict]) -> list[dict]:
    found = []
    for el in elements:
        tags = el.get("tags", {})
        if el["type"] != "way" or not el.get("geometry"):
            continue
        properties = {"osmId": f'way/{el["id"]}', "name": tags.get("name"), "level": tags.get("level")}
        if tags.get("indoor") in ROOMS:
            for polygon in element_polygons(el):
                code = inside_any(polygon[0], outlines)
                if code:
                    room = tags.get("room") or ("corridor" if tags["indoor"] == "corridor" else tags["indoor"])
                    found.append(feature({"code": code, "kind": room, **properties}, "Polygon", [rounded(r) for r in polygon]))
        elif tags.get("highway") == "steps" and tags.get("indoor") == "yes":
            points = geometry_points(el["geometry"])
            code = inside_any([*points, points[0]], outlines)
            if code:
                found.append(feature({"code": code, "kind": "steps", **properties}, "LineString", rounded(points)))
    return sorted(found, key=lambda f: (f["properties"]["code"], f["properties"]["kind"], f["properties"]["osmId"]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="reuse the cached Overpass response")
    args = parser.parse_args()

    edge = Edge.load()
    elements = corrected(overpass_elements(scene_queries(edge.box), CACHE_PATH, args.offline))
    inventory = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))["buildings"]
    outlines, missing = build_features(inventory, elements)
    if missing:  # everything else is sorted by building, so a lost outline loses its parts and rooms too
        print(f"error: no OSM outline for: {', '.join(missing)}", file=sys.stderr)
        return 1
    layers = {
        "parts": build_parts(elements, outlines),
        "surroundings": build_surroundings(elements, outlines, edge),
        "landscape": build_landscape(elements, edge),
        "rooms": build_rooms(elements, outlines),
        "beyond": build_beyond(elements, edge),
    }
    for name, features in layers.items():
        write_feature_collection(OUTPUT_DIR / f"{name}.geojson", features)
        print(f"Wrote {len(features)} features to data/osm/{name}.geojson")
    return 0


if __name__ == "__main__":
    sys.exit(main())
