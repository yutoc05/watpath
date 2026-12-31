import json
import struct
from pathlib import Path

import numpy as np
import pytest
import scene
import scene_beyond
import scene_inside
from plans import Floor, Plans
from plans import Stair as TracedStair
from scene_mesh import MapFrame
from shapely.geometry import Point, Polygon, box

ORIGIN = {"latitude": 43.47, "longitude": -80.54}
FRAME = MapFrame(ORIGIN)
LOOKS_PATH = Path(scene.__file__).parents[2] / "data/campus/looks.json"
BEYOND = json.loads((LOOKS_PATH.parent / "beyond.json").read_text())
LOOK = {"style": "punched", "wall": "#B9714F", "trim": "#EADBC8", "glass": "#5E86A6", "bay": 3.6, "storey": 3.9, "window": [0.5, 0.5]}
INSIDE = {"floor": "#F3E7D0", "floor2": "#E9DABD", "pattern": "tiles", "wall": "#D9B98F", "room": "#75695A"}
LOOKS = {
    **{k: v for k, v in json.loads(LOOKS_PATH.read_text()).items() if k not in ("looks", "interiors", "buildings")},
    "looks": {"brick": LOOK, "curtain": {**LOOK, "style": "curtain"}, "plain": {**LOOK, "style": "plain"}},
    "interiors": {"default": INSIDE},
    "buildings": {},
}
EXTERIOR = {"look": "brick", "at": [-80.54, 43.47], "bearing": 90, "blocks": [{"top": 12}]}


def lonlat(points):
    """The frame's inverse: it's a scale and an offset over a campus-sized square."""
    (x0, y0), (x1, _), (_, y1) = (FRAME.point(c) for c in ((-80.54, 43.47), (-80.53, 43.47), (-80.54, 43.48)))
    return [[-80.54 + (x - x0) / (x1 - x0) * 0.01, 43.47 + (y - y0) / (y1 - y0) * 0.01] for x, y in points]


def square(x, y, size):
    return [(x, y), (x + size, y), (x + size, y + size), (x, y + size), (x, y)]


def building(code, ring, shown="1"):
    return {"code": code, "parts": [{"osmId": f"way/{code}", "outline": lonlat(ring), "holes": []}], "floors": [{"name": "1"}, {"name": "2"}], "shown": shown}


def polygon(ring, **properties):
    return {"type": "Feature", "properties": properties, "geometry": {"type": "Polygon", "coordinates": [lonlat(ring)]}}


EDGE = [(-60, -60), (160, -60), (160, 100), (-60, 100)]
BRIDGE = {"width": 4, "bottom": 3, "bands": [{"up": 3, "wall": "#CC4444"}], "roof": {"up": 0.4, "wall": "#FFFFFF"}, "legs": {"kind": "round", "wall": "#FFFFFF", "at": [0.5]}}


COLUMN, ROW = (int(v) for v in scene_beyond.on_tiles(ORIGIN["longitude"], ORIGIN["latitude"]))
AROUND = {"west": COLUMN - 1, "east": COLUMN + 1, "north": ROW - 1, "south": ROW + 1}


def built(surroundings=(), corridors=(), entries=(), plans=None, rooms=(), scenery=None, landscape=(), beyond=(), left_out=()):
    """Two 40 m buildings, 20 m apart, with a bridge between their second floors."""
    buildings = [building("AA", square(0, 0, 40)), building("BB", square(60, 0, 40))]
    levels = [("AA", "2"), ("BB", "2")]
    bridge = {"id": "b", "kind": "bridge", "levels": levels, "z": 4.0, "lowest": True, "paths": [lonlat([(40, 20), (60, 20)])], "widths": [3.0]}
    heights = {(code, name): z for code in ("AA", "BB") for name, z in (("1", 0.0), ("2", 4.0))}
    exteriors = {"AA": EXTERIOR, "BB": EXTERIOR}
    sources = {"looks": LOOKS, "exteriors": exteriors, "bridges": {"b": BRIDGE}, "rooms": list(rooms), "parts": [], "landscape": list(landscape), "surroundings": list(surroundings), "scenery": scenery or {"ways": {}, "structures": [], "grounds": []}, "train": [], "creek": {"streams": {}, "culverts": {"from": [], "into": []}, "beds": {}, "bridges": {}}, "beyond": {"colors": BEYOND["colors"], "tiles": AROUND, "stops": [], "features": list(beyond)}}
    ways = [(code, floor, lonlat(points)) for code, floor, points in entries]
    campus, traced = {"origin": ORIGIN, "boundary": lonlat(EDGE), "leftOut": [lonlat(ring) for ring in left_out]}, plans or Plans()
    layout = scene.lay_out(campus, buildings, [bridge], traced, heights, sources, scene.put_together(campus, buildings, sources))
    return scene.build_scene(campus, buildings, [], layout, [lonlat(c) for c in corridors], ways, traced, sources)


def read(data):
    magic, version, length, _ = struct.unpack_from("<4sIII", data)
    assert (magic, version) == (scene.MAGIC, scene.VERSION)
    return json.loads(data[16:16 + length]), data[16 + length:]


def test_the_file_holds_every_buffer_it_lists():
    header, payload = read(built()[0])
    assert set(header["meshes"]) == {"ground", "outside", "surroundings", "inside", "land", "neighbors"}
    for mesh in header["meshes"].values():
        assert mesh["vertices"]["offset"] % 16 == 0 and mesh["indices"]["offset"] % 16 == 0
        assert mesh["vertices"]["length"] == mesh["vertexCount"] * 32
        span = mesh["indices"]
        indices = np.frombuffer(payload, dtype="<u4", count=mesh["indexCount"], offset=span["offset"])
        assert mesh["indexCount"] % 3 == 0 and (indices.size == 0 or indices.max() < mesh["vertexCount"])
    assert header["trees"]["length"] == sum(header["trees"]["kinds"]) * 16
    assert [b["code"] for b in header["buildings"]] == ["AA", "BB"]
    assert set(header["geese"]) == {"perches", "lawns", "ponds", "water"} and header["geese"]["lawns"]


def test_a_place_left_out_inside_the_map_is_part_of_the_city_around_it():
    shop = polygon(square(70, 70, 10), kind="building", osmId="way/9", levels=2)

    def drawn(**changes):
        """Whether campus has ground there, and whether the city has the shop."""
        header, payload = read(built(beyond=[shop], **changes)[0])
        mesh = header["meshes"]["ground"]
        points = np.frombuffer(payload, dtype="<f4", count=mesh["vertexCount"] * 8, offset=mesh["vertices"]["offset"]).reshape(-1, 8)[:, :2]
        corners = points[np.frombuffer(payload, dtype="<u4", count=mesh["indexCount"], offset=mesh["indices"]["offset"])].reshape(-1, 3, 2)
        return any(Polygon(c).contains(Point(75, 75)) for c in corners), header["meshes"]["neighbors"]["indexCount"] > 0

    assert drawn() == (True, False)
    assert drawn(left_out=[square(60, 60, 35)[:-1]]) == (False, True)


def test_a_bridge_mapped_again_as_a_building_is_drawn_once():
    count = lambda shape: read(built(surroundings=[polygon(shape, osmId="way/9")])[0])[0]["meshes"]["surroundings"]["indexCount"]
    assert count([(41, 18.5), (59, 18.5), (59, 21.5), (41, 21.5), (41, 18.5)]) == 0
    assert count(square(45, 45, 12)) > 0


def path(*points, osm_id="way/1", kind="path"):
    return {"type": "Feature", "properties": {"kind": kind, "class": "footway", "osmId": osm_id}, "geometry": {"type": "LineString", "coordinates": lonlat(points)}}


def test_a_path_through_a_wall_is_a_mistake():
    with pytest.raises(ValueError, match="way/1 runs 39 m through"):
        built(landscape=[path((-10, 20), (50, 20))])
    # Up to a door, past a corner, and under the bridge.
    built(landscape=[path((-10, 20), (15, 20)), path((-2, 38), (2, 42)), path((50, -10), (50, 50))])


def test_the_map_ends_at_its_boundary():
    header, payload = read(built(landscape=[path((-200, -30), (300, -30), kind="road")])[0])
    mesh = header["meshes"]["ground"]
    spots = np.frombuffer(payload, dtype="<f4", count=mesh["vertexCount"] * 8, offset=mesh["vertices"]["offset"]).reshape(-1, 8)[:, :2]
    corner, far = (np.array(FRAME.point(c)) for c in lonlat([EDGE[0], EDGE[2]]))
    assert np.allclose(spots.min(axis=0), corner, atol=0.05) and np.allclose(spots.max(axis=0), far, atol=0.05)


def test_looks_are_checked():
    looks = {**LOOKS, "looks": {"brick": {**LOOK, "style": "wavy"}}, "buildings": {"AA": {"interior": "marble"}, "ZZ": {}}}
    issues = scene.validate(looks, {"AA": EXTERIOR, "BB": EXTERIOR}, [], {"AA", "BB"})
    assert {i.severity for i in issues} == {"error"} and len(issues) == 3
    assert all(any(word in i.message for i in issues) for word in ("wavy", "marble", "ZZ"))


HALLS = [box(1, 8, 15, 12), box(25, 8, 39, 12)]
def test_the_universitys_plans_come_before_any_other():
    plans = Plans({("AA", "1"): Floor(hall=[[lonlat(h.exterior.coords)] for h in HALLS])})
    other = polygon([(5, 20), (35, 20), (35, 35), (5, 35), (5, 20)], code="AA", kind="stairs")
    meshes = lambda **more: read(built(**more)[0])[1]
    assert meshes(plans=plans) == meshes(plans=plans, rooms=[other])
    assert meshes() != meshes(rooms=[other])


def test_every_traced_floor_has_its_own_part_of_the_mesh():
    ring = lambda shape: [lonlat(shape.exterior.coords)]
    floors = {("AA", name): Floor(storey=[ring(box(0, 0, 40, 40))], hall=[ring(HALLS[0])]) for name in ("1", "2")}
    box_ = lonlat([(6, 9), (6, 11), (12, 11), (12, 9)])
    stair = TracedStair("AA", "1", "2", False, box_, [[*lonlat([(5, 10)])[0], 0], [*lonlat([(13, 10)])[0], 1]])
    header, _ = read(built(plans=Plans(floors, [stair]))[0])
    aa, bb = header["buildings"]
    assert [(f["name"], f["z"]) for f in aa["floors"]] == [("1", 0.0), ("2", 4.0)] and aa["shown"] == 0
    assert [s["from"] for s in aa["stairs"]] == [0]
    # Nobody traced BB, so it only has the floor it's shown on.
    assert [f["name"] for f in bb["floors"]] == ["1"] and bb["stairs"] == []
    assert header["bridges"][0]["ends"] == [{"building": 0, "floor": 1}]
    # Under a floor there's the outside, so each building has its own part of that mesh too.
    assert aa["outside"]["count"] > 0 and aa["outside"]["start"] + aa["outside"]["count"] == bb["outside"]["start"]
    assert bb["outside"]["start"] + bb["outside"]["count"] < header["meshes"]["outside"]["indexCount"]  # the bridge
    # Between them, the parts cover the whole mesh and never share any of it.
    parts = [part for b in (aa, bb) for part in (*(f["own"] for f in b["floors"]), *b["stairs"])] + header["bridges"]
    at = 0
    for part in sorted(parts, key=lambda p: (p["start"], p["count"])):
        assert part["start"] == at
        at += part["count"]
    assert at == header["meshes"]["inside"]["indexCount"]


def test_a_hair_left_of_a_bridges_arm_is_no_part_of_a_building():
    body = box(0, 0, 40, 40)
    hair = body.union(Polygon([(40, 20), (55, 20), (55, 20.001), (40, 20.001)]))
    assert hair.bounds[2] == 55 and scene.without_hairs(hair).bounds == pytest.approx(body.bounds, abs=0.001)
    assert scene.without_hairs(body) is body


def test_a_bridge_has_its_side_where_the_floor_it_meets_is_set_back():
    outlines = {"A": box(0, 0, 40, 40), "B": box(60, 0, 100, 40)}
    set_back = scene_inside.Storey("A", 0, 4.0, box(0, 0, 30, 40), True)
    beside = scene.beside_crossing([("A", "2"), ("B", "2")], outlines, {"A": {"2": set_back}, "B": {}})
    assert not beside.intersects(Point(35, 20)) and beside.contains(Point(25, 20))
    assert beside.contains(Point(61, 20))  # nobody knows B's floor 2, so it's as wide as B


def test_a_floor_widened_around_its_stairs_takes_that_ground_from_the_one_next_door():
    storey = lambda code, z, *shape: scene_inside.Storey(code, 0, z, box(*shape), True)
    outlines = {"AA": box(0, 0, 40, 40), "BB": box(40, 0, 80, 40)}
    floors = {"AA": {"1": storey("AA", 0, 0, 0, 42, 40)}, "BB": {"1": storey("BB", 0, 40, 0, 80, 40), "2": storey("BB", 4, 40, 0, 80, 40)}}
    assert scene.settle(outlines, floors) == {("BB", "1")}
    assert floors["AA"]["1"].outline.area == pytest.approx(42 * 40) and floors["BB"]["1"].outline.bounds[0] == pytest.approx(42, abs=0.02)
    assert floors["BB"]["2"].outline.area == pytest.approx(40 * 40)


def test_interiors_keep_their_hue_and_lightness_when_toned_down():
    looks = {**LOOKS, "vibrancy": 0.25, "interiors": {"default": {**INSIDE, "room": "#5D0096"}}}
    toned = scene.toned_looks(looks)
    red, green, blue = scene.rgb(toned["interiors"]["default"]["room"])
    assert blue > red > green and blue - green < 0.25 * 0x96
    assert toned["interiors"]["default"]["pattern"] == "tiles"
    assert toned["stairs"] == looks["stairs"]
    assert scene.toned_looks({**looks, "vibrancy": 1})["interiors"] == looks["interiors"]


def test_only_what_the_whole_university_shares_goes_without_a_color():
    looks = json.loads(LOOKS_PATH.read_text())
    assert not [i.message for i in scene.validate(looks, {}, [], set(looks["buildings"])) if "no color" in i.message]
    del looks["interiors"]["scienceEngineering"]["color"]
    assert [i.message for i in scene.validate(looks, {}, [], set(looks["buildings"])) if "no color" in i.message] == [
        "looks.json: interior scienceEngineering has no color for the app to mark its buildings with"
    ]
